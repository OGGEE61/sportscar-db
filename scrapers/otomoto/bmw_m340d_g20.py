"""BMW M340d G20 / G21 (2020–) — run directly to scrape.

3.0L B57 six-cylinder diesel with mild hybrid, 340 HP, xDrive AWD, 8-speed automatic; sedan (G20)
and Touring (G21). 330-360 HP leaves out the 330d (286-298 HP); the diesel filter the 374 HP M340i.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(__file__))
from base_scraper import ScraperConfig, run
from olx._common import all_of, diesel_validator

MIN_HP, MAX_HP = 330, 360
# Regular BMW: Munich (WBA) or San Luis Potosí (3MW). A WBS would be an M3.
G20_WMI = ("WBA", "3MW")


def is_regular_bmw(detail: dict) -> bool:
    vin = (detail.get("vin") or "").upper()
    if vin and not vin.startswith(G20_WMI):
        print(f"  [skip] Not an M340d: VIN {vin[:3]}...")
        return False
    return True


CONFIG = ScraperConfig(
    make    = "BMW",
    model   = "Seria 3",
    variant = "M340d G20",
    source  = "otomoto",
    model_id = "m340d_g20",
    list_url = (
        "https://www.otomoto.pl/osobowe/bmw/seria-3"
        "?search%5Bfilter_enum_generation%5D=gen-g20-2019"
        "&search%5Bfilter_enum_fuel_type%5D=diesel"
        "&search%5Bfilter_float_engine_capacity%3Afrom%5D=2900"
        "&search%5Bfilter_float_engine_capacity%3Ato%5D=3100"
        f"&search%5Bfilter_float_engine_power%3Afrom%5D={MIN_HP}"
        f"&search%5Bfilter_float_engine_power%3Ato%5D={MAX_HP}"
        "&page={page}"
    ),
    min_year = 2020,
    validator = all_of(diesel_validator("m340d"), is_regular_bmw),
    defaults = {
        "power_hp":     340,
        "engine_cc":    2993,
        "engine_cyl":   6,
        "fuel_type":    "diesel",
        "transmission": "automatic",
        "drivetrain":   "AWD",
    },
)

if __name__ == "__main__":
    run(CONFIG)
