"""The How it behaves page: the feature files in Behaviour/, read as the page shows them.

Run from the repository root: python3 -m unittest discover -s Arena/backend/tests
"""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from behaviour import Behaviour, parse  # noqa: E402

META = Path(__file__).resolve().parents[3]

SAMPLE = """# A comment, left out.
Feature: What the thing does

  It does things.
  On two lines.

  Background:
    Given a thing

  Scenario: Before any rule
    When nothing happens
    Then nothing follows

  Rule: The first rule

    Said in a sentence.

    Scenario: One
      Given this
      And that
      When it runs
      Then it works
      But not twice
"""


class ParseTest(unittest.TestCase):
    def test_a_feature_with_its_rules_scenarios_and_steps(self):
        feature = parse(SAMPLE)
        self.assertEqual(feature["name"], "What the thing does")
        self.assertEqual(feature["description"], "It does things. On two lines.")
        self.assertEqual(feature["background"], [{"keyword": "Given", "text": "a thing"}])
        unnamed, first = feature["rules"]
        self.assertEqual(unnamed["name"], "")
        self.assertEqual([s["name"] for s in unnamed["scenarios"]], ["Before any rule"])
        self.assertEqual(first["name"], "The first rule")
        self.assertEqual(first["description"], "Said in a sentence.")
        self.assertEqual([step["keyword"] for step in first["scenarios"][0]["steps"]],
                         ["Given", "And", "When", "Then", "But"])
        self.assertEqual(first["scenarios"][0]["steps"][1]["text"], "that")


class InfoTest(unittest.TestCase):
    def test_the_repository_files_in_order_with_every_scenario(self):
        info = Behaviour(META / "Behaviour").info()
        self.assertTrue(info["available"])
        self.assertEqual([f["part"] for f in info["features"]], ["Writer", "Reviewer", "Core"])
        for feature in info["features"]:
            text = (META / "Behaviour" / f"{feature['part']}.feature").read_text()
            written = sum(line.strip().startswith("Scenario:") for line in text.splitlines())
            self.assertEqual(feature["scenario_count"], written, feature["part"])
            self.assertTrue(feature["edit_url"].endswith(f"/edit/main/Behaviour/{feature['part']}.feature"))

    def test_every_rule_is_in_exactly_one_stage(self):
        info = Behaviour(META / "Behaviour").info()
        named = {f"{f['part']}: {r['name']}" for f in info["features"] for r in f["rules"]}
        import tomllib
        listed = [name for stage in tomllib.loads((META / "Behaviour" / "Stages.toml").read_text())["stage"]
                  for name in stage["rules"]]
        self.assertEqual(sorted(listed), sorted(named), "Behaviour/Stages.toml must name every rule once")
        self.assertNotIn("other", [stage["key"] for stage in info["stages"]])

    def test_a_rule_no_stage_names_is_shown_under_other_rules(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "Writer.feature").write_text(SAMPLE)
            (Path(folder) / "Stages.toml").write_text(
                '[[stage]]\nkey = "a"\nname = "A"\nrules = ["Writer: The first rule", "Writer: No such rule"]\n')
            stages = Behaviour(Path(folder)).info()["stages"]
        self.assertEqual([s["key"] for s in stages], ["a", "other"])
        self.assertEqual(len(stages[0]["rules"]), 1)
        self.assertTrue(stages[1]["rules"])

    def test_unavailable_without_the_folder(self):
        self.assertEqual(Behaviour(None).info(), {"available": False})
        with tempfile.TemporaryDirectory() as empty:
            self.assertFalse(Behaviour(Path(empty)).info()["available"])
            self.assertFalse(Behaviour(Path(empty) / "missing").info()["available"])


if __name__ == "__main__":
    unittest.main()


class CommandsTest(unittest.TestCase):
    def test_the_writer_has_its_table_of_commands_and_the_others_none(self):
        info = Behaviour(META / "Behaviour").info()
        parts = {f["part"]: f for f in info["features"]}
        commands = parts["Writer"]["commands"]
        self.assertEqual(commands["commands"][0]["command"], "work")
        self.assertTrue(all(c["does"] and c["stops"] for c in commands["commands"]))
        self.assertTrue(commands["notes"])
        self.assertTrue(commands["url"].endswith("/Behaviour/WriterCommands.toml"))
        rules = {rule["name"] for rule in parts["Writer"]["rules"]}
        for entry in commands["commands"] + commands["notes"]:
            self.assertTrue(set(entry["rules"]) <= rules, entry)
        self.assertIsNone(parts["Reviewer"]["commands"])

    def test_a_broken_table_is_left_out(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "Writer.feature").write_text("Feature: W\n  Scenario: S\n    Given x\n")
            Path(folder, "WriterCommands.toml").write_text("title = [unclosed\n")
            self.assertIsNone(Behaviour(Path(folder)).info()["features"][0]["commands"])
