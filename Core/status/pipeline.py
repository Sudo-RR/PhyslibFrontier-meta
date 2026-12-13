"""Read-only Gerrit collection and pipeline statistics for Core status."""

from __future__ import annotations

import datetime as dt
import time
import urllib.parse


def fetch_changes(get, query: str, options=(), *, page_size=200, max_pages=50,
                  budget_seconds=30) -> list[dict]:
    """Follow Gerrit's _more_changes marker; never return a known partial result.

    Offset pagination is not an atomic snapshot. Duplicate change numbers can
    indicate that changes moved between pages; retry on the next refresh.
    Bound collection work to keep the status service responsive.
    """
    deadline = time.monotonic() + budget_seconds
    changes, seen = [], set()
    for _ in range(max_pages):
        if time.monotonic() >= deadline:
            raise ValueError("Gerrit pagination time budget exceeded")
        params = [("q", query), ("n", page_size), ("S", len(changes))]
        params.extend(("o", option) for option in options)
        page = get("/changes/?" + urllib.parse.urlencode(params))
        if not isinstance(page, list):
            raise ValueError("Expected a list of Gerrit changes")
        if not page and changes:
            raise ValueError("Gerrit continuation page was empty")
        for change in page:
            if not isinstance(change, dict) or not isinstance(change.get("_number"), int):
                raise ValueError("Invalid Gerrit change record")
            number = change["_number"]
            if number in seen:
                raise ValueError("Gerrit changes moved during pagination")
            seen.add(number)
            changes.append(change)
        if not page or not page[-1].get("_more_changes"):
            return changes
    raise ValueError("Gerrit pagination page limit exceeded")


def daily_activity(changes: list[dict], now: dt.datetime, days: int = 30) -> dict:
    """UTC calendar-day counts, including today (which is incomplete).

    Count a change once on creation and once on merge. Do not
    substitute last update time for missing submission time. The caller must
    collect all changes updated during the window, including closed changes.
    """
    start = now.astimezone(dt.timezone.utc).date() - dt.timedelta(days=days - 1)
    rows = {(start + dt.timedelta(days=i)).isoformat(): {"created": 0, "merged": 0}
            for i in range(days)}
    missing = {"created": 0, "merged": 0}
    for change in changes:
        fields = [("created", "created")]
        if change.get("status") == "MERGED":
            fields.append(("merged", "submitted"))
        for metric, field in fields:
            value = change.get(field)
            try:
                day = dt.date.fromisoformat(value[:10]).isoformat()
            except (TypeError, ValueError):
                missing[metric] += 1
                continue
            if day in rows:
                rows[day][metric] += 1
    return {"days": [{"date": day, **counts} for day, counts in rows.items()],
            "missing_timestamps": missing}
