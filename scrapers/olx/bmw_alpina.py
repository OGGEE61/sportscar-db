"""BMW Alpina (OLX) — run directly to scrape.

Hits OLX's BMW Alpina query. Same rules as scrapers/otomoto/bmw_alpina.py (every Alpina except the
large luxury ones and the 2.0 diesel, the VIN counted as for any other car), plus a check that the
title speaks of a car and not of Alpina wheels or parts.
"""
import sys, os
_scrapers_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _scrapers_dir not in sys.path:
    sys.path.insert(0, _scrapers_dir)
from base_scraper import ScraperConfig, run
from otomoto.bmw_alpina import alpina_validator


CONFIG = ScraperConfig(
    make    = "Alpina",
    model   = "BMW",
    variant = "Alpina",
    source  = "olx",
    list_url = (
        "https://www.olx.pl/motoryzacja/samochody/q-bmw-alpina/"
        "?search[filter_float_price:from]=25000"
        "&page={page}"
    ),
    title_must_contain = "alpina",
    title_must_not_contain = ["B7", "XB7", "XD7"],
    validator = alpina_validator(check_accessories=True),
    defaults = {
        "make": "Alpina",
    },
)

if __name__ == "__main__":
    run(CONFIG)
