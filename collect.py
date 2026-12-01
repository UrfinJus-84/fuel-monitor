#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Сборщик снимков доступности топлива в Екатеринбурге (gdebenz.ru).
Каждый запуск добавляет один снимок в history.json."""

import json, os, re, sys, urllib.request
from datetime import datetime, timezone, timedelta

BASE = "https://gdebenz.ru"

# Города мониторинга: bbox зоны, центр для live-метрик, файл истории
CITIES = [
    {"key": "ekb", "name": "Екатеринбург", "tz": 5,
     "bbox": (56.60, 60.20, 57.10, 61.05), "lat": 56.8389, "lon": 60.6057,
     "districts": True, "history": "history.json",
     "district_list": ["Академический район", "Верх-Исетский район", "Железнодорожный район", "Кировский район",
                       "Ленинский район", "Октябрьский район", "Орджоникидзевский район", "Чкаловский район"],
     "district_cache": "station_districts.json",
     "micro_special": {"академический", "широкая речка", "широкая речка пос", "лиственный", "краснолесье",
                       "унц", "уральский научный центр", "мичуринский", "московский"},
     "micro_special_dist": "Академический район",
     "micro2dist": {
        "виз": "Верх-Исетский район", "виз правобережный": "Верх-Исетский район",
        "гора хрустальная": "Верх-Исетский район", "перегон": "Верх-Исетский район",
        "светлая речка": "Верх-Исетский район", "медный": "Верх-Исетский район",
        "палкинский торфяник": "Верх-Исетский район", "чусовское озеро": "Верх-Исетский район",
        "вокзальный": "Железнодорожный район", "завокзальный": "Железнодорожный район",
        "горнозаводский": "Железнодорожный район", "палкино": "Железнодорожный район",
        "старая сортировка": "Железнодорожный район", "новая сортировка": "Железнодорожный район",
        "сортировка": "Железнодорожный район", "северка": "Железнодорожный район", "шувакиш": "Железнодорожный район",
        "втузгородок": "Кировский район", "изоплит": "Кировский район", "калиновский": "Кировский район",
        "комсомольский": "Кировский район", "жби": "Кировский район", "пионерский": "Кировский район",
        "шарташ": "Кировский район", "шарташский": "Кировский район",
        "московская горка": "Ленинский район",
        "кольцово": "Октябрьский район", "компрессорный": "Октябрьский район",
        "малый исток": "Октябрьский район", "парковый": "Октябрьский район", "сибирский": "Октябрьский район",
        "синие камни": "Октябрьский район", "глубокое": "Октябрьский район", "мостовка": "Октябрьский район",
        "лечебный": "Октябрьский район", "чапаевский": "Октябрьский район", "птицефабрика": "Октябрьский район",
        "исток": "Октябрьский район",
        "уралмаш": "Орджоникидзевский район", "эльмаш": "Орджоникидзевский район",
        "козловский": "Орджоникидзевский район", "аппаратный": "Орджоникидзевский район",
        "ягодный": "Орджоникидзевский район", "садовый": "Орджоникидзевский район", "березит": "Орджоникидзевский район",
        "ботанический": "Чкаловский район", "вторчермет": "Чкаловский район", "чермет": "Чкаловский район",
        "елизавет": "Чкаловский район", "нижне-исетский": "Чкаловский район", "нижне-исетск": "Чкаловский район",
        "рудный": "Чкаловский район", "уктус": "Чкаловский район", "уктусский": "Чкаловский район",
        "химмаш": "Чкаловский район", "южный": "Чкаловский район", "приисковый": "Чкаловский район",
        "хутор": "Чкаловский район", "шабровский": "Чкаловский район", "сысерть": "Чкаловский район",
        "горный щит": "Чкаловский район", "зелёный бор": "Чкаловский район", "зеленый бор": "Чкаловский район",
        "полеводство": "Чкаловский район", "верхнемакарово": "Чкаловский район",
     }},
    {"key": "krasnoufimsk", "name": "Красноуфимск", "tz": 5,
     "bbox": (56.45, 57.55, 56.80, 58.05), "lat": 56.6131, "lon": 57.7669,
     "districts": False, "history": "history_krasnoufimsk.json"},
    {"key": "novosibirsk", "name": "Новосибирск", "tz": 7,
     "bbox": (54.80, 82.70, 55.25, 83.25), "lat": 55.0084, "lon": 82.9357,
     "districts": True, "history": "history_novosibirsk.json",
     "district_list": ["Дзержинский район", "Железнодорожный район", "Заельцовский район", "Калининский район",
                       "Кировский район", "Ленинский район", "Октябрьский район", "Первомайский район",
                       "Советский район", "Центральный район"],
     "district_cache": "station_districts_novosibirsk.json",
     "micro_special": set(), "micro_special_dist": None, "micro2dist": {}},
    {"key": "novokuznetsk", "name": "Новокузнецк", "tz": 7,
     "bbox": (53.60, 86.85, 53.95, 87.40), "lat": 53.7557, "lon": 87.1094,
     "districts": True, "history": "history_novokuznetsk.json",
     "district_list": ["Заводской район", "Кузнецкий район", "Куйбышевский район",
                       "Новоильинский район", "Орджоникидзевский район", "Центральный район"],
     "district_cache": "station_districts_novokuznetsk.json",
     "district_aliases": {"Заводский район": "Заводской район"},
     "micro_special": set(), "micro_special_dist": None, "micro2dist": {}},
]

HERE = os.path.dirname(os.path.abspath(__file__))
HISTORY = os.path.join(HERE, "history.json")


def _bdc_district(lat, lon, cfg):
    """Административный район через BigDataCloud."""
    url = (f"https://api.bigdatacloud.net/data/reverse-geocode-client"
           f"?latitude={lat}&longitude={lon}&localityLanguage=ru")
    req = urllib.request.Request(url, headers={"User-Agent": "fuel-monitor/1.0"})
    d = json.load(urllib.request.urlopen(req, timeout=30))
    loc = d.get("locality") or ""
    loc = re.sub(r"\s*\([^)]*\)\s*$", "", loc)          # «Кузнецкий район (Новокузнецк)» → «Кузнецкий район»
    loc = cfg.get("district_aliases", {}).get(loc, loc)  # вариант написания BDC → официальное название
    if loc in cfg["district_list"]:
        return loc
    if (d.get("city") or "") not in (cfg["name"], f"город {cfg['name']}"):
        return None  # точно вне города
    return ""


def _photon_micro(lat, lon):
    """Самый частый микрорайон среди ближайших объектов Photon."""
    url = f"https://photon.komoot.io/reverse?lat={lat}&lon={lon}&limit=25"
    req = urllib.request.Request(url, headers={"User-Agent": "fuel-monitor/1.0"})
    feats = json.load(urllib.request.urlopen(req, timeout=30)).get("features", [])
    from collections import Counter
    votes = Counter((f.get("properties") or {}).get("district") for f in feats)
    votes.pop(None, None)
    return votes.most_common(1)[0][0] if votes else None


def classify_districts(cfg, stations):
    """Район города для каждой АЗС: BDC (район) + Photon (микрорайон как fallback).
    Кэш {osm_id: {"d": район или "", "n": неудачи}}; "" после 3 попыток = пригород."""
    import time
    cache_file = os.path.join(HERE, cfg["district_cache"])
    micro_special = cfg.get("micro_special") or set()
    micro2dist = cfg.get("micro2dist") or {}
    cache = {}
    if os.path.exists(cache_file):
        raw = json.load(open(cache_file, encoding="utf-8"))
        for k, v in raw.items():
            cache[k] = v if isinstance(v, dict) else {"d": v, "n": 0}
    todo = [s for s in stations
            if str(s["osm_id"]) not in cache
            or (not cache[str(s["osm_id"])]["d"] and cache[str(s["osm_id"])]["n"] < 3)]
    for i, s in enumerate(todo):
        oid = str(s["osm_id"])
        entry = cache.get(oid, {"d": "", "n": 0})
        dist = ""
        try:
            # Photon нужен, только если для города заданы микрорайонные правила
            micro = _photon_micro(s["lat"], s["lon"]) if (micro_special or micro2dist) else None
            if micro and micro.strip().lower() in micro_special:
                dist = cfg["micro_special_dist"]
            else:
                bdc = _bdc_district(s["lat"], s["lon"], cfg)
                if bdc:
                    dist = bdc
                elif bdc is None:
                    dist = ""          # вне города
                elif micro and micro2dist.get(micro.strip().lower()):
                    dist = micro2dist[micro.strip().lower()]
        except Exception:
            pass
        if dist:
            entry = {"d": dist, "n": 0}
        else:
            entry["n"] = entry.get("n", 0) + 1
        cache[oid] = entry
        time.sleep(0.35)
        if (i + 1) % 40 == 0:
            print(f"  geocoded {i+1}/{len(todo)}", flush=True)
            json.dump(cache, open(cache_file, "w", encoding="utf-8"), ensure_ascii=False)
    json.dump(cache, open(cache_file, "w", encoding="utf-8"), ensure_ascii=False)
    if todo:
        print(f"  geocoded total {len(todo)} new/retry stations", flush=True)
    return {k: v["d"] for k, v in cache.items()}

FUELS = ["92", "95", "98", "100", "ДТ"]
NETWORKS = ["Газпромнефть", "Лукойл", "Башнефть", "Роснефть", "ОПТИ", "Татнефть"]
W = {"yes": 1.0, "queue": 0.5, "limit": 0.4, "low": 0.25, "no": 0.0}


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=40))


def norm_fuels(fuels_str):
    out = set()
    for f in (fuels_str or "").split(","):
        f = f.strip()
        if f:
            if f.lower() == "dt":
                f = "ДТ"
            elif f in ("95", "95+"):   # 95 и 95+ — одна позиция
                f = "95"
            out.add(f)
    return out


def catalog_fuels(s):
    return norm_fuels(",".join((s.get("meta") or {}).get("f", [])))


def has_fuel(fuel, now_set):
    return fuel in now_set or (fuel == "95" and "95+" in now_set)


def carries(s, fuel, now_set):
    return fuel in catalog_fuels(s) or has_fuel(fuel, now_set)


def net_of(s):
    b = s.get("brand") or s.get("name") or ""
    return b if b in NETWORKS else "Прочие"


def collect_city(cfg):
    bb = cfg["bbox"]
    stations = get(f"{BASE}/api/stations?lat1={bb[0]}&lon1={bb[1]}&lat2={bb[2]}&lon2={bb[3]}")
    live = {}
    try:
        live = get(f"{BASE}/api/city/live?lat={cfg['lat']}&lon={cfg['lon']}&deg=0.35")
    except Exception:
        pass

    marked_statuses = ("yes", "no", "queue", "low", "limit")
    status_counts = {k: 0 for k in marked_statuses}
    for s in stations:
        stt = str(s.get("status"))
        if stt in status_counts:
            status_counts[stt] += 1
    marked = sum(status_counts.values())

    # Индекс по станциям (общий)
    station_index = round(sum(W[k] * status_counts[k] for k in marked_statuses) / marked * 100, 1) if marked else None

    # Индексы по маркам
    fuels_out, comp_num, comp_den = {}, 0.0, 0
    for fuel in FUELS:
        base_n = avail = queue = empty = 0
        for s in stations:
            stt = str(s.get("status"))
            if stt not in marked_statuses:
                continue
            now = norm_fuels(s.get("fuels_now"))
            if not carries(s, fuel, now):
                continue
            base_n += 1
            if stt == "yes" and has_fuel(fuel, now):
                avail += 1
            elif stt == "queue":
                queue += 1
            else:
                empty += 1
        idx = round((avail + queue * 0.5) / base_n * 100, 1) if base_n else None
        city_total = sum(1 for s in stations if carries(s, fuel, norm_fuels(s.get("fuels_now"))))
        fuels_out[fuel] = {"base": base_n, "avail": avail, "queue": queue,
                           "empty": empty, "index": idx, "city_total": city_total}
        if idx is not None:
            comp_num += idx * base_n
            comp_den += base_n
    composite = round(comp_num / comp_den, 1) if comp_den else None

    # Сети: общий индекс + разрез по маркам
    nets_out = {}
    for net in NETWORKS + ["Прочие"]:
        grp = [s for s in stations if net_of(s) == net]
        if not grp:
            continue
        m = [s for s in grp if str(s.get("status")) in marked_statuses]
        sc = {k: sum(1 for s in m if str(s.get("status")) == k) for k in marked_statuses}
        nidx = round(sum(W[k] * sc[k] for k in marked_statuses) / len(m) * 100, 1) if m else None
        fuel_cells = {}
        for fuel in FUELS:
            fb = fa = 0
            for s in m:
                now = norm_fuels(s.get("fuels_now"))
                if not carries(s, fuel, now):
                    continue
                fb += 1
                if str(s.get("status")) == "yes" and has_fuel(fuel, now):
                    fa += 1
            if fb:
                fuel_cells[fuel] = {"avail": fa, "base": fb, "index": round(fa / fb * 100, 1)}
        nets_out[net] = {"total": len(grp), "marked": len(m), "avail": sc["yes"],
                         "index": nidx, "fuels": fuel_cells}

    # Районы: общий индекс + разрез по маркам (для городов с district_list)
    dists_out = {}
    district_names = (cfg.get("district_list", []) + ["Пригород"]) if cfg["districts"] else []
    dist_map = classify_districts(cfg, stations) if cfg["districts"] else {}
    for name in district_names:
        grp = [s for s in stations
               if (dist_map.get(str(s["osm_id"])) or "Пригород") == name
               or (name == "Пригород" and not dist_map.get(str(s["osm_id"])))]
        if not grp:
            continue
        m = [s for s in grp if str(s.get("status")) in marked_statuses]
        sc = {k: sum(1 for s in m if str(s.get("status")) == k) for k in marked_statuses}
        didx = round(sum(W[k] * sc[k] for k in marked_statuses) / len(m) * 100, 1) if m else None
        fuel_cells = {}
        for fuel in FUELS:
            fb = fa = 0
            for s in m:
                now = norm_fuels(s.get("fuels_now"))
                if not carries(s, fuel, now):
                    continue
                fb += 1
                if str(s.get("status")) == "yes" and has_fuel(fuel, now):
                    fa += 1
            if fb:
                fuel_cells[fuel] = {"avail": fa, "base": fb, "index": round(fa / fb * 100, 1)}
        # сети внутри района: доступность относительно района
        net_cells = {}
        for net in NETWORKS + ["Прочие"]:
            gm = [s for s in m if net_of(s) == net]
            if not gm:
                continue
            nsc = {k: sum(1 for s in gm if str(s.get("status")) == k) for k in marked_statuses}
            nidx = round(sum(W[k] * nsc[k] for k in marked_statuses) / len(gm) * 100, 1)
            nfuels = {}
            for fuel in FUELS:
                fb = fa = 0
                for s in gm:
                    now = norm_fuels(s.get("fuels_now"))
                    if not carries(s, fuel, now):
                        continue
                    fb += 1
                    if str(s.get("status")) == "yes" and has_fuel(fuel, now):
                        fa += 1
                if fb:
                    nfuels[fuel] = {"avail": fa, "base": fb, "index": round(fa / fb * 100, 1)}
            gtotal = sum(1 for s in grp if net_of(s) == net)
            net_cells[net] = {"marked": len(gm), "total": gtotal, "avail": nsc["yes"],
                              "index": nidx, "fuels": nfuels}
        dists_out[name] = {"total": len(grp), "marked": len(m), "avail": sc["yes"],
                           "index": didx, "fuels": fuel_cells, "networks": net_cells}

    # Цены (медиана последних отметок)
    import statistics
    prices = {}
    for fuel in FUELS:
        vals = []
        for s in stations:
            d = (s.get("prices_now") or {}).get(fuel) or (s.get("prices_now") or {}).get(fuel.lower())
            if d and d.get("p"):
                vals.append(d["p"])
        if vals:
            prices[fuel] = {"med": round(statistics.median(vals), 2), "n": len(vals)}

    tz = timezone(timedelta(hours=cfg.get("tz", 5)))
    off = f"+{cfg.get('tz', 5):02d}:00"
    snap = {
        "ts": datetime.now(tz).strftime(f"%Y-%m-%dT%H:%M:%S{off}"),
        "total_stations": len(stations),
        "marked": marked,
        "marks24": live.get("marks24"),
        "last_any": live.get("last_any"),
        "status_counts": status_counts,
        "station_index": station_index,
        "composite_fuel_index": composite,
        "fuels": fuels_out,
        "networks": nets_out,
        "districts": dists_out,
        "prices_med": prices,
    }

    history_path = os.path.join(HERE, cfg["history"])
    hist = []
    if os.path.exists(history_path):
        hist = json.load(open(history_path, encoding="utf-8"))
    hist.append(snap)
    # компактификация: полной детализацией (сети/районы/цены) остаются только
    # 2 последних снимка — они нужны для расчёта Δ; старые сокращаются до полей,
    # необходимых графику динамики. История при этом хранится вечно, файл не разрастается.
    def slim_snap(s):
        return {
            "ts": s.get("ts"),
            "station_index": s.get("station_index"),
            "composite_fuel_index": s.get("composite_fuel_index"),
            "fuels": {k: {"index": (v or {}).get("index")} for k, v in (s.get("fuels") or {}).items()},
        }
    hist = [s if i >= len(hist) - 2 else slim_snap(s) for i, s in enumerate(hist)]
    json.dump(hist, open(history_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"OK snapshot {snap['ts']} [{cfg['key']}] | stations={len(stations)} marked={marked} "
          f"station_idx={station_index} composite={composite} | history: {len(hist)}")


def main():
    failed = []
    for cfg in CITIES:
        try:
            collect_city(cfg)
        except Exception as e:
            print(f"FAIL {cfg['key']} ({cfg['name']}): {e}")
            failed.append(cfg["key"])
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
