#!/usr/bin/env python3
"""Verify and capture frames for target channel candidates from the PR's source feeds."""
from __future__ import annotations
import argparse
import concurrent.futures
import hashlib
import json
import re
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import check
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
    r"博彩|赌博|下注|投注|娱乐城|返水|开户|彩票|赌场|casino|sportsbook|"
    r"betting|bet now|odds|deposit bonus|free bonus|promo code",
    re.I,
)
TARGETS = CCTV | SATELLITES | SPORTS


def collect_candidates():
    urls = list(dict.fromkeys(check.PRIMARY + check.EXTRA))
    source_data = check.fetch_sources(urls)
    candidates, seen = [], set()
    primary = next((source_data.get(url, "") for url in check.PRIMARY if source_data.get(url)), "")
    if primary:
        check.parse_m3u(primary, seen, candidates, is_primary=True)
    for url in check.EXTRA:
        body = source_data.get(url, "")
        if not body:
            continue
        if url.endswith("/fmml_ysp.txt"):
            check.parse_text_source(body, seen, candidates)
        else:
            check.parse_m3u(body, seen, candidates, is_sports=("sports.m3u" in url))
    selected = []
    blocked = [item for item in candidates if check.is_blocked_route(item)]
    for ext, url in candidates:
        name = ext.rsplit(",", 1)[-1].strip()
        if name in TARGETS and not check.is_blocked_route((ext, url)):
            selected.append((ext, url))
    return len(urls), selected, blocked


def select_distinct_hosts(entries, limit):
    """Pick the fastest route per distinct hostname without depending on check.py version."""
    selected = []
    seen_hosts = set()
    for item in sorted(entries, key=lambda entry: entry[0]):
        host = urlsplit(item[2]).hostname or ""
        host = host.lower()
        if not host or host in seen_hosts:
            continue
        selected.append(item)
        seen_hosts.add(host)
        if len(selected) >= limit:
            break
    return selected


def verify_and_select(candidates):
    print(f"Collected {len(candidates)} target candidates; probing HLS media payloads.")
    with concurrent.futures.ThreadPoolExecutor(max_workers=check.CHECK_WORKERS) as pool:
        valid = [item for item in pool.map(check.verify_stream, candidates) if item]
    grouped = defaultdict(list)
    for latency, ext, url in valid:
        group_match = re.search(r'group-title="([^"]+)"', ext)
        group = group_match.group(1) if group_match else ""
        name = ext.rsplit(",", 1)[-1].strip()
        grouped[(group, name)].append((latency, ext, url))
    rows = []
    for (group, name), entries in grouped.items():
        for latency, ext, url in select_distinct_hosts(entries, getattr(check, 'MAX_BACKUPS', 4)):
            rows.append({
                "channel": name,
                "group": group,
                "url": url,
                "host": urlsplit(url).hostname or "",
                "probe_seconds": round(latency, 3),
            })
    print(f"Payload probe passed {len(valid)} routes; selected {len(rows)} routes across {len(grouped)} channel/group pairs.")
    return rows


def capture(row, out_dir):
    route_id = hashlib.sha1(row["url"].encode("utf-8")).hexdigest()[:12]
    folder = out_dir / (re.sub(r"[^A-Za-z0-9._-]+", "_", row["channel"])[:40] + "_" + route_id)
    folder.mkdir(parents=True, exist_ok=True)
    command = [
        "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
        "-rw_timeout", "12000000", "-user_agent", "Mozilla/5.0 Chrome/120",
        "-i", row["url"], "-t", "18", "-vf", "fps=1/5",
        "-frames:v", "3", "-q:v", "3", str(folder / "frame_%02d.jpg"),
    ]
    started = time.monotonic()
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=32)
        frames = sorted(folder.glob("frame_*.jpg"))
        row.update(
            route_id=route_id,
            frames=[str(p.relative_to(out_dir)) for p in frames],
            capture_ok=bool(frames),
            capture_seconds=round(time.monotonic() - started, 2),
            ffmpeg_error=(result.stderr or "")[-1200:] if not frames else "",
        )
    except Exception as exc:
        row.update(route_id=route_id, frames=[], capture_ok=False, ffmpeg_error=str(exc)[:1200])
    return row


def make_sheets(rows, out_dir):
    font_path = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
    font = ImageFont.truetype(font_path, 16) if Path(font_path).exists() else ImageFont.load_default()
    groups = defaultdict(list)
    for row in rows:
        if row.get("capture_ok"):
            groups[row["channel"]].append(row)
    sheet_dir = out_dir / "contact_sheets"
    sheet_dir.mkdir(exist_ok=True)
    for channel, routes in groups.items():
        tiles = []
        for route in routes:
            for frame in route["frames"]:
                image = Image.open(out_dir / frame).convert("RGB")
                image.thumbnail((400, 225))
                tile = Image.new("RGB", (420, 265), "white")
                tile.paste(image, ((420 - image.width) // 2, 5))
                ImageDraw.Draw(tile).text(
                    (8, 237), f"{channel} | {route['host'][:34]} | {Path(frame).name}",
                    font=font, fill="black",
                )
                tiles.append(tile)
        if tiles:
            sheet = Image.new("RGB", (840, ((len(tiles) + 1) // 2) * 265), "#202a36")
            for i, tile in enumerate(tiles):
                sheet.paste(tile, ((i % 2) * 420, (i // 2) * 265))
            safe = re.sub(r"[^A-Za-z0-9._-]+", "_", channel).strip("_") or "channel"
            suffix = hashlib.sha1(channel.encode("utf-8")).hexdigest()[:8]
            sheet.save(sheet_dir / (safe + "_" + suffix + ".jpg"), quality=88)


def inspect_ocr(rows, out_dir):
    try:
        import pytesseract
    except Exception:
        return
    for row in rows:
        hits = set()
        for frame in row.get("frames", []):
            try:
                hits.update(SUSPICIOUS.findall(pytesseract.image_to_string(Image.open(out_dir / frame), lang="chi_sim+eng")))
            except Exception:
                pass
        row["ocr_suspicious_terms"] = sorted(hits)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="artifacts/source-frame-audit")
    args = ap.parse_args()
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    source_count, candidates, blocked = collect_candidates()
    if not candidates:
        raise SystemExit("No target channel candidates were collected from the PR source feeds.")
    rows = verify_and_select(candidates)
    if not rows:
        raise SystemExit("No target route passed the HTTP/HLS media payload probe.")
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        rows = list(pool.map(lambda row: capture(row, out_dir), rows))
    inspect_ocr(rows, out_dir)
    make_sheets(rows, out_dir)
    manifest = {
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "source_feed_count": source_count,
        "candidate_route_count": len(candidates) + len(blocked),
        "blocked_route_count": len(blocked),
        "blocked_routes": [
            {
                "channel": ext.rsplit(",", 1)[-1].strip(),
                "url": url,
                "reason": check.blocked_route_reason((ext, url)),
            }
            for ext, url in blocked
        ],
        "selected_route_count": len(rows),
        "captured_route_count": sum(bool(r.get("capture_ok")) for r in rows),
        "channel_count": len(set(r["channel"] for r in rows)),
        "warning": "Frames and OCR are evidence for human review only. They cannot prove absence of intermittent ad inserts or every hardcoded watermark. No source is auto-approved or auto-deleted.",
        "routes": rows,
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Captured {manifest['captured_route_count']}/{len(rows)} selected routes.")
    if not manifest["captured_route_count"]:
        raise SystemExit("No video frames captured; inspect manifest for geo/IP restrictions or unsupported streams.")
    print("Human review is mandatory before merging the source-list PR.")


if __name__ == "__main__":
    main()
