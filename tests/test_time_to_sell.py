"""How long a model's ads stay up and how far their price moves (webapp/services/time_to_sell.py, the
/models page): ads up before the model's tracking began are left out, a cut is told among the ads
that cut, and the page's filters decide which cars count."""
import os
import sys
import unittest
from datetime import datetime
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "scrapers")]

os.environ["DB_BACKEND"] = "sqlite"
TEST_DB_PATH = os.path.join(ROOT, "tests", "test_time_to_sell.db")

import db
from app import app
from webapp.services import time_to_sell as tts

NOW = datetime(2026, 12, 27, 12, 0, 0)


def ad(sid, first_seen, removed_at=None, first_price=200000, last_price=200000, vin="V1", source="otomoto"):
    return {"vin": vin, "source": source, "source_listing_id": sid, "first_seen": first_seen,
            "removed_at": removed_at, "first_price": first_price, "last_price": last_price}


class TestTimeToSell(unittest.TestCase):
    def test_durations_cuts_and_live_ads(self):
        ads = [ad("start", "2026-10-01 10:00:00", "2026-10-20 10:00:00"),       # up when tracking began: left out
               ad("a", "2026-10-10 10:00:00", "2026-10-20 10:00:00"),                                 # 10 days
               ad("b", "2026-10-10 10:00:00", "2026-11-09 10:00:00", 200000, 180000),                 # 30 days, -10%
               ad("c", "2026-11-01 10:00:00", "2026-11-21 10:00:00", 200000, 190000),                 # 20 days, -5%
               ad("d", "2026-12-07 12:00:00")]                                                         # live, 20 days
        result = tts.time_to_sell(ads, now=NOW)
        self.assertEqual(result["gone"], 3)
        self.assertEqual(result["median_days"], 20)
        self.assertEqual(result["cut_share"], 67)
        self.assertEqual(result["median_cut"], -7.5)
        self.assertEqual((result["live"], result["live_median_days"]), (1, 20))
        self.assertFalse(result["enough"])

    def test_tracking_starts_per_site(self):
        # The second site's first ad is its start, however late: left out; its next one counts
        ads = [ad("a", "2026-10-01 10:00:00", "2026-10-03 10:00:00"),
               ad("x", "2026-12-01 10:00:00", "2026-12-05 10:00:00", source="olx"),
               ad("y", "2026-12-10 10:00:00", "2026-12-15 10:00:00", source="olx")]
        self.assertEqual(tts.time_to_sell(ads, now=NOW)["gone"], 1)

    def test_only_the_counted_cars(self):
        ads = [ad("start", "2026-10-01 10:00:00", "2026-10-02 10:00:00", vin="V2"),
               *[ad(f"a{n}", "2026-11-01 10:00:00", "2026-11-11 10:00:00") for n in range(5)],
               ad("damaged", "2026-11-01 10:00:00", "2026-12-25 10:00:00", vin="V2")]
        self.assertEqual(tts.time_to_sell(ads, counted={"V2"}, now=NOW)["gone"], 1)   # "start" still sets the start
        result = tts.time_to_sell(ads, counted={"V1"}, now=NOW)
        self.assertEqual((result["gone"], result["median_days"], result["enough"]), (5, 10, True))
        self.assertIsNone(result["median_cut"])


class TestModelsPage(unittest.TestCase):
    def setUp(self):
        db.DB_PATH = TEST_DB_PATH
        self.tearDown()
        db.init_db()
        app.config["TESTING"] = True
        self.client = app.test_client()
        patcher = mock.patch.dict(os.environ)
        patcher.start()
        os.environ.pop("ADMIN_PASSWORD", None)
        self.addCleanup(patcher.stop)

    def tearDown(self):
        for suffix in ("", "-shm", "-wal"):
            if os.path.exists(TEST_DB_PATH + suffix):
                os.remove(TEST_DB_PATH + suffix)

    def test_the_card_on_the_model_page(self):
        conn = db.get_db()
        for n in range(7):
            vin = f"WBS8M9C50J5K0000{n}"
            conn.execute("INSERT INTO vehicles (vin, make, model, variant, year, power_hp, model_id) "
                         "VALUES (?, 'BMW', 'M2', 'F87', 2019, 410, 'm2_f87')", (vin,))
            # the first ad marks the start of tracking; the others were up 10 days, one cut its price
            first_seen = "2026-10-01 10:00:00" if n == 0 else "2026-11-01 10:00:00"
            for observed, price in ((first_seen, 250000), ("2026-11-11 10:00:00", 230000 if n == 1 else 250000)):
                conn.execute("INSERT INTO listing_observations (vin, source, source_listing_id, price_pln, mileage_km, "
                             "first_seen_at, observed_at, removed_at) VALUES (?, 'otomoto', ?, ?, 50000, ?, ?, "
                             "'2026-11-11 10:00:00')", (vin, f"ad{n}", price, first_seen, observed))
        conn.commit()
        conn.close()
        page = self.client.get("/models?model=m2_f87").get_data(as_text=True)
        card = page[page.index('id="time-to-sell"'):]
        self.assertIn("10 dni", card)
        self.assertIn("mediana z 6 zakończonych ogłoszeń", card)
        self.assertIn("17% ogłoszeń", card)
        self.assertIn("−8%", card)


if __name__ == "__main__":
    unittest.main()
