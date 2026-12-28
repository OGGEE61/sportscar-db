"""Damage history proposals for the Weryfikacja "Z Ameryki, bez szkody" tab: a car built for or brought
from North America is presumed damaged, so for each such car without a damage entry the app works out
what the evidence says and writes the entry (or, without evidence, a note on what to check) with its
reasoning. A person saves it with one click ("Zapisz", "Zapisz wszystkie"); nothing is saved by itself.

Evidence, strongest first: a damage CEPiK lists (not an extra inspection for "an accident or emissions",
which only the note mentions); the ad's words of a damage (an offer of a damaged car,
a damage behind it); an insurance auction; any other words of a damage (damage_mention); the portal's
"damaged" mark; and CEPiK's purchase date in
Poland months before the first Polish registration (the car was being repaired), more so with an extra
technical inspection right before or after. A mark or a past-damage quote the user dismissed is not
evidence."""
import json
import re
from datetime import date

from db import query_batch
from validation import _TAGS, damage_in_text, is_cepik_damage_event, is_unclear_cepik_inspection
from webapp.services.verification import (cepik_damage_events, condition_report_statement, damage_country,
                                          review_note_statement)

# Months between buying a car in Poland and registering it: an import repaired before registration.
# The reviewed cars had 109-326 days; a clean import registers within weeks (35 days for #2179).
REPAIR_GAP_DAYS = 90
# Insurance sellers: the auction of an insurer sells cars after a claim
_INSURANCE = re.compile(
    r"sprzedawan\w*\s+przez\s+firm\w*\s+ubezpieczeniow|(?:aukcj|licytacj)\w*\s+(?:\w+\s+)?ubezpieczeniow|"
    r"(?:od|z)\s+ubezpieczal|(?:od|z)\s+ubezpieczyciel|firm\w*\s+ubezpieczeniow\w*\s+(?:sprzeda|wystawi)")
# Any word of a damage in an ad of a North American import, where a damage is the rule: "z delikatną
# szkodą", "uczestniczył w kolizji", "powypadkowy", "Carfax: były szkody". Weaker than the wording
# validation.damage_in_text / past_damage_in_text look for, so a sentence that denies it, equipment
# and importers' templates about their other cars do not count.
_MENTION = re.compile(r"szk[oó]d|uszkodz|kolizj|stłucz[kc]|\bpowypadk|\brozbit|\bwypadk")
_MENTION_DENIED = re.compile(
    r"bez\s*wypadk|bez\s*szkod|nieuszkodz|nie\s*rozbit|nie\s*powypadk|"
    r"(?:\bnie|\bbez|\bbrak\w*|żadn\w*|nigdy|\b0|\bzero)\s+(?:\w+[\s/]+){0,3}?(?:szk[oó]d|uszkodz|kolizj|stłucz|wypadk|powypadk|rozbit)|"
    r"nie\s+jest\s+to\b|niepewn\w*\s+histori|\bhistorie\s+powypadk|aukcj\w*\s+(?:\w+\s+)?(?:samochodów|aut|pojazdów)\s+uszkodz|"
    r"szkoda\s+(?:prądu|czasu|słów|nerwów|zachodu)|"
    # equipment: collision warning and braking, run-flat tyres, airbag lists
    r"przed\s+(?:\w+\s+)?kolizj|kolizj\w*\s+(?:bocz|czoł|tyln|przedn|z\s+funkcj)|(?:zapobieg|unikani|ostrzeg)\w*\s+(?:\w+\s+)?kolizj|"
    r"(?:jazdy|jazdę|jechać)\s+po\s+uszkodz|run.?flat|"
    # templates of importers about the cars they bring in general, and insurance offers
    r"auta?\s+cał\w*\s+(?:i|lub|oraz)\s+uszkodz|(?:aut|pojazd)\w*\s+(?:\w+\s+)?uszkodzon\w*\s*[.!,]|"
    r"napraw\w*\s+(?:\w+\s+)?aut\w*\s+uszkodz|histori\w*\s+wypadkow\w*\s+(?:można|sprawdz)|"
    r"\b(?:w\s+razie|na\s+wypadek|ubezpiecz|jeśli|jeżeli|gdyby)\b")
_NOT_ACCIDENT_FREE = re.compile(r"nie\s+jest\s+(?:\w+\s+)?bezwypadk|nie\s+(?:jest\s+)?bezszkod")


def plain_text(title, description):
    """An ad's title and description as one line of plain text: no HTML, entities or markdown marks."""
    text = _TAGS.sub(" ", f"{title or ''}. {description or ''}").replace("&nbsp;", " ").replace("&amp;", "&")
    return " ".join(re.sub(r"\\(?=\S)", "", text).replace("**", "").split())


def excerpt(text, start, end):
    """text[start:end] widened to whole words, with "…" where the text goes on."""
    start, end = max(0, start), min(len(text), end)
    if 0 < start < len(text) and text[start - 1].isalnum() and text[start].isalnum():    # mid-word
        start = text.find(" ", start) + 1 or start
    if 0 < end < len(text) and text[end - 1].isalnum() and text[end].isalnum():
        end = max(text.rfind(" ", start, end), start + 1)
    part = text[start:end].strip(" ,;:-–")
    return ("…" if start > 0 else "") + part + ("…" if end < len(text) and part[-1:] not in ".!?" else "")


def damage_mention(title, description):
    """The words of an ad that tell of a damage in any way (see _MENTION), or None."""
    for sentence in re.split(r"(?<=[.!?])\s+|\s[-–•*|⸻]+\s", plain_text(title, description)):
        low = sentence.lower()
        if m := _NOT_ACCIDENT_FREE.search(low):
            return excerpt(sentence, m.start() - 60, m.end() + 80)
        for m in _MENTION.finditer(low):
            if not _MENTION_DENIED.search(low[max(0, m.start() - 80):m.end() + 40]):
                return excerpt(sentence, m.start() - 80, m.end() + 100)
    return None


def _as_written(text, quote):
    """A lowercased quote of validation's damage wording found back in the ad's text, as written."""
    q = " ".join(re.sub(r"\\(?=\S)", "", quote).replace("**", "").split())
    i = text.lower().find(q)
    return excerpt(text, i, i + len(q)) if i >= 0 else quote


# What each kind of proposal rests on, as the Weryfikacja row labels it
KINDS = {"cepik": "Szkoda w CEPiK", "ad": "Ogłoszenie", "mention": "Wzmianka w ogłoszeniu",
         "insurance": "Aukcja ubezpieczeniowa", "portal": "Znacznik portalu", "gap": "Przerwa w CEPiK",
         "note": "Brak dowodu: notatka"}
# Where the car came from, and where an importer's car still stands
_FROM = {"USA": "z USA", "Kanada": "z Kanady", "USA/Kanada": "z USA lub Kanady"}
_IN = {"USA": "w USA", "Kanada": "w Kanadzie", "USA/Kanada": "w USA lub Kanadzie"}


def queries(vins):
    """The statements proposals_from_rows needs for these cars (one D1 round trip, each by an index on
    the VIN): the cars, their ads (newest first), their CEPiK reports, their damage marks."""
    on = ", ".join("?" * len(vins))
    return [
        (f"""SELECT v.vin, v.origin_market, v.imported_from,
                    EXISTS (SELECT 1 FROM plate_review_queue q WHERE q.vin = v.vin AND q.status = 'pending') AS card,
                    EXISTS (SELECT 1 FROM review_notes n WHERE n.vin = v.vin AND n.topic = 'damage'
                              AND n.resolved_at IS NULL) AS noted
             FROM vehicles v WHERE v.vin IN ({on})""", vins),
        (f"""SELECT vin, source, source_listing_id, source_url, scraped_at, raw_title, raw_description,
                    past_damage, import_offer
             FROM pending_listings WHERE vin IN ({on}) ORDER BY id DESC""", vins),
        (f"SELECT vin, events_json FROM cepik_reports WHERE vin IN ({on})", vins),
        (f"""SELECT p.vin, d.source, d.source_listing_id, d.reason, d.dismissed FROM damaged_listings d
             JOIN pending_listings p ON p.source = d.source AND p.source_listing_id = d.source_listing_id
             WHERE p.vin IN ({on})""", vins),
    ]


def proposals_from_rows(car_rows, ad_rows, cepik_rows, mark_rows):
    """{vin: proposal} from the rows of queries(); a car with nothing to propose (only a note to write
    and one already open) is left out."""
    ads, events, marks = {}, {}, {}
    for a in ad_rows:
        ads.setdefault(a["vin"], []).append(dict(a))
    for r in cepik_rows:
        try:
            events[r["vin"]] = [e for e in json.loads(r["events_json"] or "[]") if isinstance(e, dict)]
        except ValueError:
            events[r["vin"]] = []
    for m in mark_rows:
        marks.setdefault(m["vin"], []).append(dict(m))
    out = {}
    for c in car_rows:
        p = propose(dict(c), ads.get(c["vin"], []), events.get(c["vin"]), marks.get(c["vin"], []))
        if p:
            out[c["vin"]] = p
    return out


def proposals(conn, vins):
    """{vin: proposal} for these cars, read now (what a save writes)."""
    return proposals_from_rows(*query_batch(conn, queries(list(vins)))) if vins else {}


def _d(text):
    try:
        return date.fromisoformat((text or "")[:10])
    except ValueError:
        return None


def _pl(day):
    return day.strftime("%d.%m.%Y")


def cepik_import_gap(events):
    """What CEPiK says of the car's arrival: {"owner", "registered" (dates), "days", "extra" (the dates
    of extra technical inspections from the purchase to 90 days after the registration)}, or None
    without both dates."""
    def first(kind):
        return next((_d(e.get("date")) for e in events or [] if e.get("type") == kind and _d(e.get("date"))), None)
    owner, registered = first("pierwszy-wlasciciel"), first("pierwsza-rejestracja-w-polsce")
    if not owner or not registered:
        return None
    extra = sorted(d for e in events if e.get("type") == "badanie-techniczne-dodatkowe" and (d := _d(e.get("date")))
                   and owner <= d and (d - registered).days <= 90)
    return {"owner": owner, "registered": registered, "days": (registered - owner).days, "extra": extra}


def _gap_text(gap):
    text = (f"CEPiK pokazuje pierwszego właściciela w Polsce {_pl(gap['owner'])}, a pierwszą rejestrację "
            f"dopiero {_pl(gap['registered'])} – {gap['days']} dni przerwy, typowe dla naprawy przed rejestracją")
    if gap["extra"]:
        text += "; dodatkowe badanie techniczne " + ", ".join(_pl(d) for d in gap["extra"])
    return text


def _ad_evidence(ads, marks):
    """The strongest thing the ads say, newest ad first: ("ad", quote, ad), ("insurance", quote, ad),
    ("mention", quote, ad), ("portal", None, ad) or None. Dismissed marks and their ads' text count for nothing."""
    dismissed = {(m["source"], m["source_listing_id"]) for m in marks if m["dismissed"]}
    live = {(m["source"], m["source_listing_id"]): m["reason"] for m in marks if not m["dismissed"]}
    ads = [a for a in ads if (a["source"], a["source_listing_id"]) not in dismissed]
    for a in ads:
        reason = live.get((a["source"], a["source_listing_id"])) or ""
        quote = (reason[6:] if reason.startswith("text: ") else reason if reason and reason != "portal" else None) \
            or damage_in_text(a["raw_title"], a["raw_description"]) or a["past_damage"]
        if quote:
            return "ad", _as_written(plain_text(a["raw_title"], a["raw_description"]), quote.strip()), a
    for a in ads:
        text = plain_text(a["raw_title"], a["raw_description"])
        if m := _INSURANCE.search(text.lower()):
            return "insurance", excerpt(text, m.start() - 40, m.end() + 50), a
    for a in ads:
        if quote := damage_mention(a["raw_title"], a["raw_description"]):
            return "mention", quote, a
    for a in ads:
        if live.get((a["source"], a["source_listing_id"])) == "portal":
            return "portal", None, a
    return None


def propose(car, ads, events, marks):
    """The proposal for one car: {"kind": "cepik"|"ad"|"insurance"|"mention"|"portal"|"gap" (a damage entry) or
    "note", "text", "country", "report_date", "source" (an ad's URL or "CEPiK"), "ad_url"}, or None
    when only a note is left to write and the car has an open damage note already. `events`: the CEPiK
    report's events, None without a report."""
    country = damage_country(car.get("imported_from"), car.get("origin_market"))
    where = _FROM.get(country, "z Ameryki Północnej")
    gap = cepik_import_gap(events)
    repaired = gap if gap and gap["days"] >= REPAIR_GAP_DAYS else None
    newest = ads[0] if ads else None
    base = {"country": country, "ad_url": newest["source_url"] if newest else None}

    damages = [e for e in events or [] if is_cepik_damage_event(e) and not is_unclear_cepik_inspection(e)]
    unclear = sorted(d for e in events or [] if is_unclear_cepik_inspection(e) and (d := _d(e.get("date"))))
    if damages:
        return {**base, "kind": "cepik", "source": "CEPiK", "report_date": (damages[0].get("date") or "")[:10] or None,
                "text": "Według CEPiK: " + "; ".join(cepik_damage_events(json.dumps(damages))) + "."}

    found = _ad_evidence(ads, marks)
    if found:
        kind, quote, ad = found
        still_abroad = ad["import_offer"] and not events
        stop = "" if (quote or "")[-1:] in ".!?" else "."
        if kind in ("ad", "mention"):
            text = f"Wg ogłoszenia: „{quote}”{stop}"
        elif kind == "insurance":
            text = (f"Aukcja ubezpieczeniowa {where}, zakres nie podany – wg ogłoszenia: „{quote}”{stop} "
                    "Auto z aukcji ubezpieczyciela to prawie zawsze auto po szkodzie.")
        else:
            text = "Ogłoszenie oznaczone na portalu jako uszkodzone, zakres nie podany."
        if still_abroad:
            text += f" Oferta importera, auto było jeszcze {_IN.get(country, 'za granicą')}."
        if repaired:
            text += f" {_gap_text(repaired)}."
        report_date = repaired["owner"].isoformat() if repaired else (ad["scraped_at"] or "")[:10] or None
        return {**base, "kind": kind, "source": ad["source_url"], "ad_url": ad["source_url"],
                "report_date": report_date, "text": text}

    if repaired:
        return {**base, "kind": "gap", "source": "CEPiK", "report_date": repaired["owner"].isoformat(),
                "text": f"Import {where}, zakres szkody nie podany. Rozumowanie: {_gap_text(repaired)}. "
                        "Ogłoszenie nie wspomina o szkodzie."}

    if car.get("noted"):
        return None
    if gap:
        known = (f"CEPiK: pierwszy właściciel w Polsce {_pl(gap['owner'])}, pierwsza rejestracja "
                 f"{_pl(gap['registered'])} ({gap['days']} dni) – bez śladu naprawy przed rejestracją.")
    elif events is not None:
        known = "Raport CEPiK bez daty zakupu i rejestracji w Polsce."
    else:
        known = "Brak raportu CEPiK."
    if unclear:
        known += (" Dodatkowe badanie techniczne " + ", ".join(_pl(d) for d in unclear)
                  + ": wypadek albo wymogi ochrony środowiska (CEPiK ich nie rozróżnia).")
    todo = ["VIN na aukcjach Copart/IAAI"]
    if events is None:
        todo.insert(0, "tablica czeka na /plates – po zatwierdzeniu CEPiK (przerwa między zakupem a rejestracją)"
                    if car.get("card") else "tablica ze zdjęć → CEPiK (przerwa między zakupem a rejestracją)")
    return {**base, "kind": "note", "source": None, "report_date": None,
            "text": f"Import {where}. Ogłoszenie nie wspomina o szkodzie. {known} Do sprawdzenia: {'; '.join(todo)}."}


def save(conn, chosen):
    """Write proposals ({vin: proposal}) in one batch: a damage history entry (and the car's open damage
    note is resolved, the entry answers it) or the note. Returns (entries, notes) written."""
    statements, entries = [], 0
    for vin, p in chosen.items():
        if p["kind"] == "note":
            statements.append(review_note_statement(vin, "damage", p["text"], p["ad_url"]))
            continue
        entries += 1
        statements += [
            condition_report_statement(vin, accident_free=0, notes=p["text"], country=p["country"],
                                       report_date=p["report_date"], inspection_by=p["source"]),
            ("""UPDATE review_notes SET resolved_at = datetime('now')
                WHERE vin = ? AND topic = 'damage' AND resolved_at IS NULL""", (vin,)),
        ]
    if statements:
        query_batch(conn, statements)
        conn.commit()
    return entries, len(chosen) - entries
