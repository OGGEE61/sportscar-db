"""BMW M550d F10 / F11 and G30 / G31 (2012–) (autoplac.pl) — run directly to scrape.

Same make/model/variant, specs and checks as the otomoto scraper, so autoplac finds land on the same
model in analytics. autoplac has no fuel filter here: the validator rules out the petrols, and a 545e is saved
as one (see m550d_545e.py).
"""
import dataclasses
import os
import sys
_scrapers_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _scrapers_dir not in sys.path:
    sys.path.insert(0, _scrapers_dir)
from base_scraper import run
from otomoto.bmw_m550d import CONFIG as BASE, MIN_HP, MAX_HP
from autoplac._common import autoplac_url
from m550d_545e import reassign_545e


CONFIG = dataclasses.replace(
    BASE,
    source   = "autoplac",
    list_url = autoplac_url("bmw", "seria-5", year_from=2012, power_from=MIN_HP, power_to=MAX_HP, cc_from=2900, cc_to=3100),
    reassign = reassign_545e,
)

if __name__ == "__main__":
    run(CONFIG)
