"""Checking a car's data by hand: its plate, first registration date, origin market and damage, and the
"Dane sprawdzone" mark once all of it is checked. Shared by the car's page and the review MCP server
(scripts/review_mcp.py)."""
import json
from datetime import datetime

from db import parse_car_id, query_batch, real_vin_sql
from validation import CEPIK_DAMAGE_KINDS, NOT_IMPORTED, is_cepik_damage_event, is_valid_first_registration_date
from webapp.helpers import LEMON_TAG
from webapp.services import origin_proposals


DAMAGE_MARKS_SQL = """
    SELECT DISTINCT d.source, d.source_listing_id, d.reason, d.dismissed
    FROM damaged_listings d JOIN listing_observations o
      ON o.source = d.source AND o.source_listing_id = d.source_listing_id
    WHERE o.vin = ?"""


def damage_marks(conn, vin):
    """The car's ads marked damaged: by the portal ('portal') or by their text ('text: <quote>'), and
    whether the user dismissed the mark."""
    return conn.execute(DAMAGE_MARKS_SQL, (vin,)).fetchall()


def set_damage_dismissed(conn, vin, dismissed):
    """dismissed: the car's ads are not damaged after all (a wrong match in the ad's text, a seller's
    mistake); False brings the marks back. The rows stay, so a later scrape of the same ad does not
    mark it again."""
    conn.execute("""
        UPDATE damaged_listings SET dismissed = ?
        WHERE EXISTS (SELECT 1 FROM listing_observations o WHERE o.vin = ?
                        AND o.source = damaged_listings.source
                        AND o.source_listing_id = damaged_listings.source_listing_id)""", (1 if dismissed else 0, vin))
    conn.commit()


def condition_report_statement(vin, *, report_date=None, mileage_km=None, accident_free=None, service_history=None,
                               condition_score=None, inspection_by=None, notes=None, country=None, photo=None,
                               source_method="manual"):
    """The (sql, params) adding a condition report (add_condition_report), for a batch of writes."""
    return ("""
        INSERT INTO condition_reports
          (vin, report_date, mileage_km, accident_free, service_history,
           condition_score, inspection_by, notes, country, photo, source_method)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (vin, report_date or datetime.today().strftime("%Y-%m-%d"), mileage_km, accident_free, service_history,
          condition_score, inspection_by, notes, country, photo, source_method))


def add_condition_report(conn, vin, **report):
    """A condition report: an inspection, or (accident_free=0) a damage found in the car's history (a
    VIN check, an auction record), with the country and an optional photo (an R2 key). The fields:
    condition_report_statement."""
    conn.execute(*condition_report_statement(vin, **report))
    conn.commit()


def set_first_registration_date(conn, vin, date):
    """Store the car's first registration date (the exact day, abroad for an import). The nightly
    CEPiK checks of its /plates card try it first. Returns an error message or None."""
    if not is_valid_first_registration_date(date):
        return "Niepoprawna data (RRRR-MM-DD, od 1980, nie z przyszłości)"
    cur = conn.execute("UPDATE vehicles SET first_registration_date = ?, updated_at = datetime('now') WHERE vin = ?",
                       (date, vin))
    conn.commit()
    return None if cur.rowcount else "Nie znaleziono auta"


def set_data_checked(conn, vin, checked):
    """Mark the car's data (plate, first registration date, origin, damage) as checked by hand, or
    take the mark back. Returns False when there is no such car."""
    cur = conn.execute("UPDATE vehicles SET data_checked_at = CASE WHEN ? THEN CURRENT_TIMESTAMP END WHERE vin = ?",
                       (1 if checked else 0, vin))
    conn.commit()
    return bool(cur.rowcount)


def set_lemon(conn, vin, lemon):
    """Mark the car as a "cytrynka" (helpers.LEMON_TAG: its story does not add up, it may have been
    patched up), or take the mark off. Returns False when there is no such car."""
    if not conn.execute("SELECT 1 FROM vehicles WHERE vin = ?", (vin,)).fetchone():
        return False
    if lemon:
        conn.execute("INSERT OR IGNORE INTO tags (vin, tag, source_method) VALUES (?, ?, 'manual')", (vin, LEMON_TAG))
    else:
        conn.execute("DELETE FROM tags WHERE vin = ? AND tag = ?", (vin, LEMON_TAG))
    conn.commit()
    return True


def cepik_confirmed_sql(a="v"):
    """The condition (on alias a) of a car "Potwierdzone w CEPiK": its CEPiK report was fetched after its
    newest ad showed up (last_ad_at), so the plate and first registration date are the register's and
    nothing has changed since that the report does not show. A newer ad has the report fetched again
    (scripts.fetch_cepik.cars_to_check). Damage and origin are not confirmed by it: their tabs still list
    such a car."""
    return f"EXISTS (SELECT 1 FROM cepik_reports cr WHERE cr.vin = {a}.vin AND cr.fetched_at >= COALESCE({a}.last_ad_at, ''))"


NORTH_AMERICA = "('USA', 'USA/Kanada', 'Kanada')"


def worth_checking_sql(a="v"):
    """The condition (on alias a) leaving out a car that is still at an auction in North America: its
    newest ad is a broker's import offer and nothing ties it to Poland (no plate, plate card or CEPiK
    report). Its market is known, CEPiK cannot know it and it is presumed damaged, so there is nothing
    to check. It comes back by itself with an ordinary ad, a plate or a report."""
    return (f"""COALESCE(COALESCE({a}.registration_plate, '') = ''
                AND ({a}.origin_market IN {NORTH_AMERICA} OR {a}.imported_from IN {NORTH_AMERICA})
                AND (SELECT ap.import_offer FROM pending_listings ap WHERE ap.vin = {a}.vin AND ap.status = 'approved'
                     ORDER BY ap.id DESC LIMIT 1) = 1
                AND NOT EXISTS (SELECT 1 FROM cepik_reports ar WHERE ar.vin = {a}.vin)
                AND NOT EXISTS (SELECT 1 FROM plate_review_queue aq WHERE aq.vin = {a}.vin AND aq.status = 'pending'), 0) = 0""")


def cars_to_check(conn, limit, offset=0):
    """Cars with an approved ad whose data nobody has checked yet and no CEPiK report confirms, newest
    first, and how many there are. Both read through idx_vehicles_unchecked (plus a report lookup a car),
    so a page costs about `limit` rows plus the count."""
    total = conn.execute(f"SELECT COUNT(*) FROM vehicles v WHERE v.data_checked_at IS NULL AND {real_vin_sql('v')} AND {worth_checking_sql('v')} "
                         f"AND NOT {cepik_confirmed_sql()}").fetchone()[0]
    cars = conn.execute(f"""
        SELECT v.car_id, v.vin, v.make, v.model, v.variant, v.year, v.registration_plate, v.first_registration_date,
               v.origin_market, v.created_at,
               v.origin_hint_market, v.origin_hint, v.origin_checked_at
        FROM vehicles v
        WHERE v.data_checked_at IS NULL AND {real_vin_sql('v')} AND {worth_checking_sql('v')}
          AND NOT {cepik_confirmed_sql()}
          AND EXISTS (SELECT 1 FROM pending_listings p WHERE p.vin = v.vin AND p.status = 'approved')
        ORDER BY v.created_at DESC
        LIMIT ? OFFSET ?
    """, (limit, offset)).fetchall()
    return cars, total


# ── "Do sprawdzenia": cars a review left uncertain, for the user to check by hand ──

# What a note is about, as shown on the page
NOTE_TOPICS = {"plate": "Tablica", "date": "Data rejestracji", "damage": "Szkoda", "origin": "Pochodzenie",
               "vin": "VIN", "price": "Cena", "other": "Inne"}


def add_review_note(conn, vin, topic, note, ad_url=None):
    """Note what is known about a car and what is missing. A car has one open note per topic: a second
    one replaces its text (and its ad link, when one is given). Returns an error message or None."""
    note = (note or "").strip()
    if topic not in NOTE_TOPICS:
        return f"Nieznany temat: {topic} (dozwolone: {', '.join(NOTE_TOPICS)})."
    if not note:
        return "Opisz, co wiadomo i czego brakuje."
    if not conn.execute("SELECT 1 FROM vehicles WHERE vin = ?", (vin,)).fetchone():
        return f"Nie ma auta z VIN-em {vin}."
    conn.execute(*review_note_statement(vin, topic, note, ad_url))
    conn.commit()
    return None


def review_note_statement(vin, topic, note, ad_url=None):
    """The (sql, params) writing a car's open note of a topic (add_review_note, which checks them)."""
    return ("""
        INSERT INTO review_notes (vin, topic, note, ad_url) VALUES (?, ?, ?, ?)
        ON CONFLICT (vin, topic) WHERE resolved_at IS NULL
        DO UPDATE SET note = excluded.note, ad_url = COALESCE(excluded.ad_url, ad_url), updated_at = datetime('now')
    """, (vin, topic, note.strip(), (ad_url or "").strip() or None))


def review_notes(conn, resolved=False, limit=200, vin=None):
    """Open notes, oldest first (or the latest resolved ones), each with its car (one query). With
    `vin`, only that car's notes (the car's page)."""
    order = "n.resolved_at DESC" if resolved else "n.created_at, n.id"
    return [dict(r) for r in conn.execute(f"""
        SELECT n.id, n.vin, n.topic, n.note, n.ad_url, n.created_at, n.updated_at, n.resolved_at,
               v.car_id, v.make, v.model, v.variant, v.year, v.registration_plate
        FROM review_notes n JOIN vehicles v ON v.vin = n.vin
        WHERE n.resolved_at IS {'NOT ' if resolved else ''}NULL {"AND n.vin = ?" if vin else ""}
        ORDER BY {order}
        LIMIT ?
    """, ((vin,) if vin else ()) + (limit,)).fetchall()]


def open_note_count(conn):
    return conn.execute("SELECT COUNT(*) FROM review_notes WHERE resolved_at IS NULL").fetchone()[0]


def set_note_resolved(conn, note_id, resolved):
    """Tick a note off (or open it again). Returns an error message, or None when done."""
    try:
        cur = conn.execute("UPDATE review_notes SET resolved_at = CASE WHEN ? THEN datetime('now') END WHERE id = ?",
                           (1 if resolved else 0, note_id))
    except Exception as exc:   # the unique index of open notes (sqlite3.IntegrityError, or D1's error)
        if "UNIQUE" not in str(exc).upper():
            raise
        return "To auto ma już otwartą notatkę w tym temacie."
    conn.commit()
    return None if cur.rowcount else "Nie ma takiej notatki."


# ── Weryfikacja (/verify): every car with something left to check, one row per car ──

def origin_open_sql(a="v"):
    """The condition (on alias a) of a car whose origin market waits for a person: the ads' equipment
    or the VIN's format points to North America (origin_hint_market) while the market is not North
    American and nobody decided it yet."""
    return (f"({a}.origin_hint_market IS NOT NULL AND {a}.origin_checked_at IS NULL "
            f"AND COALESCE({a}.origin_market, '') NOT IN {NORTH_AMERICA})")


# The same as a set of VINs, through the partial index idx_vehicles_origin_hint
ORIGIN_OPEN_VINS = f"SELECT ov.vin FROM vehicles ov WHERE {origin_open_sql('ov')} AND {real_vin_sql('ov')}"

# What can be left to check on a car: its label and the SQL listing the VINs it applies to. Each
# reads through an index (migration 37 for "cepik" and "damage"); "marked" reads damaged_listings.
VERIFY_ISSUES = {
    "plate": ("Tablica", "SELECT vin FROM plate_review_queue WHERE status = 'pending'"),
    "cepik": ("CEPiK nie zna", f"""SELECT l.vin FROM cepik_sync_log l JOIN vehicles cv ON cv.vin = l.vin
                                  WHERE l.status = 'not_found' AND cv.data_checked_at IS NULL AND {worth_checking_sql('cv')}
                                    AND NOT EXISTS (SELECT 1 FROM cepik_reports r WHERE r.vin = l.vin)"""),
    "origin": ("Rynek", ORIGIN_OPEN_VINS),
    "notes": ("Notatki", "SELECT vin FROM review_notes WHERE resolved_at IS NULL"),
    # Built for North America or brought from there; a UNION keeps each half on its partial index
    "damage": ("Z Ameryki, bez szkody", f"""SELECT dv.vin FROM vehicles dv
                                            WHERE dv.origin_market IN {NORTH_AMERICA} AND dv.data_checked_at IS NULL AND {worth_checking_sql('dv')}
                                              AND NOT EXISTS (SELECT 1 FROM condition_reports cr
                                                              WHERE cr.vin = dv.vin AND cr.accident_free = 0)
                                            UNION
                                            SELECT iv.vin FROM vehicles iv
                                            WHERE iv.imported_from IN {NORTH_AMERICA} AND iv.data_checked_at IS NULL AND {worth_checking_sql('iv')}
                                              AND NOT EXISTS (SELECT 1 FROM condition_reports cr
                                                              WHERE cr.vin = iv.vin AND cr.accident_free = 0)"""),
    # Marked damaged (by the portal or the ad's text) and not dismissed, yet no damage history entry:
    # the mark is automatic, the history is written by a person (or the review MCP) from what the ad says.
    # Through pending_listings' unique (source, source_listing_id): one row per mark.
    "marked": ("Szkoda w ogłoszeniu, bez wpisu", f"""SELECT mp.vin FROM damaged_listings md
                                                  JOIN pending_listings mp ON mp.source = md.source
                                                   AND mp.source_listing_id = md.source_listing_id
                                                  JOIN vehicles mv ON mv.vin = mp.vin
                                                  WHERE md.dismissed = 0 AND mv.data_checked_at IS NULL AND {worth_checking_sql('mv')}
                                                    AND NOT EXISTS (SELECT 1 FROM condition_reports cr
                                                                    WHERE cr.vin = mp.vin AND cr.accident_free = 0)"""),
    # The ad says the car was damaged before (and repaired): a damage history entry proposed from its
    # words, added or dismissed in the row (decide_past_damage). Through idx_pending_past_damage.
    "past": ("Szkoda z przeszłości w ogłoszeniu", f"""SELECT pp.vin FROM pending_listings pp
                                                    JOIN vehicles pv ON pv.vin = pp.vin
                                                    WHERE pp.past_damage IS NOT NULL AND pp.status = 'approved'
                                                      AND pv.data_checked_at IS NULL AND {worth_checking_sql('pv')}
                                                      AND NOT EXISTS (SELECT 1 FROM condition_reports cr
                                                                      WHERE cr.vin = pp.vin AND cr.accident_free = 0)"""),
    # CEPiK tells of a damage (a major damage, an inspection after an accident) the damage history does not have
    "cepik_damage": ("Szkoda w CEPiK, bez wpisu", """SELECT r.vin FROM cepik_reports r JOIN vehicles rv ON rv.vin = r.vin
                                                     WHERE r.major_damage = 1 AND rv.data_checked_at IS NULL
                                                       AND NOT EXISTS (SELECT 1 FROM condition_reports cr
                                                                       WHERE cr.vin = r.vin AND cr.accident_free = 0)"""),
    # Bought new in Poland by CEPiK: a market and import proposed, on trial (webapp.services.origin_proposals)
    "new_pl": ("Nowe w Polsce (próba)", origin_proposals.CARS_SQL),
    # Neither checked by hand ("Dane sprawdzone") nor confirmed by a current CEPiK report
    "unchecked": ("Niesprawdzone", f"""SELECT uv.vin FROM vehicles uv
                                       WHERE uv.data_checked_at IS NULL AND {worth_checking_sql('uv')} AND NOT {cepik_confirmed_sql("uv")}"""),
}
# "Do zrobienia" (the default) is what a review left open; the others are wider lists to go through
VERIFY_OPEN = ("plate", "cepik", "origin", "notes")
VERIFY_PER_PAGE = 30


def _verify_set(issue):
    return " UNION ".join(VERIFY_ISSUES[i][1] for i in VERIFY_OPEN) if issue == "open" else VERIFY_ISSUES[issue][1]


# Cars without a VIN are not checked (no CEPiK lookup, no VIN to search by): left out of every issue
_REAL = real_vin_sql("v")


# verify_counts() is kept in app_cache under this key (webapp.services.stored_cache), at most this long
COUNTS_KEY = "verify_counts"
COUNTS_TTL_S = 300


def verify_counts(conn):
    """How many cars each issue of the Weryfikacja page has, and "open" (any of VERIFY_OPEN), in one query."""
    keys = ["open", *VERIFY_ISSUES]
    row = conn.execute("SELECT " + ", ".join(
        f"(SELECT COUNT(*) FROM vehicles v WHERE v.vin IN ({_verify_set(k)}) AND {_REAL}) AS {k}" for k in keys)).fetchone()
    return {k: row[k] or 0 for k in keys}


def verify_search_sql(q):
    """The Weryfikacja search: a car ID (#123), else part of the VIN or of the plate; a code ("kx7q", a car
    without a VIN) may also be part of a plate, so it finds both. Returns the SQL condition on alias v and
    its parameters."""
    q = (q or "").strip().lstrip("#").strip().upper()
    if not q:
        return "", []
    car_id = parse_car_id(q)
    if q.isdigit():
        return " AND v.car_id = ?", [car_id]
    term = f"%{q.replace(' ', '')}%"
    text = "v.vin LIKE ? OR UPPER(REPLACE(COALESCE(v.registration_plate, ''), ' ', '')) LIKE ?"
    if car_id is not None:
        return f" AND (v.car_id = ? OR {text})", [car_id, term, term]
    return f" AND ({text})", [term, term]


def verify_cars(conn, issue="open", q="", page=1, total=None):
    """One page of the Weryfikacja list: the cars with the issue (newest car ID first), each with what is
    open on it (its plate card, CEPiK miss, origin conflict, notes, North American origin without a
    damage entry, damage CEPiK lists), and the total number of such cars. Notes come with their text.
    `total`: the count verify_counts already gave for the issue (no search), not counted again.

    In two steps, for the D1 read budget: the page's VINs first, then their details and flags for those
    30 cars only. In one query the per-car subqueries ran for every car of the issue before the sort,
    and each flag's set was read whole."""
    from webapp.helpers import car_flags_sql
    cars_sql = _verify_set(issue)
    search, params = verify_search_sql(q)
    page_sql = (f"""SELECT v.vin FROM vehicles v WHERE v.vin IN ({cars_sql}) AND {_REAL}{search}
                    ORDER BY v.car_id DESC LIMIT ? OFFSET ?""",
                (*params, VERIFY_PER_PAGE, (max(page, 1) - 1) * VERIFY_PER_PAGE))
    if total is None or search:
        count_rows, vin_rows = query_batch(conn, [
            (f"SELECT COUNT(*) FROM vehicles v WHERE v.vin IN ({cars_sql}) AND {_REAL}{search}", params), page_sql])
        total = count_rows[0][0]
    else:
        vin_rows = conn.execute(*page_sql).fetchall()
    vins = [r[0] for r in vin_rows]
    if not vins:
        return [], total
    on_page = ", ".join("?" * len(vins))
    flag_keys = ("cepik", "damage", "marked", "past", "cepik_damage")
    # What the row shows of the issue: the quotes from the ads marked damaged, the past damage the
    # ads tell of (newest ad first), or what CEPiK says of each damage
    marks_sql = {
        "marked": f"""SELECT DISTINCT p.vin, d.reason FROM damaged_listings d
                      JOIN pending_listings p ON p.source = d.source AND p.source_listing_id = d.source_listing_id
                      WHERE d.dismissed = 0 AND p.vin IN ({on_page})""",
        "past": f"""SELECT vin, past_damage, source_url FROM pending_listings
                    WHERE past_damage IS NOT NULL AND vin IN ({on_page}) ORDER BY id DESC""",
        "cepik_damage": f"SELECT vin, events_json FROM cepik_reports WHERE vin IN ({on_page})",
    }.get(issue)
    # The damage tab proposes an entry for each car, the "Nowe w Polsce" one a market and import
    from webapp.services import damage_proposals
    proposer = {"damage": damage_proposals, "new_pl": origin_proposals}.get(issue)
    proposal_sql = proposer.queries(vins) if proposer else []
    # The page's details, each flag's set narrowed to the page (the VIN condition reaches into the
    # set's query, its index), notes, marks and proposals: all in one D1 round trip
    rows = query_batch(conn, [
        (f"""SELECT v.vin, v.make, v.model, v.variant, v.year, v.photo, v.origin_market,
                   v.origin_hint_market, v.origin_hint, {origin_open_sql("v")} AS has_origin, {car_flags_sql("v")},
                   (SELECT q.id FROM plate_review_queue q WHERE q.vin = v.vin AND q.status = 'pending' ORDER BY q.id DESC LIMIT 1) AS card_id,
                   (SELECT q.crop_path FROM plate_review_queue q WHERE q.vin = v.vin AND q.status = 'pending' ORDER BY q.id DESC LIMIT 1) AS card_crop,
                   (SELECT q.detected_plate FROM plate_review_queue q WHERE q.vin = v.vin AND q.status = 'pending' ORDER BY q.id DESC LIMIT 1) AS card_reading,
                   (SELECT p.source_url FROM pending_listings p WHERE p.vin = v.vin AND COALESCE(p.source_url, '') <> ''
                    ORDER BY p.id DESC LIMIT 1) AS ad_url
            FROM vehicles v
            WHERE v.vin IN ({on_page})
            ORDER BY v.car_id DESC""", vins),
        *[(f"SELECT vin FROM ({VERIFY_ISSUES[key][1]}) WHERE vin IN ({on_page})", vins) for key in flag_keys],
        (f"""SELECT id, vin, topic, note, ad_url, created_at FROM review_notes
             WHERE resolved_at IS NULL AND vin IN ({on_page}) ORDER BY created_at, id""", vins),
        *([(marks_sql, vins)] if marks_sql else []),
        *proposal_sql,
    ])
    proposed = proposer.proposals_from_rows(*rows[len(rows) - len(proposal_sql):]) if proposal_sql else {}
    rows = rows[:len(rows) - len(proposal_sql)] + ([] if marks_sql else [[]])
    car_rows, *flag_rows, note_rows, mark_rows = rows
    cars = [dict(r) for r in car_rows]
    for key, rows in zip(flag_keys, flag_rows):
        flagged = {r[0] for r in rows}
        for c in cars:
            c[f"has_{key}"] = c["vin"] in flagged
    notes = {}
    for n in note_rows:
        notes.setdefault(n["vin"], []).append(dict(n))
    marks = {}
    for m in mark_rows:
        if issue == "marked":
            marks.setdefault(m["vin"], []).append(m["reason"])
        elif issue == "past":
            marks.setdefault(m["vin"], []).append({"quote": m["past_damage"], "ad": m["source_url"]})
        else:
            marks[m["vin"]] = cepik_damage_events(m["events_json"])
    for c in cars:
        c["notes"] = notes.get(c["vin"], [])
        c["marks"] = marks.get(c["vin"], [])
        c["proposal"] = proposed.get(c["vin"])
    return cars, total


# Origins that name the country a damage happened in (a damage history entry's country); the
# country the car was brought from names it first (any but NOT_IMPORTED)
_DAMAGE_COUNTRIES = ("USA", "Kanada", "USA/Kanada", "Japonia", "Szwajcaria", "Zatoka Perska")


def damage_country(imported_from, origin_market):
    """The country a damage history entry names: where the car was brought from, else the market it
    was built for when that is a country (not "Europa"), else None."""
    if imported_from and imported_from != NOT_IMPORTED:
        return imported_from
    return origin_market if origin_market in _DAMAGE_COUNTRIES else None


def decide_past_damage(conn, vin, action):
    """The Weryfikacja row of an ad telling of a damage behind the car. "add": a damage history entry
    with the newest such ad's words ("… (według ogłoszenia)"), the ad as its source and the car's origin
    as its country when it is one; "dismiss": not a damage, the proposal goes (from every ad of the car).
    Returns the message for the row."""
    ad = conn.execute("""SELECT p.past_damage, p.source_url, v.origin_market, v.imported_from FROM pending_listings p
                         JOIN vehicles v ON v.vin = p.vin
                         WHERE p.vin = ? AND p.past_damage IS NOT NULL ORDER BY p.id DESC LIMIT 1""", (vin,)).fetchone()
    if not ad:
        return "Nie ma tu już propozycji."
    if action == "add":
        add_condition_report(conn, vin, accident_free=0, notes=f"„{ad['past_damage']}” (według ogłoszenia)",
                             country=damage_country(ad["imported_from"], ad["origin_market"]), inspection_by=ad["source_url"], source_method="ad text")
        return "Dodano wpis o szkodzie do historii auta."
    if action == "dismiss":
        conn.execute("UPDATE pending_listings SET past_damage = NULL WHERE vin = ? AND past_damage IS NOT NULL", (vin,))
        conn.commit()
        return "Odrzucono: to nie szkoda."
    return "Nieznana akcja."


def cepik_damage_events(events_json):
    """The damages a CEPiK report tells of (validation.is_cepik_damage_event), as
    "kind date: details" (a major damage's insurer and categories, an inspection's kind)."""
    try:
        events = json.loads(events_json or "[]")
    except ValueError:
        return []
    out = []
    for e in events:
        if not is_cepik_damage_event(e):
            continue
        details = [d for d in e.get("details") or [] if isinstance(d, dict)]
        if e["type"] != "szkoda-istotna":
            details = [d for d in details if "wypadk" in str(d.get("value") or "").lower()]
        out.append(f"{CEPIK_DAMAGE_KINDS[e['type']]} {e.get('date') or '?'}: "
                   + (", ".join(str(d.get("value") or "") for d in details) or "bez szczegółów"))
    return out
