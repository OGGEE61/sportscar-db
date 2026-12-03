"""Turn stored ads without a real VIN into cars without a VIN, so they count under "Wszystkie" on
the model pages, as new ads without one now do on arrival (api_ingest_pending).

Which ads: waiting in the review queue without a real VIN, and rejected only for the VIN
('Missing/Invalid VIN', 'Fałszywy VIN'). A rejection with its own note (another model) stands, and an
Otomoto VIN behind "Show VIN" keeps waiting for the reveal job. An ad already gone from its site
(is_listing_active = 0) gives a sighting that ended when it was found gone; --active-only leaves those.

Usage: python scripts/maintenance/novin_ads_to_cars.py [--active-only] [--source otomoto|olx|autoplac]
       [--limit N] [--yes]
Dry run without --yes. Writes to the backend selected by DB_BACKEND (d1 = production). Ads are not
fetched again from their sites.
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
from dotenv import load_dotenv
load_dotenv(os.path.join(ROOT, ".env"))
import db
from webapp.services.listings import _approve_listing, becomes_car_without_vin

REJECTED_FOR_THE_VIN = ("Missing/Invalid VIN%", "Fałszywy VIN%")


def ads_to_turn(conn, active_only=False, source=None):
    where = ("(status = 'pending' OR (status = 'rejected' AND ("
             + " OR ".join("review_notes LIKE ?" for _ in REJECTED_FOR_THE_VIN) + ")))")
    params = list(REJECTED_FOR_THE_VIN)
    if active_only:
        where += " AND COALESCE(is_listing_active, 0) = 1"
    if source:
        where += " AND source = ?"
        params.append(source)
    rows = conn.execute(f"SELECT * FROM pending_listings WHERE {where} ORDER BY scraped_at", params).fetchall()
    return [r for r in rows if becomes_car_without_vin(r)]


def turn(conn, ad):
    """The ad becomes a car without a VIN; gone from its site, its sighting ends when that was found."""
    vin = _approve_listing(conn, ad, fetch_ad=False)
    if not ad["is_listing_active"]:
        gone = ad["checked_at"] or ad["scraped_at"]
        conn.execute("UPDATE listing_observations SET removed_at = ?, last_seen_at = ? "
                     "WHERE vin = ? AND source = ? AND source_listing_id = ? AND removed_at IS NULL",
                     (gone, gone, vin, ad["source"], ad["source_listing_id"]))
    return vin


def main():
    source = sys.argv[sys.argv.index("--source") + 1] if "--source" in sys.argv else None
    limit = int(sys.argv[sys.argv.index("--limit") + 1]) if "--limit" in sys.argv else None
    conn = db.get_db()
    ads = ads_to_turn(conn, "--active-only" in sys.argv, source)[:limit]
    gone = sum(1 for a in ads if not a["is_listing_active"])
    by_status = {}
    for a in ads:
        by_status[a["status"]] = by_status.get(a["status"], 0) + 1
    print(f"{len(ads)} ad(s) to turn into cars without a VIN ({by_status}; {gone} already gone from their site)")
    if not ads or "--yes" not in sys.argv:
        conn.close()
        return
    for i, ad in enumerate(ads, 1):
        turn(conn, ad)
        if i % 25 == 0 or i == len(ads):
            conn.commit()
            print(f"  {i}/{len(ads)}")
    conn.close()
    print("Done: they are under \"Wszystkie\" on the model pages and \"Bez VIN-u\" in Baza VIN-ów.")


if __name__ == "__main__":
    main()
