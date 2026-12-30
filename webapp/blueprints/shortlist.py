"""Dla mnie: the scored ads of the models the user is looking to buy (webapp/services/shortlist.py)."""
import time

from flask import Blueprint, current_app, make_response, render_template, request

from db import get_db
from webapp.services import deals, shortlist

bp = Blueprint("shortlist", __name__)

_CACHE = {"at": 0.0, "rows": None}
_CACHE_TTL = 300  # seconds; the scrapers add listings a few times a day


def _listings():
    """The watched models' ads of the last months (the market and the list), memoised per instance (one D1 query)."""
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
    sort = args.get("sort") if args.get("sort") in shortlist.SORTS else "score"
    range_key = args.get("km") if args.get("km") in shortlist.RANGES else "all"
    try:
        page = max(1, int(args.get("page", 1)))
    except ValueError:
        page = 1
    return model, sort, range_key, page


@bp.route("/dla-mnie")
def shortlist_page():
    """Page shell only: the list loads from /api/dla-mnie."""
    model, sort, range_key, _ = _choices(request.args)
    return render_template("shortlist.html", model=model, sort=sort, range_key=range_key, watch=shortlist.WATCH)


@bp.route("/api/dla-mnie")
def shortlist_list():
    """One page of PAGE_SIZE ads (the first one with the summary); the markers of only those cars are asked for."""
    model, sort, range_key, page = _choices(request.args)
    result = shortlist.shortlist(_listings(), model, sort, range_key)
    start = (page - 1) * shortlist.PAGE_SIZE
    shown = result["items"][start:start + shortlist.PAGE_SIZE]
    conn = get_db()
    try:
        shown = deals.add_flags(conn, shown)
    finally:
        conn.close()
    remaining = max(0, len(result["items"]) - start - len(shown))
    template = "_shortlist_list.html" if page == 1 else "_shortlist_cards.html"
    resp = make_response(render_template(template, **dict(result, items=shown), found=len(result["items"]),
                                         remaining=remaining, next_page=page + 1, model=model, sort=sort, range_key=range_key,
                                         watch=shortlist.WATCH, max_km=shortlist.MAX_KM,
                                         price_wish=shortlist.PRICE_WISH, price_show=shortlist.PRICE_SHOW,
                                         compare_days=deals.COMPARE_DAYS))
    resp.headers["Cache-Control"] = "private, max-age=60"
    return resp
