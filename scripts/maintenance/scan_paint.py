"""Read the body paint of cars with an unusual colour from their photos (Gemini vision).

Sellers' colour fields are noisy: "fioletowy" on a graphite M2, "pomarańczowy" on a red M3. This
sends the photo of each candidate car (our own copy in R2, never the portal's) to Gemini together
with the ad's colour and any paint name its text gives, and gets back the colour, its shade, the
finish (metallic, pearl, matte), the factory paint name and whether it is a foil wrap.

Candidates: cars with an active ad whose colour is not one of the everyday ones (black, white,
grey, silver, blue, red, navy) and whose paint has not been read yet.

The free API tier allows about 20 requests per model per day, so each request carries BATCH cars
and, when a model's daily quota runs out, the next model in MODELS takes over. Answers are kept in
RESULTS (one JSON line per car, git-ignored) before anything is saved, so a run stopped by the
quota picks up where it ended, and no answer is paid for twice.

Usage: python scripts/maintenance/scan_paint.py [--db PATH] [--limit N] [--save]

  (no flag)  read the paint of the candidates not in RESULTS yet, save nothing
  --db PATH  read the candidates from this SQLite file (a local copy) instead of DB_BACKEND
  --limit N  at most N cars
  --save     write RESULTS into vehicles (the backend selected by DB_BACKEND; d1 = production)

Needs GEMINI_API_KEY and the R2 settings in .env.
"""
import argparse
import base64
import json
import os
import re
import sys
import time
from datetime import UTC, datetime

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
from dotenv import load_dotenv

load_dotenv(os.path.join(ROOT, ".env"))
import db
from webapp.services.r2 import presigned_url

RESULTS = os.path.join(ROOT, "paint_scan.jsonl")
API = "https://generativelanguage.googleapis.com/v1beta/models/{}:generateContent"
# Flash models in the order they are tried; each has its own daily free quota.
MODELS = ["gemini-3-flash-preview", "gemini-3.8-flash", "gemini-3.7-flash", "gemini-3.6-flash",
          "gemini-3.5-flash", "gemini-flash-latest", "gemini-3.1-flash-lite", "gemini-3.5-flash-lite",
          "gemini-flash-lite-latest", "gemini-2.5-flash-lite"]
BATCH = 6
COLORS = ["czarny", "biały", "szary", "srebrny", "niebieski", "granatowy", "błękitny", "zielony", "czerwony",
          "bordowy", "pomarańczowy", "żółty", "złoty", "brązowy", "beżowy", "fioletowy", "różowy", "inny"]
FINISHES = ["metalik", "perła", "mat", "solid", "nie_wiem"]
EVERYDAY = ("czarny", "biały", "szary", "srebrny", "niebieski", "czerwony", "granatowy")
PAINT_WORDS = re.compile(r"[^.\n]{0,60}\b(lakier\w*|kolor\w*|paint|individual|manufaktur|designo|exclusive)\b[^.\n]{0,80}",
                         re.IGNORECASE)

CANDIDATES_SQL = """
SELECT p.vin, v.car_id, v.make, v.model, v.year, COALESCE(p.local_photo, v.photo) AS photo,
       COALESCE(NULLIF(p.color_ext, ''), v.color_ext, '') AS color, p.raw_title, p.raw_description
FROM pending_listings p JOIN vehicles v ON v.vin = p.vin
WHERE p.status = 'approved' AND p.is_listing_active = 1 AND p.import_offer = 0
  AND COALESCE(p.local_photo, v.photo) IS NOT NULL {unchecked}
ORDER BY p.scraped_at DESC
"""

PROMPT = """You get photos of cars from used-car ads, each one after a line "CAR <id>: make model year, the
ad's colour, the ad's words about the paint". For each car describe the body paint as the photo shows
it. The ad's words are hints only (sellers often pick a wrong colour); the photo decides the colour,
the ad may name the factory paint. Answer a JSON list, one object per car:
{"id": the id, "color": the main body colour in Polish, one of: COLORS;
 "shade": a short Polish description of the exact shade (e.g. "ciemny brąz z miedzianym połyskiem");
 "finish": one of FINISHES;
 "paint_name": the factory paint name if the ad gives it or you can tell it for this make, else null;
 "wrap": true if it looks like a foil wrap rather than paint;
 "photo_ok": false if the photo does not show the car's body clearly (interior, night, a detail);
 "confidence": 0-1}""".replace("COLORS", ", ".join(COLORS)).replace("FINISHES", ", ".join(FINISHES))


class QuotaExhausted(Exception):
    pass


def paint_words(title, description):
    """The ad's sentences about its paint or colour, shortened (the model only needs the name)."""
    found = [m.group(0).strip() for m in PAINT_WORDS.finditer(f"{title or ''}. {description or ''}")]
    return " | ".join(dict.fromkeys(found))[:300]


def candidates(conn, done):
    has_paint = "paint_checked_at" in {r[1] for r in conn.execute("PRAGMA table_info(vehicles)").fetchall()}
    sql = CANDIDATES_SQL.format(unchecked="AND v.paint_checked_at IS NULL" if has_paint else "")
    cars = {}
    for r in conn.execute(sql):
        if r["vin"] in done or r["vin"] in cars:
            continue
        if r["color"].strip().lower() in EVERYDAY:
            continue
        cars[r["vin"]] = dict(r)
    return list(cars.values())


def ask(model, batch):
    parts = [{"text": PROMPT}]
    for i, c in enumerate(batch, 1):
        img = requests.get(presigned_url(c["photo"]), timeout=30)
        img.raise_for_status()
        hint = paint_words(c["raw_title"], c["raw_description"])
        parts.append({"text": f"CAR {i}: {c['make']} {c['model']} {c['year'] or ''}, the ad's colour: "
                              f"{c['color'] or 'none'}, the ad's words about the paint: {hint or 'none'}"})
        parts.append({"inline_data": {"mime_type": img.headers.get("content-type", "image/jpeg"),
                                      "data": base64.b64encode(img.content).decode()}})
    body = {"contents": [{"parts": parts}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0,
                                 "thinkingConfig": {"thinkingBudget": 512}}}
    post = lambda: requests.post(API.format(model), headers={"x-goog-api-key": os.environ["GEMINI_API_KEY"]},
                                 json=body, timeout=180)
    resp = post()
    if resp.status_code == 400 and "thinking" in resp.text.lower():   # a model without a thinking budget
        del body["generationConfig"]["thinkingConfig"]
        resp = post()
    if resp.status_code in (429, 404):      # the day's quota is used up, or the model is gone
        raise QuotaExhausted(f"{model}: {resp.status_code}")
    resp.raise_for_status()
    text = resp.json()["candidates"][0]["content"]["parts"][-1]["text"]
    answers = {str(a.get("id")): a for a in json.loads(text)}
    return [(c, answers.get(str(i))) for i, c in enumerate(batch, 1)]


def clean(answer):
    """The answer as vehicles columns, or None when the photo could not tell."""
    if not answer or not answer.get("photo_ok", True):
        return None
    color = str(answer.get("color") or "").strip().lower()
    finish = str(answer.get("finish") or "nie_wiem").strip().lower()
    try:
        confidence = round(float(answer.get("confidence") or 0), 2)
    except (TypeError, ValueError):
        confidence = 0.0
    return {"paint_color": color if color in COLORS else "inny",
            "paint_shade": (answer.get("shade") or None),
            "paint_finish": finish if finish in FINISHES else "nie_wiem",
            "paint_name": (answer.get("paint_name") or None),
            "paint_wrap": 1 if answer.get("wrap") else 0,
            "paint_confidence": confidence}


def load_results():
    if not os.path.exists(RESULTS):
        return {}
    with open(RESULTS, encoding="utf-8") as f:
        return {r["vin"]: r for r in map(json.loads, filter(str.strip, f))}


def scan(conn, limit):
    done = load_results()
    todo = candidates(conn, done)[:limit]
    print(f"{len(todo)} cars to read ({len(done)} read before)")
    models = list(MODELS)
    with open(RESULTS, "a", encoding="utf-8") as out:
        i = 0
        while i < len(todo) and models:
            batch = todo[i:i + BATCH]
            try:
                answered = ask(models[0], batch)
            except QuotaExhausted as e:
                print(f"  quota: {e}, next model")
                models.pop(0)
                continue
            except (requests.RequestException, ValueError, KeyError) as e:
                print(f"  batch {i // BATCH + 1} failed: {e}; retrying once in 20 s")
                time.sleep(20)
                try:
                    answered = ask(models[0], batch)
                except QuotaExhausted:
                    models.pop(0)
                    continue
                except (requests.RequestException, ValueError, KeyError) as e2:
                    print(f"  skipped: {e2}")
                    i += BATCH
                    continue
            now = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S")
            for car, answer in answered:
                row = {"vin": car["vin"], "car_id": car["car_id"], "ad_color": car["color"],
                       "model": models[0], "checked_at": now, "paint": clean(answer), "raw": answer}
                out.write(json.dumps(row, ensure_ascii=False) + "\n")
                p = row["paint"] or {}
                print(f"  #{car['car_id']} {car['make']} {car['model']} {car['year']}: ad {car['color'] or '-'} -> "
                      f"{p.get('paint_color', '?')} {p.get('paint_finish', '')} {p.get('paint_name') or ''} "
                      f"({p.get('paint_shade') or 'photo unclear'}, {p.get('paint_confidence', '')})")
            out.flush()
            i += BATCH
    if not models:
        print("Every model's daily quota is used up; run again tomorrow.")


def save(conn):
    rows = load_results()
    n = 0
    for r in rows.values():
        p = r["paint"] or {"paint_color": None, "paint_shade": None, "paint_finish": None, "paint_name": None,
                           "paint_wrap": None, "paint_confidence": None}
        conn.execute("""UPDATE vehicles SET paint_color = ?, paint_shade = ?, paint_finish = ?, paint_name = ?,
                        paint_wrap = ?, paint_confidence = ?, paint_checked_at = ?, paint_model = ? WHERE vin = ?""",
                     (p["paint_color"], p["paint_shade"], p["paint_finish"], p["paint_name"], p["paint_wrap"],
                      p["paint_confidence"], r["checked_at"], r["model"], r["vin"]))
        n += 1
    conn.commit()
    print(f"Saved the paint of {n} cars")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db")
    ap.add_argument("--limit", type=int, default=10 ** 6)
    ap.add_argument("--save", action="store_true")
    args = ap.parse_args()
    if args.db:
        os.environ["DB_BACKEND"] = "sqlite"
        db.DB_PATH = args.db
    conn = db.get_db()
    if args.save:
        save(conn)
    else:
        scan(conn, args.limit)


if __name__ == "__main__":
    main()
