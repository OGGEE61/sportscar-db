"""Rarity tags read from ad text: quotes from real ads that must be tagged, and look-alikes that must not."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from webapp.services.rarity import EDITION, HISTORY, INTERIOR, PAINT, PEARLS, RULES, ad_text, rarities


def labels(make, text, transmission=None):
    return {label for _, label, _ in rarities(make, ad_text(text, ""), transmission)}


class TestTagged(unittest.TestCase):
    def test_editions(self):
        self.assertIn("CS", labels("BMW", "Na sprzedaż wyjątkowe BMW M2 CS w perfekcyjnym stanie"))
        self.assertIn("Edycja jubileuszowa M", labels("BMW", "BMW M5 Competition w limitowanej serii Edition 35 Jahre"))
        self.assertIn("Limitowana", labels("BMW", "Tradycja marki z Monachium. 1 z 200 wyprodukowanych sztuk."))
        self.assertIn("AMG Black Series", labels("Mercedes-Benz", "Mercedes-Benz C 63 AMG Black Series"))
        self.assertIn("AMG edycja limitowana", labels("Mercedes-Benz", "G 500 W463 Grand Edition - 500 egzemplarzy na świecie"))
        self.assertIn("Porsche RS", labels("Porsche", "Porsche 718 Cayman GT4 RS 500KM"))
        self.assertIn("Audi edycja limitowana", labels("Audi", "Audi R8 V10 Decennium"))

    def test_paints(self):
        found = labels("BMW", "Lakier - lakierowanie BMW Individual Frozen Pure Grey (C5A)")
        self.assertTrue({"BMW Individual", "Lakier mat"} <= found)
        self.assertIn("Rzadki kolor", labels("BMW", "lakierowanie BMW Individual Java Green (P7V)"))
        self.assertIn("Lakier designo", labels("Mercedes-Benz", "w topowym kolorze designo magno allanite grey"))
        self.assertIn("Lakier Manufaktur", labels("Mercedes-Benz", "lakier z palety Manufaktur Hyacinth Red"))
        self.assertIn("Audi exclusive", labels("Audi", "Lakier: Java Green metallic Audi exclusive – lakier specjalny"))
        self.assertIn("Paint to Sample", labels("Porsche", "911 GT3 w kolorze Paint to Sample"))

    def test_interiors(self):
        self.assertIn("Fotele kubełkowe carbon", labels("BMW", "Tapicerka czarna. Fotele Recaro."))
        self.assertIn("Fotele kubełkowe carbon", labels("BMW", "fotele M Carbon kubełkowe"))
        self.assertIn("Skóra Merino / Individual", labels("BMW", "Skóra BMW Individual Merino"))
        self.assertIn("Kolorowe wnętrze", labels("BMW", "tapicerka: skóra Merino w kolorze Kyalami Orange"))
        self.assertIn("Wnętrze designo / Exclusive", labels("Mercedes-Benz", "M001 Exclusive leather - gray"))

    def test_kinds(self):
        kinds = {k for k, _, _ in rarities("BMW", ad_text("M4 CSL, lakier Frozen, fotele M Carbon", ""))}
        self.assertEqual(kinds, {EDITION, PAINT, INTERIOR})

    def test_manual_from_the_ad_parameters(self):
        self.assertIn("Manual", labels("BMW", "M2", transmission="Manualna"))
        self.assertNotIn("Manual", labels("Toyota", "GR Yaris", transmission="Manualna"))   # every one is manual

    def test_quote_shows_where_it_was_read(self):
        (_, _, quote), = rarities("BMW", ad_text("Auto w kolorze Sao Paulo Yellow, stan idealny", ""))
        self.assertIn("sao paulo yellow", quote)


class TestHistory(unittest.TestCase):
    def labels(self, text):
        return {lab for kind, lab, _ in rarities("Mercedes-Benz", ad_text("", text)) if kind == HISTORY}

    def test_an_army_car_restored_to_the_last_screw(self):
        self.assertEqual(self.labels("Mercedes pochodzi z zasobów MON, jest idealnie odrestaurowany, rozebrany do każdej śrubki"),
                         {"Pełna renowacja", "Po wojsku"})
        self.assertEqual(self.labels("G230 po kompletnej odbudowie"), {"Pełna renowacja"})
        self.assertEqual(self.labels("kupiony z armii austriackiej"), {"Po wojsku"})
        self.assertLessEqual({"Pełna renowacja", "Po wojsku"}, PEARLS)

    def test_restored_parts_and_projects_are_not_a_restored_car(self):
        for text in ("Alufelgi po renowacji, nowe opony", "Auto do odrestaurowania albo na części", "M3 przeszło pełną renowację wnętrza",
                     "po kompletnej renowacji wnętrza", "Nie jest idealnie odrestaurowany, normalne ślady użytkowania",
                     "nie jest to wersja wojskowa", "baza dla klasycznego wojskowego Mercedesa G"):
            self.assertEqual(self.labels(text), set(), text)


class TestNotTagged(unittest.TestCase):
    def test_a_look_is_not_the_edition(self):
        self.assertNotIn("CS", labels("BMW", "BMW M2 Competition, lotka M2 CS, dyfuzor"))
        self.assertNotIn("AMG Black Series", labels("Mercedes-Benz", "C 63 AMG, felgi Black Series 19 cali"))
        self.assertNotIn("Porsche RS", labels("Porsche", "Cayman GT4, pakiet wizualny GT4 RS"))

    def test_details_are_not_a_coloured_interior(self):
        self.assertNotIn("Kolorowe wnętrze", labels("BMW", "skóra czarna, przeszycia w kolorze czerwonym"))
        self.assertNotIn("Kolorowe wnętrze", labels("BMW", "pasy bezpieczeństwa w kolorze czerwonym"))

    def test_individual_trim_is_not_a_paint(self):
        self.assertNotIn("BMW Individual", labels("BMW", "BMW Individual Shadow Line, BMW Individual podsufitka antracytowa"))

    def test_designo_leather_is_not_a_paint(self):
        self.assertNotIn("Lakier designo", labels("Mercedes-Benz", "designo skóra nappa, lakier czarny"))

    def test_standard_leather_is_not_merino(self):
        self.assertNotIn("Skóra Merino / Individual", labels("BMW", "pełna skóra, fotele elektryczne z pamięcią"))

    def test_rules_stay_with_their_make(self):
        self.assertEqual(labels("Audi", "Audi RS3 w kolorze czarnym, Black Series"), set())
        self.assertNotIn("CS", labels("Audi", "M3 CS"))

    def test_matt_film_is_not_a_matt_paint(self):
        self.assertNotIn("Lakier mat", labels("BMW", "cały samochód w folii matt PPF"))


class TestPearls(unittest.TestCase):
    """Rzadkości lists only pearls: editions made in small numbers and paints made to order."""

    def test_packages_and_options_are_not_pearls(self):
        self.assertEqual(labels("Mercedes-Benz", "A45 AMG Yellow Night Edition, edycja specjalna"), set())
        for option in ("Skóra Merino / Individual", "Fotele kubełkowe carbon", "Kolorowe wnętrze", "Manual",
                       "Rzadki kolor", "Lakier mat", "Lakier designo"):
            self.assertNotIn(option, PEARLS)

    def test_every_pearl_has_a_rule(self):
        self.assertLessEqual(PEARLS, {label for _, label, _, _ in RULES})

    def test_a_tuned_regular_car_is_not_the_edition(self):
        self.assertNotIn("AMG Black Series", labels("Mercedes-Benz", "C 63 AMG, program z mocniejszej wersji Black Series"))


if __name__ == "__main__":
    unittest.main()
