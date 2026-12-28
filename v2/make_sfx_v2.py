#!/usr/bin/env python3
"""
make_sfx_v2.py
Synthesizes a pure-musical, silky-smooth, ZERO-NOISE stereo ambient soundtrack
(v2/sfx_v2.wav) synced frame-accurately to render_video_v2.py's exact timeline.

Fixes vs v1/make_sfx_v1.py:
  - ZERO white noise / random buffers (completely removes the "fuss fuss" static/radio glitch!)
  - ZERO camera whooshes, ZERO vehicle engine/tire static, ZERO train clicks, ZERO waterfall hiss
  - Seamless overlapping raised-cosine crossfaded ambient pad (Cmaj9 -> Am9 -> Fmaj7 -> Dm9):
      every chord fades smoothly in & out over the previous chord with zero step discontinuities,
      zero breaks, and zero phase clicks across the entire video!
  - Gentle stereo chorus width + slow serene breathing LFO
  - Whisper-soft glassy pentatonic chimes (25 ms raised-cosine attack, pure sine harmonics)
  - Warm glowing finale chord bloom synced to the stats slide (Slide 1 only)
  - Silky cosine fade-in & fade-out to exact 0.0, pure linear normalization (no harsh clipping!)

Pure Python stdlib (strictly offline, zero external audio downloads or dependencies).
"""

import array
import json
import math
import os
import wave

import render_video_v2 as rv

V2_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_FILE = os.path.join(V2_DIR, "trips_data_v2.json")
OUT_WAV = os.path.join(V2_DIR, "sfx_v2.wav")
SR = 44100
TWO_PI = 2.0 * math.pi


def clamp(v, lo=-1.0, hi=1.0):
    return lo if v < lo else (hi if v > hi else v)


def add_ambient_pad_chord(buf_l, buf_r, t0, dur, freqs, vol=0.052, fade_frac=0.34, chord_idx=0):
    """
    Adds one silky ambient pad chord with raised-cosine fade-in & fade-out.
    Because adjacent chords overlap generously and both amplitude AND slope are
    exactly 0 at t0 and t0+dur, crossfades are mathematically seamless with zero breaks.
    """
    i0 = max(0, int(round(t0 * SR)))
    i1 = min(len(buf_l), int(round((t0 + dur) * SR)))
    if i1 <= i0:
        return
    fade_s = max(0.8, dur * fade_frac)
    if fade_s * 2.0 > dur:
        fade_s = dur * 0.5
    inv_fade = 1.0 / fade_s
    weights = (0.38, 0.28, 0.20, 0.14)
    # Alternate subtle stereo detune direction slightly per chord for organic warmth
    dir_sign = 1.0 if (chord_idx % 2 == 0) else -1.0

    for idx in range(i0, i1):
        t = idx / SR
        dt = t - t0
        if dt < fade_s:
            # Smooth raised-cosine fade-in (0 -> 1, zero slope at ends)
            env = 0.5 * (1.0 - math.cos(math.pi * dt * inv_fade))
        elif dt > dur - fade_s:
            rem = dur - dt
            env = 0.5 * (1.0 - math.cos(math.pi * max(0.0, rem) * inv_fade))
        else:
            env = 1.0

        sl = 0.0
        sr = 0.0
        for fi, f in enumerate(freqs):
            w = weights[fi] if fi < len(weights) else 0.12
            det = 1.0 + dir_sign * (0.0014 if fi % 2 == 0 else -0.0014)
            # Pure warm fundamental + very gentle octave shimmer
            sl += w * (math.sin(TWO_PI * f * t) + 0.11 * math.sin(TWO_PI * f * 2.0 * t))
            sr += w * (math.sin(TWO_PI * f * det * t) + 0.11 * math.sin(TWO_PI * f * det * 2.0 * t))

        g = vol * env
        buf_l[idx] += sl * g
        buf_r[idx] += sr * g


def add_soft_chime(buf_l, buf_r, t0, freq, dur=0.85, vol=0.036, pan=0.0):
    """
    Delicate glassy marimba-like harmonic tone with a smooth 25 ms cosine attack
    so it NEVER clicks or pokes out harshly above the ambient pad.
    """
    i0 = max(0, int(round(t0 * SR)))
    i1 = min(len(buf_l), i0 + int(round(dur * SR)))
    if i1 <= i0:
        return
    attack = 0.025
    release_tail = 0.12
    gl = vol * math.sqrt(0.5 * (1.0 - pan))
    gr = vol * math.sqrt(0.5 * (1.0 + pan))
    for idx in range(i0, i1):
        dt = (idx - i0) / SR
        if dt < attack:
            att = 0.5 * (1.0 - math.cos(math.pi * dt / attack))
        else:
            att = 1.0
        env = att * math.exp(-dt * 4.2)
        if dt > dur - release_tail:
            rem = max(0.0, dur - dt)
            env *= 0.5 * (1.0 - math.cos(math.pi * rem / release_tail))
        sig = (
            math.sin(TWO_PI * freq * dt)
            + 0.20 * math.sin(TWO_PI * freq * 2.0 * dt) * math.exp(-dt * 7.5)
        )
        v = sig * env
        buf_l[idx] += v * gl
        buf_r[idx] += v * gr


def add_bloom_chord(buf_l, buf_r, t0, freqs, dur=4.8, vol=0.070, attack=0.45):
    """Warm pure-harmonic chord bloom with cosine attack & smooth fade-out tail."""
    i0 = max(0, int(round(t0 * SR)))
    i1 = min(len(buf_l), i0 + int(round(dur * SR)))
    if i1 <= i0:
        return
    tail_fade = 1.2
    per = vol / max(1, len(freqs))
    for idx in range(i0, i1):
        t = idx / SR
        dt = t - t0
        if dt < attack:
            env = 0.5 * (1.0 - math.cos(math.pi * dt / attack))
        else:
            env = math.exp(-(dt - attack) * (1.8 / max(0.5, dur - attack)))
        if dt > dur - tail_fade:
            rem = max(0.0, dur - dt)
            env *= 0.5 * (1.0 - math.cos(math.pi * rem / tail_fade))
        sl = 0.0
        sr = 0.0
        for fi, f in enumerate(freqs):
            det = 1.0 + (0.0016 if fi % 2 == 0 else -0.0016)
            sl += math.sin(TWO_PI * f * t) + 0.14 * math.sin(TWO_PI * f * 2.0 * t)
            sr += math.sin(TWO_PI * f * det * t) + 0.14 * math.sin(TWO_PI * f * det * 2.0 * t)
        buf_l[idx] += sl * per * env
        buf_r[idx] += sr * per * env


def main():
    with open(DATA_FILE, encoding="utf-8") as f:
        data = json.load(f)
    trips_pre, meta = rv.precompute_schedule(data)
    dur_total = meta["duration"]
    n_samples = int(math.ceil(dur_total * SR))
    print(f"Synthesizing pure-musical ZERO-NOISE stereo track ({dur_total:.2f}s, {n_samples} samples @ {SR}Hz)...")

    buf_l = array.array("f", [0.0]) * n_samples
    buf_r = array.array("f", [0.0]) * n_samples

    # 1. Seamless overlapping ambient documentary pad (Cmaj9 -> Am9 -> Fmaj7 -> Dm9)
    chords = [
        (130.81, 196.00, 246.94, 293.66),  # Cmaj9
        (110.00, 164.81, 196.00, 246.94),  # Am9
        (174.61, 220.00, 261.63, 329.63),  # Fmaj7
        (146.83, 220.00, 261.63, 329.63),  # Dm9
    ]
    # Overlapping chords: each chord lasts 12.2s and a new one enters every 8.2s (4.0s silky crossfade!)
    chord_step = 8.2
    chord_dur = 12.2
    t_chord = -2.0  # start slightly pre-rolled so t=0 already holds a warm full chord under fade-in
    ci = 0
    while t_chord < dur_total + 1.0:
        add_ambient_pad_chord(
            buf_l, buf_r, t_chord, chord_dur,
            chords[ci % len(chords)],
            vol=0.068, fade_frac=0.35, chord_idx=ci,
        )
        t_chord += chord_step
        ci += 1

    # Soft breathing LFO on the pad bed so it feels alive yet effortlessly calm
    for i in range(n_samples):
        t = i / SR
        breath = 0.93 + 0.07 * math.sin(TWO_PI * 0.075 * t)
        # Gentle warm swell into the stats finale
        if t >= meta["t_trips_end"] and t < meta["t_fade_start"]:
            u_fin = min(1.0, (t - meta["t_trips_end"]) / max(0.5, meta["t_fade_start"] - meta["t_trips_end"]))
            swell = 1.0 + 0.16 * math.sin(math.pi * u_fin)
        else:
            swell = 1.0
        m = breath * swell
        buf_l[i] *= m
        buf_r[i] *= m

    # 2. Gentle intro reveal chord (Cmaj9 shimmer)
    add_bloom_chord(buf_l, buf_r, 0.18, (261.63, 329.63, 392.00, 587.33), dur=3.8, vol=0.062, attack=0.38)

    # 3. Whisper-soft ascending pentatonic chimes for pin reveals (pure tonal, never interrupts pad)
    penta = (523.25, 587.33, 659.25, 783.99, 880.00, 1046.50)
    for ti, tr in enumerate(trips_pre):
        t_s = tr["t_start"]
        dur = tr["dur"]
        tf = tr["trans_frac"]
        de = tr["draw_end"]
        draw_start = tf * 0.42
        draw_span = dur * (de - draw_start)

        n_p = len(tr["pins"])
        for pi in range(1, n_p):
            thresh = 0.25 + 0.58 * (pi / max(1, n_p - 1))
            tp = t_s + dur * draw_start + (thresh * 0.85) * draw_span
            note = penta[(ti + pi) % len(penta)]
            pan = -0.22 + 0.44 * (pi / max(1, n_p - 1))
            add_soft_chime(buf_l, buf_r, tp, note, dur=0.72, vol=0.022, pan=pan)

    # 4. Finale warm harmonic bloom on the Stats slide (Slide 1 only — no Slide 2!)
    add_bloom_chord(
        buf_l, buf_r,
        meta["t_trips_end"] + 0.25,
        (196.00, 261.63, 329.63, 392.00),
        dur=4.5, vol=0.048, attack=0.95,
    )
    add_bloom_chord(
        buf_l, buf_r,
        meta["t_slide1_start"] - 0.12,
        (261.63, 329.63, 392.00, 493.88, 587.33),
        dur=max(3.8, dur_total - meta["t_slide1_start"] + 0.1),
        vol=0.072, attack=0.55,
    )
    add_soft_chime(buf_l, buf_r, meta["t_slide1_start"] + 0.05, 783.99, dur=1.4, vol=0.024, pan=-0.16)
    add_soft_chime(buf_l, buf_r, meta["t_slide1_start"] + 0.28, 1046.50, dur=1.6, vol=0.022, pan=0.16)

    # 5. Global silky cosine fade-in & fade-out + pure linear normalization (peak -3.5 dBFS, zero distortion!)
    fade_in_n = int(2.2 * SR)
    fade_start_i = int(meta["t_fade_start"] * SR)
    fade_out_n = max(1, n_samples - fade_start_i)

    # Apply fades first so peak reflects actual output envelope
    for i in range(n_samples):
        g = 1.0
        if i < fade_in_n:
            g *= 0.5 * (1.0 - math.cos(math.pi * i / fade_in_n))
        if i >= fade_start_i:
            u = min(1.0, (i - fade_start_i) / fade_out_n)
            g *= 0.5 * (1.0 + math.cos(math.pi * u))
        buf_l[i] *= g
        buf_r[i] *= g

    peak = max(1e-6, max(max(abs(v) for v in buf_l), max(abs(v) for v in buf_r)))
    target_peak = 0.668  # -3.5 dBFS clean headroom
    scale = min(12.0, target_peak / peak)

    pcm = array.array("h", [0]) * (n_samples * 2)
    for i in range(n_samples):
        vl = clamp(buf_l[i] * scale)
        vr = clamp(buf_r[i] * scale)
        pcm[i * 2] = int(round(vl * 32767.0))
        pcm[i * 2 + 1] = int(round(vr * 32767.0))

    with wave.open(OUT_WAV, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm.tobytes())

    sz_mb = os.path.getsize(OUT_WAV) / (1024 * 1024)
    print(f"Saved {OUT_WAV} ({sz_mb:.2f} MB, raw_peak={peak:.4f}, norm_scale={scale:.2f}, final_peak={peak * scale:.3f}).")


if __name__ == "__main__":
    main()
