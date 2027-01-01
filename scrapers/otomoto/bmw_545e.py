"""BMW 545e G30 (2020–2023) — run directly to scrape.

Plug-in hybrid: 3.0 R6 petrol + electric motor, 394 HP together, xDrive. The search has no fuel filter,
because sellers file it as petrol, hybrid or diesel; is_545e keeps the M550d out (see m550d_545e.py).
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(__file__))
from base_scraper import ScraperConfig, run
from m550d_545e import is_545e
from olx._common import all_of
from otomoto.bmw_m550d import MAX_HP, MIN_HP, is_regular_bmw

CONFIG = ScraperConfig(
    make    = "BMW",
    model   = "Seria 5",
    variant = "545e",
    source  = "otomoto",
    model_id = "bmw_545e_g30",
    list_url = (
        "https://www.otomoto.pl/osobowe/bmw/seria-5"
        "?search%5Bfilter_float_year%3Afrom%5D=2020"
        "&search%5Bfilter_float_year%3Ato%5D=2024"
        "&search%5Bfilter_float_engine_capacity%3Afrom%5D=2900"
        "&search%5Bfilter_float_engine_capacity%3Ato%5D=3100"
        f"&search%5Bfilter_float_engine_power%3Afrom%5D={MIN_HP}"
        f"&search%5Bfilter_float_engine_power%3Ato%5D={MAX_HP}"
        "&page={page}"
    ),
    min_year = 2020,
    max_year = 2024,
    validator = all_of(is_545e, is_regular_bmw),
    defaults = {
        "engine_cc":    2998,
        "engine_cyl":   6,
        "fuel_type":    "hybrid",
        "transmission": "automatic",
        "drivetrain":   "AWD",
    },
)

if __name__ == "__main__":
    run(CONFIG)
