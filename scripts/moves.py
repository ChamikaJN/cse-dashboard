"""Find a share's big price moves and the most likely public reason for each.

A day counts as a big move when ALL of these hold:
  * the price changed at least 3%
  * the change is at least 2.5x the share's own normal daily swing (60-day volatility)
  * it beat the market's move that day by at least 2 percentage points (not just the whole market moving)
  * at least LKR 300,000 traded that day (screens out one tiny trade jolting an illiquid share)
Back-to-back days moving the same way are treated as one move.

Possible reasons are searched in a window from the previous trading day's session up to the close
of the move day: results releases, ex-dividend days, CSE announcements, news, and market-wide moves.
At most MAX_MARKERS moves per year are kept: explained ones first, plus unexplained ones only when
they are exceptionally large.
"""
import datetime as dt
import re
import statistics as st

import news_rules

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
MIN_MOVE, MIN_Z, MIN_ABN, MIN_TURNOVER = 0.03, 2.5, 0.02, 300_000
MAX_MARKERS = 8
UNEXPLAINED_MIN_Z, UNEXPLAINED_MIN_MOVE = 4.0, 0.06

# CSE announcement categories and how strongly they can move a price (3 = high, 2 = medium, 1 = low)
CAT_STRENGTH = [
    (r"RIGHTS|SUBDIVISION|CONSOLIDATION|MANDATORY OFFER|TAKEOVER|DELIST|HALT|SUSPEN|ACQUISITION|DISPOSAL|MAJOR TRANSACTION|"
     r"PRIVATE PLACEMENT|REPURCHASE|BUY.?BACK|BONUS|CAPITALI[SZ]ATION|AMALGAMATION|MERGER|OFFER FOR SALE|INTRODUCTION", 3),
    (r"DIVIDEND|SCRIP|CORPORATE DISCLOSURE|CIRCULAR|INTERIM FINANCIAL|FINANCIAL STATEMENT|CREDIT RATING|RATING", 2),
    (r"DEALINGS BY DIRECTORS|GENERAL MEETING|DEBENTURE|SHARE OPTION|ESOS", 1),
]


def cat_strength(cat):
    for rx, s in CAT_STRENGTH:
        if re.search(rx, cat or "", re.I):
            return s
    return 0


def ist_ms(day, hh, mm):
    return int(dt.datetime.combine(dt.date.fromisoformat(day), dt.time(hh, mm), IST).timestamp() * 1000)


def detect(bars, mkt_ret):
    """bars: [[date, close, high, low, volume, crossing], ...] oldest first. Returns candidate events."""
    closes = [b[1] for b in bars]
    vols = [b[4] or 0 for b in bars]
    rets = [None] + [(closes[i] / closes[i - 1] - 1) if closes[i - 1] else None for i in range(1, len(closes))]
    hits = []
    for i in range(21, len(bars)):
        r = rets[i]
        window = [x for x in rets[max(1, i - 60):i] if x is not None]
        if r is None or len(window) < 20:
            continue
        sigma = st.pstdev(window) or 1e-9
        mkt = mkt_ret.get(bars[i][0], 0.0)
        z = r / sigma
        base = [v for v in vols[i - 20:i] if v]
        volx = (vols[i] / st.median(base)) if base and vols[i] else 0
        if abs(r) >= MIN_MOVE and abs(z) >= MIN_Z and abs(r - mkt) >= MIN_ABN and closes[i] * vols[i] >= MIN_TURNOVER:
            hits.append({"i": i, "r": r, "z": z, "volx": volx, "mkt": mkt})
    # merge back-to-back same-direction days into one move
    events = []
    for h in hits:
        last = events[-1] if events else None
        if last and h["i"] - last["end"] <= 1 and (h["r"] > 0) == (last["ret"] > 0):
            last["end"] = h["i"]
            last["z"] = max(last["z"], abs(h["z"]))
            last["volx"] = max(last["volx"], h["volx"])
            last["mkt"] += h["mkt"]
        else:
            events.append({"start": h["i"], "end": h["i"], "ret": h["r"], "z": abs(h["z"]), "volx": h["volx"], "mkt": h["mkt"]})
    for e in events:
        s, t = e["start"], e["end"]
        e["ret"] = closes[t] / closes[s - 1] - 1
        e["d"], e["d2"] = bars[s][0], bars[t][0]
        e["prev"] = bars[s - 1][0]
        e["prevClose"] = closes[s - 1]
        e["importance"] = e["z"] * (1 + min(e["volx"], 4) / 4)
    return events


def _parse_day(s):
    for f in ("%d %b %Y", "%d %B %Y", "%Y-%m-%d", "%d-%b-%Y"):
        try:
            return dt.datetime.strptime((s or "").strip(), f).date().isoformat()
        except ValueError:
            continue
    return None


def reasons_for(e, company, news_items, move_news, symbol):
    up = e["ret"] > 0
    lo = ist_ms(e["prev"], 9, 0)        # from the previous trading day's session ...
    hi = ist_ms(e["d2"], 14, 30)        # ... to the close of the (last) move day
    late = ist_ms(e["d2"], 23, 59)      # same-day announcements filed after the close still count (slightly weaker)
    days = {e["d"], e["d2"]}
    out = []
    profile = f"https://www.cse.lk/pages/company-profile/company-profile.component.html?symbol={symbol}"

    # 1. ex-dividend day (explains drops)
    for div in (company.get("divs") or {}).values():
        xd = _parse_day(div.get("xd"))
        if xd and xd in days:
            dps = div.get("dps") or 0
            share = dps / e["prevClose"] if e["prevClose"] and dps else 0
            s = 3 if (not up and share >= 0.4 * abs(e["ret"])) else 2 if not up else 1
            out.append({"kind": "XD", "s": s, "date": xd, "link": profile,
                        "title": f"Ex-dividend day" + (f": Rs {dps:g} dividend ({share*100:.1f}% of the price) comes off the share price" if dps else "")})
    # 2. results released
    for r in company.get("reports") or []:
        if lo <= r["ts"] <= late:
            out.append({"kind": "Results", "s": 3 if r["ts"] <= hi else 2, "date": dt.datetime.fromtimestamp(r["ts"] / 1000, IST).strftime("%Y-%m-%d"),
                        "title": f"{r['title']} released" + (" (filed after the close)" if r["ts"] > hi else ""), "link": r["url"]})
    # 3. CSE announcements
    for a in company.get("ann") or []:
        if lo <= a["ts"] <= late:
            s = cat_strength(a["category"]) - (1 if a["ts"] > hi else 0)
            if s > 0:
                out.append({"kind": "Announcement", "s": s, "date": dt.datetime.fromtimestamp(a["ts"] / 1000, IST).strftime("%Y-%m-%d"),
                            "title": a["category"].title() + (f": {a['remarks']}" if a.get("remarks") else "") + (" (filed after the close)" if a["ts"] > hi else ""), "link": profile})
    # 4. news (collected live, or looked up for this move's dates)
    for n in news_items:
        if lo <= n["ts"] <= hi and n["event"] not in ("PR / award",):
            s = max(1, n["mat"] - (1 if n["dir"] and (n["dir"] > 0) != up else 0) + (1 if n["dir"] and (n["dir"] > 0) == up else 0) - 1)
            out.append({"kind": "News", "s": min(3, s), "date": dt.datetime.fromtimestamp(n["ts"] / 1000, IST).strftime("%Y-%m-%d"),
                        "title": n["title"], "link": n["link"], "src": n.get("outlet")})
    for n in move_news or []:
        if n.get("ts") and lo - 864e5 <= n["ts"] <= hi:
            ev, d, m = news_rules.classify(n["title"], "en")
            if ev in ("PR / award",):
                continue
            s = max(1, m + (1 if d and (d > 0) == up else 0) - (1 if d and (d > 0) != up else 0) - 1)
            out.append({"kind": "News", "s": min(3, s), "date": dt.datetime.fromtimestamp(n["ts"] / 1000, IST).strftime("%Y-%m-%d"),
                        "title": n["title"], "link": n["link"], "src": n.get("outlet")})
    # 5. market context
    if abs(e["mkt"]) >= 0.01 and (e["mkt"] > 0) == up:
        out.append({"kind": "Market", "s": 1, "date": e["d"], "title": f"The whole market also moved {e['mkt']*100:+.1f}% that day", "link": None})
    # de-duplicate and rank
    seen, ranked = set(), []
    order = {"XD": 0, "Results": 1, "Announcement": 2, "News": 3, "Market": 4}
    for r in sorted(out, key=lambda r: (-r["s"], order[r["kind"]], r["date"])):
        k = (r["kind"], r["title"][:60].lower())
        if k not in seen:
            seen.add(k)
            ranked.append(r)
    return ranked[:4]


def explain(bars, mkt_ret, company, news_items, move_news, symbol, last_n=260):
    """Returns (markers, pending): markers for the chart, and big moves still worth a news look-up."""
    events = [e for e in detect(bars, mkt_ret) if e["start"] >= len(bars) - last_n]
    pending, kept = [], []
    for e in events:
        rs = reasons_for(e, company, news_items, (move_news or {}).get(f"{symbol.split('.')[0]}|{e['d']}"), symbol)
        best = rs[0]["s"] if rs else 0
        e["reasons"], e["explained"] = rs, best >= 2
        if best < 2 and f"{symbol.split('.')[0]}|{e['d']}" not in (move_news or {}):
            pending.append(e)
        if e["explained"] or (e["z"] >= UNEXPLAINED_MIN_Z and abs(e["ret"]) >= UNEXPLAINED_MIN_MOVE):
            kept.append(e)
    kept = sorted(kept, key=lambda e: (not e["explained"], -e["importance"]))[:MAX_MARKERS]
    markers = [{"d": e["d"], "d2": e["d2"], "ret": round(e["ret"] * 100, 2), "z": round(e["z"], 1), "volx": round(e["volx"], 1),
                "mkt": round(e["mkt"] * 100, 2), "explained": e["explained"],
                "reasons": e["reasons"]} for e in sorted(kept, key=lambda e: e["d"])]
    return markers, pending
