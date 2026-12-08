"""One car under two IDs (webapp.services.duplicates): an ad without a VIN of a car already in the
database, and a VIN typo, proposed with their evidence; dealer plates, batch-mate VINs and different
cars left out; merged, re-keyed or dismissed through the review MCP server."""
import io
import json
import os
import random
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "scrapers")]

os.environ["DB_BACKEND"] = "sqlite"
TEST_DB_PATH = os.path.join(ROOT, "tests", "test_duplicates.db")

from PIL import Image, ImageDraw

import db
from scripts import review_mcp as mcp_server
from webapp.services import duplicates

REAL = "WBS8M9C50J5K99001"
TYPO = "WBS8M9C50J5K99007"           # one character off
OTHER = "WBS8M9C50J5K40718"          # far from REAL
PLH = "UNVERIFIED-OTOMOTO-77"
TEXT = ("Sprzedam BMW M3 w kolorze czarnym, pierwszy właściciel w kraju, serwisowany w ASO, komplet kół "
        "zimowych, faktura VAT marża, auto bez wkładu finansowego, zapraszam na jazdę próbną po umówieniu.")


def photo(seed, size=(400, 300)):
    rnd = random.Random(seed)
    img = Image.new("RGB", (400, 300), "white")
    draw = ImageDraw.Draw(img)
    for _ in range(30):
        x, y = rnd.randrange(400), rnd.randrange(300)
        draw.rectangle([x, y, x + rnd.randrange(20, 120), y + rnd.randrange(20, 120)],
                       fill=tuple(rnd.randrange(256) for _ in range(3)))
    out = io.BytesIO()
    img.resize(size).save(out, "JPEG", quality=70)
    return out.getvalue()


class TestEvidence(unittest.TestCase):
    def test_the_same_photo_at_another_size_hashes_alike(self):
        a, b = duplicates.photo_hash(photo(1)), duplicates.photo_hash(photo(1, (800, 600)))
        self.assertLessEqual(duplicates.photo_distance(a, b), duplicates.PHOTO_DISTANCE)
        self.assertGreater(duplicates.photo_distance(a, duplicates.photo_hash(photo(2))), duplicates.PHOTO_DISTANCE)
        self.assertIsNone(duplicates.photo_hash(b"not a picture"))

    def test_text_similarity(self):
        self.assertEqual(duplicates.text_similarity(TEXT, TEXT), 1.0)
        self.assertLess(duplicates.text_similarity(TEXT, "Inny opis " * 30), 0.1)
        self.assertEqual(duplicates.text_similarity("krótko", "krótko"), 0.0)

    def test_compare(self):
        a = {"vin": PLH, "make": "BMW", "registration_plate": "WI 12345", "year": 2019, "color_ext": "czarny"}
        b = {"vin": REAL, "make": "BMW", "registration_plate": "WI12345", "year": 2019, "color_ext": "Czarny"}
        strong, medium, against = duplicates.compare(a, b)
        self.assertEqual((strong, against), (["tablica WI12345"], []))
        self.assertIn("kolor czarny", medium)
        # A dealer's plate proves nothing; another colour or plate rules the pair out
        self.assertEqual(duplicates.compare(a, b, frozenset({"WI12345"}))[0], [])
        self.assertTrue(duplicates.compare(a, dict(b, color_ext="biały"))[2])
        self.assertTrue(duplicates.compare(a, dict(b, registration_plate="KR1"))[2])
        # Two VINs far apart are two cars, unless two strong signs say one is wrong
        self.assertIn(duplicates.DIFFERENT_VINS, duplicates.compare(dict(a, vin=OTHER), b)[2])
        both = duplicates.compare(dict(a, vin=OTHER, first_registration_date="2019-03-04"),
                                  dict(b, first_registration_date="2019-03-04"))
        self.assertEqual(both[2], [])
        # A fake VIN or one of another make counts as none
        self.assertEqual(duplicates.compare(dict(a, vin="WP0ZZZ99ZKS100001"), b)[2], [])
        # Close VINs are only a lead (two cars of one batch at a dealer)
        self.assertEqual(duplicates.compare({"vin": TYPO, "make": "BMW"}, {"vin": REAL, "make": "BMW"})[0], [])
        # One town written by two portals, with and without the region
        self.assertIn("miasto Konin", duplicates.compare(dict(a, location_city="Konin, Wielkopolskie"),
                                                         dict(b, location_city="Konin"))[1])


class DuplicatesCase(unittest.TestCase):
    def setUp(self):
        db.DB_PATH = TEST_DB_PATH
        self.tearDown()
        db.init_db()
        self.photos = {}

    def tearDown(self):
        for suffix in ("", "-shm", "-wal"):
            if os.path.exists(TEST_DB_PATH + suffix):
                os.remove(TEST_DB_PATH + suffix)

    def car(self, vin, plate=None, color="czarny", year=2019, photo_seed=None, sid=None, price=300000,
            description=None, model="M3"):
        conn = db.get_db()
        key = f"photos/{vin}.jpg" if photo_seed is not None else None
        conn.execute("""INSERT INTO vehicles (vin, make, model, year, color_ext, power_hp, registration_plate, photo)
                        VALUES (?, 'BMW', ?, ?, ?, 510, ?, ?)""", (vin, model, year, color, plate, key))
        if key:
            self.photos[key] = photo(photo_seed)
        sid = sid or vin[-5:]
        conn.execute("""INSERT INTO pending_listings (source, source_listing_id, source_url, status, vin, make, model,
                        year, raw_description) VALUES ('otomoto', ?, ?, 'approved', ?, 'BMW', ?, ?, ?)""",
                     (sid, f"https://otomoto.pl/{sid}", vin, model, year, description))
        conn.execute("""INSERT INTO listing_observations (vin, source, source_listing_id, source_url, price_pln,
                        mileage_km, location_city) VALUES (?, 'otomoto', ?, ?, ?, 41000, 'Kraków')""",
                     (vin, sid, f"https://otomoto.pl/{sid}", price))
        conn.commit()
        car_id = conn.execute("SELECT car_id FROM vehicles WHERE vin = ?", (vin,)).fetchone()["car_id"]
        conn.close()
        return car_id

    def proposals(self, photos=False):
        conn = db.get_db()
        try:
            return duplicates.merge_proposals(conn, fetch_photo=self.photos.get if photos else None)
        finally:
            conn.close()

    def pairs(self, photos=False):
        return [(p["merge"]["vin"], p["into"]["vin"]) for p in self.proposals(photos)]

    def vins(self):
        conn = db.get_db()
        try:
            return {r["vin"]: r["car_id"] for r in conn.execute("SELECT vin, car_id FROM vehicles")}
        finally:
            conn.close()

    def test_an_ad_without_a_vin_of_a_known_car(self):
        self.car(REAL, plate="WI12345")
        self.car(PLH, plate="WI 12345", sid="77")
        [p] = self.proposals()
        self.assertEqual((p["merge"]["vin"], p["into"]["vin"]), (PLH, REAL))
        self.assertIn("tablica WI12345", p["strong"])
        self.assertIn("miasto Kraków", p["medium"])

    def test_the_same_photo_or_description(self):
        self.car(REAL, photo_seed=1)
        self.car(PLH, photo_seed=1, sid="77", color="", price=250000)
        self.assertEqual(self.pairs(), [])                      # four details only: not enough
        self.assertEqual(self.pairs(photos=True), [(PLH, REAL)])
        self.tearDown()
        self.setUp()
        self.car(REAL, description=TEXT)
        self.car(PLH, description=TEXT + " Cena do negocjacji.", sid="77", color="")
        [p] = self.proposals()
        self.assertTrue(p["strong"][0].startswith("ten sam opis"))

    def test_a_vin_typo(self):
        self.car(REAL, plate="WI12345")
        self.car(TYPO, plate="WI12345")
        [p] = self.proposals()
        self.assertEqual((p["merge"]["vin"], p["into"]["vin"]), (TYPO, REAL))
        self.assertIn("VIN-y różnią się 1 znakiem", p["medium"])

    def test_what_is_left_out(self):
        self.car(REAL, plate="WI12345")
        self.car(PLH, plate="WI12345", color="biały", sid="77")    # another colour
        self.car(TYPO)                                             # a batch-mate: every detail alike, no proof
        self.car(OTHER, plate="KR99999", model="M5")               # another model
        self.assertEqual(self.pairs(), [])
        # A dealer's plate on three cars
        self.tearDown()
        self.setUp()
        for vin in (REAL, TYPO, OTHER):
            self.car(vin, plate="MGC2907", description=TEXT)
        self.assertEqual(self.pairs(), [(TYPO, REAL)])            # their own evidence only: the shared text

    def test_mark_not_same(self):
        self.car(REAL, plate="WI12345")
        self.car(PLH, plate="WI12345", sid="77")
        self.assertEqual(mcp_server.mark_not_same(REAL, PLH), "Zapisano: to dwa różne auta.")
        self.assertEqual(self.pairs(), [])
        self.assertEqual(mcp_server.list_merge_proposals(compare_photos=False), "Brak propozycji.")

    def test_list_and_merge_through_the_mcp_server(self):
        real_id = self.car(REAL, plate="WI12345")
        plh_id = self.car(PLH, plate="WI12345", sid="77")
        [p] = json.loads(mcp_server.list_merge_proposals(compare_photos=False))
        self.assertEqual((plh_id, real_id), (-1, 1))
        code = db.car_label(-1)
        self.assertEqual((p["merge"]["id"], p["into"]["id"]), (code, "1"))
        self.assertIn(f"Połączono: #{code}", mcp_server.merge_cars(f"#{code}", "#1"))
        self.assertEqual(self.vins(), {REAL: real_id})
        conn = db.get_db()
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM listing_observations WHERE vin = ?", (REAL,)).fetchone()[0], 2)
        self.assertEqual(conn.execute("SELECT new_vin FROM vin_correction_log WHERE old_vin = ?", (PLH,)).fetchone()[0], REAL)
        conn.close()

    def test_change_vin(self):
        car_id = self.car("WBS8M9C50J5K11111", sid="555")
        self.assertIn("nie wygląda", mcp_server.change_vin(f"#{car_id}", "WP0ZZZ99ZKS100001"))   # a Porsche VIN
        # Empty: a fake VIN, so a car without a VIN keyed by its ad, with an ID of that series
        self.assertEqual(mcp_server.change_vin(f"#{car_id}"), f"#1 ma teraz VIN UNVERIFIED-OTOMOTO-555 (nowe ID: #{db.car_label(-1)}).")
        self.assertEqual(self.vins(), {"UNVERIFIED-OTOMOTO-555": -1})
        # The right VIN, which another car already has: merged into it
        real_id = self.car(REAL)
        self.assertIn("połączone", mcp_server.change_vin(db.car_label(-1), REAL))
        self.assertEqual(self.vins(), {REAL: real_id})


if __name__ == "__main__":
    unittest.main()
