"""Mercedes-AMG C63 W205 (2014–2021) (autoplac.pl) — run directly to scrape.

Same make/model/variant, specs and checks as the otomoto scraper, so autoplac finds land on the same
model in analytics. Sellers file the C-Class under both 'Klasa C' and 'C'.
"""
import dataclasses
import os
import sys
_scrapers_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _scrapers_dir not in sys.path:
    sys.path.insert(0, _scrapers_dir)
from base_scraper import run
from otomoto.mercedes_c63_w205 import CONFIG as BASE, CC, MIN_HP
from autoplac._common import autoplac_url


CONFIG = dataclasses.replace(
    BASE,
    source   = "autoplac",
    list_url = [
        autoplac_url("mercedes-benz", model, year_from=2014, year_to=2021, power_from=MIN_HP, cc_from=CC[0], cc_to=CC[1])
        for model in ("klasa-c", "c")
    ],
    title_must_contain = None,
)

if __name__ == "__main__":
    run(CONFIG)
