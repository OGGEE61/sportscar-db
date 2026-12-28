"""Damage proposals for North American cars without a damage entry (webapp.services.damage_proposals):
what each kind of evidence proposes, what must not count as a damage, and the Weryfikacja buttons
that save them. The ad texts paraphrase the ads reviewed by hand on 2026-12-28."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ["DB_BACKEND"] = "sqlite"
TEST_DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_damage_proposals.db")

import db
from app import app
from webapp.services.damage_proposals import cepik_import_gap, damage_mention, excerpt, propose

US_CAR = {"vin": "5YM13EC08P9P39912", "origin_market": "USA", "imported_from": "USA"}
URL = "https://example.test/ad/1"


def ad(description, title="BMW M340i", **kw):
    return {"source": "a", "source_listing_id": kw.pop("sid", "1"), "source_url": URL, "scraped_at": "2026-12-17 10:00:00",
            "raw_title": title, "raw_description": description, "past_damage": None, "import_offer": 0, **kw}


def arrival(owner, registered, extra=()):
    events = [{"type": "pierwsza-rejestracja", "date": "2019-05-01", "name": "Pierwsza rejestracja za granicą"},
              {"type": "pierwszy-wlasciciel", "date": owner, "name": "Pierwszy właściciel w Polsce"},
              {"type": "pierwsza-rejestracja-w-polsce", "date": registered, "name": "Pierwsza rejestracja w Polsce"}]
    return events + [{"type": "badanie-techniczne-dodatkowe", "date": d, "name": "Dodatkowe badanie techniczne",
                      "details": [{"name": "Rodzaj", "value": "po zmianach konstrukcyjnych"}]} for d in extra]


class TestProposals(unittest.TestCase):
    def test_the_ad_telling_of_the_damage_is_quoted(self):
        # past_damage: validation.past_damage_in_text's quote, stored when the ad arrives
        p = propose(US_CAR, [ad("Auto sprowadzone z USA po niewielkiej szkodzie, naprawione w ASO.",
                                past_damage="sprowadzone z usa po niewielkiej szkodzie")], None, [])
        self.assertEqual(p["kind"], "ad")
        self.assertIn("po niewielkiej szkodzie", p["text"])
        self.assertEqual((p["source"], p["country"], p["report_date"]), (URL, "USA", "2026-12-17"))

    def test_a_broker_offer_still_at_the_auction_says_so(self):
        p = propose(US_CAR, [ad("BMW | 3.0 | Automat | Run & Drive Uszkodzenie auta: przód pojazdu. "
                                "Szacunkowy koszt zakupu wraz z transportem 120 000 zł", import_offer=1)], None, [])
        self.assertEqual(p["kind"], "ad")
        self.assertIn("Uszkodzenie auta: przód pojazdu", p["text"])     # as written, not lowercased
        self.assertIn("auto było jeszcze w USA", p["text"])

    def test_an_insurance_seller_is_a_damage(self):
        p = propose(US_CAR, [ad("Gwarancja ceny! Sprzedawany przez firmę ubezpieczeniową, egzemplarz sprawdzony.")], None, [])
        self.assertEqual(p["kind"], "insurance")
        self.assertIn("Sprzedawany przez firmę ubezpieczeniową", p["text"])

    def test_any_words_of_a_damage_count_for_an_import(self):
        for text in ("Import z usa, mało uszkodzona, poduszki były całe.",
                     "Sprowadzony z Kanady, z delikatną szkodą (zdjęcia do wglądu).",
                     "Według raportu Carfax były szkody w USA, wszystkie naprawiane tam.",
                     "Auto uczestniczyło w stłuczce i zostało naprawione u blacharza.",
                     "Powypadkowy. Wymieniona maska oraz lampa.",
                     "Samochód nie jest bezwypadkowy, jednak jest jak nowy."):
            p = propose(US_CAR, [ad(text)], None, [])
            self.assertIn(p["kind"], ("ad", "mention"), text)

    def test_what_is_not_a_damage(self):
        for text in ("Active Guard (ostrzeganie przed kolizją z funkcją hamowania), system zapobiegania kolizjom",
                     "Ogumienie run-flat (zdatne do jazdy po uszkodzeniu)",
                     "Kupione bez wypadkowe, 100% bezwypadkowy, nieuszkodzony",
                     "Brak odnotowanych wypadków (0 zgłoszonych kolizji w Carfax). Zero szkód/wypadków w historii",
                     "IMPORTUJEMY AUTA CAŁE LUB USZKODZONE. Oferujemy pomoc w naprawie aut uszkodzonych.",
                     "Nie pochodzi z aukcji samochodów uszkodzonych.",
                     "Lakier oryginalny, bez widocznych śladów napraw powypadkowych.",
                     "Zamiany proszę sobie darować, szkoda prądu.",
                     "Nie jest to samochód sprowadzony z USA, z niepewną historią powypadkową.",
                     "Historie wypadkowości można sprawdzić po numerze VIN."):
            self.assertIsNone(damage_mention("BMW", text), text)
            self.assertEqual(propose(US_CAR, [ad(text)], None, [])["kind"], "note", text)

    def test_a_dismissed_mark_does_not_count(self):
        ads = [ad("Auto lekko uszkodzone prawym przodem.")]
        marks = [{"source": "a", "source_listing_id": "1", "reason": "text: lekko uszkodzone", "dismissed": 1}]
        self.assertEqual(propose(US_CAR, ads, None, marks)["kind"], "note")
        marks[0].update(reason="portal", dismissed=0)
        self.assertEqual(propose(US_CAR, [ad("Zadbany egzemplarz.")], None, marks)["kind"], "portal")

    def test_months_from_purchase_to_registration_are_a_repair(self):
        events = arrival("2024-02-26", "2024-07-17", extra=["2024-08-09"])
        gap = cepik_import_gap(events)
        self.assertEqual(gap["days"], 142)
        p = propose(US_CAR, [ad("Zadbany egzemplarz, serwisowany.")], events, [])
        self.assertEqual((p["kind"], p["source"], p["report_date"]), ("gap", "CEPiK", "2024-02-26"))
        self.assertIn("26.02.2024", p["text"])
        self.assertIn("142 dni przerwy", p["text"])
        self.assertIn("dodatkowe badanie techniczne 09.08.2024", p["text"])
        # with the ad's words, CEPiK confirms them
        p = propose(US_CAR, [ad("Sprowadzony z USA po niewielkiej szkodzie.")], events, [])
        self.assertEqual((p["kind"], p["report_date"]), ("mention", "2024-02-26"))
        self.assertIn("CEPiK pokazuje pierwszego właściciela w Polsce 26.02.2024", p["text"])

    def test_a_quick_registration_leaves_a_note(self):
        p = propose(US_CAR, [ad("Zadbany egzemplarz.")], arrival("2025-12-10", "2026-01-14"), [])
        self.assertEqual(p["kind"], "note")
        self.assertIn("(35 dni) – bez śladu naprawy", p["text"])
        self.assertIn("Copart/IAAI", p["text"])

    def test_without_cepik_the_note_says_where_to_look(self):
        p = propose({**US_CAR, "card": 1}, [ad("Zadbany egzemplarz.")], None, [])
        self.assertIn("Brak raportu CEPiK", p["text"])
        self.assertIn("tablica czeka na /plates", p["text"])
        self.assertIsNone(propose({**US_CAR, "noted": 1}, [ad("Zadbany egzemplarz.")], None, []))

    def test_a_damage_cepik_lists_comes_first(self):
        events = arrival("2023-01-10", "2023-01-20") + [{
            "type": "szkoda-istotna", "date": "2024-01-20",
            "details": [{"name": "Ubezpieczyciel", "value": "WARTA"}, {"name": "Kategoria", "value": "Uszkodzenie układu kierowniczego"}]}]
        p = propose(US_CAR, [ad("Sprowadzony po szkodzie.")], events, [])
        self.assertEqual((p["kind"], p["source"], p["report_date"]), ("cepik", "CEPiK", "2024-01-20"))
        self.assertIn("WARTA", p["text"])

    def test_an_inspection_for_an_accident_or_emissions_is_not_a_damage(self):
        events = arrival("2023-01-10", "2023-01-20") + [{
            "type": "badanie-techniczne-dodatkowe", "date": "2024-05-29",
            "details": [{"name": "Rodzaj badania", "value": "Uczestniczył w wypadku lub narusza wym. ochr. środowiska"}]}]
        p = propose(US_CAR, [ad("Zadbany egzemplarz.")], events, [])
        self.assertEqual(p["kind"], "note")
        self.assertIn("Dodatkowe badanie techniczne 29.05.2024: wypadek albo wymogi ochrony środowiska", p["text"])
        events[-1]["details"][0]["value"] = "Po uczestniczeniu w wypadku"
        self.assertEqual(propose(US_CAR, [ad("Zadbany egzemplarz.")], events, [])["kind"], "cepik")

    def test_excerpts_keep_whole_words(self):
        text = "Auto sprowadzone z USA po niewielkiej szkodzie, naprawione"
        self.assertEqual(excerpt(text, 8, 40), "…z USA po niewielkiej…")
        self.assertEqual(excerpt(text, 0, len(text)), text)


class TestVerifyButtons(unittest.TestCase):
    CARS = {"5YM13EC08P9P39912": "Sprowadzony z USA po niewielkiej szkodzie, naprawiony.",
            "WBA13AR04MCF36572": "Zadbany egzemplarz, serwisowany w ASO."}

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
        conn = db.get_db()
        for i, (vin, text) in enumerate(self.CARS.items()):
            conn.execute("INSERT INTO vehicles (vin, make, model, year, origin_market, imported_from) "
                         "VALUES (?, 'BMW', 'M340i', 2021, 'USA', 'USA')", (vin,))
            conn.execute("INSERT INTO pending_listings (source, source_listing_id, source_url, status, vin, raw_title, "
                         "raw_description) VALUES ('a', ?, ?, 'approved', ?, 'BMW M340i', ?)", (str(i), URL, vin, text))
        conn.execute("INSERT INTO review_notes (vin, topic, note) VALUES ('5YM13EC08P9P39912', 'damage', 'Do sprawdzenia')")
        conn.commit()
        conn.close()

    def tearDown(self):
        for suffix in ("", "-shm", "-wal"):
            if os.path.exists(TEST_DB_PATH + suffix):
                os.remove(TEST_DB_PATH + suffix)

    def rows(self, sql, *params):
        conn = db.get_db()
        try:
            return [dict(r) for r in conn.execute(sql, params).fetchall()]
        finally:
            conn.close()

    def test_the_tab_shows_each_proposal_and_saves_one(self):
        page = self.client.get("/verify?issue=damage").get_data(as_text=True)
        self.assertIn("po niewielkiej szkodzie", page)
        self.assertIn("Zapisz wpis", page)
        self.assertIn("Zapisz notatkę", page)
        self.assertIn("Zapisz wszystkie (2)", page)
        r = self.client.post("/verify/damage_proposals", data={"vin": "5YM13EC08P9P39912"}, headers={"HX-Request": "true"})
        self.assertIn("Zapisano wpis o szkodzie", r.get_data(as_text=True))
        entry, = self.rows("SELECT * FROM condition_reports WHERE vin = '5YM13EC08P9P39912'")
        self.assertEqual((entry["accident_free"], entry["country"], entry["inspection_by"]), (0, "USA", URL))
        self.assertIn("po niewielkiej szkodzie", entry["notes"])
        # the entry answers the open damage note, and the car leaves the tab
        self.assertIsNotNone(self.rows("SELECT resolved_at FROM review_notes")[0]["resolved_at"])
        self.assertNotIn("5YM13EC08P9P39912", self.client.get("/verify?issue=damage").get_data(as_text=True))

    def test_save_all_writes_the_page(self):
        r = self.client.post("/verify/damage_proposals", data={"vin": list(self.CARS), "page": "1"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(len(self.rows("SELECT * FROM condition_reports")), 1)
        note, = self.rows("SELECT * FROM review_notes WHERE vin = 'WBA13AR04MCF36572'")
        self.assertIn("Ogłoszenie nie wspomina o szkodzie", note["note"])
        # saved once: nothing is proposed again
        r = self.client.post("/verify/damage_proposals", data={"vin": "WBA13AR04MCF36572"}, headers={"HX-Request": "true"})
        self.assertIn("Nie ma tu już propozycji", r.get_data(as_text=True))
        self.assertEqual(len(self.rows("SELECT * FROM review_notes WHERE vin = 'WBA13AR04MCF36572'")), 1)


if __name__ == "__main__":
    unittest.main()
