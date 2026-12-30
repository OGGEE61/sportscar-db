"""BMW M5 F90 (2018–2024) (autoplac.pl) — run directly to scrape.

Same make/model/variant and specs as the otomoto scraper, so autoplac finds land on the same model
in analytics. Shares its searches with the M8 scraper (see m5_f90_m8.py).
"""
import dataclasses
import os
import sys
_scrapers_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _scrapers_dir not in sys.path:
    sys.path.insert(0, _scrapers_dir)
from base_scraper import run
from otomoto.bmw_m5_f90 import CONFIG as BASE
from autoplac._common import autoplac_url
from m5_f90_m8 import reassign_m5_m8

# Shared with the M8 scraper. M8 ads mostly sit under "m-5"; the text search finds the rest.
M5_M8_URLS = [
    autoplac_url("bmw", "m-5", year_from=2017, year_to=2024, power_from=590, power_to=700),
    autoplac_url("bmw", query="M8", year_from=2019, power_from=590, power_to=700),
]


CONFIG = dataclasses.replace(
    BASE,
    source   = "autoplac",
    list_url = M5_M8_URLS,
    reassign = reassign_m5_m8("autoplac"),
)

if __name__ == "__main__":
    run(CONFIG)
