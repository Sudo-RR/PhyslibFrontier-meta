"""How changes are reviewed: the reviewers' handbooks, instructions and CI checks, for /api/reviewing.

Everything comes from the Reviewer folder of the PhyslibFrontier-meta
checkout the Arena runs from (mounted read-only into the container), so the
page shows exactly what the reviewer servers and the writers use, and changes
when `main` does. Physlib's own handbook pages are downloaded the way the
reviewers download them (Reviewer/app/handbooks.py). Nothing here is secret:
it is all in public repositories.
"""

from __future__ import annotations

import importlib.util
import re
import threading
import time
import tomllib
from pathlib import Path

META_REPO = "https://github.com/physlib-community/PhyslibFrontier-meta"
META_BRANCH = "main"
CACHE_SECONDS = 600
PAGE_LIMIT = 200_000

# Which changes each handbook is used for, by the `works_on` of their task.
USED_FOR = {None: "every change", "question": "changes for a question", "direction": "changes applying a direction",
            "paper": "changes linking a paper"}
CI_ROW = re.compile(r"^\|\s*`([^`]+)`\s*\|\s*(.+?)\s*\|\s*(.*?)\s*\|\s*$")


class Reviewing:
    def __init__(self, reviewer_dir: Path | None, data_dir: Path, clock=time.monotonic, log=print):
        self.reviewer_dir = reviewer_dir
        self.data_dir = data_dir
        self.clock = clock
        self.log = log
        self._lock = threading.Lock()
        self._cached: dict | None = None
        self._at = 0.0

    def info(self) -> dict:
        if self.reviewer_dir is None or not (self.reviewer_dir / "reviewer.toml").is_file():
            return {"available": False}
        with self._lock:
            if self._cached is None or self.clock() - self._at > CACHE_SECONDS:
                self._cached = self._build()
                self._at = self.clock()
            return self._cached

    # ------------------------------------------------------------ reading the Reviewer folder

    def _text(self, relative: str) -> str:
        path = self.reviewer_dir / relative
        if path.is_symlink() or not path.is_file():
            return ""
        return path.read_text(encoding="utf-8")[:PAGE_LIMIT]

    def _meta_url(self, relative: str, edit: bool = False) -> str:
        return f"{META_REPO}/{'edit' if edit else 'blob'}/{META_BRANCH}/Reviewer/{relative}"

    def _build(self) -> dict:
        cfg = tomllib.loads(self._text("reviewer.toml"))
        code_review = cfg["code_review"]
        spec = importlib.util.spec_from_file_location("reviewer_handbooks", self.reviewer_dir / "app" / "handbooks.py")
        handbooks = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(handbooks)
        checkout = self.data_dir / "physlib-handbook"
        handbooks.refresh_physlib(code_review, checkout, self.log)
        physlib = handbooks.physlib_pages(code_review, checkout, self.log)
        physlib_repo = code_review["handbook_repo"].removesuffix(".git")
        physlib_branch = _current_branch(checkout) or "master"

        result_handbooks = []
        for handbook in code_review.get("handbook", []):
            folder = handbook["folder"]
            local = {p.name: p for p in sorted((self.reviewer_dir / folder).glob("*.md"))
                     if p.name != "README.md" and not p.is_symlink()}
            pages = []
            if handbook.get("with_physlib"):
                for name, text in sorted(physlib.items()):
                    if name in local:
                        continue
                    path = f"{code_review['handbook_path']}/{name}"
                    pages.append({"name": name, "source": "physlib", "text": text[:PAGE_LIMIT],
                                  "url": f"{physlib_repo}/blob/{physlib_branch}/{path}",
                                  "edit_url": f"{physlib_repo}/edit/{physlib_branch}/{path}"})
            for name, path in local.items():
                relative = f"{folder}/{name}"
                replaces = handbook.get("with_physlib") and _upstream_has(checkout, code_review, name)
                pages.append({"name": name, "source": "replaces" if replaces else "frontier",
                              "text": self._text(relative), "url": self._meta_url(relative),
                              "edit_url": self._meta_url(relative, edit=True)})
            pages.sort(key=lambda page: page["name"])
            result_handbooks.append({
                "name": handbook["name"], "used_for": USED_FOR.get(handbook.get("works_on"), "some changes"),
                "with_physlib": bool(handbook.get("with_physlib")), "folder_url": self._meta_url(folder),
                "pages": pages})

        return {
            "available": True,
            "meta_repo": META_REPO,
            "physlib_handbook_url": f"{physlib_repo}/tree/{physlib_branch}/{code_review['handbook_path']}",
            "physlib_exclude": code_review.get("physlib_exclude", []),
            "handbooks": result_handbooks,
            "model": cfg.get("ai", {}).get("model"),
            "prompts": [
                {"name": "Code review", "text": self._text(code_review["prompt"]),
                 "url": self._meta_url(code_review["prompt"]), "edit_url": self._meta_url(code_review["prompt"], True)},
                {"name": "Security check", "text": self._text(cfg["security_review"]["prompt"]),
                 "url": self._meta_url(cfg["security_review"]["prompt"]),
                 "edit_url": self._meta_url(cfg["security_review"]["prompt"], True)},
            ],
            "ci": self._ci(),
            "ci_url": self._meta_url("CI-scripts"),
            "settings_url": self._meta_url("reviewer.toml"),
            "abandon_after_days": cfg.get("gerrit", {}).get("abandon_after_days"),
        }

    def _ci(self) -> list[dict]:
        """The CI checks in the order they run, with what each checks (from CI-scripts/README.md)."""
        described = {}
        for line in self._text("CI-scripts/README.md").splitlines():
            match = CI_ROW.match(line)
            if match:
                described[match[1]] = (match[2], match[3])
        folder = self.reviewer_dir / "CI-scripts"
        checks = [{"name": "build", "checks": "The project builds, with no warnings at all, so no `sorry`.",
                   "origin": "", "url": self._meta_url("reviewer.toml")}]
        for path in sorted(folder.iterdir()) if folder.is_dir() else []:
            if path.is_file() and not path.is_symlink() and path.stat().st_mode & 0o111:
                what, origin = described.get(path.name, ("", ""))
                checks.append({"name": path.name, "checks": what, "origin": origin,
                               "url": self._meta_url(f"CI-scripts/{path.name}")})
        return checks


def _current_branch(checkout: Path) -> str | None:
    head = checkout / ".git" / "HEAD"
    try:
        text = head.read_text().strip()
    except OSError:
        return None
    return text.removeprefix("ref: refs/heads/") if text.startswith("ref: ") else None


def _upstream_has(checkout: Path, code_review: dict, name: str) -> bool:
    """Whether Physlib's handbook has a page of this name (excluded pages included)."""
    return (checkout / code_review["handbook_path"] / name).is_file()
