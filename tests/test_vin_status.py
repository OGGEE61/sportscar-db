"""'verified' means CEPiK confirmed the car (a report): a plate alone, however plausible, does not."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "scrapers")]

os.environ["DB_BACKEND"] = "sqlite"
TEST_DB_PATH = os.path.join(ROOT, "tests", "test_vin_status.db")

import db
from webapp.services.plates import settle_vin_status

VIN = "WBS8M9C50J5K99001"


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

    def test_a_plate_alone_does_not_verify(self):
        self.car(VIN, "KR12345")
        settle_vin_status(self.conn, VIN)
        self.assertEqual(self.status(VIN), "unverified")
        self.conn.execute("UPDATE vehicles SET registration_plate = 'KR54321' WHERE vin = ?", (VIN,))
        self.assertEqual(self.status(VIN), "unverified")        # no trigger does it either

    def test_a_cepik_report_verifies(self):
        self.car(VIN, None)
        self.conn.execute("INSERT INTO cepik_reports (vin, registration_plate) VALUES (?, 'KR12345')", (VIN,))
        settle_vin_status(self.conn, VIN)
        self.assertEqual(self.status(VIN), "verified")

    def test_a_status_set_by_hand_stays(self):
        self.car(VIN, "KR12345", status="verified")
        settle_vin_status(self.conn, VIN)
        self.assertEqual(self.status(VIN), "verified")

    def test_a_placeholder_stays_a_placeholder(self):
        self.car("UNVERIFIED-OTOMOTO-1", "KR12345", status="placeholder")
        self.conn.execute("INSERT INTO cepik_reports (vin, registration_plate) VALUES ('UNVERIFIED-OTOMOTO-1', 'KR12345')")
        settle_vin_status(self.conn, "UNVERIFIED-OTOMOTO-1")
        self.assertEqual(self.status("UNVERIFIED-OTOMOTO-1"), "placeholder")


if __name__ == "__main__":
    unittest.main()
