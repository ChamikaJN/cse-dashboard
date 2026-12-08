"""Offline test: runs collect -> analyze -> alerts against a recorded CSE snapshot (08 Dec 2026),
without touching the internet. JKH.N0000 uses its real 1-year history; other stocks get a
simulated history that ends at their real price. Usage:  python tests/offline_run.py
"""
import datetime as dt
import json
import math
import os
import random
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import cse_api  # noqa: E402

# symbol: (id, name, price, prevClose, high, low, volume, turnover, mcap)
T = {
 "AEL.N0000": (2065, "ACCESS ENGINEERING PLC", 82.5, 82.6, 83, 81.9, 87172, 7167461.7, 8.26e10),
 "ACL.N0000": (472, "ACL CABLES PLC", 95.9, 96.4, 96.9, 95.9, 31944, 3069968.6, 6.93e10),
 "CFIN.N0000": (447, "CENTRAL FINANCE COMPANY PLC", 212, 210.5, 212.75, 209, 148472, 31248060.25, 4.79e10),
 "CIC.N0000": (162, "C I C HOLDINGS PLC", 27.4, 27.9, 28, 27.3, 131151, 3615930.2, 4.07e10),
 "CIC.X0000": (328, "C I C HOLDINGS PLC", 23.5, 23.5, 23.9, 23.4, 308508, 7250308.3, 1.03e10),
 "COMB.N0000": (208, "COMMERCIAL BANK OF CEYLON PLC", 210, 210, 210.75, 209, 37430, 7845138, 3.27e11),
 "COMB.X0000": (396, "COMMERCIAL BANK OF CEYLON PLC", 188, 189, 190, 188, 9877, 1867592.5, 1.84e10),
 "DFCC.N0000": (239, "DFCC BANK PLC", 128, 127.25, 129, 127.5, 10703, 1374054, 5.74e10),
 "DIAL.N0000": (471, "DIALOG AXIATA PLC", 46.6, 46.5, 47, 46.5, 155982, 7287558.4, 4.28e11),
 "HNB.N0000": (172, "HATTON NATIONAL BANK PLC", 400, 399.25, 401, 399, 39669, 15861554.5, 1.84e11),
 "HNB.X0000": (340, "HATTON NATIONAL BANK PLC", 342, 342.75, 345, 341.25, 22000, 7522147.75, 4.01e10),
 "HAYL.N0000": (175, "HAYLEYS PLC", 229.75, 229.5, 230.5, 229, 8848, 2032404.5, 1.82e11),
 "HHL.N0000": (325, "HEMAS HOLDINGS PLC", 31.6, 31.7, 31.8, 31.5, 81500, 2576927.7, 9.50e10),
 "JKH.N0000": (297, "JOHN KEELLS HOLDINGS PLC", 18.8, 18.7, 18.8, 18.5, 1850398, 34494352.5, 3.32e11),
 "LIOC.N0000": (553, "LANKA IOC PLC", 126, 125.75, 126.5, 125.75, 5032, 635050.25, 6.70e10),
 "LOLC.N0000": (410, "L O L C HOLDINGS PLC", 412.5, 415, 418, 406, 1711, 700852.5, 1.97e11),
 "MELS.N0000": (3695, "MELSTACORP PLC", 190, 189, 192, 189, 1205, 228966.75, 2.20e11),
 "NDB.N0000": (77, "NATIONAL DEVELOPMENT BANK PLC", 110, 111, 111.5, 109, 135039, 14862331, 4.80e10),
 "NTB.N0000": (9, "NATIONS TRUST BANK PLC", 304, 303.5, 307.5, 303, 2533, 771076.25, 8.76e10),
 "SAMP.N0000": (266, "SAMPATH BANK PLC", 149, 148.5, 149.5, 148.5, 170749, 25415108.75, 1.74e11),
 "SINS.N0000": (512, "SINGER (SRI LANKA) PLC", 71.5, 72, 72.8, 71.4, 19598, 1410259.1, 8.41e10),
 "SUN.N0000": (238, "SUNSHINE HOLDINGS PLC", 29.2, 29.1, 29.5, 29.1, 82611, 2411266.5, 5.73e10),
 "VONE.N0000": (1848, "VALLIBEL ONE PLC", 87.9, 87.9, 88.9, 87.7, 5176, 456255.2, 1.00e11),
}
SL20 = [s for s in T]  # the recorded SL20 list (20 constituents incl. .X shares) + overlap with watchlist

JKH_P = "21,20.9,21,21.2,21.1,21.1,21,21.2,21.1,20.9,21,21,21.1,20.9,21.1,21.7,21.5,21.6,22.1,22.4,22.8,22.9,22.4,22.5,22.3,22.3,22,22,22,22,22.1,22.6,22.9,22.7,22.7,22.5,22.4,22.7,22.7,22.2,22.4,22.5,22.3,22.1,22.3,22.4,22.6,22.8,22.7,22.6,22.1,22.3,22.8,22.1,21.1,21.1,21.6,21,20.1,20.6,20.6,20.1,20,19,18.9,18.7,18,18.3,18.1,18.7,19.4,19.1,18.4,18,18.4,18.5,18.6,18.5,19.7,19.5,20.1,20.1,20.4,20.4,20.4,20.3,20.2,20.1,20.2,20.3,20.5,20.6,20.4,20.4,20.3,20.5,20.8,20.6,20.6,20.6,20.5,20.7,20.7,20.3,20.3,19.8,19.8,20,20.3,20.1,20.1,20.2,20,20,20.1,20,20,19.8,19.7,19.8,19.7,20,20.5,20.5,20.4,20.4,20.4,20.2,20.2,20.2,20.5,20.4,20.2,20.3,20.3,20.2,20.1,20,20,19.9,20,19.9,19.8,19.9,20,19.9,19.7,19.8,19.6,19.6,19.6,19.8,19.9,19.9,19.9,19.9,19.9,20,20,20.1,20,19.9,20,20,20,20,19.9,19.9,19.8,19.8,19.9,19.8,19.8,19.9,19.5,19.5,19.5,19.6,19.5,19.5,19.5,19.4,19.3,19.3,19.3,19.1,19.2,19.1,19.1,19,19.1,19,19,18.9,18.9,18.7,18.7,18.6,18.4,18.5,18.4,18.3,18.4,18.5,18.1,17.9,17.9,18,17.7,17.8,17.6,17.6,17.6,17.7,17.9,17.8,18.1,18.2,17.7,17.8,18.2,18.8,18.7,19.2,19.7,19.7,19.7,19.4,19,19,18.7,18.9,18.7,18.4,18.5,18.5,18.6,18,18.2,18.2,18.4,18.6,18.7"
JKH_G = "11131111311231123121311231111311113121311113111131111411131111311113111131241111511311113111411113111131111311231111311113111131111411131111311113111131213111131111311113133111131111311113111131111311113111131111311113111131111311113211311113"
D0 = 20431  # days since epoch of the first bar


def dates():
    d, out = D0, [D0]
    for g in JKH_G:
        d += int(g)
        out.append(d)
    return out


def bars_for(sym):
    ds = dates()
    if sym == "JKH.N0000":
        ps = [float(x) for x in JKH_P.split(",")]
        rnd = random.Random(1)
        qs = [int(5e6 * math.exp(rnd.gauss(0, .8))) for _ in ps]
    else:
        info = T[sym]
        rnd = random.Random(sym)
        n, vol = len(ds), rnd.uniform(.012, .022)
        drift = rnd.uniform(-.0012, .0016)
        walk = [0.0]
        for _ in range(n - 1):
            walk.append(walk[-1] + drift + rnd.gauss(0, vol))
        shift = math.log(info[3]) - walk[-1]           # end at the real previous close
        ps = [round(math.exp(w + shift), 2) for w in walk]
        base = max(info[6], 1000)
        qs = [int(base * math.exp(rnd.gauss(0, .7))) for _ in ps]
    return [{"t": d * 86400000 - 19800000,  # IST midnight of the trade date, like CSE
             "p": p, "h": p * 1.01, "l": p * .99, "q": q} for d, p, q in zip(ds, ps, qs)]


def fake_api():
    now = dt.datetime(2026, 12, 8, 14, 15, tzinfo=dt.timezone(dt.timedelta(hours=5, minutes=30)))
    lt = int(now.timestamp() * 1000)
    trades = [{"id": v[0], "name": v[1], "symbol": k, "price": v[2], "previousClose": v[3],
               "change": round(v[2] - v[3], 2), "percentageChange": (v[2] / v[3] - 1) * 100,
               "high": v[4], "low": v[5], "open": v[3], "sharevolume": v[6], "turnover": v[7],
               "tradevolume": 100, "marketCap": v[8], "crossingVolume": v[6], "lastTradedTime": lt}
              for k, v in T.items()]
    ids = {v[0]: k for k, v in T.items()}
    cse_api.market_status = lambda: "Regular Trading"
    cse_api.trade_summary = lambda: trades
    cse_api.sl20_constituents = lambda: [{"id": T[s][0], "symbol": s, "name": T[s][1]} for s in SL20]
    cse_api.daily_history = lambda i: bars_for(ids[i])
    cse_api.aspi = lambda: {"value": 20964.31, "change": -62.8, "percentage": -0.2987}
    cse_api.snp = lambda: {"value": 6032.4, "change": 5.98, "percentage": 0.0992}
    cse_api.daily_market_summary = lambda: {"tradeDate": 1796581800000, "equityForeignPurchase": 21922052,
                                            "equityForeignSales": 63649016, "per": 10.9, "pbv": 1.3, "dy": 3.2}
    sec = [("Energy", -0.30), ("Materials", -0.39), ("Capital Goods", 0.17), ("Commercial & Professional Services", -2.85),
           ("Transportation", -0.94), ("Automobiles & Components", 0.99), ("Consumer Durables & Apparel", -0.48),
           ("Consumer Services", -0.54), ("Retailing", -0.61), ("Food & Staples Retailing", 2.50),
           ("Food, Beverage & Tobacco", -0.20), ("Household & Personal Products", -0.27),
           ("Health Care Equipment & Services", -0.42), ("Banks", -0.28), ("Diversified Financials", 0.05),
           ("Insurance", 0.46), ("Software & Services", -4.14), ("Telecommunication Services", 0.06),
           ("Utilities", 0.58), ("Real Estate Management&Development", 0.25),
           ("ALL SHARE PRICE INDEX", -0.29), ("S&P SL20", 0.07)]
    cse_api.all_sectors = lambda: [{"name": n, "percentage": p, "indexValue": 1000} for n, p in sec]
    # Detailed trades: normal levels for everyone, plus test cases:
    #   JKH  - a 5,000,000-share crossing (in detail but not in tradeSummary volume)
    #   HAYL - one 6,000-share block trade (68% of on-screen volume)
    #   SAMP - 4x volume spike spread over many trades
    detail = []
    for k, v in T.items():
        vol = v[6] * (4 if k == "SAMP.N0000" else 1)
        if k == "HAYL.N0000":
            detail += [{"symbol": k, "price": 230.0, "qty": 6000, "trades": 1}, {"symbol": k, "price": 229.75, "qty": vol - 6000, "trades": 60}]
        else:
            detail.append({"symbol": k, "price": v[2], "qty": vol, "trades": 80})
    detail.append({"symbol": "JKH.N0000", "price": 18.75, "qty": 5_000_000, "trades": 1})
    for t in trades:
        if t["symbol"] == "SAMP.N0000":
            t["sharevolume"] *= 4; t["turnover"] *= 4
    cse_api.detailed_trades = lambda: detail
    created = int(now.timestamp() * 1000) - 3600_000
    cse_api.announcements = lambda: [
        {"announcementId": 40405, "company": "SAMPATH BANK PLC", "announcementCategory": "EXTRAORDINARY GENERAL MEETING (INITIAL)", "dateOfAnnouncement": "08 Dec 2026", "createdDate": created},
        {"announcementId": 40370, "company": "COMMERCIAL BANK OF CEYLON PLC", "announcementCategory": "CASH DIVIDEND", "dateOfAnnouncement": "05 Dec 2026", "createdDate": created - 3 * 864e5, "xd": "15 Dec 2026", "paymentDate": "24 Dec 2026"},
        {"announcementId": 40401, "company": "JOHN KEELLS HOLDINGS PLC", "announcementCategory": "DEALINGS BY DIRECTORS", "dateOfAnnouncement": "08 Dec 2026", "createdDate": created},
        {"announcementId": 40399, "company": "VIDULLANKA PLC", "announcementCategory": "DEALINGS BY DIRECTORS", "dateOfAnnouncement": "08 Dec 2026", "createdDate": created},
    ]
    details = {
        40405: {"reqBaseAnnouncement": {"symbol": "SAMP", "remarks": None, "dType": "EGM", "dateOfMeeting": "30 Dec 2026", "venue": "Sampath Centre, Colombo 02"},
                "reqAnnouncementDocs": [{"fileUrl": "cmt/announcement_portal_prod/SAMP EGM notice.pdf", "baseUrl": "https://cdn.cse.lk/", "fileOriginalName": "SAMP EGM notice.pdf"}]},
        40370: {"reqBaseAnnouncement": {"symbol": "COMB", "remarks": "First interim dividend", "dps": 4.5, "xd": "15 Dec 2026", "paymentDate": "24 Dec 2026"},
                "reqAnnouncementDocs": [{"fileUrl": "cmt/announcement_portal_prod/COMB dividend.pdf", "baseUrl": "https://cdn.cse.lk/"}]},
        40401: {"reqBaseAnnouncement": {"symbol": "JKH", "remarks": "Mr. A. Director - Purchase - Voting Shares", "dircetorsName": "Mr. A. Director",
                                        "natureOfDir": "Executive Director", "accTypeOwnAcc": True,
                                        "directorTransactions": [{"dirId": 1, "transType": "Purchase", "transactionDate": "07 Dec 2026", "quantity": 250000.0, "price": 18.7}]},
                "reqAnnouncementDocs": [{"fileUrl": "cmt/announcement_portal_prod/JKH dealing.pdf", "baseUrl": "https://cdn.cse.lk/"}]},
        40399: {"reqBaseAnnouncement": {"symbol": "VLL", "remarks": "Not tracked"}, "reqAnnouncementDocs": []},
    }
    cse_api.announcement_detail = lambda i: details.get(int(i), {})
    cse_api.financial_reports = lambda: [{"id": 54009, "name": "HEMAS HOLDINGS PLC", "symbol": "HHL", "fileText": "Interim Financial Statements - Q2 2026/27",
                                          "path": "cmt/upload_report_file/325_1796613452277.pdf", "uploadedDate": "07 Dec 2026 08:47:32 AM"}]
    # --- news feeds (one English, one Sinhala, one Tamil, one Google News) ---
    import email.utils as eu
    def rss(items, gn=False):
        out = "".join(f"<item><title>{t}{' - ' + src if gn else ''}</title><link>https://example.lk/{abs(hash(t))}</link><pubDate>{eu.format_datetime(now - dt.timedelta(hours=h))}</pubDate><description>{d}</description>{'<source url=\"https://x\">' + src + '</source>' if gn else ''}</item>"
                      for t, d, h, src in items)
        return f"<?xml version='1.0' encoding='UTF-8'?><rss><channel>{out}</channel></rss>".encode()
    feeds = {
        "ft.lk/rss/business": rss([("Sampath Bank seeks shareholder approval for rights issue", "Sampath plans to raise Rs 10bn.", 3, ""),
                                   ("Commercial Bank net profit up 32% in nine months", "ComBank posts strong results.", 20, ""),
                                   ("John Keells Consumer Foods wins 34 accolades", "", 30, ""),
                                   ("Fitch downgrades LOLC Holdings to A-(lka)", "Rating action on LOLC.", 5, "")]),
        "dailymirror.lk/rss/business/215": rss([("Central Bank cuts policy rates by 50 basis points", "Monetary Board eases policy.", 6, ""),
                                                ("Hayleys to expand supermarket chain across island", "", 8, ""),
                                                ("Tourist arrivals cross 2 million, a record", "", 26, "")]),
        "lankadeepa.lk/rss/business": rss([("හැටන් නැෂනල් බැංකුවේ ලාභය සියයට 30කින් ඉහළට", "", 4, ""),
                                           ("රුපියල ඩොලරයට සාපේක්ෂව අවප්‍රමාණය වේ", "", 9, "")]),
        "tamilmirror.lk/rss/business": rss([("டயலொக் நிறுவனத்தின் இலாபம் அதிகரிப்பு", "", 2, "")]),
        "site%3Aeconomynext.com": rss([("Sri Lanka's Commercial Bank net profit up 32% in nine months", "", 19, "EconomyNext"),
                                       ("Sampath Bank to raise capital via rights issue", "", 4, "EconomyNext")], gn=True),
    }
    import news as news_mod
    def fake_fetch(url):
        for k, v in feeds.items():
            if k in url:
                return v
        return rss([])
    news_mod.fetch = fake_fetch
    news_mod.time.sleep = lambda s: None
    sectors = {"COMB": "Banks", "SAMP": "Banks", "HNB": "Banks", "NDB": "Banks", "SEYB": "Banks", "DFCC": "Banks", "NTB": "Banks",
               "HAYL": "Capital Goods", "JKH": "Capital Goods", "DIAL": "Telecommunication Services", "LOLC": "Diversified Financials", "CFIN": "Diversified Financials"}
    cse_api.post = lambda ep, data=None: {"reqComSumInfo": [{"name": "X", "sector": sectors.get(data["symbol"].split(".")[0], "Capital Goods"), "web": None}],
                                          "topPosts": [{"firstName": "M.", "lastName": "Pandithage", "designationOther": "Chairman"}] if data["symbol"].startswith("HAYL") else []}

    import collect, announcements as am
    am.dt = dt
    collect.dt = type("D", (), {"datetime": type("X", (dt.datetime,), {"now": staticmethod(lambda tz=None: now)}),
                                "timezone": dt.timezone, "timedelta": dt.timedelta})
    return collect


if __name__ == "__main__":
    shutil.rmtree(os.path.join(ROOT, "data"), ignore_errors=True)
    os.environ["FULL_REFRESH"] = "1"
    collect = fake_api()
    collect.main()
    import analyze
    analyze.main()
    import alerts
    alerts.main()
    lat = json.load(open(os.path.join(ROOT, "data", "latest.json")))
    for s in lat["stocks"]:
        print(f"{s['symbol']:<11} {s['price']:>7}  " + "  ".join(
            f"{k[0].upper()}:{(v['score'] or 0):5.1f} {v['label']:<15}" for k, v in s["styles"].items()))
