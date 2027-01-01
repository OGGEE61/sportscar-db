"""VIN and registration-plate validation, shared by the scrapers and the web app.

This is the core of SportsCar DB: a VIN that passes `is_plausible_vin` becomes the
database key that links a scraped listing to a known car. Both sides must use this
one implementation so a VIN accepted by a scraper is never rejected by the app.
Change it only together with tests in tests/test_validation.py.
"""
import re
from datetime import date

# Used both to validate a whole string and to find VIN candidates inside free text
VIN_RE = re.compile(r"\b[A-HJ-NPR-Z0-9]{17}\b")


def is_plausible_vin(vin: str) -> bool:
    """Return True if vin looks like a real VIN.

    We can't use the ISO check digit for European cars (only NA-market VINs
    have a mandated check digit at position 9), so we use softer heuristics:
      - 17 chars, valid charset
      - at least 5 distinct characters  (rejects all-same-digit fakes)
      - no single character appears 7+ times (rejects heavily-repeated fakes)
    """
    if not vin or len(vin) != 17:
        return False
    vin = vin.upper()
    if not VIN_RE.fullmatch(vin):
        return False
    if len(set(vin)) < 5:
        return False
    if max(vin.count(c) for c in set(vin)) >= 7:
        return False
        
    # RULE 1: the main regex already excludes the letters I, O, Q
    
    # RULE 2: reject a masked ending (e.g. "XXXX")
    if "X" in vin[-4:]:
        return False
        
    # RULE 3: the VIS must end in digits; because of newer BMW serial numbers
    # (which contain letters) require at least 2 trailing digits instead of 4
    if not re.search(r"[0-9]{2}$", vin):
        return False

    # RULE 3b: a made-up serial number: the last 6 characters all the same (WBA85DP090N111111,
    # WDB4632741X000000) or ending in a run of 5 digits (JTDMF432101234567, ...PPP12345, 54321).
    # A real car with such a serial is about one in 100,000.
    serial = vin[-6:]
    if len(set(serial)) == 1 or vin[-5:] in "0123456789" or vin[-5:] in "9876543210":
        return False
    # The last 5 all the same (WBSTS010609B33333, WP1AG2A53HLB00000) or a run of 6 digits near the end
    # (WBSXH6XXXE1234566): typed by a seller hiding the VIN. A real car with such a serial is about one
    # in 10,000, and it is not lost: an ad without a plausible VIN is kept as a car without a VIN.
    if len(set(vin[-5:])) == 1 or any(vin[i:i + 6] in "0123456789" or vin[i:i + 6] in "9876543210"
                                      for i in range(9, 12)):
        return False
    # A masked part anywhere (WDDXXX0771F326915): no real VIN has three X in a row
    if "XXX" in vin:
        return False

    # RULE 4: the WMI (first 3 characters) must match a make in the DB (BMW, Audi, Merc, Porsche, Toyota, Alpina)
    valid_wmi = (
        r"^(WAU|WUA|TRU|WA1|"     # Audi
        r"WBA|WBS|WBY|WB[0-9A-Z]|5UX|5YM|3MW|3MF|" # BMW
        r"WAP|"                   # Alpina
        r"WDB|WDD|WDC|W1N|W1K|1MB|" # Mercedes
        r"VAG|VAD|"               # Mercedes G-Class built in Graz, Austria (Steyr-Daimler-Puch / Magna Steyr)
        r"WP0|WP1|"               # Porsche
        r"JT|"                    # Toyota
        r"1C6|3C6|"               # RAM
        r"JH[A-Z0-9]|SH[A-Z0-9]|1HG|2HG|" # Honda
        r"1F[A-Z0-9]|1Z[A-Z0-9]|3F[A-Z0-9]|WF[A-Z0-9])" # Ford
    )
    if not re.match(valid_wmi, vin):
        return False

    return True


# The manufacturer codes (WMI, the VIN's first characters) of each make the scrapers collect. A VIN
# whose code belongs to another of these makes is not the car's own (a Porsche 911 VIN in an Audi R8
# ad): it would link the ad to another car. Codes not listed here say nothing either way.
_MAKE_WMIS = {
    "audi": ("WAU", "WUA", "TRU", "WA1"),
    "bmw": ("WBA", "WBS", "WBY", "5UX", "5YM", "3MW", "3MF"),
    "mercedes": ("WDB", "WDD", "WDC", "W1N", "W1K", "VAG", "VAD"),
    "porsche": ("WP0", "WP1"),
    "toyota": ("JT",),
}
# Alpinas are built on BMWs and often carry BMW's codes
_MAKE_WMIS["alpina"] = ("WAP",) + _MAKE_WMIS["bmw"]


def vin_fits_make(vin: str, make: str) -> bool:
    """False when the VIN's manufacturer code belongs to another make than the ad's, True otherwise
    (including a make or a code not in _MAKE_WMIS)."""
    vin = (vin or "").upper()
    make = (make or "").strip().lower()
    own = next((codes for name, codes in _MAKE_WMIS.items() if make.startswith(name)), None)
    if own is None or vin.startswith(own):
        return True
    return not any(vin.startswith(codes) for name, codes in _MAKE_WMIS.items() if name != "alpina")


def is_valid_registration_plate(plate: str) -> bool:
    """Validate a Polish / EU registration plate string.

    Rules:
      - 4 to 8 characters max after removing whitespace, hyphens, dots
      - Pure uppercase ASCII alphanumeric [A-Z0-9] (no special chars or Polish diacritics)
      - Must contain at least one letter and at least one digit
      - Reject dummy text, blacklisted placeholders, and all-identical characters
    """
    if not plate or not isinstance(plate, str):
        return False
    cleaned = re.sub(r"[\s\-\.]", "", plate).upper()
    if not (4 <= len(cleaned) <= 8):
        return False
    if not re.fullmatch(r"[A-Z0-9]+", cleaned):
        return False
    if not (re.search(r"[A-Z]", cleaned) and re.search(r"[0-9]", cleaned)):
        return False
    blacklist = ["SALONPL", "BRAK", "AUTO", "TEST", "NIE", "XXX", "ALEJA", "STAN", "NOWY", "DEALER", "BEZWYP",
                 "BMW", "M40I", "XDRIVE"]  # model names mistaken for plates
    if any(bad in cleaned for bad in blacklist):
        return False
    if len(set(cleaned)) <= 1:
        return False
    return True


MIN_FIRST_REGISTRATION_YEAR = 1980


def is_valid_first_registration_date(value, today=None) -> bool:
    """True for an ISO date (YYYY-MM-DD) that is not in the future and not before 1980."""
    if not value or not isinstance(value, str):
        return False
    try:
        d = date.fromisoformat(value.strip())
    except ValueError:
        return False
    return d.year >= MIN_FIRST_REGISTRATION_YEAR and d <= (today or date.today())


# Origin markets whose damaged cars are sold from auctions there (Copart, IAAI): such a car is
# offered in Poland before it is shipped, so it has no Polish plate and its price is not the
# Polish market's.
OVERSEAS_ORIGINS = ("USA", "USA/Kanada", "Kanada")

# A VIN's ISO 3779 check digit (position 9) and model year code (position 10). A BMW built for the
# rest of the world has no check digit and a "0" for the year; one built for North America has both.
# Checked on the local copy (2026-12-30): every CEPiK-verified BMW from the USA or Canada (84) has
# them and none of the 196 BMWs from Poland or Europe does; cars for the Gulf states and Japan have them too.
# Not for Audi, VW and Porsche (their European VINs carry both) nor Mercedes (several markets do).
_VIN_VALUES = dict(zip("0123456789ABCDEFGHJKLMNPRSTUVWXYZ",
                       (*range(10), 1, 2, 3, 4, 5, 6, 7, 8, 1, 2, 3, 4, 5, 7, 9, 2, 3, 4, 5, 6, 7, 8, 9)))
_VIN_WEIGHTS = (8, 7, 6, 5, 4, 3, 2, 10, 0, 9, 8, 7, 6, 5, 4, 3, 2)
_MODEL_YEAR_CODES = "ABCDEFGHJKLMNPRSTVWXY123456789"   # 1980-2009, then again from 2010


def has_check_digit(vin: str) -> bool:
    """True when the VIN's 9th character is its ISO 3779 check digit."""
    vin = (vin or "").upper()
    if len(vin) != 17 or any(c not in _VIN_VALUES for c in vin):
        return False
    total = sum(_VIN_VALUES[c] * w for c, w in zip(vin, _VIN_WEIGHTS)) % 11
    return vin[8] == ("X" if total == 10 else str(total))


def is_north_american_bmw_vin(vin: str, year) -> bool:
    """A BMW VIN in the North American format: a check digit and the model year code of the car's year
    (±1, the model year runs ahead). Also true for Gulf and Japanese cars, which use it too."""
    vin = (vin or "").upper()
    if not year or not vin.startswith(_MAKE_WMIS["bmw"]) or not has_check_digit(vin):
        return False
    return vin[9] in {_MODEL_YEAR_CODES[(year + d - 1980) % 30] for d in (-1, 0, 1)}


# Codes of cars built in the USA for North America (a European X3, built there too, has WBA or WBS)
_US_BMW_WMIS = ("5UX", "5YM")
# The VW group fills positions 7-9 with ZZZ outside North America
_VAG_WMIS = ("WAU", "WUA", "TRU", "WP0", "WP1")


# Markets whose cars can have a VIN in the North American format: no hint for a car known to be from one
NA_VIN_FORMAT_MARKETS = ("Zatoka Perska", "Japonia")


def north_american_vin(vin: str, year):
    """Why the VIN is in the North American format, or None. A hint for a person to confirm: Gulf and
    Japanese BMWs use the format too. Checked on the local copy (2026-12-31): of 599 such cars none is
    known as Polish or European, 3 are from the Gulf. Mercedes is left out (several markets share its format)."""
    vin = (vin or "").upper()
    if len(vin) != 17:
        return None
    if vin.startswith(_US_BMW_WMIS):
        return f"VIN {vin[:3]}: BMW zbudowane w USA na Amerykę Północną"
    if vin.startswith(_VAG_WMIS) and "ZZZ" not in vin:
        return "VIN bez „ZZZ”: Audi i Porsche mają taki tylko na Amerykę Północną"
    if is_north_american_bmw_vin(vin, year):
        return "VIN z cyfrą kontrolną i kodem rocznika: tak BMW oznacza auta na Amerykę Północną (też Zatokę i Japonię)"
    return None


# What a reviewer can decide a car's origin market to be. "USA/Kanada": a North American car whose
# VIN and ads do not say which of the two (the market resolver stores it too).
ORIGIN_CHOICES = ["Polska", "Europa", "USA", "Kanada", "USA/Kanada", "Japonia", "Szwajcaria", "Zatoka Perska"]
# The origin market a reviewer sets when no market can be told (the Weryfikacja page, the car page)
ORIGIN_UNKNOWN = "nieznany"


# Nearly new cars are dealer stock ("salonówki"), not the used-car market this project
# tracks. Applies to every model: scrapers skip them and the database hides their sightings.
DEALER_MAX_AGE_DAYS = 365
DEALER_MAX_KM = 20_000
# A car from this or last model year with delivery mileage is unsold stock, registered or not
DELIVERY_MAX_KM = 1_000


def is_dealer_new(year, mileage_km, first_registration_date=None, on=None) -> bool:
    """True for dealer stock: a car under a year old with under 20 000 km, or a car from
    this or last model year with under 1 000 km.

    Age comes from the first registration date when it is a valid date, else from the
    model year (same calendar year as `on` counts as under a year; older never does).
    Unknown mileage or age is never treated as dealer stock. `on` is the date the ad
    was seen (default today).
    """
    if mileage_km is None or mileage_km >= DEALER_MAX_KM:
        return False
    on = on or date.today()
    if mileage_km < DELIVERY_MAX_KM and year and year >= on.year - 1:
        return True
    if is_valid_first_registration_date(first_registration_date, today=on):
        return (on - date.fromisoformat(first_registration_date.strip())).days < DEALER_MAX_AGE_DAYS
    return bool(year) and year >= on.year


# A seller sometimes types "184" for 184 000 km. Below 10 it is a stand-in ("1"), not a mileage.
THOUSANDS_MIN, THOUSANDS_MAX = 10, 999
# The ad's text alone proves it only for a car older than this: a new one may mention "100 tys. km" of warranty
THOUSANDS_TEXT_MIN_AGE_YEARS = 3


def may_be_thousands(mileage_km) -> bool:
    """True when an ad's mileage is so low that it may be given in thousands of km."""
    return mileage_km is not None and THOUSANDS_MIN <= mileage_km <= THOUSANDS_MAX


def ad_mileage(mileage_km, year=None, text=None, cepik_km=None, on=None):
    """The ad's mileage in km, with "184" read as 184 000 when something else says so.

    Cars with a real mileage of a few hundred km exist (a stored M4 GTS, a GR Yaris), so a low number
    alone changes nothing. CEPiK's last odometer reading decides when there is one: it must be of the
    same order as the number in thousands. Without it, the ad's text must give the same number in
    thousands ("184 tys", "184 000 km"), not as a price or a warranty limit.
    """
    if not may_be_thousands(mileage_km):
        return mileage_km
    thousands = mileage_km * 1000
    if cepik_km:
        return thousands if cepik_km >= 1000 and cepik_km / 2 <= thousands <= cepik_km * 3 else mileage_km
    if not year or year > (on or date.today()).year - THOUSANDS_TEXT_MIN_AGE_YEARS:
        return mileage_km
    plain = re.sub(r"<[^>]+>|&nbsp;|\\", " ", text or "")
    for found in re.finditer(rf"(?<![\d.,])(?<!\d ){mileage_km}\s*(?:ty[sś]|[.,]?\s?000(?!\d))(?!\w*\.?\s*(?:zł|zl|pln|eur|€))",
                             plain, re.IGNORECASE):
        if "gwaranc" not in plain[max(0, found.start() - 60):found.end() + 40].lower():
            return thousands
    return mileage_km


# CEPiK events telling of a damage: a major damage an insurer paid ("Powstanie szkody istotnej"), or an
# additional technical inspection ordered after an accident. That inspection's kind reads "Uczestniczył w
# wypadku lub narusza wym. ochr. środowiska", so it can be an emissions matter too: a person checks it.
CEPIK_DAMAGE_KINDS = {"szkoda-istotna": "szkoda istotna",
                      "badanie-techniczne-dodatkowe": "dodatkowe badanie techniczne po wypadku"}


def is_unclear_cepik_inspection(event) -> bool:
    """An extra technical inspection whose kind is "Uczestniczył w wypadku lub narusza wym. ochr.
    środowiska": an accident or an emissions matter (a loud exhaust, a removed DPF), CEPiK does not
    say which. Not a damage by itself (the user's decision of 2026-12-28): a note says what to check."""
    return (isinstance(event, dict) and event.get("type") == "badanie-techniczne-dodatkowe"
            and any("narusza" in str(d.get("value") or "").lower() for d in event.get("details") or [] if isinstance(d, dict)))


def is_cepik_damage_event(event) -> bool:
    if not isinstance(event, dict) or event.get("type") not in CEPIK_DAMAGE_KINDS:
        return False
    if event["type"] == "szkoda-istotna":
        return True
    return any("wypadk" in str(d.get("value") or "").lower() for d in event.get("details") or [] if isinstance(d, dict))


# VAG / VAD: G-Class built in Graz, Austria (Steyr-Daimler-Puch / Magna Steyr)
MERCEDES_WMI = ("WDB", "WDC", "WDD", "WDF", "W1K", "W1N", "W1V", "4JG", "55S", "VAG", "VAD")


def is_other_mercedes_chassis(vin, chassis) -> bool:
    """True when a European Mercedes VIN (WDB2110771...) names a chassis other than `chassis`.

    A VIN of another make (a typo or a wrong number in the ad) is also ruled out. Otherwise only
    positions 4-6 in digits count: US-spec VINs (WDDHF...) code the model in letters, so they
    and a missing VIN are never ruled out.
    """
    vin = (vin or "").strip().upper()
    if len(vin) == 17 and not vin.startswith(MERCEDES_WMI):
        return True
    code = vin[3:6]
    return len(code) == 3 and code.isdigit() and code != chassis


# ── Damage stated in the ad's text ───────────────────────────────────────────
# Sellers often leave the portal's "damaged" box unticked and say it in the title or description.
# Only wording that offers the car in a damaged state counts; a repaired past damage ("miał
# uszkodzony przód, wymieniono…") is history, not the car's state, and is left alone.
_TAGS = re.compile(r"<[^>]+>")
_NOT_DAMAGED = r"(?:nie|bez|brak|żadn\w+|nigdy|nie\s*był\w*)\s+(?:\w+\s+){0,2}"
# Offers of cars standing at US insurance auctions (import brokers' templates)
_DAMAGE_AUCTION = re.compile(
    r"uszkodzenie auta\s*:|rodzaj szkody\s*:|dokument\s*:\s*salvage|salvage (?:title|certificate)|numer lota|"
    r"run\s*&\s*drive|primary damage|\bcopart\b|\biaai\b|(?:licytacji|aukcji)\s+firm\w*\s+ubezpieczeniow|"
    r"szacunkowy koszt zakupu wraz z transportem")
_DAMAGE_TITLE = re.compile(r"(?<!nie)uszkodz|(?<!nie)rozbit|po wypadku|po kolizji|do naprawy|do remontu|powypadk|\bdamaged\b|"
                           r"\b(?:mała|lekka|drobna)\s+szkoda")
_DAMAGE_OFFER = re.compile(
    r"(?:sprzedam|sprzedaż|oferuję|na sprzedaż)[^.!?]{0,60}uszkodzon|"
    r"(?:auto|samoch[oó]d|pojazd|egzemplarz)\s+(?:jest\s+)?(?:mocno\s+|lekko\s+)?uszkodzon|"
    r"(?:auto|samoch[oó]d|pojazd)\s+do\s+(?:naprawy|remontu|odbudowy)|"
    r"do naprawy (?:blacharskiej|lakierniczej|tył|tyln|przód|przedn|bok|zderzak|lamp)|"
    r"(?:lekko|mocno)\s+uszkodzon|uszkodzon[yae]\s+(?:lew[ya]|praw[ya]|przód|tył|bok|podwozie)|"
    r"uszkodzenia\s+(?:widoczne|jak)\s+na\s+zdj|w\s+stanie\s+uszkodzonym|"
    r"po\s+(?:kolizji|wypadku|stłuczce),?\s+do\s+naprawy|uwaga\s*:?\s*pojazd uszkodzon|"
    r"uszkodzon\w*\s+(?:jak\s+|widoczn\w*\s+)?na\s+zdj|"
    r"(?:auto|samoch[oó]d|pojazd)\s+(?:\w+\s+)?(?:ma|posiada)\s+(?:\w+\s+){0,4}uszkodzeni|"
    r"(?:auto|samoch[oó]d)\s+z\s+(?:lekk|mał|drobn|niewielk)\w*\s+szkod|"
    r"sprowadzon\w*,\s*uszkodzon|wizualnie\s+po\s+(?:obcier|stłucz|kolizj)|"
    r"uszkodzenia\s+to\s+(?:podwozie|przód|tył|bok)|"
    r"(?:przód|tył|bok|zderzak)\s+do\s+(?:\w+\s+)?(?:poprawki|naprawy)|"
    r"w\s+trakcie\s+(?:odbudowy|naprawy|remontu)|(?:przód|tył|bok)\s+(?:jest\s+)?rozebran")
# Work still going on: not history, though the words are those of a repair
_ONGOING = re.compile(r"do naprawy|w\s+trakcie\s+(?:odbudowy|naprawy|remontu)")
# The same sentence says the damage is in the past or was repaired
_DAMAGE_PAST = re.compile(
    r"napraw(?:i|ion|a\b|ie\b|ą\b)|wymieni|odbudow|usunięt|zrobion|miał\w*\s|był\w*\s|został\w*\s|"
    r"kupion\w*\s|sprowadzon\w*\s+(?:\w+\s+){0,6}jako|kilka lat temu|w przeszłości|histori")


def damage_in_text(title, description):
    """The wording that offers the car as damaged, or None.

    For ads whose seller did not tick the portal's "damaged" box. Returns a short quote (shown
    with the "Uszkodzony" marker), so a wrong match can be seen and dismissed on the car's page.
    """
    title = " ".join(_TAGS.sub(" ", title or "").lower().split())
    text = " ".join(_TAGS.sub(" ", description or "").lower().replace("&amp;", "&").split())
    if (m := _DAMAGE_TITLE.search(title)) and not re.search(_NOT_DAMAGED + r"(?:uszkodz|rozbit)", title):
        return title[max(0, m.start() - 30):m.end() + 30].strip()
    if m := _DAMAGE_AUCTION.search(text):
        return text[max(0, m.start() - 20):m.end() + 60].strip()
    for sentence in re.split(r"(?<=[.!?])\s+|\s[-–•*]\s", text):
        m = _DAMAGE_OFFER.search(sentence)
        if not m:
            continue
        # The past tense counts only near the match: a long sentence without stops ("…uszkodzony jak
        # na zdjęciach … w carfax wcześniej nic nie było") is not history because of a far-off "było"
        near = sentence[max(0, m.start() - 80):m.end() + 80]
        if re.search(_NOT_DAMAGED + r"uszkodz", sentence) or _DAMAGE_PAST.search(_ONGOING.sub("", near)):
            continue
        return sentence[max(0, m.start() - 40):m.end() + 60].strip()
    return None



# Damage the ad says the car had and that is behind it (repaired, or bought damaged and fixed): the
# car's history, not an offer of a damaged car (damage_in_text). It is not marked "Uszkodzony"; a
# person adds it to the damage history from the Weryfikacja page, so a wrong match costs one click.
_PAST_DAMAGE = re.compile(
    r"(?:sprowadzon|kupion|zakupion|przywiezion|importowan)\w*\s+(?:\w+\s+){0,6}?"
    r"(?:z|po)\s+(?:\w+\s+){0,2}?(?:szkod|uszkodzeni|kolizj|stłuczk|wypadk)|"
    r"(?:sprowadzon|kupion)\w*\s+(?:\w+\s+){0,4}?(?:i|oraz)\s+(?:\w+\s+)?naprawion|"
    r"(?:\bpo|\bz)\s+(?:\w+\s+){0,2}?(?:szkodzie|kolizji|stłuczce|wypadku)\b(?!\s*\??\s*(?:nie|nigdy))|"
    r"\bpo\s+naprawie\s+(?:\w+\s+)?(?:przodu|tyłu|boku|zderzaka|błotnika|maski|drzwi|blacharsk|lakierniczej|powypadkowej)|"
    r"\b(?:był|była|było|zostało|został|została)\s+(?:\w+\s+){0,3}?(?:uszkodzon|rozbit|naprawian\w*\s+po)|"
    r"(?:miał|miała|miało|posiada)\w*\s+(?:\w+\s+){0,3}?(?:szkod|kolizj|stłuczk|uszkodzeni)|"
    r"(?:w|z)\s+(?:swojej\s+|jego\s+)?histori\w*\s+(?:\w+\s+){0,2}?(?:szkod|kolizj|stłuczk|uszkodzeni)|"
    r"zdjęci\w*\s+(?:\w+\s+){0,2}?(?:uszkodze|sprzed\s+naprawy|szkody|z\s+naprawy|naprawy)")
# The same sentence says there was no damage, or the match is about something else
_NO_PAST_DAMAGE = re.compile(
    # Not "bezwypadkowy": sellers write it and still tell of a parking scrape in the same sentence
    r"\b" + _NOT_DAMAGED + r"(?:szkod|kolizj|stłucz|uszkodz|wypadk)|"
    r"(?:nie|nigdy)\s+(?:\w+\s+){0,2}(?:był|miał)\w*\s+(?:\w+\s+){0,2}(?:uszkodz|rozbit|szkod|kolizj)|"
    r"obcierk|ryski|odprysk|"
    r"nie\s+jest\s+(?:\w+\s+){0,4}?(?:odbudow|po\s+(?:\w+\s+)?(?:wypadk|szkod|kolizj))|"   # "nie jest to egzemplarz odbudowany po wypadku"
    r"hamowani\w*\s+po\s+kolizji|"                                                         # equipment: braking after a collision
    r"\b(?:jeśli|jeżeli|gdyby)\b")                                                          # "jeśli coś było uszkodzone"


def past_damage_in_text(title, description):
    """The wording that says the car was damaged before (and repaired), or None. An ad that offers the
    car as damaged now is damage_in_text's: None here."""
    if damage_in_text(title, description):
        return None
    text = " ".join(_TAGS.sub(" ", f"{title or ''}. {description or ''}").lower().replace("&amp;", "&")
                    .replace("nie groźn", "niegroźn").split())
    for sentence in re.split(r"(?<=[.!?])\s+|\s[-–•*]\s", text):
        m = _PAST_DAMAGE.search(sentence)
        # Only near the match: a long sentence without stops can deny something else far away
        if m and not _NO_PAST_DAMAGE.search(sentence[max(0, m.start() - 80):m.end() + 80]):
            return sentence[max(0, m.start() - 60):m.end() + 80].strip()
    return None

# ── Import offers of brokers ──────────────────────────────────────────────────
# A broker lists a car still at an auction or a dealer abroad (USA, Canada, Japan, Korea): the price
# is an estimate of what the car would cost to buy and bring, not a price of a car in Poland. Its
# sightings are kept (the VIN stays known) and left out of the market data (excluded_reason
# 'import_offer'). A private seller's "zdjęcia z aukcji do wglądu" is a car already imported: not this.
_IMPORT_OFFER = re.compile(
    r"cena,? za którą zakupimy samoch[oó]d|propozycj\w+ do sprowadzenia|szac\w+ koszt\w* zakupu|"
    r"oferta dotyczy importu samochodu|dostępny do zakupu i (?:bezpośredniego )?importu|do wylicytowania|"
    r"importu z aukcji|inspekcji przed licytacją|(?:aukcj|licytacj)\w*\s+firm\w*\s+ubezpieczeniow|"
    r"koszt\w* zakupu (?:i importu |wraz z )|z licytacji w usa|do kupienia na aukcji|"
    r"ofert\w* licytacji|dostępny na aukcji w|będzie licytowany|szacowana cena (?:z transportem|zakupu|podana)|"
    r"sprzedawany przez firmę ubezpieczeniową|wylicytowanie pojazdu|przedmiotem aukcji jest")


def is_import_offer(title, description) -> bool:
    """True for a broker's offer of a car still abroad, priced at an estimated cost of buying it."""
    text = " ".join(_TAGS.sub(" ", f"{title or ''} {description or ''}").replace("\\", "")
                    .replace("&nbsp;", " ").lower().split())
    return bool(_IMPORT_OFFER.search(text))


# Equipment that only North American cars have, as the ads list it (BMW option codes with their Polish
# names, Mercedes codes with their English ones). An ad that names one is very likely an import from
# the USA or Canada even when it says nothing about the origin. These are hints for a person to decide
# on (the Weryfikacja page), not an origin market: a European car can be described with a US build
# sheet copied from a decoder.
NORTH_AMERICAN_EQUIPMENT = (
    ("Kanada", "wersja na Kanadę", r"wersja krajowa\W{0,3}\(?kanad|canad(?:a|ian) version|\b460\s+canada"),
    ("USA", "wersja na USA", r"wersja krajowa\W{0,3}\(?(?:usa|stany)|\bu\.?\s?s\.?a?\.? version|\b494\s+u\.?s\.?\b"),
    ("USA", "tuner satelitarny (SiriusXM, tylko USA i Kanada)",
     r"(?:tuner|radio|odbiornik)\w*\s+satelit|satelit\w*\s+(?:tuner|radio)|satellite (?:radio|tuner)|sirius"),
    ("USA", "VIN widoczny przez szybę (8SM, wymóg USA)",
     r"\b(?:s0?)?8sm\b|numer identyfikacyjny\w*\s+(?:samochodu|pojazdu)?\s*widoczn|identification label under windshield"),
    ("USA", "licznik w milach z opisami po angielsku", r"instrument with miles"),
)



# ── Import route: the country a car was brought to Poland from ───────────────────────────────
# Not the market it was built for (origin_market, from the VIN and the ad's words on the version):
# a European car bought at a Japanese auction is "Europa" by version and "Japonia" by route.
NOT_IMPORTED = "Salon Polska"
# Genitive forms in ads ("sprowadzony z Niemiec") -> the country as stored
_IMPORT_FROM = {
    "niemiec": "Niemcy", "holandii": "Holandia", "belgii": "Belgia", "francji": "Francja",
    "włoch": "Włochy", "wloch": "Włochy", "austrii": "Austria", "szwajcarii": "Szwajcaria",
    "szwecji": "Szwecja", "norwegii": "Norwegia", "danii": "Dania", "czech": "Czechy",
    "hiszpanii": "Hiszpania", "luksemburga": "Luksemburg", "anglii": "Wielka Brytania",
    "wielkiej brytanii": "Wielka Brytania", "uk": "Wielka Brytania", "usa": "USA",
    "stanów": "USA", "stanow": "USA", "stanów zjednoczonych": "USA", "ameryki": "USA",
    "kanady": "Kanada", "japonii": "Japonia", "dubaju": "Zatoka Perska", "emiratów": "Zatoka Perska",
    "emiratow": "Zatoka Perska", "zea": "Zatoka Perska", "korei": "Korea",
}
IMPORT_COUNTRIES = sorted(set(_IMPORT_FROM.values())) + [NOT_IMPORTED]
_COUNTRY = "|".join(sorted((re.escape(k) for k in _IMPORT_FROM), key=len, reverse=True))
# "sprowadzony z Niemiec", "sprowadzona ze Szwajcarii", "import z Japonii", "auto z Holandii", "kupiony w USA"
_IMPORTED_RE = re.compile(
    rf"\b(?:sprowadz\w*|import\w*|przywiezion\w*|kupion\w*|auto|autko|samoch[oó]d|pochodz\w*|aukcj\w*)"
    rf"(?:\s+\w+){{0,2}}?\s+(?:z|ze|w|we|na)\s+({_COUNTRY})\b", re.I)
# "krajowy" / "auto krajowe", not "wersja krajowa Kanada" (an equipment code) or "droga krajowa 78";
# "z polskiego salonu", not a dealer's "pochodzą z polskich salonów" about its whole stock
_NOT_IMPORTED_RE = re.compile(r"\b(?:salon(?:u|owy|owa)?\s+(?:polska|pl|polski)|polski(?:ego|m)?\s+salon(?:u|ie)?\b|krajow[ye]\b|"
                              r"kupion\w*\s+w\s+polskim\s+salonie)", re.I)
_US_AUCTION_RE = re.compile(r"\b(?:copart|iaai|manheim)\b", re.I)
# "nie jest z USA", "nie sprowadzony z Niemiec": a denial names no route
_DENIAL_RE = re.compile(r"\bnie\s+(?:jest\s+|był\w*\s+|pochodzi\s+)?(?:sprowadz\w*\s+)?(?:z|ze)\s+\w+", re.I)


def import_country_from_text(description: str):
    """The country an ad says the car was brought from (one of IMPORT_COUNTRIES), NOT_IMPORTED for a
    car bought new in Poland, or None when the ad does not say, or names two countries (a broker's
    template: "Oferta sprowadzenia auta z Korei. Autko ze Stanów")."""
    text = _DENIAL_RE.sub(" ", description or "")
    countries = {_IMPORT_FROM[m.group(1).lower()] for m in _IMPORTED_RE.finditer(text)}
    if len(countries) > 1:
        return None
    if countries:
        return countries.pop()
    if _US_AUCTION_RE.search(text):
        return "USA"
    if _NOT_IMPORTED_RE.search(text):
        return NOT_IMPORTED
    return None


def north_american_equipment(description: str):
    """(market, reasons) when the ad lists equipment only North American cars have, else (None, []).
    Canada wins over the USA when both appear (a Canadian car has the satellite tuner too)."""
    text = (description or "").lower()
    found = [(market, reason) for market, reason, pattern in NORTH_AMERICAN_EQUIPMENT if re.search(pattern, text)]
    if not found:
        return None, []
    market = "Kanada" if any(m == "Kanada" for m, _ in found) else "USA"
    return market, [reason for _, reason in found]


def yes_no(value):
    """1 / 0 for a portal's yes-or-no field ("1"/"0", True/False), None when it is missing or unclear."""
    if value is True or value in ("1", 1):
        return 1
    if value is False or value in ("0", 0):
        return 0
    return None
