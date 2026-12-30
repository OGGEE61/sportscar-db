"""BMW M5 F90 (2018–2024) (OLX) — run directly to scrape.

Same make/model/variant, specs and checks as scrapers/otomoto/bmw_m5_f90.py, so OLX finds land on
the same model in analytics. Only OLX's own ads are scraped: the cross-posted otomoto ads are
already collected by the otomoto scraper. Shares its searches with the M8 scraper (see m5_f90_m8.py).
"""
import dataclasses
import os
import sys
_scrapers_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _scrapers_dir not in sys.path:
    sys.path.insert(0, _scrapers_dir)
from base_scraper import run
from otomoto.bmw_m5_f90 import CONFIG as OTOMOTO
from olx._common import olx_url
from m5_f90_m8 import reassign_m5_m8

# Shared with the M8 scraper
M5_M8_URLS = [
    olx_url('bmw', ['m5'], year_from=2017, year_to=2024, power_from=590, power_to=700),
    olx_url('bmw', [], query='m8', year_from=2019, power_from=590, power_to=700),
]


CONFIG = dataclasses.replace(
    OTOMOTO,
    source   = "olx",
    list_url = M5_M8_URLS,
    title_must_contain = ['m5'],
    reassign = reassign_m5_m8("olx"),
    skip_otomoto_hosted = True,
)

if __name__ == "__main__":
    run(CONFIG)
