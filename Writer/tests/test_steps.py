"""The agent's steps as the writer shows them (agents/base.py Steps): numbered, out of the most the agent may
take, with the time since the attempt began, one line each, the same for every backend.

Run from Writer/: python3 -m unittest discover -s tests
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "writer"))
from agents.base import Steps, ToolBox, ToolSpec  # noqa: E402


class Lines(unittest.TestCase):
    def setUp(self):
        self.now, self.lines = [0.0], []
        self.steps = Steps(self.lines.append, budget=300, clock=lambda: self.now[0])

    def test_each_step_is_numbered_out_of_the_budget_with_the_time_so_far(self):
        self.steps.show("read_file", {"path": "PhyslibFrontier/Optics/Mirror.lean"})
        self.now[0] = 185
        self.steps.show("check", {})
        self.now[0] = 3725
        self.steps.show("review", {"title": "t", "description": "d"})
        self.assertEqual(self.lines, ["  [1/300 · 0:00] read_file PhyslibFrontier/Optics/Mirror.lean",
                                      "  [2/300 · 3:05] check: the reviewers' CI checks",
                                      "  [3/300 · 1:02:05] review: the reviewers' AI checks, on the change so far"])
        self.assertEqual(self.steps.summary(), "3 steps in 1:02:05")

    def test_a_command_is_one_line_and_not_too_long(self):
        self.steps.show("run", {"command": "cd /work &&\n  lake build"})
        self.steps.show("run", {"command": "x" * 500})
        self.assertEqual(self.lines[0], "  [1/300 · 0:00] $ cd /work && ⏎ lake build")
        self.assertLessEqual(len(self.lines[1].split("$ ", 1)[1]), Steps.COMMAND)
        self.assertTrue(self.lines[1].endswith("…"))

    def test_without_a_limit_just_the_number(self):
        steps = Steps(self.lines.append, clock=lambda: 0.0)
        steps.show("submit", {"title": "Plane mirrors: the image distance"})
        self.assertEqual(self.lines, ["  [1 · 0:00] submit: Plane mirrors: the image distance"])


class EveryBackend(unittest.TestCase):
    def test_the_tool_box_shows_each_call_as_a_step_out_of_its_limit(self):
        lines = []
        steps = Steps(lines.append, clock=lambda: 0.0)
        box = ToolBox([ToolSpec("run", "Run.", {"type": "object"}, lambda arguments: "Exit code 0."),
                       ToolSpec("read_file", "Read.", {"type": "object"}, lambda arguments: "text")],
                      lines.append, 50, steps)
        box.call("read_file", {"path": "A.lean"})
        box.call("run", {"command": "lake build"})
        self.assertEqual(lines, ["  [1/50 · 0:00] read_file A.lean", "  [2/50 · 0:00] $ lake build"])
        self.assertEqual(steps.count, 2)


if __name__ == "__main__":
    unittest.main()
