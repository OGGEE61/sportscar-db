"""Rarity tags read from an ad: limited and special editions, a rare past (a full restoration, an army
car), individual paints, special interiors
(the dashboard's "Rzadkości" and the points of "Auto dnia").

Each rule: (kind, label, regex, makes or None). Labels are Polish (UI). The text is the ad's title,
description and equipment, lowercased, without HTML (ad_text). A hit is dropped when a word just
before it says the feature is only a look ("styl CS", "lotka GTS", "felgi Black Series") or a
detail ("przeszycia w kolorze czerwonym").

The rules were tuned on the active ads of December 2026: a tag is a hint read from the seller's
text, not a verified fact.
"""
import re

_TAGS = re.compile(r"<[^>]+>")

EDITION, HISTORY, PAINT, INTERIOR = "edycja", "historia", "lakier", "wnętrze"

RULES = [
    # ── Limited and special editions ────────────────────────────────────────────────────────────
    (EDITION, "M4 CSL", r"\bm4\s*csl\b", ("BMW",)),
    (EDITION, "CS", r"\bm[2345]\s*cs\b|\bcs\s+f8[0237]\b|\bm[2345]\s*\(?cs\)?\s*(?:f\d\d|g\d\d)", ("BMW",)),
    (EDITION, "M4 GTS", r"\bm4\s*gts\b", ("BMW",)),
    (EDITION, "Edycja jubileuszowa M", r"30\s*jahre|edition\s*35|35\s*jahre|50\s*jahre|edition\s*50|heritage\s*edition", ("BMW",)),
    (EDITION, "Edycja specjalna BMW", r"\bedition\s+(?:m\s*heritage|black\s*fire|shadow\s*edition|competition\s*sport|bmw\s*individual)|\bfirst\s+edition\b", ("BMW",)),
    (EDITION, "AMG Black Series", r"black\s*series", ("Mercedes-Benz",)),
    (EDITION, "AMG edycja limitowana", r"grand\s*edition|final\s*edition|edition\s*463\b|\bedition\s*(?:1|one)\b(?=.{0,40}\bg\s*63|.{0,10}\bamg)|\bg\s*63.{0,40}\bedition\s*(?:1|one)\b", ("Mercedes-Benz",)),
    (EDITION, "Porsche RS", r"\bgt[234]\s*rs\b|\bspyder\s*rs\b", ("Porsche",)),
    (EDITION, "Porsche Heritage / Exclusive", r"heritage\s*design|turbo\s*s\s*exclusive|exclusive\s*series", ("Porsche",)),
    (EDITION, "Audi edycja limitowana", r"\bdecennium\b|nogaro\s*edition|carbon\s*edition|\bedition\s*one\b|\bgt\s*spyder\b|\br8\s*gt\b|\brs\s*6\s*gt\b|\bvorsprung\b(?=.{0,30}\bedition)", ("Audi",)),
    (EDITION, "GR Yaris edycja limitowana", r"\bmorizo\b|\bogier\b|rovanper\w*|\bkazuya\b|sebastien\s*ogier", ("Toyota",)),
    (EDITION, "Limitowana", r"\blimit\w*\s+(?:edycj|seri|edition)|\blimited\s+edition|edycj\w*\s+limit|\bnr\.?\s*\d{1,4}\s*/\s*\d{2,4}\b|\b\d{1,4}\s*(?:z|/|of)\s*\d{2,4}\s*(?:egzemplarz|sztuk|wyprodukowan|limited|made)", None),

    # ── A rare past ─────────────────────────────────────────────────────────────────────────────
    # The whole car restored: not "felgi po renowacji", "renowacja wnętrza" or "do odrestaurowania"
    (HISTORY, "Pełna renowacja", r"\bpo\s+(?:pełnej|kompletnej|całkowitej)\s+(?:renowacji|odbudowie|restauracji)\b(?!\s+(?:wnętrz|tapicer|silnik|skrzyn|felg|lakier|zawiesz))|(?<!nie )(?<!nie jest )\b(?:idealnie|pięknie|starannie|całkowicie|kompletnie|w\s+pełni)\s+odrestaurowan[ya]\b|\brozebran[ya]\s+do\s+(?:każdej|ostatniej|najmniejszej)\s+śrub", None),
    (HISTORY, "Po wojsku", r"\bzasob\w+\s+mon\b|\bz\s+demobilu\b|\bbundeswehr|\b(?:z|ze)\s+(?:\w+\s+)?armii\b|\bkupion\w+\s+(?:od|z)\s+wojska\b|\bwojskow\w+\s+książk\w+\s+serwisow", None),

    # ── Individual paints ───────────────────────────────────────────────────────────────────────
    (PAINT, "BMW Individual", r"(?:lakier\w*|kolor\w*|paint)\W{1,15}(?:z\s+palety\s+)?(?:bmw\s+)?individual|individual\s+(?:lakier|kolor|paint|colou?r)|\bindividual\s+(?!shadow|lights|high|headliner|line|tapicer|skór|leather|interior|wnętrz|dywanik|piano|klav|fineline|listw)(?:[a-zé]+\s+){0,2}(?:metallic|matt|grey|gray|green|blue|blau|grün|grau|red|rot|orange|yellow|gelb|violet|purple|white|weiss|black|schwarz|bronze|gold|silver)\b", ("BMW", "Alpina")),
    (PAINT, "Paint to Sample", r"paint\s*to\s*sample|\bpts\b|lakier\s+na\s+zam[óo]wienie", ("Porsche",)),
    (PAINT, "Lakier designo", r"(?:lakier\w*|kolor\w*|paint)\W{1,15}(?:mercedes\s+)?designo|designo\s+(?!skór|leather|tapicer|interior|wnętrz|nappa|headliner|in\.|trim|pakiet|edition)(?:[a-z]+\s+){0,2}(?:magno|metallic|grey|gray|white|blue|green|red|black|brown|bronze|silver|platinum|graphite|allanite|cashmere|diamond|hyacinth|mocha|night)", ("Mercedes-Benz",)),
    (PAINT, "Lakier Manufaktur", r"\bmanufaktur\b(?!\s+(?:skór|leather|tapicer|interior|wnętrz|nappa))", ("Mercedes-Benz",)),
    (PAINT, "Audi exclusive", r"(?:lakier\w*|kolor\w*|paint)\W{1,15}audi\s*exclusive|audi\s*exclusive\W{1,5}(?:lakier|kolor|paint)", ("Audi",)),
    (PAINT, "Lakier mat", r"\bfrozen\b|\bmatow\w*\s+lakier|lakier\w*\s+matow|\bmatt?\s+(?:black|grey|gray|white|blue)|\bmagno\b|\bmatt\b(?!\w)(?!\s*ppf)", None),
    (PAINT, "Rzadki kolor", r"sakhir|imola\s*red|laguna\s*seca|austin\s*yellow|java\s*green|twilight\s*purple|daytona\s*violet|techno\s*violet|fire\s*orange|toronto\s*red|isle\s*of\s*man|s[aã]o\s*paulo|yas\s*marina|long\s*beach\s*blue|interlagos|estoril\s*blu|miami\s*blue|lava\s*orange|python\s*green|shark\s*blue|gentian\s*blue|\bchalk\b|kreide|mamba\s*green|nardo|kyalami|tanzanite|riviera\s*blue|signal\s*green|acid\s*green|ultra\s*violet|voodoo\s*blue|sunset\s*orange|valencia\s*orange|petrol\s*mica|green\s*hell|hyper\s*green|dravit|frozen\s*deep\s*green|imperialrot|signalgelb|speed\s*yellow|racing\s*yellow|guards\s*red|ruby\s*star|viper\s*green|mexico\s*blue|rubystone|lizard\s*green|crayon", None),

    # ── Special interiors ───────────────────────────────────────────────────────────────────────
    (INTERIOR, "Skóra Merino / Individual", r"\bmerino\b|individual\s+(?:skór|leather|wnętrz|interior)|rozszerzon\w+\s+skór|extended\s+leather", ("BMW", "Alpina")),
    (INTERIOR, "Fotele kubełkowe carbon", r"m\s*carbon\s*(?:bucket|fotel|seats|kube)|fotel\w*\s+(?:kube[łl]\w+\s+)?(?:m\s+)?carbon|carbon\w*\s+(?:fotel|kube)|full\s*bucket|w\s+pełni\s+kubełk|recaro|3d\b(?=.{0,30}fotel)|fotel\w*.{0,30}druk\w*\s+(?:w\s+technologii\s+)?3d", None),
    (INTERIOR, "Kolorowe wnętrze", r"(?:wnętrz\w*|tapicerk\w*|skór\w*|interior|leather)\s+(?:w\s+kolorze\s+)?(?:\w+\s+){0,2}(?:czerwon|bordow|bordeaux|koniak|cognac|tartufo|brąz|karmel|kremow|beż|biał|pomarańcz|niebiesk|fjord|silverstone|kyalami|sakhir|tiefsee|zielon|turkus|chalk|graphite\s*blue|mojave|fiona\s*red|ivory|cream|tan\b|saddle|mocca|espresso|vermilion|adelaide|yas\s*marina)(?!\w*\s+(?:nic|nitk|obszyc|przeszyc|szw|pas))|(?:czerwon|bordow|koniakow|kremow|beżow|biał|pomarańczow|brązow|karmelow|niebiesk|zielon)(?:a|e|ą|ej)\s+(?:skór|wnętrz|tapicerk)|(?:cognac|bordeaux|tan|red|cream|ivory)\s+(?:leather|interior)|kyalami\s*orange|fiona\s*red|silverstone|tartufo|cognac|koniak|mojave|vermilion|adelaide\s*grey|tacora|coral\s*red|magma\s*red", None),
    (INTERIOR, "Wnętrze designo / Exclusive", r"designo\s+(?:skór|leather|wnętrz|interior|nappa)|exclusive\s+(?:leather|interior|wnętrz)|leather\s*to\s*sample|exclusive\s*manufaktur\s+(?:wnętrz|interior)|\bnappa\s+exclusive", None),
    (INTERIOR, "Manual", r"manual\w*\s+skrzyni|skrzyni\w*\s+manual|\bmanual\b|\bmanualn\w+|6-?\s*bieg\w*\s+manual|\bm6\b(?=.*skrzyn)", None),
]
# The pearls: editions made in small numbers, cars with a rare past and paints made to order. The dashboard's "Rzadkości"
# lists only ads with one of these; the other tags (options like Merino leather, carbon seats, a
# manual, standard M colours) only add points to "Auto dnia".
PEARLS = {"M4 CSL", "CS", "M4 GTS", "Edycja jubileuszowa M", "Edycja specjalna BMW", "AMG Black Series",
          "AMG edycja limitowana", "Porsche RS", "Porsche Heritage / Exclusive", "Audi edycja limitowana",
          "GR Yaris edycja limitowana", "Limitowana", "BMW Individual", "Paint to Sample", "Lakier Manufaktur",
          "Audi exclusive", "Pełna renowacja", "Po wojsku"}
# A real halo edition costs far more than the model's usual ad: one priced below this multiple of the
# model's median is a regular car whose ad names the edition ("M2 CS" G87 for 123 000 zł)
HALO_MIN_PRICE = {"AMG Black Series": 2.5, "CS": 1.3, "M4 CSL": 1.3, "M4 GTS": 1.3, "Porsche RS": 1.3}
MANUAL_NORMAL = ("Toyota", "Honda")   # every GR Yaris and S2000 is manual
_COMPILED = [(k, lab, re.compile(rx), makes) for k, lab, rx, makes in RULES]

# Words that cancel a hit near it: "styl CS", "jak CS", "wygląd GTS", "replika"
_NEGATE = re.compile(r"styl\w*|look|wygl[aą]d\w*|replik\w*|imitacj\w*|naklejk\w*|jak\s+w|á\s*la|a\s*la|z\s+wersji|od\s+wersji|lotk\w*|spoiler\w*|dyfuzor\w*|dokładk\w*|zderzak\w*|felg\w*|kół|koła|\d{3}m\b|jak\s|pakiet\s+wizualn\w*|pas\w*\s+bezpiecze\w*(?:\s+w\s+kolorze)?|zacisk\w*|emblemat\w*|logo|wykończ\w*\s+wnętrz\w*|listw\w*|przeszyc\w*|obszyc\w*|mocniejsz\w*\s+wersj\w*")


def ad_text(title, description, equipment=""):
    text = _TAGS.sub(" ", f"{title or ''} . {description or ''} . {equipment or ''}")
    text = text.replace("&nbsp;", " ").replace("&amp;", "&").replace("\\", "")
    return " ".join(text.lower().split())


def rarities(make, text, transmission=None):
    """[(kind, label, quote)] for one ad."""
    found, seen = [], set()
    for kind, label, rx, makes in _COMPILED:
        if makes and make not in makes:
            continue
        if label == "Manual":
            if transmission and "manual" in transmission.lower() and make not in MANUAL_NORMAL:
                found.append((kind, label, "skrzynia manualna (parametry ogłoszenia)"))
                seen.add(label)
            continue
        m = rx.search(text)
        if not m or label in seen:
            continue
        before = text[max(0, m.start() - 40):m.start()]
        if _NEGATE.search(before):
            continue
        quote = text[max(0, m.start() - 50):m.end() + 50].strip()
        found.append((kind, label, quote))
        seen.add(label)
    return found
