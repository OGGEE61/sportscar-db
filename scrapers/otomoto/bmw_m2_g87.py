"""BMW M2 G87 (2022–) — run directly to scrape.

G87 M2: 3.0L S58 twin-turbo inline-6, 460 HP, RWD.
6-speed manual or 8-speed torque-converter auto.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(__file__))
from base_scraper import ScraperConfig, run
from olx._common import all_of, min_power_validator

# M2 G87 VINs: WBS (BMW M GmbH) or 3MF (built in San Luis Potosí, Mexico). A WBA VIN is a
# regular 2 Series (an M240i listed as an M2). An unknown VIN is let through.
G87_VIN = ("WBS", "3MF")
MIN_HP = 400    # the G87 has 460 HP (Competition 2023-: 530 HP in the CS)


def is_g87(detail: dict) -> bool:
    vin = (detail.get("vin") or "").upper()
    if vin and not vin.startswith(G87_VIN):
        print(f"  [skip] Not an M2: VIN {vin[:3]}...")
        return False
    return True


CONFIG = ScraperConfig(
    make    = "BMW",
    model   = "M2",
    variant = "G87",
    source  = "otomoto",
    list_url = (
        "https://www.otomoto.pl/osobowe/bmw/m2"
        "?search%5Bfilter_float_year%3Afrom%5D=2022"
        "&page={page}"
    ),
    title_must_contain = "M2",
    validator = all_of(is_g87, min_power_validator(MIN_HP, "m2-g87")),
    defaults = {
        "power_hp":     460,
        "engine_cc":    2993,
        "engine_cyl":   6,
        "fuel_type":    "petrol",
        "drivetrain":   "RWD",
        "body_type":    "Coupe",
    },
)

if __name__ == "__main__":
    run(CONFIG)
