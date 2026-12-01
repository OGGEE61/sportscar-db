"""A car's CEPiK report as a check of its data: the first registration date a newer ad may not replace,
"Potwierdzone w CEPiK" until a newer ad shows up, the report fetched again then, the major damage CEPiK
lists without a damage history entry (Weryfikacja), and the report's events on the car's page."""
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ["DB_BACKEND"] = "sqlite"
TEST_DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_cepik_confirmed.db")

import db
from app import app
from webapp.services.listings import _approve_listing

CAR = "WBS8M9C53J5L01183"


class CepikConfirmedTest(unittest.TestCase):
    def setUp(self):
        db.DB_PATH = TEST_DB_PATH
        if os.path.exists(TEST_DB_PATH):
            os.remove(TEST_DB_PATH)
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

    def approve_ad(self, sid, first_registration_date=None, scraped_at="2026-11-01 10:00:00", vin=CAR):
        """An ad approved as the review queue does."""
        conn = db.get_db()
        conn.execute("INSERT INTO pending_listings (source, source_listing_id, source_url, status, vin, make, model, "
                     "first_registration_date, scraped_at) VALUES ('otomoto', ?, ?, 'pending', ?, 'BMW', 'M3', ?, ?)",
                     (sid, f"https://www.otomoto.pl/oferta/{sid}", vin, first_registration_date, scraped_at))
        ad = conn.execute("SELECT * FROM pending_listings WHERE source_listing_id = ?", (sid,)).fetchone()
        _approve_listing(conn, ad, overrides={"vin": vin})   # overrides: no fetch of the ad's page
        conn.commit()
        conn.close()

    def save_report(self, events=(), fetched_at="2026-11-10 10:00:00", first_registration_date="2018-03-14", vin=CAR):
        conn = db.get_db()
        conn.execute("INSERT OR REPLACE INTO cepik_reports (vin, registration_plate, first_registration_date, "
                     "events_json, fetched_at) VALUES (?, 'WX1234A', ?, ?, ?)",
                     (vin, first_registration_date, json.dumps(list(events), ensure_ascii=False), fetched_at))
        conn.commit()
        conn.close()

    def car(self, vin=CAR):
        conn = db.get_db()
        row = dict(conn.execute("SELECT * FROM vehicles WHERE vin = ?", (vin,)).fetchone())
        conn.close()
        return row


class TestFirstRegistrationDate(CepikConfirmedTest):
    def test_a_newer_exact_date_replaces_the_car_s(self):
        self.approve_ad("1", "2018-03-14")
        self.approve_ad("2", "2018-04-02")
        self.assertEqual(self.car()["first_registration_date"], "2018-04-02")

    def test_a_year_only_date_does_not_replace_an_exact_one(self):
        self.approve_ad("1", "2018-03-14")
        self.approve_ad("2", "2018-01-01")
        self.assertEqual(self.car()["first_registration_date"], "2018-03-14")

    def test_a_year_only_date_is_kept_when_the_car_has_none_and_an_exact_one_replaces_it(self):
        # CEPiK holds 1 January for an import whose foreign registration is known only by year
        self.approve_ad("1", "2018-01-01")
        self.assertEqual(self.car()["first_registration_date"], "2018-01-01")
        self.approve_ad("2", "2018-03-14")
        self.assertEqual(self.car()["first_registration_date"], "2018-03-14")

    def test_the_date_cepik_confirmed_stays(self):
        self.approve_ad("1", "2018-01-01")
        self.save_report(first_registration_date="2018-01-01")
        self.approve_ad("2", "2019-06-20")   # e.g. the Polish registration of an import
        self.assertEqual(self.car()["first_registration_date"], "2018-01-01")


if __name__ == "__main__":
    unittest.main()
