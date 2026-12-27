import json
import re
from urllib.parse import urlencode

from flask import Blueprint, jsonify, redirect, render_template, request, url_for
from db import get_db, query_batch
from validation import is_valid_first_registration_date, is_valid_registration_plate
from webapp.helpers import safe_int
from webapp.services.plates import normalize_plate, settle_vin_status

bp = Blueprint("cepik", __name__)


# ─────────────────────────────────────────────────────────────────────────────
# ─────────────────────────────────────────────────────────────────────────────
# CEPIK & HISTORIAPOJAZDU (GOV.PL) DASHBOARD
# ─────────────────────────────────────────────────────────────────────────────

CEPIK_PER_PAGE = 50
# The report columns the list and its detail window show (events and odometer history parsed)
_REPORT_COLUMNS = """c.vin, c.registration_plate, c.first_registration_date, c.make, c.model, c.type, c.subtype, c.registration_status,
                     c.tech_inspection_status, c.tech_inspection_until, c.has_current_oc, c.insurance_expiry_date,
                     c.is_stolen, c.total_owners, c.last_odometer_km, c.last_odometer_date, c.odometer_history_json,
                     c.events_json, c.odometer_rollback, c.rollback_diff_km, c.fetched_at, c.major_damage"""


@bp.route("/cepik")
def cepik_dashboard():
    tab = request.args.get("tab", "all")
    if tab == "fix":   # cars CEPiK did not find are a filter of the Weryfikacja page now
        return redirect(url_for("review.verify", issue="cepik"), 301)
    q = request.args.get("q", "").strip()
    page = max(safe_int(request.args.get("page")) or 1, 1)
    conn = get_db()

    statements = [("""
        SELECT
            COUNT(*) as total_reports,
            SUM(CASE WHEN odometer_rollback = 1 THEN 1 ELSE 0 END) as rollback_count,
            SUM(CASE WHEN has_current_oc = 1 THEN 1 ELSE 0 END) as active_oc_count,
            SUM(CASE WHEN tech_inspection_status = 'Aktualne' THEN 1 ELSE 0 END) as active_skp_count,
            SUM(CASE WHEN (has_current_oc = 0 OR tech_inspection_status != 'Aktualne') THEN 1 ELSE 0 END) as issues_count,
            SUM(CASE WHEN is_stolen = 1 THEN 1 ELSE 0 END) as stolen_count
        FROM cepik_reports
    """, None), ("""
        SELECT COUNT(DISTINCT v.vin)
        FROM vehicles v
        LEFT JOIN pending_listings p ON p.vin = v.vin
        WHERE (v.registration_plate IS NOT NULL AND v.registration_plate != '')
          AND (COALESCE(v.first_registration_date, p.first_registration_date) IS NOT NULL
               AND COALESCE(v.first_registration_date, p.first_registration_date) != '')
          AND v.vin NOT IN (SELECT vin FROM cepik_reports)
    """, None)]

    report_tab = tab in ("all", "rollback", "issues")
    if report_tab:
        where_clauses = ["1=1"]
        params = []
        if tab == "rollback":
            where_clauses.append("c.odometer_rollback = 1")
        elif tab == "issues":
            where_clauses.append("(c.has_current_oc = 0 OR c.tech_inspection_status != 'Aktualne')")
        if q:
            where_clauses.append("(c.vin LIKE ? OR c.registration_plate LIKE ? OR c.make LIKE ? OR c.model LIKE ? OR v.make LIKE ? OR v.model LIKE ?)")
            params.extend([f"%{q}%"] * 6)
        where = " AND ".join(where_clauses)
        if q:   # without a search the stats already count the tab
            statements.append((f"""SELECT COUNT(*) FROM cepik_reports c LEFT JOIN vehicles v ON v.vin = c.vin
                                   WHERE {where}""", params))
        statements.append((f"""
            SELECT
                {_REPORT_COLUMNS},
                v.make as v_make,
                v.model as v_model,
                v.year as v_year,
                v.photo as v_photo,
                (SELECT lo.price_pln FROM listing_observations lo WHERE lo.vin = c.vin ORDER BY lo.observed_at DESC, lo.id DESC LIMIT 1) as latest_price_pln,
                (SELECT lo.mileage_km FROM listing_observations lo WHERE lo.vin = c.vin ORDER BY lo.observed_at DESC, lo.id DESC LIMIT 1) as listing_mileage_km,
                (SELECT lo.source_url FROM listing_observations lo WHERE lo.vin = c.vin ORDER BY lo.observed_at DESC, lo.id DESC LIMIT 1) as source_url
            FROM cepik_reports c
            LEFT JOIN vehicles v ON v.vin = c.vin
            WHERE {where}
            ORDER BY c.odometer_rollback DESC, c.fetched_at DESC
            LIMIT ? OFFSET ?
        """, [*params, CEPIK_PER_PAGE, (page - 1) * CEPIK_PER_PAGE]))

    elif tab == "missing":
        where_clauses = [
            "(v.registration_plate IS NOT NULL AND v.registration_plate != '')",
            "(COALESCE(v.first_registration_date, p.first_registration_date) IS NOT NULL AND COALESCE(v.first_registration_date, p.first_registration_date) != '')",
            "v.vin NOT IN (SELECT vin FROM cepik_reports)"
        ]
        params = []
        if q:
            where_clauses.append("(v.vin LIKE ? OR v.registration_plate LIKE ? OR v.make LIKE ? OR v.model LIKE ?)")
            params.extend([f"%{q}%"] * 4)
        statements.append((f"""
            SELECT
                v.vin,
                v.make,
                v.model,
                v.year,
                v.registration_plate,
                COALESCE(v.first_registration_date, p.first_registration_date) as first_registration_date,
                v.photo,
                l.status as last_sync_status,
                l.message as last_sync_message,
                l.attempted_at as last_sync_attempt,
                (SELECT lo.price_pln FROM listing_observations lo WHERE lo.vin = v.vin ORDER BY lo.observed_at DESC, lo.id DESC LIMIT 1) as latest_price_pln,
                (SELECT lo.source_url FROM listing_observations lo WHERE lo.vin = v.vin ORDER BY lo.observed_at DESC, lo.id DESC LIMIT 1) as source_url
            FROM vehicles v
            LEFT JOIN pending_listings p ON p.vin = v.vin
            LEFT JOIN cepik_sync_log l ON l.vin = v.vin
            WHERE {' AND '.join(where_clauses)}
            GROUP BY v.vin
            ORDER BY l.attempted_at DESC NULLS LAST
            LIMIT 150
        """, params))

    elif tab == "log":
        where_clauses = ["1=1"]
        params = []
        if q:
            where_clauses.append("(l.vin LIKE ? OR l.message LIKE ?)")
            params.extend([f"%{q}%"] * 2)
        statements.append((f"""
            SELECT l.*, v.make, v.model, v.registration_plate
            FROM cepik_sync_log l
            LEFT JOIN vehicles v ON v.vin = l.vin
            WHERE {' AND '.join(where_clauses)}
            ORDER BY l.attempted_at DESC
            LIMIT 100
        """, params))

    # The counts and the tab's rows in one D1 round trip
    stats_rows, missing_rows, *tab_rows = query_batch(conn, statements)
    conn.close()

    stats = {k: v or 0 for k, v in dict(stats_rows[0]).items()} if stats_rows else {
        "total_reports": 0, "rollback_count": 0, "active_oc_count": 0,
        "active_skp_count": 0, "issues_count": 0, "stolen_count": 0}
    stats["oc_pct"] = round((stats["active_oc_count"] / stats["total_reports"] * 100)) if stats["total_reports"] else 0
    stats["skp_pct"] = round((stats["active_skp_count"] / stats["total_reports"] * 100)) if stats["total_reports"] else 0
    stats["missing_count"] = missing_rows[0][0]
    stats["eligible_count"] = stats["total_reports"] + stats["missing_count"]

    reports, missing_items, sync_logs = [], [], []
    total, pages = 0, 1
    if report_tab:
        if q:
            count_rows, report_rows = tab_rows
            total = count_rows[0][0]
        else:
            report_rows, = tab_rows
            total = stats[{"all": "total_reports", "rollback": "rollback_count", "issues": "issues_count"}[tab]]
        pages = max((total + CEPIK_PER_PAGE - 1) // CEPIK_PER_PAGE, 1)
        for r in report_rows:
            d = dict(r)
            # Parsed for the detail window; the JSON text itself is not sent to the page
            for key, name in (("odometer_history_json", "odometer_history"), ("events_json", "events")):
                try:
                    d[name] = json.loads(d.pop(key) or "[]")
                except ValueError:
                    d[name] = []
            reports.append(d)
    elif tab == "missing":
        missing_items = [dict(r) for r in tab_rows[0]]
    elif tab == "log":
        sync_logs = [dict(r) for r in tab_rows[0]]

    return render_template(
        "cepik.html",
        tab=tab,
        q=q,
        stats=stats,
        reports=reports,
        missing_items=missing_items,
        sync_logs=sync_logs,
        page=page,
        pages=pages,
        total=total,
        page_base="/cepik?" + urlencode({"tab": tab, **({"q": q} if q else {})}) + "&page=",
    )


@bp.route("/corrections")
def corrections():
    return redirect("/cepik")


@bp.route("/vin-corrections")
def vin_corrections():
    conn = get_db()
    log = conn.execute(
        "SELECT * FROM vin_correction_log ORDER BY created_at DESC").fetchall()
    conn.close()
    return render_template("corrections.html", log=log)


@bp.route("/api/cepik/fetch/<path:vin>", methods=["POST"])
def api_cepik_fetch_vin(vin):
    payload = request.get_json(silent=True) or {}
    conn = get_db()
    row = conn.execute("""
        SELECT v.vin, 
               COALESCE(v.registration_plate, p.registration_plate) as plate,
               COALESCE(v.first_registration_date, p.first_registration_date) as first_registration_date
        FROM vehicles v
        LEFT JOIN pending_listings p ON p.vin = v.vin
        WHERE v.vin = ?
        ORDER BY p.id DESC LIMIT 1
    """, (vin,)).fetchone()

    plate = normalize_plate(payload.get("plate")) or (row["plate"] if row else None)
    first_reg = (payload.get("first_registration_date") or "").strip() or (row["first_registration_date"] if row else None)

    if not plate or not first_reg:
        conn.close()
        return jsonify({
            "status": "error",
            "message": "Brak numeru rejestracyjnego lub daty pierwszej rejestracji wymaganej przez CEPiK"
        }), 400

    try:
        from scripts.fetch_cepik import CepikClient, save_cepik_report
        client = CepikClient()
        report = client.fetch_vehicle_data(vin, plate, first_reg)
        if not report:
            from scripts.fetch_cepik import record_cepik_failure
            outcome = record_cepik_failure(conn, client, vin, plate)
            conn.close()
            if outcome == "error":
                return jsonify({"status": "error", "message": "Nie udało się połączyć z CEPiK, spróbuj ponownie"}), 502
            if outcome == "kept":
                return jsonify({"status": "error", "message": "Serwer CEPiK nie odnalazł rekordu dla tej tablicy i daty. "
                                                              "Zostaje poprzedni raport."}), 404
            return jsonify({
                "status": "error",
                "message": "Serwer CEPiK nie odnalazł rekordu (sprawdź zgodność tablicy i daty pierwszej rejestracji). "
                           "Tablica wróciła do weryfikacji na /plates."
            }), 404

        save_cepik_report(report, conn)
        conn.close()
        return jsonify({"status": "ok", "report": report})
    except Exception as e:
        conn.close()
        return jsonify({"status": "error", "message": str(e)}), 500


@bp.route("/api/cepik/fix/<path:vin>", methods=["POST"])
def api_cepik_fix_vin(vin):
    """Store a human-corrected plate / first registration date on the vehicle."""
    payload = request.get_json(silent=True) or {}
    plate = re.sub(r"[\s\-\.]", "", (payload.get("plate") or "")).upper()
    first_reg = (payload.get("first_registration_date") or "").strip()
    if not is_valid_registration_plate(plate):
        return jsonify({"status": "error", "message": "Niepoprawny numer rejestracyjny"}), 400
    if not is_valid_first_registration_date(first_reg):
        return jsonify({"status": "error", "message": "Niepoprawna data (RRRR-MM-DD, od 1980, nie z przyszłości)"}), 400
    conn = get_db()
    cur = conn.execute(
        "UPDATE vehicles SET registration_plate=?, first_registration_date=?, updated_at=datetime('now') WHERE vin=?",
        (plate, first_reg, vin))
    settle_vin_status(conn, vin)
    conn.commit()
    conn.close()
    if cur.rowcount == 0:
        return jsonify({"status": "error", "message": "Nie znaleziono pojazdu"}), 404
    return jsonify({"status": "ok", "plate": plate, "first_registration_date": first_reg})
