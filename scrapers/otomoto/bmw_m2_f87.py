"""BMW M2 F87 (2016–2021) — run directly to scrape.

F87 M2: 3.0L N55 (370 HP, 2016-2018) or S55 Competition (410 HP, 2018-2021).
Pure RWD, 6-speed manual or 7-speed DCT.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(__file__))
from base_scraper import ScraperConfig, run
from olx._common import all_of, min_power_validator

# The M2 has 370 HP (N55), 410 HP (Competition) or 450 HP (CS): anything weaker is another car filed
# under M2 (a 2 Series Active Tourer, a 218i). An M2 VIN starts with WBS (BMW M GmbH); an unknown VIN passes.
MIN_HP = 300


def is_f87_vin(detail: dict) -> bool:
    vin = (detail.get("vin") or "").upper()
    if vin and not vin.startswith("WBS"):
        print(f"  [skip] Not an M2: VIN {vin[:3]}...")
        return False
    return True


CONFIG = ScraperConfig(
    make    = "BMW",
    model   = "M2",
    variant = "F87",
    source  = "otomoto",
    list_url = (
        "https://www.otomoto.pl/osobowe/bmw/m2"
        "?search%5Bfilter_float_year%3Afrom%5D=2016"
        "&search%5Bfilter_float_year%3Ato%5D=2021"
        f"&search%5Bfilter_float_engine_power%3Afrom%5D={MIN_HP}"
        "&page={page}"
    ),
    title_must_contain = "M2",
    validator = all_of(is_f87_vin, min_power_validator(MIN_HP, "m2-f87")),
    defaults = {
        "power_hp":     370,
        "engine_cc":    2979,
        "engine_cyl":   6,
        "fuel_type":    "petrol",
        "drivetrain":   "RWD",
        "body_type":    "Coupe",
    },
)

if __name__ == "__main__":
    run(CONFIG)
