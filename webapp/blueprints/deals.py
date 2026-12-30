"""The old addresses of the Poznań page ("Okazje", then "Poznań i okolice"), now part of Dla mnie:
kept for bookmarks."""
from flask import Blueprint, redirect, request

bp = Blueprint("deals", __name__)

# The Poznań page's radius -> the Dla mnie distance choice
_RANGES = {"25": "50", "50": "50", "100": "100", "woj": "woj"}


@bp.route("/deals")
@bp.route("/poznan")
@bp.route("/api/poznan")
def deals_redirect():
    km = _RANGES.get(request.args.get("km", "50"), "50")
    return redirect(f"/dla-mnie?km={km}", code=301)
