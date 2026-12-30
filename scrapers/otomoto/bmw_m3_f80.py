"""BMW M3 F80 (2014–2020) — run directly to scrape.

F80 = M3 sedan (S55 3.0 biturbo engine, 425/431 HP). The last E92 M3s (4.0 V8, 420 HP) were
registered in 2014 too, so a stated engine size of another M3 rules a car out.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(__file__))
from base_scraper import ScraperConfig, run
from olx._common import all_of, min_power_validator

MIN_HP = 400    # a weaker car filed under this model is not one


def not_e9x_engine(detail: dict) -> bool:
    """A stated 4.0 (3800-4200 cm3) is an E9x M3. Other values pass: sellers mistype (29793)."""
    cc = detail.get("engine_cc") or 0
    if 3800 <= cc <= 4200:
        print(f"  [reject-m3-f80] {cc} cm3 is the E9x M3's 4.0 V8 -- not an F80.")
        return False
    return True

CONFIG = ScraperConfig(
    make    = "BMW",
    model   = "M3",
    variant = "F80",
    source  = "otomoto",
    list_url = (
        "https://www.otomoto.pl/osobowe/bmw/m3"
        "?search%5Bfilter_float_year%3Afrom%5D=2014"
        "&search%5Bfilter_float_year%3Ato%5D=2020"
        "&page={page}"
    ),
    min_year = 2014,
    max_year = 2020,
    validator = all_of(min_power_validator(MIN_HP, "m3-f80"), not_e9x_engine),
    defaults = {
        "power_hp":     431,
        "engine_cc":    2979,
        "engine_cyl":   6,
        "fuel_type":    "petrol",
        "drivetrain":   "RWD",
        "body_type":    "Sedan",
    },
)

if __name__ == "__main__":
    run(CONFIG)
