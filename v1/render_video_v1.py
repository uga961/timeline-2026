#!/usr/bin/env python3
"""
render_video_v1.py
Renders the detailed, unhurried, documentary-style Travel Timeline 2026 v1 video:
  - Output: travel_timeline_2026_v1.mp4 (preserves original travel_timeline_2026.mp4!)
  - 1080x1920 @ 30fps, ~94.5s (2,835 frames)
  - Smooth van-Wijk-inspired arced zoom transitions (zero jumpcuts, gentle holds!)
  - Crisp close-up zooms using z=10 & z=11 EOX Sentinel-2 cloudless tiles:
      * Agra - Fatehpur Sikri
      * Tirupati - Tirumala ghat hills
      * Naguru - Veeraghattam
      * Parvathipuram - Rayagada
      * Jagdalpur Waterfalls Circuit (Tamda Ghumar, Mendri Ghumar, Chitrakote, Tirathgarh)
      * Naguru - Parvathipuram frequent corridor
  - Seamless NASA Blue Marble (500m) + EOX Sentinel-2 cloudless with global fixed LUTs
    (zero tile seams anywhere!)
  - Custom PyCairo vector icons for FLIGHT, TRAIN, BUS, CAR, BIKE (moving badge +
    lower-third mode chips!)
  - Rich 2-slide finale summary (Totals + Mode Breakdown & Highlights)
  - Optional synced stereo SFX track (_work/sfx_v1.wav) muxed cleanly as AAC!
"""

import json
import math
import os
import subprocess
import sys
import time

import cairo
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA_FILE = os.path.join(ROOT, "_work", "trips_data_v1.json")
BM_DIR = os.path.join(ROOT, "_work", "tiles", "bm")
S2_DIR = os.path.join(ROOT, "_work", "tiles", "s2")
FONT_DIR = os.path.join(ROOT, "_work", "fonts")
SFX_WAV = os.path.join(ROOT, "_work", "sfx_v1.wav")
OUT_MP4 = os.path.join(ROOT, "travel_timeline_2026_v1.mp4")

W, H = 1080, 1920
FPS = 30

# Timeline phase constants (shared with make_sfx_v1.py!)
T_INTRO_END = 3.4
FINALE_ZOOM_DUR = 2.4
FINALE_SLIDE1_DUR = 5.6
FINALE_SLIDE2_DUR = 5.8
FINALE_FADE_DUR = 1.6

CREDIT_LINE_1 = "Imagery: NASA Blue Marble (500 m)  ·  Sentinel-2 cloudless - https://s2maps.eu by EOX IT Services GmbH"
CREDIT_LINE_2 = "(Contains modified Copernicus Sentinel data 2016 & 2017)"

MODE_LABELS = {
    "FLIGHT": "Flight",
    "TRAIN": "Train",
    "BUS": "Bus",
    "CAR": "Car",
    "BIKE": "Bike",
}
MODE_COLORS = {
    "FLIGHT": (56, 189, 248),   # Sky Cyan
    "TRAIN": (250, 204, 21),    # Warm Gold
    "BUS": (251, 146, 60),      # Tangerine
    "CAR": (74, 222, 128),      # Emerald
    "BIKE": (244, 114, 182),    # Rose Pink
}


# --- Web Mercator helpers ---
def ll_to_norm(lat, lon):
    x = (lon + 180.0) / 360.0
    lat_c = max(-85.0511, min(85.0511, lat))
    s = math.sin(math.radians(lat_c))
    y = 0.5 - math.log((1.0 + s) / (1.0 - s)) / (4.0 * math.pi)
    return x, y


def norm_to_screen(nx, ny, cx, cy, zoom):
    scale = 256.0 * (2.0 ** zoom)
    return (nx - cx) * scale + W * 0.5, (ny - cy) * scale + H * 0.5


def hex_to_rgb(hx):
    hx = hx.lstrip("#")
    return tuple(int(hx[i:i + 2], 16) / 255.0 for i in (0, 2, 4))


def hex_to_rgb255(hx):
    hx = hx.lstrip("#")
    return tuple(int(hx[i:i + 2], 16) for i in (0, 2, 4))


def clamp01(t):
    return 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)


def ease_in_out_cubic(t):
    t = clamp01(t)
    return 4 * t * t * t if t < 0.5 else 1 - ((-2 * t + 2) ** 3) / 2


def ease_out_cubic(t):
    t = clamp01(t)
    return 1 - (1 - t) ** 3


def ease_in_out_sine(t):
    t = clamp01(t)
    return -(math.cos(math.pi * t) - 1) / 2


def lerp(a, b, t):
    return a + (b - a) * t


# --- Fixed global LUTs (zero per-tile seam mismatch!) ---
def _make_bc_lut(brightness, contrast, pivot):
    lut = []
    for v in range(256):
        out = pivot + (v * brightness - pivot) * contrast
        lut.append(0 if out < 0 else (255 if out > 255 else int(round(out))))
    return lut * 3


_BM_BC_LUT = _make_bc_lut(brightness=0.84, contrast=1.16, pivot=56.0)
_S2_BC_LUT = _make_bc_lut(brightness=0.90, contrast=1.12, pivot=71.0)


def color_grade_bm(im):
    return ImageEnhance.Color(im.point(_BM_BC_LUT)).enhance(0.92)


def color_grade_s2(im):
    return ImageEnhance.Color(im.point(_S2_BC_LUT)).enhance(0.96)


class TileStore:
    def __init__(self, base_dir, grader, max_z):
        self.base_dir = base_dir
        self.grader = grader
        self.max_z = max_z
        self.cache = {}
        self.avail = set()
        if os.path.isdir(base_dir):
            for zname in os.listdir(base_dir):
                zp = os.path.join(base_dir, zname)
                if not os.path.isdir(zp):
                    continue
                z = int(zname)
                for xname in os.listdir(zp):
                    xp = os.path.join(zp, xname)
                    if not os.path.isdir(xp):
                        continue
                    x = int(xname)
                    for fname in os.listdir(xp):
                        if fname.endswith(".jpg"):
                            self.avail.add((z, x, int(fname[:-4])))
        print(f"TileStore {os.path.basename(base_dir)}: {len(self.avail)} tiles indexed.")

    def load_raw(self, z, x, y):
        key = (z, x, y)
        if key in self.cache:
            return self.cache[key]
        if key not in self.avail:
            return None
        path = os.path.join(self.base_dir, str(z), str(x), f"{y}.jpg")
        try:
            im = self.grader(Image.open(path).convert("RGB"))
            if len(self.cache) > 1200:
                for k in list(self.cache.keys())[:300]:
                    del self.cache[k]
            self.cache[key] = im
            return im
        except Exception:
            return None

    def get_tile(self, z, x, y):
        im = self.load_raw(z, x, y)
        if im is not None:
            return im
        cur_z, cur_x, cur_y = z, x, y
        crop_scale = 1
        while cur_z > 4:
            cur_z -= 1
            cur_x >>= 1
            cur_y >>= 1
            crop_scale <<= 1
            parent = self.load_raw(cur_z, cur_x, cur_y)
            if parent is not None:
                sub_sz = 256 / crop_scale
                ox = (x % crop_scale) * sub_sz
                oy = (y % crop_scale) * sub_sz
                box = (int(ox), int(oy), max(int(ox) + 1, int(ox + sub_sz)), max(int(oy) + 1, int(oy + sub_sz)))
                return parent.crop(box).resize((256, 256), Image.Resampling.BICUBIC)
        return None


def make_s2_land_blend(s2_rgb, bm_rgb, opacity, cx, cy, zoom):
    """
    Blends Sentinel-2 cloudless over NASA Blue Marble bathymetry.
    At close zoom (>= 8.6) over Agra / Fatehpur Sikri, keeps full crisp S2 coverage
    (no 24°N seam appears inside a tight z10/z11 viewport). At mid zooms, feathers
    north of 21.6..24.0°N and outside [72.5..87.8°E] to erase EOX's 2016 mosaic edge.
    """
    if opacity <= 0.01:
        return bm_rgb
    sw, sh = W // 8, H // 8
    sm_s2 = s2_rgb.resize((sw, sh), Image.Resampling.BILINEAR)
    r, _g, _b = sm_s2.split()
    land_lut = [0] * 256
    for v in range(256):
        if v <= 16:
            land_lut[v] = int(255 * 0.12 * opacity)
        elif v <= 42:
            t = (v - 16) / 26.0
            land_lut[v] = int(255 * (0.12 + 0.88 * t) * opacity)
        else:
            land_lut[v] = int(255 * opacity)
    mask_sm = r.point(land_lut).filter(ImageFilter.GaussianBlur(radius=1.8))

    # Disable northern/box feathering when tightly zoomed inside a clean S2 tile patch
    if zoom < 8.6:
        _, ny_south = ll_to_norm(21.6, 80.0)
        _, ny_north = ll_to_norm(24.0, 80.0)
        nx_west, _ = ll_to_norm(18.0, 72.5)
        nx_west_in, _ = ll_to_norm(18.0, 74.5)
        nx_east_in, _ = ll_to_norm(18.0, 85.8)
        nx_east, _ = ll_to_norm(18.0, 87.8)
        scale = 256.0 * (2.0 ** zoom)
        y_top_n = cy - (H * 0.5) / scale
        x_left_n = cx - (W * 0.5) / scale
        x_right_n = cx + (W * 0.5) / scale
        if y_top_n < ny_south or x_left_n < nx_west_in or x_right_n > nx_east_in:
            row_w = []
            for py in range(sh):
                ny = cy + ((py + 0.5) * 8.0 - H * 0.5) / scale
                if ny <= ny_north:
                    rw = 0.0
                elif ny >= ny_south:
                    rw = 1.0
                else:
                    rw = (ny - ny_north) / (ny_south - ny_north)
                    rw = rw * rw * (3.0 - 2.0 * rw)
                row_w.append(rw)
            col_w = []
            for px in range(sw):
                nx = cx + ((px + 0.5) * 8.0 - W * 0.5) / scale
                if nx <= nx_west or nx >= nx_east:
                    cw = 0.0
                elif nx < nx_west_in:
                    t = (nx - nx_west) / (nx_west_in - nx_west)
                    cw = t * t * (3.0 - 2.0 * t)
                elif nx > nx_east_in:
                    t = (nx_east - nx) / (nx_east - nx_east_in)
                    cw = t * t * (3.0 - 2.0 * t)
                else:
                    cw = 1.0
                col_w.append(cw)
            geo_bytes = bytearray(sw * sh)
            mp = mask_sm.tobytes()
            idx = 0
            for py in range(sh):
                rw = row_w[py]
                if rw <= 0.0:
                    idx += sw
                    continue
                for px in range(sw):
                    geo_bytes[idx] = int(mp[idx] * rw * col_w[px])
                    idx += 1
            mask_sm = Image.frombytes("L", (sw, sh), bytes(geo_bytes))

    return Image.composite(s2_rgb, bm_rgb, mask_sm.resize((W, H), Image.Resampling.BILINEAR))


def render_basemap(store, cx, cy, zoom, base_rgb=(7, 16, 31)):
    tz = max(4, min(store.max_z, int(math.ceil(zoom))))
    n = 1 << tz
    tile_px = 256.0 * (2.0 ** (zoom - tz))
    world_px = n * tile_px
    cam_x, cam_y = cx * world_px, cy * world_px
    left, top = cam_x - W * 0.5, cam_y - H * 0.5
    right, bottom = left + W, top + H
    tx0 = max(0, int(math.floor(left / tile_px)))
    tx1 = min(n - 1, int(math.ceil(right / tile_px)))
    ty0 = max(0, int(math.floor(top / tile_px)))
    ty1 = min(n - 1, int(math.ceil(bottom / tile_px)))
    canvas = Image.new("RGB", ((tx1 - tx0 + 1) * 256, (ty1 - ty0 + 1) * 256), base_rgb)
    any_found = False
    for ty in range(ty0, ty1 + 1):
        for tx in range(tx0, tx1 + 1):
            t_im = store.get_tile(tz, tx, ty)
            if t_im is not None:
                canvas.paste(t_im, ((tx - tx0) * 256, (ty - ty0) * 256))
                any_found = True
    if not any_found:
        return Image.new("RGB", (W, H), base_rgb), False
    scale = 256.0 / tile_px
    cx0, cy0 = (left - tx0 * tile_px) * scale, (top - ty0 * tile_px) * scale
    cx1, cy1 = (right - tx0 * tile_px) * scale, (bottom - ty0 * tile_px) * scale
    return canvas.transform((W, H), Image.Transform.EXTENT, (cx0, cy0, cx1, cy1), resample=Image.Resampling.BILINEAR), True


def compute_camera_for_bbox(min_lat, max_lat, min_lon, max_lon, pad_top=0.19, pad_bot=0.26, pad_side=0.14, max_zoom=10.6, min_zoom=4.85):
    x0, y0 = ll_to_norm(max_lat, min_lon)
    x1, y1 = ll_to_norm(min_lat, max_lon)
    dx = max(1e-5, abs(x1 - x0))
    dy = max(1e-5, abs(y1 - y0))
    avail_w = W * (1.0 - 2.0 * pad_side)
    avail_h = H * (1.0 - pad_top - pad_bot)
    zx = math.log2(avail_w / (256.0 * dx))
    zy = math.log2(avail_h / (256.0 * dy))
    zoom = max(min_zoom, min(max_zoom, min(zx, zy)))
    mid_x, mid_y = (x0 + x1) * 0.5, (y0 + y1) * 0.5
    target_screen_y = H * (pad_top + (1.0 - pad_top - pad_bot) * 0.5)
    scale = 256.0 * (2.0 ** zoom)
    cy = mid_y + (H * 0.5 - target_screen_y) / scale
    return mid_x, cy, zoom


def build_flight_arc(p0_ll, p1_ll, steps=64, curve_dir=1.0):
    x0, y0 = ll_to_norm(*p0_ll)
    x1, y1 = ll_to_norm(*p1_ll)
    dx, dy = x1 - x0, y1 - y0
    dist = math.hypot(dx, dy)
    if dist < 1e-6:
        return [(x0, y0), (x1, y1)]
    nx, ny = -dy / dist, dx / dist
    bow = dist * 0.14 * curve_dir
    mx, my = (x0 + x1) * 0.5 + nx * bow, (y0 + y1) * 0.5 + ny * bow
    pts = []
    for i in range(steps + 1):
        t = i / steps
        mt = 1.0 - t
        pts.append((mt * mt * x0 + 2 * mt * t * mx + t * t * x1, mt * mt * y0 + 2 * mt * t * my + t * t * y1))
    return pts


def precompute_schedule(data):
    """
    Single source of truth for chapter timings, cameras, pins & audio cues!
    Imported directly by make_sfx_v1.py so video & SFX stay frame-accurate.
    """
    trips = data["trips"]
    ob = data["overall_bbox"]
    wide_cam = compute_camera_for_bbox(
        min(ob["min_lat"], 11.2), max(ob["max_lat"], 28.4),
        min(ob["min_lon"], 75.0), max(ob["max_lon"], 85.4),
        pad_top=0.18, pad_bot=0.29, pad_side=0.09, max_zoom=6.2, min_zoom=4.7,
    )
    snx, sny = ll_to_norm(data["start_place"]["lat"], data["start_place"]["lon"])
    start_cam = (snx, sny, wide_cam[2])

    flight_idx = 0
    t_cursor = T_INTRO_END
    pre = []
    zoom_caps = {"wide": 7.6, "regional": 9.3, "close": 10.6, "ultra": 11.3}

    for tr in trips:
        zhint = tr.get("zoom_hint", "regional")
        # Thoughtful, unhurried chapter durations (2.8s .. 5.4s!)
        dur = 2.6 + 0.34 * math.log1p(tr["dist_km"] / 90.0)
        if tr["has_flight"]:
            dur += 0.35
        if len(tr["legs"]) >= 4:
            dur += 0.45
        if tr["title"] == "Jagdalpur Waterfalls":
            dur = 5.6
        elif tr["title"] == "Parvathipuram – Rayagada":
            dur = 4.0
        elif tr["title"] == "Agra – Fatehpur Sikri":
            dur = 3.7
        elif tr["title"] == "Tirupati – Tirumala":
            dur = 3.4
        elif tr["title"] == "Naguru – Parvathipuram":
            dur = 3.3
        elif tr["title"] == "Naguru – Veeraghattam":
            dur = 2.9
        dur = round(dur, 2)

        t_start = t_cursor
        t_end = t_cursor + dur
        t_cursor = t_end

        legs_pre = []
        total_norm_len = 0.0
        for lg in tr["legs"]:
            if lg["type"] == "FLIGHT":
                lat_diff = lg["pts"][1][0] - lg["pts"][0][0]
                if abs(lat_diff) > 5:
                    curve_dir = -1.0 if lat_diff > 0 else 1.0
                else:
                    curve_dir = 1.0 if lg["pts"][1][1] > lg["pts"][0][1] else -1.0
                flight_idx += 1
                npts = build_flight_arc(lg["pts"][0], lg["pts"][1], steps=64, curve_dir=curve_dir)
            else:
                npts = [ll_to_norm(p[0], p[1]) for p in lg["pts"]]
            seg_len = sum(math.hypot(npts[k][0] - npts[k - 1][0], npts[k][1] - npts[k - 1][1]) for k in range(1, len(npts)))
            seg_len = max(seg_len, 1e-6)
            legs_pre.append({
                "type": lg["type"], "gap": lg["gap"], "dist_km": lg["dist_km"],
                "dur_h": lg.get("dur_h", 0.0), "npts": npts, "norm_len": seg_len,
                "start_frac": 0.0, "end_frac": 0.0,
            })
            total_norm_len += seg_len

        acc = 0.0
        for lp in legs_pre:
            lp["start_frac"] = acc / total_norm_len
            acc += lp["norm_len"]
            lp["end_frac"] = acc / total_norm_len

        bb = tr["bbox"]
        pad_side = 0.14 if zhint == "wide" else 0.17
        pad_top = 0.20 if zhint in ("close", "ultra") else 0.19
        pad_bot = 0.27 if zhint in ("close", "ultra") else 0.25
        cam = compute_camera_for_bbox(
            bb["min_lat"], bb["max_lat"], bb["min_lon"], bb["max_lon"],
            pad_top=pad_top, pad_bot=pad_bot, pad_side=pad_side,
            max_zoom=zoom_caps.get(zhint, 9.5), min_zoom=4.9,
        )

        # Gentle push-in during trace & hold (continuous end cam!)
        push_amt = 0.12 if zhint in ("close", "ultra") else 0.08
        end_cam = (cam[0], cam[1], cam[2] + push_amt)
        trans_frac = min(0.36, 1.05 / dur)
        draw_end = 0.90  # 10% quiet scenic hold on arrival

        pins = [{"name": sp["name"], "nx": ll_to_norm(sp["lat"], sp["lon"])[0], "ny": ll_to_norm(sp["lat"], sp["lon"])[1]} for sp in tr["stops"]]

        pre.append({
            **tr,
            "t_start": t_start,
            "t_end": t_end,
            "dur": dur,
            "trans_frac": trans_frac,
            "draw_end": draw_end,
            "rgb": hex_to_rgb(tr["color"]),
            "rgb255": hex_to_rgb255(tr["color"]),
            "legs_pre": legs_pre,
            "cam": cam,
            "end_cam": end_cam,
            "push_amt": push_amt,
            "pins": pins,
        })

    t_trips_end = t_cursor
    t_slide1_start = t_trips_end + FINALE_ZOOM_DUR
    t_slide2_start = t_slide1_start + FINALE_SLIDE1_DUR
    t_fade_start = t_slide2_start + FINALE_SLIDE2_DUR
    duration = t_fade_start + FINALE_FADE_DUR

    meta = {
        "wide_cam": wide_cam,
        "start_cam": start_cam,
        "t_intro_end": T_INTRO_END,
        "t_trips_end": t_trips_end,
        "t_slide1_start": t_slide1_start,
        "t_slide2_start": t_slide2_start,
        "t_fade_start": t_fade_start,
        "duration": duration,
        "total_frames": int(round(duration * FPS)),
    }
    return pre, meta


# --- Smooth camera interpolation with arced zoom-out mid-pan (ZERO jumpcuts!) ---
def get_camera(t, trips_pre, meta):
    wide_cam = meta["wide_cam"]
    start_cam = meta["start_cam"]
    t_intro_end = meta["t_intro_end"]
    t_trips_end = meta["t_trips_end"]

    intro_end_cam = (
        lerp(wide_cam[0], start_cam[0], 0.28),
        lerp(wide_cam[1], start_cam[1], 0.28),
        wide_cam[2] + 0.20,
    )
    if t < t_intro_end:
        u = ease_in_out_sine(t / t_intro_end)
        return (
            lerp(wide_cam[0], intro_end_cam[0], u),
            lerp(wide_cam[1], intro_end_cam[1], u),
            lerp(wide_cam[2] - 0.16, intro_end_cam[2], u),
        )

    if t >= t_trips_end:
        u = ease_in_out_cubic(min(1.0, (t - t_trips_end) / FINALE_ZOOM_DUR))
        last_cam = trips_pre[-1]["end_cam"]
        drift = 0.0 if t < t_trips_end + FINALE_ZOOM_DUR else 0.06 * ((t - t_trips_end - FINALE_ZOOM_DUR) / (meta["duration"] - t_trips_end - FINALE_ZOOM_DUR))
        return (
            lerp(last_cam[0], wide_cam[0], u),
            lerp(last_cam[1], wide_cam[1], u),
            lerp(last_cam[2], wide_cam[2] + drift, u),
        )

    prev_cam = intro_end_cam
    for tr in trips_pre:
        if t <= tr["t_end"]:
            u_trip = (t - tr["t_start"]) / tr["dur"]
            tf = tr["trans_frac"]
            if u_trip < tf:
                u = ease_in_out_cubic(u_trip / tf)
                # Arced zoom dip when travelling far across the map so swoops feel cinematic!
                dist_n = math.hypot(tr["cam"][0] - prev_cam[0], tr["cam"][1] - prev_cam[1])
                dip = min(2.2, dist_n * 38.0) * math.sin(math.pi * u)
                return (
                    lerp(prev_cam[0], tr["cam"][0], u),
                    lerp(prev_cam[1], tr["cam"][1], u),
                    max(4.75, lerp(prev_cam[2], tr["cam"][2], u) - dip),
                )
            push_u = (u_trip - tf) / max(0.01, 1.0 - tf)
            return tr["cam"][0], tr["cam"][1], tr["cam"][2] + tr["push_amt"] * ease_out_cubic(push_u)
        prev_cam = tr["end_cam"]
    return wide_cam


# --- Pre-rendered navy vignette & static header/credits layers ---
def build_navy_vignette():
    top_bot = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d1 = ImageDraw.Draw(top_bot)
    for y in range(470):
        t = 1.0 - y / 470.0
        d1.line([(0, y), (W, y)], fill=(5, 13, 28, int(230 * (t ** 1.55))))
    for y in range(1180, H):
        t = (y - 1180) / float(H - 1180)
        d1.line([(0, y), (W, y)], fill=(5, 13, 28, int(242 * (t ** 1.28))))
    sides = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d2 = ImageDraw.Draw(sides)
    for x in range(130):
        t = 1.0 - x / 130.0
        a = int(82 * (t ** 2.0))
        d2.line([(x, 0), (x, H)], fill=(5, 13, 28, a))
        d2.line([(W - 1 - x, 0), (W - 1 - x, H)], fill=(5, 13, 28, a))
    return Image.alpha_composite(top_bot, sides)


def load_fonts():
    return {
        "title": ImageFont.truetype(os.path.join(FONT_DIR, "BarlowCondensed-Bold.ttf"), 66),
        "month": ImageFont.truetype(os.path.join(FONT_DIR, "BarlowCondensed-Medium.ttf"), 34),
        "place": ImageFont.truetype(os.path.join(FONT_DIR, "BarlowCondensed-Bold.ttf"), 56),
        "sub": ImageFont.truetype(os.path.join(FONT_DIR, "BarlowCondensed-SemiBold.ttf"), 27),
        "meta": ImageFont.truetype(os.path.join(FONT_DIR, "BarlowCondensed-Medium.ttf"), 30),
        "chip": ImageFont.truetype(os.path.join(FONT_DIR, "BarlowCondensed-SemiBold.ttf"), 22),
        "badge": ImageFont.truetype(os.path.join(FONT_DIR, "BarlowCondensed-Bold.ttf"), 21),
        "km_big": ImageFont.truetype(os.path.join(FONT_DIR, "BarlowCondensed-ExtraBold.ttf"), 114),
        "km_unit": ImageFont.truetype(os.path.join(FONT_DIR, "BarlowCondensed-SemiBold.ttf"), 36),
        "stat_num": ImageFont.truetype(os.path.join(FONT_DIR, "BarlowCondensed-ExtraBold.ttf"), 58),
        "stat_lbl": ImageFont.truetype(os.path.join(FONT_DIR, "BarlowCondensed-SemiBold.ttf"), 22),
        "bar_lbl": ImageFont.truetype(os.path.join(FONT_DIR, "BarlowCondensed-Bold.ttf"), 28),
        "bar_val": ImageFont.truetype(os.path.join(FONT_DIR, "BarlowCondensed-SemiBold.ttf"), 26),
        "fact": ImageFont.truetype(os.path.join(FONT_DIR, "BarlowCondensed-Medium.ttf"), 24),
        "pin": ImageFont.truetype(os.path.join(FONT_DIR, "BarlowCondensed-SemiBold.ttf"), 27),
        "pin_sm": ImageFont.truetype(os.path.join(FONT_DIR, "BarlowCondensed-SemiBold.ttf"), 22),
        "credit": ImageFont.truetype(os.path.join(FONT_DIR, "BarlowCondensed-Regular.ttf"), 21),
    }


def draw_text_shadow(draw, xy, text, font, fill, anchor="lm", shadow_alpha=210, offset=(0, 2)):
    x, y = xy
    for dx, dy in ((-1.5, 0), (1.5, 0), (0, -1.5), (0, 1.5), (offset[0], offset[1] + 1)):
        draw.text((x + dx, y + dy), text, font=font, fill=(4, 10, 22, shadow_alpha), anchor=anchor)
    draw.text((x, y), text, font=font, fill=fill, anchor=anchor)


def build_static_hud(fonts):
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    td = ImageDraw.Draw(layer)
    draw_text_shadow(td, (W // 2, 114), "My Travel Timeline 2026", fonts["title"], (255, 255, 255, 255), anchor="mm", shadow_alpha=220)
    td.line([(W // 2 - 64, 206), (W // 2 + 64, 206)], fill=(255, 255, 255, 72), width=2)
    draw_text_shadow(td, (W // 2, 1838), CREDIT_LINE_1, fonts["credit"], (195, 210, 230, 195), anchor="mm", shadow_alpha=180)
    draw_text_shadow(td, (W // 2, 1866), CREDIT_LINE_2, fonts["credit"], (175, 192, 215, 175), anchor="mm", shadow_alpha=165)
    return layer


# --- Crisp PyCairo vector vehicle icons ---
def draw_plane(ctx, x, y, angle, size=24, shadow=True):
    def plane_path(c):
        c.new_path()
        c.move_to(size * 1.05, 0)
        c.curve_to(size * 0.72, -size * 0.14, size * 0.45, -size * 0.16, size * 0.15, -size * 0.16)
        c.line_to(-size * 0.12, -size * 0.98)
        c.line_to(-size * 0.34, -size * 0.92)
        c.line_to(-size * 0.22, -size * 0.16)
        c.line_to(-size * 0.68, -size * 0.12)
        c.line_to(-size * 0.90, -size * 0.44)
        c.line_to(-size * 1.04, -size * 0.40)
        c.line_to(-size * 0.90, -size * 0.06)
        c.line_to(-size * 1.02, 0)
        c.line_to(-size * 0.90, size * 0.06)
        c.line_to(-size * 1.04, size * 0.40)
        c.line_to(-size * 0.90, size * 0.44)
        c.line_to(-size * 0.68, size * 0.12)
        c.line_to(-size * 0.22, size * 0.16)
        c.line_to(-size * 0.34, size * 0.92)
        c.line_to(-size * 0.12, size * 0.98)
        c.line_to(size * 0.15, size * 0.16)
        c.curve_to(size * 0.45, size * 0.16, size * 0.72, size * 0.14, size * 1.05, 0)
        c.close_path()

    if shadow:
        ctx.save()
        ctx.translate(x + 3, y + 6)
        ctx.rotate(angle)
        plane_path(ctx)
        ctx.set_source_rgba(0, 0, 0, 0.48)
        ctx.fill()
        ctx.restore()
    ctx.save()
    ctx.translate(x, y)
    ctx.rotate(angle)
    plane_path(ctx)
    ctx.set_source_rgba(1, 1, 1, 0.28)
    ctx.set_line_width(6.0)
    ctx.stroke_preserve()
    ctx.set_source_rgba(1, 1, 1, 0.98)
    ctx.fill()
    ctx.restore()


def _round_rect(ctx, x, y, w, h, r):
    ctx.new_sub_path()
    ctx.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    ctx.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    ctx.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    ctx.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    ctx.close_path()


def draw_mode_glyph(ctx, mode, x, y, s=11.0, color=(1, 1, 1, 1)):
    """Draws an upright crisp minimal silhouette for TRAIN / BUS / CAR / BIKE / FLIGHT."""
    ctx.save()
    ctx.translate(x, y)
    ctx.set_source_rgba(*color)
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)

    if mode == "FLIGHT":
        ctx.rotate(-math.pi / 4)
        ctx.new_path()
        ctx.move_to(s * 1.0, 0)
        ctx.line_to(s * 0.25, -s * 0.17)
        ctx.line_to(-s * 0.18, -s * 0.95)
        ctx.line_to(-s * 0.36, -s * 0.85)
        ctx.line_to(-s * 0.18, -s * 0.15)
        ctx.line_to(-s * 0.72, -s * 0.12)
        ctx.line_to(-s * 0.92, -s * 0.42)
        ctx.line_to(-s * 1.02, -s * 0.36)
        ctx.line_to(-s * 0.88, 0)
        ctx.line_to(-s * 1.02, s * 0.36)
        ctx.line_to(-s * 0.92, s * 0.42)
        ctx.line_to(-s * 0.72, s * 0.12)
        ctx.line_to(-s * 0.18, s * 0.15)
        ctx.line_to(-s * 0.36, s * 0.85)
        ctx.line_to(-s * 0.18, s * 0.95)
        ctx.line_to(s * 0.25, s * 0.17)
        ctx.close_path()
        ctx.fill()

    elif mode == "TRAIN":
        # Classic front-view train with windshield, twin headlights & rail ties
        _round_rect(ctx, -s * 0.62, -s * 0.88, s * 1.24, s * 1.42, s * 0.28)
        ctx.fill()
        ctx.set_source_rgba(0.05, 0.09, 0.18, 0.95)
        _round_rect(ctx, -s * 0.44, -s * 0.56, s * 0.88, s * 0.50, s * 0.10)
        ctx.fill()
        ctx.arc(-s * 0.30, s * 0.24, s * 0.12, 0, 2 * math.pi)
        ctx.fill()
        ctx.arc(s * 0.30, s * 0.24, s * 0.12, 0, 2 * math.pi)
        ctx.fill()
        # Rail legs
        ctx.set_source_rgba(*color)
        ctx.set_line_width(max(1.8, s * 0.19))
        ctx.move_to(-s * 0.34, s * 0.54)
        ctx.line_to(-s * 0.62, s * 0.92)
        ctx.move_to(s * 0.34, s * 0.54)
        ctx.line_to(s * 0.62, s * 0.92)
        ctx.stroke()

    elif mode == "BUS":
        # Side-view sleek coach bus with windows & wheels
        _round_rect(ctx, -s * 0.98, -s * 0.62, s * 1.96, s * 1.02, s * 0.22)
        ctx.fill()
        ctx.set_source_rgba(0.05, 0.09, 0.18, 0.92)
        for wx in (-0.72, -0.22, 0.28):
            _round_rect(ctx, s * wx, -s * 0.42, s * 0.38, s * 0.36, s * 0.06)
            ctx.fill()
        ctx.set_source_rgba(*color)
        for cx_w in (-0.54, 0.54):
            ctx.new_path()
            ctx.arc(s * cx_w, s * 0.46, s * 0.25, 0, 2 * math.pi)
            ctx.fill()
            ctx.set_source_rgba(0.05, 0.09, 0.18, 0.95)
            ctx.new_path()
            ctx.arc(s * cx_w, s * 0.46, s * 0.10, 0, 2 * math.pi)
            ctx.fill()
            ctx.set_source_rgba(*color)

    elif mode == "CAR":
        # Crisp side-view modern car silhouette
        ctx.new_path()
        ctx.move_to(-s * 0.96, s * 0.28)
        ctx.line_to(-s * 0.96, -s * 0.04)
        ctx.line_to(-s * 0.62, -s * 0.14)
        ctx.line_to(-s * 0.34, -s * 0.56)
        ctx.line_to(s * 0.34, -s * 0.56)
        ctx.line_to(s * 0.66, -s * 0.12)
        ctx.line_to(s * 0.96, -s * 0.02)
        ctx.line_to(s * 0.96, s * 0.28)
        ctx.close_path()
        ctx.fill()
        # Windows cutout
        ctx.set_source_rgba(0.05, 0.09, 0.18, 0.92)
        ctx.new_path()
        ctx.move_to(-s * 0.46, -s * 0.12)
        ctx.line_to(-s * 0.26, -s * 0.42)
        ctx.line_to(s * 0.24, -s * 0.42)
        ctx.line_to(s * 0.46, -s * 0.12)
        ctx.close_path()
        ctx.fill()
        # Wheels
        ctx.set_source_rgba(*color)
        for cx_w in (-0.54, 0.54):
            ctx.new_path()
            ctx.arc(s * cx_w, s * 0.34, s * 0.25, 0, 2 * math.pi)
            ctx.fill()
            ctx.set_source_rgba(0.05, 0.09, 0.18, 0.95)
            ctx.new_path()
            ctx.arc(s * cx_w, s * 0.34, s * 0.10, 0, 2 * math.pi)
            ctx.fill()
            ctx.set_source_rgba(*color)

    elif mode == "BIKE":
        # Crisp two-wheeler motorcycle silhouette
        ctx.set_line_width(max(1.8, s * 0.18))
        # Wheels
        for cx_w in (-0.64, 0.64):
            ctx.new_path()
            ctx.arc(s * cx_w, s * 0.32, s * 0.32, 0, 2 * math.pi)
            ctx.stroke()
        # Frame + fuel tank + handlebar
        ctx.new_path()
        ctx.move_to(-s * 0.64, s * 0.32)
        ctx.line_to(-s * 0.22, -s * 0.08)
        ctx.line_to(s * 0.28, -s * 0.10)
        ctx.line_to(s * 0.64, s * 0.32)
        ctx.stroke()
        ctx.new_path()
        ctx.move_to(s * 0.28, -s * 0.10)
        ctx.line_to(s * 0.42, -s * 0.52)
        ctx.line_to(s * 0.16, -s * 0.54)
        ctx.stroke()
        # Seat bar
        ctx.new_path()
        ctx.move_to(-s * 0.42, -s * 0.14)
        ctx.line_to(-s * 0.05, -s * 0.14)
        ctx.stroke()
        # Tiny rider silhouette dot + lean line
        ctx.new_path()
        ctx.arc(-s * 0.02, -s * 0.66, s * 0.16, 0, 2 * math.pi)
        ctx.fill()
        ctx.new_path()
        ctx.move_to(-s * 0.06, -s * 0.48)
        ctx.line_to(s * 0.22, -s * 0.40)
        ctx.stroke()

    ctx.restore()


def draw_vehicle_badge(ctx, x, y, mode, rgb, angle=0.0):
    if mode == "FLIGHT":
        draw_plane(ctx, x, y, angle, size=23, shadow=True)
        return
    r, g, b = rgb
    # Outer glow halo
    ctx.new_path()
    ctx.arc(x, y, 27, 0, 2 * math.pi)
    ctx.set_source_rgba(r, g, b, 0.26)
    ctx.fill()
    # Dark navy crisp circle backing
    ctx.new_path()
    ctx.arc(x, y, 20, 0, 2 * math.pi)
    ctx.set_source_rgba(0.03, 0.08, 0.16, 0.94)
    ctx.fill()
    ctx.set_line_width(3.0)
    ctx.set_source_rgba(r, g, b, 0.98)
    ctx.stroke()
    # Crisp white icon inside
    draw_mode_glyph(ctx, mode, x, y, s=11.0, color=(1, 1, 1, 0.98))


def build_mode_chip_icon(mode, size=24):
    """Pre-renders crisp RGBA icon for lower-third mode chips."""
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
    c = cairo.Context(surf)
    col = MODE_COLORS.get(mode, (220, 235, 255))
    draw_mode_glyph(c, mode, size * 0.5, size * 0.5, s=size * 0.36, color=(col[0] / 255, col[1] / 255, col[2] / 255, 1.0))
    return Image.frombuffer("RGBA", (size, size), bytes(surf.get_data()), "raw", "BGRA", 0, 1).copy()


def partial_polyline(npts, p):
    if p <= 0.0 or len(npts) < 2:
        return [], None, 0.0
    if p >= 1.0:
        return npts, npts[-1], math.atan2(npts[-1][1] - npts[-2][1], npts[-1][0] - npts[-2][0])
    segs = [math.hypot(npts[i][0] - npts[i - 1][0], npts[i][1] - npts[i - 1][1]) for i in range(1, len(npts))]
    target = sum(segs) * p
    out = [npts[0]]
    acc = 0.0
    ang = 0.0
    for i, d in enumerate(segs):
        if acc + d >= target:
            t = (target - acc) / d if d > 1e-12 else 0.0
            px, py = lerp(npts[i][0], npts[i + 1][0], t), lerp(npts[i][1], npts[i + 1][1], t)
            out.append((px, py))
            return out, (px, py), math.atan2(npts[i + 1][1] - npts[i][1], npts[i + 1][0] - npts[i][0])
        acc += d
        out.append(npts[i + 1])
        ang = math.atan2(npts[i + 1][1] - npts[i][1], npts[i + 1][0] - npts[i][0])
    return out, out[-1], ang


def draw_glow_path(ctx, pts_scr, rgb, alpha, width_core, is_gap=False, is_flight=False, is_train=False):
    if len(pts_scr) < 2:
        return

    def trace():
        ctx.new_path()
        ctx.move_to(pts_scr[0][0], pts_scr[0][1])
        for px, py in pts_scr[1:]:
            ctx.line_to(px, py)

    ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    r, g, b = rgb

    if is_gap:
        ctx.set_dash([11, 10])
        trace()
        ctx.set_source_rgba(r, g, b, alpha * 0.28)
        ctx.set_line_width(width_core * 2.2)
        ctx.stroke()
        trace()
        ctx.set_source_rgba(r, g, b, alpha * 0.85)
        ctx.set_line_width(width_core * 0.85)
        ctx.stroke()
        ctx.set_dash([])
        return

    if is_flight:
        trace()
        ctx.set_source_rgba(r, g, b, alpha * 0.16)
        ctx.set_line_width(width_core * 5.0)
        ctx.stroke()
        trace()
        ctx.set_source_rgba(r, g, b, alpha * 0.34)
        ctx.set_line_width(width_core * 2.4)
        ctx.stroke()
        ctx.set_dash([10, 7])
        trace()
        ctx.set_source_rgba(min(1, r * 0.6 + 0.4), min(1, g * 0.6 + 0.4), min(1, b * 0.6 + 0.4), alpha * 0.96)
        ctx.set_line_width(width_core * 1.05)
        ctx.stroke()
        ctx.set_dash([])
        return

    trace()
    ctx.set_source_rgba(r, g, b, alpha * 0.15)
    ctx.set_line_width(width_core * 5.2)
    ctx.stroke()
    trace()
    ctx.set_source_rgba(r, g, b, alpha * 0.34)
    ctx.set_line_width(width_core * 2.5)
    ctx.stroke()
    trace()
    ctx.set_source_rgba(r, g, b, alpha * 0.96)
    ctx.set_line_width(width_core)
    ctx.stroke()
    if is_train:
        # Subtle railway-tie dashed white inner glint so train tracks look distinct!
        ctx.set_dash([6, 9])
        trace()
        ctx.set_source_rgba(1.0, 1.0, 1.0, alpha * 0.72)
        ctx.set_line_width(max(1.2, width_core * 0.42))
        ctx.stroke()
        ctx.set_dash([])
    else:
        trace()
        ctx.set_source_rgba(1.0, 1.0, 1.0, alpha * 0.56)
        ctx.set_line_width(max(0.9, width_core * 0.34))
        ctx.stroke()


def place_pins_collision_free(draw, pins, cx, cy, zoom, font, alpha=255):
    if alpha <= 5:
        return
    placed_boxes = []
    min_x, max_x = 68, W - 68
    min_y, max_y = 246, 1380

    # Custom preference hints for tight clusters (e.g. Bastar waterfalls!)
    prefer_dir = {
        "Tamda Ghumar Falls": "left_up",
        "Mendri Ghumar Falls": "right_down",
        "Chitrakote Falls": "above",
        "Tirathgarh Falls": "right",
        "Parvathipuram": "left",
        "Naguru": "right",
    }

    for pin in pins:
        sx, sy = norm_to_screen(pin["nx"], pin["ny"], cx, cy, zoom)
        if not (min_x <= sx <= max_x and min_y <= sy <= max_y):
            continue
        name = pin["name"]
        bb = draw.textbbox((0, 0), name, font=font)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        cands = {
            "right": (sx + 15, sy, "lm", sx + 13, sy - th * 0.6, sx + 17 + tw, sy + th * 0.6),
            "left": (sx - 15, sy, "rm", sx - 17 - tw, sy - th * 0.6, sx - 13, sy + th * 0.6),
            "above": (sx, sy - 16, "mb", sx - tw * 0.52, sy - 18 - th, sx + tw * 0.52, sy - 14),
            "below": (sx, sy + 16, "mt", sx - tw * 0.52, sy + 14, sx + tw * 0.52, sy + 18 + th),
            "left_up": (sx - 14, sy - 14, "rb", sx - 16 - tw, sy - 16 - th, sx - 12, sy - 12),
            "right_down": (sx + 14, sy + 14, "lt", sx + 12, sy + 12, sx + 16 + tw, sy + 16 + th),
        }
        order = ["right", "left", "above", "below", "left_up", "right_down"]
        pd = prefer_dir.get(name)
        if pd and pd in order:
            order.remove(pd)
            order.insert(0, pd)

        chosen = None
        for key in order:
            lx, ly, anch, bx0, by0, bx1, by1 = cands[key]
            if bx0 < 20 or bx1 > W - 20 or by0 < 218 or by1 > 1410:
                continue
            if any(not (bx1 < ox0 - 4 or bx0 > ox1 + 4 or by1 < oy0 - 4 or by0 > oy1 + 4) for ox0, oy0, ox1, oy1 in placed_boxes):
                continue
            chosen = (lx, ly, anch, (bx0, by0, bx1, by1))
            break
        if chosen is None:
            continue
        placed_boxes.append(chosen[3])
        draw.ellipse((sx - 9, sy - 9, sx + 9, sy + 9), fill=(5, 13, 28, int(alpha * 0.85)))
        draw.ellipse((sx - 5, sy - 5, sx + 5, sy + 5), fill=(255, 255, 255, alpha))
        draw_text_shadow(draw, (chosen[0], chosen[1]), name, font, fill=(255, 255, 255, alpha), anchor=chosen[2], shadow_alpha=int(alpha * 0.92))


def main():
    t0_wall = time.time()
    print("Loading trips_data_v1.json...")
    with open(DATA_FILE, encoding="utf-8") as f:
        data = json.load(f)

    trips_pre, meta = precompute_schedule(data)
    summary = data["summary"]
    start_place = data["start_place"]
    duration = meta["duration"]
    total_frames = meta["total_frames"]
    t_intro_end = meta["t_intro_end"]
    t_trips_end = meta["t_trips_end"]
    t_slide1 = meta["t_slide1_start"]
    t_slide2 = meta["t_slide2_start"]
    t_fade_start = meta["t_fade_start"]

    print(f"V1 Schedule: {len(trips_pre)} chapters | {duration:.1f}s ({total_frames} frames @ {FPS}fps)")

    unique_pins = []
    for p in data["unique_pins"]:
        if p["priority"] < 46:
            continue
        nx, ny = ll_to_norm(p["lat"], p["lon"])
        unique_pins.append({"name": p["name"], "nx": nx, "ny": ny, "priority": p["priority"]})

    bm_store = TileStore(BM_DIR, color_grade_bm, max_z=7)
    s2_store = TileStore(S2_DIR, color_grade_s2, max_z=11)
    fonts = load_fonts()
    vignette = build_navy_vignette()
    static_hud = build_static_hud(fonts)
    mode_icons = {m: build_mode_chip_icon(m, size=24) for m in ("FLIGHT", "TRAIN", "BUS", "CAR", "BIKE")}

    preview_mode = "--preview" in sys.argv
    if preview_mode:
        # Pick rich representative frames across zoomed chapters + finale slides!
        by_title = {}
        for tr in trips_pre:
            by_title.setdefault(tr["title"], tr)
        pts = [1.5]
        for key in ("Agra – Fatehpur Sikri", "Tirupati – Tirumala", "Parvathipuram – Rayagada", "Jagdalpur Waterfalls", "Naguru – Parvathipuram"):
            if key in by_title:
                tr = by_title[key]
                pts.append(tr["t_start"] + tr["dur"] * 0.80)
        pts.extend([t_slide1 + 2.5, t_slide2 + 2.5])
        frame_indices = [int(round(pt * FPS)) for pt in pts]
        preview_dir = os.path.join(ROOT, "_work", "preview_v1")
        os.makedirs(preview_dir, exist_ok=True)
        proc = None
        print(f"PREVIEW mode -> saving {len(frame_indices)} frames to {preview_dir}")
    else:
        frame_indices = list(range(total_frames))
        has_sfx = os.path.exists(SFX_WAV)
        ffmpeg_cmd = [
            "ffmpeg", "-y",
            "-f", "rawvideo", "-vcodec", "rawvideo",
            "-s", f"{W}x{H}", "-pix_fmt", "rgb24", "-r", str(FPS),
            "-i", "-",
        ]
        if has_sfx:
            ffmpeg_cmd.extend(["-i", SFX_WAV, "-c:a", "aac", "-b:a", "192k", "-shortest"])
        else:
            print("  NOTE: No _work/sfx_v1.wav found; rendering silent MP4.")
            ffmpeg_cmd.append("-an")
        ffmpeg_cmd.extend([
            "-c:v", "libx264", "-preset", "fast", "-crf", "18",
            "-pix_fmt", "yuv420p", "-movflags", "+faststart",
            OUT_MP4,
        ])
        print(f"Starting ffmpeg render -> {OUT_MP4} (sfx={'YES' if has_sfx else 'NO'})...")
        proc = subprocess.Popen(ffmpeg_cmd, stdin=subprocess.PIPE)

    cairo_surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H)
    ctx = cairo.Context(cairo_surface)
    navy_tint = Image.new("RGB", (W, H), (10, 24, 52))
    black_frame = Image.new("RGB", (W, H), (0, 0, 0))
    start_nx, start_ny = ll_to_norm(start_place["lat"], start_place["lon"])

    for fi in frame_indices:
        t = fi / FPS
        cx, cy, zoom = get_camera(t, trips_pre, meta)

        # 1. Seamless basemap
        bm_img, _ = render_basemap(bm_store, cx, cy, zoom)
        s2_opacity = clamp01((zoom - 6.32) / 1.15)
        if s2_opacity > 0.02:
            s2_img, has_s2 = render_basemap(s2_store, cx, cy, zoom)
            base_rgb = make_s2_land_blend(s2_img, bm_img, s2_opacity, cx, cy, zoom) if has_s2 else bm_img
        else:
            base_rgb = bm_img

        if zoom < 6.4:
            tint_amt = lerp(0.11, 0.02, clamp01((zoom - 4.8) / 1.6))
            base_rgb = Image.blend(base_rgb, navy_tint, tint_amt)

        # 2. Vector routes & moving vehicle icons (PyCairo)
        ctx.save()
        ctx.set_operator(cairo.OPERATOR_CLEAR)
        ctx.paint()
        ctx.restore()

        active_trip = None
        cum_km_now = 0.0
        head_info = None
        active_pins = []

        if t < t_intro_end:
            sx, sy = norm_to_screen(start_nx, start_ny, cx, cy, zoom)
            pulse = (t % 1.35) / 1.35
            ctx.new_path()
            ctx.arc(sx, sy, 10 + 38 * pulse, 0, 2 * math.pi)
            ctx.set_source_rgba(0.35, 0.85, 1.0, (1.0 - pulse) * 0.72)
            ctx.set_line_width(3.0)
            ctx.stroke()
            ctx.new_path()
            ctx.arc(sx, sy, 14, 0, 2 * math.pi)
            ctx.set_source_rgba(0.35, 0.85, 1.0, 0.25)
            ctx.fill()
            active_pins = [{"name": start_place["name"], "nx": start_nx, "ny": start_ny}]

        elif t < t_trips_end:
            for tr in trips_pre:
                if t > tr["t_end"]:
                    for lp in tr["legs_pre"]:
                        pts_scr = [norm_to_screen(nx, ny, cx, cy, zoom) for nx, ny in lp["npts"]]
                        draw_glow_path(ctx, pts_scr, tr["rgb"], alpha=0.28, width_core=2.5, is_gap=lp["gap"], is_flight=(lp["type"] == "FLIGHT"), is_train=(lp["type"] == "TRAIN"))
                    cum_km_now += tr["dist_km"]
                elif tr["t_start"] <= t <= tr["t_end"]:
                    active_trip = tr
                    u_trip = (t - tr["t_start"]) / tr["dur"]
                    tf = tr["trans_frac"]
                    de = tr["draw_end"]
                    # Smooth route draw after camera finishes most of its swoop
                    draw_start = tf * 0.42
                    draw_p = ease_in_out_sine(clamp01((u_trip - draw_start) / max(0.05, de - draw_start)))

                    trip_km_done = 0.0
                    for lp in tr["legs_pre"]:
                        if draw_p <= lp["start_frac"]:
                            continue
                        sub_p = 1.0 if draw_p >= lp["end_frac"] else (draw_p - lp["start_frac"]) / max(1e-6, lp["end_frac"] - lp["start_frac"])
                        part, h_pt, h_ang = partial_polyline(lp["npts"], sub_p)
                        pts_scr = [norm_to_screen(nx, ny, cx, cy, zoom) for nx, ny in part]
                        w_core = 5.0 if tr.get("zoom_hint") in ("close", "ultra") else 4.3
                        draw_glow_path(ctx, pts_scr, tr["rgb"], alpha=1.0, width_core=w_core, is_gap=lp["gap"], is_flight=(lp["type"] == "FLIGHT"), is_train=(lp["type"] == "TRAIN"))
                        trip_km_done += lp["dist_km"] * sub_p
                        if h_pt is not None and draw_p < 0.999:
                            hsx, hsy = norm_to_screen(h_pt[0], h_pt[1], cx, cy, zoom)
                            head_info = (hsx, hsy, h_ang, tr["rgb"], lp["type"])
                    cum_km_now += trip_km_done

                    # Reveal pins gracefully along route progress
                    active_pins = [tr["pins"][0]]
                    n_p = len(tr["pins"])
                    for pi in range(1, n_p):
                        thresh = 0.25 + 0.58 * (pi / max(1, n_p - 1))
                        if draw_p >= thresh * 0.85 or u_trip >= de:
                            active_pins.append(tr["pins"][pi])
                    break

            if head_info is not None:
                hsx, hsy, hang, hrgb, hmode = head_info
                draw_vehicle_badge(ctx, hsx, hsy, hmode, hrgb, angle=hang)

        else:
            cum_km_now = summary["chapter_km"]
            bright_u = ease_out_cubic(min(1.0, (t - t_trips_end) / 1.6))
            route_alpha = lerp(0.50, 0.88, bright_u)
            for tr in trips_pre:
                for lp in tr["legs_pre"]:
                    pts_scr = [norm_to_screen(nx, ny, cx, cy, zoom) for nx, ny in lp["npts"]]
                    draw_glow_path(ctx, pts_scr, tr["rgb"], alpha=route_alpha, width_core=2.9, is_gap=lp["gap"], is_flight=(lp["type"] == "FLIGHT"), is_train=(lp["type"] == "TRAIN"))
            active_pins = unique_pins

        route_rgba = Image.frombuffer("RGBA", (W, H), bytes(cairo_surface.get_data()), "raw", "BGRA", 0, 1).copy()

        frame = Image.alpha_composite(base_rgb.convert("RGBA"), vignette)
        frame = Image.alpha_composite(frame, route_rgba)
        frame = Image.alpha_composite(frame, static_hud)

        # 3. Dynamic text, pins, mode chips & rich 2-slide finale summary
        txt_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        td = ImageDraw.Draw(txt_layer)

        if t < t_intro_end:
            pin_a = int(255 * ease_out_cubic(min(1.0, t / 0.7)))
            place_pins_collision_free(td, active_pins, cx, cy, zoom, fonts["pin"], alpha=pin_a)
            draw_text_shadow(td, (W // 2, 174), "January – December 2026", fonts["month"], (210, 224, 244, 240), anchor="mm", shadow_alpha=195)
            intro_a = int(255 * ease_out_cubic(min(1.0, t / 0.65)))
            draw_text_shadow(td, (76, 1520), start_place["name"], fonts["place"], (120, 215, 255, intro_a), anchor="lm")
            draw_text_shadow(td, (76, 1578), "1 Jan 2026  ·  Starting point", fonts["meta"], (220, 230, 245, int(intro_a * 0.92)), anchor="lm")
            draw_text_shadow(td, (76, 1682), "0", fonts["km_big"], (255, 255, 255, intro_a), anchor="lm")
            km_w = td.textbbox((0, 0), "0", font=fonts["km_big"])[2]
            draw_text_shadow(td, (76 + km_w + 18, 1702), "km travelled", fonts["km_unit"], (210, 224, 244, int(intro_a * 0.9)), anchor="lm")

        elif t < t_trips_end and active_trip is not None:
            place_pins_collision_free(td, active_pins, cx, cy, zoom, fonts["pin"], alpha=252)
            draw_text_shadow(td, (W // 2, 174), active_trip["month_label"], fonts["month"], (210, 224, 244, 240), anchor="mm", shadow_alpha=195)

            r255, g255, b255 = active_trip["rgb255"]
            u_trip = (t - active_trip["t_start"]) / active_trip["dur"]
            la = int(255 * clamp01(u_trip / 0.14))

            # Optional small glowing badge pill above title (e.g. "4 Waterfalls · Close-Up", "59 legs in 2026")
            if active_trip.get("badge"):
                btxt = active_trip["badge"].upper()
                bw = td.textbbox((0, 0), btxt, font=fonts["badge"])[2] + 24
                td.rounded_rectangle([(78, 1424), (78 + bw, 1456)], radius=14, fill=(r255, g255, b255, int(la * 0.22)), outline=(r255, g255, b255, int(la * 0.85)), width=2)
                td.text((78 + bw * 0.5, 1440), btxt, font=fonts["badge"], fill=(255, 255, 255, la), anchor="mm")

            # Vertical accent bar
            td.rounded_rectangle([(56, 1474), (63, 1732)], radius=3, fill=(r255, g255, b255, la))
            draw_text_shadow(td, (78, 1498), active_trip["title"], fonts["place"], (r255, g255, b255, la), anchor="lm")
            meta_txt = f"{active_trip['date_label']}  ·  {active_trip['dist_km']:,.0f} km  ·  {active_trip['dur_h']:.1f} hrs"
            if active_trip.get("subtitle"):
                meta_txt = f"{active_trip['subtitle']}  ·  {active_trip['date_label']}  ·  {active_trip['dist_km']:,.0f} km"
            draw_text_shadow(td, (78, 1550), meta_txt, fonts["meta"], (225, 234, 246, int(la * 0.94)), anchor="lm")

            # Mode chips row (Flight / Train / Bus / Car / Bike icons!)
            chip_x = 78
            for md in active_trip["modes"]:
                lbl = MODE_LABELS.get(md, md)
                mc = MODE_COLORS.get(md, (220, 235, 255))
                lw = td.textbbox((0, 0), lbl, font=fonts["chip"])[2]
                cw = 34 + lw + 16
                td.rounded_rectangle([(chip_x, 1578), (chip_x + cw, 1612)], radius=15, fill=(10, 22, 44, int(la * 0.85)), outline=(mc[0], mc[1], mc[2], int(la * 0.80)), width=2)
                ic = mode_icons[md]
                if la < 250:
                    r_i, g_i, b_i, a_i = ic.split()
                    ic = Image.merge("RGBA", (r_i, g_i, b_i, a_i.point(lambda v: int(v * la / 255))))
                txt_layer.alpha_composite(ic, (chip_x + 7, 1583))
                td.text((chip_x + 36, 1595), lbl, font=fonts["chip"], fill=(245, 250, 255, la), anchor="lm")
                chip_x += cw + 10

            # Running odometer
            km_str = f"{cum_km_now:,.0f}"
            draw_text_shadow(td, (78, 1682), km_str, fonts["km_big"], (255, 255, 255, 255), anchor="lm")
            km_w = td.textbbox((0, 0), km_str, font=fonts["km_big"])[2]
            draw_text_shadow(td, (78 + km_w + 18, 1702), "km travelled", fonts["km_unit"], (210, 224, 244, 235), anchor="lm")

            # Bottom progress bar
            overall_p = clamp01((t - t_intro_end) / (t_trips_end - t_intro_end))
            bar_x0, bar_x1, bar_y = 78, W - 78, 1778
            td.rounded_rectangle([(bar_x0, bar_y), (bar_x1, bar_y + 5)], radius=3, fill=(255, 255, 255, 42))
            td.rounded_rectangle([(bar_x0, bar_y), (int(lerp(bar_x0, bar_x1, overall_p)), bar_y + 5)], radius=3, fill=(r255, g255, b255, 225))

        else:
            # Finale wide overview!
            pin_a = int(255 * ease_out_cubic(min(1.0, (t - t_trips_end - 0.6) / 1.1)))
            place_pins_collision_free(td, active_pins, cx, cy, zoom, fonts["pin_sm"], alpha=pin_a)
            draw_text_shadow(td, (W // 2, 174), f"January – November 2026  ·  {summary['states_count']} States  ·  {summary['cities_count']} Cities & Towns", fonts["month"], (210, 224, 244, 242), anchor="mm", shadow_alpha=195)

            if t >= t_slide1 - 0.25:
                card_in = ease_out_cubic(clamp01((t - (t_slide1 - 0.25)) / 0.85))
                dy = int(28 * (1.0 - card_in))
                card = (46, 1388 + dy, W - 46, 1776 + dy)
                td.rounded_rectangle(card, radius=26, fill=(7, 17, 36, int(222 * card_in)), outline=(255, 255, 255, int(52 * card_in)), width=2)

                # Crossfade Slide 1 (Totals) -> Slide 2 (Modes & Highlights)
                s1_a = card_in * (1.0 - ease_in_out_sine(clamp01((t - (t_slide2 - 0.45)) / 0.65)))
                s2_a = ease_in_out_sine(clamp01((t - (t_slide2 - 0.25)) / 0.65))

                if s1_a > 0.02:
                    ia = int(255 * s1_a)
                    tot_str = f"{summary['chapter_km']:,.0f}"
                    draw_text_shadow(td, (W // 2 - 42, 1466 + dy), tot_str, fonts["km_big"], (255, 255, 255, ia), anchor="rm")
                    draw_text_shadow(td, (W // 2 - 22, 1456 + dy), "km across", fonts["km_unit"], (130, 218, 255, ia), anchor="lm")
                    draw_text_shadow(td, (W // 2 - 22, 1496 + dy), f"{summary['trip_count']} journeys · {summary['travel_days']} days", fonts["meta"], (205, 222, 242, int(ia * 0.92)), anchor="lm")
                    td.line([(92, 1538 + dy), (W - 92, 1538 + dy)], fill=(255, 255, 255, int(44 * s1_a)), width=2)

                    grid_items = [
                        (W // 2 - 310, 1598 + dy, str(summary["places_visited"]), "PLACES VISITED"),
                        (W // 2,       1598 + dy, str(summary["cities_count"]),   "CITIES & TOWNS"),
                        (W // 2 + 310, 1598 + dy, str(summary["states_count"]),   "STATES"),
                        (W // 2 - 310, 1712 + dy, f"{summary['travel_hours']:.0f}", "TRAVEL HOURS"),
                        (W // 2,       1712 + dy, str(summary["stays_away"]),     "STAYS AWAY"),
                        (W // 2 + 310, 1712 + dy, f"{summary['walking_km']:.0f} km", "WALKED IN 2026"),
                    ]
                    for gx, gy, val, lbl in grid_items:
                        draw_text_shadow(td, (gx, gy - 16), val, fonts["stat_num"], (255, 255, 255, ia), anchor="mm")
                        draw_text_shadow(td, (gx, gy + 26), lbl, fonts["stat_lbl"], (175, 206, 238, int(ia * 0.92)), anchor="mm")
                    td.line([(92, 1654 + dy), (W - 92, 1654 + dy)], fill=(255, 255, 255, int(28 * s1_a)), width=1)
                    td.line([(W // 2 - 155, 1564 + dy), (W // 2 - 155, 1748 + dy)], fill=(255, 255, 255, int(28 * s1_a)), width=1)
                    td.line([(W // 2 + 155, 1564 + dy), (W // 2 + 155, 1748 + dy)], fill=(255, 255, 255, int(28 * s1_a)), width=1)

                if s2_a > 0.02:
                    ia = int(255 * s2_a)
                    bar_prog = ease_out_cubic(clamp01((t - (t_slide2 - 0.1)) / 1.3))
                    draw_text_shadow(td, (W // 2, 1424 + dy), f"HOW I TRAVELLED IN 2026  ·  {summary['all_2026_transport_km']:,.0f} KM TOTAL", fonts["sub"], (130, 218, 255, ia), anchor="mm")
                    td.line([(92, 1450 + dy), (W - 92, 1450 + dy)], fill=(255, 255, 255, int(42 * s2_a)), width=1)

                    modes_order = ("FLIGHT", "CAR", "TRAIN", "BUS", "BIKE")
                    max_km = max(summary["mode_km"].values())
                    bx0, bx1 = 216, 780
                    for idx_m, md in enumerate(modes_order):
                        ry = 1484 + dy + idx_m * 46
                        m_km = summary["mode_km"].get(md, 0.0)
                        m_hr = summary["mode_hrs"].get(md, 0.0)
                        mc = MODE_COLORS[md]
                        ic = mode_icons[md]
                        if ia < 250:
                            ri, gi, bi, ai = ic.split()
                            ic = Image.merge("RGBA", (ri, gi, bi, ai.point(lambda v: int(v * s2_a))))
                        txt_layer.alpha_composite(ic, (84, ry - 12))
                        td.text((118, ry), MODE_LABELS[md].upper(), font=fonts["bar_lbl"], fill=(245, 250, 255, ia), anchor="lm")
                        td.rounded_rectangle([(bx0, ry - 10), (bx1, ry + 10)], radius=9, fill=(255, 255, 255, int(30 * s2_a)))
                        bw = max(14, int((bx1 - bx0) * (m_km / max_km) * bar_prog))
                        td.rounded_rectangle([(bx0, ry - 10), (bx0 + bw, ry + 10)], radius=9, fill=(mc[0], mc[1], mc[2], int(235 * s2_a)))
                        td.text((bx1 + 18, ry), f"{m_km:,.0f} km · {m_hr:.0f}h", font=fonts["bar_val"], fill=(225, 236, 248, ia), anchor="lm")

                    td.line([(92, 1708 + dy), (W - 92, 1708 + dy)], fill=(255, 255, 255, int(36 * s2_a)), width=1)
                    facts = f"{summary['waterfalls_visited']} Waterfalls  ·  {summary['flight_count']} Flights  ·  Longest: {summary['longest_trip_km']:,.0f} km  ·  Northmost: {summary['northmost_place']}"
                    draw_text_shadow(td, (W // 2, 1738 + dy), facts, fonts["fact"], (208, 226, 246, ia), anchor="mm")

        frame = Image.alpha_composite(frame, txt_layer)
        rgb_out = frame.convert("RGB")
        if t >= t_fade_start:
            fade = ease_in_out_sine(clamp01((t - t_fade_start) / FINALE_FADE_DUR))
            rgb_out = Image.blend(rgb_out, black_frame, fade)

        if preview_mode:
            out_p = os.path.join(preview_dir, f"v1_frame_{t:05.1f}s.png")
            rgb_out.save(out_p)
            print(f"  Saved preview {out_p} (zoom={zoom:.2f}, s2_op={s2_opacity:.2f})")
            continue

        proc.stdin.write(rgb_out.tobytes())
        if (fi + 1) % 210 == 0 or fi == total_frames - 1:
            elapsed = time.time() - t0_wall
            fps_act = (fi + 1) / elapsed
            eta = (total_frames - fi - 1) / max(0.01, fps_act)
            print(f"  Frame {fi + 1:4d}/{total_frames} ({t:5.1f}s) | {fps_act:5.1f} fps | elapsed={elapsed:5.1f}s | eta={eta:5.1f}s", flush=True)

    if preview_mode:
        print(f"PREVIEW DONE in {time.time() - t0_wall:.1f}s.")
        return

    proc.stdin.close()
    ret = proc.wait()
    if ret != 0:
        raise RuntimeError(f"ffmpeg exited with code {ret}")
    sz_mb = os.path.getsize(OUT_MP4) / (1024 * 1024)
    print(f"\nDONE! Rendered {OUT_MP4} ({sz_mb:.2f} MB) in {time.time() - t0_wall:.1f}s.")


if __name__ == "__main__":
    main()
