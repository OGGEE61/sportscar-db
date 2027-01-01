import hmac
import json
import os
import re

from flask import Blueprint, jsonify, request
from db import get_db, make_placeholder_vin, resolve_placeholder
from webapp.model_catalog import get_model
from validation import ad_mileage, damage_in_text, is_import_offer, may_be_thousands, past_damage_in_text, vin_fits_make, yes_no
from webapp.helpers import IS_PRODUCTION, NOW, WRONG_MODEL_NOTE, is_plausible_vin, is_valid_registration_plate, safe_float, safe_int

from webapp.helpers import is_valid_first_registration_date, overseas_damaged_listing_sql
from webapp.regions import CITY_TO_REGION
from webapp.services.photos import save_photo
from webapp.services.listings import _approve_listing, becomes_car_without_vin
from webapp.services.plates import normalize_plate, settle_vin_status
from webapp.services.price_check import check_price

bp = Blueprint("api", __name__)


# ─────────────────────────────────────────────────────────────────────────────
# REST API  (for future scrapers)
# ─────────────────────────────────────────────────────────────────────────────

def check_api_token():
    token = os.environ.get("API_TOKEN")
    if not token:
        if IS_PRODUCTION:
            return jsonify({"error": "API_TOKEN not configured"}), 503
        return None  # local dev: open
    auth = request.headers.get("Authorization", "")
    supplied = auth[len("Bearer "):] if auth.startswith("Bearer ") else ""
    if not hmac.compare_digest(supplied, token):
        return jsonify({"error": "Unauthorized"}), 401
    return None

@bp.route("/api/ingest", methods=["POST"])
def api_ingest():
    """
    Scrapers POST here. One payload = one observation row.
    If VIN is missing/invalid, a placeholder is created automatically.
    """
    if err := check_api_token(): return err
    
    p = request.get_json(force=True)
    source    = p.get("source", "api")
    source_id = p.get("source_listing_id") or p.get("source_id")
    vin = (p.get("vin") or "").strip().upper()

    # If no valid VIN, generate a placeholder
    if not vin or len(vin) != 17 or vin.startswith("UNVERIFIED"):
        if source_id:
            vin = make_placeholder_vin(source, source_id)
        else:
            return jsonify({"error": "need either valid vin or source_listing_id"}), 400

    conn = get_db()
    # Upsert vehicle (placeholder or real)
    is_placeholder = vin.startswith("UNVERIFIED")
    conn.execute("""
        INSERT INTO vehicles(vin,make,model,variant,year,body_type,
            engine_cc,engine_cyl,power_hp,drivetrain,transmission,color_ext,
            vin_status,source_method)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(vin) DO UPDATE SET
            make        = CASE WHEN excluded.make  = 'Unknown' THEN make  ELSE excluded.make  END,
            model       = CASE WHEN excluded.model = 'Unknown' THEN model ELSE excluded.model END,
            variant     = COALESCE(excluded.variant, variant),
            year        = COALESCE(NULLIF(excluded.year, 0), year),
            body_type   = COALESCE(excluded.body_type, body_type),
            engine_cc   = COALESCE(excluded.engine_cc, engine_cc),
            engine_cyl  = COALESCE(excluded.engine_cyl, engine_cyl),
            power_hp    = COALESCE(excluded.power_hp, power_hp),
            drivetrain  = COALESCE(excluded.drivetrain, drivetrain),
            transmission= COALESCE(excluded.transmission, transmission),
            color_ext   = COALESCE(excluded.color_ext, color_ext),
            updated_at  = datetime('now')
    """, (
        vin,
        p.get("make","Unknown"), p.get("model","Unknown"),
        p.get("variant"), safe_int(p.get("year", 0)),
        p.get("body_type"),
        safe_int(p.get("engine_cc")), safe_int(p.get("engine_cyl")), safe_int(p.get("power_hp")),
        p.get("drivetrain"), p.get("transmission"), p.get("color_ext"),
        "placeholder" if is_placeholder else "unverified",
        f"scraper-{source}" if source in ("otomoto", "olx", "autoplac") else "api",
    ))

    c = conn.execute("""
        INSERT INTO listing_observations
          (vin,source,source_listing_id,source_url,title,price_pln,price_eur,
           mileage_km,location_city,location_region,seller_type,seller_name,
           first_seen_at,observed_at,last_seen_at,removed_at,source_method,notes)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
    """, (
        vin, source, source_id,
        p.get("source_url"), p.get("title"),
        safe_float(p.get("price_pln")), safe_float(p.get("price_eur")),
        safe_int(p.get("mileage_km")),
        p.get("location_city"),
        p.get("location_region") or (CITY_TO_REGION.get(p.get("location_city")) if p.get("location_city") else None),
        p.get("seller_type"), p.get("seller_name"),
        p.get("first_seen_at") or NOW(),
        p.get("observed_at")   or NOW(),
        p.get("last_seen_at"),
        p.get("removed_at"),
        f"scraper-{source}" if source in ("otomoto", "olx", "autoplac") else "api",
        p.get("notes"),
    ))
    conn.commit()
    conn.close()
    return jsonify({"status": "ok", "vin": vin, "observation_id": c.lastrowid,
                    "is_placeholder": is_placeholder})


@bp.route("/api/mark_removed", methods=["POST"])
def api_mark_removed():
    """Called by scrapers after each run with the listing IDs they observed.

    Any active observation ingested by this scraper (source+make+model+variant)
    that is NOT in seen_ids gets removed_at stamped — the listing disappeared
    (likely sold). Scoping goes through the listing's own pending_listings row,
    which keeps the scraper's variant, so sibling generations sharing a model
    (M3 E46/F80, R8 V8/V10, ...) never mark each other's ads as sold.
    """
    if err := check_api_token(): return err

    p        = request.get_json(force=True)
    source   = p.get("source")
    make     = p.get("make")
    model    = p.get("model")
    variant  = p.get("variant")
    seen_ids = p.get("seen_ids", [])
    if not source or not make or not model or not variant or not seen_ids:
        # Without a variant the scope is ambiguous: refuse rather than over-mark
        return jsonify({"marked": 0, "skipped": "source, make, model, variant and seen_ids are required"})
    conn = get_db()

    # 1. Fetch active observations of listings this scraper ingested
    # Starts from this scraper's listings (idx_pending_variant), so it reads ~one model's rows
    # instead of every observation of the site on each run.
    active_rows = conn.execute("""
        SELECT pl.source_listing_id
        FROM pending_listings pl
        WHERE pl.source = ? AND pl.make = ? AND pl.model = ? AND pl.variant = ?
          AND pl.source_listing_id IS NOT NULL
          AND EXISTS (SELECT 1 FROM listing_observations o
                      WHERE o.source = pl.source AND o.source_listing_id = pl.source_listing_id
                        AND o.removed_at IS NULL)
    """, (source, make, model, variant)).fetchall()
    
    seen_set = set(seen_ids)
    missing_ids = [r["source_listing_id"] for r in active_rows if r["source_listing_id"] not in seen_set]
    
    marked = 0
    if missing_ids:
        chunk_size = 50
        for i in range(0, len(missing_ids), chunk_size):
            chunk = missing_ids[i:i+chunk_size]
            placeholders = ",".join("?" * len(chunk))
            cur = conn.execute(f"""
                UPDATE listing_observations
                SET removed_at = datetime('now'), last_seen_at = datetime('now')
                WHERE source = ?
                  AND source_listing_id IN ({placeholders})
            """, [source] + chunk)
            marked += cur.rowcount
            conn.execute(f"UPDATE pending_listings SET is_listing_active = 0, checked_at = datetime('now') "
                         f"WHERE source = ? AND source_listing_id IN ({placeholders})", [source] + chunk)

    conn.commit()
    conn.close()
    return jsonify({"marked": marked})


# ─────────────────────────────────────────────────────────────────────────────
# SCRAPER INGEST  (scrapers POST here → pending_listing for manual review)
# ─────────────────────────────────────────────────────────────────────────────
@bp.route("/api/log_run", methods=["POST"])
def api_log_run():
    if err := check_api_token(): return err
    p = request.get_json(force=True)
    status = p.get("status", "info")
    message = p.get("message", "")
    processed = int(p.get("processed_count", 0))

    conn = get_db()
    cur = conn.execute(
        "INSERT INTO scraper_logs (status, message, processed_count, list_url, found_count, new_count, dup_count, rej_count) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (status, message, processed, p.get("list_url", ""), int(p.get("found_count", 0)), int(p.get("new_count", 0)), int(p.get("dup_count", 0)), int(p.get("rej_count", 0)))
    )
    conn.commit()
    if p.get("source"):
        _set_optional_column(conn, "scraper_logs", "source", p["source"], cur.lastrowid)
    if p.get("session_status") in ("ok", "expired", "none"):
        _set_optional_column(conn, "scraper_logs", "session_status", p["session_status"], cur.lastrowid)
    conn.close()
    return jsonify({"ok": True})


def _set_optional_column(conn, table, column, value, row_id):
    """Write a column added by a recent migration; a database that hasn't run
    `python db.py` yet just skips it instead of failing the whole request."""
    try:
        conn.execute(f"UPDATE {table} SET {column}=? WHERE id=?", (value, row_id))
        conn.commit()
    except Exception as e:
        print(f"[{table}.{column}] not stored (run `python db.py` to migrate): {e}")


@bp.route("/api/known_listings", methods=["POST"])
def api_known_listings():
    """Tell scrapers which listings they can skip the detail page for.

    Body: {"items": [[source, source_listing_id], ...]}
    Returns {"known": {"<source>:<id>": {"status": ..., "complete": bool, "vin": ..., "plate": ...}}}.
    vin/plate are what is stored (or null): the scraper uses them instead of revealing them again.
    complete = rejected, or VIN + plate + first registration already stored,
    i.e. a detail fetch could not fill anything the duplicate path would use.
    autoplac never shows a first registration date, so VIN + plate is enough there.
    """
    if err := check_api_token(): return err

    body = request.get_json(force=True, silent=True)
    items = body.get("items") if isinstance(body, dict) else None
    if not isinstance(items, list) or not all(isinstance(i, (list, tuple)) and len(i) == 2 for i in items):
        return jsonify({"error": "items: a list of [source, source_listing_id] pairs"}), 400
    by_source = {}
    for source, sid in items[:500]:
        if source and sid:
            by_source.setdefault(str(source), []).append(str(sid))

    known = {}
    conn = get_db()
    for source, sids in by_source.items():
        for i in range(0, len(sids), 90):  # D1 caps bound parameters at 100
            chunk = sids[i:i + 90]
            rows = conn.execute(f"""
                SELECT source_listing_id, status, vin, registration_plate, first_registration_date
                FROM pending_listings
                WHERE source = ? AND source_listing_id IN ({','.join('?' * len(chunk))})
            """, [source, *chunk]).fetchall()
            for r in rows:
                complete = r["status"] == "rejected" or bool(
                    r["vin"] and r["registration_plate"]
                    and (r["first_registration_date"] or source == "autoplac"))
                known[f"{source}:{r['source_listing_id']}"] = {
                    "status": r["status"], "complete": complete,
                    "vin": r["vin"] or None, "plate": r["registration_plate"] or None}
    conn.close()
    return jsonify({"known": known})


@bp.route("/api/reveal_queue", methods=["POST"])
def api_reveal_queue():
    """Otomoto listings whose VIN or plate is still behind a reveal, newest first.

    For scripts/maintenance/reveal_pending_vins.py, which reveals them and sends each result to
    /api/reveal_result. Body: {"plates_since": "YYYY-MM-DD"} (plates are hidden in the ad page
    only since then). Returns {"vins": [...], "plates": [...]}, each item
    {"id", "source_listing_id", "variant"}:
      vins:   pending listings whose ad has a VIN that the scraper could not reveal;
      plates: pending and approved listings scraped since plates_since without a plate, pending
              first (they wait in the review queue), then approved.
    """
    if err := check_api_token(): return err
    since = str((request.get_json(force=True, silent=True) or {}).get("plates_since") or "2026-11-05")
    conn = get_db()
    vins = conn.execute("""
        SELECT id, source_listing_id, variant FROM pending_listings
        WHERE source = 'otomoto' AND status = 'pending' AND COALESCE(vin, '') = ''
          AND vin_confidence = 'found_in_schema'
        ORDER BY id DESC
    """).fetchall()
    # A damaged car from the USA or Canada is still abroad: it has no Polish plate to reveal
    plates = conn.execute("""
        SELECT id, source_listing_id, variant FROM pending_listings
        WHERE source = 'otomoto' AND status IN ('pending', 'approved')
          AND COALESCE(registration_plate, '') = '' AND scraped_at >= ?
          AND NOT """ + overseas_damaged_listing_sql("pending_listings") + """
        ORDER BY status = 'pending' DESC, id DESC
    """, (since,)).fetchall()
    conn.close()

    def items(rows):
        return [{"id": r["id"], "source_listing_id": str(r["source_listing_id"]), "variant": r["variant"]}
                for r in rows]
    return jsonify({"vins": items(vins), "plates": items(plates)})


@bp.route("/api/reveal_result", methods=["POST"])
def api_reveal_result():
    """Store a revealed VIN and/or plate on a pending listing (see /api/reveal_queue).

    Body: {"id": <pending_listings.id>, "vin": "...", "plate": "..."} (either or both), or
    {"id", "no_vin": true} when Otomoto answered that the ad has no VIN to show.
    Only fills what is empty: a VIN only on a pending listing and only if is_plausible_vin;
    a plate only if is_valid_registration_plate and not one the reviewer rejected for this VIN.
    An approved listing's car gets the plate too, if it has none.
    Returns {"vin": bool, "plate": bool}: whether each was stored (plus "no_vin": bool when sent).
    """
    if err := check_api_token(): return err
    p = request.get_json(force=True, silent=True) or {}
    listing_id = safe_int(p.get("id"))
    if not listing_id:
        return jsonify({"error": "id required"}), 400
    vin = (p.get("vin") or "").strip().upper()
    plate = p.get("plate") or ""
    plate = normalize_plate(plate) if plate and is_valid_registration_plate(plate) else ""

    conn = get_db()
    row = conn.execute("SELECT status, vin FROM pending_listings WHERE id = ? AND source = 'otomoto'",
                       (listing_id,)).fetchone()
    if not row:
        conn.close()
        return jsonify({"error": "not found"}), 404
    stored = {"vin": False, "plate": False}
    if vin and is_plausible_vin(vin) and row["status"] == "pending" and not row["vin"]:
        conn.execute("UPDATE pending_listings SET vin = ? WHERE id = ? AND COALESCE(vin, '') = ''",
                     (vin, listing_id))
        stored["vin"] = True
    # Otomoto answered that this ad has no VIN to show (none, or one the seller masked): the
    # listing no longer waits for a reveal, so the job stops asking, and it becomes a car without a
    # VIN like any other ad without one. 'not_shown', not 'none' (no VIN flag in the page):
    # scripts/maintenance/recheck_hidden_vins.py re-reads only the latter.
    if p.get("no_vin") and not vin:
        cur = conn.execute("UPDATE pending_listings SET vin_confidence = 'not_shown' WHERE id = ? AND status = 'pending' "
                           "AND vin_confidence = 'found_in_schema' AND COALESCE(TRIM(vin), '') = ''", (listing_id,))
        stored["no_vin"] = cur.rowcount > 0
        if stored["no_vin"]:
            listing = conn.execute("SELECT * FROM pending_listings WHERE id = ?", (listing_id,)).fetchone()
            if becomes_car_without_vin(listing):
                _approve_listing(conn, listing, fetch_ad=False)
                row = conn.execute("SELECT * FROM pending_listings WHERE id = ?", (listing_id,)).fetchone()
    car_vin = row["vin"] or (vin if stored["vin"] else "")
    if plate and car_vin and conn.execute(
            "SELECT 1 FROM plate_review_queue WHERE vin=? AND status='rejected' AND reviewed_plate=? LIMIT 1",
            (car_vin, plate)).fetchone():
        plate = ""
    if plate:
        conn.execute("UPDATE pending_listings SET registration_plate = ? "
                     "WHERE id = ? AND COALESCE(registration_plate, '') = ''", (plate, listing_id))
        if row["status"] == "approved" and row["vin"]:
            conn.execute("UPDATE vehicles SET registration_plate = ? "
                         "WHERE vin = ? AND COALESCE(registration_plate, '') = ''", (plate, row["vin"]))
            settle_vin_status(conn, row["vin"])
        stored["plate"] = True
    conn.commit()
    conn.close()
    return jsonify(stored)


@bp.route("/api/next_scrapers", methods=["POST"])
def api_next_scrapers():
    """Pick the scrapers that have waited longest, so a skipped schedule run can't leave one out.

    Body: {"source": "otomoto", "count": 3, "scrapers": [{"key": ..., "list_url": ...}, ...]}
    Returns {"keys": [...]}. A pick is recorded straight away, so a run that dies before it
    logs anything moves on to other scrapers next time instead of retrying the same ones.
    """
    if err := check_api_token(): return err

    p = request.get_json(force=True) or {}
    source, scrapers = p.get("source"), p.get("scrapers") or []
    count = max(1, int(p.get("count", 1)))
    if not source or not scrapers:
        return jsonify({"error": "source and scrapers are required"}), 400

    conn = get_db()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS scraper_picks (
            source    TEXT NOT NULL,
            key       TEXT NOT NULL,
            picked_at TEXT NOT NULL,
            PRIMARY KEY (source, key)
        )
    """)
    logged = {r["list_url"]: r["last_run"] for r in conn.execute(
        "SELECT list_url, MAX(run_date) AS last_run FROM scraper_logs WHERE source=? AND list_url != '' GROUP BY list_url",
        (source,)).fetchall()}
    picked = {r["key"]: r["picked_at"] for r in conn.execute(
        "SELECT key, picked_at FROM scraper_picks WHERE source=?", (source,)).fetchall()}

    def last_activity(s):
        return max(picked.get(s["key"]) or "", logged.get(s.get("list_url")) or "")

    # Stable sort: scrapers that have never run keep the order they were sent in
    keys = [s["key"] for s in sorted(scrapers, key=last_activity)[:count]]
    for key in keys:
        conn.execute("""
            INSERT INTO scraper_picks (source, key, picked_at) VALUES (?, ?, datetime('now'))
            ON CONFLICT (source, key) DO UPDATE SET picked_at = excluded.picked_at
        """, (source, key))
    conn.commit()
    conn.close()
    return jsonify({"keys": keys})


@bp.route("/api/cepik_queue", methods=["POST"])
def api_cepik_queue():
    """Cars that still need a CEPiK report, for scripts/maintenance/cepik_remote.py on the VPS.

    Body: {"limit": N} (default 40, at most 200). Returns {"cars": [{"vin", "plate",
    "first_registration_date", "make", "model"}]}: cars never tried first, then failed lookups,
    oldest attempt first, then cars whose report is older than their newest ad (fetched again,
    scripts.fetch_cepik.cars_to_check). The job asks CEPiK itself and sends each answer to /api/cepik_result.
    """
    if err := check_api_token(): return err
    from scripts.fetch_cepik import cars_to_check, ensure_sync_log
    limit = min(max(safe_int((request.get_json(force=True, silent=True) or {}).get("limit")) or 40, 1), 200)
    conn = get_db()
    ensure_sync_log(conn)
    rows = cars_to_check(conn, limit)
    conn.close()
    return jsonify({"cars": [{"vin": r["vin"], "plate": r["registration_plate"],
                              "first_registration_date": r["first_registration_date"],
                              "make": r["make"], "model": r["model"]} for r in rows]})


@bp.route("/api/cepik_result", methods=["POST"])
def api_cepik_result():
    """Store what CEPiK answered for one car of /api/cepik_queue.

    Body: {"vin", "plate", "report": {...} or null, "http_status": int or null}. A report (as
    CepikClient.fetch_vehicle_data returns it) is saved like a local run saves it, rollback check
    included. Without one: http_status 404 means CEPiK does not know this VIN + plate (the plate
    goes back to /plates, or for a car with a report the plate and the old report stay: 'kept'),
    anything else is a failed lookup that the next run retries.
    Returns {"outcome": "saved" | "reverted" | "queued" | "kept" | "error"}.
    """
    if err := check_api_token(): return err
    from types import SimpleNamespace
    from scripts.fetch_cepik import ensure_sync_log, record_cepik_failure, save_cepik_report
    p = request.get_json(force=True, silent=True) or {}
    vin = (p.get("vin") or "").strip().upper()
    report = p.get("report")
    conn = get_db()
    try:
        if not vin or not conn.execute("SELECT 1 FROM vehicles WHERE vin = ?", (vin,)).fetchone():
            return jsonify({"error": "unknown vin"}), 404
        ensure_sync_log(conn)
        if report:
            if not isinstance(report, dict) or (report.get("vin") or "").strip().upper() != vin:
                return jsonify({"error": "report is not for this vin"}), 400
            save_cepik_report(report, conn)
            conn.execute("INSERT OR REPLACE INTO cepik_sync_log (vin, status, message, attempted_at) "
                         "VALUES (?, 'success', 'OK', datetime('now'))", (vin,))
            conn.commit()
            return jsonify({"outcome": "saved"})
        outcome = record_cepik_failure(conn, SimpleNamespace(last_status=safe_int(p.get("http_status"))),
                                       vin, p.get("plate") or "")
        return jsonify({"outcome": outcome})
    except KeyError as e:
        return jsonify({"error": f"report lacks {e}"}), 400
    finally:
        conn.close()


@bp.route("/api/plate_check_queue", methods=["POST"])
def api_plate_check_queue():
    """CEPiK lookups for the pending /plates cards, for scripts/maintenance/cepik_remote.py on the VPS.

    Body: {"limit": N} (default 60, at most 300). Returns {"checks": [{"card_id", "vin", "plate",
    "first_registration_date"}]}: every card's likeliest plate and date pair not asked yet first
    (webapp.services.plates.plate_check_tasks). Each answer goes to /api/plate_check_result.
    """
    if err := check_api_token(): return err
    from webapp.services.plates import plate_check_tasks
    limit = min(max(safe_int((request.get_json(force=True, silent=True) or {}).get("limit")) or 60, 1), 300)
    conn = get_db()
    checks = plate_check_tasks(conn, limit)
    conn.close()
    return jsonify({"checks": checks})


@bp.route("/api/plate_check_result", methods=["POST"])
def api_plate_check_result():
    """Store CEPiK's answer to one lookup of /api/plate_check_queue.

    Body: {"card_id", "vin", "plate", "first_registration_date", "report": {...} or null,
    "http_status": int or null}. A report for this car approves the card (scripts.fetch_cepik.
    record_plate_check). Returns {"outcome": "confirmed" | "not_found" | "other_car" | "error" | "gone"}.
    """
    if err := check_api_token(): return err
    from scripts.fetch_cepik import record_plate_check
    from webapp.services.plate_rules import plate_kind
    p = request.get_json(force=True, silent=True) or {}
    check = {"card_id": safe_int(p.get("card_id")), "vin": (p.get("vin") or "").strip().upper(),
             "plate": normalize_plate(p.get("plate")), "first_registration_date": (p.get("first_registration_date") or "").strip()}
    report = p.get("report")
    if not check["card_id"] or not plate_kind(check["plate"]) or not is_valid_first_registration_date(check["first_registration_date"]):
        return jsonify({"error": "bad card_id, plate or first_registration_date"}), 400
    if report and (not isinstance(report, dict) or (report.get("vin") or "").strip().upper() != check["vin"]):
        return jsonify({"error": "report is not for this vin"}), 400
    conn = get_db()
    try:
        return jsonify({"outcome": record_plate_check(conn, check, report, safe_int(p.get("http_status")))})
    except KeyError as e:
        return jsonify({"error": f"report lacks {e}"}), 400
    finally:
        conn.close()


@bp.route("/api/ingest_pending", methods=["POST"])
def api_ingest_pending():
    if err := check_api_token(): return err
    
    p      = request.get_json(force=True)
    source = p.get("source", "olx")
    sid    = p.get("source_listing_id")
    vin    = (p.get("vin") or "").strip().upper()
    vc     = p.get("vin_confidence", "none")

    if p.get("first_registration_date") and not is_valid_first_registration_date(p["first_registration_date"]):
        p["first_registration_date"] = None

    reg_plate = p.get("registration_plate")
    if reg_plate and not is_valid_registration_plate(reg_plate):
        reg_plate = None
    p["registration_plate"] = reg_plate = normalize_plate(reg_plate) or None

    conn = get_db()
    # "184" typed for 184 000 km: a known ad is checked against its car's CEPiK report and saved text too
    if may_be_thousands(km := safe_int(p.get("mileage_km"))):
        known = conn.execute("SELECT vin, year, raw_description FROM pending_listings "
                             "WHERE source = ? AND source_listing_id = ?", (source, sid)).fetchone()
        report = conn.execute("SELECT last_odometer_km FROM cepik_reports WHERE vin = ?",
                              (vin or (known and known["vin"]) or "",)).fetchone()
        p["mileage_km"] = ad_mileage(
            km, safe_int(p.get("year")) or (known and known["year"]),
            f"{p.get('raw_title') or ''} {p.get('raw_description') or (known and known['raw_description']) or ''}",
            report and report["last_odometer_km"])
    # Damaged: the portal's own mark, or the ad's text offering the car as damaged. OR IGNORE keeps
    # a mark the user dismissed on the car's page.
    damage = "portal" if p.get("damaged") else damage_in_text(p.get("raw_title"), p.get("raw_description"))
    if damage and sid:
        conn.execute("INSERT OR IGNORE INTO damaged_listings (source, source_listing_id, reason) VALUES (?, ?, ?)",
                     (source, sid, damage if damage == "portal" else "text: " + damage[:200]))
    # A plate the reviewer marked as wrong must not come back from the listing text
    if reg_plate and vin and conn.execute(
            "SELECT 1 FROM plate_review_queue WHERE vin=? AND status='rejected' AND reviewed_plate=? LIMIT 1",
            (vin, reg_plate)).fetchone():
        p["registration_plate"] = reg_plate = None
    try:
        cur = conn.execute("""
            INSERT OR IGNORE INTO pending_listings
              (source, source_listing_id, source_url,
               raw_title, raw_description, photos,
               make, model, variant, year, body_type,
               engine_cc, power_hp, fuel_type,
               drivetrain, transmission, color_ext, color_int, equipment, doors,
               price_pln, price_eur, mileage_km,
               location_city, location_region,
               seller_type, seller_name,
               vin, vin_confidence,
               registration_plate, first_registration_date, origin_market,
               is_listing_active, import_offer, registered_in_pl, first_owner, past_damage)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (
            source, sid, p.get("source_url"),
            p.get("raw_title"), p.get("raw_description"),
            json.dumps(p.get("photos", [])),
            p.get("make"), p.get("model"), p.get("variant"),
            safe_int(p.get("year")), p.get("body_type"),
            safe_int(p.get("engine_cc")), safe_int(p.get("power_hp")), p.get("fuel_type"),
            p.get("drivetrain"), p.get("transmission"),
            p.get("color_ext"), p.get("color_int"), p.get("equipment"), safe_int(p.get("doors")),
            safe_float(p.get("price_pln")), safe_float(p.get("price_eur")), safe_int(p.get("mileage_km")),
            p.get("location_city"),
            p.get("location_region") or (CITY_TO_REGION.get(p.get("location_city")) if p.get("location_city") else None),
            p.get("seller_type"), p.get("seller_name"),
            vin or None, vc,
            reg_plate, p.get("first_registration_date"), p.get("origin_market"),
            1, int(is_import_offer(p.get("raw_title"), p.get("raw_description"))),
            yes_no(p.get("registered_in_pl")), yes_no(p.get("first_owner")),
            (past_damage_in_text(p.get("raw_title"), p.get("raw_description")) or "")[:300] or None,
        ))
        conn.commit()

        # A new ad of a car hidden as a wrong model (the button on the car's page) is rejected on
        # arrival with the same note: it neither reaches the review queue nor brings the car back
        if cur.rowcount == 1 and vin:
            hidden = conn.execute("SELECT review_notes FROM pending_listings WHERE vin = ? AND status = 'rejected' "
                                  "AND review_notes LIKE ? LIMIT 1", (vin, WRONG_MODEL_NOTE + "%")).fetchone()
            if hidden:
                conn.execute("UPDATE pending_listings SET status = 'rejected', reviewed_at = datetime('now'), review_notes = ? "
                             "WHERE source = ? AND source_listing_id = ?", (hidden["review_notes"], source, sid))
                conn.commit()
                conn.close()
                # Before the known-VIN path below, which would approve it and add a sighting
                return jsonify({"status": "ok", "id": cur.lastrowid, "tag": "wrong_model"})

        # ── Duplicate path ────────────────────────────────────────────────────
        if cur.rowcount == 0:
            existing = conn.execute(
                "SELECT * FROM pending_listings WHERE source=? AND source_listing_id=?",
                (source, sid)
            ).fetchone()
            if existing:
                # A scraper sends what its search shows: the listing is up right now
                conn.execute("UPDATE pending_listings SET is_listing_active = 1, checked_at = datetime('now') "
                             "WHERE id = ?", (existing["id"],))
                # A car without a VIN whose ad now shows one moves to it, with its sightings and history
                # (into the car that already has the VIN, if any). Safe: the same ad, so the same car.
                if ((existing["vin"] or "").startswith("UNVERIFIED") and is_plausible_vin(vin)
                        and vin_fits_make(vin, existing["make"])):
                    resolve_placeholder(existing["vin"], vin, reason="VIN pojawił się w ogłoszeniu",
                                        corrected_by="scraper", source_method=f"scraper-{source}", conn=conn)
                    existing = conn.execute("SELECT * FROM pending_listings WHERE id = ?", (existing["id"],)).fetchone()
            
            if existing:
                # Update missing fields in pending_listings
                # An ad first saved without its detail page (an error) gets the rest on a later sighting
                fields_to_check = [
                    "registration_plate", "first_registration_date", "body_type", 
                    "engine_cc", "power_hp", "fuel_type", "drivetrain", "transmission", 
                    "color_ext", "doors", "vin", "year", "mileage_km", "raw_description",
                    "origin_market", "color_int", "equipment", "seller_type", "seller_name"
                ]
                updates_pending = {}
                for field in fields_to_check:
                    if not existing[field] and p.get(field):
                        val = p[field]
                        if field == "registration_plate" and not is_valid_registration_plate(val):
                            continue
                        updates_pending[field] = val
                if existing["photos"] in (None, "", "[]") and p.get("photos"):
                    updates_pending["photos"] = json.dumps(p["photos"])
                if "raw_description" in updates_pending:
                    if is_import_offer(p.get("raw_title"), p.get("raw_description")):
                        updates_pending["import_offer"] = 1
                    if not existing["past_damage"] and (past := past_damage_in_text(p.get("raw_title"), p.get("raw_description"))):
                        updates_pending["past_damage"] = past[:300]
                
                # Yes/no fields: 0 is a value too
                for field in ("registered_in_pl", "first_owner"):
                    if existing[field] is None and yes_no(p.get(field)) is not None:
                        updates_pending[field] = yes_no(p.get(field))

                if updates_pending:
                    set_clause = ", ".join(f"{k}=?" for k in updates_pending.keys())
                    vals = list(updates_pending.values()) + [existing["id"]]
                    conn.execute(f"UPDATE pending_listings SET {set_clause} WHERE id=?", vals)
                    conn.commit()

                # If it's approved and has a VIN, update the vehicles table as well
                existing_vin = existing["vin"]
                if existing_vin and existing["status"] == "approved":
                    v_existing = conn.execute("SELECT * FROM vehicles WHERE vin=?", (existing_vin,)).fetchone()
                    if v_existing:
                        v_fields = [
                            "body_type", "engine_cc", "power_hp", "fuel_type", "drivetrain", 
                            "transmission", "color_ext", "registration_plate", 
                            "first_registration_date", "year", "origin_market", "color_int", "equipment"
                        ]
                        updates_v = {}
                        for field in v_fields:
                            if not v_existing[field] and p.get(field):
                                updates_v[field] = p[field]
                        if updates_v:
                            set_clause = ", ".join(f"{k}=?" for k in updates_v.keys())
                            vals = list(updates_v.values()) + [existing_vin]
                            conn.execute(f"UPDATE vehicles SET {set_clause}, updated_at=datetime('now') WHERE vin=?", vals)
                            conn.commit()

            if existing and existing["status"] == "approved":
                new_price = p.get("price_pln")
                old_price = existing["price_pln"]
                existing_vin = existing["vin"]
                
                if existing_vin:
                    conn.execute("""
                        INSERT INTO listing_observations
                          (vin, source, source_listing_id, source_url, title,
                           price_pln, mileage_km, location_city,
                           seller_type, registration_plate, first_seen_at, observed_at, source_method)
                        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
                    """, (
                        existing_vin, source, sid,
                        existing["source_url"], existing["raw_title"],
                        safe_float(new_price, safe_float(old_price, 0)),
                        p.get("mileage_km") or existing["mileage_km"],
                        p.get("location_city") or existing["location_city"],
                        existing["seller_type"] or "private",
                        p.get("registration_plate") or existing["registration_plate"],
                        NOW(), NOW(),
                        f"scraper-{source}",
                    ))
                    # Seen again: any earlier "sold" stamp on this listing was wrong
                    conn.execute(
                        "UPDATE listing_observations SET removed_at = NULL "
                        "WHERE source = ? AND source_listing_id = ? AND removed_at IS NOT NULL",
                        (source, sid))
                    conn.commit()
                    check_price(conn, existing_vin, safe_float(new_price) or safe_float(old_price), existing["source_url"])
                    conn.close()
                    
                    # Optional: flag if price actually changed
                    tag = "price_updated" if (new_price and old_price and abs(safe_float(new_price, 0) - safe_float(old_price, 0)) > 500) else "seen_again"
                    return jsonify({"status": "ok", "id": existing["id"], "tag": tag})
            
            if existing and existing["status"] == "rejected":
                conn.close()
                return jsonify({"status": "ok", "id": existing["id"], "tag": "rejected"})

            conn.close()
            return jsonify({"status": "ok", "id": 0, "tag": "duplicate"})

        lid = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        if p.get("found_by"):
            _set_optional_column(conn, "pending_listings", "found_by", p["found_by"], lid)
        if get_model(p.get("model_id")):
            _set_optional_column(conn, "pending_listings", "model_id", p["model_id"], lid)

        # ── Download + compress photo ─────────────────────────────────────────
        photos_list = p.get("photos") or []
        photo_url   = photos_list[0] if photos_list else None
        safe_id     = re.sub(r"[^A-Za-z0-9_-]", "_", str(sid or lid))
        local_photo = save_photo(photo_url, f"{source}_{safe_id}.jpg")
        if local_photo:
            conn.execute("UPDATE pending_listings SET local_photo=? WHERE id=?",
                         (local_photo, lid))
            conn.commit()

        # ── Known VIN: already verified by a human → add observation directly ──
        # New VINs always go to the review queue regardless of VIN confidence.
        # Once a human has approved a car once, subsequent sightings are silent.
        if vin and is_plausible_vin(vin) and vin_fits_make(vin, p.get("make")):
            known = conn.execute(
                "SELECT vin, photo FROM vehicles WHERE vin=?", (vin,)
            ).fetchone()
            if known:
                conn.execute("""
                    INSERT INTO listing_observations
                      (vin, source, source_listing_id, source_url, title,
                       price_pln, mileage_km, location_city, location_region,
                       seller_type, seller_name, registration_plate,
                       first_seen_at, observed_at, source_method)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """, (
                    vin, source, sid, p.get("source_url"), p.get("raw_title"),
                    p.get("price_pln"), p.get("mileage_km"), p.get("location_city"),
                    p.get("location_region") or (CITY_TO_REGION.get(p.get("location_city")) if p.get("location_city") else None),
                    p.get("seller_type") or "private", p.get("seller_name"), p.get("registration_plate"),
                    NOW(), NOW(), f"scraper-{source}",
                ))
                
                # Update photo if it was missing
                if local_photo and (not known["photo"]):
                    conn.execute(
                        "UPDATE vehicles SET photo=? WHERE vin=?",
                        (local_photo, vin)
                    )

                # Mark the pending row as auto-approved (it's already known)
                conn.execute(
                    "UPDATE pending_listings SET status='approved', reviewed_at=datetime('now') WHERE id=?",
                    (lid,)
                )
                conn.commit()
                check_price(conn, vin, safe_float(p.get("price_pln")), p.get("source_url"))
                conn.close()
                return jsonify({"status": "ok", "id": lid, "tag": "known_vin"})

        # ── No real VIN: a car without a VIN at once, as nobody can add the VIN on /review either;
        # the scraper has just sent the ad, so it is not fetched again. "Odrzuć" on /review takes the
        # car away again (drop_cars_without_vin). An Otomoto VIN behind "Show VIN" waits for the reveal.
        listing = conn.execute("SELECT * FROM pending_listings WHERE id=?", (lid,)).fetchone()
        if becomes_car_without_vin(listing):
            _approve_listing(conn, listing, fetch_ad=False)
            conn.commit()
            car = conn.execute("SELECT vin FROM pending_listings WHERE id=?", (lid,)).fetchone()
            check_price(conn, car["vin"] if car else None, listing["price_pln"], listing["source_url"])
            conn.close()
            return jsonify({"status": "ok", "id": lid, "tag": "new"})

        conn.close()
        return jsonify({"status": "ok", "id": lid, "tag": "pending"})

    except Exception as e:
        conn.close()
        return jsonify({"error": str(e)}), 500
