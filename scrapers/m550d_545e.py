"""BMW M550d and 545e told apart by the ad.

The plug-in 545e (G30, 3.0 R6 petrol + electric, 394 HP) has the M550d's engine size and power, so it
fits the same Seria 5 search. Only the title and the fuel separate them: there was no hybrid M550d.
On autoplac, which has no fuel filter, the two scrapers search the same URL, so an ad found by either
is saved under the right model and neither marks the other's ads sold.
"""
import importlib
import re

_545E = re.compile(r"\b545\s?e\b", re.I)
_M550D = re.compile(r"m\s?550", re.I)


def is_545e(detail: dict) -> bool:
    """The title names a 545e, or the car is a hybrid whose title does not name an M550d. Sellers also
    file a 545e as a diesel, so the title goes first."""
    title = detail.get("title") or ""
    if _545E.search(title):
        return True
    return "hybrid" in (detail.get("fuel_type") or "").lower() and not _M550D.search(title)


def not_545e(detail: dict) -> bool:
    if is_545e(detail):
        print("  [skip] Not an M550d: a 545e")
        return False
    return True


def reassign_545e(detail: dict):
    """ScraperConfig.reassign for both autoplac configs: the 545e config for a 545e, else None."""
    # Imported on use: the config module imports this one
    return importlib.import_module("autoplac.bmw_545e").CONFIG if is_545e(detail) else None
