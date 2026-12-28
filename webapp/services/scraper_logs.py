"""The /logs page shows one entry per scraper run instead of one per log row.

A scheduled run of one source logs a row per model it scraped, then a summary row ("Scheduled run
completed successfully: …" or "… finished with 1/4 partial …"). Runs of different sources overlap
in time, so the rows are grouped per source: a summary row closes the run made of that source's
model rows since its previous summary. Rows that belong to no run (the VIN backfill, a scraper that
did not start) stay entries of their own.
"""
import re

# The status a run shows is the worst of its rows: error, partial, anything else, success
_SEVERITY = {"error": 0, "partial": 1, "success": 3}
_MODEL = re.compile(r"'([^']+)'")


def _is_summary(row):
    return "Scheduled run" in (row["message"] or "")


def _is_model_row(row):
    """A row about one model: it has the list URL, or names the scraper that failed ("Scraper 'X' failed")."""
    return bool(row["list_url"]) or (row["message"] or "").startswith(("[VPS] Scraper '", "Scraper '"))


def _model_name(row):
    match = _MODEL.search(row["message"] or "")
    return match.group(1) if match else (row["message"] or "")


def _worst(statuses):
    return min(statuses, key=lambda s: _SEVERITY.get(s, 2))


def _entry(summary, items):
    rows = items + ([summary] if summary else [])
    models = [{"name": _model_name(r), "status": r["status"], "run_date": r["run_date"], "found": r["found_count"] or 0,
               "new": r["new_count"] or 0, "dup": r["dup_count"] or 0, "rej": r["rej_count"] or 0,
               "processed": r["processed_count"] or 0, "list_url": r["list_url"], "message": r["message"]}
              for r in sorted(items, key=lambda r: r["run_date"])]
    return {
        "started": min(r["run_date"] for r in rows),
        "ended": max(r["run_date"] for r in rows),
        "src": rows[-1]["src"],
        "status": _worst([r["status"] for r in rows]),
        "message": summary["message"] if summary else None,
        "unread": any(r["is_read"] == 0 for r in rows),
        "models": models,
        "problems": [m["name"] for m in models if m["status"] != "success"],
        "new": sum(m["new"] for m in models),
        "found": sum(m["found"] for m in models),
        "dup": sum(m["dup"] for m in models),
        "rej": sum(m["rej"] for m in models),
        "processed": summary["processed_count"] if summary and summary["processed_count"] else sum(m["processed"] for m in models),
    }


def group_runs(rows):
    """Log rows (each with src, the source the page resolved) → entries, newest first. An entry is a
    run (its summary and model rows: models, totals, the worst status, problems = the models that did
    not succeed) or a single row that belongs to no run (models empty). Model rows still waiting for
    their summary (a run in progress, or one that died) form a run without a summary."""
    entries, open_runs = [], {}
    for row in sorted(rows, key=lambda r: (r["run_date"], r["id"])):
        src = row["src"] or ""
        if _is_summary(row):
            entries.append(_entry(row, open_runs.pop(src, [])))
        elif _is_model_row(row):
            open_runs.setdefault(src, []).append(row)
        else:
            entries.append(_entry(row, []))
    entries += [_entry(None, items) for items in open_runs.values()]
    return sorted(entries, key=lambda e: e["ended"], reverse=True)
