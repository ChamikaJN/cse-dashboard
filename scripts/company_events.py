"""Per-company event history from cse.lk, used to explain big price moves on the chart.

data/company_events/<CODE>.json, refreshed weekly per company (a few companies per run):
  ann     [{id, date, ts, category, remarks}]      CSE announcements, last ~400 days
  reports [{ts, title, url}]                       quarterly / annual results with release time
  divs    {announcementId: {xd, dps, remarks}}     dividend details (XD date, dividend per share)

Also performs the Google News look-ups that analyze.py queues for unexplained moves
(data/moves_pending.json -> data/move_news.json).
"""
import datetime as dt
import json
import os
import sys
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(__file__))
import cse_api as api  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIR = os.path.join(ROOT, "data", "company_events")
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
REFRESH_DAYS = 7
KEEP_DAYS = 400
CDN = "https://cdn.cse.lk/"
DIV_CATS = ("CASH DIVIDEND", "DIVIDEND ANNOUNCEMENT", "SCRIP DIVIDEND", "FINAL DIVIDEND", "INTERIM DIVIDEND")


def _load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def _save(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))


def _ann_ts(a):
    if a.get("createdDate"):
        return int(a["createdDate"])
    try:
        return int(dt.datetime.strptime(a.get("dateOfAnnouncement", ""), "%d %b %Y").replace(tzinfo=IST).timestamp() * 1000)
    except ValueError:
        return None


def fetch_company(code, symbol, old):
    cutoff = (time.time() - KEEP_DAYS * 86400) * 1000
    anns = (api.post("getAnnouncementByCompany", {"symbol": symbol}) or {}).get("reqCompanyAnnouncement", []) or []
    ann = []
    for a in anns:
        ts = _ann_ts(a)
        if not ts or ts < cutoff:
            continue
        ann.append({"id": a.get("announcementId"), "date": a.get("dateOfAnnouncement"), "ts": ts,
                    "category": (a.get("announcementCategory") or "").strip(), "remarks": (a.get("remarks") or "").strip()[:160]})
    fin = api.post("financials", {"symbol": symbol}) or {}
    reports = []
    for key, kind in (("infoQuarterlyData", "Quarterly results"), ("infoAnnualData", "Annual report")):
        for r in fin.get(key) or []:
            ts = r.get("uploadedDate") or r.get("authorizedDate")
            if isinstance(ts, (int, float)) and ts >= cutoff and r.get("path"):
                reports.append({"ts": int(ts), "title": r.get("fileText") or kind, "kind": kind,
                                "url": CDN + urllib.parse.quote(r["path"], safe="/")})
    divs = dict(old.get("divs", {}))
    for a in ann:
        if any(c in a["category"].upper() for c in DIV_CATS) and str(a["id"]) not in divs:
            try:
                base = (api.post("getAnnouncementById", {"announcementId": a["id"]}) or {}).get("reqBaseAnnouncement") or {}
            except api.CSEError:
                continue
            dps = base.get("votingDivPerShare") if symbol.endswith("N0000") else base.get("nonVotingDivPerShare")
            divs[str(a["id"])] = {"xd": base.get("xd"), "dps": dps if dps else base.get("divPerShare"),
                                  "remarks": (base.get("remarks") or "")[:160]}
    return {"code": code, "updated": dt.date.today().isoformat(), "ann": ann, "reports": reports, "divs": divs}


def update(stocks, max_per_run=40):
    """Refresh the companies whose cache is missing or oldest, liquid / watchlist / SL20 first."""
    by_code = {}
    for s in stocks:
        code = s["symbol"].split(".")[0]
        if code not in by_code or s["symbol"].endswith("N0000"):
            by_code[code] = s
    today = dt.date.today()
    todo = []
    for code, s in by_code.items():
        old = _load(os.path.join(DIR, f"{code}.json"), {})
        age = (today - dt.date.fromisoformat(old["updated"])).days if old.get("updated") else 999
        if age >= REFRESH_DAYS:
            prio = (0 if (s.get("sl20") or s.get("watch")) else 1, -(s.get("turnover") or 0), -age)
            todo.append((prio, code, s["symbol"], old))
    todo.sort()
    done = 0
    for _, code, symbol, old in todo[:max_per_run]:
        try:
            _save(os.path.join(DIR, f"{code}.json"), fetch_company(code, symbol, old))
            done += 1
        except Exception as e:
            print("company events failed", code, e)
    print(f"Company events: {done} refreshed, {max(0, len(todo) - done)} still due")


def lookup_pending_news(max_queries=25):
    """Google News search around the date of each unexplained big move (queued by analyze.py)."""
    import news as news_mod
    pending = _load(os.path.join(ROOT, "data", "moves_pending.json"), [])
    store = _load(os.path.join(ROOT, "data", "move_news.json"), {})
    n = 0
    for p in pending:
        key = f"{p['code']}|{p['date']}"
        if key in store or n >= max_queries:
            continue
        d = dt.date.fromisoformat(p["date"])
        q = f'"{p["name"]}" after:{(d - dt.timedelta(days=4)).isoformat()} before:{(d + dt.timedelta(days=1)).isoformat()}'
        try:
            items = news_mod.parse_feed(news_mod.fetch(news_mod.gnews(q, "en")), "g_move", None, "en", 1.0)
            store[key] = [{"title": i["title"], "link": i["link"], "outlet": i["outlet"], "ts": i["ts"]} for i in items[:8]]
        except Exception as e:
            store[key] = []
            print("move news failed", key, str(e)[:80])
        n += 1
        time.sleep(1.0)
    _save(os.path.join(ROOT, "data", "move_news.json"), store)
    print(f"Move news look-ups: {n} done, {len(store)} cached")


def load_company(code):
    return _load(os.path.join(DIR, f"{code}.json"), {})
