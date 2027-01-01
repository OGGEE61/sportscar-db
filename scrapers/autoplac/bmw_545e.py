"""BMW 545e G30 (2020–2023) (autoplac.pl) — run directly to scrape.

Same make/model/variant, specs and checks as the otomoto scraper. Shares its search with the M550d
scraper, where the first ones turned up (see m550d_545e.py).
"""
import dataclasses
import os
import sys
_scrapers_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _scrapers_dir not in sys.path:
    sys.path.insert(0, _scrapers_dir)
from base_scraper import run
from autoplac.bmw_m550d import CONFIG as M550D
from m550d_545e import reassign_545e
from otomoto.bmw_545e import CONFIG as BASE


CONFIG = dataclasses.replace(BASE, source="autoplac", list_url=M550D.list_url, reassign=reassign_545e)

if __name__ == "__main__":
    run(CONFIG)
