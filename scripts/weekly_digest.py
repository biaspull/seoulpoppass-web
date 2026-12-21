import datetime
import html
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

# --- Configuration from GitHub Actions Secrets ---
SUPABASE_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SUPABASE_SECRET_KEY = os.environ.get("SUPABASE_SECRET_KEY", "")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")

RESEND_API_KEY = os.environ.get("RESEND_API_KEY", "")
SENDER_EMAIL = os.environ.get("SENDER_EMAIL", "SeoulPopPass <digest@seoulpoppass.com>")
SITE_URL = os.environ.get("SITE_URL", "https://seoulpoppass.com")

TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")

DRY_RUN = os.environ.get("DRY_RUN", "false").lower() == "true"
NOW_KST = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=9)
TODAY_KST = NOW_KST.strftime("%Y-%m-%d")
WEEK_LABEL = NOW_KST.strftime("%b %d, %Y")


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


def supabase_headers():
    return {
        "apikey": SUPABASE_SECRET_KEY,
        "Authorization": f"Bearer {SUPABASE_SECRET_KEY}",
        "Content-Type": "application/json",
    }


def fetch_top5_popups():
    url = (
        f"{SUPABASE_URL}/rest/v1/popups"
        f"?status=eq.published&end_date=gte.{TODAY_KST}&select=*&limit=50"
    )
    rows = http_json(url, headers=supabase_headers()) or []
    # Prioritize walk-in friendly + free gift + soonest start_date
    rows.sort(
        key=lambda r: (
            0 if r.get("walk_in_ok") else 1,
            0 if r.get("free_gift") else 1,
            str(r.get("start_date") or "9999-99-99"),
        )
    )
    return rows[:5]


def fetch_subscribers():
    url = f"{SUPABASE_URL}/rest/v1/subscribers?select=email,lang&limit=2500"
    return http_json(url, headers=supabase_headers()) or []


def build_email_html(popups: list, lang: str = "en") -> str:
    is_jp = lang == "jp"
    heading = (
        f"今週末のソウル最新ポップアップ TOP {len(popups)}"
        if is_jp
        else f"This Weekend's Top {len(popups)} Seoul Pop-Ups"
    )
    subtitle = (
        "韓国の電話番号・本人確認なしで立ち寄れる限定スポットを厳選しました。"
        if is_jp
        else "Verified for foreign visitors — walk-in tips, foreign card access, and free gifts."
    )
    cta_text = "SeoulPopPassで地図・詳細を見る" if is_jp else "Open Full Map & QR Passes on SPP"
    footer_note = (
        "このメールはSeoulPopPass (SPP) 登録者へ毎週木曜にお届けしています。"
        if is_jp
        else "Sent every Thursday morning KST to SeoulPopPass (SPP) subscribers."
    )

    area_map_en = {
        "seongsu": "Seongsu",
        "yeouido": "Yeouido (The Hyundai)",
        "hannam": "Hannam",
        "hongdae": "Hongdae",
        "other": "Seoul",
    }
    area_map_jp = {
        "seongsu": "聖水 (ソンス)",
        "yeouido": "汝矣島 (ザ現代)",
        "hannam": "漢南 (ハンナム)",
        "hongdae": "弘大 (ホンデ)",
        "other": "ソウル",
    }

    cards_html = []
    for idx, p in enumerate(popups, 1):
        content = (p.get("content_jp") if is_jp else p.get("content_en")) or p.get("content_en") or {}
        title = html.escape(str(content.get("title") or p.get("brand_name") or "Seoul Pop-Up"))
        one_liner = html.escape(str(content.get("oneLiner") or ""))
        area = (area_map_jp if is_jp else area_map_en).get(p.get("area"), "Seoul")
        dates = f"{p.get('start_date', '')} – {p.get('end_date', '')}"
        addr = html.escape(str(p.get("address_en") or p.get("address_ko") or ""))
        map_url = html.escape(str(p.get("google_map_url") or SITE_URL))

        badges = []
        if p.get("walk_in_ok"):
            badges.append("当日入場OK" if is_jp else "Walk-in OK")
        if p.get("free_gift"):
            badges.append("無料ギフト" if is_jp else "Free Gift")
        badge_str = " · ".join(badges)

        cards_html.append(
            f"""
            <div style="background:#ffffff;border:1px solid #e7e5e4;border-radius:14px;padding:18px;margin-bottom:14px;">
              <div style="font-size:11px;font-weight:700;color:#E84A27;text-transform:uppercase;letter-spacing:0.04em;">
                #{idx} · {html.escape(area)}{(' · ' + html.escape(badge_str)) if badge_str else ''}
              </div>
              <h2 style="margin:6px 0 4px;font-size:17px;color:#141414;line-height:1.35;">{title}</h2>
              <p style="margin:0 0 8px;font-size:13px;color:#57534e;line-height:1.5;">{one_liner}</p>
              <div style="font-size:12px;color:#78716c;margin-bottom:10px;">
                📅 {html.escape(dates)}<br/>📍 {addr}
              </div>
              <a href="{map_url}" style="display:inline-block;font-size:12px;font-weight:700;color:#141414;text-decoration:underline;">
                {'Googleマップで開く →' if is_jp else 'Open in Google Maps →'}
              </a>
            </div>
            """
        )

    return f"""
    <!DOCTYPE html>
    <html>
    <body style="margin:0;padding:0;background:#FAFAF8;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,'Noto Sans KR','Hiragino Sans',sans-serif;">
      <div style="max-width:560px;margin:0 auto;padding:24px 16px;">
        <div style="margin-bottom:18px;">
          <span style="display:inline-block;background:#141414;color:#ffffff;font-weight:800;font-size:11px;padding:4px 8px;border-radius:8px;letter-spacing:0.06em;">SPP</span>
          <span style="font-weight:800;font-size:15px;color:#141414;margin-left:6px;">SeoulPopPass</span>
        </div>
        <h1 style="margin:0 0 6px;font-size:22px;color:#141414;line-height:1.3;">{html.escape(heading)}</h1>
        <p style="margin:0 0 20px;font-size:13px;color:#57534e;line-height:1.5;">{html.escape(subtitle)}</p>
        {''.join(cards_html)}
        <div style="text-align:center;margin:24px 0 18px;">
          <a href="{html.escape(SITE_URL)}" style="display:inline-block;background:#E84A27;color:#ffffff;text-decoration:none;font-weight:700;font-size:14px;padding:12px 22px;border-radius:12px;">
            {html.escape(cta_text)}
          </a>
        </div>
        <p style="font-size:11px;color:#a8a29e;text-align:center;line-height:1.5;">
          {html.escape(footer_note)}<br/>
          Reply to this email anytime · <a href="{html.escape(SITE_URL)}" style="color:#78716c;">seoulpoppass.com</a>
        </p>
      </div>
    </body>
    </html>
    """


def send_resend_email(to_email: str, subject: str, html_body: str):
    headers = {
        "Authorization": f"Bearer {RESEND_API_KEY}",
        "Content-Type": "application/json",
    }
    payload = {
        "from": SENDER_EMAIL,
        "to": [to_email],
        "subject": subject,
        "html": html_body,
    }
    return http_json("https://api.resend.com/emails", method="POST", headers=headers, payload=payload)


def generate_social_drafts(popups: list) -> str:
    if not GEMINI_API_KEY:
        return "Gemini API key not configured; skipped social drafts."
    compact = []
    for p in popups:
        en = p.get("content_en") or {}
        jp = p.get("content_jp") or {}
        compact.append({
            "brand": p.get("brand_name"),
            "area": p.get("area"),
            "dates": f"{p.get('start_date')} to {p.get('end_date')}",
            "walk_in_ok": p.get("walk_in_ok"),
            "free_gift": p.get("free_gift"),
            "title_en": en.get("title"),
            "oneLiner_en": en.get("oneLiner"),
            "title_jp": jp.get("title"),
            "oneLiner_jp": jp.get("oneLiner"),
        })

    prompt = (
        f"You are the growth editor for SeoulPopPass (SPP, {SITE_URL}).\n"
        f"Using these Top {len(compact)} Seoul pop-ups for the weekend of {WEEK_LABEL}, write THREE concise, ready-to-paste drafts:\n"
        "1) [REDDIT r/koreatravel] Helpful, non-salesy English post summarizing where foreign tourists can go this weekend without needing a Korean phone number. Mention seoulpoppass.com lightly only once at the end.\n"
        "2) [TIKTOK/REELS EN] 30-second voiceover script + caption + hashtags.\n"
        "3) [TIKTOK/REELS JP] 30-second natural Japanese voiceover script + caption + hashtags.\n\n"
        f"Pop-ups JSON:\n{json.dumps(compact, ensure_ascii=False)}"
    )
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent?key={urllib.parse.quote(GEMINI_API_KEY)}"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.6},
    }
    last_err = None
    for attempt in range(3):
        try:
            res = http_json(url, method="POST", payload=payload, timeout=45)
            return (
                res.get("candidates", [{}])[0]
                .get("content", {})
                .get("parts", [{}])[0]
                .get("text", "No draft generated.")
            )
        except urllib.error.HTTPError as exc:
            last_err = exc
            if exc.code in (429, 500, 502, 503, 504) and attempt < 2:
                wait = 3 * (attempt + 1)
                print(f"[WARN] Gemini HTTP {exc.code}; retrying in {wait}s...")
                time.sleep(wait)
                continue
            break
        except Exception as exc:
            last_err = exc
            break
    print(f"[WARN] Social draft generation skipped due to Gemini error: {last_err}")
    return f"Gemini temporarily unavailable ({last_err}). Re-run workflow later for social drafts."


def send_telegram_chunks(text: str):
    if not (TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID):
        print("[INFO] Telegram secrets missing; printing drafts to log.")
        print(text)
        return
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    max_len = 3800
    for i in range(0, len(text), max_len):
        chunk = text[i : i + max_len]
        try:
            http_json(url, method="POST", payload={"chat_id": TELEGRAM_CHAT_ID, "text": chunk})
        except Exception as exc:
            print(f"[WARN] Telegram send failed: {exc}")


def main():
    missing = [k for k in ("SUPABASE_URL", "SUPABASE_SECRET_KEY") if not os.environ.get(k)]
    if missing:
        print(f"[ERROR] Missing required secrets: {', '.join(missing)}")
        sys.exit(1)

    popups = fetch_top5_popups()
    if not popups:
        print("[INFO] No published active pop-ups found. Exiting.")
        send_telegram_chunks(f"SPP Weekly Digest ({TODAY_KST}): No published pop-ups found to send.")
        return

    subscribers = fetch_subscribers()
    print(f"[INFO] Loaded {len(popups)} top pop-ups and {len(subscribers)} subscribers.")

    html_en = build_email_html(popups, "en")
    html_jp = build_email_html(popups, "jp")
    subj_en = f"This Weekend's Top {len(popups)} Seoul Pop-Ups ({WEEK_LABEL}) · SPP"
    subj_jp = f"【今週末】ソウル最新ポップアップTOP{len(popups)}（韓国番号なしOK）· SPP"

    sent_count = 0
    if not RESEND_API_KEY:
        print("[WARN] RESEND_API_KEY not set; skipping email sending.")
    elif DRY_RUN:
        print(f"[DRY_RUN] Would send to {len(subscribers)} subscribers.")
    else:
        for sub in subscribers:
            email = (sub.get("email") or "").strip()
            if not email or "@" not in email:
                continue
            lang = "jp" if sub.get("lang") == "jp" else "en"
            try:
                send_resend_email(
                    email,
                    subj_jp if lang == "jp" else subj_en,
                    html_jp if lang == "jp" else html_en,
                )
                sent_count += 1
            except urllib.error.HTTPError as exc:
                body = exc.read().decode("utf-8", errors="ignore")
                print(f"[WARN] Resend failed for {email}: {exc.code} {body}")
            except Exception as exc:
                print(f"[WARN] Resend failed for {email}: {exc}")

    social_drafts = generate_social_drafts(popups)
    summary_header = (
        f"SPP Thursday Digest Complete ({TODAY_KST})\n"
        f"- Pop-ups featured: {len(popups)}\n"
        f"- Emails sent: {sent_count} / {len(subscribers)}"
        f"{' (DRY RUN)' if DRY_RUN else ''}\n\n"
        "--- READY-TO-POST DRAFTS ---\n\n"
    )
    send_telegram_chunks(summary_header + social_drafts)
    print(f"[DONE] Sent {sent_count} emails and delivered social drafts to Telegram.")


if __name__ == "__main__":
    main()
