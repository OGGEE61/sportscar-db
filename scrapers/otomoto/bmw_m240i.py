"""BMW M240i F22 / F23 and G42 (2016–) — run directly to scrape.

3.0L B58 twin-power turbo, 340 HP (F22 / F23, 2016-2021) and 374 HP (G42, 2021-), rear-wheel drive or
xDrive. Petrol, engine size, 335-420 HP and the year leave out the M235i (326 HP, N55), the 230i and the
M2 (which sellers also file under Seria 2).
"""
import re
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(__file__))
from base_scraper import ScraperConfig, run


# The searches let power through within 10% (base_scraper.SEARCH_POWER_TOLERANCE): an M235i
# (320-326 HP) would pass them
MIN_HP = 335
MAX_HP = 420
_NOT_M240I = re.compile(r"m\s?23[05]|\bm2\b")    # M235i / M230i, and the M2


def is_m240i(detail: dict) -> bool:
    if "diesel" in (detail.get("fuel_type") or "").lower():
        return False
    if _NOT_M240I.search((detail.get("title") or "").lower()):
        return False
    return not (0 < (detail.get("power_hp") or 0) < MIN_HP)


CONFIG = ScraperConfig(
    make    = "BMW",
    model   = "Seria 2",
    variant = "M240i",
    source  = "otomoto",
    model_id = "m240i",
    list_url = (
        "https://www.otomoto.pl/osobowe/bmw/seria-2"
        "?search%5Bfilter_enum_fuel_type%5D=petrol"
        "&search%5Bfilter_float_engine_capacity%3Afrom%5D=2900"
        "&search%5Bfilter_float_engine_capacity%3Ato%5D=3100"
        f"&search%5Bfilter_float_engine_power%3Afrom%5D={MIN_HP}"
        f"&search%5Bfilter_float_engine_power%3Ato%5D={MAX_HP}"
        "&search%5Bfilter_float_year%3Afrom%5D=2016"
        "&page={page}"
    ),
    min_year = 2016,
    validator = is_m240i,
    defaults = {
        "power_hp":     340,
        "engine_cc":    2998,
        "engine_cyl":   6,
        "fuel_type":    "petrol",
    },
)

if __name__ == "__main__":
    run(CONFIG)
