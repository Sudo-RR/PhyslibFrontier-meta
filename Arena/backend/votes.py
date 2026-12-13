"""Votes on goals, directions and papers.

A signed-in person can vote an entry up or down once, and take the vote back. The count is shown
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
    value INTEGER NOT NULL CHECK (value IN (-1, 1)),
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

    def set(self, item: str, voter: str, value: int) -> int:
        """Record one person's vote (1 up, -1 down, 0 none), and return the entry's new score."""
        with closing(self._connect()) as conn, conn:
            conn.execute("DELETE FROM votes WHERE item = ? AND voter = ?", (item, voter))
            if value:
                conn.execute("INSERT INTO votes VALUES (?, ?, ?, ?)", (item, voter, value, self.clock()))
            return conn.execute("SELECT COALESCE(SUM(value), 0) FROM votes WHERE item = ?", (item,)).fetchone()[0]

    def scores(self) -> dict[str, int]:
        with closing(self._connect()) as conn:
            return dict(conn.execute("SELECT item, SUM(value) FROM votes GROUP BY item"))

    def by_voter(self, voter: str) -> dict[str, int]:
        with closing(self._connect()) as conn:
            return dict(conn.execute("SELECT item, value FROM votes WHERE voter = ?", (voter,)))
