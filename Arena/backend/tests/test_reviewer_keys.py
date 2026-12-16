"""Reviewer keys on the Arena (backend/reviewer_keys.py): adding, choosing one for a review, reports.

Run from the repository root: python3 -m unittest discover -s Arena/backend/tests
"""

import base64
import hashlib
import json
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import reviewer_keys as rk  # noqa: E402

TOKEN = "server-token"
CIPHERTEXT = base64.b64encode(b"\x01" + b"x" * 1200).decode()


class Clock:
    def __init__(self):
        self.now = 1_800_000_000.0

    def __call__(self):
        return self.now


class ReviewerKeysTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        (self.dir / "reviewer-keys").mkdir()
        (self.dir / "reviewer-keys" / "servers.json").write_text(json.dumps({"servers": [
            {"id": "reviewer-1", "encryption_key": "PUBLIC", "token_sha256": hashlib.sha256(TOKEN.encode()).hexdigest()}]}))
        self.clock = Clock()
        self.keys = rk.ReviewerKeys(self.dir / "keys.sqlite3", self.dir, self.clock)

    def add(self, owner="alice", scope="anyone", limit=2, **extra):
        payload = {"id": str(uuid.uuid4()), "scope": scope, "hint": "abcd", "daily_limit": limit, "consent": True,
                   "consent_version": rk.CONSENT_VERSION, "ciphertexts": {"reviewer-1": CIPHERTEXT}, **extra}
        return self.keys.add(owner, payload)

    def test_servers_prove_who_they_are_with_their_token(self):
        self.assertEqual(self.keys.server_for("reviewer-1", f"Bearer {TOKEN}"), "reviewer-1")
        self.assertIsNone(self.keys.server_for("reviewer-1", "Bearer wrong"))
        self.assertIsNone(self.keys.server_for("reviewer-2", f"Bearer {TOKEN}"))
        self.assertIsNone(self.keys.server_for("reviewer-1", None))

    def test_adding_checks_what_was_sent(self):
        for bad in ({"scope": "everyone"}, {"consent": False}, {"daily_limit": 0}, {"daily_limit": 501},
                    {"hint": "too long"}, {"ciphertexts": {}}, {"ciphertexts": {"reviewer-1": "not base64!"}},
                    {"id": "not-a-uuid"}):
            with self.assertRaises(ValueError, msg=bad):
                self.add(**bad)
        for _ in range(rk.MAX_PER_PERSON):
            self.add()
        with self.assertRaises(ValueError):
            self.add()
        self.assertEqual(len(self.keys.mine("alice")), rk.MAX_PER_PERSON)
        self.assertNotIn("ciphertexts", self.keys.mine("alice")[0])   # never shown back

    def test_the_authors_own_key_comes_first_then_anyone_keys(self):
        mine = self.add(owner="Bob", scope="own")
        shared = self.add(owner="alice", scope="anyone")
        self.assertEqual(self.keys.lease("reviewer-1", "bob")["id"], mine["id"])   # logins match case-insensitively
        self.assertEqual(self.keys.lease("reviewer-1", "carol")["id"], shared["id"])   # bob's key isn't for carol

    def test_own_keys_are_only_for_their_owner(self):
        self.add(owner="bob", scope="own")
        self.assertIsNone(self.keys.lease("reviewer-1", "carol"))
        self.assertIsNone(self.keys.lease("reviewer-1", ""))

    def test_daily_limit_pause_and_new_day(self):
        key = self.add(limit=2)
        self.assertIsNotNone(self.keys.lease("reviewer-1", "x"))
        self.assertIsNotNone(self.keys.lease("reviewer-1", "x"))
        self.assertIsNone(self.keys.lease("reviewer-1", "x"))   # 2 a day
        self.assertEqual(self.keys.mine("alice")[0]["reviews_today"], 2)
        self.clock.now += 86400
        self.assertIsNotNone(self.keys.lease("reviewer-1", "x"))   # a new day
        self.keys.update("alice", {"id": key["id"], "paused": True})
        self.assertIsNone(self.keys.lease("reviewer-1", "x"))
        self.keys.update("alice", {"id": key["id"], "paused": False, "daily_limit": 5})
        self.assertIsNotNone(self.keys.lease("reviewer-1", "x"))
        self.assertEqual(self.keys.mine("alice")[0]["total_reviews"], 4)

    def test_an_unused_review_is_given_back(self):
        key = self.add(limit=1)
        self.keys.lease("reviewer-1", "x")
        self.assertTrue(self.keys.report("reviewer-1", {"id": key["id"], "state": "", "used": False}))
        self.assertEqual(self.keys.mine("alice")[0]["reviews_today"], 0)
        self.assertIsNotNone(self.keys.lease("reviewer-1", "x"))

    def test_failed_keys_rest_or_wait_for_their_owner(self):
        key = self.add(limit=50)
        self.keys.report("reviewer-1", {"id": key["id"], "state": "rate_limited", "message": "slow down"})
        self.assertIsNone(self.keys.lease("reviewer-1", "x"))
        self.assertIsNotNone(self.keys.mine("alice")[0]["resting_until"])
        self.clock.now += 3601
        self.assertIsNotNone(self.keys.lease("reviewer-1", "x"))   # rested for an hour
        self.keys.report("reviewer-1", {"id": key["id"], "state": "invalid", "message": "refused"})
        self.clock.now += 10 * 86400
        self.assertIsNone(self.keys.lease("reviewer-1", "x"))   # refused: until its owner retries
        self.assertEqual(self.keys.mine("alice")[0]["message"], "refused")
        self.keys.update("alice", {"id": key["id"], "retry": True})
        self.assertIsNotNone(self.keys.lease("reviewer-1", "x"))

    def test_reports_are_checked(self):
        key = self.add()
        with self.assertRaises(ValueError):
            self.keys.report("reviewer-1", {"id": key["id"], "state": "made-up"})
        self.assertFalse(self.keys.report("reviewer-2", {"id": key["id"], "state": "working"}))   # not encrypted for it
        self.assertFalse(self.keys.report("reviewer-1", {"id": "nope", "state": "working"}))

    def test_only_the_owner_changes_or_deletes_a_key(self):
        key = self.add(owner="alice")
        with self.assertRaises(KeyError):
            self.keys.update("mallory", {"id": key["id"], "paused": True})
        with self.assertRaises(KeyError):
            self.keys.delete("mallory", key["id"])
        self.keys.delete("alice", key["id"])
        self.assertEqual(self.keys.mine("alice"), [])
        self.assertIsNone(self.keys.lease("reviewer-1", "x"))

    def test_closed_without_servers(self):
        (self.dir / "reviewer-keys" / "servers.json").write_text('{"servers": []}')
        with self.assertRaises(ValueError):
            self.add()
        self.assertEqual(self.keys.setup()["servers"], [])


if __name__ == "__main__":
    unittest.main()
