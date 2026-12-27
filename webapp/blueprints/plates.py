import json
import re
from urllib.parse import urlencode

from flask import Blueprint, jsonify, render_template, request
from db import get_db, parse_car_id, query_batch
from webapp import invalidate_notifications
from webapp.helpers import safe_int
from webapp.services.plate_rules import plate_candidates
from webapp.services.plates import (REGISTERED_HINTS, approve_plate, build_plate_check_plan, clear_plate, normalize_plate,
                                    plate_card_hints, plate_check_plan_queries, registered_rank, restore_plate)

bp = Blueprint("plates", __name__)


@bp.after_request
def _refresh_badge(resp):
    # Reviews/scans change the pending-plates count shown in the navbar
    if request.method == "POST":
        invalidate_notifications()
    return resp


def _photo_list(photos_json):
    try:
        photos = json.loads(photos_json or "[]")
    except (ValueError, TypeError):
        return []
    return photos if isinstance(photos, list) else []


PLATES_PER_PAGE = 30


def plate_cards(conn, status_filter, with_media=True):
    """The /plates cards of one status, newest first, each with its car, its listing and photos. Pending
    cards also get what the Polish plate rules make of the reading, the hints why CEPiK may not know the
    car and how many automatic CEPiK lookups are left; the cards those lookups are done with come first,
    since they need a person. Also used by the review MCP server (scripts/review_mcp.py).
    with_media=False leaves out the plate crop and the photos (about 10 kB a card): the page adds them
    to the cards it shows (add_card_media)."""
    pending = status_filter == "pending"
    cards, *plan_rows = query_batch(conn, [("""
        SELECT q.id, q.listing_id, q.vin, v.car_id, q.source_url, q.photo_url,
               q.detected_plate, q.confidence, q.status, q.reviewed_plate, q.reviewed_at, q.created_at,
               COALESCE(v.make, p.make) as make,
               COALESCE(v.model, p.model) as model,
               COALESCE(v.variant, p.variant) as variant,
               COALESCE(v.year, p.year) as year,
               p.id AS ad_id, p.price_pln, p.location_city, p.raw_title,
               v.registration_plate AS car_plate,
               COALESCE(NULLIF(v.first_registration_date, ''), p.first_registration_date) AS first_reg,
               p.source AS listing_source,
               (SELECT MAX(p3.registered_in_pl) FROM pending_listings p3 WHERE p3.vin = q.vin) AS registered_in_pl
        FROM plate_review_queue q
        LEFT JOIN vehicles v ON v.vin = q.vin
        -- The queue entry's listing, else the newest listing of its VIN. An OR in the join made
        -- SQLite scan every listing for every entry (hundreds of thousands of rows a page).
        LEFT JOIN pending_listings p ON p.id = COALESCE(q.listing_id,
            (SELECT p2.id FROM pending_listings p2 WHERE p2.vin = q.vin ORDER BY p2.id DESC LIMIT 1))
        WHERE q.status = ?
          AND q.vin IS NOT NULL 
          AND q.vin != '' 
          AND q.vin NOT LIKE 'PLH%'
          AND (p.status IS NULL OR p.status != 'rejected')
        GROUP BY q.id
        ORDER BY COALESCE(q.reviewed_at, q.created_at) DESC, q.id DESC
    """, (status_filter,)), *(plate_check_plan_queries() if pending else [])])
    cards = [dict(c) for c in cards]
    if pending:
        plan = build_plate_check_plan(*plan_rows)
        for c in cards:
            card = plan.get(c["id"])
            c["hints"] = plate_card_hints(card) if card else []
            if c["registered_in_pl"] in REGISTERED_HINTS:
                c["hints"].insert(0, REGISTERED_HINTS[c["registered_in_pl"]])
            c["checks_left"] = len(card["todo"]) if card else 0
            c["dates"], c["cepik_asked"] = (card["dates"], card["asked"]) if card else ([], [])
            reading = normalize_plate(c["detected_plate"])
            c["reading"], c["suggested_plate"] = reading, (plate_candidates(reading)[:1] or [reading])[0]
        cards.sort(key=lambda c: (c["checks_left"] > 0, registered_rank(c["registered_in_pl"])))
    if with_media:
        add_card_media(conn, cards)
    return cards


def add_card_media(conn, cards):
    """Give the cards their plate crop (crop_path) and their listing's photos: one D1 round trip, in
    chunks under D1's limit of bound parameters per query."""
    ids = [c["id"] for c in cards]
    ad_ids = sorted({c["ad_id"] for c in cards if c.get("ad_id")})
    chunks = lambda xs: [xs[i:i + 90] for i in range(0, len(xs), 90)]
    marks = lambda xs: ", ".join("?" * len(xs))
    id_chunks, ad_chunks = chunks(ids), chunks(ad_ids)
    rows = query_batch(conn, [(f"SELECT id, crop_path FROM plate_review_queue WHERE id IN ({marks(x)})", x) for x in id_chunks]
                       + [(f"SELECT id, photos FROM pending_listings WHERE id IN ({marks(x)})", x) for x in ad_chunks])
    crops = {r["id"]: r["crop_path"] for part in rows[:len(id_chunks)] for r in part}
    photos = {r["id"]: r["photos"] for part in rows[len(id_chunks):] for r in part}
    for c in cards:
        c["crop_path"] = crops.get(c["id"])
        c["photos"] = _photo_list(photos.get(c.get("ad_id")))


def card_matches(card, q):
    """The /plates search: a car ID (#123 or 123), else part of the VIN or of a plate (reading, stored or
    reviewed); a code ("kx7q", a car without a VIN) may also be part of a plate, so it finds both."""
    q = q.strip().lstrip("#").strip().upper()
    if not q:
        return True
    car_id = parse_car_id(q)
    if q.isdigit():
        return card.get("car_id") == car_id
    if car_id is not None and card.get("car_id") == car_id:
        return True
    plates = (card.get("detected_plate"), card.get("car_plate"), card.get("reviewed_plate"))
    return q in (card.get("vin") or "") or any(q.replace(" ", "") in normalize_plate(p) for p in plates if p)


# ── Plates Review (Human-in-the-Loop for CV License Plate Recognition) ───────

@bp.route("/plates")
def plates_review():
    conn = get_db()
    status_filter = request.args.get("status", "pending")
    if status_filter not in ("pending", "approved", "rejected"):
        status_filter = "pending"
    q = request.args.get("q", "").strip()
    page = max(safe_int(request.args.get("page")) or 1, 1)
    candidates = [c for c in plate_cards(conn, status_filter, with_media=False) if card_matches(c, q)]
    # The tabs' counts, with the same listing as the cards (the entry's, else the VIN's newest)
    by_status, missing = query_batch(conn, [("""
        SELECT q.status, COUNT(DISTINCT q.id) AS n FROM plate_review_queue q
        LEFT JOIN pending_listings p ON p.id = COALESCE(q.listing_id,
            (SELECT p2.id FROM pending_listings p2 WHERE p2.vin = q.vin ORDER BY p2.id DESC LIMIT 1))
        WHERE q.vin IS NOT NULL AND q.vin != '' AND q.vin NOT LIKE 'PLH%'
          AND (p.status IS NULL OR p.status != 'rejected')
        GROUP BY q.status
    """, None), ("""
        SELECT COUNT(*) FROM pending_listings
        WHERE (registration_plate IS NULL OR registration_plate='')
          AND status != 'rejected'
          AND vin IS NOT NULL AND vin != '' AND vin NOT LIKE 'PLH%'
          AND photos IS NOT NULL AND photos != '[]'
    """, None)])
    stats = {"pending": 0, "approved": 0, "rejected": 0, **{r["status"]: r["n"] for r in by_status},
             "missing_plates": missing[0][0]}
    total = len(candidates)
    pages = max((total + PLATES_PER_PAGE - 1) // PLATES_PER_PAGE, 1)
    page = min(page, pages)
    candidates = candidates[(page - 1) * PLATES_PER_PAGE:page * PLATES_PER_PAGE]
    add_card_media(conn, candidates)
    conn.close()
    return render_template("plates.html", candidates=candidates, stats=stats, status_filter=status_filter, q=q,
                           page=page, pages=pages, total=total,
                           page_base="/plates?" + urlencode({"status": status_filter, **({"q": q} if q else {})}) + "&page=")


@bp.route("/api/plates/review", methods=["POST"])
def api_plates_review():
    data = request.get_json(silent=True) or request.form
    conn = get_db()
    try:
        payload, status = review_card(conn, data.get("id"), data.get("action"), data.get("plate"), data.get("force"))
    finally:
        conn.close()
    return jsonify(payload), status


def review_card(conn, cid, action, plate=None, force=False):
    """Approve (with the given plate, else the reading), reject or revert one /plates card. Returns
    the JSON answer and its HTTP status. Also used by the review MCP server (scripts/review_mcp.py)."""
    plate = (plate or "").strip().upper()
    if not cid or action not in ("approve", "reject", "revert"):
        return {"status": "error", "message": "Niepoprawne parametry"}, 400

    cand = conn.execute("SELECT * FROM plate_review_queue WHERE id=?", (cid,)).fetchone()
    if not cand:
        return {"status": "error", "message": "Nie znaleziono pozycji"}, 404

    vin = cand["vin"]
    lid = cand["listing_id"]
    prev_status = cand["status"]
    old_plate = cand["reviewed_plate"] or cand["detected_plate"]

    if action == "approve":
        raw_plate = (plate or cand["detected_plate"] or "").upper()
        # Separators are dropped; any other symbol (e.g. a Polish letter) would silently change the plate
        if re.search(r"[^A-Z0-9\s\-.]", raw_plate):
            return {"status": "error", "message": "Tablica może zawierać tylko litery A-Z i cyfry."}, 400
        final_plate = normalize_plate(raw_plate)
        if len(final_plate) < 3:
            return {"status": "error", "message": "Tablica rejestracyjna musi mieć co najmniej 3 znaki."}, 400
        if len(final_plate) > 8 and not force:
            return {
                "status": "needs_confirmation",
                "message": f"Wpisany numer ma {len(final_plate)} znaków (w Polsce standard to max 8). Jeśli na pewno chcesz zatwierdzić w tej formie, potwierdź."
            }, 400
        approve_plate(conn, cid, vin, lid, final_plate)
        conn.commit()
        return {"status": "ok", "id": cid, "action": action, "plate": final_plate}, 200

    if action == "reject":
        # The number is missing or wrong, so the car must not keep it. Remembering it in
        # reviewed_plate allows undo and stops the next scrape of the listing from putting
        # it back (see /api/ingest_pending).
        row = conn.execute("SELECT registration_plate FROM vehicles WHERE vin=?", (vin,)).fetchone()
        removed = normalize_plate(row["registration_plate"] if row else None) or None
        conn.execute("""
            UPDATE plate_review_queue
            SET status='rejected', reviewed_plate=?, reviewed_at=datetime('now')
            WHERE id=?
        """, (removed, cid))
        clear_plate(conn, vin, lid, removed)
        conn.commit()
        return {"status": "ok", "id": cid, "action": action, "removed": removed}, 200

    conn.execute("""
        UPDATE plate_review_queue
        SET status='pending', reviewed_plate=NULL, reviewed_at=NULL
        WHERE id=?
    """, (cid,))
    if prev_status == "approved":
        clear_plate(conn, vin, lid, old_plate)
    elif prev_status == "rejected" and cand["reviewed_plate"]:
        restore_plate(conn, vin, cand["reviewed_plate"])
    conn.commit()
    return {"status": "ok", "id": cid, "action": action}, 200


@bp.route("/api/plates/scan_batch", methods=["POST"])
def api_plates_scan_batch():
    limit = int(request.args.get("limit") or 5)
    rescan = request.args.get("rescan", "0") in ("1", "true", "True")
    try:
        from scripts.detect_plates import run_plate_detection_batch
        res = run_plate_detection_batch(limit=limit, rescan_empty=rescan)
        return jsonify({"status": "ok", "scanned": res["scanned_count"], "found": res["found_plates"]})
    except ImportError:
        return jsonify({
            "status": "error",
            "message": "Skanowanie CV za pomocą YOLOv8/EasyOCR uruchamia się lokalnie na Twoim komputerze (skrypt scripts/detect_plates.py), ponieważ silnik CV wymaga bibliotek PyTorch."
        }), 400
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500
