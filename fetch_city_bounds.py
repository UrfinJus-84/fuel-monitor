#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Разовая выгрузка границ городов из OpenStreetMap (Nominatim) в city_bounds.json.

Используется collect.py для фильтрации АЗС по городской черте (флаг
"bounds_filter": true у города в cities.json). Запускать вручную при добавлении
нового города или если границы устарели:

    python3 fetch_city_bounds.py

В файле: {key: [ [[lat, lon], ...], ... ]} — список внешних колец полигона
города (дырки-эксклавы игнорируем, для фильтрации АЗС они не важны)."""

import json, os, time, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))

# key города из cities.json → объект OSM с границей собственно города
# (не городского округа: округ накрывает прилегающие сёла)
OSM_IDS = {
    "ekb": "R6564910",               # Екатеринбург (city)
    "krasnoufimsk": "R5820648",      # Красноуфимск (town)
    "verkhnyaya_pyshma": "R1297899",   # гор. округ Верхняя Пышма (город + Балтым и посёлки округа)
    "novosibirsk": "R366544",        # Новосибирск (city; R1751445 — это гор. округ)
    "novokuznetsk": "R1437127",      # Новокузнецк (city)
    "chelyabinsk": "R4442556",       # Челябинск (city)
    "perm": "R3437213",              # Пермь (city)
    "tyumen": "R2049854",            # Тюмень (city)
    "nizhny_tagil": "R1555410",      # Нижний Тагил (city)
    "magnitogorsk": "R10185071",     # Магнитогорск (town)
    "surgut": "R1761435",            # гор. округ Сургут (отдельной city-границы в OSM нет)
    "kurgan": "R4676636",            # Курган (city)
    "nizhnevartovsk": "W32080632",   # Нижневартовск (city)
    "ufa": "R1549169",               # Уфа (city)
    "kazan": "R3437391",             # Казань (city)
    "nizhny_novgorod": "R1752948",   # Нижний Новгород (city)
    "tomsk": "R7261645",             # Томск (city)
    "kemerovo": "R1312868",          # Кемерово (city)
    "izhevsk": "R1670935",           # Ижевск (city)
    "tobolsk": "R3348770",           # Тобольск (city)
    "omsk": "R3442814",              # Омск (city; R1558108 — это гор. округ)
    "barnaul": "R1550512",           # Барнаул (city)
    "irkutsk": "R1430614",           # Иркутск (city)
    "biysk": "R1437129",             # Бийск (city)
    "abakan": "R2168517",            # Абакан (city)
    "krasnoyarsk": "R1430616",       # Красноярск (city)
}

TOL = 0.0005  # допуск упрощения, градусы (~50 м) — точности хватает с запасом


def simplify(ring):
    """Дуглас–Пекер (итеративно): ring — [[lat, lon], ...]."""
    if len(ring) < 4:
        return ring
    keep = [False] * len(ring)
    keep[0] = keep[-1] = True
    stack = [(0, len(ring) - 1)]
    while stack:
        a, b = stack.pop()
        if b - a < 2:
            continue
        ax, ay = ring[a][1], ring[a][0]
        bx, by = ring[b][1], ring[b][0]
        dx, dy = bx - ax, by - ay
        denom = (dx * dx + dy * dy) ** 0.5 or 1e-12
        maxd, idx = -1.0, -1
        for i in range(a + 1, b):
            px, py = ring[i][1], ring[i][0]
            d = abs(dy * px - dx * py + bx * ay - by * ax) / denom
            if d > maxd:
                maxd, idx = d, i
        if maxd > TOL:
            keep[idx] = True
            stack.append((a, idx))
            stack.append((idx, b))
    return [p for p, k in zip(ring, keep) if k]


def fetch(key, osm_id):
    url = ("https://nominatim.openstreetmap.org/lookup?"
           + urllib.parse.urlencode({"osm_ids": osm_id, "format": "jsonv2",
                                     "polygon_geojson": 1}))
    req = urllib.request.Request(url, headers={"User-Agent": "fuel-monitor/1.0"})
    data = json.load(urllib.request.urlopen(req, timeout=60))
    if not data:
        raise SystemExit(f"{key}: Nominatim не нашёл {osm_id}")
    gj = data[0].get("geojson") or {}
    polys = gj.get("coordinates") or []
    if gj.get("type") == "Polygon":
        polys = [polys]
    rings = []
    for poly in polys:                      # poly[0] — внешнее кольцо
        ring = [[round(lat, 5), round(lon, 5)] for lon, lat in poly[0]]
        if len(ring) > 1 and ring[0] == ring[-1]:
            ring = ring[:-1]                # замкнутое кольцо: дубль мешает Дугласу–Пекеру
        ring = simplify(ring)
        rings.append(ring)
    n_raw = sum(len(p[0]) for p in polys)
    n_out = sum(len(r) for r in rings)
    print(f"{key}: {osm_id} — колец {len(rings)}, точек {n_raw} -> {n_out}")
    return rings


def main():
    out = {}
    for key, osm_id in OSM_IDS.items():
        out[key] = fetch(key, osm_id)
        time.sleep(1.2)  # вежливый лимит Nominatim: 1 запрос/сек
    path = os.path.join(HERE, "city_bounds.json")
    json.dump(out, open(path, "w", encoding="utf-8"), ensure_ascii=False)
    print(f"saved: {path}")


if __name__ == "__main__":
    main()
