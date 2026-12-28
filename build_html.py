#!/usr/bin/env python3
"""
build_html.py
Generates a single self-contained offline HTML file (travel_timeline_2026.html)
with embedded blended satellite basemap (NASA Blue Marble + EOX Sentinel-2 cloudless),
embedded cleaned 2026 route data, live 9:16 animation playback, and Chrome MP4/WebM export.
Zero user coordinates are ever sent to any external server!
"""

import base64
import io
import json
import math
import os
import sys

from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import render_video as rv

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA_FILE = os.path.join(ROOT, "_work", "trips_data.json")
OUT_HTML = os.path.join(ROOT, "travel_timeline_2026.html")


def build_embedded_basemap(data):
    """Creates a crisp blended India satellite map JPEG covering a generous wide box."""
    lat_min, lat_max = 6.0, 32.5
    lon_min, lon_max = 70.0, 90.0
    mw, mh = 1080, 1560

    x0, y0 = rv.ll_to_norm(lat_max, lon_min)
    x1, y1 = rv.ll_to_norm(lat_min, lon_max)
    cx = (x0 + x1) * 0.5
    cy = (y0 + y1) * 0.5
    dx = x1 - x0
    dy = y1 - y0
    zoom = min(math.log2(mw / (256.0 * dx)), math.log2(mh / (256.0 * dy)))

    # Temporarily patch render_video W, H for basemap render
    orig_w, orig_h = rv.W, rv.H
    rv.W, rv.H = mw, mh
    bm_store = rv.TileStore(rv.BM_DIR, rv.color_grade_bm, max_z=7)
    s2_store = rv.TileStore(rv.S2_DIR, rv.color_grade_s2, max_z=10)
    bm_img, _ = rv.render_basemap(bm_store, cx, cy, zoom)
    s2_img, has_s2 = rv.render_basemap(s2_store, cx, cy, zoom)
    if has_s2:
        merged = rv.make_s2_land_blend(s2_img, bm_img, 0.72)
    else:
        merged = bm_img
    rv.W, rv.H = orig_w, orig_h

    # Save exact Web Mercator extent covered by the embedded image
    scale = 256.0 * (2.0 ** zoom)
    ext = {
        "x0": cx - (mw * 0.5) / scale,
        "y0": cy - (mh * 0.5) / scale,
        "x1": cx + (mw * 0.5) / scale,
        "y1": cy + (mh * 0.5) / scale,
        "w": mw,
        "h": mh,
    }
    buf = io.BytesIO()
    merged.save(buf, format="JPEG", quality=84, optimize=True)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{b64}", ext, len(buf.getvalue())


def build_embedded_font_css():
    """Embed Barlow Condensed Bold/Medium/ExtraBold subsets or link clean fallback."""
    parts = []
    mapping = [
        ("BarlowCondensed-Medium.ttf", "500"),
        ("BarlowCondensed-SemiBold.ttf", "600"),
        ("BarlowCondensed-Bold.ttf", "700"),
        ("BarlowCondensed-ExtraBold.ttf", "800"),
    ]
    for fn, weight in mapping:
        p = os.path.join(rv.FONT_DIR, fn)
        if os.path.exists(p):
            with open(p, "rb") as f:
                b64 = base64.b64encode(f.read()).decode("ascii")
            parts.append(
                f"@font-face{{font-family:'Barlow Condensed';font-style:normal;font-weight:{weight};"
                f"font-display:swap;src:url(data:font/ttf;base64,{b64}) format('truetype');}}"
            )
    return "\n".join(parts)


def main():
    with open(DATA_FILE, encoding="utf-8") as f:
        data = json.load(f)

    print("Building embedded blended satellite basemap...")
    map_uri, map_ext, map_bytes = build_embedded_basemap(data)
    print(f"Embedded map JPEG: {map_bytes / 1024:.1f} KB")

    font_css = build_embedded_font_css()

    # Keep only compact fields needed for rendering in HTML
    compact = {
        "year": data["year"],
        "start_place": data["start_place"],
        "summary": data["summary"],
        "cleaning_audit": data["cleaning_audit"],
        "overall_bbox": data["overall_bbox"],
        "unique_pins": [p for p in data["unique_pins"] if p["priority"] >= 48],
        "trips": [
            {
                "id": t["id"],
                "title": t["title"],
                "date_label": t["date_label"],
                "month_label": t["month_label"],
                "dist_km": t["dist_km"],
                "color": t["color"],
                "primary_mode": t["primary_mode"],
                "has_flight": t["has_flight"],
                "bbox": t["bbox"],
                "stops": t["stops"],
                "legs": [
                    {"type": l["type"], "gap": l["gap"], "dist_km": l["dist_km"], "pts": l["pts"]}
                    for l in t["legs"]
                ],
            }
            for t in data["trips"]
        ],
    }

    payload_json = json.dumps(compact, separators=(",", ":"))
    ext_json = json.dumps(map_ext, separators=(",", ":"))

    html = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no">
<title>My Travel Timeline 2026</title>
<style>
{font_css}
:root{{--bg:#040b18;--panel:#0b1730;--ink:#f4f8ff;--muted:#9fb4d4;--accent:#38bdf8;}}
*{{box-sizing:border-box;margin:0;padding:0;}}
html,body{{background:var(--bg);color:var(--ink);font-family:'Barlow Condensed',system-ui,sans-serif;min-height:100vh;display:flex;flex-direction:column;align-items:center;justify-content:center;padding:12px;}}
.shell{{width:100%;max-width:440px;display:flex;flex-direction:column;gap:10px;}}
.stage{{position:relative;width:100%;aspect-ratio:9/16;border-radius:18px;overflow:hidden;box-shadow:0 20px 60px rgba(0,0,0,.65),0 0 0 1px rgba(255,255,255,.08);background:#050d1c;}}
canvas{{width:100%;height:100%;display:block;}}
.controls{{background:rgba(11,23,48,.88);backdrop-filter:blur(12px);border:1px solid rgba(255,255,255,.1);border-radius:14px;padding:10px 12px;display:flex;flex-direction:column;gap:8px;}}
.row{{display:flex;align-items:center;gap:8px;}}
button{{font-family:'Barlow Condensed',system-ui,sans-serif;font-weight:700;font-size:17px;letter-spacing:.3px;border:none;border-radius:10px;padding:8px 14px;cursor:pointer;background:#1c3158;color:#fff;transition:transform .12s,background .15s;}}
button:hover{{background:#254073;}}
button:active{{transform:scale(.97);}}
button.primary{{background:linear-gradient(135deg,#0ea5e9,#2563eb);flex:1;}}
button.export{{background:linear-gradient(135deg,#10b981,#059669);flex:1.2;}}
button:disabled{{opacity:.5;cursor:not-allowed;}}
input[type=range]{{flex:1;accent-color:#38bdf8;height:6px;}}
.time{{font-size:16px;font-weight:600;color:var(--muted);min-width:68px;text-align:right;font-variant-numeric:tabular-nums;}}
.status{{font-size:14px;color:var(--muted);text-align:center;min-height:18px;}}
.note{{font-size:13px;color:#7e96bc;text-align:center;line-height:1.3;}}
</style>
</head>
<body>
<div class="shell">
  <div class="stage"><canvas id="c" width="1080" height="1920"></canvas></div>
  <div class="controls">
    <div class="row">
      <button id="playBtn" class="primary">Pause</button>
      <button id="replayBtn">Replay</button>
      <button id="exportBtn" class="export">Export MP4</button>
    </div>
    <div class="row">
      <input id="scrub" type="range" min="0" max="35" step="0.033" value="0">
      <div id="timeLbl" class="time">0.0 / 35s</div>
    </div>
    <div id="status" class="status">Offline self-contained player · Zero location data sent externally</div>
    <div class="note">Trips &ge; 50 km &middot; 16 trips &middot; 10 states &middot; 35 travel days &middot; Local-only months: Feb, Mar, Apr, Dec</div>
  </div>
</div>
<script>
const DATA = {payload_json};
const MAP_EXT = {ext_json};
const MAP_URI = "{map_uri}";

const W = 1080, H = 1920, FPS = 30, DUR = 35.0;
const T_INTRO = 2.5, T_TRIPS_END = 28.0, T_FADE = 34.0;
const canvas = document.getElementById('c');
const ctx = canvas.getContext('2d');
const playBtn = document.getElementById('playBtn');
const replayBtn = document.getElementById('replayBtn');
const exportBtn = document.getElementById('exportBtn');
const scrub = document.getElementById('scrub');
const timeLbl = document.getElementById('timeLbl');
const statusEl = document.getElementById('status');

const mapImg = new Image();
let mapReady = false;
mapImg.onload = () => {{ mapReady = true; drawFrame(curT); }};
mapImg.src = MAP_URI;

const clamp01 = v => v < 0 ? 0 : (v > 1 ? 1 : v);
const lerp = (a,b,t) => a + (b-a)*t;
const easeInOutCubic = t => {{ t=clamp01(t); return t<0.5?4*t*t*t:1-Math.pow(-2*t+2,3)/2; }};
const easeInOutSine = t => -(Math.cos(Math.PI*clamp01(t))-1)/2;
const easeOutCubic = t => 1 - Math.pow(1-clamp01(t),3);

function llToNorm(lat, lon) {{
  const x = (lon + 180) / 360;
  const lc = Math.max(-85.0511, Math.min(85.0511, lat));
  const s = Math.sin(lc * Math.PI / 180);
  const y = 0.5 - Math.log((1+s)/(1-s)) / (4*Math.PI);
  return [x, y];
}}
function normToScr(nx, ny, cx, cy, zoom) {{
  const sc = 256 * Math.pow(2, zoom);
  return [(nx-cx)*sc + W*0.5, (ny-cy)*sc + H*0.5];
}}
function camForBox(bb, padTop=0.19, padBot=0.25, padSide=0.13, maxZ=8.8, minZ=4.7) {{
  const [x0,y0] = llToNorm(bb.max_lat, bb.min_lon);
  const [x1,y1] = llToNorm(bb.min_lat, bb.max_lon);
  const dx = Math.max(1e-5, Math.abs(x1-x0)), dy = Math.max(1e-5, Math.abs(y1-y0));
  const zx = Math.log2((W*(1-2*padSide))/(256*dx));
  const zy = Math.log2((H*(1-padTop-padBot))/(256*dy));
  const z = Math.max(minZ, Math.min(maxZ, Math.min(zx, zy)));
  const mx = (x0+x1)*0.5, my = (y0+y1)*0.5;
  const tsy = H*(padTop + (1-padTop-padBot)*0.5);
  return [mx, my + (H*0.5 - tsy)/(256*Math.pow(2,z)), z];
}}
function buildArc(p0, p1, steps=48, dir=1) {{
  const [x0,y0] = llToNorm(p0[0],p0[1]), [x1,y1] = llToNorm(p1[0],p1[1]);
  const dx=x1-x0, dy=y1-y0, d=Math.hypot(dx,dy)||1e-6;
  const nx=-dy/d, ny=dx/d, bow=d*0.14*dir;
  const mx=(x0+x1)*0.5+nx*bow, my=(y0+y1)*0.5+ny*bow;
  const out=[];
  for(let i=0;i<=steps;i++){{const t=i/steps,mt=1-t;out.push([mt*mt*x0+2*mt*t*mx+t*t*x1,mt*mt*y0+2*mt*t*my+t*t*y1]);}}
  return out;
}}

// Precompute trip timing & normalized polylines
const weights = DATA.trips.map(t => 1 + 0.52*Math.log1p(t.dist_km/110) + (t.has_flight?0.42:0) + (t.dist_km>2500?0.35:0));
const wSum = weights.reduce((a,b)=>a+b,0);
let tCur = T_INTRO, flIdx = 0;
const TRIPS = DATA.trips.map((t, i) => {{
  const dur = (T_TRIPS_END - T_INTRO) * (weights[i]/wSum);
  const t0 = tCur, t1 = tCur + dur; tCur = t1;
  let totalLen = 0;
  const legs = t.legs.map(l => {{
    let npts;
    if (l.type === 'FLIGHT') {{
      const ld = l.pts[1][0]-l.pts[0][0];
      const dir = Math.abs(ld)>5 ? (ld>0?-1:1) : (l.pts[1][1]>l.pts[0][1]?1:-1);
      flIdx++;
      npts = buildArc(l.pts[0], l.pts[1], 52, dir);
    }} else {{
      npts = l.pts.map(p => llToNorm(p[0],p[1]));
    }}
    let len=0; for(let k=1;k<npts.length;k++) len+=Math.hypot(npts[k][0]-npts[k-1][0],npts[k][1]-npts[k-1][1]);
    len = Math.max(len, 1e-6); totalLen += len;
    return {{type:l.type, gap:l.gap, dist_km:l.dist_km, npts, len}};
  }});
  let acc=0;
  legs.forEach(l=>{{l.sF=acc/totalLen;acc+=l.len;l.eF=acc/totalLen;}});
  const padS = t.dist_km>600?0.13:0.17, maxZ = t.dist_km<300?9.2:(t.dist_km<700?8.5:7.5);
  return {{...t, t0, t1, dur, legs, cam:camForBox(t.bbox,0.19,0.25,padS,maxZ,4.9), pins:t.stops.map(s=>({{name:s.name,...{{n:llToNorm(s.lat,s.lon)}}}}))}};
}});

const ob = DATA.overall_bbox;
const wideCam = camForBox({{min_lat:Math.min(ob.min_lat,11.2),max_lat:Math.max(ob.max_lat,28.4),min_lon:Math.min(ob.min_lon,75.0),max_lon:Math.max(ob.max_lon,85.4)}},0.18,0.29,0.09,6.2,4.7);
const startN = llToNorm(DATA.start_place.lat, DATA.start_place.lon);
const startCam = [startN[0], startN[1], wideCam[2]];
const ALL_PINS = DATA.unique_pins.map(p => ({{name:p.name, n:llToNorm(p.lat,p.lon)}}));

function getCam(t) {{
  if (t < T_INTRO) {{
    const u = easeInOutSine(t/T_INTRO);
    return [lerp(wideCam[0],startCam[0],u*0.25), lerp(wideCam[1],startCam[1],u*0.25), lerp(wideCam[2]-0.18,wideCam[2]+0.22,u)];
  }}
  if (t >= T_TRIPS_END) {{
    const u = easeInOutCubic(Math.min(1,(t-T_TRIPS_END)/1.9));
    const lc = TRIPS[TRIPS.length-1].cam;
    const dr = t<T_TRIPS_END+1.9?0:0.06*((t-T_TRIPS_END-1.9)/4.2);
    return [lerp(lc[0],wideCam[0],u), lerp(lc[1],wideCam[1],u), lerp(lc[2],wideCam[2]+dr,u)];
  }}
  let prev = [lerp(wideCam[0],startCam[0],0.25), lerp(wideCam[1],startCam[1],0.25), wideCam[2]+0.22];
  for (const tr of TRIPS) {{
    if (t <= tr.t1) {{
      const uT = (t-tr.t0)/tr.dur, tf = Math.min(0.45, 0.72/tr.dur);
      if (uT < tf) {{
        const u = easeInOutCubic(uT/tf);
        return [lerp(prev[0],tr.cam[0],u), lerp(prev[1],tr.cam[1],u), lerp(prev[2],tr.cam[2],u)];
      }}
      const push = (uT-tf)/Math.max(0.01,1-tf);
      return [tr.cam[0], tr.cam[1], tr.cam[2]+0.08*easeOutCubic(push)];
    }}
    prev = tr.cam;
  }}
  return wideCam;
}}

function partialPoly(npts, p) {{
  if (p<=0 || npts.length<2) return {{pts:[], head:null, ang:0}};
  if (p>=1) {{ const n=npts.length; return {{pts:npts, head:npts[n-1], ang:Math.atan2(npts[n-1][1]-npts[n-2][1],npts[n-1][0]-npts[n-2][0])}}; }}
  let tot=0; const segs=[];
  for(let i=1;i<npts.length;i++){{const d=Math.hypot(npts[i][0]-npts[i-1][0],npts[i][1]-npts[i-1][1]);segs.push(d);tot+=d;}}
  const target=tot*p, out=[npts[0]]; let acc=0, ang=0;
  for(let i=0;i<segs.length;i++){{
    if(acc+segs[i]>=target){{const r=segs[i]>1e-12?(target-acc)/segs[i]:0;const px=lerp(npts[i][0],npts[i+1][0],r),py=lerp(npts[i][1],npts[i+1][1],r);out.push([px,py]);ang=Math.atan2(npts[i+1][1]-npts[i][1],npts[i+1][0]-npts[i][0]);return {{pts:out,head:[px,py],ang}};}}
    acc+=segs[i];out.push(npts[i+1]);ang=Math.atan2(npts[i+1][1]-npts[i][1],npts[i+1][0]-npts[i][0]);
  }}
  return {{pts:out,head:out[out.length-1],ang}};
}}

function drawGlow(pts, color, alpha, wCore, isGap, isFlight) {{
  if(pts.length<2) return;
  const trace=()=>{{ctx.beginPath();ctx.moveTo(pts[0][0],pts[0][1]);for(let i=1;i<pts.length;i++)ctx.lineTo(pts[i][0],pts[i][1]);}};
  ctx.lineJoin='round';ctx.lineCap='round';
  ctx.save();
  if(isGap){{
    ctx.setLineDash([11,10]);ctx.globalAlpha=alpha*0.32;ctx.strokeStyle=color;ctx.lineWidth=wCore*2.3;trace();ctx.stroke();
    ctx.globalAlpha=alpha*0.86;ctx.lineWidth=wCore*0.9;trace();ctx.stroke();
  }} else if(isFlight){{
    ctx.globalAlpha=alpha*0.18;ctx.strokeStyle=color;ctx.lineWidth=wCore*5;trace();ctx.stroke();
    ctx.globalAlpha=alpha*0.38;ctx.lineWidth=wCore*2.4;trace();ctx.stroke();
    ctx.setLineDash([10,7]);ctx.globalAlpha=alpha*0.95;ctx.strokeStyle='#ffffff';ctx.lineWidth=wCore*1.0;trace();ctx.stroke();
  }} else {{
    ctx.globalAlpha=alpha*0.16;ctx.strokeStyle=color;ctx.lineWidth=wCore*5.2;trace();ctx.stroke();
    ctx.globalAlpha=alpha*0.36;ctx.lineWidth=wCore*2.5;trace();ctx.stroke();
    ctx.globalAlpha=alpha*0.96;ctx.lineWidth=wCore;trace();ctx.stroke();
    ctx.globalAlpha=alpha*0.58;ctx.strokeStyle='#ffffff';ctx.lineWidth=Math.max(1,wCore*0.36);trace();ctx.stroke();
  }}
  ctx.restore();
}}

function drawPlane(x,y,ang,sz=22) {{
  const shape=()=>{{
    ctx.beginPath();
    ctx.moveTo(sz*1.05,0);ctx.quadraticCurveTo(sz*0.6,-sz*0.16,sz*0.15,-sz*0.16);
    ctx.lineTo(-sz*0.12,-sz*0.98);ctx.lineTo(-sz*0.34,-sz*0.92);ctx.lineTo(-sz*0.22,-sz*0.16);
    ctx.lineTo(-sz*0.68,-sz*0.12);ctx.lineTo(-sz*0.90,-sz*0.44);ctx.lineTo(-sz*1.04,-sz*0.40);
    ctx.lineTo(-sz*0.90,0);ctx.lineTo(-sz*1.04,sz*0.40);ctx.lineTo(-sz*0.90,sz*0.44);
    ctx.lineTo(-sz*0.68,sz*0.12);ctx.lineTo(-sz*0.22,sz*0.16);ctx.lineTo(-sz*0.34,sz*0.92);
    ctx.lineTo(-sz*0.12,sz*0.98);ctx.lineTo(sz*0.15,sz*0.16);ctx.quadraticCurveTo(sz*0.6,sz*0.16,sz*1.05,0);
    ctx.closePath();
  }};
  ctx.save();ctx.translate(x+3,y+6);ctx.rotate(ang);ctx.fillStyle='rgba(0,0,0,0.48)';shape();ctx.fill();ctx.restore();
  ctx.save();ctx.translate(x,y);ctx.rotate(ang);ctx.strokeStyle='rgba(255,255,255,0.3)';ctx.lineWidth=5;shape();ctx.stroke();ctx.fillStyle='#ffffff';ctx.fill();ctx.restore();
}}

function shadowText(txt, x, y, font, fill, align='left', base='middle') {{
  ctx.font=font;ctx.textAlign=align;ctx.textBaseline=base;
  ctx.lineWidth=6;ctx.strokeStyle='rgba(4,10,22,0.86)';ctx.lineJoin='round';ctx.strokeText(txt,x,y);
  ctx.fillStyle=fill;ctx.fillText(txt,x,y);
}}

function drawPins(pins, cx, cy, zoom, fontSize, alpha=1) {{
  if(alpha<=0.02) return;
  const placed=[]; ctx.save(); ctx.globalAlpha=alpha;
  ctx.font=`600 ${{fontSize}}px 'Barlow Condensed',sans-serif`;
  for(const p of pins) {{
    const [sx,sy] = normToScr(p.n[0],p.n[1],cx,cy,zoom);
    if(sx<70||sx>W-70||sy<250||sy>1390) continue;
    const tw=ctx.measureText(p.name).width, th=fontSize;
    const opts=[[sx+14,sy,'left',sx+10,sy-th/2-4,sx+16+tw,sy+th/2+4],[sx-14,sy,'right',sx-16-tw,sy-th/2-4,sx-10,sy+th/2+4]];
    let pick=null;
    for(const o of opts){{
      if(o[3]<24||o[5]>W-24||o[4]<220||o[6]>1420) continue;
      if(placed.every(b=>o[5]<b[0]-4||o[3]>b[2]+4||o[6]<b[1]-4||o[4]>b[3]+4)){{pick=o;break;}}
    }}
    if(!pick) continue;
    placed.push([pick[3],pick[4],pick[5],pick[6]]);
    ctx.fillStyle='rgba(5,13,28,0.88)';ctx.beginPath();ctx.arc(sx,sy,9,0,Math.PI*2);ctx.fill();
    ctx.fillStyle='#fff';ctx.beginPath();ctx.arc(sx,sy,5,0,Math.PI*2);ctx.fill();
    shadowText(p.name,pick[0],pick[1],`600 ${{fontSize}}px 'Barlow Condensed',sans-serif`,'#ffffff',pick[2],'middle');
  }}
  ctx.restore();
}}

function drawFrame(t) {{
  ctx.fillStyle='#061022';ctx.fillRect(0,0,W,H);
  const [cx,cy,zoom] = getCam(t);
  if(mapReady) {{
    const [dx0,dy0]=normToScr(MAP_EXT.x0,MAP_EXT.y0,cx,cy,zoom);
    const [dx1,dy1]=normToScr(MAP_EXT.x1,MAP_EXT.y1,cx,cy,zoom);
    ctx.drawImage(mapImg, dx0, dy0, dx1-dx0, dy1-dy0);
  }}
  // Navy top & bottom gradients
  const gt=ctx.createLinearGradient(0,0,0,440);gt.addColorStop(0,'rgba(5,13,28,0.9)');gt.addColorStop(1,'rgba(5,13,28,0)');
  ctx.fillStyle=gt;ctx.fillRect(0,0,W,440);
  const gb=ctx.createLinearGradient(0,1240,0,H);gb.addColorStop(0,'rgba(5,13,28,0)');gb.addColorStop(1,'rgba(5,13,28,0.94)');
  ctx.fillStyle=gb;ctx.fillRect(0,1240,W,H-1240);

  let active=null, cumKm=0, head=null, pins=[];
  if(t < T_INTRO) {{
    const [sx,sy]=normToScr(startN[0],startN[1],cx,cy,zoom);
    const pulse=(t%1.25)/1.25;
    ctx.strokeStyle=`rgba(90,217,255,${{(1-pulse)*0.72}})`;ctx.lineWidth=3;
    ctx.beginPath();ctx.arc(sx,sy,10+34*pulse,0,Math.PI*2);ctx.stroke();
    drawPins([{{name:DATA.start_place.name,n:startN}}],cx,cy,zoom,27,easeOutCubic(Math.min(1,t/0.5)));
  }} else if(t < T_TRIPS_END) {{
    for(const tr of TRIPS) {{
      if(t > tr.t1) {{
        tr.legs.forEach(l=>drawGlow(l.npts.map(p=>normToScr(p[0],p[1],cx,cy,zoom)),tr.color,0.34,2.8,l.gap,l.type==='FLIGHT'));
        cumKm += tr.dist_km;
      }} else if(t >= tr.t0) {{
        active = tr;
        const u = easeInOutSine(clamp01(((t-tr.t0)/tr.dur - 0.10)/0.82));
        for(const l of tr.legs) {{
          if(u <= l.sF) continue;
          const sp = u>=l.eF ? 1 : (u-l.sF)/Math.max(1e-6,l.eF-l.sF);
          const sub = partialPoly(l.npts, sp);
          drawGlow(sub.pts.map(p=>normToScr(p[0],p[1],cx,cy,zoom)),tr.color,1.0,4.3,l.gap,l.type==='FLIGHT');
          cumKm += l.dist_km * sp;
          if(sub.head) head = {{p:normToScr(sub.head[0],sub.head[1],cx,cy,zoom),ang:sub.ang,col:tr.color,fl:l.type==='FLIGHT'}};
        }}
        pins=[tr.pins[0]];
        for(let i=1;i<tr.pins.length;i++) if(u >= 0.30+0.42*(i/Math.max(1,tr.pins.length-1))) pins.push(tr.pins[i]);
        break;
      }}
    }}
    if(head) {{
      if(head.fl) drawPlane(head.p[0],head.p[1],head.ang,23);
      else {{
        ctx.fillStyle=head.col;ctx.globalAlpha=0.35;ctx.beginPath();ctx.arc(head.p[0],head.p[1],17,0,Math.PI*2);ctx.fill();ctx.globalAlpha=1;
        ctx.fillStyle='#fff';ctx.beginPath();ctx.arc(head.p[0],head.p[1],9.5,0,Math.PI*2);ctx.fill();
        ctx.fillStyle=head.col;ctx.beginPath();ctx.arc(head.p[0],head.p[1],5,0,Math.PI*2);ctx.fill();
      }}
    }}
    drawPins(pins.length<=5?pins:[pins[0],pins[Math.floor(pins.length/2)],pins[pins.length-1]],cx,cy,zoom,27,1);
  }} else {{
    cumKm = DATA.summary.total_km;
    const al = lerp(0.55,0.92,easeOutCubic(Math.min(1,(t-T_TRIPS_END)/1.4)));
    TRIPS.forEach(tr=>tr.legs.forEach(l=>drawGlow(l.npts.map(p=>normToScr(p[0],p[1],cx,cy,zoom)),tr.color,al,3.1,l.gap,l.type==='FLIGHT')));
    drawPins(ALL_PINS,cx,cy,zoom,23,easeOutCubic(Math.min(1,(t-T_TRIPS_END-0.5)/1.0)));
  }}

  // Top header
  shadowText('My Travel Timeline 2026', W/2, 118, "700 66px 'Barlow Condensed',sans-serif", '#ffffff', 'center', 'middle');
  const sub = t<T_INTRO ? 'January – December 2026' : (t>=T_TRIPS_END ? 'January – November 2026  ·  10 States' : (active?active.month_label:'2026'));
  shadowText(sub, W/2, 178, "500 34px 'Barlow Condensed',sans-serif", '#d2e0f4', 'center', 'middle');
  ctx.fillStyle='rgba(255,255,255,0.28)';ctx.fillRect(W/2-64,207,128,2);

  // Lower third
  if(t < T_INTRO) {{
    shadowText(DATA.start_place.name, 76, 1522, "700 56px 'Barlow Condensed',sans-serif", '#78d7ff');
    shadowText('1 Jan 2026  ·  Starting point', 76, 1580, "500 32px 'Barlow Condensed',sans-serif", '#dce6f5');
    shadowText('0', 76, 1682, "800 118px 'Barlow Condensed',sans-serif", '#ffffff');
    const kw=ctx.measureText('0').width;
    shadowText('km travelled', 76+kw+18, 1702, "600 38px 'Barlow Condensed',sans-serif", '#d2e0f4');
  }} else if(t < T_TRIPS_END && active) {{
    ctx.fillStyle=active.color;ctx.beginPath();ctx.roundRect(56,1492,7,240,3);ctx.fill();
    shadowText(active.title, 78, 1522, "700 56px 'Barlow Condensed',sans-serif", active.color);
    const mt = `${{active.date_label}}  ·  ${{Math.round(active.dist_km).toLocaleString()}} km${{active.primary_mode==='FLIGHT'?'  ·  Flight':''}}`;
    shadowText(mt, 78, 1580, "500 32px 'Barlow Condensed',sans-serif", '#e1eaf6');
    const ks = Math.round(cumKm).toLocaleString();
    shadowText(ks, 78, 1680, "800 118px 'Barlow Condensed',sans-serif", '#ffffff');
    const kw=ctx.measureText(ks).width;
    shadowText('km travelled', 78+kw+18, 1700, "600 38px 'Barlow Condensed',sans-serif", '#d2e0f4');
    const op = clamp01((t-T_INTRO)/(T_TRIPS_END-T_INTRO));
    ctx.fillStyle='rgba(255,255,255,0.18)';ctx.beginPath();ctx.roundRect(78,1778,W-156,5,3);ctx.fill();
    ctx.fillStyle=active.color;ctx.beginPath();ctx.roundRect(78,1778,(W-156)*op,5,3);ctx.fill();
  }} else {{
    const sa = easeOutCubic(clamp01((t-(T_TRIPS_END+0.85))/0.85));
    const dy = 26*(1-sa);
    ctx.save();ctx.globalAlpha=sa;
    ctx.fillStyle='rgba(8,19,40,0.82)';ctx.strokeStyle='rgba(255,255,255,0.18)';ctx.lineWidth=2;
    ctx.beginPath();ctx.roundRect(54,1465+dy,W-108,297,24);ctx.fill();ctx.stroke();
    shadowText(Math.round(DATA.summary.total_km).toLocaleString(), W/2-66, 1546+dy, "800 118px 'Barlow Condensed',sans-serif", '#ffffff', 'right', 'middle');
    shadowText('km travelled', W/2-48, 1564+dy, "600 38px 'Barlow Condensed',sans-serif", '#82daff', 'left', 'middle');
    ctx.fillStyle='rgba(255,255,255,0.18)';ctx.fillRect(106,1624+dy,W-212,2);
    [[W/2-300,DATA.summary.trip_count,'TRIPS'],[W/2,DATA.summary.states_count,'STATES'],[W/2+300,DATA.summary.travel_days,'TRAVEL DAYS']].forEach(([x,v,l])=>{{
      shadowText(String(v),x,1678+dy,"800 72px 'Barlow Condensed',sans-serif",'#ffffff','center','middle');
      shadowText(l,x,1726+dy,"600 24px 'Barlow Condensed',sans-serif",'#bed4ee','center','middle');
    }});
    ctx.restore();
  }}

  // Credits
  shadowText('Imagery: NASA Blue Marble (500 m)  ·  Sentinel-2 cloudless - https://s2maps.eu by EOX IT Services GmbH', W/2, 1836, "500 21px 'Barlow Condensed',sans-serif", 'rgba(195,210,230,0.8)', 'center', 'middle');
  shadowText('(Contains modified Copernicus Sentinel data 2016 & 2017)', W/2, 1864, "500 21px 'Barlow Condensed',sans-serif", 'rgba(175,192,215,0.72)', 'center', 'middle');

  if(t >= T_FADE) {{
    ctx.fillStyle=`rgba(0,0,0,${{easeInOutSine((t-T_FADE)/(DUR-T_FADE))}})`;ctx.fillRect(0,0,W,H);
  }}
}}

let curT = 0, playing = true, lastTs = 0, exporting = false;
function loop(ts) {{
  if(!lastTs) lastTs = ts;
  const dt = Math.min(0.1, (ts-lastTs)/1000); lastTs = ts;
  if(playing && !exporting) {{
    curT += dt;
    if(curT > DUR) curT = DUR;
    scrub.value = curT.toFixed(3);
    timeLbl.textContent = `${{curT.toFixed(1)}} / 35s`;
    if(curT >= DUR) {{ playing = false; playBtn.textContent = 'Play'; }}
  }}
  drawFrame(curT);
  requestAnimationFrame(loop);
}}
playBtn.onclick = () => {{ if(curT>=DUR) curT=0; playing=!playing; playBtn.textContent=playing?'Pause':'Play'; }};
replayBtn.onclick = () => {{ curT=0; playing=true; playBtn.textContent='Pause'; }};
scrub.oninput = () => {{ curT=parseFloat(scrub.value); timeLbl.textContent=`${{curT.toFixed(1)}} / 35s`; drawFrame(curT); }};

exportBtn.onclick = async () => {{
  if(exporting) return;
  exporting = true; playing = false; exportBtn.disabled = true; playBtn.disabled = true;
  const mimes = ['video/mp4;codecs=avc1.42E01E','video/mp4','video/webm;codecs=vp9','video/webm'];
  const mime = mimes.find(m => window.MediaRecorder && MediaRecorder.isTypeSupported(m)) || '';
  const stream = canvas.captureStream(FPS);
  const rec = new MediaRecorder(stream, mime ? {{mimeType:mime, videoBitsPerSecond:6000000}} : {{videoBitsPerSecond:6000000}});
  const chunks = [];
  rec.ondataavailable = e => {{ if(e.data && e.data.size) chunks.push(e.data); }};
  rec.onstop = () => {{
    const ext = (mime.includes('mp4')) ? 'mp4' : 'webm';
    const blob = new Blob(chunks, {{type: mime || 'video/webm'}});
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = `travel_timeline_2026.${{ext}}`;
    a.click();
    statusEl.textContent = `Exported travel_timeline_2026.${{ext}} (${{(blob.size/1048576).toFixed(1)}} MB)`;
    exporting = false; exportBtn.disabled = false; playBtn.disabled = false;
  }};
  curT = 0; rec.start();
  const start = performance.now();
  const step = () => {{
    const el = (performance.now() - start) / 1000;
    curT = Math.min(DUR, el);
    scrub.value = curT.toFixed(3);
    timeLbl.textContent = `${{curT.toFixed(1)}} / 35s`;
    statusEl.textContent = `Recording ${{mime.includes('mp4')?'MP4':'WebM'}}… ${{Math.round(curT/DUR*100)}}%`;
    drawFrame(curT);
    if(el < DUR) requestAnimationFrame(step);
    else rec.stop();
  }};
  requestAnimationFrame(step);
}};

requestAnimationFrame(loop);
</script>
</body>
</html>"""

    with open(OUT_HTML, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"Saved {OUT_HTML} ({os.path.getsize(OUT_HTML) / 1024:.1f} KB)")


if __name__ == "__main__":
    main()
