"""CEPiK integration (HistoriaPojazdu.gov.pl).

Fetches official data from the state CEPiK vehicle register for vehicles that have
all of VIN + registration plate + first registration date:
- validity of the OC insurance policy and the periodic technical inspection (SKP),
- number of owners in Poland,
- full odometer history from technical inspections and police roadside checks,
- automatic detection of rolled-back odometers.
"""

import os
import re
import sys
import time
import json
import logging
from typing import Dict, Any, Optional

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from dotenv import load_dotenv
load_dotenv(os.path.join(BASE_DIR, ".env"))

import requests
import db

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("cepik_fetcher")


class CepikClient:
    """Klient API HistoriaPojazdu (moj.gov.pl)."""

    INIT_URL = "https://moj.gov.pl/uslugi/engine/ng/index?xFormsAppName=HistoriaPojazdu&xFormsOrigin=EXTERNAL"
    API_BASE = "https://moj.gov.pl/nforms/api/HistoriaPojazdu/1.1.0"

    def __init__(self):
        self.session = requests.Session()
        self.wid = f"HistoriaPojazdu:{int(time.time() * 1000)}"
        self._initialized = False

    def init_session(self) -> bool:
        """Open a session with the government portal and get the XSRF and session tokens."""
        self.session = requests.Session()
        self.wid = f"HistoriaPojazdu:{int(time.time() * 1000)}"
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
            ),
            "Referer": self.INIT_URL,
            "Origin": "https://moj.gov.pl",
        }
        try:
            resp = self.session.post(self.INIT_URL, data={"NF_WID": self.wid}, headers=headers, timeout=15)
            if resp.status_code != 200:
                logger.warning(f"Inicjalizacja moj.gov.pl zwróciła status {resp.status_code}")
                return False

            xsrf = self.session.cookies.get("XSRF-TOKEN")
            self.headers = {
                "User-Agent": headers["User-Agent"],
                "Referer": self.INIT_URL,
                "Origin": "https://moj.gov.pl",
                "NF_WID": self.wid,
                "Content-Type": "application/json",
                "Accept": "application/json",
            }
            if xsrf:
                self.headers["X-XSRF-TOKEN"] = xsrf

            self._initialized = True
            return True
        except Exception as e:
            logger.error(f"Błąd inicjalizacji sesji CEPiK: {e}")
            return False

    @staticmethod
    def normalize_date(date_str: str) -> Optional[str]:
        """Normalize a date to the YYYY-MM-DD format the API requires."""
        if not date_str:
            return None
        date_str = date_str.strip()
        # DD.MM.YYYY or DD/MM/YYYY format
        m1 = re.match(r"^(\d{1,2})[./\-](\d{1,2})[./\-](\d{4})$", date_str)
        if m1:
            d, m, y = m1.groups()
            return f"{y}-{int(m):02d}-{int(d):02d}"
        # YYYY-MM-DD format
        m2 = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})$", date_str)
        if m2:
            y, m, d = m2.groups()
            return f"{y}-{int(m):02d}-{int(d):02d}"
        # YYYY-MM format (pad to the 1st of the month)
        m3 = re.match(r"^(\d{4})-(\d{1,2})$", date_str)
        if m3:
            y, m, d = m3.group(1), m3.group(2), "01"
            return f"{y}-{int(m):02d}-{int(d):02d}"
        return None

    def fetch_vehicle_data(self, vin: str, plate: str, first_reg_date: str) -> Optional[Dict[str, Any]]:
        """Fetch the technical data and the timeline of a vehicle."""
        self.last_status = None  # HTTP status of the last vehicle-data call (404 = CEPiK has no such vehicle)
        if not self._initialized:
            if not self.init_session():
                return None

        norm_date = self.normalize_date(first_reg_date)
        if not norm_date:
            logger.warning(f"Niepoprawny format daty pierwszej rejestracji: '{first_reg_date}' dla VIN: {vin}")
            return None

        norm_plate = re.sub(r"[^A-Za-z0-9]", "", plate).upper()
        norm_vin = vin.strip().upper()

        payload = {
            "registrationNumber": norm_plate,
            "VINNumber": norm_vin,
            "firstRegistrationDate": norm_date,
        }

        for attempt in range(2):
            try:
                # 1. Fetch technical and basic data
                v_url = f"{self.API_BASE}/data/vehicle-data"
                v_resp = self.session.post(v_url, json=payload, headers=self.headers, timeout=20)

                # Session expired or request limit exceeded
                if v_resp.status_code in (401, 403, 406) or "HTTP_HEADER_REQUIRED" in v_resp.text:
                    self.init_session()
                    v_resp = self.session.post(v_url, json=payload, headers=self.headers, timeout=20)
                elif v_resp.status_code == 429 or "Exceeded requests/sec limit" in v_resp.text:
                    logger.warning("Limit zapytań CEPiK przekroczony — oczekiwanie 3.5s...")
                    time.sleep(3.5)
                    self.init_session()
                    v_resp = self.session.post(v_url, json=payload, headers=self.headers, timeout=20)

                self.last_status = v_resp.status_code
                if v_resp.status_code != 200:
                    logger.warning(f"Błąd vehicle-data ({v_resp.status_code}) dla {norm_plate}/{norm_vin}: {v_resp.text[:160]}")
                    return None

                try:
                    v_json = v_resp.json()
                except Exception:
                    if attempt == 0:
                        self.init_session()
                        time.sleep(1.0)
                        continue
                    return None

                basic_data = v_json.get("technicalData", {}).get("basicData", {})

                # 2. Fetch the timeline and odometer history
                time.sleep(0.5)
                t_url = f"{self.API_BASE}/data/timeline-data"
                t_resp = self.session.post(t_url, json=payload, headers=self.headers, timeout=20)
                try:
                    t_json = t_resp.json() if t_resp.status_code == 200 else {}
                except Exception:
                    t_json = {}
                timeline_data = t_json.get("timelineData", {})

                return self._parse_cepik_response(norm_vin, norm_plate, norm_date, basic_data, timeline_data)

            except Exception as e:
                if attempt == 0:
                    self.init_session()
                    time.sleep(1.0)
                    continue
                logger.error(f"Wyjątek podczas odpytywania CEPiK dla {vin}: {e}")
                return None
        return None

    def _parse_cepik_response(
        self, vin: str, plate: str, first_reg_date: str, basic: Dict[str, Any], timeline: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Parse and structure the data from both CEPiK endpoints."""
        # OC insurance policy
        has_oc = basic.get("hasCurrentOCPolicy", timeline.get("validOcInsurance", False))
        oc_expiry = timeline.get("insuranceExpiryDate")

        # Technical inspection
        tech_status = basic.get("technicalInspectionStatus") or timeline.get("technicalInspectionStatus") or "brak"

        # Theft
        is_stolen = 1 if (basic.get("vehicleLost") or timeline.get("vehicleLost")) else 0

        # Owners
        total_owners = timeline.get("totalOwners") or 1

        # Odometer readings from the event history
        odometer_history = []
        raw_events = timeline.get("events", [])
        clean_events = []

        last_tech_until = None

        for ev in raw_events:
            ev_date = ev.get("eventDate")
            ev_name = ev.get("eventName") or ""
            details = ev.get("eventDetails", [])

            # Take the inspection expiry date from the title when present
            if "ważne do" in ev_name.lower():
                m_valid = re.search(r"ważne do\s+(\d{2}\.\d{2}\.\d{4})", ev_name, re.IGNORECASE)
                if m_valid:
                    last_tech_until = self.normalize_date(m_valid.group(1))

            # Look for an odometer reading in the details
            odo_km = None
            odo_src = "SKP" if "badanie techniczne" in ev_name.lower() else "Inne"

            for d in details:
                # CEPiK sends null for some fields: a missing name or value is an empty one
                d_name = d.get("name") or ""
                d_val = str(d.get("value") or "")
                if "policja" in d_val.lower():
                    odo_src = "Policja"
                if "drogomierza" in d_name.lower() or "drogomierza" in d_val.lower():
                    m_km = re.search(r"(\d[\d\s]*)\s*km", d_val)
                    if m_km:
                        try:
                            odo_km = int(re.sub(r"\s+", "", m_km.group(1)))
                        except ValueError:
                            pass

            if odo_km and odo_km > 0:
                odometer_history.append({
                    "date": ev_date,
                    "km": odo_km,
                    "source": odo_src,
                    "event": ev_name
                })

            clean_events.append({
                "date": ev_date,
                "name": ev_name,
                "type": ev.get("eventType"),
                "details": details
            })

        # Sort the odometer history chronologically
        odometer_history.sort(key=lambda x: x["date"] or "")

        last_odometer_km = None
        last_odometer_date = None
        if odometer_history:
            latest = odometer_history[-1]
            last_odometer_km = latest["km"]
            last_odometer_date = latest["date"]
        elif timeline.get("odometerReadings"):
            first_reading = timeline["odometerReadings"][0]
            last_odometer_km = first_reading.get("value")

        return {
            "vin": vin,
            "registration_plate": plate,
            "first_registration_date": first_reg_date,
            "identifying_feature": basic.get("identifyingFeature"),
            "year_of_manufacture": basic.get("yearOfManufacture"),
            "make": basic.get("make"),
            "model": basic.get("model"),
            "type": basic.get("type"),
            "subtype": basic.get("subtype"),
            "registration_status": basic.get("registrationStatus", "Zarejestrowany"),
            "tech_inspection_status": str(tech_status).capitalize(),
            "tech_inspection_until": last_tech_until,
            "has_current_oc": 1 if has_oc else 0,
            "insurance_expiry_date": oc_expiry,
            "is_stolen": is_stolen,
            "total_owners": total_owners,
            "last_odometer_km": last_odometer_km,
            "last_odometer_date": last_odometer_date,
            "odometer_history_json": json.dumps(odometer_history, ensure_ascii=False),
            "events_json": json.dumps(clean_events, ensure_ascii=False),
        }


def record_cepik_failure(conn, client, vin: str, plate: str) -> str:
    """Log a failed lookup. When CEPiK genuinely does not know the VIN + plate (404), send the
    plate back to /plates for a human check, unless the car already has a report (fetched again
    after a newer ad, cars_to_check): CEPiK confirmed that plate once, so the plate and the old
    report stay ('kept'). Other failures (timeouts, 5xx) are logged as 'error' and simply
    retried on the next run."""
    from webapp.services.plates import requeue_for_plate_check, normalize_plate
    if getattr(client, "last_status", None) == 404 and conn.execute(
            "SELECT 1 FROM cepik_reports WHERE vin = ?", (vin,)).fetchone():
        conn.execute("INSERT OR REPLACE INTO cepik_sync_log (vin, status, message, attempted_at) "
                     "VALUES (?, 'not_found', ?, datetime('now'))",
                     (vin, f"Ponowne pobranie: CEPiK nie zna tablicy {normalize_plate(plate)}, zostaje poprzedni raport"))
        conn.commit()
        return "kept"
    if getattr(client, "last_status", None) == 404:
        conn.execute("INSERT OR REPLACE INTO cepik_sync_log (vin, status, message, attempted_at) "
                     "VALUES (?, 'not_found', ?, datetime('now'))",
                     (vin, f"Pojazd nie odnaleziony w CEPiK (tablica {normalize_plate(plate)})"))
        # The /plates checks then skip this pair (webapp.services.plates.plate_check_plan)
        conn.execute("""INSERT OR IGNORE INTO cepik_plate_checks (vin, plate, first_registration_date, found)
                        SELECT vin, ?, first_registration_date, 0 FROM vehicles
                        WHERE vin = ? AND COALESCE(first_registration_date, '') <> ''""", (normalize_plate(plate), vin))
        conn.commit()
        return requeue_for_plate_check(conn, vin, plate)
    conn.execute("INSERT OR REPLACE INTO cepik_sync_log (vin, status, message, attempted_at) "
                 "VALUES (?, 'error', 'Blad zapytania do CEPiK', datetime('now'))", (vin,))
    conn.commit()
    return "error"


# Minimum difference (SKP vs listing) at which the odometer counts as rolled back
ROLLBACK_MIN_DIFF_KM = 40000


def detect_rollback(conn, vin: str, last_cepik_km: Optional[int]):
    """Compare the last SKP reading with the mileage from the listings.

    Returns (odometer_rollback, rollback_diff_km, listing_mileage).
    """
    listing_obs = conn.execute("""
        SELECT MIN(mileage_km) as min_mileage, MAX(mileage_km) as max_mileage
        FROM listing_observations
        WHERE vin = ? AND mileage_km > 0
    """, (vin,)).fetchone()

    listing_mileage = None
    if listing_obs:
        try:
            listing_mileage = listing_obs["max_mileage"]
        except (TypeError, IndexError):
            listing_mileage = listing_obs[1] if len(listing_obs) > 1 else None

    if not listing_mileage:
        pending_obs = conn.execute("SELECT mileage_km FROM pending_listings WHERE vin = ? AND mileage_km > 0 LIMIT 1", (vin,)).fetchone()
        if pending_obs:
            try:
                listing_mileage = pending_obs["mileage_km"]
            except (TypeError, IndexError):
                listing_mileage = pending_obs[0] if len(pending_obs) > 0 else None

    if last_cepik_km and listing_mileage:
        # The SKP inspection recorded MORE than the seller states in the listing (by at least ROLLBACK_MIN_DIFF_KM)
        diff = last_cepik_km - listing_mileage
        if diff >= ROLLBACK_MIN_DIFF_KM:
            return 1, diff, listing_mileage
    return 0, 0, listing_mileage


def major_damage(events_json) -> int:
    """1 when the report's events tell of a damage (validation.is_cepik_damage_event)."""
    from validation import is_cepik_damage_event
    try:
        events = json.loads(events_json or "[]")
    except (TypeError, ValueError):
        return 0
    return int(any(is_cepik_damage_event(e) for e in events))


def save_cepik_report(report: Dict[str, Any], conn) -> bool:
    """Save a CEPiK report to the DB and check for an odometer rollback."""
    vin = report["vin"]
    last_cepik_km = report.get("last_odometer_km")

    # First an ad's mileage typed in thousands, which would look like a rolled-back odometer
    from webapp.services.listings import correct_mileage, mileage_corrections
    correct_mileage(conn, mileage_corrections(conn, vin, last_cepik_km))

    odometer_rollback, rollback_diff_km, listing_mileage = detect_rollback(conn, vin, last_cepik_km)
    if odometer_rollback:
        print(f"  🚨 WYKRYTO COFNIĘTY LICZNIK dla {vin}!")
        print(f"     Ostatni odczyt SKP: {last_cepik_km:,} km vs Ogłoszenie: {listing_mileage:,} km (różnica: -{rollback_diff_km:,} km)")

        # Add a warning tag to the tags table
        try:
            conn.execute("""
                INSERT OR REPLACE INTO tags (vin, tag, source_method)
                VALUES (?, ?, 'cepik')
            """, (vin, f"Cofnięty licznik (SKP: {last_cepik_km} km / Ad: {listing_mileage} km)"))
        except Exception:
            pass

    conn.execute("""
        INSERT OR REPLACE INTO cepik_reports (
            vin, registration_plate, first_registration_date,
            make, model, type, subtype, registration_status,
            tech_inspection_status, tech_inspection_until,
            has_current_oc, insurance_expiry_date,
            is_stolen, total_owners,
            last_odometer_km, last_odometer_date,
            odometer_history_json, events_json,
            odometer_rollback, rollback_diff_km, major_damage, fetched_at
        ) VALUES (
            ?, ?, ?,
            ?, ?, ?, ?, ?,
            ?, ?,
            ?, ?,
            ?, ?,
            ?, ?,
            ?, ?,
            ?, ?, ?, datetime('now')
        )
    """, (
        report["vin"], report["registration_plate"], report["first_registration_date"],
        report["make"], report["model"], report["type"], report["subtype"], report["registration_status"],
        report["tech_inspection_status"], report["tech_inspection_until"],
        report["has_current_oc"], report["insurance_expiry_date"],
        report["is_stolen"], report["total_owners"],
        report["last_odometer_km"], report["last_odometer_date"],
        report["odometer_history_json"], report["events_json"],
        odometer_rollback, rollback_diff_km, major_damage(report["events_json"])
    ))

    from webapp.services.plates import settle_vin_status
    settle_vin_status(conn, vin)    # a CEPiK report backs the VIN up

    # Tag a valid OC and SKP when there are no issues
    if report["has_current_oc"] and (report["tech_inspection_status"] or "").lower() == "aktualne" and not odometer_rollback and not report["is_stolen"]:
        try:
            conn.execute("INSERT OR IGNORE INTO tags (vin, tag, source_method) VALUES (?, 'CEPiK: Ważne OC i SKP', 'cepik')", (vin,))
        except Exception:
            pass

    conn.commit()
    return True


def ensure_sync_log(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS cepik_sync_log (
            vin TEXT PRIMARY KEY,
            status TEXT,
            message TEXT,
            attempted_at TEXT DEFAULT (datetime('now'))
        )
    """)
    conn.commit()


def cars_to_check(conn, limit: int, retry_failed: bool = False):
    """Cars with a VIN, plate and first registration date and no CEPiK report yet (rows of vin,
    registration_plate, first_registration_date, make, model). Cars CEPiK did not know
    ('not_found') are left out unless retry_failed; cars whose lookup failed are included, after
    the ones never tried and oldest attempt first, so a car that keeps failing does not block the rest.
    Then, while the limit allows, cars whose report is older than their newest ad (vehicles.last_ad_at):
    a new owner, a crash or an inspection since shows only in a new report. The report's own first
    registration date is asked (the one CEPiK confirmed), with the car's plate (a newer ad may show a
    new one). One try per new ad: a failed request (not a 404) is tried again."""
    log_filter = "" if retry_failed else "AND (l.vin IS NULL OR l.status != 'not_found')"
    # Cars with complete data that have not been checked yet
    rows = conn.execute(f"""
        SELECT DISTINCT 
            v.vin, 
            v.registration_plate, 
            COALESCE(v.first_registration_date, p.first_registration_date) as first_registration_date, 
            v.make, 
            v.model
        FROM vehicles v
        LEFT JOIN pending_listings p ON p.vin = v.vin
        LEFT JOIN cepik_reports c ON c.vin = v.vin
        LEFT JOIN cepik_sync_log l ON l.vin = v.vin
        WHERE v.vin IS NOT NULL
          AND v.vin != ''
          AND v.vin NOT LIKE 'PLH%'
          AND v.vin NOT LIKE 'UNVERIFIED%'
          AND v.registration_plate IS NOT NULL
          AND v.registration_plate != ''
          AND COALESCE(v.first_registration_date, p.first_registration_date) IS NOT NULL
          AND COALESCE(v.first_registration_date, p.first_registration_date) != ''
          AND c.vin IS NULL
          {log_filter}
        ORDER BY l.attempted_at IS NOT NULL, l.attempted_at, v.vin
        LIMIT ?
    """, (limit,)).fetchall()

    # If none in vehicles, also check pending_listings
    if not rows:
        rows = conn.execute(f"""
            SELECT DISTINCT p.vin, p.registration_plate, p.first_registration_date, p.make, p.model
            FROM pending_listings p
            LEFT JOIN cepik_reports c ON c.vin = p.vin
            LEFT JOIN cepik_sync_log l ON l.vin = p.vin
            WHERE p.vin IS NOT NULL
              AND p.vin != ''
              AND p.vin NOT LIKE 'PLH%'
              AND p.registration_plate IS NOT NULL
              AND p.registration_plate != ''
              AND p.first_registration_date IS NOT NULL
              AND p.first_registration_date != ''
              AND c.vin IS NULL
              {log_filter}
            ORDER BY p.id DESC
            LIMIT ?
        """, (limit,)).fetchall()

    if len(rows) < limit:
        rows = list(rows) + conn.execute("""
            SELECT v.vin, COALESCE(NULLIF(v.registration_plate, ''), r.registration_plate) AS registration_plate,
                   r.first_registration_date, v.make, v.model
            FROM cepik_reports r
            JOIN vehicles v ON v.vin = r.vin
            LEFT JOIN cepik_sync_log l ON l.vin = r.vin
            WHERE r.fetched_at < v.last_ad_at
              AND COALESCE(NULLIF(v.registration_plate, ''), r.registration_plate, '') <> ''
              AND COALESCE(r.first_registration_date, '') <> ''
              AND (l.vin IS NULL OR l.attempted_at < v.last_ad_at OR l.status = 'error')
            ORDER BY l.status = 'error', v.last_ad_at DESC
            LIMIT ?
        """, (limit - len(rows),)).fetchall()
    return rows


def run_cepik_sync(limit: int = 50, single_vin: Optional[str] = None, retry_failed: bool = False,
                   model_id: Optional[str] = None, refresh: bool = False):
    """Main CEPiK report sync.

    model_id — id from webapp.model_catalog (e.g. 'x3_m40i_g01'): only cars of that generation.
    refresh  — also fetch again cars that already have a report.
    """
    conn = db.get_db()
    client = CepikClient()

    ensure_sync_log(conn)

    if single_vin:
        rows = conn.execute("""
            SELECT vin, registration_plate, first_registration_date, make, model
            FROM pending_listings
            WHERE vin = ? AND registration_plate IS NOT NULL AND first_registration_date IS NOT NULL
            LIMIT 1
        """, (single_vin,)).fetchall()
        if not rows:
            rows = conn.execute("""
                SELECT v.vin, v.registration_plate, p.first_registration_date, v.make, v.model
                FROM vehicles v
                LEFT JOIN pending_listings p ON p.vin = v.vin
                WHERE v.vin = ? AND v.registration_plate IS NOT NULL AND p.first_registration_date IS NOT NULL
                LIMIT 1
            """, (single_vin,)).fetchall()
    elif model_id:
        from webapp.model_catalog import get_model
        model = get_model(model_id)
        if not model:
            raise SystemExit(f"Nieznany model: {model_id}")
        log_filter = "" if (retry_failed or refresh) else "AND (l.vin IS NULL OR l.status != 'not_found')"
        report_filter = "" if refresh else "AND c.vin IS NULL"
        # Plate/date from vehicles, or from the newest listing when missing there
        rows = conn.execute(f"""
            SELECT * FROM (
                SELECT v.vin, v.make, v.model,
                       COALESCE(NULLIF(v.registration_plate, ''),
                                (SELECT p.registration_plate FROM pending_listings p
                                 WHERE p.vin = v.vin AND p.registration_plate != ''
                                 ORDER BY p.id DESC LIMIT 1)) AS registration_plate,
                       COALESCE(NULLIF(v.first_registration_date, ''),
                                (SELECT p.first_registration_date FROM pending_listings p
                                 WHERE p.vin = v.vin AND p.first_registration_date != ''
                                 ORDER BY p.id DESC LIMIT 1)) AS first_registration_date
                FROM vehicles v
                LEFT JOIN cepik_reports c ON c.vin = v.vin
                LEFT JOIN cepik_sync_log l ON l.vin = v.vin
                WHERE ({model['where']})
                  AND v.vin NOT LIKE 'UNVERIFIED-%'
                  AND v.vin NOT LIKE 'PLH%'
                  {report_filter}
                  {log_filter}
            )
            WHERE registration_plate IS NOT NULL AND first_registration_date IS NOT NULL
            ORDER BY vin
            LIMIT ?
        """, (limit,)).fetchall()
    else:
        rows = cars_to_check(conn, limit, retry_failed)

    print(f"\n=== CEPiK Sync: Znaleziono {len(rows)} aut do weryfikacji w rejestrze państwowym ===")

    success_count = 0
    for idx, r in enumerate(rows, 1):
        vin = r["vin"]
        plate = r["registration_plate"]
        date_str = r["first_registration_date"]
        make = r["make"] or "Samochód"
        model = r["model"] or ""

        print(f"\n[{idx}/{len(rows)}] Sprawdzam: {make} {model} | Tablica: {plate} | Data: {date_str} (VIN: {vin})")

        data = client.fetch_vehicle_data(vin, plate, date_str)
        if data:
            save_cepik_report(data, conn)
            try:
                conn.execute("INSERT OR REPLACE INTO cepik_sync_log (vin, status, message, attempted_at) VALUES (?, 'success', 'OK', datetime('now'))", (vin,))
                conn.commit()
            except Exception:
                pass
            success_count += 1
            oc_txt = "✓ Aktualna" if data["has_current_oc"] else "✗ Brak"
            skp_txt = data["tech_inspection_status"]
            odo_txt = f"{data['last_odometer_km']:,} km" if data['last_odometer_km'] else "Brak danych"
            print(f"  ✓ Zapisano dane CEPiK! OC: {oc_txt} | Badanie SKP: {skp_txt} | Ostatni licznik: {odo_txt} | Właściciele: {data['total_owners']}")
        else:
            try:
                outcome = record_cepik_failure(conn, client, vin, plate)
            except Exception:
                outcome = "error"
            if outcome in ("reverted", "queued"):
                print("  ⚠️ CEPiK nie zna tej pary VIN + tablica - tablica wraca do weryfikacji na /plates.")
            elif outcome == "kept":
                print("  ⚠️ CEPiK nie zna już tej pary VIN + tablica - zostaje poprzedni raport.")
            else:
                print("  ⚠️ Nie udało się pobrać raportu z CEPiK (sprawdź poprawność tablicy lub daty rejestracji).")

        time.sleep(2.0)

    print(f"\n=== Zakończono synchronizację CEPiK! Pomyślnie zapisano: {success_count}/{len(rows)} raportów. ===")
    conn.close()


def is_same_car(report: Dict[str, Any], vin: str, make: Optional[str], year: Optional[int]) -> bool:
    """CEPiK must return this exact VIN, and its make and year must fit the car we hold."""
    if (report.get("identifying_feature") or "").strip().upper() != vin.strip().upper():
        return False
    norm = lambda s: re.sub(r"[^a-z0-9]", "", (s or "").lower())
    theirs, ours = norm(report.get("make")), norm(make)
    # Alpina cars can be registered as BMW
    if {theirs, ours} == {"bmw", "alpina"}:
        theirs = ours
    if theirs and ours and theirs not in ours and ours not in theirs:
        return False
    their_year = report.get("year_of_manufacture")
    return not (their_year and year and abs(int(their_year) - int(year)) > 1)


def record_plate_check(conn, check: dict, report, http_status) -> str:
    """Store CEPiK's answer to one lookup of plate_check_tasks ({card_id, vin, plate,
    first_registration_date}). A report for this same car approves the card with that plate, saves
    the report and, when the answer came for another of the car's dates, takes that date. A 404 (or
    another car) is remembered, so the pair is not asked again; other failures are retried later.
    Returns "confirmed", "not_found", "other_car", "error" or "gone" (the card was reviewed meanwhile)."""
    from webapp.services.plates import approve_plate
    vin, plate, date_str = check["vin"], check["plate"], check["first_registration_date"]
    card = conn.execute("""
        SELECT q.id, q.listing_id, q.status, v.make, v.year FROM plate_review_queue q JOIN vehicles v ON v.vin = q.vin
        WHERE q.id = ? AND q.vin = ?
    """, (check["card_id"], vin)).fetchone()
    if not card or card["status"] != "pending":
        return "gone"
    outcome = "confirmed" if report else "not_found"
    if report and not is_same_car(report, vin, card["make"], card["year"]):
        print(f"  ⚠️ {vin} / {plate}: CEPiK zwrócił inne auto ({report.get('make')}, {report.get('year_of_manufacture')}), bez zatwierdzenia")
        report, outcome = None, "other_car"
    elif not report and http_status != 404:
        return "error"
    conn.execute("""INSERT OR REPLACE INTO cepik_plate_checks (vin, plate, first_registration_date, found)
                    VALUES (?, ?, ?, ?)""", (vin, plate, date_str, 1 if report else 0))
    if report:
        save_cepik_report(report, conn)
        approve_plate(conn, card["id"], vin, card["listing_id"], plate, tag="cepik confirmed")
        conn.execute("UPDATE vehicles SET first_registration_date = ?, updated_at = datetime('now') "
                     "WHERE vin = ? AND COALESCE(first_registration_date, '') <> ?", (date_str, vin, date_str))
        conn.execute("""INSERT OR REPLACE INTO cepik_sync_log (vin, status, message, attempted_at)
                        VALUES (?, 'success', 'Tablica potwierdzona przez CEPiK', datetime('now'))""", (vin,))
        print(f"  ✓ {vin}: {plate} / {date_str} potwierdzone przez CEPiK")
    conn.commit()
    return outcome


def confirm_queue_with_cepik(limit: int = 0) -> Dict[str, int]:
    """Ask CEPiK about the pending /plates cards and approve the plates it confirms, without a human.

    Each card's plates are the Polish plate rules' readings of the photo and of the ad
    (webapp/services/plate_rules.py), each tried with the car's first registration date and the
    other dates its ads give, likeliest pair first (webapp.services.plates.plate_check_tasks). The
    nightly VPS job does the same through the app's API (scripts/maintenance/cepik_remote.py)."""
    from webapp.services.plates import plate_check_plan, plate_check_tasks

    conn = db.get_db()
    plan = plate_check_plan(conn)
    tasks = plate_check_tasks(conn, limit or 10 ** 6)
    client = CepikClient()
    stats = {"cards": len(plan), "no_date": sum(not card["dates"] for card in plan.values()), "lookups": 0,
             "confirmed": 0, "not_same_car": 0, "errors": 0}
    for check in tasks:
        if conn.execute("SELECT status FROM plate_review_queue WHERE id = ?", (check["card_id"],)).fetchone()["status"] != "pending":
            continue  # confirmed by an earlier pair
        stats["lookups"] += 1
        report = client.fetch_vehicle_data(check["vin"], check["plate"], check["first_registration_date"])
        outcome = record_plate_check(conn, check, report, client.last_status)
        stats["confirmed"] += outcome == "confirmed"
        stats["not_same_car"] += outcome == "other_car"
        stats["errors"] += outcome == "error"
        time.sleep(2.0)
    conn.close()
    print(f"=== CEPiK przed przeglądem: {stats} ===")
    return stats


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Synchronizacja danych pojazdów z państwowym rejestrem CEPiK")
    parser.add_argument("--limit", type=int, default=50, help="Liczba pojazdów do sprawdzenia")
    parser.add_argument("--vin", type=str, default=None, help="Sprawdź pojedynczy numer VIN")
    parser.add_argument("--retry-failed", action="store_true", help="Ponów próbę dla wcześniej nieodnalezionych w CEPiK")
    parser.add_argument("--model", type=str, default=None, help="Tylko auta danej generacji (id z webapp/model_catalog.py, np. x3_m40i_g01)")
    parser.add_argument("--refresh", action="store_true", help="Pobierz ponownie także auta z istniejącym raportem")
    parser.add_argument("--confirm-queue", action="store_true", help="Sprawdź w CEPiK numery z kolejki /plates i zatwierdź potwierdzone")
    args = parser.parse_args()

    if args.confirm_queue:
        confirm_queue_with_cepik(limit=args.limit if args.limit != 50 else 0)
        raise SystemExit(0)

    run_cepik_sync(limit=args.limit, single_vin=args.vin, retry_failed=args.retry_failed,
                   model_id=args.model, refresh=args.refresh)
