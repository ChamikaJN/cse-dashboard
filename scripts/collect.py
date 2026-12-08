"""Step 1: pull the latest data from cse.lk and store it under data/.

  data/snapshot.json          today's market + every tracked stock (overwritten each run)
  data/history/<SYMBOL>.json  daily bars, merged run after run so history keeps growing
  data/market_history.json    one row per trading day: ASPI, S&P SL20, foreign flow, breadth
"""
import datetime as dt
import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import cse_api as api  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
HIST = os.path.join(DATA, "history")
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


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
    for c in chart:
        if c.get("p") is None or c.get("t") is None:
            continue
        d = bar_date(c["t"])
        bars[d] = [d, c["p"], c.get("h") or c["p"], c.get("l") or c["p"], c.get("q") or 0, 0]
    if today_bar:
        # today's bar: [date, close, high, low, volume, crossingVolume]
        bars[today_bar[0]] = today_bar
    h["id"] = stock_id
    h["bars"] = [bars[k] for k in sorted(bars)]
    save(path, h)
    return len(h["bars"])


def main():
    cfg = load(os.path.join(ROOT, "config.json"), {})
    now = dt.datetime.now(IST)
    today = now.strftime("%Y-%m-%d")

    status = api.market_status()
    trades = api.trade_summary()
    by_symbol = {t["symbol"]: t for t in trades}
    sl20 = api.sl20_constituents()
    sl20_syms = [s["symbol"] for s in sl20]
    watch = [w["symbol"].upper() for w in cfg.get("watchlist", [])]

    tracked = list(dict.fromkeys(sl20_syms + watch))
    missing = [s for s in tracked if s not in by_symbol]
    if missing:
        print("WARNING: not found on CSE (check spelling, e.g. JKH.N0000):", ", ".join(missing))
    tracked = [s for s in tracked if s in by_symbol]

    # A stock traded today only if it has volume; lastTradedTime tells us the day.
    stocks = []
    for sym in tracked:
        t = by_symbol[sym]
        traded_today = bool(t.get("sharevolume")) and t.get("lastTradedTime") and \
            dt.datetime.fromtimestamp(t["lastTradedTime"] / 1000, IST).strftime("%Y-%m-%d") == today
        today_bar = None
        if traded_today and t.get("price"):
            today_bar = [today, t["price"], t.get("high") or t["price"], t.get("low") or t["price"],
                         t.get("sharevolume") or 0, t.get("crossingVolume") or 0]
        try:
            chart = api.daily_history(t["id"])
        except api.CSEError as e:
            print("history failed for", sym, e)
            chart = []
        n = merge_history(sym, t["id"], chart, today_bar)
        stocks.append({
            "symbol": sym, "id": t["id"], "name": t.get("name", sym),
            "price": t.get("price"), "previousClose": t.get("previousClose"),
            "change": t.get("change"), "pct": t.get("percentageChange"),
            "open": t.get("open"), "high": t.get("high"), "low": t.get("low"),
            "volume": t.get("sharevolume") or 0, "crossingVolume": t.get("crossingVolume") or 0,
            "turnover": t.get("turnover") or 0, "marketCap": t.get("marketCap"),
            "tradedToday": bool(traded_today), "sl20": sym in sl20_syms, "watch": sym in watch,
            "bars": n,
        })

    # Market breadth from every listed stock, not just the tracked ones.
    traded = [t for t in trades if t.get("sharevolume")]
    adv = sum(1 for t in traded if (t.get("change") or 0) > 0)
    dec = sum(1 for t in traded if (t.get("change") or 0) < 0)
    turnover = sum(t.get("turnover") or 0 for t in traded)

    a, s = api.aspi(), api.snp()
    dms = api.daily_market_summary()
    try:
        sectors = api.all_sectors()
    except api.CSEError:
        sectors = []
    try:
        anns = api.announcements()
    except api.CSEError:
        anns = []

    fp, fs = dms.get("equityForeignPurchase") or 0, dms.get("equityForeignSales") or 0
    market = {
        "status": status,
        "asOf": now.isoformat(timespec="minutes"),
        "aspi": {"value": a.get("value"), "change": a.get("change"), "pct": a.get("percentage")},
        "snp": {"value": s.get("value"), "change": s.get("change"), "pct": s.get("percentage")},
        "turnover": turnover, "trades": sum(t.get("tradevolume") or 0 for t in traded),
        "advancers": adv, "decliners": dec, "unchanged": len(traded) - adv - dec,
        # Foreign flow is published for the last *completed* day.
        "foreign": {"date": bar_date(dms["tradeDate"]) if dms.get("tradeDate") else None,
                    "buy": fp, "sell": fs, "net": fp - fs},
        "valuation": {"per": dms.get("per"), "pbv": dms.get("pbv"), "dy": dms.get("dy")},
    }

    mh = load(os.path.join(DATA, "market_history.json"), [])
    mh = [r for r in mh if r["date"] != today]
    mh.append({"date": today, "aspi": market["aspi"]["value"], "snp": market["snp"]["value"],
               "turnover": turnover, "adv": adv, "dec": dec,
               "foreignNet": market["foreign"]["net"], "foreignDate": market["foreign"]["date"]})
    save(os.path.join(DATA, "market_history.json"), mh[-400:])

    save(os.path.join(DATA, "snapshot.json"), {
        "market": market, "stocks": stocks, "sectors": sectors,
        "announcements": anns[:200],
    })
    print(f"Collected {len(stocks)} stocks, status={status}, at {market['asOf']}")


if __name__ == "__main__":
    main()
