#!/usr/bin/env python3
"""Capture representative frames from every selected public playlist route.
This is an evidence generator, not an automatic channel-identity verdict.
Human review of contact sheets is required before retaining a route.
"""
from __future__ import annotations
import argparse
import concurrent.futures
import json
import re
import subprocess
import time
from collections import defaultdict
from pathlib import Path
from urllib.parse import urlsplit
from PIL import Image, ImageDraw, ImageFont
CCTV = {f"CCTV-{i}" for i in range(1, 18)} | {"CCTV-5+"}
SATELLITES = {
    "北京卫视", "湖南卫视", "浙江卫视", "江苏卫视", "河南卫视", "东方卫视",
    "广东卫视", "深圳卫视", "山东卫视", "安徽卫视", "湖北卫视", "四川卫视",
    "天津卫视", "河北卫视", "山西卫视", "内蒙古卫视", "辽宁卫视", "吉林卫视",
    "黑龙江卫视", "东南卫视", "江西卫视", "广西卫视", "海南卫视", "重庆卫视",
    "贵州卫视", "云南卫视", "西藏卫视", "陕西卫视", "甘肃卫视", "青海卫视",
    "宁夏卫视", "新疆卫视", "兵团卫视",
}
SPORTS = {
    "广东体育", "五星体育", "北京体育", "天津体育", "劲爆体育",
    "咪咕体育", "纬来体育", "博斯体育", "ESPN",
}
SUSPICIOUS = re.compile(
    r"博彩|赌博|下注|投注|娱乐城|返水|开户|彩票|赌场|"
    r"casino|sportsbook|betting|bet now|odds|deposit bonus|free bonus|promo code",
    r"deposit bonus|free bonus|promo code",
    re.I,
)
def parse_playlist(path: Path):
    rows = []
    lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    for i, line in enumerate(lines[:-1]):
        if not line.startswith("#EXTINF:"):
            continue
        url = lines[i + 1].strip()
        if not url.startswith(("http://", "https://")):
            continue
        name = line.rsplit(",", 1)[-1].strip()
        # Preserve canonical playlist names; aliases are normalized by check.py.
        if name not in CCTV | SATELLITES | SPORTS:
            continue
        group_match = re.search(r'group-title="([^"]+)"', line)
        group = group_match.group(1) if group_match else ""
        key = (name, url)
        if not any((r["channel"], r["url"]) == key for r in rows):
            rows.append({
                "channel": name,
                "group": group,
                "url": url,
                "host": urlsplit(url).hostname or "",
            })
    return rows
def capture(row, out_dir: Path):
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", row["channel"])
    route_id = f"{safe}__{abs(hash(row['url'])):x}"[:90]
    route_dir = out_dir / route_id
    route_dir.mkdir(parents=True, exist_ok=True)
    pattern = str(route_dir / "frame_%02d.jpg")
    command = [
        "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
        "-rw_timeout", "12000000", "-user_agent",
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36",
        "-i", row["url"], "-t", "18", "-vf", "fps=1/5",
        "-frames:v", "3", "-q:v", "3", pattern,
    ]
    started = time.monotonic()
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=32)
        frames = sorted(route_dir.glob("frame_*.jpg"))
        row["capture_seconds"] = round(time.monotonic() - started, 2)
        row["frames"] = [str(p.relative_to(out_dir)) for p in frames]
        row["capture_ok"] = bool(frames)
        row["ffmpeg_error"] = (result.stderr or "")[-1200:] if not frames else ""
    except subprocess.TimeoutExpired:
        row.update(capture_ok=False, frames=[], ffmpeg_error="ffmpeg timeout (32s)")
    except Exception as exc:
        row.update(capture_ok=False, frames=[], ffmpeg_error=str(exc)[:1200])
    row["route_id"] = route_id
    return row
def load_font():
    candidates = [
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for path in candidates:
        if Path(path).exists():
            return ImageFont.truetype(path, 17)
    return ImageFont.load_default()
def make_sheets(rows, out_dir: Path):
    font = load_font()
    by_channel = defaultdict(list)
    for row in rows:
        if row.get("capture_ok"):
            by_channel[row["channel"]].append(row)
    sheet_dir = out_dir / "contact_sheets"
    sheet_dir.mkdir(exist_ok=True)
    for channel, routes in by_channel.items():
        tiles = []
        for route in routes:
            for frame in route["frames"]:
                path = out_dir / frame
                try:
                    image = Image.open(path).convert("RGB")
                    image.thumbnail((400, 225))
                    tile = Image.new("RGB", (420, 270), "white")
                    tile.paste(image, ((420-image.width)//2, 8))
                    draw = ImageDraw.Draw(tile)
                    label = f'{channel} | {route["host"][:35]} | {Path(frame).name}'
                    draw.text((8, 238), label, fill="black", font=font)
                    tiles.append(tile)
                except Exception:
                    continue
        if not tiles:
            continue
        cols = 2
        sheet = Image.new("RGB", (cols*420, ((len(tiles)+cols-1)//cols)*270), "#202a36")
        for index, tile in enumerate(tiles):
            sheet.paste(tile, ((index % cols)*420, (index // cols)*270))
        # Preserve canonical playlist names; aliases are normalized by check.py.
        sheet.save(sheet_dir / f"{name}.jpg", quality=88)
def inspect_ocr(rows, out_dir: Path):
    try:
        import pytesseract
    except Exception:
        return
    for row in rows:
        found = []
        for rel in row.get("frames", []):
            try:
                image = Image.open(out_dir / rel)
                text = pytesseract.image_to_string(image, lang="chi_sim+eng")
                hits = sorted(set(SUSPICIOUS.findall(text)))
                if hits:
                    found.extend(hits)
            except Exception:
                continue
        row["ocr_suspicious_terms"] = sorted(set(found))
        row["manual_review_required"] = True
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--playlist", default="JIEGEX-IPTV.m3u")
    parser.add_argument("--out", default="artifacts/source-frame-audit")
    parser.add_argument("--build-start", type=int, required=True)
    args = parser.parse_args()
    playlist = Path(args.playlist)
    out_dir = Path(args.out)
    if not playlist.exists() or playlist.stat().st_mtime < args.build_start:
        raise SystemExit("FAIL: source builder did not produce a fresh playlist; refusing to audit stale committed data.")
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = parse_playlist(playlist)
    if not rows:
        raise SystemExit("FAIL: no target channel routes found in the freshly generated playlist.")
    print(f"Capturing {len(rows)} selected routes across {len(set(r['channel'] for r in rows))} channels.")
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda row: capture(row, out_dir), rows))
    inspect_ocr(results, out_dir)
    make_sheets(results, out_dir)
    manifest = {
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "playlist": str(playlist),
        "route_count": len(results),
        "captured_route_count": sum(bool(r.get("capture_ok")) for r in results),
        "channels": sorted(set(r["channel"] for r in results)),
        "warning": "Frames are evidence for human inspection only. Successful decoding does not prove channel identity, absence of intermittent gambling inserts, or absence of persistent hardcoded watermarks.",
        "routes": results,
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Captured {manifest['captured_route_count']}/{manifest['route_count']} routes.")
    if not manifest["captured_route_count"]:
        raise SystemExit("FAIL: no frames captured; inspect manifest and source network restrictions.")
    print("Manual review is required; this job intentionally does not auto-approve or delete any stream.")
if __name__ == "__main__":
    main()
