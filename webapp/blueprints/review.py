import json

from flask import Blueprint, flash, redirect, render_template, request, url_for
from markupsafe import escape
from db import get_db
from webapp.helpers import damage_reason_sql
from webapp.services import damage_proposals, origin_proposals, verification
from webapp.services.stored_cache import stored
from webapp.services.listings import AWAITS_REVEAL_SQL, _approve_listing, drop_cars_without_vin, has_real_vin
from validation import IMPORT_COUNTRIES, ORIGIN_CHOICES, ORIGIN_UNKNOWN

bp = Blueprint("review", __name__)


# ─────────────────────────────────────────────────────────────────────────────
# REVIEW QUEUE
# ─────────────────────────────────────────────────────────────────────────────

REVIEW_PER_PAGE = 30


def _source_scope(column="source"):
    """SQL fragment + params limiting a mass action to the source filter
    the user is looking at (?source=...). Empty when no filter is active."""
    source = request.args.get("source", "")
    if source in ("olx", "otomoto", "autoplac"):
        return f" AND {column} = ?", [source]
    return "", []


@bp.route("/review")
def review_queue():
    status_filter = request.args.get("status", "pending")
    source = request.args.get("source", "")
    source = source if source in ("olx", "otomoto", "autoplac") else ""
    page = max(request.args.get("page", 1, type=int) or 1, 1)
    src_sql, src_params = (" AND source = ?", [source]) if source else ("", [])
    conn = get_db()
    counts = {r["status"]: r["cnt"] for r in conn.execute(f"""
        SELECT status, COUNT(*) AS cnt FROM pending_listings WHERE 1=1{src_sql} GROUP BY status
    """, src_params).fetchall()}
    pages = max((counts.get(status_filter, 0) + REVIEW_PER_PAGE - 1) // REVIEW_PER_PAGE, 1)
    page = min(page, pages)
    order_col = "reviewed_at" if status_filter == "approved" else "scraped_at"
    listings = conn.execute(f"""
        SELECT *, {damage_reason_sql("pending_listings")} AS damage FROM pending_listings
        WHERE status = ?{src_sql}
        ORDER BY {order_col} DESC
        LIMIT ? OFFSET ?
    """, (status_filter, *src_params, REVIEW_PER_PAGE, (page - 1) * REVIEW_PER_PAGE)).fetchall()
    origin_conflicts = _origin_conflict_count(conn)
    conn.close()
    return render_template("review.html",
        listings=listings, counts=counts, status_filter=status_filter,
        source=source, page=page, pages=pages, origin_conflicts=origin_conflicts)


# ─────────────────────────────────────────────────────────────────────────────
# ORIGIN REVIEW: cars whose equipment or VIN points to another origin market than the stored one
# ─────────────────────────────────────────────────────────────────────────────



def _origin_conflict_count(conn):
    return conn.execute(f"SELECT COUNT(*) FROM ({verification.ORIGIN_OPEN_VINS})").fetchone()[0]


def origin_conflicts(conn):
    """The cars whose origin market waits for a decision (verification.origin_open_sql), by make and model, and each car's
    live ads (pending or approved, newest first). Also used by the review MCP server (scripts/review_mcp.py)."""
    # Both queries read only the flagged cars through idx_vehicles_origin_hint and idx_pending_vin.
    # Sorting and the status filter are done here: in SQL the planner takes the make/model and
    # status indexes instead, which read the whole tables.
    cars = sorted(conn.execute(f"""
        SELECT car_id, vin, make, model, variant, year, origin_market,
               origin_hint_market, origin_hint
        FROM vehicles WHERE vin IN ({verification.ORIGIN_OPEN_VINS})
    """).fetchall(), key=lambda c: (c["make"] or "", c["model"] or "", c["vin"]))
    ads = {}
    for ad in conn.execute(f"""
        SELECT vin, source, source_url, scraped_at, status FROM pending_listings
        WHERE vin IN ({verification.ORIGIN_OPEN_VINS})
    """):
        if ad["status"] in ("approved", "pending"):
            ads.setdefault(ad["vin"], []).append(ad)
    for car_ads in ads.values():
        car_ads.sort(key=lambda a: a["scraped_at"] or "", reverse=True)
    return cars, ads


def decide_origin(conn, vin, market):
    """Store the car's origin market as decided: one of ORIGIN_CHOICES, the stored one, or "nieznany". It is
    kept from then on: scraping does not overwrite it and the car is not flagged again. Returns an
    error message and HTTP status, or (None, 200)."""
    car = conn.execute("SELECT origin_market FROM vehicles WHERE vin = ?", (vin,)).fetchone()
    if not car:
        return "Nie znaleziono auta", 404
    if market not in ORIGIN_CHOICES and market != ORIGIN_UNKNOWN and market != car["origin_market"]:
        return "Nieznany rynek", 400
    chosen = None if market == ORIGIN_UNKNOWN else market
    conn.execute("""
        UPDATE vehicles
        SET origin_market = ?, origin_checked_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP
        WHERE vin = ?
    """, (chosen, vin))
    conn.commit()
    return None, 200


def decide_import_country(conn, vin, country):
    """Store the country the car was brought to Poland from as decided: one of IMPORT_COUNTRIES
    (NOT_IMPORTED: bought new in Poland) or "nieznany". Scraping keeps it from then on. Apart from
    the origin market (decide_origin), the market the car was built for. Returns an error message
    and HTTP status, or (None, 200)."""
    if country not in IMPORT_COUNTRIES and country != ORIGIN_UNKNOWN:
        return "Nieznany kraj", 400
    cur = conn.execute("UPDATE vehicles SET imported_from = ?, imported_from_checked_at = CURRENT_TIMESTAMP, "
                       "updated_at = CURRENT_TIMESTAMP WHERE vin = ?",
                       (None if country == ORIGIN_UNKNOWN else country, vin))
    if not cur.rowcount:
        return "Nie znaleziono auta", 404
    conn.commit()
    return None, 200


@bp.route("/verify")
def verify():
    """Weryfikacja: every car with something left to check, one row per car (?issue= one of
    verification.VERIFY_ISSUES, default what reviews left open; ?q= car ID, VIN or plate). Plates,
    CEPiK lookups, origin decisions and notes are handled in the row or on the car's page."""
    issue = request.args.get("issue", "open")
    issue = issue if issue in verification.VERIFY_ISSUES else "open"
    q = request.args.get("q", "").strip()
    page = max(request.args.get("page", 1, type=int) or 1, 1)
    conn = get_db()
    # The tab counters read ~20k D1 rows: kept a few minutes, dropped after any change (webapp.__init__)
    counts = stored(verification.COUNTS_KEY, verification.COUNTS_TTL_S, lambda: verification.verify_counts(conn))
    cars, total = verification.verify_cars(conn, issue, q, page, total=counts[issue])
    score = origin_proposals.score(conn) if issue == "new_pl" else []
    conn.close()
    pages = max((total + verification.VERIFY_PER_PAGE - 1) // verification.VERIFY_PER_PAGE, 1)
    return render_template("verify.html", cars=cars, total=total, counts=counts, issue=issue, q=q, page=page,
                           pages=pages, issues=verification.VERIFY_ISSUES, topics=verification.NOTE_TOPICS,
                           markets=ORIGIN_CHOICES, unknown=ORIGIN_UNKNOWN, PROPOSAL_KINDS=damage_proposals.KINDS,
                           ORIGIN_KINDS=origin_proposals.KINDS, score=score)


@bp.route("/verify/past_damage/<path:vin>", methods=["POST"])
def verify_past_damage(vin):
    """The row's "Dodaj wpis" / "To nie szkoda" for an ad that tells of a damage behind the car (htmx)."""
    conn = get_db()
    try:
        message = verification.decide_past_damage(conn, vin, request.form.get("action"))
    finally:
        conn.close()
    return f'<div class="verify-detail small text-success"><i class="bi bi-check-lg"></i> {escape(message)}</div>'


@bp.route("/verify/damage_proposals", methods=["POST"])
def verify_damage_proposals():
    """The damage tab's "Zapisz" (one car, htmx) and "Zapisz wszystkie" (the page's cars, form field vin
    repeated): each car's proposal is worked out again now and written as it stands (damage_proposals)."""
    vins = request.form.getlist("vin")[:verification.VERIFY_PER_PAGE]
    conn = get_db()
    try:
        entries, notes = damage_proposals.save(conn, damage_proposals.proposals(conn, vins))
    finally:
        conn.close()
    if request.headers.get("HX-Request"):
        message = ("Zapisano wpis o szkodzie." if entries else "Zapisano notatkę." if notes
                   else "Nie ma tu już propozycji.")
        return f'<div class="verify-detail small text-success"><i class="bi bi-check-lg"></i> {escape(message)}</div>'
    flash(f"Zapisano: wpisy o szkodzie {entries}, notatki {notes}.", "success")
    return redirect(url_for("review.verify", issue="damage", page=request.form.get("page", 1, type=int)))


@bp.route("/verify/origin_proposals", methods=["POST"])
def verify_origin_proposals():
    """The "Nowe w Polsce" tab's answers: agreed=1 saves the proposal, 0 only keeps that it was wrong (or, for
    contradicting data, seen). One car (htmx) or the page's cars (form field vin repeated); each car's
    proposal is worked out again now (origin_proposals)."""
    vins = request.form.getlist("vin")[:verification.VERIFY_PER_PAGE]
    agreed = request.form.get("agreed")
    if agreed not in ("0", "1"):
        return "Brak odpowiedzi", 400
    conn = get_db()
    try:
        answered = origin_proposals.answer(conn, origin_proposals.proposals(conn, vins), agreed == "1")
    finally:
        conn.close()
    if request.headers.get("HX-Request"):
        message = ("Nie ma tu już propozycji." if not answered else "Zapisano: rynek Polska, import Salon Polska."
                   if agreed == "1" else "Zapamiętano, dane auta bez zmian.")
        return f'<div class="verify-detail small text-success"><i class="bi bi-check-lg"></i> {escape(message)}</div>'
    flash(f"Zapisano rynek Polska i import Salon Polska: {answered}.", "success")
    return redirect(url_for("review.verify", issue="new_pl", page=request.form.get("page", 1, type=int)))


@bp.route("/review/origins")
def review_origins():
    """The origin conflicts are a filter of the Weryfikacja page now."""
    return redirect(url_for("review.verify", issue="origin"), 301)


@bp.route("/review/origins/<vin>", methods=["POST"])
def review_origin_decide(vin):
    """Form field market: the car's origin market as decided (see decide_origin)."""
    market = request.form.get("market", "")
    conn = get_db()
    error, status = decide_origin(conn, vin, market)
    left = _origin_conflict_count(conn) if not error else None
    conn.close()
    if error:
        return error, status
    if request.headers.get("HX-Request"):
        # The card is swapped out; the counter is updated out of band
        return f'<span class="badge bg-warning text-dark" id="origin-conflict-count" hx-swap-oob="true">{left}</span>'
    flash(f"Zapisano rynek: {market}.", "success")
    return redirect(request.referrer or url_for("review.verify", issue="origin"))


@bp.route("/review/notes")
def review_notes():
    """The notes ticked off lately (?status=resolved); the open ones are on the Weryfikacja page."""
    if request.args.get("status") != "resolved":
        return redirect(url_for("review.verify", issue="notes"), 301)
    conn = get_db()
    notes = verification.review_notes(conn, resolved=True)
    conn.close()
    return render_template("review_notes.html", notes=notes, resolved=True, topics=verification.NOTE_TOPICS)


@bp.route("/review/notes/<int:note_id>", methods=["POST"])
def review_note_resolve(note_id):
    """Form field resolved=1: the note is checked and leaves the list; 0 puts it back."""
    conn = get_db()
    error = verification.set_note_resolved(conn, note_id, request.form.get("resolved") == "1")
    conn.close()
    if error:
        return error, 409
    if request.headers.get("HX-Request"):
        return ""   # the card is swapped out
    return redirect(request.referrer or url_for("review.verify", issue="notes"))


@bp.route("/review/<int:pid>")
def review_detail(pid):
    conn = get_db()
    listing = conn.execute(
        f"SELECT *, {damage_reason_sql('pending_listings')} AS damage FROM pending_listings WHERE id=?", (pid,)).fetchone()
    conn.close()
    if not listing:
        return "Nie znaleziono ogłoszenia", 404
    photos = json.loads(listing["photos"]) if listing["photos"] else []
    equipment = json.loads(listing["equipment"]) if listing["equipment"] else []
    return render_template("review_detail.html", listing=listing, photos=photos, equipment=equipment)


@bp.route("/review/<int:pid>/approve", methods=["POST"])
def review_approve(pid):
    conn = get_db()
    listing = conn.execute(
        f"SELECT *, {damage_reason_sql('pending_listings')} AS damage FROM pending_listings WHERE id=?", (pid,)).fetchone()
    if not listing:
        conn.close()
        return "Nie znaleziono ogłoszenia", 404
    try:
        _approve_listing(conn, listing, overrides=dict(request.form))
        conn.commit()
    except Exception as e:
        import traceback
        traceback.print_exc()
        conn.close()
        return f"Error approving listing: {e}", 500

    conn.close()
    if request.args.get("ajax") == "1":
        return {"status": "success", "id": pid}

    # Auto-advance to next pending
    conn = get_db()
    next_p = conn.execute(
        "SELECT id FROM pending_listings WHERE status='pending' ORDER BY scraped_at DESC LIMIT 1"
    ).fetchone()
    conn.close()
    if next_p:
        return redirect(url_for("review.review_detail", pid=next_p["id"]))
    return redirect(url_for("review.review_queue"))

@bp.route("/review/reject_all_pending", methods=["POST"])
def review_reject_all_pending():
    src_sql, src_params = _source_scope()
    conn = get_db()
    # Listings whose VIN waits behind "Show VIN" stay: rejecting them would lose the car for good
    conn.execute(
        f"UPDATE pending_listings SET status='rejected', reviewed_at=datetime('now') WHERE status='pending'{src_sql} "
        f"AND NOT ({AWAITS_REVEAL_SQL})",
        src_params,
    )
    skipped = conn.execute(f"SELECT COUNT(*) FROM pending_listings WHERE status='pending'{src_sql} AND {AWAITS_REVEAL_SQL}",
                           src_params).fetchone()[0]
    conn.commit()
    conn.close()
    _flash_skipped(skipped)
    if request.args.get("ajax") == "1":
        return {"status": "success", "skipped": skipped}
    return redirect(url_for("review.review_queue"))

@bp.route("/review/clear_rejected", methods=["POST"])
def review_clear_rejected():
    src_sql, src_params = _source_scope()
    conn = get_db()
    conn.execute(f"DELETE FROM pending_listings WHERE status='rejected'{src_sql}", src_params)
    conn.commit()
    conn.close()
    if request.args.get("ajax") == "1":
        return {"status": "success"}
    return redirect(url_for("review.review_queue"))


@bp.route("/review/bulk_approve", methods=["POST"])
def review_bulk_approve():
    ids = request.form.getlist("ids")
    if ids:
        conn = get_db()
        for pid in ids:
            listing = conn.execute(
                "SELECT * FROM pending_listings WHERE id=? AND status='pending'", (pid,)
            ).fetchone()
            if not listing:
                continue
            try:
                _approve_listing(conn, listing)
            except Exception as e:
                print(f"Bulk approve error for id {pid}: {e}")
        conn.commit()
        conn.close()
    
    if request.args.get("ajax") == "1":
        return {"status": "success"}
    return redirect(url_for("review.review_queue"))


@bp.route("/review/pending_with_vin")
def review_pending_with_vin():
    """Ids of pending listings with a real VIN (plausible, of the ad's make), for "Approve all with
    VIN". (An ad without one does not wait here: it is a car without a VIN at once.) The page
    approves them one by one through review_approve, as "Approve selected" does, so no request runs
    long. Same source filter as the page.
    """
    src_sql, src_params = _source_scope()
    conn = get_db()
    pending = conn.execute(
        f"SELECT id, vin, make FROM pending_listings WHERE status='pending'{src_sql} "
        "ORDER BY scraped_at DESC", src_params).fetchall()
    conn.close()
    return {"ids": [p["id"] for p in pending if has_real_vin(p["vin"], p["make"])]}


def _flash_skipped(skipped):
    if skipped:
        flash(f"Pominięto {skipped}: VIN jest w ogłoszeniu za „Pokaż VIN” i czeka na odsłonięcie. "
              "Te ogłoszenia zostają w Kolejce.", "warning")


@bp.route("/review/bulk_reject", methods=["POST"])
def review_bulk_reject():
    ids = request.form.getlist("ids")
    skipped = 0
    if ids:
        conn = get_db()
        marks = ",".join("?" * len(ids))
        skipped = conn.execute(f"SELECT COUNT(*) FROM pending_listings WHERE id IN ({marks}) AND {AWAITS_REVEAL_SQL}",
                               ids).fetchone()[0]
        drop_cars_without_vin(conn, ids)
        conn.execute(
            f"UPDATE pending_listings SET status='rejected', reviewed_at=datetime('now') "
            f"WHERE id IN ({marks}) AND NOT ({AWAITS_REVEAL_SQL})",
            ids,
        )
        conn.commit()
        conn.close()
    _flash_skipped(skipped)
    if request.args.get("ajax") == "1":
        return {"status": "success", "skipped": skipped}
    return redirect(url_for("review.review_queue"))


@bp.route("/review/<int:pid>/reject", methods=["POST"])
def review_reject(pid):
    reason = request.form.get("reason", "")
    conn = get_db()
    drop_cars_without_vin(conn, [pid])
    conn.execute("""
        UPDATE pending_listings
        SET status='rejected', reviewed_at=datetime('now'), review_notes=?
        WHERE id=?
    """, (reason, pid))
    conn.commit()
    
    if request.args.get("ajax") == "1":
        conn.close()
        return {"status": "success", "id": pid}

    # Auto-advance to next pending
    next_p = conn.execute(
        "SELECT id FROM pending_listings WHERE status='pending' ORDER BY scraped_at DESC LIMIT 1"
    ).fetchone()
    conn.close()
    if next_p:
        return redirect(url_for("review.review_detail", pid=next_p["id"]))
    return redirect(url_for("review.review_queue"))
