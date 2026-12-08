"""Company announcements: fetch, read the full notice once, and keep a rolling 45-day cache.

data/announcements.json  {"items": {"<id>": {...}}}  (committed, so each notice is downloaded only once)

Each item:
  id, date, created (ms), category, company, short (CSE short code e.g. 'JKH'), remarks,
  facts  [[label, value], ...]          key fields from the notice (e.g. director, quantity, price, XD date)
  tables [{title, cols, rows}]          e.g. director transactions
  docs   [{name, url}]                  the official PDF(s) on cdn.cse.lk
"""
import datetime as dt
import json
import os
import re
import urllib.parse

import cse_api as api

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(ROOT, "data", "announcements.json")
KEEP_DAYS = 45
MAX_DETAIL_FETCHES = 150
CDN = "https://cdn.cse.lk/"

SKIP = {"id", "dType", "dateOfAnnouncement", "cbApproved", "cbApprovedReceived", "cbApprovedNotRequired",
        "cbApprovedPending", "remarks", "approveStatus", "cseComment", "createdDate", "updatedDate",
        "approveStatusDisplay", "company", "announcementDocuments", "symbol", "companyName", "logoUrl",
        "type", "status", "announcementId", "secId", "securityId"}
NICE = {"dircetorsName": "Director", "natureOfDir": "Director type", "relInterestAccountName": "Account",
        "xd": "XD date", "xr": "XR date", "xc": "XC date", "dps": "Dividend per share",
        "agmDate": "AGM date", "paymentDate": "Payment date", "recordDate": "Record date"}


def _label(k):
    if k in NICE:
        return NICE[k]
    words = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", k).replace("_", " ").strip()
    return words[:1].upper() + words[1:].lower()


def _val(v):
    if isinstance(v, float):
        return f"{v:,.2f}".rstrip("0").rstrip(".") if v != int(v) else f"{int(v):,}"
    if isinstance(v, int) and not isinstance(v, bool):
        return f"{v:,}"
    return str(v).strip()


def _url(base, path):
    return (base or CDN).rstrip("/") + "/" + urllib.parse.quote(path.lstrip("/"), safe="/")


def summarize(list_item, detail):
    base = (detail or {}).get("reqBaseAnnouncement") or {}
    facts, tables = [], []
    for k, v in base.items():
        if k in SKIP or v is None or v == "" or isinstance(v, bool):
            continue
        if isinstance(v, list):
            rows = [r for r in v if isinstance(r, dict)]
            if rows:
                cols = [c for c in rows[0] if not re.search(r"(^id$|Id$)", c)]
                tables.append({"title": _label(k), "cols": [_label(c) for c in cols],
                               "rows": [[_val(r.get(c)) if r.get(c) is not None else "" for c in cols] for r in rows[:20]]})
            continue
        if isinstance(v, dict):
            continue
        facts.append([_label(k), _val(v)])
    for k in ("xd", "xr", "xc", "paymentDate", "recordDate", "agmDate"):   # list-level dates
        if list_item.get(k) and not any(f[0] == NICE[k] for f in facts):
            facts.append([NICE[k], str(list_item[k])])
    docs = [{"name": d.get("fileOriginalName") or d.get("fileName") or "Notice",
             "url": _url(d.get("baseUrl"), d["fileUrl"])}
            for d in (detail or {}).get("reqAnnouncementDocs") or [] if d.get("fileUrl")]
    return {
        "id": str(list_item.get("announcementId")),
        "date": list_item.get("dateOfAnnouncement"),
        "created": list_item.get("createdDate"),
        "category": (list_item.get("announcementCategory") or base.get("dType") or "").strip(),
        "company": list_item.get("company") or base.get("companyName"),
        "short": base.get("symbol"),
        "remarks": (base.get("remarks") or list_item.get("remarks") or "").strip(),
        "xd": list_item.get("xd"),
        "facts": facts[:14], "tables": tables[:3], "docs": docs[:5],
    }


def update():
    cache = {}
    try:
        with open(PATH, encoding="utf-8") as f:
            cache = json.load(f).get("items", {})
    except (FileNotFoundError, json.JSONDecodeError):
        pass

    fetched = 0
    try:
        listing = api.announcements()
    except api.CSEError as e:
        print("announcements failed:", e)
        listing = []
    for a in listing:
        aid = a.get("announcementId")
        if aid is None or str(aid) in cache:
            continue
        detail = None
        if fetched < MAX_DETAIL_FETCHES:
            try:
                detail = api.announcement_detail(aid)
                fetched += 1
            except api.CSEError as e:
                print("detail failed", aid, e)
        cache[str(aid)] = summarize(a, detail)

    try:
        for r in api.financial_reports():
            key = f"F{r.get('id')}"
            if key in cache or not r.get("path"):
                continue
            up = r.get("uploadedDate") or ""
            try:
                created = int(dt.datetime.strptime(up, "%d %b %Y %I:%M:%S %p").replace(
                    tzinfo=dt.timezone(dt.timedelta(hours=5, minutes=30))).timestamp() * 1000)
            except ValueError:
                created = None
            cache[key] = {"id": key, "date": up[:11], "created": created, "category": "FINANCIAL REPORT",
                          "company": r.get("name"), "short": r.get("symbol"), "remarks": r.get("fileText") or "",
                          "xd": None, "facts": [], "tables": [],
                          "docs": [{"name": r.get("fileText") or "Report", "url": _url(CDN, r["path"])}]}
    except api.CSEError as e:
        print("financial reports failed:", e)

    cutoff = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=KEEP_DAYS)).timestamp() * 1000
    cache = {k: v for k, v in cache.items() if (v.get("created") or cutoff) >= cutoff}
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    with open(PATH, "w", encoding="utf-8") as f:
        json.dump({"items": cache}, f, separators=(",", ":"), ensure_ascii=False)
    print(f"Announcements: {len(cache)} cached ({fetched} new notices read)")
    return sorted(cache.values(), key=lambda x: -(x.get("created") or 0))
