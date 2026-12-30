"""Mercedes-AMG E63 W213 (2016–2023) — run directly to scrape.

4.0L V8 biturbo M177, 571 HP (E63) / 612 HP (E63 S), 4MATIC+ AWD, 9-speed MCT; sedan (W213) and
estate (S213). 3.9-4.1 litres and 550+ HP leave out the E43 / E53 (3.0, 401-457 HP) and the W212 E63
(5.5 V8); the VIN's chassis code (213) the rest. The E-Class after it (W214) has no E63.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(__file__))
from base_scraper import ScraperConfig, run
from validation import is_other_mercedes_chassis

MIN_HP = 550
CC = (3900, 4100)


def is_w213(detail: dict) -> bool:
    if is_other_mercedes_chassis(detail.get("vin"), "213"):
        print(f"  [skip] Not a W213: VIN {(detail.get('vin') or '')[:6]}...")
        return False
    return True


CONFIG = ScraperConfig(
    make    = "Mercedes-Benz",
    model   = "Klasa E",
    variant = "W213 E63 AMG",
    source  = "otomoto",
    model_id = "e63_w213",
    list_url = (
        "https://www.otomoto.pl/osobowe/mercedes-benz/e-klasa/od-2016"
        f"?search%5Bfilter_float_engine_capacity%3Afrom%5D={CC[0]}"
        f"&search%5Bfilter_float_engine_capacity%3Ato%5D={CC[1]}"
        f"&search%5Bfilter_float_engine_power%3Afrom%5D={MIN_HP}"
        "&page={page}"
    ),
    min_year = 2016,
    validator = is_w213,
    defaults = {
        "engine_cc":    3982,
        "engine_cyl":   8,
        "fuel_type":    "petrol",
        "transmission": "automatic",
        "drivetrain":   "AWD",
    },
)

if __name__ == "__main__":
    run(CONFIG)
