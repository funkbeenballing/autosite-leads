"""Plain-English search box parser. Offline and rule based.

"Chicago restaurants without websites" -> niche=restaurants, city=Chicago,
website=none. The parser strips the phrases it understands (website, phone,
source), finds the business type through presets aliases (with light typo
tolerance), and treats what is left (or the text after "in"/"near"/
"around") as the city.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import asdict, dataclass, field

from autosite import presets

WEBSITE_VALUES = ("none", "has", "any")
SOURCE_VALUES = ("auto", "osm", "google")


@dataclass
class ParsedQuery:
    raw: str
    niche: str | None = None       # canonical NICHES key, or free text if unknown
    niche_known: bool = False
    city: str | None = None        # display form "Chicago, IL" or "Chicago"
    website: str = "none"          # "none" | "has" | "any"
    require_phone: bool = False
    source: str = "auto"           # "auto" | "osm" | "google"
    keyword: str | None = None     # descriptive words we can't search by yet ("mexican")
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        d = asdict(self)
        cfg = presets.NICHES.get(self.niche or "")
        d["niche_label"] = cfg["label"] if cfg else (self.niche or None)
        d["osm_supported"] = bool(cfg and cfg.get("osm"))
        return d


_SITE = r"(?:web\s?-?sites?|web\s?pages?|sites?|domains?|online\s+presence|homepages?|urls?)"
_ART = r"(?:(?:a|an|any|their|its|their\s+own|own|real|proper)\s+)*"

_ANY_RES = [
    re.compile(r"\bwith\s+or\s+without\s+" + _ART + _SITE + r"\b"),
    re.compile(r"\b(?:whether\s+or\s+not\s+they\s+have|regardless\s+of(?:\s+whether\s+they\s+have)?)\s+"
               + _ART + _SITE + r"(?:\s+or\s+not)?\b"),
    re.compile(r"\b(?:any|all)\s+" + _SITE + r"(?:\s+status)?\b"),
    re.compile(r"\b(?:including|even)\s+(?:ones\s+|those\s+)?(?:with|that\s+have)\s+" + _ART + _SITE + r"\b"),
    re.compile(r"\b(?:have\s+)?" + _SITE + r"\s+or\s+not\b"),
]
_NONE_RES = [
    re.compile(r"\b(?:that|which|who)?\s*(?:do\s*n[o']?t|does\s*n[o']?t|dont|doesnt|don't|doesn't)\s+(?:have|has|own)\s+"
               + _ART + _SITE + r"(?:\s+yet)?\b"),
    re.compile(r"\b(?:that|which|who)?\s*(?:have|has)\s+(?:no|not\s+got\s+" + _ART + r")\s*" + _ART + _SITE + r"\b"),
    re.compile(r"\b(?:without|w/o|w/out|minus|sans|lacking|lack|missing|needing|need|needs)\s+" + _ART + _SITE + r"(?:\s+yet)?\b"),
    re.compile(r"\b(?:with\s+)?(?:no|zero|none)\s+" + _ART + _SITE + r"\b"),
    re.compile(r"\b" + _SITE + r"\s*(?:less|-less)\b"),
    re.compile(r"\bnot?\s+online\b"),
]
_HAS_RES = [
    re.compile(r"\b(?:that|which|who)?\s*(?:already\s+)?(?:have|has|having|own|with|and|w/)\s+" + _ART + _SITE + r"\b"),
]
_PHONE = r"(?:(?:tele)?phones?(?:\s*(?:numbers?|#s?|nos?\.?))?|phone\s*#|contact\s+numbers?|numbers?\s+listed)"
_PHONE_RES = [
    re.compile(r"\b(?:that|which|who)?\s*(?:have|has|having|with|w/|and|plus|listing|list)\s+"
               r"(?:a\s+|an\s+|their\s+|listed\s+|a\s+listed\s+|valid\s+)*" + _PHONE + r"(?:\s+listed)?"),
    re.compile(r"\b(?:phones?|phone\s+numbers?)\s+(?:required|only|listed|needed|must)\b"),
    re.compile(r"\b(?:must|need\s+to|should)\s+have\s+(?:a\s+)?" + _PHONE),
]
_SOURCE_RES = [
    (re.compile(r"\b(?:using|use|via|from|on|with|through|in|search)\s+(?:the\s+)?"
                r"(?:open\s?street\s?maps?|osm)\b"), "osm"),
    (re.compile(r"\b(?:open\s?street\s?maps?|osm)\s+(?:only|source|data)\b"), "osm"),
    (re.compile(r"\b(?:using|use|via|from|on|with|through|in|search)\s+(?:the\s+)?"
                r"google(?:\s+(?:places|maps))?(?:\s+api)?\b"), "google"),
    (re.compile(r"\bgoogle\s+(?:places|maps|only|source|data)\b"), "google"),
    (re.compile(r"\b(?:open\s?street\s?maps?|osm)\b"), "osm"),
    (re.compile(r"\bgoogle\b"), "google"),
]
_LEAD_IN = re.compile(
    r"^(?:(?:please|pls|can\s+you|could\s+you|i\s+want|i\s+need|i'd\s+like|i\s+would\s+like|"
    r"find|find\s+me|show|show\s+me|get|get\s+me|give\s+me|list|search|search\s+for|"
    r"look\s+for|looking\s+for|lookup|look\s+up|pull|grab|me|some|all\s+the|the)\s+)+")
_PREP = re.compile(r"\b(?:in|near|around|outside(?:\s+of)?|close\s+to|nearby|within|inside|across|"
                   r"throughout|located\s+in|based\s+in|serving)\b")
_FILLER = {
    "a", "an", "the", "all", "every", "any", "that", "which", "who", "with", "and",
    "are", "is", "in", "near", "around", "based", "located", "local", "businesses",
    "business", "companies", "company", "places", "place", "shops", "shop",
    "stores", "store", "services", "service", "me", "find", "show", "get", "list",
    "search", "for", "of", "some", "only", "just", "please", "leads", "lead",
    "there", "them", "their", "own", "do", "does", "have", "has", "best", "cheap",
    "good", "top", "popular", "independent", "small", "area", "metro", "greater",
    "nearby", "owned", "family", "but", "or", "to", "from", "on", "by", "also",
    "yet", "still", "currently", "ones", "those", "these", "listed",
    "city", "town", "downtown",
}
# Words kept in a city name even though they are filler elsewhere.
_CITY_KEEP_SUFFIX = {"city", "town"}
CITY_NICKNAMES = {
    "la": "Los Angeles, CA", "l.a.": "Los Angeles, CA", "nyc": "New York, NY",
    "new york city": "New York, NY", "sf": "San Francisco, CA",
    "san fran": "San Francisco, CA", "philly": "Philadelphia, PA",
    "vegas": "Las Vegas, NV", "dc": "Washington, DC", "d.c.": "Washington, DC",
    "nola": "New Orleans, LA", "atl": "Atlanta, GA", "chi-town": "Chicago, IL",
    "chitown": "Chicago, IL", "chi town": "Chicago, IL", "the windy city": "Chicago, IL",
    "windy city": "Chicago, IL", "chicagoland": "Chicago", "mke": "Milwaukee, WI", "slc": "Salt Lake City, UT",
    "okc": "Oklahoma City, OK", "nashville": "Nashville, TN", "nash": "Nashville, TN",
}
# Big US cities, used only to spot a city in text like "boston dog walkers"
# where the business type is unknown and there is no "in".
KNOWN_CITIES = {
    "new york", "los angeles", "chicago", "houston", "phoenix", "philadelphia",
    "san antonio", "san diego", "dallas", "san jose", "austin", "jacksonville",
    "fort worth", "columbus", "charlotte", "indianapolis", "san francisco",
    "seattle", "denver", "washington", "nashville", "oklahoma city", "el paso",
    "boston", "portland", "las vegas", "detroit", "memphis", "louisville",
    "baltimore", "milwaukee", "albuquerque", "tucson", "fresno", "sacramento",
    "mesa", "kansas city", "atlanta", "omaha", "colorado springs", "raleigh",
    "miami", "long beach", "virginia beach", "oakland", "minneapolis", "tulsa",
    "tampa", "arlington", "new orleans", "wichita", "cleveland", "bakersfield",
    "aurora", "anaheim", "honolulu", "santa ana", "riverside", "corpus christi",
    "lexington", "st. louis", "saint louis", "st louis", "pittsburgh",
    "anchorage", "stockton", "cincinnati", "st. paul", "saint paul", "toledo",
    "greensboro", "newark", "plano", "henderson", "lincoln", "buffalo",
    "fort wayne", "jersey city", "orlando", "madison", "green bay", "salt lake city",
    "boise", "richmond", "des moines", "spokane", "rochester", "grand rapids",
    "birmingham", "knoxville", "providence", "hartford", "charleston", "savannah",
}
# A state name given alone that is also a big city.
_STATE_AS_CITY = {"NY": "New York, NY", "DC": "Washington, DC"}


def _sub_first(patterns, text: str) -> tuple[bool, str]:
    for rx in patterns:
        m = rx.search(text)
        if m and m.group(0).strip():
            return True, (text[:m.start()] + " , " + text[m.end():])
    return False, text


def _squash(text: str) -> str:
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"(?:\s*,\s*)+", ", ", text)
    return text.strip(" ,.;:!?-")


def _find_alias(text: str) -> tuple[str, int, int] | None:
    """Longest alias found as whole words: (key, start, end)."""
    for alias in presets.ALIASES_LONGEST_FIRST:
        m = re.search(r"(?<![\w'])" + re.escape(alias) + r"(?![\w'])", text)
        if m:
            return presets.alias_key(alias), m.start(), m.end()
    return None


def _find_fuzzy(text: str) -> tuple[str, int, int] | None:
    """Typo-tolerant match on 2-word then 1-word windows."""
    words = list(re.finditer(r"[a-z'][a-z'.-]*", text))
    best: tuple[float, str, int, int] | None = None
    for size in (2, 1):
        for i in range(len(words) - size + 1):
            chunk = words[i:i + size]
            phrase = " ".join(w.group(0) for w in chunk)
            if any(w.group(0) in _FILLER for w in chunk):
                continue
            key = presets.fuzzy_niche(phrase)
            if key:
                score = max(difflib.SequenceMatcher(None, phrase, a).ratio()
                            for a in presets.NICHES[key]["aliases"] + [key])
                if best is None or score > best[0]:
                    best = (score, key, chunk[0].start(), chunk[-1].end())
        if best:
            break
    return (best[1], best[2], best[3]) if best else None


def _strip_filler(text: str, keep_city_suffix: bool = True) -> str:
    words = [w for w in re.split(r"\s+", text) if w]
    out: list[str] = []
    for i, w in enumerate(words):
        bare = w.strip(",.").lower()
        if bare in _FILLER:
            # "kansas city", "jersey city": keep "city"/"town" after a name.
            if (keep_city_suffix and bare in _CITY_KEEP_SUFFIX and out
                    and out[-1].strip(",").lower() not in _FILLER):
                out.append(w)
            continue
        out.append(w)
    return _squash(" ".join(out))


def _clean_city(raw_city: str, warnings: list[str]) -> str | None:
    t = _squash(raw_city.lower())
    t = re.sub(r"^(?:the\s+)?(?:city|town|village)\s+of\s+", "", t)
    t = re.sub(r"\s+(?:area|metro|metro\s+area|region|vicinity)$", "", t)
    t = _strip_filler(t)
    if not t:
        return None
    if t in CITY_NICKNAMES:
        return CITY_NICKNAMES[t]
    city, state = presets.split_city_state(t)
    city = _squash(city)
    if city in CITY_NICKNAMES and (state is None or CITY_NICKNAMES[city].endswith(state)):
        return CITY_NICKNAMES[city]
    if not city:
        if state in _STATE_AS_CITY:
            return _STATE_AS_CITY[state]
        warnings.append(f"\"{presets.US_STATE_NAMES.get(state, t).title()}\" is a state, "
                        "not a city. Name a city, e.g. \"plumbers in Austin, TX\".")
        return None
    city = presets.title_city(city)
    return f"{city}, {state}" if state else city


def _capitalised_city(raw: str, leftover: str) -> str | None:
    """For unknown niches with no "in": a Capitalised run in the raw text."""
    words = raw.split()
    runs: list[tuple[int, list[str]]] = []
    cur: list[str] = []
    start = 0
    for i, w in enumerate(words):
        bare = w.strip(",.!?")
        if bare[:1].isupper() and bare.lower() not in _FILLER:
            if not cur:
                start = i
            cur.append(bare)
        elif cur and len(bare) == 2 and bare.lower() in presets.US_STATES:
            cur.append(bare)
        else:
            if cur:
                runs.append((start, cur))
            cur = []
    if cur:
        runs.append((start, cur))
    # A run at the very start is usually just sentence case ("Dog walkers"),
    # so it only counts when it's a well-known city ("Boston dog walkers").
    later = [r for s, r in runs if s > 0]
    if later:
        return " ".join(later[-1])
    if runs and len(runs[0][1]) < len(words):
        lead = runs[0][1]
        for n in range(len(lead), 0, -1):
            if " ".join(lead[:n]).lower() in KNOWN_CITIES:
                return " ".join(lead[:n])
    return None


def _known_city_in(text: str) -> str | None:
    for city in sorted(KNOWN_CITIES, key=len, reverse=True):
        if re.search(r"(?<![\w'])" + re.escape(city) + r"(?![\w'])", text):
            return city
    return None


# Two-letter state codes that are also everyday words. They only count as a
# state at the end of a city ("Portland, OR", "plumbers in Gary IN").
_AMBIGUOUS_STATES = {"or": "oregon", "in": "indiana", "me": "maine"}
_AMBIG_TAIL = re.compile(r"(?P<sep>,\s*|\s+)(?P<code>or|in|me)$")
_AMBIG_COMMA = re.compile(r",\s*(?P<code>or|in|me)\s+(?=\S)")

# Descriptive words that narrow a business type but that we can't search by.
_DESCRIPTORS = {
    "mexican", "chinese", "italian", "thai", "indian", "japanese", "korean",
    "vietnamese", "greek", "french", "american", "mediterranean", "ethiopian",
    "cajun", "latin", "peruvian", "spanish", "german", "irish", "asian", "vegan",
    "vegetarian", "halal", "kosher", "seafood", "sushi", "ramen", "bbq", "barbecue",
    "burger", "burgers", "steak", "steakhouse", "southern", "breakfast", "brunch",
    "mobile", "emergency", "luxury", "organic", "craft", "dive", "upscale", "cheap",
    "soul food", "fast food", "tex mex", "tex-mex", "late night", "middle eastern",
    "gluten free", "24 hour", "24/7",
}
# Phrases that name a kind of place: keyword plus the business type to use.
_KEYWORD_PHRASES = [
    (re.compile(r"\bfood\s+(?:trucks?|carts?)\b"), "food truck", "restaurants"),
    (re.compile(r"\bsoul\s+food\b"), "soul food", "restaurants"),
    (re.compile(r"\bfast\s+food\b"), "fast food", "restaurants"),
]
_ZIP = re.compile(r"(?<![\w-])\d{5}(?:-\d{4})?(?![\w-])")


def _expand_ambiguous_states(t: str) -> str:
    """"portland, or" -> "portland, oregon" when OR/IN/ME is clearly a state."""
    m = _AMBIG_TAIL.search(t)
    if m:
        before = t[:m.start()]
        words = before.replace(",", " ").split()
        prev = words[-1] if words else ""
        if prev and prev not in _FILLER and not _PREP.fullmatch(prev) \
                and not _find_alias(prev):
            earlier_prep = bool(_PREP.search(" ".join(words[:-1])))
            two = " ".join(words[-2:])
            if "," in m.group("sep") or earlier_prep or prev in KNOWN_CITIES or two in KNOWN_CITIES:
                return before + m.group("sep") + _AMBIGUOUS_STATES[m.group("code")]
    for m in _AMBIG_COMMA.finditer(t):
        rest = t[m.end():]
        hit = _find_alias(rest)
        before_words = t[:m.start()].split()
        if hit and hit[1] == 0 and before_words and not _find_alias(before_words[-1]) \
                and before_words[-1] not in _FILLER:
            return t[:m.start()] + ", " + _AMBIGUOUS_STATES[m.group("code")] + " " + rest
    return t


def _peel_descriptors(words: list[str]) -> tuple[list[str], list[str]]:
    """Take descriptor words off both ends: (remaining, descriptors in order)."""
    front: list[str] = []
    back: list[str] = []
    while words:
        for n in (2, 1):
            if len(words) > n and " ".join(words[:n]).strip(",") in _DESCRIPTORS:
                front += words[:n]
                words = words[n:]
                break
        else:
            break
    while len(words) > 1:
        for n in (2, 1):
            if len(words) > n and " ".join(words[-n:]) in _DESCRIPTORS:
                back = words[-n:] + back
                words = words[:-n]
                break
        else:
            break
    return words, front + back


def _split_city_keyword(text: str) -> tuple[str, str]:
    """Text left over beside a business type, with no "in": (city text, keyword text).
    Descriptor words and words around a well-known city become the keyword."""
    words = [w for w in text.split() if w]
    words, kw = _peel_descriptors(words)
    city_part, state = presets.split_city_state(" ".join(words))
    cw = city_part.replace(",", " ").split()
    keyword = list(kw)
    chosen: list[str] | None = None
    for n in range(len(cw), 0, -1):                      # known city at the end
        if " ".join(cw[-n:]).lower() in KNOWN_CITIES | set(CITY_NICKNAMES):
            chosen, keyword = cw[-n:], keyword + cw[:-n]
            break
    if chosen is None and not state:
        for n in range(len(cw), 0, -1):                  # known city at the start
            if " ".join(cw[:n]).lower() in KNOWN_CITIES | set(CITY_NICKNAMES):
                chosen, keyword = cw[:n], keyword + cw[n:]
                break
    if chosen is None:
        return " ".join(words), " ".join(keyword)
    state_text = f", {presets.US_STATE_NAMES[state].lower()}" if state else ""
    return " ".join(chosen) + state_text, " ".join(keyword)


def parse_query(text: str) -> ParsedQuery:
    raw = text or ""
    pq = ParsedQuery(raw=raw)
    t = raw.lower().replace("’", "'").replace("&", " and ")
    t = re.sub(r"[\"“”!?;:()\[\]{}]+", " ", t)
    t = re.sub(r"\b([a-z.]+)-based\b", r"\1 based", t)
    t = _ZIP.sub(" ", t)
    t = re.sub(r"\s+", " ", t).strip()
    if not t:
        pq.warnings.append("Type what you're looking for, e.g. \"Chicago restaurants without websites\".")
        return pq

    # 1. Phrases with a fixed meaning. "with or without" before "without".
    found_any, t = _sub_first(_ANY_RES, t)
    found_none = found_has = False
    if not found_any:
        found_none, t = _sub_first(_NONE_RES, t)
    found_phone, t = _sub_first(_PHONE_RES, t)
    if found_phone:
        pq.require_phone = True
        # "with phone numbers and websites": a second phone-less mention.
        _, t = _sub_first(_PHONE_RES, t)
    if not found_any and not found_none:
        found_has, t = _sub_first(_HAS_RES, t)
    for rx, src in _SOURCE_RES:
        m = rx.search(t)
        if m:
            pq.source = src
            t = t[:m.start()] + " , " + t[m.end():]
            break
    t = _squash(t)
    t = _LEAD_IN.sub("", t)
    if found_any:
        pq.website = "any"
    elif found_none:
        pq.website = "none"
    elif found_has:
        pq.website = "has"
    elif re.search(r"(?:^|\s)(?:all|every)\s", " " + t.split(" in ")[0] + " "):
        pq.website = "any"

    t = _expand_ambiguous_states(t)
    for rx, kword, niche_text in _KEYWORD_PHRASES:
        if rx.search(t):
            pq.keyword = kword
            t = rx.sub(niche_text, t, count=1)
            break

    # 2. Split on the last "in/near/around": before = business, after = city.
    before, after = t, ""
    preps = list(_PREP.finditer(t))
    if preps:
        m = preps[-1]
        if _strip_filler(t[m.end():]):
            before, after = t[:m.start()], t[m.end():]

    # 3. Business type: exact alias first (in "before", then anywhere), then typos.
    hit = _find_alias(before)
    region = "before"
    if hit is None and after:
        hit_after = _find_alias(after)
        if hit_after:
            hit, region = hit_after, "after"
    if hit is None:
        hit = _find_fuzzy(before)
        region = "before"
    if hit is None and after:
        hit_after = _find_fuzzy(after)
        if hit_after:
            hit, region = hit_after, "after"

    if hit:
        key, s, e = hit
        pq.niche, pq.niche_known = key, True
        if region == "before":
            rest_before = before[:s] + " " + before[e:]
            rest_after = after
        else:
            rest_before = before
            rest_after = after[:s] + " " + after[e:]
        guessed = False
        extra = ""
        if after:
            city_text = rest_after if region == "before" else rest_before + " " + rest_after
            if region == "before" and _strip_filler(city_text):
                extra = rest_before          # "mexican restaurants in chicago"
            elif not _strip_filler(city_text):
                city_text = rest_before
        else:
            city_text, extra = _split_city_keyword(_strip_filler(rest_before))
            guessed = True
        extra = _strip_filler(extra, keep_city_suffix=False)
        if extra:
            pq.keyword = " ".join(x for x in (pq.keyword, extra) if x)
        pq.city = _clean_city(city_text, pq.warnings)
        if pq.keyword:
            pq.warnings.append(f"I can't narrow by '{pq.keyword}' yet, so this shows all "
                               f"{pq.niche}.")
        if guessed and pq.city:
            name = pq.city.split(",")[0]
            if " " in name.strip() and name.lower() not in KNOWN_CITIES \
                    and name.lower() not in CITY_NICKNAMES:
                pq.warnings.append(f"Is the city right: '{pq.city}'?")
    else:
        # Unknown business type: keep it as free text.
        if after:
            niche_text = _strip_filler(before, keep_city_suffix=False)
            pq.city = _clean_city(after, pq.warnings)
        else:
            cap = _capitalised_city(raw, t) or _known_city_in(t)
            if cap:
                pq.city = _clean_city(cap, pq.warnings)
                niche_text = _strip_filler(re.sub(r"\b" + re.escape(cap.lower()) + r"\b", " ",
                                                  t), keep_city_suffix=False)
            else:
                city_part, state = presets.split_city_state(t)
                if state and city_part:
                    words = city_part.split()
                    pq.city = _clean_city(f"{words[-1]} {state}", pq.warnings)
                    niche_text = _strip_filler(" ".join(words[:-1]), keep_city_suffix=False)
                else:
                    niche_text = _strip_filler(t, keep_city_suffix=False)
        niche_text = _squash(niche_text or "")
        if niche_text:
            pq.niche = niche_text
            pq.warnings.append(
                f"\"{niche_text}\" isn't a business type I know, so I'll search it by "
                "name. That needs Google Places; OpenStreetMap only covers the listed types.")
        else:
            pq.warnings.append("I couldn't tell what kind of business you want. "
                               "Try e.g. \"restaurants\", \"plumbers\" or \"hair salons\".")

    if pq.city is None and not any("state, not a city" in w for w in pq.warnings):
        pq.warnings.append("I couldn't find a city. Add one, e.g. \"in Chicago, IL\".")
    if pq.niche_known and pq.source == "osm" and not presets.NICHES[pq.niche]["osm"]:
        pq.warnings.append(f"OpenStreetMap has no reliable tag for {pq.niche}; use Google for it.")
    return pq
