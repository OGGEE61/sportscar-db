"""A price far from the model's norm (a leasing fee, an installment) leaves a note on the car, once;
the price itself is stored as the ad shows it."""
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "scrapers")]

os.environ["DB_BACKEND"] = "sqlite"
os.environ["API_TOKEN"] = "test-token"
TEST_DB_PATH = os.path.join(ROOT, "tests", "test_price_check.db")

import db
from app import app
from webapp.services import price_check

TOKEN = {"Authorization": "Bearer test-token"}
NORM = {"n": 10, "median": 300000.0, "mean": 310000.0}


class TestOddPrice(unittest.TestCase):
    def test_far_from_both_the_median_and_the_mean(self):
        self.assertIn("19000", price_check.odd_price(19000, 2025, NORM))
        self.assertIn("1200000", price_check.odd_price(1200000, 2025, NORM))
        self.assertIsNone(price_check.odd_price(120000, 2018, NORM))       # a cheap old one: not odd enough
        self.assertIsNone(price_check.odd_price(350000, 2025, NORM))

    def test_far_from_one_of_them_only_is_not_enough(self):
        skewed = {"n": 10, "median": 100000.0, "mean": 500000.0}          # a few huge ads pulled the mean up
        self.assertIsNone(price_check.odd_price(40000, 2015, skewed))     # 0.4 of the median, though 0.08 of the mean

    def test_a_cheap_recent_car_is_odd_without_a_norm_too(self):
        self.assertIsNotNone(price_check.odd_price(13800, 2022, None))
        self.assertIsNone(price_check.odd_price(13800, 1995, None))        # an old one may cost that
        self.assertIsNone(price_check.odd_price(None, 2022, NORM))


class TestIngestNote(unittest.TestCase):
    def setUp(self):
        db.DB_PATH = TEST_DB_PATH
        self.tearDown()
        db.init_db()
        app.config["TESTING"] = True
        self.client = app.test_client()
        patcher = mock.patch.dict(os.environ)
        patcher.start()
        os.environ["ADMIN_PASSWORD"] = ""
        self.addCleanup(patcher.stop)
        conn = db.get_db()
        for i in range(10):
            vin = f"WBS8M9C50J5K9{i:04d}"
            conn.execute("INSERT INTO vehicles (vin, make, model, year) VALUES (?, 'BMW', 'M3', 2018)", (vin,))
            conn.execute("INSERT INTO pending_listings (source, source_listing_id, status, vin, make, model, year, price_pln, is_listing_active) "
                         "VALUES ('otomoto', ?, 'approved', ?, 'BMW', 'M3', 2018, ?, 1)", (f"norm{i}", vin, 290000 + i * 2000))
        conn.commit()
        conn.close()

    def tearDown(self):
        for suffix in ("", "-shm", "-wal"):
            if os.path.exists(TEST_DB_PATH + suffix):
                os.remove(TEST_DB_PATH + suffix)

    def ingest(self, sid, price):
        return self.client.post("/api/ingest_pending", headers=TOKEN, json={
            "source": "otomoto", "source_listing_id": sid, "make": "BMW", "model": "M3", "year": 2018,
            "price_pln": price, "source_url": f"https://ad/{sid}"}).get_json()

    def notes(self):
        conn = db.get_db()
        rows = [dict(r) for r in conn.execute("SELECT vin, topic, note, ad_url, resolved_at FROM review_notes")]
        conn.close()
        return rows

    def test_an_odd_price_leaves_one_note_and_is_stored_as_shown(self):
        self.assertEqual(self.ingest("fee", 19000)["tag"], "new")
        notes = self.notes()
        self.assertEqual([n["topic"] for n in notes], ["price"])
        self.assertIn("19000", notes[0]["note"])
        self.assertEqual(notes[0]["ad_url"], "https://ad/fee")
        conn = db.get_db()
        self.assertEqual(conn.execute("SELECT price_pln FROM listing_observations").fetchone()[0], 19000)
        conn.close()
        self.ingest("fee", 19000)                                         # seen again: still one note
        self.assertEqual(len(self.notes()), 1)

    def test_a_resolved_note_does_not_come_back_with_the_next_scrape(self):
        self.ingest("fee", 19000)
        conn = db.get_db()
        conn.execute("UPDATE review_notes SET resolved_at = datetime('now')")
        conn.commit()
        conn.close()
        self.ingest("fee", 19000)
        self.assertEqual(len(self.notes()), 1)

    def test_a_wide_model_has_no_price_norm_to_be_far_from(self):
        conn = db.get_db()
        for i in range(10):
            vin = f"WDB1240000A00{i:04d}"
            conn.execute("INSERT INTO vehicles (vin, make, model, variant, year) VALUES (?, 'Mercedes-Benz', 'Klasa E', 'W124', 1993)", (vin,))
            conn.execute("INSERT INTO pending_listings (source, source_listing_id, status, vin, make, model, variant, year, price_pln, is_listing_active) "
                         "VALUES ('otomoto', ?, 'approved', ?, 'Mercedes-Benz', 'Klasa E', 'W124', 1993, 60000, 1)", (f"w{i}", vin))
        conn.commit()
        conn.close()
        self.client.post("/api/ingest_pending", headers=TOKEN, json={
            "source": "otomoto", "source_listing_id": "cheap124", "make": "Mercedes-Benz", "model": "Klasa E", "variant": "W124",
            "year": 1993, "price_pln": 9000})
        self.assertEqual(self.notes(), [])

    def test_an_ordinary_price_leaves_no_note(self):
        self.ingest("fine", 305000)
        self.assertEqual(self.notes(), [])


if __name__ == "__main__":
    unittest.main()
