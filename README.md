# Timeline 2026 — Offline Satellite Travel Video Generator

Turn your **Google Maps Timeline JSON** export into a vertical **1080×1920 (9:16), 30 fps** cinematic satellite map animation with smooth camera zoom transitions, vector transport icons, close-up Sentinel-2 terrain views, a summary stats card, and a pure-musical ambient soundtrack — **100% offline during processing** (your GPS coordinates never leave your computer).

> **Note:** Personal JSON exports, rendered videos, audio files, preview images, and downloaded map tiles/gazetteers are intentionally excluded via `.gitignore`.

---

## Versions Included

| Folder | Status | Highlights |
| --- | --- | --- |
| **`v2/`** | **Recommended** | **90s**, `1080×1920 @ 30 fps`, H.264 High + stereo AAC. Smooth GPS spike filtering, Sentinel-2 close-ups, seamless **zero-noise** crossfaded ambient pad soundtrack (`make_sfx_v2.py`), and a clean **stats-only** finale card. Runs directly from the repo root. |
| `v1/` | Archive | `~108.5s`, adds per-mode procedural SFX (`make_sfx_v1.py`, includes filtered noise textures) and a 2-slide finale (Totals + Mode Breakdown). |
| `v0/` | Archive | Original shorter render without audio (`build_timeline.py`, `render_video.py`). |

> `v0/`, `v1/`, and `build_html.py` still assume they sit at the repository root (their original location before organizing into version folders). Use **`v2/`** for the ready-to-run pipeline.

---

## Repository Structure

```text
timeline-2026/
├── fetch_tiles.py          # Downloads broad rectangular satellite map tiles into _work/tiles/
├── build_html.py           # Optional legacy single-file offline HTML exporter (uses v0 layout)
├── requirements.txt        # Python dependencies (Pillow, pycairo, requests)
├── v2/                     # Recommended pipeline (runs directly from repo root)
│   ├── build_timeline_v2.py
│   ├── make_sfx_v2.py
│   └── render_video_v2.py
├── v1/                     # Earlier 2-slide + SFX version (archive)
│   ├── build_timeline_v1.py
│   ├── make_sfx_v1.py
│   └── render_video_v1.py
└── v0/                     # Original silent version (archive)
    ├── build_timeline.py
    └── render_video.py
```

When you run the setup steps below, these ignored local directories/files are created on your machine:

```text
Timeline-2026.json          # Your Google Maps Timeline export (gitignored)
_work/
├── fonts/                  # Barlow Condensed TTF weights
├── geo/                    # GeoNames offline gazetteer (IN.txt + admin1CodesASCII.txt)
└── tiles/
    ├── bm/                 # NASA Blue Marble 500m tiles (z=4..7)
    └── s2/                 # EOX Sentinel-2 cloudless tiles (z=7..10, optional z=11)
v2/
├── trips_data_v2.json      # Generated cleaned route chapters (gitignored)
├── sfx_v2.wav              # Generated stereo soundtrack (gitignored)
├── preview_v2/             # Quick PNG preview frames (gitignored)
└── travel_timeline_2026_v2.mp4  # Final rendered video (gitignored)
```

---

## Privacy Guarantee

- **Zero user coordinates are ever sent to any server.**
- `build_timeline_v2.py` resolves place names **offline** using GeoNames text files stored under `_work/geo/`.
- `fetch_tiles.py` downloads only **broad, whole-degree rectangular map regions** from NASA GIBS and EOX Sentinel-2 cloudless.
- `make_sfx_v2.py` synthesizes the entire soundtrack locally in pure Python stdlib (no external audio downloads).

---

## Prerequisites

- **Python 3.10+**
- **`ffmpeg`** (for H.264 + AAC encoding)
- **Cairo development libraries** (needed to install/build `pycairo`)

Install system packages:

- **Fedora / RHEL:**
  ```bash
  sudo dnf install ffmpeg python3-devel cairo-devel pkgconf-pkg-config gcc
  ```
- **Ubuntu / Debian:**
  ```bash
  sudo apt update && sudo apt install ffmpeg python3-dev libcairo2-dev pkg-config gcc
  ```
- **macOS (Homebrew):**
  ```bash
  brew install ffmpeg cairo pkg-config
  ```

---

## Step-by-Step Setup & Usage (`v2`)

### 1. Clone and install Python dependencies

```bash
git clone https://github.com/uga961/timeline-2026.git
cd timeline-2026
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Place your Google Maps Timeline JSON

Export your Timeline data from Google Maps on your phone:

- **Android:** Settings → Location → Location services → Timeline → Export Timeline data
- **iOS:** Google Maps → Profile → Your Timeline → `...` → Location & privacy settings → Export Timeline data

Save the file at the repo root as **`Timeline-2026.json`**.

*(Optional)* If your export covers multiple years (for example, `Timeline.json`), filter it down to a single year locally:

```bash
python3 -c '
import json
YEAR = "2026"
with open("Timeline.json", encoding="utf-8") as f:
    data = json.load(f)
segs = [
    s for s in data.get("semanticSegments", [])
    if s.get("startTime", "").startswith(YEAR) or s.get("endTime", "").startswith(YEAR)
]
out = {"semanticSegments": segs}
with open("Timeline-2026.json", "w", encoding="utf-8") as f:
    json.dump(out, f)
print(f"Saved {len(segs)} segments for {YEAR} -> Timeline-2026.json")
'
```

### 3. Download offline assets (`_work/`)

#### a) Fonts — Barlow Condensed

Download these 5 TTF files into `_work/fonts/`:

```bash
mkdir -p _work/fonts
for w in Regular Medium SemiBold Bold ExtraBold; do
  curl -fsSL "https://github.com/google/fonts/raw/main/ofl/barlowcondensed/BarlowCondensed-${w}.ttf" \
    -o "_work/fonts/BarlowCondensed-${w}.ttf"
done
```

#### b) Offline GeoNames gazetteer (for reverse-geocoding place names)

```bash
mkdir -p _work/geo
curl -fsSL "https://download.geonames.org/export/dump/IN.zip" -o _work/geo/IN.zip
unzip -o _work/geo/IN.zip IN.txt -d _work/geo
curl -fsSL "https://download.geonames.org/export/dump/admin1CodesASCII.txt" \
  -o _work/geo/admin1CodesASCII.txt
```

> **Outside India?** Download your country's zip (e.g., `US.zip`, `GB.zip`, `DE.zip`) from https://download.geonames.org/export/dump/ and update `GEONAMES_IN` and the `"IN."` prefix inside `load_geonames()` in `v2/build_timeline_v2.py`.

#### c) Satellite map tiles

```bash
python3 fetch_tiles.py
```

This downloads broad rectangular regions into `_work/tiles/bm/` (NASA Blue Marble) and `_work/tiles/s2/` (EOX Sentinel-2 cloudless, `z=7..10`). Edit `build_jobs()` in `fetch_tiles.py` if your travels are outside India or if you want higher-zoom boxes.

> `v2/render_video_v2.py` supports up to `z=11` Sentinel-2 tiles (`max_z=11`) and automatically falls back to `z=10` if `z=11` is not present.

---

### 4. Customize for your own timeline

Because `v2/build_timeline_v2.py` was originally tuned to a specific 2026 travel history in India, there are two ways to run it with your own data:

#### Option A — Customize `v2/build_timeline_v2.py`
Open `v2/build_timeline_v2.py` and adjust:
- `INPUT_JSON` (defaults to `Timeline-2026.json`)
- `start_place` (around line `943`) — your starting home pin (`name`, `state`, `lat`, `lon`)
- Chapter grouping / titles / close-up spotlights inside `main()` and `load_geonames()` (for non-India countries)
- `TRIP_PALETTE` (colors for each route chapter)

#### Option B — Provide your own `v2/trips_data_v2.json` directly
`make_sfx_v2.py` and `render_video_v2.py` only read `v2/trips_data_v2.json`. If you generate that file yourself, use this structure:

```json
{
  "year": 2026,
  "version": "v2",
  "start_place": { "name": "Home City", "state": "State", "lat": 12.9716, "lon": 77.5946 },
  "overall_bbox": { "min_lat": 11.0, "max_lat": 28.0, "min_lon": 75.0, "max_lon": 85.0 },
  "summary": {
    "chapter_km": 1250.0,
    "trip_count": 3,
    "travel_days": 6,
    "states_count": 2,
    "cities_count": 5,
    "places_visited": 18,
    "travel_hours": 24.5,
    "stays_away": 2,
    "walking_km": 12.4
  },
  "trips": [
    {
      "title": "City A – City B",
      "subtitle": "",
      "badge": "",
      "month_label": "January 2026",
      "date_label": "10–11 Jan 2026",
      "dist_km": 350.0,
      "dur_h": 6.5,
      "color": "#FF6B4A",
      "zoom_hint": "regional",
      "bbox": { "min_lat": 12.5, "max_lat": 13.5, "min_lon": 77.5, "max_lon": 80.5 },
      "modes": ["CAR", "TRAIN"],
      "pins": [
        { "name": "City A", "lat": 12.9716, "lon": 77.5946 },
        { "name": "City B", "lat": 13.0827, "lon": 80.2707 }
      ],
      "legs": [
        {
          "type": "CAR",
          "gap": false,
          "dist_km": 350.0,
          "pts": [[12.9716, 77.5946], [13.0827, 80.2707]]
        }
      ]
    }
  ]
}
```

Valid `type` / `modes` values: `FLIGHT`, `TRAIN`, `BUS`, `CAR`, `BIKE`.
Valid `zoom_hint` values: `wide`, `regional`, `close`, `ultra`.

#### Optional timing & video tuning (`v2/render_video_v2.py`)
At the top of `v2/render_video_v2.py`:
```python
W, H = 1080, 1920
FPS = 30
T_INTRO_END = 3.0
CHAPTER_DUR_SCALE = 0.865   # Raise/lower to make the video longer or shorter
FINALE_ZOOM_DUR = 2.2
FINALE_SLIDE1_DUR = 5.6
FINALE_FADE_DUR = 1.6
```
Also update the wide camera bounding box in `precompute_schedule()` if your travel area is outside India, and update the title/month strings if rendering a different year.

---

### 5. Build the route JSON (`v2`)

```bash
python3 v2/build_timeline_v2.py
```

Outputs `v2/trips_data_v2.json` and prints a summary table of all chapters and stats.

### 6. Synthesize the stereo soundtrack (`v2`)

```bash
python3 v2/make_sfx_v2.py
```

Outputs `v2/sfx_v2.wav` (44.1 kHz, 16-bit stereo PCM), frame-accurately synced to `render_video_v2.py`'s timeline:
- Pure-tonal ambient chord pad (`Cmaj9 → Am9 → Fmaj7 → Dm9`) with overlapping raised-cosine crossfades (**zero white noise, zero clicks, zero hard breaks**).
- Subtle cosine-attack pentatonic chimes on pin reveals and a warm harmonic bloom on the finale stats slide.
- Clean linear normalization to `-3.5 dBFS` peak with silky cosine fade-in and fade-out.

*(If you want a silent video, skip this step — `render_video_v2.py` automatically renders without audio if `v2/sfx_v2.wav` does not exist.)*

### 7. Render quick preview frames (recommended)

```bash
python3 v2/render_video_v2.py --preview
```

Saves 8 sample PNGs to `v2/preview_v2/` in a few seconds so you can verify framing, close-ups, labels, and the final stats card before committing to the full encode.

### 8. Render the final MP4

```bash
python3 v2/render_video_v2.py
```

Outputs **`v2/travel_timeline_2026_v2.mp4`** (`1080×1920`, `30 fps`, H.264 High, CRF 18, `yuv420p`, `faststart`, stereo AAC 192 kb/s). On a typical CPU, rendering ~2,700 frames (90s) takes roughly 8–12 minutes (~4 fps).

---

## Troubleshooting

- **`ModuleNotFoundError: No module named 'cairo'`** → Install system Cairo dev packages (see [Prerequisites](#prerequisites)) and re-run `pip install -r requirements.txt`.
- **`FileNotFoundError: ... _work/fonts/BarlowCondensed-*.ttf`** → Complete step 3a to download all 5 font weights.
- **`FileNotFoundError: ... _work/geo/IN.txt`** → Complete step 3b to download and unzip GeoNames data.
- **Map looks blurry or dark/missing** → Make sure `python3 fetch_tiles.py` finished cleanly and check that `_work/tiles/bm` and `_work/tiles/s2` contain `.jpg` files.
- **`ffmpeg: command not found`** → Install `ffmpeg` via your system package manager and verify with `ffmpeg -version`.
- **Want to use `v0/` or `v1/`?** → Either copy those scripts to the repo root or update their `ROOT`, `INPUT_JSON`, `DATA_FILE`, `BM_DIR`, `S2_DIR`, `FONT_DIR`, and `OUT_MP4` constants to match the `v2/` subfolder layout.

---

## Credits & Attribution

- **Satellite Imagery:**
  - NASA Blue Marble (500 m) via NASA GIBS
  - Sentinel-2 cloudless — https://s2maps.eu by EOX IT Services GmbH (Contains modified Copernicus Sentinel data 2016 & 2017)
- **Gazetteer:** [GeoNames](https://www.geonames.org/) (CC BY 4.0)
- **Font:** [Barlow Condensed](https://fonts.google.com/specimen/Barlow+Condensed) (SIL Open Font License 1.1)

## License

Code is released under the [MIT License](LICENSE).
