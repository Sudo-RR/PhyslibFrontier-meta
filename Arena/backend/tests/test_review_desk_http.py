"""The review desk's endpoints over HTTP: who may call which.

Run from the repository root: python3 -m unittest discover -s Arena/backend/tests
"""

import hashlib
import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import review_desk as rd  # noqa: E402
import server  # noqa: E402
from core import Core  # noqa: E402
from reviewer_keys import ReviewerKeys  # noqa: E402
from submissions import Submissions  # noqa: E402
from votes import Votes  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
try:
    import cryptography  # noqa: F401 - the reviewer's and the writer's, for the signed answer below
    SIGNING = True
except ImportError:
    SIGNING = False
SERVER_TOKEN = "server-token"
VERSION = "abc123def4567890abcd1234"


class Endpoints(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp())
        reviewer_dir = cls.dir / "Reviewer"
        (reviewer_dir / "reviewer-keys").mkdir(parents=True)
        (reviewer_dir / "reviewer-keys" / "servers.json").write_text(json.dumps({"servers": [
            {"id": "reviewer-1", "encryption_key": "PUBLIC",
             "token_sha256": hashlib.sha256(SERVER_TOKEN.encode()).hexdigest()}]}))
        cls.desk = rd.ReviewDesk(cls.dir / "desk.sqlite3")
        handler = server.make_handler(
            frontend=ROOT / "Arena" / "public", submissions=Submissions(cls.dir / "s.sqlite3"),
            votes=Votes(cls.dir / "v.sqlite3"),
            core=Core("https://core/", "https://core/", "PhyslibFrontier", "main", cls.dir / "repo"),
            auth=None, maintainers={"alice"}, public_origin="https://arena.example", dev_login=None,
            reviewer_dir=reviewer_dir, data_dir=cls.dir,
            reviewer_keys=ReviewerKeys(cls.dir / "keys.sqlite3", reviewer_dir), review_desk=cls.desk)
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()

    def post(self, path, body, headers=None):
        request = urllib.request.Request(self.base + path, data=json.dumps(body).encode(), method="POST",
                                         headers={"Content-Type": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read() or b"{}")

    def test_server_endpoints_need_a_servers_token(self):
        for headers in ({}, {"X-Reviewer": "reviewer-1", "Authorization": "Bearer wrong"},
                        {"X-Reviewer": "reviewer-2", "Authorization": f"Bearer {SERVER_TOKEN}"}):
            self.assertEqual(self.post("/api/desk/server/available", {"version": VERSION}, headers)[0], 401)
        ok = self.post("/api/desk/server/available", {"version": VERSION},
                       {"X-Reviewer": "reviewer-1", "Authorization": f"Bearer {SERVER_TOKEN}"})
        self.assertEqual(ok, (200, {"available": False}))

    def test_reviewer_endpoints_need_a_trusted_reviewers_token(self):
        self.assertEqual(self.post("/api/desk/reviewer/me", {})[0], 401)
        self.assertEqual(self.post("/api/desk/reviewer/take", {"version": VERSION},
                                   {"Authorization": "Bearer pfr_made_up"})[0], 401)
        self.desk.set_trusted("carol", "alice", True)
        token = self.desk.new_token("carol")
        self.assertEqual(self.post("/api/desk/reviewer/me", {}, {"Authorization": f"Bearer {token}"}),
                         (200, {"login": "carol", "trusted": True}))
        # A server's token isn't a reviewer's, and a reviewer's isn't a server's.
        self.assertEqual(self.post("/api/desk/reviewer/me", {}, {"Authorization": f"Bearer {SERVER_TOKEN}"})[0], 401)
        self.assertEqual(self.post("/api/desk/server/available", {"version": VERSION},
                                   {"X-Reviewer": "reviewer-1", "Authorization": f"Bearer {token}"})[0], 401)
        self.desk.set_trusted("carol", "alice", False)
        self.assertEqual(self.post("/api/desk/reviewer/me", {}, {"Authorization": f"Bearer {token}"})[0], 401)

    @unittest.skipUnless(SIGNING, "needs cryptography (the reviewer's packages)")
    def test_a_whole_job_from_server_to_trusted_reviewer_and_back(self):
        """The reviewer server's own hand-off (Reviewer/app/desk.py) and a trusted reviewer, through these endpoints."""
        sys.path.insert(0, str(ROOT / "Reviewer" / "app"))
        import desk
        self.desk.set_trusted("erin", "alice", True)
        token = self.desk.new_token("erin")
        version = desk.review_version(ROOT / "Reviewer" / "reviewer.toml")
        self.assertEqual(self.post("/api/desk/reviewer/online", {"capacity": 1, "version": version},
                                   {"Authorization": f"Bearer {token}"})[0], 200)

        import base64
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        erin_key = Ed25519PrivateKey.generate()
        erin_public = base64.b64encode(erin_key.public_key().public_bytes(serialization.Encoding.Raw,
                                                                          serialization.PublicFormat.Raw)).decode()

        class Keys:
            enabled, settings, _token, server_id = True, {"arena_url": self.base}, SERVER_TOKEN, "reviewer-1"
        server_side = desk.Desk({"desk": {"enabled": True, "take_seconds": 30, "answer_seconds": 30, "poll_seconds": 0.2,
                                          "reviewers": [{"login": "erin", "public_key": erin_public}]}},
                                Keys(), lambda message: None)
        self.assertTrue(server_side.online(version))
        pages = {"Code": {"Basic.md": "rules ∀ ℝ"}}
        payload = {"version": version, "change_number": 99, "patch_set": 1, "revision": "abc",
                   "change": "lemma l (x : ℝ) : ∀ y, x ≤ x := by intro; rfl\n" * 9000,   # ~500 KB of Lean
                   "security_prompt": "sec", "code_prompt": "code", "pages": pages}
        found = {}
        worker = threading.Thread(target=lambda: found.setdefault("ai", server_side.hand_off(payload, "bob", RuntimeError)))
        worker.start()
        job = None
        for _ in range(100):
            status, body = self.post("/api/desk/reviewer/take", {"version": version}, {"Authorization": f"Bearer {token}"})
            if body.get("job"):
                job = body["job"]
                break
            threading.Event().wait(0.1)
        self.assertIsNotNone(job)
        self.assertEqual(job["payload"]["change"], payload["change"])   # the Unicode arrives as it was sent
        self.assertEqual(desk.fingerprint(job["payload"]), job["fingerprint"])
        result = {"version": version, "backend": "claude", "model": "m", "security": {"decision": "pass", "reason": ""},
                  "pages": {"Code": {"Basic.md": {"applies": True, "score": 5, "points": []}}}}
        signed = base64.b64encode(erin_key.sign(desk.signed_text(job["fingerprint"], job["id"], result))).decode()
        self.assertEqual(self.post("/api/desk/reviewer/answer", {"id": job["id"], "fingerprint": job["fingerprint"],
                                                                 "result": result, "signature": signed},
                                   {"Authorization": f"Bearer {token}"})[0], 200)
        worker.join(timeout=30)
        ai = found.get("ai")
        self.assertIsNotNone(ai)
        self.assertEqual(ai.reviewer, "erin")
        self.assertEqual(ai.security_review("sec", payload["change"])["decision"], "pass")
        self.desk.set_trusted("erin", "alice", False)

    def test_trust_and_tokens_need_a_signed_in_browser_from_the_arena(self):
        # No one is signed in (and this Arena has no sign-in): refused before anything is read.
        self.assertEqual(self.post("/api/trusted", {"login": "mallory", "trusted": True})[0], 403)
        self.assertEqual(self.post("/api/desk/token", {}, {"Origin": "https://arena.example"})[0], 403)
        self.assertFalse(self.desk.is_trusted("mallory"))


if __name__ == "__main__":
    unittest.main()
