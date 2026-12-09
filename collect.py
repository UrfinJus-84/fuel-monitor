#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Сборщик снимков доступности топлива в Екатеринбурге (gdebenz.ru).
Каждый запуск добавляет один снимок в history.json."""

import json, math, os, re, sys, urllib.request
from datetime import datetime, timezone, timedelta

BASE = "https://gdebenz.ru"

# Города мониторинга — в cities.json (bbox зоны, центр для live-метрик, файл истории)
HERE = os.path.dirname(os.path.abspath(__file__))


def _load_cities():
    """Города и все их настройки — в cities.json рядом со скриптом.
    Новый город = новый блок в cities.json, код трогать не нужно."""
    raw = json.load(open(os.path.join(HERE, "cities.json"), encoding="utf-8"))
    cities = []
    for c in raw:
        c = dict(c)
        c["bbox"] = tuple(c["bbox"])
        c["districts"] = bool(c.get("district_list"))  # есть список районов = разбивка включена
        c.setdefault("district_list", [])
        c.setdefault("district_cache", f"station_districts_{c['key']}.json")
        c.setdefault("district_aliases", {})
        c["micro_special"] = set(c.get("micro_special") or [])
        c.setdefault("micro_special_dist", None)
        c.setdefault("micro2dist", {})
        cities.append(c)
    return cities

CITIES = _load_cities()

# Границы городов (полигоны OSM, генерируются fetch_city_bounds.py).
# Фильтрация АЗС по городской черте включается флагом "bounds_filter": true
# у города в cities.json. Без файла/флага всё работает по bbox, как раньше.
CITY_BOUNDS = {}
_cb_path = os.path.join(HERE, "city_bounds.json")
if os.path.exists(_cb_path):
    CITY_BOUNDS = json.load(open(_cb_path, encoding="utf-8"))

BOUNDS_BUFFER_KM = 0.5  # буфер вокруг границы: погрешность полигона + АЗС на самой черте

# Границы районов городов из OSM (генерируются fetch_district_bounds.py).
# Если город есть в файле и у него нет микрорайонных правил (micro_special/
# micro2dist), районы определяются локально точкой в полигоне — без
# BigDataCloud/Photon (внешние геокодеры бывает лежат — 04.12.2026 BDC
# висел по 30 с на запрос). Города с микрорайонными правилами (ЕКБ)
# остаются на геокодерном пути с кэшем.
DISTRICT_BOUNDS = {}
_db_path = os.path.join(HERE, "district_bounds.json")
if os.path.exists(_db_path):
    DISTRICT_BOUNDS = json.load(open(_db_path, encoding="utf-8"))


def _in_ring(lat, lon, ring):
    """Точка внутри кольца полигона (ray casting); ring — [[lat, lon], ...]."""
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        yi, xi = ring[i]
        yj, xj = ring[j]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def _dist_to_ring_km(lat, lon, ring):
    """Расстояние от точки до ближайшего ребра кольца, км (эквиректангулярно)."""
    kx = 111.32 * math.cos(math.radians(lat))
    ky = 110.57
    best = float("inf")
    prev = ring[-1]
    for cur in ring:
        ax, ay = (prev[1] - lon) * kx, (prev[0] - lat) * ky
        bx, by = (cur[1] - lon) * kx, (cur[0] - lat) * ky
        dx, dy = bx - ax, by - ay
        L2 = dx * dx + dy * dy
        t = 0.0 if L2 == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / L2))
        d = math.hypot(ax + t * dx, ay + t * dy)
        if d < best:
            best = d
        prev = cur
    return best


def in_city_bounds(cfg, lat, lon):
    """Точка в пределах городской черты (полигон + буфер). Полигона нет — True."""
    rings = CITY_BOUNDS.get(cfg["key"])
    if not rings:
        return True
    return any(_in_ring(lat, lon, r) or _dist_to_ring_km(lat, lon, r) <= BOUNDS_BUFFER_KM
               for r in rings)


def filter_by_bounds(cfg, stations):
    """Отсекает АЗС вне границы города по полигону из city_bounds.json.
    Станции без координат не отбрасываем (не можем проверить — оставляем)."""
    if not cfg.get("bounds_filter"):
        return stations
    kept = []
    for s in stations:
        try:
            lat, lon = float(s["lat"]), float(s["lon"])
        except (TypeError, ValueError):
            kept.append(s)
            continue
        if in_city_bounds(cfg, lat, lon):
            kept.append(s)
    dropped = len(stations) - len(kept)
    if dropped:
        print(f"  bounds filter [{cfg['key']}]: отсеяно {dropped} АЗС вне черты города", flush=True)
    return kept

HISTORY = os.path.join(HERE, "history.json")


def _bdc_district(lat, lon, cfg):
    """Административный район через BigDataCloud."""
    url = (f"https://api.bigdatacloud.net/data/reverse-geocode-client"
           f"?latitude={lat}&longitude={lon}&localityLanguage=ru")
    req = urllib.request.Request(url, headers={"User-Agent": "fuel-monitor/1.0"})
    d = json.load(urllib.request.urlopen(req, timeout=10))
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
    feats = json.load(urllib.request.urlopen(req, timeout=10)).get("features", [])
    from collections import Counter
    votes = Counter((f.get("properties") or {}).get("district") for f in feats)
    votes.pop(None, None)
    return votes.most_common(1)[0][0] if votes else None


def classify_districts(cfg, stations):
    """Район города для каждой АЗС. Два пути:
    1) если для города есть OSM-полигоны районов (district_bounds.json) и нет
       микрорайонных правил — локально, точкой в полигоне, без сети;
    2) иначе — геокодеры BDC (район) + Photon (микрорайон как fallback) с кэшем
       {osm_id: {"d": район или "", "n": неудачи}}; "" после 3 попыток = пригород."""
    import time
    d_bounds = DISTRICT_BOUNDS.get(cfg["key"]) if cfg.get("district_poly") else None
    if d_bounds:
        dist_map = {}
        for s in stations:
            d = ""
            if s.get("lat") and s.get("lon"):
                lat, lon = float(s["lat"]), float(s["lon"])
                for name, rings in d_bounds.items():
                    if any(_in_ring(lat, lon, r) for r in rings):
                        d = name
                        break
            dist_map[str(s["osm_id"])] = d
        n_out = sum(1 for v in dist_map.values() if not v)
        if n_out:
            print(f"  districts by polygons [{cfg['key']}]: вне районов {n_out} (Пригород)", flush=True)
        return dist_map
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


def fuel_avail(stt, fuel, now_set):
    """Марка в наличии: статус «есть», и марка либо прямо указана в отметке,
    либо марки не перечислены вовсе (общая отметка «есть» = весь ассортимент карточки)."""
    return stt == "yes" and (not now_set or has_fuel(fuel, now_set))


def carries(s, fuel, now_set):
    return fuel in catalog_fuels(s) or has_fuel(fuel, now_set)


def net_of(s):
    b = s.get("brand") or s.get("name") or ""
    return b if b in NETWORKS else "Прочие"


def fetch_card(oid):
    """Карточка АЗС /api/comments/<osm_id> — самый свежий статус (тот, что
    виден на сайте gdebenz), конфликт и данные уверенности.
    Сбой по отдельной АЗС не роняет сборку."""
    try:
        d = get(f"{BASE}/api/comments/{oid}")
        # уверенность gdebenz в текущем статусе (та самая шкала «Уверенность 85%»
        # на сайте): база + число свежих меток + метки времени последней отметки
        # и последнего подтверждения; % считает фронт (затухание по возрасту)
        conf = None
        cb = d.get("confidenceBase")
        if isinstance(cb, (int, float)) and cb > 0:
            conf = {"cb": round(float(cb), 4),
                    "n": int(d.get("confirmationsFresh") or 0)}
            for src, dst in (("updated", "u"), ("updatedSupport", "s")):
                try:
                    dt = datetime.strptime(str(d.get(src) or "")[:19], "%Y-%m-%d %H:%M:%S")
                    conf[dst] = dt.replace(tzinfo=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                except ValueError:
                    pass
        fc = d.get("freshConflict")
        fconf = None
        if isinstance(fc, dict) and fc.get("status"):
            fconf = {"s": str(fc["status"]), "m": int(fc.get("ageMin") or 0)}
        return {
            "status": str(d.get("status") or ""),
            "fuels": norm_fuels(d.get("fuelsNow")),
            "conflict": bool(fconf),
            "fconf": fconf,
            "conf": conf,
        }
    except Exception:
        return None


def fetch_recent_fuels(oid):
    """Марки топлива из ленты отметок /api/comments/<oid>/recent — для станций
    «есть»/«очередь», у которых перечень марок пуст И в списке, И в карточке
    (fuelsNow агрегируется не из всех отметок: отметка «есть · ДТ» оставляет
    fuelsNow пустым). Без этого фронт по fallback'у рисует весь каталог как
    доступный, хотя водители указывали конкретные марки. Берём самую свежую
    отметку «есть»/«очередь» с перечнем марок не старше 48 ч.
    detail вида «92, ДТ · Очередь до 15 мин» — марки до «·»."""
    try:
        d = get(f"{BASE}/api/comments/{oid}/recent?limit=12")
        items = d if isinstance(d, list) else (d.get("items") or d.get("comments") or [])
        now = datetime.now(timezone.utc)
        for c in items:  # лента от новых к старым
            if str(c.get("status")) not in ("yes", "queue"):
                continue
            fuels = [f for f in FUELS
                     if f in norm_fuels(str(c.get("detail") or "").split("·")[0])]
            if not fuels:
                continue
            try:
                dt = datetime.strptime(str(c.get("created_at") or "")[:19],
                                       "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
                if (now - dt).total_seconds() > 48 * 3600:
                    continue
            except ValueError:
                pass
            return fuels
        return None
    except Exception:
        return None


def fetch_chat(oid, tz_city):
    """Последние 2 текстовых комментария водителей (вкладка «Комментарии»
    в карточке АЗС) — живые реплики («Только дизель», «Всё есть, но очередь»).
    Время API — UTC, переводим в пояс города."""
    try:
        req = urllib.request.Request(
            f"https://api.gdebenz.ru/api/chats/{oid}?limit=2",
            headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
        d = json.load(urllib.request.urlopen(req, timeout=20))
        out = []
        for c in (d.get("comments") or [])[:2]:
            txt = " ".join((c.get("body") or "").split())[:140]
            if not txt:
                continue
            who = (c.get("author_name") or "").strip()
            if who:
                txt = f"{who}: {txt}"
            raw = (c.get("created_at") or "")
            try:
                dt = datetime.strptime(raw[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc).astimezone(tz_city)
                lbl = dt.strftime("%d.%m %H:%M")
            except ValueError:
                lbl = ""
            out.append({"d": txt, "t": lbl, "_u": raw})
        return out
    except Exception:
        return []


def nearby_points(cfg):
    """Центры ячеек сетки поверх bbox для /api/nearby (радиус у API жёстко
    ~15 км; сторона ячейки ≤ 19 км, полудиагональ ≤ 13,5 км < 15)."""
    lat1, lon1, lat2, lon2 = cfg["bbox"]
    km_lat = (lat2 - lat1) * 111
    km_lon = (lon2 - lon1) * 111 * math.cos(math.radians((lat1 + lat2) / 2))
    nx = max(1, math.ceil(km_lon / 19))
    ny = max(1, math.ceil(km_lat / 19))
    return [(lat1 + (lat2 - lat1) * (iy + 0.5) / ny,
             lon1 + (lon2 - lon1) * (ix + 0.5) / nx)
            for iy in range(ny) for ix in range(nx)]


def prepare_city(cfg, stations, live):
    """Фаза обработки без сети: фильтры, индексы, сети/районы, цены,
    stations_out и список кандидатов. На входе — уже скачанные
    /api/stations и /api/city/live."""
    stations = filter_by_bounds(cfg, stations)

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
            if fuel_avail(stt, fuel, now):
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
        sidx = round(sum(W[k] * sc[k] for k in marked_statuses) / len(m) * 100, 1) if m else None
        fuel_cells = {}
        for fuel in FUELS:
            fb = fa = 0
            for s in m:
                now = norm_fuels(s.get("fuels_now"))
                if not carries(s, fuel, now):
                    continue
                fb += 1
                if fuel_avail(str(s.get("status")), fuel, now):
                    fa += 1
            if fb:
                fuel_cells[fuel] = {"avail": fa, "base": fb, "index": round(fa / fb * 100, 1)}
        fb_sum = sum(c["base"] for c in fuel_cells.values())
        # большая цифра сети = сводная доступность марок; если по маркам данных нет — статусный индекс
        nidx = (round(sum(c["avail"] for c in fuel_cells.values()) / fb_sum * 100, 1)
                if fb_sum else sidx)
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
        sidx = round(sum(W[k] * sc[k] for k in marked_statuses) / len(m) * 100, 1) if m else None
        fuel_cells = {}
        for fuel in FUELS:
            fb = fa = 0
            for s in m:
                now = norm_fuels(s.get("fuels_now"))
                if not carries(s, fuel, now):
                    continue
                fb += 1
                if fuel_avail(str(s.get("status")), fuel, now):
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
            nsidx = round(sum(W[k] * nsc[k] for k in marked_statuses) / len(gm) * 100, 1)
            nfuels = {}
            for fuel in FUELS:
                fb = fa = 0
                for s in gm:
                    now = norm_fuels(s.get("fuels_now"))
                    if not carries(s, fuel, now):
                        continue
                    fb += 1
                    if fuel_avail(str(s.get("status")), fuel, now):
                        fa += 1
                if fb:
                    nfuels[fuel] = {"avail": fa, "base": fb, "index": round(fa / fb * 100, 1)}
            gtotal = sum(1 for s in grp if net_of(s) == net)
            nfb = sum(c["base"] for c in nfuels.values())
            nidx = (round(sum(c["avail"] for c in nfuels.values()) / nfb * 100, 1)
                    if nfb else nsidx)
            net_cells[net] = {"marked": len(gm), "total": gtotal, "avail": nsc["yes"],
                              "index": nidx, "fuels": nfuels}
        fb_sum = sum(c["base"] for c in fuel_cells.values())
        didx = (round(sum(c["avail"] for c in fuel_cells.values()) / fb_sum * 100, 1)
                if fb_sum else sidx)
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

    # Детали по АЗС для разворота адресов на странице
    # (хранятся только в самом свежем снимке, из истории вычищаются при сохранении)
    stations_out = []
    for s in stations:
        now = norm_fuels(s.get("fuels_now"))
        cat = catalog_fuels(s)
        stt = str(s.get("status"))
        pr = {}
        for f, pd in (s.get("prices_now") or {}).items():
            fn = "ДТ" if str(f).lower() == "dt" else ("95" if str(f) in ("95", "95+") else str(f))
            if isinstance(pd, dict) and pd.get("p") and fn in FUELS:
                pr[fn] = [pd["p"], (pd.get("t") or "")[:10]]
        stations_out.append({
            "oid": str(s["osm_id"]),
            "net": net_of(s),
            "dist": (dist_map.get(str(s["osm_id"])) or "Пригород") if cfg["districts"] else None,
            "addr": s.get("addr") or s.get("name") or "АЗС",
            "real_addr": bool(s.get("addr")),
            "pos": [round(float(s["lat"]), 5), round(float(s["lon"]), 5)] if s.get("lat") and s.get("lon") else None,
            "status": stt if stt in marked_statuses else "",
            "fuels": [f for f in FUELS if f in now],
            "catalog": [f for f in FUELS if f in cat],
            "prices": pr,
            "comments": [],
            # «спорно»: отметки водителей противоречат друг другу
            # (в /api/stations поле conflict = конфликтующий статус или None;
            # сохраняем сам статус — фронт показывает «свежая отметка: НЕТ»)
            "conflict": bool(s.get("conflict")),
            "fconf": {"s": str(s["conflict"])} if s.get("conflict") else None,
        })
        # вне городской черты (полигон OSM): в таблице остаётся,
        # но фронт не предложит её в окне «Заправиться»
        if s.get("lat") and s.get("lon") and not in_city_bounds(cfg, float(s["lat"]), float(s["lon"])):
            stations_out[-1]["oob"] = True
    n_oob = sum(1 for st in stations_out if st.get("oob"))
    if n_oob:
        print(f"  out-of-bounds [{cfg['key']}]: {n_oob} АЗС вне черты (исключены из «Заправиться»)", flush=True)
    # кандидаты в окно «Заправиться»: статус «есть»/«очередь» + есть инфа по маркам
    cands = [st for st in stations_out
             if st["status"] in ("yes", "queue") and (st["fuels"] or st["catalog"])]
    return {
        "cfg": cfg, "stations": stations, "live": live,
        "status_counts": status_counts, "marked": marked,
        "station_index": station_index, "composite": composite,
        "fuels_out": fuels_out, "nets_out": nets_out, "dists_out": dists_out,
        "prices": prices, "stations_out": stations_out, "cands": cands,
        "tz_city": timezone(timedelta(hours=cfg.get("tz", 5))),
        "nb_points": nearby_points(cfg),
    }


def apply_cards(ctx):
    """Применяем скачанные карточки/чаты кандидатов (st['_card'] уже проставлен
    главным циклом; st['comments'] — тоже).

    Карточка АЗС /api/comments/<osm_id> — самый свежий статус, тот, что видно
    на сайте gdebenz. Список /api/stations переключает статус с инерцией
    (набирается «вес» подтверждений), поэтому может отставать от карточки
    на час и больше. Если карточка расходится со списком — доверяем карточке
    (иначе покажем «есть» там, где сайт уже «нет»)."""
    cfg, stations_out, cands = ctx["cfg"], ctx["stations_out"], ctx["cands"]
    marked_statuses = ("yes", "no", "queue", "low", "limit")
    for st in cands:
        card = st.pop("_card", None)
        if card:
            if card.get("conf"):
                st["conf"] = card["conf"]
            cst = card["status"]
            if cst in marked_statuses and cst != st["status"]:
                # карточка свежее списка — выравниваемся по ней
                st["status"] = cst
                if card["fuels"]:
                    st["fuels"] = [f for f in FUELS if f in card["fuels"]]
                elif cst not in ("yes", "queue"):
                    st["fuels"] = []
                st["conflict"] = True
            if card["conflict"]:
                st["conflict"] = True
                if card.get("fconf"):
                    # карточная версия точнее bbox-овской: есть возраст отметки
                    st["fconf"] = card["fconf"]
    n_fix = sum(1 for st in stations_out if st.get("conflict"))
    n_cmts = sum(1 for st in cands if st["comments"])
    if n_cmts or n_fix:
        print(f"  comments fetched for {n_cmts} stations, conflict marks: {n_fix}", flush=True)


def apply_nearby(ctx, nb_map):
    """Проставляем conf станциям БЕЗ карточки (статусы «нет»/«мало»/не
    кандидаты) из скачанных ответов /api/nearby. Станции-кандидаты не
    трогаем — у них conf из карточки (точнее: есть confirmationsFresh
    и время последнего подтверждения)."""
    cfg, stations_out = ctx["cfg"], ctx["stations_out"]
    n_nb = 0
    for st in stations_out:
        if "conf" not in st and st["oid"] in nb_map:
            st["conf"] = nb_map[st["oid"]]
            n_nb += 1
    if n_nb:
        print(f"  nearby confidence [{cfg['key']}]: +{n_nb} АЗС (точек {len(ctx['nb_points'])})", flush=True)


def save_city(ctx):
    """Дедуп дублей, построение снимка и запись в файл истории."""
    cfg, stations, live = ctx["cfg"], ctx["stations"], ctx["live"]
    stations_out, marked = ctx["stations_out"], ctx["marked"]
    status_counts, station_index = ctx["status_counts"], ctx["station_index"]
    composite, fuels_out = ctx["composite"], ctx["fuels_out"]
    nets_out, dists_out, prices = ctx["nets_out"], ctx["dists_out"], ctx["prices"]
    # дедупликация дублей одной АЗС из OSM (node+way) по паре сеть+адрес:
    # статус предпочитаем отмеченный, марки объединяем, цены — посвежее
    merged, morder = {}, []
    for st in stations_out:
        key = (st["net"], st["addr"].strip().lower()) if st.pop("real_addr") else (st["net"], "osm:" + str(id(st)))
        if key not in merged:
            merged[key] = st
            morder.append(key)
            continue
        old = merged[key]
        if st["status"] and (not old["status"] or len(st["fuels"]) > len(old["fuels"])):
            old["status"] = st["status"]
        old["fuels"] = [f for f in FUELS if f in set(old["fuels"]) | set(st["fuels"])]
        old["catalog"] = [f for f in FUELS if f in set(old["catalog"]) | set(st["catalog"])]
        for f, pt in st["prices"].items():
            if f not in old["prices"] or (pt[1] or "") > (old["prices"][f][1] or ""):
                old["prices"][f] = pt
        if old["addr"] in ("АЗС", old["net"]) and st["addr"] not in ("АЗС", st["net"]):
            old["addr"] = st["addr"]
        if not old.get("pos") and st.get("pos"):
            old["pos"] = st["pos"]
        old["oob"] = bool(old.get("oob") and st.get("oob"))
        if not old["oob"]:
            old.pop("oob", None)
        old["conflict"] = bool(old.get("conflict") or st.get("conflict"))
        # fconf: предпочитаем вариант с возрастом отметки (из карточки)
        fc_new, fc_old = st.get("fconf"), old.get("fconf")
        if fc_new and (not fc_old or ("m" in fc_new and "m" not in fc_old)):
            old["fconf"] = fc_new
        if st.get("conf") and (not old.get("conf")
                               or st["conf"].get("cb", 0) > old["conf"].get("cb", 0)):
            old["conf"] = st["conf"]
        cm = (old.get("comments") or []) + (st.get("comments") or [])
        old["comments"] = sorted(cm, key=lambda c: c.get("_u") or "", reverse=True)[:2]
    stations_out = [merged[k] for k in morder]
    # служебные поля в снимок не выгружаем
    for st in stations_out:
        st.pop("oid", None)
        if not st.get("conflict"):
            st.pop("conflict", None)
        if not st.get("fconf"):
            st.pop("fconf", None)
        for c in st.get("comments") or []:
            c.pop("_u", None)
        if not st["comments"]:
            st.pop("comments")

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
        "stations": stations_out,
    }

    history_path = os.path.join(HERE, cfg["history"])
    hist = []
    if os.path.exists(history_path):
        hist = json.load(open(history_path, encoding="utf-8"))
    hist.append(snap)
    # хранение истории: только последние 7 суток — снимки старше удаляются
    # (долгосрочные данные остаются в git-истории коммитов, файл не разрастается)
    now_dt = datetime.now(tz)
    pruned = []
    for s in hist:
        ts = s.get("ts") or ""
        try:
            dt = datetime.strptime(ts, "%Y-%m-%dT%H:%M:%S%z")
        except ValueError:
            pruned.append(s); continue
        if now_dt - dt < timedelta(days=7):
            pruned.append(s)
    hist = pruned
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
    for s in hist[:-1]:
        s.pop("stations", None)  # адреса держим только в последнем снимке
    json.dump(hist, open(history_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"OK snapshot {snap['ts']} [{cfg['key']}] | stations={len(stations)} marked={marked} "
          f"station_idx={station_index} composite={composite} | history: {len(hist)}")


def main():
    from concurrent.futures import ThreadPoolExecutor
    failed = []
    # Один общий пул на ВСЕ сетевые фазы всех городов: суммарный параллелизм
    # остаётся 5 (не наращиваем — gdebenz чужой бесплатный сервис), но слоты
    # не простаивают в паузах между городами. С раннеров GitHub (США→РФ)
    # каждый запрос стоит ~0,5–1 c RTT, поэтому это главный фактор времени.
    ex = ThreadPoolExecutor(max_workers=5)

    # ── фаза 1: базовые данные всех городов (станции + live), 52 запроса ──
    basics = {}
    futs = {}
    for cfg in CITIES:
        bb = cfg["bbox"]
        futs[ex.submit(get, f"{BASE}/api/stations?lat1={bb[0]}&lon1={bb[1]}&lat2={bb[2]}&lon2={bb[3]}")] = (cfg, "stations")
        futs[ex.submit(get, f"{BASE}/api/city/live?lat={cfg['lat']}&lon={cfg['lon']}&deg=0.35")] = (cfg, "live")
    for fut, (cfg, kind) in futs.items():
        try:
            basics.setdefault(cfg["key"], {})[kind] = fut.result()
        except Exception as e:
            if kind == "stations":
                print(f"FAIL {cfg['key']} ({cfg['name']}): {e}", flush=True)
                failed.append(cfg["key"])
            # live некритичен: собираем без него (как раньше)

    # ── фаза 1.5: у части станций статус «есть»/«очередь» без перечня марок
    # (fuels_now пуст; fuelsNow в карточке тоже агрегируется не из всех отметок:
    # отметка «есть · ДТ» оставляет его пустым). Добираем марки из ленты отметок
    # ДО prepare_city — иначе и строки, и все агрегаты по fallback'у считают
    # доступным весь каталог, хотя водители указывали, например, только ДТ ──
    rf_futs = {}
    for cfg in CITIES:
        if cfg["key"] in failed:
            continue
        seen = set()
        for s in (basics.get(cfg["key"]) or {}).get("stations") or []:
            oid = str(s.get("osm_id"))
            if (oid not in seen and str(s.get("status")) in ("yes", "queue")
                    and not norm_fuels(s.get("fuels_now"))):
                seen.add(oid)
                rf_futs[ex.submit(fetch_recent_fuels, oid)] = s
    n_rf = 0
    for fut, s in rf_futs.items():
        fuels = fut.result()
        if fuels:
            s["fuels_now"] = ",".join(fuels)
            n_rf += 1
    if rf_futs:
        print(f"  recent-feed fuels: марки уточнены у {n_rf} АЗС из {len(rf_futs)} без перечня", flush=True)

    # ── фаза 2: обработка без сети (индексы, сети/районы, кандидаты) ──
    ctxs = []
    for cfg in CITIES:
        if cfg["key"] in failed:
            continue
        b = basics.get(cfg["key"]) or {}
        try:
            ctxs.append(prepare_city(cfg, b["stations"], b.get("live") or {}))
        except Exception as e:
            print(f"FAIL {cfg['key']} ({cfg['name']}): {e}", flush=True)
            failed.append(cfg["key"])

    # ── фаза 3: карточки и чаты всех кандидатов всех городов ──
    card_futs, chat_futs = {}, {}
    for ctx in ctxs:
        for st in ctx["cands"]:
            card_futs[ex.submit(fetch_card, st["oid"])] = st
            chat_futs[ex.submit(fetch_chat, st["oid"], ctx["tz_city"])] = st
    for fut, st in card_futs.items():
        st["_card"] = fut.result()
    for fut, st in chat_futs.items():
        st["comments"] = fut.result() or []
    for ctx in ctxs:
        apply_cards(ctx)

    # ── фаза 4: nearby-сетка всех городов (уверенность без карточки) ──
    nb_futs = {}
    for ctx in ctxs:
        for clat, clon in ctx["nb_points"]:
            nb_futs[ex.submit(get, f"{BASE}/api/nearby?lat={clat:.5f}&lon={clon:.5f}&radius=15")] = ctx
    nb_maps = {id(ctx): {} for ctx in ctxs}
    for fut, ctx in nb_futs.items():
        try:
            d = fut.result()
        except Exception:
            continue
        for s in (d.get("stations") or []):
            cb = s.get("confidence_base")
            if not isinstance(cb, (int, float)) or cb <= 0:
                continue
            try:
                dt = datetime.strptime(str(s.get("last_at") or "")[:19], "%Y-%m-%d %H:%M:%S")
            except ValueError:
                continue
            nb_maps[id(ctx)][str(s.get("osm_id"))] = {
                "cb": round(float(cb), 4),
                "n": 0,  # у nearby нет разбивки «меток за 8 ч»
                "u": dt.replace(tzinfo=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
    for ctx in ctxs:
        apply_nearby(ctx, nb_maps[id(ctx)])

    # ── фаза 5: дедуп, снимки, запись историй ──
    for ctx in ctxs:
        cfg = ctx["cfg"]
        try:
            save_city(ctx)
        except Exception as e:
            print(f"FAIL {cfg['key']} ({cfg['name']}): {e}", flush=True)
            failed.append(cfg["key"])
    ex.shutdown()
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
