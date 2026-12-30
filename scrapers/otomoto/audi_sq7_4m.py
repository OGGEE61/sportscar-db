"""Audi SQ7 4M TDI (2016–2021) — run directly to scrape.

4.0L V8 TDI with an electric compressor, 435 HP, quattro, 8-speed automatic. From 2020 the SQ7 is a
4.0 TFSI petrol (507 HP): not collected here. The search is every Audi with a 3.9-4.1 litre diesel
and 400-460 HP, which needs no model slug; the A8 60 TDI and the SQ8 TDI share the engine and are
told apart by the VIN's model code (4M for the Q7 / SQ7) or, without a VIN, by the title.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(__file__))
from base_scraper import ScraperConfig, run
from olx._common import all_of, diesel_validator

MIN_HP, MAX_HP = 400, 460
CC = (3900, 4100)
AUDI_WMI = ("WAU", "WA1")


def is_sq7_vin(detail: dict) -> bool:
    """A known VIN must be an Audi's with the Q7 4M model code at positions 7-8."""
    vin = (detail.get("vin") or "").upper()
    if vin and not (vin.startswith(AUDI_WMI) and vin[6:8] == "4M"):
        print(f"  [skip] Not an SQ7 4M: VIN {vin[:8]}...")
        return False
    return True


CONFIG = ScraperConfig(
    make    = "Audi",
    model   = "SQ7",
    variant = "SQ7 4M TDI",
    source  = "otomoto",
    model_id = "sq7_4m_tdi",
    list_url = (
        "https://www.otomoto.pl/osobowe/audi"
        "?search%5Bfilter_float_year%3Afrom%5D=2016"
        "&search%5Bfilter_float_year%3Ato%5D=2021"
        "&search%5Bfilter_enum_fuel_type%5D=diesel"
        f"&search%5Bfilter_float_engine_capacity%3Afrom%5D={CC[0]}"
        f"&search%5Bfilter_float_engine_capacity%3Ato%5D={CC[1]}"
        f"&search%5Bfilter_float_engine_power%3Afrom%5D={MIN_HP}"
        f"&search%5Bfilter_float_engine_power%3Ato%5D={MAX_HP}"
        "&page={page}"
    ),
    min_year = 2016,
    max_year = 2021,
    title_must_not_contain = ["SQ8", "Q8", "A8"],
    validator = all_of(diesel_validator("sq7"), is_sq7_vin),
    defaults = {
        "power_hp":     435,
        "engine_cc":    3956,
        "engine_cyl":   8,
        "fuel_type":    "diesel",
        "transmission": "automatic",
        "drivetrain":   "AWD",
        "body_type":    "SUV",
    },
)

if __name__ == "__main__":
    run(CONFIG)
