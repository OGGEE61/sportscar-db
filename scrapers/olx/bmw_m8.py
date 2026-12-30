"""BMW M8 F91 / F92 / F93 (2019–) (OLX) — run directly to scrape.

Same make/model/variant, specs and checks as scrapers/otomoto/bmw_m8.py, so OLX finds land on the
same model in analytics. Only OLX's own ads are scraped: the cross-posted otomoto ads are already
collected by the otomoto scraper. Shares its searches with the M5 F90 scraper (see m5_f90_m8.py).
"""
import dataclasses
import os
import sys
_scrapers_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _scrapers_dir not in sys.path:
    sys.path.insert(0, _scrapers_dir)
from base_scraper import run
from otomoto.bmw_m8 import CONFIG as OTOMOTO
from olx.bmw_m5_f90 import M5_M8_URLS
from m5_f90_m8 import reassign_m5_m8


CONFIG = dataclasses.replace(
    OTOMOTO,
    source   = "olx",
    list_url = M5_M8_URLS,
    # The text search also returns parts and other BMWs; a Gran Coupé listed as an M5 says "M5"
    title_must_contain = ['m8', 'm5'],
    reassign = reassign_m5_m8("olx"),
    skip_otomoto_hosted = True,
)

if __name__ == "__main__":
    run(CONFIG)
