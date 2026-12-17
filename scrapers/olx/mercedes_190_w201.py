"""Mercedes-Benz 190 W201 16-valve (OLX) — run directly to scrape.

Same make/model/variant and checks as scrapers/otomoto/mercedes_190_w201.py, so OLX finds land on the
same model in analytics. Only OLX's own ads are scraped: the cross-posted otomoto ads are already
collected by the otomoto scraper. OLX has no model slug for the 190: a text search for '190' within
Mercedes-Benz, with the years and 160 HP (which rules out the 8-valve cars), finds it.
"""
import dataclasses
import os
import sys
_scrapers_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _scrapers_dir not in sys.path:
    sys.path.insert(0, _scrapers_dir)
from base_scraper import run
from otomoto.mercedes_190_w201 import CONFIG as OTOMOTO, CC_RANGE, MIN_HP
from olx._common import all_of, olx_url, year_required


CONFIG = dataclasses.replace(
    OTOMOTO,
    source   = "olx",
    list_url = olx_url('mercedes-benz', [], query='190', year_from=1984, year_to=1994,
                       power_from=MIN_HP, size_from=CC_RANGE[0], size_to=CC_RANGE[1]),
    title_must_contain = ['190'],
    validator = all_of(OTOMOTO.validator, year_required('190')),
    skip_otomoto_hosted = True,
)

if __name__ == "__main__":
    run(CONFIG)
