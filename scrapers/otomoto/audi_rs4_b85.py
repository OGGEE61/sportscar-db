"""Audi RS4 B8 / B8.5 (2012–2015) — run directly to scrape.

B8/B8.5 RS4: 4.2 V8 FSI naturally aspirated, 450 HP, AWD, automatic.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(__file__))
from base_scraper import ScraperConfig, run

CONFIG = ScraperConfig(
    make    = "Audi",
    model   = "RS4",
    variant = "B8.5 Avant",
    source  = "otomoto",
    list_url = "https://www.otomoto.pl/osobowe/audi/rs4-avant?search%5Bfilter_float_year%3Afrom%5D=2013&search%5Bfilter_float_year%3Ato%5D=2015&search%5Bfilter_float_engine_power%3Afrom%5D=400&page={page}",
    min_year=2013,
    max_year=2015,
    defaults = {
        "power_hp":     450,
        "engine_cc":    4163,
        "engine_cyl":   8,
        "fuel_type":    "petrol",
        "transmission": "automatic",
        "drivetrain":   "AWD",
        "body_type":    "Kombi",
    },
)

if __name__ == "__main__":
    run(CONFIG)
