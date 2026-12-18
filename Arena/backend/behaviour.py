"""What each part of PhyslibFrontier does, situation by situation, for /api/behaviour.

The Behaviour folder of the PhyslibFrontier-meta checkout the Arena runs from (mounted read-only into
the container) holds one Gherkin feature file per part: Writer.feature, Reviewer.feature and
Core.feature. Every step in them is checked by a test against that part's real code
(`<part>/tests/test_behaviour.py`), so the page shows what the system really does, and changes when
`main` does. Nothing here is secret: it is all in a public repository.

<Part>Commands.toml, when there is one (WriterCommands.toml), is a table of that part's commands at a
glance, shown above its scenarios; Writer/tests/test_commands.py checks it against the writer.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

META_REPO = "https://github.com/physlib-community/PhyslibFrontier-meta"
META_BRANCH = "main"
FILE_LIMIT = 200_000
ORDER = ("Writer", "Reviewer", "Core")
WHAT = {"Writer": "the AI agent people run on their own computers to make changes",
        "Reviewer": "the trusted servers that check each change and vote on it",
        "Core": "the Gerrit server that holds the code and every change"}
STEP_WORDS = ("Given", "When", "Then", "And", "But")


def parse(text: str) -> dict:
    """A feature file as a feature with its description, background and rules of scenarios.

    Scenarios before the first `Rule` go in a rule with no name. Comment lines are left out;
    any other line that isn't a keyword or a step is description, for people."""
    feature = {"name": "", "description": [], "background": [], "rules": []}
    rule = None
    holder = feature          # what a description line belongs to
    steps = None              # where a step line goes
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        keyword, colon, rest = line.partition(":")
        if colon and keyword == "Feature":
            feature["name"], holder, steps = rest.strip(), feature, None
        elif colon and keyword == "Rule":
            rule = {"name": rest.strip(), "description": [], "background": [], "scenarios": []}
            feature["rules"].append(rule)
            holder, steps = rule, None
        elif colon and keyword == "Background":
            steps = (rule or feature)["background"]
            holder = None
        elif colon and keyword in ("Scenario", "Example"):
            if rule is None:
                rule = {"name": "", "description": [], "background": [], "scenarios": []}
                feature["rules"].append(rule)
            scenario = {"name": rest.strip(), "steps": []}
            rule["scenarios"].append(scenario)
            holder, steps = None, scenario["steps"]
        elif line.split(" ", 1)[0] in STEP_WORDS and steps is not None:
            word, _, step = line.partition(" ")
            steps.append({"keyword": word, "text": step.strip()})
        elif holder is not None:
            holder["description"].append(line)
    for part in [feature, *feature["rules"]]:
        part["description"] = " ".join(part["description"])
    return feature


class Behaviour:
    def __init__(self, behaviour_dir: Path | None):
        self.behaviour_dir = behaviour_dir

    @staticmethod
    def _commands(path: Path) -> dict | None:
        """A part's table of commands ({title, intro, command: [...], note: [...]}), or None."""
        if not path.is_file() or path.is_symlink():
            return None
        try:
            table = tomllib.loads(path.read_text(encoding="utf-8")[:FILE_LIMIT])
        except (OSError, tomllib.TOMLDecodeError):
            return None
        relative = f"Behaviour/{path.name}"
        return {"title": str(table.get("title", "Commands")), "intro": str(table.get("intro", "")),
                "commands": [{"command": str(c.get("command", "")), "also": str(c.get("also", "")),
                              "does": str(c.get("does", "")), "stops": str(c.get("stops", "")),
                              "rules": [str(r) for r in c.get("rules", [])]} for c in table.get("command", [])],
                "notes": [{"title": str(n.get("title", "")), "text": [str(x) for x in n.get("text", [])],
                           "rules": [str(r) for r in n.get("rules", [])]} for n in table.get("note", [])],
                "url": f"{META_REPO}/blob/{META_BRANCH}/{relative}",
                "edit_url": f"{META_REPO}/edit/{META_BRANCH}/{relative}"}

    def info(self) -> dict:
        folder = self.behaviour_dir
        if folder is None or not folder.is_dir():
            return {"available": False}
        files = {p.stem: p for p in folder.glob("*.feature") if p.is_file() and not p.is_symlink()}
        parts = [name for name in ORDER if name in files] + sorted(set(files) - set(ORDER))
        features = []
        for part in parts:
            relative = f"Behaviour/{part}.feature"
            feature = parse(files[part].read_text(encoding="utf-8")[:FILE_LIMIT])
            feature.update({
                "commands": self._commands(folder / f"{part}Commands.toml"),
                "part": part, "what": WHAT.get(part, ""),
                "scenario_count": sum(len(rule["scenarios"]) for rule in feature["rules"]),
                "url": f"{META_REPO}/blob/{META_BRANCH}/{relative}",
                "edit_url": f"{META_REPO}/edit/{META_BRANCH}/{relative}",
                "tests_url": f"{META_REPO}/blob/{META_BRANCH}/{part}/tests/test_behaviour.py",
            })
            features.append(feature)
        return {"available": bool(features), "features": features,
                "folder_url": f"{META_REPO}/tree/{META_BRANCH}/Behaviour",
                "checks_url": f"{META_REPO}/actions/workflows/server-scripts.yml"}
