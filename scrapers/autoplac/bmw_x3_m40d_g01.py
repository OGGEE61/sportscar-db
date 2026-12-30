"""BMW X3 M40d G01 (2018–2024) (autoplac.pl) — run directly to scrape.

Same make/model/variant, specs and checks as the otomoto scraper, so autoplac finds land on the same
model in analytics. autoplac has no fuel filter here: the validator rules out the M40i.
"""
import dataclasses
import os
import sys
_scrapers_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _scrapers_dir not in sys.path:
    sys.path.insert(0, _scrapers_dir)
from base_scraper import run
from otomoto.bmw_x3_m40d_g01 import CONFIG as BASE, MIN_HP, MAX_HP
from autoplac._common import autoplac_url


CONFIG = dataclasses.replace(
    BASE,
    source   = "autoplac",
    list_url = autoplac_url("bmw", "x3", year_from=2018, year_to=2024, power_from=MIN_HP, power_to=MAX_HP,
                            cc_from=2900, cc_to=3100),
)

if __name__ == "__main__":
    run(CONFIG)
