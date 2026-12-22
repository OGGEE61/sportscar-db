"""Dla mnie: the ads of the models the user is looking to buy (webapp/services/shortlist.py)."""
import time

from flask import Blueprint, current_app, make_response, render_template, request

from db import get_db
from webapp.services import deals, shortlist

bp = Blueprint("shortlist", __name__)

_CACHE = {"at": 0.0, "rows": None}
_CACHE_TTL = 300  # seconds; the scrapers add listings a few times a day


def _listings():
    """The watched models' active ads, memoised per instance (one D1 query)."""
    if current_app.testing:
        conn = get_db()
        try:
            return shortlist.load_listings(conn)
        finally:
            conn.close()
    now = time.time()
    if _CACHE["rows"] is None or now - _CACHE["at"] > _CACHE_TTL:
        conn = get_db()
        try:
            _CACHE.update(rows=shortlist.load_listings(conn), at=now)
        finally:
            conn.close()
    return _CACHE["rows"]


def _choices(args):
    model = args.get("model") if args.get("model") in shortlist.WATCH_KEYS else "all"
    sort = args.get("sort") if args.get("sort") in shortlist.SORTS else "new"
    return model, sort


@bp.route("/dla-mnie")
def shortlist_page():
    """Page shell only: the list loads from /api/dla-mnie."""
    model, sort = _choices(request.args)
    return render_template("shortlist.html", model=model, sort=sort, watch=shortlist.WATCH)


@bp.route("/api/dla-mnie")
def shortlist_list():
    model, sort = _choices(request.args)
    result = shortlist.shortlist(_listings(), model, sort)
    conn = get_db()
    try:
        result["items"] = deals.add_flags(conn, result["items"])
    finally:
        conn.close()
    resp = make_response(render_template("_shortlist_list.html", **result, model=model, sort=sort, watch=shortlist.WATCH,
                                         max_km=shortlist.MAX_KM, price_wish=shortlist.PRICE_WISH,
                                         price_show=shortlist.PRICE_SHOW))
    resp.headers["Cache-Control"] = "private, max-age=60"
    return resp
