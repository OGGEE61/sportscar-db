"""BMW 545e G30 (2020–2023) (OLX) — run directly to scrape.

Same make/model/variant, specs and checks as scrapers/otomoto/bmw_545e.py. Only OLX's own ads are
scraped: the cross-posted otomoto ads are already collected by the otomoto scraper. A text search for
'545e' within BMW and the years.
"""
import dataclasses
import os
import sys
_scrapers_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _scrapers_dir not in sys.path:
    sys.path.insert(0, _scrapers_dir)
from base_scraper import run
from otomoto.bmw_545e import CONFIG as OTOMOTO
from otomoto.bmw_m550d import MIN_HP
from olx._common import all_of, min_power_validator, olx_url, year_required


CONFIG = dataclasses.replace(
    OTOMOTO,
    source   = "olx",
    list_url = olx_url('bmw', [], query='545e', year_from=2020, year_to=2024),
    title_must_contain = ['545e', '545 e'],
    validator = all_of(OTOMOTO.validator, min_power_validator(MIN_HP, '545e'), year_required('545e')),
    skip_otomoto_hosted = True,
)

if __name__ == "__main__":
    run(CONFIG)
