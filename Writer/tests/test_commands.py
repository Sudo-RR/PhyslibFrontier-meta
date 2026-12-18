"""The table of `work` commands on PhyslibArena's How it behaves page (Behaviour/WriterCommands.toml).

The table is the only copy, so it must not name an option the writer doesn't have, or a rule of
Writer.feature that doesn't exist. Run from Writer/: python3 -m unittest discover -s tests
"""

import re
import tomllib
import unittest
from pathlib import Path

WRITER = Path(__file__).resolve().parent.parent
BEHAVIOUR = WRITER.parent / "Behaviour"
TABLE = tomllib.loads((BEHAVIOUR / "WriterCommands.toml").read_text(encoding="utf-8"))
OPTIONS = set(re.findall(r'add_argument\("(--[a-z-]+)"', (WRITER / "writer" / "main.py").read_text(encoding="utf-8")))
RULES = set(re.findall(r"^\s*Rule:\s*(.+?)\s*$", (BEHAVIOUR / "Writer.feature").read_text(encoding="utf-8"), re.M))


def texts():
    for entry in TABLE["command"]:
        yield entry["command"], " ".join([entry["command"], entry.get("also", ""), entry["does"], entry["stops"]])
    for note in TABLE["note"]:
        yield note["title"], " ".join([note["title"], *note["text"]])


class CommandsTest(unittest.TestCase):
    def test_every_command_has_what_it_does_and_when_it_stops(self):
        self.assertTrue(TABLE["command"])
        for entry in TABLE["command"]:
            self.assertTrue(entry["does"].strip() and entry["stops"].strip(), entry["command"])

    def test_every_option_named_is_one_the_writer_has(self):
        self.assertIn("--loop", OPTIONS)   # the option list was read
        for where, text in texts():
            for option in re.findall(r"(?<![\w-])--[a-z][a-z-]*", text):
                self.assertIn(option, OPTIONS, f"{where}: the writer has no {option}")

    def test_every_rule_named_is_in_writer_feature(self):
        self.assertTrue(RULES)
        for entry in [*TABLE["command"], *TABLE["note"]]:
            for rule in entry.get("rules", []):
                self.assertIn(rule, RULES, f"{entry.get('command') or entry['title']}: no rule {rule!r} in Writer.feature")


if __name__ == "__main__":
    unittest.main()
