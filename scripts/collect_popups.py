import datetime
import difflib
import html
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

import hashlib

try:
    from PIL import Image, ImageDraw, ImageFont, ImageOps
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

REFRESH_IMAGES = os.environ.get("REFRESH_IMAGES", "false").lower() == "true"

# Royalty-free Unsplash editorial background photo pool by category (zero copyright risk)
EDITORIAL_PHOTO_POOL = {
    "k_beauty": [
        "https://unsplash.com/photos/2c5R1rXF3sQ/download?force=true&w=1080",
        "https://unsplash.com/photos/vbcSVQVH9VE/download?force=true&w=1080",
    ],
    "fashion": [
        "https://unsplash.com/photos/Q8G9oX_SsEM/download?force=true&w=1080",
        "https://unsplash.com/photos/Ws0skj_Zzrg/download?force=true&w=1080",
    ],
    "food": [
        "https://unsplash.com/photos/fg-PMJF6R7c/download?force=true&w=1080",
        "https://unsplash.com/photos/FY5R1vaNQY4/download?force=true&w=1080",
    ],
    "k_pop": [
        "https://unsplash.com/photos/EDMW9ugRBXc/download?force=true&w=1080",
        "https://unsplash.com/photos/aEiGdFQ8AwY/download?force=true&w=1080",
    ],
    "lifestyle": [
        "https://unsplash.com/photos/aEiGdFQ8AwY/download?force=true&w=1080",
        "https://unsplash.com/photos/ZkrSHdTjTCQ/download?force=true&w=1080",
    ],
}

# --- Configuration from GitHub Actions Secrets ---
SUPABASE_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SUPABASE_SECRET_KEY = os.environ.get("SUPABASE_SECRET_KEY", "")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")

NAVER_CLIENT_ID = os.environ.get("NAVER_CLIENT_ID", "")
NAVER_CLIENT_SECRET = os.environ.get("NAVER_CLIENT_SECRET", "")
GOOGLE_ALERT_RSS_URLS = [
    u.strip()
    for u in os.environ.get("GOOGLE_ALERT_RSS_URLS", "").split(",")
    if u.strip()
]

TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")

# Optional affiliate links auto-attached to every new pop-up card
AFF_LINK_ESIM = os.environ.get("AFF_LINK_ESIM", "").strip()
AFF_LINK_CREATRIP = os.environ.get("AFF_LINK_CREATRIP", "").strip()
AFF_LINK_KLOOK = os.environ.get("AFF_LINK_KLOOK", "").strip()

# General Seoul pop-up queries (News + Blog)
SEARCH_QUERIES = [
    "성수 팝업스토어 오픈",
    "성수동 팝업스토어",
    "더현대 서울 팝업스토어",
    "한남동 팝업스토어",
    "홍대 팝업스토어 오픈",
    "성수 뷰티 팝업",
    "성수 패션 팝업",
    "명동 팝업스토어",
    "잠실 롯데월드몰 팝업",
    "신세계 강남 팝업스토어",
    "서울 팝업스토어 사전예약",
]

# Dedicated K-Pop & Character/Entertainment IP queries (guaranteed quota every run)
KPOP_IP_QUERIES = [
    "아이돌 팝업스토어",
    "케이팝 팝업스토어",
    "앨범 팝업스토어 서울",
    "더현대 서울 아이돌 팝업",
    "캐릭터 팝업스토어 서울",
    "굿즈 팝업스토어 서울",
    "애니 팝업스토어 서울",
    "웹툰 팝업스토어 서울",
]

GOOGLE_NEWS_QUERIES = [
    "성수 팝업스토어 오픈",
    "더현대 서울 팝업스토어",
    "한남동 팝업스토어",
    "홍대 팝업스토어",
    "서울 팝업스토어 무료 증정",
]

GOOGLE_NEWS_KPOP_QUERIES = [
    "아이돌 팝업스토어 서울",
    "K팝 팝업스토어",
    "캐릭터 팝업스토어 서울",
    "굿즈 팝업스토어 성수 더현대",
]

MAX_NEW_PER_RUN = int(os.environ.get("MAX_NEW_PER_RUN", "18"))
MAX_CANDIDATES_TO_PARSE = int(os.environ.get("MAX_CANDIDATES_TO_PARSE", "55"))

NOW_KST = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=9)
TODAY_KST = NOW_KST.strftime("%Y-%m-%d")
DEFAULT_END_KST = (NOW_KST + datetime.timedelta(days=14)).strftime("%Y-%m-%d")

# Noise terms to skip before calling Gemini
NOISE_KEYWORDS = ("주가", "실적", "매출", "임대료", "공실률", "분양", "채용", "인사", "상장")
POPUP_HINTS = ("팝업", "pop-up", "popup", "스토어", "전시", "체험존", "플래그십", "굿즈")
KPOP_IP_HINTS = (
    "아이돌", "케이팝", "k팝", "k-pop", "kpop", "컴백", "앨범", "팬덤", "굿즈", "포토카드",
    "응원봉", "위버스", "하이브", "캐릭터", "애니", "웹툰", "산리오", "포켓몬", "디즈니",
    "해리포터", "텔레토비", "몬치치", "카카오프렌즈", "라인프렌즈", "플레이브", "세븐틴",
    "에스파", "아이브", "스트레이키즈", "르세라핌", "뉴진스", "투바투", "엔시티", "nct", "bts",
)

AREA_DEFAULT_ADDR = {
    "seongsu": ("서울 성동구 성수동 (상세 주소 확인 필요)", "Seongsu-dong, Seongdong-gu, Seoul"),
    "yeouido": ("서울 영등포구 여의대로 108 더현대 서울", "The Hyundai Seoul, 108 Yeoui-daero, Yeongdeungpo-gu, Seoul"),
    "hannam": ("서울 용산구 한남동 (상세 주소 확인 필요)", "Hannam-dong, Yongsan-gu, Seoul"),
    "hongdae": ("서울 마포구 홍대입구 일대 (상세 주소 확인 필요)", "Hongdae, Mapo-gu, Seoul"),
    "other": ("서울시 (상세 주소 확인 필요)", "Seoul, South Korea"),
}

SYSTEM_PROMPT = (
    "You are a Seoul pop-up store editor for foreign tourists. "
    "Analyze the given Korean news/blog headline, summary, and excerpt. "
    "Return {\"is_valid_popup\": false} ONLY if it is clearly NOT about a specific upcoming or ongoing pop-up store in Seoul "
    "(e.g., general industry trend, real estate article, past recap already ended before today, non-Seoul city like Busan/Daegu, or a pop-up ALREADY listed in Already Registered Pop-Ups even with romanization/spelling/collab variations such as Jinisslamp vs Genie's Lamp or 7-Eleven Makiki Wine vs Makiki Wine). "
    "IMPORTANT: If it IS a real upcoming or ongoing Seoul pop-up store, DO NOT reject it just because the exact end_date or street address is missing! "
    "Instead, set is_valid_popup=true, leave missing dates as null (or estimate start_date if 'today/this week' is mentioned), "
    "and include 'dates' and/or 'address' in confidence_flags so an editor can verify it.\n"
    "Category rule: use 'k_pop' for ALL K-pop idols, singers, bands, album/merch/photocard pop-ups, entertainment agencies (HYBE/SM/JYP/YG/Weverse), "
    "AND character/anime/webtoon/game/movie IP pop-ups (e.g., Sanrio, Pokemon, Disney, Harry Potter, Teletubbies, Monchhichi, Bread Barber Shop, Kakao/Line Friends, anime/webtoon goods).\n"
    "Populate EVERY field below (do not return empty objects for foreigner_checks, content_en, content_jp, or content_kr). "
    "Never invent unstated facts; use 'unknown' and 'Not announced yet' instead.\n\n"
    'Required format: {"is_valid_popup":true,"slug":"brand-2026-12-29","brand_name":"Brand",'
    '"area":"seongsu","category":"k_beauty","start_date":"2026-12-29","end_date":"2027-01-12",'
    '"opening_hours":"Not announced yet","address_ko":"서울 성동구 ...","address_en":"...",'
    '"walk_in_ok":false,"reservation_required":false,"free_gift":false,"reservation_url":null,'
    '"foreigner_checks":{"phone":{"status":"unknown","en":"...","jp":"...","kr":"..."},'
    '"pay":{"status":"unknown","en":"...","jp":"...","kr":"..."},'
    '"gift":{"status":"unknown","en":"...","jp":"...","kr":"..."}},'
    '"content_en":{"title":"...","oneLiner":"...","highlights":["...","...","..."],"proTip":"...","coupon":"Not announced yet"},'
    '"content_jp":{"title":"...","oneLiner":"...","highlights":["...","...","..."],"proTip":"...","coupon":"公式未発表"},'
    '"content_kr":{"title":"...","oneLiner":"...","highlights":["...","...","..."],"proTip":"...","coupon":"공식 미발표"},'
    '"confidence_flags":["phone","pay"]}.\n'
    "Allowed area: seongsu|yeouido|hongdae|hannam|other. "
    "Allowed category: k_beauty|k_pop|fashion|food|lifestyle. "
    "Allowed status: yes|warn|no|unknown."
)


def strip_html(text: str) -> str:
    clean = re.sub(r"<[^>]+>", " ", text or "")
    return re.sub(r"\s+", " ", html.unescape(clean)).strip()


def http_json(url: str, method: str = "GET", headers=None, payload=None, timeout: int = 30):
    req_headers = {"User-Agent": "SeoulPopPassBot/2.4"}
    if headers:
        req_headers.update(headers)
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw else None


def interleave_lists(buckets: list) -> list:
    """Round-robin interleave a list of item lists so later queries are never starved."""
    out = []
    max_len = max((len(b) for b in buckets), default=0)
    for i in range(max_len):
        for b in buckets:
            if i < len(b):
                out.append(b[i])
    return out


def fetch_article_body(url: str, max_chars: int = 1600) -> str:
    """Fetch readable body text from news or Naver Blog (converted to mobile URL)."""
    if not url or not url.startswith("http"):
        return ""
    target_url = url
    if "blog.naver.com/" in target_url and "m.blog.naver.com/" not in target_url:
        target_url = target_url.replace("://blog.naver.com/", "://m.blog.naver.com/", 1)

    try:
        req = urllib.request.Request(
            target_url,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
                    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
                ),
                "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.8",
            },
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            raw_bytes = resp.read(250_000)
        try:
            page = raw_bytes.decode("utf-8")
        except UnicodeDecodeError:
            page = raw_bytes.decode("cp949", errors="ignore")

        page = re.sub(r"<(script|style|noscript|svg|header|footer|nav)\b[^>]*>.*?</\1>", " ", page, flags=re.S | re.I)
        m = re.search(r"<(article|main)\b[^>]*>(.*?)</\1>", page, flags=re.S | re.I)
        snippet_html = m.group(2) if m else page
        text = strip_html(snippet_html)
        return text[:max_chars]
    except Exception:
        return ""


def fetch_naver_search(endpoint: str, queries: list, display: int = 12, is_kpop_ip: bool = False):
    """Fetch from NAVER API HUB (news or blog) and round-robin interleave across queries."""
    if not (NAVER_CLIENT_ID and NAVER_CLIENT_SECRET):
        return []
    buckets = []
    headers = {
        "X-NCP-APIGW-API-KEY-ID": NAVER_CLIENT_ID,
        "X-NCP-APIGW-API-KEY": NAVER_CLIENT_SECRET,
    }
    for q in queries:
        q_items = []
        url = (
            f"https://naverapihub.apigw.ntruss.com/search/v1/{endpoint}"
            f"?display={display}&sort=date&format=json&query="
            + urllib.parse.quote(q)
        )
        try:
            res = http_json(url, headers=headers, timeout=20)
            for entry in (res or {}).get("items", []):
                title = strip_html(entry.get("title", ""))
                desc = strip_html(entry.get("description", ""))
                link = entry.get("originallink") or entry.get("link") or ""
                if title and desc:
                    q_items.append({
                        "source": f"naver_{endpoint}:{q}",
                        "title": title,
                        "desc": desc,
                        "link": link,
                        "is_kpop_ip": is_kpop_ip,
                    })
            time.sleep(0.12)
        except Exception as exc:
            print(f"[WARN] Naver {endpoint} query '{q}' failed: {exc}")
        if q_items:
            buckets.append(q_items)
    return interleave_lists(buckets)


def fetch_rss_feed(rss_url: str, source_tag: str = "rss", is_kpop_ip: bool = False):
    items = []
    try:
        req = urllib.request.Request(rss_url, headers={"User-Agent": "SeoulPopPassBot/2.4"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            xml_bytes = resp.read()
        root = ET.fromstring(xml_bytes)
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        entries = root.findall(".//atom:entry", ns)
        if entries:
            for e in entries:
                title = strip_html(e.findtext("atom:title", default="", namespaces=ns))
                summary = strip_html(e.findtext("atom:content", default="", namespaces=ns))
                link_el = e.find("atom:link", ns)
                link = link_el.attrib.get("href", "") if link_el is not None else ""
                if title:
                    items.append({
                        "source": source_tag,
                        "title": title,
                        "desc": summary,
                        "link": link,
                        "is_kpop_ip": is_kpop_ip,
                    })
        else:
            for e in root.findall(".//item"):
                title = strip_html(e.findtext("title", default=""))
                summary = strip_html(e.findtext("description", default=""))
                link = e.findtext("link", default="")
                if title:
                    items.append({
                        "source": source_tag,
                        "title": title,
                        "desc": summary,
                        "link": link,
                        "is_kpop_ip": is_kpop_ip,
                    })
    except Exception as exc:
        print(f"[WARN] RSS fetch failed ({rss_url[:65]}...): {exc}")
    return items


def fetch_google_news_and_alerts(queries: list, is_kpop_ip: bool = False, include_alerts: bool = False):
    buckets = []
    for q in queries:
        rss_url = (
            "https://news.google.com/rss/search?q="
            + urllib.parse.quote(q)
            + "&hl=ko&gl=KR&ceid=KR:ko"
        )
        fetched = fetch_rss_feed(rss_url, source_tag=f"gnews:{q}", is_kpop_ip=is_kpop_ip)[:10]
        if fetched:
            buckets.append(fetched)
    if include_alerts:
        for rss_url in GOOGLE_ALERT_RSS_URLS:
            fetched = fetch_rss_feed(rss_url, source_tag="google_alert", is_kpop_ip=False)
            if fetched:
                buckets.append(fetched)
    return interleave_lists(buckets)


def is_promising_candidate(item: dict) -> bool:
    combined = f"{item.get('title', '')} {item.get('desc', '')}".lower()
    if not any(h in combined for h in POPUP_HINTS):
        return False
    if any(n in item.get("title", "") for n in NOISE_KEYWORDS):
        return False
    return True


def looks_like_kpop_ip(item: dict) -> bool:
    if item.get("is_kpop_ip"):
        return True
    combined = f"{item.get('title', '')} {item.get('desc', '')}".lower()
    return any(h in combined for h in KPOP_IP_HINTS)


def supabase_headers(prefer: str = "", content_type: str = "application/json"):
    h = {"apikey": SUPABASE_SECRET_KEY}
    # New sb_secret_ keys are not JWTs and must NOT be sent in Authorization: Bearer
    if SUPABASE_SECRET_KEY and not SUPABASE_SECRET_KEY.startswith("sb_secret_"):
        h["Authorization"] = f"Bearer {SUPABASE_SECRET_KEY}"
    if content_type:
        h["Content-Type"] = content_type
    if prefer:
        h["Prefer"] = prefer
    return h


GENERIC_BRAND_TOKENS = {
    "seoul", "popup", "store", "seongsu", "hannam", "hongdae", "yeouido",
    "hyundai", "korea", "official", "house", "studio", "shop", "cafe",
    "beauty", "fashion", "market", "space", "gallery", "the", "and", "with",
    "서울", "팝업", "팝업스토어", "성수", "성수동", "더현대", "한남", "한남동", "홍대", "스토어",
}


def norm_alnum(text: str) -> str:
    return re.sub(r"[^a-z0-9가-힣]+", "", str(text or "").lower())


def brand_tokens(text: str) -> set:
    raw = re.findall(r"[a-z0-9가-힣]+", str(text or "").lower())
    return {t for t in raw if len(t) >= 3 and t not in GENERIC_BRAND_TOKENS}


def is_duplicate_popup(slug: str, brand: str, area: str, existing_records: list) -> str:
    """Return matched existing brand if duplicate by slug, normalized string, token overlap, or fuzzy ratio."""
    s_low = (slug or "").lower().strip()
    b_norm = norm_alnum(brand)
    b_toks = brand_tokens(brand) | brand_tokens((slug or "").replace("-", " "))

    for rec in existing_records:
        ex_slug = rec["slug"]
        ex_brand = rec["brand_name"]
        ex_norm = rec["norm"]
        ex_toks = rec["tokens"]

        if s_low and ex_slug and s_low == ex_slug:
            return ex_brand
        if b_norm and ex_norm:
            if b_norm == ex_norm:
                return ex_brand
            if len(b_norm) >= 4 and len(ex_norm) >= 4 and (b_norm in ex_norm or ex_norm in b_norm):
                return ex_brand
            if difflib.SequenceMatcher(None, b_norm, ex_norm).ratio() >= 0.78:
                return ex_brand

        shared = b_toks & ex_toks
        distinctive_shared = {t for t in shared if len(t) >= 4}
        if len(distinctive_shared) >= 2:
            return ex_brand
        if len(distinctive_shared) >= 1 and (not area or not rec["area"] or area == rec["area"]):
            return ex_brand
    return ""


def load_existing_records():
    url = f"{SUPABASE_URL}/rest/v1/popups?select=slug,brand_name,area&order=created_at.desc&limit=1000"
    try:
        rows = http_json(url, headers=supabase_headers()) or []
        records = []
        for r in rows:
            slug = str(r.get("slug") or "").lower().strip()
            brand = str(r.get("brand_name") or "").strip()
            area = str(r.get("area") or "").lower().strip()
            if slug or brand:
                records.append({
                    "slug": slug,
                    "brand_name": brand,
                    "area": area,
                    "norm": norm_alnum(brand),
                    "tokens": brand_tokens(brand) | brand_tokens(slug.replace("-", " ")),
                })
        return records
    except Exception as exc:
        print(f"[WARN] Could not load existing popups: {exc}")
        return []


def call_gemini(article_text: str, existing_brands: list = None, retries: int = 3):
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent?key={urllib.parse.quote(GEMINI_API_KEY)}"
    known_block = ""
    if existing_brands:
        known_block = "Already Registered Pop-Ups (skip if same event): " + ", ".join(existing_brands[:120]) + "\n\n"
    payload = {
        "system_instruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "contents": [
            {"parts": [{"text": f"Today is {TODAY_KST}.\n{known_block}Article:\n{article_text[:3200]}"}]}
        ],
        "generationConfig": {
            "responseMimeType": "application/json",
            "temperature": 0.1,
        },
    }
    last_err = None
    for attempt in range(1, retries + 1):
        try:
            res = http_json(url, method="POST", payload=payload, timeout=45)
            text = (
                res.get("candidates", [{}])[0]
                .get("content", {})
                .get("parts", [{}])[0]
                .get("text", "")
            )
            return json.loads(text)
        except urllib.error.HTTPError as err:
            last_err = err
            if err.code in (429, 500, 502, 503, 504) and attempt < retries:
                wait_sec = 4 * attempt
                print(f"[RETRY] Gemini HTTP {err.code} (attempt {attempt}/{retries}), waiting {wait_sec}s...")
                time.sleep(wait_sec)
                continue
            raise
        except Exception as exc:
            last_err = exc
            if attempt < retries:
                time.sleep(3 * attempt)
                continue
            raise
    raise last_err


AREA_PALETTES = {
    "seongsu": ((28, 25, 23), (120, 53, 15)),
    "yeouido": ((30, 27, 75), (134, 25, 143)),
    "hannam": ((23, 23, 23), (68, 64, 60)),
    "hongdae": ((6, 78, 59), (17, 94, 89)),
    "other": ((15, 23, 42), (154, 52, 18)),
}
AREA_LABELS = {
    "seongsu": "SEONGSU",
    "yeouido": "THE HYUNDAI · YEOUIDO",
    "hannam": "HANNAM-DONG",
    "hongdae": "HONGDAE",
    "other": "SEOUL",
}
CAT_LABELS = {
    "k_beauty": "K-BEAUTY",
    "k_pop": "K-POP & IP",
    "fashion": "FASHION",
    "food": "FOOD & CAFE",
    "lifestyle": "LIFESTYLE",
}


def load_font(size: int, bold: bool = False):
    candidates = (
        [
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
            "/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc",
            "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        ]
        if bold
        else [
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
            "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
            "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        ]
    )
    for fp in candidates:
        if os.path.exists(fp):
            try:
                if fp.endswith(".ttc"):
                    try:
                        return ImageFont.truetype(fp, size, index=1)
                    except Exception:
                        return ImageFont.truetype(fp, size, index=0)
                return ImageFont.truetype(fp, size)
            except Exception:
                continue
    return ImageFont.load_default()


_BG_CACHE = {}


def fetch_editorial_bg_image(category: str, slug: str, w: int, h: int):
    """Load custom editorial background from Supabase popup-images/bg/<category>.(png|jpg) (cached per run)."""
    cat = category if category in {"k_beauty", "k_pop", "fashion", "food", "lifestyle"} else "lifestyle"
    if cat in _BG_CACHE:
        return _BG_CACHE[cat].copy() if _BG_CACHE[cat] is not None else None

    urls = []
    if SUPABASE_URL:
        urls.append(f"{SUPABASE_URL}/storage/v1/object/public/popup-images/bg/{cat}.png")
        urls.append(f"{SUPABASE_URL}/storage/v1/object/public/popup-images/bg/{cat}.jpg")
        urls.append(f"{SUPABASE_URL}/storage/v1/object/public/popup-images/bg/{cat}.jpeg")

    for url in urls:
        try:
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "SeoulPopPassBot/2.4"},
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                raw = resp.read(8_000_000)
            im = Image.open(io.BytesIO(raw)).convert("RGB")
            fitted = ImageOps.fit(im, (w, h), method=Image.Resampling.LANCZOS)
            _BG_CACHE[cat] = fitted
            print(f"[BG] Loaded editorial photo for {cat}: {url.split('/')[-1]}")
            return fitted.copy()
        except Exception:
            continue

    print(f"[WARN] No bg photo in popup-images/bg/{cat}.png (or .jpg) -> using gradient fallback.")
    _BG_CACHE[cat] = None
    return None


def generate_editorial_card_bytes(row: dict) -> bytes:
    """Create a clean 960x720 (4:3) editorial card JPEG with zero copyright risk."""
    w, h = 960, 720
    bg_photo = fetch_editorial_bg_image(
        str(row.get("category") or "lifestyle"),
        str(row.get("slug") or row.get("brand_name") or "spp"),
        w,
        h,
    )
    if bg_photo is not None:
        img = bg_photo.convert("RGBA")
        scrim = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        sdraw = ImageDraw.Draw(scrim)
        for y in range(h):
            t = y / float(h)
            alpha = int(45 + 150 * (t ** 1.4))
            sdraw.line([(0, y), (w, y)], fill=(12, 12, 16, min(200, alpha)))
        img = Image.alpha_composite(img, scrim).convert("RGB")
        draw = ImageDraw.Draw(img)
    else:
        c1, c2 = AREA_PALETTES.get(row.get("area"), AREA_PALETTES["other"])
        img = Image.new("RGB", (w, h), c1)
        draw = ImageDraw.Draw(img)
        for y in range(h):
            t = y / float(h)
            r = int(c1[0] + (c2[0] - c1[0]) * t)
            g = int(c1[1] + (c2[1] - c1[1]) * t)
            b = int(c1[2] + (c2[2] - c1[2]) * t)
            draw.line([(0, y), (w, y)], fill=(r, g, b))

    draw.rounded_rectangle([40, 40, w - 40, h - 40], radius=28, outline=(255, 255, 255), width=2)

    f_badge = load_font(22, bold=True)
    f_sub = load_font(24, bold=True)
    f_brand = load_font(64, bold=True)
    f_meta = load_font(26, bold=False)
    f_pill = load_font(21, bold=True)

    draw.rounded_rectangle([72, 72, 168, 120], radius=12, fill=(232, 74, 39))
    draw.text((95, 84), "SPP", font=f_badge, fill=(255, 255, 255))

    area_txt = AREA_LABELS.get(row.get("area"), "SEOUL")
    aw = draw.textlength(area_txt, font=f_sub)
    draw.text((w - 72 - aw, 83), area_txt, font=f_sub, fill=(245, 245, 244))

    cat_txt = CAT_LABELS.get(row.get("category"), "POP-UP")
    draw.text((76, 255), f"SEOUL POP-UP  ·  {cat_txt}", font=f_sub, fill=(253, 186, 116))

    brand = str(row.get("brand_name") or "Seoul Pop-Up").strip()
    words = brand.split()
    lines, cur = [], ""
    for word in words:
        trial = (cur + " " + word).strip()
        if draw.textlength(trial, font=f_brand) <= (w - 150):
            cur = trial
        else:
            if cur:
                lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    y_text = 305
    for ln in lines[:2]:
        draw.text((72, y_text), ln, font=f_brand, fill=(255, 255, 255))
        y_text += 78

    dates = f"{row.get('start_date', '')}  —  {row.get('end_date', '')}"
    draw.text((76, h - 185), dates, font=f_meta, fill=(231, 229, 228))

    px = 72
    if row.get("walk_in_ok"):
        label = "WALK-IN OK"
        pw = int(draw.textlength(label, font=f_pill)) + 36
        draw.rounded_rectangle([px, h - 130, px + pw, h - 82], radius=24, fill=(16, 185, 129))
        draw.text((px + 18, h - 118), label, font=f_pill, fill=(255, 255, 255))
        px += pw + 14
    if row.get("free_gift"):
        label = "FREE GIFT"
        pw = int(draw.textlength(label, font=f_pill)) + 36
        draw.rounded_rectangle([px, h - 130, px + pw, h - 82], radius=24, fill=(232, 74, 39))
        draw.text((px + 18, h - 118), label, font=f_pill, fill=(255, 255, 255))

    wm = "seoulpoppass.com"
    ww = draw.textlength(wm, font=f_pill)
    draw.text((w - 72 - ww, h - 116), wm, font=f_pill, fill=(214, 211, 209))

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=86, optimize=True)
    return buf.getvalue()


def upload_card_to_supabase(slug: str, image_bytes: bytes):
    obj_path = f"{slug}.jpg"
    upload_url = f"{SUPABASE_URL}/storage/v1/object/popup-images/{obj_path}"
    headers = supabase_headers(content_type="image/jpeg")
    headers["x-upsert"] = "true"
    req = urllib.request.Request(
        upload_url,
        data=image_bytes,
        method="POST",
        headers=headers,
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            resp.read()
    except urllib.error.HTTPError as err:
        detail = err.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"HTTP {err.code} {detail}") from err
    return f"{SUPABASE_URL}/storage/v1/object/public/popup-images/{obj_path}"


def backfill_missing_images(limit: int = 200):
    """Generate & attach editorial cards to popups missing images (or all SPP cards if REFRESH_IMAGES=true)."""
    if not HAS_PIL:
        print("[WARN] Pillow (PIL) is NOT installed. Add 'pip install --quiet pillow' to daily_collect.yml.")
        return 0
    if REFRESH_IMAGES:
        url = (
            f"{SUPABASE_URL}/rest/v1/popups"
            f"?select=id,slug,brand_name,area,category,start_date,end_date,walk_in_ok,free_gift,image_url&limit={limit}"
        )
    else:
        url = (
            f"{SUPABASE_URL}/rest/v1/popups"
            f"?image_url=is.null&select=id,slug,brand_name,area,category,start_date,end_date,walk_in_ok,free_gift,image_url&limit={limit}"
        )
    try:
        rows = http_json(url, headers=supabase_headers()) or []
    except Exception as exc:
        print(f"[WARN] Could not query popups missing images: {exc}")
        return 0

    updated = 0
    cache_bust = int(time.time())
    for row in rows:
        existing_img = str(row.get("image_url") or "")
        # Never overwrite custom brand-sponsored external images when refreshing
        if REFRESH_IMAGES and existing_img and "/popup-images/" not in existing_img:
            continue
        slug = str(row.get("slug") or f"popup-{row.get('id')}").strip()
        try:
            jpg = generate_editorial_card_bytes(row)
            img_url = f"{upload_card_to_supabase(slug, jpg)}?v={cache_bust}"
            patch_url = f"{SUPABASE_URL}/rest/v1/popups?id=eq.{row['id']}"
            http_json(
                patch_url,
                method="PATCH",
                headers=supabase_headers("return=minimal"),
                payload={"image_url": img_url},
            )
            updated += 1
            print(f"[BACKFILL IMG] Updated image_url for {slug}")
        except Exception as exc:
            print(f"[WARN] Backfill image failed for {slug}: {exc}")
    return updated


def build_default_affiliates(area: str) -> list:
    aff = []
    if AFF_LINK_ESIM:
        aff.append({"label": "Korea eSIM Data", "url": AFF_LINK_ESIM, "tag": f"esim_{area}"})
    if AFF_LINK_CREATRIP:
        aff.append({"label": "Book Nearby Beauty/Studio", "url": AFF_LINK_CREATRIP, "tag": f"creatrip_{area}"})
    if AFF_LINK_KLOOK:
        aff.append({"label": "Seoul Passes & Tours", "url": AFF_LINK_KLOOK, "tag": f"klook_{area}"})
    return aff


def normalize_date(val) -> str:
    s = str(val or "").strip()
    return s if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s) else ""


def insert_draft(parsed: dict):
    area = parsed.get("area") if parsed.get("area") in {"seongsu", "yeouido", "hongdae", "hannam", "other"} else "other"
    cat = parsed.get("category") if parsed.get("category") in {"k_beauty", "k_pop", "fashion", "food", "lifestyle"} else "lifestyle"
    flags = list(parsed.get("confidence_flags") or [])

    start_date = normalize_date(parsed.get("start_date"))
    end_date = normalize_date(parsed.get("end_date"))
    if not start_date:
        start_date = TODAY_KST
        if "dates" not in flags:
            flags.append("dates")
    if not end_date:
        end_date = DEFAULT_END_KST
        if "dates" not in flags:
            flags.append("dates")

    addr_ko = str(parsed.get("address_ko") or "").strip()
    addr_en = str(parsed.get("address_en") or "").strip()
    if not addr_ko or addr_ko.lower() in {"unknown", "not announced yet"}:
        default_ko, default_en = AREA_DEFAULT_ADDR[area]
        addr_ko = default_ko
        if not addr_en or addr_en.lower() in {"unknown", "not announced yet"}:
            addr_en = default_en
        if "address" not in flags:
            flags.append("address")

    brand_name = str(parsed.get("brand_name") or "").strip()
    raw_slug = str(parsed.get("slug") or f"{brand_name}-{start_date}").lower()
    slug = re.sub(r"[^a-z0-9-]+", "-", raw_slug).strip("-")
    if not slug:
        slug = f"popup-{start_date}-{int(time.time()) % 10000}"

    encoded = urllib.parse.quote(addr_ko)

    row = {
        "slug": slug,
        "brand_name": brand_name,
        "area": area,
        "category": cat,
        "start_date": start_date,
        "end_date": end_date,
        "opening_hours": parsed.get("opening_hours") or "Not announced yet",
        "address_ko": addr_ko,
        "address_en": addr_en or addr_ko,
        "google_map_url": f"https://www.google.com/maps/search/?api=1&query={encoded}",
        "naver_map_url": f"https://map.naver.com/p/search/{encoded}",
        "walk_in_ok": bool(parsed.get("walk_in_ok", False)),
        "reservation_required": bool(parsed.get("reservation_required", False)),
        "free_gift": bool(parsed.get("free_gift", False)),
        "reservation_url": parsed.get("reservation_url"),
        "foreigner_checks": parsed.get("foreigner_checks") or {},
        "content_en": parsed.get("content_en") or {},
        "content_jp": parsed.get("content_jp") or {},
        "content_kr": parsed.get("content_kr") or {},
        "affiliates": build_default_affiliates(area),
        "confidence_flags": flags,
        "status": "draft",
    }

    if HAS_PIL and row["slug"]:
        try:
            jpg = generate_editorial_card_bytes(row)
            row["image_url"] = upload_card_to_supabase(row["slug"], jpg)
            print(f"[IMG] Uploaded editorial card: {row['slug']}.jpg")
        except Exception as exc:
            print(f"[WARN] Editorial image upload failed for {row['slug']}: {exc}")

    url = f"{SUPABASE_URL}/rest/v1/popups"
    http_json(
        url,
        method="POST",
        headers=supabase_headers("return=minimal"),
        payload=row,
    )
    return row


def send_telegram_summary(saved_rows, total_candidates):
    if not (TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID):
        return
    kpop_count = sum(1 for r in saved_rows if r.get("category") == "k_pop")
    lines = [
        f"SPP Daily Auto-Collector v2.4 ({TODAY_KST})",
        f"Scanned: {total_candidates} candidates | New drafts saved: {len(saved_rows)} (K-Pop & IP: {kpop_count})",
        "",
    ]
    for r in saved_rows:
        flags = ", ".join(r.get("confidence_flags") or []) or "none"
        lines.append(f"- [{r['category']}] {r['brand_name']} ({r['area']}, {r['start_date']}~{r['end_date']}) | check: {flags}")
    if saved_rows:
        lines.append("\nReview in Supabase Table Editor -> popups (status=draft)")
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    try:
        http_json(url, method="POST", payload={"chat_id": TELEGRAM_CHAT_ID, "text": "\n".join(lines)})
    except Exception as exc:
        print(f"[WARN] Telegram notify failed: {exc}")


def build_balanced_candidates(kpop_items: list, general_items: list, cap: int) -> list:
    """Deduplicate by title and interleave 1 K-Pop/IP : 1 General so K-Pop & IP is never starved."""
    seen_titles = set()
    kpop_unique = []
    general_unique = []

    for item in kpop_items + general_items:
        if not is_promising_candidate(item):
            continue
        key = re.sub(r"\W+", "", item["title"].lower())[:35]
        if not key or key in seen_titles:
            continue
        seen_titles.add(key)
        if looks_like_kpop_ip(item):
            kpop_unique.append(item)
        else:
            general_unique.append(item)

    balanced = []
    ki = gi = 0
    while len(balanced) < cap and (ki < len(kpop_unique) or gi < len(general_unique)):
        # Guarantee strong K-Pop & IP share (1 K-Pop/IP followed by 2 General)
        if ki < len(kpop_unique):
            balanced.append(kpop_unique[ki])
            ki += 1
        for _ in range(2):
            if len(balanced) < cap and gi < len(general_unique):
                balanced.append(general_unique[gi])
                gi += 1
    return balanced, len(kpop_unique), len(general_unique)


def main():
    missing = [k for k in ("SUPABASE_URL", "SUPABASE_SECRET_KEY", "GEMINI_API_KEY") if not os.environ.get(k)]
    if missing:
        print(f"[ERROR] Missing required secrets: {', '.join(missing)}")
        sys.exit(1)

    # Fetch general pop-ups
    gen_news = fetch_naver_search("news", SEARCH_QUERIES, display=12, is_kpop_ip=False)
    gen_blog = fetch_naver_search("blog", SEARCH_QUERIES, display=12, is_kpop_ip=False)
    gen_rss = fetch_google_news_and_alerts(GOOGLE_NEWS_QUERIES, is_kpop_ip=False, include_alerts=True)

    # Fetch dedicated K-Pop & Character/Entertainment IP pop-ups
    kpop_news = fetch_naver_search("news", KPOP_IP_QUERIES, display=12, is_kpop_ip=True)
    kpop_blog = fetch_naver_search("blog", KPOP_IP_QUERIES, display=12, is_kpop_ip=True)
    kpop_rss = fetch_google_news_and_alerts(GOOGLE_NEWS_KPOP_QUERIES, is_kpop_ip=True, include_alerts=False)

    print(
        f"[INFO] Raw fetched -> General (News:{len(gen_news)}, Blog:{len(gen_blog)}, RSS:{len(gen_rss)}) | "
        f"K-Pop & IP (News:{len(kpop_news)}, Blog:{len(kpop_blog)}, RSS:{len(kpop_rss)})"
    )

    kpop_combined = interleave_lists([kpop_blog, kpop_news, kpop_rss])
    general_combined = interleave_lists([gen_blog, gen_news, gen_rss])

    candidates, kpop_u, gen_u = build_balanced_candidates(
        kpop_combined, general_combined, cap=MAX_CANDIDATES_TO_PARSE
    )
    print(
        f"[INFO] Unique candidates -> K-Pop & IP: {kpop_u}, General: {gen_u} | "
        f"Selected balanced batch: {len(candidates)} (cap={MAX_CANDIDATES_TO_PARSE})"
    )
    existing_records = load_existing_records()

    saved = []
    parsed_count = 0
    for item in candidates:
        if len(saved) >= MAX_NEW_PER_RUN:
            break
        parsed_count += 1

        body_excerpt = fetch_article_body(item.get("link", ""))
        article_payload = f"Title: {item['title']}\nSummary: {item['desc']}"
        if body_excerpt:
            article_payload += f"\n\nFull Excerpt:\n{body_excerpt}"

        existing_brand_names = [r["brand_name"] for r in existing_records if r["brand_name"]]
        try:
            parsed = call_gemini(article_payload, existing_brands=existing_brand_names)
        except Exception as exc:
            print(f"[WARN] Gemini parse failed for '{item['title'][:40]}': {exc}")
            continue

        if not parsed.get("is_valid_popup"):
            continue

        brand = str(parsed.get("brand_name", "")).strip()
        if not brand:
            continue
        end_date = normalize_date(parsed.get("end_date"))
        if end_date and end_date < TODAY_KST:
            continue

        slug = re.sub(r"[^a-z0-9-]+", "-", str(parsed.get("slug", "")).lower()).strip("-")
        area = str(parsed.get("area") or "").lower().strip()
        dup_match = is_duplicate_popup(slug, brand, area, existing_records)
        if dup_match:
            print(f"[SKIP] Duplicate ({brand} ~= {dup_match})")
            continue

        try:
            row = insert_draft(parsed)
            existing_records.insert(0, {
                "slug": row["slug"],
                "brand_name": row["brand_name"],
                "area": row["area"],
                "norm": norm_alnum(row["brand_name"]),
                "tokens": brand_tokens(row["brand_name"]) | brand_tokens(row["slug"].replace("-", " ")),
            })
            saved.append(row)
            print(f"[SAVED] [{row['category']}] {row['slug']} ({row['brand_name']}) via {item['source']}")
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="ignore")
            print(f"[WARN] Supabase insert failed for {brand}: {exc.code} {body}")
        except Exception as exc:
            print(f"[WARN] Supabase insert failed for {brand}: {exc}")

    backfilled = backfill_missing_images(limit=200)
    print(f"[DONE] Parsed {parsed_count} candidates, saved {len(saved)} new drafts, backfilled {backfilled} missing images.")
    send_telegram_summary(saved, parsed_count)


if __name__ == "__main__":
    main()
