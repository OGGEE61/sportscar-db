"""The review MCP server (scripts/review_mcp.py): what it shows of the /plates cards, that a CEPiK
lookup through it approves like the nightly job, and that its decisions are the screens' own."""
import base64
import io
import json
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "scrapers")]

os.environ["DB_BACKEND"] = "sqlite"
TEST_DB_PATH = os.path.join(ROOT, "tests", "test_review_mcp.db")

from PIL import Image as PILImage

import db
from mcp.server.mcpserver import Image
from scripts import review_mcp as mcp_server

KNOWN, FOREIGN = "WBS8M9C50J5K99001", "WBS8M9C50J5K99002"


def jpeg(size=(2000, 1000)):
    out = io.BytesIO()
    PILImage.new("RGB", size, "white").save(out, "JPEG")
    return out.getvalue()


def report(vin):
    return {"vin": vin, "identifying_feature": vin, "registration_plate": "KR7VG22", "first_registration_date": "2018-05-10",
            "make": "BMW", "model": "M3", "year_of_manufacture": 2018, "type": "", "subtype": "",
            "registration_status": "zarejestrowany", "tech_inspection_status": "Aktualne", "tech_inspection_until": "2027-05-10",
            "has_current_oc": 1, "insurance_expiry_date": "2027-01-01", "is_stolen": 0, "total_owners": 2,
            "last_odometer_km": 88000, "last_odometer_date": "2026-05-01", "odometer_history_json": "[]", "events_json": "[]"}


class ReviewMcpCase(unittest.TestCase):
    def setUp(self):
        db.DB_PATH = TEST_DB_PATH
        if os.path.exists(TEST_DB_PATH):
            os.remove(TEST_DB_PATH)
        db.init_db()
        mcp_server._cepik = None
        conn = db.get_db()
        crop = "data:image/jpeg;base64," + base64.b64encode(jpeg((120, 30))).decode()
        # KNOWN: a Polish reading with a Z where only a 2 can be. FOREIGN: an American plate, an import.
        for vin, reading, date, origin, photos in ((KNOWN, "KR7VG2Z", "2018-05-10", "Polska", ["https://img/1", "https://img/2"]),
                                                   (FOREIGN, "8ZY5033", "2023-03-01", "USA", [])):
            conn.execute("INSERT INTO vehicles (vin, make, model, year, first_registration_date, origin_market) "
                         "VALUES (?, 'BMW', 'M3', 2018, ?, ?)", (vin, date, origin))
            lid = conn.execute("INSERT INTO pending_listings (source, source_listing_id, status, vin, raw_title, raw_description, "
                               "photos, first_registration_date) VALUES ('otomoto', ?, 'approved', ?, 'BMW M3', ?, ?, ?)",
                               (vin[-3:], vin, "Pierwsza rejestracja 10.05.2018 " + "x" * 5000, json.dumps(photos), date)).lastrowid
            conn.execute("INSERT INTO plate_review_queue (listing_id, vin, photo_url, crop_path, detected_plate, status) "
                         "VALUES (?, ?, ?, ?, ?, 'pending')", (lid, vin, photos[1] if photos else None, crop, reading))
        self.known, self.foreign = [r["id"] for r in conn.execute("SELECT id FROM plate_review_queue ORDER BY id")]
        # The tools name a car by its ID, as the app shows it, or by its VIN: never by a card number
        self.known_car = "#%d" % conn.execute("SELECT car_id FROM vehicles WHERE vin = ?", (KNOWN,)).fetchone()[0]
        self.foreign_car = FOREIGN
        conn.commit()
        conn.close()

    def tearDown(self):
        for suffix in ("", "-shm", "-wal"):
            if os.path.exists(TEST_DB_PATH + suffix):
                os.remove(TEST_DB_PATH + suffix)

    def card(self, cid):
        conn = db.get_db()
        row = conn.execute("SELECT q.status, q.reviewed_plate, v.registration_plate FROM plate_review_queue q "
                           "JOIN vehicles v ON v.vin = q.vin WHERE q.id = ?", (cid,)).fetchone()
        conn.close()
        return tuple(row)

    def cepik(self, answer, status=200):
        client = mock.Mock(last_status=status)
        client.fetch_vehicle_data.return_value = answer
        return mock.patch("scripts.fetch_cepik.CepikClient", return_value=client), client


class TestCards(ReviewMcpCase):
    def test_list_gives_the_reading_its_correction_and_the_hints(self):
        listed = json.loads(mcp_server.list_plate_cards())
        self.assertEqual((listed["pending"], listed["needing_person"]), (2, 1))
        cards = {c["vin"]: c for c in listed["cards"]}
        self.assertEqual((cards[KNOWN]["photo_reading"], cards[KNOWN]["suggested_plate"]), ("KR7VG2Z", "KR7VG22"))
        self.assertEqual((cards[KNOWN]["id"], cards[FOREIGN]["id"]), ("1", "2"))   # the car's ID, to name it to the user
        self.assertGreater(cards[KNOWN]["cepik_lookups_left"], 0)
        self.assertTrue(any("nie pasuje do polskiej tablicy" in h for h in cards[FOREIGN]["hints"]))
        only = json.loads(mcp_server.list_plate_cards(only_needing_person=True))["cards"]
        self.assertEqual([c["vin"] for c in only], [FOREIGN])

    def test_show_gives_the_ad_the_crop_and_the_photos_plate_photo_first(self):
        fetched = []
        def get(url, **kw):
            fetched.append(url)
            if url.endswith("/1"):
                raise OSError("gone")
            return mock.Mock(content=jpeg(), raise_for_status=lambda: None)
        with mock.patch.object(mcp_server.requests, "get", side_effect=get):
            content = mcp_server.show_plate_card(self.known_car, photos=5)
        info = json.loads(content[0])
        self.assertTrue(info["ad"]["description"].startswith("Pierwsza rejestracja 10.05.2018"))
        self.assertLessEqual(len(info["ad"]["description"]), mcp_server.DESCRIPTION_CHARS + 1)
        self.assertEqual(fetched, ["https://img/2", "https://img/1"])
        images = [c for c in content if isinstance(c, Image)]
        self.assertEqual(len(images), 2)                       # the crop and the photo that downloaded
        self.assertLessEqual(max(PILImage.open(io.BytesIO(images[1].data)).size), mcp_server.PHOTO_SIDE)
        self.assertTrue(any("zdjęcie niedostępne" in c for c in content if isinstance(c, str)))

    def test_show_a_card_no_longer_pending(self):
        mcp_server.reject_plate(self.foreign_car)
        self.assertIn("nie ma tablicy czekającej", mcp_server.show_plate_card(self.foreign_car)[0])


class TestCepik(ReviewMcpCase):
    def test_a_confirmed_lookup_approves_the_card(self):
        mcp_server.add_review_note(KNOWN, "plate", "CEPiK: brak wyniku")
        patch, client = self.cepik(report(KNOWN))
        with patch:
            answer = json.loads(mcp_server.check_plate_in_cepik(self.known_car, "kr 7vg22", "2018-05-10"))
        client.fetch_vehicle_data.assert_called_once_with(KNOWN, "KR7VG22", "2018-05-10")
        self.assertEqual(answer["report"]["total_owners"], 2)
        self.assertEqual([n["note"] for n in answer["open_notes"]], ["CEPiK: brak wyniku"])   # listed, not closed
        self.assertEqual(self.card(self.known), ("approved", "KR7VG22", "KR7VG22"))

    def test_a_miss_is_remembered_and_not_asked_again(self):
        patch, client = self.cepik(None, status=404)
        with patch:
            self.assertIn("nie zna", mcp_server.check_plate_in_cepik(self.known_car, "KR7VG22", "2018-05-10"))
            self.assertIn("już sprawdzane", mcp_server.check_plate_in_cepik(self.known_car, "KR7VG22", "2018-05-10"))
        self.assertEqual(client.fetch_vehicle_data.call_count, 1)
        self.assertEqual(self.card(self.known)[0], "pending")

    def test_no_lookup_for_a_foreign_plate_a_bad_date_or_a_reviewed_card(self):
        patch, client = self.cepik(report(FOREIGN))
        with patch:
            self.assertIn("nie jest polską", mcp_server.check_plate_in_cepik(self.foreign_car, "8ZY5033", "2018-05-10"))
            self.assertIn("Niepoprawna data", mcp_server.check_plate_in_cepik(self.known_car, "KR7VG22", "2018"))
            mcp_server.reject_plate(self.foreign_car)
            self.assertIn("nie ma tablicy czekającej", mcp_server.check_plate_in_cepik(self.foreign_car, "KR7VG22", "2018-05-10"))
        client.fetch_vehicle_data.assert_not_called()


class TestDecisions(ReviewMcpCase):
    def test_approve_reject_and_undo_are_the_screens_own(self):
        self.assertEqual(json.loads(mcp_server.approve_plate(self.known_car, "KR7VG22"))["status"], "ok")
        self.assertEqual(self.card(self.known), ("approved", "KR7VG22", "KR7VG22"))
        mcp_server.undo_plate_review(self.known_car)
        self.assertEqual(self.card(self.known), ("pending", None, None))
        self.assertEqual(json.loads(mcp_server.approve_plate(self.known_car, "KRÓL1"))["status"], "error")
        mcp_server.reject_plate(self.known_car)
        self.assertEqual(self.card(self.known)[0], "rejected")
        self.assertEqual(json.loads(mcp_server.reject_plate(self.known_car))["status"], "error")   # nothing waits now
        mcp_server.undo_plate_review(KNOWN)                                   # the last reviewed card, by VIN
        self.assertEqual(self.card(self.known)[0], "pending")
        self.assertIn("nie ma tablicy czekającej", mcp_server.show_plate_card("#999")[0])

    def test_no_card_number_is_shown(self):
        listed = json.loads(mcp_server.list_plate_cards())["cards"]
        self.assertFalse(any("card_id" in c for c in listed))

    def test_origin_conflicts_are_listed_and_decided(self):
        conn = db.get_db()
        conn.execute("UPDATE vehicles SET ai_conflict = 1, ai_suggested_market = 'USA', ai_reasoning = 'Carfax' WHERE vin = ?", (KNOWN,))
        conn.commit()
        conn.close()
        listed = json.loads(mcp_server.list_origin_conflicts())
        self.assertEqual([(c["id"], c["vin"], c["ai_suggested_market"]) for c in listed["cars"]], [("1", KNOWN, "USA")])
        self.assertEqual(mcp_server.set_origin_market(KNOWN, "Mars"), "Nieznany rynek")
        self.assertEqual(mcp_server.set_origin_market(KNOWN, "USA"), "Zapisano rynek: USA.")
        self.assertEqual(json.loads(mcp_server.list_origin_conflicts())["conflicts"], 0)

    def test_usa_kanada_can_be_decided(self):
        # A North American VIN tells neither country: the reviewer can say just that
        self.assertEqual(mcp_server.set_origin_market(KNOWN, "USA/Kanada"), "Zapisano rynek: USA/Kanada.")
        conn = db.get_db()
        row = conn.execute("SELECT origin_market, origin_checked_at FROM vehicles WHERE vin = ?", (KNOWN,)).fetchone()
        conn.close()
        self.assertEqual(row["origin_market"], "USA/Kanada")
        self.assertIsNotNone(row["origin_checked_at"])
        self.assertIn("USA/Kanada", json.loads(mcp_server.list_origin_conflicts())["markets"])


class TestCarChecks(ReviewMcpCase):
    """KNOWN: a Polish car whose ad says it was damaged (a text mark), with a CEPiK report.
    FOREIGN: an import with no damage."""

    def setUp(self):
        super().setUp()
        conn = db.get_db()
        conn.execute("UPDATE vehicles SET created_at = '2026-11-01' WHERE vin = ?", (KNOWN,))
        conn.execute("UPDATE vehicles SET created_at = '2026-11-20' WHERE vin = ?", (FOREIGN,))
        conn.execute("INSERT INTO listing_observations (vin, source, source_listing_id, price_pln) VALUES (?, 'otomoto', ?, 300000)",
                     (KNOWN, KNOWN[-3:]))
        conn.execute("INSERT INTO damaged_listings (source, source_listing_id, reason) VALUES ('otomoto', ?, 'text: uszkodzony przód')",
                     (KNOWN[-3:],))
        conn.execute("INSERT INTO cepik_reports (vin, registration_plate, first_registration_date, events_json) VALUES (?, 'KR7VG22', "
                     "'2018-05-10', ?)", (KNOWN, json.dumps([{"date": "2018-05-10", "name": "Pierwsza rejestracja za granicą"}])))
        # An ad newer than the report: the report does not confirm the car, it stays in the queue
        conn.execute("UPDATE vehicles SET last_ad_at = datetime('now', '+1 day') WHERE vin = ?", (KNOWN,))
        conn.commit()
        conn.close()

    def queue(self):
        return json.loads(mcp_server.list_cars_to_check())

    def test_the_queue_is_the_unchecked_cars_newest_first_with_what_stands_out(self):
        listed = self.queue()
        self.assertEqual(listed["not_checked"], 2)
        self.assertEqual([c["vin"] for c in listed["cars"]], [FOREIGN, KNOWN])
        notes = {c["vin"]: " | ".join(c["to_look_at"]) for c in listed["cars"]}
        self.assertIn("tablica czeka na weryfikację", notes[KNOWN])
        self.assertIn("uszkodzony przód", notes[KNOWN])
        self.assertNotIn("uszkodzon", notes[FOREIGN])

    def test_show_car_gives_cepik_events_damage_and_the_ads(self):
        with mock.patch.object(mcp_server.requests, "get", return_value=mock.Mock(content=jpeg(), raise_for_status=lambda: None)):
            content = mcp_server.show_car(KNOWN, photos=1)
        info = json.loads(content[0])
        self.assertEqual(info["cepik"]["events"], [{"date": "2018-05-10", "event": "Pierwsza rejestracja za granicą"}])
        self.assertEqual(info["damage"]["marks"], [{"source": "otomoto", "reason": "text: uszkodzony przód", "dismissed": False}])
        self.assertEqual(info["plate"]["cards"][0], {"status": "pending", "photo_reading": "KR7VG2Z", "reviewed_plate": None})
        self.assertEqual(info["first_registration_date"]["in_ads"], ["2018-05-10"])
        self.assertTrue(info["ads"][0]["description"].startswith("Pierwsza rejestracja"))
        self.assertEqual(sum(isinstance(c, Image) for c in content), 1)
        self.assertIn("Nie ma auta", mcp_server.show_car("NOPE")[0])
        by_id = json.loads(mcp_server.show_car(f"#{info['id']}", photos=0)[0])
        self.assertEqual((by_id["vin"], by_id["id"]), (KNOWN, info["id"]))
        self.assertIn("Nie ma auta", mcp_server.show_car("999", photos=0)[0])

    def test_date_damage_and_history_are_stored(self):
        self.assertIn("Niepoprawna", mcp_server.set_first_registration_date(FOREIGN, "2023"))
        mcp_server.set_first_registration_date(FOREIGN, "2016-04-02")
        mcp_server.set_damage_mark(KNOWN, damaged=False)
        self.assertIn("nie mają oznaczenia", mcp_server.set_damage_mark(FOREIGN, damaged=False))
        mcp_server.add_damage_history(FOREIGN, "  uszkodzony tył,  aukcja Copart ", country="USA", report_date="2022-03-01",
                                      source="https://copart")
        conn = db.get_db()
        date = conn.execute("SELECT first_registration_date FROM vehicles WHERE vin = ?", (FOREIGN,)).fetchone()[0]
        dismissed = conn.execute("SELECT dismissed FROM damaged_listings").fetchone()[0]
        report = conn.execute("SELECT accident_free, notes, country, report_date, inspection_by FROM condition_reports "
                              "WHERE vin = ?", (FOREIGN,)).fetchone()
        conn.close()
        self.assertEqual((date, dismissed), ("2016-04-02", 1))
        self.assertEqual(tuple(report), (0, "uszkodzony tył, aukcja Copart", "USA", "2022-03-01", "https://copart"))
        self.assertIn("wpisy o szkodach w historii: 1", " ".join(self.queue()["cars"][0]["to_look_at"]))

    def test_a_checked_car_leaves_the_queue_but_not_while_its_plate_is_pending(self):
        self.assertIn("czeka jeszcze", mcp_server.mark_car_checked(KNOWN))
        self.assertEqual(mcp_server.mark_car_checked(FOREIGN.replace("9", "8")), f"Nie ma auta z VIN-em {FOREIGN.replace('9', '8')}.")
        mcp_server.reject_plate(self.foreign_car)
        mcp_server.mark_car_checked(FOREIGN)
        self.assertEqual([c["vin"] for c in self.queue()["cars"]], [KNOWN])
        mcp_server.mark_car_checked(FOREIGN, checked=False)
        self.assertEqual(self.queue()["not_checked"], 2)


class TestCarPage(ReviewMcpCase):
    def test_the_car_page_marks_and_unmarks_the_data_as_checked(self):
        from app import app
        app.config["TESTING"] = True
        client = app.test_client()
        with mock.patch.dict(os.environ):
            os.environ.pop("ADMIN_PASSWORD", None)
            self.assertIn("Oznacz dane jako sprawdzone", client.get(f"/vehicle/{KNOWN}").get_data(as_text=True))
            client.post(f"/vehicle/{KNOWN}/data_checked", data={"checked": "1"})
            self.assertIn("Dane sprawdzone", client.get(f"/vehicle/{KNOWN}").get_data(as_text=True))
            self.assertEqual(json.loads(mcp_server.list_cars_to_check())["not_checked"], 1)
            client.post(f"/vehicle/{KNOWN}/data_checked", data={"checked": "0"})
            self.assertEqual(json.loads(mcp_server.list_cars_to_check())["not_checked"], 2)
            self.assertEqual(client.post("/vehicle/NOPE/data_checked", data={"checked": "1"}).status_code, 404)

    def test_a_lemon_is_marked_from_the_mcp_and_from_the_car_page(self):
        from app import app
        app.config["TESTING"] = True
        client = app.test_client()
        with mock.patch.dict(os.environ):
            os.environ.pop("ADMIN_PASSWORD", None)
            page = client.get(f"/vehicle/{KNOWN}").get_data(as_text=True)
            self.assertIn('value="cytrynka"', page)            # the button that marks it
            self.assertNotIn("Zdejmij cytrynkę", page)

            self.assertEqual(mcp_server.set_lemon(KNOWN), "Oznaczono jako cytrynkę.")
            self.assertTrue(json.loads(mcp_server.show_car(KNOWN, photos=0)[0])["lemon"])
            page = client.get(f"/vehicle/{KNOWN}").get_data(as_text=True)
            self.assertIn("Zdejmij cytrynkę", page)
            self.assertIn("🍋 Cytrynka</span>", client.get("/vehicles").get_data(as_text=True))

            client.post(f"/vehicle/{KNOWN}/delete_tag", data={"tag": "cytrynka"})
            self.assertFalse(json.loads(mcp_server.show_car(KNOWN, photos=0)[0])["lemon"])
            client.post(f"/vehicle/{KNOWN}/add_tag", data={"tag": "cytrynka"})
            self.assertTrue(json.loads(mcp_server.show_car(KNOWN, photos=0)[0])["lemon"])
            self.assertEqual(mcp_server.set_lemon(KNOWN, lemon=False), "Zdjęto cytrynkę.")
            self.assertFalse(json.loads(mcp_server.show_car(KNOWN, photos=0)[0])["lemon"])
            self.assertIn("Nie ma auta", mcp_server.set_lemon("NOPE"))


if __name__ == "__main__":
    unittest.main()
