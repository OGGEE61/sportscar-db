"""The statistics behind the review MCP's model tools (scripts/market_stats.py): what counts as an
active ad, what looks wrong about one, and that cars without a VIN are named by their code."""
import json
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "scrapers")]

os.environ["DB_BACKEND"] = "sqlite"
TEST_DB_PATH = os.path.join(ROOT, "tests", "test_market_stats.db")

import db
from scripts import market_stats as ms


def add_car(conn, vin, model, variant, year, hp, price, km=50000, make="BMW", ad=None, removed=None, source="otomoto"):
    conn.execute("INSERT OR IGNORE INTO vehicles (vin, make, model, variant, year, power_hp) VALUES (?, ?, ?, ?, ?, ?)",
                 (vin, make, model, variant, year, hp))
    conn.execute("INSERT INTO listing_observations (vin, source, source_listing_id, source_url, price_pln, mileage_km, removed_at) "
                 "VALUES (?, ?, ?, ?, ?, ?, ?)", (vin, source, ad or vin[-6:], f"https://ad/{ad or vin[-6:]}", price, km, removed))


class MarketStatsCase(unittest.TestCase):
    def setUp(self):
        db.DB_PATH = TEST_DB_PATH
        for suffix in ("", "-shm", "-wal"):
            if os.path.exists(TEST_DB_PATH + suffix):
                os.remove(TEST_DB_PATH + suffix)
        db.init_db()
        self.conn = db.get_db()
        # Ten ordinary M2s around 300 000 zł and 460 HP
        for i in range(10):
            add_car(self.conn, f"WBS00000000M2{i:04d}", "M2", "G87", 2024, 460, 290000 + i * 2000)
        self.conn.commit()

    def tearDown(self):
        self.conn.close()
        for suffix in ("", "-shm", "-wal"):
            if os.path.exists(TEST_DB_PATH + suffix):
                os.remove(TEST_DB_PATH + suffix)

    def copy(self):
        return ms.open_copy(TEST_DB_PATH)


class TestStats(MarketStatsCase):
    def test_a_removed_ad_is_not_active_and_the_newest_observation_counts(self):
        add_car(self.conn, "WBS00000000REMOVD", "M2", "G87", 2024, 460, 300000, ad="gone")
        self.conn.execute("INSERT INTO listing_observations (vin, source, source_listing_id, price_pln, removed_at) "
                          "VALUES ('WBS00000000REMOVD', 'otomoto', 'gone', 300000, datetime('now'))")
        add_car(self.conn, "WBS00000000REPRIC", "M2", "G87", 2024, 460, 310000, ad="cut")
        self.conn.execute("INSERT INTO listing_observations (vin, source, source_listing_id, price_pln, mileage_km) "
                          "VALUES ('WBS00000000REPRIC', 'otomoto', 'cut', 280000, 51000)")
        self.conn.commit()
        ads = {r["ad_id"]: r for r in ms.active_ads(self.copy())}
        self.assertNotIn("gone", ads)
        self.assertEqual((ads["cut"]["price_pln"], ads["cut"]["mileage_km"]), (280000, 51000))

    def test_model_stats_finds_a_model_by_words_and_gives_the_spread(self):
        stats = ms.model_stats(self.copy(), "m2 g87")
        self.assertEqual((stats["cars"], stats["active_ads"]), (10, 10))
        self.assertEqual(stats["price_pln"]["median"], 299000)
        self.assertEqual(stats["power_hp"]["median"], 460)
        self.assertEqual(stats["median_price_by_year"][2024]["n"], 10)
        self.assertIsNone(ms.model_stats(self.copy(), "no such model"))

    def test_the_copy_is_read_only_and_missing_is_none(self):
        self.assertIsNone(ms.open_copy(TEST_DB_PATH + ".nope"))
        with self.assertRaises(Exception):
            self.copy().execute("DELETE FROM vehicles")


class TestOutliers(MarketStatsCase):
    def reasons(self, vin):
        found = ms.outliers(self.copy(), "m2")["shown"]
        return [r for f in found if f["ad"] == f"https://ad/{vin[-6:]}" for r in f["reasons"]]

    def test_a_leasing_fee_for_a_price_is_found(self):
        add_car(self.conn, "WBS0000000FEE001", "M2", "G87", 2025, 480, 19000, km=9000)
        self.conn.commit()
        self.assertTrue(any("19000" in r for r in self.reasons("WBS0000000FEE001")))

    def test_ordinary_ads_are_not_flagged(self):
        self.assertEqual(ms.outliers(self.copy(), "m2")["found"], 0)

    def test_missing_zero_and_stand_in_mileage_and_year_zero(self):
        add_car(self.conn, "WBS00000000KM0001", "M2", "G87", 2024, 460, 300000, km=999999)
        add_car(self.conn, "WBS00000000YEAR00", "M2", "G87", 0, 460, 300000)
        self.conn.commit()
        self.assertTrue(any("999999" in r for r in self.reasons("WBS00000000KM0001")))
        self.assertTrue(any(r == "rok 0" for r in self.reasons("WBS00000000YEAR00")))

    def test_power_is_held_to_the_model_but_not_for_the_wide_ones(self):
        add_car(self.conn, "WBS0000000POW001", "M2", "G87", 2024, 150, 300000)
        for i in range(10):
            add_car(self.conn, f"WAP0000000ALP{i:03d}", "BMW", "Alpina", 2018, 400, 200000, make="Alpina")
        add_car(self.conn, "WAP0000000ALP999", "BMW", "Alpina", 2019, 608, 250000, make="Alpina")
        self.conn.commit()
        self.assertTrue(any("150 KM" in r for r in self.reasons("WBS0000000POW001")))
        self.assertEqual(ms.outliers(self.copy(), "alpina")["found"], 0)

    def test_a_car_without_a_vin_is_named_by_its_code(self):
        add_car(self.conn, "UNVERIFIED-OTOMOTO-777", "M2", "G87", 2025, 480, 4000)
        self.conn.commit()
        found = ms.outliers(self.copy(), "m2")["shown"]
        names = [f["car"] for f in found]
        self.assertTrue(names and all(not n.startswith("#-") for n in names), names)


class TestText(unittest.TestCase):
    def test_text_flags(self):
        self.assertIn("leasing takeover", ms.text_flags("<p>Odstąpię leasing BMW M2</p>"))
        self.assertIn("installment", ms.text_flags("kwota raty - 4 598 zł; rata grudniowa"))
        self.assertIn("damaged", ms.text_flags("Uszkodzony silnik. Rozebrany"))
        self.assertIn("auction import", ms.text_flags("Auto z licytacji Copart"))

    def test_clean_ads_and_run_flat_equipment_are_not_damage(self):
        self.assertEqual(ms.text_flags("Auto bezwypadkowe, bez żadnych uszkodzeń, bez uszkodzeń lakieru"), [])
        self.assertEqual(ms.text_flags("0258 Ogumienie zdatne do jazdy po uszkodzeniu"), [])
        self.assertEqual(ms.text_flags("Stan idealny, nieuszkodzony"), [])


class TestRecent(MarketStatsCase):
    def accept(self, vin, description, price, import_offer=0):
        self.conn.execute("INSERT INTO pending_listings (source, source_listing_id, status, vin, raw_title, raw_description, "
                          "price_pln, import_offer, mileage_km, reviewed_at) VALUES ('otomoto', ?, 'approved', ?, 'BMW M2', ?, ?, ?, 50000, datetime('now'))",
                          (vin[-6:] + "p", vin, description, price, import_offer))
        self.conn.commit()

    def test_doubtful_accepted_ads_come_with_their_reasons_and_damage_entries(self):
        add_car(self.conn, "WBS0000000LEAS01", "M2", "G87", 2025, 480, 19000, km=9000)
        add_car(self.conn, "WBS0000000IMP001", "M2", "G87", 2023, 460, 250000)
        add_car(self.conn, "WBS0000000OK0001", "M2", "G87", 2024, 460, 295000)
        self.conn.execute("INSERT INTO condition_reports (vin, report_date, accident_free, notes, source_method) "
                          "VALUES ('WBS0000000IMP001', date('now'), 0, 'z aukcji w USA', 'manual')")
        self.accept("WBS0000000LEAS01", "Odstąpię leasing, odstępne 19 000 zł", 19000)
        self.accept("WBS0000000IMP001", "Auto z aukcji w USA", 250000, import_offer=1)
        self.accept("WBS0000000OK0001", "Salon Polska, bezwypadkowy", 295000)
        result = ms.recent_accepted(self.copy(), 110)
        self.assertEqual((result["checked"], result["doubtful"]), (3, 2))
        self.assertTrue(any("leasing takeover" in r for c in result["cars"] for r in c["reasons"]))
        imp = [c for c in result["cars"] if any("oferta importera" in r for r in c["reasons"])][0]
        self.assertEqual(imp["damage_entries"], 1)


class TestCompare(MarketStatsCase):
    def test_a_car_is_placed_among_its_model(self):
        add_car(self.conn, "WBS0000000CHEAP1", "M2", "G87", 2024, 460, 120000)
        self.conn.commit()
        car_id = self.conn.execute("SELECT car_id FROM vehicles WHERE vin = 'WBS0000000CHEAP1'").fetchone()[0]
        result = ms.compare_car(self.copy(), car_id)
        self.assertTrue(result["ads"][0]["price_among_model"].startswith("0. percentyl"))
        self.assertIsNone(ms.compare_car(self.copy(), 999999))


class TestTools(MarketStatsCase):
    def test_the_tools_read_the_copy_and_say_how_old_it_is(self):
        from scripts import review_mcp
        with mock.patch.object(ms, "COPY_PATH", TEST_DB_PATH):
            answer = json.loads(review_mcp.model_stats("m2 g87"))
            self.assertEqual(answer["cars"], 10)
            self.assertIn("copy_age_hours", answer)
            self.assertIn("nic w bazie nie pasuje", review_mcp.model_stats("no such model"))

    def test_without_a_copy_the_tools_say_how_to_make_one(self):
        from scripts import review_mcp
        with mock.patch.object(ms, "COPY_PATH", TEST_DB_PATH + ".nope"):
            self.assertIn("refresh_stats_copy", review_mcp.list_models())


if __name__ == "__main__":
    unittest.main()
