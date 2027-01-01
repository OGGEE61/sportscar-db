"""Market and import proposals for cars CEPiK saw first registered in Poland (webapp.services.origin_proposals):
what is proposed, what is only shown as a contradiction, and that nothing is written without an answer."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["DB_BACKEND"] = "sqlite"
TEST_DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_origin_proposals.db")

import db
from app import app
from webapp.services import origin_proposals

POLAND = {"type": "pierwsza-rejestracja-w-polsce", "date": "2021-03-10", "name": "Pierwsza rejestracja w Polsce"}
ABROAD = {"type": "pierwsza-rejestracja", "date": "2021-01-05", "name": "Pierwsza rejestracja za granicą"}
SALON, SILENT, GERMANY = "Auto z polskiego salonu, serwis ASO.", "Zadbany egzemplarz.", "Sprowadzony z Niemiec."
# vin: (year, events, ad, stored market, hint, stored import, the kind expected, None: not on the tab)
CARS = {
    "WBA11AA0101A00001": (2021, [POLAND], SALON, None, None, "Salon Polska", "both"),
    "WBA11AA0101A00002": (2020, [POLAND], SALON, "Europa", None, "Salon Polska", "both"),
    "WBA11AA0101A00003": (2021, [POLAND], SILENT, None, None, None, "cepik"),
    "WBA11AA0101A00004": (2021, [POLAND], SILENT, "Europa", None, None, "check"),
    "WBA11AA0101A00005": (2021, [POLAND], GERMANY, None, None, "Niemcy", "check"),
    "WBA11AA0101A00006": (2012, [POLAND], SILENT, None, None, None, "check"),
    "WBA11AA0101A00007": (2021, [POLAND], SALON, None, "USA", "Salon Polska", "check"),
    "WBA11AA0101A00008": (2021, [ABROAD, POLAND], SALON, None, None, "Salon Polska", "check"),
    "WBA11AA0101A00009": (2021, [ABROAD, POLAND], GERMANY, None, None, "Niemcy", None),
    "WBA11AA0101A00010": (2021, [], SALON, None, None, "Salon Polska", None),
}
BOTH, CEPIK, CHECK = "WBA11AA0101A00001", "WBA11AA0101A00003", "WBA11AA0101A00005"


def _remove_db():
    for suffix in ("", "-shm", "-wal"):
        if os.path.exists(TEST_DB_PATH + suffix):
            os.remove(TEST_DB_PATH + suffix)


class TestOriginProposals(unittest.TestCase):
    def setUp(self):
        db.DB_PATH = TEST_DB_PATH
        _remove_db()
        db.init_db()
        app.config["TESTING"] = True
        self.client = app.test_client()
        conn = db.get_db()
        for i, (vin, (year, events, text, market, hint, imported, _)) in enumerate(CARS.items()):
            conn.execute("INSERT INTO vehicles (vin, make, model, year, origin_market, origin_hint_market, imported_from) "
                         "VALUES (?, 'BMW', 'X3', ?, ?, ?, ?)", (vin, year, market, hint, imported))
            conn.execute("INSERT INTO pending_listings (source, source_listing_id, source_url, status, vin, raw_title, "
                         "raw_description, scraped_at) VALUES ('a', ?, ?, 'approved', ?, 'BMW X3', ?, '2026-12-20')",
                         (str(i), f"https://example.test/ad/{i}", vin, text))
            conn.execute("INSERT INTO cepik_reports (vin, events_json) VALUES (?, ?)", (vin, json.dumps(events)))
        conn.commit()
        conn.close()

    def tearDown(self):
        _remove_db()

    def car(self, vin):
        conn = db.get_db()
        row = conn.execute("SELECT origin_market, imported_from, origin_checked_at, imported_from_checked_at "
                           "FROM vehicles WHERE vin = ?", (vin,)).fetchone()
        conn.close()
        return tuple(row)

    def post(self, vins, agreed, htmx=True):
        return self.client.post("/verify/origin_proposals", data={"vin": vins, "agreed": agreed},
                                headers={"HX-Request": "true"} if htmx else {})

    def test_what_each_car_gets(self):
        conn = db.get_db()
        got = {vin: p["kind"] for vin, p in origin_proposals.proposals(conn, list(CARS)).items()}
        conn.close()
        self.assertEqual(got, {vin: c[-1] for vin, c in CARS.items() if c[-1]})

    def test_opening_the_tab_changes_nothing(self):
        before = {vin: self.car(vin) for vin in CARS}
        page = self.client.get("/verify?issue=new_pl").get_data(as_text=True)
        self.assertIn("Zgadzają się wszystkie (3)", page)
        self.assertIn("ogłoszenie mówi o polskim salonie", page)
        self.assertNotIn("WBA11AA0101A00009", page)
        self.assertEqual({vin: self.car(vin) for vin in CARS}, before)

    def test_the_row_shows_the_cars_photo(self):
        conn = db.get_db()
        conn.execute("UPDATE vehicles SET photo = 'photos/a_1.jpg' WHERE vin = ?", (BOTH,))
        conn.commit()
        conn.close()
        page = self.client.get("/verify?issue=new_pl").get_data(as_text=True)
        self.assertEqual(page.count('class="verify-photo"'), 1)     # a car without a photo has no empty picture
        self.assertIn("photos/a_1.jpg", page)

    def test_agreeing_saves_and_disagreeing_only_counts(self):
        self.assertIn("Zapisano", self.post(BOTH, "1").get_data(as_text=True))
        self.assertEqual(self.car(BOTH)[:2], ("Polska", "Salon Polska"))
        self.assertTrue(all(self.car(BOTH)[2:]))
        self.post(CEPIK, "0")
        self.assertEqual(self.car(CEPIK), (None, None, None, None))
        page = self.client.get("/verify?issue=new_pl").get_data(as_text=True)
        self.assertNotIn(BOTH, page)
        self.assertNotIn(CEPIK, page)
        self.assertIn("CEPiK i ogłoszenie: <b>1</b> dobrze, <b>0</b> źle", page)
        self.assertIn("Tylko CEPiK: <b>0</b> dobrze, <b>1</b> źle", page)
        self.assertIn("Nie ma tu już propozycji", self.post(CEPIK, "1").get_data(as_text=True))

    def test_saving_the_page_leaves_contradictions_and_other_cars_alone(self):
        before = {vin: self.car(vin) for vin, c in CARS.items() if c[-1] in ("check", None)}
        self.assertEqual(self.post(list(CARS), "1", htmx=False).status_code, 302)
        self.assertEqual({vin: self.car(vin) for vin in before}, before)
        self.assertEqual(self.car(CEPIK)[:2], ("Polska", "Salon Polska"))
        self.post(CHECK, "0")
        self.assertNotIn(CHECK, self.client.get("/verify?issue=new_pl").get_data(as_text=True))

    def test_an_import_decided_by_a_person_is_kept(self):
        conn = db.get_db()
        conn.execute("UPDATE vehicles SET imported_from = NULL, imported_from_checked_at = '2026-12-30' WHERE vin = ?", (CEPIK,))
        conn.commit()
        conn.close()
        self.post(CEPIK, "1")
        self.assertEqual(self.car(CEPIK)[:2], ("Polska", None))
        self.assertEqual(self.post(CEPIK, "").status_code, 400)


if __name__ == "__main__":
    unittest.main()
