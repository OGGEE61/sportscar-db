"""Catalog notes ("Warto wiedzieć"): shown for the cars of the model and generation they are about."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from webapp.model_catalog import STANDARD_MODELS, model_notes


class TestModelNotes(unittest.TestCase):
    def test_note_matches_the_generation(self):
        notes = model_notes("alpina_bmw", "Alpina Alpina Alpina XD3 3.0 BiTurbo 350 KM", 2014)
        self.assertEqual(len(notes), 1)
        self.assertIn("N57", notes[0])

    def test_other_cars_of_the_model_get_no_note(self):
        self.assertEqual(model_notes("alpina_bmw", "Alpina XD3 BiTurbo", 2019), [])     # G01: B57
        self.assertEqual(model_notes("alpina_bmw", "Alpina B3 Biturbo", 2014), [])
        self.assertEqual(model_notes("alpina_bmw", "Alpina XD3", None), [])
        self.assertEqual(model_notes("nope", "XD3", 2014), [])

    def test_models_page_lists_every_note(self):
        self.assertEqual(len(model_notes("alpina_bmw", all_notes=True)), 1)

    def test_notes_are_well_formed(self):
        for model in STANDARD_MODELS:
            for note in model.get("notes", []):
                self.assertTrue(note["text"])
                if "years" in note:
                    first, last = note["years"]
                    self.assertLessEqual(first, last)
                if "match" in note:
                    self.assertEqual(note["match"], note["match"].lower())


if __name__ == "__main__":
    unittest.main()
