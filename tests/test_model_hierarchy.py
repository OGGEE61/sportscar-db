"""The model catalog as make → model → generation: every entry is one generation, the entries split
into their generations tell their cars apart, Alpinas are read from the ad's title, and /models opens
a whole model or one generation."""
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_BACKEND"] = "sqlite"

import db
from app import app
from webapp.model_catalog import (
    FAMILIES,
    LEGACY_IDS,
    STANDARD_MODELS,
    alpina_model_id,
    display_name,
    g_class_changes,
    g_class_model_id,
    get_selection,
    reassign_g_class,
    reassign_split_models,
    resolve_model_ids,
)

TEST_DB = os.path.join(ROOT, "tests", "test_model_hierarchy.db")

# vin, make, model, variant, year, power, the generation it is
CARS = [
    ("WBA2G3C54HV000001", "BMW", "Seria 2", "M240i", 2017, 340, "m240i_f22"),
    ("WBA2N3103070000002", "BMW", "Seria 2", "M240i", 2021, 340, "m240i_f22"),
    ("WBA51CM0X08000003", "BMW", "Seria 2", "M240i", 2022, 374, "m240i_g42"),
    ("WBA5000000000004", "BMW", "Seria 2", "M240i", 2021, 374, "m240i_g42"),
    ("WBAFV010800000005", "BMW", "Seria 5", "M550d", 2014, 381, "m550d_f10"),
    ("WBAFV010800000006", "BMW", "Seria 5", "M550d", 2017, 381, "m550d_f10"),
    ("WBAJB910500000007", "BMW", "Seria 5", "M550d", 2018, 400, "m550d_g30"),
    ("WBA31CH0300000016", "BMW", "Seria 5", "545e", 2021, 394, "bmw_545e_g30"),
    ("WUAZZZ42Z9N000008", "Audi", "R8", "V8", 2008, 420, "audi_r8_v8"),
    ("WUAZZZ42XAN000009", "Audi", "R8", "V10", 2010, 525, "audi_r8_42_v10"),
    ("WUAZZZFXXF7000010", "Audi", "R8", "V10", 2015, 610, "audi_r8_4s"),
    ("WUAKBAFX5M7000011", "Audi", "R8", "V10", 2021, 620, "audi_r8_4s"),
    ("TRUZZZ8J0C1000012", "Audi", "TT", "TT RS", 2012, 340, "ttrs_8j"),
    ("TRUZZZFV0J1000013", "Audi", "TT", "TT RS", 2018, 400, "ttrs_8s"),
    ("JHMAP11400S000014", "Honda", "S2000", None, 2002, 240, "honda_s2000_ap1"),
    ("JHMAP11400S000015", "Honda", "S2000", None, 2006, 240, "honda_s2000_lift"),
]


class TestCatalog(unittest.TestCase):
    def test_every_entry_is_one_generation_of_a_model(self):
        ids = [m["id"] for m in STANDARD_MODELS]
        self.assertEqual(len(ids), len(set(ids)))
        for m in STANDARD_MODELS:
            self.assertTrue(m["family"] and m["gen"], m["id"])
            self.assertNotIn(m["id"], LEGACY_IDS)
        self.assertEqual([g["gen"] for g in FAMILIES["f_bmw_m3"]], ["E36", "E46", "E90 / E92 / E93", "F80"])

    def test_a_model_opens_all_its_generations(self):
        m3 = get_selection("f_bmw_m3")
        self.assertTrue(m3["is_family"])
        self.assertEqual(m3["ids"], ["bmw_m3_e36", "bmw_m3_e46", "bmw_m3_e9x", "m3_f80"])
        self.assertEqual((m3["name"], m3["years"]), ("BMW M3", "1992–2018"))

    def test_a_generation_and_a_model_of_one_generation(self):
        e46 = get_selection("bmw_m3_e46")
        self.assertEqual((e46["ids"], e46["family_id"], len(e46["gens"])), (["bmw_m3_e46"], "f_bmw_m3", 4))
        self.assertEqual(get_selection("f_bmw_m4")["ids"], ["m4_f82"])
        self.assertIsNone(get_selection("nope"))

    def test_a_car_is_named_by_its_generation(self):
        self.assertEqual(display_name("g_w463", "Klasa G", "W460 / W461 / W463"), ("Klasa G", "W463"))
        self.assertEqual(display_name(None, "Klasa G", "W460 / W461 / W463"), ("Klasa G", "W460 / W461 / W463"))

    def test_an_old_id_opens_the_whole_model(self):
        self.assertEqual(get_selection("m240i")["ids"], ["m240i_f22", "m240i_g42"])


class TestAlpina(unittest.TestCase):
    def test_chassis_in_the_title_decides(self):
        self.assertEqual(alpina_model_id(None, "Alpina B6 Touring E36", 1996), "alpina_b3_e36")   # a 3 Series
        self.assertEqual(alpina_model_id(None, "Alpina D3 3.0 BITURBO F31", 2014), "alpina_b3_f30")

    def test_chassis_in_the_vin(self):
        self.assertEqual(alpina_model_id("WAPDG3100KAD00001", "BMW-ALPINA D5", 2018), "alpina_b5_g30")

    def test_series_and_year(self):
        self.assertEqual(alpina_model_id(None, "BMW-ALPINA B3 S", 2003), "alpina_b3_e46")
        self.assertEqual(alpina_model_id(None, "Alpina B10 4.6 V8 Touring", 1998), "alpina_b5_e39")
        self.assertEqual(alpina_model_id(None, "Alpina D3s 3.0 Switch-Tronic", 2021), "alpina_b3_g20")
        self.assertEqual(alpina_model_id(None, "BMW-ALPINA XB7", 2021), "alpina_xd3_g07")
        self.assertEqual(alpina_model_id(None, "BMW-ALPINA XD3 Bi-Turbo", 2021), "alpina_xd3_g01")

    def test_no_series_is_no_answer(self):
        self.assertIsNone(alpina_model_id(None, "BMW E24 635 CSI Pakiet Alpina", 1987))
        self.assertIsNone(alpina_model_id(None, "BMW Alpina 4.4 Bi-Turbo", 2011))


class TestGClass(unittest.TestCase):
    """A G-Class without a chassis code in its VIN: the ad names its generation before the year does."""
    def test_the_title_names_the_generation(self):
        self.assertEqual(g_class_model_id("UNVERIFIED-OLX-1", "Mercedes G280 Professional, Greenliner", None), "g_w461")
        self.assertEqual(g_class_model_id("WDB12345678901234", "Mercedes-Benz G 500 4MATIC", None), "g_w463")
        self.assertEqual(g_class_model_id("WDB12345678901234", "Mercedes 240 GD W460", None), "g_w460")

    def test_the_vin_wins(self):
        self.assertIsNone(g_class_model_id("WDB4632761X123456", "Mercedes G 280 Professional", None))
        self.assertIsNone(g_class_model_id("WDCYC7DF1EX123456", "Mercedes 240 GD W460", None))

    def test_the_description_only_when_it_points_to_one(self):
        self.assertEqual(g_class_model_id("UNVERIFIED-OLX-1", "Mercedes Klasa G", "Model W461 z 2005"), "g_w461")
        self.assertIsNone(g_class_model_id("UNVERIFIED-OLX-1", "Mercedes Klasa G", "W460 / W461 / W463"))
        self.assertIsNone(g_class_model_id("UNVERIFIED-OLX-1", "Mercedes Klasa G", "Wolf z wojska"))
        # A title that names one generation is not overruled by its description
        self.assertEqual(g_class_model_id("UNVERIFIED-OLX-1", "Mercedes 250 GD W460", "jak G 500"), "g_w460")

    def test_stored_cars_take_the_generation_their_ad_names(self):
        db.DB_PATH = TEST_DB
        if os.path.exists(TEST_DB):
            os.remove(TEST_DB)
        db.init_db()
        conn = db.get_db()
        for vin, model_id, title in [("UNVERIFIED-OLX-1", "g_w463", "Mercedes G280 Professional"),
                                     ("UNVERIFIED-OLX-2", "g_w460", "Mercedes 240 GD Wolf"),
                                     ("WDB4632761X123456", "g_w463", "Mercedes G 280 Professional")]:
            conn.execute("INSERT INTO vehicles (vin, make, model, year, model_id) VALUES (?, 'Mercedes-Benz', 'Klasa G', 2010, ?)",
                         (vin, model_id))
            conn.execute("INSERT INTO pending_listings (source, source_listing_id, vin, raw_title, scraped_at) "
                         "VALUES ('olx', ?, ?, ?, '2026-12-01')", (vin, vin, title))
        self.assertEqual([c[0] for c in g_class_changes(conn)], ["UNVERIFIED-OLX-1"])
        reassign_g_class(conn)
        got = dict(conn.execute("SELECT vin, model_id FROM vehicles").fetchall())
        conn.close()
        for suffix in ("", "-shm", "-wal"):
            if os.path.exists(TEST_DB + suffix):
                os.remove(TEST_DB + suffix)
        self.assertEqual(got, {"UNVERIFIED-OLX-1": "g_w461", "UNVERIFIED-OLX-2": "g_w460", "WDB4632761X123456": "g_w463"})


class TestSplitGenerations(unittest.TestCase):
    def setUp(self):
        db.DB_PATH = TEST_DB
        if os.path.exists(TEST_DB):
            os.remove(TEST_DB)
        db.init_db()
        conn = db.get_db()
        for vin, make, model, variant, year, hp, _ in CARS:
            conn.execute("INSERT INTO vehicles (vin, make, model, variant, year, power_hp) VALUES (?, ?, ?, ?, ?, ?)",
                         (vin, make, model, variant, year, hp))
        conn.commit()
        conn.close()

    def tearDown(self):
        for suffix in ("", "-shm", "-wal"):
            if os.path.exists(TEST_DB + suffix):
                os.remove(TEST_DB + suffix)

    def test_rules_tell_the_generations_apart(self):
        conn = db.get_db()
        resolved = resolve_model_ids(conn)
        conn.close()
        for vin, *_, want in CARS:
            self.assertEqual(resolved[vin], want, vin)

    def test_cars_of_an_old_id_move_to_their_generation(self):
        conn = db.get_db()
        legacy = {"m240i_f22": "m240i", "m240i_g42": "m240i", "m550d_f10": "m550d", "m550d_g30": "m550d", "bmw_545e_g30": "bmw_545e_g30",
                  "audi_r8_42_v10": "audi_r8_v10", "audi_r8_4s": "audi_r8_v10", "audi_r8_v8": "audi_r8_v8",
                  "ttrs_8j": "ttrs", "ttrs_8s": "ttrs", "honda_s2000_ap1": "honda_s2000", "honda_s2000_lift": "honda_s2000"}
        for vin, *_, want in CARS:
            conn.execute("UPDATE vehicles SET model_id = ? WHERE vin = ?", (legacy[want], vin))
        conn.execute("INSERT INTO vehicles (vin, make, model, variant, year) VALUES ('WAPBF3000EAA00001', 'BMW', 'BMW', 'Alpina', 2014)")
        conn.execute("INSERT INTO pending_listings (source, source_listing_id, vin, raw_title, scraped_at) "
                     "VALUES ('otomoto', 'a1', 'WAPBF3000EAA00001', 'BMW-ALPINA B3 Biturbo', '2026-12-01')")
        reassign_split_models(conn)
        got = dict(conn.execute("SELECT vin, model_id FROM vehicles").fetchall())
        conn.close()
        for vin, *_, want in CARS:
            self.assertEqual(got[vin], want, vin)
        self.assertEqual(got["WAPBF3000EAA00001"], "alpina_b3_f30")

    def test_the_migration_moves_545e_ads_from_the_m550d(self):
        conn = db.get_db()
        conn.execute("DELETE FROM schema_migrations WHERE version = 47")
        conn.execute("UPDATE vehicles SET variant = 'M550d', model_id = 'm550d_g30' WHERE vin = 'WBA31CH0300000016'")
        conn.execute("UPDATE vehicles SET model_id = 'm550d_g30' WHERE vin = 'WBAJB910500000007'")
        for sid, vin, title in (("e", "WBA31CH0300000016", "BMW Seria 5 serii 545E , plug-in"),
                                ("p", None, "BMW Seria 5 545e xDrive"), ("d", "WBAJB910500000007", "BMW M550d")):
            conn.execute("INSERT INTO pending_listings (source, source_listing_id, vin, make, model, variant, raw_title, "
                         "fuel_type, scraped_at) VALUES ('autoplac', ?, ?, 'BMW', 'Seria 5', 'M550d', ?, 'diesel', '2027-01-01')",
                         (sid, vin, title))
        conn.commit()
        conn.close()
        db.init_db()
        conn = db.get_db()
        ads = {r[0]: tuple(r)[1:] for r in conn.execute("SELECT source_listing_id, variant, fuel_type FROM pending_listings")}
        cars = {r[0]: tuple(r)[1:] for r in conn.execute("SELECT vin, variant, model_id FROM vehicles WHERE model = 'Seria 5'")}
        conn.close()
        self.assertEqual(ads, {"e": ("545e", "hybrid"), "p": ("545e", "hybrid"), "d": ("M550d", "diesel")})
        self.assertEqual(cars["WBA31CH0300000016"], ("545e", "bmw_545e_g30"))
        self.assertEqual(cars["WBAJB910500000007"], ("M550d", "m550d_g30"))

    def test_models_page_shows_the_generations(self):
        app.config["TESTING"] = True
        with mock.patch.dict(os.environ):
            os.environ.pop("ADMIN_PASSWORD", None)
            page = app.test_client().get("/models?model=f_bmw_m240i").get_data(as_text=True)
        self.assertIn("Generacja:", page)
        self.assertIn("/models?model=m240i_g42", page)
        self.assertIn("BMW M240i", page)
        # Every block is closed where it opens: one stray </div> pushed the page out of its container
        self.assertEqual(page.count("<div"), page.count("</div>"))

    def test_a_make_opens_its_overview(self):
        app.config["TESTING"] = True
        with mock.patch.dict(os.environ):
            os.environ.pop("ADMIN_PASSWORD", None)
            page = app.test_client().get("/models?make=BMW").get_data(as_text=True)
        self.assertIn("BMW: modele na rynku", page)
        self.assertIn("/models?model=f_bmw_m240i", page)
        self.assertEqual(page.count("<div"), page.count("</div>"))


if __name__ == "__main__":
    unittest.main()
