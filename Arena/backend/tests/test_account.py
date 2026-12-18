"""Deleting an account: everything the Arena keeps about someone, and nothing about anyone else.

Run from the repository root: python3 -m unittest discover -s Arena/backend/tests
"""

import base64
import hashlib
import json
import sqlite3
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import github_auth  # noqa: E402
import reviewer_keys  # noqa: E402
import submissions  # noqa: E402
import votes  # noqa: E402


class DeletingAnAccount(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        (self.dir / "reviewer-keys").mkdir()
        (self.dir / "reviewer-keys" / "servers.json").write_text(json.dumps({"servers": [
            {"id": "r", "encryption_key": "P", "token_sha256": hashlib.sha256(b"t").hexdigest()}]}))
        database = self.dir / "submissions.sqlite3"
        self.submissions, self.votes = submissions.Submissions(database), votes.Votes(database)
        self.keys = reviewer_keys.ReviewerKeys(self.dir / "keys.sqlite3", self.dir)
        self.auth = github_auth.GithubAuth(self.dir / "auth.sqlite3", "client_id", "s" * 20, "https://arena.example",
                                           "/")

    def fill(self, person):
        self.votes.set("question/g", person, 1)
        self.votes.comment("question/g", person, f"a comment by {person}")
        self.submissions.submit(person, "question", f"A question from {person}", "Why?")
        self.keys.add(person, {"id": str(uuid.uuid4()), "scope": "anyone", "hint": "abcd", "daily_limit": 3,
                               "consent": True, "consent_version": reviewer_keys.CONSENT_VERSION,
                               "ciphertexts": {"r": base64.b64encode(b"\x01" + b"x" * 1200).decode()}})
        with sqlite3.connect(self.dir / "auth.sqlite3") as conn:
            for device in range(2):
                conn.execute("INSERT INTO github_sessions VALUES (?, ?, ?, ?)",
                             (f"{person}-{device}", "1", person, 2**40))

    def test_deletes_everything_of_theirs_and_nothing_of_anyone_elses(self):
        self.fill("alice")
        self.fill("bob")
        decided = self.submissions.by_author("bob")[0]
        self.submissions.decide(decided.id, "alice", "rejected", "no")   # alice is a maintainer too
        self.assertEqual(self.keys.forget("alice"), {"reviewer_keys": 1})
        self.assertEqual(self.votes.forget("alice"), {"votes": 1, "comments": 1})
        self.assertEqual(self.submissions.forget("alice"), {"submissions": 1})
        self.auth.logout_everywhere("alice")

        self.assertEqual(self.keys.mine("alice"), [])
        self.assertEqual(self.votes.by_voter("alice"), {})
        self.assertEqual([c["author"] for c in self.votes.comments("question/g")], ["bob"])
        self.assertEqual(self.submissions.by_author("alice"), [])
        with sqlite3.connect(self.dir / "auth.sqlite3") as conn:
            self.assertEqual([r[0] for r in conn.execute("SELECT login FROM github_sessions")], ["bob", "bob"])
        # bob's things are untouched, and alice's name is off the decision she made
        self.assertEqual(len(self.keys.mine("bob")), 1)
        self.assertEqual(self.votes.by_voter("bob"), {"question/g": 1})
        self.assertEqual(self.submissions.by_author("bob")[0].decided_by, submissions.FORMER)
        self.assertIsNotNone(self.keys.lease("r", "carol"))   # bob's key, open to anyone, still works

    def test_deleted_text_is_overwritten_in_the_database_file(self):
        self.fill("alice")
        self.votes.forget("alice")
        self.submissions.forget("alice")
        self.assertNotIn(b"a comment by alice", (self.dir / "submissions.sqlite3").read_bytes())
        self.assertNotIn(b"A question from alice", (self.dir / "submissions.sqlite3").read_bytes())


if __name__ == "__main__":
    unittest.main()
