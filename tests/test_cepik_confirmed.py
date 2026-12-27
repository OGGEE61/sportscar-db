"""A car's CEPiK report as a check of its data: the first registration date a newer ad may not replace,
"Potwierdzone w CEPiK" until a newer ad shows up, the report fetched again then, the major damage CEPiK
lists without a damage history entry (Weryfikacja), and the report's events on the car's page."""
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ["DB_BACKEND"] = "sqlite"
TEST_DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_cepik_confirmed.db")

import db
from app import app
from webapp.services.listings import _approve_listing

CAR = "WBS8M9C53J5L01183"


class CepikConfirmedTest(unittest.TestCase):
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

    def approve_ad(self, sid, first_registration_date=None, scraped_at="2026-11-01 10:00:00", vin=CAR):
        """An ad approved as the review queue does."""
        conn = db.get_db()
        conn.execute("INSERT INTO pending_listings (source, source_listing_id, source_url, status, vin, make, model, "
                     "first_registration_date, scraped_at) VALUES ('otomoto', ?, ?, 'pending', ?, 'BMW', 'M3', ?, ?)",
                     (sid, f"https://www.otomoto.pl/oferta/{sid}", vin, first_registration_date, scraped_at))
        ad = conn.execute("SELECT * FROM pending_listings WHERE source_listing_id = ?", (sid,)).fetchone()
        _approve_listing(conn, ad, overrides={"vin": vin})   # overrides: no fetch of the ad's page
        conn.commit()
        conn.close()

    def save_report(self, events=(), fetched_at="2026-11-10 10:00:00", first_registration_date="2018-03-14", vin=CAR):
        conn = db.get_db()
        conn.execute("INSERT OR REPLACE INTO cepik_reports (vin, registration_plate, first_registration_date, "
                     "events_json, fetched_at) VALUES (?, 'WX1234A', ?, ?, ?)",
                     (vin, first_registration_date, json.dumps(list(events), ensure_ascii=False), fetched_at))
        conn.commit()
        conn.close()

    def car(self, vin=CAR):
        conn = db.get_db()
        row = dict(conn.execute("SELECT * FROM vehicles WHERE vin = ?", (vin,)).fetchone())
        conn.close()
        return row


class TestFirstRegistrationDate(CepikConfirmedTest):
    def test_a_newer_exact_date_replaces_the_car_s(self):
        self.approve_ad("1", "2018-03-14")
        self.approve_ad("2", "2018-04-02")
        self.assertEqual(self.car()["first_registration_date"], "2018-04-02")

    def test_a_year_only_date_does_not_replace_an_exact_one(self):
        self.approve_ad("1", "2018-03-14")
        self.approve_ad("2", "2018-01-01")
        self.assertEqual(self.car()["first_registration_date"], "2018-03-14")

    def test_a_year_only_date_is_kept_when_the_car_has_none_and_an_exact_one_replaces_it(self):
        # CEPiK holds 1 January for an import whose foreign registration is known only by year
        self.approve_ad("1", "2018-01-01")
        self.assertEqual(self.car()["first_registration_date"], "2018-01-01")
        self.approve_ad("2", "2018-03-14")
        self.assertEqual(self.car()["first_registration_date"], "2018-03-14")

    def test_the_date_cepik_confirmed_stays(self):
        self.approve_ad("1", "2018-01-01")
        self.save_report(first_registration_date="2018-01-01")
        self.approve_ad("2", "2019-06-20")   # e.g. the Polish registration of an import
        self.assertEqual(self.car()["first_registration_date"], "2018-01-01")


class TestConfirmedInCepik(CepikConfirmedTest):
    def unchecked(self):
        from webapp.services.verification import cars_to_check, verify_cars
        conn = db.get_db()
        listed = [c["vin"] for c in cars_to_check(conn, 50)[0]]
        tab = [c["vin"] for c in verify_cars(conn, "unchecked")[0]]
        conn.close()
        self.assertEqual(CAR in listed, CAR in tab)
        return CAR in tab

    def test_a_report_fetched_after_the_newest_ad_takes_the_car_off_niesprawdzone(self):
        self.approve_ad("1", "2018-03-14", scraped_at="2026-11-01 10:00:00")
        self.assertEqual(self.car()["last_ad_at"], "2026-11-01 10:00:00")
        self.assertTrue(self.unchecked())
        self.save_report(fetched_at="2026-11-10 10:00:00")
        self.assertFalse(self.unchecked())
        page = self.client.get(f"/vehicle/{CAR}").get_data(as_text=True)
        self.assertIn("Potwierdzone w CEPiK", page)

    def test_a_newer_ad_puts_it_back_and_takes_back_the_check(self):
        self.approve_ad("1", "2018-03-14", scraped_at="2026-11-01 10:00:00")
        self.save_report(fetched_at="2026-11-10 10:00:00")
        conn = db.get_db()
        conn.execute("UPDATE vehicles SET data_checked_at = '2026-11-12 08:00:00' WHERE vin = ?", (CAR,))
        conn.commit()
        conn.close()
        self.approve_ad("2", "2018-03-14", scraped_at="2026-11-20 09:00:00")
        car = self.car()
        self.assertEqual(car["last_ad_at"], "2026-11-20 09:00:00")
        self.assertIsNone(car["data_checked_at"])
        self.assertTrue(self.unchecked())
        page = self.client.get(f"/vehicle/{CAR}").get_data(as_text=True)
        self.assertIn("CEPiK sprzed nowego ogłoszenia", page)
        self.assertNotIn("Potwierdzone w CEPiK", page)

    def test_an_older_ad_approved_late_changes_nothing(self):
        self.approve_ad("1", "2018-03-14", scraped_at="2026-11-20 09:00:00")
        conn = db.get_db()
        conn.execute("UPDATE vehicles SET data_checked_at = '2026-11-21 08:00:00' WHERE vin = ?", (CAR,))
        conn.commit()
        conn.close()
        self.approve_ad("2", "2018-03-14", scraped_at="2026-11-01 10:00:00")
        car = self.car()
        self.assertEqual(car["last_ad_at"], "2026-11-20 09:00:00")
        self.assertEqual(car["data_checked_at"], "2026-11-21 08:00:00")


class TestRefresh(CepikConfirmedTest):
    def queue(self):
        from scripts.fetch_cepik import cars_to_check, ensure_sync_log
        conn = db.get_db()
        ensure_sync_log(conn)
        rows = [dict(r) for r in cars_to_check(conn, 10)]
        conn.close()
        return rows

    def setUp(self):
        super().setUp()
        self.approve_ad("1", "2018-01-01", scraped_at="2026-11-01 10:00:00")
        conn = db.get_db()
        conn.execute("UPDATE vehicles SET registration_plate = 'WX1234A' WHERE vin = ?", (CAR,))
        conn.commit()
        conn.close()
        self.save_report(fetched_at="2026-11-10 10:00:00", first_registration_date="2018-01-01")

    def test_a_current_report_is_not_fetched_again(self):
        self.assertEqual(self.queue(), [])

    def test_a_report_older_than_a_new_ad_is_fetched_again_with_the_date_cepik_confirmed(self):
        self.approve_ad("2", "2019-06-20", scraped_at="2026-11-20 09:00:00")
        self.assertEqual([(r["vin"], r["registration_plate"], r["first_registration_date"]) for r in self.queue()],
                         [(CAR, "WX1234A", "2018-01-01")])

    def test_a_miss_keeps_the_plate_and_the_old_report_and_is_not_retried_until_the_next_ad(self):
        from types import SimpleNamespace
        from scripts.fetch_cepik import record_cepik_failure
        self.approve_ad("2", None, scraped_at="2026-11-20 09:00:00")
        conn = db.get_db()
        self.assertEqual(record_cepik_failure(conn, SimpleNamespace(last_status=404), CAR, "WX1234A"), "kept")
        conn.close()
        self.assertEqual(self.car()["registration_plate"], "WX1234A")
        conn = db.get_db()
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM plate_review_queue").fetchone()[0], 0)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM cepik_reports").fetchone()[0], 1)
        conn.close()
        self.assertEqual(self.queue(), [])
        self.approve_ad("3", None, scraped_at="2099-01-01 00:00:00")
        self.assertEqual(len(self.queue()), 1)

    def test_a_failed_request_is_tried_again(self):
        from types import SimpleNamespace
        from scripts.fetch_cepik import record_cepik_failure
        self.approve_ad("2", None, scraped_at="2026-11-20 09:00:00")
        conn = db.get_db()
        self.assertEqual(record_cepik_failure(conn, SimpleNamespace(last_status=503), CAR, "WX1234A"), "error")
        conn.close()
        self.assertEqual(len(self.queue()), 1)


MAJOR_DAMAGE = {"date": "2021-05-03", "name": "Powstanie szkody istotnej", "type": "szkoda-istotna",
                "details": [{"name": "Nazwa ubezpieczyciela", "value": "HESTIA", "additionalInformation": []},
                            {"name": "Kategorie", "value": "Uszkodzenie elementów układu nośnego", "additionalInformation": []}]}
ACCIDENT_INSPECTION = {"date": "2026-08-27", "name": "Dodatkowe badanie techniczne", "type": "badanie-techniczne-dodatkowe",
                       "details": [{"name": "Wynik badania", "value": "pozytywny", "additionalInformation": []},
                                   {"name": "Rodzaj badania", "value": "Uczestniczył w wypadku lub narusza wym. ochr. środowiska",
                                    "additionalInformation": []}]}
ROUTINE_INSPECTION = {"date": "2026-08-27", "name": "Dodatkowe badanie techniczne", "type": "badanie-techniczne-dodatkowe",
                      "details": [{"name": "Rodzaj badania", "value": "Po zmianach konstrukcyjnych", "additionalInformation": []}]}
FIRST_REGISTRATION = {"date": "2018-03-14", "name": "Pierwsza rejestracja", "type": "pierwsza-rejestracja", "details": []}


class TestCepikDamageTab(CepikConfirmedTest):
    def save(self, events):
        """A report saved as a CEPiK sync saves it (major_damage from its events)."""
        from scripts.fetch_cepik import save_cepik_report
        report = dict.fromkeys(("registration_plate", "make", "model", "type", "subtype", "registration_status",
                                "tech_inspection_status", "tech_inspection_until", "has_current_oc",
                                "insurance_expiry_date", "is_stolen", "total_owners", "last_odometer_km",
                                "last_odometer_date"))
        report.update(vin=CAR, first_registration_date="2018-03-14", odometer_history_json="[]",
                      events_json=json.dumps(events, ensure_ascii=False))
        conn = db.get_db()
        save_cepik_report(report, conn)
        conn.close()

    def tab(self):
        from webapp.services.verification import verify_cars
        conn = db.get_db()
        cars = verify_cars(conn, "cepik_damage")[0]
        conn.close()
        return {c["vin"]: c["marks"] for c in cars}

    def test_a_major_damage_without_a_history_entry_is_listed_with_what_cepik_says(self):
        self.approve_ad("1", "2018-03-14")
        self.save([FIRST_REGISTRATION])
        self.assertEqual(self.tab(), {})
        self.save([FIRST_REGISTRATION, MAJOR_DAMAGE])
        self.assertEqual(self.tab(), {CAR: ["szkoda istotna 2021-05-03: HESTIA, Uszkodzenie elementów układu nośnego"]})
        page = self.client.get("/verify?issue=cepik_damage").get_data(as_text=True)
        self.assertIn("Szkoda w CEPiK, bez wpisu", page)
        self.assertIn("HESTIA, Uszkodzenie elementów układu nośnego", page)

    def test_an_inspection_after_an_accident_is_listed_too(self):
        self.approve_ad("1", "2018-03-14")
        self.save([FIRST_REGISTRATION, ROUTINE_INSPECTION])
        self.assertEqual(self.tab(), {})
        self.save([FIRST_REGISTRATION, ACCIDENT_INSPECTION])
        self.assertEqual(self.tab(), {CAR: ["dodatkowe badanie techniczne po wypadku 2026-08-27: "
                                            "Uczestniczył w wypadku lub narusza wym. ochr. środowiska"]})

    def test_the_migration_flags_inspections_saved_before_it(self):
        self.approve_ad("1", "2018-03-14")
        self.save([ACCIDENT_INSPECTION])
        conn = db.get_db()
        conn.execute("UPDATE cepik_reports SET major_damage = 0")
        conn.execute("DELETE FROM schema_migrations WHERE version = 42")
        conn.commit()
        conn.close()
        self.assertEqual(self.tab(), {})
        db.init_db()
        self.assertEqual(list(self.tab()), [CAR])

    def test_a_damage_history_entry_takes_it_off(self):
        from webapp.services.verification import add_condition_report
        self.approve_ad("1", "2018-03-14")
        self.save([MAJOR_DAMAGE])
        conn = db.get_db()
        add_condition_report(conn, CAR, accident_free=0, notes="Szkoda istotna 2021 (CEPiK)")
        conn.close()
        self.assertEqual(self.tab(), {})

    def test_the_migration_flags_the_reports_saved_before_it(self):
        self.approve_ad("1", "2018-03-14")
        self.save_report(events=[MAJOR_DAMAGE])
        conn = db.get_db()
        conn.execute("DROP INDEX idx_cepik_reports_damage")
        conn.execute("ALTER TABLE cepik_reports DROP COLUMN major_damage")
        conn.commit()
        conn.close()
        db.init_db()
        self.assertEqual(list(self.tab()), [CAR])


class TestEventsOnTheCarPage(CepikConfirmedTest):
    def test_every_event_of_the_report_is_shown(self):
        self.approve_ad("1", "2018-03-14")
        owners = [{"date": f"20{y}-02-01", "name": f"Zmiana właściciela {y}", "type": "zmiana-wlasciciela", "details": []}
                  for y in range(19, 25)]
        self.save_report(events=[FIRST_REGISTRATION, *owners, MAJOR_DAMAGE])
        page = self.client.get(f"/vehicle/{CAR}").get_data(as_text=True)
        self.assertIn("Zdarzenia w CEPiK (8)", page)
        for ev in owners:
            self.assertIn(ev["name"], page)
        self.assertIn("Powstanie szkody istotnej", page)
        self.assertIn("Nazwa ubezpieczyciela: <strong>HESTIA</strong>", page)


if __name__ == "__main__":
    unittest.main()


class TestCepikPage(CepikConfirmedTest):
    """/cepik in pages of CEPIK_PER_PAGE reports; the detail window gets the parsed events, not the JSON text."""

    def test_reports_come_in_pages(self):
        vins = [f"WBS8M9C53J5L0{n:04d}" for n in range(3)]
        for n, vin in enumerate(vins):
            conn = db.get_db()
            conn.execute("INSERT INTO vehicles (vin, make, model, year) VALUES (?, 'BMW', 'M3', 2018)", (vin,))
            conn.commit()
            conn.close()
            self.save_report(events=[{"type": "rejestracja", "date": "2018-03-14"}], vin=vin,
                             fetched_at=f"2026-11-1{n} 10:00:00")
        cepik = __import__("webapp.blueprints.cepik", fromlist=["CEPIK_PER_PAGE"])
        with mock.patch.object(cepik, "CEPIK_PER_PAGE", 2):
            first = self.client.get("/cepik").get_data(as_text=True)
            second = self.client.get("/cepik?page=2").get_data(as_text=True)
        # newest report first, two a page, all three counted
        self.assertIn(f"window.CEPIK_REPORTS['{vins[2]}']", first)
        self.assertIn(f"window.CEPIK_REPORTS['{vins[1]}']", first)
        self.assertNotIn(f"window.CEPIK_REPORTS['{vins[0]}']", first)
        self.assertIn(f"window.CEPIK_REPORTS['{vins[0]}']", second)
        self.assertIn("Strona 2 z 2", second)
        self.assertRegex(first, r"Wyników:\s*3\s")
        self.assertIn('"events": [{"date": "2018-03-14", "type": "rejestracja"}]', first)
        self.assertNotIn("events_json", first)
        with mock.patch.object(cepik, "CEPIK_PER_PAGE", 2):
            found = self.client.get(f"/cepik?q={vins[0]}").get_data(as_text=True)
        self.assertRegex(found, r"Wyników:\s*1\s")
        self.assertIn(f"window.CEPIK_REPORTS['{vins[0]}']", found)
