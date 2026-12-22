"""A price far from what the model costs is not always the car's price: a leasing takeover fee, an
installment, a part of a wreck, a typo. When an ad arrives with such a price, the car gets a note on
the Weryfikacja page asking to check what the price is. The price itself is stored as the ad shows it.

"Far" means far from both the median and the mean of the model's active ads, so a few odd ads do not
move the norm. The norms are kept for a day (app_cache) and cost a pass over the approved ads only.
"""
import statistics

from webapp.services.stored_cache import stored
from webapp.services.verification import add_review_note

PRICE_LOW_X, PRICE_HIGH_X = 0.25, 3.0   # times the median and the mean of the model's price
MIN_SAMPLE = 8                          # ads of a model needed before its norm says anything
LOW_PRICE_PLN = 15000                   # a car from 2010 or later for less is a fee, a part or a wreck
FLOOR_PLN = 20000                       # cheaper ads do not count into a norm
# Models collected with any engine, in any state: their prices have no norm to be far from
WIDE_MODELS = ("alpina", "w124", "w140", "w460", "w461", "w463")
NORMS_TTL_S = 24 * 3600


def _key(make, model, variant):
    return f"{make}|{model}|{variant or ''}"


def is_wide(make, model, variant):
    return any(w in f"{make} {model} {variant or ''}".lower() for w in WIDE_MODELS)


def _compute_norms(conn):
    prices = {}
    for r in conn.execute("SELECT v.make, v.model, v.variant, p.price_pln FROM pending_listings p JOIN vehicles v ON v.vin = p.vin "
                          "WHERE p.status = 'approved' AND p.is_listing_active = 1 AND p.price_pln > ?", (FLOOR_PLN,)):
        prices.setdefault(_key(r["make"], r["model"], r["variant"]), []).append(r["price_pln"])
    return {k: {"n": len(v), "median": statistics.median(v), "mean": statistics.fmean(v)}
            for k, v in prices.items() if len(v) >= MIN_SAMPLE}


def price_norms(conn):
    return stored("price_norms", NORMS_TTL_S, lambda: _compute_norms(conn))


def odd_price(price, year, norm):
    """Why a price looks off for its model (Polish, for the note), or None."""
    if not price or price <= 0:
        return None
    if norm:
        low, high = min(norm["median"], norm["mean"]), max(norm["median"], norm["mean"])
        if price < PRICE_LOW_X * low:
            return f"cena {round(price)} zł to {price / norm['median']:.2f}x mediany modelu ({round(norm['median'])} zł)"
        if price > PRICE_HIGH_X * high:
            return f"cena {round(price)} zł to {price / norm['median']:.1f}x mediany modelu ({round(norm['median'])} zł)"
    if price < LOW_PRICE_PLN and (year or 0) >= 2010:
        return f"cena {round(price)} zł jak na auto z {year}"
    return None


def check_price(conn, vin, price, ad_url=None):
    """Leave a note on the car when the ad's price is odd for its model: once per car, so a note the
    user resolved does not come back with the next scrape. Never raises: it must not stop an ingest."""
    try:
        car = conn.execute("SELECT make, model, variant, year FROM vehicles WHERE vin = ?", (vin,)).fetchone() if vin else None
        if not car:
            return
        wide = is_wide(car["make"], car["model"], car["variant"])
        norm = None if wide else price_norms(conn).get(_key(car["make"], car["model"], car["variant"]))
        reason = odd_price(price, car["year"], norm)
        if not reason:
            return
        if conn.execute("SELECT 1 FROM review_notes WHERE vin = ? AND topic = 'price' LIMIT 1", (vin,)).fetchone():
            return
        add_review_note(conn, vin, "price", f"Cena z ogłoszenia mocno odbiega od modelu: {reason}. Sprawdź, co to za cena "
                        "(rata, opłata za przejęcie leasingu, wrak, literówka) i popraw ją, jeśli to nie cena auta.", ad_url)
    except Exception:
        pass
