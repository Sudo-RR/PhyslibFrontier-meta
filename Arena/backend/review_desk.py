"""The review desk: where reviewer servers hand a review's AI checks to trusted reviewers who are online.

A maintainer makes someone a trusted reviewer (the Maintainer page). They make a personal token on their
Profile page, which their writer (`physlib-frontier review`) uses to check in while it runs, take jobs, and
answer them. A reviewer server, with its own token (reviewer_keys.server_for), asks whether anyone is
online, posts a job (a change's security check and code review, with everything they read), and reads the
answer. The Arena only passes things along and keeps them for a day: the server checks every answer
(Reviewer/app/desk.py) and falls back to reviewing the change itself whenever anything is missing or wrong.

A check-in lasts ONLINE_SECONDS. A taken job is reserved for its reviewer for RESERVE_SECONDS. Tokens are
kept only as hashes, and shown once. Removing someone's trust deletes their token, takes them offline and
ends the jobs they hold.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import time
import uuid
from contextlib import closing
from pathlib import Path

ONLINE_SECONDS = 90
RESERVE_SECONDS = 20 * 60
KEEP_SECONDS = 24 * 3600
TOKEN_SECONDS = 90 * 24 * 3600   # a review token lasts 90 days; its owner makes a new one on their Profile page
MAX_CAPACITY = 4
MAX_OPEN_PER_SERVER = 20
MAX_PAGES = 80
# A job's and an answer's request bodies are allowed up to DESK_REQUEST_LIMIT bytes (under Caddy's 2 MB):
# the change (300,000 characters at most) and its handbook pages; other requests stay small.
DESK_REQUEST_LIMIT = 1_900_000
MAX_PAYLOAD = DESK_REQUEST_LIMIT
MAX_RESULT = 1_000_000
TOKEN_PREFIX = "pfr_"
VERSION = re.compile(r"[0-9a-f]{8,64}")
LOGIN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})")

SCHEMA = """
CREATE TABLE IF NOT EXISTS trusted_reviewers (
    login TEXT PRIMARY KEY COLLATE NOCASE,
    added_by TEXT NOT NULL,
    added_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS desk_tokens (
    token_hash TEXT PRIMARY KEY,
    login TEXT NOT NULL COLLATE NOCASE,
    created_at REAL NOT NULL,
    last_used REAL
);
CREATE TABLE IF NOT EXISTS desk_online (
    login TEXT PRIMARY KEY COLLATE NOCASE,
    capacity INTEGER NOT NULL,
    version TEXT NOT NULL,
    seen_at REAL NOT NULL,
    own_only INTEGER NOT NULL DEFAULT 0,  -- only reviews of changes they uploaded themselves
    paused INTEGER NOT NULL DEFAULT 0     -- at a limit of theirs: finishing what they hold, taking nothing new
);
CREATE TABLE IF NOT EXISTS desk_jobs (
    id TEXT PRIMARY KEY,
    server TEXT NOT NULL,
    change INTEGER NOT NULL,
    patch_set INTEGER NOT NULL,
    uploader TEXT NOT NULL,
    version TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    payload TEXT NOT NULL,
    created_at REAL NOT NULL,
    state TEXT NOT NULL,           -- open, reserved, done, lapsed, cancelled
    reviewer TEXT,
    reserved_at REAL,
    result TEXT,
    answer_fingerprint TEXT,
    signature TEXT,
    finished_at REAL
);
CREATE INDEX IF NOT EXISTS desk_jobs_state ON desk_jobs (state, created_at);
"""


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class ReviewDesk:
    def __init__(self, database: Path, clock=time.time, pinned=lambda: None):
        self.database = database
        self.clock = clock
        # The logins with a public key in reviewer.toml ([[desk.reviewers]]), lower-case, or None if unknown: the
        # reviewer servers accept answers only signed by those keys, so only those may go online.
        self.pinned = pinned
        with closing(self._connect()) as conn, conn:
            conn.executescript(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.database, timeout=10)
        conn.execute("PRAGMA secure_delete = ON")
        conn.row_factory = sqlite3.Row
        return conn

    # ------------------------------------------------------------ who is trusted (maintainers)

    def trusted(self) -> dict[str, dict]:
        """Every trusted reviewer, by login: who made them one and when, and whether they are online now."""
        now = self.clock()
        with closing(self._connect()) as conn:
            online = {row["login"].lower(): row for row in conn.execute("SELECT * FROM desk_online")}
            tokens = {row[0].lower() for row in conn.execute("SELECT login FROM desk_tokens")}
            pinned = self.pinned()
            return {row["login"]: {"added_by": row["added_by"], "added_at": row["added_at"],
                                   "has_token": row["login"].lower() in tokens,
                                   "has_key": pinned is None or row["login"].lower() in pinned,
                                   "online": row["login"].lower() in online
                                   and now - online[row["login"].lower()]["seen_at"] <= ONLINE_SECONDS}
                    for row in conn.execute("SELECT * FROM trusted_reviewers")}

    def is_trusted(self, login: str | None) -> bool:
        if not login:
            return False
        with closing(self._connect()) as conn:
            return conn.execute("SELECT 1 FROM trusted_reviewers WHERE login = ?", (login,)).fetchone() is not None

    def set_trusted(self, login: object, by: str, trusted: object) -> None:
        if not isinstance(login, str) or not LOGIN.fullmatch(login) or not isinstance(trusted, bool):
            raise ValueError("Give a GitHub login, and whether they are trusted.")
        with closing(self._connect()) as conn, conn:
            if trusted:
                conn.execute("INSERT OR IGNORE INTO trusted_reviewers VALUES (?, ?, ?)", (login, by, self.clock()))
                return
            conn.execute("DELETE FROM trusted_reviewers WHERE login = ?", (login,))
            conn.execute("DELETE FROM desk_tokens WHERE login = ?", (login,))
            conn.execute("DELETE FROM desk_online WHERE login = ?", (login,))
            conn.execute("UPDATE desk_jobs SET state = 'lapsed' WHERE state = 'reserved' AND reviewer = ? COLLATE NOCASE",
                         (login,))

    # ------------------------------------------------------------ a trusted reviewer's own token

    def new_token(self, login: str) -> str:
        """A new personal token for a trusted reviewer, replacing any they had. Shown once; kept as a hash."""
        if not self.is_trusted(login):
            raise PermissionError("Only trusted reviewers have a review token.")
        token = TOKEN_PREFIX + secrets.token_urlsafe(32)
        with closing(self._connect()) as conn, conn:
            conn.execute("DELETE FROM desk_tokens WHERE login = ?", (login,))
            conn.execute("INSERT INTO desk_tokens VALUES (?, ?, ?, NULL)", (digest(token), login, self.clock()))
        return token

    def delete_token(self, login: str) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute("DELETE FROM desk_tokens WHERE login = ?", (login,))
            conn.execute("DELETE FROM desk_online WHERE login = ?", (login,))

    def mine(self, login: str) -> dict:
        with closing(self._connect()) as conn:
            token = conn.execute("SELECT created_at, last_used FROM desk_tokens WHERE login = ?", (login,)).fetchone()
            done = conn.execute("SELECT COUNT(*) FROM desk_jobs WHERE reviewer = ? COLLATE NOCASE AND state = 'done'",
                                (login,)).fetchone()[0]
        pinned = self.pinned()
        return {"trusted": self.is_trusted(login), "has_token": token is not None,
                "has_key": pinned is None or login.lower() in pinned,
                "token_expires_at": token["created_at"] + TOKEN_SECONDS if token else None,
                "token_created_at": token["created_at"] if token else None,
                "token_last_used": token["last_used"] if token else None, "jobs_done_today": done}

    def reviewer_for(self, authorization: str | None) -> str | None:
        """The trusted reviewer whose token a request carries, or None."""
        token = (authorization or "").removeprefix("Bearer ").strip()
        if not token.startswith(TOKEN_PREFIX):
            return None
        hashed = digest(token)
        with closing(self._connect()) as conn, conn:
            row = conn.execute("SELECT t.token_hash, t.login, t.created_at FROM desk_tokens t JOIN trusted_reviewers r "
                               "ON r.login = t.login WHERE t.token_hash = ?", (hashed,)).fetchone()
            if row is None or not hmac.compare_digest(row["token_hash"], hashed) \
                    or self.clock() - row["created_at"] > TOKEN_SECONDS:
                return None
            conn.execute("UPDATE desk_tokens SET last_used = ? WHERE token_hash = ?", (self.clock(), hashed))
            return row["login"]

    # ------------------------------------------------------------ a trusted reviewer, online

    def check_in(self, login: str, capacity: object, version: object, own_only: object = False,
                 paused: object = False) -> None:
        if type(capacity) is not int or not 1 <= capacity <= MAX_CAPACITY:
            raise ValueError(f"Take from 1 to {MAX_CAPACITY} changes at a time.")
        if not isinstance(version, str) or not VERSION.fullmatch(version):
            raise ValueError("No review version.")
        if not isinstance(own_only, bool) or not isinstance(paused, bool):
            raise ValueError("own_only and paused are true or false.")
        pinned = self.pinned()
        if pinned is not None and login.lower() not in pinned:
            raise ValueError("Your public key isn't in Reviewer/reviewer.toml yet, so the reviewer servers can't "
                             "check your answers. Run physlib-frontier review --public-key and give a maintainer the "
                             "line it prints.")
        with closing(self._connect()) as conn, conn:
            conn.execute("INSERT INTO desk_online (login, capacity, version, seen_at, own_only, paused) VALUES "
                         "(?, ?, ?, ?, ?, ?) ON CONFLICT(login) DO UPDATE SET capacity = excluded.capacity, "
                         "version = excluded.version, seen_at = excluded.seen_at, own_only = excluded.own_only, "
                         "paused = excluded.paused", (login, capacity, version, self.clock(), int(own_only), int(paused)))

    def check_out(self, login: str) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute("DELETE FROM desk_online WHERE login = ?", (login,))
            conn.execute("UPDATE desk_jobs SET state = 'lapsed' WHERE state = 'reserved' AND reviewer = ? COLLATE NOCASE",
                         (login,))

    def _tidy(self, conn: sqlite3.Connection) -> None:
        now = self.clock()
        conn.execute("UPDATE desk_jobs SET state = 'lapsed' WHERE state = 'reserved' AND reserved_at < ?",
                     (now - RESERVE_SECONDS,))
        conn.execute("DELETE FROM desk_jobs WHERE created_at < ?", (now - KEEP_SECONDS,))
        conn.execute("DELETE FROM desk_online WHERE seen_at < ?", (now - ONLINE_SECONDS,))

    def _room(self, conn: sqlite3.Connection, version: str, login: str | None = None,
              uploader: str | None = None) -> list[str]:
        """Trusted reviewers online with this version and room for another job (only `login`, if given), who
        would take a change `uploader` uploaded (one reviewing only their own changes takes only theirs)."""
        now = self.clock()
        rows = conn.execute("SELECT o.login, o.capacity, o.own_only, o.paused, (SELECT COUNT(*) FROM desk_jobs j WHERE "
                            "j.state = 'reserved' AND j.reviewer = o.login COLLATE NOCASE) AS held FROM desk_online o "
                            "JOIN trusted_reviewers r ON r.login = o.login WHERE o.version = ? AND o.seen_at >= ?",
                            (version, now - ONLINE_SECONDS)).fetchall()
        return [row["login"] for row in rows if not row["paused"] and row["held"] < row["capacity"]
                and (login is None or row["login"].lower() == login.lower())
                and (uploader is None or not row["own_only"] or row["login"].lower() == uploader.lower())]

    def take(self, login: str, version: object) -> dict | None:
        """The oldest open job for this review version, reserved for this reviewer, or None."""
        if not isinstance(version, str) or not VERSION.fullmatch(version):
            raise ValueError("No review version.")
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")   # the room check and the reservation together, for two takes at once
            self._tidy(conn)
            if not self._room(conn, version, login):
                return None
            own_only = conn.execute("SELECT own_only FROM desk_online WHERE login = ?", (login,)).fetchone()
            if own_only and own_only[0]:
                row = conn.execute("SELECT * FROM desk_jobs WHERE state = 'open' AND version = ? AND uploader = ? "
                                   "COLLATE NOCASE ORDER BY created_at LIMIT 1", (version, login)).fetchone()
            else:
                row = conn.execute("SELECT * FROM desk_jobs WHERE state = 'open' AND version = ? ORDER BY created_at "
                                   "LIMIT 1", (version,)).fetchone()
            if row is None:
                return None
            if conn.execute("UPDATE desk_jobs SET state = 'reserved', reviewer = ?, reserved_at = ? "
                            "WHERE id = ? AND state = 'open'", (login, self.clock(), row["id"])).rowcount != 1:
                return None
        return {"id": row["id"], "fingerprint": row["fingerprint"], "payload": json.loads(row["payload"]),
                "uploader": row["uploader"], "reserved_seconds": RESERVE_SECONDS}

    def answer(self, login: str, job_id: object, fingerprint: object, result: object, signature: object = None) -> None:
        if not isinstance(job_id, str) or not isinstance(fingerprint, str) or not isinstance(result, dict) \
                or not isinstance(signature, str) or len(signature) > 200:
            raise ValueError("Give the job, its fingerprint, the result and its signature.")
        text = json.dumps(result, ensure_ascii=False)
        if len(text.encode()) > MAX_RESULT:
            raise ValueError("The result is too large.")
        with closing(self._connect()) as conn, conn:
            self._tidy(conn)
            if conn.execute("UPDATE desk_jobs SET state = 'done', result = ?, answer_fingerprint = ?, signature = ?, "
                            "finished_at = ? WHERE id = ? AND state = 'reserved' AND reviewer = ? COLLATE NOCASE",
                            (text, fingerprint, signature, self.clock(), job_id, login)).rowcount != 1:
                raise KeyError(job_id)

    # ------------------------------------------------------------ the reviewer servers

    def available(self, version: object, uploader: object = None) -> bool:
        """Whether a trusted reviewer would take a change `uploader` uploaded, with this review version, now."""
        if not isinstance(version, str) or not VERSION.fullmatch(version):
            return False
        with closing(self._connect()) as conn, conn:
            self._tidy(conn)
            return bool(self._room(conn, version, uploader=uploader if isinstance(uploader, str) else None))

    def post(self, server: str, payload: object, fingerprint: object, uploader: object) -> str:
        if not isinstance(payload, dict) or not isinstance(fingerprint, str) or not re.fullmatch(r"[0-9a-f]{64}", fingerprint):
            raise ValueError("Give the job and its fingerprint.")
        text = json.dumps(payload, ensure_ascii=False)
        if len(text.encode()) > MAX_PAYLOAD:
            raise ValueError("The job is too large.")
        change, patch_set, version = payload.get("change_number"), payload.get("patch_set"), payload.get("version")
        if type(change) is not int or type(patch_set) is not int or not isinstance(version, str) \
                or not VERSION.fullmatch(version):
            raise ValueError("The job has no change, patch set or version.")
        pages = payload.get("pages") or {}
        if not isinstance(pages, dict) or sum(len(p) for p in pages.values() if isinstance(p, dict)) > MAX_PAGES:
            raise ValueError("The job asks for too many handbook pages.")
        job_id = str(uuid.uuid4())
        with closing(self._connect()) as conn, conn:
            self._tidy(conn)
            # A newer job for the same change and server replaces any it still has open.
            conn.execute("UPDATE desk_jobs SET state = 'cancelled' WHERE server = ? AND change = ? AND state = 'open'",
                         (server, change))
            if conn.execute("SELECT COUNT(*) FROM desk_jobs WHERE server = ? AND state IN ('open', 'reserved')",
                            (server,)).fetchone()[0] >= MAX_OPEN_PER_SERVER:
                raise ValueError("This server has too many jobs waiting.")
            conn.execute("INSERT INTO desk_jobs (id, server, change, patch_set, uploader, version, fingerprint, payload, "
                         "created_at, state) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'open')",
                         (job_id, server, change, patch_set, str(uploader or "")[:64], version, fingerprint, text,
                          self.clock()))
        return job_id

    def status(self, server: str, job_id: object) -> dict:
        with closing(self._connect()) as conn, conn:
            self._tidy(conn)
            row = conn.execute("SELECT * FROM desk_jobs WHERE id = ? AND server = ?", (job_id, server)).fetchone()
        if row is None:
            return {"state": "missing"}
        return {"state": row["state"], "reviewer": row["reviewer"], "reserved_at": row["reserved_at"],
                "finished_at": row["finished_at"], "fingerprint": row["answer_fingerprint"],
                "signature": row["signature"],
                "result": json.loads(row["result"]) if row["result"] else None}

    def cancel(self, server: str, job_id: object) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute("UPDATE desk_jobs SET state = 'cancelled' WHERE id = ? AND server = ? AND state IN "
                         "('open', 'reserved')", (job_id, server))

    def forget(self, login: str) -> dict:
        """Deleting someone's account: their trust, token and check-in go."""
        with closing(self._connect()) as conn, conn:
            removed = conn.execute("DELETE FROM trusted_reviewers WHERE login = ?", (login,)).rowcount
            conn.execute("DELETE FROM desk_tokens WHERE login = ?", (login,))
            conn.execute("DELETE FROM desk_online WHERE login = ?", (login,))
            conn.execute("UPDATE desk_jobs SET state = 'lapsed' WHERE state = 'reserved' AND reviewer = ? COLLATE NOCASE",
                         (login,))
        return {"trusted_reviewer": removed}
