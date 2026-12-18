"""Bounded, read-only analysis of public merged Git objects.

No checkout, Lean execution, submodules, package URLs or repository scripts.
All source counts are syntactic estimates, not elaborated declarations.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import subprocess
import tempfile
import urllib.parse
from collections import Counter
from pathlib import Path

DEPTH = 256
MAX_FILES = 5000
MAX_BLOB = 2_000_000
MAX_BYTES = 32_000_000
ID = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?")
PAPER = re.compile(r"\d{4}\.\d{4,5}|[a-z][a-z-]*(?:\.[A-Z]{2})?_\d{7}")
# A question is Questions/<id>/Question.md. Before questions were called questions it was
# Goals/<id>/Goal.md; past revisions are read that way too.
QUESTION_FOLDERS = {"Questions": "Question.md", "Goals": "Goal.md"}


def question_path(parts):
    """("question", id) for a question's own file, ("evidence", id, name) for one of its evidence files, else None."""
    if len(parts) == 3 and QUESTION_FOLDERS.get(parts[0]) == parts[2] and ID.fullmatch(parts[1]):
        return ("question", parts[1])
    if len(parts) == 4 and parts[0] in QUESTION_FOLDERS and parts[2] == "Evidence":
        return ("evidence", parts[1], parts[3])
    return None
SHA = re.compile(r"[0-9a-f]{40}")
DECL = re.compile(r"(?m)^[ \t]*(?:(?:private|protected|noncomputable|unsafe|partial)\s+)*(def|abbrev|lemma|theorem|structure|class|inductive)\s")
IMPORT = re.compile(r"(?m)^[ \t]*(?:public\s+|private\s+)?import\s+([A-Za-z0-9_'.]+)")


def strip_comments(text):
    """Blank nested Lean comments and string literals, preserving newlines.

    This is a lexical approximation; syntax quotations, attributes and
    unusual identifiers can still defeat source-based counting.
    """
    out, i, depth = [], 0, 0
    string = False
    while i < len(text):
        pair = text[i:i+2]
        ch = text[i]
        if depth:
            if pair in ("/-", "-/"):
                depth += 1 if pair == "/-" else -1
                out.append("  ")
                i += 2
                continue
            out.append("\n" if ch == "\n" else " ")
        elif string:
            if ch == "\\" and i + 1 < len(text):
                out.append(" " + ("\n" if text[i+1] == "\n" else " "))
                i += 2
                continue
            if ch == '"':
                string = False
            out.append("\n" if ch == "\n" else " ")
        elif pair == "/-":
            depth = 1
            out.append("  ")
            i += 2
            continue
        elif pair == "--":
            end = text.find("\n", i)
            if end < 0:
                end = len(text)
            out.append(" " * (end - i))
            i = end
            continue
        elif ch == '"':
            string = True
            out.append(" ")
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def source_file(text):
    clean = strip_comments(text)
    counts = Counter(DECL.findall(clean))
    return {"lines": len(text.splitlines()),
            "definitions": counts["def"] + counts["abbrev"],
            "results": counts["lemma"] + counts["theorem"],
            "types": counts["structure"] + counts["class"] + counts["inductive"],
            "imports": sorted(set(IMPORT.findall(clean)))}


def inventory(paths, read):
    """Aggregate regular files from one immutable tree; read only selected blobs."""
    totals = Counter({"files": 0, "lines": 0, "definitions": 0, "results": 0, "types": 0})
    subjects, imports = {}, Counter()
    questions, directions, papers = set(), set(), set()
    evidence = {}
    links, invalid_links = 0, 0
    relations = Counter()
    approved_papers = {p.split("/")[1] for p in paths if len(p.split("/")) == 3
                       and p.startswith("Papers/") and p.endswith("/_defaults.json")
                       and PAPER.fullmatch(p.split("/")[1])}
    for path in sorted(paths):
        parts = path.split("/")
        if len(parts) >= 2 and parts[0] == "PhyslibFrontier" and path.endswith(".lean"):
            area = parts[1] if len(parts) > 2 else "Root"
            stats = source_file(read(path))
            row = subjects.setdefault(area, Counter())
            for key in ("lines", "definitions", "results", "types"):
                totals[key] += stats[key]
                row[key] += stats[key]
            totals["files"] += 1
            row["files"] += 1
            local = [m for m in stats["imports"] if m.startswith("PhyslibFrontier.")]
            imports.update(local)
        found = question_path(parts)
        if found and found[0] == "question":
            questions.add(found[1])
        elif found:
            evidence.setdefault(found[1], set()).add(found[2])
        if len(parts) == 2 and parts[0] == "Directions" and parts[1].endswith(".md") and ID.fullmatch(parts[1][:-3]):
            directions.add(parts[1])
        if len(parts) == 3 and parts[0] == "Papers" and PAPER.fullmatch(parts[1]):
            if parts[1] not in approved_papers:
                continue
            papers.add(parts[1])
            if parts[2] == "_defaults.json":
                continue
            if path.endswith((".json", ".jsonl")):
                try:
                    text = read(path)
                    records = ([json.loads(line) for line in text.splitlines() if line.strip()]
                               if path.endswith(".jsonl") else [json.loads(text)])
                    for record in records:
                        if isinstance(record, dict):
                            links += 1
                            relation = record.get("relation")
                            allowed = ("exactMatch", "closeMatch", "broadMatch", "narrowMatch",
                                       "hasPart", "relatedMatch", "isCitedBy", "noMatch")
                            relations[relation if relation in allowed else "unspecified"] += 1
                        else:
                            invalid_links += 1
                except (ValueError, UnicodeError):
                    invalid_links += 1
    states = Counter({"solution_evidence": 0, "partial_evidence": 0, "no_evidence": 0, "complete_evidence": 0})
    for question in questions:
        files = evidence.get(question, set())
        if {"Challenge.lean", "Solution.lean", "Basic.md"} <= files:
            states["complete_evidence"] += 1
        if "Solution.lean" in files:
            states["solution_evidence"] += 1
        elif files & {"Challenge.lean", "Solution.lean", "Basic.md"}:
            states["partial_evidence"] += 1
        else:
            states["no_evidence"] += 1
    return {"library": dict(totals), "subjects": {k: dict(v) for k, v in sorted(subjects.items())},
            "most_imported": dict(imports.most_common(15)),
            "literature_relations": dict(sorted(relations.items())),
            "science": {"questions": len(questions), **states, "directions": len(directions),
                        "papers": len(papers), "annotation_records": links,
                        "invalid_annotation_records_or_files": invalid_links}}


def question_files(paths):
    """Return active question IDs and IDs with Solution.lean, as used by the Writer."""
    questions, evidence = set(), {}
    for path in paths:
        found = question_path(path.split("/"))
        if found and found[0] == "question":
            questions.add(found[1])
        elif found:
            evidence.setdefault(found[1], set()).add(found[2])
    complete = {q for q in questions if "Solution.lean" in evidence.get(q, set())}
    return questions, complete


def question_transitions(snapshots, cutoff):
    """Observed file-presence transitions; never infer dates before the baseline."""
    previous_questions, previous_complete = set(), set()
    created, events, durations = {}, [], []
    missing_creation = 0
    for index, (stamp, questions, complete) in enumerate(snapshots):
        for question in previous_questions - questions:
            created.pop(question, None)
        if index:
            for question in questions - previous_questions:
                created[question] = stamp
            newly_complete = complete - previous_complete
            if stamp >= cutoff and newly_complete:
                events.append({"committed_at": dt.datetime.fromtimestamp(stamp, dt.timezone.utc).isoformat(),
                               "new_solution_evidence": len(newly_complete)})
                for question in newly_complete:
                    if question in created and created[question] <= stamp:
                        durations.append(stamp - created[question])
                    else:
                        missing_creation += 1
        previous_questions, previous_complete = questions, complete
    return {"events": events, "observed_completion_seconds": sorted(durations),
            "completion_events_missing_creation": missing_creation}


class Objects:
    def __init__(self, directory):
        self.directory = directory
        self.cache = {}
        self.bytes = 0

    def git(self, *args, data=None, timeout=45):
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"),
               "HOME": str(self.directory), "GIT_CONFIG_NOSYSTEM": "1",
               "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_GLOBAL": "/dev/null",
               "GIT_OPTIONAL_LOCKS": "0", "LC_ALL": "C"}
        result = subprocess.run(["git", "-c", "core.hooksPath=/dev/null",
                                 "-c", "protocol.file.allow=never",
                                 "-C", str(self.directory), *args], input=data,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                env=env, timeout=timeout, check=True)
        return result.stdout

    def question_snapshot(self, revision):
        raw = self.git("ls-tree", "-r", "-z", revision, "--", *QUESTION_FOLDERS)
        paths = []
        for record in raw.split(b"\0"):
            if record:
                meta, path = record.split(b"\t", 1)
                if meta.split()[0] in (b"100644", b"100755"):
                    paths.append(path.decode("utf-8"))
        if len(paths) > MAX_FILES:
            raise ValueError("Question inventory limit exceeded")
        return question_files(paths)

    def snapshot(self, revision):
        if not SHA.fullmatch(revision):
            raise ValueError("Invalid source revision")
        raw = self.git("ls-tree", "-r", "-l", "-z", revision, "--",
                       "PhyslibFrontier", *QUESTION_FOLDERS, "Directions", "Papers")
        files = {}
        for record in raw.split(b"\0"):
            if not record:
                continue
            meta, path = record.split(b"\t", 1)
            mode, kind, sha, size = meta.decode("ascii").split()
            if mode not in ("100644", "100755") or kind != "blob":
                continue
            name = path.decode("utf-8")
            files[name] = (sha, int(size))
        if len(files) > MAX_FILES:
            raise ValueError("Source file limit exceeded")

        needed = {}
        for name, (sha, size) in files.items():
            if ((name.startswith("PhyslibFrontier/") and name.endswith(".lean"))
                    or (name.startswith("Papers/") and name.endswith((".json", ".jsonl"))
                        and not name.endswith("/_defaults.json"))):
                if size > MAX_BLOB:
                    raise ValueError("Source blob limit exceeded")
                if sha not in self.cache:
                    needed[sha] = size
        if self.bytes + sum(needed.values()) > MAX_BYTES:
            raise ValueError("Source snapshot byte limit exceeded")
        if needed:
            raw = self.git("cat-file", "--batch", data=("".join(s + "\n" for s in needed)).encode("ascii"))
            offset = 0
            for sha, size in needed.items():
                end = raw.index(b"\n", offset)
                if raw[offset:end].decode("ascii") != f"{sha} blob {size}":
                    raise ValueError("Unexpected Git blob")
                start = end + 1
                if raw[start+size:start+size+1] != b"\n":
                    raise ValueError("Truncated Git blob")
                self.cache[sha] = raw[start:start+size].decode("utf-8")
                offset = start + size + 1
            self.bytes += sum(needed.values())
        return inventory(files, lambda path: self.cache[files[path][0]])


def collect(url, now, expected_revision=None):
    """Fetch only merged main; sample weekly trees within bounded first-parent history."""
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Expected anonymous HTTP Git URL")
    with tempfile.TemporaryDirectory(prefix="frontier-status-") as tmp:
        objects = Objects(Path(tmp))
        objects.git("init", "--bare", "--quiet")
        objects.git("fetch", "--quiet", "--depth", str(DEPTH), "--no-tags",
                    "--no-recurse-submodules", url, "refs/heads/main:refs/heads/main", timeout=90)
        head = objects.git("rev-parse", "refs/heads/main").decode().strip()
        if expected_revision is not None and head != expected_revision:
            raise ValueError("Main changed during collection")
        latest = objects.snapshot(head)
        entries = [(sha, int(stamp)) for sha, stamp in
                   (line.split() for line in objects.git("log", "--first-parent", "--format=%H %ct",
                                                         head).decode().splitlines())]
        cutoff = now.timestamp() - 30 * 86400
        # Select the last observed commit at or before each UTC weekly boundary.
        selected = {head}
        for days in (7, 14, 21, 28, 30):
            boundary = now.timestamp() - days * 86400
            match = next((sha for sha, stamp in entries if stamp <= boundary), None)
            if match:
                selected.add(match)
        history = []
        for sha, stamp in reversed(entries):
            if sha not in selected:
                continue
            data = latest if sha == head else objects.snapshot(sha)
            history.append({"revision": sha, "committed_at": dt.datetime.fromtimestamp(stamp, dt.timezone.utc).isoformat(),
                            **data["library"], "subjects": data["subjects"], **data["science"]})
        # Observed first-parent diffs in retained history, excluding shallow boundary.
        modified, added, deleted = Counter(), 0, 0
        for (sha, stamp), (parent, _) in zip(entries, entries[1:]):
            if stamp < cutoff:
                continue
            raw = objects.git("diff", "--numstat", "-z", "--no-renames", "--no-ext-diff", "--no-textconv",
                              parent, sha, "--", "PhyslibFrontier/")
            for record in raw.split(b"\0"):
                if not record:
                    continue
                a, d, path = record.decode("utf-8").split("\t", 2)
                if not path.endswith(".lean"):
                    continue
                modified[path] += 1
                if a.isdigit() and d.isdigit():
                    added += int(a)
                    deleted += int(d)
        question_history = [(stamp, *objects.question_snapshot(sha)) for sha, stamp in reversed(entries)]
        return {"revision": head, **latest, "history": history,
                "question_transitions": question_transitions(question_history, cutoff),
                "history_covers_30_days": bool(entries and entries[-1][1] <= cutoff),
                "history_shallow": (Path(tmp) / "shallow").exists(),
                "history_commit_count": len(entries), "lines_added_observed": added,
                "lines_removed_observed": deleted, "most_modified": dict(modified.most_common(15))}
