"""Statistics of the cars and ads in the database, for judging which ads look wrong (a price that is
a leasing fee, a mileage typo, a power that does not fit the model). They run on a local copy of the
database (scripts/maintenance/export_d1.py), never on production: a pass over the ads reads tens of
thousands of rows, and production D1 allows 5 million a day. The review MCP server (review_mcp.py)
puts these functions behind its tools.

An ad is "active" when its newest observation is not marked removed; its price and mileage are those
of that observation.
"""
import os
import re
import sqlite3
import statistics
import time
from datetime import date

import db

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COPY_PATH = os.environ.get("STATS_COPY_PATH") or os.path.join(ROOT, "local_copy.db")

MIN_SAMPLE = 8            # ads of a model needed before its median says anything
PRICE_HIGH, PRICE_LOW = 2.2, 0.45   # times the model's median price
POWER_LOW, POWER_HIGH = 0.75, 1.3   # times the model's median power
LOW_PRICE_PLN = 15000     # a car from 2010 or later for less is a fee, a part or a wreck
WIDE_MODELS = ("alpina", "w124", "w140", "w460", "w461", "w463")   # collected with any power: no norm to hold them to
LOW_KM_OLD = 3000         # a car from 2018 or earlier with fewer km than this is worth a look

ACTIVE_ADS = """
    SELECT o.vin, o.source, o.source_listing_id AS ad_id, o.source_url, o.title, o.price_pln, o.mileage_km,
           m.first_seen, v.car_id, v.make, v.model, v.variant, v.year, v.power_hp, v.engine_cc, v.fuel_type,
           v.origin_market, v.vin_status
    FROM listing_observations o
    JOIN (SELECT MAX(id) AS mid, MIN(first_seen_at) AS first_seen FROM listing_observations
          GROUP BY vin, source, source_listing_id) m ON o.id = m.mid
    JOIN vehicles v ON v.vin = o.vin
    WHERE o.removed_at IS NULL"""

# What an ad's text says that makes its price or its history not what it seems
TEXT_FLAGS = {
    "leasing takeover": r"odst[ąa]pi[ęe] leasing|przej[ęe]cie leasingu|cesj\w+ leasingu|cesja|\bodst[ęe]pne",
    "installment": r"\brata\b|zaliczk",
    "damaged": r"(?<!nie)(?<!bez )(?<!bez żadnych )(?<!brak )(?<!po )uszkodz\w*|do naprawy|do remontu|rozebran|na cz[ęe][śs]ci|wrak|z[łl]omow",
    "after accident": r"(?<!nie)(?<!bez )(po (wypadku|kolizji|szkodzie)|powypadkow\w*)",
    "auction import": r"licytacj|copart|iaai|aukcj\w+ (firm )?ubezpieczeniow",
}


def open_copy(path=None):
    """The local copy, read-only; None when it does not exist."""
    path = path or COPY_PATH
    if not os.path.exists(path):
        return None
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def copy_info(conn, path=None):
    path = path or COPY_PATH
    age_h = (time.time() - os.path.getmtime(path)) / 3600
    return {"path": path, "age_hours": round(age_h, 1),
            "cars": conn.execute("SELECT COUNT(*) FROM vehicles").fetchone()[0],
            "active_ads": len(active_ads(conn))}


def car_name(r):
    return f"#{db.car_label(r['car_id'])} {r['make']} {r['model']} {r['variant'] or ''}".strip()


def active_ads(conn):
    return conn.execute(ACTIVE_ADS).fetchall()


def _matches(row, words):
    text = f"{row['make']} {row['model']} {row['variant'] or ''}".lower()
    return all(w in text for w in words)


def select(rows, query):
    """The rows whose "make model variant" holds every word of the query (case ignored)."""
    words = (query or "").lower().split()
    return [r for r in rows if _matches(r, words)]


def _pct(values, p):
    values = sorted(values)
    return values[round(p * (len(values) - 1))]


def spread(values):
    """n, min, 10th percentile, median, 90th percentile, max; None for no values."""
    values = [v for v in values if v is not None]
    if not values:
        return None
    return {"n": len(values), "min": round(min(values)), "p10": round(_pct(values, .1)),
            "median": round(statistics.median(values)), "p90": round(_pct(values, .9)), "max": round(max(values))}


def list_models(conn):
    """Every make/model/variant: cars, active ads, median price of the active ads."""
    cars = {}
    for r in conn.execute("SELECT make, model, variant, COUNT(*) n FROM vehicles GROUP BY 1, 2, 3"):
        cars[(r["make"], r["model"], r["variant"])] = r["n"]
    ads = {}
    for r in active_ads(conn):
        ads.setdefault((r["make"], r["model"], r["variant"]), []).append(r["price_pln"])
    out = []
    for key, n in cars.items():
        prices = [p for p in ads.get(key, []) if p]
        out.append({"model": " ".join(x for x in key if x), "cars": n, "active_ads": len(ads.get(key, [])),
                    "median_price": round(statistics.median(prices)) if prices else None})
    return sorted(out, key=lambda m: -m["cars"])


def model_stats(conn, query):
    """What the database holds of the models matching the query: counts, price, mileage, year, power,
    where they come from, how many are marked damaged, and the median price per year."""
    ads = select(active_ads(conn), query)
    cars = [r for r in conn.execute("SELECT * FROM vehicles") if _matches(r, (query or "").lower().split())]
    if not cars:
        return None
    by_year = {}
    for r in ads:
        if r["price_pln"] and r["year"]:
            by_year.setdefault(r["year"], []).append(r["price_pln"])
    marked = {(r[0], r[1]) for r in conn.execute("SELECT source, source_listing_id FROM damaged_listings "
                                                  "WHERE COALESCE(dismissed, 0) = 0")}
    count = lambda key, rows: dict(sorted(_count(r[key] or "?" for r in rows).items(), key=lambda kv: -kv[1]))
    return {
        "variants": count_variants(cars), "cars": len(cars), "active_ads": len(ads),
        "price_pln": spread([r["price_pln"] for r in ads if r["price_pln"]]),
        "mileage_km": spread([r["mileage_km"] for r in ads if r["mileage_km"] is not None and r["mileage_km"] < 900000]),
        "year": spread([r["year"] for r in cars if r["year"]]),
        "power_hp": spread([r["power_hp"] for r in cars if r["power_hp"]]),
        "origin": count("origin_market", cars), "vin_status": count("vin_status", cars), "fuel": count("fuel_type", cars),
        "ads_marked_damaged": sum((r["source"], r["ad_id"]) in marked for r in ads),
        "median_price_by_year": {y: {"n": len(p), "median": round(statistics.median(p))} for y, p in sorted(by_year.items()) if len(p) >= 3},
    }


def _count(items):
    out = {}
    for x in items:
        out[x] = out.get(x, 0) + 1
    return out


def count_variants(cars):
    return _count(" ".join(x for x in (r["make"], r["model"], r["variant"]) if x) for r in cars)


def _medians(conn):
    """Median price (of active ads) and power (of cars) per make/model/variant with enough of them."""
    prices, powers = {}, {}
    for r in active_ads(conn):
        if r["price_pln"] and r["price_pln"] > 20000:
            prices.setdefault((r["make"], r["model"], r["variant"]), []).append(r["price_pln"])
    for r in conn.execute("SELECT make, model, variant, power_hp FROM vehicles WHERE power_hp > 0"):
        powers.setdefault((r[0], r[1], r[2]), []).append(r[3])
    keep = lambda d: {k: statistics.median(v) for k, v in d.items() if len(v) >= MIN_SAMPLE}
    return keep(prices), keep(powers)


def ad_flags(r, price_median, power_median):
    """Why an ad (a row of active_ads) looks wrong, as short Polish-free reasons; [] when nothing does."""
    flags = []
    price, km, year = r["price_pln"], r["mileage_km"], r["year"]
    if price and price_median:
        x = price / price_median
        if x > PRICE_HIGH or x < PRICE_LOW:
            flags.append(f"cena {round(price)} zł to {x:.1f}x mediany modelu ({round(price_median)} zł)")
    if price and price < LOW_PRICE_PLN and (year or 0) >= 2010:
        flags.append(f"cena {round(price)} zł dla auta z {year}: rata, opłata albo wrak?")
    if not price:
        flags.append("brak ceny")
    if km is None:
        flags.append("brak przebiegu")
    elif km >= 900000:
        flags.append(f"przebieg {km} km: wartość zastępcza?")
    elif km == 0 and (year or 0) < date.today().year:
        flags.append(f"przebieg 0 km dla auta z {year}")
    elif km < LOW_KM_OLD and 0 < (year or 0) <= 2018:
        flags.append(f"przebieg tylko {km} km dla auta z {year}")
    if not year or year < 1980 or year > date.today().year + 1:
        flags.append(f"rok {year}")
    pw = r["power_hp"]
    wide = any(w in f"{r['model']} {r['variant'] or ''} {r['make']}".lower() for w in WIDE_MODELS)
    if pw and power_median and not wide and (pw < POWER_LOW * power_median or pw > POWER_HIGH * power_median):
        flags.append(f"moc {pw} KM przy medianie modelu {round(power_median)} KM")
    return flags


def outliers(conn, query="", limit=30):
    """Active ads that look wrong, worst offenders (most reasons) first."""
    price_med, power_med = _medians(conn)
    found = []
    for r in select(active_ads(conn), query):
        key = (r["make"], r["model"], r["variant"])
        flags = ad_flags(r, price_med.get(key), power_med.get(key))
        if flags:
            found.append({"car": car_name(r), "year": r["year"], "price_pln": r["price_pln"], "mileage_km": r["mileage_km"],
                          "power_hp": r["power_hp"], "origin": r["origin_market"], "ad": r["source_url"], "reasons": flags})
    found.sort(key=lambda f: -len(f["reasons"]))
    return {"found": len(found), "shown": found[:limit]}


def text_flags(text):
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text or ""))
    return [name for name, pattern in TEXT_FLAGS.items() if re.search(pattern, text, re.I)]


def recent_accepted(conn, limit=110):
    """The last accepted ads (newest acceptance first) that a look at the numbers or the ad's text finds
    doubtful: price, mileage, year or power off the model's norm, a leasing takeover or installment in
    place of a price, damage words, an importer's offer; with whether the car already has a damage entry."""
    price_med, power_med = _medians(conn)
    rows = conn.execute("""
        SELECT p.id, p.source, p.source_listing_id AS ad_id, p.source_url, p.raw_title, p.raw_description, p.price_pln,
               p.mileage_km, p.import_offer, v.car_id, v.vin, v.make, v.model, v.variant, v.year, v.power_hp,
               v.origin_market,
               (SELECT COUNT(*) FROM condition_reports c WHERE c.vin = v.vin) AS history_entries,
               EXISTS (SELECT 1 FROM damaged_listings d WHERE d.source = p.source AND d.source_listing_id = p.source_listing_id
                       AND COALESCE(d.dismissed, 0) = 0) AS marked_damaged
        FROM pending_listings p JOIN vehicles v ON v.vin = p.vin
        WHERE p.status = 'approved' ORDER BY p.reviewed_at DESC, p.id DESC LIMIT ?""", (limit,)).fetchall()
    doubtful = []
    for r in rows:
        key = (r["make"], r["model"], r["variant"])
        reasons = ad_flags(r, price_med.get(key), power_med.get(key))
        words = text_flags((r["raw_title"] or "") + " " + (r["raw_description"] or ""))
        if r["import_offer"]:
            words.append("oferta importera")
        if words:
            reasons.append("w ogłoszeniu: " + ", ".join(dict.fromkeys(words)))
        if reasons:
            doubtful.append({"car": car_name(r), "ad": r["source_url"], "price_pln": r["price_pln"], "mileage_km": r["mileage_km"],
                             "marked_damaged": bool(r["marked_damaged"]), "damage_entries": r["history_entries"],
                             "reasons": reasons})
    return {"checked": len(rows), "doubtful": len(doubtful), "cars": doubtful}


def compare_car(conn, car_id):
    """One car against its model: where its ads' prices, its mileage and its power stand among the model's."""
    car = conn.execute("SELECT * FROM vehicles WHERE car_id = ?", (car_id,)).fetchone()
    if not car:
        return None
    key = (car["make"], car["model"], car["variant"])
    peers = [r for r in active_ads(conn) if (r["make"], r["model"], r["variant"]) == key]
    mine = [r for r in peers if r["vin"] == car["vin"]]

    def place(value, values):
        values = [v for v in values if v is not None]
        if value is None or len(values) < MIN_SAMPLE:
            return None
        return f"{round(100 * sum(v < value for v in values) / len(values))}. percentyl z {len(values)}"
    year_peers = [r for r in peers if r["year"] and car["year"] and abs(r["year"] - car["year"]) <= 2]
    return {"car": car_name({**dict(car)}), "year": car["year"], "power_hp": car["power_hp"],
            "power_among_model": place(car["power_hp"], [r["power_hp"] for r in peers]),
            "model_price_pln": spread([r["price_pln"] for r in peers if r["price_pln"]]),
            "same_years_price_pln": spread([r["price_pln"] for r in year_peers if r["price_pln"]]),
            "ads": [{"ad": r["source_url"], "price_pln": r["price_pln"], "mileage_km": r["mileage_km"],
                     "price_among_model": place(r["price_pln"], [p["price_pln"] for p in peers]),
                     "price_among_same_years": place(r["price_pln"], [p["price_pln"] for p in year_peers]),
                     "mileage_among_same_years": place(r["mileage_km"], [p["mileage_km"] for p in year_peers])} for r in mine]}
