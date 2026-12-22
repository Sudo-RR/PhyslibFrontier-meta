"""The review desk (review_desk.py): trusted reviewers, their tokens and check-ins, and the jobs reviewer servers
hand them.

Run from the repository root: python3 -m unittest discover -s Arena/backend/tests
"""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import review_desk as rd  # noqa: E402

VERSION = "abc123def4567890abcd1234"
FINGERPRINT = "f" * 64


class Clock:
    def __init__(self):
        self.now = 1_000_000.0

    def __call__(self):
        return self.now


class Desk(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.desk = rd.ReviewDesk(Path(tempfile.mkdtemp()) / "desk.sqlite3", self.clock)

    def trusted(self, login="alice", capacity=1):
        self.desk.set_trusted(login, "maintainer", True)
        token = self.desk.new_token(login)
        self.desk.check_in(login, capacity, VERSION)
        return token

    def job(self, change=10, version=VERSION, server="reviewer-1"):
        return self.desk.post(server, {"change_number": change, "patch_set": 2, "version": version, "change": "diff"},
                              FINGERPRINT, "bob")

    def test_only_a_trusted_reviewers_token_counts(self):
        with self.assertRaises(PermissionError):
            self.desk.new_token("mallory")
        token = self.trusted()
        self.assertEqual(self.desk.reviewer_for(f"Bearer {token}"), "alice")
        self.assertIsNone(self.desk.reviewer_for("Bearer pfr_wrong"))
        self.assertIsNone(self.desk.reviewer_for(None))
        again = self.desk.new_token("alice")   # a new token replaces the old
        self.assertIsNone(self.desk.reviewer_for(f"Bearer {token}"))
        self.assertEqual(self.desk.reviewer_for(f"Bearer {again}"), "alice")

    def test_removing_trust_ends_everything(self):
        token = self.trusted()
        job = self.job()
        self.assertEqual(self.desk.take("alice", VERSION)["id"], job)
        self.desk.set_trusted("alice", "maintainer", False)
        self.assertIsNone(self.desk.reviewer_for(f"Bearer {token}"))
        self.assertEqual(self.desk.status("reviewer-1", job)["state"], "lapsed")
        self.assertFalse(self.desk.available(VERSION))

    def test_available_only_when_online_with_the_same_version_and_room(self):
        self.assertFalse(self.desk.available(VERSION))
        self.trusted(capacity=1)
        self.assertTrue(self.desk.available(VERSION))
        self.assertFalse(self.desk.available("0" * 24))   # another review version
        self.job()
        self.desk.take("alice", VERSION)
        self.assertFalse(self.desk.available(VERSION))      # busy: capacity 1
        self.clock.now += rd.ONLINE_SECONDS + 1
        self.assertFalse(self.desk.available(VERSION))      # the check-in lapsed

    def test_take_answer_and_status(self):
        self.trusted()
        job = self.job()
        self.assertIsNone(self.desk.take("alice", "0" * 24))   # only jobs of its own version
        taken = self.desk.take("alice", VERSION)
        self.assertEqual((taken["id"], taken["fingerprint"], taken["payload"]["change"]), (job, FINGERPRINT, "diff"))
        self.assertIsNone(self.desk.take("alice", VERSION))     # nothing else open
        with self.assertRaises(KeyError):
            self.desk.answer("carol", job, FINGERPRINT, {"error": "not mine"}, "sig")   # only its reviewer answers
        self.desk.answer("alice", job, FINGERPRINT, {"security": {"decision": "pass", "reason": ""}, "pages": {}}, "sig")
        status = self.desk.status("reviewer-1", job)
        self.assertEqual((status["state"], status["reviewer"], status["fingerprint"]), ("done", "alice", FINGERPRINT))
        self.assertEqual(self.desk.status("reviewer-2", job)["state"], "missing")   # only its own server reads it

    def test_a_reservation_runs_out(self):
        self.trusted()
        job = self.job()
        self.desk.take("alice", VERSION)
        self.clock.now += rd.RESERVE_SECONDS + 1
        self.desk.check_in("alice", 1, VERSION)
        self.assertEqual(self.desk.status("reviewer-1", job)["state"], "lapsed")
        with self.assertRaises(KeyError):
            self.desk.answer("alice", job, FINGERPRINT, {"error": "too late"}, "sig")

    def test_going_offline_gives_jobs_back_to_the_server(self):
        self.trusted()
        job = self.job()
        self.desk.take("alice", VERSION)
        self.desk.check_out("alice")
        self.assertEqual(self.desk.status("reviewer-1", job)["state"], "lapsed")

    def test_a_newer_job_for_a_change_replaces_an_open_one(self):
        first = self.job()
        second = self.job()
        self.assertEqual(self.desk.status("reviewer-1", first)["state"], "cancelled")
        self.assertEqual(self.desk.status("reviewer-1", second)["state"], "open")

    def test_what_is_refused(self):
        self.desk.set_trusted("alice", "m", True)
        for capacity in (0, rd.MAX_CAPACITY + 1, "2", True):
            with self.assertRaises(ValueError):
                self.desk.check_in("alice", capacity, VERSION)
        with self.assertRaises(ValueError):
            self.desk.check_in("alice", 1, "not a version")
        with self.assertRaises(ValueError):
            self.desk.post("reviewer-1", {"change_number": "10", "patch_set": 1, "version": VERSION}, FINGERPRINT, "b")
        with self.assertRaises(ValueError):
            self.desk.post("reviewer-1", {"change_number": 10, "patch_set": 1, "version": VERSION,
                                          "change": "x" * (rd.MAX_PAYLOAD + 1)}, FINGERPRINT, "b")
        with self.assertRaises(ValueError):
            self.desk.set_trusted("not a login!", "m", True)

    def test_a_reviewer_of_only_their_own_changes_takes_only_those(self):
        self.desk.set_trusted("bob", "maintainer", True)
        self.desk.check_in("bob", 1, VERSION, own_only=True)
        self.assertTrue(self.desk.available(VERSION, "bob"))
        self.assertTrue(self.desk.available(VERSION, "BOB"))          # logins match whatever their case
        self.assertFalse(self.desk.available(VERSION, "carol"))       # the server won't wait for bob on carol's
        carols = self.desk.post("reviewer-1", {"change_number": 11, "patch_set": 1, "version": VERSION}, FINGERPRINT,
                                "carol")
        self.assertIsNone(self.desk.take("bob", VERSION))
        bobs = self.job(change=12)                                     # uploaded by bob
        self.assertEqual(self.desk.take("bob", VERSION)["id"], bobs)
        self.assertEqual(self.desk.status("reviewer-1", carols)["state"], "open")
        with self.assertRaises(ValueError):
            self.desk.check_in("bob", 1, VERSION, own_only="yes")

    def test_only_reviewers_with_a_listed_key_go_online_and_tokens_expire(self):
        desk = rd.ReviewDesk(Path(tempfile.mkdtemp()) / "desk.sqlite3", self.clock, pinned=lambda: {"alice"})
        desk.set_trusted("alice", "m", True)
        desk.set_trusted("dave", "m", True)
        desk.check_in("alice", 1, VERSION)
        with self.assertRaises(ValueError):
            desk.check_in("dave", 1, VERSION)         # trusted on the Arena, but no key in reviewer.toml
        self.assertEqual({k: v["has_key"] for k, v in desk.trusted().items()}, {"alice": True, "dave": False})
        token = desk.new_token("alice")
        self.clock.now += rd.TOKEN_SECONDS + 1
        self.assertIsNone(desk.reviewer_for(f"Bearer {token}"))

    def test_a_paused_reviewer_takes_nothing_new_but_keeps_what_it_holds(self):
        self.trusted(capacity=2)
        job = self.job()
        self.desk.take("alice", VERSION)
        self.desk.check_in("alice", 2, VERSION, paused=True)
        self.assertFalse(self.desk.available(VERSION))
        self.job(change=20)
        self.assertIsNone(self.desk.take("alice", VERSION))
        self.assertEqual(self.desk.status("reviewer-1", job)["state"], "reserved")   # still theirs to finish

    def test_a_server_can_have_only_so_many_jobs_waiting(self):
        for change in range(rd.MAX_OPEN_PER_SERVER):
            self.job(change=change)
        with self.assertRaises(ValueError):
            self.job(change=999)

    def test_deleting_an_account_forgets_the_trust(self):
        token = self.trusted()
        self.assertEqual(self.desk.forget("alice"), {"trusted_reviewer": 1})
        self.assertIsNone(self.desk.reviewer_for(f"Bearer {token}"))
        self.assertFalse(self.desk.is_trusted("alice"))


if __name__ == "__main__":
    unittest.main()
