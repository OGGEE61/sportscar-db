"""Cars without a VIN: an ad without a real VIN (none, a fake one, one of another make) is approved
as a car with a placeholder VIN for that ad, keeps its sightings while the ad is up, moves to its VIN
when the ad shows one (into the car that has it, if any), and stays out of the checking queues."""
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "scrapers")]

os.environ["DB_BACKEND"] = "sqlite"
os.environ["API_TOKEN"] = "test-token"
TEST_DB_PATH = os.path.join(ROOT, "tests", "test_cars_without_vin.db")

import db
from app import app
from webapp.services import verification
from webapp.services.listings import _approve_listing

TOKEN = {"Authorization": "Bearer test-token"}
PLH = "UNVERIFIED-OTOMOTO-1"
VIN = "WBS8M9C50J5K99001"


class NoVinCase(unittest.TestCase):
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

    def tearDown(self):
        for suffix in ("", "-shm", "-wal"):
            if os.path.exists(TEST_DB_PATH + suffix):
                os.remove(TEST_DB_PATH + suffix)

    def ingest(self, sid="1", vin=None, make="BMW", price=200000):
        res = self.client.post("/api/ingest_pending", headers=TOKEN, json={
            "source": "otomoto", "source_listing_id": sid, "make": make, "model": "M3", "year": 2018,
            "price_pln": price, "vin": vin})
        return res.get_json()

    def approve(self, sid="1"):
        conn = db.get_db()
        ad = conn.execute("SELECT * FROM pending_listings WHERE source_listing_id = ?", (sid,)).fetchone()
        vin = _approve_listing(conn, ad)
        conn.commit()
        conn.close()
        return vin

    def rows(self, sql, *params):
        conn = db.get_db()
        rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
        conn.close()
        return rows


class TestApproval(NoVinCase):
    def test_an_ad_without_a_vin_becomes_a_car_without_a_vin_at_once(self):
        self.assertEqual(self.ingest()["tag"], "new")             # no review: nobody can add the VIN there
        car = self.rows("SELECT vin, car_id, vin_status FROM vehicles")[0]
        self.assertEqual(car, {"vin": PLH, "car_id": -1, "vin_status": "placeholder"})      # shown as a code
        self.assertEqual(self.rows("SELECT vin, status FROM pending_listings"), [{"vin": PLH, "status": "approved"}])
        self.assertEqual(len(self.rows("SELECT * FROM listing_observations WHERE vin = ?", PLH)), 1)

    def test_a_fake_vin_or_one_of_another_make_gives_a_car_without_a_vin(self):
        conn = db.get_db()
        conn.execute("INSERT INTO pending_listings (source, source_listing_id, make, model, vin, status) VALUES "
                     "('otomoto', '1', 'BMW', 'X3 M', 'WBSTS010609B33333', 'pending'), "
                     "('otomoto', '2', 'Audi', 'R8', 'WP0AA2A72JL100755', 'pending')")
        conn.commit()
        conn.close()
        self.assertEqual(self.approve("1"), "UNVERIFIED-OTOMOTO-1")
        self.assertEqual(self.approve("2"), "UNVERIFIED-OTOMOTO-2")

    def test_an_ad_with_a_real_vin_keeps_it(self):
        self.ingest(vin=VIN)
        self.assertEqual(self.approve(), VIN)
        self.assertEqual(self.rows("SELECT vin FROM pending_listings"), [{"vin": VIN}])


class TestIngest(NoVinCase):
    def test_a_car_without_a_vin_keeps_its_price_history(self):
        self.ingest(price=200000)
        self.assertEqual(self.ingest(price=190000)["tag"], "price_updated")
        prices = [r["price_pln"] for r in self.rows("SELECT price_pln FROM listing_observations WHERE vin = ? ORDER BY id", PLH)]
        self.assertEqual(prices, [200000, 190000])

    def test_the_car_moves_to_the_vin_its_ad_shows_later(self):
        self.ingest()
        self.ingest(vin=VIN)
        cars = self.rows("SELECT vin, car_id FROM vehicles")
        self.assertEqual(cars, [{"vin": VIN, "car_id": 1}])
        self.assertEqual({r["vin"] for r in self.rows("SELECT vin FROM listing_observations")}, {VIN})
        self.assertEqual(self.rows("SELECT vin FROM pending_listings"), [{"vin": VIN}])
        self.assertEqual(self.rows("SELECT old_vin, new_vin FROM vin_correction_log"), [{"old_vin": PLH, "new_vin": VIN}])

    def test_into_the_car_that_already_has_the_vin(self):
        self.ingest(sid="2", vin=VIN)          # the same car on another ad, with its VIN
        self.approve("2")
        self.ingest()
        self.ingest(vin=VIN)
        self.assertEqual(self.rows("SELECT vin, car_id FROM vehicles"), [{"vin": VIN, "car_id": 1}])
        self.assertEqual(len(self.rows("SELECT * FROM listing_observations WHERE vin = ?", VIN)), 3)   # 2 approvals, 1 seen again

    def test_a_fake_vin_or_one_of_another_make_does_not_move_it(self):
        self.ingest()
        self.ingest(vin="WBSTS010609B33333")
        self.ingest(vin="WP0AA2A72JL100755")
        self.assertEqual([r["vin"] for r in self.rows("SELECT vin FROM vehicles")], [PLH])

    def test_a_vin_of_another_make_does_not_join_an_ad_to_that_car(self):
        self.ingest(sid="2", vin="WP0AA2A72JL100755", make="Porsche")
        self.approve("2")
        self.assertEqual(self.ingest(sid="3", vin="WP0AA2A72JL100755", make="Audi")["tag"], "new")   # a car without a VIN
        self.assertEqual(self.rows("SELECT vin FROM pending_listings WHERE source_listing_id = '3'"),
                         [{"vin": "UNVERIFIED-OTOMOTO-3"}])

    def test_an_otomoto_vin_behind_show_vin_waits_for_the_reveal(self):
        res = self.client.post("/api/ingest_pending", headers=TOKEN, json={
            "source": "otomoto", "source_listing_id": "5", "make": "BMW", "model": "M3", "year": 2018,
            "vin": None, "vin_confidence": "found_in_schema"})
        self.assertEqual(res.get_json()["tag"], "pending")
        self.assertEqual(self.rows("SELECT COUNT(*) AS n FROM vehicles"), [{"n": 0}])

    def test_an_ad_with_a_new_real_vin_waits_for_review(self):
        self.assertEqual(self.ingest(vin=VIN)["tag"], "pending")


class TestReject(NoVinCase):
    def test_rejecting_the_ad_takes_its_car_without_a_vin_away(self):
        self.ingest()                                                # "not this model": out of the statistics
        ad = self.rows("SELECT id FROM pending_listings")[0]["id"]
        self.client.post(f"/review/{ad}/reject?ajax=1", data={"reason": "removed from approved"})
        self.assertEqual(self.rows("SELECT COUNT(*) AS n FROM vehicles"), [{"n": 0}])
        self.assertEqual(self.rows("SELECT COUNT(*) AS n FROM listing_observations"), [{"n": 0}])
        self.assertEqual(self.rows("SELECT status FROM pending_listings"), [{"status": "rejected"}])

    def test_bulk_reject_too_and_a_car_with_a_vin_stays(self):
        self.ingest()
        self.ingest(sid="2", vin=VIN)
        self.approve("2")
        ids = [r["id"] for r in self.rows("SELECT id FROM pending_listings")]
        self.client.post("/review/bulk_reject?ajax=1", data={"ids": ids})
        self.assertEqual([r["vin"] for r in self.rows("SELECT vin FROM vehicles")], [VIN])


class TestQueues(NoVinCase):
    def setUp(self):
        super().setUp()
        self.ingest()
        conn = db.get_db()
        conn.execute("UPDATE vehicles SET registration_plate = 'WW12345', first_registration_date = '2018-05-05', "
                     "origin_market = 'Polska', origin_hint_market = 'USA'")
        conn.commit()
        conn.close()

    def test_cars_without_a_vin_are_not_checked(self):
        from scripts.fetch_cepik import cars_to_check
        conn = db.get_db()
        try:
            self.assertEqual(list(cars_to_check(conn, 10)), [])
            self.assertEqual(verification.cars_to_check(conn, 10), ([], 0))
            counts = verification.verify_counts(conn)
            self.assertEqual(verification.verify_cars(conn, "unchecked"), ([], 0))
        finally:
            conn.close()
        self.assertEqual(set(counts.values()), {0})


class TestPages(NoVinCase):
    def setUp(self):
        super().setUp()
        from webapp.model_catalog import DEFAULT_MODEL_ID
        self.model = DEFAULT_MODEL_ID
        conn = db.get_db()
        for vin, sid in ((VIN, "1"), (PLH, "2")):
            conn.execute("INSERT INTO vehicles (vin, make, model, year, model_id, vin_status) VALUES (?, 'BMW', 'M3', 2018, ?, ?)",
                         (vin, self.model, "placeholder" if vin == PLH else "unverified"))
            conn.execute("INSERT INTO listing_observations (vin, source, source_listing_id, price_pln, mileage_km, observed_at) "
                         "VALUES (?, 'otomoto', ?, 200000, 50000, '2026-12-01')", (vin, sid))
        conn.commit()
        conn.close()

    def test_models_show_cars_without_a_vin_on_request(self):
        page = self.client.get(f"/models?model={self.model}").get_data(as_text=True)
        self.assertIn("+ 1 bez VIN-u", page)
        self.assertNotIn(f"/vehicle/{PLH}", page)
        page = self.client.get(f"/models?model={self.model}&vin=all").get_data(as_text=True)
        self.assertIn("w tym 1 bez VIN-u", page)
        self.assertIn(f"/vehicle/{PLH}", page)
        self.assertIn('name="vin" value="all"', page)      # the engine filter keeps the choice

    def test_the_vin_base_filters_and_labels_them(self):
        page = self.client.get("/vehicles?status=real").get_data(as_text=True)
        self.assertIn(VIN, page)
        self.assertNotIn(f"/vehicle/{PLH}", page)
        page = self.client.get("/vehicles?status=placeholder").get_data(as_text=True)
        self.assertIn(f"/vehicle/{PLH}", page)
        self.assertIn("bez VIN-u", page)


class TestStoredAds(NoVinCase):
    def test_ads_rejected_for_the_vin_become_cars_without_a_vin(self):
        from scripts.maintenance import novin_ads_to_cars as job
        conn = db.get_db()
        for sid, status, notes, active, vc in (
                ("1", "rejected", "Missing/Invalid VIN", 1, None),
                ("2", "rejected", "Missing/Invalid VIN", 0, None),        # gone from the site
                ("3", "rejected", "Fałszywy VIN", 1, None),
                ("4", "rejected", "Nowe X3 G45 (M50), nie M40i G01", 1, None),   # another model: stays out
                ("5", "pending", None, 1, None),
                ("6", "pending", None, 1, "found_in_schema")):            # VIN behind "Show VIN": waits
            conn.execute("""INSERT INTO pending_listings (source, source_listing_id, make, model, year, status,
                            review_notes, is_listing_active, vin_confidence, price_pln, scraped_at, checked_at)
                            VALUES ('otomoto', ?, 'BMW', 'M3', 2018, ?, ?, ?, ?, 200000, '2026-11-01', '2026-11-20')""",
                         (sid, status, notes, active, vc))
        conn.commit()
        ads = job.ads_to_turn(conn)
        self.assertEqual(sorted(a["source_listing_id"] for a in ads), ["1", "2", "3", "5"])
        self.assertEqual(sorted(a["source_listing_id"] for a in job.ads_to_turn(conn, active_only=True)), ["1", "3", "5"])
        for ad in ads:
            job.turn(conn, ad)
        conn.commit()
        conn.close()
        cars = {r["vin"] for r in self.rows("SELECT vin FROM vehicles")}
        self.assertEqual(cars, {f"UNVERIFIED-OTOMOTO-{sid}" for sid in "1235"})
        sightings = {r["source_listing_id"]: r["removed_at"] for r in self.rows(
            "SELECT source_listing_id, removed_at FROM listing_observations")}
        self.assertEqual(sightings, {"1": None, "2": "2026-11-20", "3": None, "5": None})
        self.assertEqual({r["source_listing_id"]: r["status"] for r in self.rows(
            "SELECT source_listing_id, status FROM pending_listings WHERE source_listing_id IN ('4', '6')")},
            {"4": "rejected", "6": "pending"})


if __name__ == "__main__":
    unittest.main()
