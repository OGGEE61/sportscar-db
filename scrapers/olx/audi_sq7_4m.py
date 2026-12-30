"""Audi SQ7 4M TDI (2016–2021) (OLX) — run directly to scrape.

Same make/model/variant, specs and checks as scrapers/otomoto/audi_sq7_4m.py, so OLX finds land on
the same model in analytics. Only OLX's own ads are scraped: the cross-posted otomoto ads are already
collected by the otomoto scraper. A text search for 'sq7' within Audi and the years; the validator
checks the fuel, the engine size and the stated power.
"""
import dataclasses
import os
import sys
_scrapers_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _scrapers_dir not in sys.path:
    sys.path.insert(0, _scrapers_dir)
from base_scraper import run
from otomoto.audi_sq7_4m import CONFIG as OTOMOTO, CC, MIN_HP
from olx._common import all_of, engine_cc_validator, min_power_validator, olx_url, year_required


CONFIG = dataclasses.replace(
    OTOMOTO,
    source   = "olx",
    list_url = olx_url('audi', [], query='sq7', year_from=2016, year_to=2021),
    title_must_contain = ['sq7'],
    validator = all_of(OTOMOTO.validator, engine_cc_validator(*CC, 'sq7'), min_power_validator(MIN_HP, 'sq7'),
                       year_required('sq7')),
    skip_otomoto_hosted = True,
)

if __name__ == "__main__":
    run(CONFIG)
