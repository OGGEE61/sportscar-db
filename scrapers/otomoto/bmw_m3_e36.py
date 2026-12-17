"""BMW M3 E36 (1992–1999) — run directly to scrape.

3.0 / 3.2L straight-six (S50 / S50B32), 286-321 HP in Europe, 240 HP in the US, rear-wheel drive,
coupe, sedan and convertible. The years leave out the E30 M3 and the E46; a stated power under 230 HP
rules out the plain 3-Series that otomoto files under M3.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(__file__))
from base_scraper import ScraperConfig, run


MIN_HP = 230     # the US-spec M3 has 240 HP


def is_m3_e36(detail: dict) -> bool:
    return not (0 < (detail.get("power_hp") or 0) < MIN_HP)


CONFIG = ScraperConfig(
    make    = "BMW",
    model   = "M3",
    variant = "E36 M3",
    source  = "otomoto",
    model_id = "bmw_m3_e36",
    list_url = (
        "https://www.otomoto.pl/osobowe/bmw/m3"
        "?search%5Bfilter_float_year%3Afrom%5D=1992"
        "&search%5Bfilter_float_year%3Ato%5D=1999"
        "&page={page}"
    ),
    min_year = 1992,
    max_year = 1999,
    validator = is_m3_e36,
    defaults = {
        "engine_cyl":   6,
        "fuel_type":    "petrol",
        "drivetrain":   "RWD",
    },
)

if __name__ == "__main__":
    run(CONFIG)
