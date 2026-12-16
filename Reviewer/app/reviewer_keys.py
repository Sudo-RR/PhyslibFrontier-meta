"""Reviewer keys: Anthropic API keys people add on PhyslibArena for reviewing changes.

Someone signed in on the Arena adds an API key and chooses what it reviews: only their own changes,
or anyone's; how many reviews a day at most; and they can pause or delete it at any time. Their
browser encrypts the key to this server's public encryption key (Arena/public/reviewer-key-encrypt.js:
X25519 + ML-KEM-768, then AES-256-GCM, bound to the key's id, owner and scope), so the Arena stores
only ciphertext it can't read.

For each review, this server asks the Arena for one key it may use on the change (the change's
author's own key first, else one at random from those open to anyone, within each key's daily
limit). The Arena answers with that key's ciphertext. This process, the reviewer's main one, never
decrypts it: each stage of the review runs in a short-lived process of its own (keyholder.py),
which locks its memory, decrypts the one key, checks it works, makes the calls and exits. Then
this server tells the Arena how it went (working, refused by Anthropic, out of credit...), which the
key's owner sees.

The server proves who it is to the Arena with a token. Its public encryption key and the token's
SHA-256 are listed in Reviewer/reviewer-keys/servers.json in this repository, where the Arena reads
them; the server prints its entry when it starts if it isn't listed yet.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import subprocess
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from ai import ReviewUnavailable

KEYHOLDER = Path(__file__).with_name("keyholder.py")
SCOPES = ("own", "anyone")


@dataclass
class Lease:
    """One reviewer key the Arena chose for one review: its ciphertext, never the key itself."""
    id: str
    owner: str
    scope: str
    ciphertext: str


class KeyProblem(Exception):
    """A key failed for a reason that is the key's, not the change's: the review goes on with another."""

    def __init__(self, state: str, message: str):
        super().__init__(message)
        self.state, self.message = state, message


class KeyRefused(Exception):
    """The key process couldn't protect a decrypted key (keyholder.harden), so it didn't decrypt it."""


class ReviewerKeys:
    def __init__(self, cfg: dict, server_id: str, data_dir: Path, registry: Path, log):
        self.cfg = cfg
        self.settings = cfg.get("reviewer_keys", {})
        self.server_id = server_id
        self.dir = data_dir / "reviewer-keys"
        self.registry = registry
        self.log = log
        self.enabled = False
        self._token = ""

    # ------------------------------------------------------------ identity

    def ensure_identity(self) -> None:
        """Make this server's encryption key (in the key process) and Arena token the first time, and
        check the repository lists them. Reviewer keys stay off until it does."""
        if not self.settings.get("arena_url"):
            self.log("Reviewer keys: off ([reviewer_keys] arena_url isn't set).")
            return
        self.dir.mkdir(parents=True, exist_ok=True)
        os.chmod(self.dir, 0o700)
        token_file = self.dir / "arena-token"
        if not token_file.exists():
            descriptor = os.open(token_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "w") as file:
                file.write(secrets.token_urlsafe(32))
        self._token = token_file.read_text().strip()
        result = subprocess.run([sys.executable, str(KEYHOLDER), "public"], capture_output=True, text=True,
                                timeout=120, env=self._child_env())
        if result.returncode != 0:
            self.log(f"Reviewer keys: off, couldn't make or read this server's encryption key "
                     f"({result.stderr.strip().splitlines()[-1:] or 'no detail'}).")
            return
        entry = {"id": self.server_id, "encryption_key": result.stdout.strip(),
                 "token_sha256": hashlib.sha256(self._token.encode()).hexdigest()}
        listed = {s.get("id"): s for s in self.registered()}
        if listed.get(self.server_id) != entry:
            self.log("Reviewer keys: off until this server is listed. Add this entry to \"servers\" in "
                     f"Reviewer/reviewer-keys/servers.json:\n{json.dumps(entry)}")
            return
        self.enabled = True
        self.log("Reviewer keys: on.")

    def registered(self) -> list[dict]:
        try:
            return json.loads(self.registry.read_text()).get("servers", [])
        except (OSError, ValueError):
            return []

    # ------------------------------------------------------------ the Arena

    def _request(self, path: str, body: dict):
        url = self.settings["arena_url"].rstrip("/") + path
        request = urllib.request.Request(url, data=json.dumps(body).encode(), headers={
            "Authorization": f"Bearer {self._token}", "X-Reviewer": self.server_id,
            "Content-Type": "application/json", "User-Agent": "physlib-reviewer"})
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read(1_000_000) or b"null")

    def lease(self, change: int, owner: str) -> Lease | None:
        """A reviewer key for reviewing `change`, whose author's Gerrit username (their GitHub login) is
        `owner`, or None. The Arena counts it against the key's daily limit."""
        if not self.enabled:
            return None
        try:
            found = (self._request("/api/reviewer-keys/lease", {"change": change, "owner": owner}) or {}).get("key")
        except (OSError, ValueError) as error:
            self.log(f"Reviewer keys: couldn't ask the Arena for one ({error}).")
            return None
        if not isinstance(found, dict):
            return None
        lease = Lease(str(found.get("id", "")), str(found.get("owner", "")), str(found.get("scope", "")),
                      str(found.get("ciphertext", "")))
        # Checked here too, not only on the Arena: a key for its owner's changes only is used only on
        # them. (Its owner and scope are also bound into its encryption, so the Arena can't change them.)
        if lease.scope not in SCOPES or (lease.scope == "own" and lease.owner.lower() != owner.lower()):
            self.log(f"Reviewer keys: the Arena offered key {lease.id[:8]}… for change {change}, which it may not "
                     "review; not using it.")
            self.report(lease, "error", "The Arena offered this key for a change it may not review.", used=False)
            return None
        return lease

    def report(self, lease: Lease, state: str, message: str = "", used: bool = True) -> None:
        """Tell the Arena how a key did, for its owner to see. `used=False` gives back the review it counted."""
        try:
            self._request("/api/reviewer-keys/report", {"id": lease.id, "state": state, "message": message[:300],
                                                        "used": used})
        except (OSError, ValueError) as error:
            self.log(f"Reviewer keys: couldn't report on key {lease.id[:8]}… to the Arena ({error}).")

    # ------------------------------------------------------------ using a key

    @staticmethod
    def _child_env() -> dict:
        # Nothing secret is passed in the environment; MALLOC_ARENA_MAX keeps the locked memory small.
        keep = ("PATH", "HOME", "LANG", "PYTHONPATH", "REVIEWER_KEY_PRIVATE", "SSL_CERT_FILE", "SSL_CERT_DIR")
        return {**{k: v for k, v in os.environ.items() if k in keep}, "MALLOC_ARENA_MAX": "2",
                "PYTHONDONTWRITEBYTECODE": "1"}

    def run(self, lease: Lease | None, op: str, args: dict | None = None):
        """One use of a key in its own process (keyholder.py): `lease`, or the server's own key when None.
        Returns the result; raises KeyProblem, KeyRefused, ReviewUnavailable or RuntimeError."""
        key = {"kind": "own"} if lease is None else {
            "kind": "reviewer-key", "id": lease.id, "owner": lease.owner, "scope": lease.scope,
            "ciphertext": lease.ciphertext}
        request = json.dumps({"key": key, "op": op, "args": args or {}, "cfg": self.cfg})
        result = subprocess.run([sys.executable, str(KEYHOLDER)], input=request, capture_output=True, text=True,
                                timeout=self.cfg.get("ai", {}).get("key_process_timeout", 3600), env=self._child_env(),
                                cwd=KEYHOLDER.parent)
        try:
            outcome = json.loads(result.stdout)
        except ValueError:
            raise RuntimeError(f"the key process ended without an answer (exit code {result.returncode})") from None
        if "result" in outcome:
            return outcome["result"]
        if "key_problem" in outcome:
            raise KeyProblem(*outcome["key_problem"])
        if "refused" in outcome:
            raise KeyRefused(outcome["refused"])
        if "unavailable" in outcome:
            raise ReviewUnavailable(outcome["unavailable"])
        raise RuntimeError(outcome.get("error", "the key process failed"))


class NoKey(Exception):
    """No key is left for this review right now: it is tried again later, without counting as a failure."""


SWITCHES = 4   # keys tried for one call before the review waits


class KeyedAI:
    """The AI reviewer as one review sees it (ai.AIReviewer's methods), each call made in the key
    process. It starts on `lease` (a reviewer key) or, when None, the server's own key. If a reviewer
    key fails for a reason that is the key's (refused by Anthropic, out of credit, rate limited), it
    reports that to the Arena, takes another key and makes the same call again, so the review's earlier
    stages aren't lost. `own_key_allowed` says whether the server's own key may be used now, and
    `count_own` counts a review on it against [ai] max_reviews_per_day."""

    def __init__(self, keys: ReviewerKeys, change: int, owner: str, lease: Lease | None, own_key_allowed,
                 count_own, log):
        self.keys, self.change, self.owner, self.lease = keys, change, owner, lease
        self.own_key_allowed, self.count_own, self.log = own_key_allowed, count_own, log
        self.calls = 0          # calls made on the current key
        if lease is None:
            count_own()

    def _call(self, op: str, args: dict):
        for _ in range(SWITCHES):
            try:
                result = self.keys.run(self.lease, op, args)
                self.calls += 1
                return result
            except KeyProblem as problem:
                if self.lease is None:
                    raise RuntimeError(f"the server's own API key failed: {problem.message}") from None
                self.log(f"Reviewer keys: key {self.lease.id[:8]}… {problem.state}: {problem.message}")
                self.keys.report(self.lease, problem.state, problem.message, used=self.calls > 0)
                self._switch()
            except KeyRefused as why:
                self.log(f"Reviewer keys: off. The key process can't keep a decrypted key safe on this server ({why}).")
                self.keys.enabled = False
                if self.lease is not None:
                    self.keys.report(self.lease, "", used=self.calls > 0)
                self._switch()
        raise NoKey(f"{SWITCHES} keys failed in a row")

    def _switch(self) -> None:
        self.calls = 0
        self.lease = self.keys.lease(self.change, self.owner)
        if self.lease is None:
            if not self.own_key_allowed():
                raise NoKey("no reviewer key, and the server's own key isn't allowed or has no reviews left today")
            self.count_own()

    def finish(self) -> None:
        """After the review: tell the Arena the key worked, or give back the review if it wasn't used."""
        if self.lease is not None:
            self.keys.report(self.lease, "working" if self.calls else "", used=self.calls > 0)

    def security_review(self, prompt: str, change: str) -> dict:
        return self._call("security", {"prompt": prompt, "change": change})

    def review_pages(self, prompt: str, handbooks: dict, change: str) -> dict:
        found = self._call("pages", {"prompt": prompt, "handbooks": handbooks, "change": change})
        return {(handbook, page): ReviewUnavailable(result["unavailable"])
                if isinstance(result, dict) and "unavailable" in result and len(result) == 1 else result
                for handbook, page, result in found}
