"""Reviewer keys on the reviewer: decrypting in the key process (app/keyholder.py) and switching keys
during a review (app/reviewer_keys.py).

Needs the reviewer's packages (app/requirements.txt); skipped without them. The browser's side
(Arena/public/reviewer-key-encrypt.js) is checked too when Node is installed.

Run from the repository root: python3 -m unittest discover -s Reviewer/tests
"""

import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "Reviewer" / "app"))
try:
    import cryptography  # noqa: F401
    import anthropic  # noqa: F401
    import keyholder
    import reviewer_keys
    from ai import ReviewUnavailable
    PACKAGES = True
except ImportError:
    PACKAGES = False

KEY_ID = "11111111-2222-4333-8444-555555555555"
API_KEY = "sk-ant-api03-test-key-not-real-0000"


def encrypt(public: str, api_key: str, key_id: str, owner: str, scope: str) -> str:
    """The browser's encryption (reviewer-key-encrypt.js), in Python, for the tests."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import mlkem, x25519
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    raw = base64.b64decode(public)
    pk_x, pk_m = raw[:32], raw[32:]
    ss_m, ct_m = mlkem.MLKEM768PublicKey.from_public_bytes(pk_m).encapsulate()
    ephemeral = x25519.X25519PrivateKey.generate()
    ct_x = ephemeral.public_key().public_bytes_raw()
    ss_x = ephemeral.exchange(x25519.X25519PublicKey.from_public_bytes(pk_x))
    shared = hashlib.sha3_256(ss_m + ss_x + ct_x + pk_x + keyholder.XWING_LABEL).digest()
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=keyholder.HKDF_INFO).derive(shared)
    nonce = os.urandom(12)
    sealed = AESGCM(key).encrypt(nonce, api_key.encode(), keyholder.associated_data(key_id, owner, scope))
    return base64.b64encode(bytes([1]) + ct_x + ct_m + nonce + sealed).decode()


@unittest.skipUnless(PACKAGES, "needs the reviewer's packages (cryptography, anthropic)")
class KeyProcess(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.private = self.dir / "reviewer-keys" / "private-key"
        self.public = keyholder.public_key(self.private)

    def test_the_key_pair_is_made_once_readable_only_by_its_owner(self):
        self.assertEqual(len(base64.b64decode(self.public)), 32 + 1184)
        self.assertEqual(self.private.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.private.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual(keyholder.public_key(self.private), self.public)   # the same pair next time

    def test_decrypts_only_with_the_id_owner_and_scope_it_was_encrypted_with(self):
        ciphertext = encrypt(self.public, API_KEY, KEY_ID, "Alice", "own")
        self.assertEqual(keyholder.decrypt(ciphertext, KEY_ID, "alice", "own", self.private), API_KEY)
        for changed in ((KEY_ID, "alice", "anyone"), (KEY_ID, "mallory", "own"),
                        ("11111111-2222-4333-8444-555555555556", "alice", "own")):
            with self.assertRaises(ValueError):
                keyholder.decrypt(ciphertext, *changed, path=self.private)
        other = self.dir / "other" / "private-key"
        keyholder.public_key(other)
        with self.assertRaises(ValueError):   # another server's key can't read it
            keyholder.decrypt(ciphertext, KEY_ID, "alice", "own", other)

    @unittest.skipUnless(shutil.which("node"), "needs Node, to run the browser's encryption")
    def test_the_browsers_encryption_decrypts_here(self):
        script = (f"import {{ encryptKey }} from {json.dumps(str(ROOT / 'Arena/public/reviewer-key-encrypt.js'))};\n"
                  f"console.log(await encryptKey({json.dumps(self.public)}, {json.dumps(API_KEY)}, "
                  f"{{ id: {json.dumps(KEY_ID)}, owner: 'Alice', scope: 'anyone' }}));")
        result = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(keyholder.decrypt(result.stdout.strip(), KEY_ID, "alice", "anyone", self.private), API_KEY)

    def request(self, op="security", scope="own"):
        return {"key": {"kind": "reviewer-key", "id": KEY_ID, "owner": "alice", "scope": scope,
                        "ciphertext": encrypt(self.public, API_KEY, KEY_ID, "alice", scope)},
                "op": op, "args": {"prompt": "p", "change": "c"}, "cfg": {"ai": {"model": "m"}}}

    def test_refuses_a_reviewer_key_it_cannot_protect(self):
        with mock.patch.object(keyholder, "harden", return_value=["mlockall: not allowed"]):
            self.assertEqual(keyholder.run(self.request()), {"refused": "mlockall: not allowed"})

    def test_decrypts_checks_and_uses_the_key_returning_only_results(self):
        used = []

        class FakeReviewer:   # stands in for ai.AIReviewer: no call leaves this test
            def __init__(self, api_key, cfg):
                used.append(api_key)
                self.client = mock.Mock()

            def security_review(self, prompt, change):
                return {"verdict": "pass"}

        with mock.patch.object(keyholder, "harden", return_value=[]), \
                mock.patch.object(keyholder, "PRIVATE_KEY", self.private), mock.patch("ai.AIReviewer", FakeReviewer):
            outcome = keyholder.run(self.request())
            self.assertEqual(outcome, {"result": {"verdict": "pass"}})
            self.assertEqual(used, [API_KEY])
            self.assertNotIn(API_KEY, json.dumps(outcome))
            tampered = self.request()
            tampered["key"]["scope"] = "anyone"   # as if the Arena widened it
            self.assertEqual(keyholder.run(tampered)["key_problem"][0], "unreadable")

    def test_the_hardening_on_this_computer(self):
        problems = keyholder.harden()
        if sys.platform.startswith("linux") and not problems:
            self.assertEqual(__import__("resource").getrlimit(__import__("resource").RLIMIT_CORE), (0, 0))
        else:
            self.assertTrue(problems)   # not Linux, or no memlock room: it says so, and refuses reviewer keys


@unittest.skipUnless(PACKAGES, "needs the reviewer's packages (cryptography, anthropic)")
class SwitchingKeys(unittest.TestCase):
    def setUp(self):
        self.reports, self.leases, self.log = [], [], []
        test = self

        class FakeKeys:
            enabled = True

            def lease(self, change, owner):
                return test.leases.pop(0) if test.leases else None

            def report(self, lease, state, message="", used=True):
                test.reports.append((lease.id, state, used))

            def run(self, lease, op, args):
                return test.behaviour[lease.id if lease else "own"]()

        self.keys = FakeKeys()
        self.own_counted = 0

    def ai(self, lease, own_allowed=True):
        def count():
            self.own_counted += 1
        return reviewer_keys.KeyedAI(self.keys, 7, "alice", lease, lambda: own_allowed, count, self.log.append)

    @staticmethod
    def lease(name):
        return reviewer_keys.Lease(name, "alice", "anyone", "ciphertext")

    def test_a_failing_key_is_reported_and_the_call_made_again_on_another(self):
        def refused():
            raise reviewer_keys.KeyProblem("invalid", "refused")
        self.behaviour = {"a": refused, "b": lambda: {"verdict": "pass"}}
        self.leases = [self.lease("b")]
        ai = self.ai(self.lease("a"))
        self.assertEqual(ai.security_review("p", "c"), {"verdict": "pass"})
        ai.finish()
        self.assertEqual(self.reports, [("a", "invalid", False), ("b", "working", True)])

    def test_falls_back_to_the_servers_own_key_or_waits(self):
        def out():
            raise reviewer_keys.KeyProblem("out_of_credit", "no credit")
        self.behaviour = {"a": out, "own": lambda: {"verdict": "pass"}}
        self.assertEqual(self.ai(self.lease("a")).security_review("p", "c"), {"verdict": "pass"})
        self.assertEqual(self.own_counted, 1)
        with self.assertRaises(reviewer_keys.NoKey):
            self.ai(self.lease("a"), own_allowed=False).security_review("p", "c")

    def test_an_unused_key_is_given_back(self):
        ai = self.ai(self.lease("a"))
        ai.finish()   # the review stopped before any AI call, say at a file it may not change
        self.assertEqual(self.reports, [("a", "", False)])

    def test_a_key_process_that_cannot_protect_keys_turns_reviewer_keys_off(self):
        def refuse():
            raise reviewer_keys.KeyRefused("mlockall: not allowed")
        self.behaviour = {"a": refuse, "own": lambda: {"verdict": "pass"}}
        self.assertEqual(self.ai(self.lease("a")).security_review("p", "c"), {"verdict": "pass"})
        self.assertFalse(self.keys.enabled)

    def test_pages_come_back_with_unavailable_ones_as_errors(self):
        self.behaviour = {"a": lambda: [["Code", "Style", {"applies": True, "score": 5, "points": []}],
                                        ["Code", "Names", {"unavailable": "it declined"}]]}
        results = self.ai(self.lease("a")).review_pages("p", {}, "c")
        self.assertEqual(results[("Code", "Style")]["score"], 5)
        self.assertIsInstance(results[("Code", "Names")], ReviewUnavailable)


if __name__ == "__main__":
    unittest.main()
