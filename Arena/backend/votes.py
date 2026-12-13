"""Upvotes on goals, directions and papers.

A signed-in person can upvote an entry once, and take the vote back. The count is shown
on the Arena and orders its list; it is not written to PhyslibFrontier, so writers and
reviewers never read it.
"""

from __future__ import annotations

import sqlite3
import time
from contextlib import closing
from pathlib import Path

KINDS = ("goal", "direction", "paper")

SCHEMA = """
CREATE TABLE IF NOT EXISTS votes (
    item TEXT NOT NULL,
    voter TEXT NOT NULL,
    created_at REAL NOT NULL,
    PRIMARY KEY (item, voter)
);
"""


class Votes:
    def __init__(self, database: Path, clock=time.time):
        self.database = database
        self.clock = clock
        with closing(self._connect()) as conn, conn:
            conn.executescript(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.database, timeout=10)

    def set(self, item: str, voter: str, on: bool) -> int:
        """Record or take back one person's upvote, and return the entry's new count."""
        with closing(self._connect()) as conn, conn:
            if on:
                conn.execute("INSERT OR IGNORE INTO votes VALUES (?, ?, ?)", (item, voter, self.clock()))
            else:
                conn.execute("DELETE FROM votes WHERE item = ? AND voter = ?", (item, voter))
            return conn.execute("SELECT COUNT(*) FROM votes WHERE item = ?", (item,)).fetchone()[0]

    def counts(self) -> dict[str, int]:
        with closing(self._connect()) as conn:
            return dict(conn.execute("SELECT item, COUNT(*) FROM votes GROUP BY item"))

    def by_voter(self, voter: str) -> list[str]:
        with closing(self._connect()) as conn:
            return [row[0] for row in conn.execute("SELECT item FROM votes WHERE voter = ? ORDER BY item", (voter,))]
