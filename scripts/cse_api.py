"""Small client for the CSE website's public JSON endpoints (https://www.cse.lk/api/).

These endpoints are unofficial (they power cse.lk itself) and can change without notice.
Every call is polite: one request at a time, a short pause, and retries on failure.
"""
import json
import time
import urllib.parse
import urllib.request

BASE = "https://www.cse.lk/api/"
HEADERS = {
    "User-Agent": "cse-dashboard/1.0 (personal research dashboard; GitHub Actions)",
    "Content-Type": "application/x-www-form-urlencoded",
    "Accept": "application/json",
    "Origin": "https://www.cse.lk",
    "Referer": "https://www.cse.lk/",
}
PAUSE_S = 0.4


class CSEError(RuntimeError):
    pass


def post(endpoint, data=None, retries=3):
    body = urllib.parse.urlencode(data or {}).encode()
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(BASE + endpoint, data=body, headers=HEADERS, method="POST")
            with urllib.request.urlopen(req, timeout=30) as r:
                txt = r.read().decode("utf-8")
            time.sleep(PAUSE_S)
            return json.loads(txt) if txt.strip() else None
        except Exception as e:  # network error, bad JSON, HTTP error
            last = e
            time.sleep(2 * (attempt + 1))
    raise CSEError(f"{endpoint} failed after {retries} tries: {last}")


# ---- typed helpers -------------------------------------------------------

def trade_summary():
    """Every listed stock today: id, symbol, name, price, previousClose, high, low,
    open, sharevolume, turnover, crossingVolume, marketCap, percentageChange ..."""
    return post("tradeSummary").get("reqTradeSummery", [])


def sl20_constituents():
    return post("spsl").get("reqSNPIndices", [])


def daily_history(stock_id):
    """~1 year of daily bars. Fields: t (ms, UTC midnight of the trade date in IST terms),
    p (close), h (high), l (low), q (share volume)."""
    return post("companyChartDataByStock", {"stockId": stock_id, "period": 5}).get("chartData", [])


def aspi():
    return post("aspiData")


def snp():
    return post("snpData")


def market_status():
    return (post("marketStatus") or {}).get("status", "Unknown")


def daily_market_summary():
    d = post("dailyMarketSummery") or []
    # shape: [[{...latest day...}], ...]
    while isinstance(d, list) and d and isinstance(d[0], list):
        d = d[0]
    return d[0] if isinstance(d, list) and d else (d or {})


def all_sectors():
    return post("allSectors") or []


def detailed_trades():
    """Today's trades for the WHOLE market, grouped by stock and price level:
    symbol, price, qty (shares), trades (number of trades at that price).
    Unlike tradeSummary.sharevolume, this INCLUDES negotiated crossings."""
    return (post("detailedTrades") or {}).get("reqDetailTrades", [])


def announcements():
    """Latest ~100 company disclosures (whole market). Has announcementId, company, category, date."""
    return (post("approvedAnnouncement") or {}).get("approvedAnnouncements", [])


def announcement_detail(announcement_id):
    """Full notice: reqBaseAnnouncement (dType, remarks, symbol e.g. 'VLL', type-specific fields)
    and reqAnnouncementDocs (PDFs: baseUrl + fileUrl)."""
    return post("getAnnouncementById", {"announcementId": announcement_id}) or {}


def financial_reports():
    """Latest interim/annual reports: name, symbol (short, e.g. 'EXT'), fileText, path (PDF on cdn.cse.lk)."""
    return (post("getFinancialAnnouncement") or {}).get("reqFinancialAnnouncemnets", [])
