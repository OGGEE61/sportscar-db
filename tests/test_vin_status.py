"""'verified' needs more than a plate: a CEPiK report, or a Polish plate that is not a dealer's together
with a VIN that passes its check digit (where it has one)."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "scrapers")]

os.environ["DB_BACKEND"] = "sqlite"
TEST_DB_PATH = os.path.join(ROOT, "tests", "test_vin_status.db")

import db
from validation import vin_check_digit_ok
from webapp.services.plates import settle_vin_status

EU = "WBS8M9C50J5K99001"
US_GOOD = "1HGCM82633A004352"       # check digit passes
US_BAD = "5UX83DP01N9J51111"        # check digit fails


class CheckDigitCase(unittest.TestCase):
    def test_only_a_vin_of_the_americas_is_checked(self):
        self.assertTrue(vin_check_digit_ok(US_GOOD))
        self.assertFalse(vin_check_digit_ok(US_BAD))
        self.assertTrue(vin_check_digit_ok(EU))                     # no check digit mandated
        self.assertFalse(vin_check_digit_ok("1HGCM8263@A004352"))   # not even a VIN character


class SettleCase(unittest.TestCase):
    def setUp(self):
        db.DB_PATH = TEST_DB_PATH
        self.tearDown()
        db.init_db()
        self.conn = db.get_db()

    def tearDown(self):
        if hasattr(self, "conn"):
            self.conn.close()
        for suffix in ("", "-shm", "-wal"):
            if os.path.exists(TEST_DB_PATH + suffix):
                os.remove(TEST_DB_PATH + suffix)

    def car(self, vin, plate, status="unverified"):
        self.conn.execute("INSERT INTO vehicles (vin, make, model, year, registration_plate, vin_status) "
                          "VALUES (?, 'BMW', 'M3', 2018, ?, ?)", (vin, plate, status))

    def status(self, vin):
        return self.conn.execute("SELECT vin_status FROM vehicles WHERE vin = ?", (vin,)).fetchone()[0]

    def test_a_polish_plate_verifies_a_good_vin(self):
        self.car(EU, "KR12345")
        settle_vin_status(self.conn, EU)
        self.assertEqual(self.status(EU), "verified")

    def test_a_plate_does_not_verify_a_vin_with_a_bad_check_digit(self):
        self.car(US_BAD, "KR12345")
        settle_vin_status(self.conn, US_BAD)
        self.assertEqual(self.status(US_BAD), "unverified")

    def test_a_foreign_plate_does_not_verify(self):
        self.car(EU, "8ZY5033")
        settle_vin_status(self.conn, EU)
        self.assertEqual(self.status(EU), "unverified")

    def test_a_trade_plate_on_three_cars_does_not_verify(self):
        for i in range(3):
            self.car(f"WBS8M9C50J5K9900{i}", "KR12345")
        settle_vin_status(self.conn, "WBS8M9C50J5K99000")
        self.assertEqual(self.status("WBS8M9C50J5K99000"), "unverified")

    def test_a_cepik_report_verifies_whatever_the_plate(self):
        self.car(US_BAD, "8ZY5033")
        self.conn.execute("INSERT INTO cepik_reports (vin, registration_plate) VALUES (?, 'KR12345')", (US_BAD,))
        settle_vin_status(self.conn, US_BAD)
        self.assertEqual(self.status(US_BAD), "verified")

    def test_a_status_set_by_hand_stays_unless_the_plate_changed(self):
        self.car(US_BAD, "KR12345", status="verified")
        settle_vin_status(self.conn, US_BAD)
        self.assertEqual(self.status(US_BAD), "verified")
        settle_vin_status(self.conn, US_BAD, demote=True)
        self.assertEqual(self.status(US_BAD), "unverified")

    def test_a_placeholder_stays_a_placeholder(self):
        self.car("UNVERIFIED-OTOMOTO-1", "KR12345", status="placeholder")
        settle_vin_status(self.conn, "UNVERIFIED-OTOMOTO-1", demote=True)
        self.assertEqual(self.status("UNVERIFIED-OTOMOTO-1"), "placeholder")


if __name__ == "__main__":
    unittest.main()
