"""Distance from Poznań, a listing's price against the market, and the old /poznan addresses."""
import os
import sys
import unittest
from datetime import datetime, timedelta
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ["DB_BACKEND"] = "sqlite"
TEST_DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_deals.db")

import db
from app import app
from webapp.regions import PLACE_COORDS, km_from_poznan, place_name, resolve_region
from webapp.services import deals

NOW = datetime(2026, 11, 11, 12, 0, 0)


def stamp(days_ago):
    return (NOW - timedelta(days=days_ago)).strftime("%Y-%m-%d %H:%M:%S")


def listing(vin, price, year=2015, city="Poznań", listed=1, seen=0, removed=False, damaged=False,
            variant="F80 M3", **extra):
    return dict(vin=vin, source="otomoto", source_listing_id=f"id-{vin}", source_url=f"https://x/{vin}",
                title="BMW M3", price_pln=price, mileage_km=50000, location_city=city, location_region=None,
                observed_at=stamp(seen), listed_at=stamp(listed), removed_at=stamp(seen) if removed else None,
                make="BMW", model="M3", variant=variant, year=year, power_hp=431, photo=None,
                vin_status="unverified", damaged=1 if damaged else 0, **extra)


def market_of(prices, year=2015, city="Warszawa"):
    """Cars elsewhere in Poland that set the median, listed long ago."""
    return [listing(f"M{i:016d}", p, year=year, city=city, listed=100) for i, p in enumerate(prices)]


class TestDistance(unittest.TestCase):
    def test_place_name_strips_region_and_district(self):
        self.assertEqual(place_name("Poznań, Wielkopolskie"), "Poznań")
        self.assertEqual(place_name("Poznań - Grunwald"), "Poznań")
        self.assertEqual(place_name(None), "")

    def test_distances(self):
        self.assertEqual(km_from_poznan("Poznań, Wielkopolskie"), 0)
        self.assertTrue(5 <= km_from_poznan("Luboń") <= 10)
        self.assertTrue(40 <= km_from_poznan("Gniezno") <= 55)
        self.assertTrue(135 <= km_from_poznan("Wrocław") <= 155)
        self.assertIsNone(km_from_poznan("Nigdzie"))

    def test_ambiguous_village_names_are_not_guessed(self):
        for name in ("Piotrowice", "Kościelna Wieś", "Lipka"):
            self.assertNotIn(name, PLACE_COORDS)

    def test_listing_region(self):
        self.assertEqual(resolve_region(None, "Wijewo, Wielkopolskie"), "PL-WP")
        self.assertEqual(resolve_region(None, "Swadzim"), "PL-WP")  # from the coordinates table
        self.assertEqual(resolve_region("PL-MZ", "Poznań"), "PL-MZ")
        self.assertEqual(resolve_region(None, "Gorzów Wielkopolski"), "PL-LB")


class TestCompare(unittest.TestCase):
    def test_median_of_close_years(self):
        rows = market_of([100_000, 110_000, 120_000, 130_000, 140_000]) + [listing("A" * 17, 96_000)]
        cmp = deals.compare(rows[-1], deals.market(rows))
        self.assertEqual(cmp["median"], 120_000)
        self.assertEqual(cmp["count"], 5)
        self.assertEqual(cmp["basis"], "rocznik ±1")
        self.assertAlmostEqual(cmp["diff"], -0.2)
        self.assertEqual(deals.verdict(cmp["diff"]), "deal")

    def test_widens_years_but_never_past_three(self):
        rows = market_of([100_000] * 5, year=2012) + [listing("A" * 17, 90_000, year=2015)]
        self.assertEqual(deals.compare(rows[-1], deals.market(rows))["basis"], "rocznik ±3")
        rows = market_of([100_000] * 5, year=2011) + [listing("A" * 17, 90_000, year=2015)]
        self.assertIsNone(deals.compare(rows[-1], deals.market(rows)))

    def test_too_few_cars_no_comparison(self):
        rows = market_of([100_000] * 4) + [listing("A" * 17, 50_000)]
        self.assertIsNone(deals.compare(rows[-1], deals.market(rows)))

    def test_the_listing_does_not_vote_on_itself_and_a_car_votes_once(self):
        relisted = [listing("R" * 17, 1_000_000, listed=50, seen=40) for _ in range(3)]
        rows = market_of([100_000] * 4) + relisted + [listing("A" * 17, 100_000)]
        # 4 market cars + the relisted car once = 5; the listing itself is not counted
        cmp = deals.compare(rows[-1], deals.market(rows))
        self.assertEqual(cmp["count"], 5)
        self.assertEqual(cmp["median"], 100_000)

    def test_damaged_cars_are_neither_compared_nor_the_market(self):
        rows = market_of([100_000] * 4) + [listing("D" * 17, 10_000, damaged=True), listing("A" * 17, 90_000)]
        groups = deals.market(rows)
        self.assertIsNone(deals.compare(rows[-1], groups))  # only 4 undamaged others
        self.assertIsNone(deals.compare(rows[-2], groups))

    def test_damage_history_is_like_damaged(self):
        crashed = listing("H" * 17, 10_000, damage_history=1)
        rows = market_of([100_000] * 4) + [crashed, listing("A" * 17, 90_000)]
        groups = deals.market(rows)
        self.assertIsNone(deals.compare(crashed, groups))
        self.assertIsNone(deals.compare(rows[-1], groups))  # the crashed car is not one of the 5

    def test_other_variant_is_not_the_market(self):
        rows = market_of([100_000] * 5) + [listing("A" * 17, 90_000, variant="E92 M3")]
        self.assertIsNone(deals.compare(rows[-1], deals.market(rows)))


class TestRoutes(unittest.TestCase):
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

    def test_htmx_is_served_by_the_app(self):
        # Data sections load through htmx; a CDN that does not answer leaves them empty
        page = self.client.get("/dla-mnie").get_data(as_text=True)
        self.assertIn('src="/static/vendor/htmx-1.9.12.min.js"', page)
        self.assertNotIn("unpkg.com", page)
        js = self.client.get("/static/vendor/htmx-1.9.12.min.js")
        self.assertEqual(js.status_code, 200)
        self.assertIn(b"htmx", js.data[:2000])
        js.close()

    def test_the_old_addresses_go_to_dla_mnie(self):
        for path, target in (("/deals?km=25&sort=deal", "/dla-mnie?km=50"), ("/poznan?km=100&days=7", "/dla-mnie?km=100"),
                             ("/poznan?km=woj", "/dla-mnie?km=woj"), ("/api/poznan?km=evil", "/dla-mnie?km=50"),
                             ("/poznan", "/dla-mnie?km=50")):
            res = self.client.get(path)
            self.assertEqual((res.status_code, res.headers["Location"]), (301, target), path)


if __name__ == "__main__":
    unittest.main()
