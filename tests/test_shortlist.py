"""/dla-mnie: the active ads of the models the user wants to buy, within a mileage and a price, without a
damage or an origin that means one, best equipped first."""
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "scrapers")]

os.environ["DB_BACKEND"] = "sqlite"
TEST_DB_PATH = os.path.join(ROOT, "tests", "test_shortlist.db")

import db
from app import app
from webapp.services import shortlist as sl


def ad(vin="V1", model="Seria 3", variant="M340i G20", year=2020, power=374, price=200000, km=60000, **extra):
    return dict({"vin": vin, "model": model, "variant": variant, "year": year, "power_hp": power, "price_pln": price,
                 "mileage_km": km, "listed_at": "2026-12-20 10:00:00", "title": "", "equipment": "", "ai_equipment": "",
                 "description": "", "damaged": 0, "damage_history": 0, "past_damage": None, "import_offer": 0,
                 "origin_market": None, "first_owner": None}, **extra)


class TestWhich(unittest.TestCase):
    def keys(self, *ads, **kwargs):
        return [i["vin"] for i in sl.shortlist(list(ads), **kwargs)["items"]]

    def test_only_the_f22_m240i_is_watched_and_the_m2_competition_is_told_from_the_plain_m2_by_power(self):
        f22, g42 = ad(model="Seria 2", variant="M240i", year=2019), ad("V2", model="Seria 2", variant="M240i", year=2023)
        self.assertEqual((sl.model_key(f22), sl.model_key(g42)), ("m240i_f22", None))
        self.assertEqual([i["vin"] for i in sl.shortlist([f22, g42])["items"]], ["V1"])
        self.assertEqual(sl.model_key(ad(model="M2", variant="F87", power=410)), "m2c")
        self.assertIsNone(sl.model_key(ad(model="M2", variant="F87", power=370)))     # the plain M2
        self.assertIsNone(sl.model_key(ad(model="RS3", variant="8V", year=2016)))     # before the facelift
        self.assertEqual(sl.model_key(ad(model="RS4", variant="B9 Avant")), "rs4")

    def test_mileage_and_price_limits_with_a_margin_to_haggle(self):
        ads = [ad("OK"), ad("KM", km=100001), ad("DEAR", price=275001), ad("HAGGLE", price=260000), ad("NOKM", km=None)]
        shown = {i["vin"]: i for i in sl.shortlist(ads)["items"]}
        self.assertEqual(set(shown), {"OK", "HAGGLE", "NOKM"})
        self.assertEqual((shown["OK"]["haggle"], shown["HAGGLE"]["haggle"]), (False, True))

    def test_a_car_with_a_past_or_from_america_is_left_out_and_counted(self):
        ads = [ad("A", damaged=1), ad("B", damage_history=1), ad("C", past_damage="po szkodzie"), ad("D", import_offer=1),
               ad("E", origin_market="USA"), ad("F", origin_market="Kanada"), ad("GOOD", origin_market="Polska")]
        result = sl.shortlist(ads)
        self.assertEqual(([i["vin"] for i in result["items"]], result["left_out"]), (["GOOD"], 6))

    def test_a_car_on_two_sites_shows_once_by_its_lowest_price(self):
        self.assertEqual([i["price_pln"] for i in sl.shortlist([ad(price=210000), ad(price=190000)])["items"]], [190000])

    def test_the_model_chip_filters_but_the_counts_stay(self):
        ads = [ad("A"), ad("B", model="X3", variant="M40i G01")]
        result = sl.shortlist(ads, model="x3")
        self.assertEqual(([i["vin"] for i in result["items"]], result["counts"]["m340i"], result["counts"]["x3"]), (["B"], 1, 1))


class TestAge(unittest.TestCase):
    def test_days_since_the_first_sighting(self):
        from datetime import datetime
        now = datetime(2026, 12, 22, 12, 0, 0)
        self.assertEqual(sl.age_days("2026-12-22 08:00:00", now), 0)
        self.assertEqual(sl.age_days("2026-12-01 08:00:00", now), 21)
        self.assertIsNone(sl.age_days(None, now))

    def test_the_longest_listed_come_first_and_unknown_starts_go_last(self):
        ads = [ad("NEW", listed_at="2026-12-20 10:00:00"), ad("OLD", listed_at="2026-11-01 10:00:00"),
               ad("NONE", listed_at=None), ad("MID", listed_at="2026-12-01 10:00:00")]
        order = lambda sort: [i["vin"] for i in sl.shortlist(ads, sort=sort)["items"]]
        self.assertEqual(order("oldest"), ["OLD", "MID", "NEW", "NONE"])
        self.assertEqual(order("new"), ["NEW", "MID", "OLD", "NONE"])


class TestPriceChange(unittest.TestCase):
    def test_the_change_since_the_first_sighting(self):
        self.assertEqual(sl.price_change(ad(price=190000, first_price=200000)), {"from": 200000, "pct": -5.0})
        self.assertEqual(sl.price_change(ad(price=210000, first_price=200000)), {"from": 200000, "pct": 5.0})
        self.assertIsNone(sl.price_change(ad(price=200000, first_price=200000)))
        self.assertIsNone(sl.price_change(ad(price=200000, first_price=None)))
        self.assertEqual(sl.shortlist([ad(price=190000, first_price=200000)])["items"][0]["price_change"]["pct"], -5.0)


class TestEquipment(unittest.TestCase):
    def test_options_and_signs_are_read_from_the_ad(self):
        item = ad(equipment="Head-Up, Harman Kardon, dach panoramiczny, skóra Vernasca", description="Bezwypadkowy, serwis ASO",
                  first_owner=1)
        options, signs = sl.equipment_of(item)
        self.assertEqual(options, ["Head-Up", "Nagłośnienie premium", "Dach panoramiczny", "Skóra"])
        self.assertEqual(signs, ["Bezwypadkowy", "Serwis ASO", "1. właściciel"])

    def test_not_accident_free_is_not_a_good_sign(self):
        self.assertEqual(sl.equipment_of(ad(description="auto niebezwypadkowe"))[1], [])

    def test_best_equipped_first(self):
        poor, rich = ad("POOR"), ad("RICH", equipment="Head-Up, panorama, skóra, Harman")
        self.assertEqual([i["vin"] for i in sl.shortlist([poor, rich], sort="equipment")["items"]], ["RICH", "POOR"])


class TestFlags(unittest.TestCase):
    def test_the_markers_are_asked_for_in_chunks_small_enough_for_d1(self):
        from webapp.services import deals

        class Conn:
            def __init__(self):
                self.sizes = []

            def execute(self, sql, params):
                self.sizes.append(len(params))
                return mock.Mock(fetchall=lambda: [{"vin": v, "flag_ad": "active"} for v in params])
        conn = Conn()
        items = [{"vin": f"V{i:03d}"} for i in range(122)]
        shown = deals.add_flags(conn, items)
        self.assertEqual(conn.sizes, [50, 50, 22])
        self.assertTrue(all(d["flag_ad"] == "active" for d in shown) and len(shown) == 122)


class TestPage(unittest.TestCase):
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
        conn = db.get_db()
        conn.execute("INSERT INTO vehicles (vin, make, model, variant, year, power_hp, model_id) VALUES ('WBA00000000000001', 'BMW', 'Seria 3', 'M340i G20', 2020, 374, 'm340i_g20')")
        conn.execute("INSERT INTO pending_listings (source, source_listing_id, status, vin, equipment) VALUES ('otomoto', 'a1', 'approved', 'WBA00000000000001', 'Head-Up')")
        conn.execute("INSERT INTO listing_observations (vin, source, source_listing_id, source_url, price_pln, mileage_km) "
                     "VALUES ('WBA00000000000001', 'otomoto', 'a1', 'https://ad/a1', 199000, 55000)")
        conn.commit()
        conn.close()

    def tearDown(self):
        for suffix in ("", "-shm", "-wal"):
            if os.path.exists(TEST_DB_PATH + suffix):
                os.remove(TEST_DB_PATH + suffix)

    def test_the_list_comes_in_pages_and_the_next_one_has_no_summary(self):
        conn = db.get_db()
        conn.execute("INSERT INTO vehicles (vin, make, model, variant, year, power_hp, model_id) VALUES ('WBA00000000000002', 'BMW', 'Seria 3', 'M340i G20', 2021, 374, 'm340i_g20')")
        conn.execute("INSERT INTO pending_listings (source, source_listing_id, status, vin) VALUES ('otomoto', 'a2', 'approved', 'WBA00000000000002')")
        conn.execute("INSERT INTO listing_observations (vin, source, source_listing_id, source_url, price_pln, mileage_km) "
                     "VALUES ('WBA00000000000002', 'otomoto', 'a2', 'https://ad/a2', 210000, 30000)")
        conn.commit()
        conn.close()
        with mock.patch.object(sl, "PAGE_SIZE", 1):
            first = self.client.get("/api/dla-mnie").get_data(as_text=True)
            second = self.client.get("/api/dla-mnie?page=2").get_data(as_text=True)
        self.assertEqual((first.count('class="card h-100'), second.count('class="card h-100')), (1, 1))
        self.assertIn("Pokaż więcej (1)", first)
        self.assertIn("2 aut", first)                       # the summary counts all of them
        self.assertNotIn("Pokaż więcej", second)
        self.assertNotIn("pasujących do kryteriów", second)
        self.assertIn("dziś na rynku", first + second)

    def test_the_shell_and_the_list(self):
        self.assertEqual(self.client.get("/dla-mnie").status_code, 200)
        page = self.client.get("/api/dla-mnie?model=m340i&sort=equipment")
        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)
        self.assertIn("199 000 zł", html)
        self.assertIn("Head-Up", html)
        self.assertIn("Brak pasujących", self.client.get("/api/dla-mnie?model=rs4").get_data(as_text=True))
        self.assertNotIn("było ", html)                     # one price so far

    def test_a_cut_price_shows_the_first_one(self):
        conn = db.get_db()
        conn.execute("UPDATE listing_observations SET observed_at = datetime('now', '-1 day')")
        conn.execute("INSERT INTO listing_observations (vin, source, source_listing_id, source_url, price_pln, mileage_km) "
                     "VALUES ('WBA00000000000001', 'otomoto', 'a1', 'https://ad/a1', 189000, 55000)")
        conn.commit()
        conn.close()
        html = self.client.get("/api/dla-mnie").get_data(as_text=True)
        self.assertIn("189 000 zł", html)
        self.assertIn("było 199 000 zł (−5%)", html)


if __name__ == "__main__":
    unittest.main()
