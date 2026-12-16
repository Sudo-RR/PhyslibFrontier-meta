"""Uses one API key, in a short-lived process of its own: the only place a key is ever in plain text.

The reviewer's main process never holds an API key: not a reviewer key people add on PhyslibArena
(reviewer_keys.py), not the server's own key, and not this server's private encryption key. For
each use, such as checking a key or running one stage of a review, it starts this file as a fresh
process (a new program, not a copy of the reviewer's memory) and passes it, on stdin, the key's
ciphertext, what to do, and what that needs. This process:

1. hardens itself before it reads anything secret: no core dumps (RLIMIT_CORE 0), no other process
   may read its memory or attach to it (PR_SET_DUMPABLE 0), and all its memory locked into RAM so
   none of it can be written to swap (mlockall). For a reviewer key it refuses to go on if any of
   these fails; the reviewer then uses its own key instead, if allowed;
2. reads this server's private key, decrypts the one key it was given (keys are encrypted in the
   browser: Arena/public/reviewer-key-encrypt.js has the format), and checks it still works with a
   free call (counting tokens);
3. makes the calls, and writes only their results to stdout: scores, points, the security verdict.

When it exits, the operating system takes back its memory, which Linux clears before giving to
anyone else. So a decrypted key exists only in this process's locked memory, for as long as one
stage of a review takes, and never on disk.

Run with `public` as its argument, it prints this server's public encryption key, making the key
pair the first time (`PRIVATE_KEY`, readable by this container's user only).
"""

from __future__ import annotations

import base64
import ctypes
import json
import os
import resource
import sys
from pathlib import Path

PRIVATE_KEY = Path(os.environ.get("REVIEWER_KEY_PRIVATE", "/data/reviewer-keys/private-key"))
OWN_KEY = Path("/run/secrets/anthropic-api-key")
VERSION = 1
X25519_LENGTH, MLKEM_CIPHERTEXT_LENGTH, NONCE_LENGTH = 32, 1088, 12
XWING_LABEL = b"\\.//^\\"
HKDF_INFO = b"physlib reviewer-key v1"
PR_SET_DUMPABLE, MCL_CURRENT, MCL_FUTURE = 4, 1, 2
# Locked memory this process needs room for: Python, the Anthropic SDK, and the code review's
# threads (with small stacks, and few malloc arenas: MALLOC_ARENA_MAX, set by reviewer_keys.py).
MIN_LOCKED = 1 << 30
THREAD_STACK = 2 << 20


def associated_data(key_id: str, owner: str, scope: str) -> bytes:
    """What a key is encrypted with besides itself (reviewer-key-encrypt.js's associatedData)."""
    return f"physlib reviewer-key v1\n{key_id}\n{owner.lower()}\n{scope}".encode()


def harden() -> list[str]:
    """Keep this process's memory off the disk and away from other processes. The problems, if any."""
    problems = []
    try:
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    except (OSError, ValueError) as error:
        problems.append(f"core dumps: {error}")
    try:
        libc = ctypes.CDLL(None, use_errno=True)
    except OSError as error:
        return [*problems, f"libc: {error}"]
    if not hasattr(libc, "prctl") or libc.prctl(PR_SET_DUMPABLE, 0, 0, 0, 0) != 0:
        problems.append(f"PR_SET_DUMPABLE: {os.strerror(ctypes.get_errno()) if hasattr(libc, 'prctl') else 'not Linux'}")
    soft, _ = resource.getrlimit(resource.RLIMIT_MEMLOCK)
    if soft != resource.RLIM_INFINITY and soft < MIN_LOCKED:
        # Locking would succeed now and then fail some allocation later, part way through a review.
        problems.append(f"mlockall: the memlock limit is {soft >> 20} MiB, under the {MIN_LOCKED >> 20} MiB needed "
                        "(the container's ulimits)")
    elif not hasattr(libc, "mlockall") or libc.mlockall(MCL_CURRENT | MCL_FUTURE) != 0:
        problems.append(f"mlockall: {os.strerror(ctypes.get_errno())} (the container needs a memlock limit)")
        if hasattr(libc, "munlockall"):
            libc.munlockall()   # a failed mlockall can leave MCL_FUTURE set, and every later allocation failing
    return problems


# ------------------------------------------------------------ the server's key pair

def public_key(path: Path | None = None) -> str:
    """This server's public encryption key, base64 of X25519 (32 bytes) || ML-KEM-768 (1184), making
    the key pair the first time."""
    from cryptography.hazmat.primitives.asymmetric import mlkem, x25519
    path = path or PRIVATE_KEY
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        os.chmod(path.parent, 0o700)
        secret = x25519.X25519PrivateKey.generate().private_bytes_raw() + \
            mlkem.MLKEM768PrivateKey.generate().private_bytes_raw()
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w") as file:
            file.write(base64.b64encode(secret).decode())
    x_private, m_private = _private(path)
    return base64.b64encode(x_private.public_key().public_bytes_raw()
                            + m_private.public_key().public_bytes_raw()).decode()


def _private(path: Path):
    from cryptography.hazmat.primitives.asymmetric import mlkem, x25519
    secret = base64.b64decode(path.read_text().strip())
    if len(secret) != 32 + 64:
        raise ValueError("the private key file is malformed")
    return x25519.X25519PrivateKey.from_private_bytes(secret[:32]), mlkem.MLKEM768PrivateKey.from_seed_bytes(secret[32:])


def decrypt(ciphertext: str, key_id: str, owner: str, scope: str, path: Path | None = None) -> str:
    """The API key in a ciphertext from reviewer-key-encrypt.js. Raises ValueError if it isn't one
    this server can read, or if its id, owner or scope were changed since it was encrypted."""
    import hashlib
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import x25519
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    data = base64.b64decode(ciphertext, validate=True)
    head = 1 + X25519_LENGTH + MLKEM_CIPHERTEXT_LENGTH + NONCE_LENGTH
    if len(data) <= head + 16 or data[0] != VERSION:
        raise ValueError("not a reviewer key ciphertext")
    ct_x = data[1:1 + X25519_LENGTH]
    ct_m = data[1 + X25519_LENGTH:1 + X25519_LENGTH + MLKEM_CIPHERTEXT_LENGTH]
    nonce, sealed = data[head - NONCE_LENGTH:head], data[head:]
    x_private, m_private = _private(path or PRIVATE_KEY)
    try:
        ss_m = m_private.decapsulate(ct_m)
        ss_x = x_private.exchange(x25519.X25519PublicKey.from_public_bytes(ct_x))
    except Exception as error:   # noqa: BLE001 - any failure here means the ciphertext is bad
        raise ValueError("not a reviewer key ciphertext") from error
    shared = hashlib.sha3_256(ss_m + ss_x + ct_x + x_private.public_key().public_bytes_raw() + XWING_LABEL).digest()
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=HKDF_INFO).derive(shared)
    try:
        return AESGCM(key).decrypt(nonce, sealed, associated_data(key_id, owner, scope)).decode()
    except (InvalidTag, UnicodeDecodeError) as error:
        raise ValueError("the key can't be decrypted here, or its owner or scope were changed") from error


# ------------------------------------------------------------ using it

def classify(error: Exception) -> tuple[str, str] | None:
    """Whether an API error is the key's fault: (state, message for its owner), or None."""
    import anthropic
    if isinstance(error, (anthropic.AuthenticationError, anthropic.PermissionDeniedError)):
        return "invalid", "Anthropic refused the key: it was revoked, is wrong, or can't use the model."
    if isinstance(error, anthropic.RateLimitError):
        return "rate_limited", "The key reached its rate limit at Anthropic; it rests for an hour."
    if isinstance(error, anthropic.BadRequestError) and "credit balance" in str(error).lower():
        return "out_of_credit", "The key's account is out of credit, or reached its spend limit; it is tried again later."
    return None


def run(request: dict) -> dict:
    """One use of one key: {"result": ...}, or {"key_problem": [state, message]}, {"unavailable": why},
    {"refused": why} (this process couldn't protect the key) or {"error": what}."""
    key = request["key"]
    problems = harden()
    if problems and key["kind"] == "reviewer-key":
        return {"refused": "; ".join(problems)}
    if key["kind"] == "own":
        api_key = OWN_KEY.read_text().strip()
    else:
        try:
            api_key = decrypt(key["ciphertext"], key["id"], key["owner"], key["scope"])
        except (ValueError, OSError) as error:
            return {"key_problem": ["unreadable", f"This reviewer couldn't decrypt the key ({error}); add it again."]}
    import threading
    threading.stack_size(THREAD_STACK)   # the code review's threads, in locked memory
    import anthropic
    from ai import AIReviewer, ReviewUnavailable
    cfg = request["cfg"]
    reviewer = AIReviewer(api_key, cfg)
    del api_key
    try:
        if key["kind"] == "reviewer-key" or request["op"] == "check":
            # A free call first: is the key still good?
            reviewer.client.messages.count_tokens(model=cfg["ai"]["model"],
                                                  messages=[{"role": "user", "content": "PhyslibFrontier key check"}])
        args = request.get("args") or {}
        if request["op"] == "check":
            return {"result": True}
        if request["op"] == "security":
            return {"result": reviewer.security_review(args["prompt"], args["change"])}
        if request["op"] == "pages":
            results = reviewer.review_pages(args["prompt"], args["handbooks"], args["change"])
            return {"result": [[handbook, page, {"unavailable": str(r)} if isinstance(r, ReviewUnavailable) else r]
                               for (handbook, page), r in results.items()]}
        return {"error": f"unknown operation {request['op']!r}"}
    except ReviewUnavailable as error:
        return {"unavailable": str(error)}
    except anthropic.APIError as error:
        problem = classify(error)
        if problem:
            return {"key_problem": list(problem)}
        return {"error": f"{type(error).__name__} from the Anthropic API"}


def main() -> int:
    if sys.argv[1:] == ["public"]:
        harden()   # the private key is read (and the first time, made) here too
        print(public_key())
        return 0
    try:
        outcome = run(json.loads(sys.stdin.read()))
    except Exception as error:   # noqa: BLE001 - say what failed, never with the key's value
        outcome = {"error": f"{type(error).__name__} in the key process"}
    sys.stdout.write(json.dumps(outcome))
    return 0


if __name__ == "__main__":
    sys.exit(main())
