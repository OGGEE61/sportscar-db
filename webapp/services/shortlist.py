"""The /dla-mnie page: active ads of the models the user is looking to buy, as a nice car to drive, not
a project: up to MAX_KM, up to PRICE_WISH (to PRICE_SHOW, marked as one to haggle over), no damage, not
from North America, best equipped first.

WATCH names the models (one chip each). An ad is left out when it is marked damaged, its car has a
damage in its history, the ad tells of a past damage, it is an importer's offer, or the car comes
from the USA or Canada (presumed damaged): the page counts how many it left out. Equipment is read
from the ad's equipment list, title and the start of its description by looking for known options
(EQUIPMENT); more of them, higher on the page.
"""
import re
from datetime import datetime, timezone

from validation import OVERSEAS_ORIGINS
from webapp.helpers import damaged_ad_sql

MAX_KM = 100000
PRICE_WISH = 250000          # what the user wants to pay at most
PRICE_SHOW = 275000          # shown too, marked: the price may come down
SORTS = ("new", "oldest", "equipment", "price")
PAGE_SIZE = 30                # ads per load: one query for their markers, a light page
LOOKBACK_DAYS = 30           # an ad not seen for this long is gone, whatever its last sighting said
DESCRIPTION_CHARS = 1500

# key, label, model_id (the index the query starts from), and what tells the entries of one model apart
WATCH = [
    {"key": "m340i", "model_id": "m340i_g20", "label": "M340i", "model": "Seria 3", "variant": "M340i G20"},
    {"key": "x3", "model_id": "x3_m40i_g01", "label": "X3 M40i", "model": "X3", "variant": "M40i G01"},
    {"key": "m240i_f22", "model_id": "m240i", "label": "M240i F22", "model": "Seria 2", "variant": "M240i", "year_to": 2021},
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
       v.make, v.model, v.variant, v.year, v.power_hp, v.photo, v.origin_market,
       p.past_damage, p.import_offer, p.first_owner, p.registered_in_pl, p.equipment, p.ai_equipment,
       SUBSTR(p.raw_description, 1, {chars}) AS description,
       """ + damaged_ad_sql("o") + """ AS damaged,
       EXISTS (SELECT 1 FROM condition_reports cr WHERE cr.vin = o.vin AND cr.accident_free = 0) AS damage_history
FROM vehicles v
CROSS JOIN pending_listings p ON p.vin = v.vin AND p.status = 'approved' AND p.source_listing_id IS NOT NULL
JOIN listing_observations o ON o.id = (
    SELECT x.id FROM listing_observations x
    WHERE x.source = p.source AND x.source_listing_id = p.source_listing_id AND x.excluded_reason IS NULL
    ORDER BY x.observed_at DESC, x.id DESC LIMIT 1)
WHERE v.model_id IN ({model_ids}) AND o.removed_at IS NULL AND o.price_pln > 0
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
    """The latest sighting of every active ad of a watched model (one query)."""
    model_ids = ", ".join(f"'{m}'" for m in sorted({w["model_id"] for w in WATCH}))
    sql = (LISTINGS_SQL.replace("{chars}", str(DESCRIPTION_CHARS)).replace("{watched}", _watched_sql())
           .replace("{model_ids}", model_ids))
    return [dict(r) for r in conn.execute(sql, (f"-{LOOKBACK_DAYS} days",)).fetchall()]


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


def shortlist(listings, model="all", sort="new"):
    """{"items", "counts" per model, "left_out" (ads within the price and mileage left out for a damage
    or an origin), "total"} for the chosen model chip and sort. An ad without a mileage stays, marked."""
    newest = {}
    for item in listings:                        # a car sold on two sites shows once: its cheapest ad
        held = newest.get(item["vin"])
        if not held or item["price_pln"] < held["price_pln"]:
            newest[item["vin"]] = item
    counts = {w["key"]: 0 for w in WATCH}
    hidden, items = 0, []
    for item in newest.values():
        key = model_key(item)
        if key is None or item["price_pln"] > PRICE_SHOW or (item["mileage_km"] or 0) > MAX_KM:
            continue
        if left_out(item):
            hidden += 1
            continue
        counts[key] += 1
        if model != "all" and key != model:
            continue
        options, signs = equipment_of(item)
        items.append(dict(item, model_key=key, options=options, signs=signs, score=len(options) + len(signs),
                          haggle=item["price_pln"] > PRICE_WISH, age_days=age_days(item["listed_at"]),
                          price_change=price_change(item)))
    sort = sort if sort in SORTS else "new"
    # Longest listed first = the oldest first sighting; an ad with no known start goes last either way
    known = [d for d in items if d["listed_at"]]
    unknown = [d for d in items if not d["listed_at"]]
    keys = {"new": lambda d: d["listed_at"], "oldest": lambda d: d["listed_at"],
            "equipment": lambda d: (d["score"], d["listed_at"]), "price": lambda d: d["price_pln"]}
    known.sort(key=keys[sort], reverse=sort != "oldest")
    items = known + unknown
    return {"items": items, "counts": counts, "left_out": hidden, "total": sum(counts.values())}
