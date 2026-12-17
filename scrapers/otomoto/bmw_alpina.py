"""BMW Alpina — run directly to scrape.

Hits otomoto's Alpina category and collects every Alpina except the large luxury ones (B7, XB7, XD7)
and the 2.0 diesel. The VIN counts as for any other car (see alpina_validator).
"""
import re
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(__file__))
from base_scraper import ScraperConfig, run

# Left out on purpose: the large luxury Alpinas and the 2.0 diesel
BARGES = ["b7", "xb7", "xd7", "alpina 7", "seria 7", "serii 7", "740", "750", "760"]
# A BMW whose ad only mentions Alpina parts (a text search finds those too)
ACCESSORY_WORDS = ["felg", "kół", "kola", "koła", "wheels", "zderzak", "spoiler", "dokładk", "dokladk",
                   "listw", "naklejk", "emblemat", "tarcz", "obręcz"]
_XB = re.compile(r"\bxb\b")    # the US name of the XB7


def alpina_validator(*, check_accessories: bool):
    """Every Alpina except the large ones (B7, XB7, XD7) and the 2.0 diesel.

    The VIN is treated as for every other car: a missing, odd or BMW VIN does not turn an Alpina away
    (older and US Alpinas carry BMW VINs, and many ads give none). A WAP VIN settles that the car is an
    Alpina. Searches that read the whole site (OLX, autoplac) also return BMWs that only mention Alpina
    parts: `check_accessories` drops a title that speaks of wheels, bumpers and the like, unless the VIN
    is an Alpina's. What gets through goes to /review.
    """
    def validate(detail: dict) -> bool:
        vin = (detail.get("vin") or "").strip().upper()
        title = (detail.get("title") or "").lower()
        for barge in BARGES:
            if barge in title:
                print(f"  [reject-alpina] Wykluczony model luksusowy ('{barge}') — odrzucono.")
                return False
        if _XB.search(title):
            print("  [reject-alpina] Wykluczony model luksusowy (XB7) — odrzucono.")
            return False

        # Exclude 2.0 diesel (e.g. early D3 2.0d / Bi-Turbo 4-cyl, 200-214 HP)
        fuel = (detail.get("fuel_type") or "").lower()
        engine_cc = detail.get("engine_cc") or 0
        power_hp = detail.get("power_hp") or 0
        desc = (detail.get("raw_description") or "").lower()
        is_diesel = "diesel" in fuel or "diesel" in desc or "2.0d" in title or "2.0 d" in title or "2.0d" in desc
        if is_diesel and ((0 < engine_cc <= 2200) or (0 < power_hp <= 230) or "2.0d" in title or "2.0d" in desc):
            print(f"  [reject-alpina] 2.0 Diesel wykluczony ({power_hp} KM, {engine_cc} cc) — odrzucono.")
            return False

        if check_accessories and not vin.startswith("WAP"):
            word = next((w for w in ACCESSORY_WORDS if w in title), None)
            if word:
                print(f"  [reject-alpina] Tytuł mówi o częściach Alpiny ('{word}'), nie o aucie — odrzucono.")
                return False
        return True
    return validate


CONFIG = ScraperConfig(
    make    = "Alpina",
    model   = "BMW",
    variant = "Alpina",
    source  = "otomoto",
    list_url = (
        "https://www.otomoto.pl/osobowe/alpina"
        "?page={page}"
    ),
    title_must_not_contain = ["B7", "XB7", "XD7"],
    validator = alpina_validator(check_accessories=False),
    defaults = {
        "make": "Alpina",
    },
)

if __name__ == "__main__":
    run(CONFIG)
