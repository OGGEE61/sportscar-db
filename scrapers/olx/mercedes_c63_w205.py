"""Mercedes-AMG C63 W205 (2014–2021) (OLX) — run directly to scrape.

Same make/model/variant, specs and checks as scrapers/otomoto/mercedes_c63_w205.py, so OLX finds
land on the same model in analytics. Only OLX's own ads are scraped: the cross-posted otomoto ads
are already collected by the otomoto scraper. A text search for 'c63' within the years, as for the
W204; the validator checks the stated power and engine size.
"""
import dataclasses
import os
import sys
_scrapers_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _scrapers_dir not in sys.path:
    sys.path.insert(0, _scrapers_dir)
from base_scraper import run
from otomoto.mercedes_c63_w205 import CONFIG as OTOMOTO, CC, MIN_HP
from olx._common import all_of, engine_cc_validator, min_power_validator, olx_url, year_required


CONFIG = dataclasses.replace(
    OTOMOTO,
    source   = "olx",
    list_url = olx_url('mercedes-benz', [], query='c63', year_from=2014, year_to=2021),
    title_must_contain = ['C63', 'C 63'],
    validator = all_of(OTOMOTO.validator, min_power_validator(MIN_HP, 'c63-w205'),
                       engine_cc_validator(*CC, 'c63-w205'), year_required('c63-w205')),
    skip_otomoto_hosted = True,
)

if __name__ == "__main__":
    run(CONFIG)
