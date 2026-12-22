"""`physlib-frontier review`: a trusted reviewer's computer does changes' AI checks for the reviewer servers.

While it runs, it tells PhyslibArena it is online (every CHECK_IN_SECONDS), takes the jobs reviewer servers
post there, and answers each with the two AI checks: the security check and the code review, with the
reviewers' own instructions, scoring and model (Writer/writer/local_review.py, Reviewer/app/ai.py). The
servers keep everything that runs code: the static security checks, the build and CI. They check each
answer against their own fingerprint and review version, and fall back to reviewing a change themselves
whenever anything is off (Reviewer/app/desk.py).

What this computer does with a change, and what it doesn't:

- It reads the change only as text, from the job: never a checkout, nothing written into a project, nothing
  of it built or run. The model calls have no tools (Claude Code in its safe mode, or the API), and get the
  change on standard input.
- Each check is a fresh call, with nothing from anything else: not from a writer on this computer, even
  the one that wrote the change (`write-review` runs that in a separate process), and not from an earlier
  review.
- It only runs on the latest code: it checks that its clone is exactly the latest `main`, with no local
  edits, before it starts and every UP_TO_DATE_SECONDS, and stops if not (the launcher updates it). The
  servers also refuse an answer made with any other review version.

Only a trusted reviewer can do this: a maintainer makes someone one on the Arena's Maintainer page, and they
make a review token on their Profile page (`physlib-frontier review --set-token` stores it).
"""

from __future__ import annotations

import getpass
import importlib.util
import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import local_review

WRITER = Path(__file__).resolve().parent.parent
META = WRITER.parent
SECRETS = WRITER / "secrets"
TOKEN_FILE = SECRETS / "review-token"
SIGNING_KEY = SECRETS / "review-signing-key"   # Ed25519; its public half goes into Reviewer/reviewer.toml
SIGNED = WRITER / ".data" / "review-signed.json"
_spec = importlib.util.spec_from_file_location("reviewer_desk", META / "Reviewer" / "app" / "desk.py")
desk = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(desk)

CHECK_IN_SECONDS = 30
RESERVE_WAIT = 18 * 60   # how long to finish a review under way when done (the Arena reserves a job for 20)
TAKE_EVERY_SECONDS = 10
UP_TO_DATE_SECONDS = 30 * 60
BRANCH = os.environ.get("PHYSLIB_FRONTIER_BRANCH", "main")   # the launcher's branch: the latest code
BACKENDS = ("claude", "api")   # Claude, as the reviewers use: a change is one provider's throughout


class Stop(Exception):
    """Stop reviewing, saying why."""


def write_secret(path: Path, data: bytes) -> None:
    """A file only you can read, from the moment it exists, in a folder only you can open."""
    SECRETS.mkdir(mode=0o700, exist_ok=True)
    os.chmod(SECRETS, 0o700)
    descriptor = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "wb") as f:
        f.write(data)
    os.chmod(path, 0o600)


def signing_key():
    """This trusted reviewer's signing key, made the first time: the servers accept only answers it signs."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    if not SIGNING_KEY.is_file():
        key = Ed25519PrivateKey.generate()
        write_secret(SIGNING_KEY, key.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw,
                                                    serialization.NoEncryption()))
    return Ed25519PrivateKey.from_private_bytes(SIGNING_KEY.read_bytes())


def public_key_line(login: str = "<your GitHub login>") -> str:
    import base64
    from cryptography.hazmat.primitives import serialization
    public = signing_key().public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return f'  {{ login = "{login}", public_key = "{base64.b64encode(public).decode()}" }},'


def sign(fingerprint: str, job: str, result: dict) -> str:
    import base64
    return base64.b64encode(signing_key().sign(desk.signed_text(fingerprint, job, result))).decode()


class Signed:
    """The changes (fingerprints) this computer has signed a review of, for a week, so it never signs one twice."""

    KEEP = 7 * 86400

    def __init__(self, path: Path, clock=time.time):
        self.path, self.clock, self.lock = path, clock, threading.Lock()

    def first(self, fingerprint: str) -> bool:
        """Record `fingerprint`; True if it wasn't signed before."""
        with self.lock:
            try:
                seen = json.loads(self.path.read_text())
            except (OSError, ValueError):
                seen = {}
            now = self.clock()
            seen = {f: at for f, at in seen.items() if isinstance(at, (int, float)) and now - at < self.KEEP}
            if fingerprint in seen:
                return False
            seen[fingerprint] = now
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(seen))
            return True


def show_public_key() -> int:
    print("Your reviewer's public key. A maintainer adds this line to `reviewers` under [desk] in "
          "Reviewer/reviewer.toml (with your GitHub login); the reviewer servers then accept answers you sign:\n")
    print(public_key_line())
    return 0


def set_token() -> int:
    """Ask for the review token (made on the Arena's Profile page) and keep it, readable only by you."""
    token = getpass.getpass("Your review token from PhyslibArena (it isn't shown as you paste it): ").strip()
    if not token.startswith("pfr_"):
        raise SystemExit("That isn't a review token: make one on your Profile page on PhyslibArena.")
    write_secret(TOKEN_FILE, (token + "\n").encode())
    print("Stored.")
    signing_key()
    print("Your signing key is in Writer/secrets too. Unless a maintainer already has it, give them this line for "
          "Reviewer/reviewer.toml (physlib-frontier review --public-key shows it again):\n")
    print(public_key_line())
    return 0


def git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-c", "credential.helper=", "-C", str(META), *args], capture_output=True,
                          text=True, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})


def out_of_date(branch: str = "main") -> str | None:
    """Why this clone isn't exactly the latest `main` with nothing edited, or None if it is."""
    if git("fetch", "--quiet", "origin", branch).returncode != 0:
        return "it couldn't check for the latest version (offline?)"
    head, latest = git("rev-parse", "HEAD").stdout.strip(), git("rev-parse", "FETCH_HEAD").stdout.strip()
    if not head or head != latest:
        return f"this copy ({head[:7]}) isn't the latest `{branch}` ({latest[:7]}): run physlib-frontier update"
    if git("status", "--porcelain", "--untracked-files=no").stdout.strip():
        return f"files in {META} have been edited: undo that (git -C {META} stash)"
    return None


class DeskClient:
    """The Arena's review desk, as this trusted reviewer (their review token)."""

    def __init__(self, arena_url: str, token: str):
        self.url, self.token = arena_url.rstrip("/"), token

    def call(self, path: str, body: dict | None = None):
        request = urllib.request.Request(self.url + "/api/desk/reviewer/" + path,
                                         data=json.dumps(body or {}, ensure_ascii=False).encode(), headers={
                                             "Authorization": f"Bearer {self.token}",
                                             "Content-Type": "application/json", "User-Agent": "physlib-frontier"})
        try:
            with desk.NO_REDIRECTS.open(request, timeout=60) as response:   # the token never follows a redirect
                return json.loads(response.read(4_000_000) or b"null")
        except urllib.error.HTTPError as error:
            try:
                why = json.loads(error.read(10_000)).get("error", "")
            except ValueError:
                why = ""
            if error.code == 401:
                raise Stop(why or "PhyslibArena doesn't accept this review token") from None
            raise RuntimeError(f"PhyslibArena refused (HTTP {error.code}): {why}") from None


def answer_for(job: dict, version: str, reviewer: local_review.LocalReview, backend: str, model: str) -> dict:
    """The AI checks of one job, as the server reads them (desk.check_result)."""
    payload = job["payload"]
    if desk.fingerprint(payload) != job.get("fingerprint") or payload.get("version") != version:
        return {"error": "the job doesn't match its fingerprint or this review version", "version": version}
    security_prompt, code_prompt = desk.prompts(META / "Reviewer" / "reviewer.toml")
    if payload.get("security_prompt") != security_prompt or payload.get("code_prompt") != code_prompt:
        return {"error": "the job's instructions aren't the reviewers' own", "version": version}
    problem = desk.pages_problem(payload.get("pages"))
    if problem:
        return {"error": problem, "version": version}
    # The server's own instructions and pages, exactly as the job carries them (the fingerprint covers them).
    reviewer.handbooks = payload["pages"]
    reviewer.code_prompt = payload["code_prompt"]
    reviewer.security_instructions = payload["security_prompt"]
    result = reviewer.run(payload["change"])
    if result["error"]:
        return {"error": result["error"], "version": version}
    pages: dict = {}
    for (handbook, page), entry in result["pages"].items():
        pages.setdefault(handbook, {})[page] = {"error": str(entry) or "no answer"} if isinstance(entry, Exception) \
            else {"applies": entry["applies"], "score": entry["score"], "points": entry["points"]}
    return {"version": version, "backend": backend, "model": model,
            "security": {"decision": result["security"]["decision"], "reason": result["security"].get("reason", "")},
            "pages": pages}


class Limits:
    """At most so many reviews an hour and a day (None: no limit)."""

    def __init__(self, per_hour: int | None = None, per_day: int | None = None, clock=time.time):
        self.per_hour, self.per_day, self.clock, self.done = per_hour, per_day, clock, []

    def reached(self) -> bool:
        now = self.clock()
        self.done = [t for t in self.done if now - t < 86400]
        return bool(self.per_day and len(self.done) >= self.per_day
                    or self.per_hour and sum(1 for t in self.done if now - t < 3600) >= self.per_hour)

    def count(self) -> None:
        self.done.append(self.clock())


def run(cfg: dict, reviewer_cfg: dict, backend: str, capacity: int, log, until=None, own_only: bool = False,
        limits: Limits | None = None) -> int:
    """Review for the servers until Ctrl-C (or until `until()` says so): 0 when stopped, 1 on a problem.
    With own_only, only changes this person uploaded. With limits, at most so many an hour or a day: at a
    limit it goes offline, so the servers don't wait for it, and comes back once it is under it."""
    limits = limits or Limits()
    if backend not in BACKENDS:
        raise SystemExit("Reviewing for the servers uses Claude, as the reviewers do: Claude Code (--agent claude) "
                         "or your Anthropic API key (--agent api).")
    if not TOKEN_FILE.is_file():
        raise SystemExit("No review token yet. Make one on your Profile page on PhyslibArena, then run "
                         "physlib-frontier review --set-token.")
    problem = out_of_date(BRANCH)
    if problem:
        raise SystemExit(f"Not reviewing: {problem}. Only the latest version may review.")
    client = DeskClient(cfg["arena"]["url"], TOKEN_FILE.read_text().strip())
    try:
        me = client.call("me")
    except Stop as why:
        raise SystemExit(f"Not reviewing: {why}.") from None
    version = desk.review_version(META / "Reviewer" / "reviewer.toml")
    model = reviewer_cfg["ai"]["model"]
    api_key = (SECRETS / "anthropic-api-key").read_text().strip() if backend == "api" else None
    limited = ", ".join(f"at most {n} {per}" for n, per in ((limits.per_hour, "an hour"), (limits.per_day, "a day"))
                        if n)
    log(f"Reviewing for the reviewer servers as trusted reviewer @{me['login']}"
        f"{', only your own changes' if own_only else ''}, up to {capacity} change(s) at a time"
        f"{', ' + limited if limited else ''}, with {model} "
        f"({'Claude Code' if backend == 'claude' else 'your Anthropic API key'}). "
        "Changes are read as text only; nothing of them runs here. Ctrl-C to stop.")

    stopping = threading.Event()

    def stay_online() -> None:
        while not stopping.is_set():
            try:
                # At a limit: paused, so the servers don't wait for this computer, while it finishes what it holds.
                client.call("online", {"capacity": capacity, "version": version, "own_only": own_only,
                                       "paused": limits.reached()})
            except Exception as error:  # noqa: BLE001 - tried again shortly
                log(f"Couldn't tell PhyslibArena you are online: {error}")
            stopping.wait(CHECK_IN_SECONDS)

    def do_job(job: dict) -> None:
        payload = job["payload"]
        log(f"Reviewing change {payload['change_number']}, patch set {payload['patch_set']}, for the reviewers: "
            "the security check and the code review.")
        # A fresh review for every job: nothing carries over from one to the next.
        reviewer = local_review.LocalReview(reviewer_cfg, backend, {}, api_key, log,
                                            parallel=cfg.get("review", {}).get("parallel", 20), writer_cfg=cfg)
        try:
            answer = answer_for(job, version, reviewer, backend, model)
        except Exception as error:  # noqa: BLE001 - the server then reviews it itself
            answer = {"error": f"the review failed here ({type(error).__name__}: {str(error)[:300]})",
                      "version": version}
        mine = desk.fingerprint(payload)
        if not answer.get("error") and not signed.first(mine):
            # Never sign the same change twice: a second job for it could be fishing for a different verdict.
            answer = {"error": "this computer has already reviewed exactly this change", "version": version}
        try:
            client.call("answer", {"id": job["id"], "fingerprint": mine, "result": answer,
                                   "signature": sign(mine, job["id"], answer)})
        except (RuntimeError, OSError, Stop) as error:
            log(f"Couldn't send the answer for change {payload['change_number']} ({error}); the server reviews it "
                "itself.")
            return
        if answer.get("error"):
            log(f"Change {payload['change_number']}: couldn't review it here ({answer['error']}); the server reviews "
                "it itself.")
        else:
            low = sum(1 for items in answer["pages"].values() for entry in items.values()
                      if entry.get("error") or entry.get("score", 5) < 5)
            log(f"Change {payload['change_number']}: security check {answer['security']['decision']}; {low} handbook "
                "page(s) below 5. Signed and sent; the server goes on with CI and votes.")

    working: list[threading.Thread] = []
    signed = Signed(SIGNED)
    signing_key()   # made now if need be, so a review never waits on it
    online = threading.Thread(target=stay_online, daemon=True)
    online.start()
    checked = time.monotonic()
    code = 0
    try:
        while until is None or not until():
            if time.monotonic() - checked > UP_TO_DATE_SECONDS:
                problem = out_of_date(BRANCH)
                if problem:
                    raise Stop(f"{problem}. Start it again to carry on with the latest version")
                checked = time.monotonic()
            working[:] = [thread for thread in working if thread.is_alive()]
            if limits.reached() or len(working) >= capacity:
                time.sleep(TAKE_EVERY_SECONDS)
                continue
            try:
                job = (client.call("take", {"version": version}) or {}).get("job")
            except (RuntimeError, OSError) as error:
                # The Arena is away, or the connection dropped: carry on once it's back. A job this computer
                # held lapses there, and the server reviews it itself.
                log(f"Couldn't reach PhyslibArena ({error}); trying again in a minute.")
                time.sleep(60)
                continue
            if not job:
                time.sleep(TAKE_EVERY_SECONDS)
                continue
            limits.count()
            thread = threading.Thread(target=do_job, args=(job,), daemon=True)
            thread.start()
            working.append(thread)
        # Done (write-review's change merged or was abandoned): finish the reviews under way first.
        for thread in working:
            thread.join(timeout=RESERVE_WAIT)
    except KeyboardInterrupt:
        log("Stopping; reviews under way are left to the servers.")
    except Stop as why:
        log(f"Stopped reviewing: {why}.")
        code = 1
    finally:
        stopping.set()
        try:
            client.call("offline")
        except Exception:  # noqa: BLE001 - the check-in lapses by itself
            pass
    return code


def write_and_review(argv: list[str], cfg: dict, reviewer_cfg: dict, backend: str, capacity: int, log) -> int:
    """`write-review`: write a change (`work`, in a separate process) and review it, and only it, for the
    servers in this one, so the two never share anything. Like `work`, one change by default, seen through
    review until it merges or is abandoned; with --loop, one after another until Ctrl-C."""
    if not TOKEN_FILE.is_file():
        raise SystemExit("write-review is for trusted reviewers: make a review token on your Profile page on "
                         "PhyslibArena, run physlib-frontier review --set-token, then try again. To write "
                         "without reviewing, use physlib-frontier work.")
    try:
        DeskClient(cfg["arena"]["url"], TOKEN_FILE.read_text().strip()).call("me")
    except Stop as why:
        raise SystemExit(f"write-review is for trusted reviewers ({why}). Use physlib-frontier work to write "
                         "without reviewing.") from None
    command = [sys.executable, str(WRITER / "writer" / "main.py"), "work", *argv]
    log("Writing in a separate process: " + " ".join(["work", *argv]))
    writer = subprocess.Popen(command, env={**os.environ})
    try:
        run(cfg, reviewer_cfg, backend, capacity, log, until=lambda: writer.poll() is not None, own_only=True)
    finally:
        if writer.poll() is None:
            writer.terminate()
            try:
                writer.wait(timeout=60)
            except subprocess.TimeoutExpired:
                writer.kill()
    return writer.returncode or 0
