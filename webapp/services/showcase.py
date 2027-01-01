"""The dashboard's showcase: Auto dnia, Garaż modeli, Historie aut and Rzadkości.

build() reads every ad's sightings (one grouped pass over listing_observations), the active ads with
their text and the cars, and returns one JSON-able dict. The dashboard keeps it in app_cache for a
day (stored_cache), so a visit reads one row; a rebuild reads about as many rows as there are
sightings.

- Z naszej selekcji: the PICK_POOL active ads with the most points (price under the market median of its model and
  year, low mileage per year, rarities (webapp.services.rarity), a CEPiK report. Damaged cars,
  North American imports (presumed damaged) and lemons are left out.
- Garaż modeli: per model, the active ads, their median price, a 12-week trend of the median, how
  many days an ad usually stays up, the share of North American imports and of damaged cars.
- Historie aut: cars that came back to the market after a break, chapter by chapter.
- Rzadkości: active ads with a pearl (rarity.PEARLS): a limited edition, a full restoration, an army car or
  a paint made to order.
- Ciekawe kolory: active ads whose car has an unusual body colour (green, purple, orange, brown...)
  as its photo shows it (vehicles.paint_*, read by scripts/maintenance/scan_paint.py), whatever the
  price; each colour in turn, the rarest first.
"""
import re
import statistics
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from webapp.helpers import LEMON_TAG
from webapp.model_catalog import STANDARD_MODELS
from webapp.services.rarity import (
    EDITION,
    HALO_MIN_PRICE,
    HISTORY,
    PAINT,
    PEARLS,
    ad_text,
    rarities,
)

OVERSEAS = ("USA", "Kanada", "USA/Kanada")
MIN_PRICE = 10000           # below this an ad's price is a placeholder ("1 zł", a monthly rate)
MARKET_DAYS = 120           # the market median reads the ads seen in this many days
MIN_MARKET_ADS = 4
TREND_WEEKS = 12
GONE_DAYS = 180             # "days on the market" reads the ads that disappeared in this window
MIN_GONE_ADS = 3
CHAPTER_GAP_DAYS = 14       # ads of one car further apart than this are separate times on the market
MIN_STORY_DAYS = 60
MAX_STORY_SPREAD = 1.6      # a story whose prices differ more than this has a mistyped price
PICK_POOL = 20              # the selection: the ads with the most points; each page view shows a few of them
PICKS_SHOWN = 5
PEARL_POINTS = {EDITION: 3, HISTORY: 3, PAINT: 2}   # Auto dnia: a pearl (rarity.PEARLS) by its kind
OPTION_POINTS = 1                       # any other tag (Merino, carbon seats, a standard M colour)
MANUAL_POINTS = 2
ACTIVE_PAGE = 300           # active ads read per query (their descriptions are long)

CATALOG = {m["id"]: m for m in STANDARD_MODELS}
PAINT_PEARLS = {"BMW Individual", "Paint to Sample", "Lakier Manufaktur", "Audi exclusive"}
# Ciekawe kolory: the colours shown (scan_paint.COLORS) and their swatch; a wrap or a colour the
# model was unsure of is left out.
COLOR_HEX = {"zielony": "#2f7d4a", "fioletowy": "#6d3fa0", "pomarańczowy": "#ea6a1a", "żółty": "#f2c318",
             "złoty": "#c8a24a", "brązowy": "#6f4a2f", "beżowy": "#d6c3a0", "bordowy": "#7a1f2b",
             "błękitny": "#5aaee0", "różowy": "#e56b9f"}
MIN_PAINT_CONFIDENCE = 0.7
# Ex-army cars (a G-Class in matte olive or camouflage) are not the colours this section is for.
MILITARY_SHADE = re.compile(r"wojsk|moro|kamufla|maskuj|militar", re.IGNORECASE)
G_CLASS = {"g_w460", "g_w461", "g_w463", "g55_w463"}
COLOR_CARDS = 12

# One row per ad: when it was first and last seen, when it disappeared (NULL while any sighting is
# live), its prices as "date=price" pairs, its mileage range and seller.
LISTINGS_SQL = """
SELECT source, source_listing_id, MAX(vin) AS vin,
       MIN(COALESCE(first_seen_at, observed_at)) AS first_seen,
       MAX(COALESCE(last_seen_at, observed_at)) AS last_seen,
       CASE WHEN SUM(removed_at IS NULL) = 0 THEN MAX(removed_at) END AS removed_at,
       MAX(excluded_reason IS NOT NULL) AS excluded,
       MIN(NULLIF(mileage_km, 0)) AS km_first, MAX(mileage_km) AS km_last,
       MAX(COALESCE(seller_id, seller_name, '')) AS seller,
       GROUP_CONCAT(substr(observed_at, 1, 10) || '=' || CAST(price_pln AS INTEGER)) AS prices
FROM listing_observations
WHERE price_pln > 0
GROUP BY source, source_listing_id
"""

ACTIVE_SQL = """
SELECT id, vin, source, source_listing_id, make, model, variant, year, model_id, raw_title, raw_description,
       equipment, transmission, price_pln, mileage_km, location_city, source_url, scraped_at, power_hp,
       past_damage, local_photo
FROM pending_listings
WHERE id > ? AND status = 'approved' AND is_listing_active = 1 AND import_offer = 0 AND price_pln > ?
  AND vin IS NOT NULL
ORDER BY id LIMIT ?
"""


def _day(s):
    return datetime.fromisoformat(s[:10]) if s else None


def _prices(pairs):
    """'2026-10-01=250000,...' as [(date, price)] by date, a point only where the price changed
    (and the last one)."""
    points = sorted((_day(d), int(p)) for d, _, p in (x.partition("=") for x in (pairs or "").split(",")) if p)
    out = []
    for i, (d, p) in enumerate(points):
        if not out or p != out[-1][1] or i == len(points) - 1:
            out.append((d, p))
    return out


def _price_at(listing, when):
    """The ad's price as it was on that day (its first price before it was seen)."""
    price = listing["prices"][0][1]
    for d, p in listing["prices"]:
        if d > when:
            break
        price = p
    return price


def _polish_time(utc):
    """'31.12.2026 01:10' in Polish time (UTC marked when the runtime has no time zone data)."""
    try:
        return utc.replace(tzinfo=UTC).astimezone(ZoneInfo("Europe/Warsaw")).strftime("%d.%m.%Y %H:%M")
    except ZoneInfoNotFoundError:
        return utc.strftime("%d.%m.%Y %H:%M UTC")


def _load(conn):
    vehicles = {r["vin"]: dict(r) for r in conn.execute(
        "SELECT vin, car_id, make, model, variant, year, model_id, origin_market, vin_status, photo, "
        "paint_color, paint_shade, paint_finish, paint_name, paint_wrap, paint_confidence FROM vehicles")}
    damaged_cars = {r["vin"] for r in conn.execute("SELECT DISTINCT vin FROM condition_reports WHERE accident_free = 0")}
    damaged_ads = {(r["source"], r["source_listing_id"]) for r in conn.execute(
        "SELECT source, source_listing_id FROM damaged_listings WHERE dismissed = 0")}
    owners = {r["vin"]: r["total_owners"] for r in conn.execute("SELECT vin, total_owners FROM cepik_reports")}
    lemons = {r["vin"] for r in conn.execute("SELECT vin FROM tags WHERE tag = ?", (LEMON_TAG,))}

    listings = []
    for r in conn.execute(LISTINGS_SQL):
        prices = _prices(r["prices"])
        if not prices:
            continue
        v = vehicles.get(r["vin"]) or {}
        listings.append({
            "key": (r["source"], r["source_listing_id"]), "vin": r["vin"], "model_id": v.get("model_id"),
            "year": v.get("year"), "excluded": bool(r["excluded"]), "first": _day(r["first_seen"]),
            "last": _day(r["last_seen"]), "removed": _day(r["removed_at"]), "prices": prices,
            "price": prices[-1][1], "first_price": prices[0][1], "km_first": r["km_first"], "km_last": r["km_last"],
            "source": r["source"], "seller": str(r["seller"] or "").strip().lower(),
            "damaged": (r["source"], r["source_listing_id"]) in damaged_ads or r["vin"] in damaged_cars})

    active, last_id = [], 0
    while True:
        page = [dict(r) for r in conn.execute(ACTIVE_SQL, (last_id, MIN_PRICE, ACTIVE_PAGE))]
        active += page
        if len(page) < ACTIVE_PAGE:
            break
        last_id = page[-1]["id"]
    return vehicles, damaged_cars, damaged_ads, owners, lemons, listings, active


def _market(listings, now):
    """{(model_id, year): [prices]} of the clean ads seen in the last MARKET_DAYS days."""
    by_year = defaultdict(list)
    since = now - timedelta(days=MARKET_DAYS)
    for li in listings:
        if li["model_id"] and not li["excluded"] and not li["damaged"] and li["last"] >= since:
            by_year[(li["model_id"], li["year"])].append(li["price"])
    return by_year


def _by_model(by_year):
    by_model = defaultdict(list)
    for (model_id, _), prices in by_year.items():
        by_model[model_id] += prices
    return by_model


def _priced_like_the_edition(a, model_median):
    """The ad's tags without a halo edition its price cannot be (rarity.HALO_MIN_PRICE)."""
    return [(k, lab, q) for k, lab, q in a["rare"]
            if lab not in HALO_MIN_PRICE or (model_median and a["price_pln"] >= HALO_MIN_PRICE[lab] * model_median)]


def _pearl_rank(label):
    """Order of the Rzadkości list: halo editions, numbered series, other editions, paints to order."""
    if label in HALO_MIN_PRICE:
        return 5
    if label == "Limitowana":
        return 4
    return 3 if label in PEARLS and label not in PAINT_PEARLS else 2 if label in PEARLS else 0


def _market_median(by_year, model_id, year):
    same = by_year.get((model_id, year), [])
    if len(same) >= MIN_MARKET_ADS:
        return statistics.median(same), f"{len(same)} ogł. z rocznika {year}"
    if year:
        near = [p for y in (year - 1, year, year + 1) for p in by_year.get((model_id, y), [])]
        if len(near) >= MIN_MARKET_ADS:
            return statistics.median(near), f"{len(near)} ogł. z lat {year - 1}–{year + 1}"
    return None, None


def _thousands(x):
    return f"{round(x):,}".replace(",", " ")


def _day_score(a, now):
    """(points, [(points, why)]) for Auto dnia, or None when the ad cannot be the car of the day."""
    if a["damaged"] or a["overseas"] or a["lemon"] or not a["photo"]:
        return None
    parts = []
    if a["median"]:
        diff = a["price_pln"] / a["median"] - 1
        if -0.30 < diff <= -0.05:      # further below is a typo or a hidden defect, not a deal
            parts.append((3 if diff <= -0.15 else 2 if diff <= -0.10 else 1,
                          f"{abs(diff) * 100:.0f}% poniżej mediany rynku ({_thousands(a['median'])} zł, {a['median_basis']})"))
    age = max(1, now.year - (a["year"] or now.year))
    if a["mileage_km"] and a["mileage_km"] > 1000:
        per_year = a["mileage_km"] / age
        if per_year < 12000:
            parts.append((2 if per_year < 8000 else 1,
                          f"{_thousands(a['mileage_km'])} km – ok. {_thousands(per_year)} km rocznie"))
    for kind, label, _ in a["rare"]:
        if label == "Manual":
            parts.append((MANUAL_POINTS, "manualna skrzynia"))
        else:
            parts.append((PEARL_POINTS[kind] if label in PEARLS else OPTION_POINTS, label))
    if a["verified"]:
        parts.append((1, "historia potwierdzona w CEPiK"))
    return sum(p for p, _ in parts), parts


def _ad_card(a):
    return {"vin": a["vin"], "car_id": a["car_id"], "name": a["name"], "make": a["make"], "year": a["year"],
            "power_hp": a["power_hp"], "city": a["location_city"], "price": a["price_pln"], "km": a["mileage_km"],
            "photo": a["photo"], "url": a["source_url"], "source": a["source"],
            "rare": [{"kind": k, "label": lab, "quote": q} for k, lab, q in a["rare"]]}


def _paint(v):
    """The car's body paint for Ciekawe kolory, or None when it is an everyday colour, uncertain or an
    army one."""
    if (v.get("paint_color") not in COLOR_HEX or v.get("paint_wrap")
            or (v.get("paint_confidence") or 0) < MIN_PAINT_CONFIDENCE
            or MILITARY_SHADE.search(v.get("paint_shade") or "")
            or (v.get("model_id") in G_CLASS and v["paint_color"] == "zielony" and v.get("paint_finish") == "mat")):
        return None
    name, finish = v.get("paint_name"), v.get("paint_finish")
    label = name or v["paint_color"]
    if finish in ("metalik", "perła", "mat") and not re.search(r"metal|pearl|perł|frozen|matt?\b", label, re.IGNORECASE):
        label += f" · {finish}"
    return {"color": v["paint_color"], "hex": COLOR_HEX[v["paint_color"]], "shade": v.get("paint_shade"),
            "finish": finish, "name": name, "label": label, "confidence": v["paint_confidence"]}


def _colors(active):
    """(cards, legend): the ads with an unusual colour, one colour after another (the rarest colour
    first; a known paint name, then the surest answer first within a colour), and the count per colour."""
    by_color = defaultdict(list)
    for a in active:
        if a["paint"] and a["photo"]:
            by_color[a["paint"]["color"]].append(a)
    for ads in by_color.values():
        ads.sort(key=lambda a: (bool(a["paint"]["name"]), a["paint"]["confidence"], a["scraped_at"] or ""),
                 reverse=True)
    order = sorted(by_color, key=lambda c: (len(by_color[c]), c))
    cards, depth = [], 0
    while len(cards) < COLOR_CARDS and any(len(by_color[c]) > depth for c in order):
        cards += [by_color[c][depth] for c in order if len(by_color[c]) > depth]
        depth += 1
    legend = [{"color": c, "hex": COLOR_HEX[c], "count": len(by_color[c])}
              for c in sorted(by_color, key=lambda c: -len(by_color[c]))]
    return [{**_ad_card(a), "paint": a["paint"]} for a in cards[:COLOR_CARDS]], legend


def _sparkline(points, w=150, h=38):
    """SVG path of the weekly medians, whether the price went up, and the first and last median (shown
    on hover)."""
    lo, hi = min(points), max(points)
    span = (hi - lo) or 1
    xy = [(i * w / (len(points) - 1), h - 4 - (p - lo) / span * (h - 8)) for i, p in enumerate(points)]
    return {"path": " ".join(f"{'M' if i == 0 else 'L'}{x:.1f},{y:.1f}" for i, (x, y) in enumerate(xy)),
            "end": [round(xy[-1][0], 1), round(xy[-1][1], 1)], "up": points[-1] >= points[0], "w": w, "h": h,
            "first": round(points[0]), "last": round(points[-1])}


def _garage(active, listings, vehicles, now):
    by_model = defaultdict(list)
    for li in listings:
        if li["model_id"] and not li["excluded"]:
            by_model[li["model_id"]].append(li)
    ads_by_model = defaultdict(list)
    for a in active:
        if a["model_id"]:
            ads_by_model[a["model_id"]].append(a)

    garage = []
    for mid, ads in ads_by_model.items():
        prices = [a["price_pln"] for a in ads]
        trend = []
        for k in range(TREND_WEEKS - 1, -1, -1):
            end = now - timedelta(days=7 * k)
            start = end - timedelta(days=7)
            week = [_price_at(li, end) for li in by_model[mid] if li["first"] < end and li["last"] >= start]
            if week:
                trend.append(statistics.median(week))
        gone = [li for li in by_model[mid] if li["removed"] and li["removed"] >= now - timedelta(days=GONE_DAYS)]
        days = [(li["removed"] - li["first"]).days for li in gone if li["first"]]
        vins = {a["vin"] for a in ads}
        hero = max((a for a in ads if a["photo"]), key=lambda a: (len(a["rare"]), a["price_pln"]), default=None)
        cat = CATALOG.get(mid, {})
        garage.append({
            "id": mid, "name": cat.get("name") or mid, "make": cat.get("make") or ads[0]["make"],
            "years": cat.get("years", ""), "count": len(ads), "median": statistics.median(prices),
            "min": min(prices), "max": max(prices),
            "trend": _sparkline(trend) if len(trend) >= 3 else None,
            "days": statistics.median(days) if len(days) >= MIN_GONE_ADS else None,
            "overseas": sum((vehicles.get(v) or {}).get("origin_market") in OVERSEAS for v in vins) / len(vins),
            "damaged": sum(a["damaged"] for a in ads) / len(ads),
            "rare": sum(any(lab in PEARLS for _, lab, _ in a["rare"]) for a in ads),
            "photo": hero["photo"] if hero else None})
    garage.sort(key=lambda g: -g["count"])
    return garage


def _story_chart(chapters, w=520, h=120):
    """SVG shapes of a story: one line per chapter, its first price and month labelled."""
    pts = [pt for c in chapters for pt in c["prices"]]
    t0 = pts[0][0]
    tspan = (pts[-1][0] - t0).total_seconds() or 1
    lo, hi = min(p for _, p in pts), max(p for _, p in pts)
    pspan = (hi - lo) or 1

    def x(t):
        return 16 + (t - t0).total_seconds() / tspan * (w - 32)

    def y(p):
        return h - 22 - (p - lo) / pspan * (h - 44)

    shapes = []
    for i, c in enumerate(chapters):
        t, p = c["prices"][0]
        if len(c["prices"]) == 1:
            path = f"M{x(t) - 3:.1f},{y(p):.1f} L{x(t) + 3:.1f},{y(p):.1f}"
        else:
            path = " ".join(f"{'M' if j == 0 else 'L'}{x(tt):.1f},{y(pp):.1f}" for j, (tt, pp) in enumerate(c["prices"]))
        shapes.append({"cls": f"ch{i % 4}", "path": path, "x": round(x(t), 1), "y": round(y(p), 1),
                       "label": f"{p // 1000}k", "date": t.strftime("%m.%y")})
    return {"w": w, "h": h, "shapes": shapes}


def _stories(listings, vehicles, damaged_cars, owners, now):
    per_vin = defaultdict(list)
    for li in listings:
        v = vehicles.get(li["vin"])
        if v and not li["excluded"] and v.get("vin_status") != "placeholder":
            per_vin[li["vin"]].append(li)

    stories = []
    for vin, lis in per_vin.items():
        lis.sort(key=lambda li: li["first"])
        chapters = []
        for li in lis:
            if chapters and (li["first"] - chapters[-1]["last"]).days < CHAPTER_GAP_DAYS:
                c = chapters[-1]        # the same time on the market, on another site or in a new ad
                c["prices"] = sorted(c["prices"] + li["prices"])
                c["removed"] = li["removed"] if li["last"] >= c["last"] else c["removed"]
                c["last"] = max(c["last"], li["last"])
                c["price"] = c["prices"][-1][1]
                c["km_last"] = max(c["km_last"] or 0, li["km_last"] or 0) or None
                c["sellers"].add(li["seller"])
                continue
            chapters.append({**li, "sellers": {li["seller"]}})
        if len(chapters) < 2:
            continue
        span = (lis[-1]["last"] - lis[0]["first"]).days
        prices = [p for c in chapters for _, p in c["prices"]]
        if span < MIN_STORY_DAYS or max(prices) > MAX_STORY_SPREAD * min(prices):
            continue
        new_seller = any(c["sellers"] - {""} and not (c["sellers"] & chapters[i]["sellers"])
                         for i, c in enumerate(chapters[1:]))
        live = any(not li["removed"] for li in lis) and lis[-1]["last"] >= now - timedelta(days=10)
        change = chapters[-1]["price"] - chapters[0]["first_price"]
        km = (chapters[-1]["km_last"] or 0) - (chapters[0]["km_first"] or 0)
        damaged = vin in damaged_cars or any(li["damaged"] for li in lis)
        v = vehicles[vin]
        score = (len(chapters) * 2 + min(span / 30, 4) + (3 if live else 0) + min(abs(change) / 10000, 4)
                 + (3 if new_seller else 0) - (1 if damaged or v.get("origin_market") in OVERSEAS else 0))
        cat = CATALOG.get(v.get("model_id"), {})
        stories.append({
            "score": score, "vin": vin, "car_id": v.get("car_id"),
            "name": f"{cat.get('name') or ' '.join(filter(None, (v.get('make'), v.get('model'))))} {v.get('year') or ''}".strip(),
            "photo": v.get("photo"), "times": len(chapters), "span": span, "live": live, "change": change,
            "km": km, "new_seller": new_seller, "owners": owners.get(vin), "damaged": damaged,
            "chart": _story_chart(chapters),
            "chapters": [{"first": c["first"].strftime("%d.%m.%Y"), "first_price": c["first_price"], "price": c["price"],
                          "km": c["km_last"], "source": c["source"],
                          "removed": c["removed"].strftime("%d.%m") if c["removed"] else None} for c in chapters]})
    stories.sort(key=lambda s: -s["score"])
    return stories


def build(conn, now=None):
    now = now or datetime.now(UTC).replace(tzinfo=None)
    vehicles, damaged_cars, damaged_ads, owners, lemons, listings, rows = _load(conn)
    market = _market(listings, now)
    model_medians = {m: statistics.median(ps) for m, ps in _by_model(market).items()}

    newest = {}         # a car with ads on two sites is shown once, by its newest ad
    for a in sorted(rows, key=lambda a: a["scraped_at"] or ""):
        if a["vin"] in vehicles:
            newest[a["vin"]] = a
    active = []
    for a in newest.values():
        v = vehicles[a["vin"]]
        a["model_id"] = a["model_id"] or v.get("model_id")
        a["year"] = a["year"] or v.get("year")
        a["rare"] = rarities(a["make"], ad_text(a["raw_title"], a["raw_description"], a["equipment"]), a["transmission"])
        a["photo"] = a["local_photo"] or v.get("photo")
        a["car_id"] = v.get("car_id")
        a["verified"] = v.get("vin_status") == "verified"
        a["overseas"] = v.get("origin_market") in OVERSEAS
        a["lemon"] = a["vin"] in lemons
        a["damaged"] = (bool(a["past_damage"]) or a["vin"] in damaged_cars
                        or (a["source"], a["source_listing_id"]) in damaged_ads)
        a["name"] = CATALOG.get(a["model_id"], {}).get("name") or " ".join(
            filter(None, (a["make"], a["model"], a["variant"])))
        a["median"], a["median_basis"] = _market_median(market, a["model_id"], a["year"])
        a["rare"] = _priced_like_the_edition(a, model_medians.get(a["model_id"]))
        a["paint"] = _paint(v)
        active.append(a)

    scored = sorted(((s, a) for a in active if (s := _day_score(a, now))),
                    key=lambda x: (-x[0][0], -(x[1]["price_pln"] or 0)))
    picks = [{**_ad_card(a), "points": pts, "why": [{"points": p, "text": t} for p, t in parts]}
             for (pts, parts), a in scored[:PICK_POOL]]

    stories = _stories(listings, vehicles, damaged_cars, owners, now)

    rare = [a for a in active if a["photo"] and any(lab in PEARLS for _, lab, _ in a["rare"])]
    rare.sort(key=lambda a: (sum(_pearl_rank(lab) for _, lab, _ in a["rare"]), a["price_pln"]), reverse=True)
    colors, color_legend = _colors(active)
    legend = defaultdict(int)
    for a in active:
        for kind, label, _ in a["rare"]:
            if label in PEARLS:
                legend[(kind, label)] += 1

    return {
        "asof": _polish_time(now),
        "active": len(active),
        "car_of_day": picks[0] if picks else None,
        "runners": picks[1:PICKS_SHOWN],
        "picks": picks,
        "garage": _garage(active, listings, vehicles, now),
        "story_count": len(stories),
        "stories": [s for s in stories if s["photo"]][:6],
        "rare": [_ad_card(a) for a in rare[:12]],
        "legend": [{"kind": k, "label": lab, "count": n} for (k, lab), n in sorted(legend.items(), key=lambda x: -x[1])],
        "colors": colors,
        "color_legend": color_legend,
    }
