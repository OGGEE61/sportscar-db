"""Mercedes-Benz 190 W201 16-valve: the Cosworth cars (1984–1993) — run directly to scrape.

Wanted: the 190 E 2.3-16 (185 HP), the 190 E 2.5-16 (195-204 HP) and its two homologation specials, the
2.5-16 Evolution I (1989) and Evolution II (1990, 235 HP). All have the Cosworth-built 16-valve four
(2299 / 2463 cm3). Left out: the other 190s: the 8-valve 2.3 (136 HP) shares the 2.3-16's engine size
but not its power, so 160 HP and more separates them.

Otomoto files the car as the model "W201 (190)". An unknown power passes only with a Cosworth / 16V /
Evo marker in the title.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(__file__))
from base_scraper import ScraperConfig, run
from validation import is_other_mercedes_chassis

MIN_HP = 160                 # 2.3-16: 185 HP; the 8-valve 2.3 has 136 HP (the 2.6, 166 HP, is out by engine size)
CC_RANGE = (2250, 2550)      # 2299 (2.3-16) and 2463 (2.5-16, Evo I / II) cm3
_MARKERS = ("cosworth", "evo", "16v", "16 v", "16-v", "2.3-16", "2.3 16", "2.5-16", "2.5 16")


def is_wanted_190_16v(detail: dict) -> bool:
    """A W201 by VIN (when it has one) with the 16-valve engine: by power, else by a marker in the title."""
    if is_other_mercedes_chassis(detail.get("vin"), "201"):
        return False
    if "diesel" in (detail.get("fuel_type") or "").lower():
        return False
    cc = detail.get("engine_cc") or 0
    if cc and not CC_RANGE[0] <= cc <= CC_RANGE[1]:
        print(f"  [reject-190] {cc} cm3: only the 2.3-16 and 2.5-16 are wanted.")
        return False
    hp = detail.get("power_hp") or 0
    if hp:
        if hp < MIN_HP:
            print(f"  [reject-190] {hp} HP: the 16-valve has {MIN_HP} or more.")
        return hp >= MIN_HP
    title = (detail.get("title") or "").lower()
    if any(marker in title for marker in _MARKERS):
        return True
    print("  [reject-190] no power stated and no Cosworth / 16V in the title.")
    return False


CONFIG = ScraperConfig(
    make    = "Mercedes-Benz",
    model   = "190",
    variant = "W201 Cosworth",
    source  = "otomoto",
    model_id = "w201_cosworth",
    list_url = (
        "https://www.otomoto.pl/osobowe/mercedes-benz/w201-190"
        f"?search%5Bfilter_float_engine_capacity%3Afrom%5D={CC_RANGE[0]}"
        f"&search%5Bfilter_float_engine_capacity%3Ato%5D={CC_RANGE[1]}"
        f"&search%5Bfilter_float_engine_power%3Afrom%5D={MIN_HP}"
        "&page={page}"
    ),
    min_year = 1984,
    max_year = 1994,
    validator = is_wanted_190_16v,
    defaults = {
        "engine_cyl":   4,
        "fuel_type":    "petrol",
        "drivetrain":   "RWD",
        "body_type":    "Sedan",
    },
)

if __name__ == "__main__":
    run(CONFIG)
