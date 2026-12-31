"""The /dla-mnie page: active ads of the models the user is looking to buy, as a nice car to drive, not
a project: up to MAX_KM, up to PRICE_WISH (to PRICE_SHOW, marked as one to haggle over), no damage, not
from North America, the best scored first.

WATCH names the models (one chip each). An ad is left out when it is marked damaged, its car has a
damage in its history, the ad tells of a past damage, it is an importer's offer, or the car comes
from the USA or Canada (presumed damaged; a BMW also by its VIN): the page counts how many it left out. Equipment is read
from the ad's equipment list, title and the start of its description by looking for known options
(EQUIPMENT).

Each ad gets points (score_parts) for a price under the market (webapp.services.deals: the median of
the same model's ads from the last COMPARE_DAYS days, sold ones included), a low mileage, being close
to Poznań and a rich equipment; the page sorts by their sum. One query loads the watched models' ads
of those days: the sold ones are the market, the active ones the list.
"""
import re
from datetime import datetime, timedelta, timezone

from validation import OVERSEAS_ORIGINS, is_north_american_bmw_vin
from webapp.helpers import damaged_ad_sql
from webapp.regions import km_from_poznan, place_name, resolve_region
from webapp.services import deals

MAX_KM = 100000
PRICE_WISH = 250000          # what the user wants to pay at most
PRICE_SHOW = 275000          # shown too, marked: the price may come down
SORTS = ("score", "new", "oldest", "deal", "near", "equipment", "price")
RANGES = {"all": None, "woj": None, "100": 100, "50": 50}   # km from Poznań; "woj": in Wielkopolska
PAGE_SIZE = 30                # ads per load: one query for their markers, a light page
LOOKBACK_DAYS = 30           # an ad not seen for this long is gone, whatever its last sighting said
DESCRIPTION_CHARS = 1500

# Points for what makes an ad worth a look, summed into its score (score_parts)
PRICE_POINTS = ((-0.15, 3), (-0.10, 2), (-0.05, 1))   # at least this far under the market median
PRICEY = (0.10, -1)                                   # more than 10% over it
TOO_CHEAP = -0.30    # further under the median the price is a leasing transfer fee, a damaged car or a lure: no points
MILEAGE_POINTS = ((30000, 3), (50000, 2), (75000, 1))  # under this many km
NEW_CAR_KM = 1000    # under this a car older than a year has a mistyped mileage: no points
DISTANCE_POINTS = ((50, 3), (100, 2), (200, 1))        # at most this far from Poznań
REGION_POINTS = 1                                     # in Wielkopolska, the place not in the distance table
EQUIPMENT_POINTS = ((8, 2), (5, 1))                    # at least this many options and good signs

# key, label, model_id (the index the query starts from), and what tells the entries of one model apart
WATCH = [
    {"key": "m340i", "model_id": "m340i_g20", "label": "M340i", "model": "Seria 3", "variant": "M340i G20"},
    {"key": "x3", "model_id": "x3_m40i_g01", "label": "X3 M40i", "model": "X3", "variant": "M40i G01"},
    {"key": "m240i_f22", "model_id": "m240i_f22", "label": "M240i F22", "model": "Seria 2", "variant": "M240i", "year_to": 2021},
    {"key": "m2c", "model_id": "m2_f87", "label": "M2 Competition", "model": "M2", "variant": "F87", "power_from": 405},
    {"key": "rs4", "model_id": "rs4_b9", "label": "RS4 B9", "model": "RS4", "variant": "B9 Avant"},
    {"key": "rs3", "model_id": "rs3_8v", "label": "RS3 8V FL", "model": "RS3", "variant": "8V", "year_from": 2017},
]
WATCH_KEYS = [w["key"] for w in WATCH]

# What makes a car better equipped: label shown, and the words that say it
EQUIPMENT = [
    ("Head-Up", r"head[- ]?up|\bhud\b|wy[śs]wietlacz przezierny"),
    ("Nagłośnienie premium", r"harman|bang\s*&?\s*olufsen|\bb\s?&\s?o\b|bowers|burmester"),
    ("Dach panoramiczny", r"panoram|szyberdach|szyber|dach otwierany"),
    ("Kamery", r"kamer\w+ (360|cofania)|surround view|kamera 360|widok 360"),
    ("Światła Matrix/Laser", r"matrix|laser|adaptacyjne (led|światła)|adaptive led"),
    ("Skóra", r"sk[óo]r[aąy]|vernasca|merino|nappa|alcantara"),
    ("Fotele sportowe", r"fotele (sportowe|m\b)|sportowe fotele|sportsitze|bucket|fotele rs"),
    ("Pakiet M / RS / Competition", r"pakiet m\b|m pro|m sport|competition|pakiet rs|rs design|carbon|ceramiczn"),
    ("Zawieszenie adaptacyjne", r"zawieszenie adaptacyjne|adaptacyjne zawieszenie|dynamic ride|adaptive m|magnetic ride|dcc"),
    ("Fotele wentylowane/masaż", r"wentylowan|masa[żz]|klimatyzowane fotele"),
    ("Szpera / mechaniczny dyferencjał", r"szpera|dyferencja[łl]|mechaniczny"),
    ("Wydech sportowy", r"wydech|exhaust|akrapovi|klap\w+ wydechow"),
    ("Asystenci jazdy", r"adaptacyjny tempomat|tempomat adaptacyjny|\bacc\b|driving assistant|asystent pasa|lane assist"),
    ("Hamulce sportowe", r"hamulce (sportowe|m\b)|m sport brakes|hamulce ceramiczne"),
]
GOOD_SIGNS = [
    ("Bezwypadkowy", r"(?<!nie)bezwypadk|bezkolizyj|nie ?kolizyjn|nigdy nie (uczestniczy|by[łl])"),
    ("Serwis ASO", r"\baso\b|serwis (w )?(aso|salon)|serwisowan\w+ w aso|serwis bmw|serwis audi|serwis mercedes"),
    ("1. właściciel", r"pierwszy w[łl]a[śs]ciciel|1[\. ]?\s?w[łl]a[śs]ciciel|jeden w[łl]a[śs]ciciel"),
]

LISTINGS_SQL = """
SELECT o.vin, o.source, o.source_listing_id, o.source_url, o.title, o.price_pln, o.mileage_km,
       o.location_city, o.location_region, o.observed_at,
       (SELECT f.observed_at FROM listing_observations f
        WHERE f.source = p.source AND f.source_listing_id = p.source_listing_id AND f.excluded_reason IS NULL
        ORDER BY f.observed_at LIMIT 1) AS listed_at,
       (SELECT f.price_pln FROM listing_observations f
        WHERE f.source = p.source AND f.source_listing_id = p.source_listing_id AND f.excluded_reason IS NULL
          AND f.price_pln > 0
        ORDER BY f.observed_at LIMIT 1) AS first_price,
       o.removed_at, v.make, v.model, v.variant, v.year, v.power_hp, v.photo, v.origin_market,
       p.past_damage, p.import_offer, p.first_owner, p.registered_in_pl, p.equipment, p.ai_equipment,
       CASE WHEN o.removed_at IS NULL THEN SUBSTR(p.raw_description, 1, {chars}) END AS description,
       """ + damaged_ad_sql("o") + """ AS damaged,
       EXISTS (SELECT 1 FROM condition_reports cr WHERE cr.vin = o.vin AND cr.accident_free = 0) AS damage_history
FROM vehicles v
CROSS JOIN pending_listings p ON p.vin = v.vin AND p.status = 'approved' AND p.source_listing_id IS NOT NULL
JOIN listing_observations o ON o.id = (
    SELECT x.id FROM listing_observations x
    WHERE x.source = p.source AND x.source_listing_id = p.source_listing_id AND x.excluded_reason IS NULL
    ORDER BY x.observed_at DESC, x.id DESC LIMIT 1)
WHERE v.model_id IN ({model_ids}) AND o.price_pln > 0
  AND o.observed_at >= datetime('now', ?) AND ({watched})
"""


def _watched_sql():
    parts = []
    for w in WATCH:
        cond = f"(v.model = '{w['model']}' AND v.variant = '{w['variant']}'"
        if "year_from" in w:
            cond += f" AND v.year >= {w['year_from']}"
        if "year_to" in w:
            cond += f" AND v.year <= {w['year_to']}"
        if "power_from" in w:
            cond += f" AND v.power_hp >= {w['power_from']}"
        parts.append(cond + ")")
    return " OR ".join(parts)


def load_listings(conn):
    """The latest sighting of every ad of a watched model seen in the last COMPARE_DAYS days, sold ones
    too (the market); only the active ones carry their description (one query)."""
    model_ids = ", ".join(f"'{m}'" for m in sorted({w["model_id"] for w in WATCH}))
    sql = (LISTINGS_SQL.replace("{chars}", str(DESCRIPTION_CHARS)).replace("{watched}", _watched_sql())
           .replace("{model_ids}", model_ids))
    return [dict(r) for r in conn.execute(sql, (f"-{deals.COMPARE_DAYS} days",)).fetchall()]


def model_key(item):
    """The WATCH entry an ad's car belongs to (None when it matches none)."""
    for w in WATCH:
        if (item["model"] == w["model"] and item["variant"] == w["variant"]
                and (item["year"] or 0) >= w.get("year_from", 0) and (item["year"] or 9999) <= w.get("year_to", 9999)
                and (item["power_hp"] or 0) >= w.get("power_from", 0)):
            return w["key"]
    return None


def left_out(item):
    """Why an ad does not suit someone who wants a car without a past (Polish), or None."""
    if item.get("damaged"):
        return "ogłoszenie z oznaczeniem uszkodzonego"
    if item.get("damage_history"):
        return "szkoda w historii auta"
    if item.get("past_damage"):
        return "ogłoszenie mówi o przebytej szkodzie"
    if item.get("import_offer"):
        return "oferta importera"
    if item.get("origin_market") in OVERSEAS_ORIGINS:
        return "auto z USA lub Kanady"
    if is_north_american_bmw_vin(item.get("vin"), item.get("year")):
        return "VIN z rynku Ameryki Północnej"
    return None


def _text(item):
    return " ".join(str(item.get(k) or "") for k in ("title", "equipment", "ai_equipment", "description"))


def equipment_of(item):
    """The known options the ad names and the good signs in it: (options, signs)."""
    text = _text(item)
    signs = [label for label, pattern in GOOD_SIGNS if re.search(pattern, text, re.I)]
    if item.get("first_owner") == 1:
        signs.append("1. właściciel")
    return [label for label, pattern in EQUIPMENT if re.search(pattern, text, re.I)], list(dict.fromkeys(signs))


def age_days(stamp, now=None):
    """Whole days since a 'YYYY-MM-DD HH:MM:SS' UTC stamp (the ad's first sighting), or None."""
    try:
        now = now or datetime.now(timezone.utc).replace(tzinfo=None)
        return max(0, (now - datetime.strptime(stamp[:19], "%Y-%m-%d %H:%M:%S")).days)
    except (TypeError, ValueError):
        return None


def price_change(item):
    """How the ad's price moved since its first sighting: {"from": the first price, "pct": the change in
    percent}, or None when it has not changed."""
    first, now = item.get("first_price"), item.get("price_pln")
    if not first or not now or first == now:
        return None
    return {"from": first, "pct": round((now - first) / first * 100, 1)}


def _first(tiers, reached):
    """The points of the first tier whose bound the value reaches, else 0."""
    return next((points for bound, points in tiers if reached(bound)), 0)


def score_parts(item, this_year=None):
    """[(label, points)] for the price against the market, the mileage, the distance from Poznań and the
    equipment: what earns or costs points, and a warning (0 points) for a price too low to trust."""
    parts = []
    if cmp := item.get("cmp"):
        diff, pct = cmp["diff"], round(cmp["diff"] * 100)
        label = f"cena {'+' if pct > 0 else '−' if pct < 0 else ''}{abs(pct)}% wobec rynku"
        if diff < TOO_CHEAP:
            parts.append((label + ": podejrzanie tanio (cesja? szkoda?)", 0))
        elif points := PRICEY[1] if diff > PRICEY[0] else _first(PRICE_POINTS, lambda bound: diff <= bound):
            parts.append((label, points))
    mileage = item.get("mileage_km")
    this_year = this_year or datetime.now(timezone.utc).year
    mistyped = mileage is not None and mileage < NEW_CAR_KM and (item.get("year") or this_year) < this_year - 1
    if mileage is not None and not mistyped and (points := _first(MILEAGE_POINTS, lambda bound: mileage < bound)):
        parts.append((f"{round(mileage / 1000)} tys. km" if mileage >= NEW_CAR_KM else f"{mileage} km", points))
    km = item.get("km")
    if km is not None:
        if points := _first(DISTANCE_POINTS, lambda bound: km <= bound):
            parts.append(("w Poznaniu" if km == 0 else f"{km} km od Poznania", points))
    elif item.get("in_region"):
        parts.append(("Wielkopolska", REGION_POINTS))
    found = len(item.get("options", [])) + len(item.get("signs", []))
    if points := _first(EQUIPMENT_POINTS, lambda bound: found >= bound):
        parts.append(("bogate wyposażenie", points))
    return parts


def _in_range(item, range_key):
    if range_key == "woj":
        return item["in_region"]
    limit = RANGES.get(range_key)
    return limit is None or (item["km"] is not None and item["km"] <= limit)


def shortlist(listings, model="all", sort="score", range_key="all", now=None):
    """{"items", "counts" per model, "left_out" (ads within the price and mileage left out for a damage
    or an origin), "total"} for the chosen model chip, distance and sort. The listings are the market;
    the ads seen in the last LOOKBACK_DAYS and not removed are the list. An ad without a mileage stays,
    marked."""
    now = now or datetime.now(timezone.utc).replace(tzinfo=None)
    since = (now - timedelta(days=LOOKBACK_DAYS)).strftime("%Y-%m-%d %H:%M:%S")
    groups = deals.market(listings)
    newest = {}
    for item in listings:                        # a car sold on two sites shows once: its cheapest ad
        if item.get("removed_at") or (item.get("observed_at") or "") < since:
            continue
        held = newest.get(item["vin"])
        if not held or item["price_pln"] < held["price_pln"]:
            newest[item["vin"]] = item
    range_key = range_key if range_key in RANGES else "all"
    counts = {w["key"]: 0 for w in WATCH}
    hidden, items = 0, []
    for item in newest.values():
        key = model_key(item)
        if key is None or item["price_pln"] > PRICE_SHOW or (item["mileage_km"] or 0) > MAX_KM:
            continue
        place = dict(km=km_from_poznan(item.get("location_city")), place=place_name(item.get("location_city")) or None,
                     in_region=resolve_region(item.get("location_region"), item.get("location_city")) == "PL-WP")
        if not _in_range(place, range_key):
            continue
        if left_out(item):
            hidden += 1
            continue
        counts[key] += 1
        if model != "all" and key != model:
            continue
        options, signs = equipment_of(item)
        cmp = deals.compare(item, groups)
        d = dict(item, **place, model_key=key, options=options, signs=signs, cmp=cmp,
                 verdict=deals.verdict(cmp["diff"] if cmp else None), haggle=item["price_pln"] > PRICE_WISH,
                 age_days=age_days(item["listed_at"], now), price_change=price_change(item))
        d["score_parts"] = score_parts(d, now.year)
        d["score"] = sum(points for _, points in d["score_parts"])
        items.append(d)
    sort = sort if sort in SORTS else "score"
    # Longest listed first = the oldest first sighting; an ad with no known start goes last either way
    known = [d for d in items if d["listed_at"]]
    unknown = [d for d in items if not d["listed_at"]]
    keys = {"new": lambda d: d["listed_at"], "oldest": lambda d: d["listed_at"],
            "equipment": lambda d: (len(d["options"]) + len(d["signs"]), d["listed_at"]), "price": lambda d: d["price_pln"],
            "score": lambda d: (d["score"], d["listed_at"])}
    if sort in ("deal", "near"):                 # what cannot be told goes last
        value = (lambda d: d["cmp"]["diff"] if d["cmp"] else None) if sort == "deal" else (lambda d: d["km"])
        items.sort(key=lambda d: (value(d) is None, value(d) if value(d) is not None else 0, d["price_pln"]))
    else:
        known.sort(key=keys[sort], reverse=sort != "oldest")
        items = known + unknown
    return {"items": items, "counts": counts, "left_out": hidden, "total": sum(counts.values())}
