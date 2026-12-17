"""BMW M5 E34 (1988–1995) — run directly to scrape.

3.6L (S38B36, 315 HP) and 3.8L (S38B38, 340 HP) straight-six, 5- or 6-speed manual, rear-wheel drive,
sedan and Touring. The years leave out the later E39; a stated power under 290 HP rules out the E28 M5
(286 HP, built to 1988) and the plain 5-Series that otomoto files under M5.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(__file__))
from base_scraper import ScraperConfig, run


MIN_HP = 290     # the E34 M5: 315 HP (3.6), 340 HP (3.8), 310 HP in the US


def is_m5_e34(detail: dict) -> bool:
    return not (0 < (detail.get("power_hp") or 0) < MIN_HP)


CONFIG = ScraperConfig(
    make    = "BMW",
    model   = "M5",
    variant = "E34 M5",
    source  = "otomoto",
    model_id = "bmw_m5_e34",
    list_url = (
        "https://www.otomoto.pl/osobowe/bmw/m5"
        "?search%5Bfilter_float_year%3Afrom%5D=1988"
        "&search%5Bfilter_float_year%3Ato%5D=1995"
        "&page={page}"
    ),
    min_year = 1988,
    max_year = 1995,
    validator = is_m5_e34,
    defaults = {
        "engine_cyl":   6,
        "fuel_type":    "petrol",
        "transmission": "manual",
        "drivetrain":   "RWD",
    },
)

if __name__ == "__main__":
    run(CONFIG)
