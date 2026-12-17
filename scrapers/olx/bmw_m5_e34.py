"""BMW M5 E34 (1988–1995) (OLX) — run directly to scrape.

Same make/model/variant and checks as scrapers/otomoto/bmw_m5_e34.py, so OLX finds land on the same
model in analytics. Only OLX's own ads are scraped: the cross-posted otomoto ads are already collected
by the otomoto scraper.
"""
import dataclasses
import os
import sys
_scrapers_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _scrapers_dir not in sys.path:
    sys.path.insert(0, _scrapers_dir)
from base_scraper import run
from otomoto.bmw_m5_e34 import CONFIG as OTOMOTO
from olx._common import all_of, olx_url, year_required


CONFIG = dataclasses.replace(
    OTOMOTO,
    source   = "olx",
    list_url = olx_url('bmw', ['m5'], year_from=1988, year_to=1995),
    title_must_contain = ['m5'],
    validator = all_of(OTOMOTO.validator, year_required('m5-e34')),
    skip_otomoto_hosted = True,
)

if __name__ == "__main__":
    run(CONFIG)
