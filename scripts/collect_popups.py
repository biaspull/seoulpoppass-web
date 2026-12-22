import datetime
import html
import io
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

try:
    from PIL import Image, ImageDraw, ImageFont
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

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

SEARCH_QUERIES = [
    "성수 팝업스토어",
    "더현대 서울 팝업",
    "한남 팝업스토어",
    "홍대 팝업스토어",
]
MAX_NEW_PER_RUN = int(os.environ.get("MAX_NEW_PER_RUN", "8"))
TODAY_KST = (
    datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=9)
).strftime("%Y-%m-%d")

SYSTEM_PROMPT = (
    "You are a Seoul pop-up store editor for foreign tourists. "
    "Analyze the given Korean news headline and summary. "
    "If it is NOT about a specific upcoming or ongoing pop-up store in Seoul "
    "(e.g., general trend article, past recap, earnings report, non-Seoul event, or missing dates), "
    'return ONLY {"is_valid_popup": false}. '
    "Otherwise, return ONLY valid JSON with is_valid_popup=true and EVERY field below populated "
    "(do not return empty objects for foreigner_checks, content_en, content_jp, or content_kr). "
    "Never guess unstated facts; use 'unknown' and 'Not announced yet' instead.\n\n"
    'Required format: {"is_valid_popup":true,"slug":"brand-2026-12-22","brand_name":"Brand",'
    '"area":"seongsu","category":"k_beauty","start_date":"2026-12-22","end_date":"2027-01-08",'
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
    req_headers = dict(headers or {})
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw else None


def fetch_naver_news():
    if not (NAVER_CLIENT_ID and NAVER_CLIENT_SECRET):
        print("[INFO] Naver API keys not set; skipping Naver News.")
        return []
    items = []
    headers = {
        "X-NCP-APIGW-API-KEY-ID": NAVER_CLIENT_ID,
        "X-NCP-APIGW-API-KEY": NAVER_CLIENT_SECRET,
    }
    for q in SEARCH_QUERIES:
        url = (
            "https://naverapihub.apigw.ntruss.com/search/v1/news?display=10&sort=date&format=json&query="
            + urllib.parse.quote(q)
        )
        try:
            res = http_json(url, headers=headers)
            for entry in res.get("items", []):
                title = strip_html(entry.get("title", ""))
                desc = strip_html(entry.get("description", ""))
                link = entry.get("originallink") or entry.get("link") or ""
                if title and desc:
                    items.append({"source": f"naver:{q}", "title": title, "text": f"{title}\n{desc}", "link": link})
        except Exception as exc:
            print(f"[WARN] Naver query '{q}' failed: {exc}")
    return items


def fetch_google_alerts():
    if not GOOGLE_ALERT_RSS_URLS:
        print("[INFO] No GOOGLE_ALERT_RSS_URLS set; skipping RSS.")
        return []
    items = []
    for rss_url in GOOGLE_ALERT_RSS_URLS:
        try:
            req = urllib.request.Request(rss_url, headers={"User-Agent": "SeoulPopPassBot/1.0"})
            with urllib.request.urlopen(req, timeout=20) as resp:
                xml_bytes = resp.read()
            root = ET.fromstring(xml_bytes)
            # Support both Atom (Google Alerts default) and RSS 2.0
            ns = {"atom": "http://www.w3.org/2005/Atom"}
            entries = root.findall(".//atom:entry", ns)
            if entries:
                for e in entries:
                    title = strip_html(e.findtext("atom:title", default="", namespaces=ns))
                    summary = strip_html(e.findtext("atom:content", default="", namespaces=ns))
                    link_el = e.find("atom:link", ns)
                    link = link_el.attrib.get("href", "") if link_el is not None else ""
                    if title:
                        items.append({"source": "google_alert", "title": title, "text": f"{title}\n{summary}", "link": link})
            else:
                for e in root.findall(".//item"):
                    title = strip_html(e.findtext("title", default=""))
                    summary = strip_html(e.findtext("description", default=""))
                    link = e.findtext("link", default="")
                    if title:
                        items.append({"source": "rss", "title": title, "text": f"{title}\n{summary}", "link": link})
        except Exception as exc:
            print(f"[WARN] RSS fetch failed ({rss_url[:60]}...): {exc}")
    return items


def supabase_headers(prefer: str = ""):
    h = {
        "apikey": SUPABASE_SECRET_KEY,
        "Authorization": f"Bearer {SUPABASE_SECRET_KEY}",
        "Content-Type": "application/json",
    }
    if prefer:
        h["Prefer"] = prefer
    return h


def load_existing_keys():
    url = f"{SUPABASE_URL}/rest/v1/popups?select=slug,brand_name&limit=1000"
    try:
        rows = http_json(url, headers=supabase_headers()) or []
        slugs = {str(r.get("slug", "")).lower() for r in rows if r.get("slug")}
        brands = {str(r.get("brand_name", "")).lower().strip() for r in rows if r.get("brand_name")}
        return slugs, brands
    except Exception as exc:
        print(f"[WARN] Could not load existing popups: {exc}")
        return set(), set()


def call_gemini(article_text: str):
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent?key={urllib.parse.quote(GEMINI_API_KEY)}"
    payload = {
        "system_instruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "contents": [
            {"parts": [{"text": f"Today is {TODAY_KST}.\n\nArticle:\n{article_text[:2500]}"}]}
        ],
        "generationConfig": {
            "responseMimeType": "application/json",
            "temperature": 0.1,
        },
    }
    res = http_json(url, method="POST", payload=payload, timeout=45)
    text = (
        res.get("candidates", [{}])[0]
        .get("content", {})
        .get("parts", [{}])[0]
        .get("text", "")
    )
    return json.loads(text)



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
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        ]
        if bold
        else [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        ]
    )
    for fp in candidates:
        if os.path.exists(fp):
            return ImageFont.truetype(fp, size)
    return ImageFont.load_default()


def generate_editorial_card_bytes(row: dict) -> bytes:
    """Create a clean 960x720 (4:3) editorial card JPEG with zero copyright risk."""
    w, h = 960, 720
    c1, c2 = AREA_PALETTES.get(row.get("area"), AREA_PALETTES["other"])
    img = Image.new("RGB", (w, h), c1)
    draw = ImageDraw.Draw(img)

    # Diagonal-style vertical gradient
    for y in range(h):
        t = y / float(h)
        r = int(c1[0] + (c2[0] - c1[0]) * t)
        g = int(c1[1] + (c2[1] - c1[1]) * t)
        b = int(c1[2] + (c2[2] - c1[2]) * t)
        draw.line([(0, y), (w, y)], fill=(r, g, b))

    # Subtle decorative geometric frame
    draw.rounded_rectangle([40, 40, w - 40, h - 40], radius=28, outline=(255, 255, 255), width=2)

    f_badge = load_font(22, bold=True)
    f_sub = load_font(24, bold=True)
    f_brand = load_font(64, bold=True)
    f_meta = load_font(26, bold=False)
    f_pill = load_font(21, bold=True)

    # Top-left SPP badge
    draw.rounded_rectangle([72, 72, 168, 120], radius=12, fill=(232, 74, 39))
    draw.text((95, 84), "SPP", font=f_badge, fill=(255, 255, 255))

    # Top-right area label
    area_txt = AREA_LABELS.get(row.get("area"), "SEOUL")
    aw = draw.textlength(area_txt, font=f_sub)
    draw.text((w - 72 - aw, 83), area_txt, font=f_sub, fill=(245, 245, 244))

    # Category pill
    cat_txt = CAT_LABELS.get(row.get("category"), "POP-UP")
    draw.text((76, 255), f"SEOUL POP-UP  ·  {cat_txt}", font=f_sub, fill=(253, 186, 116))

    # Brand name (wrap cleanly if long)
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

    # Dates
    dates = f"{row.get('start_date', '')}  —  {row.get('end_date', '')}"
    draw.text((76, h - 185), dates, font=f_meta, fill=(231, 229, 228))

    # Bottom feature pills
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

    # Bottom-right watermark
    wm = "seoulpoppass.com"
    ww = draw.textlength(wm, font=f_pill)
    draw.text((w - 72 - ww, h - 116), wm, font=f_pill, fill=(214, 211, 209))

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=86, optimize=True)
    return buf.getvalue()


def upload_card_to_supabase(slug: str, image_bytes: bytes):
    obj_path = f"{slug}.jpg"
    upload_url = f"{SUPABASE_URL}/storage/v1/object/popup-images/{obj_path}"
    req = urllib.request.Request(
        upload_url,
        data=image_bytes,
        method="POST",
        headers={
            "apikey": SUPABASE_SECRET_KEY,
            "Authorization": f"Bearer {SUPABASE_SECRET_KEY}",
            "Content-Type": "image/jpeg",
            "x-upsert": "true",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        resp.read()
    return f"{SUPABASE_URL}/storage/v1/object/public/popup-images/{obj_path}"


def build_default_affiliates(area: str) -> list:
    aff = []
    if AFF_LINK_ESIM:
        aff.append({"label": "Korea eSIM Data", "url": AFF_LINK_ESIM, "tag": f"esim_{area}"})
    if AFF_LINK_CREATRIP:
        aff.append({"label": "Book Nearby Beauty/Studio", "url": AFF_LINK_CREATRIP, "tag": f"creatrip_{area}"})
    if AFF_LINK_KLOOK:
        aff.append({"label": "Seoul Passes & Tours", "url": AFF_LINK_KLOOK, "tag": f"klook_{area}"})
    return aff


def insert_draft(parsed: dict):
    addr_ko = str(parsed.get("address_ko") or "").strip()
    encoded = urllib.parse.quote(addr_ko)
    area = parsed.get("area") if parsed.get("area") in {"seongsu", "yeouido", "hongdae", "hannam", "other"} else "other"
    cat = parsed.get("category") if parsed.get("category") in {"k_beauty", "k_pop", "fashion", "food", "lifestyle"} else "lifestyle"

    row = {
        "slug": re.sub(r"[^a-z0-9-]+", "-", str(parsed.get("slug", "")).lower()).strip("-"),
        "brand_name": str(parsed.get("brand_name", "")).strip(),
        "area": area,
        "category": cat,
        "start_date": parsed.get("start_date"),
        "end_date": parsed.get("end_date"),
        "opening_hours": parsed.get("opening_hours") or "Not announced yet",
        "address_ko": addr_ko,
        "address_en": parsed.get("address_en") or addr_ko,
        "google_map_url": f"https://www.google.com/maps/search/?api=1&query={encoded}" if addr_ko else None,
        "naver_map_url": f"https://map.naver.com/p/search/{encoded}" if addr_ko else None,
        "walk_in_ok": bool(parsed.get("walk_in_ok", False)),
        "reservation_required": bool(parsed.get("reservation_required", False)),
        "free_gift": bool(parsed.get("free_gift", False)),
        "reservation_url": parsed.get("reservation_url"),
        "foreigner_checks": parsed.get("foreigner_checks") or {},
        "content_en": parsed.get("content_en") or {},
        "content_jp": parsed.get("content_jp") or {},
        "content_kr": parsed.get("content_kr") or {},
        "affiliates": build_default_affiliates(area),
        "confidence_flags": parsed.get("confidence_flags") or [],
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


def send_telegram_summary(saved_rows):
    if not (TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID):
        return
    if not saved_rows:
        return
    lines = [f"SPP Daily Auto-Collector ({TODAY_KST})", f"New drafts saved: {len(saved_rows)}", ""]
    for r in saved_rows:
        flags = ", ".join(r.get("confidence_flags") or []) or "none"
        lines.append(f"- {r['brand_name']} ({r['area']}, {r['start_date']}~{r['end_date']}) | check: {flags}")
    lines.append("\nReview in Supabase Table Editor -> popups (status=draft)")
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    try:
        http_json(url, method="POST", payload={"chat_id": TELEGRAM_CHAT_ID, "text": "\n".join(lines)})
    except Exception as exc:
        print(f"[WARN] Telegram notify failed: {exc}")


def main():
    missing = [k for k in ("SUPABASE_URL", "SUPABASE_SECRET_KEY", "GEMINI_API_KEY") if not os.environ.get(k)]
    if missing:
        print(f"[ERROR] Missing required secrets: {', '.join(missing)}")
        sys.exit(1)

    candidates = fetch_naver_news() + fetch_google_alerts()
    # Deduplicate fetched articles by normalized title
    seen_titles = set()
    unique_candidates = []
    for item in candidates:
        key = re.sub(r"\W+", "", item["title"].lower())
        if key and key not in seen_titles:
            seen_titles.add(key)
            unique_candidates.append(item)

    print(f"[INFO] Fetched {len(unique_candidates)} unique candidate articles.")
    existing_slugs, existing_brands = load_existing_keys()

    saved = []
    for item in unique_candidates:
        if len(saved) >= MAX_NEW_PER_RUN:
            break
        try:
            parsed = call_gemini(item["text"])
        except Exception as exc:
            print(f"[WARN] Gemini parse failed for '{item['title'][:40]}': {exc}")
            continue

        if not parsed.get("is_valid_popup"):
            continue

        slug = re.sub(r"[^a-z0-9-]+", "-", str(parsed.get("slug", "")).lower()).strip("-")
        brand = str(parsed.get("brand_name", "")).lower().strip()
        start_date = str(parsed.get("start_date", ""))
        end_date = str(parsed.get("end_date", ""))
        addr_ko = str(parsed.get("address_ko", "")).strip()

        if not (slug and brand and start_date and end_date and addr_ko):
            continue
        if end_date < TODAY_KST:
            continue
        if slug in existing_slugs or brand in existing_brands:
            print(f"[SKIP] Duplicate: {slug}")
            continue

        try:
            row = insert_draft(parsed)
            existing_slugs.add(row["slug"])
            existing_brands.add(row["brand_name"].lower())
            saved.append(row)
            print(f"[SAVED] {row['slug']} ({row['brand_name']})")
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="ignore")
            print(f"[WARN] Supabase insert failed for {slug}: {exc.code} {body}")
        except Exception as exc:
            print(f"[WARN] Supabase insert failed for {slug}: {exc}")

    print(f"[DONE] Saved {len(saved)} new draft pop-ups.")
    send_telegram_summary(saved)


if __name__ == "__main__":
    main()
