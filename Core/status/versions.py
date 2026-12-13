"""Read configured dependency versions from one immutable Gerrit main revision."""
from __future__ import annotations

import base64
import json
import re
import urllib.parse

SHA = re.compile(r"[0-9a-f]{40}")
MAX_FILE_BYTES = 256 * 1024


def pinned_versions(get_json, get_bytes, project, previous=None):
    """The injected readers make REST parsing independently testable.

    Never build the repository or follow package URLs from its manifest.
    """
    root = "/projects/" + urllib.parse.quote(project, safe="")
    revision = get_json(root + "/branches/main")["revision"]
    if not isinstance(revision, str) or not SHA.fullmatch(revision):
        raise ValueError("Invalid main revision")
    if previous and previous.get("revision") == revision:
        return {key: previous[key] for key in ("revision", "lean", "mathlib", "physlib")}

    def read(name):
        path = f"{root}/commits/{revision}/files/{urllib.parse.quote(name, safe='')}/content"
        encoded = get_bytes(path, MAX_FILE_BYTES)
        return base64.b64decode(b"".join(encoded.split()), validate=True).decode("utf-8")

    lean = read("lean-toolchain").strip()
    if not lean or len(lean) > 200 or "\n" in lean or "\r" in lean:
        raise ValueError("Invalid toolchain configuration")
    packages = json.loads(read("lake-manifest.json"))["packages"]
    pins = {}
    for package in packages:
        name = package.get("name", "").lower()
        if name in ("mathlib", "physlib"):
            rev = package.get("rev", "")
            if name in pins or not isinstance(rev, str) or not SHA.fullmatch(rev):
                raise ValueError("Invalid dependency pin")
            pins[name] = rev
    return {"revision": revision, "lean": lean, "mathlib": pins.get("mathlib"),
            "physlib": pins.get("physlib")}
