"""/logs groups the scraper's log rows into runs (webapp/services/scraper_logs.py)."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ["DB_BACKEND"] = "sqlite"
TEST_DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_scraper_logs.db")

import db
from app import app
from webapp import _inject_notifications, invalidate_notifications
from webapp.services.scraper_logs import group_runs

_ids = iter(range(1, 1000))


def row(time, src, message, status="success", list_url="", new=0, found=0, processed=0, is_read=0):
    return {"id": next(_ids), "run_date": f"2026-12-25 {time}", "src": src, "status": status, "message": message,
            "list_url": list_url, "found_count": found, "new_count": new, "dup_count": found - new, "rej_count": 0,
            "processed_count": processed, "is_read": is_read}


class TestGroupRuns(unittest.TestCase):
    def test_overlapping_runs_of_two_sources_are_told_apart(self):
        runs = group_runs([
            row("05:15:35", "autoplac", "[VPS] Processed 'Cayman 987' successfully. (New: 0, Dup: 5)", list_url="https://a/1", found=5),
            row("05:15:42", "otomoto", "[VPS] Processed 'RS Q3 F3' successfully. (New: 1, Dup: 9)", list_url="https://o/1", found=10, new=1),
            row("05:15:50", "autoplac", "[VPS] Processed 'Cayman 981' PARTIALLY (stopped early)", status="partial",
                list_url="https://a/2", found=4),
            row("05:15:55", "otomoto", "[VPS] Scheduled run completed successfully: all 1 scrapers finished.", processed=18),
            row("06:16:01", "otomoto", "[VPS] VIN backfill: VINs: 0 of 0 revealed"),
            row("05:19:22", "autoplac", "[VPS] Scheduled run finished with 1/2 partial (Porsche Cayman 981).",
                status="partial", processed=9),
        ])
        backfill, autoplac, otomoto = runs                       # newest first
        self.assertEqual((backfill["models"], backfill["message"]), ([], "[VPS] VIN backfill: VINs: 0 of 0 revealed"))
        self.assertEqual([m["name"] for m in autoplac["models"]], ["Cayman 987", "Cayman 981"])
        self.assertEqual((autoplac["status"], autoplac["problems"], autoplac["found"], autoplac["processed"]),
                         ("partial", ["Cayman 981"], 9, 9))
        self.assertEqual((otomoto["status"], otomoto["new"], otomoto["started"], otomoto["ended"]),
                         ("success", 1, "2026-12-25 05:15:42", "2026-12-25 05:15:55"))

    def test_a_run_without_its_summary_and_a_failed_scraper(self):
        runs = group_runs([
            row("08:00:00", "olx", "[VPS] Processed 'F97' successfully. (New: 2)", list_url="https://x/1", new=2, found=3, is_read=1),
            row("08:01:00", "olx", "[VPS] Scraper 'Alpina' failed: timeout", status="error"),
        ])
        self.assertEqual(len(runs), 1)
        self.assertIsNone(runs[0]["message"])
        self.assertEqual((runs[0]["status"], runs[0]["problems"], runs[0]["unread"]), ("error", ["Alpina"], True))


class TestLogsPage(unittest.TestCase):
    def setUp(self):
        db.DB_PATH = TEST_DB_PATH
        if os.path.exists(TEST_DB_PATH):
            os.remove(TEST_DB_PATH)
        db.init_db()
        app.config["TESTING"] = True
        self.client = app.test_client()
        patcher = mock.patch.dict(os.environ)
        patcher.start()
        os.environ.pop("ADMIN_PASSWORD", None)
        self.addCleanup(patcher.stop)
        conn = db.get_db()
        conn.executemany("INSERT INTO scraper_logs (run_date, status, message, source, list_url, found_count, new_count) "
                         "VALUES (?, ?, ?, ?, ?, ?, ?)", [
                             ("2026-12-25 05:15:00", "success", "[VPS] Processed 'TT RS' successfully. (New: 1)", "otomoto",
                              "https://o/tt", 5, 1),
                             ("2026-12-25 05:16:00", "partial", "[VPS] Processed 'R8 V8' PARTIALLY (stopped early)", "otomoto",
                              "https://o/r8", 2, 0),
                             ("2026-12-25 05:17:00", "partial", "[VPS] Scheduled run finished with 1/2 partial (Audi R8).",
                              "otomoto", "", 0, 0),
                         ])
        conn.commit()
        conn.close()
        invalidate_notifications()

    def tearDown(self):
        invalidate_notifications()
        for suffix in ("", "-shm", "-wal"):
            if os.path.exists(TEST_DB_PATH + suffix):
                os.remove(TEST_DB_PATH + suffix)

    def test_one_row_per_run_with_its_models_inside(self):
        html = self.client.get("/logs").get_data(as_text=True)
        self.assertEqual(html.count("<details>"), 1)
        self.assertIn("2 modele", html)
        self.assertIn('<span class="text-danger">R8 V8</span>', html)       # the model that went wrong
        self.assertIn('href="https://o/tt"', html)
        self.assertIn("05:15–05:17", html)

    def test_the_bell_counts_only_unread_problems(self):
        with app.test_request_context():
            self.assertEqual(_inject_notifications()["unread_notifications_count"], 2)   # the two partial rows
        self.client.get("/logs")                                                   # marks them read
        with app.test_request_context():
            self.assertEqual(_inject_notifications()["unread_notifications_count"], 0)


if __name__ == "__main__":
    unittest.main()
