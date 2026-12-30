"""BMW M3 E90 / E92 / E93 (2007–2013) (autoplac.pl) — run directly to scrape.

Same make/model/variant, specs and checks as the otomoto scraper, so autoplac finds land on the same
model in analytics.
"""
import dataclasses
import os
import sys
_scrapers_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _scrapers_dir not in sys.path:
    sys.path.insert(0, _scrapers_dir)
from base_scraper import run
from otomoto.bmw_m3_e9x import CONFIG as BASE, MIN_HP, MAX_HP
from autoplac._common import autoplac_url


CONFIG = dataclasses.replace(
    BASE,
    source   = "autoplac",
    list_url = autoplac_url("bmw", "m-3", year_from=2007, year_to=2014, power_from=MIN_HP, power_to=MAX_HP),
)

if __name__ == "__main__":
    run(CONFIG)
