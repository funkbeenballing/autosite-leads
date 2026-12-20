"""Known niches and metro areas.

A niche maps a plain name to a Places type (for strict filtering), the
search phrase, OpenStreetMap tag filters and the words people use for it
(aliases, used by the plain-English search box). An area maps a city to a
bounding box that the finder tiles into grid cells, so we get past the API's
60-results-per-query ceiling. Bounding boxes are hand-set approximations;
any other city is looked up by autosite/geocode.py.
"""

from __future__ import annotations

import difflib
import re

from autosite.places import BBox


def _n(label: str, query: str, gtype: str | None, osm: list[str],
       aliases: list[str]) -> dict:
    return {"type": gtype, "query": query, "osm": osm, "label": label,
            "aliases": aliases}


# Places API (New) types: https://developers.google.com/maps/documentation/places/web-service/place-types
# osm: Overpass tag filters (https://wiki.openstreetmap.org/wiki/Map_features).
# An empty list means OSM has no reliable tag for the niche.
# aliases: lowercase words and phrases, singular and plural.
NICHES: dict[str, dict] = {
    "restaurants": _n(
        "Restaurant", "restaurant", "restaurant",
        ['["amenity"="restaurant"]', '["amenity"="fast_food"]'],
        ["restaurant", "restaurants", "diner", "diners", "eatery", "eateries",
         "places to eat", "place to eat", "food places", "food spots",
         "taqueria", "taquerias", "pizzeria", "pizzerias", "pizza places",
         "pizza place", "pizza shops", "pizza shop", "food"]),
    "cafes": _n(
        "Cafe / coffee shop", "coffee shop", "cafe",
        ['["amenity"="cafe"]'],
        ["cafe", "cafes", "café", "cafés", "coffee shop", "coffee shops",
         "coffee house", "coffee houses", "coffeehouse", "coffeehouses",
         "coffee", "espresso bar", "espresso bars", "tea shop", "tea shops"]),
    "bars": _n(
        "Bar / pub", "bar", "bar",
        ['["amenity"="bar"]', '["amenity"="pub"]'],
        ["bar", "bars", "pub", "pubs", "tavern", "taverns", "saloon",
         "saloons", "brewpub", "brewpubs", "lounge", "lounges", "dive bar",
         "dive bars", "sports bar", "sports bars"]),
    "bakeries": _n(
        "Bakery", "bakery", "bakery",
        ['["shop"="bakery"]', '["shop"="pastry"]'],
        ["bakery", "bakeries", "bakers", "baker", "pastry shop",
         "pastry shops", "donut shop", "donut shops", "cake shop",
         "cake shops"]),
    "hair salons": _n(
        "Hair salon", "hair salon", "hair_salon",
        ['["shop"="hairdresser"]'],
        ["hair salon", "hair salons", "hairdresser", "hairdressers",
         "hair stylist", "hair stylists", "hairstylist", "hairstylists",
         "salon", "salons"]),
    "barbers": _n(
        "Barber shop", "barber shop", "barber_shop",
        ['["shop"="hairdresser"]["hairdresser"="barber"]', '["shop"="barber"]'],
        ["barber", "barbers", "barber shop", "barber shops", "barbershop",
         "barbershops"]),
    "nail salons": _n(
        "Nail salon", "nail salon", "nail_salon",
        ['["shop"="beauty"]["beauty"="nails"]', '["shop"="nails"]'],
        ["nail salon", "nail salons", "nail shop", "nail shops", "nails",
         "manicure", "manicurist", "manicurists", "nail spa", "nail spas"]),
    "beauty salons": _n(
        "Beauty salon / spa", "beauty salon", "beauty_salon",
        ['["shop"="beauty"]', '["shop"="massage"]', '["leisure"="spa"]'],
        ["beauty salon", "beauty salons", "beauty shop", "beauty shops",
         "spa", "spas", "day spa", "day spas", "med spa", "med spas",
         "massage", "massage parlor", "massage therapists",
         "esthetician", "estheticians", "lash studio", "lash studios",
         "beauty salons/spas", "beauty"]),
    "plumbers": _n(
        "Plumber", "plumber", "plumber",
        ['["craft"="plumber"]'],
        ["plumber", "plumbers", "plumbing", "plumbing company",
         "plumbing companies", "plumbing contractors"]),
    "electricians": _n(
        "Electrician", "electrician", "electrician",
        ['["craft"="electrician"]'],
        ["electrician", "electricians", "electrical contractor",
         "electrical contractors", "electrical company",
         "electrical companies"]),
    "hvac": _n(
        "HVAC contractor", "hvac contractor", None,
        ['["craft"="hvac"]'],
        ["hvac", "hvac company", "hvac companies", "hvac contractor",
         "hvac contractors", "heating and cooling", "heating and air",
         "air conditioning", "ac repair", "furnace repair", "heating",
         "hvac techs"]),
    "roofers": _n(
        "Roofer", "roofing contractor", "roofing_contractor",
        ['["craft"="roofer"]'],
        ["roofer", "roofers", "roofing", "roofing company",
         "roofing companies", "roofing contractor", "roofing contractors"]),
    "painters": _n(
        "Painter", "house painter", "painter",
        ['["craft"="painter"]'],
        ["painter", "painters", "house painter", "house painters",
         "painting company", "painting companies", "painting contractors",
         "painting contractor"]),
    "carpenters": _n(
        "Carpenter", "carpenter", None,
        ['["craft"="carpenter"]'],
        ["carpenter", "carpenters", "carpentry", "woodworker",
         "woodworkers", "cabinet maker", "cabinet makers"]),
    "locksmiths": _n(
        "Locksmith", "locksmith", "locksmith",
        ['["shop"="locksmith"]', '["craft"="locksmith"]'],
        ["locksmith", "locksmiths", "lock smith", "lock smiths"]),
    "dentists": _n(
        "Dentist", "dentist", "dentist",
        ['["amenity"="dentist"]', '["healthcare"="dentist"]'],
        ["dentist", "dentists", "dental office", "dental offices",
         "dental clinic", "dental clinics", "dental practice",
         "dental practices", "orthodontist", "orthodontists"]),
    "chiropractors": _n(
        "Chiropractor", "chiropractor", "chiropractor",
        ['["healthcare"="chiropractor"]',
         '["healthcare:speciality"="chiropractic"]'],
        ["chiropractor", "chiropractors", "chiropractic",
         "chiropractic office", "chiropractic offices", "chiro"]),
    "auto body": _n(
        "Auto body shop", "auto body shop", None,
        ['["shop"="car_repair"]["service:vehicle:body_repair"="yes"]',
         '["shop"="car_repair"]["car_repair"="bodywork"]',
         '["craft"="car_painter"]'],
        ["auto body", "auto body shop", "auto body shops", "body shop",
         "body shops", "collision repair", "collision shop",
         "collision shops", "collision center", "collision centers"]),
    "car wash": _n(
        "Car wash", "car wash", "car_wash",
        ['["amenity"="car_wash"]'],
        ["car wash", "car washes", "carwash", "carwashes", "auto detailing",
         "car detailing", "detailers", "detailing"]),
    "tire shops": _n(
        "Tire shop", "tire shop", None,
        ['["shop"="tyres"]'],
        ["tire shop", "tire shops", "tire store", "tire stores", "tires",
         "tire dealer", "tire dealers", "tyre shop", "tyre shops"]),
    "florists": _n(
        "Florist", "florist", "florist",
        ['["shop"="florist"]'],
        ["florist", "florists", "flower shop", "flower shops", "flowers",
         "flower store", "flower stores"]),
    "gyms": _n(
        "Gym / fitness", "gym", "gym",
        ['["leisure"="fitness_centre"]'],
        ["gym", "gyms", "fitness center", "fitness centers", "fitness centre",
         "fitness studio", "fitness studios", "health club", "health clubs",
         "crossfit", "boxing gym", "boxing gyms", "yoga studio",
         "yoga studios", "pilates studio", "pilates studios"]),
    "pet grooming": _n(
        "Pet groomer", "pet grooming", None,
        ['["shop"="pet_grooming"]'],
        ["pet grooming", "pet groomer", "pet groomers", "dog grooming",
         "dog groomer", "dog groomers", "groomer", "groomers"]),
    "veterinarians": _n(
        "Veterinarian", "veterinarian", "veterinary_care",
        ['["amenity"="veterinary"]'],
        ["veterinarian", "veterinarians", "vet", "vets", "vet clinic",
         "vet clinics", "veterinary clinic", "veterinary clinics",
         "animal hospital", "animal hospitals"]),
    "cleaning services": _n(
        "Cleaning service", "cleaning service", None, [],
        ["cleaning service", "cleaning services", "cleaners",
         "cleaning company", "cleaning companies", "house cleaning",
         "house cleaners", "maid service", "maid services", "janitorial",
         "janitorial services", "commercial cleaning"]),
    "tattoo shops": _n(
        "Tattoo shop", "tattoo shop", None,
        ['["shop"="tattoo"]'],
        ["tattoo shop", "tattoo shops", "tattoo parlor", "tattoo parlors",
         "tattoo parlour", "tattoo studio", "tattoo studios", "tattoo artists",
         "tattoo"]),
    "laundromats": _n(
        "Laundromat", "laundromat", "laundry",
        ['["shop"="laundry"]', '["amenity"="laundry"]'],
        ["laundromat", "laundromats", "laundry", "laundries",
         "coin laundry", "laundry mat", "laundry mats", "laundrymat"]),
    "dry cleaners": _n(
        "Dry cleaner", "dry cleaner", None,
        ['["shop"="dry_cleaning"]'],
        ["dry cleaner", "dry cleaners", "dry cleaning", "drycleaners"]),
    "auto repair": _n(
        "Auto repair shop", "auto repair shop", "car_repair",
        ['["shop"="car_repair"]', '["craft"="car_repair"]'],
        ["auto repair", "auto repair shop", "auto repair shops",
         "car repair", "car repair shop", "car repair shops", "mechanic",
         "mechanics", "auto shop", "auto shops", "auto mechanic",
         "auto mechanics", "garage", "garages", "repair shop",
         "repair shops", "oil change"]),
    "landscaping": _n(
        "Landscaper", "landscaping company", None,
        ['["craft"="gardener"]', '["craft"="landscaper"]'],
        ["landscaping", "landscaper", "landscapers", "landscaping company",
         "landscaping companies", "lawn care", "lawn service",
         "lawn services", "gardener", "gardeners", "lawn mowing"]),
    "snow removal": _n(
        "Snow removal", "snow removal service", None, [],
        ["snow removal", "snow plowing", "snow plow", "snow plows",
         "snowplow", "snow plowers", "snow removal services"]),
    "pressure washing": _n(
        "Pressure washing", "pressure washing service", None, [],
        ["pressure washing", "pressure washer", "pressure washers",
         "power washing", "power washer", "power washers",
         "pressure washing services"]),
}

AREAS: dict[str, BBox] = {
    # Milwaukee County plus the inner ring (Wauwatosa, West Allis, Greenfield,
    # Oak Creek, Franklin, the North Shore). Roughly 34 km N-S, 20 km E-W.
    "milwaukee, wi": BBox(south=42.842, west=-88.070, north=43.195, east=-87.820),
    # City of Chicago limits.
    "chicago, il": BBox(south=41.644, west=-87.940, north=42.023, east=-87.524),
}

DEFAULT_GRID = (4, 3)  # rows, cols for the starting tiles

US_STATE_NAMES: dict[str, str] = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas",
    "CA": "California", "CO": "Colorado", "CT": "Connecticut",
    "DE": "Delaware", "DC": "District of Columbia", "FL": "Florida",
    "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois",
    "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky",
    "LA": "Louisiana", "ME": "Maine", "MD": "Maryland",
    "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota",
    "MS": "Mississippi", "MO": "Missouri", "MT": "Montana",
    "NE": "Nebraska", "NV": "Nevada", "NH": "New Hampshire",
    "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York",
    "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio",
    "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania",
    "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota",
    "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont",
    "VA": "Virginia", "WA": "Washington", "WV": "West Virginia",
    "WI": "Wisconsin", "WY": "Wyoming",
}

# Lowercase state name or 2-letter code (also common short forms) -> code.
US_STATES: dict[str, str] = {}
for _code, _name in US_STATE_NAMES.items():
    US_STATES[_code.lower()] = _code
    US_STATES[_name.lower()] = _code
US_STATES.update({
    "d.c.": "DC", "washington dc": "DC", "washington d.c.": "DC",
    "calif": "CA", "cali": "CA", "mass": "MA", "penn": "PA", "wis": "WI",
    "wisc": "WI", "minn": "MN", "mich": "MI", "ill": "IL", "fla": "FL",
    "tex": "TX", "ariz": "AZ", "colo": "CO", "conn": "CT", "tenn": "TN",
    "ind": "IN", "okla": "OK", "ore": "OR", "wash": "WA", "n.y.": "NY",
})


def niche_config(niche: str) -> dict:
    key = niche.strip().lower()
    if key in NICHES:
        return NICHES[key]
    found = _ALIAS_TO_KEY.get(key)
    if found:  # an exact alias ("coffee shops"); free text stays free text
        return NICHES[found]
    return {"type": None, "query": niche.strip(), "osm": [], "label": niche.strip(),
            "aliases": []}


def area_bbox(city: str) -> BBox | None:
    return AREAS.get(city.strip().lower())


# alias -> niche key, longest aliases first so "hair salon" beats "salon".
_ALIAS_TO_KEY: dict[str, str] = {}
for _key, _cfg in NICHES.items():
    _ALIAS_TO_KEY.setdefault(_key, _key)
    for _a in _cfg["aliases"]:
        _ALIAS_TO_KEY.setdefault(_a, _key)
ALIASES_LONGEST_FIRST: list[str] = sorted(_ALIAS_TO_KEY, key=len, reverse=True)


def _clean(text: str) -> str:
    text = text.lower().replace("’", "'").replace("&", " and ")
    text = re.sub(r"[^\w'./ -]+", " ", text)
    return re.sub(r"\s+", " ", text).strip(" .-")


def alias_key(alias: str) -> str | None:
    """The niche key for an exact alias (already lowercase), or None."""
    return _ALIAS_TO_KEY.get(alias)


def fuzzy_niche(word: str, cutoff: float = 0.82) -> str | None:
    """Close match of one word or short phrase to an alias (typos)."""
    if len(word) < 4:
        return None
    hits = difflib.get_close_matches(word, ALIASES_LONGEST_FIRST, n=1, cutoff=cutoff)
    return _ALIAS_TO_KEY[hits[0]] if hits else None


def match_niche(text: str) -> str | None:
    """Canonical NICHES key for a phrase like "Coffee Shops" or "resturants".

    Tries, in order: the exact phrase, an alias contained in the phrase as
    whole words (longest first), then a close spelling match.
    """
    t = _clean(text or "")
    if not t:
        return None
    if t in _ALIAS_TO_KEY:
        return _ALIAS_TO_KEY[t]
    for alias in ALIASES_LONGEST_FIRST:
        if re.search(r"(?<![\w'])" + re.escape(alias) + r"(?![\w'])", t):
            return _ALIAS_TO_KEY[alias]
    whole = fuzzy_niche(t)
    if whole:
        return whole
    for word in t.split():
        hit = fuzzy_niche(word)
        if hit:
            return hit
    return None


def split_city_state(text: str) -> tuple[str, str | None]:
    """Split "austin tx" / "Madison, Wisconsin" into ("austin", "TX").

    Returns the city part unchanged in case and the 2-letter state code, or
    (text, None) if no state is at the end. A state on its own ("ohio")
    comes back as ("", "OH").
    """
    t = re.sub(r"\s+", " ", (text or "").strip()).strip(" ,.")
    if not t:
        return "", None
    if "," in t:
        city, _, tail = t.rpartition(",")
        code = US_STATES.get(tail.strip().lower().rstrip("."))
        if code is None:
            code = US_STATES.get(tail.strip().lower())
        if code:
            return city.strip(" ,"), code
    words = t.split(" ")
    for n in (3, 2, 1):
        if len(words) < n:
            continue
        tail = " ".join(words[-n:]).lower().strip(",")
        code = US_STATES.get(tail) or US_STATES.get(tail.rstrip("."))
        if code is None:
            continue
        # A bare 2-letter word only counts as a state after a city word
        # ("la" alone is Los Angeles, not Louisiana).
        if n == 1 and len(tail.rstrip(".")) <= 3 and len(words) == 1:
            continue
        return " ".join(words[:-n]).strip(" ,"), code
    return t, None


def title_city(city: str) -> str:
    """Title-case a city name: "st. louis" -> "St. Louis", "o'fallon" -> "O'Fallon"."""
    out = []
    for w in city.split():
        parts = re.split(r"([-'])", w)
        out.append("".join(p[:1].upper() + p[1:].lower() if p not in "-'" else p
                           for p in parts))
    s = " ".join(out)
    s = re.sub(r"\bMc([a-z])", lambda m: "Mc" + m.group(1).upper(), s)
    return s
