"""BMW M440i G22 / G23 / G26 (2020–) — run directly to scrape.

3.0L B58 twin-power turbo with a 48V mild hybrid, 374 HP, mostly xDrive, 8-speed automatic: Coupe
(G22), Cabrio (G23) or Gran Coupe (G26). Petrol, engine size, 350-420 HP and the year leave out
the M440d, the 430i, the F32 440i (326 HP) and the Alpina B4.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(__file__))
from base_scraper import ScraperConfig, run


# The searches let power through within 10% (base_scraper.SEARCH_POWER_TOLERANCE): an F32 440i
# (326 HP) would pass them
MIN_HP = 340


def is_m440i(detail: dict) -> bool:
    if "diesel" in (detail.get("fuel_type") or "").lower():
        return False
    return not (0 < (detail.get("power_hp") or 0) < MIN_HP)


CONFIG = ScraperConfig(
    make    = "BMW",
    model   = "Seria 4",
    variant = "M440i G22",
    source  = "otomoto",
    model_id = "m440i_g22",
    list_url = (
        "https://www.otomoto.pl/osobowe/bmw/seria-4"
        "?search%5Bfilter_enum_fuel_type%5D=petrol"
        "&search%5Bfilter_float_engine_capacity%3Afrom%5D=2900"
        "&search%5Bfilter_float_engine_capacity%3Ato%5D=3100"
        "&search%5Bfilter_float_engine_power%3Afrom%5D=350"
        "&search%5Bfilter_float_engine_power%3Ato%5D=420"
        "&search%5Bfilter_float_year%3Afrom%5D=2020"
        "&page={page}"
    ),
    min_year = 2020,
    validator = is_m440i,
    defaults = {
        "power_hp":     374,
        "engine_cc":    2998,
        "engine_cyl":   6,
        "fuel_type":    "petrol",
        "transmission": "automatic",
        "drivetrain":   "AWD",
    },
)

if __name__ == "__main__":
    run(CONFIG)
