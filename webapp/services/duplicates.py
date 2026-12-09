"""The same car under two IDs, proposed for a person to merge (never merged here):

- a car without a VIN (an ad that gives none) that is a car the database knows, or another car without
  a VIN: one car listed on two sites;
- two VINs of one car: a typo in one of them (#643 and #1521, VINs one digit apart, one plate).

A pair is proposed on strong evidence (the same plate, the same photo, the same description, the same
exact first registration date), or, when one of the cars has no VIN, on many matching details (year,
colour, power, mileage, city, price, VINs a character or two apart), and never when a detail rules it
out (another plate, colour, power or mileage, VINs far apart). The review MCP server lists the pairs (list_merge_proposals), merges the ones the
user agrees to (merge_cars, through db.resolve_placeholder) and remembers the others (not_same_cars).

Read on demand, not on a page: all cars once (one row each), then the sightings and ads of the cars in a
pair their rows do not rule out. Photos are compared only for pairs nothing rules out.
"""
import io
import re

from db import is_placeholder_vin
from validation import is_plausible_vin, vin_fits_make
from webapp.services.plates import normalize_plate

PHOTO_DISTANCE = 6        # of 64 bits: the same photo, rescaled or recompressed by another site
TEXT_SIMILARITY = 0.5     # share of the 4-word runs two descriptions have in common
MIN_MEDIUM = 5            # matching details that make a pair without strong evidence
DIFFERENT_VINS = "różne VIN-y"
DEALER_PLATE_CARS = 3     # a plate on this many cars is a dealer's (shown on its stock), not a car's


def photo_hash(data: bytes):
    """A 64-bit difference hash of the image (dHash): equal or a few bits apart for the same photo at
    another size or compression, far apart for different photos. None when it cannot be read."""
    from PIL import Image
    try:
        img = Image.open(io.BytesIO(data)).convert("L").resize((9, 8), Image.LANCZOS)
    except Exception:
        return None
    px = img.tobytes()
    bits = 0
    for row in range(8):
        for col in range(8):
            bits = (bits << 1) | (px[row * 9 + col] > px[row * 9 + col + 1])
    return bits


def photo_distance(a, b):
    return bin(a ^ b).count("1")


def _shingles(text):
    words = re.findall(r"\w+", re.sub(r"<[^>]+>", " ", text or "").lower())
    return {" ".join(words[i:i + 4]) for i in range(len(words) - 3)} if len(words) >= 20 else set()


def text_similarity(a, b):
    """How much of two descriptions is the same text (0..1), 0 when either is too short to tell."""
    sa, sb = _shingles(a), _shingles(b)
    return len(sa & sb) / len(sa | sb) if sa and sb else 0.0


def vin_difference(a, b):
    """Characters in which two 17-character VINs differ (17 when either is not one)."""
    if len(a or "") != 17 or len(b or "") != 17:
        return 17
    return sum(x != y for x, y in zip(a, b))


def has_vin(car):
    """Whether the car has a VIN of its own: not a placeholder, nor a fake VIN or one of another make
    (counted as no VIN, as listings.py and the ingest do)."""
    vin = car["vin"]
    return not is_placeholder_vin(vin) and is_plausible_vin(vin) and vin_fits_make(vin, car["make"])


def _exact_date(d):
    """A first registration date that names a day: not a year-only 1 January."""
    return d if d and not d.endswith("-01-01") else None


def compare(a, b, dealer_plates=frozenset()):
    """The evidence that two cars are one: (strong, medium, contradictions), lists of Polish phrases.
    Two cars with VINs of their own far apart are two cars unless two strong signs say one VIN is wrong.
    `dealer_plates` prove nothing either way."""
    strong, medium, against = [], [], []
    pa, pb = normalize_plate(a.get("registration_plate")), normalize_plate(b.get("registration_plate"))
    if pa in dealer_plates or pb in dealer_plates:
        pa = pb = None
    if pa and pb:
        (strong if pa == pb else against).append(f"tablica {pa}" if pa == pb else f"inne tablice ({pa}, {pb})")
    da, db_ = _exact_date(a.get("first_registration_date")), _exact_date(b.get("first_registration_date"))
    if da and db_:
        (strong if da == db_ else against).append(
            f"ta sama data pierwszej rejestracji {da}" if da == db_ else f"inne daty pierwszej rejestracji ({da}, {db_})")
    both_vins = has_vin(a) and has_vin(b)
    if both_vins and (diff := vin_difference(a["vin"], b["vin"])) <= 2:
        # Also two cars of one batch at a dealer (serials 15865 and 15867): a lead, not proof
        medium.append(f"VIN-y różnią się {diff} znakiem" if diff == 1 else f"VIN-y różnią się {diff} znakami")
    sim = text_similarity(a.get("description"), b.get("description"))
    if sim >= TEXT_SIMILARITY:
        strong.append(f"ten sam opis ({round(sim * 100)}%)")
    if a.get("year") and b.get("year"):
        if a["year"] == b["year"]:
            medium.append(f"rocznik {a['year']}")
        elif abs(a["year"] - b["year"]) > 1:
            against.append(f"inne roczniki ({a['year']}, {b['year']})")
    ca, cb = (a.get("color_ext") or "").strip().lower(), (b.get("color_ext") or "").strip().lower()
    if ca and cb:
        (medium if ca == cb else against).append(f"kolor {ca}" if ca == cb else f"inne kolory ({ca}, {cb})")
    ha, hb = a.get("power_hp"), b.get("power_hp")
    if ha and hb:
        if abs(ha - hb) <= max(5, 0.03 * max(ha, hb)):
            medium.append(f"moc {ha} KM")
        elif abs(ha - hb) > 0.1 * max(ha, hb):
            against.append(f"inna moc ({ha}, {hb} KM)")
    ma, mb = a.get("mileage_km"), b.get("mileage_km")
    if ma and mb:
        if abs(ma - mb) <= max(3000, 0.05 * max(ma, mb)):
            medium.append(f"przebieg {ma} / {mb} km")
        elif abs(ma - mb) > max(15000, 0.2 * max(ma, mb)):
            against.append(f"inne przebiegi ({ma}, {mb} km)")
    if (city := _city(a)) and city == _city(b):
        medium.append(f"miasto {city}")
    pr_a, pr_b = a.get("price_pln"), b.get("price_pln")
    if pr_a and pr_b and abs(pr_a - pr_b) <= 0.1 * max(pr_a, pr_b):
        medium.append(f"cena {round(pr_a)} / {round(pr_b)} zł")
    if both_vins and vin_difference(a["vin"], b["vin"]) > 2 and len(strong) < 2:
        against.append(DIFFERENT_VINS)
    return strong, medium, against


def _city(car):
    """The town without the region: OLX writes "Konin, Wielkopolskie", Otomoto "Konin"."""
    return (car.get("location_city") or "").split(",")[0].strip()


def _group(car):
    return car["model_id"] or f"{car['make']}|{car['model']}"


def dealer_plates(cars):
    count = {}
    for c in cars:
        if plate := normalize_plate(c["registration_plate"]):
            count[plate] = count.get(plate, 0) + 1
    return frozenset(p for p, n in count.items() if n >= DEALER_PLATE_CARS)


def candidate_pairs(cars):
    """Pairs worth comparing: in one model, at most a year apart, and either a car without a VIN in it,
    or two VINs a character or two apart; or one plate (not a dealer's)."""
    groups = {}
    for c in cars:
        groups.setdefault(_group(c), []).append(c)
    dealers = dealer_plates(cars)
    by_plate = {}
    for c in cars:
        if (plate := normalize_plate(c["registration_plate"])) and plate not in dealers:
            by_plate.setdefault(plate, []).append(c)
    pairs = set()
    for group in groups.values():
        for i, a in enumerate(group):
            for b in group[i + 1:]:
                if a["year"] and b["year"] and abs(a["year"] - b["year"]) > 1:
                    continue
                if not has_vin(a) or not has_vin(b) or vin_difference(a["vin"], b["vin"]) <= 2:
                    pairs.add((a["vin"], b["vin"]))
    for same in by_plate.values():
        for i, a in enumerate(same):
            for b in same[i + 1:]:
                if a["make"] == b["make"]:
                    pairs.add((a["vin"], b["vin"]))
    return pairs


def _details(conn, vins):
    """{vin: newest priced sighting (price, mileage, city, ad) and newest ad description}."""
    vins = list(vins)
    out = {v: {} for v in vins}
    for i in range(0, len(vins), 90):
        part = vins[i:i + 90]
        marks = ",".join("?" * len(part))
        for r in conn.execute(f"""
            SELECT o.vin, o.price_pln, o.mileage_km, o.location_city, o.source_url FROM listing_observations o
            WHERE o.vin IN ({marks}) AND o.excluded_reason IS NULL
            ORDER BY o.observed_at, o.id""", part):
            out[r["vin"]].update({k: r[k] for k in ("price_pln", "mileage_km", "location_city", "source_url") if r[k]})
        for r in conn.execute(f"""
            SELECT vin, raw_description FROM pending_listings WHERE vin IN ({marks}) AND status = 'approved'
            ORDER BY id""", part):
            out[r["vin"]]["description"] = r["raw_description"]
    return out


def mark_not_same(conn, vin_a, vin_b):
    """The user says these are two cars: not proposed again."""
    conn.execute("INSERT OR IGNORE INTO not_same_cars(vin_a, vin_b) VALUES (?, ?)", tuple(sorted((vin_a, vin_b))))
    conn.commit()


def merge_proposals(conn, fetch_photo=None, limit=None):
    """The pairs to merge, strongest evidence first: dicts with the car to merge, the car to keep
    (the one with a real VIN, else the older one), the strong and medium evidence. Pairs the user said
    are two cars (mark_not_same) are left out. `fetch_photo(key) -> bytes or None`: compares the cars'
    photos when given."""
    cars = [dict(r) for r in conn.execute("""
        SELECT car_id, vin, make, model, model_id, variant, year, color_ext, power_hp, registration_plate,
               first_registration_date, photo FROM vehicles""").fetchall()]
    by_vin = {c["vin"]: c for c in cars}
    dismissed = {frozenset((r["vin_a"], r["vin_b"])) for r in conn.execute("SELECT vin_a, vin_b FROM not_same_cars")}
    # What the cars' own rows rule out needs no sighting read (different VINs wait: the description
    # may be the second strong sign)
    dealers = dealer_plates(cars)
    pairs = [p for p in candidate_pairs(cars) if frozenset(p) not in dismissed
             and not set(compare(by_vin[p[0]], by_vin[p[1]], dealers)[2]) - {DIFFERENT_VINS}]
    details = _details(conn, {v for p in pairs for v in p})
    for vin, extra in details.items():
        by_vin[vin].update(extra)
    hashes = {}

    def hash_of(car):
        if car["vin"] not in hashes:
            data = fetch_photo(car["photo"]) if fetch_photo and car.get("photo") else None
            hashes[car["vin"]] = photo_hash(data) if data else None
        return hashes[car["vin"]]

    proposals = []
    for va, vb in pairs:
        a, b = by_vin[va], by_vin[vb]
        strong, medium, against = compare(a, b, dealers)
        if against:
            continue
        if fetch_photo and (ha := hash_of(a)) is not None and (hb := hash_of(b)) is not None \
                and photo_distance(ha, hb) <= PHOTO_DISTANCE:
            strong.append("to samo zdjęcie")
        # Two cars with VINs of their own need a strong sign: two new cars of one batch at a dealer
        # match in every detail
        if strong or (len(medium) >= MIN_MEDIUM and not (has_vin(a) and has_vin(b))):
            # Keep the car with a VIN of its own, else the older one
            keep, drop = sorted((a, b), key=lambda c: (not has_vin(c), abs(c["car_id"] or 0)))
            proposals.append({"merge": drop, "into": keep, "strong": strong, "medium": medium})
    proposals.sort(key=lambda p: (-len(p["strong"]), -len(p["medium"])))
    return proposals[:limit] if limit else proposals
