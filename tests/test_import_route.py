"""The country a car was brought to Poland from (vehicles.imported_from), apart from the market it was
built for (origin_market): a European car bought at a Japanese auction is "Europa" by version and
"Japonia" by route."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scrapers"))

os.environ["DB_BACKEND"] = "sqlite"
TEST_DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_import_route.db")

import db
from app import app
from market_resolver import resolve_market
from validation import NOT_IMPORTED, import_country_from_text
from webapp.blueprints.review import decide_import_country
from webapp.services.listings import _approve_listing

PORSCHE_EU = "WP0ZZZ98ZEK181452"
BMW_US = "5YM13EC08P9P39912"


class TestImportCountryFromText(unittest.TestCase):
    def test_the_route_is_read_from_the_ad(self):
        for text, country in (("Auto sprowadzone z Japonii z aukcji, wersja europejska", "Japonia"),
                              ("Sprowadzona ze Szwajcarii w 2020", "Szwajcaria"),
                              ("pochodzi z Holandii, serwisowany w ASO", "Holandia"),
                              ("Import z USA 2019", "USA"),
                              ("Auto z aukcji Copart, lekko uszkodzone", "USA"),
                              ("Salon Polska, pierwszy właściciel", NOT_IMPORTED),
                              ("Samochód krajowy, bezwypadkowy", NOT_IMPORTED)):
            self.assertEqual(import_country_from_text(text), country, text)

    def test_a_denial_or_silence_names_no_route(self):
        self.assertEqual(import_country_from_text("Auto nie jest z USA, sprowadzone z Niemiec"), "Niemcy")
        self.assertIsNone(import_country_from_text("Polecam, stan idealny"))
        self.assertIsNone(import_country_from_text(None))

    def test_a_japanese_route_does_not_make_a_japanese_version(self):
        self.assertIsNone(resolve_market(None, "Auto sprowadzone z Japonii, piękny stan"))
        self.assertEqual(resolve_market(PORSCHE_EU, "Sprowadzony z Japonii"), "Europa")
        # a dealer's list of the markets it imports from says nothing of this car
        template = "Oferujemy profesjonalny import pojazdów z rynków globalnych (USA, Europa, Korea, Japonia, ZEA, Kanada, UK)."
        self.assertIsNone(resolve_market(None, template))
        self.assertNotEqual(resolve_market("WUAZZZFV8N1900413", template), "Zatoka Perska")
        self.assertEqual(resolve_market(None, "Pochodzenie: Zjednoczone Emiraty Arabskie, GCC Specs"), "Zatoka Perska")
        self.assertEqual(resolve_market(None, "Wersja JDM, prawostronna"), "Japonia")

    def test_a_zzz_vin_does_not_make_a_european_version(self):
        # Japanese-market VAG and Porsche cars carry ZZZ VINs too: the ad's word for the version wins
        self.assertEqual(resolve_market("TRUZZZ8J5B1900541", "Samochód wyprodukowany na rynek japoński"), "Japonia")
        self.assertEqual(resolve_market(PORSCHE_EU, "Polecam"), "Europa")


class TestImportedFrom(unittest.TestCase):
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

    def approve_ad(self, vin, sid, description, origin=None, make="Porsche"):
        conn = db.get_db()
        conn.execute("INSERT INTO pending_listings (source, source_listing_id, source_url, status, vin, make, model, "
                     "origin_market, raw_description) VALUES ('autoplac', ?, ?, 'pending', ?, ?, 'Cayman', ?, ?)",
                     (sid, f"https://autoplac.pl/oferta/{sid}", vin, make, origin, description))
        ad = conn.execute("SELECT * FROM pending_listings WHERE source_listing_id = ?", (sid,)).fetchone()
        _approve_listing(conn, ad, overrides={"vin": vin})   # overrides: no fetch of the ad's page
        conn.commit()
        conn.close()

    def car(self, vin=PORSCHE_EU):
        conn = db.get_db()
        row = dict(conn.execute("SELECT * FROM vehicles WHERE vin = ?", (vin,)).fetchone())
        conn.close()
        return row

    def test_version_and_route_are_kept_apart(self):
        self.approve_ad(PORSCHE_EU, "1", "Sprowadzony z Japonii z aukcji", origin="Europa")
        car = self.car()
        self.assertEqual((car["origin_market"], car["imported_from"]), ("Europa", "Japonia"))
        page = self.client.get(f"/vehicle/{PORSCHE_EU}").get_data(as_text=True)
        self.assertIn("Sprowadzony z", page)
        self.assertIn("Japonia", page)

    def test_an_ad_that_does_not_say_keeps_the_known_route(self):
        self.approve_ad(PORSCHE_EU, "1", "Sprowadzony z Japonii", origin="Europa")
        self.approve_ad(PORSCHE_EU, "2", "Polecam", origin="Europa")
        self.assertEqual(self.car()["imported_from"], "Japonia")

    def test_a_decided_route_is_kept_by_scraping(self):
        self.approve_ad(PORSCHE_EU, "1", "Polecam", origin="Europa")
        conn = db.get_db()
        self.assertEqual(decide_import_country(conn, PORSCHE_EU, "Japonia"), (None, 200))
        self.assertEqual(decide_import_country(conn, PORSCHE_EU, "Atlantyda")[1], 400)
        conn.close()
        self.approve_ad(PORSCHE_EU, "2", "Sprowadzony z Niemiec", origin="Europa")
        self.assertEqual(self.car()["imported_from"], "Japonia")

    def test_a_european_car_brought_from_north_america_is_checked_for_damage(self):
        self.approve_ad(PORSCHE_EU, "1", "Import z USA, aukcja", origin="Europa")
        self.assertIn(PORSCHE_EU, self.client.get("/verify?issue=damage").get_data(as_text=True))

    def test_the_origin_filter_reads_both(self):
        self.approve_ad(PORSCHE_EU, "1", "Import z USA", origin="Europa")
        self.assertIn(PORSCHE_EU, self.client.get("/vehicles").get_data(as_text=True))
        self.assertNotIn(PORSCHE_EU, self.client.get("/vehicles?origin=no_usa").get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
