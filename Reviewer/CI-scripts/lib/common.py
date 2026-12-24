"""Shared helpers for the Python CI scripts.

The reviewer gives every CI script, read-only:

- `/ci-input/changed-files.txt`: the files the change adds or modifies, one per line.
- `/ci-input/source/`: the change's code, exactly as committed.
- `/ci-input/task.txt`: the task the change names on its `Task:` line, if any.
- `/ci-input/base/`: some files as they were before the change (05-static-security, 70-proof-golf).

The scripts lint the files in `/ci-input/source/`, not in `/work`, because
the build runs the change's code and could have modified `/work`.

To run a script on your own machine, point it at a checkout and a list of files:

    CI_SOURCE=path/to/PhyslibFrontier CI_CHANGED_FILES=changed.txt ./20-style
"""

from __future__ import annotations

import os
from pathlib import Path

SOURCE = Path(os.environ.get("CI_SOURCE", "/ci-input/source"))
CHANGED_FILES = Path(os.environ.get("CI_CHANGED_FILES", "/ci-input/changed-files.txt"))
TASK = Path(os.environ.get("CI_TASK", "/ci-input/task.txt"))

LIBRARY = "PhyslibFrontier"
ROOT_FILE = f"{LIBRARY}.lean"

RED, YELLOW, GREEN, BOLD, RESET = "\x1b[31m", "\x1b[33m", "\x1b[32m", "\x1b[1m", "\x1b[0m"


def changed_files() -> list[str]:
    """The files the change adds or modifies, relative to the root of the project."""
    return [line for line in CHANGED_FILES.read_text().splitlines() if line.strip()]


def task() -> str:
    """The task the change names, or "" if none is given."""
    try:
        return TASK.read_text().strip()
    except OSError:
        return ""


def changed_lean_files() -> list[str]:
    """The Lean files the change adds or modifies."""
    return [path for path in changed_files() if path.endswith(".lean") and (SOURCE / path).is_file()]


def changed_library_files() -> list[str]:
    """The changed Lean files of the library itself, under `PhyslibFrontier/`."""
    return [path for path in changed_lean_files() if path.startswith(f"{LIBRARY}/")]


def finish(name: str, errors: list[tuple[str, int, str]], hint: str = "") -> int:
    """Print the errors, as `file:line: message`, and return the exit code."""
    if not errors:
        print(f"{GREEN}{name}: no problems found in the changed files.{RESET}")
        return 0
    print(f"{BOLD}{RED}{name}: {len(errors)} problem{'s' if len(errors) != 1 else ''}{RESET}")
    if hint:
        print(f"{YELLOW}{hint}{RESET}")
    for path, line, message in errors:
        print(f"  {path}:{line}: {message}")
    return 1
