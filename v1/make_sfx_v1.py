#!/usr/bin/env python3
"""
make_sfx_v1.py
Synthesizes a clean, subtle, documentary-grade stereo SFX & ambient soundtrack
(_work/sfx_v1.wav) synced frame-accurately to render_video_v1.py's exact timeline!

Pure Python stdlib (zero external audio downloads or dependencies).
Cues included:
  - Warm evolving ambient documentary pad (soft Cmaj9/Am9/Fmaj9 breeze bed)
  - Intro glassy reveal chord
  - Smooth camera fly-in whooshes (direction-panned stereo!)
  - Per-mode active leg textures:
      * FLIGHT: airy high-altitude swept jet whoosh + soft takeoff chime
      * TRAIN: gentle muffled rail track cadence + subtle distant warm train horn interval
      * BUS: warm low-mid coach hum + soft air-brake puff at end
      * CAR: silky subtle road breeze glide
      * BIKE: light crisp airy two-wheeler hum
  - Sparkling waterfall ambience blended subtly during Jagdalpur Waterfalls!
  - Ascending pentatonic pin-pop chimes for every stop & waterfall reveal
  - Finale rising swell, warm chord bloom (Slide 1), bright chime (Slide 2), smooth fade-out
"""

import array
import json
import math
import os
import random
import wave

import render_video_v1 as rv

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA_FILE = os.path.join(ROOT, "_work", "trips_data_v1.json")
OUT_WAV = os.path.join(ROOT, "_work", "sfx_v1.wav")
SR = 44100


def clamp(v, lo=-1.0, hi=1.0):
    return lo if v < lo else (hi if v > hi else v)


def add_chime(buf_l, buf_r, t0, freq, dur=0.55, vol=0.10, pan=0.0):
    i0 = max(0, int(t0 * SR))
    n = int(dur * SR)
    end = min(len(buf_l), i0 + n)
    gl = vol * math.sqrt(0.5 * (1.0 - pan))
    gr = vol * math.sqrt(0.5 * (1.0 + pan))
    twopi = 2.0 * math.pi
    for idx in range(i0, end):
        dt = (idx - i0) / SR
        att = min(1.0, dt / 0.008)
        env = att * math.exp(-dt * 5.8)
        # Glassy marimba-like harmonic tone
        sig = math.sin(twopi * freq * dt) + 0.28 * math.sin(twopi * freq * 2.0 * dt) * math.exp(-dt * 9.0) + 0.08 * math.sin(twopi * freq * 3.0 * dt) * math.exp(-dt * 14.0)
        v = sig * env
        buf_l[idx] += v * gl
        buf_r[idx] += v * gr


def add_chord(buf_l, buf_r, t0, freqs, dur=3.2, vol=0.065, attack=0.35):
    i0 = max(0, int(t0 * SR))
    n = int(dur * SR)
    end = min(len(buf_l), i0 + n)
    twopi = 2.0 * math.pi
    per = vol / max(1, len(freqs))
    for idx in range(i0, end):
        dt = (idx - i0) / SR
        if dt < attack:
            env = math.sin(0.5 * math.pi * dt / attack)
        else:
            env = math.exp(-(dt - attack) * (2.2 / max(0.3, dur - attack)))
        # Slight stereo shimmer via gentle detune
        sl = 0.0
        sr = 0.0
        for fi, f in enumerate(freqs):
            det = 1.0 + (0.0022 if fi % 2 == 0 else -0.0022)
            sl += math.sin(twopi * f * dt) + 0.14 * math.sin(twopi * f * 2.0 * dt)
            sr += math.sin(twopi * f * det * dt) + 0.14 * math.sin(twopi * f * det * 2.0 * dt)
        buf_l[idx] += sl * per * env
        buf_r[idx] += sr * per * env


def add_whoosh(buf_l, buf_r, t0, dur, vol=0.075, pan0=-0.35, pan1=0.35, cutoff_lo=0.03, cutoff_hi=0.19, rng=None):
    i0 = max(0, int(t0 * SR))
    n = int(dur * SR)
    end = min(len(buf_l), i0 + n)
    lp = 0.0
    lp2 = 0.0
    prev_n = 0.0
    for idx in range(i0, end):
        u = (idx - i0) / max(1, n)
        env = math.sin(math.pi * u) ** 1.35
        # Sweeping simple resonant lowpass over gentle band-limited noise
        c = cutoff_lo + (cutoff_hi - cutoff_lo) * math.sin(math.pi * u)
        raw = rng.uniform(-1.0, 1.0)
        hp = raw - prev_n * 0.85
        prev_n = raw
        lp += c * (hp - lp)
        lp2 += c * (lp - lp2)
        pan = pan0 + (pan1 - pan0) * u
        gl = vol * env * math.sqrt(0.5 * (1.0 - pan))
        gr = vol * env * math.sqrt(0.5 * (1.0 + pan))
        buf_l[idx] += lp2 * gl
        buf_r[idx] += lp2 * gr


def add_mode_leg(buf_l, buf_r, mode, t0, dur, pan=0.0, rng=None):
    if dur < 0.12:
        return
    i0 = max(0, int(t0 * SR))
    n = int(dur * SR)
    end = min(len(buf_l), i0 + n)
    gl_base = math.sqrt(0.5 * (1.0 - pan))
    gr_base = math.sqrt(0.5 * (1.0 + pan))
    twopi = 2.0 * math.pi

    if mode == "FLIGHT":
        # Smooth airy jet cabin whoosh + tiny takeoff shimmer
        add_chime(buf_l, buf_r, t0, 587.33, dur=0.42, vol=0.055, pan=pan)
        lp = 0.0
        for idx in range(i0, end):
            u = (idx - i0) / max(1, n)
            env = math.sin(math.pi * u) ** 0.85
            raw = rng.uniform(-1.0, 1.0)
            c = 0.055 + 0.065 * math.sin(math.pi * u)
            lp += c * (raw - lp)
            # Soft jet turbine harmonic undertone
            hum = 0.16 * math.sin(twopi * (112.0 + 28.0 * math.sin(math.pi * u)) * (idx - i0) / SR)
            v = (lp * 0.9 + hum) * 0.095 * env
            buf_l[idx] += v * gl_base
            buf_r[idx] += v * gr_base

    elif mode == "TRAIN":
        # Subtle warm distant horn fifth + gentle rhythmic rail track "da-dum... da-dum"
        if dur >= 0.45:
            add_chord(buf_l, buf_r, t0 + 0.05, [293.66, 369.99], dur=min(0.85, dur * 0.65), vol=0.028, attack=0.14)
        period = 0.24
        for idx in range(i0, end):
            dt = (idx - i0) / SR
            u = dt / max(0.01, dur)
            env = min(1.0, u / 0.12) * min(1.0, (1.0 - u) / 0.14)
            ph = dt % period
            # Double soft click (da-dum)
            click = 0.0
            if ph < 0.028:
                click = math.sin(twopi * 135.0 * ph) * math.exp(-ph * 135.0)
            elif 0.062 <= ph < 0.092:
                p2 = ph - 0.062
                click = 0.72 * math.sin(twopi * 108.0 * p2) * math.exp(-p2 * 135.0)
            v = click * 0.075 * env
            buf_l[idx] += v * gl_base
            buf_r[idx] += v * gr_base

    elif mode == "BUS":
        # Warm low-mid smooth coach hum + soft air-brake puff at end
        lp = 0.0
        for idx in range(i0, end):
            dt = (idx - i0) / SR
            u = dt / max(0.01, dur)
            env = min(1.0, u / 0.15) * min(1.0, (1.0 - u) / 0.15)
            hum = 0.55 * math.sin(twopi * 74.0 * dt) + 0.25 * math.sin(twopi * 148.0 * dt)
            lp += 0.04 * (rng.uniform(-1.0, 1.0) - lp)
            v = (hum * 0.024 + lp * 0.042) * env
            buf_l[idx] += v * gl_base
            buf_r[idx] += v * gr_base
        if dur > 0.35:
            add_whoosh(buf_l, buf_r, t0 + dur - 0.18, 0.16, vol=0.032, pan0=pan, pan1=pan, cutoff_lo=0.22, cutoff_hi=0.38, rng=rng)

    elif mode == "CAR":
        # Silky subtle road tire/breeze glide
        lp = 0.0
        for idx in range(i0, end):
            dt = (idx - i0) / SR
            u = dt / max(0.01, dur)
            env = min(1.0, u / 0.16) * min(1.0, (1.0 - u) / 0.16)
            lp += 0.08 * (rng.uniform(-1.0, 1.0) - lp)
            hum = 0.32 * math.sin(twopi * (92.0 + 14.0 * math.sin(math.pi * u)) * dt)
            v = (lp * 0.052 + hum * 0.016) * env
            buf_l[idx] += v * gl_base
            buf_r[idx] += v * gr_base

    elif mode == "BIKE":
        # Lighter nimble airy two-wheeler harmonic hum
        lp = 0.0
        for idx in range(i0, end):
            dt = (idx - i0) / SR
            u = dt / max(0.01, dur)
            env = min(1.0, u / 0.14) * min(1.0, (1.0 - u) / 0.14)
            lp += 0.12 * (rng.uniform(-1.0, 1.0) - lp)
            hum = 0.45 * math.sin(twopi * (158.0 + 24.0 * math.sin(math.pi * u)) * dt) + 0.18 * math.sin(twopi * 316.0 * dt)
            v = (lp * 0.038 + hum * 0.016) * env
            buf_l[idx] += v * gl_base
            buf_r[idx] += v * gr_base


def add_waterfall_ambience(buf_l, buf_r, t0, dur, vol=0.055, rng=None):
    i0 = max(0, int(t0 * SR))
    n = int(dur * SR)
    end = min(len(buf_l), i0 + n)
    lp_l = lp_r = 0.0
    for idx in range(i0, end):
        u = (idx - i0) / max(1, n)
        env = math.sin(math.pi * u) ** 0.7
        lp_l += 0.14 * (rng.uniform(-1.0, 1.0) - lp_l)
        lp_r += 0.14 * (rng.uniform(-1.0, 1.0) - lp_r)
        buf_l[idx] += lp_l * vol * env
        buf_r[idx] += lp_r * vol * env


def main():
    with open(DATA_FILE, encoding="utf-8") as f:
        data = json.load(f)
    trips_pre, meta = rv.precompute_schedule(data)
    dur_total = meta["duration"]
    n_samples = int(math.ceil(dur_total * SR))
    print(f"Synthesizing stereo SFX ({dur_total:.2f}s, {n_samples} samples @ {SR}Hz)...")

    buf_l = array.array("f", [0.0]) * n_samples
    buf_r = array.array("f", [0.0]) * n_samples
    rng = random.Random(2026)

    # 1. Subtle warm evolving ambient pad bed across entire documentary
    chords = [
        [130.81, 196.00, 246.94, 293.66],  # Cmaj9
        [110.00, 164.81, 196.00, 246.94],  # Am9
        [174.61, 220.00, 261.63, 329.63],  # Fmaj7
        [146.83, 220.00, 261.63, 329.63],  # Dm9
    ]
    twopi = 2.0 * math.pi
    chord_len = 8.0
    for i in range(n_samples):
        t = i / SR
        ci = int(t / chord_len) % len(chords)
        local_u = (t % chord_len) / chord_len
        chord_env = 0.65 + 0.35 * math.sin(math.pi * local_u)
        # Global gentle swell in, slightly softer during busy middle, warm finale bloom, fade out
        if t < 2.2:
            genv = t / 2.2
        elif t >= meta["t_fade_start"]:
            genv = max(0.0, 1.0 - (t - meta["t_fade_start"]) / max(0.1, dur_total - meta["t_fade_start"]))
        elif t >= meta["t_trips_end"]:
            genv = 1.0 + 0.35 * math.sin(math.pi * min(1.0, (t - meta["t_trips_end"]) / 6.0))
        else:
            genv = 0.85
        f0, f1, f2, f3 = chords[ci]
        sl = (0.40 * math.sin(twopi * f0 * t) + 0.28 * math.sin(twopi * f1 * t) + 0.20 * math.sin(twopi * f2 * t) + 0.14 * math.sin(twopi * f3 * t))
        sr = (0.40 * math.sin(twopi * (f0 * 1.0018) * t) + 0.28 * math.sin(twopi * (f1 * 0.9982) * t) + 0.20 * math.sin(twopi * (f2 * 1.0015) * t) + 0.14 * math.sin(twopi * (f3 * 0.9985) * t))
        gain = 0.028 * chord_env * genv
        buf_l[i] += sl * gain
        buf_r[i] += sr * gain

    # 2. Intro opening glassy chime
    add_chord(buf_l, buf_r, 0.25, [261.63, 329.63, 392.00, 587.33], dur=3.1, vol=0.085, attack=0.18)

    # Pentatonic scale for delicate pin pop chimes (C5..G6)
    penta = [523.25, 587.33, 659.25, 783.99, 880.00, 1046.50, 1174.66]

    # 3. Per-chapter camera swooshes, vehicle SFX & pin pops!
    for ti, tr in enumerate(trips_pre):
        t_s = tr["t_start"]
        dur = tr["dur"]
        tf = tr["trans_frac"]
        de = tr["draw_end"]
        draw_start = tf * 0.42
        pan_dir = -0.35 if (ti % 2 == 0) else 0.35

        # Camera fly-in whoosh
        whoosh_dur = max(0.35, dur * tf)
        whoosh_vol = 0.068 if tr.get("zoom_hint") in ("close", "ultra") else 0.052
        add_whoosh(buf_l, buf_r, t_s, whoosh_dur, vol=whoosh_vol, pan0=-pan_dir, pan1=pan_dir, cutoff_lo=0.028, cutoff_hi=0.16, rng=rng)

        # Gentle waterfall ambience for Jagdalpur Waterfalls!
        if "Waterfalls" in tr["title"]:
            add_waterfall_ambience(buf_l, buf_r, t_s + dur * 0.22, dur * 0.72, vol=0.065, rng=rng)

        # Active per-leg transport SFX
        draw_span = dur * (de - draw_start)
        for li, lp in enumerate(tr["legs_pre"]):
            if lp["gap"]:
                continue
            lt0 = t_s + dur * draw_start + lp["start_frac"] * draw_span
            ldur = (lp["end_frac"] - lp["start_frac"]) * draw_span
            leg_pan = -0.22 + 0.44 * (li / max(1, len(tr["legs_pre"]) - 1)) if len(tr["legs_pre"]) > 1 else 0.0
            add_mode_leg(buf_l, buf_r, lp["type"], lt0, ldur, pan=leg_pan, rng=rng)

        # Delicate ascending pin pop chimes
        n_p = len(tr["pins"])
        for pi in range(1, n_p):
            thresh = 0.25 + 0.58 * (pi / max(1, n_p - 1))
            tp = t_s + dur * draw_start + (thresh * 0.85) * draw_span
            note = penta[(ti + pi) % len(penta)]
            add_chime(buf_l, buf_r, tp, note, dur=0.45, vol=0.062, pan=(-0.25 + 0.5 * pi / max(1, n_p - 1)))

    # 4. Finale rising swell, Slide 1 bloom, Slide 2 shimmer!
    add_whoosh(buf_l, buf_r, meta["t_trips_end"], 2.3, vol=0.085, pan0=-0.2, pan1=0.2, cutoff_lo=0.02, cutoff_hi=0.21, rng=rng)
    add_chord(buf_l, buf_r, meta["t_slide1_start"] - 0.15, [196.00, 261.63, 329.63, 392.00, 493.88], dur=4.8, vol=0.105, attack=0.28)
    add_chime(buf_l, buf_r, meta["t_slide2_start"] - 0.15, 783.99, dur=0.85, vol=0.085, pan=-0.18)
    add_chime(buf_l, buf_r, meta["t_slide2_start"] + 0.02, 1046.50, dur=1.05, vol=0.080, pan=0.18)
    add_chord(buf_l, buf_r, meta["t_slide2_start"] - 0.10, [261.63, 329.63, 392.00, 523.25], dur=4.4, vol=0.082, attack=0.25)

    # Peak-normalize cleanly (allow boost when raw mix is quiet) & convert to 16-bit PCM stereo WAV
    peak = max(1e-5, max(max(abs(v) for v in buf_l), max(abs(v) for v in buf_r)))
    scale = min(7.0, 0.85 / peak)
    pcm = array.array("h", [0]) * (n_samples * 2)
    fade_start_i = int(meta["t_fade_start"] * SR)
    for i in range(n_samples):
        fout = 1.0
        if i >= fade_start_i:
            fout = max(0.0, 1.0 - (i - fade_start_i) / max(1, n_samples - fade_start_i))
        vl = math.tanh(buf_l[i] * scale) * fout
        vr = math.tanh(buf_r[i] * scale) * fout
        pcm[i * 2] = int(clamp(vl) * 32767)
        pcm[i * 2 + 1] = int(clamp(vr) * 32767)

    with wave.open(OUT_WAV, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm.tobytes())

    sz_mb = os.path.getsize(OUT_WAV) / (1024 * 1024)
    print(f"Saved {OUT_WAV} ({sz_mb:.2f} MB, peak={peak:.3f}, norm_scale={scale:.2f}).")


if __name__ == "__main__":
    main()
