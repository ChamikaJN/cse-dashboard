"""One-off probe: which Sri Lankan news sites publish feeds, and are they reachable from GitHub's servers?
Writes probe/results.json. Run via the 'Probe news sources' workflow."""
import json
import os
import re
import urllib.request
import xml.etree.ElementTree as ET

UA = "Mozilla/5.0 (compatible; cse-dashboard/1.0; +https://github.com/ChamikaJN/cse-dashboard)"

SITES = {
    # English
    "economynext": ("en", "https://economynext.com", ["/feed/", "/rss"]),
    "dailyft": ("en", "https://www.ft.lk", ["/rss", "/feed", "/rss.xml", "/sitemap.xml", "/sitemaps/news.xml"]),
    "dailymirror": ("en", "https://www.dailymirror.lk", ["/rss", "/feed", "/RSS/business-news", "/sitemap.xml"]),
    "sundaytimes": ("en", "https://www.sundaytimes.lk", ["/feed/", "/feed/rss", "/rss"]),
    "adaderana_biz": ("en", "https://bizenglish.adaderana.lk", ["/feed/"]),
    "adaderana_en": ("en", "https://www.adaderana.lk", ["/rss.php", "/rsshotnews.php"]),
    "lbo": ("en", "https://www.lankabusinessonline.com", ["/feed/"]),
    "themorning": ("en", "https://www.themorning.lk", ["/feed", "/rss", "/sitemap.xml"]),
    "dailynews": ("en", "https://www.dailynews.lk", ["/feed/", "/rss"]),
    "island": ("en", "https://island.lk", ["/feed/"]),
    "newsfirst_en": ("en", "https://english.newsfirst.lk", ["/feed", "/rss"]),
    "echelon": ("en", "https://echelon.lk", ["/feed/"]),
    "lbr": ("en", "https://lbr.lk", ["/feed/"]),
    "newswire": ("en", "https://www.newswire.lk", ["/feed/"]),
    "cbsl": ("en", "https://www.cbsl.gov.lk", ["/en/rss.xml", "/rss.xml", "/en/press/press-releases"]),
    # Sinhala
    "lankadeepa": ("si", "https://www.lankadeepa.lk", ["/rss", "/feed", "/sitemap.xml"]),
    "adaderana_si": ("si", "https://sinhala.adaderana.lk", ["/rsshotnews.php", "/rss.php"]),
    "divaina": ("si", "https://divaina.lk", ["/feed/"]),
    "dinamina": ("si", "https://www.dinamina.lk", ["/feed/", "/rss"]),
    "mawbima": ("si", "https://mawbima.lk", ["/feed/"]),
    "newsfirst_si": ("si", "https://sinhala.newsfirst.lk", ["/feed", "/rss"]),
    "hiru_si": ("si", "https://www.hirunews.lk", ["/rss/sinhala.xml", "/rss"]),
    "aruna": ("si", "https://www.aruna.lk", ["/feed/"]),
    # Tamil
    "virakesari": ("ta", "https://www.virakesari.lk", ["/rss", "/feed", "/sitemap.xml"]),
    "adaderana_ta": ("ta", "https://tamil.adaderana.lk", ["/rsshotnews.php", "/rss.php"]),
    "thinakaran": ("ta", "https://www.thinakaran.lk", ["/feed/", "/rss"]),
    "tamilmirror": ("ta", "https://www.tamilmirror.lk", ["/rss", "/feed", "/sitemap.xml"]),
    "newsfirst_ta": ("ta", "https://tamil.newsfirst.lk", ["/feed", "/rss"]),
}
GNEWS = {
    "g_economynext.com": "https://news.google.com/rss/search?q=site:economynext.com+when:2d&hl=en&gl=LK&ceid=LK:en",
    "g_ft.lk": "https://news.google.com/rss/search?q=site:ft.lk+when:2d&hl=en&gl=LK&ceid=LK:en",
    "g_dailymirror.lk": "https://news.google.com/rss/search?q=site:dailymirror.lk+when:2d&hl=en&gl=LK&ceid=LK:en",
    "g_sundaytimes.lk": "https://news.google.com/rss/search?q=site:sundaytimes.lk+when:2d&hl=en&gl=LK&ceid=LK:en",
    "g_adaderana.lk": "https://news.google.com/rss/search?q=site:adaderana.lk+when:2d&hl=en&gl=LK&ceid=LK:en",
    "g_themorning.lk": "https://news.google.com/rss/search?q=site:themorning.lk+when:2d&hl=en&gl=LK&ceid=LK:en",
    "g_newsfirst.lk": "https://news.google.com/rss/search?q=site:newsfirst.lk+when:2d&hl=en&gl=LK&ceid=LK:en",
    "g_echelon.lk": "https://news.google.com/rss/search?q=site:echelon.lk+when:2d&hl=en&gl=LK&ceid=LK:en",
    "g_lankadeepa.lk": "https://news.google.com/rss/search?q=site:lankadeepa.lk+when:2d&hl=si&gl=LK&ceid=LK:si",
    "g_sinhala.adaderana.lk": "https://news.google.com/rss/search?q=site:sinhala.adaderana.lk+when:2d&hl=si&gl=LK&ceid=LK:si",
    "g_dinamina.lk": "https://news.google.com/rss/search?q=site:dinamina.lk+when:2d&hl=si&gl=LK&ceid=LK:si",
    "g_mawbima.lk": "https://news.google.com/rss/search?q=site:mawbima.lk+when:2d&hl=si&gl=LK&ceid=LK:si",
    "g_hirunews.lk": "https://news.google.com/rss/search?q=site:hirunews.lk+when:2d&hl=si&gl=LK&ceid=LK:si",
    "g_divaina.lk": "https://news.google.com/rss/search?q=site:divaina.lk+when:2d&hl=si&gl=LK&ceid=LK:si",
    "g_virakesari.lk": "https://news.google.com/rss/search?q=site:virakesari.lk+when:2d&hl=ta&gl=LK&ceid=LK:ta",
    "g_tamilmirror.lk": "https://news.google.com/rss/search?q=site:tamilmirror.lk+when:2d&hl=ta&gl=LK&ceid=LK:ta",
    "g_thinakaran.lk": "https://news.google.com/rss/search?q=site:thinakaran.lk+when:2d&hl=ta&gl=LK&ceid=LK:ta",
    "g_tamil.adaderana.lk": "https://news.google.com/rss/search?q=site:tamil.adaderana.lk+when:2d&hl=ta&gl=LK&ceid=LK:ta",
    "g_q_jkh": "https://news.google.com/rss/search?q=%22John+Keells%22+when:7d&hl=en-LK&gl=LK&ceid=LK:en",
    "g_q_cse_si": "https://news.google.com/rss/search?q=%E0%B6%9A%E0%B7%9C%E0%B6%A7%E0%B7%83%E0%B7%8A+%E0%B7%80%E0%B7%99%E0%B7%85%E0%B6%B3%E0%B6%B4%E0%B7%9C%E0%B6%BD+when:7d&hl=si&gl=LK&ceid=LK:si",
}


def get(url, limit=600_000):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.status, r.headers.get("Content-Type", ""), r.geturl(), r.read(limit)


def parse_feed(raw):
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        return None
    tag = root.tag.lower()
    items = root.findall(".//item") or root.findall(".//{http://www.w3.org/2005/Atom}entry")
    if items:
        out = []
        for it in items[:4]:
            t = it.findtext("title") or it.findtext("{http://www.w3.org/2005/Atom}title") or ""
            d = it.findtext("pubDate") or it.findtext("{http://www.w3.org/2005/Atom}updated") or ""
            out.append([t.strip()[:120], d.strip()])
        return {"kind": "rss/atom", "items": len(items), "sample": out}
    if "urlset" in tag or "sitemapindex" in tag:
        locs = [e.text for e in root.iter() if e.tag.endswith("loc")][:5]
        titles = [e.text for e in root.iter() if e.tag.endswith("title")][:3]
        return {"kind": "sitemap", "items": sum(1 for e in root.iter() if e.tag.endswith("loc")), "sample": locs, "titles": titles}
    return {"kind": "xml-other", "root": root.tag}


CANDIDATES = [
 "https://www.ft.lk/rss/", "https://www.ft.lk/rss/business/34", "https://www.ft.lk/rss/top-story/26", "https://www.ft.lk/rss/news/3",
 "https://www.ft.lk/rss/financial-services/42", "https://www.ft.lk/rss/front-page/44", "https://www.ft.lk/rss/sectors/20",
 "https://www.dailymirror.lk/rss/business-news/273", "https://www.dailymirror.lk/rss/business/215", "https://www.dailymirror.lk/rss/breaking_news/108",
 "https://www.lankadeepa.lk/rss/business/9", "https://www.lankadeepa.lk/rss/latest_news/1",
 "https://www.tamilmirror.lk/rss/business-analysis/145", "https://www.tamilmirror.lk/rss/news/175",
 "https://www.ada.lk/rss", "https://www.ada.lk/rss/latest_news/1", "https://www.deshaya.lk/rss",
 "https://www.divaina.lk/feed", "https://www.sundaytimes.lk/261206/business-times/feed/business_times.xml",
]
LISTPAGES = ["https://www.ft.lk/rss", "https://www.dailymirror.lk/rss", "https://www.ada.lk/rss", "https://www.tamilmirror.lk/rss"]


def main():
    res = {}
    for u in LISTPAGES:
        try:
            st, ct, final, body = get(u)
            res["list:" + u] = sorted(set(re.findall(r'href=["\']([^"\']*/rss/[^"\']+)["\']', body.decode("utf-8", "ignore"))))[:80]
        except Exception as e:
            res["list:" + u] = str(e)[:100]
    for u in CANDIDATES:
        try:
            st, ct, final, body = get(u)
            res[u] = {"status": st, "ct": ct[:40], "feed": parse_feed(body)}
        except Exception as e:
            res[u] = {"err": str(e)[:100]}
    os.makedirs("probe", exist_ok=True)
    json.dump(res, open("probe/results.json", "w"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
