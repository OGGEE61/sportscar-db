from __future__ import annotations

"""
Shared scraping engine for OLX / Otomoto / autoplac listings.
Each model scraper imports `run` from here and passes a ScraperConfig.

Cookie auth (otomoto VIN decryption)
-------------------------------------
1. Log into otomoto.pl in Chrome
2. Install the "Cookie-Editor" browser extension
3. Click Export -> "Export as JSON" -> save to  scrapers/otomoto_cookies.json
4. The scraper loads that file automatically — VINs will be decrypted server-side.

Why curl_cffi?
--------------
otomoto uses DataDome bot-detection which checks the TLS fingerprint of the
client.  The standard `requests` library uses Python's OpenSSL and produces a
fingerprint that DataDome blocks.  curl_cffi wraps libcurl compiled with
Chrome's BoringSSL, so the fingerprint is indistinguishable from a real browser.
"""

import os
import re
import json
import time
import random
import hashlib
import base64
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional, Callable
from zoneinfo import ZoneInfo

# Shared VIN/plate validation lives at the repo root (validation.py)
import sys
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
from validation import OVERSEAS_ORIGINS, VIN_RE, damage_in_text, is_dealer_new, is_plausible_vin, is_valid_registration_plate, yes_no  # noqa: E402,F401

from curl_cffi import requests
from bs4 import BeautifulSoup

try:
    from scrapers.market_resolver import resolve_market
except ImportError:
    from market_resolver import resolve_market

try:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM as _AESGCM
    _CRYPTO_OK = True
except ImportError:
    _CRYPTO_OK = False

from dotenv import load_dotenv
load_dotenv()

API_BASE     = os.environ.get("BASE_URL") or os.environ.get("VERCEL_URL") or "http://127.0.0.1:5555"
API_URL      = f"{API_BASE}/api/ingest_pending"
LOG_URL      = f"{API_BASE}/api/log_run"
API_TOKEN    = os.environ.get("API_TOKEN") or os.environ.get("CRON_SECRET", "dev-secret")
API_HEADERS  = {"Authorization": f"Bearer {API_TOKEN}"} if API_TOKEN else {}

# One keep-alive session for all calls to our own API (ingest, known, mark_removed, log)
_API_SESSION = requests.Session()


def _fetch_known(items: list) -> dict:
    """Ask the API which (source, listing_id) pairs are already stored with complete data.

    Returns {} on any failure (e.g. the API is not deployed yet), so the
    scraper falls back to fetching every detail page.
    """
    if not items:
        return {}
    try:
        r = _API_SESSION.post(f"{API_BASE}/api/known_listings", json={"items": items},
                              headers=API_HEADERS, timeout=30)
        if r.status_code != 200:
            return {}
        return r.json().get("known", {})
    except Exception as e:
        print(f"  [known] lookup failed: {_safe(str(e))}")
        return {}


def pick_longest_waiting(source: str, configs: list, count: int) -> list:
    """Ask the API which of `configs` have waited longest for a run.

    Returns [] on any failure (e.g. the API is not deployed yet), so the caller
    falls back to its clock-based rotation.
    """
    by_key = {f"{c.make} {c.model} {c.variant or ''}".strip(): c for c in configs}
    scrapers = [{"key": key, "list_url": str(c.list_url)} for key, c in by_key.items()]
    try:
        r = _API_SESSION.post(f"{API_BASE}/api/next_scrapers", json={"source": source, "count": count, "scrapers": scrapers},
                              headers=API_HEADERS, timeout=30)
        if r.status_code != 200:
            return []
        return [by_key[k] for k in r.json().get("keys", []) if k in by_key]
    except Exception as e:
        print(f"  [rotation] pick failed: {_safe(str(e))}")
        return []


def _log_run(status: str, message: str, processed: int = 0, list_url: str = "", found_count: int = 0, new_count: int = 0, dup_count: int = 0, rej_count: int = 0, source: str = "", session_status: str = ""):
    # Tag where the run happened, so a local test is never mistaken for the scheduled runs
    message = f"[{RUN_ORIGIN}] {message}"
    try:
        _API_SESSION.post(
            LOG_URL,
            json={"status": status, "message": message, "processed_count": processed, "list_url": list_url, "found_count": found_count, "new_count": new_count, "dup_count": dup_count, "rej_count": rej_count, "source": source, "session_status": session_status},
            headers=API_HEADERS,
            timeout=5
        )
    except Exception as e:
        print(f"[log_run] failed: {e}")

# Shown in front of each run log line. The VPS sets RUN_ORIGIN=VPS (deploy/scrapers/compose.yml).
RUN_ORIGIN = os.environ.get("RUN_ORIGIN") or ("GitHub" if os.environ.get("GITHUB_ACTIONS") else "lokalnie")

LAST_RUN_STATUS = {}   # source -> status of the most recent run(), read by the runners
LIST_FETCH_ATTEMPTS = 3   # transient list-page timeouts are common on OLX

BROWSER_UA   = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/146.0.0.0 Safari/537.36"
)
HEADERS      = {
    "User-Agent": BROWSER_UA,
    "Accept-Language": "pl-PL,pl;q=0.9,en-US;q=0.8,en;q=0.7",
}
COOKIES_FILE = os.path.join(os.path.dirname(__file__), "otomoto_cookies.json")

# Detail pages fetched by this process, by URL. Scrapers that share a search (the two X3
# ones) meet the same ads, which would otherwise be fetched once per scraper.
_DETAIL_CACHE: dict = {}


# ── config ────────────────────────────────────────────────────────────────────

@dataclass
class ScraperConfig:
    make:    str
    model:   str
    variant: Optional[str] = None       # e.g. "8V", "B8", "W204"

    # "otomoto", "olx" or "autoplac"
    source: str = "otomoto"

    # List-page URL template(s) — must contain {page}
    list_url: str | list[str] = ""

    # Keyword that must appear in the card title (case-insensitive).
    # Use when no model-specific URL filter exists (e.g. Mercedes C63).
    title_must_contain: str | list[str] | None = None
    title_must_not_contain: list[str] = field(default_factory=list)
    min_year: Optional[int] = None
    max_year: Optional[int] = None
    validator: Optional[Callable[[dict], bool]] = None

    # Sellers sometimes file a car under a sibling model (an M40i listed as X3 M).
    # Called with the detail dict; returns the config of the model the car really
    # is when the VIN settles it (this config or a sibling), else None. The returned
    # config's make/model/variant/model_id/defaults/years are used and the validator
    # is skipped. Siblings should share list URLs so no one marks the other's ads sold.
    reassign: Optional[Callable[[dict], Optional["ScraperConfig"]]] = None


    detail_delay: float = 1.0

    # webapp/model_catalog.py id of the generation this scraper targets. Optional:
    # when unset the app resolves it from make/model/variant at approval time.
    model_id: Optional[str] = None

    # OLX search results are mostly cross-posted otomoto ads, which the otomoto
    # scraper for the same model already collects. True = only OLX's own ads.
    skip_otomoto_hosted: bool = False

    # Known model specs — auto-filled when the scraped page doesn't return a value.
    # e.g. RS3 8V is always 400 HP petrol AWD — no need to parse it per listing.
    defaults: dict = field(default_factory=dict)



# ── helpers ───────────────────────────────────────────────────────────────────

def _safe(text: str) -> str:
    """Replace non-ASCII chars so the terminal never crashes on cp1250."""
    return text.encode("ascii", errors="replace").decode("ascii")


def parse_price(text: str) -> Optional[int]:
    # Polish format: "238 435,50 zł" — space=thousands sep, comma=decimal sep
    text = re.sub(r"[^\d ,.]", "", text).strip()  # keep digits, space, comma, dot
    text = text.replace(" ", "").replace(",", ".")  # "238435.50"
    try:
        return round(float(text))
    except ValueError:
        return None


_NBP_RATES: dict = {}


def pln_rate(currency: str) -> Optional[float]:
    """PLN per 1 unit of the currency (NBP average rate), asked once per process; None if unknown."""
    cur = (currency or "PLN").upper()
    if cur == "PLN":
        return 1.0
    if cur not in _NBP_RATES:
        rate = None
        try:
            r = requests.get(f"https://api.nbp.pl/api/exchangerates/rates/a/{cur.lower()}/?format=json",
                             timeout=15)
            if r.status_code == 200:
                rate = float(r.json()["rates"][0]["mid"])
        except Exception:
            pass
        _NBP_RATES[cur] = rate
    return _NBP_RATES[cur]


def price_in_pln(amount: Optional[int], currency: Optional[str]) -> tuple:
    """(price in PLN, price in EUR) of an ad priced in `currency`. A price in a foreign currency is
    converted, never stored as if it were zloty: without a rate the PLN price stays empty."""
    cur = (currency or "PLN").upper()
    if not amount or cur == "PLN":
        return amount, None
    rate = pln_rate(cur)
    return (round(amount * rate) if rate else None), (amount if cur == "EUR" else None)


# DataDome's anti-bot cookie belongs to the browser that got it. Sent by a script it gets the
# requests blocked (HTTP 403 on "Show VIN", 2026-12-07); without it Otomoto hands the script a
# fresh one of its own.
IGNORED_COOKIES = ("datadome",)


def load_cookies() -> dict:
    """Otomoto session cookies (otomoto_cookies.json), without IGNORED_COOKIES."""
    cookies = _read_cookie_file()
    return {k: v for k, v in cookies.items() if k not in IGNORED_COOKIES}


def _read_cookie_file() -> dict:
    """Read cookies from otomoto_cookies.json.

    Accepts two formats:
      - Cookie-Editor JSON array: [{name, value, ...}, ...]
      - Simple flat dict:         {name: value, ...}
    """
    if os.path.exists(COOKIES_FILE):
        try:
            with open(COOKIES_FILE) as f:
                data = json.load(f)
            if isinstance(data, list):
                return {c["name"]: c["value"] for c in data
                        if "name" in c and "value" in c}
            return data
        except Exception:
            # Fallback: maybe it's just a raw text string dumped into the .json file
            try:
                with open(COOKIES_FILE, "r", encoding="utf-8") as f:
                    content = f.read().strip()
                    if content and "{" not in content:
                        cookies = {}
                        for chunk in content.split(";"):
                            if "=" in chunk:
                                k, v = chunk.split("=", 1)
                                cookies[k.strip()] = v.strip()
                        return cookies
            except Exception:
                pass
            
    txt_file = COOKIES_FILE.replace(".json", ".txt")
    if os.path.exists(txt_file):
        try:
            with open(txt_file, "r", encoding="utf-8") as f:
                content = f.read().strip()
                if content:
                    # Parse raw cookie string like "name1=val1; name2=val2"
                    cookies = {}
                    for chunk in content.split(";"):
                        if "=" in chunk:
                            k, v = chunk.split("=", 1)
                            cookies[k.strip()] = v.strip()
                    return cookies
        except Exception:
            pass
            
    return {}


_token_error_logged = False

def refresh_session(cookies: dict, log_errors: bool = True) -> dict:
    global _token_error_logged
    """Try to get a fresh id_token using the Cognito refresh_token.

    The id_token expires after 15 minutes. The refresh_token lasts ~30 days.
    When the id_token is stale otomoto's server won't decrypt VINs even though
    the session cookie is still present.

    Returns an updated cookies dict with a fresh id_token, or the original
    dict unchanged if refresh fails (scraper will still work, just no VINs).
    log_errors=False keeps a failure off the production log: dry runs use the local
    cookies file, which says nothing about the session the scheduled runs use.
    """
    refresh_token = cookies.get("refresh_token")
    client_id     = cookies.get("client_id")
    if not refresh_token or not client_id:
        return cookies

    # Cognito user pool is embedded in the id_token issuer claim
    id_token_raw = cookies.get("id_token", "")
    try:
        # Decode the middle part of the JWT (no signature verification needed)
        import base64
        payload_b64 = id_token_raw.split(".")[1]
        payload_b64 += "=" * (-len(payload_b64) % 4)   # pad
        payload     = json.loads(base64.b64decode(payload_b64))
        issuer      = payload.get("iss", "")            # e.g. https://cognito-idp.eu-west-1.amazonaws.com/eu-west-1_bigbq34vj
        pool_domain = issuer.rstrip("/")
    except Exception:
        return cookies

    # Cognito region + pool are in the issuer URL:
    # https://cognito-idp.eu-west-1.amazonaws.com/eu-west-1_bigbq34vj
    # The Identity Provider API endpoint is just the base domain.
    region   = pool_domain.split("cognito-idp.")[1].split(".amazonaws")[0]
    idp_url  = f"https://cognito-idp.{region}.amazonaws.com/"
    try:
        r = requests.post(
            idp_url,
            json={
                "AuthFlow": "REFRESH_TOKEN_AUTH",
                "ClientId": client_id,
                "AuthParameters": {"REFRESH_TOKEN": refresh_token},
            },
            headers={
                "Content-Type":  "application/x-amz-json-1.1",
                "X-Amz-Target":  "AWSCognitoIdentityProviderService.InitiateAuth",
            },
            timeout=10,
            impersonate="chrome",
        )
        if r.status_code != 200:
            print(f"[auth] Token refresh failed: HTTP {r.status_code} -- {r.text[:120]}")
            if log_errors and not _token_error_logged:
                if "WAF" in r.text:
                    # AWS blocks some requests from cloud IPs: the cookies are fine, the next run usually passes
                    msg = "Token refresh blocked by the AWS firewall (WAF), not an expired session: cookies are fine."
                else:
                    msg = "Token refresh failed: Otomoto session has expired. Please update GitHub Secrets with new cookies."
                _log_run("error", msg, source="otomoto")
                _token_error_logged = True
            return cookies
        tokens       = r.json().get("AuthenticationResult", {})
        new_id_token = tokens.get("IdToken")
        if not new_id_token:
            print("[auth] Token refresh: no IdToken in response")
            if log_errors and not _token_error_logged:
                _log_run("error", "Token refresh failed: No IdToken in response.", source="otomoto")
                _token_error_logged = True
            return cookies
        updated = dict(cookies)
        updated["id_token"] = new_id_token
        print("[auth] id_token refreshed -- VINs should now decrypt.")
        return updated
    except Exception as e:
        print(f"[auth] Token refresh error: {_safe(str(e))}")
        return cookies


# parametersDict keys by which otomoto says an ad has a VIN behind "Wyświetl VIN". Most ads carry
# both; ads moved over from OLX (OLX_ID in the URL) carry only with_vin. Otomoto renames these
# now and then, so any other key with "vin" as a word and a yes value counts too, and is logged so
# it can be added here.
VIN_FLAG_KEYS = ("has_vin", "with_vin")
_VIN_WORD = re.compile(r"(?:^|_)vin(?:_|$)")
_YES = ("1", "true", "tak", "yes")


def vin_behind_reveal(params_dict: dict) -> bool:
    """True if an otomoto ad's parametersDict says it has a VIN to reveal."""
    def yes(key):
        values = (params_dict.get(key) or {}).get("values") or [{}]
        return str(values[0].get("value", "")).strip().lower() in _YES

    if any(yes(k) for k in VIN_FLAG_KEYS):
        return True
    # "vin" itself holds the encrypted VIN, not a flag
    unknown = [k for k in params_dict if k not in VIN_FLAG_KEYS and k != "vin" and _VIN_WORD.search(k) and yes(k)]
    if unknown:
        print(f"    [vin] unknown VIN flag {', '.join(unknown)}: taken as a VIN behind the button "
              f"(add it to VIN_FLAG_KEYS)")
    return bool(unknown)


def _decrypt_vin(encrypted: str, advert_id: str) -> Optional[str]:
    """Decrypt an otomoto encrypted VIN using the advert's numeric ID as key material.

    Algorithm (reverse-engineered from the otomoto JS bundle):
      password = SHA-256(advert_id)[:16 bytes] as lowercase hex string
      key      = PBKDF2-HMAC-SHA256(password, salt, iterations=10, length=32)
      vin      = AES-256-GCM-decrypt(ciphertext, iv)

    The encrypted value format is: base64(cipher).version.base64(iv)
    """
    if not _CRYPTO_OK or not encrypted or "." not in encrypted:
        return None
    try:
        parts    = encrypted.split(".")
        data     = base64.b64decode(parts[0])
        version  = parts[1]
        iv       = base64.b64decode(parts[2])
        password = hashlib.sha256(str(advert_id).encode()).digest()[:16].hex().encode()
        salt     = b"d2905222-d0c5-4ec5-bfcf-e9c29041de3c"
        iters    = 10 if (version and version != "0") else 10000
        key      = hashlib.pbkdf2_hmac("sha256", password, salt, iters, dklen=32)
        return _AESGCM(key).decrypt(iv, data, None).decode()
    except Exception:
        return None


def check_session(cookies: dict) -> bool:
    """Returns True if the cookies represent an authenticated otomoto session."""
    try:
        r = requests.get(
            "https://www.otomoto.pl/api/auth/session",
            headers=HEADERS, cookies=cookies,
            timeout=10, impersonate="chrome",
        )
        data = r.json()
        user = data.get("user") or data.get("data", {}).get("user")
        if user:
            # Never print the account name or email: GitHub Actions logs of this public repo are public
            print("[auth] Logged in to Otomoto")
            return True
        print("[auth] Session check: NOT logged in (VINs will stay encrypted)")
        return False
    except Exception as e:
        print(f"[auth] Session check failed: {_safe(str(e))}")
        return False


# The query otomoto's ad page sends when a logged-in user clicks "Show VIN" (since early November 2026;
# the older RevealAdVin mutation no longer returns the VIN)
_VIN_QUERY = """
    query AdvertDetails_ViewerAdVin($adId: ID!) {
        viewer {
            adVin(adId: $adId) {
                __typename
                ... on AdVin { vin { value } }
                ... on AdVinError { code }
            }
        }
    }
"""


# Reveals ("Show VIN", "Show plate") are the requests otomoto's bot protection (DataDome) watches.
# Up to 2026-11-04 the scrapes revealed 10-25 VINs a day without trouble. From 2026-11-05 the plate
# needs a reveal too, and by 2026-11-10 we sent about 170 VINs and 160 plates a day, most of them for
# listings whose VIN we already had: the reveals got blocked (HTTP 403). So:
#  - a listing already stored with a VIN or plate is never asked again: /api/known_listings
#    returns them and the scraper uses those; approved listings are not revealed by the scrapes;
#  - each process reveals at most VIN_REVEALS_PER_RUN VINs and as many plates, and all processes
#    together (scrapes and the reveal job) at most REVEALS_PER_DAY of each;
#  - an ad that answered without one is not asked again for VIN_RETRY_AFTER_S / PLATE_RETRY_AFTER_S;
#  - an HTTP 403 stops every reveal, in every process, for BLOCK_PAUSE_S.
# A masked VIN (ending in "XXX") is the seller's, not a limit: it counts as "no VIN".
# The shared part lives in REVEAL_STATE_FILE, read and written on every use, so processes running
# side by side (the Otomoto and OLX scrapes) see each other's counts and pauses.
VIN_REVEAL_DELAY_S = (4.0, 8.0)
VIN_REVEALS_PER_RUN = 10
REVEALS_PER_DAY = 60     # 45 until 2026-11-17 (30 until 11-13): a week without a 403, the last were on 11-10 before any budget
VIN_RETRY_AFTER_S = 24 * 3600
PLATE_RETRY_AFTER_S = 7 * 24 * 3600
BLOCK_PAUSE_S = 24 * 3600
# On the VPS a mounted directory (deploy/scrapers/compose.yml), so it outlives the container
REVEAL_STATE_FILE = os.environ.get("REVEAL_STATE_FILE") or os.path.join(_ROOT, "logs", "reveal_state.json")
# This process: "count" = VIN reveals, "plates" = plate reveals, "blocked" = got a 403
_vin_reveals = {"count": 0, "plates": 0, "blocked": False}


def reset_reveals():
    """Forget this process's counts (tests, long processes). The shared state stays in its file."""
    _vin_reveals.update(count=0, plates=0, blocked=False)


def _retry_after(kind: str) -> float:
    return VIN_RETRY_AFTER_S if kind == "vin" else PLATE_RETRY_AFTER_S


def _load_state() -> dict:
    """{"vin": {ad_id: time}, "plate": {...}, "blocked_until": time, "day": "YYYY-MM-DD",
    "vins_today": n, "plates_today": n}: expired entries dropped, counts of an earlier day zeroed."""
    try:
        with open(REVEAL_STATE_FILE) as f:
            loaded = json.load(f)
    except (OSError, ValueError):
        loaded = {}
    if not isinstance(loaded, dict):
        loaded = {}
    now, today = time.time(), time.strftime("%Y-%m-%d")

    def number(value, kind=float):
        try:
            return kind(value or 0)
        except (TypeError, ValueError):
            return kind(0)

    same_day = loaded.get("day") == today
    state = {"blocked_until": number(loaded.get("blocked_until")), "day": today,
             "vins_today": number(loaded.get("vins_today"), int) if same_day else 0,
             "plates_today": number(loaded.get("plates_today"), int) if same_day else 0}
    for kind in ("vin", "plate"):
        asked = loaded.get(kind) if isinstance(loaded.get(kind), dict) else {}
        state[kind] = {str(k): number(v) for k, v in asked.items()
                       if now - number(v) < _retry_after(kind)}
    return state


def _update_state(change) -> dict:
    """Apply change(state) to the shared state and write it back (atomically: never half a file)."""
    state = _load_state()
    change(state)
    try:
        os.makedirs(os.path.dirname(REVEAL_STATE_FILE), exist_ok=True)
        tmp = f"{REVEAL_STATE_FILE}.{os.getpid()}.tmp"
        with open(tmp, "w") as f:
            json.dump(state, f)
        os.replace(tmp, REVEAL_STATE_FILE)
    except OSError as e:
        print(f"    [reveal] state not saved: {_safe(str(e))[:120]}")
    return state


def recently_asked(kind: str, ad_id) -> bool:
    """True if ad_id answered without a VIN/plate ("vin"/"plate") within its retry time."""
    return str(ad_id) in _load_state()[kind]


def mark_none(kind: str, ad_id):
    """Remember that ad_id gave no usable VIN/plate, so it is not asked again for a while."""
    _update_state(lambda s: s[kind].__setitem__(str(ad_id), time.time()))


def _mark_blocked():
    _vin_reveals["blocked"] = True
    _update_state(lambda s: s.__setitem__("blocked_until", time.time() + BLOCK_PAUSE_S))


def _count_reveal(kind: str):
    _vin_reveals["count" if kind == "vin" else "plates"] += 1
    _update_state(lambda s: s.__setitem__(f"{kind}s_today", s[f"{kind}s_today"] + 1))


def reveal_skip_reason(kind: str, ad_id=None) -> Optional[str]:
    """Why a "vin" or "plate" reveal (for ad_id, if given) must not be sent now; None if it may."""
    state, now = _load_state(), time.time()
    if _vin_reveals["blocked"] or state["blocked_until"] > now:
        until = time.strftime("%d.%m %H:%M", time.localtime(max(state["blocked_until"], now)))
        return f"Otomoto blocked the reveals (HTTP 403), paused until {until}"
    if _vin_reveals["count" if kind == "vin" else "plates"] >= VIN_REVEALS_PER_RUN:
        return f"limit of {VIN_REVEALS_PER_RUN} per run reached"
    if state[f"{kind}s_today"] >= REVEALS_PER_DAY:
        return f"limit of {REVEALS_PER_DAY} per day reached"
    if ad_id is not None and str(ad_id) in state[kind]:
        at = time.strftime("%d.%m %H:%M", time.localtime(state[kind][str(ad_id)]))
        return f"asked {at}, Otomoto had none"
    return None


def vin_reveal_allowed(ad_id=None) -> bool:
    return reveal_skip_reason("vin", ad_id) is None


def plate_reveal_allowed(ad_id=None) -> bool:
    return reveal_skip_reason("plate", ad_id) is None


def _pace_reveal():
    """Wait VIN_REVEAL_DELAY_S between any two reveals (VIN or plate) of this process."""
    if _vin_reveals["count"] or _vin_reveals["plates"]:
        time.sleep(random.uniform(*VIN_REVEAL_DELAY_S))


def _worth_revealing(cfg, detail: dict) -> bool:
    """False when the listing will be rejected whatever its VIN: spend no "Show VIN" request on it.

    Only for scrapers without a reassign rule: those pick the model by VIN, so their validator can't
    judge a car before the VIN is known. The validator sees `before_reveal`, so one that needs the VIN
    to decide can let the car through for now.
    """
    if _dealer_stock(detail):
        return False
    if cfg.reassign:
        return True
    if _outside_search(cfg, detail):
        return False
    if not cfg.validator:
        return True
    return bool(cfg.validator(dict(detail, before_reveal=True)))


def reveal_vin(ad_id: str, cookies: dict) -> Optional[str]:
    """Fetch the VIN through otomoto's GraphQL API, as the ad page does for a logged-in user.

    Returns the 17-char VIN string or None. Why it failed (HTTP status, GraphQL error, AdVinError
    code) is printed, so a change on otomoto's side shows up in the run log. Paced and limited (see
    the block above VIN_REVEAL_DELAY_S); a 403 pauses all reveals. An answer without a VIN, or with
    a masked one, gives None and is remembered (mark_none).
    """
    if not vin_reveal_allowed(ad_id):
        return None
    _pace_reveal()
    _count_reveal("vin")
    try:
        r = requests.post(
            "https://www.otomoto.pl/graphql",
            json={"operationName": "AdvertDetails_ViewerAdVin", "query": _VIN_QUERY,
                  "variables": {"adId": str(ad_id)}},
            headers={**HEADERS, "Content-Type": "application/json"},
            cookies=cookies,
            timeout=10,
            impersonate="chrome",
        )
        if r.status_code != 200:
            print(f"    [vin] HTTP {r.status_code}: {_safe(r.text[:120])}")
            if r.status_code == 403:
                _mark_blocked()
                print("    [vin] blocked by otomoto: all reveals paused")
            return None
        data   = r.json()
        result = ((data.get("data") or {}).get("viewer") or {}).get("adVin") or {}
        value  = ((result.get("vin") or {}).get("value") or "").strip().upper()
        if value and len(value) == 17 and VIN_RE.fullmatch(value):
            if value.endswith("XXX"):
                print("    [vin] masked VIN (hidden by the seller)")
                mark_none("vin", ad_id)
                return None
            return value
        why = result.get("code") or result.get("__typename") or (data.get("errors") or [{}])[0].get("message")
        print(f"    [vin] no VIN: {_safe(str(why))[:120]}")
        if not data.get("errors"):
            mark_none("vin", ad_id)
    except Exception as e:
        print(f"    [vin] request failed: {_safe(str(e))[:120]}")
    return None


# The query otomoto's ad page sends when a logged-in user clicks to show the registration plate
# (since early November 2026 the plate in the page data is empty). Sent as a persisted query,
# like the browser: otomoto knows the query by this hash. If the hash goes stale, the log shows
# PersistedQueryNotFound; capture the new one from the browser's Network tab.
_PLATE_QUERY = ("AdvertDetails_ViewerAdRegistration",
                "cdda1ef9f0e5fde0b5e834e9140069d5176903a2ca94a51ca158d80b133d7f90")


def reveal_plate(ad_id: str, cookies: dict) -> Optional[str]:
    """Fetch the registration plate through otomoto's GraphQL API, as the ad page does.

    Returns the normalised plate; "" when otomoto answered but gave no valid plate (the ad has
    none, or a value that fails is_valid_registration_plate); None when the request failed or
    was not sent. Shares the pace, the limits and the pause on HTTP 403 with reveal_vin; an empty
    answer is remembered (mark_none).
    """
    if not plate_reveal_allowed(ad_id):
        return None
    _pace_reveal()
    _count_reveal("plate")
    name, sha = _PLATE_QUERY
    try:
        r = requests.get(
            "https://www.otomoto.pl/graphql",
            params={"operationName": name,
                    "variables": json.dumps({"adId": str(ad_id)}, separators=(",", ":")),
                    "extensions": json.dumps({"persistedQuery": {"sha256Hash": sha, "version": 1}},
                                             separators=(",", ":"))},
            headers={**HEADERS, "Accept": "application/graphql-response+json, application/json",
                     "sitecode": "otomotopl"},
            cookies=cookies,
            timeout=10,
            impersonate="chrome",
        )
        if r.status_code != 200:
            print(f"    [plate] HTTP {r.status_code}: {_safe(r.text[:120])}")
            if r.status_code == 403:
                _mark_blocked()
                print("    [plate] blocked by otomoto: all reveals paused")
            return None
        data   = r.json()
        if data.get("errors"):
            print(f"    [plate] GraphQL error: {_safe(str(data['errors'][0].get('message')))[:120]}")
            return None
        result = ((data.get("data") or {}).get("viewer") or {}).get("adRegistration") or {}
        value  = ((result.get("registration") or {}).get("value") or "").strip()
        if value and is_valid_registration_plate(value):
            return re.sub(r"\s+", " ", value).upper()
        why = result.get("code") or (value and "invalid plate") or result.get("__typename") or "empty answer"
        print(f"    [plate] no plate: {_safe(str(why))[:120]}")
        mark_none("plate", ad_id)
        return ""
    except Exception as e:
        print(f"    [plate] request failed: {_safe(str(e))[:120]}")
    return None


def _use_stored(detail: dict, known: Optional[dict]) -> bool:
    """Fill detail's missing VIN and plate from what /api/known_listings says we already store.

    Returns True if the VIN came from there. Nothing is revealed for those: the listing is already
    ours, and asking otomoto again for its VIN is what got the reveals blocked.
    """
    if not known:
        return False
    if known.get("plate") and not detail.get("registration_plate"):
        detail["registration_plate"] = known["plate"]
        detail["plate_behind_reveal"] = False
    if known.get("vin") and is_plausible_vin(known["vin"]) and not detail.get("vin"):
        detail["vin"] = known["vin"]
        detail["vin_confidence"] = "found_in_schema"
        return True
    return False


def _use_revealed_vin(detail: dict, revealed: Optional[str]) -> bool:
    """Put a VIN from reveal_vin into detail if it passes is_plausible_vin, like a VIN in the page.

    One that fails is kept only as invalid_vin (vin_confidence "invalid_vin"), never as the VIN.
    """
    if revealed and is_plausible_vin(revealed):
        detail["vin"]            = revealed
        detail["vin_confidence"] = "found_in_schema"
        return True
    if revealed:
        detail["invalid_vin"]    = revealed
        detail["vin_confidence"] = "invalid_vin"
    return False


def extract_description(nd: dict) -> str:
    """Walk __NEXT_DATA__ to find the longest 'description' string (the ad body)."""
    best = ""

    def walk(obj, depth=0):
        nonlocal best
        if depth > 10:
            return
        if isinstance(obj, dict):
            v = obj.get("description")
            if isinstance(v, str) and len(v) > len(best):
                best = v
            for child in obj.values():
                walk(child, depth + 1)
        elif isinstance(obj, list):
            for item in obj:
                walk(item, depth + 1)

    walk(nd)
    return best


def _fetch_olx_detail(html: str, url: str) -> dict:
    """Extract structured vehicle data from a native OLX listing page."""
    m = re.search(r'window\.__PRERENDERED_STATE__\s*=\s*"(.*?)";', html, re.S)
    if not m:
        return {}
    try:
        inner = json.loads(f'"{m.group(1)}"')
        data = json.loads(inner)
    except Exception:
        try:
            data = json.loads(m.group(1).replace(r'\"', '"').replace(r'\\', '\\'))
        except Exception:
            return {}

    ad = data.get("ad", {}).get("ad") or data.get("ad") or {}
    if not ad:
        return {}

    params = {p["key"]: p.get("value") for p in ad.get("params", []) if "key" in p}

    # Price
    price_val = (ad.get("price") or {}).get("regularPrice", {}).get("value")
    price_currency = (ad.get("price") or {}).get("regularPrice", {}).get("currencyCode")

    # Photos (extract up to 10 photos for license plate detection and gallery)
    photos = ad.get("photos", [])
    photo_urls = []
    for p in photos:
        if isinstance(p, str):
            photo_urls.append(p)
        elif isinstance(p, dict):
            u = p.get("url") or p.get("link") or p.get("id")
            if u: photo_urls.append(u)
    photo_urls = photo_urls[:10]
    photo_url = photo_urls[0] if photo_urls else None

    # Description (clean HTML tags)
    desc_raw = ad.get("description", "")
    desc_clean = re.sub(r"<[^>]+>", " ", desc_raw).strip()

    # Location
    loc = ad.get("location") or {}
    city = loc.get("cityName")
    region = loc.get("regionName")
    location_str = f"{city}, {region}" if city and region else (city or region)

    # VIN
    vin_found = None
    vin_confidence = "none"
    invalid_vin = None
    raw_vin = params.get("vin")
    if raw_vin:
        clean_v = re.sub(r"[^A-Za-z0-9]", "", str(raw_vin)).upper()
        if is_plausible_vin(clean_v):
            vin_found = clean_v
            vin_confidence = "found_in_schema"
        else:
            invalid_vin = clean_v
            vin_confidence = "invalid_vin"

    if not vin_found:
        for candidate in VIN_RE.findall(desc_clean):
            if not re.fullmatch(r"[0-9A-F]{17}", candidate) and is_plausible_vin(candidate):
                vin_found = candidate
                vin_confidence = "found_in_description"
                break

    # Year
    year = int(params["year"]) if params.get("year") and str(params["year"]).isdigit() else None

    # Mileage
    milage_raw = str(params.get("milage") or "")
    mileage_km = int(re.sub(r"[^\d]", "", milage_raw)) if re.search(r"\d", milage_raw) else None

    # Power
    power_raw = str(params.get("enginepower") or "")
    power_hp = int(re.sub(r"[^\d]", "", power_raw)) if re.search(r"\d", power_raw) else None

    # Engine cc
    cc_raw = str(params.get("enginesize") or "")
    engine_cc = int(re.sub(r"[^\d]", "", cc_raw)) if re.search(r"\d", cc_raw) else None

    # Fuel
    fuel_raw = str(params.get("petrol") or "").lower()
    if "benzyn" in fuel_raw or "petrol" in fuel_raw:   fuel_type = "petrol"
    elif "diesel" in fuel_raw or "olej" in fuel_raw:   fuel_type = "diesel"
    elif "hybryd" in fuel_raw or "hybrid" in fuel_raw: fuel_type = "hybrid"
    elif "elektr" in fuel_raw or "electric" in fuel_raw: fuel_type = "electric"
    else:                                              fuel_type = fuel_raw or None

    # Transmission
    trans_raw = str(params.get("transmission") or "").lower()
    if "automat" in trans_raw: transmission = "automatic"
    elif "manual" in trans_raw: transmission = "manual"
    else:                      transmission = trans_raw or None

    # Body type
    body_raw = str(params.get("car_body") or "").lower()
    if "coupe" in body_raw:       body_type = "Coupe"
    elif "sedan" in body_raw:     body_type = "Sedan"
    elif "kombi" in body_raw:     body_type = "Kombi"
    elif "kabrio" in body_raw:    body_type = "Kabriolet"
    elif "suv" in body_raw:       body_type = "SUV"
    elif "hatchback" in body_raw: body_type = "Hatchback"
    else:                         body_type = body_raw.capitalize() if body_raw else None

    # Drivetrain
    drive_raw = str(params.get("drive") or "").lower()
    if any(x in drive_raw for x in ["4x4", "all", "awd", "cztery"]): drivetrain = "AWD"
    elif any(x in drive_raw for x in ["tyl", "rear", "rwd"]):        drivetrain = "RWD"
    elif any(x in drive_raw for x in ["przód", "front", "fwd"]):     drivetrain = "FWD"
    else:                                                            drivetrain = None

    # Origin market
    origin_market = resolve_market(vin_found, desc_clean, make=ad.get("title", ""))

    return {
        "year":                    year,
        "mileage_km":              mileage_km,
        "power_hp":                power_hp,
        "engine_cc":               engine_cc,
        "body_type":               body_type,
        "drivetrain":              drivetrain,
        "doors":                   None,
        "fuel_type":               fuel_type,
        "transmission":            transmission,
        "color_ext":               params.get("color"),
        "damaged":                 str(params.get("condition") or "").strip().lower() in ("uszkodzony", "damaged"),
        "color_int":               None,
        "equipment":               None,
        "vin":                     vin_found,
        "vin_confidence":          vin_confidence,
        "invalid_vin":             invalid_vin,
        "registration_plate":      None,
        "first_registration_date": None,
        "photo_url":               photo_url,
        "photo_urls":              photo_urls,
        "raw_description":         desc_clean,
        "price_from_detail":       price_val,
        "price_currency":          price_currency,
        "location_from_detail":    location_str,
        "origin_market":           origin_market,
    }


AUTOPLAC_API = "https://api.autoplac.pl/"


def _autoplac_state(html: str) -> dict:
    """Angular SSR state of an autoplac.pl page (<script id="ng-state">).

    Holds the api.autoplac.pl responses the page was rendered from, keyed by API
    URL. The API itself refuses direct calls (403), the rendered page does not.
    """
    m = re.search(r'<script id="ng-state"[^>]*>(.*?)</script>', html, re.S)
    if not m:
        return {}
    try:
        return json.loads(m.group(1))
    except ValueError:
        return {}


def _autoplac_first_registration(ms) -> Optional[str]:
    """autoplac sends the date as epoch ms at midnight Polish time; UTC would give the day before."""
    if not isinstance(ms, (int, float)) or isinstance(ms, bool):
        return None
    try:
        return datetime.fromtimestamp(ms / 1000, ZoneInfo("Europe/Warsaw")).date().isoformat()
    except (ValueError, OverflowError, OSError):
        return None


def _fetch_autoplac_detail(html: str, url: str) -> dict:
    """Extract structured vehicle data from an autoplac.pl offer page.

    VIN and registration plate are served in plain text, no login needed.
    """
    hashed_id = url.split("?")[0].rstrip("/").rsplit("/", 1)[-1]
    body = (_autoplac_state(html).get(f"{AUTOPLAC_API}offer/{hashed_id}") or {}).get("body") or {}
    ad = body.get("offer") or {}
    if not ad:
        return {}

    desc_clean = re.sub(r"<[^>]+>", " ", ad.get("description") or "").strip()

    # VIN
    vin_found = None
    vin_confidence = "none"
    invalid_vin = None
    if ad.get("vin"):
        clean_v = re.sub(r"[^A-Za-z0-9]", "", str(ad["vin"])).upper()
        if is_plausible_vin(clean_v):
            vin_found = clean_v
            vin_confidence = "found_in_schema"
        else:
            invalid_vin = clean_v
            vin_confidence = "invalid_vin"

    if not vin_found:
        for candidate in VIN_RE.findall(desc_clean):
            if not re.fullmatch(r"[0-9A-F]{17}", candidate) and is_plausible_vin(candidate):
                vin_found = candidate
                vin_confidence = "found_in_description"
                break

    registration_plate = None
    raw_plate = ad.get("licensePlateNumber")
    if raw_plate and is_valid_registration_plate(raw_plate):
        registration_plate = re.sub(r"\s+", " ", raw_plate).strip().upper()

    power_kw = ad.get("enginePowerKW")
    power_hp = round(power_kw * 1.35962) if power_kw else None

    fuel_raw = (ad.get("fuelType") or "").upper()
    if fuel_raw == "GASOLINE":    fuel_type = "petrol"
    elif fuel_raw == "DIESEL":    fuel_type = "diesel"
    elif "HYBRID" in fuel_raw:    fuel_type = "hybrid"
    elif fuel_raw == "EV":        fuel_type = "electric"
    else:                         fuel_type = fuel_raw.lower() or None

    trans_raw = (ad.get("transmissionType") or "").upper()
    transmission = {"AUTOMATIC": "automatic", "MANUAL": "manual"}.get(trans_raw, trans_raw.lower() or None)

    drivetrain = {"FOUR_WHEEL": "AWD", "REAR_WHEEL": "RWD", "FRONT_WHEEL": "FWD"}.get(ad.get("driveType"))

    body_type = {"COUPE": "Coupe", "SEDAN": "Sedan", "KOMBI": "Kombi", "CABRIO": "Kabriolet",
                 "SUV": "SUV", "HATCHBACK": "Hatchback"}.get((ad.get("bodyType") or "").upper(),
                                                             ad.get("bodyTypeText"))

    # Same shape as otomoto's equipment: [{label, values: [{label}]}]
    groups = ad.get("equipmentGroups") or {}
    equipment = [{"label": g.get("name"), "values": [{"label": e} for e in g.get("elements") or []]}
                 for g in (groups.get("autoplac") or {}).get("groups") or []]
    for extra in ("ie", "manual"):
        g = groups.get(extra) or {}
        if g.get("elements"):
            equipment.append({"label": g.get("groupName"), "values": [{"label": e} for e in g["elements"]]})

    photos = sorted(body.get("photoList") or [], key=lambda p: p.get("sortNumber") or 0)
    photo_urls = [u for u in (p.get("webpUrl") or p.get("url") for p in photos) if u][:10]

    loc = ad.get("locationInfo") or {}
    city, region = loc.get("city"), loc.get("voivodeshipName")
    location_str = f"{city}, {region}" if city and region else (city or region)

    return {
        "title":                   ad.get("title"),      # read by title-checking validators
        "raw_title":               ad.get("title"),      # ... and the Mercedes A45/GLA45 ones
        "year":                    ad.get("productionYear"),
        "mileage_km":              ad.get("mileage"),
        "power_hp":                power_hp,
        "engine_cc":               ad.get("engineCapacity"),
        "body_type":               body_type,
        "drivetrain":              drivetrain,
        "doors":                   ad.get("doors"),
        "fuel_type":               fuel_type,
        "transmission":            transmission,
        "color_ext":               ad.get("colorText"),
        "damaged":                 ad.get("damaged") is True,
        "color_int":               None,
        "equipment":               json.dumps(equipment, ensure_ascii=False) if equipment else None,
        "vin":                     vin_found,
        "vin_confidence":          vin_confidence,
        "invalid_vin":             invalid_vin,
        "registration_plate":      registration_plate,
        "first_registration_date": _autoplac_first_registration(ad.get("firstRegistrationDate")),
        "photo_url":               photo_urls[0] if photo_urls else None,
        "photo_urls":              photo_urls,
        "raw_description":         desc_clean,
        "price_from_detail":       ((ad.get("priceInfo") or {}).get("primary") or {}).get("price"),
        "price_currency":          (ad.get("priceInfo") or {}).get("currency"),
        "location_from_detail":    location_str,
        "origin_market":           resolve_market(vin_found, desc_clean, make=ad.get("brand") or ""),
        # "Zarejestrowany w Polsce" / "Pierwszy właściciel": False is also what an unticked field gives
        # (registered cars with a Polish plate show it), so only True is sure
        "registered_in_pl":        yes_no(ad.get("registered")),
        "first_owner":             yes_no(ad.get("firstOwner")),
    }


# ── detail page ───────────────────────────────────────────────────────────────

def fetch_detail(url: str, cookies: dict = None) -> dict:
    """Fetch an otomoto, OLX or autoplac listing detail page and extract structured data.

    Data lives in __NEXT_DATA__ (Otomoto), __PRERENDERED_STATE__ (OLX) or ng-state (autoplac).
    """
    return fetch_listing(url, cookies)[1]


# A listing taken down answers 410 Gone (otomoto, OLX) or 404 (autoplac)
GONE_STATUSES = (404, 410)


def fetch_listing(url: str, cookies: dict = None) -> tuple:
    """(state, detail) of a listing page: ("active", parse_detail(...)), ("gone", {}) when the
    site says the listing was taken down, or ("error", {}) when it cannot tell (network error,
    403, 5xx)."""
    try:
        r = requests.get(
            url, headers=HEADERS, cookies=cookies or {},
            timeout=15, impersonate="chrome"
        )
    except Exception as e:
        print(f"    [detail error] {_safe(str(e))}")
        return "error", {}
    if r.status_code != 200:
        print(f"    [detail] HTTP {r.status_code}")
        return ("gone" if r.status_code in GONE_STATUSES else "error"), {}
    return "active", parse_detail(r.text, url)


def parse_detail(html: str, url: str) -> dict:
    """Structured data from a listing page's HTML (the site is told by the URL)."""
    try:
        if "olx.pl" in url:
            return _fetch_olx_detail(html, url)
        if "autoplac.pl" in url:
            return _fetch_autoplac_detail(html, url)

        nd_m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
        if not nd_m:
            return {}

        nd     = json.loads(nd_m.group(1))
        advert = nd.get("props", {}).get("pageProps", {}).get("advert", {})
        if not advert:
            return {}

        # Flat params dict from the details list (Polish display values + encrypted fields)
        params = {d["key"]: d["value"]
                  for d in advert.get("details", [])
                  if "key" in d and "value" in d}

        # ── parametersDict: Otomoto provides clean English/numeric values here ─────
        pd = advert.get("parametersDict") or {}
        def _pd_val(key):
            """Get the first .value from parametersDict[key].values, or None."""
            entry = pd.get(key) or {}
            vals  = entry.get("values") or []
            return vals[0].get("value") if vals else None

        year         = int(params["year"])                               if "year"         in params else None
        mileage_km   = int(_pd_val("mileage"))  if _pd_val("mileage")  else \
                       int(re.sub(r"[^\d]", "", params["mileage"])) if params.get("mileage") else None
        power_hp     = int(_pd_val("engine_power")) if _pd_val("engine_power") else \
                       int(re.sub(r"[^\d]", "", params["engine_power"])) if params.get("engine_power") else None

        # engine_cc: parametersDict gives clean integer (e.g. '2979'), fallback strips 'cm3' from details
        _ec_pd       = _pd_val("engine_capacity")
        if _ec_pd and str(_ec_pd).isdigit():
            engine_cc = int(_ec_pd)
        elif params.get("engine_capacity"):
            _ec_raw   = re.sub(r"\s*cm3\s*$", "", params["engine_capacity"], flags=re.I)
            engine_cc = int(re.sub(r"[^\d]", "", _ec_raw)) if _ec_raw else None
        else:
            engine_cc = None

        # fuel_type: parametersDict gives English value (e.g. 'petrol', 'diesel', 'electric', 'hybrid')
        _ft          = _pd_val("fuel_type") or params.get("fuel_type", "")
        _ft_l        = str(_ft).lower()
        if   "petrol"   in _ft_l or "benzyn" in _ft_l:    fuel_type = "petrol"
        elif "diesel"   in _ft_l:                          fuel_type = "diesel"
        elif "electric" in _ft_l or "elektr" in _ft_l:    fuel_type = "electric"
        elif "hybrid"   in _ft_l or "hybr"   in _ft_l:    fuel_type = "hybrid"
        else:                                               fuel_type = _ft or None

        color_ext    = params.get("color")
        _dc          = _pd_val("door_count") or params.get("doors_count")
        doors        = int(re.sub(r"[^\d]", "", str(_dc))) if _dc else None

        # gearbox: parametersDict gives English 'automatic' / 'manual' — use directly
        _gb_pd       = _pd_val("gearbox") or ""
        _gb_raw      = params.get("gearbox", "")
        _gb_l        = (_gb_pd or _gb_raw).lower()
        if   "automat" in _gb_l:                                                   transmission = "automatic"
        elif "manual"  in _gb_l or "manualna" in _gb_l:                           transmission = "manual"
        elif any(x in _gb_l for x in ["semi", "p\u00f3\u0142auto", "sekwency",
                                       "dsg", "dkg", "pdc", "s-tronic",
                                       "tiptronic"]):
            transmission = "semi-auto"
        else:
            transmission = (_gb_pd or _gb_raw) or None

        # body_type: parametersDict gives English slug ('coupe', 'sedan', 'suv', 'estate' …)
        _bt_pd       = _pd_val("body_type") or ""
        _bt_raw      = params.get("body_type", "")
        _bt_l        = (_bt_pd or _bt_raw).lower()
        if   "coupe"     in _bt_l or "coup\u00e9" in _bt_l:           body_type = "Coupe"
        elif "sedan"     in _bt_l or "saloon" in _bt_l \
             or "limuzyna" in _bt_l:                                   body_type = "Sedan"
        elif "estate"    in _bt_l or "kombi"  in _bt_l \
             or "wagon"   in _bt_l:                                    body_type = "Kombi"
        elif "cabrio"    in _bt_l or "kabriolet" in _bt_l \
             or "convertible" in _bt_l:                                body_type = "Kabriolet"
        elif "hatchback" in _bt_l:                                     body_type = "Hatchback"
        elif "suv"       in _bt_l or "off-road" in _bt_l:             body_type = "SUV"
        elif _bt_pd or _bt_raw:
            body_type = (_bt_pd or _bt_raw).capitalize()
        else:
            body_type = None

        # drivetrain: parametersDict gives English slug ('rear-wheel', 'front-wheel', 'all-wheel')
        _dr_pd       = _pd_val("transmission") or ""
        _dr_raw      = params.get("transmission") or params.get("drive") or ""
        _dr_l        = (_dr_pd or _dr_raw).lower()
        if   any(x in _dr_l for x in ["all", "four", "4x4", "awd", "quattro",
                                        "4matic", "cztery", "sta\u0142y", "4wd"]): drivetrain = "AWD"
        elif any(x in _dr_l for x in ["rear", "tyl", "rwd"]):                     drivetrain = "RWD"
        elif any(x in _dr_l for x in ["front", "prz\u00f3d", "przed", "fwd"]):   drivetrain = "FWD"
        else:                                                                       drivetrain = None

        # Description text
        description_text = advert.get("description", "")

        # VIN — three tiers (best to worst):
        # 1. Client-side AES-GCM decrypt using advert.id (no login needed)
        # 2. Plain 17-char pattern typed by seller in the description text
        # 3. has_vin flag — confirms VIN exists but we couldn't extract it
        vin_found      = None
        vin_confidence = "none"
        invalid_vin    = None
        advert_id      = advert.get("id", "")
        has_vin        = vin_behind_reveal(pd)

        # Tier 1: decrypt the encrypted value in params["vin"] or pd["vin"]
        enc_vin = params.get("vin") or _pd_val("vin") or ""
        if enc_vin and advert_id:
            plain = _decrypt_vin(enc_vin, advert_id)
            if plain:
                if is_plausible_vin(plain):
                    vin_found      = plain
                    vin_confidence = "found_in_schema"
                else:
                    invalid_vin    = plain

        # Tier 2: seller typed VIN in description text
        if not vin_found:
            for candidate in VIN_RE.findall(description_text):
                if not re.fullmatch(r"[0-9A-F]{17}", candidate) and is_plausible_vin(candidate):
                    vin_found      = candidate
                    vin_confidence = "found_in_description"
                    break

        # Tier 3: flag only
        if not vin_found and has_vin:
            if invalid_vin:
                vin_confidence = "invalid_vin"
            else:
                vin_confidence = "found_in_schema"

        # Registration plate — encrypted with same AES-GCM algorithm as VIN
        registration_plate = None
        enc_reg = params.get("registration") or params.get("nr_rejestracyjny") or _pd_val("registration") or _pd_val("nr_rejestracyjny") or ""
        if enc_reg and advert_id:
            raw_plate = _decrypt_vin(enc_reg, advert_id)  # same decrypt fn
            if raw_plate and is_valid_registration_plate(raw_plate):
                registration_plate = re.sub(r"\s+", " ", raw_plate).strip().upper()
        # Since early November 2026 the plate is no longer in the page; has_registration says the
        # seller gave one, and reveal_plate fetches it like the "show" button does
        plate_behind_reveal = not registration_plate and str(_pd_val("has_registration") or "") == "1"

        # First registration date — encrypted the same way
        first_registration_date = None
        enc_date = params.get("date_registration") or _pd_val("date_registration") or ""
        if enc_date and advert_id:
            first_registration_date = _decrypt_vin(enc_date, advert_id)

        # Photos — images.photos[i].id IS the CDN URL on otomoto (extract up to 10)
        photos = advert.get("images", {}).get("photos", [])
        photo_urls = []
        for p in photos:
            if isinstance(p, dict):
                u = p.get("id") or p.get("url")
                if u: photo_urls.append(u)
            elif isinstance(p, str):
                photo_urls.append(p)
        photo_urls = photo_urls[:10]
        photo_url = photo_urls[0] if photo_urls else None

        # Price
        price_from_detail = None
        price_str = (advert.get("price") or {}).get("value")
        if price_str:
            try:
                price_from_detail = parse_price(price_str)
            except ValueError:
                pass

        # Location from seller object (structure varies — guard carefully)
        location_from_detail = None
        try:
            seller = advert.get("seller") or {}
            if isinstance(seller, dict):
                loc = seller.get("location")
                if isinstance(loc, dict):
                    location_from_detail = (loc.get("city") or {}).get("name") or \
                                           (loc.get("region") or {}).get("name") or None
                elif isinstance(loc, str):
                    location_from_detail = loc or None
        except Exception:
            pass

        # Market extraction
        ad_make = _pd_val("make") or params.get("make") or ""
        origin_market = resolve_market(None, description_text, make=ad_make)

        # Equipment extraction
        equipment_raw = advert.get("equipment", [])
        equipment_json = json.dumps(equipment_raw) if equipment_raw else None

        return {
            "year":                    year,
            "mileage_km":              mileage_km,
            "power_hp":                power_hp,
            "engine_cc":               engine_cc,
            "body_type":               body_type,
            "drivetrain":              drivetrain,
            "doors":                   doors,
            "fuel_type":               fuel_type,
            "transmission":            transmission,
            "color_ext":               color_ext,
            "damaged":                 str(_pd_val("damaged") or "") == "1",
            "color_int":               None,
            "equipment":               equipment_json,
            "vin":                     vin_found,
            "vin_confidence":          vin_confidence,
            "invalid_vin":             invalid_vin,
            "registration_plate":      registration_plate,
            "plate_behind_reveal":     plate_behind_reveal,
            "first_registration_date": first_registration_date,
            "photo_url":               photo_url,
            "photo_urls":              photo_urls,
            "raw_description":         description_text,
            "price_from_detail":       price_from_detail,
            "price_currency":          (advert.get("price") or {}).get("currency"),
            "location_from_detail":    location_from_detail,
            "origin_market":           origin_market,
            # "Zarejestrowany w Polsce" (registered) or a registration number given (has_registration);
            # an unticked field is simply missing, so a missing one says nothing
            "registered_in_pl":        1 if "1" in (_pd_val("registered"), _pd_val("has_registration"))
                                       else yes_no(_pd_val("registered")),
            "first_owner":             yes_no(_pd_val("original_owner")),
        }

    except Exception as e:
        import traceback
        print(f"    [detail error] {_safe(str(e))}")
        traceback.print_exc()
        return {}


# ── list-page card parsing ────────────────────────────────────────────────────

def _parse_otomoto_cards(soup: BeautifulSoup, page_text: str):
    """Extract cards from an otomoto.pl list page.

    Reads the urqlState GraphQL cache embedded in __NEXT_DATA__ — this gives
    clean structured data (price, location, thumbnail) without any HTML parsing.
    Falls back to article[data-id] HTML parsing if the cache isn't available.
    """
    # ── urqlState (GraphQL cache) ─────────────────────────────────────────────
    nd_m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', page_text, re.S)
    if nd_m:
        try:
            nd    = json.loads(nd_m.group(1))
            urql  = nd.get("props", {}).get("pageProps", {}).get("urqlState", {})
            edges = []
            for val in urql.values():
                raw  = val.get("data") or "{}"
                data = json.loads(raw) if isinstance(raw, str) else raw
                edges = data.get("advertSearch", {}).get("edges", [])
                if edges:
                    break

            if edges:
                cards = []
                for edge in edges:
                    node = edge.get("node", {})

                    listing_id = node.get("id")
                    title      = node.get("title", "N/A")
                    url        = node.get("url", "")

                    # Price lives in price.amount.units (integer PLN, no decimals)
                    amount     = (node.get("price") or {}).get("amount") or {}
                    units      = amount.get("units")
                    price_raw  = f"{units} zł" if units else ""

                    # Location
                    loc           = node.get("location") or {}
                    location_city = (loc.get("city") or {}).get("name") or \
                                    (loc.get("region") or {}).get("name") or None

                    # Thumbnail — prefer x1 (320×240), fall back to x2
                    thumb     = node.get("thumbnail") or {}
                    thumbnail = thumb.get("x1") or thumb.get("x2")

                    cards.append({
                        "listing_id":    listing_id,
                        "title":         title,
                        "price_raw":     price_raw,
                        "source_url":    url,
                        "thumbnail":     thumbnail,
                        "location_city": location_city,
                    })
                return cards
        except Exception:
            pass  # fall through to HTML parsing

    # ── HTML fallback (if urqlState unavailable) ──────────────────────────────
    cards = []
    for article in soup.select("article[data-id]"):
        listing_id = article.get("data-id")
        link_el    = article.select_one("a[href]")
        href       = link_el["href"] if link_el else None
        if href and href.startswith("/"):
            href = "https://www.otomoto.pl" + href

        img_el    = article.select_one("img[src]")
        thumbnail = img_el["src"] if img_el else None

        heading = article.select_one("h1, h2, h3")
        title   = heading.text.strip().split("|")[0].strip() if heading else "N/A"

        # Price — first leaf-level element with a currency symbol
        price_raw = ""
        for el in article.select("span, strong, b"):
            t = el.text.strip()
            if re.search(r"\d", t) and ("zł" in t or "PLN" in t) and len(t) < 25:
                price_raw = t
                break

        # Location — first short <p> that doesn't look like specs
        location_city = None
        for p in article.select("p"):
            t = p.text.strip()
            if t and len(t) < 60 and not re.search(r"\d{4}\s*cm|KM\b", t):
                location_city = t.split(",")[0].split(" - ")[0].strip() or None
                break

        cards.append({
            "listing_id":    listing_id,
            "title":         title,
            "price_raw":     price_raw,
            "source_url":    href,
            "thumbnail":     thumbnail,
            "location_city": location_city,
        })
    return cards


def _olx_result_count(html: str):
    """Number of results an olx.pl list page reports, 0 for an empty search, None when
    the page states neither (not a results page: block page, layout change).

    An empty search is filled with unrelated 'recommended' ads from the whole site
    ("Nie znaleźliśmy żadnych wyników, ale poniżej znajdziesz..."), a fresh set on every
    page, so those pages must never be scraped as results. Every page also carries that
    sentence in its embedded translations (inside quotes), so only the visible text counts.
    """
    m = re.search(r"Znaleźliśmy\s+(?:ponad\s+)?([\d\s\xa0]+?)\s*ogłosz", html)
    if m:
        return int(re.sub(r"\D", "", m.group(1)) or 0)
    if re.search(r">\s*Nie znaleźliśmy żadnych wyników", html):
        return 0
    return None


def _parse_olx_cards(soup: BeautifulSoup):
    """Extract cards from an olx.pl list page using DOM structure.

    OLX card layout (div with unique id per listing):
      <div id="listing-id">
        <a href="...">
          <img ...>             ← thumbnail
          <div>
            <h4>title</h4>      ← first h4 = title
            <p>location</p>     ← second <p> = location
            <p>price</p>        ← paragraph with price
          </div>
        </a>
      </div>
    """
    cards = []
    for item in soup.select("[data-cy='l-card']"):
        listing_id = item.get("id")

        link_el   = item.select_one("a[href]")
        href      = link_el["href"] if link_el else None
        if href and href.startswith("/"):
            href = "https://www.olx.pl" + href

        img_el    = item.select_one("img[src]")
        thumbnail = img_el["src"] if img_el else None

        # Title — first heading in the card
        heading   = item.select_one("h1, h2, h3, h4")
        title     = heading.text.strip() if heading else "N/A"

        # Price — first element with currency text
        price_raw = ""
        for el in item.select("p, span, strong"):
            t = el.text.strip()
            if re.search(r"\d", t) and ("zł" in t or "PLN" in t):
                price_raw = t
                break

        # Location — second non-empty <p> (first is usually date/category)
        location_city = None
        paragraphs = [p for p in item.select("p") if p.text.strip()]
        if len(paragraphs) >= 2:
            loc = paragraphs[1].text.strip()
            location_city = loc.split(" - ")[0].split(",")[0].strip() or None

        cards.append({
            "listing_id":    listing_id,
            "title":         title,
            "price_raw":     price_raw,
            "source_url":    href,
            "thumbnail":     thumbnail,
            "location_city": location_city,
        })
    return cards


def _parse_autoplac_cards(html: str):
    """Cards and total result count from an autoplac.pl list page (ng-state).

    The total matters: asking for a page past the last one returns page 1 again.
    """
    state = _autoplac_state(html)
    body = next((v.get("body") or {} for k, v in state.items()
                 if k.startswith(f"{AUTOPLAC_API}offers/search") and isinstance(v, dict)), {})
    cards = []
    for item in body.get("offerList") or []:
        ad = item.get("offer") or {}
        if not ad.get("id"):
            continue
        photos = item.get("photoList") or []
        cards.append({
            "listing_id":    str(ad["id"]),
            "title":         ad.get("title") or "N/A",
            "price_raw":     ((ad.get("priceInfo") or {}).get("primary") or {}).get("value") or "",
            "source_url":    "https://autoplac.pl" + ad["webUrl"] if ad.get("webUrl") else None,
            "thumbnail":     (photos[0].get("webpUrl") or photos[0].get("url")) if photos else None,
            "location_city": ad.get("city") or (ad.get("locationInfo") or {}).get("city"),
        })
    return cards, body.get("offerCount")


# ── main runner ───────────────────────────────────────────────────────────────

def _url_year_range(url: str) -> tuple:
    """(from, to) years a list URL searches for, None where it sets no limit.

    Otomoto mixes promoted ads of any year into filtered results, so the years the search asked
    for are checked again on each listing.
    """
    def year(pattern):
        m = re.search(pattern, url)
        return int(m.group(1)) if m else None
    return (year(r"(?:filter_float_year(?:%3A|:)from(?:%5D|\])=|[?&]yearFrom=|/od-)(\d{4})"),
            year(r"(?:filter_float_year(?:%3A|:)to(?:%5D|\])=|[?&]yearTo=)(\d{4})"))


# How far a listing's power / engine size may lie outside the searched range: the search filters on
# what the seller typed, the ad page may round or list the other unit (kW vs HP, 2979 vs 3.0)
SEARCH_POWER_TOLERANCE = 0.10
SEARCH_CC_TOLERANCE = 0.05
# The filter names of each site: otomoto, OLX, autoplac
_SEARCH_FILTERS = {
    "power": (r"filter_float_engine_power", r"filter_float_enginepower", "enginePower"),
    "cc":    (r"filter_float_engine_capacity", r"filter_float_enginesize", "engineCapacity"),
}


def _url_range(url: str, what: str) -> tuple:
    """(from, to) of a "power" (HP) or "cc" (cm3) filter in a list URL, None where it sets none."""
    def find(end):
        for name in _SEARCH_FILTERS[what][:2]:
            m = re.search(rf"{name}(?:%3A|:){end}(?:%5D|\])=(\d+)", url)
            if m:
                return int(m.group(1))
        m = re.search(rf"[?&]{_SEARCH_FILTERS[what][2]}{end.capitalize()}=(\d+)", url)
        return int(m.group(1)) if m else None
    return find("from"), find("to")


_OTOMOTO_SEARCHES: Optional[dict] = None


def _otomoto_searches() -> dict:
    """(make, model, variant) -> list URLs of the model's otomoto scraper(s), loaded once.

    The otomoto searches are the fullest (power and engine size), so _outside_search falls back to
    them for an OLX or autoplac search of the same model that leaves a filter out.
    """
    global _OTOMOTO_SEARCHES
    if _OTOMOTO_SEARCHES is None:
        import contextlib, importlib, io, pkgutil
        searches = {}
        try:
            package = importlib.import_module("otomoto")
            for m in pkgutil.iter_modules(package.__path__):
                if m.name.startswith("_"):
                    continue
                with contextlib.redirect_stdout(io.StringIO()):
                    module = importlib.import_module(f"otomoto.{m.name}")
                for name, c in vars(module).items():
                    if name.startswith("CONFIG") and getattr(c, "source", None) == "otomoto":
                        urls = [c.list_url] if isinstance(c.list_url, str) else list(c.list_url)
                        searches.setdefault((c.make, c.model, c.variant), []).extend(urls)
        except Exception as e:   # never let the check break a scrape
            print(f"  [search check] otomoto searches not loaded: {_safe(str(e))[:120]}")
        _OTOMOTO_SEARCHES = searches
    return _OTOMOTO_SEARCHES


def _still_overseas(detail: dict) -> bool:
    """A damaged car from the USA or Canada: sold before it is shipped, so no Polish plate yet."""
    if detail.get("origin_market") not in OVERSEAS_ORIGINS:
        return False
    return bool(detail.get("damaged") or damage_in_text(detail.get("title"), detail.get("raw_description")))


def _dealer_stock(detail: dict) -> bool:
    """True for a nearly new car (validation.is_dealer_new): skipped for every model."""
    return is_dealer_new(detail.get("year"), detail.get("mileage_km"), detail.get("first_registration_date"))


def _outside_search(cfg: ScraperConfig, detail: dict) -> Optional[str]:
    """Why a listing's power or engine size rules it out of the model, None if it fits.

    The searches already filter on both, but sites mix in promoted ads and ads whose fields the
    seller filled in differently (a 156 HP GLA 200 in the 350-400 HP GLA45 search). The range is
    that of the config's own searches; where none of them filters on it, that of the model's
    otomoto search. A listing fits if it fits one of the searches. Unknown values always fit.
    """
    own = [cfg.list_url] if isinstance(cfg.list_url, str) else list(cfg.list_url)
    for what, key, tol, unit in (("power", "power_hp", SEARCH_POWER_TOLERANCE, "HP"),
                                 ("cc", "engine_cc", SEARCH_CC_TOLERANCE, "cm3")):
        value = detail.get(key)
        if not isinstance(value, (int, float)) or value <= 0:
            continue
        ranges = [_url_range(u, what) for u in own]
        if all(r == (None, None) for r in ranges):
            ranges = [_url_range(u, what)
                      for u in _otomoto_searches().get((cfg.make, cfg.model, cfg.variant), [])]
        if not ranges or (None, None) in ranges:
            continue    # a search without this filter: anything may come from it
        if not any((lo is None or value >= lo * (1 - tol)) and (hi is None or value <= hi * (1 + tol))
                   for lo, hi in ranges):
            shown = ", ".join(f"{lo or ''}-{hi or ''}" for lo, hi in ranges)
            return f"{value} {unit} is outside the searched {shown} {unit}"
    return None


def run(cfg: ScraperConfig, post_to_api: bool = True) -> list:
    # autoplac serves VINs in plain text; never send it the otomoto session
    cookies     = load_cookies() if cfg.source != "autoplac" else {}
    logged_in   = False
    if cookies:
        print(f"[auth] Cookies loaded ({len(cookies)} cookies) -- attempting token refresh...")
        cookies   = refresh_session(cookies, log_errors=post_to_api)
        logged_in = check_session(cookies)
    elif cfg.source != "autoplac":
        print("[auth] No cookies -- VINs will stay encrypted.")
    # Reported with the run log so the dashboard can warn about expired cookies
    session_status = ("ok" if logged_in else "expired") if cookies else "none"

    results  = []
    seen_ids = set()
    processed_ids = set()
    total_processed = 0
    new_count = 0
    dup_count = 0
    rej_count = 0
    skipped_count = 0
    # Only a run that walked every list page to its natural end may mark
    # unseen listings as sold; a blocked/failed page would mark everything after it.
    clean_finish = True

    list_urls = [cfg.list_url] if isinstance(cfg.list_url, str) else cfg.list_url

    for url_tmpl in list_urls:
        # Result count the site reports ("Znaleźliśmy N ogłoszeń" on OLX, offerCount
        # on autoplac): past it OLX shows 'recommended' filler, autoplac wraps to page 1
        site_total = None
        url_ids = set()
        for page in range(1, 201): # Arbitrary large number, breaks when no cards are found
            if site_total is not None and len(url_ids) >= site_total:
                print(f"  All {site_total} results seen -- stopping.")
                break
            url = url_tmpl.format(page=page)
            print(f"\n=== {cfg.make} {cfg.model} [{cfg.source}] -- Page {page} ===")
    
            r = None
            for attempt in range(1, LIST_FETCH_ATTEMPTS + 1):
                try:
                    r = requests.get(
                        url, headers=HEADERS, cookies=cookies,
                        timeout=15, impersonate="chrome"
                    )
                    break
                except Exception as e:
                    print(f"  [list error] attempt {attempt}/{LIST_FETCH_ATTEMPTS}: {_safe(str(e))}")
                    if attempt < LIST_FETCH_ATTEMPTS:
                        time.sleep(random.uniform(3, 8))
            if r is None:
                clean_finish = False
                break

            if r.status_code != 200:
                print(f"  HTTP {r.status_code} -- stopping.")
                clean_finish = False
                break
    
            soup = BeautifulSoup(r.text, "html.parser")
    
            if cfg.source == "otomoto":
                cards = _parse_otomoto_cards(soup, r.text)
            elif cfg.source == "autoplac":
                cards, site_total = _parse_autoplac_cards(r.text)
                if site_total is None:
                    # No search state = not a results page (block page, layout change);
                    # "no cards" here must not end the run cleanly and mark ads sold
                    print("  No autoplac search data on the page -- stopping.")
                    clean_finish = False
                    break
            else:
                cards = _parse_olx_cards(soup)
                if site_total is None:
                    site_total = _olx_result_count(r.text)
                    if site_total is None:
                        # Without a result count the cards may be OLX's site-wide
                        # recommendations, not this search: never store those
                        print("  No OLX result count on the page -- stopping.")
                        clean_finish = False
                        break
                    if site_total == 0:
                        # OLX fills an empty result with unrelated 'recommended' ads
                        print("  OLX reports 0 results for these filters -- stopping.")
                        break
    
            if not cards:
                print("  No cards found -- stopping.")
                break
    
            total_processed += len(cards)
            page_ids = {c["listing_id"] for c in cards}
            # Per URL: a page repeating this search's earlier pages means the end.
            # Ads already met under another list URL of this config are no reason to stop.
            if page_ids and page_ids.issubset(url_ids):
                print(f"  All {len(cards)} cards already seen -- stopping.")
                break
            url_ids |= page_ids
            seen_ids |= page_ids

            def _card_source(c):
                return "otomoto" if "otomoto.pl" in (c["source_url"] or "") else cfg.source

            def _skip_hosted(c):
                return cfg.skip_otomoto_hosted and _card_source(c) == "otomoto"

            known = _fetch_known([[_card_source(c), c["listing_id"]] for c in cards
                                  if not _skip_hosted(c)]) if post_to_api else {}

            for card in cards:
                # Filtered here, not before the "no cards" check: a page holding only
                # otomoto ads must not end pagination (and trigger the sold check) early
                if _skip_hosted(card):
                    continue
                listing_id    = card["listing_id"]
                # A config with several list URLs can meet the same ad twice in one run
                if listing_id in processed_ids:
                    continue
                processed_ids.add(listing_id)
                title         = card["title"]
                price_raw     = card["price_raw"]
                source_url    = card["source_url"]
                thumbnail     = card["thumbnail"]
                location_city = card["location_city"]
                price_pln     = parse_price(price_raw)
    
                # Title keyword guard (normalizes spaces so "C 63" matches "C63" and "E 55" matches "E55")
                haystack = title.lower().replace(" ", "")
                if cfg.title_must_contain:
                    needles = cfg.title_must_contain if isinstance(cfg.title_must_contain, list) else [cfg.title_must_contain]
                    if not any(n.lower().replace(" ", "") in haystack for n in needles):
                        print(f"  [skip] {_safe(title[:60])}")
                        continue
                if cfg.title_must_not_contain:
                    if any(bad.lower().replace(" ", "") in haystack for bad in cfg.title_must_not_contain):
                        print(f"  [skip-bad-word] {_safe(title[:60])}")
                        continue
    
                print(f"  {_safe(title[:65])} | {_safe(price_raw)} | {_safe(location_city or '')}")

                # Already stored with VIN + plate + first registration (or rejected):
                # the detail page can't add anything, so record the sighting from the card.
                k = known.get(f"{_card_source(card)}:{listing_id}")
                if k and k.get("complete"):
                    skipped_count += 1
                    if k.get("status") == "rejected":
                        rej_count += 1
                        print("    > known (rejected) -- skip")
                        continue
                    light = {
                        "source": _card_source(card), "source_listing_id": listing_id,
                        "source_url": source_url, "raw_title": title,
                        "make": cfg.make, "model": cfg.model, "variant": cfg.variant,
                        "price_pln": price_pln, "location_city": location_city,
                        "photos": [thumbnail] if thumbnail else [],
                    }
                    results.append(light)
                    try:
                        resp = _API_SESSION.post(API_URL, json=light, timeout=30, headers=API_HEADERS)
                        tag = resp.json().get("tag", "duplicate")
                        print(f"    > SID {listing_id} known, detail skipped [{tag}]")
                        dup_count += 1
                    except Exception as e:
                        print(f"    > API error: {_safe(str(e))}")
                    continue

                car = cfg   # the model this listing is saved under (see ScraperConfig.reassign)
                vetted = False
                detail = {}
                if source_url:
                    if source_url in _DETAIL_CACHE:
                        detail = _DETAIL_CACHE[source_url]   # fetched by an earlier scraper of this process
                    else:
                        jitter = random.uniform(0.5, 2.5)
                        time.sleep(cfg.detail_delay + jitter)
                        detail = fetch_detail(source_url, cookies=cookies)
                        if detail:
                            _DETAIL_CACHE[source_url] = detail
                    if not detail and not k:
                        # A new ad saved from its card alone has no year or mileage, so the year
                        # limits, the dealer-stock check and the validators let anything through.
                        # It is not marked seen-and-saved: the next run fetches the page again.
                        print(f"  [skip] No detail page data for {_safe(title[:60])}; retry next run")
                        continue
                    if detail.get("year"):
                        print(f"    {detail['year']} | {detail.get('mileage_km')} km | "
                              f"{detail.get('power_hp')} HP | {_safe(detail.get('color_ext') or '')}")

                        url_min_year, url_max_year = _url_year_range(url_tmpl)
                        min_year = cfg.min_year or url_min_year
                        max_year = cfg.max_year or url_max_year
                        if not cfg.reassign and min_year and detail['year'] < min_year:
                            print(f"  [skip] Year {detail['year']} < min {min_year}")
                            continue
                        if not cfg.reassign and max_year and detail['year'] > max_year:
                            print(f"  [skip] Year {detail['year']} > max {max_year}")
                            continue

                    # What we already store for this listing needs no reveal (see VIN_REVEAL_DELAY_S)
                    stored_vin = _use_stored(detail, k)
                    approved = bool(k) and k.get("status") == "approved"

                    vc = detail.get("vin_confidence", "none")
                    if stored_vin:
                        print(f"    VIN (stored): {detail['vin']}")
                    elif detail.get("vin") and vc == "found_in_description":
                        print(f"    VIN (desc):   {detail['vin']}")
                    elif detail.get("vin"):
                        print(f"    VIN (schema): {detail['vin']}")
                    elif vc == "invalid_vin":
                        print(f"    VIN (niepoprawny/fejk): {detail.get('invalid_vin')} — odrzucony przez walidator")
                    elif vc != "found_in_schema":
                        print("    VIN: none in the ad")
                    elif not _worth_revealing(cfg, detail):
                        print("    VIN: not revealed, the listing is rejected anyway")
                    elif not logged_in:
                        print("    VIN: not revealed (not logged in to Otomoto)")
                    elif approved:
                        print("    VIN: not revealed (listing already approved)")
                    elif why := reveal_skip_reason("vin", listing_id):
                        print(f"    VIN: not revealed ({why})")
                    else:
                        revealed = reveal_vin(listing_id, cookies)
                        if _use_revealed_vin(detail, revealed):
                            print(f"    VIN (api):    {revealed}")
                        elif revealed:
                            print(f"    VIN (api, niepoprawny/fejk): {revealed} — odrzucony przez walidator")
                        elif _vin_reveals["blocked"]:
                            print("    VIN: not revealed (Otomoto blocked the reveals, HTTP 403)")
                        else:
                            print("    VIN: Otomoto gave no usable VIN for this ad")

                    target = cfg.reassign(detail) if cfg.reassign and detail else None
                    if target:
                        car, vetted = target, True
                        if (target.model, target.variant) != (cfg.model, cfg.variant):
                            print(f"    [reassign] VIN {detail['vin'][:3]}... is a {target.model} {target.variant}, "
                                  f"not {cfg.model} {cfg.variant} -- saved as {target.variant}")

                    if detail.get("year"):
                        url_min_year, url_max_year = _url_year_range(url_tmpl)
                        min_year = car.min_year or url_min_year
                        max_year = car.max_year or url_max_year
                        if min_year and detail['year'] < min_year:
                            print(f"  [skip] Year {detail['year']} < min {min_year}")
                            continue
                        if max_year and detail['year'] > max_year:
                            print(f"  [skip] Year {detail['year']} > max {max_year}")
                            continue

                    if why := _outside_search(car, detail):
                        print(f"  [skip] Not a {car.variant or car.model}: {why}")
                        continue
                    if _dealer_stock(detail):
                        print(f"  [skip] Dealer stock: {detail.get('year')}, {detail.get('mileage_km')} km")
                        continue
                    if not vetted and cfg.validator and not cfg.validator(detail):
                        continue

                    # Only for listings that are kept and not yet approved: the plates of approved
                    # ones come from the reveal job, at the end of its queue. detail is the cached
                    # dict, so a scraper sharing the search won't ask again.
                    if detail.get("plate_behind_reveal") and logged_in and not approved and not _still_overseas(detail):
                        if why := reveal_skip_reason("plate", listing_id):
                            print(f"    Plate: not revealed ({why})")
                        else:
                            plate = reveal_plate(listing_id, cookies)
                            detail["plate_behind_reveal"] = False
                            if plate:
                                detail["registration_plate"] = plate
                                print(f"    Plate (api):  {plate}")
    
                photo         = detail.get("photo_url") or thumbnail
                final_price, price_eur = price_in_pln(detail.get("price_from_detail"),
                                                      detail.get("price_currency"))
                final_price   = final_price or (price_pln if not detail.get("price_currency") else None)
                final_loc     = detail.get("location_from_detail") or location_city
    
                # Market extraction from VIN if not already set by description
                raw_vin = detail.get("vin")
                desc = detail.get("raw_description", "")
                final_origin_market = detail.get("origin_market")
                
                # Let resolver do a combined check if VIN is present
                if raw_vin:
                    resolved = resolve_market(raw_vin, desc, make=car.make)
                    if resolved:
                        final_origin_market = resolved

                actual_source = "otomoto" if "otomoto.pl" in (source_url or "") else cfg.source
                payload = {
                    "source":            actual_source,
                    "source_listing_id": listing_id,
                    "source_url":        source_url,
                    "raw_title":         title,
                    "raw_description":   detail.get("raw_description"),
                    "make":              car.make,
                    "model":             car.model,
                    "variant":           car.variant,
                    "year":              detail.get("year"),
                    "body_type":         detail.get("body_type"),
                    "engine_cc":         detail.get("engine_cc"),
                    "power_hp":          detail.get("power_hp"),
                    "drivetrain":        detail.get("drivetrain"),
                    "doors":             detail.get("doors"),
                    "fuel_type":         detail.get("fuel_type"),
                    "transmission":      detail.get("transmission"),
                    "color_ext":         detail.get("color_ext"),
                    "damaged":           bool(detail.get("damaged")),
                    "price_pln":         final_price,
                    "price_eur":         price_eur,
                    "mileage_km":        detail.get("mileage_km"),
                    "location_city":     final_loc,
                    "photos":            detail.get("photo_urls") or ([photo] if photo else []),
                    "vin":               detail.get("vin"),
                    "vin_confidence":    detail.get("vin_confidence", "none"),
                    "registration_plate":      detail.get("registration_plate"),
                    "first_registration_date": detail.get("first_registration_date"),
                    "origin_market":           final_origin_market,
                    "registered_in_pl":        detail.get("registered_in_pl"),
                    "first_owner":             detail.get("first_owner"),
                    "model_id":                car.model_id,
                    "found_by":                cfg.source,  # scraper; "source" is the ad's host
                }

                # Fill gaps with known model defaults
                for key, value in car.defaults.items():
                    if not payload.get(key):
                        payload[key] = value
    
                # Secondary fallback for body_type from title if still missing
                if not payload.get("body_type"):
                    tl = title.lower()
                    if "kombi" in tl or "avant" in tl or "t-modell" in tl or "touring" in tl or "estate" in tl:
                        payload["body_type"] = "Kombi"
                    elif "coupe" in tl or "coupé" in tl:
                        payload["body_type"] = "Coupe"
                    elif "sedan" in tl or "limuzyna" in tl or "saloon" in tl:
                        payload["body_type"] = "Sedan"
                    elif "cabrio" in tl or "kabriolet" in tl:
                        payload["body_type"] = "Kabriolet"
    
                results.append(payload)
    
                if post_to_api:
                    try:
                        resp = _API_SESSION.post(API_URL, json=payload, timeout=30,
                                                 headers=API_HEADERS)
                        rj   = resp.json()
                        tag  = rj.get("tag", "new" if rj.get("id", 0) > 0 else "duplicate")
                        print(f"    > SID {payload.get('source_listing_id')} API {resp.status_code} [{tag}]")
                        
                        if tag in ("new", "pending"):
                            new_count += 1
                        elif tag == "rejected":
                            rej_count += 1
                        else:
                            dup_count += 1
                            
                    except Exception as e:
                        print(f"    > API error: {_safe(str(e))}")
    
    # Sold/removed detection — mark active observations not seen this run.
    # Skipped when the run stopped early: unseen != sold if we never reached its page.
    if post_to_api and seen_ids and not clean_finish:
        print("[sold] Run did not finish cleanly -- NOT marking unseen listings as removed.")
    elif post_to_api and seen_ids:
        try:
            r = _API_SESSION.post(
                f"{API_BASE}/api/mark_removed",
                json={"source": cfg.source, "make": cfg.make, "model": cfg.model,
                      "variant": cfg.variant, "seen_ids": list(seen_ids)},
                timeout=60, headers=API_HEADERS,
            )
            marked = r.json().get("marked", 0)
            if marked:
                print(f"[sold] {marked} listing(s) marked as removed (not seen this run).")
        except Exception as e:
            print(f"[sold] mark_removed failed: {_safe(str(e))}")

    status = "success" if clean_finish else "partial"
    LAST_RUN_STATUS[cfg.source] = status
    msg = (f"Processed '{cfg.variant or cfg.model}' {'successfully' if clean_finish else 'PARTIALLY (stopped early, sold-check skipped)'}. "
           f"(New: {new_count}, Dup: {dup_count}, Rej: {rej_count}, Detail skipped: {skipped_count})")
    print(f"\nDone. {total_processed} cards seen, {len(results)} listings fetched "
          f"(New: {new_count}, Dup: {dup_count}, Rej: {rej_count}, Detail skipped: {skipped_count}).")
    if post_to_api:
        _log_run(status, msg, total_processed, str(cfg.list_url), len(results), new_count, dup_count, rej_count,
                 source=cfg.source,
                 session_status=session_status if cfg.source == "otomoto" else "")
    return results
