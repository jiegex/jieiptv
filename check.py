import concurrent.futures
import html
import os
import re
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone, timedelta

# JIEGEX-IPTV: IPv4-first playlist builder. The checker measures stream response
# latency; actual playback smoothness still depends on the broadcaster/CDN and
# the viewer's network, so only verified public streams are retained.

RAW = "https://raw.githubusercontent.com"
LOGO = "https://velatv.jiegex.workers.dev/logos/"
LOGO_EXT = ".svg"
PRIMARY = [
    RAW + "/Guovin/iptv-api/gd/output/ipv4/result.m3u",
    RAW + "/Guovin/iptv-api/master/output/ipv4/result.m3u",
    RAW + "/Guovin/iptv-api/gd/output/result.m3u",
]
EXTRA = [
    RAW + "/fanmingming/live/main/tv/m3u/ipv6.m3u",
    RAW + "/fanmingming/live/main/tv/m3u/global.m3u",
    RAW + "/YueChan/Live/main/APTV.m3u",
    RAW + "/ssili126/tv/main/itvlist.m3u",
    RAW + "/YanG-1989/m3u/main/Gather.m3u",
    RAW + "/suxuang/myIPTV/main/ipv4.m3u",
    RAW + "/iptvjs/iptv/main/txt/fmml_ysp.txt",
    "https://iptv-org.github.io/iptv/categories/sports.m3u",
    RAW + "/iptv-org/iptv/master/streams/hk.m3u",
    RAW + "/iptv-org/iptv/master/streams/tw.m3u",
    RAW + "/iptv-org/iptv/master/streams/mo.m3u",
    RAW + "/iptv-org/iptv/master/streams/cn.m3u",
]
CUSTOM_FOOTBALL_M3U_URLS = []
CUSTOM_FOOTBALL_STREAMS = []

OUTPUT = "JIEGEX-IPTV.m3u"
SOURCE_TIMEOUT = 12
STREAM_TIMEOUT = 8
MIN_VALID_CHANNELS = 30
SOURCE_WORKERS = 12
CHECK_WORKERS = 24
MAX_BACKUPS = 4

KEEP_SATELLITES = [
    "北京卫视", "湖南卫视", "浙江卫视", "江苏卫视", "河南卫视",
    "东方卫视", "广东卫视", "深圳卫视", "山东卫视", "安徽卫视",
    "湖北卫视", "四川卫视", "天津卫视", "河北卫视", "山西卫视",
    "内蒙古卫视", "辽宁卫视", "吉林卫视", "黑龙江卫视", "东南卫视",
    "江西卫视", "广西卫视", "海南卫视", "重庆卫视", "贵州卫视",
    "云南卫视", "西藏卫视", "陕西卫视", "甘肃卫视", "青海卫视",
    "宁夏卫视", "新疆卫视", "兵团卫视"
]
NEWS_KW = ["无线新闻", "TVBS新闻", "TVBS News", "凤凰资讯", "东森新闻", "中天新闻", "寰宇新闻", "有线新闻", "Bloomberg", "Al Jazeera", "DW News", "NHK World", "CNA"]
FOOTBALL_KW = [
    "足球", "英超", "西甲", "意甲", "德甲", "法甲", "欧冠", "亚冠",
    "中超", "世界杯", "欧洲杯",
    "爱尔达", "Soccer", "Football", "Premier League", "LaLiga",
    "Serie A", "Bundesliga", "Champions", "FIFA", 
    "beIN", "Sky Sports", "TNT Sports", "DAZN"
]
BASKETBALL_KW = ["篮球", "NBA", "CBA"]
SPORTS_KW = [
    "CCTV-5", "CCTV5", "体育", "广东体育", "五星体育", "北京体育", "天津体育",
    "纬来体育", "博斯", "ESPN", "FOX Sports", "咪咕"
]
KEEP_HKTW = [
    "凤凰卫视", "凤凰中文", "凤凰资讯", "香港卫视", "香港31台", "香港32台", "澳门卫视", "澳门莲花",
    "澳亚", "澳视", "翡翠", "明珠", "星河", "无线", "TVB", "J2", "星空",
    "卫视中文", "卫视电影", "卫视西片", "TVBS", "中天", "东森", "中视",
    "华视", "非凡", "寰宇", "壹电视", "Now", "ViuTV", "HOY", "有线",
    "千禧", "美亚", "天映", "华娱", "东风", "Cinemax", "AXN",
    "Channel V", "V音乐", "音乐台", "MTV", "纬来电影", "纬来戏剧", "纬来综合", "东森综合", "八大",
    "龙祥", "阳光卫视", "国家地理", "Discovery", "探索", "动物星球"
]
EXCLUDE_KW = [
    "凤凰香港", "凤凰电影", "凤凰美洲", "凤凰欧洲", "日本", "NHK", "富士",
    "朝日", "TBS", "东京", "日剧", "翡翠北美", "华丽翡翠", "翡翠1", "翡翠2",
    "三立", "年代", "民视", "民視", "高尔夫", "网球", "围棋", "台球", "钓鱼",
    "搏击", "武术", "电竞", "游戏", "棋牌", "赛马", "赛车", "板球", "橄榄球",
    "棒球", "冰球", "Golf", "Tennis", "Cricket", "Racing", "Moto", "WWE",
    "UFC", "购物", "購物", "慈济", "慈濟", "大爱", "大愛", "佛", "好消息",
    "生命", "广播", "廣播", "电台", "電台", "天气", "交通"
]
PROVINCES = [
    "河南", "北京", "天津", "上海", "重庆", "河北", "山西", "内蒙古",
    "辽宁", "吉林", "黑龙江", "江苏", "浙江", "安徽", "福建", "江西",
    "山东", "湖北", "湖南", "广东", "广西", "海南", "四川", "贵州",
    "云南", "西藏", "陕西", "甘肃", "青海", "宁夏", "新疆"
]
TRAD_MAP = str.maketrans(
    "鳳凰資訊衛視無綫新聞東森財經綜合電影體育電視澳門台灣臺亞視華經劇樂線龍風華娛樂千禧陽光探索動物蓮",
    "凤凰资讯卫视无线新闻东森财经综合电影体育电视澳门台湾台亚视华经剧乐线龙风华娱乐千禧阳光探索动物莲"
)
HEADERS = {"User-Agent": "Mozilla/5.0 (Linux; Android 10) AppleWebKit/537.36 Chrome/120 Safari/537.36"}

def logo_filename(name):
    return "ch-" + "-".join(format(ord(char), "x") for char in name) + ".svg"

def ensure_logo(name):
    os.makedirs("logos", exist_ok=True)
    path = os.path.join("logos", logo_filename(name))
    if os.path.exists(path):
        return
    label = html.escape(name[:16])
    size = 35 if len(name) > 9 else 48
    artwork = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 480 270">'
        '<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
        '<stop stop-color="#123b5c"/><stop offset="1" stop-color="#061426"/>'
        '</linearGradient><radialGradient id="r"><stop stop-color="#2b86b8" stop-opacity=".32"/>'
        '<stop offset="1" stop-color="#2b86b8" stop-opacity="0"/></radialGradient></defs>'
        '<rect width="480" height="270" rx="24" fill="url(#g)"/>'
        '<circle cx="240" cy="118" r="160" fill="url(#r)"/>'
        '<path d="M35 222H445" stroke="#d7a638" stroke-opacity=".75" stroke-width="3"/>'
        f'<text x="240" y="143" fill="#f4f8fc" font-family="Arial,sans-serif" font-size="{size}" '
        f'font-weight="700" text-anchor="middle">{label}</text>'
        '<text x="240" y="190" fill="#80b4d4" font-family="Arial,sans-serif" font-size="15" '
        'letter-spacing="5" text-anchor="middle">JIEGEX · VELA TV</text></svg>'
    )
    with open(path, "w", encoding="utf-8") as file:
        file.write(artwork)

def clean_name(raw):
    name = raw.strip().translate(TRAD_MAP)
    # Normalize common TXT source suffixes such as CCTV-5+_体育赛事.
    if re.match(r"^CCTV[- ]?\d{1,2}\+?[_\s]", name, re.I):
        name = re.split(r"[_\s]", name, maxsplit=1)[0]
    name = re.sub(r"CCTV-?5\+", "CCTV-5+", name, flags=re.I)
    name = re.sub(r"CCTV-?5(?!\+)", "CCTV-5", name, flags=re.I)
    name = re.sub(r"\[.*?\]|\(.*?\)|高清|HD|FHD|4K|超清|标清|备用|粤语|国语|\d+M|\d+P", "", name, flags=re.I).strip()
    cctv = re.fullmatch(r"CCTV[- ]?(\d{1,2})(\+?)", name, re.I)
    if cctv:
        return f"CCTV-{int(cctv.group(1))}{cctv.group(2)}"
    aliases = {
        "上海东方卫视": "东方卫视", "上海卫视": "东方卫视",
        "福建东南卫视": "东南卫视", "福建卫视": "东南卫视",
        "凤凰卫视中文": "凤凰中文", "凤凰中文台": "凤凰中文",
        "凤凰卫视资讯": "凤凰资讯", "凤凰资讯台": "凤凰资讯",
        "无线新闻": "无线新闻台", "TVB新闻": "无线新闻台",
        "华娱": "华娱卫视", "东风": "东风卫视", "RTHK31": "香港31台", "RTHK 31": "香港31台", "RTHK32": "香港32台", "RTHK 32": "香港32台", "港台31": "香港31台", "港台32": "香港32台", "RTHK31": "香港31台", "RTHK 31": "香港31台", "RTHK32": "香港32台", "RTHK 32": "香港32台", "港台31": "香港31台", "港台32": "香港32台"
    }
    if name in aliases:
        return aliases[name]
    if "星河" in name:
        return "TVB星河台"
    if "翡翠" in name and not any(x in name for x in ("北美", "华丽")):
        return "翡翠台"
    if "明珠" in name:
        return "明珠台"
    if "channel v" in name.lower() or "v音乐" in name.lower():
        return "Channel [V] 音乐台"
    return name

def local_station_rank(name):
    # Prefer a province's general/main channel over niche local channels.
    for token in ("综合频道", "综合", "新闻综合", "新闻", "一套", "公共"):
        if token in name:
            return ("综合频道", "综合", "新闻综合", "新闻", "一套", "公共").index(token)
    return 99

def add_cctv5_central_entries(output_groups):
    """Expose the sports feeds in Central TV without removing their Sports entries."""
    for channel_name in ("CCTV-5", "CCTV-5+"):
        sports_entries = output_groups.get(("🏅 体育频道", channel_name), [])
        if sports_entries:
            central_entries = [
                (latency, re.sub(
                    r'group-title="[^"]+"',
                    'group-title="📺 央视频道"',
                    ext,
                    count=1,
                ), url)
                for latency, ext, url in sports_entries
            ]
            output_groups.setdefault(("📺 央视频道", channel_name), central_entries)


def classify(extinf, is_primary=False, is_sports=False, force_fb=False):
    raw_name = extinf.split(",")[-1].strip()
    name = clean_name(raw_name)
    if not name or "更新时间" in raw_name:
        return None
    if any(k.lower() in (raw_name + " " + name).lower() for k in EXCLUDE_KW):
        return None
    if re.fullmatch(r"CGTN(?:阿语|法语|西语|英语)", name):
        return None
    gm = re.search(r'group-title="([^"]+)"', extinf)
    source_group = gm.group(1) if gm else ""
    logo = f"{LOGO}{logo_filename(name)}"
    def tag(group):
        return f'#EXTINF:-1 tvg-name="{name}" tvg-logo="{logo}" group-title="{group}",{name}'

    if re.fullmatch(r"CCTV[- ]?5\+?", name, re.I) or any(
        token.lower() in name.lower() for token in ("广东体育", "五星体育", "纬来体育", "东森体育", "ELTA体育", "Now Sports", "劲爆体育")
    ):
        return tag("🏅 体育频道")
    if re.search(r"足球频道|篮球频道|足球赛事|篮球赛事|赛事直播", source_group):
        return tag("⚽ 赛事直播")
    if force_fb or any(k.lower() in name.lower() for k in FOOTBALL_KW):
        return tag("⚽ 赛事直播")
    if any(k.lower() in name.lower() for k in BASKETBALL_KW):
        return tag("⚽ 赛事直播")
    if re.fullmatch(r"CCTV[- ]?5\\+?", name, re.I):
        return tag("🏅 体育频道")
    if is_sports or "体育" in source_group or any(k.lower() in name.lower() for k in SPORTS_KW) or any(
        token.lower() in name.lower() for token in ("now sports", "elta", "东森体育", "纬来体育", "五星体育", "广东体育")
    ):
        return tag("🏅 体育频道")
    if any(k.lower() in name.lower() for k in KEEP_HKTW):
        return tag("🌏 港澳频道")
    if any(k.lower() in name.lower() for k in NEWS_KW):
        return tag("🌏 港澳频道")
    if re.fullmatch(r"CCTV[- ]?(?:[1-4]|[6-9]|1[0-7])", name, re.I):
        return tag("📺 央视频道")
    if "央视频道" in source_group or re.match(r"CCTV[- ]?\d", name, re.I):
        return tag("📺 央视频道")
    if name in KEEP_SATELLITES:
        return tag("📡 卫视频道")
    if "河南" in name and any(x in name for x in ("都市", "梨园", "梨園")):
        return tag("📡 卫视频道")
    return None

def is_source_body(url, body):
    """Accept M3U feeds and simple name,URL TXT feeds without accepting error pages."""
    if "#EXTM3U" in body or "#EXTINF" in body:
        return True
    return bool(
        url.lower().endswith(".txt")
        and re.search(r"(?m)^[^,\r\n]+,https?://", body)
    )


def fetch_text(url, retries=2):
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=SOURCE_TIMEOUT) as response:
                body = response.read().decode("utf-8-sig", errors="ignore")
            if is_source_body(url, body):
                return url, body
        except Exception:
            if attempt + 1 < retries:
                time.sleep(0.4 * (attempt + 1))
    return url, ""

def fetch_sources(urls):
    results = {}
    unique = list(dict.fromkeys(urls))
    with concurrent.futures.ThreadPoolExecutor(max_workers=SOURCE_WORKERS) as pool:
        for url, body in pool.map(fetch_text, unique):
            results[url] = body
    return results

def parse_m3u(body, seen, candidates, **kwargs):
    lines = [line.strip() for line in body.splitlines() if line.strip()]
    for i in range(len(lines) - 1):
        if lines[i].startswith("#EXTINF:") and lines[i + 1].startswith(("http://", "https://")):
            url = lines[i + 1]
            if url in seen:
                continue
            formatted = classify(lines[i], **kwargs)
            if formatted:
                station = clean_name(lines[i].split(",")[-1].strip())
                ensure_logo(station)
                candidates.append((formatted, url))
                seen.add(url)


def parse_text_source(body, seen, candidates):
    """Parse simple name,URL TXT feeds while preserving exact channel aliases."""
    for raw_line in body.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "#genre#" in line.lower() or "," not in line:
            continue
        raw_name, raw_urls = line.split(",", 1)
        urls = re.split(r"#(?=https?://)", raw_urls.strip(), flags=re.I)
        for url in urls:
            url = url.strip()
            if not url.lower().startswith(("http://", "https://")) or url in seen:
                continue
            formatted = classify(f"#EXTINF:-1,{raw_name.strip()}")
            if formatted:
                station = clean_name(raw_name)
                ensure_logo(station)
                candidates.append((formatted, url))
                seen.add(url)


def stream_host(url):
    """Return the host only; ports on one server do not count as diversity."""
    try:
        return (urllib.parse.urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def select_diverse_routes(entries, limit):
    """Keep the fastest route per distinct host; never pad with same-host copies."""
    selected = []
    seen_hosts = set()
    for item in sorted(entries, key=lambda entry: entry[0]):
        host = stream_host(item[2])
        if not host or host in seen_hosts:
            continue
        selected.append(item)
        seen_hosts.add(host)
        if len(selected) >= limit:
            break
    return selected


def parse_hls_target(body, base_url):
    """Return the lightest master variant or latest media segment."""
    lines = [line.strip() for line in body.splitlines() if line.strip()]
    if not lines or lines[0].lstrip("\ufeff") != "#EXTM3U":
        return None
    variants = []
    for index, line in enumerate(lines[:-1]):
        if line.startswith("#EXT-X-STREAM-INF:"):
            next_uri = next((item for item in lines[index + 1:] if not item.startswith("#")), None)
            if next_uri:
                bandwidth = re.search(r"(?:AVERAGE-BANDWIDTH|BANDWIDTH)=(\d+)", line)
                variants.append((int(bandwidth.group(1)) if bandwidth else 10**12,
                                 urllib.parse.urljoin(base_url, next_uri)))
    if variants:
        return "playlist", min(variants, key=lambda item: item[0])[1]
    segments = [line for line in lines if not line.startswith("#")]
    if segments:
        return "segment", urllib.parse.urljoin(base_url, segments[-1])
    return None


def is_media_payload(data, url, content_type=""):
    """Reject HTML/error pages and obviously invalid MPEG-TS responses."""
    sample = data[:512].lstrip().lower()
    if not data or sample.startswith((b"<html", b"<!doctype", b"<?xml", b'{"error', b"[{")):
        return False
    if any(token in sample for token in (b"access denied", b"404 not found", b"502 bad gateway",
                                          b"503 service unavailable", b"forbidden")):
        return False
    path = urllib.parse.urlparse(url).path.lower()
    if path.endswith(".ts") or "video/mp2t" in (content_type or "").lower():
        if len(data) < 564:
            return False
        return any(data[offset] == data[offset + 188] == data[offset + 376] == 0x47
                   for offset in range(min(188, len(data) - 376)))
    if path.endswith((".m4s", ".mp4")):
        return any(box in data[:512] for box in (b"moof", b"styp", b"ftyp"))
    return len(data) >= 512


def read_first_hls_segment(url, depth=0):
    if depth > 2:
        return False
    req = urllib.request.Request(url, headers={**HEADERS, "Range": "bytes=0-65535"})
    with urllib.request.urlopen(req, timeout=STREAM_TIMEOUT) as response:
        data = response.read(65536)
        content_type = response.headers.get("Content-Type", "")
        if response.status not in (200, 206) or not data:
            return False
        if data.lstrip().startswith(b"#EXTM3U") or data.startswith(b"\xef\xbb\xbf#EXTM3U"):
            body = data.decode("utf-8", errors="ignore")
            target = parse_hls_target(body, response.geturl())
            if not target:
                return False
            kind, target_url = target
            if kind == "playlist":
                return read_first_hls_segment(target_url, depth + 1)
            segment_req = urllib.request.Request(
                target_url, headers={**HEADERS, "Range": "bytes=0-4095"}
            )
            with urllib.request.urlopen(segment_req, timeout=STREAM_TIMEOUT) as segment_response:
                chunk = segment_response.read(4096)
                return (segment_response.status in (200, 206) and
                        is_media_payload(chunk, segment_response.geturl(),
                                         segment_response.headers.get("Content-Type", "")))
        return is_media_payload(data, response.geturl(), content_type)

# Exact channel + URL pairs confirmed to carry persistent hardcoded ad overlays,
# wrong-channel gambling/card-game content, or streams that failed frame decoding.
BLOCKED_ROUTES = {
    "CCTV-3": {"http://107.150.60.122/live/cctv3hd.m3u8", "http://69.30.245.50/live/cctv3.m3u8"},
    "CCTV-2": {"http://107.150.60.122/live/cctv2hd.m3u8", "http://198.204.228.26/live/cctv2hd.m3u8"},
    "CCTV-4": {"http://38.75.136.137:98/gslb/dsdqpub/cctv4k.m3u8?auth=testpub", "http://107.150.60.122/live/cctv4hd.m3u8"},
    "CCTV-9": {"http://198.204.228.26/live/cctv9hd.m3u8", "http://107.150.60.122/live/cctv9hd.m3u8"},
    "CCTV-10": {"http://69.30.245.50/live/cctv10.m3u8"},
    "CCTV-11": {"http://204.12.221.218:8181/3m1080p/cctv11.m3u8", "http://198.204.228.26/live/cctv11hd.m3u8"},
    "CCTV-5": {"http://38.75.136.137:98/gslb/dsdqpub/cctv5p.m3u8?auth=testpub", "http://107.150.60.122/live/cctv5hd.m3u8"},
    "CCTV-6": {"http://69.30.245.50/live/cctv6.m3u8", "http://198.204.228.26/live/cctv6hd.m3u8"},
    "CCTV-7": {"http://69.30.245.50/live/cctv7.m3u8", "http://107.150.60.122/live/cctv7hd.m3u8", "http://63.141.230.178:82/gslb/zbdq5.m3u8?id=cctv7hd"},
    "CCTV-8": {"http://69.30.245.50/live/cctv8.m3u8"},
    "CCTV-12": {"http://107.150.60.122/live/cctv12hd.m3u8"},
    "CCTV-13": {"http://74.91.26.218:82/live/cctv13hd.m3u8"},
    "CCTV-14": {"http://198.204.228.26/live/cctv14hd.m3u8", "http://38.75.136.137:98/gslb/dsdqbv/cctv14hd.m3u8?auth=test20251009"},
    "CCTV-15": {"http://204.12.221.218:8181/3m1080p/cctv15.m3u8", "http://74.91.26.218:82/live/cctv15hd.m3u8", "http://63.141.230.178:82/gslb/zbdq5.m3u8?id=cctv15hd", "http://198.204.228.26/live/cctv15hd.m3u8"},
    "CCTV-17": {"http://38.75.136.137:98/gslb/dsdqbv/cctv17hd.m3u8?auth=test20251009"},
    "CCTV-16": {"http://38.75.136.137:98/gslb/dsdqbv/cctv16hd.m3u8?auth=test20251009", "http://38.75.136.137:98/gslb/dsdqpub/cctv16hd.m3u8?auth=testpub"},
    "天津卫视": {
        "http://107.150.60.122/live/tjwshd.m3u8",
        "http://63.141.230.178:82/gslb/zbdq5.m3u8?id=tjwshd",
        "http://38.75.136.137:98/gslb/dsdqpub/tjwshd.m3u8?auth=testpub",
    },
    "海南卫视": {"http://120.76.248.139/live/bfgd/4200000473.m3u8"},
    "山东卫视": {"http://107.150.60.122/live/sdwshd.m3u8", "http://38.75.136.137:98/gslb/dsdqpub/sdwshd.m3u8?auth=testpub", "http://63.141.230.178:82/gslb/zbdq5.m3u8?id=sdwshd", "http://198.204.228.26/live/sdwshd.m3u8"},
    "吉林卫视": {
        "http://198.204.228.26/live/jlwshd.m3u8",
        "http://107.150.60.122/live/jlwshd.m3u8",
        "http://63.141.230.178:82/gslb/zbdq5.m3u8?id=jlwshd",
        "http://38.75.136.137:98/gslb/dsdqpub/jlwshd.m3u8?auth=testpub",
    },
    "河南卫视": {"http://38.75.136.137:98/gslb/dsdqpub/hawshd.m3u8?auth=testpub", "http://107.150.60.122/live/hawshd.m3u8"},
    "河北卫视": {"http://38.75.136.137:98/gslb/dsdqpub/hewshd.m3u8?auth=testpub", "http://63.141.230.178:82/gslb/zbdq5.m3u8?id=hewshd"},
    "湖南卫视": {
        "http://74.91.26.218:82/live/hnwshd.m3u8",
        "http://107.150.60.122/live/hnwshd.m3u8",
        "http://hlsal-ldvt.qing.mgtv.com/nn_live/nn_x64/dWlwPTEyNy4wLjAuMSZ1aWQ9cWluZy1jbXMmbm5fdGltZXpvbmU9OCZjZG5leF9pZD1hbF9obHNfbGR2dCZ1dWlkPTliODY4NmU5ZTM2YzYwMmMmZT02OTE0NjA0JnY9MSZpZD1ITldTWkdTVCZzPTcwN2RiYTc2YzJjNmJmMTQ4MmUyZGYzOWU2NWM3YWFi/HNWSZGST.m3u8",
    },
    "湖北卫视": {"http://107.150.60.122/live/hbwshd.m3u8", "http://63.141.230.178:82/gslb/zbdq5.m3u8?id=hbwshd", "http://120.76.248.139/live/bfgd/4200000102.m3u8"},
    "广东卫视": {"http://38.75.136.137:98/gslb/dsdqpub/gdwshd.m3u8?auth=testpub", "http://63.141.230.178:82/gslb/zbdq5.m3u8?id=gdwshd", "http://120.76.248.139/live/bfgd/4200000092.m3u8", "http://107.150.60.122/live/gdwshd.m3u8"},
    "山西卫视": {"http://107.150.60.122/live/sxwshd.m3u8", "http://204.12.221.218:8181/3m1080p/sxws.m3u8", "http://63.141.230.178:82/gslb/zbdq5.m3u8?id=sxwshd"},
    "宁夏卫视": {
        "http://198.204.228.26/live/nxws.m3u8",
        "http://107.150.60.122/live/nxws.m3u8",
        "https://live.264788.xyz/channel/ningxiaweishi?streamid=e1236348f815c36a0429357e5b5c5f10&livekey=01WgOR41rriMmMkzNsd0UoaxJRwetZdxIvtVk",
    },
    "四川卫视": {
        "http://38.75.136.137:98/gslb/dsdqpub/scwshd.m3u8?auth=testpub",
        "http://63.141.230.178:82/gslb/zbdq5.m3u8?id=scwshd",
        "http://107.150.60.122/live/scwshd.m3u8",
        "https://live.264788.xyz/channel/sichuanweishi4k?streamid=401bf692a1a8b91298f26077d53316d6&livekey=01WgOR41rriMmMkzNsd0UoaxJRwetZdxIvtVk",
    },
    "广西卫视": {"http://107.150.60.122/live/gxwshd.m3u8", "http://198.204.228.26/live/gxwshd.m3u8", "http://63.141.230.178:82/gslb/zbdq5.m3u8?id=gxwshd", "http://38.75.136.137:98/gslb/dsdqpub/gxwshd.m3u8?auth=testpub", "http://120.76.248.139/live/bfgd/4200000116.m3u8"},
    "江苏卫视": {"http://38.75.136.137:98/gslb/dsdqbv/jswshd.m3u8?auth=test20251009", "http://38.75.136.137:98/gslb/dsdqpub/jswshd.m3u8?auth=testpub", "http://107.150.60.122/live/jswshd.m3u8"},
    "深圳卫视": {"http://38.75.136.137:98/gslb/dsdqpub/szwshd.m3u8?auth=testpub", "http://107.150.60.122/live/szwshd.m3u8"},
    "东南卫视": {"http://38.75.136.137:98/gslb/dsdqpub/dnwshd.m3u8?auth=testpub", "http://107.150.60.122/live/dnwshd.m3u8"},
    "新疆卫视": {
        "http://63.141.230.178:82/gslb/zbdq5.m3u8?id=xjws",
        "http://107.150.60.122/live/xjws.m3u8",
        "http://198.204.228.26/live/xjws.m3u8","http://38.75.136.137:98/gslb/dsdqpub/xjws.m3u8?auth=testpub"},
    "北京卫视": {"http://107.150.60.122/live/bjwshd.m3u8", "http://63.141.230.178:82/gslb/zbdq5.m3u8?id=bjwshd"},
    "安徽卫视": {"http://107.150.60.122/live/ahwshd.m3u8", "http://198.204.228.26/live/ahwshd.m3u8"},
    "贵州卫视": {"http://38.75.136.137:98/gslb/dsdqpub/gzwshd.m3u8?auth=testpub", "http://107.150.60.122/live/gzwshd.m3u8"},
    "云南卫视": {"http://192.151.150.154/live/ynwshd.m3u8", "http://107.150.60.122/live/ynwshd.m3u8"},
    "黑龙江卫视": {
        "http://38.75.136.137:98/gslb/dsdqpub/hljwshd.m3u8?auth=testpub",
        "http://107.150.60.122/live/hljwshd.m3u8",
        "http://198.204.228.26/live/hljwshd.m3u8",
    },
    "青海卫视": {
        "http://120.76.248.139/live/bfgd/4200000111.m3u8",
        "http://107.150.60.122/live/qhws.m3u8",
        "http://63.141.230.178:82/gslb/zbdq5.m3u8?id=qhws",
    },
    "甘肃卫视": {"http://38.75.136.137:98/gslb/dsdqpub/gswshd.m3u8?auth=testpub", "http://63.141.230.178:82/gslb/zbdq5.m3u8?id=gswshd", "http://120.76.248.139/live/bfgd/4200000119.m3u8"},
    "重庆卫视": {"http://107.150.60.122/live/cqwshd.m3u8"},
    "浙江卫视": {"http://38.75.136.137:98/gslb/dsdqpub/zjwshd.m3u8?auth=testpub", "http://107.150.60.122/live/zjwshd.m3u8"},
    "东方卫视": {"http://38.75.136.137:98/gslb/dsdqbv/dfwshd.m3u8?auth=test20251009", "http://38.75.136.137:98/gslb/dsdqpub/dfwshd.m3u8?auth=testpub", "http://107.150.60.122/live/dfwshd.m3u8"},
    "陕西卫视": {
        "http://192.151.150.154/live/snwshd.m3u8",
        "http://107.150.60.122/live/snwshd.m3u8",
        "https://live.264788.xyz/channel/shaanxiweishi?streamid=9dc887dba8ecb4e4143baf4f2373800c&livekey=01WgOR41rriMmMkzNsd0UoaxJRwetZdxIvtVk",
    },
    "广东体育": {
        "http://38.75.136.137:98/gslb/dsdqpub/gdty.m3u8?auth=testpub",
        "http://r.jdshipin.com/LiYdg",
    },
    "天津体育": {
        "http://63.141.230.178:82/gslb/zbdq5.m3u8?id=tjtv5",
        "http://38.75.136.137:98/gslb/dsdqpub/tjtv5.m3u8?auth=testpub",
    },
    "辽宁卫视": {
        "http://204.12.221.218:8181/3m1080p/lnws.m3u8",
        "http://107.150.60.122/live/lnwshd.m3u8",
        "http://198.204.228.26/live/lnwshd.m3u8",
        "http://63.141.230.178:82/gslb/zbdq5.m3u8?id=lnwshd",
        "http://38.75.136.137:98/gslb/dsdqpub/lnwshd.m3u8?auth=testpub",
    },
    "江西卫视": {
        "http://107.150.60.122/live/jxwshd.m3u8",
        "http://38.75.136.137:98/gslb/dsdqpub/jxwshd.m3u8?auth=testpub",
        "https://live.264788.xyz/channel/jiangxiweishi?streamid=555198f31caa33506ac6abb70d788959&livekey=01WgOR41rriMmMkzNsd0UoaxJRwetZdxIvtVk",
    },
    "内蒙古卫视": {
        "http://107.150.60.122/live/nmgws.m3u8",
        "http://63.141.230.178:82/gslb/zbdq5.m3u8?id=nmgws",
        "https://live.264788.xyz/channel/neimengguweishi?streamid=81a015dbecf3031d7d847b7a9b059f67&livekey=01WgOR41rriMmMkzNsd0UoaxJRwetZdxIvtVk",
    },
    "西藏卫视": {
        "http://107.150.60.122/live/xzws.m3u8",
        "https://live.264788.xyz/channel/xizangweishi?streamid=4b4e8ea919f1cfd5e43deed1d1675251&livekey=01WgOR41rriMmMkzNsd0UoaxJRwetZdxIvtVk",
    },
    "新疆卫视": {
        "https://live.264788.xyz/channel/xinjiangweishi?streamid=4f481f56ae39ce5d24203471de9df635&livekey=01WgOR41rriMmMkzNsd0UoaxJRwetZdxIvtVk",
    },
}


def is_blocked_route(item):
    """Block only an exact canonical-channel + URL pair; never ban a whole host."""
    extinf, url = item
    channel = extinf.rsplit(",", 1)[-1].strip()
    return url in BLOCKED_ROUTES.get(channel, set())


def blocked_route_reason(item):
    """Return the review reason for a blocked channel/URL pair."""
    if not is_blocked_route(item):
        return ""
    extinf, url = item
    channel = extinf.rsplit(",", 1)[-1].strip()
    if channel == "天津体育":
        return "wrong_channel_or_card_game_content"
    if "hlsal-ldvt.qing.mgtv.com/" in url:
        return "dynamic_or_expiring_token"
    if "live.264788.xyz/" in url or "r.jdshipin.com/" in url:
        return "decode_failure"
    if channel == "黑龙江卫视" and "107.150.60.122" in url:
        return "decode_failure"
    return "persistent_hardcoded_ad_overlay"


def verify_stream(item):
    extinf, url = item
    if is_blocked_route(item):
        return None
    started = time.monotonic()
    try:
        if read_first_hls_segment(url):
            return (time.monotonic() - started, extinf, url)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        pass
    except Exception:
        pass
    return None

def main():
    candidates, seen = [], set()
    custom = [u for u in CUSTOM_FOOTBALL_M3U_URLS]
    urls = PRIMARY + EXTRA + custom
    source_data = fetch_sources(urls)

    # IPv4 primary source has priority; fall back only when unavailable.
    primary_body = next((source_data.get(url, "") for url in PRIMARY if source_data.get(url)), "")
    if primary_body:
        parse_m3u(primary_body, seen, candidates, is_primary=True)
    for url in EXTRA:
        body = source_data.get(url, "")
        if body:
            if url.endswith("/fmml_ysp.txt"):
                parse_text_source(body, seen, candidates)
            else:
                parse_m3u(body, seen, candidates, is_sports=("sports.m3u" in url))
    for url in custom:
        if source_data.get(url):
            parse_m3u(source_data[url], seen, candidates, force_fb=True)
    for name, url in CUSTOM_FOOTBALL_STREAMS:
        if url not in seen:
            ensure_logo(name)
            candidates.append((f'#EXTINF:-1 tvg-name="{name}" tvg-logo="{LOGO}{logo_filename(name)}" group-title="⚽ 赛事直播",{name}', url))
            seen.add(url)

    print(f"已从 {len(urls)} 个地址并发读取源，收集 {len(candidates)} 条候选，开始测速。")
    with concurrent.futures.ThreadPoolExecutor(max_workers=CHECK_WORKERS) as pool:
        checked = list(pool.map(verify_stream, candidates))
    valid = [x for x in checked if x]
    print(f"测速通过 {len(valid)} 条。")

    grouped = {}
    for latency, ext, url in valid:
        group_match = re.search(r'group-title="([^"]+)"', ext)
        group = group_match.group(1) if group_match else "其他"
        name = ext.split(",")[-1].strip()
        grouped.setdefault((group, name), []).append((latency, ext, url))

    if len(grouped) < MIN_VALID_CHANNELS and os.path.exists(OUTPUT):
        print(f"有效频道仅 {len(grouped)} 个（阈值 {MIN_VALID_CHANNELS}），熔断保护：不覆盖旧播放列表。")
        return

    # One main local channel per province; Henan is deliberately listed first.
    local = {}
    for (group, name), entries in grouped.items():
        if group != "🏙️地方频道":
            continue
        province = next((p for p in PROVINCES if p in name), None)
        if province:
            candidate = (local_station_rank(name), min(x[0] for x in entries), name, entries)
            if province not in local or candidate[:2] < local[province][:2]:
                local[province] = candidate

    output_groups = {}
    for key, entries in grouped.items():
        if key[0] != "🏙️地方频道":
            output_groups[key] = entries
    for province, (_, _, name, entries) in local.items():
        output_groups[("🏙️地方频道", name)] = entries

    add_cctv5_central_entries(output_groups)

    group_order = {
        "📺 央视频道": 1, "📡 卫视频道": 2, "🌏 港澳频道": 3,
        "🏅 体育频道": 4, "⚽ 赛事直播": 5
    }
    satellite_order = {name: i for i, name in enumerate(KEEP_SATELLITES)}
    football_order = ["英超", "西甲", "意甲", "德甲", "法甲", "欧冠", "亚冠", "中超", "世界杯", "欧洲杯"]
    hk_order = ["凤凰卫视", "凤凰中文", "凤凰资讯", "翡翠台", "明珠台", "TVB Plus", "TVB星河台", "无线新闻台", "香港31台", "香港卫视", "HOY TV", "ViuTV", "TVBS新闻台", "TVBS亚洲", "澳门卫视", "澳视澳门", "澳视卫星", "东森超视"]
    sports_order = ["CCTV-5", "CCTV-5+", "广东体育", "五星体育", "北京体育", "天津体育", "劲爆体育", "咪咕体育", "纬来体育", "博斯体育", "ESPN"]
    def sort_key(key):
        group, name = key
        rank = group_order.get(group, 99)
        if group == "📡 卫视频道":
            sub = satellite_order.get(name, 999)
        elif group == "📺 央视频道":
            match = re.fullmatch(r"CCTV[- ]?(\d+)(\+?)", name, re.I)
            if match:
                number = int(match.group(1))
                is_core = 1 <= number <= 17 and (not match.group(2) or number == 5)
                sub = number * 10 + (5 if match.group(2) else 0) if is_core else 999
            else:
                sub = 999
        elif group == "🏅 体育频道":
            sub = next((i for i, word in enumerate(sports_order) if word in name), 999)
        elif group == "⚽ 赛事直播":
            sub = next((i for i, word in enumerate(football_order) if word in name), 99)
        elif group == "🌏 港澳频道":
            sub = next((i for i, word in enumerate(hk_order) if word in name), 99)
        else:
            sub = 0
        return rank, sub, name

    sorted_keys = sorted(output_groups, key=sort_key)
    now = datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M")
    epg = RAW + "/Guovin/iptv-api/refs/heads/master/output/epg/epg.gz"
    lines = [f'#EXTM3U x-tvg-url="{epg}"', f"# JIEGEX-UPDATED: {now}"]
    kept = 0
    for key in sorted_keys:
        group, name = key
        limit = 1 if group == "🏙️地方频道" else MAX_BACKUPS
        for _, ext, url in select_diverse_routes(output_groups[key], limit):
            lines.extend((ext, url))
            kept += 1

    playlist_text = "\n".join(lines) + "\n"
    with open(OUTPUT, "w", encoding="utf-8", newline="\n") as file:
        file.write(playlist_text)
    # Publish the legacy live alias as an exact byte-for-byte copy of the canonical playlist.
    shutil.copyfile(OUTPUT, "live.m3u")

    # Publish a static compatibility alias for the curated VELA sports playlist.
    # The source remains VELA-SPORTS.m3u; never rebuild or alter its channel content here.
    shutil.copyfile("VELA-SPORTS.m3u", "sports.m3u")
    print(f"完成：频道 {len(output_groups)} 个，播放地址 {kept} 条；同步输出 {OUTPUT}、live.m3u 与 sports.m3u。")

if __name__ == "__main__":
    main()
