"""Origin market and import route proposals for the Weryfikacja "Nowe w Polsce" tab, on trial: a car CEPiK
saw registered for the first time in Poland, with no registration abroad before, was bought new here
(market "Polska", import "Salon Polska"). Nothing is saved by itself: a person agrees (the proposal is
written) or not (only the answer is kept), and the answers counted per rule say whether the rule can
later save on its own.

  both   CEPiK, and an ad says "salon Polska"
  cepik  CEPiK alone, the ads do not say where the car is from
  check  something disagrees: shown with the reason, nothing is proposed"""
import json

from db import query_batch
from validation import NOT_IMPORTED, import_country_from_text

MARKET = "Polska"
KINDS = {"both": "CEPiK i ogłoszenie", "cepik": "Tylko CEPiK", "check": "Sprzeczne dane"}

# Event types as stored in cepik_reports.events_json
_ABROAD, _IN_POLAND = "pierwsza-rejestracja", "pierwsza-rejestracja-w-polsce"

# The cars of the tab, not answered yet: new in Poland by CEPiK with the market undecided (through the
# partial index idx_cepik_new_in_poland: its condition is repeated here word for word, or SQLite reads the
# whole table), and registered abroad while the ad's "salon Polska" is stored and undecided (through
# idx_vehicles_unchecked_import). CROSS JOIN keeps that order.
_OPEN = "ov.data_checked_at IS NULL AND NOT EXISTS (SELECT 1 FROM origin_verdicts ve WHERE ve.vin = ov.vin)"
CARS_SQL = f"""SELECT r.vin FROM cepik_reports r CROSS JOIN vehicles ov ON ov.vin = r.vin
               WHERE r.events_json LIKE '%"{_IN_POLAND}"%' AND r.events_json NOT LIKE '%"{_ABROAD}"%'
                 AND ov.origin_checked_at IS NULL AND {_OPEN}
               UNION
               SELECT ov.vin FROM vehicles ov CROSS JOIN cepik_reports r ON r.vin = ov.vin
               WHERE ov.imported_from = '{NOT_IMPORTED}' AND ov.imported_from_checked_at IS NULL AND {_OPEN}
                 AND r.events_json LIKE '%"{_ABROAD}"%'"""


def queries(vins):
    """The statements proposals_from_rows needs for these cars (one D1 round trip, by VIN)."""
    on = ", ".join("?" * len(vins))
    return [
        (f"""SELECT v.vin, v.year, v.origin_market, v.origin_hint_market, v.imported_from, v.imported_from_checked_at,
                    r.events_json
             FROM vehicles v JOIN cepik_reports r ON r.vin = v.vin WHERE v.vin IN ({on}) AND v.vin IN ({CARS_SQL})""", vins),
        (f"SELECT vin, source_url, raw_description FROM pending_listings WHERE vin IN ({on}) ORDER BY id DESC", vins),
    ]


def proposals_from_rows(car_rows, ad_rows):
    """{vin: proposal} from the rows of queries()."""
    ads = {}
    for a in ad_rows:
        ads.setdefault(a["vin"], []).append(a)
    return {c["vin"]: propose(c, ads.get(c["vin"], [])) for c in car_rows}


def proposals(conn, vins):
    """{vin: proposal} for the cars of these still on the tab, read now (what an answer applies to)."""
    return proposals_from_rows(*query_batch(conn, queries(list(vins)))) if vins else {}


def _event_date(events, kind):
    return next((e.get("date") or "" for e in events if isinstance(e, dict) and e.get("type") == kind), "")[:10]


def propose(car, ads):
    """{"kind", "text" (the evidence), "ad_url"} for a car of CARS_SQL."""
    events = json.loads(car["events_json"] or "[]")
    abroad, in_poland = _event_date(events, _ABROAD), _event_date(events, _IN_POLAND)
    said = {}       # where the ads say the car is from -> the newest ad saying so
    for a in ads:
        country = import_country_from_text(a["raw_description"])
        if country:
            said.setdefault(country, a["source_url"])
    foreign = sorted(set(said) - {NOT_IMPORTED})
    against = []
    if abroad or any(isinstance(e, dict) and e.get("type") == _ABROAD for e in events):
        against.append(f"CEPiK podaje pierwszą rejestrację za granicą{f' ({abroad})' if abroad else ''}, "
                       f"a z ogłoszenia zapisany jest {NOT_IMPORTED}")
    else:
        if foreign:
            against.append(f"ogłoszenie mówi o imporcie ({', '.join(foreign)})")
        if car["year"] and in_poland[:4].isdigit() and int(in_poland[:4]) - car["year"] > 1:
            against.append(f"rocznik {car['year']}, a pierwsza rejestracja w Polsce dopiero {in_poland}")
        if car["imported_from"] not in (None, NOT_IMPORTED) and car["imported_from"] not in foreign:
            against.append(f"w bazie zapisany jest import: {car['imported_from']}")
        if car["origin_hint_market"]:
            against.append(f"podpowiedź rynku: {car['origin_hint_market']}")
        # "Europa" is no contradiction when the ad says "salon Polska", but it may come from something in
        # the ad (a German display) that a silent one leaves unexplained
        if car["origin_market"] not in (None, MARKET) and not (car["origin_market"] == "Europa" and NOT_IMPORTED in said):
            against.append(f"w bazie zapisany jest rynek {car['origin_market']}")
    if against:
        text = "; ".join(against)
        return {"kind": "check", "text": text[0].upper() + text[1:] + ".",
                "ad_url": said[foreign[0]] if foreign else said.get(NOT_IMPORTED)}
    text = f"CEPiK: pierwsza rejestracja w Polsce {in_poland}, bez wcześniejszej za granicą; "
    if NOT_IMPORTED in said:
        return {"kind": "both", "text": text + "ogłoszenie mówi o polskim salonie.", "ad_url": said[NOT_IMPORTED]}
    return {"kind": "cepik", "text": text + "ogłoszenie nie mówi, skąd jest auto.", "ad_url": None}


def answer(conn, chosen, agreed):
    """Keep the person's answer to each proposal ({vin: proposal}); agreed also writes it: market "Polska" and,
    unless a person decided the import already, "Salon Polska". A "check" proposes nothing, so agreeing
    does not apply to it. Returns how many cars were answered."""
    chosen = {vin: p for vin, p in chosen.items() if not (agreed and p["kind"] == "check")}
    statements = []
    for vin, p in chosen.items():
        statements.append(("INSERT OR REPLACE INTO origin_verdicts (vin, rule, agreed) VALUES (?, ?, ?)",
                           (vin, p["kind"], 1 if agreed else 0)))
        if agreed:
            statements.append(("""UPDATE vehicles SET origin_market = ?, origin_checked_at = CURRENT_TIMESTAMP,
                                      imported_from = CASE WHEN imported_from_checked_at IS NULL THEN ? ELSE imported_from END,
                                      imported_from_checked_at = COALESCE(imported_from_checked_at, CURRENT_TIMESTAMP),
                                      updated_at = CURRENT_TIMESTAMP
                                  WHERE vin = ?""", (MARKET, NOT_IMPORTED, vin)))
    if statements:
        query_batch(conn, statements)
        conn.commit()
    return len(chosen)


def score(conn):
    """[(rule label, agreed, disagreed)] of the answers so far, for the rules that propose something."""
    rows = {r["rule"]: r for r in conn.execute(
        "SELECT rule, SUM(agreed) AS yes, SUM(1 - agreed) AS no FROM origin_verdicts GROUP BY rule")}
    return [(KINDS[k], rows[k]["yes"], rows[k]["no"]) for k in ("both", "cepik") if k in rows]
