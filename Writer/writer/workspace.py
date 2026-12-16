"""The writer's copy of PhyslibFrontier, and getting a change to the Core server.

The project folder (the workspace) is mounted into the sandbox, so anything in
it may have been written by code the agent ran. So the writer:

- keeps git's own folder outside the workspace and always names it, so a
  `.git` planted in the workspace is never used;
- turns off git hooks and fsmonitor for every git command;
- refuses to read or write any path that leads outside the workspace, for
  example through a symlink.
"""

from __future__ import annotations

import fnmatch
import hashlib
import os
import re
import shutil
import subprocess
import uuid
from pathlib import Path

GIT_SAFETY = ["-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false",
              "-c", "core.symlinks=true", "-c", "protocol.allow=never",
              "-c", "protocol.https.allow=always", "-c", "protocol.http.allow=always",
              # Don't let a system credential helper (keychain, store) keep the
              # Gerrit password outside Writer/secrets.
              "-c", "credential.helper="]


class PathError(Exception):
    """A path the agent may not read or write."""


class Workspace:
    def __init__(self, data: Path):
        self.git_dir = data / "git"
        self.root = data / "workspace"
        self.data = data

    def git(self, *args: str, stdin: str | None = None, env: dict | None = None) -> str:
        result = subprocess.run(
            ["git", *GIT_SAFETY, f"--git-dir={self.git_dir}", f"--work-tree={self.root}", *args],
            input=stdin, capture_output=True, text=True, env={**os.environ, "GIT_TERMINAL_PROMPT": "0", **(env or {})})
        if result.returncode != 0:
            raise RuntimeError(f"git {args[0]} failed: {result.stderr.strip()}")
        return result.stdout

    # ------------------------------------------------------------ starting a run

    def reset(self, url: str, branch: str) -> str:
        """Make the workspace exactly the Core server's latest code. Returns its commit."""
        self.root.mkdir(parents=True, exist_ok=True)
        if not (self.git_dir / "HEAD").exists():
            self.git("init", "-q")
        self.git("fetch", "-q", "--no-tags", url, f"+refs/heads/{branch}:refs/remotes/core/{branch}")
        planted = self.root / ".git"
        if planted.is_symlink() or planted.is_file():
            planted.unlink()
        elif planted.is_dir():
            shutil.rmtree(planted)
        self.git("checkout", "-q", "-f", "--detach", f"core/{branch}")
        # Remove everything git doesn't track, except ignored files such as .lake, the build.
        self.git("clean", "-q", "-ffd")
        return self.git("rev-parse", "HEAD").strip()

    def reset_to_change(self, url: str, branch: str, ref: str) -> tuple[str, str]:
        """Make the workspace exactly a change's latest patch set (ref, e.g. refs/changes/21/21/2).

        Also fetches the branch, for reading goals and directions from it.
        Returns (the patch set's commit, its parent).
        """
        if not re.fullmatch(r"refs/changes/\d{2}/\d+/\d+", ref):
            raise ValueError(f"Not a change ref: {ref}")
        self.reset(url, branch)
        self.git("fetch", "-q", "--no-tags", url, f"+{ref}:refs/remotes/core/change")
        self.git("checkout", "-q", "-f", "--detach", "core/change")
        self.git("clean", "-q", "-ffd")
        head = self.git("rev-parse", "HEAD").strip()
        return head, self.git("rev-parse", "HEAD~1").strip()

    def committed_file(self, rev: str, path: str) -> str | None:
        """A regular file's text as committed at rev, or None. Read through git, so no link is followed."""
        entry = self.git("ls-tree", rev, "--", path).split()
        if len(entry) < 2 or entry[1] != "blob" or entry[0] not in ("100644", "100755"):
            return None
        return self.git("show", f"{rev}:{path}")

    def committed_names(self, rev: str, folder: str) -> list[str]:
        """The names directly inside a committed folder, sorted."""
        listing = self.git("ls-tree", "--name-only", rev, "--", folder.rstrip("/") + "/")
        return sorted(line.rsplit("/", 1)[-1] for line in listing.splitlines() if line)

    # ------------------------------------------------------------ paths

    def path(self, relative: str) -> Path:
        """The workspace path for `relative`, refusing anything that leads outside it."""
        root = self.root.resolve()
        path = (root / relative.removeprefix("./")).resolve()
        if path != root and root not in path.parents:
            raise PathError(f"`{relative}` is outside the project.")
        if ".git" in path.relative_to(root).parts:
            raise PathError("The writer doesn't let the agent touch `.git`.")
        return path

    def relative(self, path: Path) -> str:
        return path.relative_to(self.root.resolve()).as_posix()

    # ------------------------------------------------------------ what changed

    def changes(self, base: str) -> tuple[list[str], list[str]]:
        """The files changed since `base`: (added or modified, deleted)."""
        self.git("add", "-A", "--intent-to-add", ".")
        changed, deleted = [], []
        for line in self.git("diff", "--name-status", "--no-renames", base).splitlines():
            status, path = line.split("\t", 1)
            (deleted if status == "D" else changed).append(path)
        self.git("reset", "-q")
        return sorted(changed), sorted(deleted)

    def diff(self, base: str, context: int, files: list[str]) -> str:
        """The change since `base`, in these files, as the reviewers' AI checks read it (new files included)."""
        if not files:
            return ""
        self.git("add", "-A", "--intent-to-add", ".")
        try:
            return self.git("diff", f"-U{context}", "--no-color", "--no-ext-diff", "--no-textconv",
                            "--no-renames", base, "--", *files)
        finally:
            self.git("reset", "-q")

    def prepare_ci_input(self, base: str, dest: Path, task_id: str) -> None:
        """What the reviewer gives the CI scripts: the changed files, the task, and a copy of the code."""
        if dest.exists():
            shutil.rmtree(dest)
        source = dest / "source"
        source.mkdir(parents=True)
        files = self.git("ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0")
        for relative in filter(None, files):
            src = self.root / relative
            if not (src.exists() or src.is_symlink()):
                continue
            target = source / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, target, follow_symlinks=False)
        changed, _ = self.changes(base)
        (dest / "changed-files.txt").write_text("".join(f"{path}\n" for path in changed))
        (dest / "task.txt").write_text(f"{task_id}\n")

    # ------------------------------------------------------------ uploading

    def commit(self, files: list[str], message: str, name: str, email: str) -> str:
        """Commit the files, with a new Change-Id unless the message already has one (a claim's)."""
        if not files:   # `git add -A --` with no paths would stage everything
            raise ValueError("Nothing to commit: no files were given.")
        if not re.search(r"^Change-Id: I[0-9a-f]{40}$", message, re.MULTILINE):
            message = f"{message.rstrip()}\n\nChange-Id: I{hashlib.sha1(uuid.uuid4().bytes).hexdigest()}"
        self.git("add", "-A", "--", *files)
        self.git("-c", f"user.name={name}", "-c", f"user.email={email}",
                 "commit", "-q", "--no-verify", "-F", "-", stdin=f"{message.rstrip()}\n")
        return self.git("rev-parse", "HEAD").strip()

    def amend(self, base: str, files: list[str], message: str, name: str, email: str) -> str:
        """Replace the checked-out patch set with a new one: same parent (`base`), same Change-Id (in message).

        The new patch set is exactly the parent plus `files` as they are now (changed, added or
        deleted), as `changes(base)` lists them. So the staging area starts from the parent, not the
        previous patch set: otherwise what an earlier patch set added and this one deletes, or edited
        and this one puts back as it was, matches the parent, isn't listed, and would be carried over."""
        if not files:   # `git add -A --` with no paths would stage everything
            raise ValueError("Nothing to commit: no files were given.")
        self.git("read-tree", base)
        self.git("add", "-A", "--", *files)
        self.git("-c", f"user.name={name}", "-c", f"user.email={email}",
                 "commit", "-q", "--amend", "--no-verify", "-F", "-", stdin=message.rstrip() + "\n")
        return self.git("rev-parse", "HEAD").strip()

    def push(self, url: str, user: str, password_file: Path, branch: str, ready: bool = False) -> str:
        """Upload HEAD for review (`ready`: also mark a work-in-progress change ready for review).
        The password reaches git through a helper, never a command line."""
        askpass = self.data / "askpass.sh"
        askpass.write_text(f'#!/bin/sh\ncat "{password_file}"\n')
        askpass.chmod(0o700)
        scheme, rest = url.split("://", 1)
        authenticated = f"{scheme}://{user}@{rest}"
        result = subprocess.run(
            ["git", *GIT_SAFETY, f"--git-dir={self.git_dir}", "push", authenticated,
             f"HEAD:refs/for/{branch}" + ("%ready" if ready else "")],
            capture_output=True, text=True,
            env={**os.environ, "GIT_ASKPASS": str(askpass), "GIT_TERMINAL_PROMPT": "0"})
        if result.returncode != 0:
            raise RuntimeError(f"Upload failed:\n{result.stderr.strip()}")
        return result.stderr


def allowed(path: str, permissions: list[str], goal: str | None = None, direction: str | None = None,
            paper: str | None = None) -> bool:
    """Whether the task's permissions let it change `path`. Same rule as the reviewers' task_allows."""
    for pattern in permissions:
        pattern = pattern.removeprefix("./")
        for placeholder, value in (("<specific-goal>", goal), ("<specific-direction>", direction),
                                   ("<specific-paper>", paper)):
            if placeholder in pattern:
                if not value:
                    break
                pattern = pattern.replace(placeholder, value)
        else:
            if fnmatch.fnmatchcase(path, pattern):
                return True
    return False
