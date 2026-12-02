#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Сөйлеу аралы — озвучка Тоты на трёх языках и сборка сайта.

Что делает:
  1. Берёт список фраз (voice/phrases.json и, если есть, voice/phrases_found.json).
  2. Озвучивает каждую фразу нейросетевыми голосами Microsoft (edge-tts):
        қазақша — Айгүл (жен.) и Дәулет (муж.)
        русский — Светлана и Дмитрий
        English — Jenny и Guy
  3. Собирает готовый сайт в папку _site:
        _site/index.html               — сайт со списком записей внутри
        _site/audio/kk-f/xxxx.mp3 ...  — по одному маленькому файлу на фразу

Готовые записи хранятся в voice/audio_cache и повторно не скачиваются
(на GitHub эту папку сохраняет actions/cache между запусками).

На GitHub всё запускается само во вкладке Actions.
Запуск вручную:  python3 voice/make_voice.py
"""
import argparse
import asyncio
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
TEMPLATE = os.path.join(ROOT, "index.html")
PHRASE_FILES = [os.path.join(HERE, "phrases.json"), os.path.join(HERE, "phrases_found.json")]
CACHE = os.path.join(HERE, "audio_cache")
START, END = "/*AUD-START*/", "/*AUD-END*/"

LANGS = ["kk", "ru", "en"]
# (язык, пол): (голос, скорость, высота)
VOICES = {
    ("kk", "f"): ("kk-KZ-AigulNeural", "-8%", "+0Hz"),
    ("ru", "f"): ("ru-RU-SvetlanaNeural", "-8%", "+0Hz"),
    ("en", "f"): ("en-US-JennyNeural", "-8%", "+0Hz"),
    ("kk", "m"): ("kk-KZ-DauletNeural", "-8%", "+0Hz"),
    ("ru", "m"): ("ru-RU-DmitryNeural", "-8%", "+0Hz"),
    ("en", "m"): ("en-US-GuyNeural", "-8%", "+0Hz"),
}
ORDER = list(VOICES)          # сначала женские голоса (их слышат по умолчанию)
MALE_MIN_SHARE = 0.8          # мужской голос включается, если готово ≥ 80 % записей

RETRIES = 3                   # попыток на одну фразу
STREAK = 15                   # столько ошибок подряд → пауза (сервис просит не спешить)
MAX_PAUSES = 5                # после стольких пауз останавливаемся до следующего запуска


def ensure_edge_tts():
    try:
        import edge_tts  # noqa: F401
        return
    except ImportError:
        pass
    print("Устанавливаю программу edge-tts (один раз)...")
    cmd = [sys.executable, "-m", "pip", "install", "--user", "--upgrade", "edge-tts"]
    if subprocess.call(cmd) != 0 and subprocess.call(cmd + ["--break-system-packages"]) != 0:
        print("Не удалось установить edge-tts. Выполните:  python3 -m pip install --user edge-tts")
        sys.exit(1)
    import site
    p = site.getusersitepackages()
    if p not in sys.path:
        sys.path.append(p)


def load_phrases():
    out = {l: set() for l in LANGS}
    used = []
    for path in PHRASE_FILES:
        if not os.path.exists(path):
            continue
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        for l in LANGS:
            out[l].update(x.strip() for x in data.get(l, []) if x and x.strip())
        used.append(os.path.basename(path))
    return {l: sorted(v) for l, v in out.items()}, used


def clip_id(lang, text):
    return hashlib.sha1(f"{lang}|{text}".encode("utf-8")).hexdigest()[:12]


def cache_path(key, text):
    voice, rate, pitch = VOICES[key]
    h = hashlib.sha1(f"{rate}|{pitch}|{text}".encode("utf-8")).hexdigest()[:16]
    return os.path.join(CACHE, voice, h + ".mp3")


def ready(path):
    return os.path.exists(path) and os.path.getsize(path) > 0


class Gate:
    """Общая «дверь»: если сервис много раз подряд отказал — все ждут."""

    def __init__(self):
        self.streak = 0
        self.pauses = 0
        self.stop = False
        self.open = asyncio.Event()
        self.open.set()

    def ok(self):
        self.streak = 0

    async def fail(self):
        self.streak += 1
        if self.streak < STREAK or not self.open.is_set() or self.stop:
            return
        self.open.clear()
        self.pauses += 1
        if self.pauses > MAX_PAUSES:
            print("  Сервис озвучки пока не отвечает. Остальное доделает следующий запуск.")
            self.stop = True
            self.open.set()
            return
        pause = min(600, 60 * 2 ** (self.pauses - 1))
        print(f"  Сервис просит подождать — пауза {pause // 60} мин. ({self.pauses} из {MAX_PAUSES})")
        await asyncio.sleep(pause)
        self.streak = 0
        self.open.set()


async def synth(edge_tts, key, text, path):
    voice, rate, pitch = VOICES[key]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".part"
    try:
        comm = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch)
        await comm.save(tmp)
        if os.path.getsize(tmp) < 200:
            raise RuntimeError("пустая запись")
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


async def probe(edge_tts, key, todo):
    """Проверяем, что голос вообще работает, на самой короткой фразе."""
    text, path = min(todo, key=lambda x: len(x[0]))
    last = ""
    for attempt in range(RETRIES):
        try:
            await synth(edge_tts, key, text, path)
            return True, ""
        except Exception as e:
            last = f"{type(e).__name__}: {e}"
            await asyncio.sleep(3 * (attempt + 1))
    return False, last


async def synth_all(jobs, parallel, budget_min):
    import edge_tts
    gate = Gate()
    deadline = time.time() + budget_min * 60
    stats = {"done": 0, "failed": 0, "skipped": 0, "errors": [], "dead": {}}
    todo_by_key = {}
    for key, text, path in jobs:
        todo_by_key.setdefault(key, []).append((text, path))
    alive = []
    for key, todo in todo_by_key.items():
        ok, err = await probe(edge_tts, key, todo)
        if ok:
            alive.append(key)
            stats["done"] += 1
        else:
            stats["dead"][VOICES[key][0]] = err
            print(f"  Голос {VOICES[key][0]} сейчас не отвечает: {err[:160]}")
    q = asyncio.Queue()
    for key, text, path in jobs:
        if key in alive and not ready(path):
            q.put_nowait((key, text, path))
        elif key not in alive:
            stats["skipped"] += 1
    total = q.qsize()
    t0 = time.time()

    async def worker():
        while True:
            try:
                key, text, path = q.get_nowait()
            except asyncio.QueueEmpty:
                return
            if gate.stop or time.time() > deadline:
                stats["skipped"] += 1
                continue
            for attempt in range(RETRIES):
                await gate.open.wait()
                if gate.stop:
                    break
                try:
                    await synth(edge_tts, key, text, path)
                    gate.ok()
                    stats["done"] += 1
                    break
                except Exception as e:
                    err = f"{type(e).__name__}: {e}"
                    await gate.fail()
                    if attempt == RETRIES - 1:
                        stats["failed"] += 1
                        if len(stats["errors"]) < 5:
                            stats["errors"].append(err[:200])
                    else:
                        await asyncio.sleep(2 * (attempt + 1))
            n = stats["done"] + stats["failed"]
            if n % 100 == 0:
                speed = n / max(1, time.time() - t0)
                print(f"  озвучено {stats['done']}, ошибок {stats['failed']}, осталось ~{q.qsize()}  ({speed:.1f} фраз/с)")

    if total:
        print(f"  Новых записей нужно: {total}. Работаем в {parallel} потока(ов)...")
        await asyncio.gather(*(worker() for _ in range(parallel)))
    if time.time() > deadline:
        print(f"  Время запуска ({budget_min} мин.) закончилось — остальное доделает следующий запуск.")
    return stats


def build(phrases, out_dir):
    with open(TEMPLATE, encoding="utf-8") as f:
        html = f.read()
    if START not in html or END not in html:
        print("В index.html нет меток /*AUD-START*/ ... /*AUD-END*/ — это не тот файл сайта.")
        sys.exit(1)
    audio_dir = os.path.join(out_dir, "audio")
    if os.path.isdir(audio_dir):
        shutil.rmtree(audio_dir)
    os.makedirs(audio_dir, exist_ok=True)
    manifest = {"base": "audio/"}
    report = []
    for lang in LANGS:
        texts = phrases[lang]
        have = {g: {t for t in texts if ready(cache_path((lang, g), t))} for g in ("f", "m")}
        male_share = len(have["m"]) / max(1, len(texts))
        genders = ["f", "m"] if male_share >= MALE_MIN_SHARE else ["f"]
        s = {}
        for t in texts:
            if t not in have["f"] and t not in have["m"]:
                continue
            cid = clip_id(lang, t)
            s[t] = cid
            for g in genders:
                src_g = g if t in have[g] else ("m" if g == "f" else "f")   # нет записи — берём другой голос
                dst = os.path.join(audio_dir, f"{lang}-{g}", cid + ".mp3")
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copyfile(cache_path((lang, src_g), t), dst)
        if s:
            manifest[lang] = {"g": genders, "s": s}
        report.append((lang, len(texts), len(have["f"]), len(have["m"]), genders))
    data = json.dumps(manifest, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    a, b = html.index(START) + len(START), html.index(END)
    html = html[:a] + data + html[b:]
    with open(os.path.join(out_dir, "index.html"), "w", encoding="utf-8") as f:
        f.write(html)
    size = sum(os.path.getsize(os.path.join(dp, fn)) for dp, _, fns in os.walk(out_dir) for fn in fns)
    return report, size


NAMES = {"kk": "Қазақша", "ru": "Русский", "en": "English"}


def summary(report, size, stats, used):
    lines = ["## Озвучка Тоты", "", "| Язык | Фраз | Женский голос | Мужской голос |", "|---|---|---|---|"]
    for lang, n, f, m, g in report:
        mark = lambda k: "✅" if k == n else ("🟡" if k else "❌")
        lines.append(f"| {NAMES[lang]} | {n} | {mark(f)} {f} | {mark(m)} {m}{'' if 'm' in g else ' (выключен)'} |")
    lines += ["", f"Размер сайта: {size / 1024 / 1024:.1f} МБ. Списки фраз: {', '.join(used)}."]
    missing = sum(n - f for _, n, f, _, _ in report) + sum(n - m for _, n, _, m, _ in report)
    if missing:
        lines += ["", f"⚠️ Не готово записей: {missing}. Сайт уже работает (эти фразы читает голос браузера).",
                  "Запустите **Run workflow** ещё раз — готовые записи сохранены, докачаются только недостающие."]
        if stats and stats["errors"]:
            lines += ["", "Пример ошибки: `" + stats["errors"][0].replace("`", "'") + "`"]
        if stats and stats["dead"]:
            lines += ["", "Не ответили голоса: " + ", ".join(stats["dead"])]
    else:
        lines += ["", "🎉 Все фразы озвучены."]
    text = "\n".join(lines)
    print("\n" + text)
    sm = os.environ.get("GITHUB_STEP_SUMMARY")
    if sm:
        with open(sm, "a", encoding="utf-8") as f:
            f.write(text + "\n")


def main():
    ap = argparse.ArgumentParser(description="Озвучка и сборка сайта «Сөйлеу аралы»")
    ap.add_argument("--out", default=os.path.join(ROOT, "_site"), help="куда собрать сайт (по умолчанию _site)")
    ap.add_argument("--parallel", type=int, default=int(os.environ.get("VOICE_PARALLEL", 4)))
    ap.add_argument("--minutes", type=float, default=float(os.environ.get("VOICE_MINUTES", 100)),
                    help="сколько минут максимум озвучивать за один запуск")
    ap.add_argument("--no-voice", action="store_true", help="только собрать сайт из готовых записей")
    args = ap.parse_args()
    if sys.version_info < (3, 8):
        print("Нужен Python 3.8 или новее.")
        sys.exit(1)
    if not os.path.exists(TEMPLATE):
        print("Не найден index.html (он должен лежать в корне, рядом с папкой voice).")
        sys.exit(1)
    phrases, used = load_phrases()
    if not used:
        print("Не найден voice/phrases.json.")
        sys.exit(1)
    total = sum(len(v) for v in phrases.values())
    print(f"Фраз: {total} ({', '.join(f'{l} {len(v)}' for l, v in phrases.items())}) × 2 голоса. Списки: {', '.join(used)}")
    stats = None
    if not args.no_voice:
        jobs = [(key, t, cache_path(key, t)) for key in ORDER for t in phrases[key[0]]]
        jobs = [j for j in jobs if not ready(j[2])]
        if jobs:
            ensure_edge_tts()
            stats = asyncio.run(synth_all(jobs, max(1, args.parallel), args.minutes))
        else:
            print("Все записи уже готовы (из сохранённого кэша).")
    os.makedirs(args.out, exist_ok=True)
    report, size = build(phrases, args.out)
    summary(report, size, stats, used)


if __name__ == "__main__":
    main()
