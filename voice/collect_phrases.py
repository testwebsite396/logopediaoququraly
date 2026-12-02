#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Сөйлеу аралы — сбор всех фраз сайта для озвучки.

Скрипт открывает index.html в невидимом браузере (Playwright),
проходит все игры, чат и настройки на трёх языках (kk, ru, en)
и записывает каждую фразу, которую Тоты может произнести.

Результат: voice/phrases_found.json
    {"kk": [...], "ru": [...], "en": [...]}

На GitHub этот шаг выполняется сам (вкладка Actions).
Запуск вручную:  python3 voice/collect_phrases.py
"""
import asyncio
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SITE = os.path.join(ROOT, "index.html")
OUT = os.path.join(HERE, "phrases_found.json")
LANGS = ["kk", "ru", "en"]
FAKE = "Zzfake"

# Подменяем голос браузера: «говорит» мгновенно, а сайт записывает,
# что именно он хотел сказать (window.__voiceLog).
INIT = """
window.__voiceHarvest={};window.__voiceLog=[];
window.SpeechSynthesisUtterance=class{constructor(t){this.text=t;}};
(()=>{const ss=window.speechSynthesis;if(!ss)return;
 const V=[['kk-KZ'],['ru-RU'],['en-US']].map(([l])=>({name:'%s '+l,lang:l,voiceURI:'%s-'+l,localService:true,default:false}));
 ss.getVoices=()=>V;ss.speak=u=>setTimeout(()=>{u.onend&&u.onend();},2);ss.cancel=()=>{};})();
""" % (FAKE, FAKE)

COLLECT = """()=>{const h=window.__voiceHarvest;
  return h.pageLines().concat(h.listLines(),h.labels()).flatMap(h.splitSent).map(x=>h.lang()+'|'+x);}"""


class Walker:
    def __init__(self, pg, keys):
        self.pg, self.keys = pg, keys

    async def col(self):
        try:
            for k in await self.pg.evaluate(COLLECT):
                self.keys.add(k)
        except Exception as e:  # страница перерисовывается — не страшно
            print("   (пропуск сбора:", str(e)[:80], ")")

    async def wait(self, ms):
        await self.pg.wait_for_timeout(ms)

    async def click(self, sel, ms=60):
        try:
            await self.pg.click(sel, timeout=2500)
        except Exception as e:
            print("   не нажалось:", sel, str(e).splitlines()[0][:80])
        await self.wait(ms)

    async def js(self, code, ms=60):
        try:
            r = await self.pg.evaluate(code)
        except Exception as e:
            print("   js:", str(e).splitlines()[0][:100])
            r = None
        await self.wait(ms)
        return r

    async def go(self, r):
        await self.js(f"location.hash='{r}'", 1100)
        await self.col()

    async def close_reward(self):
        await self.js("(()=>{const d=document.getElementById('reward');if(d&&d.open)d.close();})()", 80)

    async def count(self, sel):
        return await self.pg.evaluate(f"document.querySelectorAll('{sel}').length")

    # ---------- полный обход ----------
    async def full(self):
        pg = self.pg
        await self.col()
        await self.click("#hello-btn")
        # меню «Қолжетімділік»: каждая настройка вкл/выкл
        await self.click("#a11y-open", 400)
        await self.col()
        for sw in await pg.eval_on_selector_all("#a11y [data-set]", "e=>e.map(x=>x.dataset.set)"):
            await self.click(f'#a11y [data-set="{sw}"]')
            await self.col()
            await self.click(f'#a11y [data-set="{sw}"]')
        for pr in await pg.eval_on_selector_all("#a11y [data-prof]", "e=>e.map(x=>x.dataset.prof)"):
            await self.click(f'#a11y [data-prof="{pr}"]')
            await self.col()
            await self.click(f'#a11y [data-prof="{pr}"]')
        await self.click("#voice-test")
        await self.click("#a11y-close", 300)

        # игра 1 — артикуляционная гимнастика
        await self.go("til")
        n = await self.count("#stage-til [data-act=pick]")
        for i in range(n):
            await self.js(f"window.__voiceHarvest.mods.g1.start({i})")
            await self.col()
            for j in range(5):
                await self.click(f'#stage-til [data-act=count][data-j="{j}"]', 30)
            await self.col()
            await self.click("#stage-til [data-act=demo]")
            await self.click("#stage-til [data-act=done]", 120)
            await self.close_reward()

        # игра 2 — дыхание
        await self.go("dem")
        n = await self.count("#stage-dem [data-act=pick]")
        for i in range(n):
            await self.js(f"window.__voiceHarvest.mods.g2.start({i})")
            await self.col()
            await self.click("#stage-dem [data-act=breathed]")
            await self.col()
            for _ in range(14):
                if await pg.evaluate("(()=>{const d=document.querySelector('#stage-dem [data-act=done]');return !d||!d.disabled;})()"):
                    break
                await self.click("#blow-btn", 30)
            await self.wait(120)
            await self.col()
            await self.click("#stage-dem [data-act=done]", 120)
            await self.close_reward()

        # игра 3 — слушаем похожие слова
        await self.go("tyndau")
        n = await self.count("#stage-tyndau [data-act=pick]")
        for i in range(n):
            await self.js(f"window.__voiceHarvest.mods.g3.start({i})")
            rounds = await pg.evaluate("window.__voiceHarvest.mods.g3.st?window.__voiceHarvest.mods.g3.st.rounds.length:0") or 0
            for _ in range(rounds):
                await self.col()
                await self.click("#stage-tyndau [data-act=hear]")
                tgt = await pg.evaluate("(()=>{const g=window.__voiceHarvest.mods.g3,R=g.st.rounds[g.st.r];return R.opts.indexOf(R.target)})()")
                opts = await self.count("#stage-tyndau [data-act=opt]")
                for j in range(opts):
                    if j != tgt:
                        await self.click(f'#stage-tyndau [data-j="{j}"]')
                        await self.col()
                await self.click(f'#stage-tyndau [data-j="{tgt}"]')
                await self.col()
                await self.click("#stage-tyndau [data-act=next]", 120)
            await self.close_reward()

        # игра 4 — звуки
        await self.go("dybys")
        n = await self.count("#stage-dybys [data-act=pick]")
        for i in range(n):
            await self.js(f"window.__voiceHarvest.mods.g4.start({i})")
            await self.col()
            await self.click("#stage-dybys [data-act=hear]", 120)
            await self.click("#stage-dybys [data-act=next]")
            await self.col()
            for j in range(await self.count("#stage-dybys [data-act=syl]")):
                await self.click(f'#stage-dybys [data-act=syl][data-j="{j}"]', 30)
            await self.col()
            await self.click("#stage-dybys [data-act=next]")
            await self.col()
            for j in range(await self.count("#stage-dybys [data-act=word]")):
                await self.click(f'#stage-dybys [data-act=word][data-j="{j}"]', 30)
            await self.col()
            await self.click("#stage-dybys [data-act=next]")
            await self.col()
            await self.click('#stage-dybys .chip[data-k="1"]')
            await self.col()
            await self.click('#stage-dybys .chip[data-k="0"]')
            await self.col()
            await self.click('#stage-dybys .chip[data-k="0"]')
            await self.click('#stage-dybys .chip[data-k="1"]')
            await self.col()
            await self.click("#stage-dybys [data-act=next]")
            await self.col()
            await self.click("#stage-dybys [data-sp=rec]", 300)
            await self.col()
            await self.click("#stage-dybys [data-sp=listen]", 200)
            await self.click("#stage-dybys [data-act=done]", 120)
            await self.close_reward()

        # чат с Тоты: вкладки картинок, загадка, повтор
        await self.go("chat")
        await self.wait(900)
        for tab in await pg.eval_on_selector_all("#aac-tabs [data-aactab]", "e=>e.map(x=>x.dataset.aactab)"):
            await self.click(f'#aac-tabs [data-aactab="{tab}"]', 120)
            await self.col()
        await self.js("(()=>{const c=window.__voiceHarvest.mods.chat;c.reply('hi');})()", 1200)
        await self.col()
        await self.js("(()=>{const c=window.__voiceHarvest.mods.chat;c.ask(c.tok);})()", 600)
        await self.col()
        await self.click("#chat-log .ropt", 1200)
        await self.col()
        await self.click("#chat-clear", 900)
        await self.col()

        # сокровищница в разных состояниях
        await self.go("qazyna")
        await self.js("""(()=>{const h=window.__voiceHarvest;h.P.pearls=0;h.P.done={};h.P.gems=[];h.P.friends=[];h.updateStars();h.renderTreasure();})()""")
        await self.col()
        await self.go("home")

    # ---------- телефон: другие подписи в шапке и меню ----------
    async def mobile(self):
        await self.col()
        await self.click("#menu-btn", 300)
        await self.col()
        await self.click("#menu-btn", 200)
        for r in ["til", "dem", "tyndau", "dybys", "chat", "qazyna", "home"]:
            await self.go(r)
        await self.click("#a11y-open", 400)
        await self.col()
        await self.click("#a11y-close", 300)


async def harvest(chrome=None):
    from playwright.async_api import async_playwright
    keys = set()
    url = "file://" + SITE
    async with async_playwright() as p:
        opts = {"args": ["--no-sandbox"]}
        if chrome:
            opts["executable_path"] = chrome
        b = await p.chromium.launch(**opts)
        for lang in LANGS:
            for vp, mode in [({"width": 1366, "height": 900}, "full"), ({"width": 390, "height": 844}, "mobile")]:
                pg = await b.new_page(viewport=vp)
                pg.on("pageerror", lambda e: print("   ОШИБКА НА СТРАНИЦЕ:", e))
                await pg.add_init_script(INIT)
                await pg.goto(url)
                await pg.wait_for_timeout(500)
                await pg.click(f'#welcome [data-lang="{lang}"]')
                await pg.wait_for_timeout(150)
                await pg.click("#w-start")
                await pg.wait_for_timeout(400)
                for k in await pg.evaluate("window.__voiceHarvest.all()"):
                    keys.add(k)
                w = Walker(pg, keys)
                await (w.full() if mode == "full" else w.mobile())
                for k in await pg.evaluate("window.__voiceLog"):
                    keys.add(k)
                await pg.close()
                print(f"  {lang} {mode}: всего фраз пока {len(keys)}")
        await b.close()
    out = {l: set() for l in LANGS}
    for k in keys:
        lang, _, text = k.partition("|")
        text = text.strip()
        if lang in out and text and FAKE not in text and re.search(r"\w", text):
            out[lang].add(text)
    return {l: sorted(v) for l, v in out.items()}


def main():
    chrome = os.environ.get("CHROME_PATH") or (sys.argv[1] if len(sys.argv) > 1 else None)
    if not os.path.exists(SITE):
        print("Не найден index.html рядом с папкой voice.")
        sys.exit(1)
    data = asyncio.run(harvest(chrome))
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=0)
    print("Готово:", ", ".join(f"{l} — {len(v)}" for l, v in data.items()), "фраз →", os.path.relpath(OUT, ROOT))


if __name__ == "__main__":
    main()
