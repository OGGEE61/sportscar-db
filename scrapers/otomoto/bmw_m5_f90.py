"""BMW M5 F90 (2018–2024) — run directly to scrape.

4.4L S63 twin-turbo V8, 600-635 HP, M xDrive AWD, 8-speed automatic. Up to 700 HP leaves out the
727 HP hybrid G90, but only when the seller entered its power right. The first cars are from 2017,
when the F10 was still on sale, so a 2017 car only counts here with an F90 VIN.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(__file__))
from base_scraper import ScraperConfig, run

# M5 F90 VINs, by the first seven characters seen in the ads: WBSJF0C / WBSJF01 / WBSJF10
# (2017-2020), WBS81CH / WBS83CH (2020 facelift), WBS71CH / WBS73CH (M5 CS). A known VIN outside
# this list is not an F90: the hybrid M5 G90 (WBS81FK, 2024-) shares the WBS81 start, the M8
# (WBSGV, WBSAE, WBSDZ) has the same engine and power, and sellers list the M8 Gran Coupé and the
# M550i (WBA) under M5. A 2024 G90 with its power entered as 600 HP passed the old check.
F90_VIN = ("WBSJF0C", "WBSJF01", "WBSJF10", "WBS81CH", "WBS83CH", "WBS71CH", "WBS73CH")


def is_f90(detail: dict) -> bool:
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
    list_url = (
        "https://www.otomoto.pl/osobowe/bmw/m5"
        "?search%5Bfilter_float_year%3Afrom%5D=2017"
        "&search%5Bfilter_float_year%3Ato%5D=2024"
        "&search%5Bfilter_float_engine_power%3Afrom%5D=590"
        "&search%5Bfilter_float_engine_power%3Ato%5D=700"
        "&page={page}"
    ),
    validator = is_f90,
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
