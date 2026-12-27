"""How long a model's ads stay up before they disappear, and how far their price moves meanwhile
(the /models page).

An ad is gone when the scraper no longer finds it (api_mark_removed stamps removed_at on its
sightings, and clears it if the ad comes back). Gone is not always sold: the seller may have taken
the ad down, or put the car up again in a new ad. The page shows the numbers as an estimate.

The scrapers started on different days for different models: an ad first seen in the first
START_GRACE_DAYS of its model's tracking on a site was most likely up before that, so its start is
not known and it is left out of the durations.
"""
import statistics
from datetime import datetime, timedelta, timezone

START_GRACE_DAYS = 7
MIN_ADS = 5          # fewer gone ads than this: too few to tell

# One row per ad (source, listing id) of the cars matching {condition}: when it was first seen, when
# it disappeared (NULL while any of its sightings is live), its first and last price. Prices through
# idx_obs_listing_observed, a few index rows per ad.
ADS_SQL = """
SELECT o.vin, o.source, o.source_listing_id,
       MIN(COALESCE(o.first_seen_at, o.observed_at)) AS first_seen,
       CASE WHEN SUM(o.removed_at IS NULL) = 0 THEN MAX(o.removed_at) END AS removed_at,
       (SELECT f.price_pln FROM listing_observations f
        WHERE f.source = o.source AND f.source_listing_id = o.source_listing_id
          AND f.excluded_reason IS NULL AND f.price_pln > 0
        ORDER BY f.observed_at, f.id LIMIT 1) AS first_price,
       (SELECT l.price_pln FROM listing_observations l
        WHERE l.source = o.source AND l.source_listing_id = o.source_listing_id
          AND l.excluded_reason IS NULL AND l.price_pln > 0
        ORDER BY l.observed_at DESC, l.id DESC LIMIT 1) AS last_price
FROM vehicles v
JOIN listing_observations o ON o.vin = v.vin
WHERE {condition} AND o.excluded_reason IS NULL AND o.source_listing_id IS NOT NULL
GROUP BY o.source, o.source_listing_id
"""


def _when(stamp):
    try:
        return datetime.strptime(stamp[:19], "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return None


def _pct(ad):
    if ad["first_price"] and ad["last_price"]:
        return (ad["last_price"] - ad["first_price"]) / ad["first_price"] * 100
    return None


def time_to_sell(ads, counted=None, now=None):
    """From ADS_SQL's rows: {"gone": how many ads disappeared with a known start, "median_days" they
    were up, "cut_share": the percent of them whose last price was lower than the first, "median_cut":
    by how much those cut it (percent, negative), "live": ads still up, "live_median_days": how long
    those have been up, "enough": whether there are MIN_ADS gone ads to tell}. Most ads never change
    their price, so the cut is told among those that did. `counted`: the VINs whose ads count (the
    page's filters); the start of tracking is taken from all the model's ads."""
    now = now or datetime.now(timezone.utc).replace(tzinfo=None)
    starts = {}
    for ad in ads:
        first = _when(ad["first_seen"])
        if first and (ad["source"] not in starts or first < starts[ad["source"]]):
            starts[ad["source"]] = first
    gone_days, gone_changes, live_days = [], [], []
    for ad in ads:
        first = _when(ad["first_seen"])
        if (counted is not None and ad["vin"] not in counted) or not first \
                or first < starts[ad["source"]] + timedelta(days=START_GRACE_DAYS):
            continue
        removed = _when(ad["removed_at"])
        if removed:
            gone_days.append(max(0, (removed - first).days))
            if (change := _pct(ad)) is not None:
                gone_changes.append(change)
        elif ad["removed_at"] is None:
            live_days.append(max(0, (now - first).days))
    cuts = [c for c in gone_changes if c < 0]
    return {
        "gone": len(gone_days),
        "median_days": round(statistics.median(gone_days)) if gone_days else None,
        "cut_share": round(len(cuts) / len(gone_changes) * 100) if gone_changes else None,
        "median_cut": round(statistics.median(cuts), 1) if cuts else None,
        "live": len(live_days),
        "live_median_days": round(statistics.median(live_days)) if live_days else None,
        "enough": len(gone_days) >= MIN_ADS,
    }
