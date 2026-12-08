"""Company profiles from cse.lk (sector, website, chairman/CEO, business summary).

data/profiles.json  {"updated": "YYYY-MM-DD", "items": {"JKH": {...}}}  refreshed weekly (committed).
Used to build the news name dictionary and to map macro news to sectors.
"""
import datetime as dt
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(__file__))
import cse_api as api  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(ROOT, "data", "profiles.json")
MAX_AGE_DAYS = 7


def load():
    try:
        with open(PATH, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {"updated": None, "items": {}}


def clean_person(first, last):
    first = re.sub(r"\(.*?\)", "", first or "").strip()
    return " ".join(x for x in (first, (last or "").strip()) if x)


def update(symbols, force=False):
    data = load()
    stale = not data.get("updated") or \
        (dt.date.today() - dt.date.fromisoformat(data["updated"])).days >= MAX_AGE_DAYS
    codes = sorted({s.split(".")[0] for s in symbols})
    todo = codes if (stale or force) else [c for c in codes if c not in data["items"]]
    if not todo:
        return data["items"]
    sym_for = {}
    for s in symbols:
        sym_for.setdefault(s.split(".")[0], s)
    done = 0
    for code in todo:
        try:
            p = api.post("companyProfile", {"symbol": sym_for[code]}) or {}
        except api.CSEError as e:
            print("profile failed", code, e)
            continue
        info = (p.get("reqComSumInfo") or [{}])[0] or {}
        posts = [{"name": clean_person(t.get("firstName"), t.get("lastName")), "role": (t.get("designationOther") or "").strip()}
                 for t in p.get("topPosts") or []]
        summ = ((p.get("infoCompanyBusinessSummary") or [{}])[0] or {}).get("body") or ""
        data["items"][code] = {
            "name": info.get("name"), "sector": info.get("sector"), "web": info.get("web"),
            "board": info.get("boardType"), "people": posts[:4], "summary": re.sub(r"\s+", " ", summ)[:400],
        }
        done += 1
    if stale or force:
        data["updated"] = dt.date.today().isoformat()
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    with open(PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    print(f"Profiles: {done} fetched, {len(data['items'])} total")
    return data["items"]
