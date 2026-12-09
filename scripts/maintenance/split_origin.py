"""Fill vehicles.imported_from (the country a car was brought to Poland from) for the cars stored before
migration 40, and list the cars whose origin market looks like a route rather than a version.

- imported_from: from the car's ads (validation.import_country_from_text, the newest ad that names a
  country wins); a car with origin "Polska" and no country in its ads gets NOT_IMPORTED. Cars a
  person decided (imported_from_checked_at) and cars that have one already are left alone.
- origin_market is not changed here. A car stored as "Japonia" whose VIN and ads, read by today's
  rules (market_resolver.resolve_market: a Japanese route alone no longer makes a Japanese version),
  give another market is only listed, for a person to decide with set_origin_market. One whose VIN
  and ads tell no version keeps "Japonia" (most were sold new there).

Usage: python scripts/maintenance/split_origin.py [--yes]
Without --yes nothing is written. Writes to the backend selected by DB_BACKEND (d1 = production);
run it on a local copy first (scripts/maintenance/export_d1.py).
"""
import os
import sys
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path[:0] = [ROOT, os.path.join(ROOT, "scrapers")]

import db  # noqa: E402
from market_resolver import resolve_market  # noqa: E402
from validation import NOT_IMPORTED, import_country_from_text  # noqa: E402


def plan(conn):
    """(routes: {vin: country} to fill, versions: [car whose stored "Japonia" the rules read otherwise])."""
    cars = {r["vin"]: dict(r) for r in conn.execute(
        "SELECT vin, car_id, make, model, year, origin_market, origin_checked_at, imported_from, "
        "imported_from_checked_at FROM vehicles").fetchall()}
    ads = {}
    for r in conn.execute("SELECT vin, raw_description FROM pending_listings "
                          "WHERE vin IS NOT NULL AND raw_description IS NOT NULL ORDER BY id DESC").fetchall():
        ads.setdefault(r["vin"], []).append(r["raw_description"])
    routes, versions = {}, []
    for vin, car in cars.items():
        texts = ads.get(vin, [])
        if not car["imported_from"] and not car["imported_from_checked_at"]:
            country = next((c for c in map(import_country_from_text, texts) if c), None)
            if not country and car["origin_market"] == "Polska":
                country = NOT_IMPORTED
            if country:
                routes[vin] = country
        if car["origin_market"] == "Japonia":
            real_vin = None if db.is_placeholder_vin(vin) else vin
            read = resolve_market(real_vin, texts[0] if texts else "", make=car["make"])
            if read and read != "Japonia":
                versions.append({**car, "rules_say": read, "route": routes.get(vin) or car["imported_from"]})
    return routes, versions


def main():
    conn = db.get_db()
    routes, versions = plan(conn)
    print(f"imported_from to fill: {len(routes)} car(s)")
    for country, n in Counter(routes.values()).most_common():
        print(f"  {n:5d}  {country}")
    print(f"\nStored as \"Japonia\" but the VIN or ads give another market: {len(versions)} (not changed here)")
    for c in sorted(versions, key=lambda c: (c["make"], c["model"], c["year"] or 0)):
        decided = " (decided by hand)" if c["origin_checked_at"] else ""
        print(f"  #{db.car_label(c['car_id'])} {c['make']} {c['model']} {c['year'] or ''}: rules say "
              f"{c['rules_say'] or 'nothing'}, route {c['route'] or 'unknown'}{decided}")
    if "--yes" not in sys.argv or not routes:
        conn.close()
        return
    for vin, country in routes.items():
        conn.execute("UPDATE vehicles SET imported_from = ? WHERE vin = ? AND imported_from IS NULL "
                     "AND imported_from_checked_at IS NULL", (country, vin))
    conn.commit()
    conn.close()
    print(f"\nSet imported_from on {len(routes)} car(s)")


if __name__ == "__main__":
    main()
