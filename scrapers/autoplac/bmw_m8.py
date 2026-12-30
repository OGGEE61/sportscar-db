"""BMW M8 F91 / F92 / F93 (2019–) (autoplac.pl) — run directly to scrape.

Same make/model/variant, specs and checks as the otomoto scraper, so autoplac finds land on the same
model in analytics. Shares its searches with the M5 F90 scraper (see m5_f90_m8.py).
"""
import dataclasses
import os
import sys
_scrapers_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _scrapers_dir not in sys.path:
    sys.path.insert(0, _scrapers_dir)
from base_scraper import run
from otomoto.bmw_m8 import CONFIG as BASE
from autoplac.bmw_m5_f90 import M5_M8_URLS
from m5_f90_m8 import reassign_m5_m8


CONFIG = dataclasses.replace(
    BASE,
    source   = "autoplac",
    list_url = M5_M8_URLS,
    reassign = reassign_m5_m8("autoplac"),
)

if __name__ == "__main__":
    run(CONFIG)
