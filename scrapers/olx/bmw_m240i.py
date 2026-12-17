"""BMW M240i F22 / F23 and G42 (2016–) (OLX) — run directly to scrape.

Same make/model/variant, specs and checks as scrapers/otomoto/bmw_m240i.py, so OLX finds land on the
same model in analytics. Only OLX's own ads are scraped: the cross-posted otomoto ads are already
collected by the otomoto scraper. OLX filters on a Seria 2 by power only for ads that state it, so the
search is a text search for 'm240i' within BMW and the year; the validator and the title do the rest.
"""
import dataclasses
import os
import sys
_scrapers_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _scrapers_dir not in sys.path:
    sys.path.insert(0, _scrapers_dir)
from base_scraper import run
from otomoto.bmw_m240i import CONFIG as OTOMOTO
from olx._common import all_of, olx_url, year_required


CONFIG = dataclasses.replace(
    OTOMOTO,
    source   = "olx",
    list_url = olx_url('bmw', [], query='m240i', year_from=2016),
    title_must_contain = ['m240'],
    validator = all_of(OTOMOTO.validator, year_required('m240i')),
    skip_otomoto_hosted = True,
)

if __name__ == "__main__":
    run(CONFIG)
