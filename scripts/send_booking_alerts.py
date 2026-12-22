#!/usr/bin/env python3
"""
SeoulPopPass (SPP) - 30-Min Pre-Booking Open Alert Sender
Reads `active` rows from Supabase `public.booking_alerts` for a specific pop-up,
sends localized (EN/JP/KR) HTML alert emails via Resend, marks sent rows as `sent`,
and optionally posts a completion summary to Telegram.

Zero external dependencies (Python 3 standard library only).
"""

import argparse
import html
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request


SUPABASE_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SUPABASE_SECRET_KEY = os.environ.get("SUPABASE_SECRET_KEY", "")
RESEND_API_KEY = os.environ.get("RESEND_API_KEY", "")
RESEND_FROM = os.environ.get("RESEND_FROM", "SeoulPopPass <digest@seoulpoppass.com>")
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")


def http_json(url, method="GET", headers=None, payload=None, timeout=20):
    data = None
    req_headers = {"User-Agent": "SeoulPopPass-AlertBot/1.0"}
    if headers:
        req_headers.update(headers)
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw else {}


def sb_headers(extra=None):
    h = {
        "apikey": SUPABASE_SECRET_KEY,
        "Authorization": f"Bearer {SUPABASE_SECRET_KEY}",
        "Content-Type": "application/json",
    }
    if extra:
        h.update(extra)
    return h


def fetch_active_alerts(brand_name="", popup_id=""):
    params = [
        ("select", "id,popup_id,brand_name,email,lang,created_at"),
        ("status", "eq.active"),
        ("order", "created_at.asc"),
    ]
    if popup_id:
        params.append(("popup_id", f"eq.{popup_id}"))
    elif brand_name:
        params.append(("brand_name", f"ilike.*{brand_name}*"))
    else:
        raise ValueError("Provide either --brand or --popup-id.")

    query = urllib.parse.urlencode(params)
    url = f"{SUPABASE_URL}/rest/v1/booking_alerts?{query}"
    rows = http_json(url, headers=sb_headers())

    # Deduplicate by lowercase email so each traveler receives at most 1 alert
    dedup = {}
    for row in rows:
        em = (row.get("email") or "").strip().lower()
        if not em:
            continue
        if em not in dedup:
            dedup[em] = {"ids": [row["id"]], **row, "email": em}
        else:
            dedup[em]["ids"].append(row["id"])
    return list(dedup.values())


def build_email(lang, brand_name, booking_url, open_time_kst):
    lang = (lang or "en").lower()
    b = html.escape(brand_name)
    t = html.escape(open_time_kst)
    u = html.escape(booking_url, quote=True)

    if lang == "jp":
        subject = f"[30分前アラート] {brand_name} の事前予約がまもなく開始します！"
        heading = f"{b} の予約開始まであと30分"
        lead = f"<strong>{t}（韓国時間）</strong>に事前予約スロットがオープン予定です。人気ポップアップは数分で満席になるため、開始5分前までにリンクを開いて待機するのがおすすめです。"
        cta = "予約ページを開く →"
        tip = "現地で韓国番号なしのウェイティングや免税をスタッフに伝えるときは、seoulpoppass.com の「スタッフに見せる韓国語カード」をご利用ください。"
        footer = "SeoulPopPass (SPP) 30分前予約アラート"
    elif lang == "kr":
        subject = f"[30분 전 알림] {brand_name} 사전예약이 곧 오픈됩니다!"
        heading = f"{b} 사전예약 오픈 30분 전"
        lead = f"<strong>{t} (KST)</strong>에 예약 슬롯이 오픈될 예정입니다. 인기 팝업은 5분 안에 마감되니 오픈 5분 전 미리 링크를 열어 두고 대기해 주세요."
        cta = "예약 페이지 바로 열기 →"
        tip = "현장 방문 시 seoulpoppass.com의 [직원에게 보여주기] 카드와 반나절 도보 코스도 함께 활용해 보세요."
        footer = "SeoulPopPass (SPP) 사전예약 30분 전 알림"
    else:
        subject = f"[30-Min Alert] {brand_name} booking opens soon!"
        heading = f"{b} Booking Opens in 30 Minutes"
        lead = f"Reservation slots are scheduled to open at <strong>{t} (KST)</strong>. Popular Seoul pop-ups often sell out within 5 minutes, so we recommend opening the link 5 minutes early."
        cta = "Open Booking Page Now →"
        tip = "Visiting without a Korean phone number? Use the Show to Staff (Korean Card) tool on seoulpoppass.com for waitlist, tax refund, and free gift questions."
        footer = "SeoulPopPass (SPP) · 30-Min Pre-Booking Alert"

    body_html = f"""<!DOCTYPE html>
<html>
<body style="margin:0;padding:24px;background:#FAFAF8;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;color:#1C1917;">
  <div style="max-width:540px;margin:0 auto;background:#FFFFFF;border:1px solid #E7E5E4;border-radius:16px;padding:28px;">
    <div style="display:inline-block;padding:4px 10px;border-radius:999px;background:#FFF7ED;color:#E84A27;font-size:12px;font-weight:700;margin-bottom:12px;">
      SPP · 30-MIN EARLY ALERT
    </div>
    <h1 style="margin:0 0 12px;font-size:21px;line-height:1.3;color:#141414;">{heading}</h1>
    <p style="margin:0 0 20px;font-size:14px;line-height:1.6;color:#44403C;">{lead}</p>
    <a href="{u}" style="display:inline-block;padding:13px 22px;border-radius:12px;background:#E84A27;color:#FFFFFF;text-decoration:none;font-weight:700;font-size:14px;">
      {cta}
    </a>
    <div style="margin-top:22px;padding:14px;border-radius:12px;background:#F5F5F4;font-size:12px;line-height:1.6;color:#57534E;">
      {tip}
    </div>
    <p style="margin:20px 0 0;font-size:11px;color:#A8A29E;">
      {footer} · <a href="https://seoulpoppass.com" style="color:#78716C;">seoulpoppass.com</a>
    </p>
  </div>
</body>
</html>"""
    return subject, body_html


def send_resend_email(to_email, subject, html_body):
    url = "https://api.resend.com/emails"
    payload = {
        "from": RESEND_FROM,
        "to": [to_email],
        "subject": subject,
        "html": html_body,
    }
    return http_json(
        url,
        method="POST",
        headers={"Authorization": f"Bearer {RESEND_API_KEY}"},
        payload=payload,
    )


def mark_alerts_sent(alert_ids):
    if not alert_ids:
        return
    ids_csv = ",".join(str(i) for i in alert_ids)
    url = f"{SUPABASE_URL}/rest/v1/booking_alerts?id=in.({ids_csv})"
    http_json(
        url,
        method="PATCH",
        headers=sb_headers({"Prefer": "return=minimal"}),
        payload={"status": "sent"},
    )


def send_telegram_summary(text):
    if not (TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID):
        return
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    try:
        http_json(url, method="POST", payload={"chat_id": TELEGRAM_CHAT_ID, "text": text})
    except Exception as exc:
        print(f"[WARN] Telegram summary failed: {exc}", file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description="Send 30-min pre-booking open alerts via Resend.")
    parser.add_argument("--brand", default=os.environ.get("BRAND_NAME", ""), help="Pop-up brand name filter (case-insensitive substring)")
    parser.add_argument("--popup-id", default=os.environ.get("POPUP_ID", ""), help="Exact popup_id filter (optional)")
    parser.add_argument("--booking-url", default=os.environ.get("BOOKING_URL", ""), help="Direct booking link to include in email")
    parser.add_argument("--open-time", default=os.environ.get("OPEN_TIME_KST", "Today 12:00"), help="Opening time string (e.g. 'Dec 26, 12:00')")
    parser.add_argument("--dry-run", action="store_true", default=os.environ.get("DRY_RUN", "true").lower() == "true", help="Preview recipients without sending")
    args = parser.parse_args()

    if not SUPABASE_URL or not SUPABASE_SECRET_KEY:
        sys.exit("[ERROR] SUPABASE_URL and SUPABASE_SECRET_KEY are required.")
    if not args.booking_url:
        sys.exit("[ERROR] --booking-url (or BOOKING_URL env) is required.")
    if not args.dry_run and not RESEND_API_KEY:
        sys.exit("[ERROR] RESEND_API_KEY is required when DRY_RUN is false.")

    recipients = fetch_active_alerts(brand_name=args.brand, popup_id=args.popup_id)
    print(f"[INFO] Matched {len(recipients)} unique active recipient(s).")
    if not recipients:
        return

    sent_count = 0
    failed = []

    for r in recipients:
        brand = args.brand or r.get("brand_name") or "Seoul Pop-Up"
        subject, html_body = build_email(r.get("lang"), brand, args.booking_url, args.open_time)
        if args.dry_run:
            print(f"[DRY_RUN] Would email {r['email']} ({r.get('lang')}) | {subject}")
            continue

        try:
            send_resend_email(r["email"], subject, html_body)
            mark_alerts_sent(r["ids"])
            sent_count += 1
            print(f"[SENT] {r['email']} ({r.get('lang')})")
            time.sleep(0.25)  # Gentle pacing for Resend free tier
        except urllib.error.HTTPError as err:
            detail = err.read().decode("utf-8", errors="ignore")
            print(f"[FAIL] {r['email']}: HTTP {err.code} {detail}", file=sys.stderr)
            failed.append(r["email"])
        except Exception as exc:
            print(f"[FAIL] {r['email']}: {exc}", file=sys.stderr)
            failed.append(r["email"])

    if args.dry_run:
        print("[DRY_RUN] Done. Set DRY_RUN=false to send real emails.")
    else:
        summary = (
            f"[SPP 30분 전 알림 발송 완료]\n"
            f"팝업: {args.brand or args.popup_id}\n"
            f"오픈 시간: {args.open_time} (KST)\n"
            f"발송 성공: {sent_count}건 / 실패: {len(failed)}건"
        )
        print(summary)
        send_telegram_summary(summary)
        if failed:
            sys.exit(1)


if __name__ == "__main__":
    main()
