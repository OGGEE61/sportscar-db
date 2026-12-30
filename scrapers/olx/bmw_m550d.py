"""BMW M550d F10 / F11 and G30 / G31 (2012–) (OLX) — run directly to scrape.

Same make/model/variant, specs and checks as scrapers/otomoto/bmw_m550d.py, so OLX finds land on the
same model in analytics. Only OLX's own ads are scraped: the cross-posted otomoto ads are already
collected by the otomoto scraper. A text search for 'm550d' within BMW and the years; the validator
checks the fuel and the stated power.
"""
import dataclasses
import os
import sys
_scrapers_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _scrapers_dir not in sys.path:
    sys.path.insert(0, _scrapers_dir)
from base_scraper import run
from otomoto.bmw_m550d import CONFIG as OTOMOTO, MIN_HP
from olx._common import all_of, min_power_validator, olx_url, year_required


CONFIG = dataclasses.replace(
    OTOMOTO,
    source   = "olx",
    list_url = olx_url('bmw', [], query='m550d', year_from=2012),
    title_must_contain = ['m550'],
    validator = all_of(OTOMOTO.validator, min_power_validator(MIN_HP, 'm550d'), year_required('m550d')),
    skip_otomoto_hosted = True,
)

if __name__ == "__main__":
    run(CONFIG)
