#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Разовая выгрузка границ районов городов из OpenStreetMap (Nominatim)
в district_bounds.json. Используется collect.py для разбивки АЗС по районам
без внешних геокодеров (BigDataCloud/Photon): точка в полигоне — локально.

Запускать вручную при добавлении города с district_list в cities.json:

    python3 fetch_district_bounds.py

Формат: {city_key: {название района: [ [[lat, lon], ...], ... ]}}.
Поиск — по имени «<район>, <город>, Россия»; если не нашлось, пробуется
вариант «… административный округ» (Тюмень). Результат принимается только
внутри bbox города (защита от одноимённых районов в других регионах)."""

import json, os, time, urllib.parse, urllib.request

from fetch_city_bounds import simplify

HERE = os.path.dirname(os.path.abspath(__file__))


def search_poly(query):
    url = ("https://nominatim.openstreetmap.org/search?"
           + urllib.parse.urlencode({"q": query, "format": "jsonv2",
                                     "limit": 5, "polygon_geojson": 1}))
    req = urllib.request.Request(url, headers={"User-Agent": "fuel-monitor/1.0"})
    return json.load(urllib.request.urlopen(req, timeout=60))


def rings_of(item):
    gj = item.get("geojson") or {}
    if gj.get("type") not in ("Polygon", "MultiPolygon"):
        return None                      # точки/линии/пустое — не подходят
    polys = gj.get("coordinates") or []
    if gj.get("type") == "Polygon":
        polys = [polys]
    rings = []
    for poly in polys:
        if not poly or not isinstance(poly[0], (list, tuple)):
            continue
        ring = [[round(lat, 5), round(lon, 5)] for lon, lat in poly[0]]
        if len(ring) > 1 and ring[0] == ring[-1]:
            ring = ring[:-1]
        rings.append(simplify(ring))
    return rings or None


def main():
    path = os.path.join(HERE, "district_bounds.json")
    cities = json.load(open(os.path.join(HERE, "cities.json"), encoding="utf-8"))
    out = {}
    if os.path.exists(path):
        out = json.load(open(path, encoding="utf-8"))   # докачка: готовые города пропускаем
    missing = []
    for c in cities:
        dists = c.get("district_list") or []
        if not dists:
            continue
        if len((out.get(c["key"]) or {})) == len(dists):
            print(f"  {c['key']}: уже собран ({len(dists)} районов), пропуск")
            continue
        bb = c["bbox"]
        got = dict(out.get(c["key"]) or {})
        for d in dists:
            if d in got:
                continue
            queries = [f"{d}, {c['name']}, Россия"]
            if d.endswith(" район"):
                queries.append(f"{d[:-6]} административный округ, {c['name']}, Россия")
            rings = None
            for q in queries:
                try:
                    res = search_poly(q)
                except Exception as e:
                    print(f"  {c['key']} / {d}: ошибка запроса: {e}")
                    time.sleep(1.1)
                    continue
                for item in res:
                    if not item.get("geojson"):
                        continue
                    lat, lon = float(item["lat"]), float(item["lon"])
                    if not (bb[0] - 0.3 <= lat <= bb[2] + 0.3 and bb[1] - 0.3 <= lon <= bb[3] + 0.3):
                        continue
                    rings = rings_of(item)
                    if rings:
                        break
                if rings:
                    break
                time.sleep(1.1)
            if rings:
                got[d] = rings
                print(f"  {c['key']} / {d}: ок, колец {len(rings)}, точек {sum(len(r) for r in rings)}")
            else:
                missing.append((c["key"], d))
                print(f"  {c['key']} / {d}: НЕ НАЙДЕН")
            time.sleep(1.1)
        if got:
            out[c["key"]] = got
            json.dump(out, open(path, "w", encoding="utf-8"), ensure_ascii=False)
    json.dump(out, open(path, "w", encoding="utf-8"), ensure_ascii=False)
    print(f"saved: {path}; городов: {len(out)}, районов: {sum(len(v) for v in out.values())}")
    if missing:
        print("не найдены:", missing)


if __name__ == "__main__":
    main()
