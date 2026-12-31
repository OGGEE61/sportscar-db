"""MCP server for checking, together with Claude, the data of the cars that entered the database:
plate, first registration date, origin market and damage. Cars not checked yet form a queue; a car is
shown with all its ads, photos, CEPiK report and damage marks, and marked "Dane sprawdzone" when done.
The /plates cards (with their photos and CEPiK lookups) and Bielik's origin conflicts have their own tools.

It runs locally over stdio (Claude Code picks it up from .mcp.json; Claude Desktop can run the same
command) on the database the scripts use: .env with DB_BACKEND=d1 is production. Decisions go through
the same functions as the screens (webapp/blueprints/plates.py, review.py, webapp/services/verification.py),
so a decision here is the same as one made on the screen. Every tool that writes is marked so, and the
client asks before it runs.

    pip install -r requirements-mcp.txt
    .venv/bin/python scripts/review_mcp.py
"""
import base64
import io
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import requests
from mcp.server.mcpserver import Image, MCPServer
from mcp_types import ToolAnnotations
from PIL import Image as PILImage

import db
from validation import IMPORT_COUNTRIES, ORIGIN_CHOICES, OVERSEAS_ORIGINS, is_plausible_vin, is_valid_first_registration_date, vin_fits_make
from webapp import media_url
from webapp.blueprints.plates import plate_cards, review_card
from webapp.blueprints.review import ORIGIN_UNKNOWN, decide_import_country, decide_origin, origin_conflicts
from webapp.services import duplicates, verification
from webapp.services.plates import check_card_in_cepik, normalize_plate
from webapp.helpers import LEMON_TAG

MAX_PHOTOS = 10
PHOTO_SIDE = 1280          # px, longer side: enough to read a plate, small enough for the model
DESCRIPTION_CHARS = 4000
MAX_ADS = 5                # a car's ads shown in full by show_car, newest first

READ = ToolAnnotations(read_only_hint=True, open_world_hint=False)
WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False)
MERGE = ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=False)

server = MCPServer(
    name="sportscar-review",
    instructions=(
        "Tools for checking the data of cars in SportsCar DB: plate, first registration date, origin market "
        "and damage. Car by car: list_cars_to_check, show_car (all its ads with descriptions and photos, the "
        "CEPiK report with its events, damage marks and history, Bielik's view of the origin). Fix what is "
        "wrong with the set_* / add_* tools, then mark_car_checked. The plate goes through its /plates card: "
        "list_plate_cards (only_needing_person first), show_plate_card (plate crop and photos: read the plate "
        "yourself), then check_plate_in_cepik with the exact first registration date (ads often give only "
        "the year; an import's date in Poland is not its first registration abroad, CEPiK events say "
        "'Pierwsza rejestracja za granicą'). A confirmed lookup approves the card by itself. "
        "Name every car by its ID (the 'id' field, written #123, the number shown before the VIN in the "
        "app and searchable in Baza VIN-ów; a car without a VIN has a code instead, e.g. #kx7q) together "
        "with make and model, e.g. '#512 BMW M2 F87', so the user can find exactly which car you mean. A /plates card has no number of its own: the plate tools "
        "take the car's ID (or VIN), and a car has at most one card waiting. "
        "The user is the verifier: never change anything (no write tool, CEPiK lookup included) before the "
        "user approved that change in the chat. Propose decisions in batches, one line per car with the "
        "evidence; when unsure, leave the car unchecked and say why. "
        "Damage: check it several ways, not only the ad's word. A car imported from North America (USA, "
        "Canada) is almost certainly damaged even when the ad says 'bezwypadkowy': look for the auction "
        "(Copart, IAAI), repair photos, the ad's history and the CEPiK events, and propose a damage history "
        "entry with what you found. Polish plates only: CEPiK does not know cars on foreign plates. "
        "Every car left uncertain gets a note on the Weryfikacja page (add_review_note): what is known, "
        "what is missing, where to look; propose them with the batch like any other change, and check "
        "list_review_notes first so as not to repeat one. "
        "Checking a car includes its open notes (open_notes in show_car and in a confirmed CEPiK lookup): "
        "read each one and say which of its questions the data now answers and which are still open. Propose "
        "closing a note (resolve_review_note) only when every question in it is answered; when only some are, "
        "propose a new text with what is left. "
        "To judge whether an ad is suspicious, use the statistics tools (model_stats, find_outliers, "
        "recent_accepted, compare_car, list_models): they run on a local copy of the database, never on "
        "production; say how old the copy is (copy_age_hours) and refresh it with refresh_stats_copy only "
        "when the user wants current numbers. Their findings are suspicions: read the ad before calling "
        "a price or a mileage an error. Talk to the user in Polish."
    ),
)


def _db():
    return db.get_db()


def _ad(conn, card):
    """The card's listing: its own, else the newest one of its VIN."""
    return conn.execute("""
        SELECT raw_title, raw_description, source_url, price_pln, mileage_km, location_city, first_registration_date,
               registration_plate, seller_type
        FROM pending_listings
        WHERE id = COALESCE(?, (SELECT id FROM pending_listings WHERE vin = ? ORDER BY id DESC LIMIT 1))
    """, (card["listing_id"], card["vin"])).fetchone()


def _find_car(conn, car):
    """The car named by its ID (123 or #123, as the app shows it) or its VIN."""
    car_id = db.parse_car_id(str(car))
    return (conn.execute("SELECT * FROM vehicles WHERE car_id = ?", (car_id,)) if car_id is not None
            else conn.execute("SELECT * FROM vehicles WHERE vin = ?", (str(car).strip().upper(),))).fetchone()


def _pending_card(conn, car):
    """The car's card waiting on /plates (a car has at most one), or None."""
    row = _find_car(conn, car)
    return row and next((c for c in plate_cards(conn, "pending") if c["vin"] == row["vin"]), None)


def _card_id(conn, car, pending=True):
    """The id of the car's waiting card or, with pending=False, of its last reviewed one."""
    row = _find_car(conn, car)
    if not row:
        return None
    hit = conn.execute("SELECT id FROM plate_review_queue WHERE vin = ? AND " +
                       ("status = 'pending'" if pending else "status != 'pending'") + " ORDER BY id DESC LIMIT 1",
                       (row["vin"],)).fetchone()
    return hit and hit["id"]


NO_CARD = "Auto {car} nie ma tablicy czekającej na weryfikację (albo nie ma takiego auta)."


def _summary(card):
    return {
        "id": db.car_label(card["car_id"]), "vin": card["vin"],
        "car": " ".join(str(x) for x in (card["make"], card["model"], card["variant"], card["year"]) if x),
        "photo_reading": card["reading"], "suggested_plate": card["suggested_plate"],
        "plate_in_ad": normalize_plate(card["car_plate"]) or None,
        "first_registration_dates": card["dates"], "cepik_lookups_left": card["checks_left"],
        "hints": card["hints"],
    }


def _image(data: bytes) -> Image:
    """The picture as a JPEG no longer than PHOTO_SIDE on either side."""
    img = PILImage.open(io.BytesIO(data)).convert("RGB")
    img.thumbnail((PHOTO_SIDE, PHOTO_SIDE))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=82)
    return Image(data=out.getvalue(), format="jpeg")


def _fetch_photo(url: str):
    try:
        resp = requests.get(url, timeout=15, headers={"User-Agent": "Mozilla/5.0"})
        resp.raise_for_status()
        return _image(resp.content)
    except Exception as e:  # a photo gone from the portal must not lose the rest of the card
        return f"(zdjęcie niedostępne: {url[:80]}… {type(e).__name__})"


@server.tool(annotations=READ)
def list_plate_cards(limit: int = 20, offset: int = 0, only_needing_person: bool = False) -> str:
    """Pending /plates cards: car, the plate read from the photo and what the Polish plate rules make of
    it, the plate the ad gives, the first registration dates known, the automatic CEPiK lookups still
    queued, and hints why CEPiK may not know the car. only_needing_person: just the cards the automatic
    CEPiK lookups are done with (those queued are checked by the nightly job anyway)."""
    conn = _db()
    try:
        cards = plate_cards(conn, "pending")
    finally:
        conn.close()
    needing = [c for c in cards if c["checks_left"] == 0]
    shown = needing if only_needing_person else cards
    return json.dumps({
        "pending": len(cards), "needing_person": len(needing), "shown_from": offset,
        "cards": [_summary(c) for c in shown[offset:offset + max(1, min(limit, 100))]],
    }, ensure_ascii=False, indent=1)


@server.tool(annotations=READ, structured_output=False)
def show_plate_card(car: str, photos: int = 4) -> list:
    """The car's pending /plates card in full (`car`: its ID, 123 or #123, or its VIN): the ad (title, description, link, price, city, dates), the CEPiK pairs
    already asked, the plate crop the photo reading came from, and up to `photos` ad photos (max 10),
    the one the plate was found on first."""
    conn = _db()
    try:
        card = _pending_card(conn, car)
        ad = _ad(conn, card) if card else None
    finally:
        conn.close()
    if not card:
        return [NO_CARD.format(car=car)]
    info = {**_summary(card), "cepik_asked": [{"plate": p, "date": d} for p, d in card["cepik_asked"]]}
    if ad:
        description = ad["raw_description"] or ""
        info["ad"] = {
            "title": ad["raw_title"], "url": ad["source_url"], "price_pln": ad["price_pln"],
            "mileage_km": ad["mileage_km"], "city": ad["location_city"], "seller_type": ad["seller_type"],
            "first_registration_date": ad["first_registration_date"],
            "description": description[:DESCRIPTION_CHARS] + ("…" if len(description) > DESCRIPTION_CHARS else ""),
        }
    content = [json.dumps(info, ensure_ascii=False, indent=1)]
    crop = card["crop_path"] or ""
    if crop.startswith("data:image"):
        content += ["Wycinek tablicy, z którego pochodzi odczyt:", _image(base64.b64decode(crop.split(",", 1)[1]))]
    urls = [card["photo_url"]] if card["photo_url"] else []
    urls += [u for u in card["photos"] if isinstance(u, str) and u not in urls]
    for i, url in enumerate(urls[:max(0, min(photos, MAX_PHOTOS))], 1):
        content += [f"Zdjęcie {i}{' (na nim znaleziono tablicę)' if url == card['photo_url'] else ''}:", _fetch_photo(url)]
    return content


_cepik = None


@server.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=True))
def check_plate_in_cepik(car: str, plate: str, first_registration_date: str) -> str:
    """Ask CEPiK (the state vehicle register) about a car with a pending /plates card (`car`: its ID or
    VIN) with this plate and first
    registration date (YYYY-MM-DD, exact day). When CEPiK knows this same car, the card is approved with
    the plate, the report is saved and the car takes that date; the answer lists the car's open review
    notes (open_notes), which the report may answer. A miss is remembered, so the same pair
    is not asked again; it means the plate, the date or both are wrong (or the car is not registered in
    Poland)."""
    from scripts.fetch_cepik import CepikClient

    def client():
        global _cepik
        _cepik = _cepik or CepikClient()
        return _cepik

    plate = normalize_plate(plate)
    conn = _db()
    try:
        card_id = _card_id(conn, car)
        outcome, report = (check_card_in_cepik(conn, card_id, plate, first_registration_date, client) if card_id
                           else ("not_pending", None))
        notes = _open_notes(conn, _car_vin(conn, car)) if outcome == "confirmed" else []
    finally:
        conn.close()
    if outcome == "bad_plate":
        return f"{plate} nie jest polską tablicą: CEPiK zna tylko auta zarejestrowane w Polsce."
    if outcome == "bad_date":
        return "Niepoprawna data: RRRR-MM-DD, od 1980, nie z przyszłości."
    if outcome == "not_pending":
        return NO_CARD.format(car=car)
    if outcome == "asked":
        return f"{plate} z datą {first_registration_date} było już sprawdzane dla tego auta: CEPiK go nie znalazł."
    if outcome == "confirmed":
        return json.dumps({"outcome": "Potwierdzone przez CEPiK: tablica zatwierdzona, raport zapisany.",
                           "report": {k: report.get(k) for k in (
                               "make", "model", "year_of_manufacture", "first_registration_date", "registration_status",
                               "total_owners", "last_odometer_km", "last_odometer_date", "is_stolen")},
                           "open_notes": notes},
                          ensure_ascii=False, indent=1)
    return {
        "not_found": "CEPiK nie zna auta z tą tablicą i datą (zapamiętane, nie będzie pytane ponownie).",
        "other_car": "CEPiK zwrócił inne auto niż to (zapamiętane, bez zatwierdzenia).",
        "error": "CEPiK nie odpowiedział (przerwa albo limit). Spróbuj później.",
        "gone": f"Tablica auta {car} została w międzyczasie rozpatrzona.",
    }[outcome]


def _review(car: str, action: str, plate=None) -> str:
    conn = _db()
    try:
        card_id = _card_id(conn, car, pending=action != "revert")
        if not card_id:
            return json.dumps({"status": "error", "message": NO_CARD.format(car=car) if action != "revert"
                               else f"Auto {car} nie ma rozpatrzonej tablicy do cofnięcia."}, ensure_ascii=False)
        payload, _status = review_card(conn, card_id, action, plate)
    finally:
        conn.close()
    return json.dumps(payload, ensure_ascii=False)


@server.tool(annotations=WRITE)
def approve_plate(car: str, plate: str) -> str:
    """Approve the car's pending /plates card (`car`: its ID or VIN) with this plate, without CEPiK: the car keeps it. Prefer
    check_plate_in_cepik; use this only when the user agrees (e.g. the plate is clearly visible but the
    first registration date is unknown)."""
    return _review(car, "approve", plate)


@server.tool(annotations=WRITE)
def reject_plate(car: str) -> str:
    """Reject the car's pending /plates card (`car`: its ID or VIN): the plate is missing, unreadable or foreign, and the car loses the plate it
    had. Only when the user agrees."""
    return _review(car, "reject")


@server.tool(annotations=WRITE)
def undo_plate_review(car: str) -> str:
    """Put the car's last approved or rejected /plates card (`car`: its ID or VIN) back to pending,
    undoing what the review did to the car."""
    return _review(car, "revert")


@server.tool(annotations=READ)
def list_verify(issue: str = "marked", page: int = 1) -> str:
    """One page (30 cars, newest ID first) of a Weryfikacja tab: "plate", "cepik", "origin", "notes",
    "damage" (North American origin, no damage entry), "marked" (an ad marked damaged by the portal or
    its text, no damage entry: write the entry from the ad with add_damage_history, or leave a note when
    the ad does not say what was damaged), "past" (an ad tells of a damage behind the car, e.g. "sprowadzony
    po niewielkiej szkodzie", no damage entry: marks hold the sentence and the ad), "cepik_damage"
    (the CEPiK report lists a major damage, no
    damage entry: write it with add_damage_history, source "CEPiK"), "unchecked" (neither checked by
    hand nor confirmed by a current CEPiK report), or "open" (what reviews left open). Each car with its
    ad link, what is open on it, its notes and, for "marked" and "cepik_damage", what the marks say."""
    if issue != "open" and issue not in verification.VERIFY_ISSUES:
        return f"Nieznana zakładka: {issue}. Są: open, " + ", ".join(verification.VERIFY_ISSUES)
    conn = _db()
    try:
        counts = verification.verify_counts(conn)
        cars, total = verification.verify_cars(conn, issue, "", max(1, page), total=counts[issue])
    finally:
        conn.close()
    return json.dumps({
        "issue": issue, "total": total, "page": max(1, page), "per_page": verification.VERIFY_PER_PAGE, "counts": counts,
        "cars": [{"id": db.car_label(c["car_id"]), "vin": c["vin"], "car": _car_name(c), "origin_market": c["origin_market"],
                  "ad": c["ad_url"], "marks": c["marks"], "plate_waiting": bool(c["card_id"]),
                  "notes": [n["note"] for n in c["notes"]]} for c in cars],
    }, ensure_ascii=False, indent=1)


@server.tool(annotations=READ)
def list_origin_conflicts(limit: int = 20) -> str:
    """Cars whose origin market waits for a decision: Bielik (the AI that read the ads) disagrees with the
    stored one (his reasoning), or the ads list equipment only North American cars have (equipment_hint:
    the market it points to and why), with the links to the car's live ads."""
    conn = _db()
    try:
        cars, ads = origin_conflicts(conn)
    finally:
        conn.close()
    return json.dumps({
        "conflicts": len(cars), "markets": ORIGIN_CHOICES + [ORIGIN_UNKNOWN],
        "cars": [{**{"id": db.car_label(c["car_id"])}, **{k: c[k] for k in ("vin", "make", "model", "variant", "year", "origin_market",
                                       "ai_suggested_market", "ai_reasoning")},
           "bielik_disagrees": bool(c["ai_conflict"]),
           "equipment_hint": c["origin_hint"] and {"market": c["origin_hint_market"], "why": c["origin_hint"]},
                  "ads": [a["source_url"] for a in ads.get(c["vin"], [])]} for c in cars[:max(1, min(limit, 100))]],
    }, ensure_ascii=False, indent=1)


@server.tool(annotations=WRITE)
def set_origin_market(vin: str, market: str) -> str:
    """Decide a car's origin market, the market it was BUILT FOR (its version), flagged by Bielik or
    not: "Polska", "Europa", "USA", "Kanada", "Japonia", "Szwajcaria", "Zatoka Perska", "USA/Kanada"
    (North American, but nothing says which of the two), or "nieznany". Not where it was imported from: a European car bought at a Japanese auction stays "Europa" here
    (set_import_country takes "Japonia"). Kept from then on: scraping does not overwrite it and
    Bielik does not flag it again. Only when the user agrees."""
    conn = _db()
    try:
        error, _status = decide_origin(conn, vin, market)
    finally:
        conn.close()
    return error or f"Zapisano rynek: {market}."


@server.tool(annotations=WRITE)
def set_import_country(car: str, country: str) -> str:
    """Decide the country a car was brought to Poland FROM (its import route), apart from the market
    it was built for (set_origin_market). `car`: its ID (#123) or VIN. `country`: one of
    IMPORT_COUNTRIES (e.g. "Niemcy", "Japonia", "USA", "Szwajcaria"; "Salon Polska" for a car bought
    new in Poland) or "nieznany". Kept from then on: scraping does not overwrite it. Only when the
    user agrees."""
    conn = _db()
    try:
        row = _find_car(conn, car)
        if not row:
            return f"Nie ma auta {car}."
        error, _status = decide_import_country(conn, row["vin"], country)
    finally:
        conn.close()
    return error and f"{error}: jeden z {', '.join(IMPORT_COUNTRIES)} albo „nieznany”." or \
        f"#{db.car_label(row['car_id'])}: sprowadzony z {country}."


# ── Checking a car's data ─────────────────────────────────────────────────────

def _car_name(car):
    return " ".join(str(x) for x in (car["make"], car["model"], car["variant"], car["year"]) if x)


def _photo_urls(photos_json):
    try:
        photos = json.loads(photos_json or "[]")
    except ValueError:
        return []
    return [u for u in photos if isinstance(u, str)] if isinstance(photos, list) else []


def _by_vin(conn, sql, vins):
    """Rows of `sql` (with {vins} for the placeholders) for these cars, grouped by VIN."""
    rows = {}
    for r in conn.execute(sql.format(vins=",".join("?" * len(vins))), vins):
        rows.setdefault(r["vin"], []).append(r)
    return rows


@server.tool(annotations=READ)
def list_cars_to_check(limit: int = 10, offset: int = 0) -> str:
    """Cars with an approved ad whose data (plate, first registration date, origin, damage) nobody has
    checked yet and no CEPiK report fetched after the newest ad confirms, newest first, each with what
    stands out: no plate or a pending /plates card, no date or only a year, no origin or Bielik
    disagreeing, damage marks and damage history. A car CEPiK confirms can still need its damage or
    origin checked: see list_verify (damage, marked, cepik_damage, origin)."""
    conn = _db()
    try:
        cars, total = verification.cars_to_check(conn, max(1, min(limit, 50)), max(0, offset))
        vins = [c["vin"] for c in cars]
        marks = cards = history = {}
        if vins:
            marks = _by_vin(conn, """
                SELECT DISTINCT o.vin, d.source, d.source_listing_id, d.reason, d.dismissed
                FROM damaged_listings d JOIN listing_observations o
                  ON o.source = d.source AND o.source_listing_id = d.source_listing_id
                WHERE o.vin IN ({vins})""", vins)
            cards = _by_vin(conn, "SELECT vin, id FROM plate_review_queue WHERE status = 'pending' AND vin IN ({vins})", vins)
            history = _by_vin(conn, "SELECT vin FROM condition_reports WHERE accident_free = 0 AND vin IN ({vins})", vins)
    finally:
        conn.close()
    out = []
    for c in cars:
        vin, date, notes = c["vin"], c["first_registration_date"], []
        if vin in cards:
            notes.append("tablica czeka na weryfikację")
        elif not c["registration_plate"]:
            notes.append("brak tablicy")
        if not date:
            notes.append("brak daty pierwszej rejestracji")
        elif date.endswith("-01-01"):
            notes.append(f"data {date} to pewnie sam rok")
        if not c["origin_market"]:
            notes.append("brak rynku")
        if c["ai_conflict"]:
            notes.append(f"Bielik uważa, że rynek to {c['ai_suggested_market']}")
        if c["origin_hint_market"] and not c["origin_checked_at"] and c["origin_market"] not in OVERSEAS_ORIGINS:
            notes.append(f"wyposażenie wskazuje na {c['origin_hint_market']}: {c['origin_hint']}")
        active = [m["reason"] or "portal" for m in marks.get(vin, []) if not m["dismissed"]]
        if active:
            notes.append("oznaczone jako uszkodzone: " + "; ".join(active))
        if vin in history:
            notes.append(f"wpisy o szkodach w historii: {len(history[vin])}")
        out.append({"id": db.car_label(c["car_id"]), "vin": vin, "car": _car_name(c), "plate": c["registration_plate"], "first_registration_date": date,
                    "origin_market": c["origin_market"], "added": c["created_at"], "to_look_at": notes})
    return json.dumps({"not_checked": total, "shown_from": offset, "cars": out}, ensure_ascii=False, indent=1)


@server.tool(annotations=READ, structured_output=False)
def show_car(vin: str, photos: int = 4) -> list:
    """`vin`: the car's VIN or its ID (123 or #123, the number shown before the VIN in the app).
    Everything needed to check one car's plate, first registration date, origin and damage: the car's
    stored data, its /plates cards, the CEPiK report with its events (e.g. "Pierwsza rejestracja za
    granicą"), Bielik's view of the origin, damage marks (the portal's or a quote from the ad) and damage
    history, its open review notes (open_notes), its live ads (up to 5, newest first, with descriptions; registered_in_pl / first_owner: the
    ad's "Zarejestrowany w Polsce" / "Pierwszy właściciel", 1 yes, 0 no, null not given, and only a yes is
    sure), and up to `photos` photos (max 10)."""
    conn = _db()
    try:
        car = _find_car(conn, vin)
        if not car:
            return [f"Nie ma auta {vin} (ani takiego VIN-u, ani ID)."]
        vin = car["vin"]
        ads = conn.execute("""
            SELECT source, source_url, status, scraped_at, raw_title, raw_description, photos, price_pln, mileage_km,
                   location_city, seller_type, registration_plate, first_registration_date, registered_in_pl, first_owner
            FROM pending_listings WHERE vin = ? AND status IN ('approved', 'pending') ORDER BY id DESC
        """, (vin,)).fetchall()
        marks = verification.damage_marks(conn, vin)
        history = conn.execute("""SELECT report_date, country, inspection_by, notes FROM condition_reports
                                  WHERE vin = ? AND accident_free = 0 ORDER BY report_date DESC""", (vin,)).fetchall()
        cepik = conn.execute("SELECT * FROM cepik_reports WHERE vin = ?", (vin,)).fetchone()
        cards = conn.execute("SELECT id, status, detected_plate, reviewed_plate FROM plate_review_queue WHERE vin = ? "
                             "ORDER BY id DESC", (vin,)).fetchall()
        lemon = bool(conn.execute("SELECT 1 FROM tags WHERE vin = ? AND tag = ?", (vin, LEMON_TAG)).fetchone())
        notes = _open_notes(conn, vin)
    finally:
        conn.close()
    car = dict(car)
    info = {
        "id": db.car_label(car.get("car_id")), "vin": vin, "car": _car_name(car), "data_checked_at": car.get("data_checked_at"),
        "lemon": lemon, "open_notes": notes,
        "plate": {"stored": car["registration_plate"],
                  "cards": [{"status": c["status"], "photo_reading": c["detected_plate"],
                             "reviewed_plate": c["reviewed_plate"]} for c in cards]},
        "first_registration_date": {"stored": car["first_registration_date"],
                                    "in_ads": sorted({a["first_registration_date"] for a in ads if a["first_registration_date"]})},
        "origin": {"stored": car["origin_market"], "decided_by_hand_at": car.get("origin_checked_at"),
                   "imported_from": car.get("imported_from"),
                   "imported_from_decided_at": car.get("imported_from_checked_at"),
                   "bielik": car.get("ai_suggested_market"), "bielik_disagrees": bool(car.get("ai_conflict")),
                   "bielik_reasoning": car.get("ai_reasoning"),
                   "equipment_hint": car.get("origin_hint") and {"market": car.get("origin_hint_market"),
                                                                 "why": car.get("origin_hint")}},
        "damage": {"marks": [{"source": m["source"], "reason": m["reason"] or "portal", "dismissed": bool(m["dismissed"])}
                             for m in marks],
                   "history": [dict(h) for h in history]},
        "cepik": None,
        "ads": [],
    }
    if cepik:
        try:
            events = [{"date": e.get("date"), "event": e.get("name")} for e in json.loads(cepik["events_json"] or "[]")]
        except ValueError:
            events = []
        info["cepik"] = {**{k: cepik[k] for k in ("registration_plate", "first_registration_date", "make", "model",
                                                  "registration_status", "total_owners", "last_odometer_km",
                                                  "last_odometer_date", "is_stolen", "fetched_at")},
                         "events": events}
    for a in ads[:MAX_ADS]:
        description = a["raw_description"] or ""
        info["ads"].append({
            "source": a["source"], "url": a["source_url"], "status": a["status"], "scraped_at": a["scraped_at"],
            "title": a["raw_title"], "price_pln": a["price_pln"], "mileage_km": a["mileage_km"],
            "registered_in_pl": a["registered_in_pl"], "first_owner": a["first_owner"],
            "city": a["location_city"], "seller_type": a["seller_type"], "plate": a["registration_plate"],
            "first_registration_date": a["first_registration_date"],
            "description": description[:DESCRIPTION_CHARS] + ("…" if len(description) > DESCRIPTION_CHARS else ""),
        })
    content = [json.dumps(info, ensure_ascii=False, indent=1)]
    urls = []
    for a in ads:   # the newest ad's photos first, then the older ads'
        urls += [u for u in _photo_urls(a["photos"]) if u not in urls]
    for i, url in enumerate(urls[:max(0, min(photos, MAX_PHOTOS))], 1):
        content += [f"Zdjęcie {i}:", _fetch_photo(url)]
    return content


@server.tool(annotations=WRITE)
def set_first_registration_date(vin: str, date: str) -> str:
    """Store a car's first registration date (YYYY-MM-DD, the exact day; for an import, the first
    registration abroad). The nightly CEPiK checks of its /plates card try it first. Prefer
    check_plate_in_cepik when the car has a pending card: it confirms plate and date together."""
    conn = _db()
    try:
        error = verification.set_first_registration_date(conn, vin, date)
    finally:
        conn.close()
    return error or f"Zapisano datę pierwszej rejestracji: {date}."


@server.tool(annotations=WRITE)
def set_damage_mark(vin: str, damaged: bool) -> str:
    """Confirm or dismiss the "Uszkodzony" mark the car's ads got (from the portal or a quote of their
    text). damaged=false: not damaged after all (a wrong match, a seller's mistake); the car's price
    goes back into the statistics. damaged=true brings dismissed marks back. Only when the user agrees."""
    conn = _db()
    try:
        if not conn.execute("SELECT 1 FROM vehicles WHERE vin = ?", (vin,)).fetchone():
            return f"Nie ma auta z VIN-em {vin}."
        if not verification.damage_marks(conn, vin):
            return ("Ogłoszenia tego auta nie mają oznaczenia „Uszkodzony”. Szkodę znalezioną w historii auta "
                    "dodaj przez add_damage_history.")
        verification.set_damage_dismissed(conn, vin, not damaged)
    finally:
        conn.close()
    return "Oznaczenie „Uszkodzony” przywrócone." if damaged else "Oznaczenie „Uszkodzony” zdjęte: auto wraca do statystyk cen."


@server.tool(annotations=WRITE)
def add_damage_history(vin: str, notes: str, country: str = "", report_date: str = "", source: str = "") -> str:
    """Add a damage found in the car's history (an ad saying it was damaged or repaired, a VIN check, an
    auction record): what was damaged, where (country), when (YYYY-MM-DD, default today) and where the
    information comes from (e.g. the ad's link). Shown on the car's page under its history. Only when the
    user agrees."""
    notes = " ".join(notes.split())
    if not notes:
        return "Opisz szkodę (co było uszkodzone)."
    if report_date and not is_valid_first_registration_date(report_date):
        return "Niepoprawna data: RRRR-MM-DD."
    conn = _db()
    try:
        if not conn.execute("SELECT 1 FROM vehicles WHERE vin = ?", (vin,)).fetchone():
            return f"Nie ma auta z VIN-em {vin}."
        verification.add_condition_report(conn, vin, report_date=report_date or None, accident_free=0, notes=notes,
                                          country=country.strip() or None, inspection_by=source.strip() or None)
    finally:
        conn.close()
    return "Dodano wpis o szkodzie do historii auta."


@server.tool(annotations=WRITE)
def mark_car_checked(vin: str, checked: bool = True) -> str:
    """Mark the car's data (plate, first registration date, origin, damage) as checked ("Dane sprawdzone"
    on its page); it leaves the list_cars_to_check queue. checked=false takes the mark back. Refused while
    the car's plate card is still pending on /plates."""
    conn = _db()
    try:
        if checked and conn.execute("SELECT 1 FROM plate_review_queue WHERE vin = ? AND status = 'pending'",
                                    (vin,)).fetchone():
            return "Tablica tego auta czeka jeszcze na /plates: najpierw ją zatwierdź albo odrzuć."
        found = verification.set_data_checked(conn, vin, checked)
    finally:
        conn.close()
    if not found:
        return f"Nie ma auta z VIN-em {vin}."
    return "Oznaczono: dane sprawdzone." if checked else "Cofnięto oznaczenie „Dane sprawdzone”."


@server.tool(annotations=WRITE)
def set_lemon(car: str, lemon: bool = True) -> str:
    """Mark the car as a "cytrynka" (lemon): its story does not add up (ads that contradict each other, a
    hidden import), so it may have been patched up. Shown as a badge wherever the car is listed.
    `car`: its VIN or ID (#123). lemon=false takes the mark off. Only when the user agrees."""
    conn = _db()
    try:
        vin = _car_vin(conn, car)
        found = bool(vin) and verification.set_lemon(conn, vin, lemon)
    finally:
        conn.close()
    if not found:
        return f"Nie ma auta {car} (ani takiego VIN-u, ani ID)."
    return "Oznaczono jako cytrynkę." if lemon else "Zdjęto cytrynkę."


def _car_vin(conn, key):
    """The VIN of the car named by its VIN or its ID (123 or #123), or None."""
    car_id = db.parse_car_id(key)
    row = (conn.execute("SELECT vin FROM vehicles WHERE car_id = ?", (car_id,)) if car_id is not None
           else conn.execute("SELECT vin FROM vehicles WHERE vin = ?", ((key or "").strip(),))).fetchone()
    return row["vin"] if row else None


def _open_notes(conn, vin):
    """The car's open review notes, as show_car and a confirmed CEPiK lookup list them."""
    return [{k: n[k] for k in ("topic", "note", "ad_url", "updated_at")} for n in verification.review_notes(conn, vin=vin)]


@server.tool(annotations=READ)
def list_review_notes(resolved: bool = False) -> str:
    """The review notes (shown on the Weryfikacja page, /verify, and the car's page): open ones oldest first, or with
    resolved=true the latest the user ticked off."""
    conn = _db()
    try:
        notes = verification.review_notes(conn, resolved=resolved)
    finally:
        conn.close()
    return json.dumps([{"note_id": n["id"], "id": db.car_label(n["car_id"]), "vin": n["vin"], "car": _car_name(n),
                        "topic": n["topic"], "note": n["note"], "ad_url": n["ad_url"], "created_at": n["created_at"],
                        "resolved_at": n["resolved_at"]} for n in notes], ensure_ascii=False, indent=1)


@server.tool(annotations=WRITE)
def add_review_note(car: str, topic: str, note: str, ad_url: str = "") -> str:
    """Put a car the review left uncertain on the Weryfikacja page for the user to check by hand.
    `car`: its VIN or ID (#123). `topic`: plate, date, damage, origin, vin or other. `note`, in Polish:
    what is known (what the photos show, what CEPiK answered and when), what is missing and where to look.
    `ad_url`: the ad that shows it. A car has one open note per topic: a new one replaces its text.
    Changes no car data, but like every write, only when the user agrees."""
    conn = _db()
    try:
        vin = _car_vin(conn, car)
        if not vin:
            return f"Nie ma auta {car} (ani takiego VIN-u, ani ID)."
        error = verification.add_review_note(conn, vin, topic, note, ad_url)
    finally:
        conn.close()
    return error or "Zapisano na stronie „Weryfikacja”."


@server.tool(annotations=WRITE)
def resolve_review_note(car: str, topic: str) -> str:
    """Close a car's open review note, as ticking it off on the Weryfikacja page does (it moves to the
    resolved ones, where the user can open it again). `car`: its VIN or ID (#123). `topic`: the note's.
    Only when every question in the note is answered: when some are left, replace its text with
    add_review_note. Only when the user agrees."""
    conn = _db()
    try:
        vin = _car_vin(conn, car)
        if not vin:
            return f"Nie ma auta {car} (ani takiego VIN-u, ani ID)."
        note = next((n for n in verification.review_notes(conn, vin=vin) if n["topic"] == topic), None)
        if not note:
            return f"Auto {car} nie ma otwartej notatki w temacie {topic}."
        error = verification.set_note_resolved(conn, note["id"], True)
    finally:
        conn.close()
    return error or f"Zamknięto notatkę: {note['note']}"


# ── One car under two IDs ─────────────────────────────────────────────────────

def _photo_bytes(key):
    try:
        resp = requests.get(media_url(key), timeout=15)
        resp.raise_for_status()
        return resp.content
    except Exception:  # a missing photo only leaves out that piece of evidence
        return None


def _car_line(car):
    return {"id": db.car_label(car["car_id"]), "vin": car["vin"], "car": _car_name(car), "plate": car.get("registration_plate"),
            "first_registration_date": car.get("first_registration_date"), "colour": car.get("color_ext"),
            "power_hp": car.get("power_hp"), "price_pln": car.get("price_pln"), "mileage_km": car.get("mileage_km"),
            "city": car.get("location_city"), "ad": car.get("source_url")}


@server.tool(annotations=READ)
def list_merge_proposals(limit: int = 20, compare_photos: bool = True) -> str:
    """Cars that look like one car under two IDs: a car without a VIN (an ad gave none, "UNVERIFIED-…")
    that is a car already in the database or listed on another site, or two VINs a character or two apart
    (a typo, one of them wrong). Strongest evidence first: "strong" (plate, photo, description, exact
    first registration date, VINs nearly equal) and "medium" (year, colour, power, mileage, city, price);
    pairs with a contradicting detail are left out. Check the pair with show_car before proposing it;
    for two real VINs, the one CEPiK knows (or the ad's photo shows) is the right one. Merge with
    merge_cars, or remember a rejected pair with mark_not_same, each only when the user agrees."""
    conn = _db()
    try:
        found = duplicates.merge_proposals(conn, fetch_photo=_photo_bytes if compare_photos else None,
                                           limit=max(1, min(limit, 100)))
    finally:
        conn.close()
    if not found:
        return "Brak propozycji."
    return json.dumps([{"merge": _car_line(p["merge"]), "into": _car_line(p["into"]), "strong": p["strong"],
                        "medium": p["medium"]} for p in found], ensure_ascii=False, indent=1)


@server.tool(annotations=MERGE)
def merge_cars(car: str, into: str) -> str:
    """Merge two IDs of one car: `car` (its VIN or ID, #123) goes into `into`, with its ads, price
    history, reports and notes; `car`'s ID and VIN are gone afterwards (logged in the VIN corrections).
    Keep the car with the right VIN: a placeholder goes into a real VIN, a wrong VIN into the right one.
    Only when the user agrees."""
    conn = _db()
    try:
        old, new = _find_car(conn, car), _find_car(conn, into)
        if not old or not new:
            return f"Nie ma auta {car if not old else into}."
        if old["vin"] == new["vin"]:
            return "To jest to samo auto."
        db.resolve_placeholder(old["vin"], new["vin"], reason=f"to samo auto co #{db.car_label(new['car_id'])}",
                               corrected_by="review", source_method="review-mcp", conn=conn)
    finally:
        conn.close()
    return f"Połączono: #{db.car_label(old['car_id'])} jest teraz częścią #{db.car_label(new['car_id'])} {_car_name(new)}."


@server.tool(annotations=WRITE)
def mark_not_same(car_a: str, car_b: str) -> str:
    """Remember that two cars list_merge_proposals paired are two cars: not proposed again. `car_a`,
    `car_b`: VINs or IDs (#123). Only when the user agrees."""
    conn = _db()
    try:
        a, b = _find_car(conn, car_a), _find_car(conn, car_b)
        if not a or not b:
            return f"Nie ma auta {car_a if not a else car_b}."
        duplicates.mark_not_same(conn, a["vin"], b["vin"])
    finally:
        conn.close()
    return "Zapisano: to dwa różne auta."


@server.tool(annotations=MERGE)
def change_vin(car: str, new_vin: str = "") -> str:
    """Correct a car's VIN. `car`: its VIN or ID (#123). `new_vin`: the right VIN (checked like the
    scrapers check one, and it must fit the make); a car that already has it takes this one in, as
    merge_cars does. Empty: the VIN is fake or of another car, so the car becomes a car without a VIN
    (keyed by its newest ad) until an ad or CEPiK gives the real one. A corrected VIN keeps the car's ID;
    a car that loses or gains a real VIN gets an ID of the other kind (a code like #kx7q / a number),
    unless it is merged. Only when the user agrees."""
    conn = _db()
    try:
        row = _find_car(conn, car)
        if not row:
            return f"Nie ma auta {car}."
        new_vin = new_vin.strip().upper()
        if new_vin:
            if not (is_plausible_vin(new_vin) and vin_fits_make(new_vin, row["make"])):
                return f"{new_vin} nie wygląda na prawdziwy VIN auta {row['make']}."
            reason = "poprawiony VIN"
        else:
            ad = conn.execute("SELECT id, source, source_listing_id FROM pending_listings WHERE vin = ? "
                              "ORDER BY id DESC LIMIT 1", (row["vin"],)).fetchone()
            if not ad:
                return f"#{db.car_label(row['car_id'])} nie ma ogłoszenia, od którego wziąć tymczasowy klucz."
            new_vin = db.make_placeholder_vin(ad["source"] or "olx", ad["source_listing_id"] or str(ad["id"]))
            reason = "fałszywy VIN: auto bez VIN-u"
        if new_vin == row["vin"]:
            return "Auto ma już ten VIN."
        merged = conn.execute("SELECT car_id FROM vehicles WHERE vin = ?", (new_vin,)).fetchone()
        db.resolve_placeholder(row["vin"], new_vin, reason=reason, corrected_by="review",
                               source_method="review-mcp", conn=conn)
        new_id = conn.execute("SELECT car_id FROM vehicles WHERE vin = ?", (new_vin,)).fetchone()["car_id"]
    finally:
        conn.close()
    if merged:
        return f"VIN {new_vin} miało już auto #{db.car_label(merged['car_id'])}: #{db.car_label(row['car_id'])} zostało z nim połączone."
    if new_id != row["car_id"]:
        return f"#{db.car_label(row['car_id'])} ma teraz VIN {new_vin} (nowe ID: #{db.car_label(new_id)})."
    return f"#{db.car_label(row['car_id'])} ma teraz VIN {new_vin}."


# ── Statistics of the database (on a local copy, never on production) ────────

NO_COPY = ("Nie ma lokalnej kopii bazy ({path}). Statystyki liczą się na kopii, nie na produkcji (limit odczytów D1). "
           "Utwórz ją narzędziem refresh_stats_copy (kosztuje około 2% dziennego limitu odczytów D1).")


def _stats(compute):
    """JSON of compute(copy) with the copy's age, or the Polish hint when there is no copy yet."""
    from scripts import market_stats
    conn = market_stats.open_copy()
    if conn is None:
        return NO_COPY.format(path=market_stats.COPY_PATH)
    try:
        age = round((time.time() - os.path.getmtime(market_stats.COPY_PATH)) / 3600, 1)
        result = compute(market_stats, conn)
    finally:
        conn.close()
    if result is None:
        return "Nie znaleziono: nic w bazie nie pasuje do zapytania."
    return json.dumps({"copy_age_hours": age, **result} if isinstance(result, dict) else {"copy_age_hours": age, "result": result},
                      ensure_ascii=False, indent=1)


@server.tool(annotations=WRITE)
def refresh_stats_copy() -> str:
    """Make a fresh local copy of the production database for the statistics tools. Reads every row of
    production D1 once (about 2% of its daily limit of 5 million reads): do it when the copy is old (see
    copy_age_hours in the answers) and the user wants current numbers, not before every question. Writes
    only a local file."""
    from scripts import market_stats
    from scripts.maintenance import export_d1
    if os.getenv("DB_BACKEND", "sqlite").lower() != "d1":
        return "Ten serwer pracuje na lokalnej bazie (DB_BACKEND nie jest d1): nie ma czego kopiować, statystyki liczą się na niej samej."
    tmp = market_stats.COPY_PATH + ".new"
    db.ROWS_READ.reset()
    export_d1.export(tmp)
    os.replace(tmp, market_stats.COPY_PATH)
    return f"Kopia gotowa: {market_stats.COPY_PATH}. Odczytano z D1: {db.ROWS_READ.count} wierszy."


@server.tool(annotations=READ)
def stats_copy_status() -> str:
    """How old the local copy used by the statistics tools is, and how many cars and active ads it holds."""
    from scripts import market_stats
    conn = market_stats.open_copy()
    if conn is None:
        return NO_COPY.format(path=market_stats.COPY_PATH)
    try:
        return json.dumps(market_stats.copy_info(conn), ensure_ascii=False, indent=1)
    finally:
        conn.close()


@server.tool(annotations=READ)
def list_models() -> str:
    """Every make/model/variant in the database with its number of cars, active ads and the median price of
    the active ads (PLN), most cars first. Use it to see which models there are and how they are named."""
    return _stats(lambda s, c: {"models": s.list_models(c)})


@server.tool(annotations=READ)
def model_stats(model: str) -> str:
    """What the database holds of a model, found by words of its make, model and variant ("m2 g87", "w124",
    "alpina"): number of cars and active ads, price, mileage, year and power (min, 10th percentile, median,
    90th percentile, max), origin markets, VIN statuses, fuels, how many ads are marked damaged and the
    median price per year of manufacture. Use it to tell whether an ad's price, mileage or power fits."""
    return _stats(lambda s, c: s.model_stats(c, model))


@server.tool(annotations=READ)
def find_outliers(model: str = "", limit: int = 30) -> str:
    """Active ads that look wrong, most reasons first: a price far from the model's median (a leasing fee, a
    typo, a wreck), a price under 15 000 zł for a car from 2010 or later, mileage missing, 0 or a stand-in
    like 999999, a year outside 1980..next year, a power far from the model's. `model` limits it to the
    models matching those words (all when empty). Each with its car ID, numbers and ad link. These are
    suspicions: look at the ad (show_car) before calling anything an error."""
    return _stats(lambda s, c: s.outliers(c, model, max(1, min(limit, 100))))


@server.tool(annotations=READ)
def recent_accepted(limit: int = 110) -> str:
    """The last accepted ads (newest acceptance first) that look doubtful: numbers off the model's norm, a
    leasing takeover or installment where the price should be, damage words, an importer's offer; with
    whether the ad is marked damaged and how many damage entries the car has. The same checks as
    find_outliers plus the ad's text."""
    return _stats(lambda s, c: s.recent_accepted(c, max(1, min(limit, 500))))


@server.tool(annotations=READ)
def compare_car(car: str) -> str:
    """One car against its model: where its ads' prices and mileage stand among the model's ads of the same
    years (percentiles), its power among the model's, and the price range of the model."""
    def compute(s, conn):
        car_id = db.parse_car_id(str(car))
        if car_id is None:
            row = conn.execute("SELECT car_id FROM vehicles WHERE vin = ?", (str(car).strip().upper(),)).fetchone()
            car_id = row["car_id"] if row else None
        return s.compare_car(conn, car_id) if car_id is not None else None
    return _stats(compute)


if __name__ == "__main__":
    server.run()
