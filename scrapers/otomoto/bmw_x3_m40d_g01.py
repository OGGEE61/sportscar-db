"""BMW X3 M40d G01 (2018–2024) — run directly to scrape.

3.0L B57 six-cylinder diesel, 326 HP (340 HP from the 2021 facelift), xDrive AWD, 8-speed
automatic. 320-360 HP leaves out the 30d (265-286 HP); the diesel filter the M40i. The X3 after it
(G45, 2024-) has no M40d.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(__file__))
from base_scraper import ScraperConfig, run
from olx._common import all_of, diesel_validator
from x3_g01 import REGULAR_WMI, is_x3_g45

MIN_HP, MAX_HP = 320, 360


def is_m40d_g01(detail: dict) -> bool:
    """A known VIN must be a regular BMW one (WBA, 5UX) of a G01: a WBS is an X3 M."""
    vin = (detail.get("vin") or "").upper()
    if vin and (not vin.startswith(REGULAR_WMI) or is_x3_g45(detail)):
        print(f"  [skip] Not an X3 M40d G01: VIN {vin[:7]}...")
        return False
    return True


CONFIG = ScraperConfig(
    make    = "BMW",
    model   = "X3",
    variant = "M40d G01",
    source  = "otomoto",
    model_id = "x3_m40d_g01",
    list_url = (
        "https://www.otomoto.pl/osobowe/bmw/x3"
        "?search%5Bfilter_float_year%3Afrom%5D=2018"
        "&search%5Bfilter_float_year%3Ato%5D=2024"
        "&search%5Bfilter_enum_fuel_type%5D=diesel"
        "&search%5Bfilter_float_engine_capacity%3Afrom%5D=2900"
        "&search%5Bfilter_float_engine_capacity%3Ato%5D=3100"
        f"&search%5Bfilter_float_engine_power%3Afrom%5D={MIN_HP}"
        f"&search%5Bfilter_float_engine_power%3Ato%5D={MAX_HP}"
        "&page={page}"
    ),
    min_year = 2018,
    max_year = 2024,
    validator = all_of(diesel_validator("x3-m40d"), is_m40d_g01),
    defaults = {
        "engine_cc":    2993,
        "engine_cyl":   6,
        "fuel_type":    "diesel",
        "transmission": "automatic",
        "drivetrain":   "AWD",
        "body_type":    "SUV",
    },
)

if __name__ == "__main__":
    run(CONFIG)
