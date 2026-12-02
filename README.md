# Сөйлеу аралы — Остров речи — Speech Island

Цифровое пособие с логопедическими упражнениями для детей 4–6 лет.
Языки сайта: қазақша, русский, English. Помощник — попугай Тоты.

Озвучку делает **сам GitHub** во вкладке **Actions**: при каждом изменении файлов
он находит все фразы сайта, озвучивает их естественными голосами Microsoft
и публикует сайт на GitHub Pages.

| Язык | Женский голос | Мужской голос |
|---|---|---|
| Қазақша | Айгүл | Дәулет |
| Русский | Светлана | Дмитрий |
| English | Jenny | Guy |

Голос переключается на сайте: «Қолжетімділік / Доступность / Accessibility» → «Голос».

---

## Как настроить (один раз, всё через браузер)

### 1. Создайте репозиторий
1. Откройте github.com и войдите в аккаунт.
2. Справа вверху **+** → **New repository**.
3. **Repository name**: например `soileu-araly`.
4. Выберите **Public** (для публичного репозитория Actions и Pages бесплатны).
5. Поставьте галочку **Add a README file** → **Create repository**.

### 2. Загрузите файлы
1. В репозитории: **Add file** → **Upload files**.
2. Из распакованной папки перетащите в окно: `index.html`, `README.md` и **папку** `voice` целиком.
3. Внизу нажмите **Commit changes**.

### 3. Включите GitHub Pages через Actions
1. **Settings** (вкладка репозитория) → слева **Pages**.
2. В блоке **Build and deployment** → **Source** выберите **GitHub Actions**.

### 4. Добавьте файл, который запускает озвучку
Папка `.github` на Mac скрыта, поэтому проще создать файл прямо на сайте:
1. На главной странице репозитория: **Add file** → **Create new file**.
2. В поле имени напишите ровно: `.github/workflows/build.yml`
   (после каждой `/` GitHub сам создаст папку).
3. Скопируйте весь текст из блока ниже (кнопка копирования справа вверху блока) и вставьте в большое поле.
4. **Commit changes…** → **Commit changes**.

```yaml
# Сөйлеу аралы: GitHub сам озвучивает сайт и публикует его на GitHub Pages.
# Запускается при каждом изменении файлов и вручную кнопкой «Run workflow».
name: Озвучка и публикация сайта

on:
  push:
    branches: [main]
  workflow_dispatch:

permissions:
  contents: read
  pages: write
  id-token: write

concurrency:
  group: pages
  cancel-in-progress: false

jobs:
  build:
    name: Озвучить и собрать сайт
    runs-on: ubuntu-latest
    timeout-minutes: 150
    steps:
      - name: Скачать файлы репозитория
        uses: actions/checkout@v6

      - name: Установить Python
        uses: actions/setup-python@v6
        with:
          python-version: '3.12'

      - name: Установить edge-tts и Playwright
        run: python -m pip install --upgrade edge-tts playwright

      - name: Найти все фразы сайта (kk, ru, en)
        # если этот шаг не получится, берётся готовый список voice/phrases.json
        continue-on-error: true
        timeout-minutes: 25
        run: |
          python -m playwright install --with-deps chromium
          python voice/collect_phrases.py

      - name: Достать записи с прошлых запусков
        uses: actions/cache/restore@v5
        with:
          path: voice/audio_cache
          key: voices-${{ github.run_id }}-${{ github.run_attempt }}
          restore-keys: |
            voices-

      - name: Озвучить новые фразы
        env:
          VOICE_MINUTES: '100'
          VOICE_PARALLEL: '4'
        run: python voice/make_voice.py

      - name: Сохранить записи для следующих запусков
        if: always()
        uses: actions/cache/save@v5
        with:
          path: voice/audio_cache
          key: voices-${{ github.run_id }}-${{ github.run_attempt }}

      - name: Подготовить сайт для GitHub Pages
        uses: actions/upload-pages-artifact@v5
        with:
          path: _site

      - name: Архив сайта со звуком (можно скачать)
        uses: actions/upload-artifact@v6
        with:
          name: soileu-araly-site
          path: _site
          retention-days: 14

  deploy:
    name: Опубликовать
    needs: build
    runs-on: ubuntu-latest
    environment:
      name: github-pages
      url: ${{ steps.deployment.outputs.page_url }}
    steps:
      - name: Опубликовать на GitHub Pages
        id: deployment
        uses: actions/deploy-pages@v5
```

> Можно и перетащить папку `.github` из архива: в Finder нажмите **Cmd + Shift + .**, чтобы увидеть скрытые папки.

### 5. Смотрите, как GitHub озвучивает сайт
1. Вкладка **Actions** → запуск **«Озвучка и публикация сайта»** (жёлтый кружок = идёт работа).
2. Первый запуск озвучивает около 6000 фраз (3 языка × 2 голоса) и длится примерно **20–40 минут**.
   Следующие запуски берут готовые записи из кэша и занимают несколько минут.
3. Когда всё зелёное ✅, откройте запуск: внизу таблица «Озвучка Тоты» — сколько фраз готово.

### 6. Ссылка на сайт
**Settings → Pages** — там написано *Your site is live at* `https://ВАШ-ЛОГИН.github.io/soileu-araly/`.
Ссылка также видна в запуске, в блоке **deploy**.

---

## Если что-то пошло не так

- **Не все фразы озвучены (🟡 в таблице).** Сервис Microsoft иногда просит подождать.
  Сайт уже работает (недостающие фразы читает голос браузера).
  Откройте **Actions** → слева «Озвучка и публикация сайта» → справа **Run workflow** → **Run workflow**.
  Готовые записи сохранены — докачаются только недостающие.
- **Красный крестик на шаге «Опубликовать».** Проверьте шаг 3 (Source = GitHub Actions),
  затем откройте запуск и нажмите **Re-run all jobs**.
- **Жёлтое предупреждение на шаге «Найти все фразы сайта».** Это не страшно:
  используется готовый список `voice/phrases.json`.
- **Нет кнопки Actions / запуск не начинается.** Проверьте, что файл называется точно
  `.github/workflows/build.yml` и ветка называется `main`.

## Как обновить сайт
Загрузите новый `index.html` (**Add file → Upload files**, тот же файл заменится) → **Commit changes**.
GitHub сам найдёт новые фразы, озвучит только их и опубликует сайт заново.

## Сайт со звуком на своём компьютере
Откройте запуск в **Actions** → внизу **Artifacts** → **soileu-araly-site** (zip, хранится 14 дней).
Распакуйте и откройте `index.html` двойным щелчком — записи играют и без интернета.

## Что лежит в репозитории
| Файл | Зачем |
|---|---|
| `index.html` | сайт (без звука; звук добавляет GitHub) |
| `voice/collect_phrases.py` | находит все фразы сайта на трёх языках |
| `voice/make_voice.py` | озвучивает фразы (edge-tts) и собирает сайт в `_site` |
| `voice/phrases.json` | готовый список фраз (запасной) |
| `.github/workflows/build.yml` | инструкция для GitHub Actions |

Можно запустить и на своём Mac: `python3 voice/make_voice.py` → сайт появится в папке `_site`.

*edge-tts — неофициальная бесплатная программа, обращается к облачным голосам Microsoft Edge.
Официальный способ получить те же голоса — сервис Azure Speech.*
