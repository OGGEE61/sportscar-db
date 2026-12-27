"""The Weryfikacja tab counters are kept a few minutes (they read ~20k D1 rows) and dropped by any
change that goes through the app, so a page action is counted at once."""
import os
import re
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_BACKEND"] = "sqlite"

import db
from app import app

TEST_DB = os.path.join(ROOT, "tests", "test_verify_counts_cache.db")
CARS = ("WBS8M9C59J5K98001", "WBS8M9C59J5K98002")


class TestVerifyCounts(unittest.TestCase):
    def setUp(self):
        db.DB_PATH = TEST_DB
        if os.path.exists(TEST_DB):
            os.remove(TEST_DB)
        db.init_db()
        conn = db.get_db()
        for vin in CARS:
            conn.execute("INSERT INTO vehicles (vin, make, model, year) VALUES (?, 'BMW', 'M3', 2018)", (vin,))
        conn.execute("INSERT INTO review_notes (vin, topic, note) VALUES (?, 'other', 'do sprawdzenia')", (CARS[0],))
        conn.commit()
        conn.close()
        patcher = mock.patch.dict(os.environ)
        patcher.start()
        os.environ.pop("ADMIN_PASSWORD", None)
        self.addCleanup(patcher.stop)
        app.config["TESTING"] = False   # stored() computes every time in tests
        self.addCleanup(app.config.update, TESTING=True)
        self.client = app.test_client()

    def tearDown(self):
        for suffix in ("", "-shm", "-wal"):
            if os.path.exists(TEST_DB + suffix):
                os.remove(TEST_DB + suffix)

    def notes_count(self):
        page = self.client.get("/verify?issue=notes").get_data(as_text=True)
        return int(re.search(r"Notatki\s*<span[^>]*>(\d+)</span>", page).group(1))

    def add_note_outside_the_app(self):
        conn = db.get_db()
        conn.execute("INSERT INTO review_notes (vin, topic, note) VALUES (?, 'other', 'z MCP')", (CARS[1],))
        conn.commit()
        conn.close()

    def test_counters_are_kept_until_a_change_goes_through_the_app(self):
        self.assertEqual(self.notes_count(), 1)
        self.add_note_outside_the_app()
        self.assertEqual(self.notes_count(), 1)          # kept: no recount on every visit
        self.client.post(f"/vehicle/{CARS[0]}/add_tag", data={"tag": "sprawdzone"})   # any change in the app
        self.assertEqual(self.notes_count(), 2)          # counted again, the outside note with it

    def test_counters_expire(self):
        self.assertEqual(self.notes_count(), 1)
        self.add_note_outside_the_app()
        with mock.patch("webapp.services.verification.COUNTS_TTL_S", 0):
            self.assertEqual(self.notes_count(), 2)


if __name__ == "__main__":
    unittest.main()
