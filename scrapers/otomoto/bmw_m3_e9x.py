"""BMW M3 E90 / E92 / E93 (2007–2013) — run directly to scrape.

4.0L S65 V8, 420 HP (GTS and CRT 450 HP), RWD, 6-speed manual or 7-speed DCT; sedan (E90), coupé
(E92) and convertible (E93). 400-470 HP leaves out the 335i and the 343 HP E46 M3. The last cars were
registered in 2014, the F80's first year: the engine size (3999 cm3 against the F80's 2979) and the
VIN tell them apart.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(__file__))
from base_scraper import ScraperConfig, run
from olx._common import all_of

MIN_HP = 400
MAX_HP = 470
# The other M GmbH cars sold as M3: E46 (WBSBL, WBSBR), F80 (WBS8M, WBS3C), M4 F82/F83 (WBS3R, WBS4Y)
OTHER_M3_VIN = ("WBSBL", "WBSBR", "WBS8M", "WBS3C", "WBS3R", "WBS4Y")


def is_e9x_vin(detail: dict) -> bool:
    """A known VIN must be an M GmbH one (WBS) of no other M3: a WBA is a regular 3 Series."""
    vin = (detail.get("vin") or "").upper()
    if vin and (not vin.startswith("WBS") or vin.startswith(OTHER_M3_VIN)):
        print(f"  [skip] Not an M3 E9x: VIN {vin[:5]}...")
        return False
    return True


def not_six_cylinder(detail: dict) -> bool:
    """A stated 2.9-3.3 litres is the F80's 3.0 or the E46's 3.2. Other values pass (typos)."""
    cc = detail.get("engine_cc") or 0
    if 2900 <= cc <= 3300:
        print(f"  [reject-m3-e9x] {cc} cm3 is a six-cylinder M3 -- not an E9x.")
        return False
    return True


CONFIG = ScraperConfig(
    make    = "BMW",
    model   = "M3",
    variant = "E9x M3",
    source  = "otomoto",
    model_id = "bmw_m3_e9x",
    list_url = (
        "https://www.otomoto.pl/osobowe/bmw/m3"
        "?search%5Bfilter_float_year%3Afrom%5D=2007"
        "&search%5Bfilter_float_year%3Ato%5D=2014"
        f"&search%5Bfilter_float_engine_power%3Afrom%5D={MIN_HP}"
        f"&search%5Bfilter_float_engine_power%3Ato%5D={MAX_HP}"
        "&page={page}"
    ),
    min_year = 2007,
    max_year = 2014,
    validator = all_of(is_e9x_vin, not_six_cylinder),
    defaults = {
        "power_hp":     420,
        "engine_cc":    3999,
        "engine_cyl":   8,
        "fuel_type":    "petrol",
        "drivetrain":   "RWD",
    },
)

if __name__ == "__main__":
    run(CONFIG)
