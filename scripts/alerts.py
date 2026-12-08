"""Step 3: send an alert when a watchlist stock's signal changes.

Compares data/signals.json (just computed) with data/signals_sent.json (what you were last told).
Channels are switched on by adding GitHub repository secrets:
  Telegram : TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID
  Email    : SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD, ALERT_EMAIL_TO
If neither is set, changes are only printed to the workflow log.
"""
import json
import os
import smtplib
import ssl
import urllib.parse
import urllib.request
from email.message import EmailMessage

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
ICON = {"Buy watch": "🟢", "Hold": "🟡", "Sell watch": "🔴"}


def load(p, d):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return d


def send_telegram(text):
    tok, chat = os.getenv("TELEGRAM_BOT_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    if not (tok and chat):
        return False
    body = urllib.parse.urlencode({"chat_id": chat, "text": text, "disable_web_page_preview": "true"}).encode()
    urllib.request.urlopen(f"https://api.telegram.org/bot{tok}/sendMessage", data=body, timeout=20).read()
    return True


def send_email(subject, text):
    host, to = os.getenv("SMTP_HOST"), os.getenv("ALERT_EMAIL_TO")
    if not (host and to):
        return False
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, os.getenv("SMTP_USER"), to
    msg.set_content(text)
    with smtplib.SMTP(host, int(os.getenv("SMTP_PORT", "587")), timeout=30) as s:
        s.starttls(context=ssl.create_default_context())
        s.login(os.getenv("SMTP_USER"), os.getenv("SMTP_PASSWORD"))
        s.send_message(msg)
    return True


def main():
    cfg = load(os.path.join(ROOT, "config.json"), {})
    acfg = cfg.get("alerts", {})
    if not acfg.get("enabled", True):
        return
    now = load(os.path.join(DATA, "signals.json"), {}).get("signals", {})
    sent_path = os.path.join(DATA, "signals_sent.json")
    sent = load(sent_path, None)
    latest = {s["symbol"]: s for s in load(os.path.join(DATA, "latest.json"), {}).get("stocks", [])}

    if sent is None:  # first run: remember the state, don't flood you with alerts
        json.dump(now, open(sent_path, "w"))
        print("First run: baseline saved, no alerts sent.")
        return

    lines = []
    if acfg.get("on_watchlist_signal_change", True):
        for w in cfg.get("watchlist", []):
            sym, style = w["symbol"].upper(), w.get("style", "medium")
            old, new = (sent.get(sym) or {}).get(style), (now.get(sym) or {}).get(style)
            if new and old and new != old and new in ICON:
                st = latest.get(sym, {})
                why = "; ".join(st.get("styles", {}).get(style, {}).get("reasons", [])[:2])
                lines.append(f"{ICON[new]} {sym} ({style}-term): {old} → {new}\n   LKR {st.get('price')} · {why}")
    if acfg.get("on_new_buy_watch_sl20"):
        for sym, sig in now.items():
            st = latest.get(sym, {})
            if st.get("sl20") and not st.get("watch") and sig.get("medium") == "Buy watch" \
                    and (sent.get(sym) or {}).get("medium") != "Buy watch":
                lines.append(f"🟢 New SL20 buy watch (medium-term): {sym} · LKR {st.get('price')}")

    if lines:
        text = "CSE dashboard: signal changes\n\n" + "\n\n".join(lines) + \
               "\n\nScreening signals only, not financial advice."
        print(text)
        ok_t = ok_e = False
        try:
            ok_t = send_telegram(text)
        except Exception as e:
            print("Telegram failed:", e)
        try:
            ok_e = send_email("CSE dashboard: signal changes", text)
        except Exception as e:
            print("Email failed:", e)
        print(f"telegram={ok_t} email={ok_e}")
    else:
        print("No signal changes.")
    json.dump(now, open(sent_path, "w"))


if __name__ == "__main__":
    main()
