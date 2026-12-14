"""The car's ID: every car has one (numbered oldest first, then on insert by the trigger, whichever path
inserts the car); a car without a VIN has a code of letters and a digit ("kx7q", stored as a negative
number of its own series), so it is never taken for a car with a VIN; a corrected VIN keeps it, a car that gains or loses a real VIN gets
one of the other series; the VIN base finds a car by it."""
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "scrapers")]

os.environ["DB_BACKEND"] = "sqlite"
TEST_DB_PATH = os.path.join(ROOT, "tests", "test_car_ids.db")

import db
from app import app

OLD, NEW, PLH = "WBS8M9C50J5K99001", "WBS8M9C50J5K99002", "PLH0000000000001"


class CarIdCase(unittest.TestCase):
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

    def add(self, vin, created_at="2026-01-01", model="M3"):
        conn = db.get_db()
        conn.execute("INSERT INTO vehicles (vin, make, model, year, created_at) VALUES (?, 'BMW', ?, 2018, ?)",
                     (vin, model, created_at))
        conn.commit()
        conn.close()

    def ids(self):
        conn = db.get_db()
        rows = {r["vin"]: r["car_id"] for r in conn.execute("SELECT vin, car_id FROM vehicles")}
        conn.close()
        return rows


class TestNumbering(CarIdCase):
    def test_new_cars_are_numbered_in_turn_cars_without_a_vin_in_their_own_series(self):
        self.add(OLD)
        self.add(PLH)       # a car without a VIN is named by its ID too: a code
        self.add(NEW)
        self.add("UNVERIFIED-OTOMOTO-9")
        self.assertEqual(self.ids(), {OLD: 1, PLH: -1, NEW: 2, "UNVERIFIED-OTOMOTO-9": -2})

    def test_labels(self):
        self.assertEqual([db.car_label(i) for i in (12, None)], ["12", ""])
        code = db.car_label(-1)
        self.assertRegex(code, r"^[a-z]{2}[2-9][a-z]$")
        for typed, stored in (("12", 12), ("#12", 12), (" # 12 ", 12), (code, -1), (f"#{code.upper()}", -1),
                              ("b123", None), ("B12", None), ("abc", None), ("ab1c", None), ("", None)):
            self.assertEqual(db.parse_car_id(typed), stored, typed)

    def test_codes_are_unique_unrelated_and_read_back(self):
        codes = [db.car_label(-n) for n in range(1, 3001)]
        self.assertEqual(len(set(codes)), 3000)
        self.assertNotEqual(codes[0][:3], codes[1][:3])              # cars in a row look unrelated
        for n in (1, 2, 97336, 97337, 2_000_000):                    # past 97 336 a letter more
            code = db.car_label(-n)
            self.assertEqual(len(code), 4 if n <= 97336 else 5)
            self.assertFalse(code.isdigit())
            self.assertEqual(db.parse_car_id(code), -n, code)

    def test_the_migration_numbers_the_cars_without_an_id_oldest_first(self):
        self.add(OLD, "2026-03-01")
        self.add(NEW, "2026-02-01")
        self.add(PLH, "2026-01-01")
        conn = db.get_db()
        conn.execute("UPDATE vehicles SET car_id = NULL")
        conn.execute("UPDATE vehicles SET car_id = 7 WHERE vin = ?", (OLD,))  # one kept its ID
        conn.commit()
        conn.close()
        db.init_db()
        self.assertEqual(self.ids(), {OLD: 7, PLH: -2, NEW: 8})    # -1 was given once already

    def test_a_car_from_a_scraped_ad_gets_an_id(self):
        from webapp.services.listings import _approve_listing
        conn = db.get_db()
        conn.execute("INSERT INTO pending_listings (source, source_listing_id, status, vin, make, model, year) "
                     "VALUES ('otomoto', '1', 'pending', ?, 'BMW', 'M3', 2018)", (OLD,))
        ad = conn.execute("SELECT * FROM pending_listings").fetchone()
        _approve_listing(conn, ad)
        conn.commit()
        conn.close()
        self.assertEqual(self.ids()[OLD], 1)

    def test_a_corrected_vin_keeps_its_id_a_car_changing_series_gets_a_new_one(self):
        self.add(OLD)
        self.add(PLH)
        db.resolve_placeholder(PLH, NEW)                          # a car without a VIN gains one: 2
        self.assertEqual(self.ids(), {OLD: 1, NEW: 2})
        fixed = "WBS8M9C50J5K99003"
        db.resolve_placeholder(OLD, fixed, reason="typo in the VIN")
        self.assertEqual(self.ids(), {fixed: 1, NEW: 2})
        db.resolve_placeholder(fixed, NEW, reason="same car")     # NEW existed: it keeps its own ID
        self.assertEqual(self.ids(), {NEW: 2})
        db.resolve_placeholder(NEW, "UNVERIFIED-OTOMOTO-5", reason="fake VIN")   # loses it: -2, -1 is not given again
        self.assertEqual(self.ids(), {"UNVERIFIED-OTOMOTO-5": -2})
        db.resolve_placeholder("UNVERIFIED-OTOMOTO-5", "UNVERIFIED-OTOMOTO-6")  # still none: keeps -2
        self.assertEqual(self.ids(), {"UNVERIFIED-OTOMOTO-6": -2})

    def test_a_fake_vin_makes_a_placeholder_status_a_real_one_unverified(self):
        self.add(OLD)
        status = lambda v: db.get_db().execute("SELECT vin_status FROM vehicles WHERE vin=?", (v,)).fetchone()[0]
        db.resolve_placeholder(OLD, "UNVERIFIED-OTOMOTO-7", reason="fake VIN")
        self.assertEqual(status("UNVERIFIED-OTOMOTO-7"), "placeholder")
        db.resolve_placeholder("UNVERIFIED-OTOMOTO-7", NEW)
        self.assertEqual(status(NEW), "unverified")

    def test_an_id_is_never_given_twice(self):
        self.add(OLD)
        self.add(NEW)
        conn = db.get_db()
        conn.execute("DELETE FROM vehicles WHERE vin = ?", (NEW,))      # the newest car is gone
        conn.commit()
        conn.close()
        db.init_db()
        self.add("WBS8M9C50J5K99003")
        self.assertEqual(self.ids(), {OLD: 1, "WBS8M9C50J5K99003": 3})


class TestSearch(CarIdCase):
    def test_the_vin_base_finds_a_car_by_its_id_and_shows_it(self):
        self.add(OLD, model="M3")
        self.add(NEW, model="M5")
        page = self.client.get("/vehicles").get_data(as_text=True)
        self.assertIn("#1", page)
        self.assertIn("#2", page)
        for query in ("2", "#2", " 2 "):
            page = self.client.get("/vehicles", query_string={"id": query}).get_data(as_text=True)
            self.assertIn(NEW, page, query)
            self.assertNotIn(OLD, page, query)
        page = self.client.get("/vehicles", query_string={"id": "abc"}).get_data(as_text=True)
        self.assertNotIn(OLD, page)
        self.assertIn("#2", self.client.get(f"/vehicle/{NEW}").get_data(as_text=True))

    def test_a_car_without_a_vin_is_found_and_shown_by_its_code(self):
        self.add(OLD, model="M3")
        self.add(PLH, model="M5")
        code = db.car_label(-1)
        for query in (code, f"#{code.upper()}"):
            page = self.client.get("/vehicles", query_string={"id": query}).get_data(as_text=True)
            self.assertIn(f"#{code}", page, query)
            self.assertNotIn(OLD, page, query)
        page = self.client.get("/vehicles", query_string={"id": "1"}).get_data(as_text=True)
        self.assertIn(OLD, page)
        self.assertNotIn(f"#{code}", page)
        page = self.client.get("/vehicles", query_string={"id": "b1"}).get_data(as_text=True)
        self.assertNotIn(OLD, page)                                  # not car 1
        self.assertIn(f"#{code}", self.client.get(f"/vehicle/{PLH}").get_data(as_text=True))

    def test_the_vin_base_finds_a_car_by_its_plate(self):
        self.add(OLD, model="M3")
        self.add(NEW, model="M5")
        conn = db.get_db()
        conn.execute("UPDATE vehicles SET registration_plate = 'WE1KM05' WHERE vin = ?", (NEW,))
        conn.commit()
        conn.close()
        for query in ("WE1KM05", "we 1km05", "1KM0"):
            page = self.client.get("/vehicles", query_string={"q": query}).get_data(as_text=True)
            self.assertIn(NEW, page, query)
            self.assertNotIn(OLD, page, query)


if __name__ == "__main__":
    unittest.main()
