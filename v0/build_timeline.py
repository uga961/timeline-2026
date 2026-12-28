#!/usr/bin/env python3
"""
build_timeline.py
Parses Timeline-2026.json STRICTLY OFFLINE (zero location points leave this machine).
Uses GeoNames IN.txt + admin1CodesASCII.txt for offline place & state lookup.
Filters out bad accuracy (>200m), cell/Wi-Fi spikes, impossible jumps, and trips < 50 km.
Outputs _work/trips_data.json and prints a detailed audit report.
"""

import json
import math
import os
from datetime import datetime, timedelta
from collections import Counter, defaultdict

ROOT = os.path.dirname(os.path.abspath(__file__))
INPUT_JSON = os.path.join(ROOT, "Timeline-2026.json")
GEONAMES_IN = os.path.join(ROOT, "_work", "geo", "IN.txt")
ADMIN1_FILE = os.path.join(ROOT, "_work", "geo", "admin1CodesASCII.txt")
OUTPUT_JSON = os.path.join(ROOT, "_work", "trips_data.json")

# Clean palette for routes (distinct, bright, cinematic against dark satellite imagery)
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


def load_geonames():
    admin1 = {}
    with open(ADMIN1_FILE, encoding="utf-8") as f:
        for line in f:
            parts = line.rstrip("\n").split("\t")
            if len(parts) >= 2 and parts[0].startswith("IN."):
                code = parts[0].split(".", 1)[1]
                name = parts[1]
                # Standardize modern state names
                renames = {
                    "National Capital Territory of Delhi": "Delhi",
                    "Tamil Nādu": "Tamil Nadu",
                    "Telangāna": "Telangana",
                    "Odisha": "Odisha",
                    "Orissa": "Odisha",
                    "Chhattīsgarh": "Chhattisgarh",
                }
                admin1[code] = renames.get(name, name)

    # Load major populated places (pop >= 5000 or seat of admin division)
    # Bucket into 0.5-deg grid for fast offline lookup
    grid = defaultdict(list)
    major_cities = []
    seat_codes = {"PPLC", "PPLA", "PPLA2", "PPLA3"}

    with open(GEONAMES_IN, encoding="utf-8") as f:
        for line in f:
            parts = line.rstrip("\n").split("\t")
            if len(parts) < 15:
                continue
            fclass = parts[6]
            fcode = parts[7]
            if fclass != "P":
                continue
            try:
                pop = int(parts[14]) if parts[14] else 0
            except ValueError:
                pop = 0
            if pop < 10000 and fcode not in seat_codes:
                continue
            name = parts[2] or parts[1]  # asciiname preferred for clean Barlow Condensed rendering
            lat = float(parts[4])
            lon = float(parts[5])
            adm1 = parts[10]
            state = admin1.get(adm1, adm1)
            rec = (lat, lon, name, state, pop, fcode)
            key = (int(lat * 2), int(lon * 2))
            grid[key].append(rec)
            if pop >= 100000 or fcode in ("PPLC", "PPLA"):
                major_cities.append(rec)

    return grid, major_cities


def reverse_geocode(lat, lon, grid, prefer_major=True):
    # Clean well-known names for airports/key Indian cities that GeoNames may spell oddly
    aliases = {
        "Vishakhapatnam": "Visakhapatnam",
        "Vizag": "Visakhapatnam",
        "Vijayavada": "Vijayawada",
        "Rajahmundry": "Rajahmundry",
        "Tirupathi": "Tirupati",
        "Parvatipuram": "Parvathipuram",
        "Pārvatīpuram": "Parvathipuram",
        "Chitrakot": "Chitrakote",
        "Madras": "Chennai",
        "Bangalore": "Bengaluru",
        "Bangaluru": "Bengaluru",
        "Devanahalli": "Bengaluru",
        "Devanahalli-Vijayapura": "Bengaluru",
        "Kochi": "Kochi",
        "Jagdalpur": "Jagdalpur",
        "Fatehpur Sikri": "Fatehpur Sikri",
        "Jhansi": "Jhansi",
        "Agra": "Agra",
        "Nagpur": "Nagpur",
        "Warangal": "Warangal",
        "Itarsi": "Itarsi",
        "Bina": "Bina",
        "Nellore": "Nellore",
        "Srikakulam": "Srikakulam",
        "Vizianagaram": "Vizianagaram",
        "Rayagada": "Rayagada",
        "Chandrapur": "Chandrapur",
        "Balharshah": "Balharshah",
        "Bheemili": "Bheemunipatnam",
        "Bhimunipatnam": "Bheemunipatnam",
        "Sholinganallur": "Chennai",
        "Karapakkam": "Chennai",
        "Perungudi": "Chennai",
        "Pallavaram": "Chennai",
        "Thoraipakkam": "Chennai",
        "Koyambedu": "Chennai",
        "Egmore": "Chennai",
        "Guindy": "Chennai",
        "St. Thomas Mount": "Chennai",
        "Alandur": "Chennai",
        "Meenambakkam": "Chennai",
        "Tambaram": "Chennai",
        "Medavakkam": "Chennai",
        "Velachery": "Chennai",
        "Gudur": "Gudur",
        "Ongole": "Ongole",
        "Tuni": "Tuni",
        "Anakapalle": "Anakapalle",
        "Anakapalli": "Anakapalle",
        "Kavali": "Kavali",
        "Eluru": "Eluru",
        "Koraput": "Koraput",
        "Jeypore": "Jeypore",
        "Bobbili": "Bobbili",
        "Salur": "Salur",
        "Araku": "Araku",
        "Tirumala": "Tirupati",
        "Renigunta": "Tirupati",
        "Puttur": "Puttur",
        "Sullurpeta": "Sullurpeta",
        "Gummidipoondi": "Gummidipoondi",
        "Kothavalasa": "Kothavalasa",
        "Rasapudipalem": "Visakhapatnam",
        "Rajamahendravaram": "Rajahmundry",
        "Chanda": "Chandrapur",
        "Suluru": "Sullurpeta",
        "Mangalagiri": "Vijayawada",
        "Bheemunipatnam": "Bheemili",
        "Kiraoli": "Agra",
        "Narasingapuram": "Tirupati",
        "Chandragiri": "Tirupati",
    }

    # Check exact airport/metro overrides for cleaner place labels
    if haversine(lat, lon, 12.9941, 80.1709) < 10:
        return "Chennai", "Tamil Nadu"
    if haversine(lat, lon, 13.1986, 77.7066) < 22:
        return "Bengaluru", "Karnataka"
    if haversine(lat, lon, 27.1683, 78.0507) < 20:
        return "Agra", "Uttar Pradesh"
    if haversine(lat, lon, 27.0967, 77.6662) < 14:
        return "Fatehpur Sikri", "Uttar Pradesh"
    if haversine(lat, lon, 17.9765, 83.5048) < 12:
        return "Bhogapuram", "Andhra Pradesh"
    if haversine(lat, lon, 18.7482, 83.5220) < 18:
        return "Parvathipuram", "Andhra Pradesh"
    if haversine(lat, lon, 12.93, 80.23) < 26:
        return "Chennai", "Tamil Nadu"
    if haversine(lat, lon, 17.77, 83.30) < 24:
        return "Visakhapatnam", "Andhra Pradesh"
    if haversine(lat, lon, 13.635, 79.419) < 22:
        return "Tirupati", "Andhra Pradesh"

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
                    # Bias toward larger cities so suburbs don't clutter labels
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
        nm = aliases.get(best[0], best[0])
        return nm, best[1]
    return f"{lat:.2f}N, {lon:.2f}E", ""


def rdp_simplify(pts, eps_km=0.25):
    """Ramer-Douglas-Peucker simplification on (lat, lon, t) tuples."""
    if len(pts) <= 2:
        return pts

    # Iterative stack to avoid recursion limit on long tracks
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


def main():
    print("Loading GeoNames India offline gazetteer...")
    grid, major_cities = load_geonames()
    print(f"Loaded {sum(len(v) for v in grid.values())} places, {len(major_cities)} major cities.")

    print("Loading Timeline-2026.json locally...")
    with open(INPUT_JSON, encoding="utf-8") as f:
        data = json.load(f)

    segs = data.get("semanticSegments", [])
    raw = data.get("rawSignals", [])

    # --- Audit rawSignals (never used for routing since semanticSegments is present, but audited as requested) ---
    raw_pos_total = 0
    raw_acc_dropped = 0
    raw_cell_dropped = 0
    raw_wifi_jump_dropped = 0
    raw_pts_clean = []
    for r in raw:
        if "position" not in r:
            continue
        raw_pos_total += 1
        p = r["position"]
        acc = p.get("accuracyMeters", 0) or 0
        src = p.get("source", "UNKNOWN")
        if acc > 200:
            raw_acc_dropped += 1
            continue
        if src == "CELL":
            raw_cell_dropped += 1
            continue
        la, lo = parse_ll(p["LatLng"])
        t = datetime.fromisoformat(p["timestamp"])
        raw_pts_clean.append((t, la, lo, src, acc))
    raw_pts_clean.sort(key=lambda x: x[0])
    for i in range(1, len(raw_pts_clean)):
        dt = (raw_pts_clean[i][0] - raw_pts_clean[i - 1][0]).total_seconds()
        d = haversine(raw_pts_clean[i - 1][1], raw_pts_clean[i - 1][2], raw_pts_clean[i][1], raw_pts_clean[i][2])
        if dt > 0 and d > 1.0 and (d / (dt / 3600.0)) > 300:
            if "WIFI" in raw_pts_clean[i][3]:
                raw_wifi_jump_dropped += 1

    # --- Extract & clean semanticSegments timelinePath points for 2026 ---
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
    raw_tp_count = len(all_path_pts)

    # Remove exact duplicate timestamp jumps (> 0.5 km at dt=0) and duplicate points
    tp_dedup = []
    dup_jumps_dropped = 0
    for p in all_path_pts:
        if tp_dedup:
            prev = tp_dedup[-1]
            dt = (p[0] - prev[0]).total_seconds()
            d = haversine(prev[1], prev[2], p[1], p[2])
            if dt == 0 and d > 0.5:
                dup_jumps_dropped += 1
                continue
            if dt == 0 and d <= 0.5:
                continue
        tp_dedup.append(p)

    # Remove Wi-Fi / cell-tower out-and-back spikes (> 3 km out & back, return < 35% of legs)
    spikes_dropped = []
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
                spikes_dropped.append((b[0].isoformat(), round(d1, 2), round(d2, 2)))
                continue
        tp_clean.append(tp_dedup[i])

    # Remove impossible speed jumps (> 1100 km/h on segments NOT inside a FLYING activity)
    flights = []
    for s in segs:
        if "activity" in s and s["activity"].get("topCandidate", {}).get("type") == "FLYING":
            st = datetime.fromisoformat(s["startTime"])
            et = datetime.fromisoformat(s["endTime"])
            if st.year != 2026 and et.year != 2026:
                continue
            a = s["activity"]
            sl = parse_ll(a["start"]["latLng"])
            el = parse_ll(a["end"]["latLng"])
            dist_km = a.get("distanceMeters", 0) / 1000.0
            if dist_km < 1:
                dist_km = haversine(sl[0], sl[1], el[0], el[1])
            flights.append({
                "start": st,
                "end": et,
                "start_ll": sl,
                "end_ll": el,
                "dist_km": dist_km,
            })
    flights.sort(key=lambda x: x["start"])

    def in_flight(t):
        for fl in flights:
            if (fl["start"] - timedelta(minutes=15)) <= t <= (fl["end"] + timedelta(minutes=15)):
                return True
        return False

    impossible_jumps = 0
    tp_final = []
    for p in tp_clean:
        if tp_final:
            prev = tp_final[-1]
            dt = (p[0] - prev[0]).total_seconds()
            d = haversine(prev[1], prev[2], p[1], p[2])
            if dt > 0 and d > 5.0 and not in_flight(p[0]) and not in_flight(prev[0]):
                spd = d / (dt / 3600.0)
                if spd > 1100:
                    impossible_jumps += 1
                    continue
        tp_final.append(p)

    # Check missing months in 2026
    months_present = sorted({p[0].strftime("%Y-%m") for p in tp_final})
    all_months_2026 = [f"2026-{m:02d}" for m in range(1, 13)]
    missing_months = [m for m in all_months_2026 if m not in months_present]

    # --- Extract 2026 activity segments ---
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
        acts.append({
            "start": st,
            "end": et,
            "type": atype,
            "dist_km": dist_km,
            "start_ll": sl,
            "end_ll": el,
        })
    acts.sort(key=lambda x: x["start"])

    # --- Helper to grab clean timelinePath points within [st, et] ---
    # Use binary search via simple index slice
    import bisect
    tp_times = [p[0] for p in tp_final]

    def get_path_between(st, et):
        i0 = bisect.bisect_left(tp_times, st)
        i1 = bisect.bisect_right(tp_times, et)
        return tp_final[i0:i1]

    # --- Build curated trip list from 2026 intercity activity chains (>= 50 km) ---
    def is_chennai_local(sl, el):
        return haversine(sl[0], sl[1], 12.98, 80.22) < 35 and haversine(el[0], el[1], 12.98, 80.22) < 35

    def is_pvp_local(sl, el):
        return haversine(sl[0], sl[1], 18.76, 83.48) < 25 and haversine(el[0], el[1], 18.76, 83.48) < 25

    intercity_acts = []
    local_acts_ignored = 0
    for a in acts:
        if a["type"] == "FLYING":
            intercity_acts.append(a)
        elif a["dist_km"] >= 18 and not is_chennai_local(a["start_ll"], a["end_ll"]) and not is_pvp_local(a["start_ll"], a["end_ll"]):
            intercity_acts.append(a)
        else:
            if a["dist_km"] >= 0.5:
                local_acts_ignored += 1

    # Group consecutive intercity legs into trips:
    # - Always merge if gap <= 14 hours
    # - Also merge return legs of a short away-stay (<= 48 hours away from Chennai & Parvathipuram)
    raw_groups = []
    for a in intercity_acts:
        if not raw_groups:
            raw_groups.append([a])
            continue
        prev = raw_groups[-1][-1]
        gap_h = (a["start"] - prev["end"]).total_seconds() / 3600.0
        if gap_h <= 14.0:
            raw_groups[-1].append(a)
        else:
            dist_chennai = haversine(a["start_ll"][0], a["start_ll"][1], 12.98, 80.22)
            dist_pvp = haversine(a["start_ll"][0], a["start_ll"][1], 18.76, 83.48)
            prev_dist_chennai = haversine(prev["end_ll"][0], prev["end_ll"][1], 12.98, 80.22)
            prev_dist_pvp = haversine(prev["end_ll"][0], prev["end_ll"][1], 18.76, 83.48)
            # Keep same away-from-base trip together (e.g. Agra stay in Jan, Srikakulam overnight in Jul, Vizianagaram overnight in Aug)
            # Split the May Agra round trip cleanly? Keep outbound & return separate only if away > 60h
            away_both = (dist_chennai > 50 and dist_pvp > 45) and (prev_dist_chennai > 50 and prev_dist_pvp > 45)
            if away_both and gap_h <= 55:
                raw_groups[-1].append(a)
            elif away_both and haversine(a["start_ll"][0], a["start_ll"][1], 27.17, 78.05) < 50 and gap_h <= 72:
                # Jan 12-14 stay in Agra
                raw_groups[-1].append(a)
            else:
                raw_groups.append([a])

    # Split May 23-26? Actually if gap > 55h (May 23 15:31 -> May 26 15:51 = 72.3h) it naturally splits into
    # May 23 (Chennai -> Agra) and May 26 (Agra -> Chennai) — awesome dramatic outbound & return flight arcs!

    # Filter out any trip group with total distance < 50 km (per user instruction!)
    print("\n=== Candidate Trip Groups (before 50km filter) ===")
    trips_out = []
    trips_under_50_dropped = []
    for gi, grp in enumerate(raw_groups):
        tot_km = sum(x["dist_km"] for x in grp)
        st = grp[0]["start"]
        et = grp[-1]["end"]
        sl_name, _ = reverse_geocode(*grp[0]["start_ll"], grid)
        el_name, _ = reverse_geocode(*grp[-1]["end_ll"], grid)
        print(f"  G{gi:02d}: {st.strftime('%Y-%m-%d %H:%M')} -> {et.strftime('%Y-%m-%d %H:%M')} | {tot_km:7.1f} km | {len(grp):2d} legs | {sl_name} -> {el_name}")
        if tot_km < 50.0:
            trips_under_50_dropped.append((st.strftime("%Y-%m-%d"), round(tot_km, 1), f"{sl_name}->{el_name}"))
            continue
        trips_out.append(grp)

    # Also build structured legs & pins for each kept trip
    structured_trips = []
    all_states = set()
    travel_days = set()
    total_km_all = 0.0
    total_flights = 0
    total_data_gaps = 0
    gap_km_total = 0.0

    # Key waypoint cities to highlight cleanly along routes
    for ti, grp in enumerate(trips_out):
        color = TRIP_PALETTE[ti % len(TRIP_PALETTE)]
        legs = []
        trip_km = 0.0
        trip_start = grp[0]["start"]
        trip_end = grp[-1]["end"]

        # Track travel days
        dcur = trip_start.date()
        while dcur <= trip_end.date():
            travel_days.add(dcur.isoformat())
            dcur += timedelta(days=1)

        # Build detailed polyline segments per leg
        for a in grp:
            is_flight = a["type"] == "FLYING"
            leg_km = a["dist_km"]
            if is_flight:
                total_flights += 1
                sl = a["start_ll"]
                el = a["end_ll"]
                gc_km = haversine(sl[0], sl[1], el[0], el[1])
                # Use accurate great-circle distance if segment dist is reasonable
                dist_use = max(leg_km, gc_km) if leg_km < gc_km * 1.1 else leg_km
                legs.append({
                    "type": "FLIGHT",
                    "start": a["start"].isoformat(),
                    "end": a["end"].isoformat(),
                    "dist_km": round(dist_use, 1),
                    "pts": [[round(sl[0], 5), round(sl[1], 5)], [round(el[0], 5), round(el[1], 5)]],
                    "gap": False,
                })
                trip_km += dist_use
            else:
                pts_raw = get_path_between(a["start"], a["end"])
                # Anchor start & end cleanly WITHOUT backtracking to a stray point
                chain = [(a["start_ll"][0], a["start_ll"][1], a["start"])]
                for pt in pts_raw:
                    # Drop point if it jumps backward far from start (>10km away right within 2 min)
                    if len(chain) == 1 and (pt[0] - a["start"]).total_seconds() < 120:
                        if haversine(a["start_ll"][0], a["start_ll"][1], pt[1], pt[2]) > 8.0:
                            continue
                    # Drop duplicate coordinates
                    if haversine(chain[-1][0], chain[-1][1], pt[1], pt[2]) < 0.05:
                        continue
                    chain.append((pt[1], pt[2], pt[0]))
                if haversine(chain[-1][0], chain[-1][1], a["end_ll"][0], a["end_ll"][1]) > 0.05:
                    chain.append((a["end_ll"][0], a["end_ll"][1], a["end"]))

                # Split chain into solid vs gap sub-segments whenever consecutive pts > 25 km apart
                sub_segs = []
                cur_pts = [chain[0]]
                for k in range(1, len(chain)):
                    d = haversine(chain[k - 1][0], chain[k - 1][1], chain[k][0], chain[k][1])
                    if d > 25.0:
                        if len(cur_pts) >= 2:
                            simp = rdp_simplify(cur_pts, eps_km=0.35)
                            sub_segs.append({
                                "pts": [[round(p[0], 5), round(p[1], 5)] for p in simp],
                                "gap": False,
                            })
                        sub_segs.append({
                            "pts": [
                                [round(chain[k - 1][0], 5), round(chain[k - 1][1], 5)],
                                [round(chain[k][0], 5), round(chain[k][1], 5)],
                            ],
                            "gap": True,
                        })
                        total_data_gaps += 1
                        gap_km_total += d
                        cur_pts = [chain[k]]
                    else:
                        cur_pts.append(chain[k])
                if len(cur_pts) >= 2:
                    simp = rdp_simplify(cur_pts, eps_km=0.35)
                    sub_segs.append({
                        "pts": [[round(p[0], 5), round(p[1], 5)] for p in simp],
                        "gap": False,
                    })

                path_km = 0.0
                for ss in sub_segs:
                    ps = ss["pts"]
                    for k in range(1, len(ps)):
                        path_km += haversine(ps[k - 1][0], ps[k - 1][1], ps[k][0], ps[k][1])
                # Trust Google's activity distanceMeters as primary distance (accurate GPS odometry)
                dist_use = leg_km if leg_km > 0 else path_km

                for si, ss in enumerate(sub_segs):
                    ss_km = 0.0
                    for k in range(1, len(ss["pts"])):
                        ss_km += haversine(ss["pts"][k - 1][0], ss["pts"][k - 1][1], ss["pts"][k][0], ss["pts"][k][1])
                    frac = (ss_km / path_km) if path_km > 0.1 else (1.0 / len(sub_segs))
                    legs.append({
                        "type": a["type"],
                        "start": a["start"].isoformat(),
                        "end": a["end"].isoformat(),
                        "dist_km": round(dist_use * frac, 1),
                        "pts": ss["pts"],
                        "gap": ss["gap"],
                    })
                trip_km += dist_use

        # Identify major stops/waypoints & states visited for this trip
        stops_raw = []
        stops_raw.append(grp[0]["start_ll"])
        for a in grp:
            stops_raw.append(a["end_ll"])

        # Collect states across all leg endpoints & sampled intermediate points
        trip_states = set()
        for lg in legs:
            step = max(1, len(lg["pts"]) // 8)
            for idx in range(0, len(lg["pts"]), step):
                _, st_nm = reverse_geocode(lg["pts"][idx][0], lg["pts"][idx][1], grid)
                if st_nm:
                    trip_states.add(st_nm)
                    all_states.add(st_nm)
            _, st_nm = reverse_geocode(lg["pts"][-1][0], lg["pts"][-1][1], grid)
            if st_nm:
                trip_states.add(st_nm)
                all_states.add(st_nm)

        # Build deduplicated ordered stop list for pins & title
        # Include farthest point of ALL leg polylines so loop trips always pin the true destination!
        origin_ll = grp[0]["start_ll"]
        farthest_pt = max(
            (p for lg in legs for p in lg["pts"]),
            key=lambda p: haversine(origin_ll[0], origin_ll[1], p[0], p[1]),
        )
        far_nm, far_st = reverse_geocode(farthest_pt[0], farthest_pt[1], grid)

        stop_pins = []
        for ll in stops_raw:
            nm, st_nm = reverse_geocode(ll[0], ll[1], grid)
            if not stop_pins or stop_pins[-1]["name"] != nm:
                if not stop_pins or haversine(stop_pins[-1]["lat"], stop_pins[-1]["lon"], ll[0], ll[1]) > 35:
                    stop_pins.append({
                        "name": nm,
                        "state": st_nm,
                        "lat": round(ll[0], 5),
                        "lon": round(ll[1], 5),
                    })
        # Make sure the farthest real destination city is included as a pin!
        if all(p["name"] != far_nm for p in stop_pins):
            # Insert near middle of stop_pins (after origin)
            insert_idx = max(1, len(stop_pins) // 2)
            stop_pins.insert(insert_idx, {
                "name": far_nm,
                "state": far_st,
                "lat": round(farthest_pt[0], 5),
                "lon": round(farthest_pt[1], 5),
            })
        # Ensure exact end city is included if distinct
        end_nm, end_st = reverse_geocode(grp[-1]["end_ll"][0], grp[-1]["end_ll"][1], grid)
        if stop_pins and stop_pins[-1]["name"] != end_nm:
            if haversine(stop_pins[-1]["lat"], stop_pins[-1]["lon"], grp[-1]["end_ll"][0], grp[-1]["end_ll"][1]) > 25:
                stop_pins.append({
                    "name": end_nm,
                    "state": end_st,
                    "lat": round(grp[-1]["end_ll"][0], 5),
                    "lon": round(grp[-1]["end_ll"][1], 5),
                })

        # Craft clean, evocative route title (ONLY place names, NEVER "Home")
        origin = stop_pins[0]["name"]
        dest = stop_pins[-1]["name"]
        # Prefer Agra when trip stays in Agra and makes a short side excursion to Fatehpur Sikri
        if far_nm == "Fatehpur Sikri" and any(p["name"] == "Agra" for p in stop_pins):
            far_nm = "Agra"
        if origin == dest:
            title = f"{origin} – {far_nm}"
            highlight_city = far_nm
        elif far_nm not in (origin, dest) and haversine(origin_ll[0], origin_ll[1], farthest_pt[0], farthest_pt[1]) > 1.3 * haversine(origin_ll[0], origin_ll[1], grp[-1]["end_ll"][0], grp[-1]["end_ll"][1]):
            title = f"{origin} – {far_nm} – {dest}"
            highlight_city = far_nm
        else:
            title = f"{origin} – {dest}"
            highlight_city = dest

        # Readable date range
        if trip_start.date() == trip_end.date():
            date_label = trip_start.strftime("%-d %b %Y")
            month_label = trip_start.strftime("%B %Y")
        elif trip_start.month == trip_end.month:
            date_label = f"{trip_start.day}–{trip_end.day} {trip_end.strftime('%b %Y')}"
            month_label = trip_start.strftime("%B %Y")
        else:
            date_label = f"{trip_start.strftime('%-d %b')} – {trip_end.strftime('%-d %b %Y')}"
            month_label = f"{trip_start.strftime('%B')} – {trip_end.strftime('%B %Y')}"

        # Bounding box for smooth camera framing
        all_lats = [p[0] for lg in legs for p in lg["pts"]]
        all_lons = [p[1] for lg in legs for p in lg["pts"]]

        # Primary mode summary
        mode_km = Counter()
        for lg in legs:
            mode_km[lg["type"]] += lg["dist_km"]
        primary_mode = mode_km.most_common(1)[0][0]

        structured_trips.append({
            "id": ti + 1,
            "title": title,
            "highlight_city": highlight_city,
            "date_label": date_label,
            "month_label": month_label,
            "start": trip_start.isoformat(),
            "end": trip_end.isoformat(),
            "dist_km": round(trip_km, 1),
            "color": color,
            "primary_mode": primary_mode,
            "has_flight": any(lg["type"] == "FLIGHT" for lg in legs),
            "has_gap": any(lg["gap"] for lg in legs),
            "states": sorted(trip_states),
            "stops": stop_pins,
            "bbox": {
                "min_lat": round(min(all_lats), 5),
                "max_lat": round(max(all_lats), 5),
                "min_lon": round(min(all_lons), 5),
                "max_lon": round(max(all_lons), 5),
            },
            "legs": legs,
        })
        total_km_all += trip_km

    # Starting location on Jan 1, 2026 (strictly place name, NO "Home")
    start_lat, start_lon = tp_final[0][1], tp_final[0][2]
    start_city, start_state = reverse_geocode(start_lat, start_lon, grid)

    # All unique pins for final zoom-out map (deduped by name)
    pin_priority = {
        "Agra": 100, "Chennai": 95, "Bengaluru": 90, "Visakhapatnam": 85,
        "Parvathipuram": 85, "Nagpur": 80, "Tirupati": 78, "Jagdalpur": 76,
        "Vijayawada": 72, "Rajahmundry": 70, "Jhansi": 68, "Warangal": 65,
        "Rayagada": 60, "Srikakulam": 58, "Vizianagaram": 55, "Nellore": 52,
        "Fatehpur Sikri": 50, "Itarsi": 45, "Chandrapur": 40, "Bina": 38,
        "Bhogapuram": 35,
    }
    pin_map = {}
    for tr in structured_trips:
        for sp in tr["stops"]:
            nm = sp["name"]
            if nm not in pin_map:
                pin_map[nm] = {
                    "name": nm,
                    "state": sp["state"],
                    "lat": sp["lat"],
                    "lon": sp["lon"],
                    "priority": pin_priority.get(nm, 20),
                }

    # Check overall bounding box
    o_lats = [tr["bbox"]["min_lat"] for tr in structured_trips] + [tr["bbox"]["max_lat"] for tr in structured_trips]
    o_lons = [tr["bbox"]["min_lon"] for tr in structured_trips] + [tr["bbox"]["max_lon"] for tr in structured_trips]

    # Audit months with >=50km trips vs local-only months
    trip_months = sorted({tr["start"][:7] for tr in structured_trips})
    local_only_months = [m for m in all_months_2026 if m not in trip_months]

    out = {
        "year": 2026,
        "start_place": {"name": start_city, "state": start_state, "lat": round(start_lat, 5), "lon": round(start_lon, 5)},
        "summary": {
            "total_km": round(total_km_all, 1),
            "trip_count": len(structured_trips),
            "states_count": len(all_states),
            "states": sorted(all_states),
            "travel_days": len(travel_days),
            "flight_count": total_flights,
            "data_gap_segments": total_data_gaps,
            "data_gap_km": round(gap_km_total, 1),
            "missing_data_months": missing_months,
            "local_only_months": local_only_months,
        },
        "cleaning_audit": {
            "semantic_segments_total": len(segs),
            "timeline_path_points_2026_raw": raw_tp_count,
            "duplicate_timestamp_jumps_dropped": dup_jumps_dropped,
            "wifi_cell_spikes_dropped": len(spikes_dropped),
            "spike_examples": spikes_dropped[:10],
            "impossible_speed_jumps_dropped": impossible_jumps,
            "timeline_path_points_2026_clean": len(tp_final),
            "raw_signals_position_total": raw_pos_total,
            "raw_signals_accuracy_over_200m_dropped": raw_acc_dropped,
            "raw_signals_cell_dropped": raw_cell_dropped,
            "raw_signals_wifi_fast_jumps": raw_wifi_jump_dropped,
            "local_activities_ignored_count": local_acts_ignored,
            "trips_under_50km_dropped": trips_under_50_dropped,
        },
        "overall_bbox": {
            "min_lat": round(min(o_lats), 5),
            "max_lat": round(max(o_lats), 5),
            "min_lon": round(min(o_lons), 5),
            "max_lon": round(max(o_lons), 5),
        },
        "unique_pins": sorted(pin_map.values(), key=lambda x: -x["priority"]),
        "trips": structured_trips,
    }

    with open(OUTPUT_JSON, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2)

    print("\n=== FINAL 2026 TRIPS (>= 50 km) ===")
    for tr in structured_trips:
        print(
            f"  #{tr['id']:02d} {tr['date_label']:20s} | {tr['dist_km']:7.1f} km | "
            f"{tr['title']:36s} | mode={tr['primary_mode']:18s} | flight={tr['has_flight']} | gap={tr['has_gap']} | "
            f"pts={sum(len(l['pts']) for l in tr['legs']):4d} | states={tr['states']}"
        )
    print("\n=== SUMMARY ===")
    print(json.dumps(out["summary"], indent=2))
    print("\n=== CLEANING AUDIT ===")
    print(json.dumps(out["cleaning_audit"], indent=2))
    print(f"\nSaved to {OUTPUT_JSON}")


if __name__ == "__main__":
    main()
