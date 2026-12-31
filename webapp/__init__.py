"""SportsCar DB web app: Flask app factory and blueprint registration."""
import hashlib
import json
import os
import time
from datetime import timedelta

from flask import Flask

from db import car_label, get_db
from webapp.services import r2
from webapp.regions import location
from webapp.model_catalog import display_name
from webapp.helpers import IS_PRODUCTION, LEMON_TAG, LEMON_TITLE, ROOT_DIR, came_from, is_abroad, is_plausible_vin, is_valid_registration_plate, plain_text


_NOTIF_CACHE = {"at": 0.0, "data": None}
_NOTIF_TTL = 60  # seconds


def _static_version(filename):
    """Short content hash of a static file, used to bust browser/CDN caches when it changes."""
    try:
        with open(os.path.join(ROOT_DIR, "static", filename), "rb") as f:
            return hashlib.md5(f.read()).hexdigest()[:8]
    except OSError:
        return "0"


def invalidate_notifications():
    """Drop the cached badge counts (call after marking logs read / reviewing plates)."""
    _NOTIF_CACHE["data"] = None


def _inject_notifications():
    now = time.time()
    if _NOTIF_CACHE["data"] is not None and now - _NOTIF_CACHE["at"] < _NOTIF_TTL:
        return _NOTIF_CACHE["data"]
    unread_count = 0
    plates_count = 0
    try:
        conn = get_db()
        # The bell counts only the runs that went wrong (error, partial): a successful run is no news
        row = conn.execute("""
            SELECT (SELECT COUNT(*) FROM scraper_logs WHERE is_read = 0 AND status <> 'success') AS unread,
                   (SELECT COUNT(*) FROM plate_review_queue WHERE status = 'pending') AS plates
        """).fetchone()
        conn.close()
        if row:
            unread_count, plates_count = row["unread"] or 0, row["plates"] or 0
    except Exception:
        pass
    data = dict(unread_notifications_count=unread_count, pending_plates_count=plates_count)
    _NOTIF_CACHE.update(at=now, data=data)
    return data


def thousands(n):
    """A number the Polish way, thousands set apart by a space ("116 999"); anything else as it is."""
    try:
        return f"{float(n):,.0f}".replace(",", " ")
    except (TypeError, ValueError):
        return n


# Gearbox values as stored (the scrapers' English, older rows' Polish) and as shown
GEARBOXES = {"automatic": "automat", "automatyczna": "automat", "manual": "manual", "manualna": "manual",
             "semi-auto": "półautomat"}


def gearbox(value):
    return GEARBOXES.get(str(value or "").strip().lower(), value)


def media_url(path):
    """URL for a stored photo, loaded by the browser straight from R2: the public bucket URL
    with R2_PUBLIC_URL, else a presigned link made here (webapp.services.r2, no network).
    Only without R2 (local development) does it go through the /media route."""
    if not path:
        return ""
    public = os.environ.get("R2_PUBLIC_URL")
    if public:
        return f"{public.rstrip('/')}/{path}"
    return r2.presigned_url(path) or f"/media/{path}"


HEAVY_REQUEST_ROWS = 20000  # rows read by one request worth a line in the log


def _forget_counts_after_changes(app):
    """Any change that went through (a POST from a page, a scraper or a CEPiK lookup) drops the
    Weryfikacja tab counters, so they are counted again on the next visit. Changes made by the review
    MCP server outside the app wait for the counters' TTL (verification.COUNTS_TTL_S)."""
    from flask import request

    @app.after_request
    def _forget_verify_counts(response):
        if request.method not in ("GET", "HEAD", "OPTIONS") and response.status_code < 400:
            from webapp.services.stored_cache import forget
            from webapp.services.verification import COUNTS_KEY
            forget(COUNTS_KEY)
        return response


def _count_rows_read(app):
    """Every response says how many rows D1 read for it (X-D1-Rows-Read), and heavy requests are
    logged with their path, so whatever eats the daily read limit (5M rows on the free plan)
    can be found in the Vercel logs."""
    from flask import request
    from db import ROWS_READ

    @app.before_request
    def _reset_rows_read():
        ROWS_READ.reset()

    @app.after_request
    def _report_rows_read(response):
        n = ROWS_READ.count
        response.headers["X-D1-Rows-Read"] = str(n)
        if n >= HEAVY_REQUEST_ROWS:
            print(f"[d1] {n} rows read: {request.method} {request.path}", flush=True)
        return response


def create_app() -> Flask:
    app = Flask(
        __name__,
        template_folder=os.path.join(ROOT_DIR, "templates"),
        static_folder=os.path.join(ROOT_DIR, "static"),
    )

    app.secret_key = os.environ.get("SECRET_KEY")
    if not app.secret_key:
        if IS_PRODUCTION and os.environ.get("ADMIN_PASSWORD"):
            # A known fallback key would let anyone forge a logged-in session
            raise RuntimeError("SECRET_KEY must be set in production")
        app.secret_key = "fallback-dev-secret-key"
    # Lax blocks cross-site POSTs from carrying the session cookie (CSRF mitigation)
    app.config.update(
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SECURE=IS_PRODUCTION,
        PERMANENT_SESSION_LIFETIME=timedelta(days=30),
    )

    app.jinja_env.filters["fromjson"] = json.loads
    app.jinja_env.filters["plain_text"] = plain_text
    app.jinja_env.filters["car_label"] = car_label
    app.jinja_env.filters["num"] = thousands
    app.jinja_env.filters["gearbox"] = gearbox
    app.jinja_env.tests["plausible_vin"] = is_plausible_vin
    app.jinja_env.tests["valid_plate"] = is_valid_registration_plate
    app.jinja_env.globals["media_url"] = media_url
    app.jinja_env.globals["display_name"] = display_name
    app.jinja_env.globals["location"] = location
    app.jinja_env.globals["is_abroad"] = is_abroad
    app.jinja_env.globals["came_from"] = came_from
    app.jinja_env.globals["LEMON_TAG"] = LEMON_TAG
    app.jinja_env.globals["LEMON_TITLE"] = LEMON_TITLE
    app.jinja_env.globals["css_version"] = _static_version("style.css")
    app.jinja_env.globals["showcase_css_version"] = _static_version("showcase.css")

    from webapp.blueprints import api, auth, cepik, dashboard, deals, plates, review, shortlist, vehicles
    for module in (auth, dashboard, deals, shortlist, vehicles, review, plates, cepik, api):
        app.register_blueprint(module.bp)

    _count_rows_read(app)
    _forget_counts_after_changes(app)

    return app
