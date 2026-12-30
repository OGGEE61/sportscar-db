"""BMW M8 F91 / F92 / F93 (2019–) — run directly to scrape.

4.4L S63 twin-turbo V8, 600-625 HP, M xDrive AWD, 8-speed automatic: Convertible (F91), Coupé (F92)
and Gran Coupé (F93). Shares its searches with the M5 F90 scraper; the VIN decides which of the two
a car is (see m5_f90_m8.py), because sellers list the Gran Coupé under M5. An Alpina B8 (WBA VIN)
listed as M8 is left to the Alpina scraper.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(__file__))
from base_scraper import ScraperConfig, run
from m5_f90_m8 import M8_VIN, reassign_m5_m8
from otomoto.bmw_m5_f90 import M5_M8_URLS


def is_m8(detail: dict) -> bool:
    """A known VIN must be an M8 one. Without a VIN only an ad that calls itself an M8 counts:
    the shared M5 search is mostly M5s.
    """
    vin = (detail.get("vin") or "").upper()
    if vin:
        if vin.startswith(M8_VIN):
            return True
        print(f"  [skip] Not an M8: VIN {vin[:5]}...")
        return False
    if detail.get("before_reveal"):
        return True     # decided once the VIN is revealed
    return "m8" in (detail.get("title") or "").lower().replace(" ", "")


CONFIG = ScraperConfig(
    make    = "BMW",
    model   = "M8",
    variant = "F9x M8",
    source  = "otomoto",
    model_id = "m8_f9x",
    list_url = M5_M8_URLS,
    min_year = 2019,
    validator = is_m8,
    reassign = reassign_m5_m8("otomoto"),
    title_must_not_contain = ["Alpina"],
    defaults = {
        "engine_cc":    4395,
        "engine_cyl":   8,
        "fuel_type":    "petrol",
        "transmission": "automatic",
        "drivetrain":   "AWD",
    },
)

if __name__ == "__main__":
    run(CONFIG)
