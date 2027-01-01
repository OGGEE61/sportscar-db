from db import is_placeholder_vin, make_placeholder_vin
from webapp.helpers import is_valid_registration_plate, safe_float, safe_int
from webapp.regions import CITY_TO_REGION
from webapp.model_catalog import assign_model_id
from webapp.services.plates import normalize_plate, settle_vin_status
from validation import NA_VIN_FORMAT_MARKETS, THOUSANDS_MAX, THOUSANDS_MIN, ad_mileage, import_country_from_text, is_plausible_vin, north_american_equipment, north_american_vin, vin_fits_make
def infer_vehicle_specs(make, model, variant="", raw_title=""):
    """Infer known model specs for performance cars if fields are empty."""
    text = f"{make or ''} {model or ''} {variant or ''} {raw_title or ''}".lower()
    specs = {}

    if "rs4" in text:
        if "b9" in text or any(y in text for y in ["2017", "2018", "2019", "2020"]):
            specs = {"engine_cc": 2894, "engine_cyl": 6, "power_hp": 450, "body_type": "Kombi", "drivetrain": "AWD", "transmission": "automatic", "fuel_type": "petrol"}
        else: # B8 / B8.5
            specs = {"engine_cc": 4163, "engine_cyl": 8, "power_hp": 450, "body_type": "Kombi", "drivetrain": "AWD", "transmission": "automatic", "fuel_type": "petrol"}
    elif "c63" in text or ("c 63" in text and ("w204" in text or "amg" in text or "mercedes" in text)):
        bt = "Kombi" if any(k in text for k in ["kombi", "t-modell", "estate", "wagon"]) else ("Coupe" if "coupe" in text else "Sedan")
        specs = {"engine_cc": 6208, "engine_cyl": 8, "power_hp": 457, "body_type": bt, "drivetrain": "RWD", "transmission": "automatic", "fuel_type": "petrol"}
    elif "e55" in text or ("e 55" in text and ("w211" in text or "amg" in text or "mercedes" in text)):
        bt = "Kombi" if any(k in text for k in ["kombi", "t-modell", "estate", "wagon"]) else "Sedan"
        specs = {"engine_cc": 5439, "engine_cyl": 8, "power_hp": 476, "body_type": bt, "drivetrain": "RWD", "transmission": "automatic", "fuel_type": "petrol"}
    elif "m4" in text:
        bt = "Kabriolet" if any(k in text for k in ["cabrio", "kabriolet", "convertible"]) else "Coupe"
        tm = "manual" if ("manual" in text or "manualna" in text) else "automatic"
        specs = {"engine_cc": 2979, "engine_cyl": 6, "power_hp": 431, "body_type": bt, "drivetrain": "RWD", "transmission": tm, "fuel_type": "petrol"}
    elif "m3" in text:
        tm = "manual" if ("manual" in text or "manualna" in text) else "automatic"
        specs = {"engine_cc": 2979, "engine_cyl": 6, "power_hp": 431, "body_type": "Sedan", "drivetrain": "RWD", "transmission": tm, "fuel_type": "petrol"}
    elif "rs3" in text:
        bt = "Sedan" if ("limousine" in text or "sedan" in text) else "Hatchback"
        specs = {"engine_cc": 2480, "engine_cyl": 5, "power_hp": 400, "body_type": bt, "drivetrain": "AWD", "transmission": "automatic", "fuel_type": "petrol"}
    elif "x3 m" in text or "x3m" in text:
        specs = {"engine_cc": 2993, "engine_cyl": 6, "power_hp": 510, "body_type": "SUV", "drivetrain": "AWD", "transmission": "automatic", "fuel_type": "petrol"}

    return specs


def backfill_vehicle_specs(conn):
    """Backfills missing body_type, engine_cc, engine_cyl, drivetrain for existing vehicles."""
    try:
        rows = conn.execute("SELECT vin, make, model, variant, body_type, engine_cc, engine_cyl, power_hp, drivetrain, transmission FROM vehicles").fetchall()
        for r in rows:
            specs = infer_vehicle_specs(r["make"], r["model"], r["variant"])
            if not specs:
                continue
            updates = []
            vals = []
            for col in ["engine_cc", "engine_cyl", "body_type", "drivetrain", "power_hp", "transmission"]:
                val = r[col] if col in r.keys() else None
                if specs.get(col) and (val is None or val == "" or val == 0):
                    updates.append(f"{col} = ?")
                    vals.append(specs[col])
            if updates:
                vals.append(r["vin"])
                conn.execute(f"UPDATE vehicles SET {', '.join(updates)}, updated_at = datetime('now') WHERE vin = ?", vals)
        conn.commit()
    except Exception as e:
        print(f"Backfill error: {e}")


import urllib.request
import urllib.parse
from bs4 import BeautifulSoup
import json
import time
from functools import lru_cache

_NOMINATIM_GAP = 1.0      # seconds between requests: Nominatim's usage policy allows one a second
_nominatim_last = 0.0


@lru_cache(maxsize=2048)  # a city's region does not change: asked once per process, even in bulk
def _enrich_location_with_nominatim(city_name):
    global _nominatim_last
    if not city_name: return None
    time.sleep(max(0.0, _nominatim_last + _NOMINATIM_GAP - time.monotonic()))
    _nominatim_last = time.monotonic()
    try:
        url = f"https://nominatim.openstreetmap.org/search?city={urllib.parse.quote(city_name)}&country=Poland&format=json&addressdetails=1"
        req = urllib.request.Request(url, headers={'User-Agent': 'SportsCarDB/1.0'})
        with urllib.request.urlopen(req, timeout=3) as response:
            data = json.loads(response.read().decode('utf-8'))
            if data:
                state = data[0].get('address', {}).get('state', '').lower()
                mapping = {
                    "dolnośląskie": "PL-DS", "kujawsko-pomorskie": "PL-KP",
                    "lubelskie": "PL-LU", "lubuskie": "PL-LB", "łódzkie": "PL-LD",
                    "małopolskie": "PL-MA", "mazowieckie": "PL-MZ", "opolskie": "PL-OP",
                    "podkarpackie": "PL-PK", "podlaskie": "PL-PD", "pomorskie": "PL-PM",
                    "śląskie": "PL-SL", "świętokrzyskie": "PL-SK",
                    "warmińsko-mazurskie": "PL-WN", "wielkopolskie": "PL-WP",
                    "zachodniopomorskie": "PL-ZP"
                }
                for k, v in mapping.items():
                    if k in state: return v
    except Exception as e:
        print(f"Nominatim error for {city_name}:", e)
    return None

def _enrich_otomoto_ad(url):
    try:
        if not url or "otomoto.pl" not in url: return {}
        from curl_cffi import requests
        r = requests.get(url, impersonate="chrome", timeout=5)
        soup = BeautifulSoup(r.text, "html.parser")
        reg_plate, reg_date = None, None
        for el in soup.find_all(["p", "span", "div"]):
            txt = el.get_text(strip=True)
            if txt == "Numer rejestracyjny pojazdu":
                nxt = el.find_next_sibling()
                if nxt:
                    candidate = nxt.get_text(strip=True)
                    if is_valid_registration_plate(candidate):
                        reg_plate = normalize_plate(candidate)
            elif txt == "Pierwsza rejestracja":
                nxt = el.find_next_sibling()
                if nxt: reg_date = nxt.get_text(strip=True)
        return {"registration_plate": reg_plate, "first_registration_date": reg_date}
    except Exception as e:
        print("Enrich error:", e)
    return {}

def has_real_vin(vin, make) -> bool:
    """Whether an ad's VIN is a real one of its make: else the ad makes a car without a VIN."""
    return bool(vin) and is_plausible_vin(vin) and vin_fits_make(vin, make)


def vin_awaits_reveal(listing) -> bool:
    """True for an otomoto ad whose VIN sits behind "Show VIN" and was not revealed yet.

    Such a listing has a VIN; the reveal job fills it in (scripts/maintenance/reveal_pending_vins.py).
    It waits in the review queue rather than becoming a car without a VIN or being rejected.
    """
    return (listing["source"] == "otomoto" and listing["vin_confidence"] == "found_in_schema"
            and not (listing["vin"] or "").strip())


# SQL twin of vin_awaits_reveal(): an Otomoto listing whose VIN is behind "Show VIN" and not revealed yet
AWAITS_REVEAL_SQL = ("source = 'otomoto' AND vin_confidence = 'found_in_schema' "
                     "AND COALESCE(TRIM(vin), '') = ''")


def becomes_car_without_vin(listing) -> bool:
    """An ad that needs no review: without a real VIN nobody can add one on /review, so it is a car
    without a VIN at once (api_ingest_pending), unless its VIN only waits behind "Show VIN"."""
    return not has_real_vin((listing["vin"] or "").strip().upper(), listing["make"]) and not vin_awaits_reveal(listing)


def drop_cars_without_vin(conn, listing_ids):
    """A rejected ad ("not this model") takes its car without a VIN along, so the car leaves the
    statistics too; a car that another approved ad still names keeps the rest of its sightings."""
    if not listing_ids:
        return
    marks = ",".join("?" * len(listing_ids))
    ads = conn.execute(f"SELECT id, vin, source, source_listing_id FROM pending_listings WHERE id IN ({marks})",
                       list(listing_ids)).fetchall()
    for ad in ads:
        if not is_placeholder_vin(ad["vin"]):
            continue
        others = conn.execute(f"SELECT 1 FROM pending_listings WHERE vin = ? AND status = 'approved' "
                              f"AND id NOT IN ({marks}) LIMIT 1", [ad["vin"], *listing_ids]).fetchone()
        if others:
            conn.execute("DELETE FROM listing_observations WHERE vin = ? AND source = ? AND source_listing_id = ?",
                         (ad["vin"], ad["source"], ad["source_listing_id"]))
            continue
        for table in ("listing_observations", "condition_reports", "tags", "favorites", "review_notes",
                      "plate_review_queue", "cepik_reports"):
            conn.execute(f"DELETE FROM {table} WHERE vin = ?", (ad["vin"],))
        conn.execute("DELETE FROM vehicles WHERE vin = ?", (ad["vin"],))


def mileage_corrections(conn, vin=None, cepik_km=None) -> list:
    """Saved ads whose mileage was typed in thousands of km ("184" for 184 000, validation.ad_mileage):
    [(ad, right mileage)], for one car or, without `vin`, for all. `cepik_km` is the reading of a report
    not saved yet."""
    ads = conn.execute(f"""
        SELECT p.id, p.source, p.source_listing_id, p.vin, p.year, p.mileage_km, p.raw_title, p.raw_description,
               r.last_odometer_km
        FROM pending_listings p LEFT JOIN cepik_reports r ON r.vin = p.vin
        WHERE p.mileage_km BETWEEN {THOUSANDS_MIN} AND {THOUSANDS_MAX} {"AND p.vin = ?" if vin else ""}
    """, (vin,) if vin else ()).fetchall()
    found = []
    for ad in ads:
        km = ad_mileage(ad["mileage_km"], ad["year"], f"{ad['raw_title'] or ''} {ad['raw_description'] or ''}",
                        cepik_km or ad["last_odometer_km"])
        if km != ad["mileage_km"]:
            found.append((ad, km))
    return found


def correct_mileage(conn, corrections) -> None:
    """Write mileage_corrections to the ads and their sightings (the caller commits)."""
    for ad, km in corrections:
        conn.execute("UPDATE pending_listings SET mileage_km = ? WHERE id = ?", (km, ad["id"]))
        if ad["vin"]:
            conn.execute("UPDATE listing_observations SET mileage_km = ? "
                         "WHERE vin = ? AND source = ? AND source_listing_id = ? AND mileage_km = ?",
                         (km, ad["vin"], ad["source"], ad["source_listing_id"], ad["mileage_km"]))


def _approve_listing(conn, listing, overrides=None, fetch_ad=True):
    """Upsert vehicle + insert observation + mark pending row approved.

    overrides: dict of form fields that take precedence over listing values
               (used by the manual review form). Pass None for auto-approve.
    fetch_ad: without overrides, fill missing details from the Otomoto ad page; False where the
              scraper has just sent the ad (api_ingest_pending) or for stored ads in bulk.
    Returns the VIN string used.
    """
    overrides = overrides or {}
    listing = dict(listing)

    # Scrape ad details dynamically if missing
    enriched = {}
    if not overrides and fetch_ad:
        enriched = _enrich_otomoto_ad(listing.get("source_url"))

    def _get(key, cast=None):
        val = overrides.get(key)
        if not val and key in listing.keys():
            val = listing[key]
        if not val and key in enriched:
            val = enriched[key]
        if val is None or val == "":
            return None
        return cast(val) if cast else val

    # An ad without a real VIN (none, a fake one, one of another make) becomes a car without a VIN:
    # a placeholder for this ad, kept with its sightings and price history. When the ad later shows
    # its VIN, the car moves to it (api_ingest_pending, db.resolve_placeholder).
    vin = (overrides.get("vin") or listing["vin"] or "").strip().upper()
    if not has_real_vin(vin, _get("make")):
        vin = make_placeholder_vin(
            listing["source"] or "olx",
            listing["source_listing_id"] or str(listing["id"])
        )

    raw_title = listing["raw_title"] if "raw_title" in listing.keys() else ""
    inferred = infer_vehicle_specs(
        _get("make"), _get("model"), _get("variant"), raw_title
    )
    final_body_type    = _get("body_type") or inferred.get("body_type")
    final_engine_cc    = _get("engine_cc", safe_int) or inferred.get("engine_cc")
    final_engine_cyl   = _get("engine_cyl", safe_int) or inferred.get("engine_cyl")
    final_power_hp     = _get("power_hp", safe_int) or inferred.get("power_hp")
    final_drivetrain   = _get("drivetrain") or inferred.get("drivetrain")
    final_transmission = _get("transmission") or inferred.get("transmission")
    
    # Store these in variables so we can inject them into the DB later
    final_reg_plate = _get("registration_plate")
    if final_reg_plate and not is_valid_registration_plate(final_reg_plate):
        final_reg_plate = None
    final_reg_plate = normalize_plate(final_reg_plate) or None
    final_first_reg = _get("first_registration_date")

    # Enrich location with CITY_TO_REGION or Nominatim
    loc_city = _get("location_city")
    loc_region = listing.get("location_region")
    if not loc_region and loc_city:
        loc_region = CITY_TO_REGION.get(loc_city)
    if loc_city and (not loc_region or len(loc_region) != 5):
        best_region = _enrich_location_with_nominatim(loc_city)
        if best_region: loc_region = best_region

    # "verified" is settled below, once the car and its plate are stored (settle_vin_status)
    initial_status = "placeholder" if vin.startswith("UNVERIFIED") else "unverified"

    # Equipment only North American cars have: a hint for the Weryfikacja page, kept until a newer ad shows another
    hint_market, hint_reasons = north_american_equipment(listing.get("raw_description"))
    hint = "Kody wyposażenia z ogłoszenia: " + "; ".join(hint_reasons) if hint_market else None
    # Else the VIN's format, unless an equipment hint is stored already or the market is one that shares the format
    year = safe_int(overrides.get("year"), listing.get("year") or 0)
    vin_reason = None if hint_market else north_american_vin(vin, year)
    if vin_reason:
        known = conn.execute("SELECT origin_market, origin_hint_market FROM vehicles WHERE vin = ?", (vin,)).fetchone()
        markets = {_get("origin_market"), known["origin_market"] if known else None}
        if not (known and known["origin_hint_market"]) and not markets & set(NA_VIN_FORMAT_MARKETS):
            hint_market, hint = "USA/Kanada", vin_reason
    # The country the ad says the car was brought from (not the market it was built for)
    imported_from = import_country_from_text(listing.get("raw_description"))

    # An origin market a person decided on /review/origins (origin_checked_at) is not overwritten.
    # A newer ad's first registration date replaces the car's, except: the date CEPiK confirmed (the
    # car has a report) stays, and a 1 January date (often an ad giving only the year) does not replace
    # another date. 1 January is still kept when the car has no date: for an import whose foreign
    # registration is known only by year, CEPiK itself holds 1 January.
    # last_ad_at is when the car's newest ad was first seen. An ad newer than the car's check
    # ("Dane sprawdzone") takes the check back: the car may have changed since (a new owner, a crash),
    # and newer than its CEPiK report, it has the report fetched again (scripts.fetch_cepik.cars_to_check).
    conn.execute("""
        INSERT INTO vehicles
          (vin, make, model, variant, year, body_type,
           engine_cc, engine_cyl, power_hp, fuel_type, drivetrain, transmission,
           color_ext, color_int, equipment, registration_plate, first_registration_date, origin_market,
           vin_status, source_method, origin_hint_market, origin_hint, last_ad_at, imported_from)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(vin) DO UPDATE SET
          make        = COALESCE(excluded.make, make),
          model       = COALESCE(excluded.model, model),
          variant     = COALESCE(excluded.variant, variant),
          power_hp    = COALESCE(excluded.power_hp, power_hp),
          engine_cc   = COALESCE(excluded.engine_cc, engine_cc),
          engine_cyl  = COALESCE(excluded.engine_cyl, engine_cyl),
          fuel_type   = COALESCE(excluded.fuel_type, fuel_type),
          body_type   = COALESCE(excluded.body_type, body_type),
          drivetrain  = COALESCE(excluded.drivetrain, drivetrain),
          transmission= COALESCE(excluded.transmission, transmission),
          registration_plate = COALESCE(excluded.registration_plate, registration_plate),
          first_registration_date = CASE
              WHEN COALESCE(excluded.first_registration_date, '') = '' THEN first_registration_date
              WHEN COALESCE(first_registration_date, '') = '' THEN excluded.first_registration_date
              WHEN EXISTS (SELECT 1 FROM cepik_reports cr WHERE cr.vin = vehicles.vin) THEN first_registration_date
              WHEN excluded.first_registration_date LIKE '%-01-01' THEN first_registration_date
              ELSE excluded.first_registration_date END,
          origin_market = CASE WHEN origin_checked_at IS NULL
                               THEN COALESCE(excluded.origin_market, origin_market) ELSE origin_market END,
          color_int   = COALESCE(excluded.color_int, color_int),
          equipment   = COALESCE(excluded.equipment, equipment),
          origin_hint_market = COALESCE(excluded.origin_hint_market, origin_hint_market),
          origin_hint = COALESCE(excluded.origin_hint, origin_hint),
          imported_from = CASE WHEN imported_from_checked_at IS NULL
                               THEN COALESCE(excluded.imported_from, imported_from) ELSE imported_from END,
          last_ad_at  = CASE WHEN excluded.last_ad_at > COALESCE(last_ad_at, '') THEN excluded.last_ad_at ELSE last_ad_at END,
          data_checked_at = CASE WHEN excluded.last_ad_at > data_checked_at THEN NULL ELSE data_checked_at END,
          updated_at  = datetime('now')
    """, (
        vin,
        _get("make") or "Unknown",
        _get("model") or "Unknown",
        _get("variant"),
        year,
        final_body_type,
        final_engine_cc,
        final_engine_cyl,
        final_power_hp,
        _get("fuel_type"),
        final_drivetrain,
        final_transmission,
        _get("color_ext"),
        _get("color_int"),
        _get("equipment"),
        final_reg_plate,
        final_first_reg,
        _get("origin_market"),
        initial_status,
        f"scraper-{listing['source']}",
        hint_market,
        hint,
        listing["scraped_at"],
        imported_from,
    ))

    settle_vin_status(conn, vin)

    conn.execute("""
        INSERT INTO listing_observations
          (vin, source, source_listing_id, source_url, title,
           price_pln, mileage_km, location_city, location_region,
           seller_type, seller_name, registration_plate,
           first_seen_at, observed_at, source_method, notes)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
    """, (
        vin, listing["source"],
        listing["source_listing_id"],
        listing["source_url"],
        listing["raw_title"],
        safe_float(overrides.get("price_pln"), listing.get("price_pln")),
        safe_int(overrides.get("mileage_km"), listing.get("mileage_km")),
        loc_city,
        loc_region,
        overrides.get("seller_type")   or listing["seller_type"] or "private",
        overrides.get("seller_name")   or listing["seller_name"],
        final_reg_plate,
        listing["scraped_at"], listing["scraped_at"],
        f"scraper-{listing['source']}",
        overrides.get("notes"),
    ))

    conn.execute("""
        UPDATE pending_listings
        SET status='approved', reviewed_at=datetime('now'), review_notes=?, vin=?
        WHERE id=?
    """, (overrides.get("notes"), vin, listing["id"]))

    local_photo = listing["local_photo"] if "local_photo" in listing.keys() else None
    if local_photo:
        conn.execute(
            "UPDATE vehicles SET photo=? WHERE vin=? AND (photo IS NULL OR photo='')",
            (local_photo, vin)
        )

    try:
        assign_model_id(conn, vin, listing.get("model_id"), listing.get("raw_title"),
                        listing.get("raw_description"))
    except Exception as e:  # model_id column not migrated yet
        print(f"[model_id] not assigned for {vin}: {e}")

    # A plate read from a photo (plate_review_queue) gets the 'photo extracted' tag
    try:
        lid_str = str(listing.get("id") or "")
        pq = conn.execute("SELECT id FROM plate_review_queue WHERE (vin=? OR listing_id=?) AND status='approved'", (vin, lid_str)).fetchone()
        if pq:
            conn.execute("DELETE FROM tags WHERE vin=? AND tag IN ('missing plates', 'Missing plates')", (vin,))
            conn.execute("INSERT OR IGNORE INTO tags (vin, tag, source_method) VALUES (?, 'photo extracted', 'photo-extracted')", (vin,))
    except Exception:
        pass

    return vin
