"""Step 1: pull the latest data from cse.lk and store it under data/.

  data/snapshot.json          today's market + every tracked stock (overwritten each run)
  data/history/<SYMBOL>.json  daily bars, merged run after run so history keeps growing
  data/market_history.json    one row per trading day: ASPI, S&P SL20, foreign flow, breadth
  data/announcements.json     rolling 45-day cache of company notices (see announcements.py)

Universe (config.json "universe"):  "ALL" = every listed stock, "SPSL" = S&P SL20 only (+ watchlist either way)

To stay fast, the 1-year history download per stock happens only when a stock has no history yet,
or on the after-close run (env FULL_REFRESH=1). Intraday runs just update today's bar.
"""
import datetime as dt
import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import cse_api as api  # noqa: E402
import announcements as ann_mod  # noqa: E402
import profiles as prof_mod  # noqa: E402
import news as news_mod  # noqa: E402
import company_events as ce_mod  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
HIST = os.path.join(DATA, "history")
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))

BLOCK_MIN_VALUE_LKR = 1_000_000   # ignore "block" trades smaller than this


def load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, separators=(",", ":"), ensure_ascii=False)
    os.replace(tmp, path)


def bar_date(ms):
    # CSE stamps each daily bar at Colombo (IST) midnight of the trade date,
    # e.g. 1796581800000 = 2026-12-07 00:00 IST = Monday 7 Dec's session.
    return dt.datetime.fromtimestamp(ms / 1000, IST).strftime("%Y-%m-%d")


def merge_history(symbol, stock_id, chart, today_bar):
    path = os.path.join(HIST, f"{symbol}.json")
    h = load(path, {"symbol": symbol, "id": stock_id, "bars": []})
    bars = {b[0]: b for b in h["bars"]}
    for c in chart or []:
        if c.get("p") is None or c.get("t") is None:
            continue
        d = bar_date(c["t"])
        old = bars.get(d)
        bars[d] = [d, c["p"], c.get("h") or c["p"], c.get("l") or c["p"], c.get("q") or 0, old[5] if old and len(old) > 5 else 0]
    if today_bar:
        bars[today_bar[0]] = today_bar   # [date, close, high, low, volume, crossingQty]
    h["id"] = stock_id
    h["bars"] = [bars[k] for k in sorted(bars)]
    save(path, h)
    return len(h["bars"])


def trade_activity(detail_rows):
    """Per stock: total qty incl. crossings, and 'block' price levels
    (1-2 trades carrying >=30% of the day's volume and worth >= LKR 1M)."""
    by = {}
    for r in detail_rows:
        by.setdefault(r.get("symbol"), []).append(r)
    out = {}
    for sym, rows in by.items():
        total = sum(r.get("qty") or 0 for r in rows)
        blocks = []
        for r in rows:
            q, n, p = r.get("qty") or 0, r.get("trades") or 0, r.get("price") or 0
            if total and n <= 2 and q / total >= 0.3 and q * p >= BLOCK_MIN_VALUE_LKR:
                blocks.append({"qty": q, "price": p, "trades": n, "share": round(q / total, 3)})
        out[sym] = {"detailQty": total, "blocks": sorted(blocks, key=lambda b: -b["qty"])[:3]}
    return out


def on_screen_blocks(blocks, crossing, volume):
    """Drop the price level that IS the crossing, and measure block size against on-screen volume."""
    out = []
    for b in blocks:
        if crossing and abs(b["qty"] - crossing) <= max(1, crossing * 0.02):
            continue
        if volume and b["qty"] <= volume:
            out.append({**b, "share": round(b["qty"] / volume, 3)})
    return [b for b in out if b["share"] >= 0.3]


def main():
    cfg = load(os.path.join(ROOT, "config.json"), {})
    full_refresh = os.getenv("FULL_REFRESH") == "1"
    now = dt.datetime.now(IST)
    today = now.strftime("%Y-%m-%d")

    status = api.market_status()
    trades = api.trade_summary()
    by_symbol = {t["symbol"]: t for t in trades}
    sl20 = api.sl20_constituents()
    sl20_syms = [s["symbol"] for s in sl20]
    watch = [w["symbol"].upper() for w in cfg.get("watchlist", [])]

    universe = cfg.get("universe", "SPSL").upper()
    base = sorted(by_symbol) if universe == "ALL" else sl20_syms
    tracked = list(dict.fromkeys(sl20_syms + watch + base))
    missing = [s for s in tracked if s not in by_symbol]
    if missing:
        print("WARNING: not found on CSE (check spelling, e.g. JKH.N0000):", ", ".join(missing))
    tracked = [s for s in tracked if s in by_symbol]

    try:
        activity = trade_activity(api.detailed_trades())
    except api.CSEError as e:
        print("detailedTrades failed:", e)
        activity = {}

    stocks, fetched = [], 0
    for sym in tracked:
        t = by_symbol[sym]
        traded_today = bool(t.get("sharevolume")) and bool(t.get("lastTradedTime")) and \
            dt.datetime.fromtimestamp(t["lastTradedTime"] / 1000, IST).strftime("%Y-%m-%d") == today
        act = activity.get(sym, {})
        # tradeSummary volume = normal order-book trading only; detailedTrades also includes crossings.
        crossing = max(0, (act.get("detailQty") or 0) - (t.get("sharevolume") or 0)) if traded_today else 0
        today_bar = None
        if traded_today and t.get("price"):
            today_bar = [today, t["price"], t.get("high") or t["price"], t.get("low") or t["price"],
                         t.get("sharevolume") or 0, crossing]
        chart = None
        if full_refresh or not os.path.exists(os.path.join(HIST, f"{sym}.json")):
            try:
                chart = api.daily_history(t["id"])
                fetched += 1
            except api.CSEError as e:
                print("history failed for", sym, e)
        n = merge_history(sym, t["id"], chart, today_bar)
        stocks.append({
            "symbol": sym, "id": t["id"], "name": t.get("name", sym),
            "price": t.get("price"), "previousClose": t.get("previousClose"),
            "change": t.get("change"), "pct": t.get("percentageChange"),
            "high": t.get("high"), "low": t.get("low"),
            "volume": t.get("sharevolume") or 0, "turnover": t.get("turnover") or 0,
            "trades": t.get("tradevolume") or 0, "marketCap": t.get("marketCap"),
            "crossingQty": crossing, "blocks": on_screen_blocks(act.get("blocks", []), crossing, t.get("sharevolume") or 0) if traded_today else [],
            "tradedToday": traded_today, "sl20": sym in sl20_syms, "watch": sym in watch,
            "bars": n,
        })

    # Company profiles (sector, website, chairman/CEO) - refreshed weekly
    try:
        profs = prof_mod.update([s["symbol"] for s in stocks])
    except Exception as e:
        print("profiles failed:", e)
        profs = {}
    for st in stocks:
        st["sector"] = (profs.get(st["symbol"].split(".")[0]) or {}).get("sector")
    # News from newspapers and news sites (keyword rules)
    try:
        news_mod.main(stocks, profs, daily=full_refresh or not os.path.exists(os.path.join(DATA, "news.json")))
    except Exception as e:
        print("news failed:", e)

    # Company event history (announcements, results, dividends) for explaining big moves
    try:
        ce_mod.update(stocks, max_per_run=60 if full_refresh else 35)
        ce_mod.lookup_pending_news(max_queries=25)
    except Exception as e:
        print("company events failed:", e)

    traded = [t for t in trades if t.get("sharevolume")]
    adv = sum(1 for t in traded if (t.get("change") or 0) > 0)
    dec = sum(1 for t in traded if (t.get("change") or 0) < 0)
    turnover = sum(t.get("turnover") or 0 for t in traded)

    a, s = api.aspi() or {}, api.snp() or {}   # a blank reply from cse.lk must not stop the whole update
    dms = api.daily_market_summary() or {}
    anns = ann_mod.update()

    fp, fs = dms.get("equityForeignPurchase") or 0, dms.get("equityForeignSales") or 0
    market = {
        "status": status,
        "asOf": now.isoformat(timespec="minutes"),
        "aspi": {"value": a.get("value"), "change": a.get("change"), "pct": a.get("percentage")},
        "snp": {"value": s.get("value"), "change": s.get("change"), "pct": s.get("percentage")},
        "turnover": turnover, "trades": sum(t.get("tradevolume") or 0 for t in traded),
        "advancers": adv, "decliners": dec, "unchanged": len(traded) - adv - dec,
        "foreign": {"date": bar_date(dms["tradeDate"]) if dms.get("tradeDate") else None,
                    "buy": fp, "sell": fs, "net": fp - fs},
        "valuation": {"per": dms.get("per"), "pbv": dms.get("pbv"), "dy": dms.get("dy")},
        "universe": universe, "listed": len(trades),
    }

    mh = load(os.path.join(DATA, "market_history.json"), [])
    mh = [r for r in mh if r["date"] != today]
    mh.append({"date": today, "aspi": market["aspi"]["value"], "snp": market["snp"]["value"],
               "turnover": turnover, "adv": adv, "dec": dec,
               "foreignNet": market["foreign"]["net"], "foreignDate": market["foreign"]["date"]})
    save(os.path.join(DATA, "market_history.json"), mh[-400:])

    save(os.path.join(DATA, "snapshot.json"), {"market": market, "stocks": stocks, "announcements": anns})
    print(f"Collected {len(stocks)} stocks ({fetched} history downloads), status={status}, at {market['asOf']}")


if __name__ == "__main__":
    main()
