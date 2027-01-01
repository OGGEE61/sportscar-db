"""An ad's mileage typed in thousands of km ("184" for 184 000) is corrected only with evidence: the same
number in the ad's text or CEPiK's odometer reading."""
import os
import sys
import unittest
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ["DB_BACKEND"] = "sqlite"
os.environ["API_TOKEN"] = "test-token"
TEST_DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_ad_mileage.db")

import db
from app import app
from scripts.fetch_cepik import save_cepik_report
from validation import ad_mileage

CAR = "WBSTS01080LS73961"
ON = date(2027, 1, 1)
TOKEN = {"Authorization": "Bearer test-token"}


class TestAdMileage(unittest.TestCase):
    def check(self, expected, km, year=2019, text=None, cepik_km=None):
        self.assertEqual(ad_mileage(km, year, text, cepik_km, on=ON), expected)

    def test_the_text_gives_the_same_number_in_thousands(self):
        for text in ("184 tyś przebiegu", "przebieg 184tys. km", "<b>184</b> tys km", "184 000 km", "184.000km",
                     "184000 km", "184\\.000 km"):
            with self.subTest(text):
                self.check(184000, 184, text=text)

    def test_a_low_mileage_without_evidence_stays(self):
        for text in (None, "Przebieg 200 km, prawdziwy skarb", "cena 200 tys. zł", "200 000 PLN", "1200 tys",
                     "1 200 000", "gwarancja do 200 tys. km", "2000 km"):
            with self.subTest(text):
                self.check(200, 200, text=text)

    def test_a_nearly_new_car_needs_cepik(self):
        self.check(100, 100, year=2025, text="100 tys. km")
        self.check(100, 100, year=None, text="100 tys. km")
        self.check(100000, 100, year=2025, cepik_km=90000)

    def test_cepik_decides_over_the_text(self):
        self.check(184000, 184, cepik_km=182480)
        self.check(141000, 141, cepik_km=142721)
        self.check(211, 211, text="211 tys", cepik_km=157)
        self.check(988, 988, cepik_km=1200)

    def test_ordinary_mileages_and_stand_ins_stay(self):
        for km in (None, 0, 1, 9, 1000, 184000):
            self.check(km, km, text="1 tys 9 tys", cepik_km=9000)


class TestSavedMileage(unittest.TestCase):
    def setUp(self):
        db.DB_PATH = TEST_DB_PATH
        self.tearDown()
        db.init_db()
        app.config["TESTING"] = True
        conn = db.get_db()
        conn.execute("INSERT INTO vehicles (vin, make, model, year) VALUES (?, 'BMW', 'X3 M', 2019)", (CAR,))
        conn.commit()
        conn.close()

    def tearDown(self):
        for suffix in ("", "-shm", "-wal"):
            if os.path.exists(TEST_DB_PATH + suffix):
                os.remove(TEST_DB_PATH + suffix)

    def send(self, description):
        res = app.test_client().post("/api/ingest_pending", headers=TOKEN, json={
            "source": "otomoto", "source_listing_id": "1", "source_url": "https://example.com/1", "raw_title": "BMW X3 M",
            "raw_description": description, "make": "BMW", "model": "X3 M", "year": 2019, "mileage_km": 184,
            "price_pln": 175000, "vin": CAR})
        self.assertEqual(res.status_code, 200, res.get_json())

    def mileages(self):
        conn = db.get_db()
        rows = [r[0] for t in ("pending_listings", "listing_observations")
                for r in conn.execute(f"SELECT mileage_km FROM {t} WHERE vin = ?", (CAR,))]
        conn.close()
        return rows

    def save_report(self):
        conn = db.get_db()
        save_cepik_report({**dict.fromkeys((
            "make", "model", "type", "subtype", "registration_status", "tech_inspection_status", "tech_inspection_until",
            "has_current_oc", "insurance_expiry_date", "is_stolen", "total_owners", "last_odometer_date",
            "odometer_history_json")), "vin": CAR, "registration_plate": "WX1234A",
            "first_registration_date": "2020-08-27", "last_odometer_km": 182480, "events_json": "[]"}, conn)
        flag = conn.execute("SELECT odometer_rollback FROM cepik_reports WHERE vin = ?", (CAR,)).fetchone()[0]
        tags = conn.execute("SELECT COUNT(*) FROM tags WHERE vin = ? AND tag LIKE 'Cofnięty%'", (CAR,)).fetchone()[0]
        conn.close()
        return flag, tags

    def test_every_sighting_gets_the_corrected_mileage(self):
        self.send("184 tyś przebiegu")
        self.send("184 tyś przebiegu")
        self.assertEqual(self.mileages(), [184000] * 3)

    def test_a_cepik_report_corrects_the_ad_instead_of_a_rollback(self):
        self.send("Bez opisu")
        self.assertEqual(self.mileages(), [184, 184])
        self.assertEqual(self.save_report(), (0, 0))
        self.assertEqual(self.mileages(), [184000, 184000])
        self.send("Bez opisu")    # the ad still says 184
        self.assertEqual(self.mileages(), [184000] * 3)


if __name__ == "__main__":
    unittest.main()
