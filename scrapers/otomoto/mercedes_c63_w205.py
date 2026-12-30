"""Mercedes-AMG C63 W205 (2014–2021) — run directly to scrape.

4.0L V8 biturbo M177, 476 HP (C63) / 510 HP (C63 S), RWD, 7- or 9-speed MCT; sedan (W205), estate
(S205), coupé (C205) and convertible (A205). 3.9-4.1 litres and 450+ HP leave out the C43 (3.0 V6),
the W204 C63 (6.2 V8) and the W206 C63 (2.0 hybrid); the VIN's chassis code (205) the rest.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(__file__))
from base_scraper import ScraperConfig, run
from validation import is_other_mercedes_chassis

MIN_HP = 450
CC = (3900, 4100)


def is_w205(detail: dict) -> bool:
    if is_other_mercedes_chassis(detail.get("vin"), "205"):
        print(f"  [skip] Not a W205: VIN {(detail.get('vin') or '')[:6]}...")
        return False
    return True


CONFIG = ScraperConfig(
    make    = "Mercedes-Benz",
    model   = "Klasa C",
    variant = "W205 C63 AMG",
    source  = "otomoto",
    model_id = "c63_w205",
    list_url = (
        "https://www.otomoto.pl/osobowe/mercedes-benz/c-klasa/od-2014"
        f"?search%5Bfilter_float_engine_capacity%3Afrom%5D={CC[0]}"
        f"&search%5Bfilter_float_engine_capacity%3Ato%5D={CC[1]}"
        f"&search%5Bfilter_float_engine_power%3Afrom%5D={MIN_HP}"
        "&search%5Bfilter_float_year%3Ato%5D=2021"
        "&page={page}"
    ),
    min_year = 2014,
    max_year = 2021,
    title_must_contain = "C 63",
    validator = is_w205,
    defaults = {
        "engine_cc":    3982,
        "engine_cyl":   8,
        "fuel_type":    "petrol",
        "transmission": "automatic",
        "drivetrain":   "RWD",
    },
)

if __name__ == "__main__":
    run(CONFIG)
