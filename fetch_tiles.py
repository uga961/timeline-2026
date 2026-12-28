#!/usr/bin/env python3
"""
fetch_tiles.py
Downloads ONLY broad rectangular map regions (zero user coordinates sent!) from:
  1. NASA GIBS Blue Marble 500m (BlueMarble_ShadedRelief_Bathymetry)
  2. EOX Sentinel-2 cloudless 2016 (s2cloudless_3857)
Saves tiles locally under _work/tiles/bm/{z}/{x}/{y}.jpg and _work/tiles/s2/{z}/{x}/{y}.jpg
"""

import math
import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
import requests

ROOT = os.path.dirname(os.path.abspath(__file__))
BM_DIR = os.path.join(ROOT, "_work", "tiles", "bm")
S2_DIR = os.path.join(ROOT, "_work", "tiles", "s2")

BM_URL = "https://gibs.earthdata.nasa.gov/wmts/epsg3857/best/BlueMarble_ShadedRelief_Bathymetry/default/GoogleMapsCompatible_Level8/{z}/{y}/{x}.jpg"
S2_URL = "https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless_3857/default/g/{z}/{y}/{x}.jpg"


def deg2tile(lat, lon, z):
    n = 1 << z
    x = int((lon + 180.0) / 360.0 * n)
    lat_rad = math.radians(max(-85.0511, min(85.0511, lat)))
    y = int((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n)
    return max(0, min(n - 1, x)), max(0, min(n - 1, y))


def box_tiles(lat_min, lat_max, lon_min, lon_max, z):
    x0, y0 = deg2tile(lat_max, lon_min, z)
    x1, y1 = deg2tile(lat_min, lon_max, z)
    tiles = []
    for x in range(x0, x1 + 1):
        for y in range(y0, y1 + 1):
            tiles.append((z, x, y))
    return tiles


def build_jobs():
    bm_jobs = set()
    # Wide South Asia / Indian Ocean context for NASA Blue Marble
    for z in (4, 5):
        bm_jobs.update(box_tiles(-5.0, 42.0, 58.0, 102.0, z))
    bm_jobs.update(box_tiles(4.0, 36.0, 66.0, 94.0, 6))
    bm_jobs.update(box_tiles(7.0, 32.0, 71.0, 90.0, 7))

    s2_jobs = set()
    # Broad rectangle covering all of peninsular, central, eastern & northern India
    s2_jobs.update(box_tiles(6.0, 33.0, 71.0, 89.0, 7))
    s2_jobs.update(box_tiles(10.0, 30.0, 74.5, 86.5, 8))
    # Broad regional close-up rectangles (whole-degree boxes)
    s2_jobs.update(box_tiles(11.5, 15.0, 77.0, 81.5, 9))  # South India / TN / BLR / Tirupati
    s2_jobs.update(box_tiles(16.0, 21.0, 80.5, 85.0, 9))  # East Coast AP / Odisha / Bastar
    s2_jobs.update(box_tiles(25.5, 28.5, 76.5, 79.5, 9))  # Upper Chambal / Agra region
    # z10 broad rectangles for crispest close-up zoom on short regional trips
    s2_jobs.update(box_tiles(17.2, 19.6, 81.5, 84.4, 10))  # North AP / Srikakulam / Rayagada / Jagdalpur
    s2_jobs.update(box_tiles(12.5, 14.0, 79.0, 80.7, 10))  # Chennai - Tirupati corridor

    return sorted(bm_jobs), sorted(s2_jobs)


def fetch_one(kind, z, x, y, session):
    base_dir = BM_DIR if kind == "bm" else S2_DIR
    out_path = os.path.join(base_dir, str(z), str(x), f"{y}.jpg")
    if os.path.exists(out_path) and os.path.getsize(out_path) > 500:
        return "cached"
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    url = (BM_URL if kind == "bm" else S2_URL).format(z=z, x=x, y=y)
    for attempt in range(3):
        try:
            r = session.get(url, timeout=15)
            if r.status_code == 200 and len(r.content) > 400 and "image" in r.headers.get("Content-Type", ""):
                with open(out_path, "wb") as f:
                    f.write(r.content)
                return "ok"
        except Exception:
            time.sleep(0.5 * (attempt + 1))
    return f"fail:{kind}/{z}/{x}/{y}"


def main():
    bm_jobs, s2_jobs = build_jobs()
    print(f"NASA Blue Marble tiles queued: {len(bm_jobs)}")
    print(f"EOX Sentinel-2 cloudless tiles queued: {len(s2_jobs)}")

    tasks = [("bm", z, x, y) for z, x, y in bm_jobs] + [("s2", z, x, y) for z, x, y in s2_jobs]
    counts = {"ok": 0, "cached": 0, "fail": 0}
    fails = []

    with requests.Session() as session:
        session.headers.update({"User-Agent": "TravelTimeline2026/1.0"})
        with ThreadPoolExecutor(max_workers=10) as ex:
            futs = [ex.submit(fetch_one, k, z, x, y, session) for k, z, x, y in tasks]
            for i, fut in enumerate(as_completed(futs), 1):
                res = fut.result()
                if res in counts:
                    counts[res] += 1
                else:
                    counts["fail"] += 1
                    fails.append(res)
                if i % 80 == 0 or i == len(futs):
                    print(f"  Progress: {i}/{len(futs)} | ok={counts['ok']} cached={counts['cached']} fail={counts['fail']}")

    if fails:
        print("Sample failures:", fails[:10])
    print("Done.")


if __name__ == "__main__":
    main()
