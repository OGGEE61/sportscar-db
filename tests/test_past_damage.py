"""Damage behind the car, told by its ad ("sprowadzony z USA po niewielkiej szkodzie"): found in the
text (validation.past_damage_in_text), stored on arrival, proposed on the Weryfikacja page and added
to the damage history or dismissed with one click."""
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "scrapers")]

os.environ["DB_BACKEND"] = "sqlite"
os.environ["API_TOKEN"] = "test-token"
TEST_DB_PATH = os.path.join(ROOT, "tests", "test_past_damage.db")

import db
from app import app
from validation import past_damage_in_text
from webapp.services import verification
from webapp.services.listings import _approve_listing

TOKEN = {"Authorization": "Bearer test-token"}
VIN = "3MW49FF03P8D13476"


class TestDetector(unittest.TestCase):
    # From real ads (2026-11/12)
    def test_finds_damage_behind_the_car(self):
        for text in [
            "Sprowadzony z Kanady na użytek własny z niewielką szkodą, posiadam zdjęcia z uszkodzeniami oraz naprawą.",
            "BMW było sprowadzone po niewielkiej szkodzie (zdjęcia do wglądu).",
            "Auto sprowadzone z USA , był uszkodzony prawy przedni błotnik został zakupiony nowy i pomalowany.",
            "Samochód został sprowadzony z USA z uszkodzeniem lewej przedniej części nadwozia.",
            "Auto zostało sprowadzone z Kanady i profesjonalnie naprawione.",
            "Auto miało w swojej historii uszkodzenie (na wszystkie pytania odpowiem telefonicznie)",
            "Auto sprowadzone z Niemiec po naprawie przodu.",
            "Dla pełnej transparentności Carfax oraz zdjęcia sprzed naprawy dostępne do wglądu.",
            "Auto bezwypadkowe, ale miało szkodę parkingową za czasu pierwszego właściciela.",
            "Auto było nie groźnie uszkodzone.",
            "Przed zakupem przeze mnie posiadał szkodę w tylnej części nadwozia.",
            "Samochód sprowadzony z USA prywatnie z małą szkodą więc akcyzę trzeba było zapłacić ogromną.",
        ]:
            self.assertIsNotNone(past_damage_in_text("", text), text)

    def test_leaves_alone_what_is_not_damage_behind_the_car(self):
        for text in [
            "Bezwypadkowy, Salon Polska",
            "Samochód jako BEZWYPADKOWY został kupiony w Japonii z przebiegiem 18.644 km",
            "Sprowadzony jako bezwypadkowy z delikatną obcierką przedniego zderzaka.",
            "Proszę nie porównywać auta do aut z USA.",
            "Samochód nigdy nie był uszkodzony.",
            "Auto zostało sprowadzone z USA bez szkody blacharskiej.",
            "Nie jest to egzemplarz odbudowany po poważnym wypadku.",
            "Funkcja automatycznego hamowania po kolizji, przycisk sport.",
            "Jeśli jakiś element wnętrza był zużyty lub uszkodzony, został wymieniony.",
            "Ślady wizualne wynikają jedynie z naturalnej eksploatacji, a nie z kolizji.",
            "Zdjęcia z aukcji włącznie z pomiarami grubości lakieru.",
            "Auto uszkodzone, do naprawy blacharskiej.",          # damaged now: damage_in_text's
        ]:
            self.assertIsNone(past_damage_in_text("", text), text)


class TestVerifyTab(unittest.TestCase):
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
        self.client.post("/api/ingest_pending", headers=TOKEN, json={
            "source": "autoplac", "source_listing_id": "1", "source_url": "https://autoplac.pl/oferta/1",
            "make": "BMW", "model": "Seria 3", "year": 2023, "vin": VIN, "origin_market": "Kanada",
            "raw_description": "Sprowadzony z Kanady na użytek własny z niewielką szkodą, posiadam zdjęcia."})
        conn = db.get_db()
        _approve_listing(conn, conn.execute("SELECT * FROM pending_listings").fetchone(), overrides={"vin": VIN})
        conn.commit()
        conn.close()

    def tearDown(self):
        for suffix in ("", "-shm", "-wal"):
            if os.path.exists(TEST_DB_PATH + suffix):
                os.remove(TEST_DB_PATH + suffix)

    def tab(self):
        conn = db.get_db()
        try:
            return verification.verify_cars(conn, "past")
        finally:
            conn.close()

    def reports(self):
        conn = db.get_db()
        try:
            return [dict(r) for r in conn.execute("SELECT accident_free, notes, country, inspection_by FROM condition_reports")]
        finally:
            conn.close()

    def test_the_ad_is_proposed_on_the_weryfikacja_page(self):
        cars, total = self.tab()
        self.assertEqual(total, 1)
        self.assertIn("z niewielką szkodą", cars[0]["marks"][0]["quote"])
        page = self.client.get("/verify?issue=past").get_data(as_text=True)
        self.assertIn("Dodaj wpis o szkodzie", page)
        self.assertIn("z niewielką szkodą", page)

    def test_add_writes_the_damage_history_entry(self):
        res = self.client.post(f"/verify/past_damage/{VIN}", data={"action": "add"})
        self.assertIn("Dodano wpis", res.get_data(as_text=True))
        [entry] = self.reports()
        self.assertEqual(entry["accident_free"], 0)
        self.assertEqual(entry["country"], "Kanada")
        self.assertEqual(entry["inspection_by"], "https://autoplac.pl/oferta/1")
        self.assertTrue(entry["notes"].endswith("(według ogłoszenia)"))
        self.assertEqual(self.tab(), ([], 0))

    def test_dismiss_removes_the_proposal(self):
        self.client.post(f"/verify/past_damage/{VIN}", data={"action": "dismiss"})
        self.assertEqual(self.reports(), [])
        self.assertEqual(self.tab(), ([], 0))

    def test_the_migration_finds_it_in_stored_ads(self):
        conn = db.get_db()
        conn.execute("UPDATE pending_listings SET past_damage = NULL")
        conn.execute("DELETE FROM schema_migrations WHERE version = 38")
        conn.commit()
        conn.close()
        db.init_db()
        self.assertEqual(self.tab()[1], 1)


if __name__ == "__main__":
    unittest.main()
