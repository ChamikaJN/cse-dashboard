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


def main():
    res = {}
    for key, (lang, base, paths) in {k: SITES[k] for k in ("dailyft", "dailymirror", "lankadeepa", "tamilmirror")}.items():
        r = {"lang": lang, "base": base, "tries": []}
        # discover <link rel=alternate type=rss> from the homepage
        try:
            st, ct, final, body = get(base)
            html = body.decode("utf-8", "ignore")
            r["home"] = [st, ct[:40], final]
            alt = re.findall(r'<link[^>]+type=["\']application/(?:rss|atom)\+xml["\'][^>]*>', html, re.I)
            hrefs = [re.search(r'href=["\']([^"\']+)', a).group(1) for a in alt if re.search(r'href=["\']([^"\']+)', a)]
            r["discovered"] = hrefs[:5]
            paths = list(dict.fromkeys([h if h.startswith("http") else base + h for h in hrefs] + [base + p for p in paths]))
        except Exception as e:
            r["home"] = ["ERR", str(e)[:120]]
            paths = [base + p for p in paths]
        for url in paths[:7]:
            try:
                st, ct, final, body = get(url)
                f = parse_feed(body)
                links = re.findall(r'href=["\']([^"\']*(?:rss|feed|xml)[^"\']*)["\']', body.decode("utf-8", "ignore"), re.I)[:15] if not f else []
                r["tries"].append({"url": url, "status": st, "ct": ct[:40], "final": final, "feed": f, "links": links})
                if f and f.get("items"):
                    break
            except Exception as e:
                r["tries"].append({"url": url, "err": str(e)[:120]})
        res[key] = r
    for key, url in GNEWS.items():
        try:
            st, ct, final, body = get(url)
            res[key] = {"url": url, "status": st, "feed": parse_feed(body)}
        except Exception as e:
            res[key] = {"url": url, "err": str(e)[:120]}
    os.makedirs("probe", exist_ok=True)
    json.dump(res, open("probe/results.json", "w"), ensure_ascii=False, indent=1)
    ok = [k for k, v in res.items() if any((t.get("feed") or {}).get("items") for t in v.get("tries", [])) or (v.get("feed") or {}).get("items")]
    print(len(ok), "sources with items:", ok)


if __name__ == "__main__":
    main()
