"""BMW M550d F10 / F11 and G30 / G31 (2012–) — run directly to scrape.

3.0L six-cylinder diesel: N57S tri-turbo, 381 HP (F10 / F11, 2012-2017), and B57S quad-turbo,
400 HP (G30 / G31, 2017-); xDrive AWD, 8-speed automatic; sedan and Touring. 370-420 HP leaves out
the 535d / 540d (313-340 HP); the diesel filter the M550i. The hybrid 545e has its own scraper.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(__file__))
from base_scraper import ScraperConfig, run
from m550d_545e import not_545e
from olx._common import all_of, diesel_validator

MIN_HP, MAX_HP = 370, 420


def is_regular_bmw(detail: dict) -> bool:
    """A known VIN must be a regular BMW one (WBA): a WBS is an M5."""
    vin = (detail.get("vin") or "").upper()
    if vin and not vin.startswith("WBA"):
        print(f"  [skip] Not an M550d: VIN {vin[:3]}...")
        return False
    return True


CONFIG = ScraperConfig(
    make    = "BMW",
    model   = "Seria 5",
    variant = "M550d",
    source  = "otomoto",
    model_id = "m550d",
    list_url = (
        "https://www.otomoto.pl/osobowe/bmw/seria-5"
        "?search%5Bfilter_float_year%3Afrom%5D=2012"
        "&search%5Bfilter_enum_fuel_type%5D=diesel"
        "&search%5Bfilter_float_engine_capacity%3Afrom%5D=2900"
        "&search%5Bfilter_float_engine_capacity%3Ato%5D=3100"
        f"&search%5Bfilter_float_engine_power%3Afrom%5D={MIN_HP}"
        f"&search%5Bfilter_float_engine_power%3Ato%5D={MAX_HP}"
        "&page={page}"
    ),
    min_year = 2012,
    validator = all_of(diesel_validator("m550d"), not_545e, is_regular_bmw),
    defaults = {
        "engine_cc":    2993,
        "engine_cyl":   6,
        "fuel_type":    "diesel",
        "transmission": "automatic",
        "drivetrain":   "AWD",
    },
)

if __name__ == "__main__":
    run(CONFIG)
