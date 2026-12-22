"""The dashboard's price and region charts count the active ads, each by its newest sighting:
a removed ad, an import offer or a damaged ad's price stays out, and a car is counted once."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_BACKEND"] = "sqlite"

import db
from app import app
from webapp.blueprints.dashboard import _load_charts

TEST_DB = os.path.join(ROOT, "tests", "test_dashboard_charts.db")


class TestCharts(unittest.TestCase):
    def setUp(self):
        db.DB_PATH = TEST_DB
        if os.path.exists(TEST_DB):
            os.remove(TEST_DB)
        db.init_db()
        conn = db.get_db()
        for vin in ("WBS1", "WBS2", "WBS3", "WBS4"):
            conn.execute("INSERT INTO vehicles (vin, make, model, year) VALUES (?, 'BMW', 'M2', 2020)", (vin,))
        ads = [("WBS1", "a1", 1, 0), ("WBS2", "a2", 1, 0), ("WBS3", "a3", 0, 0), ("WBS4", "a4", 1, 1)]
        for vin, sid, active, offer in ads:
            conn.execute("INSERT INTO pending_listings (source, source_listing_id, vin, status, is_listing_active, "
                         "import_offer, make, model) VALUES ('otomoto', ?, ?, 'approved', ?, ?, 'BMW', 'M2')",
                         (sid, vin, active, offer))
        sightings = [("WBS1", "a1", 90000, "2026-12-01", None, "PL-WP"),
                     ("WBS1", "a1", 150000, "2026-12-10", None, "PL-WP"),     # newest: 100–200k
                     ("WBS2", "a2", 400000, "2026-12-10", None, "PL-MZ"),
                     ("WBS3", "a3", 120000, "2026-12-10", "2026-12-11", "PL-MZ"),  # removed
                     ("WBS4", "a4", 60000, "2026-12-10", None, "PL-MZ")]          # import offer
        for vin, sid, price, at, removed, region in sightings:
            conn.execute("INSERT INTO listing_observations (vin, source, source_listing_id, price_pln, observed_at, "
                         "removed_at, location_region) VALUES (?, 'otomoto', ?, ?, ?, ?, ?)",
                         (vin, sid, price, at, removed, region))
        conn.execute("INSERT INTO damaged_listings (source, source_listing_id, reason) VALUES ('otomoto', 'a2', 'portal')")
        conn.commit()
        conn.close()

    def tearDown(self):
        for suffix in ("", "-shm", "-wal"):
            if os.path.exists(TEST_DB + suffix):
                os.remove(TEST_DB + suffix)

    def test_prices_and_regions_come_from_the_active_ads(self):
        with app.app_context():
            charts = _load_charts()
        self.assertEqual(charts["prices"], [{"rng": "100–200k", "cnt": 1}])   # the damaged ad has no price here
        self.assertEqual(sorted(charts["map"][1:]), [["PL-MZ", 1], ["PL-WP", 1]])


if __name__ == "__main__":
    unittest.main()
