# fuel-monitor — памятка проекта (для ИИ-агента и разработчика)

Дашборд мониторинга наличия топлива по данным gdebenz.ru.
Прод: https://gdebenz-db.ru/ (GitHub Pages, статика; ранее — urfinjus-84.github.io/fuel-monitor).
Домен задан в `public/CNAME` и в Settings → Pages репозитория.
Общение с пользователем — на русском.

## Архитектура

- `collect.py` — сборщик (Python 3.12, только stdlib). Читает `cities.json`,
  для каждого города опрашивает API gdebenz и дописывает снимок в `history*.json`.
- `build_dashboard.py` — генерирует `public/*.html` из `dashboard_template.html`
  + файлов истории (один html на город, всё инлайн: CSS + JS + данные).
- `cities.json` — конфиг городов.
- `.github/workflows/update.yml` — GitHub Actions. Триггер: `workflow_dispatch`
  (внешний вызов из Google Apps Script каждые 30 мин, в :00 и :30).
  Шаги: checkout → Python 3.12 → `collect.py` → `build_dashboard.py` →
  коммит `history*.json` в main → upload-pages-artifact (`public/`) → deploy-pages.
- Деплой идёт из артефакта Pages, поэтому `public/` в git может отставать — это нормально,
  не «чинить» ручным коммитом public.

## Добавление нового города

Запись в `cities.json`: `key`, `name`, `tz` (смещение UTC, число), `tz_lbl`,
`bbox` `[lat1, lon1, lat2, lon2]`, `lat`/`lon` центра, `out` (имя html),
`history` (имя файла истории). Опционально `district_list` — тогда нужен
`station_districts<suffix>.json` (osm_id → район). Город без районов показывает
плоский список; фронт сам открывает вкладку «Сеть × марка».

## API gdebenz (разобрано по app.js сайта, официальной доки нет)

База: `https://gdebenz.ru`; текстовые чаты: `https://api.gdebenz.ru`.
Запросы с `User-Agent: Mozilla/5.0`; параллелизм — ThreadPoolExecutor(5), не наращивать.

- `/api/stations?lat1=..&lon1=..&lat2=..&lon2=..` — АЗС в прямоугольнике:
  `osm_id, name, brand, lat, lon, addr, status, fuels_now, dt_only, conflict,
  prices_now, meta, svc`.
  ВАЖНО: `status` здесь отстаёт от карточки АЗС (статус переключается только
  после набора «веса» подтверждений, лаг до часа и более). Поле `conflict` —
  конфликтующий статус (`"no"`/`"yes"`/`"queue"`) или None.
- `/api/comments?lat1=...` (bbox) — агрегат отметок: `status, fmask, fresh_band,
  conflict` (bool).
- `/api/comments/<osm_id>` — карточка АЗС: САМЫЙ СВЕЖИЙ статус, тот что виден
  на сайте (`status, fuelsNow, updated, freshConflict, confirmations, ...`).
  `collect.py` для кандидатов окна «Заправиться» сверяется с карточкой и при
  расхождении переопределяет статус/марки + ставит `conflict=True`
  (фронт рисует бейдж «СПОРНО»). Этот механизм — фикс бага «сайт говорит нет,
  дашборд говорит есть», не удалять.
- `/api/comments/<osm_id>/recent?limit=12` — лента отметок
  (`status, detail, created_at` UTC).
- `https://api.gdebenz.ru/api/chats/<osm_id>?limit=N` — текстовые комментарии
  водителей (`author_name, body, created_at` ISO UTC) — показываем 2 последних
  в окне «Заправиться».
- Все метки времени API — UTC; для отображения переводить в `tz` города.

## Конвенции данных

- Марки: `["92", "95", "98", "100", "ДТ"]`; статусы: `yes, queue, limit, low, no`.
- Осознанный fallback: `status=yes` + пустой `fuels` → фронт считает, что есть
  весь `catalog` (общая отметка «есть» без перечня марок).
- Дедуп дублей OSM (node+way) по паре (сеть, адрес в lower): статус — от
  отмеченного с бо́льшим числом марок, марки/каталог — объединение,
  `conflict` — OR, комментарии — 2 самых свежих по `_u`.
- В истории `stations` хранится только в последнем снимке; история хранится
  только за 7 суток — снимки старше удаляются при сборе (старые данные остаются
  в git-истории коммитов); полная детализация (сети/районы/цены) — только у
  2 последних снимков.

## Известные особенности (не баги)

- `status_counts` и индексы в шапке считаются по bbox-списку ДО сверки
  с карточками — могут чуть расходиться со строками адресов. Осознанно.
- Сборка всех городов занимает 2–4 минуты (сотни запросов к gdebenz) — норма.
- Логи джоб Actions по API анонимно не отдаются (403), но `/actions/runs` и
  `/actions/runs/{id}/jobs` читаются без токена — хватает для диагностики.
- В `update.yml` в шаге сохранения — защита от гонки push
  (`git push || { fetch + rebase -X theirs + push; }`), появилась после падения
  от столкновения ручного и планового запусков. Не упрощать.

## Локальная разработка

- `python3 collect.py` — полный сбор (2–4 мин).
- `python3 build_dashboard.py` — пересборка страниц.
- Проверка вёрстки: Playwright + chromium (`--no-sandbox`), скриншоты элементов
  и `getBoundingClientRect`; на мобильной вёрстке viewport 390×844.
- Не коммитить: `__pycache__/`, временные скрипты, локальные бэкапы.

## Правила для агента

- Любая правка `collect.py` / `dashboard_template.html` → локально прогнать
  сборку и проверить результат в браузере (десктоп + мобилка) до коммита.
- gdebenz — чужой бесплатный сервис: частоту и параллелизм запросов
  не увеличивать без необходимости.
- После push данные на сайте обновятся ближайшим плановым запуском
  (каждые 30 мин) или ручным: `gh workflow run update.yml`.
