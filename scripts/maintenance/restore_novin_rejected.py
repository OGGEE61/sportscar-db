"""Put the ads rejected only for a missing or invalid VIN back in the review queue (/review).

They used to be rejected; now an ad without a real VIN becomes a car without a VIN ("Zatwierdź
wszystkie bez VIN-u" on /review). Only ads still up (is_listing_active = 1) and rejected for the VIN
alone ('Missing/Invalid VIN…') come back: a rejection with its own note (a wrong model) stands.
Nothing is approved here: the user approves them on /review.

Usage: python scripts/maintenance/restore_novin_rejected.py [--source otomoto|olx|autoplac] [--limit N] [--yes]
Dry run without --yes. Writes to the backend selected by DB_BACKEND (d1 = production).
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
from dotenv import load_dotenv
load_dotenv(os.path.join(ROOT, ".env"))
import db

WHERE = ("status = 'rejected' AND review_notes LIKE 'Missing/Invalid VIN%' "
         "AND COALESCE(is_listing_active, 0) = 1")


def main():
    source = sys.argv[sys.argv.index("--source") + 1] if "--source" in sys.argv else None
    limit = int(sys.argv[sys.argv.index("--limit") + 1]) if "--limit" in sys.argv else None
    where, params = WHERE, []
    if source:
        where += " AND source = ?"
        params.append(source)
    conn = db.get_db()
    ids = [r["id"] for r in conn.execute(f"SELECT id FROM pending_listings WHERE {where} ORDER BY scraped_at DESC",
                                         params).fetchall()][:limit]
    print(f"{len(ids)} ad(s) to put back in the review queue")
    if not ids or "--yes" not in sys.argv:
        conn.close()
        return
    for i in range(0, len(ids), 90):
        part = ids[i:i + 90]
        conn.execute(f"UPDATE pending_listings SET status = 'pending', reviewed_at = NULL, review_notes = NULL "
                     f"WHERE id IN ({','.join('?' * len(part))})", part)
    conn.commit()
    conn.close()
    print("Done: approve them on /review (\"Zatwierdź wszystkie bez VIN-u\").")


if __name__ == "__main__":
    main()
