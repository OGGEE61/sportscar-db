"""BMW M5 F90 (2018–2024) — run directly to scrape.

4.4L S63 twin-turbo V8, 600-635 HP, M xDrive AWD, 8-speed automatic. Up to 700 HP leaves out the
727 HP hybrid G90, but only when the seller entered its power right. The first cars are from 2017,
when the F10 was still on sale, so a 2017 car only counts here with an F90 VIN.

Shares its searches with the M8 scraper; the VIN decides which of the two a car is (see
m5_f90_m8.py), so an M8 Gran Coupé listed as an M5 is saved as an M8.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(__file__))
from base_scraper import ScraperConfig, run
from m5_f90_m8 import F90_VIN, reassign_m5_m8

# Shared with the M8 scraper
M5_M8_URLS = [
    (
        "https://www.otomoto.pl/osobowe/bmw/m5"
        "?search%5Bfilter_float_year%3Afrom%5D=2017"
        "&search%5Bfilter_float_year%3Ato%5D=2024"
        "&search%5Bfilter_float_engine_power%3Afrom%5D=590"
        "&search%5Bfilter_float_engine_power%3Ato%5D=700"
        "&page={page}"
    ),
    (
        "https://www.otomoto.pl/osobowe/bmw/m8"
        "?search%5Bfilter_float_year%3Afrom%5D=2019"
        "&search%5Bfilter_float_engine_power%3Afrom%5D=590"
        "&search%5Bfilter_float_engine_power%3Ato%5D=700"
        "&page={page}"
    ),
]


def is_f90(detail: dict) -> bool:
    """A known VIN must be an F90 one: not a G90 hybrid, an M8 or a regular 5 Series."""
    vin = (detail.get("vin") or "").upper()
    if vin:
        if vin.startswith(F90_VIN):
            return True
        print(f"  [skip] Not an M5 F90: VIN {vin[:7]}...")
        return False
    if detail.get("before_reveal"):
        return True     # a 2017 car is decided once its VIN is revealed
    return (detail.get("year") or 0) >= 2018


CONFIG = ScraperConfig(
    make    = "BMW",
    model   = "M5",
    variant = "F90 M5",
    source  = "otomoto",
    model_id = "m5_f90",
    list_url = M5_M8_URLS,
    validator = is_f90,
    reassign = reassign_m5_m8("otomoto"),
    # An M8 Gran Coupé listed as an M5 often says so in its title
    title_must_not_contain = ["Gran Coupe", "Gran Coupé", "M8"],
    defaults = {
        "engine_cc":    4395,
        "engine_cyl":   8,
        "fuel_type":    "petrol",
        "transmission": "automatic",
        "drivetrain":   "AWD",
        "body_type":    "Sedan",
    },
)

if __name__ == "__main__":
    run(CONFIG)
