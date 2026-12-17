"""BMW M3 E36 (1992–1999) (autoplac.pl) — run directly to scrape.

Same make/model/variant and checks as the otomoto scraper, so autoplac finds land on the same model
in analytics.
"""
import dataclasses
import os
import sys
_scrapers_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _scrapers_dir not in sys.path:
    sys.path.insert(0, _scrapers_dir)
from base_scraper import run
from otomoto.bmw_m3_e36 import CONFIG as BASE, MIN_HP
from autoplac._common import autoplac_url


CONFIG = dataclasses.replace(
    BASE,
    source   = "autoplac",
    list_url = autoplac_url("bmw", "m-3", year_from=1992, year_to=1999, power_from=MIN_HP),
)

if __name__ == "__main__":
    run(CONFIG)
