"""Cars still at an auction in North America are not in the checking lists (verification.worth_checking_sql),
and come back by themselves once something ties them to Poland."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["DB_BACKEND"] = "sqlite"
TEST_DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_auctions_abroad.db")

import db
from webapp.services import verification

# vin: (origin market, import country, its ads' import_offer, oldest first)
CARS = {
    "5YM13EC08P9P39901": ("USA", None, [1]),            # at the auction: nothing to check
    "5YM13EC08P9P39902": (None, "USA", [0, 1]),         # the same, by its import country and newest ad
    "5YM13EC08P9P39903": ("USA", None, [1, 0]),         # offered by a seller since
    "5YM13EC08P9P39904": ("USA", None, [0]),            # an ordinary ad
    "WP0ZZZ98ZNS277005": (None, None, [1]),             # from elsewhere, or not known
    "WBS3R9C50FK330006": ("Polska", None, []),          # no ad at all
}
AUCTION = ["5YM13EC08P9P39901", "5YM13EC08P9P39902"]


class TestAuctionsAbroad(unittest.TestCase):
    def setUp(self):
        db.DB_PATH = TEST_DB_PATH
        self.tearDown()
        db.init_db()
        self.conn = db.get_db()
        for vin, (market, imported, offers) in CARS.items():
            self.conn.execute("INSERT INTO vehicles (vin, make, model, year, origin_market, imported_from) "
                              "VALUES (?, 'BMW', 'X3', 2020, ?, ?)", (vin, market, imported))
            for i, offer in enumerate(offers):
                self.conn.execute("INSERT INTO pending_listings (source, source_listing_id, status, vin, raw_title, scraped_at, "
                                  "import_offer) VALUES ('a', ?, 'approved', ?, 'BMW X3', '2026-12-20', ?)", (f"{vin}-{i}", vin, offer))
        self.conn.commit()

    def tearDown(self):
        if getattr(self, "conn", None):
            self.conn.close()
            self.conn = None
        for suffix in ("", "-shm", "-wal"):
            if os.path.exists(TEST_DB_PATH + suffix):
                os.remove(TEST_DB_PATH + suffix)

    def listed(self, issue):
        return {c["vin"] for c in verification.verify_cars(self.conn, issue)[0]}

    def test_only_cars_at_the_auction_are_left_out(self):
        self.assertEqual(self.listed("unchecked"), set(CARS) - set(AUCTION))
        self.assertEqual(self.listed("damage"), {"5YM13EC08P9P39903", "5YM13EC08P9P39904"})
        self.assertEqual(verification.verify_counts(self.conn)["unchecked"], len(CARS) - 2)
        cars, total = verification.cars_to_check(self.conn, 50)
        self.assertFalse({c["vin"] for c in cars} & set(AUCTION))
        self.assertEqual(total, len(CARS) - 2)

    def test_a_plate_a_card_or_a_report_brings_the_car_back(self):
        vin = AUCTION[0]
        for add, undo in (
                ("UPDATE vehicles SET registration_plate = 'SK616XV' WHERE vin = ?", "UPDATE vehicles SET registration_plate = NULL WHERE vin = ?"),
                ("INSERT INTO plate_review_queue (vin, detected_plate, status) VALUES (?, 'SK616XV', 'pending')",
                 "DELETE FROM plate_review_queue WHERE vin = ?"),
                ("INSERT INTO cepik_reports (vin, fetched_at) VALUES (?, '2020-01-01')", "DELETE FROM cepik_reports WHERE vin = ?")):
            self.conn.execute(add, (vin,))
            self.assertIn(vin, self.listed("damage"), add)
            self.conn.execute(undo, (vin,))
            self.assertNotIn(vin, self.listed("damage"))

    def test_a_note_still_shows(self):
        verification.add_review_note(self.conn, AUCTION[0], "other", "Do sprawdzenia")
        self.assertEqual(self.listed("notes"), {AUCTION[0]})


if __name__ == "__main__":
    unittest.main()
