"""scan_paint: the model's answer becomes vehicles columns only with known words, and the ad's words
about its paint reach the prompt."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "scripts", "maintenance")]

import scan_paint


class TestClean(unittest.TestCase):
    def test_known_words_are_kept(self):
        p = scan_paint.clean({"color": "Zielony", "finish": "metalik", "paint_name": "Alpina Green",
                              "wrap": False, "confidence": 0.9})
        self.assertEqual((p["paint_color"], p["paint_finish"], p["paint_name"], p["paint_wrap"], p["paint_confidence"]),
                         ("zielony", "metalik", "Alpina Green", 0, 0.9))

    def test_unknown_words_fall_back(self):
        p = scan_paint.clean({"color": "turkusowy", "finish": "chrome", "confidence": "x"})
        self.assertEqual((p["paint_color"], p["paint_finish"], p["paint_confidence"]), ("inny", "nie_wiem", 0.0))

    def test_unclear_photo_gives_nothing(self):
        self.assertIsNone(scan_paint.clean({"color": "zielony", "photo_ok": False}))
        self.assertIsNone(scan_paint.clean(None))


class TestPaintWords(unittest.TestCase):
    def test_the_paint_sentence_is_found(self):
        words = scan_paint.paint_words("BMW M3", "Stan idealny. Lakier Individual Frozen Orange. Serwis w ASO.")
        self.assertIn("Frozen Orange", words)
        self.assertNotIn("Serwis", words)


if __name__ == "__main__":
    unittest.main()
