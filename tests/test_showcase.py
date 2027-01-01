"""The dashboard showcase: the car of the day skips damaged, North American and lemon cars, a car
that came back to the market after a break is a story, Ciekawe kolory shows only sure, painted unusual
colours, and the page section renders."""
import os
import sys
import unittest
from datetime import datetime
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_BACKEND"] = "sqlite"

import db
from app import app
from webapp.helpers import LEMON_TAG
from webapp.services import showcase

TEST_DB = os.path.join(ROOT, "tests", "test_showcase.db")
NOW = datetime(2026, 12, 20)

# vin, car id, origin, ad price, mileage, description
CARS = [
    ("WBSCLEAN000000001", 1, None, 600000, 20000, "BMW M4 CSL, lakier Frozen Brilliant White"),
    ("WBSDAMAGED0000002", 2, None, 250000, 10000, "BMW M4 CSL"),
    ("WBSUSA00000000003", 3, "USA", 250000, 10000, "BMW M4 CSL"),
    ("WBSLEMON000000004", 4, None, 250000, 10000, "BMW M4 CSL"),
    ("WBSPLAIN000000005", 5, None, 340000, 60000, "BMW M4 Competition"),
]


class TestShowcase(unittest.TestCase):
    def setUp(self):
        db.DB_PATH = TEST_DB
        if os.path.exists(TEST_DB):
            os.remove(TEST_DB)
        db.init_db()
        conn = db.get_db()
        for vin, car_id, origin, price, km, text in CARS:
            conn.execute("INSERT INTO vehicles (vin, car_id, make, model, year, model_id, origin_market, photo) "
                         "VALUES (?, ?, 'BMW', 'M4', 2023, 'm4_g82', ?, 'photos/x.jpg')", (vin, car_id, origin))
            conn.execute("INSERT INTO pending_listings (source, source_listing_id, vin, status, is_listing_active, import_offer, "
                         "make, model, year, price_pln, mileage_km, raw_title, raw_description, scraped_at) "
                         "VALUES ('otomoto', ?, ?, 'approved', 1, 0, 'BMW', 'M4', 2023, ?, ?, ?, '', '2026-12-19')",
                         (f"ad{car_id}", vin, price, km, text))
            conn.execute("INSERT INTO listing_observations (vin, source, source_listing_id, price_pln, mileage_km, "
                         "observed_at, first_seen_at) VALUES (?, 'otomoto', ?, ?, ?, '2026-12-19', '2026-12-01')",
                         (vin, f"ad{car_id}", price, km))
        conn.execute("INSERT INTO damaged_listings (source, source_listing_id, reason) VALUES ('otomoto', 'ad2', 'portal')")
        conn.execute("INSERT INTO tags (vin, tag) VALUES ('WBSLEMON000000004', ?)", (LEMON_TAG,))
        # Paint read from the photos: only car 5 is an unusual colour, painted, and a sure answer
        for vin, color, wrap, conf, name in (("WBSPLAIN000000005", "zielony", 0, 0.9, "Isle of Man Green"),
                                             ("WBSUSA00000000003", "fioletowy", 1, 0.9, None),
                                             ("WBSLEMON000000004", "biały", 0, 1.0, None),
                                             ("WBSDAMAGED0000002", "pomarańczowy", 0, 0.5, None)):
            conn.execute("UPDATE vehicles SET paint_color = ?, paint_wrap = ?, paint_confidence = ?, paint_name = ?, "
                         "paint_finish = 'metalik' WHERE vin = ?", (color, wrap, conf, name, vin))
        # Car 5 was on sale in the autumn, gone for a month, and is back with a lower price
        for at, price, removed in (("2026-09-25", 360000, None), ("2026-10-20", 355000, "2026-10-21")):
            conn.execute("INSERT INTO listing_observations (vin, source, source_listing_id, price_pln, mileage_km, "
                         "observed_at, removed_at, seller_name) VALUES ('WBSPLAIN000000005', 'olx', 'old5', ?, 55000, ?, ?, 'jan')",
                         (price, at, removed))
        conn.commit()
        conn.close()

    def tearDown(self):
        for suffix in ("", "-shm", "-wal"):
            if os.path.exists(TEST_DB + suffix):
                os.remove(TEST_DB + suffix)

    def build(self):
        conn = db.get_db()
        try:
            return showcase.build(conn, now=NOW)
        finally:
            conn.close()

    def test_car_of_the_day_skips_damaged_overseas_and_lemons(self):
        s = self.build()
        self.assertEqual(s["car_of_day"]["car_id"], 1)
        self.assertEqual({r["car_id"] for r in s["runners"]}, {5})
        why = [w["text"] for w in s["car_of_day"]["why"]]
        self.assertIn("M4 CSL", why)
        self.assertIn("Lakier mat", why)

    def test_rare_ads_are_the_pearls_priced_like_one(self):
        # Cars 2-4 name the CSL too, but at 250 000 zł (the model's median) they are not one
        rare = self.build()["rare"]
        self.assertEqual([a["car_id"] for a in rare], [1])

    def test_a_car_back_on_the_market_is_a_story(self):
        s = self.build()
        self.assertEqual(s["story_count"], 1)
        story = s["stories"][0]
        self.assertEqual((story["car_id"], story["times"], story["change"]), (5, 2, -20000))
        self.assertTrue(story["live"])

    def test_garage_counts_the_model(self):
        (tile,) = self.build()["garage"]
        self.assertEqual((tile["id"], tile["count"], tile["median"]), ("m4_g82", 5, 250000))
        self.assertEqual(tile["overseas"], 0.2)

    def test_the_selection_is_drawn_on_every_view(self):
        from webapp.blueprints.dashboard import _shuffle_picks
        picks = [{"car_id": i, "points": i} for i in range(1, 21)]
        drawn = [_shuffle_picks({"picks": picks}) for _ in range(30)]
        for d in drawn:
            self.assertEqual(len(d["runners"]), 4)
            self.assertEqual([p["points"] for p in d["runners"]], sorted((p["points"] for p in d["runners"]), reverse=True))
        self.assertGreater(len({d["car_of_day"]["car_id"] for d in drawn}), 1)
        # A row stored before the selection keeps its five
        old = _shuffle_picks({"car_of_day": {"car_id": 1, "points": 9}, "runners": [{"car_id": 2, "points": 5}]})
        self.assertEqual({old["car_of_day"]["car_id"], old["runners"][0]["car_id"]}, {1, 2})

    def test_trend_shows_its_change_on_hover(self):
        trend = showcase._sparkline([240000, 250500, 252000])
        self.assertEqual((trend["first"], trend["last"], trend["up"]), (240000, 252000, True))
        with app.test_request_context():
            row = app.jinja_env.get_template("_garage.html").module.garage_row(
                {"id": "m4_g82", "name": "BMW M4 G82", "years": "2021–", "count": 5, "median": 250000,
                 "min": 200000, "max": 300000, "trend": trend, "photo": None, "days": None,
                 "overseas": 0, "damaged": 0, "rare": 0})
        self.assertIn('title="240 000 zł → 252 000 zł (+5%)"', str(row).replace("\xa0", " "))

    def test_interesting_colours_are_sure_and_painted(self):
        s = self.build()
        self.assertEqual([a["car_id"] for a in s["colors"]], [5])
        self.assertEqual(s["colors"][0]["paint"]["name"], "Isle of Man Green")
        self.assertEqual([(l["color"], l["count"]) for l in s["color_legend"]], [("zielony", 1)])

    def test_army_g_class_is_not_an_interesting_colour(self):
        paint = {"paint_color": "zielony", "paint_wrap": 0, "paint_confidence": 0.9, "paint_finish": "mat"}
        self.assertIsNone(showcase._paint({**paint, "model_id": "g_w460", "paint_shade": "oliwkowy mat"}))
        self.assertIsNone(showcase._paint({**paint, "model_id": "g_w463", "paint_finish": "solid",
                                           "paint_shade": "wojskowe moro (kamuflaż)"}))
        # A factory green G-Class stays
        self.assertIsNotNone(showcase._paint({**paint, "model_id": "g_w463", "paint_finish": "solid",
                                              "paint_name": "Alien Green", "paint_shade": "neonowy zielony"}))

    def test_section_renders(self):
        app.config["TESTING"] = True
        with mock.patch.dict(os.environ):
            os.environ.pop("ADMIN_PASSWORD", None)       # no login in the test app
            resp = app.test_client().get("/api/dashboard/showcase")
        self.assertEqual(resp.status_code, 200)
        page = resp.get_data(as_text=True)
        self.assertIn("Z naszej selekcji", page)
        self.assertIn("/vehicle/WBSCLEAN000000001", page)
        self.assertIn("Isle of Man Green", page)


if __name__ == "__main__":
    unittest.main()
