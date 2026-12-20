"""T3: decide which leads are worth a demo site.

qualified     no website, or only a social / directory page
has_website   a real website (later: the bad-website finder scores these)
disqualified  a chain or franchise, not an independent shop
"""

from __future__ import annotations

import re
import sqlite3
from urllib.parse import urlparse

from autosite.db import now_iso

# A "website" on one of these hosts is not really a website.
NOT_A_WEBSITE_HOSTS = (
    "facebook.com", "fb.com", "fb.me", "m.facebook.com",
    "instagram.com", "yelp.com", "linktr.ee", "linkedin.com",
    "business.site",            # retired Google Business Profile sites
    "g.page", "goo.gl", "maps.google.com", "google.com",
    "nextdoor.com", "yellowpages.com", "mapquest.com", "bbb.org",
    "carfax.com", "repairpal.com", "mechanicadvisor.com", "openbay.com",
    "tiktok.com", "x.com", "twitter.com",
)

# Chains and franchises (auto ones common in the Milwaukee area, then food,
# salon, fitness and trade chains found nationwide). Matched as whole words
# against the name, case-insensitive.
CHAIN_PATTERNS = [
    r"midas", r"meineke", r"firestone", r"jiffy lube", r"pep boys", r"goodyear",
    r"valvoline", r"take 5", r"monro", r"tires plus", r"ntb", r"mavis",
    r"christian brothers automotive", r"walmart", r"costco", r"sam'?s club",
    r"discount tire", r"big o tires", r"belle tire", r"les schwab", r"aamco",
    r"maaco", r"precision tune", r"grease monkey", r"express oil", r"caliber collision",
    r"gerber collision", r"safelite", r"car-?x", r"brakes plus", r"tire discounters",
    r"autozone", r"o'?reilly", r"advance auto parts", r"napa auto parts", r"carmax",
    r"carvana", r"enterprise rent-a-car", r"hertz", r"u-?haul", r"speedee", r"lube ?stop",
    r"kwik ?trip", r"mobil 1 lube", r"quick lane", r"ziebart",
    # Local dealer groups (full names only; their surnames alone are too common).
    r"russ darrow", r"boucher (?:auto|chevrolet|ford|honda|nissan|toyota|kia)",
    r"ewald (?:auto|chevrolet|ford|kia|hyundai|chrysler)", r"lynch (?:chevrolet|buick|truck)",
    r"heiser (?:automotive|chevrolet|ford|toyota)", r"international autos",
    r"schlossmann", r"hall imports",
    r"\btoyota\b", r"\bhonda\b", r"\bford\b", r"\bchevrolet\b", r"\bchevy\b",
    r"\bnissan\b", r"\bhyundai\b", r"\bkia\b", r"\bsubaru\b", r"\bmazda\b",
    r"\bvolkswagen\b", r"\bbmw\b", r"\bmercedes\b", r"\baudi\b", r"\blexus\b",
    r"\bacura\b", r"\bjeep\b", r"\bdodge\b", r"\bram\b", r"\bgmc\b", r"\bbuick\b",
    r"\bcadillac\b", r"\bchrysler\b", r"\bvolvo\b", r"\binfiniti\b", r"\blincoln\b",
    # Restaurant, coffee and food chains (distinctive names only).
    r"mcdonald'?s", r"starbucks", r"dunkin'?(?: donuts)?", r"taco bell", r"burger king",
    r"chipotle(?: mexican grill)?", r"domino'?s(?: pizza)?", r"pizza hut", r"papa john'?s",
    r"panera(?: bread)?", r"jimmy john'?s", r"potbelly(?: sandwich shop)?", r"subway",
    r"chick-?fil-?a", r"popeyes", r"kfc", r"kentucky fried chicken", r"sonic drive-?in",
    r"dairy queen", r"jersey mike'?s", r"firehouse subs", r"five guys", r"panda express",
    r"qdoba", r"little caesars", r"papa murphy'?s", r"white castle", r"jack in the box",
    r"del taco", r"raising cane'?s", r"wingstop", r"buffalo wild wings", r"olive garden",
    r"red lobster", r"ihop", r"cracker barrel", r"texas roadhouse", r"outback steakhouse",
    r"noodles (?:&|and) company", r"caribou coffee", r"peet'?s coffee", r"tim hortons",
    r"dutch bros", r"krispy kreme", r"einstein bros", r"cinnabon", r"auntie anne'?s",
    r"jamba(?: juice)?", r"smoothie king", r"tropical smoothie", r"cold stone",
    r"baskin-?robbins", r"crumbl", r"insomnia cookies", r"nothing bundt cakes",
    r"steak ?n ?shake", r"freddy'?s frozen custard", r"portillo'?s hot dogs",
    r"pret a manger", r"sweetgreen", r"shake shack", r"in-n-out", r"whataburger",
    r"wienerschnitzel", r"long john silver'?s", r"marco'?s pizza", r"hungry howie'?s",
    r"jet'?s pizza", r"cousins subs", r"erbert (?:&|and) gerbert'?s", r"mod pizza",
    r"blaze pizza", r"panchero'?s", r"chuck e\.? cheese", r"golden corral", r"bob evans",
    r"red robin", r"tgi fridays", r"ruby tuesday", r"cheesecake factory",
    # Salons, beauty and fitness chains.
    r"great clips", r"supercuts", r"sport clips", r"fantastic sams", r"cost cutters",
    r"hair cuttery", r"smartstyle", r"ulta(?: beauty)?", r"european wax center",
    r"massage envy", r"hand (?:&|and) stone", r"sola salons?(?: studios)?", r"sally beauty",
    r"planet fitness", r"anytime fitness", r"orangetheory(?: fitness)?", r"la fitness",
    r"snap fitness", r"gold'?s gym", r"crunch fitness", r"24 hour fitness",
    r"life time fitness", r"f45 training", r"pure barre", r"club pilates", r"9round",
    r"the joint chiropractic", r"xponential",
    # Pet, dental, trades and cleaning franchises.
    r"banfield", r"vca animal", r"petsmart", r"petco", r"aspen dental", r"heartland dental",
    r"western dental", r"bright now! dental", r"roto-?rooter", r"mr\.? rooter",
    r"benjamin franklin plumbing", r"mister sparky", r"one hour heating",
    r"servpro", r"servicemaster", r"molly maid", r"merry maids", r"the maids",
    r"two men and a truck", r"mr\.? handyman", r"window genie", r"chem-?dry",
    r"stanley steemer", r"jan-?pro", r"lawn doctor", r"trugreen",
    r"the grounds guys", r"weed man", r"pop-a-lock", r"1-800-?flowers", r"ftd",
    r"teleflora", r"spotless cleaners", r"martinizing", r"zips dry cleaners",
    r"mister car wash", r"tommy'?s express", r"take 5 car wash", r"autobell",
]

# Possessive or common names that are only a chain when they are the whole
# name ("Wendy's", "Culver's #512"), not "Wendy's Hair Studio".
EXACT_CHAINS = [
    r"wendy'?s", r"culver'?s", r"arby'?s", r"applebee'?s(?: grill (?:&|and) bar)?",
    r"denny'?s", r"chili'?s(?: grill (?:&|and) bar)?", r"perkins(?: restaurant (?:&|and) bakery)?",
    r"portillo'?s", r"hardee'?s", r"carl'?s jr\.?", r"zaxby'?s", r"culver'?s frozen custard",
    r"jimmy john'?s gourmet sandwiches", r"sonic", r"jamba", r"vca",
]
_EXACT_RE = re.compile(
    r"^\s*(?:the\s+)?(?:" + "|".join(EXACT_CHAINS) + r")"
    r"(?:\s*(?:#\s*\d+|\d+|-\s*.*|\(.*\)|restaurant|of\s+.*))?\s*$", re.IGNORECASE)

_CHAIN_RE = re.compile(r"\b(?:" + "|".join(CHAIN_PATTERNS) + r")\b", re.IGNORECASE)

# Brand names alone often appear in independent shop names ("Joe's Honda &
# Toyota Repair"). Treat a brand hit as a dealership only if the name also
# looks like a dealer.
_BRAND_ONLY = re.compile(
    r"\b(toyota|honda|ford|chevrolet|chevy|nissan|hyundai|kia|subaru|mazda|"
    r"volkswagen|bmw|mercedes|audi|lexus|acura|jeep|dodge|ram|gmc|buick|"
    r"cadillac|chrysler|volvo|infiniti|lincoln)\b", re.IGNORECASE)
_DEALER_HINT = re.compile(
    r"\b(of|dealer|dealership|motors|sales|cdjr|certified|service center|"
    r"service department|parts|collision center)\b", re.IGNORECASE)
_INDEPENDENT_HINT = re.compile(
    r"\b(repair|independent|specialist|specialists|garage|mechanic)\b", re.IGNORECASE)


def website_is_real(url: str | None) -> bool:
    if not url or not url.strip():
        return False
    host = urlparse(url if "://" in url else f"http://{url}").netloc.lower()
    host = host.split(":")[0].removeprefix("www.")
    return not any(host == h or host.endswith("." + h) for h in NOT_A_WEBSITE_HOSTS)


def chain_match(name: str) -> str | None:
    exact = _EXACT_RE.match(name or "")
    if exact:
        return (name or "").strip()
    m = _CHAIN_RE.search(name or "")
    if not m:
        return None
    if _BRAND_ONLY.fullmatch(m.group(0)):
        if _INDEPENDENT_HINT.search(name) or not _DEALER_HINT.search(name):
            return None
    return m.group(0)


def classify(name: str, website: str | None, source: str = "google",
             brand: str | None = None) -> tuple[str, str]:
    if brand and brand.strip():
        # OpenStreetMap tags chain branches with a brand.
        return "disqualified", f"chain or franchise ({brand.strip()})"
    chain = chain_match(name)
    if chain:
        return "disqualified", f"chain or dealer: {chain}"
    if not website_is_real(website):
        if website:
            return "qualified", f"social or directory page only: {website}"
        if source == "osm":
            # OSM often just lacks the tag; a person checks the Maps link.
            return "qualified", "no website in OpenStreetMap (unverified, check Maps link)"
        return "qualified", "no website"
    return "has_website", website


def qualify_all(conn: sqlite3.Connection, *, recheck: bool = False) -> dict[str, int]:
    """Classify leads with status 'new' (or every pre-outreach lead with recheck)."""
    statuses = ("new", "qualified", "has_website", "disqualified") if recheck else ("new",)
    marks = ",".join("?" * len(statuses))
    rows = conn.execute(
        f"SELECT id, name, website, source, brand FROM leads WHERE status IN ({marks})",
        statuses
    ).fetchall()
    ts = now_iso()
    changed: dict[str, int] = {}
    for r in rows:
        status, reason = classify(r["name"], r["website"], r["source"], r["brand"])
        conn.execute(
            "UPDATE leads SET status=?, status_reason=?, updated_at=? WHERE id=?",
            (status, reason, ts, r["id"]),
        )
        changed[status] = changed.get(status, 0) + 1
    conn.commit()
    return changed
