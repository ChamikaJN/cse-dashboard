"""Step 2: turn raw data into indicators, scores and plain-language reasons.

Writes data/latest.json (what the dashboard reads) and data/signals.json (used for alerts).

Three styles are scored for every stock:
  short  : days to a few weeks   (20-day trend, RSI, MACD, volume, 5-day momentum)
  medium : weeks to months       (50-day trend, 20/50 cross, 3-month relative strength, 52-week position)
  long   : months and longer     (200-day trend, 50/200 cross, 12-month return, volatility, drawdown, P/E)

Each factor is scored 0-100 (50 = neutral). The weighted total gives the label:
  >= 65 Buy watch | <= 35 Sell watch | otherwise Hold | Avoid if too illiquid to trade safely.
These are screening signals, not predictions or advice.
"""
import json
import math
import os
import statistics as st
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))
import news_rules  # noqa: E402
import moves as moves_mod  # noqa: E402
import company_events  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")

BUY, SELL = 65, 35


def load(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, separators=(",", ":"), ensure_ascii=False)
    os.replace(tmp, path)


def clamp(x, lo=0.0, hi=100.0):
    return max(lo, min(hi, x))


# ---- indicators ----------------------------------------------------------

def sma(xs, n):
    return sum(xs[-n:]) / n if len(xs) >= n else None


def ema_series(xs, n):
    if len(xs) < n:
        return []
    k = 2 / (n + 1)
    out = [sum(xs[:n]) / n]
    for x in xs[n:]:
        out.append(x * k + out[-1] * (1 - k))
    return out  # aligned to xs[n-1:]


def rsi(xs, n=14):
    if len(xs) < n + 1:
        return None
    gains, losses = [], []
    for a, b in zip(xs[:-1], xs[1:]):
        d = b - a
        gains.append(max(d, 0))
        losses.append(max(-d, 0))
    ag, al = sum(gains[:n]) / n, sum(losses[:n]) / n
    for g, l in zip(gains[n:], losses[n:]):
        ag, al = (ag * (n - 1) + g) / n, (al * (n - 1) + l) / n
    if al == 0:
        return 100.0
    return 100 - 100 / (1 + ag / al)


def macd_hist(xs):
    """Returns the last 4 histogram values (MACD 12/26 minus 9-day signal)."""
    if len(xs) < 35:
        return []
    e12, e26 = ema_series(xs, 12), ema_series(xs, 26)
    macd = [a - b for a, b in zip(e12[14:], e26)]
    sig = ema_series(macd, 9)
    hist = [m - s for m, s in zip(macd[8:], sig)]
    return hist[-4:]


def ret(xs, n):
    if len(xs) <= n or not xs[-n - 1]:
        return None
    return (xs[-1] / xs[-n - 1] - 1) * 100


def ann_vol(xs, n=120):
    seg = xs[-(n + 1):]
    if len(seg) < 30:
        return None
    r = [math.log(b / a) for a, b in zip(seg[:-1], seg[1:]) if a and b]
    return st.pstdev(r) * math.sqrt(245) * 100 if len(r) > 2 else None


def pct_diff(a, b):
    return (a / b - 1) * 100 if a and b else None


# ---- factor scoring helpers ----------------------------------------------

def f(name, weight, score, text):
    return {"name": name, "w": weight, "s": None if score is None else round(clamp(score), 1), "text": text}


def rsi_score(r):
    if r is None:
        return None
    if r <= 30:
        return 78
    if r <= 50:
        return 78 - (r - 30) * (23 / 20)   # 78 -> 55
    if r <= 65:
        return 55 + (r - 50) * (10 / 15)   # 55 -> 65  healthy momentum
    if r <= 75:
        return 65 - (r - 65) * 3           # 65 -> 35  getting stretched
    return 22


def rsi_text(r):
    if r is None:
        return "RSI not available"
    if r <= 30:
        return f"RSI {r:.0f}: oversold, a bounce is possible"
    if r >= 70:
        return f"RSI {r:.0f}: overbought, the rise may pause"
    if r >= 55:
        return f"RSI {r:.0f}: buying momentum is healthy"
    if r <= 45:
        return f"RSI {r:.0f}: momentum is weak"
    return f"RSI {r:.0f}: neutral"


def trend_text(d, n):
    if d is None:
        return f"Not enough history for the {n}-day average"
    side = "above" if d >= 0 else "below"
    return f"Price is {abs(d):.1f}% {side} its {n}-day average"


# ---- style models ---------------------------------------------------------

def session_fraction(market):
    """Share of the 09:30-14:30 session that has passed (1.0 once the market is closed)."""
    import datetime as dt
    if "trading" not in (market.get("status") or "").lower():
        return 1.0
    try:
        t = dt.datetime.fromisoformat(market["asOf"])
    except (KeyError, ValueError):
        return 1.0
    mins = (t.hour * 60 + t.minute) - (9 * 60 + 30)
    return min(1.0, max(0.1, mins / 300))


SPIKE = 2.5        # volume >= 2.5x normal = "unusual volume"
BLOCK_DOMINANT = 0.5  # one or two trades carrying >= 50% of the day's on-screen volume


def volume_ratio(vols, today_vol, frac):
    """Today's on-screen volume vs the median of the previous 20 sessions.
    Intraday, the baseline is scaled to the share of the session that has passed."""
    base = st.median(vols[-21:-1]) if len(vols) >= 21 else None
    return (today_vol / (base * frac)) if base and today_vol else None


def score_short(c, vr, today_pct, block_share=0.0):
    price = c[-1]
    d20 = pct_diff(price, sma(c, 20))
    r = rsi(c)
    h = macd_hist(c)
    m5 = ret(c, 5)

    if h:
        rising = h[-1] > h[-2] if len(h) > 1 else False
        cross_up = any(a < 0 <= b for a, b in zip(h[:-1], h[1:]))
        cross_dn = any(a > 0 >= b for a, b in zip(h[:-1], h[1:]))
        ms = 85 if cross_up else 15 if cross_dn else (75 if h[-1] > 0 and rising else 60 if h[-1] > 0 else 42 if rising else 22)
        mt = ("MACD just turned up (fresh buy crossover)" if cross_up else
              "MACD just turned down (fresh sell crossover)" if cross_dn else
              f"MACD is {'positive' if h[-1] > 0 else 'negative'} and {'improving' if rising else 'weakening'}")
    else:
        ms, mt = None, "MACD not available"

    if vr is None:
        vs, vt = None, "Volume comparison not available"
    elif vr >= 1.5:
        up = (today_pct or 0) >= 0
        vs = 80 if up else 20
        vt = f"Volume {vr:.1f}x normal on a {'rising' if up else 'falling'} day ({'buyers' if up else 'sellers'} in control)"
        if block_share >= BLOCK_DOMINANT:
            # One big trade is one investor, not broad demand: count only half the signal.
            vs = 50 + (vs - 50) / 2
            vt += f"; but {block_share*100:.0f}% came from 1-2 block trades, so it counts for less"
    else:
        vs, vt = 50, f"Volume is {'light' if vr < 0.6 else 'normal'} ({vr:.1f}x the usual level for this time of day)"

    return [
        f("20-day trend", .25, None if d20 is None else 50 + d20 * 10, trend_text(d20, 20)),
        f("RSI", .20, rsi_score(r), rsi_text(r)),
        f("MACD", .25, ms, mt),
        f("Volume", .15, vs, vt),
        f("5-day momentum", .15, None if m5 is None else 50 + m5 * 5,
          "5-day change not available" if m5 is None else f"{m5:+.1f}% over the last 5 trading days"),
    ]


def score_medium(c, rel3m):
    price = c[-1]
    s20, s50 = sma(c, 20), sma(c, 50)
    d50 = pct_diff(price, s50)
    cross = None if not (s20 and s50) else (75 if s20 > s50 else 25)
    hi, lo = max(c[-245:]), min(c[-245:])
    pos = (price - lo) / (hi - lo) if hi > lo else 0.5
    pos_s = 60 if pos > .95 else 30 + pos * 50
    r = rsi(c)
    return [
        f("50-day trend", .30, None if d50 is None else 50 + d50 * 5, trend_text(d50, 50)),
        f("20/50 crossover", .20, cross,
          "Not enough history" if cross is None else
          ("Short-term average is above the 50-day (uptrend)" if cross > 50 else "Short-term average is below the 50-day (downtrend)")),
        f("3-month vs SL20", .25, None if rel3m is None else 50 + rel3m * 2.5,
          "Relative performance not available" if rel3m is None else
          f"{'Beat' if rel3m >= 0 else 'Lagged'} the typical SL20 stock by {abs(rel3m):.1f} pts over 3 months"),
        f("RSI", .10, rsi_score(r), rsi_text(r)),
        f("52-week position", .15, pos_s, f"Trading at {pos*100:.0f}% of its 52-week range (LKR {lo:,.1f} to {hi:,.1f})"),
    ]


def score_long(c, eps, market_pe):
    price = c[-1]
    s50, s200 = sma(c, 50), sma(c, 200)
    d200 = pct_diff(price, s200)
    gc = None if not (s50 and s200) else (80 if s50 > s200 else 20)
    r12 = ret(c, min(len(c) - 1, 245)) if len(c) > 200 else None
    v = ann_vol(c)
    hi = max(c[-245:])
    dd = (1 - price / hi) * 100 if hi else None
    pe = price / eps if eps and eps > 0 else None
    pe_s = None
    if pe and market_pe:
        pe_s = 50 + (market_pe - pe) / market_pe * 60  # cheaper than market -> higher
    return [
        f("200-day trend", .25, None if d200 is None else 50 + d200 * 3, trend_text(d200, 200)),
        f("50/200 crossover", .20, gc,
          "Not enough history (needs 200 days)" if gc is None else
          ("Golden cross: 50-day above 200-day (long uptrend)" if gc > 50 else "Death cross: 50-day below 200-day (long downtrend)")),
        f("12-month return", .20, None if r12 is None else 50 + r12 * 0.8,
          "12-month return not available" if r12 is None else f"{r12:+.1f}% over 12 months"),
        f("Stability", .15, None if v is None else clamp(75 - (v - 20) * 2, 20, 80),
          "Volatility not available" if v is None else
          f"Annual volatility {v:.0f}% ({'steady' if v < 25 else 'moderate' if v < 40 else 'very volatile'})"),
        f("Drawdown", .10, None if dd is None else clamp(72 - dd * 1.2, 25, 72),
          "" if dd is None else f"{dd:.1f}% below its 52-week high"),
        f("Valuation (P/E)", .10, pe_s,
          "P/E not set (add EPS in config.json to include valuation)" if pe is None else
          f"P/E {pe:.1f} vs market {market_pe:.1f}" if market_pe else f"P/E {pe:.1f}"),
    ]


def combine(factors, liquid, enough):
    usable = [x for x in factors if x["s"] is not None]
    if not enough or len(usable) < max(2, len(factors) // 2):
        return {"score": None, "label": "Not enough data", "reasons": [], "factors": factors}
    wsum = sum(x["w"] for x in usable)
    score = sum(x["s"] * x["w"] for x in usable) / wsum
    label = "Buy watch" if score >= BUY else "Sell watch" if score <= SELL else "Hold"
    if not liquid:
        label = "Avoid (illiquid)"
    # The reasons with the biggest pull away from neutral explain the label.
    ranked = sorted(usable, key=lambda x: abs(x["s"] - 50) * x["w"], reverse=True)
    pos = [x["text"] for x in ranked if x["s"] >= 60][:2]
    neg = [x["text"] for x in ranked if x["s"] <= 40][:2]
    reasons = (pos + neg[:1]) if score >= 50 else (neg + pos[:1])
    return {"score": round(score, 1), "label": label, "reasons": reasons, "factors": factors}


# ---- announcements -------------------------------------------------------

def norm(s):
    return "".join(ch for ch in (s or "").upper() if ch.isalnum()).replace("PLC", "")


def match_announcements(anns, stocks):
    """Link each notice to stock symbols. Notices carry a short code (e.g. 'COMB'), which covers
    both the voting (.N) and non-voting (.X) shares; fall back to the company name."""
    by_short, by_name = {}, {}
    for s in stocks:
        by_short.setdefault(s["symbol"].split(".")[0], []).append(s["symbol"])
        by_name.setdefault(norm(s["name"]), []).append(s["symbol"])
    per_stock = {}
    for a in anns:
        syms = by_short.get((a.get("short") or "").upper()) or by_name.get(norm(a.get("company")), [])
        a["symbols"] = syms
        for sym in syms:
            per_stock.setdefault(sym, []).append(a)
    return per_stock


FLAG_WORDS = ("FINANCIAL", "DIVIDEND", "RIGHTS", "SUBDIVISION", "SCRIP", "HALT", "SUSPEN",
              "GENERAL MEETING", "DEALINGS BY DIRECTORS", "MANDATORY OFFER", "TAKEOVER", "DELIST", "WATCH LIST")


def activity_flags(s, vr):
    """Plain-language flags for unusual trading today."""
    flags = []
    if vr is not None and vr >= SPIKE:
        up = (s.get("pct") or 0) >= 0
        flags.append(f"Unusual volume: {vr:.1f}x normal on a {'rising' if up else 'falling'} day")
    vol = s.get("volume") or 0
    for b in s.get("blocks", [])[:1]:
        if b["share"] >= BLOCK_DOMINANT:
            flags.append(f"Block trade: {b['qty']:,} shares at LKR {b['price']:,} in {b['trades']} trade"
                         f"{'s' if b['trades'] > 1 else ''} ({b['share']*100:.0f}% of today's volume), likely one large investor")
    cq = s.get("crossingQty") or 0
    if cq:
        val = cq * (s.get("price") or 0)
        flags.append(f"Crossing: {cq:,} shares (about LKR {val/1e6:,.1f} mn) traded as a negotiated deal off the order book"
                     f"{f', {cq/vol:.1f}x the on-screen volume' if vol else ''}. Not counted in the volume signal")
    return flags


# ---- news ----------------------------------------------------------------

TAU_DAYS = {3: 7, 2: 4, 1: 2}       # how fast news fades, by materiality
MACRO_WEIGHT = {"market": 0.1}        # macro news counts less than company news; whole-market least
MACRO_DEFAULT = 0.25


def news_scores(items, stocks, profiles, now_ms):
    """Score per stock from company news (by story cluster) + sector/macro news."""
    groups = {s["symbol"]: news_rules.stock_groups(s["symbol"].split(".")[0], profiles.get(s["symbol"].split(".")[0]), s["name"]) | {"market"}
              for s in stocks}
    best = {}   # (cluster, code) -> strongest item
    macro_best = {}
    for it in items:
        age = max(0.0, (now_ms - it["ts"]) / 864e5)
        decay = 0.5 ** (age / TAU_DAYS.get(it["mat"], 3))
        for s in it.get("stocks", []):
            v = it["dir"] * it["mat"] * it.get("w", 1) * s["conf"] * decay
            k = (it["cluster"], s["code"])
            if k not in best or abs(v) > abs(best[k][0]):
                best[k] = (v, it)
        for mc in it.get("macro", []):
            k = (it["cluster"], mc["rule"])
            v = mc["mat"] * it.get("w", 1) * decay
            if k not in macro_best or v > macro_best[k][0]:
                macro_best[k] = (v, mc, it)
    per_code = {}
    for (cl, code), (v, it) in best.items():
        d = per_code.setdefault(code, {"score": 0.0, "items": []})
        d["score"] += v
        d["items"].append(it)
    out = {}
    for s in stocks:
        code = s["symbol"].split(".")[0]
        d = per_code.get(code, {"score": 0.0, "items": []})
        macro_v, macro_items = 0.0, []
        for (cl, rule), (v, mc, it) in macro_best.items():
            for g, dirn in mc["effects"].items():
                if g in groups[s["symbol"]] and dirn:
                    macro_v += dirn * v * MACRO_WEIGHT.get(g, MACRO_DEFAULT)
                    macro_items.append(it)
                    break
        out[s["symbol"]] = {"direct": d["score"], "macro": macro_v, "items": sorted(d["items"], key=lambda i: -i["ts"]),
                            "macroItems": sorted(macro_items, key=lambda i: -i["ts"]), "groups": sorted(groups[s["symbol"]] - {"market"})}
    return out


def news_label(score, n):
    if not n and abs(score) < 0.5:
        return "No news"
    if score >= 2.5:
        return "Positive"
    if score >= 1:
        return "Slightly positive"
    if score <= -2.5:
        return "Negative"
    if score <= -1:
        return "Slightly negative"
    return "Neutral"


def confirmation(score, pct, vr, spike):
    """Pair the news with the market's reaction."""
    pct = pct or 0
    vr = vr or 0
    if score >= 1 and pct > 0 and vr >= 1.3:
        return "agree_up", "Positive news and the market agrees (price up on strong volume)"
    if score >= 1 and pct <= 0:
        return "lag_up", "Positive news, but the price hasn't reacted yet: check whether it's already priced in"
    if score >= 1:
        return "mild_up", "Positive news, price up on normal volume"
    if score <= -1 and pct < 0 and vr >= 1.3:
        return "agree_down", "Negative news and the market agrees (price down on strong volume)"
    if score <= -1 and pct >= 0:
        return "hold_down", "Negative news, but the price is holding up: watch for a delayed reaction"
    if score <= -1:
        return "mild_down", "Negative news, price down on normal volume"
    if spike:
        return "unexplained", "Unusual volume with no news found: possibly news not yet public"
    return None, None


def news_block(ns, pct, vr, now_ms):
    score = ns["direct"] + ns["macro"]
    recent = [i for i in ns["items"] if now_ms - i["ts"] <= 7 * 864e5]
    # The news-vs-market check uses company-specific news only; economy news just shades the score.
    tag, text = confirmation(ns["direct"] if recent else 0, pct, vr, bool(vr and vr >= 2.5))
    return {"score": round(score, 2), "direct": round(ns["direct"], 2), "macro": round(ns["macro"], 2),
            "label": news_label(score if recent else ns["macro"] * 0.5, len(recent)), "n7": len(recent), "conf": tag, "confText": text,
            "ids": [i["id"] for i in ns["items"][:12]], "macroIds": list(dict.fromkeys(i["id"] for i in ns["macroItems"]))[:6],
            "groups": ns["groups"]}


def slim_news(it, code_syms):
    return {k: it.get(k) for k in ("id", "outlet", "outlets", "lang", "title", "link", "ts", "date", "desc", "event", "dir", "mat", "cluster", "market")} | {
        "stocks": [{"code": s["code"], "via": s["via"], "symbols": code_syms.get(s["code"], [])} for s in it.get("stocks", [])],
        "macro": [{"label": m["label"], "effects": m["effects"]} for m in it.get("macro", [])],
    }


# ---- main ----------------------------------------------------------------

def main():
    cfg = load(os.path.join(ROOT, "config.json"), {})
    snap = load(os.path.join(DATA, "snapshot.json"))
    if not snap:
        raise SystemExit("No data/snapshot.json - run collect.py first")
    styles_for = {w["symbol"].upper(): w.get("style", "medium") for w in cfg.get("watchlist", [])}
    fundamentals = cfg.get("fundamentals", {})
    min_turn = cfg.get("liquidity_min_turnover_lkr", 1_000_000)
    frac = session_fraction(snap["market"])
    market_pe = (snap["market"].get("valuation") or {}).get("per")

    closes, hist = {}, {}
    for s in snap["stocks"]:
        h = load(os.path.join(DATA, "history", f"{s['symbol']}.json"), {"bars": []})
        bars = [b for b in h["bars"] if b[1]]
        hist[s["symbol"]] = bars
        closes[s["symbol"]] = [b[1] for b in bars]

    # 3-month relative strength vs the median SL20 stock
    r3 = {k: ret(v, 63) for k, v in closes.items()}
    sl20_r3 = [r3[s["symbol"]] for s in snap["stocks"] if s["sl20"] and r3[s["symbol"]] is not None]
    bench = st.median(sl20_r3) if sl20_r3 else None

    anns = snap.get("announcements", [])
    ann = match_announcements(anns, snap["stocks"])
    now_ms = time.time() * 1000
    profiles = (load(os.path.join(DATA, "profiles.json"), {}) or {}).get("items", {})
    news_items = [i for i in (load(os.path.join(DATA, "news.json"), {}) or {}).get("items", []) if now_ms - i["ts"] <= 10 * 864e5]
    nscore = news_scores(news_items, snap["stocks"], profiles, now_ms)
    code_syms = {}
    for s0 in snap["stocks"]:
        code_syms.setdefault(s0["symbol"].split(".")[0], []).append(s0["symbol"])
    detail_dir = os.path.join(DATA, "stocks")
    os.makedirs(detail_dir, exist_ok=True)

    # Market return per day = median move of the SL20 shares (to tell stock-specific moves from market-wide ones)
    by_day = {}
    for s0 in snap["stocks"]:
        if not s0["sl20"]:
            continue
        b = hist[s0["symbol"]]
        for k in range(1, len(b)):
            if b[k - 1][1]:
                by_day.setdefault(b[k][0], []).append(b[k][1] / b[k - 1][1] - 1)
    mkt_ret = {d: st.median(v) for d, v in by_day.items() if len(v) >= 5}
    all_news = (load(os.path.join(DATA, "news.json"), {}) or {}).get("items", [])
    news_by_code = {}
    for it in all_news:
        for s1 in it.get("stocks", []):
            news_by_code.setdefault(s1["code"], []).append(it)
    move_news = load(os.path.join(DATA, "move_news.json"), {}) or {}
    pending_all = []

    out_stocks, signals = [], {}
    for s in snap["stocks"]:
        sym, bars, c = s["symbol"], hist[s["symbol"]], closes[s["symbol"]]
        if len(c) < 2:
            continue
        vols = [b[4] for b in bars]   # on-screen volume (crossings are excluded by CSE's tradeSummary)
        vr = volume_ratio(vols, s["volume"], frac) if s["tradedToday"] else None
        top_block = max([b["share"] for b in s.get("blocks", [])] or [0])
        turns = [b[1] * b[4] for b in bars[-20:]]
        avg_turn = st.median(turns) if turns else 0
        liquid = avg_turn >= min_turn
        rel = (r3[sym] - bench) if (r3[sym] is not None and bench is not None) else None
        eps = (fundamentals.get(sym) or {}).get("eps")

        styles = {
            "short": combine(score_short(c, vr, s["pct"], top_block), liquid, len(c) >= 35),
            "medium": combine(score_medium(c, rel), liquid, len(c) >= 60),
            "long": combine(score_long(c, eps, market_pe), liquid, len(c) >= 200),
        }
        news = ann.get(sym, [])
        flags = activity_flags(s, vr)
        for a in news[:6]:
            cat = (a.get("category") or "").upper()
            if a.get("xd"):
                flags.append(f"XD {a['xd']} ({cat.title()}): expect a price drop that is not a sell signal")
            elif any(k in cat for k in FLAG_WORDS):
                flags.append(f"{cat.title()} ({a['date']})")
        recent7 = [a for a in news if a.get("created") and now_ms - a["created"] <= 7 * 864e5]
        ind = {
            "rsi": rsi(c), "sma20": sma(c, 20), "sma50": sma(c, 50), "sma200": sma(c, 200),
            "ret5": ret(c, 5), "ret63": r3[sym], "ret245": ret(c, min(len(c) - 1, 245)),
            "vol": ann_vol(c), "hi52": max(c[-245:]), "lo52": min(c[-245:]), "bars": len(c),
        }
        # Light row for the main page ...
        out_stocks.append({
            **{k: s.get(k) for k in ("symbol", "name", "price", "change", "pct", "volume", "turnover", "trades",
                                     "marketCap", "tradedToday", "sl20", "watch")},
            "watchStyle": styles_for.get(sym), "avgTurnover20": round(avg_turn), "liquid": liquid,
            "styles": {k: {"score": v["score"], "label": v["label"], "reasons": v["reasons"][:2]} for k, v in styles.items()},
            "flags": flags,
            "activity": {"volRatio": round(vr, 2) if vr else None, "crossingQty": s.get("crossingQty") or 0,
                         "blocks": s.get("blocks", []), "spike": bool(vr and vr >= SPIKE)},
            "ann": {"n7": len(recent7), "n": len(news), "ids": [a["id"] for a in news[:12]]},
            "sector": s.get("sector"),
            "news": news_block(nscore[sym], s["pct"], vr, now_ms),
        })
        # Big price moves and their likely reasons (chart markers)
        code = sym.split(".")[0]
        try:
            markers, pending = moves_mod.explain(bars, mkt_ret, company_events.load_company(code),
                                                 news_by_code.get(code, []), move_news, sym)
        except Exception as ex:
            print("moves failed", sym, ex)
            markers, pending = [], []
        for pe in pending:
            pending_all.append({"code": code, "date": pe["d"], "name": news_rules._title(news_rules._clean_name(s["name"])),
                                "prio": pe["importance"] * (2 if (s["sl20"] or s["watch"]) else 1 if liquid else 0.5)})
        out_stocks[-1]["moves"] = len(markers)
        # ... and full detail, loaded only when a stock is opened.
        save(os.path.join(detail_dir, f"{sym}.json"), {
            "symbol": sym, "ind": ind, "styles": styles, "moves": markers,
            "series": [[b[0], b[1], b[4]] for b in bars[-260:]],
        })
        signals[sym] = {k: v["label"] for k, v in styles.items()}

    latest = {
        "market": snap["market"],
        "stocks": out_stocks,
        "announcements": [a for a in anns if a.get("symbols")][:250],
        "thresholds": {"buy": BUY, "sell": SELL, "spike": SPIKE},
        "news": [slim_news(i, code_syms) for i in sorted(news_items, key=lambda i: -i["ts"])[:400]],
        "newsGroups": news_rules.GROUPS_DOC,
        "newsSources": (load(os.path.join(DATA, "news.json"), {}) or {}).get("sources", {}),
    }
    seen_p = set()
    pending_all = [p for p in sorted(pending_all, key=lambda p: -p["prio"]) if not ((p["code"], p["date"]) in seen_p or seen_p.add((p["code"], p["date"])))]
    save(os.path.join(DATA, "moves_pending.json"), pending_all[:200])
    save(os.path.join(DATA, "latest.json"), latest)
    save(os.path.join(DATA, "signals.json"), {"asOf": snap["market"]["asOf"], "signals": signals})
    print(f"Scored {len(out_stocks)} stocks, {len(latest['announcements'])} linked announcements")


if __name__ == "__main__":
    main()
