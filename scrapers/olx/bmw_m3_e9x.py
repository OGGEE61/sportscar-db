"""BMW M3 E90 / E92 / E93 (2007–2013) (OLX) — run directly to scrape.

Same make/model/variant, specs and checks as scrapers/otomoto/bmw_m3_e9x.py, so OLX finds land on
the same model in analytics. Only OLX's own ads are scraped: the cross-posted otomoto ads are
already collected by the otomoto scraper. OLX filters by power only for ads that state it, so the
search goes by year and the validator checks the power.
"""
import dataclasses
import os
import sys
_scrapers_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _scrapers_dir not in sys.path:
    sys.path.insert(0, _scrapers_dir)
from base_scraper import run
from otomoto.bmw_m3_e9x import CONFIG as OTOMOTO, MIN_HP
from olx._common import all_of, min_power_validator, olx_url, year_required


CONFIG = dataclasses.replace(
    OTOMOTO,
    source   = "olx",
    list_url = olx_url('bmw', ['m3'], year_from=2007, year_to=2014),
    title_must_contain = ['m3'],
    validator = all_of(OTOMOTO.validator, min_power_validator(MIN_HP, 'm3-e9x'), year_required('m3-e9x')),
    skip_otomoto_hosted = True,
)

if __name__ == "__main__":
    run(CONFIG)
