"""BMW M440i G22 / G23 / G26 (2020–) (autoplac.pl) — run directly to scrape.

Same make/model/variant and specs as the otomoto scraper, so autoplac finds land on the same model
in analytics. Found by title: the validator rules out diesels and the F32 440i.
"""
import dataclasses
import os
import sys
_scrapers_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _scrapers_dir not in sys.path:
    sys.path.insert(0, _scrapers_dir)
from base_scraper import run
from otomoto.bmw_m440i_g22 import CONFIG as BASE
from autoplac._common import autoplac_url


CONFIG = dataclasses.replace(
    BASE,
    source   = "autoplac",
    # autoplac has no "seria-4" model page: the title search finds the M440i whatever it is filed
    # under; the years and power come from the otomoto search (base_scraper._outside_search)
    list_url = autoplac_url(query="bmw m440i"),
)

if __name__ == "__main__":
    run(CONFIG)
