"""The reviewers' AI checks, run on your own computer before uploading.

A change merges only if the reviewer's security check passes and every page
of the review handbooks scores 5. The writer holds itself to the same bar:
its agent reviews its own change with this module (the `review` tool) and
fixes what it finds, and the writer uploads only when a review of the final
change passes.

It is the reviewer's own review: the frames, schemas and scoring rule come
from Reviewer/app/ai.py, the instructions from Reviewer/Code-Review/Prompt.md
and Reviewer/Security-Checks/Prompt.md, the handbooks from
Reviewer/app/handbooks.py, and the model and effort from reviewer.toml. The
calls go through Claude Code on your subscription, or through your API key
with --agent api.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import claude_code

REVIEWER = Path(__file__).resolve().parent.parent.parent / "Reviewer"
_spec = importlib.util.spec_from_file_location("reviewer_ai", REVIEWER / "app" / "ai.py")
ai = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ai)


class LocalReview:
    def __init__(self, reviewer_cfg: dict, agent: str, handbooks: dict[str, dict[str, str]], api_key: str | None,
                 log=print):
        self.cfg = reviewer_cfg
        self.agent = agent
        self.handbooks = handbooks
        self.log = log
        self.code_prompt = (REVIEWER / reviewer_cfg["code_review"]["prompt"]).read_text()
        self.security_instructions = (REVIEWER / reviewer_cfg["security_review"]["prompt"]).read_text()
        self.api = ai.AIReviewer(api_key, reviewer_cfg) if agent == "api" else None

    # ------------------------------------------------------------ one model call, with Claude Code

    def _ask(self, system: str, text: str, schema: dict, effort: str) -> dict:
        claude = shutil.which("claude")
        if not claude:
            raise ai.ReviewUnavailable("Claude Code isn't installed")
        with tempfile.TemporaryDirectory(prefix="physlib-frontier-review-") as folder:
            (Path(folder) / "system.md").write_text(system)
            command = [claude, "-p", "--system-prompt-file", str(Path(folder) / "system.md"),
                       "--tools", "", "--strict-mcp-config", "--setting-sources", "", "--no-session-persistence",
                       "--model", self.cfg["ai"]["model"], "--effort", effort,
                       "--output-format", "json", "--json-schema", json.dumps(schema)]
            # The change goes on standard input: it can be far longer than a command line allows.
            result = subprocess.run(command, input=text, capture_output=True, text=True, cwd=folder,
                                    env=claude_code._subscription_env(), timeout=1800)
        try:
            answer = json.loads(result.stdout)
        except ValueError:
            limit = claude_code._usage_limit(result.stderr)
            if limit:
                raise limit from None
            raise ai.ReviewUnavailable(f"Claude Code gave no answer: {result.stderr.strip()[-300:]}") from None
        if answer.get("is_error") or not isinstance(answer.get("structured_output"), dict):
            limit = claude_code._usage_limit(str(answer.get("result", "")))
            if limit:
                raise limit
            raise ai.ReviewUnavailable(str(answer.get("result", "no answer"))[:300])
        return answer["structured_output"]

    # ------------------------------------------------------------ the two checks

    def security(self, change: str) -> dict:
        if self.api:
            return self.api.security_review(self.security_instructions, change)
        return self._ask(ai.security_prompt(self.security_instructions), change, ai.SECURITY_SCHEMA,
                         self.cfg["security_review"]["effort"])

    def page(self, handbook: str, page: str, text: str, change: str) -> dict:
        if self.api:
            return self.api.review_page(self.code_prompt, handbook, page, text, change)
        system, page_block = ai.page_prompt(self.code_prompt, handbook, page, text)
        return ai.page_result(lambda: self._ask(system, f"{change}\n\n{page_block}", ai.PAGE_SCHEMA,
                                                self.cfg["code_review"]["effort"]))

    def run(self, change: str) -> dict:
        """Both checks on a described change (ai.describe_change): {"passed", "security", "pages", "error"}."""
        if len(change) > self.cfg["ai"]["max_diff_characters"]:
            return {"passed": False, "security": None, "pages": {}, "error":
                    "The change is too large for the reviewers' automatic review; make it smaller."}
        try:
            security = self.security(change)
        except ai.ReviewUnavailable as error:
            return {"passed": False, "security": None, "pages": {}, "error": f"The security check gave no answer ({error})."}
        pages: dict[tuple[str, str], dict | Exception] = {}

        def one(key: tuple[str, str]) -> None:
            handbook, name = key
            try:
                pages[key] = self.page(handbook, name, self.handbooks[handbook][name], change)
            except ai.ReviewUnavailable as error:
                pages[key] = error

        keys = [(handbook, name) for handbook, items in self.handbooks.items() for name in sorted(items)]
        with ThreadPoolExecutor(max_workers=self.cfg["code_review"]["max_parallel"]) as pool:
            list(pool.map(one, keys))
        passed = security.get("decision") == "pass" and keys and \
            all(isinstance(r, dict) and r["score"] == 5 for r in pages.values())
        return {"passed": bool(passed), "security": security, "pages": pages, "error": None}


def distance(result: dict) -> int:
    """How far a review is from passing: the points missing to 5 on every page, more for a security
    block, a page with no score, or no review at all. The writer uses it to tell whether the agent is
    still making progress."""
    if result["error"]:
        return 1_000
    total = 50 if result["security"].get("decision") != "pass" else 0
    for page in result["pages"].values():
        total += 5 if isinstance(page, Exception) else 5 - page["score"]
    return total


def shortfall(result: dict) -> str:
    """What still keeps a review from passing, in one line."""
    if result["error"]:
        return result["error"]
    parts = [] if result["security"].get("decision") == "pass" else ["the security check blocks it"]
    for (handbook, name), page in sorted(result["pages"].items()):
        if isinstance(page, Exception):
            parts.append(f"{handbook} / {name} couldn't be scored")
        elif page["score"] < 5:
            parts.append(f"{handbook} / {name} scores {page['score']}/5")
    return "; ".join(parts) or "nothing"


def fingerprint(change: str) -> str:
    return hashlib.sha256(change.encode()).hexdigest()


def report(result: dict) -> str:
    """The review as the agent and you read it: every page's score, then what to fix."""
    if result["error"]:
        return f"Not passed: {result['error']}"
    security = result["security"]
    lines = [("PASSED: the reviewers' security check passes and every page scores 5."
              if result["passed"] else "NOT PASSED: the reviewers would send this change back."),
             f"Security check: {security['decision']}." + (f" {security['reason']}" if security["decision"] != "pass" else "")]
    by_handbook: dict[str, list[str]] = {}
    for (handbook, name), r in sorted(result["pages"].items()):
        score = "no score" if isinstance(r, Exception) else ("n/a" if not r["applies"] else f"{r['score']}/5")
        by_handbook.setdefault(handbook, []).append(f"{name} {score}")
    lines += [f"{handbook} handbook: " + ", ".join(items) for handbook, items in by_handbook.items()]
    low = [(key, r) for key, r in sorted(result["pages"].items()) if isinstance(r, Exception) or r["score"] < 5]
    if low:
        lines.append("\nTo reach 5:")
        for (handbook, name), r in low:
            if isinstance(r, Exception):
                lines.append(f"{handbook} / {name}: couldn't be scored ({r}).")
                continue
            lines.append(f"{handbook} / {name} ({r['score']}/5):")
            for point in r["points"]:
                where = f"{point['path']} line {point['line']}: " if point["path"] else ""
                lines.append(f"  - {where}{point['point']}")
    return "\n".join(lines)
