"""BMW M140i F20 / F21 (2016–2019) — run directly to scrape.

3.0L B58 twin-power turbo, 340 HP, rear-wheel drive or xDrive, 6-speed manual or 8-speed automatic,
5- or 3-door hatchback. Petrol, engine size, 330-370 HP and the year leave out the M135i (320-326
HP, N55) and the 135i E82 (scrapers/otomoto/bmw_135i_e82.py).
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(__file__))
from base_scraper import ScraperConfig, run


# The searches let power through within 10% (base_scraper.SEARCH_POWER_TOLERANCE): an M135i
# (320-326 HP) would pass them
MIN_HP = 335


def is_m140i(detail: dict) -> bool:
    if "diesel" in (detail.get("fuel_type") or "").lower():
        return False
    if "m135" in (detail.get("title") or "").lower().replace(" ", ""):
        return False
    return not (0 < (detail.get("power_hp") or 0) < MIN_HP)


CONFIG = ScraperConfig(
    make    = "BMW",
    model   = "Seria 1",
    variant = "M140i F20",
    source  = "otomoto",
    model_id = "m140i_f20",
    list_url = (
        "https://www.otomoto.pl/osobowe/bmw/seria-1"
        "?search%5Bfilter_enum_fuel_type%5D=petrol"
        "&search%5Bfilter_float_engine_capacity%3Afrom%5D=2900"
        "&search%5Bfilter_float_engine_capacity%3Ato%5D=3100"
        "&search%5Bfilter_float_engine_power%3Afrom%5D=330"
        "&search%5Bfilter_float_engine_power%3Ato%5D=370"
        "&search%5Bfilter_float_year%3Afrom%5D=2016"
        "&search%5Bfilter_float_year%3Ato%5D=2020"
        "&page={page}"
    ),
    min_year = 2016,
    validator = is_m140i,
    defaults = {
        "power_hp":     340,
        "engine_cc":    2998,
        "engine_cyl":   6,
        "fuel_type":    "petrol",
        "body_type":    "Hatchback",
    },
)

if __name__ == "__main__":
    run(CONFIG)
