"""Collect business news (English, Sinhala, Tamil), link it to listed companies and tag it.

data/news.json  {"items": [...]}  rolling 21-day cache (committed). Each item:
  id, src, outlet, lang, title, link, ts (ms), date, desc,
  stocks [{code, via, conf}], event, dir (-1/0/1), mat (1-3), macro [{rule,label,mat,effects}],
  cluster (id of the first item telling the same story), outlets [names], market (bool)

Only headlines, links, dates and a short summary are stored - the full article stays on the publisher's site.
"""
import datetime as dt
import email.utils
import hashlib
import html
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(__file__))
import news_rules as rules  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(ROOT, "data", "news.json")
KEEP_DAYS = 21
MAX_AGE_ON_FETCH_DAYS = 4
UA = "Mozilla/5.0 (compatible; cse-dashboard/1.0; +https://github.com/ChamikaJN/cse-dashboard)"
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


def gnews(query, lang):
    hl = {"en": "en-LK", "si": "si", "ta": "ta"}[lang]
    q = urllib.parse.quote_plus(query)
    return f"https://news.google.com/rss/search?q={q}&hl={hl}&gl=LK&ceid=LK:{lang}"


def last_sunday_path():
    d = dt.datetime.now(IST).date()
    d -= dt.timedelta(days=(d.weekday() + 1) % 7)
    return f"https://www.sundaytimes.lk/{d:%y%m%d}/business-times/feed/business_times.xml"


# id, outlet, language, url, weight  (weight: how much we trust it as a business source)
def sources():
    return [
        ("ft_business", "Daily FT", "en", "https://www.ft.lk/rss/business/34", 1.0),
        ("ft_front", "Daily FT", "en", "https://www.ft.lk/rss/front-page/44", 1.0),
        ("ft_sectors", "Daily FT", "en", "https://www.ft.lk/rss/sectors/20", 0.8),
        ("dm_business", "Daily Mirror", "en", "https://www.dailymirror.lk/rss/business/215", 1.0),
        ("dm_business247", "Daily Mirror", "en", "https://www.dailymirror.lk/rss/business_24_7/395", 1.0),
        ("st_business", "Sunday Times", "en", last_sunday_path(), 1.0),
        ("lbo", "Lanka Business Online", "en", "https://www.lankabusinessonline.com/feed/", 1.0),
        ("dailynews", "Daily News", "en", "https://www.dailynews.lk/feed/", 0.8),
        ("island", "The Island", "en", "https://island.lk/feed/", 0.8),
        ("newswire", "Newswire", "en", "https://www.newswire.lk/feed/", 0.8),
        ("g_economynext", "EconomyNext", "en", gnews("site:economynext.com when:2d", "en"), 1.0),
        ("g_adaderana", "Ada Derana", "en", gnews("site:adaderana.lk when:2d", "en"), 0.9),
        ("g_morning", "The Morning", "en", gnews("site:themorning.lk when:2d", "en"), 0.9),
        ("g_newsfirst", "NewsFirst", "en", gnews("site:newsfirst.lk when:2d", "en"), 0.8),
        ("g_cse_en", None, "en", gnews('"Colombo Stock Exchange" OR "CSE" Sri Lanka shares when:2d', "en"), 0.9),
        # Sinhala
        ("lankadeepa_biz", "Lankadeepa", "si", "https://www.lankadeepa.lk/rss/business/9", 1.0),
        ("lankadeepa_latest", "Lankadeepa", "si", "https://www.lankadeepa.lk/rss/latest_news/1", 0.7),
        ("divaina", "Divaina", "si", "https://www.divaina.lk/feed", 0.7),
        ("g_hiru", "Hiru News", "si", gnews("site:hirunews.lk when:2d", "si"), 0.7),
        ("g_share_si", None, "si", gnews("කොටස් වෙළඳපොළ when:3d", "si"), 0.8),
        # Tamil
        ("tm_business", "Tamil Mirror", "ta", "https://www.tamilmirror.lk/rss/business-analysis/145", 0.9),
        ("g_tamilmirror", "Tamil Mirror", "ta", gnews("site:tamilmirror.lk when:2d", "ta"), 0.8),
        ("g_thinakaran", "Thinakaran", "ta", gnews("site:thinakaran.lk when:2d", "ta"), 0.8),
        ("g_share_ta", None, "ta", gnews("பங்குச் சந்தை கொழும்பு when:3d", "ta"), 0.8),
    ]


def company_queries(stocks, profiles):
    """Once a day: a Google News search for each SL20 / watchlist company by name."""
    out = []
    for s in stocks:
        if not (s.get("sl20") or s.get("watch")):
            continue
        name = rules._title(rules._clean_name(s["name"]))
        out.append((f"g_co_{s['symbol']}", None, "en", gnews(f'"{name}" when:3d', "en"), 1.0))
    return list({u: (i, o, l, u, w) for i, o, l, u, w in out}.values())


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/rss+xml, application/xml, text/xml, */*"})
    with urllib.request.urlopen(req, timeout=25) as r:
        return r.read(3_000_000)


def strip_html(s):
    s = re.sub(r"<[^>]+>", " ", html.unescape(s or ""))
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


DATE_FORMATS = ["%A, %d %B %Y %H:%M", "%A, %d %B %Y", "%d %B %Y @ %I:%M %p", "%d %B %Y %H:%M", "%Y-%m-%d %H:%M:%S", "%d %b %Y %H:%M"]


def parse_date(s):
    s = (s or "").strip()
    if not s:
        return None
    try:
        d = email.utils.parsedate_to_datetime(s)
        return d if d.tzinfo else d.replace(tzinfo=IST)
    except (TypeError, ValueError):
        pass
    try:
        d = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=IST)
    except ValueError:
        pass
    s2 = re.sub(r"\s+", " ", s)
    for f in DATE_FORMATS:
        try:
            return dt.datetime.strptime(s2, f).replace(tzinfo=IST)
        except ValueError:
            continue
    return None


def parse_feed(raw, src_id, outlet, lang, weight):
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        # some feeds append stray HTML after the closing tag: cut it off and retry
        end = max(raw.rfind(b"</rss>"), raw.rfind(b"</feed>"))
        if end < 0:
            raise
        root = ET.fromstring(raw[: end + (6 if raw[end:end + 6] == b"</rss>" else 7)])
    out = []
    atom = "{http://www.w3.org/2005/Atom}"
    for it in root.findall(".//item") or root.findall(f".//{atom}entry"):
        title = strip_html(it.findtext("title") or it.findtext(f"{atom}title"))
        link = (it.findtext("link") or "").strip()
        if not link:
            le = it.find(f"{atom}link")
            link = le.get("href") if le is not None else ""
        when = parse_date(it.findtext("pubDate") or it.findtext(f"{atom}updated") or it.findtext(f"{atom}published")
                          or it.findtext("{http://purl.org/dc/elements/1.1/}date"))
        desc = strip_html(it.findtext("description") or it.findtext(f"{atom}summary") or "")
        name = outlet
        se = it.find("source")
        if se is not None and src_id.startswith("g_"):
            name = (se.text or "").strip() or outlet
            # Google News titles end with " - Outlet"
            if name and title.endswith(" - " + name):
                title = title[: -len(name) - 3].strip()
            if desc.startswith(title):
                desc = ""
        if not title or not link:
            continue
        out.append({"src": src_id, "outlet": name or "Web", "lang": lang, "w": weight, "title": title, "link": link,
                    "ts": int(when.timestamp() * 1000) if when else None, "desc": desc[:280]})
    return out


def tag(it, matchers):
    """Apply the keyword rules to one item. Returns False if it has no market angle."""
    text = f"{it['title']}. {it.get('desc', '')}"
    lang = it["lang"]
    hits = rules.find_companies(text, matchers)
    event, d, m = rules.classify(text, lang)
    macro = rules.macro_matches(text, lang)
    market = rules.is_market_news(text, lang)
    if not hits and not macro and not market:
        return False
    if not hits:
        event, d, m = ("Market / economy", 0, 1) if not macro else (macro[0]["label"], 0, macro[0]["mat"])
    it.update({"stocks": [{"code": h["code"], "via": h["via"], "conf": h["conf"]} for h in hits[:6]],
               "event": event, "dir": d, "mat": m, "macro": macro, "market": market})
    it.pop("cluster", None)
    return True


def norm_tokens(t):
    t = re.sub(r"[^\w\s]", " ", t.lower())
    return {w for w in t.split() if len(w) > 2 and w not in {"the", "and", "for", "with", "sri", "lanka", "lankan", "plc", "from", "into", "its", "has", "says"}}


def main(stocks, profiles, daily=False):
    cfg = rules.load_aliases()
    entries, code_syms = rules.build_index(stocks, profiles, cfg)
    matchers = rules.compile_matchers(entries)
    names = {s["symbol"].split(".")[0]: s["name"] for s in stocks}
    try:
        with open(PATH, encoding="utf-8") as f:
            cache = json.load(f).get("items", [])
    except (FileNotFoundError, json.JSONDecodeError):
        cache = []
    cache = [i for i in cache if tag(i, matchers)]   # re-apply current rules to stored news
    known = {i["link"] for i in cache}
    known_titles = {(i["lang"], i["title"].lower()) for i in cache}

    now_ms = time.time() * 1000
    srcs = sources() + (company_queries(stocks, profiles) if daily else [])
    report, new = {}, []
    for sid, outlet, lang, url, w in srcs:
        try:
            items = parse_feed(fetch(url), sid, outlet, lang, w)
            report[sid] = len(items)
        except Exception as e:  # one broken source must not stop the rest
            report[sid] = f"ERR {str(e)[:60]}"
            continue
        finally:
            time.sleep(0.8)
        for it in items:
            if it["link"] in known or (it["lang"], it["title"].lower()) in known_titles:
                continue
            if it["ts"] and now_ms - it["ts"] > MAX_AGE_ON_FETCH_DAYS * 864e5:
                continue
            if it["ts"] is None:
                it["ts"] = int(now_ms)
            if it["ts"] > now_ms + 3600e3:     # bad future dates
                it["ts"] = int(now_ms)
            if not tag(it, matchers):
                continue   # general news with no market angle
            it["id"] = hashlib.sha1(it["link"].encode()).hexdigest()[:12]
            it["date"] = dt.datetime.fromtimestamp(it["ts"] / 1000, IST).strftime("%d %b %Y %H:%M")
            known.add(it["link"])
            known_titles.add((it["lang"], it["title"].lower()))
            new.append(it)

    items = [i for i in cache + new if now_ms - i["ts"] <= KEEP_DAYS * 864e5]
    items.sort(key=lambda i: i["ts"])
    # Same story from several outlets -> one cluster (counts once in scores)
    recent = []
    for it in items:
        toks = norm_tokens(it["title"])
        it.setdefault("cluster", it["id"])
        codes = {s["code"] for s in it["stocks"]}
        for other in recent:
            if it["ts"] - other["ts"] > 72 * 3600e3 or other["lang"] != it["lang"]:
                continue
            otoks = other["_t"]
            jac = len(toks & otoks) / max(1, len(toks | otoks))
            same_story = jac >= 0.55 and (codes & {s["code"] for s in other["stocks"]} or not codes)
            # same company + same kind of event within 2 days = same story told differently
            same_event = codes and codes == {s["code"] for s in other["stocks"]} and it["event"] == other["event"] \
                and it["event"] not in ("Mention", "PR / award") and it["ts"] - other["ts"] <= 48 * 3600e3
            if same_story or same_event:
                it["cluster"] = other["cluster"]
                break
        it["_t"] = toks
        recent.append(it)
    outlets = {}
    for it in items:
        outlets.setdefault(it["cluster"], [])
        if it["outlet"] not in outlets[it["cluster"]]:
            outlets[it["cluster"]].append(it["outlet"])
    for it in items:
        it.pop("_t", None)
        it["outlets"] = outlets[it["cluster"]]

    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    with open(PATH, "w", encoding="utf-8") as f:
        json.dump({"items": items, "sources": report}, f, ensure_ascii=False, separators=(",", ":"))
    by_lang = {}
    for i in new:
        by_lang[i["lang"]] = by_lang.get(i["lang"], 0) + 1
    print(f"News: {len(new)} new relevant items {by_lang}, {len(items)} kept. Sources: {report}")
    return items, {c: names.get(c) for c in code_syms}
