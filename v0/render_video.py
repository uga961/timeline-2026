#!/usr/bin/env python3
"""
render_video.py
Renders a cinematic 1080x1920 @ 30fps, 35.0s (1,050 frames) MP4 travel animation
from _work/trips_data.json + locally cached satellite tiles:
  - NASA Blue Marble 500m (BlueMarble_ShadedRelief_Bathymetry) for wide views
  - EOX Sentinel-2 cloudless 2016 (s2cloudless_3857) for close views
  - Seamlessly color-matched, feathered, with navy top & bottom gradients
  - Barlow Condensed typography
  - Multi-pass glowing vector routes (PyCairo), dashed GPS gaps, curved flight arcs + plane icon
  - Smooth log-zoom camera fly-over, faded prior routes, non-overlapping white place pins
  - Zero "Home" label, zero audio, ends with stats + 1s fade to black
"""

import json
import math
import os
import subprocess
import sys
import time
from functools import lru_cache

import cairo
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA_FILE = os.path.join(ROOT, "_work", "trips_data.json")
BM_DIR = os.path.join(ROOT, "_work", "tiles", "bm")
S2_DIR = os.path.join(ROOT, "_work", "tiles", "s2")
FONT_DIR = os.path.join(ROOT, "_work", "fonts")
OUT_MP4 = os.path.join(ROOT, "travel_timeline_2026.mp4")

W, H = 1080, 1920
FPS = 30
DURATION = 35.0
TOTAL_FRAMES = int(FPS * DURATION)  # 1050

# Phase boundaries (seconds)
T_INTRO_END = 2.5
T_TRIPS_END = 28.0
T_FADE_START = 34.0

# Credit string (required by NASA Blue Marble + EOX Sentinel-2 cloudless notice)
CREDIT_LINE_1 = "Imagery: NASA Blue Marble (500 m)  ·  Sentinel-2 cloudless - https://s2maps.eu by EOX IT Services GmbH"
CREDIT_LINE_2 = "(Contains modified Copernicus Sentinel data 2016 & 2017)"


# --- Web Mercator helpers (world in [0, 1] x [0, 1]) ---
def ll_to_norm(lat, lon):
    x = (lon + 180.0) / 360.0
    lat_c = max(-85.0511, min(85.0511, lat))
    s = math.sin(math.radians(lat_c))
    y = 0.5 - math.log((1.0 + s) / (1.0 - s)) / (4.0 * math.pi)
    return x, y


def norm_to_screen(nx, ny, cx, cy, zoom):
    scale = 256.0 * (2.0 ** zoom)
    sx = (nx - cx) * scale + W * 0.5
    sy = (ny - cy) * scale + H * 0.5
    return sx, sy


def hex_to_rgb(hx):
    hx = hx.lstrip("#")
    return tuple(int(hx[i:i + 2], 16) / 255.0 for i in (0, 2, 4))


def hex_to_rgb255(hx):
    hx = hx.lstrip("#")
    return tuple(int(hx[i:i + 2], 16) for i in (0, 2, 4))


# --- Easing functions ---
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


# --- Tile manager with color matching & seamless fallback ---
# Fixed global LUTs for tile color grading so adjacent tiles never shift brightness
# relative to one another (ImageEnhance.Contrast uses each tile's own mean luminance,
# which creates visible seams between bright land tiles and dark ocean tiles).
def _make_bc_lut(brightness, contrast, pivot):
    lut = []
    for v in range(256):
        out = pivot + (v * brightness - pivot) * contrast
        lut.append(0 if out < 0 else (255 if out > 255 else int(round(out))))
    return lut * 3


_BM_BC_LUT = _make_bc_lut(brightness=0.84, contrast=1.16, pivot=56.0)
_S2_BC_LUT = _make_bc_lut(brightness=0.90, contrast=1.12, pivot=71.0)


def color_grade_bm(im):
    # Deepen slightly & unify with rich dark-navy cinema look (seamless global LUT)
    im = im.point(_BM_BC_LUT)
    im = ImageEnhance.Color(im).enhance(0.92)
    return im


def color_grade_s2(im):
    # Match EOX Sentinel-2 cloudless brightness/contrast/warmth to Blue Marble (seamless global LUT)
    im = im.point(_S2_BC_LUT)
    im = ImageEnhance.Color(im).enhance(0.96)
    return im


class TileStore:
    def __init__(self, base_dir, grader, max_z):
        self.base_dir = base_dir
        self.grader = grader
        self.max_z = max_z
        self.cache = {}
        # Build quick existence index for fast fallback lookup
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
                            y = int(fname[:-4])
                            self.avail.add((z, x, y))
        print(f"TileStore {os.path.basename(base_dir)}: {len(self.avail)} tiles indexed.")

    def load_raw(self, z, x, y):
        key = (z, x, y)
        if key in self.cache:
            return self.cache[key]
        if key not in self.avail:
            return None
        path = os.path.join(self.base_dir, str(z), str(x), f"{y}.jpg")
        try:
            im = Image.open(path).convert("RGB")
            im = self.grader(im)
            if len(self.cache) > 900:
                # Evict oldest quarter
                for k in list(self.cache.keys())[:220]:
                    del self.cache[k]
            self.cache[key] = im
            return im
        except Exception:
            return None

    def get_tile(self, z, x, y):
        """Returns a 256x256 RGB image for (z,x,y), gracefully falling back to parent zoom if missing."""
        im = self.load_raw(z, x, y)
        if im is not None:
            return im
        # Walk up pyramid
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
                box = (ox, oy, ox + sub_sz, oy + sub_sz)
                return parent.crop((int(box[0]), int(box[1]), max(int(box[0]) + 1, int(box[2])), max(int(box[1]) + 1, int(box[3])))).resize((256, 256), Image.Resampling.BICUBIC)
        return None


def make_s2_land_blend(s2_rgb, bm_rgb, opacity, cx, cy, zoom):
    """
    Seamlessly blends Sentinel-2 cloudless 2016 land imagery over NASA Blue Marble bathymetry.
    1) Attenuates S2 over dark ocean pixels so Blue Marble's real bathymetry shines through.
    2) Softly feathers S2 out north of ~21.8°N -> 24.2°N to completely eliminate EOX's 2016
       scene-boundary seam across northern India while preserving crisp Blue Marble relief!
    3) Feathers horizontally inside lon [75.0°E, 86.2°E] so no tile-box edge ever appears.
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

    # Build lightweight geographic feather mask in 1/8-res (covers lat<=24.2°N, lon in [72.5, 87.5])
    _, ny_south = ll_to_norm(21.6, 80.0)
    _, ny_north = ll_to_norm(24.0, 80.0)
    nx_west, _ = ll_to_norm(18.0, 72.5)
    nx_west_in, _ = ll_to_norm(18.0, 74.5)
    nx_east_in, _ = ll_to_norm(18.0, 85.8)
    nx_east, _ = ll_to_norm(18.0, 87.8)

    scale = 256.0 * (2.0 ** zoom)
    # Check if viewport even crosses any feather boundary
    y_top_n = cy - (H * 0.5) / scale
    y_bot_n = cy + (H * 0.5) / scale
    x_left_n = cx - (W * 0.5) / scale
    x_right_n = cx + (W * 0.5) / scale

    if y_top_n < ny_south or x_left_n < nx_west_in or x_right_n > nx_east_in:
        # Compute 1D row and col weights and multiply cleanly
        row_w = []
        for py in range(sh):
            sy = (py + 0.5) * 8.0
            ny = cy + (sy - H * 0.5) / scale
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
            sx = (px + 0.5) * 8.0
            nx = cx + (sx - W * 0.5) / scale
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
        idx = 0
        mp = mask_sm.tobytes()
        for py in range(sh):
            rw = row_w[py]
            if rw <= 0.0:
                idx += sw
                continue
            for px in range(sw):
                geo_bytes[idx] = int(mp[idx] * rw * col_w[px])
                idx += 1
        mask_sm = Image.frombytes("L", (sw, sh), bytes(geo_bytes))

    mask = mask_sm.resize((W, H), Image.Resampling.BILINEAR)
    return Image.composite(s2_rgb, bm_rgb, mask)


def render_basemap(store, cx, cy, zoom, base_rgb=(7, 16, 31)):
    # Choose nearest tile zoom level
    tz = max(4, min(store.max_z, int(math.ceil(zoom))))
    n = 1 << tz
    tile_px = 256.0 * (2.0 ** (zoom - tz))
    world_px = n * tile_px

    cam_x = cx * world_px
    cam_y = cy * world_px
    left = cam_x - W * 0.5
    top = cam_y - H * 0.5
    right = left + W
    bottom = top + H

    tx0 = max(0, int(math.floor(left / tile_px)))
    tx1 = min(n - 1, int(math.ceil(right / tile_px)))
    ty0 = max(0, int(math.floor(top / tile_px)))
    ty1 = min(n - 1, int(math.ceil(bottom / tile_px)))

    grid_w = (tx1 - tx0 + 1) * 256
    grid_h = (ty1 - ty0 + 1) * 256
    canvas = Image.new("RGB", (grid_w, grid_h), base_rgb)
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
    cx0 = (left - tx0 * tile_px) * scale
    cy0 = (top - ty0 * tile_px) * scale
    cx1 = (right - tx0 * tile_px) * scale
    cy1 = (bottom - ty0 * tile_px) * scale

    cropped = canvas.transform(
        (W, H),
        Image.Transform.EXTENT,
        (cx0, cy0, cx1, cy1),
        resample=Image.Resampling.BILINEAR,
    )
    return cropped, True


# --- Camera framing helper ---
def compute_camera_for_bbox(min_lat, max_lat, min_lon, max_lon, pad_top=0.19, pad_bot=0.25, pad_side=0.12, max_zoom=9.6, min_zoom=4.85):
    x0, y0 = ll_to_norm(max_lat, min_lon)
    x1, y1 = ll_to_norm(min_lat, max_lon)
    dx = max(1e-5, abs(x1 - x0))
    dy = max(1e-5, abs(y1 - y0))

    avail_w = W * (1.0 - 2.0 * pad_side)
    avail_h = H * (1.0 - pad_top - pad_bot)

    zx = math.log2(avail_w / (256.0 * dx))
    zy = math.log2(avail_h / (256.0 * dy))
    zoom = max(min_zoom, min(max_zoom, min(zx, zy)))

    # Shift camera center down slightly so bbox sits vertically inside [pad_top, 1 - pad_bot]
    mid_x = (x0 + x1) * 0.5
    mid_y = (y0 + y1) * 0.5
    target_screen_y = H * (pad_top + (1.0 - pad_top - pad_bot) * 0.5)
    scale = 256.0 * (2.0 ** zoom)
    cy = mid_y + (H * 0.5 - target_screen_y) / scale
    return mid_x, cy, zoom


# --- Precompute curved flight arcs in normalized Mercator coords ---
def build_flight_arc(p0_ll, p1_ll, steps=48, curve_dir=1.0):
    x0, y0 = ll_to_norm(*p0_ll)
    x1, y1 = ll_to_norm(*p1_ll)
    dx, dy = x1 - x0, y1 - y0
    dist = math.hypot(dx, dy)
    if dist < 1e-6:
        return [(x0, y0), (x1, y1)]
    # Gentle perpendicular bow for dramatic arc separation
    nx, ny = -dy / dist, dx / dist
    bow = dist * 0.14 * curve_dir
    mx = (x0 + x1) * 0.5 + nx * bow
    my = (y0 + y1) * 0.5 + ny * bow
    pts = []
    for i in range(steps + 1):
        t = i / steps
        mt = 1.0 - t
        px = mt * mt * x0 + 2 * mt * t * mx + t * t * x1
        py = mt * mt * y0 + 2 * mt * t * my + t * t * y1
        pts.append((px, py))
    return pts


def precompute_trips(data):
    """Precompute normalized coordinates, cumulative lengths, flight arcs, and schedule timings."""
    trips = data["trips"]
    # Assign distance-weighted durations summing strictly to T_TRIPS_END - T_INTRO_END
    raw_weights = []
    for tr in trips:
        w = 1.0 + 0.52 * math.log1p(tr["dist_km"] / 110.0)
        if tr["has_flight"]:
            w += 0.42
        if tr["dist_km"] > 2500:
            w += 0.35
        raw_weights.append(w)
    total_w = sum(raw_weights)
    active_dur = T_TRIPS_END - T_INTRO_END

    flight_idx = 0
    t_cursor = T_INTRO_END
    pre = []
    for ti, tr in enumerate(trips):
        dur = active_dur * (raw_weights[ti] / total_w)
        t_start = t_cursor
        t_end = t_cursor + dur
        t_cursor = t_end

        legs_pre = []
        cum_km = 0.0
        total_norm_len = 0.0
        for lg in tr["legs"]:
            if lg["type"] == "FLIGHT":
                # Alternate bow side nicely between outbound & return flights!
                curve_dir = 1.0 if (flight_idx % 2 == 0) else -1.0
                # Special visual polish: May outbound vs return curve cleanly apart
                lat_diff = lg["pts"][1][0] - lg["pts"][0][0]
                if abs(lat_diff) > 5:
                    curve_dir = -1.0 if lat_diff > 0 else 1.0
                else:
                    curve_dir = 1.0 if lg["pts"][1][1] > lg["pts"][0][1] else -1.0
                flight_idx += 1
                npts = build_flight_arc(lg["pts"][0], lg["pts"][1], steps=56, curve_dir=curve_dir)
            else:
                npts = [ll_to_norm(p[0], p[1]) for p in lg["pts"]]

            # Cumulative screen-independent length for smooth constant-speed drawing
            seg_len = 0.0
            for k in range(1, len(npts)):
                seg_len += math.hypot(npts[k][0] - npts[k - 1][0], npts[k][1] - npts[k - 1][1])
            seg_len = max(seg_len, 1e-6)
            legs_pre.append({
                "type": lg["type"],
                "gap": lg["gap"],
                "dist_km": lg["dist_km"],
                "npts": npts,
                "norm_len": seg_len,
                "start_frac": 0.0,
                "end_frac": 0.0,
            })
            total_norm_len += seg_len
            cum_km += lg["dist_km"]

        # Assign draw fractions proportional to visual path length (with small floor so short flights/legs are smooth)
        acc = 0.0
        for lp in legs_pre:
            lp["start_frac"] = acc / total_norm_len
            acc += lp["norm_len"]
            lp["end_frac"] = acc / total_norm_len

        bb = tr["bbox"]
        # Give slightly wider framing for huge trips & slightly tighter zoom for short regional trips
        pad_side = 0.13 if tr["dist_km"] > 600 else 0.17
        max_z = 9.5 if tr["dist_km"] < 300 else (8.8 if tr["dist_km"] < 700 else 7.5)
        cam = compute_camera_for_bbox(bb["min_lat"], bb["max_lat"], bb["min_lon"], bb["max_lon"], pad_top=0.19, pad_bot=0.25, pad_side=pad_side, max_zoom=max_z, min_zoom=4.9)

        # Precompute stop pin normalized coords
        pins = []
        for sp in tr["stops"]:
            nx, ny = ll_to_norm(sp["lat"], sp["lon"])
            pins.append({"name": sp["name"], "nx": nx, "ny": ny})

        pre.append({
            **tr,
            "t_start": t_start,
            "t_end": t_end,
            "dur": dur,
            "rgb": hex_to_rgb(tr["color"]),
            "rgb255": hex_to_rgb255(tr["color"]),
            "legs_pre": legs_pre,
            "cam": cam,
            "pins": pins,
        })

    return pre


# --- Pre-render vertical navy gradient vignette overlay (RGBA) ---
def build_navy_vignette():
    top_bot = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d1 = ImageDraw.Draw(top_bot)
    # Top navy gradient (0 -> 460 px)
    for y in range(460):
        t = 1.0 - y / 460.0
        a = int(228 * (t ** 1.6))
        d1.line([(0, y), (W, y)], fill=(5, 13, 28, a))
    # Bottom navy gradient (1220 -> 1920 px)
    for y in range(1220, H):
        t = (y - 1220) / float(H - 1220)
        a = int(238 * (t ** 1.32))
        d1.line([(0, y), (W, y)], fill=(5, 13, 28, a))

    # Composite subtle side darkening cleanly via alpha_composite (never overwrites top/bot alpha!)
    sides = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d2 = ImageDraw.Draw(sides)
    for x in range(130):
        t = 1.0 - x / 130.0
        a = int(85 * (t ** 2.0))
        d2.line([(x, 0), (x, H)], fill=(5, 13, 28, a))
        d2.line([(W - 1 - x, 0), (W - 1 - x, H)], fill=(5, 13, 28, a))
    return Image.alpha_composite(top_bot, sides)


# --- Draw sleek white airplane vector icon at (x, y) rotated to heading angle ---
def draw_plane(ctx, x, y, angle, size=24, shadow=True):
    def plane_path(c):
        # Nose points along +X axis
        c.new_path()
        c.move_to(size * 1.05, 0)
        c.curve_to(size * 0.72, -size * 0.14, size * 0.45, -size * 0.16, size * 0.15, -size * 0.16)
        # Left wing
        c.line_to(-size * 0.12, -size * 0.98)
        c.line_to(-size * 0.34, -size * 0.92)
        c.line_to(-size * 0.22, -size * 0.16)
        # Tail fuselage
        c.line_to(-size * 0.68, -size * 0.12)
        # Left tailplane
        c.line_to(-size * 0.90, -size * 0.44)
        c.line_to(-size * 1.04, -size * 0.40)
        c.line_to(-size * 0.90, -size * 0.06)
        c.line_to(-size * 1.02, 0)
        c.line_to(-size * 0.90, size * 0.06)
        # Right tailplane
        c.line_to(-size * 1.04, size * 0.40)
        c.line_to(-size * 0.90, size * 0.44)
        c.line_to(-size * 0.68, size * 0.12)
        # Right wing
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
    # Soft white halo glow
    plane_path(ctx)
    ctx.set_source_rgba(1, 1, 1, 0.28)
    ctx.set_line_width(6.0)
    ctx.stroke_preserve()
    ctx.set_source_rgba(1, 1, 1, 0.98)
    ctx.fill()
    ctx.restore()


# --- Extract sub-polyline for progress fraction p in [0, 1] ---
def partial_polyline(npts, p):
    if p <= 0.0 or len(npts) < 2:
        return [], None, 0.0
    if p >= 1.0:
        dx = npts[-1][0] - npts[-2][0]
        dy = npts[-1][1] - npts[-2][1]
        return npts, npts[-1], math.atan2(dy, dx)

    segs = []
    tot = 0.0
    for i in range(1, len(npts)):
        d = math.hypot(npts[i][0] - npts[i - 1][0], npts[i][1] - npts[i - 1][1])
        segs.append(d)
        tot += d
    target = tot * p
    out = [npts[0]]
    acc = 0.0
    ang = 0.0
    for i, d in enumerate(segs):
        if acc + d >= target:
            t = (target - acc) / d if d > 1e-12 else 0.0
            px = lerp(npts[i][0], npts[i + 1][0], t)
            py = lerp(npts[i][1], npts[i + 1][1], t)
            out.append((px, py))
            ang = math.atan2(npts[i + 1][1] - npts[i][1], npts[i + 1][0] - npts[i][0])
            return out, (px, py), ang
        acc += d
        out.append(npts[i + 1])
        ang = math.atan2(npts[i + 1][1] - npts[i][1], npts[i + 1][0] - npts[i][0])
    return out, out[-1], ang


def draw_glow_path(ctx, pts_scr, rgb, alpha, width_core, is_gap=False, is_flight=False):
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
        ctx.set_source_rgba(r, g, b, alpha * 0.30)
        ctx.set_line_width(width_core * 2.4)
        ctx.stroke()
        trace()
        ctx.set_source_rgba(r, g, b, alpha * 0.85)
        ctx.set_line_width(width_core * 0.85)
        ctx.stroke()
        ctx.set_dash([])
        return

    if is_flight:
        # Soft dotted/silky glowing flight arc
        trace()
        ctx.set_source_rgba(r, g, b, alpha * 0.16)
        ctx.set_line_width(width_core * 5.2)
        ctx.stroke()
        trace()
        ctx.set_source_rgba(r, g, b, alpha * 0.36)
        ctx.set_line_width(width_core * 2.5)
        ctx.stroke()
        ctx.set_dash([10, 7])
        trace()
        ctx.set_source_rgba(min(1, r * 0.6 + 0.4), min(1, g * 0.6 + 0.4), min(1, b * 0.6 + 0.4), alpha * 0.95)
        ctx.set_line_width(width_core * 1.05)
        ctx.stroke()
        ctx.set_dash([])
        return

    # Multi-pass glowing solid line
    trace()
    ctx.set_source_rgba(r, g, b, alpha * 0.16)
    ctx.set_line_width(width_core * 5.4)
    ctx.stroke()

    trace()
    ctx.set_source_rgba(r, g, b, alpha * 0.35)
    ctx.set_line_width(width_core * 2.6)
    ctx.stroke()

    trace()
    ctx.set_source_rgba(r, g, b, alpha * 0.96)
    ctx.set_line_width(width_core)
    ctx.stroke()

    trace()
    ctx.set_source_rgba(1.0, 1.0, 1.0, alpha * 0.58)
    ctx.set_line_width(max(0.9, width_core * 0.36))
    ctx.stroke()


# --- Camera interpolation across full 35s timeline ---
def get_camera(t, trips_pre, wide_cam, start_cam):
    if t < T_INTRO_END:
        # Slow cinematic push-in across India
        u = ease_in_out_sine(t / T_INTRO_END)
        return (
            lerp(wide_cam[0], start_cam[0], u * 0.25),
            lerp(wide_cam[1], start_cam[1], u * 0.25),
            lerp(wide_cam[2] - 0.18, wide_cam[2] + 0.22, u),
        )

    if t >= T_TRIPS_END:
        # Smooth grand zoom-out to wide India overview
        u = ease_in_out_cubic(min(1.0, (t - T_TRIPS_END) / 1.9))
        last_cam = trips_pre[-1]["cam"]
        # Gentle subtle drift after arriving wide
        drift = 0.0 if t < T_TRIPS_END + 1.9 else 0.06 * ((t - T_TRIPS_END - 1.9) / 4.2)
        return (
            lerp(last_cam[0], wide_cam[0], u),
            lerp(last_cam[1], wide_cam[1], u),
            lerp(last_cam[2], wide_cam[2] + drift, u),
        )

    # Active trip phase: blend smoothly from previous camera to current trip camera during first 38% of trip
    prev_cam = (
        lerp(wide_cam[0], start_cam[0], 0.25),
        lerp(wide_cam[1], start_cam[1], 0.25),
        wide_cam[2] + 0.22,
    )
    for tr in trips_pre:
        if t <= tr["t_end"]:
            u_trip = (t - tr["t_start"]) / tr["dur"]
            trans_frac = min(0.45, 0.72 / tr["dur"])
            if u_trip < trans_frac:
                u = ease_in_out_cubic(u_trip / trans_frac)
                return (
                    lerp(prev_cam[0], tr["cam"][0], u),
                    lerp(prev_cam[1], tr["cam"][1], u),
                    lerp(prev_cam[2], tr["cam"][2], u),
                )
            # Gentle push-in while tracing route
            push = (u_trip - trans_frac) / max(0.01, 1.0 - trans_frac)
            return tr["cam"][0], tr["cam"][1], tr["cam"][2] + 0.08 * ease_out_cubic(push)
        prev_cam = tr["cam"]
    return wide_cam


# --- Text helpers using Barlow Condensed ---
def load_fonts():
    return {
        "title": ImageFont.truetype(os.path.join(FONT_DIR, "BarlowCondensed-Bold.ttf"), 66),
        "month": ImageFont.truetype(os.path.join(FONT_DIR, "BarlowCondensed-Medium.ttf"), 34),
        "place": ImageFont.truetype(os.path.join(FONT_DIR, "BarlowCondensed-Bold.ttf"), 56),
        "meta": ImageFont.truetype(os.path.join(FONT_DIR, "BarlowCondensed-Medium.ttf"), 32),
        "km_big": ImageFont.truetype(os.path.join(FONT_DIR, "BarlowCondensed-ExtraBold.ttf"), 118),
        "km_unit": ImageFont.truetype(os.path.join(FONT_DIR, "BarlowCondensed-SemiBold.ttf"), 38),
        "stat_num": ImageFont.truetype(os.path.join(FONT_DIR, "BarlowCondensed-ExtraBold.ttf"), 72),
        "stat_lbl": ImageFont.truetype(os.path.join(FONT_DIR, "BarlowCondensed-SemiBold.ttf"), 24),
        "pin": ImageFont.truetype(os.path.join(FONT_DIR, "BarlowCondensed-SemiBold.ttf"), 27),
        "pin_sm": ImageFont.truetype(os.path.join(FONT_DIR, "BarlowCondensed-SemiBold.ttf"), 23),
        "credit": ImageFont.truetype(os.path.join(FONT_DIR, "BarlowCondensed-Regular.ttf"), 21),
    }


def draw_text_shadow(draw, xy, text, font, fill, anchor="lm", shadow_alpha=210, offset=(0, 2)):
    x, y = xy
    for dx, dy in ((-1.5, 0), (1.5, 0), (0, -1.5), (0, 1.5), (offset[0], offset[1] + 1)):
        draw.text((x + dx, y + dy), text, font=font, fill=(4, 10, 22, shadow_alpha), anchor=anchor)
    draw.text((x, y), text, font=font, fill=fill, anchor=anchor)


def place_pins_collision_free(draw, pins, cx, cy, zoom, font, alpha=255):
    """Draws white place pins with crisp dark halo labels, skipping overlapping lower-priority pins."""
    if alpha <= 5:
        return
    placed_boxes = []
    # Safe frame margins (keep away from top header & bottom lower-third!)
    min_x, max_x = 76, W - 76
    min_y, max_y = 250, 1390

    for pin in pins:
        sx, sy = norm_to_screen(pin["nx"], pin["ny"], cx, cy, zoom)
        if not (min_x <= sx <= max_x and min_y <= sy <= max_y):
            continue
        name = pin["name"]
        bbox = draw.textbbox((0, 0), name, font=font)
        tw = bbox[2] - bbox[0]
        th = bbox[3] - bbox[1]

        # Try label placement positions: right, left, above, below
        candidates = [
            (sx + 14, sy, "lm", sx + 10, sy - th * 0.55 - 4, sx + 14 + tw + 6, sy + th * 0.55 + 4),
            (sx - 14, sy, "rm", sx - 14 - tw - 6, sy - th * 0.55 - 4, sx - 10, sy + th * 0.55 + 4),
            (sx, sy - 16, "mb", sx - tw * 0.5 - 5, sy - 16 - th - 6, sx + tw * 0.5 + 5, sy - 12),
            (sx, sy + 18, "mt", sx - tw * 0.5 - 5, sy + 14, sx + tw * 0.5 + 5, sy + 20 + th + 4),
        ]
        chosen = None
        for lx, ly, anch, bx0, by0, bx1, by1 in candidates:
            if bx0 < 24 or bx1 > W - 24 or by0 < 220 or by1 > 1420:
                continue
            hit = False
            for ox0, oy0, ox1, oy1 in placed_boxes:
                if not (bx1 < ox0 - 4 or bx0 > ox1 + 4 or by1 < oy0 - 4 or by0 > oy1 + 4):
                    hit = True
                    break
            if not hit:
                chosen = (lx, ly, anch, (bx0, by0, bx1, by1))
                break
        if chosen is None:
            continue
        placed_boxes.append(chosen[3])

        # Draw pin dot directly onto RGBA Pillow overlay
        r_outer = 9
        r_inner = 5
        draw.ellipse((sx - r_outer, sy - r_outer, sx + r_outer, sy + r_outer), fill=(5, 13, 28, int(alpha * 0.85)))
        draw.ellipse((sx - r_inner, sy - r_inner, sx + r_inner, sy + r_inner), fill=(255, 255, 255, alpha))
        draw_text_shadow(
            draw,
            (chosen[0], chosen[1]),
            name,
            font,
            fill=(255, 255, 255, alpha),
            anchor=chosen[2],
            shadow_alpha=int(alpha * 0.90),
        )


def main():
    t0_wall = time.time()
    print("Loading trips_data.json...")
    with open(DATA_FILE, encoding="utf-8") as f:
        data = json.load(f)

    trips_pre = precompute_trips(data)
    summary = data["summary"]
    start_place = data["start_place"]
    ob = data["overall_bbox"]

    # Wide overview camera framing all of India's 2026 routes cleanly
    wide_cam = compute_camera_for_bbox(
        min(ob["min_lat"], 11.2), max(ob["max_lat"], 28.4),
        min(ob["min_lon"], 75.0), max(ob["max_lon"], 85.4),
        pad_top=0.18, pad_bot=0.29, pad_side=0.09, max_zoom=6.2, min_zoom=4.7
    )
    start_nx, start_ny = ll_to_norm(start_place["lat"], start_place["lon"])
    start_cam = (start_nx, start_ny, wide_cam[2])

    # Precompute unique pins for final wide view
    unique_pins = []
    for p in data["unique_pins"]:
        # Skip low-priority minor rail junctions on wide India overview for ultra-clean look
        if p["priority"] < 48:
            continue
        nx, ny = ll_to_norm(p["lat"], p["lon"])
        unique_pins.append({"name": p["name"], "nx": nx, "ny": ny, "priority": p["priority"]})

    bm_store = TileStore(BM_DIR, color_grade_bm, max_z=7)
    s2_store = TileStore(S2_DIR, color_grade_s2, max_z=10)
    fonts = load_fonts()
    vignette = build_navy_vignette()

    preview_mode = "--preview" in sys.argv
    if preview_mode:
        preview_times = [1.2, 5.2, 7.6, 11.4, 21.0, 31.8]
        frame_indices = [int(pt * FPS) for pt in preview_times]
        preview_dir = os.path.join(ROOT, "_work", "preview")
        os.makedirs(preview_dir, exist_ok=True)
        proc = None
        print(f"PREVIEW mode -> saving {len(frame_indices)} frames to {preview_dir}")
    else:
        frame_indices = list(range(TOTAL_FRAMES))
        # Open ffmpeg pipe (H.264 yuv420p, crisp CRF 18, faststart for phone/web streaming, NO audio)
        ffmpeg_cmd = [
            "ffmpeg", "-y",
            "-f", "rawvideo",
            "-vcodec", "rawvideo",
            "-s", f"{W}x{H}",
            "-pix_fmt", "rgb24",
            "-r", str(FPS),
            "-i", "-",
            "-an",
            "-c:v", "libx264",
            "-preset", "medium",
            "-crf", "18",
            "-pix_fmt", "yuv420p",
            "-movflags", "+faststart",
            OUT_MP4,
        ]
        print(f"Starting ffmpeg render -> {OUT_MP4} ({TOTAL_FRAMES} frames, {W}x{H} @ {FPS}fps)...")
        proc = subprocess.Popen(ffmpeg_cmd, stdin=subprocess.PIPE)

    # Pre-allocate Cairo surface for crisp vector routes
    cairo_surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H)
    ctx = cairo.Context(cairo_surface)

    for idx_i, fi in enumerate(frame_indices):
        t = fi / FPS
        cx, cy, zoom = get_camera(t, trips_pre, wide_cam, start_cam)

        # 1. Seamless satellite basemap: NASA Blue Marble (wide) + EOX Sentinel-2 cloudless (close)
        bm_img, _ = render_basemap(bm_store, cx, cy, zoom)
        # Wide views (<= 6.32) use 100% pure seamless NASA Blue Marble; close views smoothly reveal S2
        s2_opacity = clamp01((zoom - 6.32) / 1.15)
        if s2_opacity > 0.02:
            s2_img, has_s2 = render_basemap(s2_store, cx, cy, zoom)
            if has_s2:
                base_rgb = make_s2_land_blend(s2_img, bm_img, s2_opacity, cx, cy, zoom)
            else:
                base_rgb = bm_img
        else:
            base_rgb = bm_img

        # Slight subtle cool navy atmosphere tint in wide view for premium documentary feel
        if zoom < 6.4:
            tint_amt = lerp(0.11, 0.02, clamp01((zoom - 4.8) / 1.6))
            navy_tint = Image.new("RGB", (W, H), (10, 24, 52))
            base_rgb = Image.blend(base_rgb, navy_tint, tint_amt)

        # 2. Vector routes layer (PyCairo ARGB32)
        ctx.save()
        ctx.set_operator(cairo.OPERATOR_CLEAR)
        ctx.paint()
        ctx.restore()

        active_trip = None
        active_trip_idx = -1
        cum_km_now = 0.0
        head_info = None  # (sx, sy, angle, rgb, is_flight)
        active_pins = []

        if t < T_INTRO_END:
            # Intro: pulsing starting place pin only
            sx, sy = norm_to_screen(start_nx, start_ny, cx, cy, zoom)
            pulse = (t % 1.25) / 1.25
            rad = 10 + 34 * pulse
            pa = (1.0 - pulse) * 0.72
            ctx.new_path()
            ctx.arc(sx, sy, rad, 0, 2 * math.pi)
            ctx.set_source_rgba(0.35, 0.85, 1.0, pa)
            ctx.set_line_width(3.0)
            ctx.stroke()

            ctx.new_path()
            ctx.arc(sx, sy, 14, 0, 2 * math.pi)
            ctx.set_source_rgba(0.35, 0.85, 1.0, 0.25)
            ctx.fill()
            active_pins = [{"name": start_place["name"], "nx": start_nx, "ny": start_ny}]

        elif t < T_TRIPS_END:
            # Determine active trip
            for ti, tr in enumerate(trips_pre):
                if t > tr["t_end"]:
                    # Completed earlier route: stays visible but faded!
                    for lp in tr["legs_pre"]:
                        pts_scr = [norm_to_screen(nx, ny, cx, cy, zoom) for nx, ny in lp["npts"]]
                        draw_glow_path(ctx, pts_scr, tr["rgb"], alpha=0.34, width_core=2.8, is_gap=lp["gap"], is_flight=(lp["type"] == "FLIGHT"))
                    cum_km_now += tr["dist_km"]
                elif tr["t_start"] <= t <= tr["t_end"]:
                    active_trip = tr
                    active_trip_idx = ti
                    # Route draws smoothly after initial 18% camera lead-in, finishes by 92%
                    u_trip = (t - tr["t_start"]) / tr["dur"]
                    draw_p = clamp01((u_trip - 0.10) / 0.82)
                    draw_p = ease_in_out_sine(draw_p)

                    trip_km_done = 0.0
                    for lp in tr["legs_pre"]:
                        if draw_p <= lp["start_frac"]:
                            continue
                        if draw_p >= lp["end_frac"]:
                            sub_p = 1.0
                        else:
                            sub_p = (draw_p - lp["start_frac"]) / max(1e-6, lp["end_frac"] - lp["start_frac"])
                        part, h_pt, h_ang = partial_polyline(lp["npts"], sub_p)
                        pts_scr = [norm_to_screen(nx, ny, cx, cy, zoom) for nx, ny in part]
                        draw_glow_path(ctx, pts_scr, tr["rgb"], alpha=1.0, width_core=4.3, is_gap=lp["gap"], is_flight=(lp["type"] == "FLIGHT"))
                        trip_km_done += lp["dist_km"] * sub_p
                        if h_pt is not None:
                            hsx, hsy = norm_to_screen(h_pt[0], h_pt[1], cx, cy, zoom)
                            # Compute screen-space angle (Mercator is conformal so angle matches!)
                            head_info = (hsx, hsy, h_ang, tr["rgb"], lp["type"] == "FLIGHT")
                    cum_km_now += trip_km_done

                    # Show origin pin right away, destination pin as draw passes 55%
                    active_pins = [tr["pins"][0]]
                    if len(tr["pins"]) > 1:
                        n_pins = len(tr["pins"])
                        for pi in range(1, n_pins):
                            thresh = 0.35 + 0.50 * (pi / max(1, n_pins - 1))
                            if draw_p >= thresh * 0.85:
                                active_pins.append(tr["pins"][pi])
                    break

            # Draw active head dot or white plane!
            if head_info is not None:
                hsx, hsy, hang, hrgb, is_fl = head_info
                if is_fl:
                    draw_plane(ctx, hsx, hsy, hang, size=23, shadow=True)
                else:
                    # Glowing colored halo + crisp white dot
                    ctx.new_path()
                    ctx.arc(hsx, hsy, 17, 0, 2 * math.pi)
                    ctx.set_source_rgba(hrgb[0], hrgb[1], hrgb[2], 0.34)
                    ctx.fill()
                    ctx.new_path()
                    ctx.arc(hsx, hsy, 9.5, 0, 2 * math.pi)
                    ctx.set_source_rgba(1.0, 1.0, 1.0, 0.98)
                    ctx.fill()
                    ctx.new_path()
                    ctx.arc(hsx, hsy, 5.5, 0, 2 * math.pi)
                    ctx.set_source_rgba(hrgb[0], hrgb[1], hrgb[2], 0.9)
                    ctx.fill()

        else:
            # Final zoom-out overview (28.0 -> 35.0s): illuminate ALL routes brightly!
            cum_km_now = summary["total_km"]
            bright_u = ease_out_cubic(min(1.0, (t - T_TRIPS_END) / 1.4))
            route_alpha = lerp(0.55, 0.92, bright_u)
            for tr in trips_pre:
                for lp in tr["legs_pre"]:
                    pts_scr = [norm_to_screen(nx, ny, cx, cy, zoom) for nx, ny in lp["npts"]]
                    draw_glow_path(ctx, pts_scr, tr["rgb"], alpha=route_alpha, width_core=3.1, is_gap=lp["gap"], is_flight=(lp["type"] == "FLIGHT"))
            active_pins = unique_pins

        # Convert Cairo BGRA -> Pillow RGBA
        buf = bytes(cairo_surface.get_data())
        route_rgba = Image.frombuffer("RGBA", (W, H), buf, "raw", "BGRA", 0, 1).copy()

        # Composite basemap -> navy gradient vignette -> glowing routes
        frame = base_rgb.convert("RGBA")
        frame = Image.alpha_composite(frame, vignette)
        frame = Image.alpha_composite(frame, route_rgba)

        # 3. Crisp Barlow Condensed text & pins overlay
        txt_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        td = ImageDraw.Draw(txt_layer)

        # Pins layer
        if t < T_INTRO_END:
            pin_a = int(255 * ease_out_cubic(min(1.0, t / 0.55)))
            place_pins_collision_free(td, active_pins, cx, cy, zoom, fonts["pin"], alpha=pin_a)
        elif t < T_TRIPS_END:
            # Keep active trip pins ultra sharp (limit max 4 pins on busy long trips for cleanliness)
            show_pins = active_pins if len(active_pins) <= 5 else [active_pins[0], active_pins[len(active_pins) // 3], active_pins[2 * len(active_pins) // 3], active_pins[-1]]
            place_pins_collision_free(td, show_pins, cx, cy, zoom, fonts["pin"], alpha=250)
        else:
            pin_a = int(255 * ease_out_cubic(min(1.0, (t - T_TRIPS_END - 0.5) / 1.0)))
            place_pins_collision_free(td, active_pins, cx, cy, zoom, fonts["pin_sm"], alpha=pin_a)

        # Top header: "My Travel Timeline 2026" in bold white, month/date range below
        draw_text_shadow(td, (W // 2, 118), "My Travel Timeline 2026", fonts["title"], (255, 255, 255, 255), anchor="mm", shadow_alpha=215)
        if t < T_INTRO_END:
            sub_top = "January – December 2026"
        elif t >= T_TRIPS_END:
            sub_top = "January – November 2026  ·  10 States"
        else:
            sub_top = active_trip["month_label"] if active_trip else "2026"
        draw_text_shadow(td, (W // 2, 178), sub_top, fonts["month"], (210, 224, 244, 238), anchor="mm", shadow_alpha=195)

        # Subtle thin divider accent under header
        td.line([(W // 2 - 64, 208), (W // 2 + 64, 208)], fill=(255, 255, 255, 72), width=2)

        # Lower third!
        if t < T_INTRO_END:
            intro_a = int(255 * ease_out_cubic(min(1.0, t / 0.5)))
            draw_text_shadow(td, (76, 1522), start_place["name"], fonts["place"], (120, 215, 255, intro_a), anchor="lm")
            draw_text_shadow(td, (76, 1580), "1 Jan 2026  ·  Starting point", fonts["meta"], (220, 230, 245, int(intro_a * 0.92)), anchor="lm")
            draw_text_shadow(td, (76, 1682), "0", fonts["km_big"], (255, 255, 255, intro_a), anchor="lm")
            km_w = td.textbbox((0, 0), "0", font=fonts["km_big"])[2]
            draw_text_shadow(td, (76 + km_w + 18, 1702), "km travelled", fonts["km_unit"], (210, 224, 244, int(intro_a * 0.9)), anchor="lm")

        elif t < T_TRIPS_END and active_trip is not None:
            r255, g255, b255 = active_trip["rgb255"]
            # Gentle fade-in of each trip's title
            u_trip = (t - active_trip["t_start"]) / active_trip["dur"]
            la = int(255 * clamp01(u_trip / 0.14))
            mode_tag = "  ·  Flight" if active_trip["primary_mode"] == "FLIGHT" else ""
            meta_txt = f"{active_trip['date_label']}  ·  {active_trip['dist_km']:,.0f} km{mode_tag}"

            # Colored thin vertical accent bar beside lower-third block
            td.rounded_rectangle([(56, 1492), (63, 1732)], radius=3, fill=(r255, g255, b255, la))

            draw_text_shadow(td, (78, 1522), active_trip["title"], fonts["place"], (r255, g255, b255, la), anchor="lm")
            draw_text_shadow(td, (78, 1580), meta_txt, fonts["meta"], (225, 234, 246, int(la * 0.94)), anchor="lm")

            km_str = f"{cum_km_now:,.0f}"
            draw_text_shadow(td, (78, 1680), km_str, fonts["km_big"], (255, 255, 255, 255), anchor="lm")
            km_w = td.textbbox((0, 0), km_str, font=fonts["km_big"])[2]
            draw_text_shadow(td, (78 + km_w + 18, 1700), "km travelled", fonts["km_unit"], (210, 224, 244, 235), anchor="lm")

            # Subtle progress bar along the very bottom above credits
            overall_p = clamp01((t - T_INTRO_END) / (T_TRIPS_END - T_INTRO_END))
            bar_x0, bar_x1, bar_y = 78, W - 78, 1778
            td.rounded_rectangle([(bar_x0, bar_y), (bar_x1, bar_y + 5)], radius=3, fill=(255, 255, 255, 42))
            td.rounded_rectangle([(bar_x0, bar_y), (int(lerp(bar_x0, bar_x1, overall_p)), bar_y + 5)], radius=3, fill=(r255, g255, b255, 225))

        else:
            # Grand finale stats panel (slides & fades in smoothly after 28.8s)
            sa = ease_out_cubic(clamp01((t - (T_TRIPS_END + 0.85)) / 0.85))
            ia = int(255 * sa)
            dy = int(26 * (1.0 - sa))

            # Sleek glassmorphic dark navy summary card
            card = (54, 1465 + dy, W - 54, 1762 + dy)
            td.rounded_rectangle(card, radius=24, fill=(8, 19, 40, int(208 * sa)), outline=(255, 255, 255, int(46 * sa)), width=2)

            # Big headline total km centered
            tot_str = f"{summary['total_km']:,.0f}"
            draw_text_shadow(td, (W // 2 - 66, 1546 + dy), tot_str, fonts["km_big"], (255, 255, 255, ia), anchor="rm")
            draw_text_shadow(td, (W // 2 - 48, 1564 + dy), "km travelled", fonts["km_unit"], (130, 218, 255, ia), anchor="lm")

            # Thin horizontal rule inside card
            td.line([(106, 1624 + dy), (W - 106, 1624 + dy)], fill=(255, 255, 255, int(42 * sa)), width=2)

            # Three crisp stat columns: Trips | States | Travel Days
            cols = [
                (W // 2 - 300, str(summary["trip_count"]), "TRIPS"),
                (W // 2, str(summary["states_count"]), "STATES"),
                (W // 2 + 300, str(summary["travel_days"]), "TRAVEL DAYS"),
            ]
            for cx_col, val, lbl in cols:
                draw_text_shadow(td, (cx_col, 1678 + dy), val, fonts["stat_num"], (255, 255, 255, ia), anchor="mm")
                draw_text_shadow(td, (cx_col, 1726 + dy), lbl, fonts["stat_lbl"], (190, 212, 238, int(ia * 0.9)), anchor="mm")

            # Vertical column dividers
            td.line([(W // 2 - 150, 1648 + dy), (W // 2 - 150, 1736 + dy)], fill=(255, 255, 255, int(36 * sa)), width=1)
            td.line([(W // 2 + 150, 1648 + dy), (W // 2 + 150, 1736 + dy)], fill=(255, 255, 255, int(36 * sa)), width=1)

        # Bottom imagery credits (always visible until final fade)
        draw_text_shadow(td, (W // 2, 1836), CREDIT_LINE_1, fonts["credit"], (195, 210, 230, 195), anchor="mm", shadow_alpha=180)
        draw_text_shadow(td, (W // 2, 1864), CREDIT_LINE_2, fonts["credit"], (175, 192, 215, 175), anchor="mm", shadow_alpha=165)

        frame = Image.alpha_composite(frame, txt_layer)

        # Last second (34.0 -> 35.0s): smooth fade to black
        rgb_out = frame.convert("RGB")
        if t >= T_FADE_START:
            fade = ease_in_out_sine((t - T_FADE_START) / (DURATION - T_FADE_START))
            rgb_out = Image.blend(rgb_out, Image.new("RGB", (W, H), (0, 0, 0)), fade)

        if preview_mode:
            out_p = os.path.join(preview_dir, f"frame_{t:04.1f}s.png")
            rgb_out.save(out_p)
            print(f"  Saved preview {out_p} (zoom={zoom:.2f}, s2_op={s2_opacity:.2f})")
            continue

        proc.stdin.write(rgb_out.tobytes())

        if (fi + 1) % 105 == 0 or fi == TOTAL_FRAMES - 1:
            elapsed = time.time() - t0_wall
            fps_act = (fi + 1) / elapsed
            eta = (TOTAL_FRAMES - fi - 1) / max(0.01, fps_act)
            print(f"  Frame {fi + 1:4d}/{TOTAL_FRAMES} ({t:5.1f}s) | {fps_act:5.1f} fps | elapsed={elapsed:5.1f}s | eta={eta:5.1f}s", flush=True)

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
