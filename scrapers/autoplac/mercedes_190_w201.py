"""Mercedes-Benz 190 W201 16-valve (autoplac.pl) — run directly to scrape.

Same make/model/variant and checks as the otomoto scraper, so autoplac finds land on the same model
in analytics. autoplac files the car under the model '190'.
"""
import dataclasses
import os
import sys
_scrapers_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _scrapers_dir not in sys.path:
    sys.path.insert(0, _scrapers_dir)
from base_scraper import run
from otomoto.mercedes_190_w201 import CONFIG as BASE, CC_RANGE, MIN_HP
from autoplac._common import autoplac_url


CONFIG = dataclasses.replace(
    BASE,
    source   = "autoplac",
    list_url = autoplac_url("mercedes-benz", "190", year_from=1984, year_to=1994, power_from=MIN_HP,
                            cc_from=CC_RANGE[0], cc_to=CC_RANGE[1]),
)

if __name__ == "__main__":
    run(CONFIG)
