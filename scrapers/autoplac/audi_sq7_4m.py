"""Audi SQ7 4M TDI (2016–2021) (autoplac.pl) — run directly to scrape.

Same make/model/variant, specs and checks as the otomoto scraper, so autoplac finds land on the same
model in analytics. Like the otomoto search, every Audi with the engine size and power; autoplac has
no fuel filter, so the validator rules out the petrols.
"""
import dataclasses
import os
import sys
_scrapers_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _scrapers_dir not in sys.path:
    sys.path.insert(0, _scrapers_dir)
from base_scraper import run
from otomoto.audi_sq7_4m import CONFIG as BASE, CC, MIN_HP, MAX_HP
from autoplac._common import autoplac_url


CONFIG = dataclasses.replace(
    BASE,
    source   = "autoplac",
    list_url = autoplac_url("audi", year_from=2016, year_to=2021, power_from=MIN_HP, power_to=MAX_HP,
                            cc_from=CC[0], cc_to=CC[1]),
)

if __name__ == "__main__":
    run(CONFIG)
