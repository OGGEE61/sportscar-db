"""BMW M5 E60 / E61 (2005–2010) — run directly to scrape.

5.0L S85 V10, 507 HP, RWD, 7-speed SMG (US cars also a 6-speed manual); sedan (E60) and Touring
(E61). 480+ HP leaves out the 367 HP 550i and the 400 HP E39 M5 filed as M5; the years leave out the
F10. Production started late in 2004, so the search starts there.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(__file__))
from base_scraper import ScraperConfig, run
from m5_f90_m8 import F90_VIN, M8_VIN

MIN_HP = 480
# The other M GmbH cars sold as M5: E39 (WBSDE), F10 (WBSFV, WBSFK), F90 and M8
OTHER_M5_VIN = ("WBSDE", "WBSFV", "WBSFK") + F90_VIN + M8_VIN


def is_e60(detail: dict) -> bool:
    """A known VIN must be an M GmbH one (WBS) of no other M5: a WBA is a regular 5 Series."""
    vin = (detail.get("vin") or "").upper()
    if vin and (not vin.startswith("WBS") or vin.startswith(OTHER_M5_VIN)):
        print(f"  [skip] Not an M5 E60: VIN {vin[:5]}...")
        return False
    return True


CONFIG = ScraperConfig(
    make    = "BMW",
    model   = "M5",
    variant = "E60 M5",
    source  = "otomoto",
    model_id = "bmw_m5_e60",
    list_url = (
        "https://www.otomoto.pl/osobowe/bmw/m5"
        "?search%5Bfilter_float_year%3Afrom%5D=2004"
        "&search%5Bfilter_float_year%3Ato%5D=2010"
        f"&search%5Bfilter_float_engine_power%3Afrom%5D={MIN_HP}"
        "&page={page}"
    ),
    min_year = 2004,
    max_year = 2010,
    validator = is_e60,
    defaults = {
        "power_hp":     507,
        "engine_cc":    4999,
        "engine_cyl":   10,
        "fuel_type":    "petrol",
        "drivetrain":   "RWD",
        "body_type":    "Sedan",
    },
)

if __name__ == "__main__":
    run(CONFIG)
