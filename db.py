"""
db.py — SportsCar DB schema + database backend abstraction
===========================================================
Supports two backends, selected via DB_BACKEND env var:
  DB_BACKEND=sqlite  (default) → local SQLite file (dev / single-machine)
  DB_BACKEND=d1                → Cloudflare D1 via REST API (production)

D1 is SQLite-compatible; all SQL is identical between backends.

Canonical source_method values (used in every table):
  'manual'          — entered by hand via web UI
  'scraper-otomoto' — OtoMoto scraper
  'scraper-olx'     — OLX scraper
  'api'             — /api/ingest endpoint
  'import'          — bulk CSV/JSON import
"""

import sqlite3
import os
import time
import requests as _http

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

DB_PATH = os.path.join(os.path.dirname(__file__), "sportscar_market.db")

def real_vin_sql(alias=""):
    """SQL condition: the car's VIN is real, not a placeholder standing in for one (PLH…, UNVERIFIED…).
    A car without a VIN cannot be checked in CEPiK or by its VIN, so the checking queues skip it."""
    col = f"{alias}.vin" if alias else "vin"
    return f"({col} NOT LIKE 'PLH%' AND {col} NOT LIKE 'UNVERIFIED%')"


def is_placeholder_vin(vin) -> bool:
    """The Python twin of real_vin_sql(): True for a placeholder standing in for a VIN."""
    return (vin or "").startswith(("PLH", "UNVERIFIED"))


# A car without a VIN has an ID that never looks like the number of a car with one (#123): a code of
# letters and a digit, letter-letter-digit-letter ("kx7q"; one letter more each time a length runs
# out, past 97 336 cars). Stored as the next number of its own series, negative in vehicles.car_id
# (-1, -2, ...); the code is that number shuffled (an affine map, so it can be read back and two cars
# never share one), so codes in a row look unrelated. No i, l, o, 0 or 1: nothing to misread.
_CODE_LETTERS, _CODE_DIGITS = "abcdefghjkmnpqrstuvwxyz", "23456789"
# The step is odd and not a multiple of 23, so coprime to every length's count (2^3 * 23^k), and about
# 0.618 of the 4-character count, so codes in a row scatter
_CODE_STEP, _CODE_SHIFT = 60161, 31337


def _code_shape(extra):
    return [_CODE_LETTERS, _CODE_LETTERS, _CODE_DIGITS, _CODE_LETTERS] + [_CODE_LETTERS] * extra


def _code_count(shape):
    count = 1
    for chars in shape:
        count *= len(chars)
    return count


def _no_vin_code(n):
    index, extra = n - 1, 0
    while index >= _code_count(_code_shape(extra)):
        index -= _code_count(_code_shape(extra))
        extra += 1
    shape = _code_shape(extra)
    value = (index * _CODE_STEP + _CODE_SHIFT) % _code_count(shape)
    code = ""
    for chars in reversed(shape):
        value, digit = divmod(value, len(chars))
        code = chars[digit] + code
    return code


def _no_vin_number(code):
    """The series number of a code, or None when the text is not one."""
    offset = 0
    for extra in range(len(code) - 4):
        offset += _code_count(_code_shape(extra))
    shape = _code_shape(len(code) - 4) if len(code) >= 4 else None
    if not shape or any(ch not in chars for ch, chars in zip(code, shape)):
        return None
    value = 0
    for ch, chars in zip(code, shape):
        value = value * len(chars) + chars.index(ch)
    count = _code_count(shape)
    return offset + ((value - _CODE_SHIFT) * pow(_CODE_STEP, -1, count)) % count + 1


def car_label(car_id) -> str:
    """The car's ID as shown and searched for: "123", or a code like "kx7q" for a car without a VIN."""
    if car_id is None:
        return ""
    return _no_vin_code(-car_id) if car_id < 0 else str(car_id)


def parse_car_id(text):
    """The stored car_id of an ID as typed ("123", "#123", "kx7q", "#KX7Q"), or None when it is not one
    ("b123" is neither: never car 123)."""
    key = (text or "").strip().lstrip("#").strip().lower()
    if key.isdigit():
        return int(key)
    n = _no_vin_number(key)
    return -n if n else None

# Shared keep-alive session: avoids a new TLS handshake for every D1 query
_D1_SESSION = _http.Session()


# ─────────────────────────────────────────────────────────────────────────────
# D1 Backend — row / cursor / connection wrappers
# ─────────────────────────────────────────────────────────────────────────────

class D1Row:
    """
    Row returned by D1 queries. Interface matches sqlite3.Row:
      r["column"]  — access by column name
      r[0]         — access by integer index
      r.keys()     — column names (enables dict(r) via Python mapping protocol)
      iter(r)      — yields values   (enables dict(list_of_rows) for 2-col queries)
    """

    def __init__(self, data: dict):
        self._data = data
        self._keys_list = list(data.keys())
        self._vals_list = list(data.values())

    def __getitem__(self, key):
        if isinstance(key, int):
            return self._vals_list[key]
        return self._data[key]

    def __iter__(self):
        # Yield values (not keys) — same as sqlite3.Row — so that
        # dict(list_of_2col_rows) works as {val0: val1, ...}.
        return iter(self._vals_list)

    def __len__(self):
        return len(self._data)

    def keys(self):
        # Presence of keys() makes Python's dict() use the mapping protocol:
        # dict(row) → {k: row[k] for k in row.keys()} = {col_name: value}
        return self._keys_list



class D1Cursor:
    """Mimics the sqlite3.Cursor interface for D1 query results."""

    def __init__(self, results: list, lastrowid=None, rowcount=-1):
        self._results = results or []
        self.lastrowid = lastrowid
        self.rowcount = rowcount

    def fetchone(self):
        if self._results:
            row = self._results[0]
            return D1Row(row) if isinstance(row, dict) else row
        return None

    def fetchall(self):
        return [D1Row(r) if isinstance(r, dict) else r for r in self._results]

    def __iter__(self):
        return iter(self.fetchall())


class D1ClientError(RuntimeError):
    """D1 refused the query (4xx): a bad query or the daily read limit. Not retried."""


class _RowsRead:
    """Rows D1 read for the current request or script, from each query's meta.rows_read.

    The free plan allows 5 million rows read a day; past it every read fails until midnight UTC.
    The web app reports the count per request (X-D1-Rows-Read header, a log line for heavy
    requests), so a page or API call that reads too much shows up before the limit does.
    """

    def __init__(self):
        import threading
        self._local = threading.local()

    def reset(self):
        self._local.n = 0

    def add(self, n):
        self._local.n = getattr(self._local, "n", 0) + int(n)

    @property
    def count(self):
        return getattr(self._local, "n", 0)


ROWS_READ = _RowsRead()


class D1Backend:
    """
    Cloudflare D1 REST API backend.
    Mimics the sqlite3.Connection interface used by this app:
      execute(sql, params) → D1Cursor
      commit()             → no-op (D1 auto-commits each statement)
      close()              → no-op (stateless HTTP)

    Retry logic: 3 attempts with exponential backoff (1 s, 2 s) as recommended
    by the Cloudflare D1 docs for write queries.
    """

    _API_URL = (
        "https://api.cloudflare.com/client/v4/accounts/{account_id}"
        "/d1/database/{db_id}/query"
    )

    def __init__(self):
        self._account_id = os.environ["CF_ACCOUNT_ID"]
        self._db_id = os.environ["CF_D1_DATABASE_ID"]
        self._token = os.environ["CF_API_TOKEN"]
        self._url = self._API_URL.format(
            account_id=self._account_id, db_id=self._db_id
        )
        self._last_row_id = None

    def execute(self, sql: str, params=None) -> D1Cursor:
        sql = sql.strip()

        # Intercept SELECT last_insert_rowid() — return the value cached from
        # the most recent INSERT, matching SQLite connection-level behaviour.
        if sql.upper().startswith("SELECT LAST_INSERT_ROWID()"):
            return D1Cursor(
                [{"last_insert_rowid()": self._last_row_id}],
                lastrowid=self._last_row_id,
            )

        payload: dict = {"sql": sql}
        if params:
            payload["params"] = list(params)
        return self._post(payload)[0]

    def execute_batch(self, statements) -> list:
        """Run several (sql, params) statements in one request, a cursor for each in order.

        D1 runs a batch as one transaction, in one round trip instead of one per statement:
        a page's independent reads take about as long as a single query.
        """
        batch = [{"sql": sql.strip(), **({"params": list(params)} if params else {})} for sql, params in statements]
        return self._post({"batch": batch}) if batch else []

    def _post(self, payload: dict) -> list:
        """POST one query or batch, with retries; a D1Cursor per statement."""
        last_exc: Exception | None = None
        for attempt in range(3):
            try:
                resp = _D1_SESSION.post(
                    self._url,
                    json=payload,
                    headers={
                        "Authorization": f"Bearer {self._token}",
                        "Content-Type": "application/json",
                    },
                    timeout=30,
                )
                if not resp.ok:
                    err = RuntimeError(f"D1 API returned {resp.status_code}: {resp.text}")
                    if 400 <= resp.status_code < 500 and resp.status_code != 429:
                        # A bad query or the daily read limit: retrying only makes the page hang
                        raise D1ClientError(str(err))
                    raise err
                data = resp.json()

                if not data.get("success"):
                    raise RuntimeError(f"D1 error: {data.get('errors')}")

                cursors = []
                for stmt_result in data["result"]:
                    if not stmt_result.get("success"):
                        raise RuntimeError(f"D1 statement failed: {stmt_result}")
                    meta = stmt_result.get("meta", {})
                    ROWS_READ.add(meta.get("rows_read") or 0)
                    last_row_id = meta.get("last_row_id")
                    if last_row_id:
                        self._last_row_id = last_row_id
                    cursors.append(D1Cursor(stmt_result.get("results") or [], lastrowid=last_row_id,
                                            rowcount=meta.get("changes", -1)))
                return cursors

            except D1ClientError:
                raise
            except Exception as exc:
                last_exc = exc
                if attempt < 2:
                    time.sleep(2 ** attempt)  # 1 s then 2 s before retries

        raise RuntimeError(
            f"D1 query failed after 3 attempts: {last_exc}"
        ) from last_exc

    def commit(self):
        """No-op: D1 auto-commits every statement."""

    def close(self):
        """No-op: D1 is stateless HTTP, nothing to close."""


# ─────────────────────────────────────────────────────────────────────────────
# Backend factory
# ─────────────────────────────────────────────────────────────────────────────

def get_conn():
    """Return a local SQLite connection (WAL mode, FK enforced)."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def query_batch(conn, statements) -> list:
    """The rows of each (sql, params) read, in order: one D1 round trip for all of them (each
    query is an HTTP request there), one after another on SQLite. Only for statements that do not
    depend on each other: reads, or writes D1 runs as one transaction (commit() after them on SQLite)."""
    statements = list(statements)
    if hasattr(conn, "execute_batch"):
        return [cur.fetchall() for cur in conn.execute_batch(statements)]
    return [conn.execute(sql, params or ()).fetchall() for sql, params in statements]


def get_db():
    """
    Return the configured database backend.

    Set DB_BACKEND=d1 in your environment to use Cloudflare D1.
    Defaults to local SQLite for development.
    """
    backend = os.getenv("DB_BACKEND", "sqlite").lower()
    if backend == "d1":
        return D1Backend()
    return get_conn()


# ─────────────────────────────────────────────────────────────────────────────
# Schema init / migrations
# ─────────────────────────────────────────────────────────────────────────────

def _dealer_sql(o: str, v: str = "v") -> str:
    """SQL twin of validation.is_dealer_new for observation `o` joined to vehicle `v`.

    Keep in step with the Python version; tests/test_scraping.py checks they agree.
    """
    seen = f"date(COALESCE({o}.first_seen_at, {o}.observed_at))"
    seen_year = f"CAST(strftime('%Y', {seen}) AS INTEGER)"
    reg = f"{v}.first_registration_date"
    return f"""({o}.mileage_km IS NOT NULL AND {o}.mileage_km < 20000 AND
      CASE WHEN {o}.mileage_km < 1000 AND {v}.year >= {seen_year} - 1 THEN 1
           WHEN {reg} GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' AND date({reg}) IS NOT NULL
                AND {reg} >= '1980' AND julianday({seen}) >= julianday({reg})
           THEN julianday({seen}) - julianday({reg}) < 365
           ELSE {v}.year >= {seen_year} END)"""


def init_db():
    db = get_db()

    # ── vehicles ──────────────────────────────────────────────────────────────
    db.execute("""
    CREATE TABLE IF NOT EXISTS vehicles (
        vin                 TEXT PRIMARY KEY,
        make                TEXT NOT NULL,
        model               TEXT NOT NULL,
        variant             TEXT,
        year                INTEGER NOT NULL,
        body_type           TEXT,
        engine_cc           INTEGER,
        engine_cyl          INTEGER,
        power_hp            INTEGER,
        drivetrain          TEXT,
        transmission        TEXT,
        color_ext           TEXT,
        color_int           TEXT,
        equipment           TEXT,
        registration_plate  TEXT,
        first_registration_date TEXT,
        vin_status          TEXT NOT NULL DEFAULT 'unverified',
            -- 'placeholder' | 'unverified' | 'verified'
        vin_verified_at     TEXT,
        vin_verified_by     TEXT,
        notes               TEXT,
        origin_market       TEXT,
        source_method       TEXT NOT NULL DEFAULT 'manual',
        created_at          TEXT NOT NULL DEFAULT (datetime('now')),
        updated_at          TEXT NOT NULL DEFAULT (datetime('now'))
    )""")

    # ── listing_observations ───────────────────────────────────────────────────
    db.execute("""
    CREATE TABLE IF NOT EXISTS listing_observations (
        id                  INTEGER PRIMARY KEY AUTOINCREMENT,
        vin                 TEXT NOT NULL REFERENCES vehicles(vin) ON DELETE CASCADE,
        source              TEXT NOT NULL,
        source_listing_id   TEXT,
        source_url          TEXT,
        title               TEXT,
        price_pln           REAL,
        price_eur           REAL,
        mileage_km          INTEGER,
        location_city       TEXT,
        location_region     TEXT,
        seller_type         TEXT,
        seller_name         TEXT,
        seller_id           TEXT,
        first_seen_at       TEXT,
        observed_at         TEXT NOT NULL DEFAULT (datetime('now')),
        last_seen_at        TEXT,
        removed_at          TEXT,
        source_method       TEXT NOT NULL DEFAULT 'manual',
        notes               TEXT,
        created_at          TEXT NOT NULL DEFAULT (datetime('now'))
    )""")

    db.execute("""CREATE INDEX IF NOT EXISTS idx_obs_source_listing
        ON listing_observations(source, source_listing_id)
        WHERE source_listing_id IS NOT NULL""")
    db.execute("CREATE INDEX IF NOT EXISTS idx_obs_vin        ON listing_observations(vin)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_obs_observed   ON listing_observations(observed_at)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_obs_price      ON listing_observations(price_pln) WHERE price_pln IS NOT NULL")

    # ── vin_correction_log ────────────────────────────────────────────────────
    db.execute("""
    CREATE TABLE IF NOT EXISTS vin_correction_log (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        old_vin         TEXT NOT NULL,
        new_vin         TEXT NOT NULL,
        reason          TEXT,
        corrected_by    TEXT,
        source_method   TEXT NOT NULL DEFAULT 'manual',
        created_at      TEXT NOT NULL DEFAULT (datetime('now'))
    )""")

    # ── condition_reports ─────────────────────────────────────────────────────
    db.execute("""
    CREATE TABLE IF NOT EXISTS condition_reports (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        vin             TEXT NOT NULL REFERENCES vehicles(vin) ON DELETE CASCADE,
        report_date     TEXT NOT NULL,
        mileage_km      INTEGER,
        accident_free   INTEGER,
        service_history TEXT,
        condition_score INTEGER,
        inspection_by   TEXT,
        notes           TEXT,
        source_method   TEXT NOT NULL DEFAULT 'manual',
        created_at      TEXT NOT NULL DEFAULT (datetime('now'))
    )""")
    db.execute("CREATE INDEX IF NOT EXISTS idx_cond_vin ON condition_reports(vin)")

    # ── tags ──────────────────────────────────────────────────────────────────
    db.execute("""
    CREATE TABLE IF NOT EXISTS tags (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        vin           TEXT NOT NULL REFERENCES vehicles(vin) ON DELETE CASCADE,
        tag           TEXT NOT NULL,
        source_method TEXT NOT NULL DEFAULT 'manual',
        created_at    TEXT NOT NULL DEFAULT (datetime('now')),
        UNIQUE(vin, tag)
    )""")

    # ── scraper_logs ──────────────────────────────────────────────────────────
    db.execute("""
    CREATE TABLE IF NOT EXISTS scraper_logs (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        run_date        TEXT NOT NULL DEFAULT (datetime('now')),
        status          TEXT NOT NULL,
        message         TEXT,
        processed_count INTEGER DEFAULT 0
    )""")

    # ── schema_migrations ─────────────────────────────────────────────────────
    db.execute("""
    CREATE TABLE IF NOT EXISTS schema_migrations (
        version    INTEGER PRIMARY KEY,
        name       TEXT NOT NULL,
        applied_at TEXT NOT NULL DEFAULT (datetime('now'))
    )""")
    db.execute("INSERT OR IGNORE INTO schema_migrations(version,name) VALUES(1,'initial_schema')")
    db.execute("INSERT OR IGNORE INTO schema_migrations(version,name) VALUES(2,'pending_listings')")
    db.execute("INSERT OR IGNORE INTO schema_migrations(version,name) VALUES(3,'pending_is_listing_active')")

    # ── pending_listings ───────────────────────────────────────────────────────
    db.execute("""
    CREATE TABLE IF NOT EXISTS pending_listings (
        id                  INTEGER PRIMARY KEY AUTOINCREMENT,
        source              TEXT NOT NULL DEFAULT 'olx',
        source_listing_id   TEXT,
        source_url          TEXT,
        scraped_at          TEXT NOT NULL DEFAULT (datetime('now')),
        status              TEXT NOT NULL DEFAULT 'pending',
            -- 'pending' | 'approved' | 'rejected'
        raw_title           TEXT,
        raw_description     TEXT,
        photos              TEXT,
        make                TEXT,
        model               TEXT,
        variant             TEXT,
        year                INTEGER,
        body_type           TEXT,
        engine_cc           INTEGER,
        power_hp            INTEGER,
        fuel_type           TEXT,
        drivetrain          TEXT,
        transmission        TEXT,
        color_ext           TEXT,
        color_int           TEXT,
        equipment           TEXT,
        doors               INTEGER,
        price_pln           REAL,
        price_eur           REAL,
        mileage_km          INTEGER,
        location_city       TEXT,
        location_region     TEXT,
        seller_type         TEXT,
        seller_name         TEXT,
        vin                 TEXT,
        origin_market       TEXT,
        vin_confidence      TEXT DEFAULT 'none',
            -- 'found_in_schema' | 'found_in_description' | 'none'
        is_listing_active   INTEGER NOT NULL DEFAULT 1,
        review_notes        TEXT,
        reviewed_at         TEXT,
        UNIQUE(source, source_listing_id)
    )""")
    db.execute("CREATE INDEX IF NOT EXISTS idx_pending_status ON pending_listings(status)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_pending_scraped ON pending_listings(scraped_at)")

    # Migration v3: add is_listing_active if upgrading from v2 (table already exists without it)
    existing_cols = [r[1] for r in db.execute("PRAGMA table_info(pending_listings)").fetchall()]
    if "is_listing_active" not in existing_cols:
        db.execute("ALTER TABLE pending_listings ADD COLUMN is_listing_active INTEGER NOT NULL DEFAULT 1")

    # Migration v4: local_photo — cached compressed photo path for pending_listings
    if "local_photo" not in existing_cols:
        db.execute("ALTER TABLE pending_listings ADD COLUMN local_photo TEXT")
    db.execute("INSERT OR IGNORE INTO schema_migrations(version,name) VALUES(4,'local_photo')")

    # Migration v5: photo column on vehicles — set when a listing is approved
    v_cols = [r[1] for r in db.execute("PRAGMA table_info(vehicles)").fetchall()]
    if "photo" not in v_cols:
        db.execute("ALTER TABLE vehicles ADD COLUMN photo TEXT")
    db.execute("INSERT OR IGNORE INTO schema_migrations(version,name) VALUES(5,'vehicle_photo')")

    # Migration v6: registration_plate and first_registration_date
    if "registration_plate" not in v_cols:
        db.execute("ALTER TABLE vehicles ADD COLUMN registration_plate TEXT")
    if "first_registration_date" not in v_cols:
        db.execute("ALTER TABLE vehicles ADD COLUMN first_registration_date TEXT")
    db.execute("INSERT OR IGNORE INTO schema_migrations(version,name) VALUES(6,'vehicle_registration')")

    # Migration v7: origin_market
    if "origin_market" not in v_cols:
        db.execute("ALTER TABLE vehicles ADD COLUMN origin_market TEXT")
    if "origin_market" not in existing_cols:
        db.execute("ALTER TABLE pending_listings ADD COLUMN origin_market TEXT")
    db.execute("INSERT OR IGNORE INTO schema_migrations(version,name) VALUES(7,'origin_market')")

    # Migration v8: color_int and equipment
    if "equipment" not in v_cols:
        db.execute("ALTER TABLE vehicles ADD COLUMN equipment TEXT")
    if "color_int" not in existing_cols:
        db.execute("ALTER TABLE pending_listings ADD COLUMN color_int TEXT")
    if "equipment" not in existing_cols:
        db.execute("ALTER TABLE pending_listings ADD COLUMN equipment TEXT")
    db.execute("INSERT OR IGNORE INTO schema_migrations(version,name) VALUES(8,'color_int_equipment')")

    # Migration v9: plate_review_queue & cepik_reports
    db.execute("""
    CREATE TABLE IF NOT EXISTS plate_review_queue (
        id                  INTEGER PRIMARY KEY AUTOINCREMENT,
        listing_id          TEXT,
        vin                 TEXT,
        source_url          TEXT,
        photo_url           TEXT,
        crop_path           TEXT,
        detected_plate      TEXT,
        confidence          REAL,
        status              TEXT NOT NULL DEFAULT 'pending',
        reviewed_plate      TEXT,
        reviewed_at         TEXT,
        created_at          TEXT NOT NULL DEFAULT (datetime('now'))
    )""")
    db.execute("CREATE INDEX IF NOT EXISTS idx_plate_queue_status ON plate_review_queue(status)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_plate_queue_vin ON plate_review_queue(vin)")

    db.execute("""
    CREATE TABLE IF NOT EXISTS cepik_reports (
        vin                     TEXT PRIMARY KEY,
        registration_plate      TEXT,
        first_registration_date TEXT,
        make                    TEXT,
        model                   TEXT,
        type                    TEXT,
        subtype                 TEXT,
        registration_status     TEXT,
        tech_inspection_status  TEXT,
        tech_inspection_until   TEXT,
        has_current_oc          INTEGER,
        insurance_expiry_date   TEXT,
        is_stolen               INTEGER DEFAULT 0,
        total_owners            INTEGER,
        last_odometer_km        INTEGER,
        last_odometer_date      TEXT,
        odometer_history_json   TEXT,
        events_json             TEXT,
        odometer_rollback       INTEGER DEFAULT 0,
        rollback_diff_km        INTEGER DEFAULT 0,
        fetched_at              TEXT DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(vin) REFERENCES vehicles(vin)
    )""")
    db.execute("CREATE INDEX IF NOT EXISTS idx_cepik_reports_plate ON cepik_reports(registration_plate)")
    db.execute("INSERT OR IGNORE INTO schema_migrations(version,name) VALUES(9,'plate_queue_and_cepik')")

    # Migration v10: columns the app/scripts use that were previously only added
    # by hand on production (fresh databases crashed on /logs, plates, AI views)
    missing_cols = {
        "scraper_logs": [
            ("is_read", "INTEGER NOT NULL DEFAULT 0"),
            ("list_url", "TEXT"),
            ("found_count", "INTEGER DEFAULT 0"),
            ("new_count", "INTEGER DEFAULT 0"),
            ("dup_count", "INTEGER DEFAULT 0"),
            ("rej_count", "INTEGER DEFAULT 0"),
        ],
        "listing_observations": [
            ("registration_plate", "TEXT"),
        ],
        "pending_listings": [
            ("registration_plate", "TEXT"),
            ("first_registration_date", "TEXT"),
            ("ai_summary", "TEXT"),
            ("ai_suggested_market", "TEXT"),
            ("ai_conflict", "INTEGER"),
            ("ai_reasoning", "TEXT"),
            ("ai_equipment", "TEXT"),
            ("ai_interior_color", "TEXT"),
            ("ai_processed_at", "TEXT"),
        ],
        "vehicles": [
            ("ai_summary", "TEXT"),
        ],
    }
    for table, cols in missing_cols.items():
        have = {r[1] for r in db.execute(f"PRAGMA table_info({table})").fetchall()}
        for col, decl in cols:
            if col not in have:
                db.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
    db.execute("INSERT OR IGNORE INTO schema_migrations(version,name) VALUES(10,'backfill_missing_columns')")

    # Migration v11: which scraper (olx/otomoto) produced a listing / log row.
    # pending_listings.source is the ad's host; found_by is the scraper that saw it
    # (an OLX search also returns cross-posted otomoto ads).
    have = {r[1] for r in db.execute("PRAGMA table_info(pending_listings)").fetchall()}
    if "found_by" not in have:
        db.execute("ALTER TABLE pending_listings ADD COLUMN found_by TEXT")
    have = {r[1] for r in db.execute("PRAGMA table_info(scraper_logs)").fetchall()}
    if "source" not in have:
        db.execute("ALTER TABLE scraper_logs ADD COLUMN source TEXT")
    db.execute("""
        UPDATE scraper_logs SET source = CASE
            WHEN list_url LIKE '%olx.pl%' THEN 'olx'
            WHEN list_url LIKE '%otomoto.pl%' THEN 'otomoto' END
        WHERE source IS NULL AND (list_url LIKE '%olx.pl%' OR list_url LIKE '%otomoto.pl%')
    """)
    db.execute("INSERT OR IGNORE INTO schema_migrations(version,name) VALUES(11,'scraper_source')")

    # Migration v13: model_id (webapp/model_catalog.py id) on vehicles and pending
    # listings. Filled at approval; existing rows via scripts/maintenance/backfill_model_id.py.
    for table in ("vehicles", "pending_listings"):
        have = {r[1] for r in db.execute(f"PRAGMA table_info({table})").fetchall()}
        if "model_id" not in have:
            db.execute(f"ALTER TABLE {table} ADD COLUMN model_id TEXT")
    db.execute("CREATE INDEX IF NOT EXISTS idx_vehicles_model_id ON vehicles(model_id)")
    db.execute("INSERT OR IGNORE INTO schema_migrations(version,name) VALUES(13,'model_id')")

    # Migration v12: otomoto session health reported by the scraper (ok/expired/none),
    # so the dashboard can warn when VINs are no longer being revealed.
    have = {r[1] for r in db.execute("PRAGMA table_info(scraper_logs)").fetchall()}
    if "session_status" not in have:
        db.execute("ALTER TABLE scraper_logs ADD COLUMN session_status TEXT")
    db.execute("INSERT OR IGNORE INTO schema_migrations(version,name) VALUES(12,'scraper_session_status')")

    # Migration v14: listing_observations.excluded_reason marks sightings left out of the market
    # data (dealer stock, a car filed under the wrong model). The rows and VINs stay, so the car is
    # still known; the dashboard and model analytics skip them.
    have = {r[1] for r in db.execute("PRAGMA table_info(listing_observations)").fetchall()}
    if "excluded_reason" not in have:
        db.execute("ALTER TABLE listing_observations ADD COLUMN excluded_reason TEXT")
    # Dealer stock (validation.is_dealer_new), any model: flagged on insert by this trigger.
    # Migration v21 widened it from the M2 alone.
    db.execute("DROP TRIGGER IF EXISTS trg_obs_dealer_m2")
    db.execute("DROP TRIGGER IF EXISTS trg_obs_dealer_new")
    db.execute(f"""
    CREATE TRIGGER trg_obs_dealer_new
    AFTER INSERT ON listing_observations
    BEGIN
        UPDATE listing_observations SET excluded_reason = 'dealer_new'
        WHERE id = NEW.id AND excluded_reason IS NULL AND EXISTS (
            SELECT 1 FROM vehicles v JOIN listing_observations o ON o.id = NEW.id
            WHERE v.vin = o.vin AND {_dealer_sql('o')});
    END""")
    db.execute("INSERT OR IGNORE INTO schema_migrations(version,name) VALUES(14,'obs_excluded_reason')")

    # Migration v15: ads their site marks as damaged. The car stays visible; its VIN is known to
    # have been sold as damaged (through the ad's observations) and the price is left out of the
    # price charts and averages.
    db.execute("""
    CREATE TABLE IF NOT EXISTS damaged_listings (
        source            TEXT NOT NULL,
        source_listing_id TEXT NOT NULL,
        first_seen_at     TEXT NOT NULL DEFAULT (datetime('now')),
        PRIMARY KEY (source, source_listing_id)
    )""")
    db.execute("INSERT OR IGNORE INTO schema_migrations(version,name) VALUES(15,'damaged_listings')")

    # ── Trigger: auto-update vehicles.updated_at ──────────────────────────────
    db.execute("DROP TRIGGER IF EXISTS trg_vehicles_updated")
    db.execute("""
    CREATE TRIGGER trg_vehicles_updated
    AFTER UPDATE ON vehicles
    BEGIN
        UPDATE vehicles SET updated_at = datetime('now') WHERE vin = NEW.vin;
    END""")

    # ── Migration 16: a car that gets a plate becomes 'verified' (triggers dropped by migration 41) ──
    # Fix the cars already stuck, once: later runs must not undo a status set by hand
    if not db.execute("SELECT 1 FROM schema_migrations WHERE version = 16").fetchone():
        db.execute("""
            UPDATE vehicles SET vin_status = 'verified'
            WHERE vin_status = 'unverified' AND COALESCE(registration_plate, '') <> ''
              AND vin NOT LIKE 'UNVERIFIED%'
        """)
        db.execute("INSERT INTO schema_migrations(version,name) VALUES(16,'plate_verifies_vin')")

    # ── Migration 17: damage history ──────────────────────────────────────────
    # A VIN check (autoDNA, carVertical, an auction record) can show a car was damaged, often
    # abroad. A condition report with accident_free = 0 says so; it now also keeps the country
    # and a photo of the damage (an R2 key, like vehicles.photo).
    cr_cols = {r[1] for r in db.execute("PRAGMA table_info(condition_reports)").fetchall()}
    for col in ("country", "photo"):
        if col not in cr_cols:
            db.execute(f"ALTER TABLE condition_reports ADD COLUMN {col} TEXT")
    db.execute("INSERT OR IGNORE INTO schema_migrations(version,name) VALUES(17,'condition_country_photo')")

    # ── Migration 18: indexes against full scans (D1 free plan: 5M rows read a day) ──
    # pending_listings by VIN (plates queue, CEPiK lists) and by model (mark_removed after each
    # scraper run); unread logs for the navbar counter on every page.
    db.execute("CREATE INDEX IF NOT EXISTS idx_pending_vin ON pending_listings(vin)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_pending_variant ON pending_listings(source, make, model, variant)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_logs_unread ON scraper_logs(is_read) WHERE is_read = 0")
    db.execute("INSERT OR IGNORE INTO schema_migrations(version,name) VALUES(18,'read_indexes')")

    # ── Migration 19: newest/oldest sighting lookups and stored page aggregates ──
    # A car's or a listing's newest (or first) sighting through an index instead of numbering every
    # sighting in the database (model analytics, /vehicles, deals); app_cache keeps dashboard
    # aggregates for hours so a cold serverless instance reads one row, not ~200k.
    db.execute("CREATE INDEX IF NOT EXISTS idx_obs_vin_observed ON listing_observations(vin, observed_at)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_obs_listing_observed ON listing_observations(source, source_listing_id, observed_at)")
    db.execute("""
    CREATE TABLE IF NOT EXISTS app_cache (
        key          TEXT PRIMARY KEY,
        value        TEXT NOT NULL,
        computed_at  REAL NOT NULL
    )""")
    db.execute("INSERT OR IGNORE INTO schema_migrations(version,name) VALUES(19,'sighting_indexes_app_cache')")

    # ── Migration 20: whether a listing is still up ──────────────────────────
    # pending_listings.is_listing_active was never kept up to date (every row said 1). Now the
    # scrapers set it (seen in a search: 1; gone from it, mark_removed: 0) and
    # scripts/maintenance/recheck_rejected.py sets it from the listing page; checked_at says when.
    # Once: listings whose every sighting was marked removed are gone since the last such stamp.
    p_cols = {r[1] for r in db.execute("PRAGMA table_info(pending_listings)").fetchall()}
    if "checked_at" not in p_cols:
        db.execute("ALTER TABLE pending_listings ADD COLUMN checked_at TEXT")
    if not db.execute("SELECT 1 FROM schema_migrations WHERE version = 20").fetchone():
        db.execute("""
            UPDATE pending_listings SET is_listing_active = 0,
                   checked_at = (SELECT MAX(o.removed_at) FROM listing_observations o
                                 WHERE o.source = pending_listings.source
                                   AND o.source_listing_id = pending_listings.source_listing_id)
            WHERE source_listing_id IS NOT NULL
              AND EXISTS (SELECT 1 FROM listing_observations o WHERE o.source = pending_listings.source
                            AND o.source_listing_id = pending_listings.source_listing_id)
              AND NOT EXISTS (SELECT 1 FROM listing_observations o WHERE o.source = pending_listings.source
                                AND o.source_listing_id = pending_listings.source_listing_id
                                AND o.removed_at IS NULL)
        """)
        db.execute("INSERT INTO schema_migrations(version,name) VALUES(20,'listing_checked_at')")

    # Migration v21: the dealer-stock rule covers every model, plus delivery mileage (a car from
    # this or last model year under 1 000 km). Once: flag stored sightings it now matches.
    if not db.execute("SELECT 1 FROM schema_migrations WHERE version = 21").fetchone():
        db.execute(f"""
            UPDATE listing_observations SET excluded_reason = 'dealer_new'
            WHERE excluded_reason IS NULL AND id IN (
                SELECT o.id FROM listing_observations o JOIN vehicles v ON v.vin = o.vin
                WHERE o.excluded_reason IS NULL AND {_dealer_sql('o')})
        """)
        db.execute("INSERT INTO schema_migrations(version,name) VALUES(21,'dealer_new_all_models')")

    # Migration v22: cars the user marked as favourites (the star next to a VIN; /favorites)
    db.execute("""
    CREATE TABLE IF NOT EXISTS favorites (
        vin        TEXT PRIMARY KEY,
        created_at TEXT NOT NULL DEFAULT (datetime('now'))
    )""")
    db.execute("INSERT OR IGNORE INTO schema_migrations(version,name) VALUES(22,'favorites')")

    # Migration v23: damage stated only in an ad's text. Sellers often leave the portal's
    # "damaged" box unticked; validation.damage_in_text finds wording that offers the car as
    # damaged. `reason` says how an ad got here ('portal', or 'text: <quote>'); `dismissed` is the
    # user's "this is not damage" (the car's page), kept so that the next scrape does not bring
    # the mark back. Once: stored listings are checked.
    d_cols = {r[1] for r in db.execute("PRAGMA table_info(damaged_listings)").fetchall()}
    if "reason" not in d_cols:
        db.execute("ALTER TABLE damaged_listings ADD COLUMN reason TEXT")
    if "dismissed" not in d_cols:
        db.execute("ALTER TABLE damaged_listings ADD COLUMN dismissed INTEGER NOT NULL DEFAULT 0")
    if not db.execute("SELECT 1 FROM schema_migrations WHERE version = 23").fetchone():
        from validation import damage_in_text
        db.execute("UPDATE damaged_listings SET reason = 'portal' WHERE reason IS NULL")
        for r in db.execute("SELECT source, source_listing_id, raw_title, raw_description FROM pending_listings "
                            "WHERE status IN ('approved', 'pending') AND source_listing_id IS NOT NULL").fetchall():
            if quote := damage_in_text(r["raw_title"], r["raw_description"]):
                db.execute("INSERT OR IGNORE INTO damaged_listings (source, source_listing_id, reason) VALUES (?, ?, ?)",
                           (r["source"], r["source_listing_id"], "text: " + quote[:200]))
        db.execute("INSERT INTO schema_migrations(version,name) VALUES(23,'damage_from_text')")

    # Migration v24: wrong PINs in a row and the lock they lead to (webapp/blueprints/auth.py);
    # login_locks keeps each lock for the /logs page.
    # One row for the whole app, not per address: a guesser can change addresses.
    db.execute("""
    CREATE TABLE IF NOT EXISTS login_guard (
        id           INTEGER PRIMARY KEY CHECK (id = 1),
        failures     INTEGER NOT NULL DEFAULT 0,
        locked_until TEXT
    )""")
    db.execute("INSERT OR IGNORE INTO login_guard (id) VALUES (1)")
    db.execute("""
    CREATE TABLE IF NOT EXISTS login_locks (
        id        INTEGER PRIMARY KEY,
        locked_at TEXT NOT NULL DEFAULT (datetime('now')),
        address   TEXT
    )""")
    db.execute("INSERT OR IGNORE INTO schema_migrations(version,name) VALUES(24,'login_guard')")

    # Migration v25: the car's fuel (petrol / diesel / lpg / hybrid), for the filters on /vehicles
    # and /models. Ads carry it (pending_listings.fuel_type); the car takes it when it is approved.
    # Once: filled from the newest ad that states it. One read of the ads and updates by
    # primary key in chunks of 50, because a join per car would scan the ads for every car on D1.
    v_cols = {r[1] for r in db.execute("PRAGMA table_info(vehicles)").fetchall()}
    if "fuel_type" not in v_cols:
        db.execute("ALTER TABLE vehicles ADD COLUMN fuel_type TEXT")
    if not db.execute("SELECT 1 FROM schema_migrations WHERE version = 25").fetchone():
        newest = {}
        for r in db.execute("SELECT vin, fuel_type FROM pending_listings WHERE status = 'approved' "
                            "AND COALESCE(fuel_type, '') != '' AND vin IS NOT NULL ORDER BY id").fetchall():
            newest[r["vin"]] = r["fuel_type"]      # a later ad overwrites an earlier one
        groups = {}
        for vin, fuel in newest.items():
            groups.setdefault(fuel, []).append(vin)
        for fuel, vins in groups.items():
            for i in range(0, len(vins), 50):      # D1 allows 100 bound variables a query
                chunk = vins[i:i + 50]
                db.execute(f"UPDATE vehicles SET fuel_type = ? WHERE fuel_type IS NULL "
                           f"AND vin IN ({','.join('?' for _ in chunk)})", (fuel, *chunk))
        db.execute("INSERT INTO schema_migrations(version,name) VALUES(25,'vehicle_fuel_type')")

    # Migration v26: brokers' import offers (validation.is_import_offer): a car still abroad, priced at
    # an estimate. The ad is flagged on arrival (/api/ingest_pending) and this trigger leaves each of
    # its sightings out of the market data, whichever path adds the sighting. Like dealer stock, the
    # sightings and the VIN stay; a car with a sighting of an ordinary ad stays visible.
    # Once: ads already stored are checked in Python, flagged and their sightings excluded, by key
    # in chunks of 50 (D1 allows 100 bound variables a query).
    p_cols = {r[1] for r in db.execute("PRAGMA table_info(pending_listings)").fetchall()}
    if "import_offer" not in p_cols:
        db.execute("ALTER TABLE pending_listings ADD COLUMN import_offer INTEGER NOT NULL DEFAULT 0")
    db.execute("DROP TRIGGER IF EXISTS trg_obs_import_offer")
    db.execute("""
    CREATE TRIGGER trg_obs_import_offer
    AFTER INSERT ON listing_observations
    BEGIN
        UPDATE listing_observations SET excluded_reason = 'import_offer'
        WHERE id = NEW.id AND excluded_reason IS NULL AND EXISTS (
            SELECT 1 FROM pending_listings p WHERE p.source = NEW.source
              AND p.source_listing_id = NEW.source_listing_id AND p.import_offer = 1);
    END""")
    if not db.execute("SELECT 1 FROM schema_migrations WHERE version = 26").fetchone():
        from validation import is_import_offer
        offers = [r for r in db.execute("SELECT id, source, source_listing_id, raw_title, raw_description "
                                        "FROM pending_listings WHERE import_offer = 0").fetchall()
                  if is_import_offer(r["raw_title"], r["raw_description"])]
        ids = [r["id"] for r in offers]
        for i in range(0, len(ids), 50):
            chunk = ids[i:i + 50]
            db.execute(f"UPDATE pending_listings SET import_offer = 1 WHERE id IN ({','.join('?' for _ in chunk)})", chunk)
        by_source = {}
        for r in offers:
            if r["source_listing_id"]:
                by_source.setdefault(r["source"], []).append(r["source_listing_id"])
        for source, sids in by_source.items():
            for i in range(0, len(sids), 50):
                chunk = sids[i:i + 50]
                db.execute(f"UPDATE listing_observations SET excluded_reason = 'import_offer' WHERE excluded_reason IS NULL "
                           f"AND source = ? AND source_listing_id IN ({','.join('?' for _ in chunk)})", (source, *chunk))
        db.execute("INSERT INTO schema_migrations(version,name) VALUES(26,'import_offers')")

    # Migration v27: Bielik's analysis per car (a local LLM, since removed: the ai_* columns are no longer
    # read or written), made from all its ads at once,
    # so a car seen on several portals gets one summary instead of only its newest ad's. Same fields
    # as pending_listings' per-ad analysis, plus how many ads it was made from.
    v_cols = {r[1] for r in db.execute("PRAGMA table_info(vehicles)").fetchall()}
    for col, decl in (("ai_suggested_market", "TEXT"), ("ai_conflict", "INTEGER"), ("ai_reasoning", "TEXT"),
                      ("ai_equipment", "TEXT"), ("ai_interior_color", "TEXT"), ("ai_ad_count", "INTEGER"),
                      ("ai_processed_at", "TEXT")):
        if col not in v_cols:
            db.execute(f"ALTER TABLE vehicles ADD COLUMN {col} {decl}")
    db.execute("INSERT OR IGNORE INTO schema_migrations(version,name) VALUES(27,'vehicle_ai_analysis')")

    # Migration v28: a car's origin market as a person decided it on the origin review page
    # (/review/origins), where the stored market and Bielik's disagree. Once set, scraping does not
    # overwrite origin_market and Bielik does not flag the car again. The partial index keeps the
    # page and its counter to the flagged cars.
    if "origin_checked_at" not in {r[1] for r in db.execute("PRAGMA table_info(vehicles)").fetchall()}:
        db.execute("ALTER TABLE vehicles ADD COLUMN origin_checked_at TEXT")
    db.execute("CREATE INDEX IF NOT EXISTS idx_vehicles_ai_conflict ON vehicles(vin) WHERE ai_conflict = 1")
    db.execute("INSERT OR IGNORE INTO schema_migrations(version,name) VALUES(28,'origin_checked')")

    # Migration v29: the CEPiK lookup tables, so far created on first use (scripts/fetch_cepik.py).
    # Every car list now reads cepik_sync_log (the "Niezgodne z CEPiK" marker), so it must exist.
    db.execute("""
        CREATE TABLE IF NOT EXISTS cepik_sync_log (
            vin TEXT PRIMARY KEY,
            status TEXT,
            message TEXT,
            attempted_at TEXT DEFAULT (datetime('now'))
        )
    """)
    db.execute("""
        CREATE TABLE IF NOT EXISTS cepik_plate_checks (
            vin TEXT NOT NULL,
            plate TEXT NOT NULL,
            first_registration_date TEXT NOT NULL,
            found INTEGER NOT NULL,
            checked_at TEXT DEFAULT (datetime('now')),
            PRIMARY KEY (vin, plate, first_registration_date)
        )
    """)
    db.execute("INSERT OR IGNORE INTO schema_migrations(version,name) VALUES(29,'cepik_tables')")

    # ── Migration 30: "Dane sprawdzone" ──────────────────────────────────────
    # When the user (alone or with the review MCP server) checked the car's plate, first
    # registration date, origin and damage. The partial index serves the queue of cars not
    # checked yet, newest first, without reading the checked ones.
    if "data_checked_at" not in {r[1] for r in db.execute("PRAGMA table_info(vehicles)").fetchall()}:
        db.execute("ALTER TABLE vehicles ADD COLUMN data_checked_at TEXT")
    db.execute("CREATE INDEX IF NOT EXISTS idx_vehicles_unchecked ON vehicles(created_at) WHERE data_checked_at IS NULL")
    db.execute("INSERT OR IGNORE INTO schema_migrations(version,name) VALUES(30,'data_checked')")

    # ── Migration 31: the car's ID ───────────────────────────────────────────
    # A short ID to find a car by (the VIN base's search, the review MCP server). Every car gets one:
    # a car with a VIN 1, 2, ...; a car without one (placeholder, UNVERIFIED…) a series of its own,
    # stored -1, -2, ... and shown as a code like "kx7q" (car_label), so the two never look alike. The trigger
    # numbers every new car whichever path inserts it; resolve_placeholder() carries the ID over to a
    # corrected VIN of the same kind (a car that gains or loses a real VIN gets a new ID of the other
    # series; merged into a car that already has the VIN, it keeps that car's ID). The UPDATEs number
    # the cars that have none, oldest first; they run on every init_db, so a car left without an ID is
    # caught there too. An ID is never given twice, not even one whose car is gone (merged, given a
    # VIN): car_id_series keeps the last one given in each series.
    if "car_id" not in {r[1] for r in db.execute("PRAGMA table_info(vehicles)").fetchall()}:
        db.execute("ALTER TABLE vehicles ADD COLUMN car_id INTEGER")
    db.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_vehicles_car_id ON vehicles(car_id)")
    db.execute("""
        CREATE TABLE IF NOT EXISTS car_id_series (
            series TEXT PRIMARY KEY,           -- 'vin' (1, 2, ...) or 'no_vin' (-1, -2, ...: codes)
            last   INTEGER NOT NULL DEFAULT 0  -- the last number given
        )""")
    db.execute("INSERT OR IGNORE INTO car_id_series(series) VALUES ('vin'), ('no_vin')")
    placeholder = "(vin LIKE 'PLH%' OR vin LIKE 'UNVERIFIED%')"
    series = (("vin", f"NOT {placeholder}", 1, "car_id > 0"), ("no_vin", placeholder, -1, "car_id < 0"))

    def catch_up():  # never behind an ID a car has
        for name, _kind, sign, given in series:
            db.execute(f"""UPDATE car_id_series SET last = MAX(last, (SELECT COALESCE(MAX({sign} * car_id), 0)
                           FROM vehicles WHERE {given})) WHERE series = ?""", (name,))
    catch_up()
    for name, kind, sign, _given in series:
        db.execute(f"""
            UPDATE vehicles SET car_id = new.car_id
            FROM (SELECT vin, {sign} * ((SELECT last FROM car_id_series WHERE series = '{name}') + n) AS car_id
                  FROM (SELECT vin, ROW_NUMBER() OVER (ORDER BY created_at, vin) AS n
                        FROM vehicles WHERE car_id IS NULL AND {kind})) AS new
            WHERE vehicles.vin = new.vin
        """)
    catch_up()
    db.execute("DROP TRIGGER IF EXISTS trg_vehicles_car_id")
    db.execute("""
        CREATE TRIGGER trg_vehicles_car_id
        AFTER INSERT ON vehicles
        WHEN NEW.car_id IS NULL
        BEGIN
            UPDATE car_id_series SET last = last + 1
            WHERE series = CASE WHEN NEW.vin LIKE 'PLH%' OR NEW.vin LIKE 'UNVERIFIED%' THEN 'no_vin' ELSE 'vin' END;
            UPDATE vehicles SET car_id = CASE
                WHEN NEW.vin LIKE 'PLH%' OR NEW.vin LIKE 'UNVERIFIED%'
                THEN -(SELECT last FROM car_id_series WHERE series = 'no_vin')
                ELSE (SELECT last FROM car_id_series WHERE series = 'vin') END
            WHERE vin = NEW.vin;
        END""")
    db.execute("INSERT OR IGNORE INTO schema_migrations(version,name) VALUES(31,'car_id')")

    # ── Migration 32: "Do sprawdzenia" ───────────────────────────────────────
    # Cars a review left uncertain (a plate nobody could read, a date CEPiK did not confirm, a damage
    # to look for), each with what is known and what is missing, for the user to check by hand.
    # A car has at most one open note per topic; resolved notes stay as a record.
    db.execute("""
        CREATE TABLE IF NOT EXISTS review_notes (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            vin         TEXT NOT NULL,
            topic       TEXT NOT NULL,
            note        TEXT NOT NULL,
            ad_url      TEXT,
            created_at  TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at  TEXT NOT NULL DEFAULT (datetime('now')),
            resolved_at TEXT
        )""")
    db.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_review_notes_open ON review_notes(vin, topic) WHERE resolved_at IS NULL")
    db.execute("CREATE INDEX IF NOT EXISTS idx_review_notes_resolved ON review_notes(resolved_at)")
    db.execute("INSERT OR IGNORE INTO schema_migrations(version,name) VALUES(32,'review_notes')")

    # ── Migration 33: North American equipment in the ads ────────────────────
    # The origin market an ad's equipment points to (scrapers/market_resolver.north_american_equipment:
    # a satellite tuner, the VIN label under the windscreen, a US or Canadian country version) and why.
    # A hint for a person, not the origin: a car with one and no North American origin waits on the
    # Weryfikacja page until the market is decided. The partial index keeps that list to the hinted cars.
    v_cols = {r[1] for r in db.execute("PRAGMA table_info(vehicles)").fetchall()}
    for col in ("origin_hint_market", "origin_hint"):
        if col not in v_cols:
            db.execute(f"ALTER TABLE vehicles ADD COLUMN {col} TEXT")
    db.execute("CREATE INDEX IF NOT EXISTS idx_vehicles_origin_hint ON vehicles(vin) "
               "WHERE origin_hint_market IS NOT NULL AND origin_checked_at IS NULL")
    db.execute("INSERT OR IGNORE INTO schema_migrations(version,name) VALUES(33,'origin_hint')")

    # ── Migration 34: "Zarejestrowany w Polsce" and "Pierwszy właściciel" from the ad ────
    # 1 / 0 as the portal gives them, NULL when it does not. Only a yes is sure: otomoto leaves an
    # unticked field out, autoplac shows it as "Nie" (registered cars with a Polish plate too).
    # A yes puts the car's /plates card first, a no marks it and puts it last.
    p_cols = {r[1] for r in db.execute("PRAGMA table_info(pending_listings)").fetchall()}
    for col in ("registered_in_pl", "first_owner"):
        if col not in p_cols:
            db.execute(f"ALTER TABLE pending_listings ADD COLUMN {col} INTEGER")
    db.execute("INSERT OR IGNORE INTO schema_migrations(version,name) VALUES(34,'registered_first_owner')")

    # ── Migration 35: the car's newest ad ────────────────────────────────────
    # When the car's newest approved ad was first seen (webapp.services.listings). A CEPiK report
    # fetched since confirms the car ("Potwierdzone w CEPiK"); an older one is fetched again.
    if "last_ad_at" not in {r[1] for r in db.execute("PRAGMA table_info(vehicles)").fetchall()}:
        db.execute("ALTER TABLE vehicles ADD COLUMN last_ad_at TEXT")
        db.execute("""UPDATE vehicles SET last_ad_at = (SELECT MAX(p.scraped_at) FROM pending_listings p
                                                        WHERE p.vin = vehicles.vin AND p.status = 'approved')""")
    db.execute("INSERT OR IGNORE INTO schema_migrations(version,name) VALUES(35,'last_ad_at')")

    # ── Migration 36: major damage in the CEPiK report ───────────────────────
    # 1 when the report lists "Powstanie szkody istotnej" (scripts.fetch_cepik.save_cepik_report).
    # The partial index serves the Weryfikacja tab of such cars without a damage history entry.
    if "major_damage" not in {r[1] for r in db.execute("PRAGMA table_info(cepik_reports)").fetchall()}:
        db.execute("ALTER TABLE cepik_reports ADD COLUMN major_damage INTEGER NOT NULL DEFAULT 0")
        db.execute("""UPDATE cepik_reports SET major_damage = 1 WHERE events_json LIKE '%"szkoda-istotna"%'""")
    db.execute("CREATE INDEX IF NOT EXISTS idx_cepik_reports_damage ON cepik_reports(vin) WHERE major_damage = 1")
    db.execute("INSERT OR IGNORE INTO schema_migrations(version,name) VALUES(36,'cepik_major_damage')")

    # ── Migration 37: indexes for the Weryfikacja counts ─────────────────────
    # "CEPiK nie zna" read the whole sync log and "Z Ameryki, bez szkody" every unchecked car on
    # each /verify load (webapp.services.verification.VERIFY_ISSUES); these read only their cars.
    db.execute("CREATE INDEX IF NOT EXISTS idx_cepik_sync_not_found ON cepik_sync_log(vin) WHERE status = 'not_found'")
    db.execute("CREATE INDEX IF NOT EXISTS idx_vehicles_unchecked_origin ON vehicles(origin_market) WHERE data_checked_at IS NULL")
    db.execute("INSERT OR IGNORE INTO schema_migrations(version,name) VALUES(37,'verify_indexes')")

    # ── Migration 38: damage the ad says is behind the car ───────────────────
    # The ad's own words (validation.past_damage_in_text: "sprowadzony z USA po niewielkiej szkodzie"),
    # proposed on the Weryfikacja page as a damage history entry, added or dismissed with one click
    # (verification.decide_past_damage). Set on arrival (api_ingest_pending); once here for the ads
    # stored already. The partial index serves the tab without reading the other ads.
    if "past_damage" not in {r[1] for r in db.execute("PRAGMA table_info(pending_listings)").fetchall()}:
        db.execute("ALTER TABLE pending_listings ADD COLUMN past_damage TEXT")
    db.execute("CREATE INDEX IF NOT EXISTS idx_pending_past_damage ON pending_listings(vin) WHERE past_damage IS NOT NULL")
    if not db.execute("SELECT 1 FROM schema_migrations WHERE version = 38").fetchone():
        from validation import past_damage_in_text
        for r in db.execute("SELECT id, raw_title, raw_description FROM pending_listings "
                            "WHERE status IN ('approved', 'pending')").fetchall():
            if quote := past_damage_in_text(r["raw_title"], r["raw_description"]):
                db.execute("UPDATE pending_listings SET past_damage = ? WHERE id = ?", (quote[:300], r["id"]))
        db.execute("INSERT INTO schema_migrations(version,name) VALUES(38,'past_damage')")

    # ── Migration 39: cars the user said are not one ─────────────────────────
    # webapp.services.duplicates proposes cars that look like one car under two IDs; a pair the user
    # rejects is kept here (VINs in sorted order) so it is not proposed again.
    db.execute("""
        CREATE TABLE IF NOT EXISTS not_same_cars (
            vin_a      TEXT NOT NULL,
            vin_b      TEXT NOT NULL,
            decided_at TEXT NOT NULL DEFAULT (datetime('now')),
            PRIMARY KEY (vin_a, vin_b)
        )""")
    db.execute("INSERT OR IGNORE INTO schema_migrations(version,name) VALUES(39,'not_same_cars')")

    # ── Migration 40: the country a car was brought to Poland from ───────────
    # Apart from origin_market, the market it was built for: a European car bought at a Japanese
    # auction is "Europa" there and "Japonia" here (validation.import_country_from_text; NOT_IMPORTED
    # for a car bought new in Poland). imported_from_checked_at: set by a person, scraping keeps it.
    # The partial index serves "Z Ameryki, bez szkody" on /verify for cars imported from North America.
    have = {r[1] for r in db.execute("PRAGMA table_info(vehicles)").fetchall()}
    for col in ("imported_from", "imported_from_checked_at"):
        if col not in have:
            db.execute(f"ALTER TABLE vehicles ADD COLUMN {col} TEXT")
    db.execute("CREATE INDEX IF NOT EXISTS idx_vehicles_unchecked_import ON vehicles(imported_from) WHERE data_checked_at IS NULL")
    db.execute("INSERT OR IGNORE INTO schema_migrations(version,name) VALUES(40,'imported_from')")

    # ── Migration 41: a plate alone no longer makes a car 'verified' ──────────
    # Migration 16's triggers did. A foreign or trade plate, or the VIN of another car in the ad, made
    # unchecked cars "verified". Now only a CEPiK report does (webapp.services.plates.settle_vin_status).
    db.execute("DROP TRIGGER IF EXISTS trg_vehicles_plate_verifies_ins")
    db.execute("DROP TRIGGER IF EXISTS trg_vehicles_plate_verifies_upd")
    db.execute("INSERT OR IGNORE INTO schema_migrations(version,name) VALUES(41,'verified_needs_more_than_a_plate')")

    # ── Migration 42: an inspection after an accident counts as a CEPiK damage ─
    # major_damage was set only for "Powstanie szkody istotnej"; the additional technical inspection
    # ordered after an accident (validation.is_cepik_damage_event) now puts the car on "Szkoda w CEPiK,
    # bez wpisu" too. Reports saved before are flagged once here.
    if not db.execute("SELECT 1 FROM schema_migrations WHERE version = 42").fetchone():
        import json
        from validation import is_cepik_damage_event
        for r in db.execute("SELECT vin, events_json FROM cepik_reports WHERE major_damage = 0 "
                            "AND events_json LIKE '%badanie-techniczne-dodatkowe%'").fetchall():
            try:
                events = json.loads(r["events_json"] or "[]")
            except ValueError:
                continue
            if any(is_cepik_damage_event(e) for e in events):
                db.execute("UPDATE cepik_reports SET major_damage = 1 WHERE vin = ?", (r["vin"],))
    db.execute("INSERT OR IGNORE INTO schema_migrations(version,name) VALUES(42,'cepik_accident_inspection')")

    # ── Migration 43: indexes for queries that read whole tables ──────────────
    # The voivodeship filter of Baza VIN-ów (region OR one of its cities: one index each), the
    # newest-first list on /logs, and the scheduler's last run per search URL (/api/next_scrapers).
    db.execute("CREATE INDEX IF NOT EXISTS idx_obs_region ON listing_observations(location_region)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_obs_city ON listing_observations(location_city)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_logs_run_date ON scraper_logs(run_date)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_logs_source_url ON scraper_logs(source, list_url, run_date)")
    db.execute("INSERT OR IGNORE INTO schema_migrations(version,name) VALUES(43,'scan_indexes')")

    # ── Migration 44: the body paint as seen on the car's photo ───────────────
    # Written by scripts/maintenance/scan_paint.py (a vision model reads the photo, with the ad's
    # colour and paint name as hints); the ad's color_ext stays as the seller gave it. The dashboard's
    # "Ciekawe kolory" reads it. paint_color is one word of scan_paint.COLORS, paint_finish one of
    # metalik/perła/mat/solid/nie_wiem, paint_wrap 1 for a foil wrap.
    have = {r[1] for r in db.execute("PRAGMA table_info(vehicles)").fetchall()}
    for col, kind in (("paint_color", "TEXT"), ("paint_shade", "TEXT"), ("paint_finish", "TEXT"),
                      ("paint_name", "TEXT"), ("paint_wrap", "INTEGER"), ("paint_confidence", "REAL"),
                      ("paint_checked_at", "TEXT"), ("paint_model", "TEXT")):
        if col not in have:
            db.execute(f"ALTER TABLE vehicles ADD COLUMN {col} {kind}")
    db.execute("INSERT OR IGNORE INTO schema_migrations(version,name) VALUES(44,'paint_from_photo')")

    # ── Migration 45: catalog entries split into their generations ────────────
    # M240i, M550d, TT RS, S2000 and the R8 V10 covered two generations each and the Alpina entry every
    # Alpina; their cars get the generation they belong to (model_catalog.reassign_split_models).
    if not db.execute("SELECT 1 FROM schema_migrations WHERE version = 45").fetchone():
        from webapp.model_catalog import reassign_split_models
        moved = reassign_split_models(db)
        print(f"Migration 45: {sum(moved.values())} cars moved to their generation")
    db.execute("INSERT OR IGNORE INTO schema_migrations(version,name) VALUES(45,'split_generations')")

    # ── Migration 46: a G-Class's generation from its ad when the VIN does not say ─
    # The year alone made every G-Class without a telling VIN a W460 (before 1990) or a W463; the ad's
    # title or description now decides first (model_catalog.g_class_model_id).
    if not db.execute("SELECT 1 FROM schema_migrations WHERE version = 46").fetchone():
        from webapp.model_catalog import reassign_g_class
        print(f"Migration 46: {len(reassign_g_class(db))} G-Classes moved to the generation their ad names")
    db.execute("INSERT OR IGNORE INTO schema_migrations(version,name) VALUES(46,'g_class_from_ad')")

    # ── Migration 47: the 545e is a model of its own ─────────────────────────
    # The M550d scraper saved the plug-in 545e as an M550d (same engine size and power, no fuel filter
    # on autoplac). The ads whose title names a 545e, and their cars, move to it.
    if not db.execute("SELECT 1 FROM schema_migrations WHERE version = 47").fetchone():
        ads = [(r["id"], r["vin"]) for r in db.execute(
            "SELECT id, vin FROM pending_listings WHERE make = 'BMW' AND variant = 'M550d' "
            "AND (raw_title LIKE '%545e%' OR raw_title LIKE '%545 e%')").fetchall()]
        for ad_id, vin in ads:
            db.execute("UPDATE pending_listings SET variant = '545e', model_id = 'bmw_545e_g30', fuel_type = 'hybrid' "
                       "WHERE id = ?", (ad_id,))
            db.execute("UPDATE vehicles SET variant = '545e', model_id = 'bmw_545e_g30', fuel_type = 'hybrid' "
                       "WHERE vin = ? AND variant = 'M550d'", (vin,))
        print(f"Migration 47: {len(ads)} ads moved from M550d to 545e")
    db.execute("INSERT OR IGNORE INTO schema_migrations(version,name) VALUES(47,'bmw_545e')")

    # ── Migration 48: answers to the origin proposals ────────────────────────
    # Whether a person agreed with what webapp.services.origin_proposals proposed, per car and rule. Kept
    # under the VIN answered for (no foreign key): the trial's count stays when a car is merged or renamed.
    db.execute("""
        CREATE TABLE IF NOT EXISTS origin_verdicts (
            vin         TEXT PRIMARY KEY,
            rule        TEXT NOT NULL,
            agreed      INTEGER NOT NULL,
            created_at  TEXT NOT NULL DEFAULT (datetime('now'))
        )
    """)
    # The cars CEPiK saw first registered in Poland, none abroad (origin_proposals.CARS_SQL)
    db.execute("""CREATE INDEX IF NOT EXISTS idx_cepik_new_in_poland ON cepik_reports(vin)
                  WHERE events_json LIKE '%"pierwsza-rejestracja-w-polsce"%'
                    AND events_json NOT LIKE '%"pierwsza-rejestracja"%'""")
    db.execute("INSERT OR IGNORE INTO schema_migrations(version,name) VALUES(48,'origin_verdicts')")

    db.commit()
    db.close()
    backend = os.getenv("DB_BACKEND", "sqlite").lower()
    print(f"OK  Database initialised (backend: {backend})")


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def make_placeholder_vin(source: str, source_listing_id: str) -> str:
    """Deterministic placeholder for listings whose VIN is unknown/invalid."""
    slug = f"{source.upper()}-{source_listing_id}"[:28]
    return f"UNVERIFIED-{slug}"


def resolve_placeholder(old_vin: str, new_vin: str,
                         reason: str = "placeholder resolved",
                         corrected_by: str = "manual",
                         source_method: str = "manual",
                         conn=None):
    """
    Re-key all data from a placeholder VIN to a real/corrected VIN (or merge it into the car that
    already has that VIN). FK cascade handles child tables; the correction is fully logged.
    conn: a connection to work in (committed here, left open); without one, its own is opened.
    """
    db = conn or get_db()
    try:
        row = db.execute("SELECT * FROM vehicles WHERE vin=?", (old_vin,)).fetchone()
        if not row:
            raise ValueError(f"VIN not found: {old_vin}")
        # Copy every column except the identity/status ones, so nothing set on
        # the placeholder (photo, plate, equipment, AI summary, ...) is lost.
        # The ID is not copied: two rows cannot share it (and INSERT OR IGNORE would then drop the
        # new row). It is moved over once the old row is gone, below.
        skip = {"vin", "vin_status", "vin_verified_at", "vin_verified_by", "source_method", "updated_at", "car_id"}
        cols = [k for k in row.keys() if k not in skip]
        new_existed = db.execute("SELECT 1 FROM vehicles WHERE vin=?", (new_vin,)).fetchone() is not None
        db.execute(f"""
            INSERT OR IGNORE INTO vehicles (vin, vin_status, source_method, {', '.join(cols)})
            VALUES (?, ?, ?, {', '.join('?' * len(cols))})
        """, (new_vin, "placeholder" if is_placeholder_vin(new_vin) else "unverified",
              source_method, *[row[c] for c in cols]))
        # If the real VIN already existed, fill its gaps from the placeholder
        fill = [c for c in cols if c not in ("created_at",)]
        if fill:
            db.execute(f"""
                UPDATE vehicles SET {', '.join(f'{c} = COALESCE({c}, ?)' for c in fill)}
                WHERE vin = ?
            """, (*[row[c] for c in fill], new_vin))
        for tbl in ("listing_observations", "condition_reports", "tags", "plate_review_queue", "review_notes"):
            if tbl == "tags":
                # tags has UNIQUE(vin, tag): drop duplicates the real VIN already has
                db.execute("""
                    DELETE FROM tags WHERE vin=? AND tag IN (SELECT tag FROM tags WHERE vin=?)
                """, (old_vin, new_vin))
            # review_notes allows one open note per car and topic: one the real VIN already has wins
            verb = "UPDATE OR IGNORE" if tbl == "review_notes" else "UPDATE"
            db.execute(f"{verb} {tbl} SET vin=? WHERE vin=?", (new_vin, old_vin))
        db.execute("UPDATE pending_listings SET vin=? WHERE vin=?", (new_vin, old_vin))
        db.execute("UPDATE OR IGNORE favorites SET vin=? WHERE vin=?", (new_vin, old_vin))
        db.execute("DELETE FROM favorites WHERE vin=?", (old_vin,))
        db.execute("""
            UPDATE cepik_reports SET vin=? WHERE vin=?
              AND NOT EXISTS (SELECT 1 FROM cepik_reports WHERE vin=?)
        """, (new_vin, old_vin, new_vin))
        db.execute("DELETE FROM cepik_reports WHERE vin=?", (old_vin,))
        db.execute("DELETE FROM vehicles WHERE vin=?", (old_vin,))
        # A corrected VIN keeps the car's ID; a car that gains or loses a real VIN keeps the ID of the
        # other series the trigger gave it; a car that already existed under the new VIN keeps its own
        if not new_existed and row["car_id"] is not None and is_placeholder_vin(old_vin) == is_placeholder_vin(new_vin):
            db.execute("UPDATE vehicles SET car_id=? WHERE vin=?", (row["car_id"], new_vin))
        db.execute("""
            INSERT INTO vin_correction_log(old_vin,new_vin,reason,corrected_by,source_method)
            VALUES(?,?,?,?,?)
        """, (old_vin, new_vin, reason, corrected_by, source_method))
        from webapp.services.plates import settle_vin_status    # the new VIN may have a CEPiK report
        settle_vin_status(db, new_vin)
        db.commit()
    finally:
        if conn is None:
            db.close()


if __name__ == "__main__":
    init_db()