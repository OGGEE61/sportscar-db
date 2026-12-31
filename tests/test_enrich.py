"""Offline tests for the listing enricher's output cleanup; Bielik is not asked about the origin market."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import enrich_with_bielik as enrich


class TestCleanAnalysis(unittest.TestCase):
    def test_the_market_is_not_asked_for(self):
        prompt = enrich.build_prompt("BMW M3", "Sprowadzony z USA", "BMW", "M3")
        self.assertNotIn("origin", prompt)
        self.assertNotIn("origin_market", enrich.ANALYSIS_SCHEMA["properties"])
        self.assertNotIn("ai_suggested_market", enrich.stored_fields({"origin_market": "USA"}))

    def test_every_way_of_saying_empty_becomes_none(self):
        for empty in ("nie podano", "null", "Brak informacji", "  ", "brak"):
            self.assertIsNone(enrich.clean_analysis({"interior_color": empty})["interior_color"])
        self.assertEqual(enrich.clean_analysis({"interior_color": " czarny "})["interior_color"], "czarny")

    def test_accident_and_region_must_be_on_the_list(self):
        d = enrich.clean_analysis({"accident_status": "Bezwypadkowy", "location_region": "Texas"})
        self.assertEqual(d["accident_status"], "bezwypadkowy")
        self.assertIsNone(d["location_region"])

    def test_equipment_is_capped(self):
        self.assertEqual(len(enrich.clean_analysis({"key_equipment": list("ABCDEFGH")})["key_equipment"]), 5)

    def test_malformed_fields_do_not_raise(self):
        d = enrich.clean_analysis({"key_equipment": "BOSE", "has_panoramic_roof": "true", "summary": 7})
        self.assertEqual(d["key_equipment"], [])
        self.assertFalse(d["has_panoramic_roof"])
        self.assertIsNone(d["summary"])
        self.assertEqual(enrich.clean_analysis({"key_equipment": ["BOSE", "null", 3]})["key_equipment"], ["BOSE"])


if __name__ == "__main__":
    unittest.main()
