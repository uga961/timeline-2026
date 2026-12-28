#!/usr/bin/env python3
"""
build_timeline_v2.py
Builds v2/trips_data_v2.json from Timeline-2026.json STRICTLY OFFLINE.
Enhancements over build_timeline.py:
  - Removes the 50 km trip barrier: includes all inter-city / regional journeys,
    excluding only intra-city Chennai trips and same-village hops.
  - Spotlights requested close-up journeys as dedicated chapters:
      * Agra - Fatehpur Sikri (Jan 12)
      * Tirupati - Tirumala ghat hills (Jun 10-11)
      * Naguru - Veeraghattam (regional short trip)
      * Parvathipuram - Rayagada (Jul 19, close zoom)
      * Jagdalpur Waterfalls Circuit (Aug 11: Tamda Ghumar, Mendri Ghumar,
        Chitrakote Falls, Tirathgarh Falls)
      * Naguru - Parvathipuram frequent corridor spotlight (with 2026 trip count)
  - Preserves exact per-leg transport modes: FLIGHT, IN_TRAIN, IN_BUS,
    IN_PASSENGER_VEHICLE (Car), MOTORCYCLING (Bike)
  - Computes rich, strictly factual 2026 end-summary stats:
      * Total km, travel hours, trips, states, cities/towns, unique places (placeIds),
        overnight stays away, walking km, mode breakdown, longest trip, etc.
      * Honestly notes that offline Timeline JSON lacks hotel/restaurant category labels
        (does NOT fabricate hotel or restaurant counts).
"""

import bisect
import json
import math
import os
from collections import Counter, defaultdict
from datetime import datetime, timedelta

V2_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(V2_DIR)
INPUT_JSON = os.path.join(ROOT, "Timeline-2026.json")
GEONAMES_IN = os.path.join(ROOT, "_work", "geo", "IN.txt")
ADMIN1_FILE = os.path.join(ROOT, "_work", "geo", "admin1CodesASCII.txt")
OUTPUT_JSON = os.path.join(V2_DIR, "trips_data_v2.json")

TRIP_PALETTE = [
    "#FF6B4A",  # Coral Red
    "#00E5FF",  # Electric Cyan
    "#FFD166",  # Warm Gold
    "#B388FF",  # Bright Lavender
    "#4ADE80",  # Emerald Green
    "#FF5CA8",  # Vivid Rose
    "#38BDF8",  # Sky Blue
    "#FB923C",  # Tangerine
    "#A3E635",  # Lime Glow
    "#F472B6",  # Pink Quartz
    "#2DD4BF",  # Teal
    "#FACC15",  # Sunbeam Yellow
    "#818CF8",  # Periwinkle
    "#FF8A65",  # Peach Coral
    "#34D399",  # Mint
    "#C084FC",  # Orchid
]


def parse_ll(s):
    parts = s.replace("°", "").split(",")
    return float(parts[0].strip()), float(parts[1].strip())


def haversine(lat1, lon1, lat2, lon2):
    R = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.asin(math.sqrt(min(1.0, a)))


def normalize_mode(atype):
    mapping = {
        "FLYING": "FLIGHT",
        "IN_TRAIN": "TRAIN",
        "IN_BUS": "BUS",
        "IN_PASSENGER_VEHICLE": "CAR",
        "MOTORCYCLING": "BIKE",
        "IN_SUBWAY": "TRAIN",
        "CYCLING": "BIKE",
    }
    return mapping.get(atype, "CAR")


def load_geonames():
    admin1 = {}
    with open(ADMIN1_FILE, encoding="utf-8") as f:
        for line in f:
            parts = line.rstrip("\n").split("\t")
            if len(parts) >= 2 and parts[0].startswith("IN."):
                code = parts[0].split(".", 1)[1]
                name = parts[1]
                renames = {
                    "National Capital Territory of Delhi": "Delhi",
                    "Tamil Nādu": "Tamil Nadu",
                    "Telangāna": "Telangana",
                    "Odisha": "Odisha",
                    "Orissa": "Odisha",
                    "Chhattīsgarh": "Chhattisgarh",
                }
                admin1[code] = renames.get(name, name)

    grid = defaultdict(list)
    seat_codes = {"PPLC", "PPLA", "PPLA2", "PPLA3"}

    with open(GEONAMES_IN, encoding="utf-8") as f:
        for line in f:
            parts = line.rstrip("\n").split("\t")
            if len(parts) < 15:
                continue
            fclass, fcode = parts[6], parts[7]
            if fclass != "P":
                continue
            try:
                pop = int(parts[14]) if parts[14] else 0
            except ValueError:
                pop = 0
            if pop < 10000 and fcode not in seat_codes:
                continue
            name = parts[2] or parts[1]
            lat, lon = float(parts[4]), float(parts[5])
            state = admin1.get(parts[10], parts[10])
            rec = (lat, lon, name, state, pop, fcode)
            grid[(int(lat * 2), int(lon * 2))].append(rec)
    return grid


# Verified local & landmark overrides (zero GeoNames typos like "Maguru"!)
LANDMARK_OVERRIDES = [
    (18.7484, 83.5220, 3.0, "Naguru", "Andhra Pradesh"),
    (18.6875, 83.6085, 3.5, "Veeraghattam", "Andhra Pradesh"),
    (18.8060, 83.5080, 2.5, "Gijaba", "Andhra Pradesh"),
    (18.7440, 83.4050, 2.5, "Narasipuram", "Andhra Pradesh"),
    (18.7740, 83.4260, 5.5, "Parvathipuram", "Andhra Pradesh"),
    (19.1750, 83.4110, 7.0, "Rayagada", "Odisha"),
    (18.5990, 83.7610, 6.0, "Palakonda", "Andhra Pradesh"),
    (18.3960, 83.8500, 4.0, "Togaram", "Andhra Pradesh"),
    (18.3100, 83.8940, 10.0, "Srikakulam", "Andhra Pradesh"),
    (18.1110, 83.3970, 9.0, "Vizianagaram", "Andhra Pradesh"),
    (17.9550, 83.4000, 8.0, "Bheemili", "Andhra Pradesh"),
    (17.9765, 83.5048, 8.0, "Bhogapuram", "Andhra Pradesh"),
    (17.7400, 83.2700, 18.0, "Visakhapatnam", "Andhra Pradesh"),
    # Verified Bastar waterfalls (Wikipedia / Bastar Gov / GeoNames H/FLLS)
    (19.1728, 81.6290, 2.2, "Tamda Ghumar Falls", "Chhattisgarh"),
    (19.1652, 81.6634, 2.2, "Mendri Ghumar Falls", "Chhattisgarh"),
    (19.2072, 81.7001, 3.5, "Chitrakote Falls", "Chhattisgarh"),
    (18.9141, 81.8644, 3.0, "Tirathgarh Falls", "Chhattisgarh"),
    (19.0760, 82.0160, 10.0, "Jagdalpur", "Chhattisgarh"),
    (13.6810, 79.3520, 4.0, "Tirumala", "Andhra Pradesh"),
    (13.6300, 79.4230, 10.0, "Tirupati", "Andhra Pradesh"),
    (12.9300, 80.2300, 28.0, "Chennai", "Tamil Nadu"),
    (13.1986, 77.7066, 22.0, "Bengaluru", "Karnataka"),
    (27.0967, 77.6662, 10.0, "Fatehpur Sikri", "Uttar Pradesh"),
    (27.1683, 78.0507, 18.0, "Agra", "Uttar Pradesh"),
]


def reverse_geocode(lat, lon, grid, prefer_major=True):
    for ola, olo, rad, nm, st in LANDMARK_OVERRIDES:
        if haversine(lat, lon, ola, olo) <= rad:
            return nm, st

    aliases = {
        "Vishakhapatnam": "Visakhapatnam",
        "Vizag": "Visakhapatnam",
        "Vijayavada": "Vijayawada",
        "Tirupathi": "Tirupati",
        "Parvatipuram": "Parvathipuram",
        "Pārvatīpuram": "Parvathipuram",
        "Madras": "Chennai",
        "Bangalore": "Bengaluru",
        "Bangaluru": "Bengaluru",
        "Maguru": "Naguru",
        "Palkonda": "Palakonda",
        "Bheemunipatnam": "Bheemili",
        "Rajamahendravaram": "Rajahmundry",
        "Chanda": "Chandrapur",
        "Suluru": "Sullurpeta",
        "Mangalagiri": "Vijayawada",
        "Rasapudipalem": "Visakhapatnam",
        "Ballarpur": "Balharshah",
    }

    gx, gy = int(lat * 2), int(lon * 2)
    best = None
    best_score = 1e18
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            for plat, plon, name, state, pop, fcode in grid.get((gx + dx, gy + dy), ()):
                d = haversine(lat, lon, plat, plon)
                if d > 55:
                    continue
                if prefer_major:
                    weight = 1.0
                    if pop >= 1_000_000:
                        weight = 0.25
                    elif pop >= 300_000:
                        weight = 0.40
                    elif pop >= 100_000:
                        weight = 0.60
                    elif pop >= 50_000:
                        weight = 0.80
                    if fcode in ("PPLC", "PPLA"):
                        weight *= 0.6
                    score = d * weight
                else:
                    score = d
                if score < best_score:
                    best_score = score
                    best = (name, state, d)
    if best:
        return aliases.get(best[0], best[0]), best[1]
    return f"{lat:.2f}N, {lon:.2f}E", ""


def rdp_simplify(pts, eps_km=0.12):
    if len(pts) <= 2:
        return pts
    keep = [False] * len(pts)
    keep[0] = True
    keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        i0, i1 = stack.pop()
        if i1 - i0 <= 1:
            continue
        la0, lo0 = pts[i0][0], pts[i0][1]
        la1, lo1 = pts[i1][0], pts[i1][1]
        cos_lat = math.cos(math.radians((la0 + la1) / 2.0))
        dx = (lo1 - lo0) * 111.32 * cos_lat
        dy = (la1 - la0) * 110.57
        seg_len2 = dx * dx + dy * dy
        max_d = -1.0
        idx = i0
        for i in range(i0 + 1, i1):
            px = (pts[i][1] - lo0) * 111.32 * cos_lat
            py = (pts[i][0] - la0) * 110.57
            if seg_len2 < 1e-12:
                d = math.hypot(px, py)
            else:
                t = max(0.0, min(1.0, (px * dx + py * dy) / seg_len2))
                d = math.hypot(px - t * dx, py - t * dy)
            if d > max_d:
                max_d = d
                idx = i
        if max_d > eps_km:
            keep[idx] = True
            stack.append((i0, idx))
            stack.append((idx, i1))
    return [p for p, k in zip(pts, keep) if k]


def is_chennai_local(sl, el):
    return haversine(sl[0], sl[1], 12.98, 80.22) < 35 and haversine(el[0], el[1], 12.98, 80.22) < 35


def build_chapter(
    cid, title, subtitle, start_iso, end_iso, acts, get_path_between,
    grid, color, forced_stops=None, zoom_hint="auto", eps_km=0.14, badge=None,
):
    """Constructs a structured journey chapter from a slice of activity dicts."""
    legs = []
    trip_km = 0.0
    trip_hrs = 0.0
    mode_km = Counter()
    mode_hrs = Counter()
    trip_states = set()

    for a in acts:
        mode = normalize_mode(a["type"])
        dur_h = max(0.0, (a["end"] - a["start"]).total_seconds() / 3600.0)
        is_flight = mode == "FLIGHT"
        leg_km = a["dist_km"]

        if is_flight:
            sl, el = a["start_ll"], a["end_ll"]
            gc_km = haversine(sl[0], sl[1], el[0], el[1])
            dist_use = max(leg_km, gc_km) if leg_km < gc_km * 1.1 else leg_km
            legs.append({
                "type": "FLIGHT",
                "start": a["start"].isoformat(),
                "end": a["end"].isoformat(),
                "dist_km": round(dist_use, 1),
                "dur_h": round(dur_h, 2),
                "pts": [[round(sl[0], 5), round(sl[1], 5)], [round(el[0], 5), round(el[1], 5)]],
                "gap": False,
            })
            trip_km += dist_use
            trip_hrs += dur_h
            mode_km[mode] += dist_use
            mode_hrs[mode] += dur_h
        else:
            pts_raw = get_path_between(a["start"], a["end"])
            chain = [(a["start_ll"][0], a["start_ll"][1], a["start"])]
            for pt in pts_raw:
                if len(chain) == 1 and (pt[0] - a["start"]).total_seconds() < 120:
                    if haversine(a["start_ll"][0], a["start_ll"][1], pt[1], pt[2]) > 8.0:
                        continue
                if haversine(chain[-1][0], chain[-1][1], pt[1], pt[2]) < 0.03:
                    continue
                chain.append((pt[1], pt[2], pt[0]))
            if haversine(chain[-1][0], chain[-1][1], a["end_ll"][0], a["end_ll"][1]) > 0.03:
                chain.append((a["end_ll"][0], a["end_ll"][1], a["end"]))

            # Filter physically impossible single-point GPS / cell-tower detour spikes
            # (e.g., mountain ghat road teleport > 125 km/h with huge V-detour), while
            # preserving real mountain hairpins (like Araku rail loops).
            if mode in ("BUS", "CAR", "BIKE") and len(chain) >= 3:
                cleaned = [chain[0]]
                for k in range(1, len(chain) - 1):
                    prev_p = cleaned[-1]
                    cur_p = chain[k]
                    next_p = chain[k + 1]
                    d1 = haversine(prev_p[0], prev_p[1], cur_p[0], cur_p[1])
                    d2 = haversine(cur_p[0], cur_p[1], next_p[0], next_p[1])
                    dd = haversine(prev_p[0], prev_p[1], next_p[0], next_p[1])
                    dt1_h = max(1e-4, abs((cur_p[2] - prev_p[2]).total_seconds()) / 3600.0)
                    dt2_h = max(1e-4, abs((next_p[2] - cur_p[2]).total_seconds()) / 3600.0)
                    spd1, spd2 = d1 / dt1_h, d2 / dt2_h
                    if d1 > 5.0 and d2 > 5.0 and (d1 + d2) > 2.2 * max(0.5, dd) and (spd1 > 125.0 or spd2 > 125.0):
                        continue
                    cleaned.append(cur_p)
                cleaned.append(chain[-1])
                chain = cleaned

            # Split into solid vs gap if > 25 km between consecutive GPS points
            sub_segs = []
            cur_pts = [chain[0]]
            for k in range(1, len(chain)):
                d = haversine(chain[k - 1][0], chain[k - 1][1], chain[k][0], chain[k][1])
                if d > 25.0:
                    if len(cur_pts) >= 2:
                        simp = rdp_simplify(cur_pts, eps_km=eps_km)
                        sub_segs.append({"pts": [[round(p[0], 5), round(p[1], 5)] for p in simp], "gap": False})
                    sub_segs.append({
                        "pts": [
                            [round(chain[k - 1][0], 5), round(chain[k - 1][1], 5)],
                            [round(chain[k][0], 5), round(chain[k][1], 5)],
                        ],
                        "gap": True,
                    })
                    cur_pts = [chain[k]]
                else:
                    cur_pts.append(chain[k])
            if len(cur_pts) >= 2:
                simp = rdp_simplify(cur_pts, eps_km=eps_km)
                sub_segs.append({"pts": [[round(p[0], 5), round(p[1], 5)] for p in simp], "gap": False})

            path_km = 0.0
            for ss in sub_segs:
                ps = ss["pts"]
                for k in range(1, len(ps)):
                    path_km += haversine(ps[k - 1][0], ps[k - 1][1], ps[k][0], ps[k][1])
            dist_use = leg_km if leg_km > 0 else path_km

            for ss in sub_segs:
                ss_km = 0.0
                for k in range(1, len(ss["pts"])):
                    ss_km += haversine(ss["pts"][k - 1][0], ss["pts"][k - 1][1], ss["pts"][k][0], ss["pts"][k][1])
                frac = (ss_km / path_km) if path_km > 0.05 else (1.0 / len(sub_segs))
                legs.append({
                    "type": mode,
                    "start": a["start"].isoformat(),
                    "end": a["end"].isoformat(),
                    "dist_km": round(dist_use * frac, 1),
                    "dur_h": round(dur_h * frac, 2),
                    "pts": ss["pts"],
                    "gap": ss["gap"],
                })
            trip_km += dist_use
            trip_hrs += dur_h
            mode_km[mode] += dist_use
            mode_hrs[mode] += dur_h

    for lg in legs:
        step = max(1, len(lg["pts"]) // 8)
        for idx in range(0, len(lg["pts"]), step):
            _, st_nm = reverse_geocode(lg["pts"][idx][0], lg["pts"][idx][1], grid)
            if st_nm:
                trip_states.add(st_nm)
        _, st_nm = reverse_geocode(lg["pts"][-1][0], lg["pts"][-1][1], grid)
        if st_nm:
            trip_states.add(st_nm)

    if forced_stops is not None:
        stop_pins = forced_stops
    else:
        stop_pins = []
        raw_lls = [acts[0]["start_ll"]] + [a["end_ll"] for a in acts]
        min_sep = 8.0 if zoom_hint == "close" else 28.0
        for ll in raw_lls:
            nm, st_nm = reverse_geocode(ll[0], ll[1], grid)
            if any(p["name"] == nm for p in stop_pins):
                continue
            if stop_pins and haversine(stop_pins[-1]["lat"], stop_pins[-1]["lon"], ll[0], ll[1]) < min_sep:
                continue
            stop_pins.append({"name": nm, "state": st_nm, "lat": round(ll[0], 5), "lon": round(ll[1], 5)})
        # Make sure end stop is included if distinct
        end_nm, end_st = reverse_geocode(acts[-1]["end_ll"][0], acts[-1]["end_ll"][1], grid)
        if all(p["name"] != end_nm for p in stop_pins):
            stop_pins.append({"name": end_nm, "state": end_st, "lat": round(acts[-1]["end_ll"][0], 5), "lon": round(acts[-1]["end_ll"][1], 5)})

    ts = datetime.fromisoformat(start_iso)
    te = datetime.fromisoformat(end_iso)
    if ts.date() == te.date():
        date_label = ts.strftime("%-d %b %Y")
        month_label = ts.strftime("%B %Y")
    elif ts.month == te.month:
        date_label = f"{ts.day}–{te.day} {te.strftime('%b %Y')}"
        month_label = ts.strftime("%B %Y")
    else:
        date_label = f"{ts.strftime('%-d %b')} – {te.strftime('%-d %b %Y')}"
        month_label = f"{ts.strftime('%B')} – {te.strftime('%B %Y')}"

    all_lats = [p[0] for lg in legs for p in lg["pts"]]
    all_lons = [p[1] for lg in legs for p in lg["pts"]]
    modes_ordered = []
    for lg in legs:
        if lg["type"] not in modes_ordered:
            modes_ordered.append(lg["type"])
    primary_mode = mode_km.most_common(1)[0][0]

    return {
        "id": cid,
        "title": title,
        "subtitle": subtitle,
        "badge": badge,
        "date_label": date_label,
        "month_label": month_label,
        "start": ts.isoformat(),
        "end": te.isoformat(),
        "dist_km": round(trip_km, 1),
        "dur_h": round(trip_hrs, 2),
        "color": color,
        "primary_mode": primary_mode,
        "modes": modes_ordered,
        "mode_km": {k: round(v, 1) for k, v in mode_km.items()},
        "has_flight": "FLIGHT" in modes_ordered,
        "has_gap": any(lg["gap"] for lg in legs),
        "zoom_hint": zoom_hint,
        "states": sorted(trip_states),
        "stops": stop_pins,
        "bbox": {
            "min_lat": round(min(all_lats), 5),
            "max_lat": round(max(all_lats), 5),
            "min_lon": round(min(all_lons), 5),
            "max_lon": round(max(all_lons), 5),
        },
        "legs": legs,
    }


def main():
    print("Loading GeoNames India offline gazetteer...")
    grid = load_geonames()
    print("Loading Timeline-2026.json locally...")
    with open(INPUT_JSON, encoding="utf-8") as f:
        data = json.load(f)
    segs = data.get("semanticSegments", [])

    # --- Clean timelinePath points for 2026 ---
    all_path_pts = []
    for s in segs:
        if "timelinePath" not in s:
            continue
        for pt in s["timelinePath"]:
            t = datetime.fromisoformat(pt["time"])
            if t.year != 2026:
                continue
            la, lo = parse_ll(pt["point"])
            all_path_pts.append((t, la, lo))
    all_path_pts.sort(key=lambda x: x[0])

    tp_dedup = []
    for p in all_path_pts:
        if tp_dedup:
            prev = tp_dedup[-1]
            dt = (p[0] - prev[0]).total_seconds()
            d = haversine(prev[1], prev[2], p[1], p[2])
            if dt == 0:
                continue
        tp_dedup.append(p)

    # Spike removal
    tp_clean = []
    n = len(tp_dedup)
    for i in range(n):
        if 0 < i < n - 1:
            a, b, c = tp_dedup[i - 1], tp_dedup[i], tp_dedup[i + 1]
            d1 = haversine(a[1], a[2], b[1], b[2])
            d2 = haversine(b[1], b[2], c[1], c[2])
            d3 = haversine(a[1], a[2], c[1], c[2])
            dt1 = (b[0] - a[0]).total_seconds()
            dt2 = (c[0] - b[0]).total_seconds()
            if d1 > 3.0 and d2 > 3.0 and d3 < 0.35 * min(d1, d2) and (dt1 < 1800 or dt2 < 1800):
                continue
        tp_clean.append(tp_dedup[i])

    flights = []
    acts = []
    for s in segs:
        if "activity" not in s:
            continue
        st = datetime.fromisoformat(s["startTime"])
        et = datetime.fromisoformat(s["endTime"])
        if st.year != 2026:
            continue
        a = s["activity"]
        atype = a.get("topCandidate", {}).get("type", "UNKNOWN")
        dist_km = (a.get("distanceMeters", 0) or 0) / 1000.0
        sl = parse_ll(a["start"]["latLng"])
        el = parse_ll(a["end"]["latLng"])
        rec = {"start": st, "end": et, "type": atype, "dist_km": dist_km, "start_ll": sl, "end_ll": el}
        acts.append(rec)
        if atype == "FLYING":
            flights.append(rec)
    acts.sort(key=lambda x: x["start"])

    def in_flight(t):
        return any((fl["start"] - timedelta(minutes=15)) <= t <= (fl["end"] + timedelta(minutes=15)) for fl in flights)

    tp_final = []
    for p in tp_clean:
        if tp_final:
            prev = tp_final[-1]
            dt = (p[0] - prev[0]).total_seconds()
            d = haversine(prev[1], prev[2], p[1], p[2])
            if dt > 0 and d > 5.0 and not in_flight(p[0]) and not in_flight(prev[0]):
                if d / (dt / 3600.0) > 1100:
                    continue
        tp_final.append(p)

    tp_times = [p[0] for p in tp_final]

    def get_path_between(st, et):
        i0 = bisect.bisect_left(tp_times, st)
        i1 = bisect.bisect_right(tp_times, et)
        return tp_final[i0:i1]

    def slice_acts(t0_str, t1_str, include_walk=False, min_km=0.5):
        t0 = datetime.fromisoformat(t0_str)
        t1 = datetime.fromisoformat(t1_str)
        out = []
        for a in acts:
            if a["start"] >= t0 and a["start"] <= t1:
                if not include_walk and a["type"] in ("WALKING", "RUNNING", "CYCLING"):
                    continue
                if a["dist_km"] < min_km and a["type"] != "FLYING":
                    continue
                out.append(a)
        return out

    # Count frequent regional corridors across ALL 2026 non-Chennai activities
    pvp_naguru_cnt = 0
    veeraghattam_cnt = 0
    for a in acts:
        if a["type"] in ("WALKING", "RUNNING", "CYCLING"):
            continue
        n1, _ = reverse_geocode(*a["start_ll"], grid)
        n2, _ = reverse_geocode(*a["end_ll"], grid)
        pair = {n1, n2}
        if pair == {"Naguru", "Parvathipuram"}:
            pvp_naguru_cnt += 1
        elif pair == {"Naguru", "Veeraghattam"}:
            veeraghattam_cnt += 1

    # --- Curated detailed 2026 chapters (NO 50km barrier; excludes intra-city Chennai!) ---
    # Each entry: (title, subtitle, t0, t1, zoom_hint, eps_km, badge, forced_stops_fn_or_None)
    chapter_specs = [
        (
            "Naguru – Chennai", "East Coast Road Trip",
            "2026-01-02T10:00:00+05:30", "2026-01-03T08:30:00+05:30",
            "wide", 0.35, None,
            [
                {"name": "Naguru", "state": "Andhra Pradesh", "lat": 18.7484, "lon": 83.5220},
                {"name": "Visakhapatnam", "state": "Andhra Pradesh", "lat": 17.7250, "lon": 83.3070},
                {"name": "Rajahmundry", "state": "Andhra Pradesh", "lat": 17.0260, "lon": 81.8070},
                {"name": "Chennai", "state": "Tamil Nadu", "lat": 13.0700, "lon": 80.2050},
            ],
        ),
        (
            "Chennai – Agra", "Flight via Bengaluru",
            "2026-01-11T08:00:00+05:30", "2026-01-11T18:30:00+05:30",
            "wide", 0.35, None,
            [
                {"name": "Chennai", "state": "Tamil Nadu", "lat": 12.985, "lon": 80.167},
                {"name": "Bengaluru", "state": "Karnataka", "lat": 13.201, "lon": 77.709},
                {"name": "Agra", "state": "Uttar Pradesh", "lat": 27.169, "lon": 78.051},
            ],
        ),
        (
            "Agra – Fatehpur Sikri", "Day Excursion by Car",
            "2026-01-12T13:10:00+05:30", "2026-01-12T18:05:00+05:30",
            "close", 0.08, "Regional Zoom",
            [
                {"name": "Agra", "state": "Uttar Pradesh", "lat": 27.1683, "lon": 78.0507},
                {"name": "Fatehpur Sikri", "state": "Uttar Pradesh", "lat": 27.0967, "lon": 77.6662},
            ],
        ),
        (
            "Agra – Chennai", "Cross-India Train Journey",
            "2026-01-14T14:00:00+05:30", "2026-01-16T06:00:00+05:30",
            "wide", 0.35, None,
            [
                {"name": "Agra", "state": "Uttar Pradesh", "lat": 27.157, "lon": 77.990},
                {"name": "Jhansi", "state": "Uttar Pradesh", "lat": 25.445, "lon": 78.555},
                {"name": "Nagpur", "state": "Maharashtra", "lat": 21.152, "lon": 79.088},
                {"name": "Warangal", "state": "Telangana", "lat": 17.973, "lon": 79.606},
                {"name": "Chennai", "state": "Tamil Nadu", "lat": 13.094, "lon": 80.273},
            ],
        ),
        (
            "Chennai – Agra", "Flight via Bengaluru",
            "2026-05-23T09:45:00+05:30", "2026-05-23T16:15:00+05:30",
            "wide", 0.35, None,
            [
                {"name": "Chennai", "state": "Tamil Nadu", "lat": 12.986, "lon": 80.166},
                {"name": "Bengaluru", "state": "Karnataka", "lat": 13.203, "lon": 77.713},
                {"name": "Agra", "state": "Uttar Pradesh", "lat": 27.168, "lon": 78.052},
            ],
        ),
        (
            "Agra – Chennai", "Return Flight via Bengaluru",
            "2026-05-26T12:40:00+05:30", "2026-05-26T23:30:00+05:30",
            "wide", 0.35, None,
            [
                {"name": "Agra", "state": "Uttar Pradesh", "lat": 27.162, "lon": 77.971},
                {"name": "Bengaluru", "state": "Karnataka", "lat": 13.202, "lon": 77.708},
                {"name": "Chennai", "state": "Tamil Nadu", "lat": 12.985, "lon": 80.165},
            ],
        ),
        (
            "Chennai – Tirupati", "Overnight Drive",
            "2026-06-09T22:20:00+05:30", "2026-06-10T03:00:00+05:30",
            "regional", 0.16, None,
            [
                {"name": "Chennai", "state": "Tamil Nadu", "lat": 13.071, "lon": 80.203},
                {"name": "Tirupati", "state": "Andhra Pradesh", "lat": 13.629, "lon": 79.428},
            ],
        ),
        (
            "Tirupati – Tirumala", "Ghat Road Bus & Return",
            "2026-06-10T14:00:00+05:30", "2026-06-11T19:00:00+05:30",
            "ultra", 0.04, "Close-Up Hills",
            [
                {"name": "Tirupati", "state": "Andhra Pradesh", "lat": 13.647, "lon": 79.402},
                {"name": "Tirumala", "state": "Andhra Pradesh", "lat": 13.679, "lon": 79.353},
            ],
        ),
        (
            "Tirupati – Chennai", "Return Bus Journey",
            "2026-06-11T20:00:00+05:30", "2026-06-12T01:00:00+05:30",
            "regional", 0.16, None,
            [
                {"name": "Tirupati", "state": "Andhra Pradesh", "lat": 13.629, "lon": 79.426},
                {"name": "Chennai", "state": "Tamil Nadu", "lat": 12.898, "lon": 80.228},
            ],
        ),
        (
            "Chennai – Naguru", "Bus, Car, Train & Bike",
            "2026-06-29T17:50:00+05:30", "2026-06-30T14:30:00+05:30",
            "wide", 0.30, None,
            [
                {"name": "Chennai", "state": "Tamil Nadu", "lat": 13.069, "lon": 80.198},
                {"name": "Nellore", "state": "Andhra Pradesh", "lat": 14.451, "lon": 79.989},
                {"name": "Rajahmundry", "state": "Andhra Pradesh", "lat": 17.114, "lon": 81.924},
                {"name": "Visakhapatnam", "state": "Andhra Pradesh", "lat": 17.745, "lon": 83.221},
                {"name": "Parvathipuram", "state": "Andhra Pradesh", "lat": 18.772, "lon": 83.428},
                {"name": "Naguru", "state": "Andhra Pradesh", "lat": 18.748, "lon": 83.522},
            ],
        ),
        (
            "Naguru – Srikakulam", "via Palakonda & Togaram",
            "2026-07-02T07:30:00+05:30", "2026-07-03T12:30:00+05:30",
            "close", 0.10, "Regional Zoom",
            [
                {"name": "Naguru", "state": "Andhra Pradesh", "lat": 18.748, "lon": 83.522},
                {"name": "Palakonda", "state": "Andhra Pradesh", "lat": 18.599, "lon": 83.761},
                {"name": "Srikakulam", "state": "Andhra Pradesh", "lat": 18.310, "lon": 83.894},
                {"name": "Togaram", "state": "Andhra Pradesh", "lat": 18.396, "lon": 83.850},
            ],
        ),
        (
            "Naguru – Veeraghattam", "Regional Car Trip",
            "2026-07-07T16:50:00+05:30", "2026-07-08T18:20:00+05:30",
            "ultra", 0.04, f"{veeraghattam_cnt} legs in 2026",
            [
                {"name": "Naguru", "state": "Andhra Pradesh", "lat": 18.748, "lon": 83.522},
                {"name": "Veeraghattam", "state": "Andhra Pradesh", "lat": 18.687, "lon": 83.609},
            ],
        ),
        (
            "Naguru – Visakhapatnam", "Train, Bus & Car Day Trip",
            "2026-07-15T05:50:00+05:30", "2026-07-15T23:00:00+05:30",
            "regional", 0.14, None,
            [
                {"name": "Naguru", "state": "Andhra Pradesh", "lat": 18.748, "lon": 83.522},
                {"name": "Parvathipuram", "state": "Andhra Pradesh", "lat": 18.771, "lon": 83.427},
                {"name": "Vizianagaram", "state": "Andhra Pradesh", "lat": 18.111, "lon": 83.396},
                {"name": "Visakhapatnam", "state": "Andhra Pradesh", "lat": 17.724, "lon": 83.308},
            ],
        ),
        (
            "Parvathipuram – Rayagada", "Bike & Scenic Rail Day Trip",
            "2026-07-19T06:00:00+05:30", "2026-07-19T17:00:00+05:30",
            "close", 0.06, "Close-Up Zoom",
            [
                {"name": "Naguru", "state": "Andhra Pradesh", "lat": 18.748, "lon": 83.522},
                {"name": "Parvathipuram", "state": "Andhra Pradesh", "lat": 18.773, "lon": 83.428},
                {"name": "Rayagada", "state": "Odisha", "lat": 19.177, "lon": 83.412},
            ],
        ),
        (
            "Naguru – Jagdalpur", "Eastern Ghats Night Train",
            "2026-08-10T07:40:00+05:30", "2026-08-11T06:05:00+05:30",
            "regional", 0.16, None,
            [
                {"name": "Naguru", "state": "Andhra Pradesh", "lat": 18.748, "lon": 83.522},
                {"name": "Vizianagaram", "state": "Andhra Pradesh", "lat": 18.112, "lon": 83.396},
                {"name": "Visakhapatnam", "state": "Andhra Pradesh", "lat": 17.723, "lon": 83.290},
                {"name": "Jagdalpur", "state": "Chhattisgarh", "lat": 19.066, "lon": 82.014},
            ],
        ),
        (
            "Jagdalpur Waterfalls", "Bastar Scenic Circuit",
            "2026-08-11T08:45:00+05:30", "2026-08-11T17:45:00+05:30",
            "close", 0.05, "4 Waterfalls · Close-Up",
            [
                {"name": "Jagdalpur", "state": "Chhattisgarh", "lat": 19.076, "lon": 82.016},
                {"name": "Tamda Ghumar Falls", "state": "Chhattisgarh", "lat": 19.1728, "lon": 81.6290},
                {"name": "Mendri Ghumar Falls", "state": "Chhattisgarh", "lat": 19.1652, "lon": 81.6634},
                {"name": "Chitrakote Falls", "state": "Chhattisgarh", "lat": 19.2072, "lon": 81.7001},
                {"name": "Tirathgarh Falls", "state": "Chhattisgarh", "lat": 18.9141, "lon": 81.8644},
            ],
        ),
        (
            "Jagdalpur – Naguru", "Overnight Return Train & Bike",
            "2026-08-11T19:25:00+05:30", "2026-08-12T08:35:00+05:30",
            "regional", 0.16, None,
            [
                {"name": "Jagdalpur", "state": "Chhattisgarh", "lat": 19.066, "lon": 82.015},
                {"name": "Visakhapatnam", "state": "Andhra Pradesh", "lat": 17.722, "lon": 83.290},
                {"name": "Vizianagaram", "state": "Andhra Pradesh", "lat": 18.110, "lon": 83.395},
                {"name": "Parvathipuram", "state": "Andhra Pradesh", "lat": 18.770, "lon": 83.427},
                {"name": "Naguru", "state": "Andhra Pradesh", "lat": 18.748, "lon": 83.522},
            ],
        ),
        (
            "Naguru – Bheemili", "via Vizianagaram",
            "2026-08-24T12:45:00+05:30", "2026-08-26T08:00:00+05:30",
            "regional", 0.12, None,
            [
                {"name": "Naguru", "state": "Andhra Pradesh", "lat": 18.748, "lon": 83.522},
                {"name": "Parvathipuram", "state": "Andhra Pradesh", "lat": 18.769, "lon": 83.427},
                {"name": "Vizianagaram", "state": "Andhra Pradesh", "lat": 18.111, "lon": 83.396},
                {"name": "Bheemili", "state": "Andhra Pradesh", "lat": 17.961, "lon": 83.381},
            ],
        ),
        (
            "Naguru – Chennai", "Round-Trip by Train",
            "2026-09-08T13:00:00+05:30", "2026-09-10T12:30:00+05:30",
            "wide", 0.30, None,
            [
                {"name": "Naguru", "state": "Andhra Pradesh", "lat": 18.748, "lon": 83.522},
                {"name": "Visakhapatnam", "state": "Andhra Pradesh", "lat": 17.721, "lon": 83.290},
                {"name": "Vijayawada", "state": "Andhra Pradesh", "lat": 16.519, "lon": 80.619},
                {"name": "Chennai", "state": "Tamil Nadu", "lat": 13.086, "lon": 80.275},
            ],
        ),
        (
            "Naguru – Chennai", "Train, Car, Bus & Bike",
            "2026-09-22T10:50:00+05:30", "2026-09-24T13:40:00+05:30",
            "wide", 0.30, None,
            [
                {"name": "Naguru", "state": "Andhra Pradesh", "lat": 18.748, "lon": 83.522},
                {"name": "Visakhapatnam", "state": "Andhra Pradesh", "lat": 17.721, "lon": 83.290},
                {"name": "Rajahmundry", "state": "Andhra Pradesh", "lat": 17.026, "lon": 81.725},
                {"name": "Nellore", "state": "Andhra Pradesh", "lat": 14.439, "lon": 80.000},
                {"name": "Chennai", "state": "Tamil Nadu", "lat": 12.872, "lon": 80.225},
            ],
        ),
        (
            "Naguru – Visakhapatnam", "Car Round-Trip",
            "2026-10-07T07:55:00+05:30", "2026-10-07T21:00:00+05:30",
            "regional", 0.14, None,
            [
                {"name": "Naguru", "state": "Andhra Pradesh", "lat": 18.748, "lon": 83.522},
                {"name": "Visakhapatnam", "state": "Andhra Pradesh", "lat": 17.763, "lon": 83.308},
            ],
        ),
        (
            "Naguru – Parvathipuram", "Most Frequent Corridor",
            "2026-10-25T20:10:00+05:30", "2026-10-26T01:00:00+05:30",
            "ultra", 0.03, f"{pvp_naguru_cnt} legs in 2026",
            [
                {"name": "Naguru", "state": "Andhra Pradesh", "lat": 18.748, "lon": 83.522},
                {"name": "Parvathipuram", "state": "Andhra Pradesh", "lat": 18.776, "lon": 83.429},
            ],
        ),
        (
            "Naguru – Visakhapatnam", "Train & Bike Day Trip",
            "2026-10-29T07:00:00+05:30", "2026-10-29T20:40:00+05:30",
            "regional", 0.14, None,
            [
                {"name": "Naguru", "state": "Andhra Pradesh", "lat": 18.748, "lon": 83.523},
                {"name": "Parvathipuram", "state": "Andhra Pradesh", "lat": 18.771, "lon": 83.426},
                {"name": "Visakhapatnam", "state": "Andhra Pradesh", "lat": 17.721, "lon": 83.291},
            ],
        ),
        (
            "Naguru – Chennai", "Car & Flight via Bhogapuram",
            "2026-11-12T07:30:00+05:30", "2026-11-12T14:10:00+05:30",
            "wide", 0.30, None,
            [
                {"name": "Naguru", "state": "Andhra Pradesh", "lat": 18.748, "lon": 83.522},
                {"name": "Bhogapuram", "state": "Andhra Pradesh", "lat": 17.976, "lon": 83.505},
                {"name": "Chennai", "state": "Tamil Nadu", "lat": 12.986, "lon": 80.166},
            ],
        ),
    ]

    chapters = []
    all_states = set()
    travel_days = set()
    for ti, (title, sub, t0, t1, zhint, eps, badge, fstops) in enumerate(chapter_specs):
        sub_acts = slice_acts(t0, t1, include_walk=False, min_km=0.5)
        if not sub_acts:
            print(f"  WARN: No activities found for {title} ({t0}..{t1})")
            continue
        color = TRIP_PALETTE[ti % len(TRIP_PALETTE)]
        ch = build_chapter(
            ti + 1, title, sub, t0, t1, sub_acts, get_path_between,
            grid, color, forced_stops=fstops, zoom_hint=zhint, eps_km=eps, badge=badge,
        )
        chapters.append(ch)
        all_states.update(ch["states"])
        d0 = sub_acts[0]["start"].date()
        d1 = sub_acts[-1]["end"].date()
        cur = d0
        while cur <= d1:
            travel_days.add(cur.isoformat())
            cur += timedelta(days=1)

    # --- Compute full-year 2026 strictly factual summary stats from Timeline-2026.json ---
    mode_total_km = Counter()
    mode_total_hrs = Counter()
    mode_total_segs = Counter()
    walking_km = 0.0
    for a in acts:
        dur_h = max(0.0, (a["end"] - a["start"]).total_seconds() / 3600.0)
        if a["type"] in ("WALKING", "RUNNING"):
            walking_km += a["dist_km"]
            continue
        m = normalize_mode(a["type"])
        mode_total_km[m] += a["dist_km"]
        mode_total_hrs[m] += dur_h
        mode_total_segs[m] += 1

    # Unique places (placeIds) & cities/towns visited & overnight stays away
    unique_pids = set()
    cities_visited = set()
    overnight_away = set()
    for s in segs:
        if "visit" not in s:
            continue
        st = datetime.fromisoformat(s["startTime"])
        et = datetime.fromisoformat(s["endTime"])
        if st.year != 2026:
            continue
        tc = s["visit"].get("topCandidate", {})
        pid = tc.get("placeId")
        if pid:
            unique_pids.add(pid)
        ll_s = tc.get("placeLocation", {}).get("latLng")
        if not ll_s:
            continue
        la, lo = parse_ll(ll_s)
        cnm, _ = reverse_geocode(la, lo, grid)
        if cnm and "°" not in cnm and not cnm.endswith("E"):
            cities_visited.add(cnm)
        dur_h = (et - st).total_seconds() / 3600.0
        crosses_night = (et.date() > st.date() and dur_h >= 3.0) or (dur_h >= 5.0 and (st.hour >= 20 or et.hour <= 8))
        if crosses_night:
            # Exclude home/base clusters (Chennai metro & Naguru home village)
            in_chennai = haversine(la, lo, 12.93, 80.23) < 25
            in_naguru = haversine(la, lo, 18.748, 83.522) < 2.5
            if not in_chennai and not in_naguru:
                # Cluster nearby overnight coordinates (e.g. Jan + May Agra stays at same hotel/area -> distinct stay periods)
                overnight_away.add((cnm, st.strftime("%Y-%m")))

    # Add chapter stops into cities/places count
    for ch in chapters:
        for sp in ch["stops"]:
            cities_visited.add(sp["name"])

    # Also count total non-Chennai distance (removing 50km barrier!) + chapter total
    non_chn_km = 0.0
    non_chn_hrs = 0.0
    for a in acts:
        if a["type"] in ("WALKING", "RUNNING"):
            continue
        if is_chennai_local(a["start_ll"], a["end_ll"]):
            continue
        non_chn_km += a["dist_km"]
        non_chn_hrs += max(0.0, (a["end"] - a["start"]).total_seconds() / 3600.0)

    total_chapter_km = sum(ch["dist_km"] for ch in chapters)
    total_chapter_hrs = sum(ch["dur_h"] for ch in chapters)
    total_all_transport_km = sum(mode_total_km.values())
    total_all_transport_hrs = sum(mode_total_hrs.values())
    longest_ch = max(chapters, key=lambda c: c["dist_km"])
    flight_count = sum(1 for a in acts if a["type"] == "FLYING")

    # Unique pins for final wide overview
    pin_priority = {
        "Agra": 100, "Chennai": 95, "Bengaluru": 90, "Visakhapatnam": 85,
        "Parvathipuram": 84, "Naguru": 82, "Nagpur": 80, "Tirupati": 78,
        "Jagdalpur": 76, "Chitrakote Falls": 74, "Vijayawada": 72,
        "Rajahmundry": 70, "Jhansi": 68, "Warangal": 65, "Rayagada": 63,
        "Srikakulam": 58, "Vizianagaram": 55, "Nellore": 52, "Fatehpur Sikri": 51,
        "Tirumala": 48, "Bheemili": 44, "Palakonda": 42, "Tirathgarh Falls": 40,
        "Bhogapuram": 36, "Veeraghattam": 30, "Togaram": 25,
        "Tamda Ghumar Falls": 22, "Mendri Ghumar Falls": 20,
    }
    pin_map = {}
    for ch in chapters:
        for sp in ch["stops"]:
            nm = sp["name"]
            if nm not in pin_map:
                pin_map[nm] = {
                    "name": nm, "state": sp["state"],
                    "lat": sp["lat"], "lon": sp["lon"],
                    "priority": pin_priority.get(nm, 15),
                }

    o_lats = [ch["bbox"]["min_lat"] for ch in chapters] + [ch["bbox"]["max_lat"] for ch in chapters]
    o_lons = [ch["bbox"]["min_lon"] for ch in chapters] + [ch["bbox"]["max_lon"] for ch in chapters]

    out = {
        "year": 2026,
        "version": "v2",
        "start_place": {"name": "Naguru", "state": "Andhra Pradesh", "lat": 18.7484, "lon": 83.5220},
        "summary": {
            "total_km": round(non_chn_km, 1),
            "chapter_km": round(total_chapter_km, 1),
            "all_2026_transport_km": round(total_all_transport_km, 1),
            "travel_hours": round(total_all_transport_hrs, 1),
            "intercity_hours": round(non_chn_hrs, 1),
            "chapter_hours": round(total_chapter_hrs, 1),
            "trip_count": len(chapters),
            "states_count": len(all_states),
            "states": sorted(all_states),
            "cities_count": len(cities_visited),
            "cities": sorted(cities_visited),
            "places_visited": len(unique_pids),
            "stays_away": len(overnight_away),
            "stays_away_list": sorted(f"{c} ({m})" for c, m in overnight_away),
            "travel_days": len(travel_days),
            "flight_count": flight_count,
            "walking_km": round(walking_km, 1),
            "pvp_naguru_trips": pvp_naguru_cnt,
            "veeraghattam_trips": veeraghattam_cnt,
            "waterfalls_visited": 4,
            "longest_trip_title": longest_ch["title"],
            "longest_trip_km": longest_ch["dist_km"],
            "northmost_place": "Agra (27.2°N)",
            "mode_km": {k: round(v, 1) for k, v in mode_total_km.most_common()},
            "mode_hrs": {k: round(v, 1) for k, v in mode_total_hrs.most_common()},
            "mode_segs": dict(mode_total_segs),
            "note_hotels_restaurants": (
                "Offline Google Timeline JSON exports placeId + coordinates without business "
                "categories, so exact hotel & restaurant counts cannot be determined offline."
            ),
        },
        "overall_bbox": {
            "min_lat": round(min(o_lats), 5),
            "max_lat": round(max(o_lats), 5),
            "min_lon": round(min(o_lons), 5),
            "max_lon": round(max(o_lons), 5),
        },
        "unique_pins": sorted(pin_map.values(), key=lambda x: -x["priority"]),
        "trips": chapters,
    }

    with open(OUTPUT_JSON, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2)

    print(f"\n=== V1 CURATED 2026 CHAPTERS ({len(chapters)}) ===")
    for ch in chapters:
        print(
            f"  #{ch['id']:02d} {ch['date_label']:18s} | {ch['dist_km']:6.1f} km | {ch['dur_h']:4.1f}h | "
            f"{ch['title']:28s} | z={ch['zoom_hint']:8s} | modes={','.join(ch['modes']):22s} | "
            f"stops={len(ch['stops'])} | pts={sum(len(l['pts']) for l in ch['legs']):4d}"
        )
    print("\n=== V1 SUMMARY ===")
    print(json.dumps(out["summary"], indent=2))
    print(f"\nSaved to {OUTPUT_JSON}")


if __name__ == "__main__":
    main()
