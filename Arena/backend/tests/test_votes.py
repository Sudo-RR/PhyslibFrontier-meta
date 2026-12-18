"""Votes, comments and folders (backend/votes.py), and their names for questions.

Run from the repository root: python3 -m unittest discover -s Arena/backend/tests
"""

import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import votes  # noqa: E402


class QuestionsOnceCalledGoalsTest(unittest.TestCase):
    """Questions were once called goals, and their items were "goal/<id>": they become "question/<id>"."""

    def setUp(self):
        self.database = Path(tempfile.mkdtemp()) / "arena.sqlite3"
        with sqlite3.connect(self.database) as conn:
            conn.executescript(votes.SCHEMA)
            conn.executemany("INSERT INTO votes VALUES (?, ?, ?, ?)",
                             [("goal/q1", "alice", 1, 1.0), ("goal/q1", "bob", -1, 2.0),
                              ("question/q1", "bob", 1, 3.0), ("direction/d1", "alice", 1, 4.0)])
            conn.executemany("INSERT INTO comments VALUES (?, ?, ?, ?, ?)",
                             [("c1", "goal/q1", "alice", "Nice.", 1.0), ("c2", "paper/2104.14555", "bob", "Hm.", 2.0)])
            conn.executemany("INSERT INTO folders VALUES (?, ?)",
                             [("goal/q1", "quantum mechanics"), ("goal/q1", "relativity"),
                              ("question/q1", "relativity")])
        conn.close()

    def test_every_table_is_renamed_on_start(self):
        v = votes.Votes(self.database)
        self.assertEqual(v.scores(), {"question/q1": 2, "direction/d1": 1})   # alice +1, bob's newer +1 kept
        self.assertEqual([c["id"] for c in v.comments("question/q1")], ["c1"])
        self.assertEqual(v.comment_counts(), {"question/q1": 1, "paper/2104.14555": 1})
        self.assertEqual(v.folders(), {"question/q1": ["quantum mechanics", "relativity"]})
        with sqlite3.connect(self.database) as conn:
            for table in votes.ITEM_TABLES:
                self.assertEqual(conn.execute(f"SELECT count(*) FROM {table} WHERE item LIKE 'goal/%'").fetchone(),
                                 (0,))
        conn.close()

    def test_starting_again_changes_nothing(self):
        votes.Votes(self.database)
        before = votes.Votes(self.database).scores()
        self.assertEqual(votes.Votes(self.database).scores(), before)


if __name__ == "__main__":
    unittest.main()
