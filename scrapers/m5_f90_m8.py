"""BMW M5 F90 and M8 (F91 / F92 / F93) on every market, told apart by VIN.

Both have the 4.4 S63 V8 with 600-635 HP, and sellers list the four-door M8 Gran Coupé under M5
(autoplac's "m-5" search returns them: five got in as M5 F90 in November 2026). The two scrapers of
a market search the same URLs, so a car filed under the wrong model is still seen by the scraper it
belongs to and neither marks the other's ads sold.
"""
import importlib

# M5 F90 VINs, by the first seven characters seen in the ads: WBSJF0C / WBSJF01 / WBSJF10
# (2017-2020), WBS81CH / WBS83CH (2020 facelift), WBS71CH / WBS73CH (M5 CS). The hybrid M5 G90
# (WBS81FK, 2024-) shares the WBS81 start, so five characters are not enough.
F90_VIN = ("WBSJF0C", "WBSJF01", "WBSJF10", "WBS81CH", "WBS83CH", "WBS71CH", "WBS73CH")
# M8: WBSGV Gran Coupé (F93), WBSAE Coupé (F92), WBSDZ Convertible (F91). An Alpina B8 is a WBA.
M8_VIN = ("WBSGV", "WBSAE", "WBSDZ")

# The module names of the two siblings in a market's package (olx/, otomoto/, autoplac/)
_SIBLINGS = {"F90": "bmw_m5_f90", "M8": "bmw_m8"}


def classify_m5_m8(detail: dict) -> str | None:
    """'F90', 'M8' or None when the VIN does not settle it (no VIN, another car)."""
    vin = (detail.get("vin") or "").strip().upper()
    if len(vin) != 17:
        return None
    if vin.startswith(F90_VIN):
        return "F90"
    if vin.startswith(M8_VIN):
        return "M8"
    return None


def reassign_m5_m8(market: str):
    """ScraperConfig.reassign for both configs of `market`: the config the VIN says the car is."""
    def reassign(detail: dict):
        kind = classify_m5_m8(detail)
        if not kind:
            return None
        # Imported on use: the config modules import this one
        return importlib.import_module(f"{market}.{_SIBLINGS[kind]}").CONFIG
    return reassign
