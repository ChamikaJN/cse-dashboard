"""Keyword rules for news: which companies an article mentions, what kind of event it is,
whether it reads positive or negative, how material it is, and which sectors macro news affects.

Everything here is plain pattern matching (no AI). English, Sinhala and Tamil are supported.
Edit config/aliases.json to add company names; edit the RULES below to tune events.
"""
import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# ---------------------------------------------------------------- company names

TAIL = {"PLC", "HOLDINGS", "COMPANY", "CORPORATION", "LIMITED", "GROUP", "(CEYLON)", "(LANKA)", "(SRI", "LANKA)",
        "OF", "CEYLON", "(1938)", "(CWE)"}
COMMON_SURNAMES = {"perera", "fernando", "silva", "de silva", "jayawardena", "wickramasinghe", "wickremesinghe",
                   "gunawardena", "gunawardana", "senanayake", "rajapaksa", "bandara", "dissanayake", "kumara",
                   "herath", "wijesinghe", "jayasinghe", "ratnayake", "rathnayake", "karunaratne", "peiris", "pieris",
                   "mendis", "cooray", "wijeratne", "abeysekera", "amarasinghe", "weerasinghe", "samarasinghe",
                   "jayasuriya", "gunasekera", "gunasekara", "de alwis", "de mel", "fonseka", "wijesekera", "kumar"}
SINGLE_WORD_BLOCK = {"Singer", "Lion", "Odel", "Swisstek", "Prime", "Union", "Lankem"}


KEEP_UPPER = set()


def _title(s):
    return " ".join(w if ((len(w) <= 3 and w.isupper() and w.isalpha() and w not in ("AND", "THE", "OF")) or w in KEEP_UPPER) else w.capitalize()
                    for w in s.split())


def _clean_name(name):
    n = re.sub(r"\(.?Units.?\)", "", name or "", flags=re.I)
    n = re.sub(r"\bPLC\.?\s*$", "", n.strip(), flags=re.I).strip(" .")
    return re.sub(r"\s+", " ", n)


def build_index(stocks, profiles, cfg):
    """Returns (entries, code_symbols). Each entry: dict(text, lang, codes, kind, conf)."""
    block = {b.lower() for b in cfg.get("block", [])}
    code_syms = {}
    for s in stocks:
        code_syms.setdefault(s["symbol"].split(".")[0], []).append(s["symbol"])
    entries, seen = [], set()

    def add(text, lang, codes, kind, conf=1.0):
        text = text.strip()
        key = (text.lower() if lang == "en" else text, tuple(sorted(codes)))
        if not text or key in seen or text.lower() in block:
            return
        seen.add(key)
        entries.append({"text": text, "lang": lang, "codes": list(codes), "kind": kind, "conf": conf})

    names = {}
    for s in stocks:
        code = s["symbol"].split(".")[0]
        KEEP_UPPER.add(code)
        names.setdefault(code, re.sub(r"\bL O L C\b", "LOLC", _clean_name(s["name"])))
    for code, raw in names.items():
        full = _title(raw)
        if len(full.split()) >= 2 or (len(full) >= 6 and full not in SINGLE_WORD_BLOCK):
            add(full, "en", [code], "name")
        words = raw.upper().split()
        while len(words) > 1 and words[-1] in TAIL:
            words.pop()
        short = _title(" ".join(words))
        if short != full and (len(words) >= 2 or (len(short) >= 5 and short not in SINGLE_WORD_BLOCK)):
            add(short, "en", [code], "name")

    # (Chairman/CEO surnames were tried but gave too many false matches with keyword rules.)

    for code, a in (cfg.get("aliases") or {}).items():
        codes = a.get("codes") or [code]
        for lang in ("en", "si", "ta"):
            for t in a.get(lang, []):
                add(t, lang, codes, "alias")
    # keep only codes that are actually listed
    entries = [dict(e, codes=[c for c in e["codes"] if c in code_syms]) for e in entries]
    return [e for e in entries if e["codes"]], code_syms


def compile_matchers(entries):
    def alt(items):
        items = sorted(items, key=lambda e: -len(e["text"]))
        return items, "|".join(f"(?P<g{i}>{re.escape(e['text'])})" for i, e in enumerate(items))

    en_multi = [e for e in entries if e["lang"] == "en" and (" " in e["text"] or "-" in e["text"]) and not e["text"].isupper()]
    en_exact = [e for e in entries if e["lang"] == "en" and e not in en_multi]   # single words / codes: case-sensitive
    local = [e for e in entries if e["lang"] in ("si", "ta")]
    out = []
    for items, flags, bounded in ((en_multi, re.I, True), (en_exact, 0, True), (local, 0, False)):
        if not items:
            continue
        items, pattern = alt(items)
        if bounded:
            pattern = rf"(?<![\w&])(?:{pattern})(?![\w&])"
        out.append((items, re.compile(pattern, flags)))
    return out


def find_companies(text, matchers):
    spans = []
    for items, rx in matchers:
        for m in rx.finditer(text):
            idx = int(m.lastgroup[1:])
            spans.append((m.start(), m.end(), items[idx]))
    # longest match wins where names overlap (e.g. "Hayleys Leisure" beats "Hayleys")
    spans.sort(key=lambda s: (-(s[1] - s[0]), s[0]))
    taken, hits = [], {}
    for a, b, e in spans:
        if any(a < y and x < b for x, y in taken):
            continue
        taken.append((a, b))
        for c in e["codes"]:
            h = hits.setdefault(c, {"code": c, "via": e["text"], "conf": e["conf"], "n": 0})
            h["n"] += 1
            if e["conf"] > h["conf"]:
                h.update(via=e["text"], conf=e["conf"])
    return list(hits.values())


# ---------------------------------------------------------------- company events

def R(en=None, si=None, ta=None):
    return {k: re.compile(v, re.I) for k, v in (("en", en), ("si", si), ("ta", ta)) if v}


# (event, direction, materiality 3=high 2=medium 1=low, patterns)  - first match wins
EVENTS = [
    ("Market report", 0, 1, R(r"(\b(stocks?|indices|index|bourse|ASPI|S&P SL20|market)\b.{0,25}\b(close[sd]?|open(s|ed)?|end(s|ed)?|trend\w*|edg\w*|gain\w*|fall\w*|fell|ris(e|es|ing)|rose|up|down|higher|lower|flat|in (red|green))\b|turnover (crosses|tops|exceeds|at)|market (wrap|watch|review|summary))",
                              r"(කොටස් වෙළඳපොළ|දර්ශක).{0,30}(ඉහළ|පහළ|වැසුණු|ආරම්භ)", r"(பங்குச் சந்தை|சுட்டெண்).{0,30}(உயர்|வீழ்ச்சி|நிறைவ)")),
    ("Delisting", -1, 3, R(r"\bdelist", r"ලැයිස්තුවෙන් ඉවත්", r"பட்டியலிலிருந்து நீக்க")),
    ("Fraud / legal", -1, 3, R(r"\b(fraud|scam|misappropriat|lawsuit|sued\b|indict|charged with|arrest|money laundering|CID probe|forensic audit)",
                               r"(වංචා|අල්ලස්|අත්අඩංගුවට|නඩු)", r"(மோசடி|கைது|வழக்கு)")),
    ("Probe / penalty", -1, 2, R(r"\b(probe|investigat|penalt|fined\b|fine of|violat|non-complian|show cause)", r"(විමර්ශන|දඩ)", r"(விசாரணை|அபராத)")),
    ("Trading halt", -1, 2, R(r"(trading (halt|suspen)|suspend(ed|s)? trading|halted)(?!.*lifted)", r"ගනුදෙනු අත්හිටුව", r"வர்த்தகம் இடைநிறுத்த")),
    ("Rating upgrade", 1, 3, R(r"(upgrad\w* .{0,30}rating|rating.{0,40}(upgrad|raised)|outlook.{0,20}(to )?positive)", r"ශ්‍රේණිගත.{0,30}ඉහළ", r"தரமதிப்பீடு.{0,30}உயர்")),
    ("Rating downgrade", -1, 3, R(r"(downgrad|rating watch negative|negative outlook|outlook.{0,20}(to )?negative)", r"ශ්‍රේණිගත.{0,30}පහළ", r"தரமதிப்பீடு.{0,30}குறை")),
    ("Stake sale", 0, 2, R(r"((sells?|sold|divest\w*|dispos\w*|offload\w*).{0,30}(stake|shares|subsidiary|business)|\b(sells?|sold|divests?)\b.{0,12}\d+(\.\d+)?\s?%)", r"කොටස් විකුණ", r"பங்குகளை விற்")),
    ("Takeover / stake buy", 1, 3, R(r"(mandatory offer|takeover|tender offer|acquir(e|es|ed|ing|ition)|\bbuys?\b.{0,40}\bfor (Rs|LKR|USD|US\$|\$)|buys? .{0,25}stake|stake (purchase|acquisition)|controlling stake|stake in)",
                                     r"(අත්පත් කර|කොටස් මිලදී)", r"(கையகப்படுத்த|பங்குகளை கொள்வனவு)")),
    ("Results ▲", 1, 3, R(r"((net |pre-tax |after-tax |operating )?(profit|earnings|PAT|net income|revenue|turnover)s?.{0,40}\b(up|rise|rose|rises|grew|grow|jump\w*|surg\w*|soar\w*|record|increase\w*|doubl\w*|higher|climb\w*)|(record|higher|strong|robust) (profit|earnings|results)|returns? to profit)",
                           r"(?<!\S)ලාභ(?!ාංශ).{0,30}(වැඩි|ඉහළ|වර්ධන)", r"(?<!\S)(இலாப|லாப).{0,30}(அதிகரி|உயர்|வளர்ச்சி)")),
    ("Results ▼", -1, 3, R(r"(\bloss(es)?\b|(profit|earnings|revenue|turnover)s?.{0,40}\b(down|fall\w*|fell|drop\w*|declin\w*|slump\w*|plung\w*|lower|dip\w*|contract\w*|halv\w*)|(lower|weak) (profit|earnings))",
                            r"(?<!\S)(අලාභ|පාඩු|ලාභ(?!ාංශ).{0,30}(අඩු|පහළ))", r"(?<!\S)(நட்ட|இலாப.{0,30}(குறை|வீழ்ச்சி))")),
    ("Results", 0, 2, R(r"(interim (financial|results|accounts)|quarterly results|financial statements|annual report|\bQ[1-4]\b.{0,20}results)", r"මූල්‍ය ප්‍රකාශ", r"நிதிக் கூற்று")),
    ("Dividend", 1, 2, R(r"\b(dividend|DPS)\b", r"ලාභාංශ", r"பங்கிலாப")),
    ("Share buyback", 1, 2, R(r"(share (buyback|buy-back|repurchase)|repurchase of shares)", r"කොටස් නැවත මිලදී", r"பங்கு மீள்கொள்வனவு")),
    ("Rights issue", -1, 2, R(r"rights issue", r"හිමිකම් නිකුතු", r"உரிமைப் பங்கு")),
    ("Bonus / split", 1, 1, R(r"(scrip dividend|share split|subdivision|bonus issue|capitalisation issue)")),
    ("Debt raise", 0, 1, R(r"(debenture|bond issue|syndicated loan|credit line|funding facility)", r"ණයකර", r"கடன் பத்திர")),
    ("Contract / expansion", 1, 2, R(r"((wins?|won|secures?|secured|awarded|bags?)\b.{0,30}(contract|tender|order|project)|new (plant|factory|branch|outlet|store|facility|hotel|project)|expan\w*|capacity|investment of|invests? (Rs|LKR|USD|\$)|commission\w* .{0,20}(plant|facility)|enters? .{0,20}market)",
                                       r"(ගිවිසුම|ව්‍යාප්ත|ආයෝජන|නව කර්මාන්ත)", r"(ஒப்பந்த|விரிவாக்க|முதலீடு)")),
    ("Partnership", 1, 1, R(r"(\bMoU\b|memorandum of understanding|partner\w*|tie-up|collaborat\w*|joint venture|\bJV\b)", r"(අවබෝධතා|හවුල්)", r"(புரிந்துணர்வு|கூட்டு)")),
    ("Director dealing ▲", 1, 1, R(r"(director|chairman|CEO).{0,40}(buys?|bought|purchas\w*|acquir\w*).{0,20}shares")),
    ("Director dealing ▼", -1, 1, R(r"(director|chairman|CEO).{0,40}(sells?|sold|dispos\w*).{0,20}shares")),
    ("Management change", 0, 1, R(r"(appoint\w*|resign\w*|steps? down|new (CEO|chairman|MD|director)|retire\w*)", r"(පත් කර|ඉල්ලා අස්)", r"(நியமன|இராஜினாமா)")),
    ("PR / award", 0, 1, R(r"(award|accolade|honou?r|wins? .{0,20}title|\bCSR\b|donat\w*|felicitat\w*|celebrat\w*|ceremony|sponsor\w*|campaign|unveil\w*|anniversary|recogni[sz]\w*|certif\w*|restoration|funds? .{0,30}(upgrade|hospital|school|renovat)|toastmasters)",
                           r"(සම්මාන|ප්‍රදාන)", r"(விருது|கௌரவ)")),
]

# ---------------------------------------------------------------- macro news -> sector groups

GROUPS_DOC = {
    "banks": "Banks", "finance": "Finance & leasing", "insurance": "Insurance", "hotels": "Hotels & leisure",
    "plantations": "Plantations", "exporters": "Exporters", "importers": "Importers & retail",
    "transport": "Transport", "energy": "Energy & power", "construction": "Construction & materials",
    "realestate": "Real estate", "market": "Whole market",
}
EXPORTER_CODES = {"HAYL", "TJL", "DIPD", "HAYC", "HEXP", "MGT", "REXP", "RICH", "CIC", "AEL", "ACL", "KCAB", "SIRA", "BOGA"}


def stock_groups(code, profile, name):
    sec = ((profile or {}).get("sector") or "").lower()
    nm = (name or "").upper()
    g = set()
    if sec == "banks":
        g.add("banks")
    if "diversified financ" in sec or re.search(r"FINANCE|LEASING|CREDIT", nm):
        g.add("finance")
    if "insurance" in sec:
        g.add("insurance")
    if "consumer services" in sec or re.search(r"HOTEL|RESORT|LEISURE|BEACH|VILLAGE", nm):
        g.add("hotels")
    if re.search(r"PLANTATION|ESTATE|TEA |TEA$|VALLEY", nm):
        g.update({"plantations", "exporters"})
    if code in EXPORTER_CODES or "apparel" in sec:
        g.add("exporters")
    if "retail" in sec or "automobile" in sec or "consumer durables" in sec:
        g.add("importers")
    if "transport" in sec:
        g.add("transport")
    if "energy" in sec or "utilities" in sec or re.search(r"POWER|HYDRO|ENERGY|SOLAR|WIND", nm):
        g.add("energy")
    if "materials" in sec or re.search(r"CEMENT|STEEL|TILE|CERAMIC|CABLE|ENGINEERING|CONSTRUCTION", nm):
        g.add("construction")
    if "real estate" in sec or re.search(r"PROPERT|REALTY|LAND", nm):
        g.add("realestate")
    return g


# (rule, label, materiality, patterns, effects {group: direction})
MACRO = [
    ("rate_cut", "Policy rates cut", 3, R(r"((policy|overnight) (interest )?rates?|\bOPR\b|monetary (policy|board)).{0,60}\b(cut|cuts|reduc\w*|lower\w*|eased?)\b|\b(cut|cuts|reduc\w*|lower\w*)\b.{0,40}(policy (interest )?rates?|\bOPR\b)",
                                             r"(ප්‍රතිපත්ති පොලී|පොලී අනුපාත).{0,40}(අඩු|කපා)", r"(கொள்கை வட்டி|வட்டி வீத).{0,40}குறை"),
     {"banks": 1, "finance": 1, "realestate": 1, "market": 1}),
    ("rate_hike", "Policy rates raised", 3, R(r"((policy|overnight) (interest )?rates?|\bOPR\b).{0,60}\b(hike\w*|rais\w*|increas\w*|tighten\w*)\b|\b(hike\w*|rais\w*)\b.{0,40}(policy (interest )?rates?|\bOPR\b)",
                                              r"(ප්‍රතිපත්ති පොලී|පොලී අනුපාත).{0,40}(වැඩි|ඉහළ)", r"(கொள்கை வட்டி|வட்டி வீத).{0,40}அதிகரி"),
     {"banks": -1, "finance": -1, "realestate": -1, "market": -1}),
    ("rupee_weak", "Rupee weakens", 2, R(r"rupee.{0,40}\b(weak\w*|depreciat\w*|fall\w*|fell|slid\w*|slump\w*|declin\w*|lower)\b", r"රුපියල.{0,30}(අවප්‍රමාණ|දුර්වල|පහළ)", r"ரூபா.{0,30}(வீழ்ச்சி|பலவீன|மதிப்பிழ)"),
     {"exporters": 1, "importers": -1}),
    ("rupee_strong", "Rupee strengthens", 2, R(r"rupee.{0,40}\b(strengthen\w*|appreciat\w*|gain\w*|firm\w*|stronger|rall\w*)\b", r"රුපියල.{0,30}(අධිප්‍රමාණ|ශක්තිමත්|ඉහළ)", r"ரூபா.{0,30}(வலுவ|உயர்)"),
     {"exporters": -1, "importers": 1}),
    ("tourism_up", "Tourism growing", 2, R(r"(tourist arrivals|tourism (earnings|revenue)|tourists?).{0,60}\b(up|(rise|rises|rising|rose|risen)|rose|grow\w*|grew|increas\w*|record|surg\w*|cross\w*|exceed\w*)\b", r"සංචාරක.{0,40}(වැඩි|ඉහළ|වාර්තාගත)", r"சுற்றுலா.{0,40}(அதிகரி|உயர்)"),
     {"hotels": 1}),
    ("tourism_down", "Tourism falling", 2, R(r"(tourist arrivals|tourism (earnings|revenue)).{0,60}\b(down|fall\w*|fell|drop\w*|declin\w*)\b", r"සංචාරක.{0,40}(අඩු|පහළ)", r"சுற்றுலா.{0,40}(குறை|வீழ்ச்சி)"),
     {"hotels": -1}),
    ("tea_up", "Tea prices rising", 2, R(r"tea (auction )?(prices?|average).{0,40}\b(up|(rise|rises|rising|rose|risen)|rose|higher|record|gain\w*|increas\w*)\b", r"තේ මිල.{0,30}(ඉහළ|වැඩි)", r"தேயிலை.{0,30}விலை.{0,20}(அதிகரி|உயர்)"),
     {"plantations": 1}),
    ("tea_down", "Tea prices falling", 2, R(r"tea (auction )?(prices?|average).{0,40}\b(down|fall\w*|fell|lower|drop\w*|declin\w*)\b", r"තේ මිල.{0,30}(පහළ|අඩු)", r"தேயிலை.{0,30}விலை.{0,20}(குறை|வீழ்ச்சி)"),
     {"plantations": -1}),
    ("fuel_cut", "Fuel prices cut", 2, R(r"fuel prices?.{0,40}\b(cut|reduc\w*|lower\w*|decreas\w*|slash\w*)\b", r"ඉන්ධන මිල.{0,30}(අඩු|පහළ)", r"எரிபொருள் விலை.{0,30}குறை"),
     {"transport": 1, "market": 1}),
    ("fuel_hike", "Fuel prices raised", 2, R(r"fuel prices?.{0,40}\b(hike\w*|increas\w*|rais\w*|up)\b", r"ඉන්ධන මිල.{0,30}(වැඩි|ඉහළ)", r"எரிபொருள் விலை.{0,30}அதிகரி"),
     {"transport": -1, "market": -1}),
    ("power_tariff_cut", "Electricity tariff cut", 2, R(r"(electricity|power) tariffs?.{0,40}\b(cut|reduc\w*|lower\w*|decreas\w*)\b", r"විදුලි (ගාස්තු|බිල).{0,30}(අඩු)", r"மின்(சார)? கட்டண.{0,30}குறை"),
     {"market": 1, "energy": -1}),
    ("power_tariff_hike", "Electricity tariff raised", 2, R(r"(electricity|power) tariffs?.{0,40}\b(hike\w*|increas\w*|rais\w*)\b", r"විදුලි (ගාස්තු|බිල).{0,30}(වැඩි)", r"மின்(சார)? கட்டண.{0,30}அதிகரி"),
     {"market": -1, "energy": 1}),
    ("tax_up", "Taxes raised", 2, R(r"\b(VAT|corporate (income )?tax|income tax|tax rates?|new tax\w*)\b.{0,30}\b(increas\w*|hike\w*|rais\w*|impos\w*|introduc\w*)\b", r"බදු.{0,30}(වැඩි|පනව)", r"வரி.{0,30}(அதிகரி|விதி)"),
     {"market": -1}),
    ("tax_relief", "Tax relief", 2, R(r"\b(tax|VAT)\w*\b.{0,30}\b(cut|relief|reduc\w*|exempt\w*|concession\w*|holiday)\b", r"බදු.{0,30}(අඩු|සහන)", r"வரி.{0,30}(குறை|சலுகை|விலக்கு)"),
     {"market": 1}),
    ("imf_ok", "IMF approval / disbursement", 3, R(r"\bIMF\b.{0,80}\b(approv\w*|disburs\w*|tranche|staff.level agreement|completes? (the )?review)", r"ජාත්‍යන්තර මූල්‍ය අරමුදල.{0,80}(අනුමත|වාරික)", r"சர்வதேச நாணய நிதிய.{0,80}(அங்கீகார|அனுமதி|தவணை)"),
     {"market": 1}),
    ("yields_down", "Treasury yields falling", 2, R(r"(treasury bill|T-bill|bond|treasury) yields?.{0,40}\b(fall\w*|fell|down|eas\w*|declin\w*|lower\w*|drop\w*|dip\w*)\b", r"භාණ්ඩාගාර බිල්පත්.{0,40}(අඩු|පහළ)", None),
     {"market": 1, "banks": 0}),
    ("yields_up", "Treasury yields rising", 2, R(r"(treasury bill|T-bill|bond|treasury) yields?.{0,40}\b((rise|rises|rising|rose|risen)|rose|up|climb\w*|higher|increas\w*|edge\w* up)\b", r"භාණ්ඩාගාර බිල්පත්.{0,40}(වැඩි|ඉහළ)", None),
     {"market": -1}),
    ("inflation_up", "Inflation rising", 2, R(r"inflation.{0,40}\b((rise|rises|rising|rose|risen)|rose|up|accelerat\w*|higher|increas\w*|climb\w*)\b", r"උද්ධමන.{0,30}(ඉහළ|වැඩි)", r"பணவீக்க.{0,30}(அதிகரி|உயர்)"),
     {"market": -1}),
    ("inflation_down", "Inflation easing", 2, R(r"inflation.{0,40}\b(eas\w*|fall\w*|fell|down|declin\w*|slow\w*|lower|drop\w*)\b", r"උද්ධමන.{0,30}(අඩු|පහළ)", r"பணவீக்க.{0,30}(குறை|வீழ்ச்சி)"),
     {"market": 1}),
    ("budget", "Budget news", 2, R(r"\bbudget (20\d\d|proposal|speech|debate)", r"අයවැය", r"வரவு செலவுத் திட்ட"), {"market": 0}),
]

MARKET_WORDS = R(r"\b(CSE|Colombo Stock Exchange|stock market|ASPI|S&P SL20|share market|bourse|equities)\b",
                 r"(කොටස් වෙළඳපොළ|කොළඹ කොටස්)", r"(பங்குச் சந்தை|கொழும்பு பங்கு)")


def classify(text, lang):
    """First matching company-event rule for this language (falls back to English patterns,
    since local papers often use English terms)."""
    for name, d, m, pats in EVENTS:
        for l in (lang, "en") if lang != "en" else ("en",):
            rx = pats.get(l)
            if rx and rx.search(text):
                return name, d, m
    return "Mention", 0, 1


def macro_matches(text, lang):
    out = []
    for rule, label, m, pats, effects in MACRO:
        for l in (lang, "en") if lang != "en" else ("en",):
            rx = pats.get(l)
            if rx and rx.search(text):
                out.append({"rule": rule, "label": label, "mat": m, "effects": effects})
                break
    return out


def is_market_news(text, lang):
    return any(rx.search(text) for l, rx in MARKET_WORDS.items() if l in (lang, "en"))


def load_aliases():
    with open(os.path.join(ROOT, "config", "aliases.json"), encoding="utf-8") as f:
        return json.load(f)
