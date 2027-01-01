import os
import random
import re
import time

from flask import Blueprint, current_app, jsonify, make_response, redirect, render_template, request, url_for
from db import get_db, is_placeholder_vin, query_batch, real_vin_sql
from webapp import _inject_notifications, invalidate_notifications
from webapp.services.scraper_logs import group_runs
from webapp.services import showcase
from webapp.services.stored_cache import stored
from webapp.services.time_to_sell import ADS_SQL as TIME_TO_SELL_ADS_SQL, time_to_sell
from webapp.helpers import (FUELS, KM_MAX, KM_MIN, KM_STEP, car_flags_sql, car_visible_sql, damage_history_sql, damaged_ad_sql,
                            fuel_filter, is_abroad, mileage_filter, script_json, trend_line)
from webapp.services.d1_usage import READS_PER_DAY, rows_read_today
from webapp.model_catalog import DEFAULT_MODEL_ID, FAMILIES, get_selection, model_menu
from webapp.regions import CITY_TO_REGION, REGION_NAMES, resolve_region

bp = Blueprint("dashboard", __name__)



_S3_CLIENT = None


def _s3():
    global _S3_CLIENT
    if _S3_CLIENT is None:
        import boto3
        _S3_CLIENT = boto3.client(
            "s3",
            endpoint_url=os.environ.get("R2_ENDPOINT_URL"),
            aws_access_key_id=os.environ.get("R2_ACCESS_KEY_ID"),
            aws_secret_access_key=os.environ.get("R2_SECRET_ACCESS_KEY"),
            region_name="auto",
        )
    return _S3_CLIENT


@bp.route("/media/<path:filename>")
def serve_media(filename):
    """Serve photo from R2 public URL / presigned URL, or local disk."""
    public = os.environ.get("R2_PUBLIC_URL")  # e.g. https://pub-xxxx.r2.dev
    if public:
        resp = redirect(f"{public.rstrip('/')}/{filename}")
    elif os.environ.get("R2_ENDPOINT_URL") and os.environ.get("R2_BUCKET_NAME"):
        url = _s3().generate_presigned_url(
            ClientMethod="get_object",
            Params={"Bucket": os.environ["R2_BUCKET_NAME"], "Key": filename},
            ExpiresIn=3600,
        )
        resp = redirect(url)
    else:
        resp = redirect(url_for("static", filename=filename))
    # Browser re-uses the redirect for 50 min (presigned URL lives 60 min)
    resp.headers["Cache-Control"] = "private, max-age=3000"
    return resp


# ─────────────────────────────────────────────────────────────────────────────
# ─────────────────────────────────────────────────────────────────────────────
# DASHBOARD
# ─────────────────────────────────────────────────────────────────────────────

@bp.route("/logs")
def logs():
    """One day of scraper logs, grouped into runs (services/scraper_logs.py), newest day first."""
    source = request.args.get("source", "")
    source = source if source in ("olx", "otomoto", "autoplac") else ""
    conn = get_db()
    # Older rows have no source: fall back to the run's list URL
    url_src = ("CASE WHEN list_url LIKE '%olx.pl%' THEN 'olx' "
               "WHEN list_url LIKE '%otomoto.pl%' THEN 'otomoto' "
               "WHEN list_url LIKE '%autoplac.pl%' THEN 'autoplac' END")
    try:
        conn.execute("SELECT source FROM scraper_logs LIMIT 1").fetchall()
        src_expr = f"COALESCE(source, {url_src})"
    except Exception:  # database not migrated yet (python db.py)
        src_expr = url_src
    newest = conn.execute("SELECT date(MAX(run_date)) FROM scraper_logs").fetchone()[0]
    day = request.args.get("day", "")
    day = day if re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) and newest and day <= newest else newest
    rows, older, newer = [], None, None
    if day:
        # Each query reads one day of rows (about 120) or one row, through idx_logs_run_date
        rows_q, older_q, newer_q = query_batch(conn, [
            (f"SELECT *, {src_expr} AS src FROM scraper_logs WHERE run_date >= ? AND run_date < date(?, '+1 day')",
             (day, day)),
            ("SELECT date(MAX(run_date)) AS d FROM scraper_logs WHERE run_date < ?", (day,)),
            ("SELECT date(MIN(run_date)) AS d FROM scraper_logs WHERE run_date >= date(?, '+1 day')", (day,)),
        ])
        rows = [dict(r) for r in rows_q if not source or r["src"] == source]
        older, newer = (q[0]["d"] if q else None for q in (older_q, newer_q))
    try:
        locks = conn.execute("SELECT locked_at, address FROM login_locks ORDER BY id DESC LIMIT 10").fetchall()
    except Exception:  # database not migrated yet
        locks = []
    # Mark as read
    conn.execute("UPDATE scraper_logs SET is_read = 1 WHERE is_read = 0")
    conn.commit()
    conn.close()
    invalidate_notifications()  # badge should drop to 0 right away
    return render_template("logs.html", runs=group_runs(rows), locks=locks, day=day, older=older, newer=newer,
                           source=source)

_CACHE = {}
_CACHE_TTL = 300  # seconds; dashboard aggregates may lag the scrapers by up to 5 minutes (each miss reads ~100k rows)


def _cached(key, fn, ttl=_CACHE_TTL):
    """Per-instance memo for the unfiltered dashboard aggregates (each D1 query is an HTTP round trip)."""
    if current_app.testing:
        return fn()
    hit = _CACHE.get(key)
    now = time.time()
    if hit and now - hit[0] < ttl:
        return hit[1]
    value = fn()
    _CACHE[key] = (now, value)
    return value


def _private_cache(resp, seconds=30):
    resp.headers["Cache-Control"] = f"private, max-age={seconds}"
    return resp


def _recent_filter(args):
    """WHERE clauses, params and the label of the active filter chosen from interactive charts."""
    filter_region = args.get("region", "").strip()
    filter_make = args.get("make", "").strip()
    filter_price = args.get("price", "").strip()
    filter_ai_plates = args.get("ai_plates", "").strip()

    wheres, params, active_filter = [], [], None
    if filter_ai_plates == "1":
        wheres.append("(SELECT 1 FROM tags t WHERE t.vin = v.vin AND t.tag IN ('photo extracted', 'AI extracted plate')) IS NOT NULL")
        active_filter = {"type": "ai_plates", "val": "1", "label": "Tablice odczytane ze zdjęcia"}
    elif filter_make:
        wheres.append("v.make = ?")
        params.append(filter_make)
        active_filter = {"type": "make", "val": filter_make, "label": f"Make: {filter_make}"}
    elif filter_price:
        norm_p = filter_price.replace("–", "-")
        if norm_p == "<100k":
            wheres.append("o.price_pln < 100000")
        elif "100" in norm_p and "200" in norm_p:
            wheres.append("o.price_pln >= 100000 AND o.price_pln < 200000")
        elif "200" in norm_p and "350" in norm_p:
            wheres.append("o.price_pln >= 200000 AND o.price_pln < 350000")
        elif "350" in norm_p and "500" in norm_p:
            wheres.append("o.price_pln >= 350000 AND o.price_pln < 500000")
        elif "500" in norm_p and "750" in norm_p:
            wheres.append("o.price_pln >= 500000 AND o.price_pln < 750000")
        elif ">750k" in norm_p or "750" in norm_p:
            wheres.append("o.price_pln >= 750000")
        active_filter = {"type": "price", "val": filter_price, "label": f"Price: {filter_price}"}
    elif filter_region:
        # The region field, 'City, Voivodeship' (autoplac, OLX), or a known city of the region
        cities_in_region = [c for c, r in CITY_TO_REGION.items() if r == filter_region]
        clauses = ["o.location_region = ?"]
        params.append(filter_region)
        if filter_region in REGION_NAMES:
            clauses.append("o.location_city LIKE ?")
            params.append(f"%, {REGION_NAMES[filter_region]}")
        if cities_in_region:
            clauses.append(f"o.location_city IN ({','.join('?' for _ in cities_in_region)})")
            params.extend(cities_in_region)
        wheres.append("(" + " OR ".join(clauses) + ")")
        reg_name = REGION_NAMES.get(filter_region, filter_region)
        active_filter = {"type": "region", "val": filter_region, "label": f"Voivodeship: {reg_name} ({filter_region})"}
    return wheres, params, active_filter


@bp.route("/")
def dashboard():
    """Page shell only: no database work here. The sections load from /api/dashboard/*."""
    _, _, active_filter = _recent_filter(request.args)
    return render_template("dashboard.html", active_filter=active_filter)


def _load_summary():
    conn = get_db()
    # One pass over the sightings for every figure (it was five), plus the cars with no sighting
    s = conn.execute("""
        SELECT
            SUM(o.excluded_reason IS NULL)                                                           AS total_obs,
            COUNT(DISTINCT CASE WHEN o.excluded_reason IS NULL AND o.removed_at IS NULL
                                THEN o.source_listing_id END)                                       AS active_obs,
            COUNT(DISTINCT CASE WHEN o.excluded_reason IS NULL THEN o.source_listing_id END)        AS unique_ads,
            AVG(CASE WHEN o.excluded_reason IS NULL AND o.removed_at IS NULL AND o.price_pln > 0
                      AND NOT """ + damaged_ad_sql("o") + """ THEN o.price_pln END)                  AS avg_price,
            (SELECT COUNT(*) FROM vehicles WHERE """ + real_vin_sql() + """)                                AS total_vins
        FROM listing_observations o
    """).fetchone()
    stats = {
        "total_vins":       s["total_vins"],
        "total_obs":        s["total_obs"],
        "active_obs":       s["active_obs"],
        "unique_ads":       s["unique_ads"],
        "avg_price":        round(s["avg_price"]) if s["avg_price"] else 0,
    }
    conn.close()
    return {"stats": stats}


def _otomoto_session():
    """The newest run's Otomoto session state when it is not ok (for the banner), else None.

    Read on every load, outside the cached aggregates, so new cookies clear the banner at once.
    Newest id first, it stops at the first run that reported a state: a few rows (ordered by
    run_date it scanned the whole log, ~5.6k rows)."""
    conn = get_db()
    try:
        sess = conn.execute(
            "SELECT session_status, run_date FROM scraper_logs "
            "WHERE session_status IS NOT NULL AND session_status != '' ORDER BY id DESC LIMIT 1"
        ).fetchone()
    except Exception:  # column not migrated yet
        sess = None
    finally:
        conn.close()
    return dict(sess) if sess and sess["session_status"] != "ok" else None


# Aggregates kept in the database (webapp.services.stored_cache) for hours: a cold instance reads
# one row instead of recomputing (~20k-60k rows read each time)
SUMMARY_TTL_S = 3 * 3600
CHARTS_TTL_S = 24 * 3600   # a recompute reads ~90k D1 rows (the weekly chart most of them)
TIME_TO_SELL_TTL_S = 6 * 3600   # the /models "Jak szybko schodzą ogłoszenia" card, per model and filters
SHOWCASE_TTL_S = 24 * 3600   # a rebuild reads about one row per sighting (~80k D1 rows)


@bp.route("/api/dashboard/summary")
def dashboard_summary():
    stats = _cached("summary", lambda: stored("dashboard_summary", SUMMARY_TTL_S, _load_summary))["stats"]
    resp = make_response(render_template("_dashboard_summary.html", stats=stats, otomoto_session=_otomoto_session()))
    return _private_cache(resp)


@bp.route("/api/d1_usage")
def d1_usage():
    """Warning bar for the dashboard: empty unless today's D1 reads are past half of the daily limit
    (or cannot be read: no token). Costs no D1 reads."""
    rows = rows_read_today()
    share = 100 * rows / READS_PER_DAY if rows is not None else 0
    return _private_cache(make_response(render_template("_d1_usage.html", rows=rows or 0, share=share)), seconds=300)


# Price chart buckets, by upper bound (None: no bound)
PRICE_RANGES = [("<100k", 100000), ("100–200k", 200000), ("200–350k", 350000), ("350–500k", 500000),
                ("500–750k", 750000), (">750k", None)]


def _price_range(price):
    return next(label for label, bound in PRICE_RANGES if bound is None or price < bound)


def _load_charts():
    conn = get_db()
    makes_dist = conn.execute("""
        SELECT make, COUNT(*) AS cnt FROM vehicles v
        WHERE vin_status != 'placeholder' AND """ + car_visible_sql() + """
        GROUP BY make ORDER BY cnt DESC LIMIT 12
    """).fetchall()

    # The active ads, one row each with its newest sighting: one index row per ad, where the price and
    # region charts used to read every sighting ever (about 150k rows, most of a 390k-row recompute)
    active = conn.execute("""
        SELECT p.vin, o.price_pln, o.location_region, o.location_city,
               """ + damaged_ad_sql("p") + """ AS damaged
        FROM pending_listings p
        JOIN listing_observations o ON o.id = (
            SELECT x.id FROM listing_observations x
            WHERE x.source = p.source AND x.source_listing_id = p.source_listing_id
            ORDER BY x.observed_at DESC, x.id DESC LIMIT 1)
        WHERE p.status = 'approved' AND p.is_listing_active = 1 AND p.import_offer = 0
          AND o.removed_at IS NULL AND o.excluded_reason IS NULL
    """).fetchall()

    # Observations per week for the last 12 weeks
    weekly = conn.execute("""
        SELECT strftime('%Y-W%W', observed_at) AS week, COUNT(*) AS cnt
        FROM listing_observations
        WHERE excluded_reason IS NULL AND observed_at >= datetime('now', '-84 days')
        GROUP BY week ORDER BY week
    """).fetchall()
    conn.close()

    price_vins, region_vins = {}, {}
    for r in active:
        if r["price_pln"] and r["price_pln"] > 0 and not r["damaged"]:
            price_vins.setdefault(_price_range(r["price_pln"]), set()).add(r["vin"])
        reg = resolve_region(r["location_region"], r["location_city"])
        if reg:
            region_vins.setdefault(reg, set()).add(r["vin"])
    prices = [{"rng": label, "cnt": len(price_vins[label])} for label, _ in PRICE_RANGES if label in price_vins]

    return {
        "makes": [dict(r) for r in makes_dist],
        "prices": prices,
        "weekly": [dict(r) for r in weekly],
        "map": [["State", "Observations"]] + [[k, len(v)] for k, v in region_vins.items()],
    }


@bp.route("/api/dashboard/charts")
def dashboard_charts():
    return _private_cache(jsonify(_cached("charts", lambda: stored("dashboard_charts", CHARTS_TTL_S, _load_charts))))


def _load_showcase():
    conn = get_db()
    try:
        return showcase.build(conn)
    finally:
        conn.close()


def _showcase_data():
    """The showcase's numbers: one stored row, rebuilt once a day (the dashboard and a make's overview)."""
    return _cached("showcase", lambda: stored("dashboard_showcase", SHOWCASE_TTL_S, _load_showcase))


def _shuffle_picks(data):
    """A few ads of the selection (showcase.picks), drawn anew on every view: the first is shown large,
    the rest by their points. A row stored before the selection existed keeps its five."""
    pool = data.get("picks") or [p for p in (data.get("car_of_day"), *data.get("runners", [])) if p]
    chosen = random.sample(pool, min(showcase.PICKS_SHOWN, len(pool)))
    return {**data, "car_of_day": chosen[0] if chosen else None,
            "runners": sorted(chosen[1:], key=lambda p: -p["points"])}


@bp.route("/api/dashboard/showcase")
def dashboard_showcase():
    """Z naszej selekcji, Garaż modeli, Historie aut, Rzadkości: one stored row, rebuilt once a day;
    the selection is drawn on every view, so the browser does not keep the section."""
    data = _shuffle_picks(_showcase_data())
    return _private_cache(make_response(render_template("_dashboard_showcase.html", s=data)), seconds=0)


@bp.route("/api/dashboard/recent")
def dashboard_recent():
    wheres, params, active_filter = _recent_filter(request.args)
    sql = """
        SELECT v.vin, v.make, v.model, v.variant, v.model_id, v.year, v.power_hp, v.vin_status, v.photo, v.registration_plate,
               o.price_pln, o.mileage_km, o.location_city, o.location_region, o.source, o.source_method, o.observed_at, o.source_url,
               """ + car_flags_sql("v") + """
        FROM listing_observations o
        JOIN vehicles v ON o.vin = v.vin
    """
    # Show each VIN once, by its newest observation (display only; history stays in the DB).
    # The filter then applies to that newest observation, so a car that moved isn't listed in its old region.
    wheres = ["o.excluded_reason IS NULL",
              "NOT EXISTS (SELECT 1 FROM listing_observations n WHERE n.vin = o.vin AND n.excluded_reason IS NULL "
              "AND (n.observed_at > o.observed_at OR (n.observed_at = o.observed_at AND n.id > o.id)))"] + wheres
    sql += " WHERE " + " AND ".join(wheres)
    limit = 50 if active_filter else 10
    sql += f" ORDER BY o.observed_at DESC LIMIT {limit}"

    conn = get_db()
    rows = conn.execute(sql, params).fetchall()
    conn.close()
    recent = []
    for r in rows:
        d = dict(r)
        reg = resolve_region(d.get("location_region"), d.get("location_city")) or ""
        d["region"] = reg
        d["region_name"] = REGION_NAMES.get(reg, "")
        recent.append(d)
    return _private_cache(make_response(render_template("_dashboard_recent.html", recent=recent)))


@bp.route("/api/badges")
def badges():
    """Navbar counters, fetched after paint so no page waits on them."""
    return _private_cache(jsonify(_inject_notifications()), 10)


# ─────────────────────────────────────────────────────────────────────────────
# MODEL ANALYTICS
# ─────────────────────────────────────────────────────────────────────────────

def _make_overview(make):
    """/models?make=BMW: the make's models and their generations with the dashboard's market numbers
    (showcase.garage, stored once a day, so the page reads next to nothing). One analysis of every car
    of a make would read the whole database and mix an M2's prices with an M8's."""
    menu = model_menu()
    group = next((g for g in menu if g["make"] == make), None)
    if not group:
        return redirect(url_for("dashboard.model_analytics"))
    data = _showcase_data()
    garage = {g["id"]: g for g in data.get("garage", [])}
    families = []
    for f in group["families"]:
        rows = [garage[g["id"]] for g in FAMILIES[f["id"]] if g["id"] in garage]
        families.append({**f, "rows": rows, "count": sum(r["count"] for r in rows)})
    return render_template("model_make.html", menu=menu, make=make, asof=data.get("asof"),
                           families=[f for f in families if f["rows"]],
                           quiet=[f for f in families if not f["rows"]])


@bp.route("/models")
def model_analytics():
    make = request.args.get("make")
    if make and "model" not in request.args:
        return _make_overview(make)
    conn = get_db()

    selected_id = request.args.get("model", DEFAULT_MODEL_ID)
    # A generation, or a model with all its generations (model_catalog.get_selection)
    current_model = get_selection(selected_id) or get_selection(DEFAULT_MODEL_ID)

    # Strict query matching this exact generation - NO loose cross-model fallback!
    # Cars with a stored model_id are matched by it; only cars not yet assigned
    # fall back to the catalog rule (so 981 and 718 Caymans stop overlapping).
    base_sql = """
        SELECT v.*, 
               o.price_pln, o.mileage_km, o.location_city, o.location_region, o.observed_at, o.source_url, o.title,
               """ + damaged_ad_sql("o") + """ AS sold_damaged,
               """ + damage_history_sql("v") + """ AS damage_history,
               """ + car_flags_sql("v") + """
        FROM vehicles v
        -- The car's newest priced sighting, found through idx_obs_vin_observed (a few index rows per
        -- car). Numbering every sighting in the database to pick these read ~90k rows a page.
        LEFT JOIN listing_observations o ON o.id = (
            SELECT x.id FROM listing_observations x
            WHERE x.vin = v.vin AND x.price_pln > 0 AND x.excluded_reason IS NULL
            ORDER BY x.observed_at DESC, x.id DESC LIMIT 1)
        WHERE {condition} AND """ + car_visible_sql() + """
    """
    rule = current_model['where']
    # Fuel and mileage chosen on the page: every number below (statistics, charts, table) follows. The
    # model is chosen already, so its engine size says nothing more (no engine size filter here).
    fuel, fuel_conds, fuel_params = fuel_filter(request.args)
    km_from, km_to = mileage_filter(request.args)
    extra = "".join(f" AND {c}" for c in fuel_conds)
    ids = current_model["ids"]
    condition = f"(v.model_id IN ({', '.join('?' * len(ids))}) OR (v.model_id IS NULL AND ({rule}))){extra}"
    rows = conn.execute(base_sql.format(condition=condition), (*ids, *fuel_params)).fetchall()
    # Newest observation first (the page's default sort; the table headers re-sort in the browser)
    vehicles = sorted((dict(r) for r in rows), key=lambda v: v.get("observed_at") or "", reverse=True)
    # Mileage of the car's newest priced sighting; a car without one does not pass a mileage limit
    if km_from is not None or km_to is not None:
        vehicles = [v for v in vehicles if v.get("mileage_km") is not None
                    and (km_from is None or v["mileage_km"] >= km_from) and (km_to is None or v["mileage_km"] <= km_to)]
    # Cars without a VIN (ads that give none) are shown on ?vin=all. Left out by default: without a VIN
    # one car listed on two sites cannot be told from two cars, so they may count twice.
    with_no_vin = request.args.get("vin") == "all"
    for v in vehicles:
        v["no_vin"] = is_placeholder_vin(v["vin"])
    no_vin_count = sum(v["no_vin"] for v in vehicles)
    if not with_no_vin:
        vehicles = [v for v in vehicles if not v["no_vin"]]
    vin_args = {k: val for k, val in request.args.items() if k != "vin"}
    vin_links = {"vin": url_for("dashboard.model_analytics", **vin_args),
                 "all": url_for("dashboard.model_analytics", **vin_args, vin="all")}

    # Annotate region codes and names for mapping & filtering
    region_counts = {}
    for v in vehicles:
        reg = resolve_region(v.get("location_region"), v.get("location_city"))
        if reg:
            if not is_abroad(v):
                region_counts[reg] = region_counts.get(reg, 0) + 1
            v["region"] = reg
            v["region_name"] = REGION_NAMES.get(reg, reg)
        else:
            v["region"] = ""
            v["region_name"] = ""

    # Prices of damaged cars (sold as damaged, or with damage in their history) say little about
    # the market: left out of the charts and averages. A damaged car from the USA or Canada is not
    # in Poland yet (is_abroad): left out of every statistic, it stays in the table.
    for v in vehicles:
        v["sold_damaged"] = v.get("sold_damaged") or v.get("damage_history")
    in_poland = [v for v in vehicles if not is_abroad(v)]
    prices = [v["price_pln"] for v in in_poland if v.get("price_pln") and not v.get("sold_damaged")]
    mileages = [v["mileage_km"] for v in in_poland if v.get("mileage_km")]

    import statistics
    stats = {
        "count": len(vehicles),
        "avg_price": round(statistics.mean(prices)) if prices else 0,
        "median_price": round(statistics.median(prices)) if prices else 0,
        "min_price": round(min(prices)) if prices else 0,
        "max_price": round(max(prices)) if prices else 0,
        "avg_mileage": round(statistics.mean(mileages)) if mileages else 0,
        "median_mileage": round(statistics.median(mileages)) if mileages else 0,
        "no_vin": no_vin_count,
    }

    # How long the ads stay up, from the same cars as the prices: in Poland, not damaged
    counted = {v["vin"] for v in in_poland if not v.get("sold_damaged")}
    # Every ad of the model is read (about as many rows as the cars' sightings): kept for a while, the
    # numbers move with the daily scraper runs
    selling = stored(f"time_to_sell:{current_model['id']}:{fuel}:{km_from}:{km_to}:{int(with_no_vin)}",
                     TIME_TO_SELL_TTL_S, lambda: time_to_sell([dict(a) for a in conn.execute(
                         TIME_TO_SELL_ADS_SQL.format(condition=condition), (*ids, *fuel_params))],
                         counted))

    # Price vs Mileage scatter data
    scatter_data = []
    for v in in_poland:
        if v.get("price_pln") and v.get("mileage_km") and not v.get("sold_damaged"):
            scatter_data.append({
                "x": v["mileage_km"],
                "y": v["price_pln"],
                "vin": v["vin"],
                "year": v.get("year", ""),
                "title": v.get("title") or (f"{v['make']} {v['model']}"),
                "url": f"/vehicle/{v['vin']}",
                "no_vin": v["no_vin"],
            })

    # Price brackets (5 bins)
    hist_labels = []
    hist_counts = []
    if prices and len(prices) >= 2 and max(prices) > min(prices):
        min_p, max_p = min(prices), max(prices)
        step = (max_p - min_p) / 5
        bins = [min_p + step * i for i in range(6)]
        for i in range(5):
            b_start = round(bins[i] / 1000) * 1000
            b_end = round(bins[i+1] / 1000) * 1000
            label = f"{b_start//1000}k–{b_end//1000}k"
            cnt = sum(1 for p in prices if bins[i] <= p < bins[i+1] or (i == 4 and p == max_p))
            hist_labels.append(label)
            hist_counts.append(cnt)
    elif prices:
        hist_labels = [f"{round(prices[0]/1000)}k"]
        hist_counts = [len(prices)]

    # Regional Poland map data for this model
    map_data = [["State", "Listings"]] + [[k, v] for k, v in region_counts.items()]

    # Year breakdown
    year_counts = {}
    for v in in_poland:
        y = v.get("year")
        if y:
            year_counts[y] = year_counts.get(y, 0) + 1
    sorted_years = sorted(year_counts.keys())
    year_data = [{"year": str(y), "cnt": year_counts[y]} for y in sorted_years]

    conn.close()

    return render_template(
        "model_analytics.html",
        menu=model_menu(),
        selected_model=current_model,
        fuel=fuel, fuels=FUELS, km_from=km_from, km_to=km_to, km_min=KM_MIN, km_max=KM_MAX, km_step=KM_STEP,
        stats=stats,
        selling=selling,
        vehicles=vehicles,
        with_no_vin=with_no_vin, vin_links=vin_links,
        scatter_data=script_json(scatter_data),
        scatter_trend=script_json(trend_line([(d["x"], d["y"]) for d in scatter_data])),
        hist_labels=script_json(hist_labels),
        hist_counts=script_json(hist_counts),
        map_data=script_json(map_data),
        year_data=script_json(year_data),
    )
