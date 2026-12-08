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
        now["_ann"] = [a["id"] for a in load(os.path.join(DATA, "latest.json"), {}).get("announcements", [])]
        now["_news"] = [n["cluster"] for n in load(os.path.join(DATA, "latest.json"), {}).get("news", [])]
        json.dump(now, open(sent_path, "w"))
        print("First run: baseline saved, no alerts sent.")
        return

    lines = []
    if acfg.get("on_watchlist_signal_change", True):
        for w in cfg.get("watchlist", []):
            sym, style = w["symbol"].upper(), w.get("style", "medium")
            old, new = (sent.get(sym) or {}).get(style), (now.get(sym) or {}).get(style)
            if new and old and new != old and new in ICON and isinstance(old, str):
                st = latest.get(sym, {})
                why = "; ".join(st.get("styles", {}).get(style, {}).get("reasons", [])[:2])
                lines.append(f"{ICON[new]} {sym} ({style}-term): {old} → {new}\n   LKR {st.get('price')} · {why}")
    if acfg.get("on_new_buy_watch_sl20"):
        for sym, sig in now.items():
            st = latest.get(sym, {})
            if st.get("sl20") and not st.get("watch") and sig.get("medium") == "Buy watch" \
                    and (sent.get(sym) or {}).get("medium") != "Buy watch":
                lines.append(f"🟢 New SL20 buy watch (medium-term): {sym} · LKR {st.get('price')}")

    # Unusual trading and new announcements for watchlist stocks (each reported once).
    watch = {w["symbol"].upper() for w in cfg.get("watchlist", [])}
    seen_act = set(sent.get("_act", []))
    anns = load(os.path.join(DATA, "latest.json"), {}).get("announcements", [])
    if "_ann" not in sent:   # first run with announcement alerts: don't send the backlog
        sent["_ann"] = [a["id"] for a in anns]
    seen_ann = set(sent.get("_ann", []))
    today = (load(os.path.join(DATA, "signals.json"), {}).get("asOf") or "")[:10]
    if acfg.get("on_watchlist_unusual_activity", True):
        for sym in sorted(watch):
            st = latest.get(sym) or {}
            act = st.get("activity") or {}
            if (act.get("spike") or act.get("crossingQty") or act.get("blocks")) and f"{today}:{sym}" not in seen_act:
                acts = [f for f in st.get("flags", []) if f.startswith(("Unusual volume", "Block trade", "Crossing"))]
                if acts:
                    lines.append(f"📊 {sym} unusual trading (LKR {st.get('price')}):\n   " + "\n   ".join(acts))
                    seen_act.add(f"{today}:{sym}")
    if acfg.get("on_watchlist_announcement", True):
        for a in anns:
            if a["id"] in seen_ann or not (set(a.get("symbols") or []) & watch):
                continue
            pdf = (a.get("docs") or [{}])[0].get("url", "")
            lines.append(f"📢 {', '.join(a['symbols'])}: {a['category'].title()} ({a['date']})"
                         + (f"\n   {a['remarks']}" if a.get("remarks") else "") + (f"\n   {pdf}" if pdf else ""))
    # Material or directional news about watchlist companies (each story once)
    news = load(os.path.join(DATA, "latest.json"), {}).get("news", [])
    if "_news" not in sent:
        sent["_news"] = [n["cluster"] for n in news]
    seen_news = set(sent.get("_news", []))
    watch_codes = {w.split(".")[0] for w in watch}
    if acfg.get("on_watchlist_news", True):
        for n in news:
            codes = {s["code"] for s in n.get("stocks", [])} & watch_codes
            if not codes or n["cluster"] in seen_news or (n["dir"] == 0 and n["mat"] < 2):
                continue
            icon = "🟢" if n["dir"] > 0 else "🔴" if n["dir"] < 0 else "📰"
            lines.append(f"{icon} {', '.join(sorted(codes))} in the news ({n['outlet']}): {n['event']}\n   {n['title']}\n   {n['link']}")
            seen_news.add(n["cluster"])
    now["_news"] = sorted(seen_news | {n["cluster"] for n in news})[-1500:]
    now["_act"] = sorted(seen_act)[-200:]
    now["_ann"] = sorted(seen_ann | {a["id"] for a in anns})[-1000:]

    if lines:
        text = "CSE dashboard update\n\n" + "\n\n".join(lines) + \
               "\n\nScreening signals only, not financial advice."
        print(text)
        ok_t = ok_e = False
        try:
            ok_t = send_telegram(text)
        except Exception as e:
            print("Telegram failed:", e)
        try:
            ok_e = send_email("CSE dashboard update", text)
        except Exception as e:
            print("Email failed:", e)
        print(f"telegram={ok_t} email={ok_e}")
    else:
        print("No signal changes.")
    json.dump(now, open(sent_path, "w"))


if __name__ == "__main__":
    main()
