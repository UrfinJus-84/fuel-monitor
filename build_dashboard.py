#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Генератор дашбордов «Топливный монитор» из истории снимков gdebenz.ru.
Для каждого города из CITIES строит отдельную самодостаточную страницу
в /mnt/agents/output/app/ (index.html, krasnoufimsk.html, ...)."""

import json, os
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(HERE, "public")

# Кнопка «собрать свежие данные» на сайте ведёт на ручной запуск обновления.
# После создания репозитория впишите сюда ссылку:
#   https://github.com/<ваш-логин>/<репозиторий>/actions/workflows/update.yml
# Пока пусто — кнопка скрыта.
ACTIONS_URL = "https://github.com/UrfinJus-84/fuel-monitor/actions/workflows/update.yml"

CITIES = [
    {"key": "ekb", "name": "Екатеринбург", "history": "history.json", "out": "index.html",
     "tz_lbl": "ЕКБ", "tz_off": 300, "pause": (1, 6), "pause_txt": "01:00–06:00 (МСК+2)"},
    {"key": "krasnoufimsk", "name": "Красноуфимск", "history": "history_krasnoufimsk.json", "out": "krasnoufimsk.html",
     "tz_lbl": "ЕКБ", "tz_off": 300, "pause": (1, 6), "pause_txt": "01:00–06:00 (МСК+2)"},
    {"key": "novosibirsk", "name": "Новосибирск", "history": "history_novosibirsk.json", "out": "novosibirsk.html",
     "tz_lbl": "НСК", "tz_off": 420, "pause": (3, 8), "pause_txt": "03:00–08:00 (МСК+4)"},
]

FUEL_NAMES = {"92": "АИ-92", "95": "АИ-95", "98": "АИ-98", "100": "АИ-100", "ДТ": "Дизель"}
FUEL_ORDER = ["92", "95", "98", "100", "ДТ"]


def level(idx):
    if idx is None: return ("нет данных", "none")
    if idx >= 70:   return ("стабильно", "ok")
    if idx >= 40:   return ("напряжённо", "warn")
    return ("критично", "crit")


def city_switcher(active_key):
    parts = []
    for c in CITIES:
        cls = "citybtn on" if c["key"] == active_key else "citybtn"
        parts.append(f'<a class="{cls}" href="{c["out"]}">{c["name"]}</a>')
    return "".join(parts)


def build(cfg, tpl):
    hist_path = os.path.join(HERE, cfg["history"])
    if not os.path.exists(hist_path):
        print(f"SKIP {cfg['key']}: нет файла истории {hist_path}")
        return False
    hist = json.load(open(hist_path, encoding="utf-8"))
    last = hist[-1]
    gen_at = datetime.now().strftime("%d.%m.%Y %H:%M")

    # Встраиваемая история: последние 96 точек всегда целиком; более старые —
    # прореживаем, чтобы страница не превышала ~1500 точек (иначе предпросмотр
    # не справляется с размером). Последние 2 снимка идут с полной детализацией.
    RECENT, MAXP = 96, 1500
    if len(hist) > MAXP:
        older = hist[:-RECENT]
        stride = -(-len(older) // (MAXP - RECENT))  # ceil
        hist_embed = older[::stride] + hist[-RECENT:]
    else:
        hist_embed = hist

    data_js = json.dumps({
        "history": hist_embed,
        "fuelNames": FUEL_NAMES,
        "fuelOrder": FUEL_ORDER,
    }, ensure_ascii=False)

    # Тикер: алерты из последнего снимка
    alerts = []
    for f in FUEL_ORDER:
        d = last["fuels"].get(f)
        if d and d["index"] is not None and d["index"] < 40:
            alerts.append(f"{FUEL_NAMES[f]}: критическая доступность — индекс {d['index']}")
    for net, nd in sorted(last["networks"].items(), key=lambda kv: (kv[1]["index"] is None, kv[1]["index"] or 0)):
        if nd["index"] is not None and nd["index"] < 40:
            alerts.append(f"{net}: дефицит топлива — индекс {nd['index']}")
    if last.get("status_counts", {}).get("queue"):
        alerts.append(f"Очереди зафиксированы на {last['status_counts']['queue']} АЗС")
    if not alerts:
        alerts.append("Критических отклонений не зафиксировано")
    alerts.append(f"Под наблюдением {last['total_stations']} АЗС · отметок за сутки: {last.get('marks24') or '—'}")
    ticker = " ✦ ".join(alerts)

    comp, comp_cls = level(last["composite_fuel_index"])
    st_idx, st_cls = level(last["station_index"])

    if ACTIONS_URL:
        actions_btn = (f'<a class="citybtn" href="{ACTIONS_URL}" target="_blank" rel="noopener" '
                       f'style="border-color:var(--accent);color:var(--accent)">собрать свежие данные</a>')
    else:
        actions_btn = ""

    html = (tpl
            .replace("__DATA_JSON__", data_js)
            .replace("__TICKER__", ticker)
            .replace("__CITY__", cfg["name"])
            .replace("__CITY_SWITCHER__", city_switcher(cfg["key"]))
            .replace("__TZ_LBL__", cfg["tz_lbl"])
            .replace("__TZ_OFF__", str(cfg["tz_off"]))
            .replace("__PAUSE_S__", str(cfg["pause"][0]))
            .replace("__PAUSE_E__", str(cfg["pause"][1]))
            .replace("__PAUSE_TXT__", cfg["pause_txt"])
            .replace("__ACTIONS_BTN__", actions_btn)
            .replace("__COMP__", str(last["composite_fuel_index"]))
            .replace("__COMP_LEVEL__", comp)
            .replace("__COMP_CLS__", comp_cls)
            .replace("__STIDX__", str(last["station_index"]))
            .replace("__STIDX_LEVEL__", st_idx)
            .replace("__STIDX_CLS__", st_cls)
            .replace("__SNAP_TS__", fmt_ts(last["ts"], cfg["tz_lbl"]))
            .replace("__SNAP_COUNT__", str(len(hist)))
            .replace("__MARKED__", str(last["marked"]))
            .replace("__TOTAL__", str(last["total_stations"]))
            .replace("__GEN_AT__", gen_at))
    out = os.path.join(OUT_DIR, cfg["out"])
    open(out, "w", encoding="utf-8").write(html)
    print(f"dashboard written: {out} ({len(html)} bytes, {len(hist)} snapshots)")
    return True


def fmt_ts(ts, tz_lbl="ЕКБ"):
    try:
        return datetime.strptime(ts[:16], "%Y-%m-%dT%H:%M").strftime("%d.%m.%Y %H:%M") + f" ({tz_lbl})"
    except Exception:
        return ts


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    tpl = open(os.path.join(HERE, "dashboard_template.html"), encoding="utf-8").read()
    ok = 0
    for cfg in CITIES:
        if build(cfg, tpl):
            ok += 1
    if ok == 0:
        raise SystemExit("ни одна страница не собрана")


if __name__ == "__main__":
    main()
