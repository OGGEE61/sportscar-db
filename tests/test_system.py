import os
import sys
import unittest
import sqlite3

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Force sqlite backend and test DB
os.environ["DB_BACKEND"] = "sqlite"
os.environ["API_TOKEN"] = "test-token"
TEST_DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_sportscar.db")

# Ensure test DB is clean before importing
if os.path.exists(TEST_DB_PATH):
    os.remove(TEST_DB_PATH)

import db
db.DB_PATH = TEST_DB_PATH

from app import app, is_plausible_vin

class TestSportsCarDB(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app.config['TESTING'] = True
        cls.client = app.test_client()
        
    def setUp(self):
        # Fresh DB for each test
        db.DB_PATH = TEST_DB_PATH
        if os.path.exists(TEST_DB_PATH):
            os.remove(TEST_DB_PATH)
        
        # Init schema
        conn = sqlite3.connect(TEST_DB_PATH)
        with open(os.path.join(os.path.dirname(__file__), "../schema.sql"), "r") as f:
            conn.executescript(f.read())
        
        # Run db.py's internal schema initialization and migrations
        db.init_db()

    def tearDown(self):
        if os.path.exists(TEST_DB_PATH):
            os.remove(TEST_DB_PATH)

    def test_vin_validation(self):
        """Test the is_plausible_vin function against known valid and invalid VINs"""
        # True positives (Modern BMWs with letters at the end)
        self.assertTrue(is_plausible_vin("WBS11DM0108E8AG77"))
        self.assertTrue(is_plausible_vin("3MF13DM03R8E15622"))
        
        # True positives (Standard Audi, Mercedes, Porsche)
        self.assertTrue(is_plausible_vin("WUAZZZ8V2LA900174"))
        self.assertTrue(is_plausible_vin("WDD2040771F408260"))
        self.assertTrue(is_plausible_vin("WP0ZZZ98ZGK194519"))
        
        # True negatives
        self.assertFalse(is_plausible_vin("WBS11DM0108E8XXXX")) # Masked
        self.assertFalse(is_plausible_vin("JTDAF4E340A0XXXXX")) # Masked
        self.assertFalse(is_plausible_vin("12345678912345678")) # Bad WMI
        self.assertFalse(is_plausible_vin("WBA81DP0109J85XXX")) # Bad suffix
        self.assertFalse(is_plausible_vin("XXXXXXXXXXXXXXXXX")) # Too many repetitive chars

    def test_api_ingest_pending(self):
        """Test that the scraper can post a new listing to pending_listings"""
        headers = {"Authorization": "Bearer test-token"}
        payload = {
            "source": "dummy_scraper",
            "source_listing_id": "999111",
            "vin": "WBS11DM0108E8AG77",
            "make": "BMW",
            "model": "M2",
            "registration_plate": "WA12345",
            "price_pln": 300000
        }
        
        res = self.client.post("/api/ingest_pending", json=payload, headers=headers)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json()["status"], "ok")
        
        conn = db.get_db()
        pending = conn.execute("SELECT * FROM pending_listings WHERE source_listing_id='999111'").fetchone()
        conn.close()
        
        self.assertIsNotNone(pending)
        self.assertEqual(pending["vin"], "WBS11DM0108E8AG77")
        self.assertEqual(pending["registration_plate"], "WA12345")
        self.assertEqual(pending["status"], "pending")

    def test_approve_listing_flow(self):
        """Test the review approval flow creates vehicles and listing_observations correctly"""
        headers = {"Authorization": "Bearer test-token"}
        payload = {
            "source": "dummy_scraper",
            "source_listing_id": "999111",
            "vin": "WBS11DM0108E8AG77",
            "make": "BMW",
            "model": "M2",
            "registration_plate": "WA12345",
            "price_pln": 300000
        }
        res = self.client.post("/api/ingest_pending", json=payload, headers=headers)
        pending_id = res.get_json()["id"]
        
        # Approve the listing via the review endpoint
        with self.client.session_transaction() as sess:
            sess["logged_in"] = True
        res_approve = self.client.post(f"/review/{pending_id}/approve", data={"notes": "looks good"}, headers=headers)
        self.assertEqual(res_approve.status_code, 302) # Should redirect
        
        conn = db.get_db()
        
        # 1. Check vehicles table
        vehicle = conn.execute("SELECT * FROM vehicles WHERE vin='WBS11DM0108E8AG77'").fetchone()
        self.assertIsNotNone(vehicle)
        self.assertEqual(vehicle["make"], "BMW")
        self.assertEqual(vehicle["registration_plate"], "WA12345")
        
        # 2. Check listing_observations table
        obs = conn.execute("SELECT * FROM listing_observations WHERE vin='WBS11DM0108E8AG77'").fetchone()
        conn.close()
        
        self.assertIsNotNone(obs)
        self.assertEqual(obs["price_pln"], 300000)
        self.assertEqual(obs["registration_plate"], "WA12345")
        self.assertEqual(obs["source"], "dummy_scraper")

    def test_ingest_duplicate_updates_observation(self):
        """Test that re-scraping the same active listing inserts a new timeline observation"""
        headers = {"Authorization": "Bearer test-token"}
        payload = {
            "source": "dummy_scraper",
            "source_listing_id": "999111",
            "vin": "WBS11DM0108E8AG77",
            "make": "BMW",
            "model": "M2",
            "registration_plate": "WA12345",
            "price_pln": 300000
        }
        
        # Step 1: Ingest and approve
        self.client.post("/api/ingest_pending", json=payload, headers=headers)
        conn = db.get_db()
        pending_id = conn.execute("SELECT id FROM pending_listings WHERE source_listing_id='999111'").fetchone()["id"]
        conn.close()
        
        with self.client.session_transaction() as sess:
            sess["logged_in"] = True
        self.client.post(f"/review/{pending_id}/approve", data={})
        
        # Step 2: Ingest again with a price drop and new license plate!
        payload["price_pln"] = 280000
        payload["registration_plate"] = "NEW6789"
        res2 = self.client.post("/api/ingest_pending", json=payload, headers=headers)
        self.assertEqual(res2.status_code, 200)
        self.assertEqual(res2.get_json()["tag"], "price_updated")
        
        # Check listing_observations
        conn = db.get_db()
        obs = conn.execute("SELECT * FROM listing_observations WHERE vin='WBS11DM0108E8AG77' ORDER BY id").fetchall()
        conn.close()
        
        # There should be 2 observations in the timeline now
        self.assertEqual(len(obs), 2)
        
        self.assertEqual(obs[0]["price_pln"], 300000)
        self.assertEqual(obs[0]["registration_plate"], "WA12345")
        
        self.assertEqual(obs[1]["price_pln"], 280000)
        self.assertEqual(obs[1]["registration_plate"], "NEW6789")

    def _approve(self, source, sid, plate=None):
        headers = {"Authorization": "Bearer test-token"}
        payload = {"source": source, "source_listing_id": sid, "vin": "WUAZZZ8U5HR900489",
                   "make": "Audi", "model": "RS Q3", "price_pln": 150000}
        if plate:
            payload["registration_plate"] = plate
        self.client.post("/api/ingest_pending", json=payload, headers=headers)
        conn = db.get_db()
        pid = conn.execute("SELECT id FROM pending_listings WHERE source=? AND source_listing_id=?",
                           (source, sid)).fetchone()["id"]
        conn.close()
        with self.client.session_transaction() as sess:
            sess["logged_in"] = True
        self.client.post(f"/review/{pid}/approve", data={})

    def _vin_status(self):
        conn = db.get_db()
        row = conn.execute("SELECT vin_status, registration_plate FROM vehicles WHERE vin='WUAZZZ8U5HR900489'").fetchone()
        conn.close()
        return row["vin_status"], row["registration_plate"]

    def test_plate_from_a_later_listing_does_not_verify_the_car(self):
        """First listing has no plate, the second one does: the car gets the plate, and stays unverified (only CEPiK verifies)."""
        self._approve("olx", "rsq3-olx")
        self.assertEqual(self._vin_status(), ("unverified", None))
        self._approve("autoplac", "rsq3-autoplac", plate="SD3097N")
        self.assertEqual(self._vin_status(), ("unverified", "SD3097N"))

    def test_status_set_by_hand_is_kept(self):
        self._approve("autoplac", "rsq3-autoplac", plate="SD3097N")
        with self.client.session_transaction() as sess:
            sess["logged_in"] = True
        self.client.post("/vehicle/WUAZZZ8U5HR900489/update_status", data={"vin_status": "unverified"})
        self.assertEqual(self._vin_status()[0], "unverified")
        db.init_db()   # the one-off fix of migration 16 must not run again
        self.assertEqual(self._vin_status()[0], "unverified")

    def test_verified_by_hand_needs_a_cepik_report(self):
        self._approve("autoplac", "rsq3-autoplac", plate="SD3097N")
        with self.client.session_transaction() as sess:
            sess["logged_in"] = True
        self.client.post("/vehicle/WUAZZZ8U5HR900489/update_status", data={"vin_status": "verified"})
        self.assertEqual(self._vin_status()[0], "unverified")
        page = self.client.get("/vehicle/WUAZZZ8U5HR900489").get_data(as_text=True)
        self.assertNotIn('value="verified"', page)

    def test_editing_a_car_without_a_year_saves_the_rest(self):
        self._approve("autoplac", "rsq3-autoplac", plate="SD3097N")
        conn = db.get_db()
        conn.execute("UPDATE vehicles SET year = 0 WHERE vin='WUAZZZ8U5HR900489'")
        conn.commit()
        conn.close()
        with self.client.session_transaction() as sess:
            sess["logged_in"] = True
        url = "/vehicle/WUAZZZ8U5HR900489/update_details"
        self.client.post(url, data={"year": "", "color_ext": "Czerwony", "first_registration_date": "2019-05-02"})
        conn = db.get_db()
        row = conn.execute("SELECT year, color_ext, first_registration_date FROM vehicles WHERE vin='WUAZZZ8U5HR900489'").fetchone()
        conn.close()
        self.assertEqual(tuple(row), (0, "Czerwony", "2019-05-02"))
        r = self.client.post(url, data={"year": "2019", "color_ext": "Biały", "first_registration_date": "2099-01-01"},
                             follow_redirects=True)
        self.assertIn("niepoprawna", r.get_data(as_text=True))
        conn = db.get_db()
        self.assertEqual(conn.execute("SELECT color_ext FROM vehicles WHERE vin='WUAZZZ8U5HR900489'").fetchone()[0], "Czerwony")
        conn.close()

    def test_a_car_id_in_the_address_leads_to_the_car(self):
        self._approve("autoplac", "rsq3-autoplac", plate="SD3097N")
        with self.client.session_transaction() as sess:
            sess["logged_in"] = True
        conn = db.get_db()
        car_id = conn.execute("SELECT car_id FROM vehicles WHERE vin='WUAZZZ8U5HR900489'").fetchone()[0]
        conn.close()
        for address in (str(car_id), f"%23{car_id}"):
            r = self.client.get(f"/vehicle/{address}")
            self.assertEqual(r.status_code, 302, address)
            self.assertTrue(r.headers["Location"].endswith("/vehicle/WUAZZZ8U5HR900489"))
        self.assertEqual(self.client.get("/vehicle/999999").status_code, 404)

if __name__ == '__main__':
    unittest.main()
