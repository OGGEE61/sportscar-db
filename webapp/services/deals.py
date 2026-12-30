"""A listing's price against the market (the scores on the Dla mnie page, webapp/services/shortlist.py).

The market is the latest sighting of every listing seen in the last COMPARE_DAYS days, sold ones
included: a listing's price is compared with the median price of the same make, model and variant
from model years close to it (YEAR_WINDOWS), and only when there are at least MIN_COMPARABLES other
cars to compare with. A car counts once (its newest listing), so a car relisted on another site does
not vote twice, and the listing never votes on itself. Damaged cars (sold as damaged, or with a damage
in their history) are neither compared nor part of the market.
"""
import statistics
from collections import defaultdict

from webapp.helpers import car_flags_sql

COMPARE_DAYS = 180
MIN_COMPARABLES = 5
# Model years compared, widened one step at a time until there are MIN_COMPARABLES cars. Never
# wider: one variant can span decades (a 1990 and a 2020 G-Class) and their prices say nothing
# about each other.
YEAR_WINDOWS = (1, 2, 3)
DEAL_BELOW = -0.10   # at least 10% under the median: a deal
PRICEY_ABOVE = 0.10  # over 10% above the median: expensive
FLAGS_CHUNK = 50   # D1 refuses a query with more than ~100 bound variables


def add_flags(conn, items: list) -> list:
    """The cars' markers (webapp.helpers.car_flags_sql) for the listings shown, in a query per
    FLAGS_CHUNK cars: only for the cars shown, not for every listing loaded as the market."""
    vins = sorted({d["vin"] for d in items})
    if not vins:
        return items
    flags = {}
    for i in range(0, len(vins), FLAGS_CHUNK):
        chunk = vins[i:i + FLAGS_CHUNK]
        rows = conn.execute("SELECT v.vin, " + car_flags_sql("v") + " FROM vehicles v WHERE v.vin IN ("
                            + ",".join("?" * len(chunk)) + ")", chunk).fetchall()
        flags.update({r["vin"]: dict(r) for r in rows})
    return [dict(d, **flags.get(d["vin"], {})) for d in items]


def _damaged(item) -> bool:
    """Sold as damaged, or damaged in its history (a condition report, e.g. from a VIN check)."""
    return bool(item.get("damaged") or item.get("damage_history"))


def market(listings: list) -> dict:
    """(make, model, variant) -> [(year, price, vin)], one entry per car (its newest listing)."""
    newest = {}
    for item in listings:
        if _damaged(item):
            continue
        held = newest.get(item["vin"])
        if not held or (item["observed_at"] or "") > (held["observed_at"] or ""):
            newest[item["vin"]] = item
    groups = defaultdict(list)
    for item in newest.values():
        groups[(item["make"], item["model"], item["variant"])].append((item["year"], item["price_pln"], item["vin"]))
    return groups


def compare(item: dict, groups: dict):
    """{"median", "diff" (fraction, negative = cheaper), "count", "basis"} or None when there are
    too few comparable cars (or the car is damaged)."""
    if _damaged(item):
        return None
    others = [(y, p) for y, p, vin in groups.get((item["make"], item["model"], item["variant"]), [])
              if vin != item["vin"]]
    year = item.get("year")
    if not year:
        return None
    for window in YEAR_WINDOWS:
        prices = [p for y, p in others if y and abs(y - year) <= window]
        if len(prices) >= MIN_COMPARABLES:
            break
    else:
        return None
    basis = f"rocznik ±{window}"
    median = statistics.median(prices)
    return {"median": round(median), "diff": item["price_pln"] / median - 1, "count": len(prices), "basis": basis}


def verdict(diff):
    """'deal', 'fair', 'pricey' or None (no comparison)."""
    if diff is None:
        return None
    return "deal" if diff <= DEAL_BELOW else "pricey" if diff > PRICEY_ABOVE else "fair"
