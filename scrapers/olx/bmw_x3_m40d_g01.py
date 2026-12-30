"""BMW X3 M40d G01 (2018–2024) (OLX) — run directly to scrape.

Same make/model/variant, specs and checks as scrapers/otomoto/bmw_x3_m40d_g01.py, so OLX finds land
on the same model in analytics. Only OLX's own ads are scraped: the cross-posted otomoto ads are
already collected by the otomoto scraper. A text search for 'm40d' within the X3, like the M40i's;
the validator checks the fuel and the stated power.
"""
import dataclasses
import os
import sys
_scrapers_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _scrapers_dir not in sys.path:
    sys.path.insert(0, _scrapers_dir)
from base_scraper import run
from otomoto.bmw_x3_m40d_g01 import CONFIG as OTOMOTO, MIN_HP
from olx._common import all_of, min_power_validator, year_required


CONFIG = dataclasses.replace(
    OTOMOTO,
    source   = "olx",
    list_url = (
        "https://www.olx.pl/motoryzacja/samochody/bmw/x3/q-m40d/"
        "?search[filter_float_year:from]=2018"
        "&search[filter_float_year:to]=2024"
        "&page={page}"
    ),
    title_must_contain = ['m40d'],
    validator = all_of(OTOMOTO.validator, min_power_validator(MIN_HP, 'x3-m40d'), year_required('x3-m40d')),
    skip_otomoto_hosted = True,
)

if __name__ == "__main__":
    run(CONFIG)
