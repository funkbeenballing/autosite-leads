import pytest

from autosite import presets
from autosite.nlq import parse_query

# (query, niche, niche_known, city, website, require_phone, source)
CASES = [
    ("Chicago restaurants without websites", "restaurants", True, "Chicago", "none", False, "auto"),
    ("restaurants in chicago", "restaurants", True, "Chicago", "none", False, "auto"),
    ("chicago, il coffee shops", "cafes", True, "Chicago, IL", "none", False, "auto"),
    ("plumbers in Austin TX with phone numbers", "plumbers", True, "Austin, TX", "none", True, "auto"),
    ("plumbers in Austin TX with a phone number", "plumbers", True, "Austin, TX", "none", True, "auto"),
    ("coffee shops near Madison, Wisconsin", "cafes", True, "Madison, WI", "none", False, "auto"),
    ("auto repair Milwaukee that have websites", "auto repair", True, "Milwaukee", "has", False, "auto"),
    ("auto repair Milwaukee", "auto repair", True, "Milwaukee", "none", False, "auto"),
    ("all bakeries in Denver", "bakeries", True, "Denver", "any", False, "auto"),
    ("all bakeries in Madison WI", "bakeries", True, "Madison, WI", "any", False, "auto"),
    ("hair salon in st. louis mo no website", "hair salons", True, "St. Louis, MO", "none", False, "auto"),
    ("find me roofers around kansas city", "roofers", True, "Kansas City", "none", False, "auto"),
    ("dog walkers in Boston", "dog walkers", False, "Boston", "none", False, "auto"),
    ("Boston dog walkers", "dog walkers", False, "Boston", "none", False, "auto"),
    ("chicago based resturatnts", "restaurants", True, "Chicago", "none", False, "auto"),
    ("resturants in chicago", "restaurants", True, "Chicago", "none", False, "auto"),
    ("electricians in denver co that don't have a website", "electricians", True, "Denver, CO", "none", False, "auto"),
    ("barbers in nyc using google", "barbers", True, "New York, NY", "none", False, "google"),
    ("nail salons in la with or without websites", "nail salons", True, "Los Angeles, CA", "any", False, "auto"),
    ("tattoo shops in Portland, Oregon from openstreetmap", "tattoo shops", True, "Portland, OR", "none", False, "osm"),
    ("show me dentists in Kansas City MO lacking a site", "dentists", True, "Kansas City, MO", "none", False, "auto"),
    ("pizza places in chicago with a phone number and no website", "restaurants", True, "Chicago", "none", True, "auto"),
    ("HVAC companies Phoenix AZ", "hvac", True, "Phoenix, AZ", "none", False, "auto"),
    ("car washes in salt lake city ut", "car wash", True, "Salt Lake City, UT", "none", False, "auto"),
    ("landscapers near Green Bay, WI", "landscaping", True, "Green Bay, WI", "none", False, "auto"),
    ("vets in Sioux Falls SD with phones", "veterinarians", True, "Sioux Falls, SD", "none", True, "auto"),
    ("gyms in Chicago that don't have a website", "gyms", True, "Chicago", "none", False, "auto"),
    ("Florists in Tampa, Florida regardless of website", "florists", True, "Tampa, FL", "any", False, "auto"),
    ("bars in milwaukee wi with websites", "bars", True, "Milwaukee, WI", "has", False, "auto"),
    ("locksmiths in Omaha, NE w/o a website", "locksmiths", True, "Omaha, NE", "none", False, "auto"),
]


@pytest.mark.parametrize("q,niche,known,city,website,phone,source", CASES)
def test_phrasings(q, niche, known, city, website, phone, source):
    p = parse_query(q)
    assert (p.niche, p.niche_known, p.city, p.website, p.require_phone, p.source) == \
        (niche, known, city, website, phone, source), p


def test_unknown_niche_warns_but_keeps_text():
    p = parse_query("dog walkers in Boston")
    assert p.niche == "dog walkers" and not p.niche_known
    assert any("isn't a business type I know" in w for w in p.warnings)


def test_known_queries_have_no_warnings():
    for q in ("Chicago restaurants without websites", "plumbers in Austin TX with phone numbers"):
        assert parse_query(q).warnings == []


def test_missing_city_and_niche_warn():
    p = parse_query("plumbers")
    assert p.city is None and any("city" in w for w in p.warnings)
    assert parse_query("").warnings
    p = parse_query("restaurants in ohio")
    assert p.city is None and any("state, not a city" in w for w in p.warnings)


def test_to_dict_is_json_ready():
    import json
    d = parse_query("restaurants in chicago").to_dict()
    json.dumps(d)
    assert d["niche_label"] == "Restaurant" and d["osm_supported"] is True
    assert set(d) >= {"raw", "niche", "niche_known", "city", "website",
                      "require_phone", "source", "warnings"}


def test_match_niche_and_states():
    assert presets.match_niche("Coffee Shops") == "cafes"
    assert presets.match_niche("best hair salon around") == "hair salons"
    assert presets.match_niche("plumbrs") == "plumbers"
    assert presets.match_niche("dog walkers") is None
    assert presets.US_STATES["illinois"] == "IL" and presets.US_STATES["il"] == "IL"
    assert presets.split_city_state("austin tx") == ("austin", "TX")
    assert presets.split_city_state("Madison, Wisconsin") == ("Madison", "WI")
    assert presets.split_city_state("la") == ("la", None)


def test_every_niche_is_well_formed():
    for key, cfg in presets.NICHES.items():
        assert {"type", "query", "osm", "label", "aliases"} <= set(cfg), key
        assert all(a == a.lower() for a in cfg["aliases"]), key
        assert presets.match_niche(key) == key, key
        for tag in cfg["osm"]:
            assert tag.startswith('["') and tag.endswith('"]'), tag


# ---------------------------------------------------------------- review fixes

STATE_AND_SUFFIX_CASES = [
    ("dentists in Portland, OR", "dentists", "Portland, OR"),
    ("plumbers in Portland ME", "plumbers", "Portland, ME"),
    ("plumbers in Gary, IN", "plumbers", "Gary, IN"),
    ("plumbers in Gary IN", "plumbers", "Gary, IN"),
    ("restaurants in Salem, OR without websites", "restaurants", "Salem, OR"),
    ("portland, or restaurants", "restaurants", "Portland, OR"),
    ("restaurants Portland OR", "restaurants", "Portland, OR"),
    ("Chicago-based restaurants", "restaurants", "Chicago"),
    ("chicago based resturatnts with no websites", "restaurants", "Chicago"),
    ("restaurant in chicago 60614", "restaurants", "Chicago"),
    ("restaurants in chicago, il 60614-1234", "restaurants", "Chicago, IL"),
    ("Chicagoland restaurants", "restaurants", "Chicago"),
    ("restaurants in the chicago metro area", "restaurants", "Chicago"),
]


@pytest.mark.parametrize("q,niche,city", STATE_AND_SUFFIX_CASES)
def test_states_that_are_words_and_city_suffixes(q, niche, city):
    p = parse_query(q)
    assert (p.niche, p.city) == (niche, city), p
    assert p.keyword is None and p.warnings == []


def test_plain_in_or_me_are_not_states():
    assert parse_query("plumbers near me").city is None
    p = parse_query("restaurants in chicago or cafes")
    assert p.city and "Or" not in p.city.split()[-1:]
    assert parse_query("plumbers in").city is None


KEYWORD_CASES = [
    ("mexican restaurants chicago", "Chicago", "mexican"),
    ("chinese restaurants in chicago", "Chicago", "chinese"),
    ("food trucks chicago", "Chicago", "food truck"),
    ("mexican restaurants Sioux Falls SD", "Sioux Falls, SD", "mexican"),
    ("tacos restaurants chicago", "Chicago", "tacos"),
]


@pytest.mark.parametrize("q,city,keyword", KEYWORD_CASES)
def test_descriptive_words_become_keyword_not_city(q, city, keyword):
    p = parse_query(q)
    assert p.niche == "restaurants" and p.niche_known
    assert p.city == city and p.keyword == keyword
    assert f"I can't narrow by '{keyword}' yet, so this shows all restaurants." in p.warnings
    assert p.to_dict()["keyword"] == keyword


def test_pizza_places_alone_is_restaurants_without_garbage_city():
    p = parse_query("pizza places")
    assert p.niche == "restaurants" and p.city is None and p.keyword is None


def test_guessed_multiword_city_asks_for_confirmation():
    p = parse_query("mexican restaurants Sioux Falls SD")
    assert "Is the city right: 'Sioux Falls, SD'?" in p.warnings
    # Well-known cities and explicit "in" need no question.
    assert not any("Is the city right" in w for w in parse_query("roofers kansas city").warnings)
    assert not any("Is the city right" in w
                   for w in parse_query("roofers in Sioux Falls SD").warnings)
