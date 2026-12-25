"""What a round spends (writer/agents/usage.py): every backend's token counts, added up the same way.

Run from Writer/: python3 -m unittest discover -s tests
"""

import json
import sys
import tempfile
import types
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "writer"))
from agents import usage  # noqa: E402
from agents.base import ToolBox, ToolSpec  # noqa: E402


class Usage(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "usage.jsonl"
        usage.save(self.path)       # whatever other tests left
        self.path.unlink(missing_ok=True)

    def saved(self):
        self.said = usage.save(self.path, task="clean-up")
        return json.loads(self.path.read_text().splitlines()[-1])

    def test_each_backends_counts_mean_the_same(self):
        used = types.SimpleNamespace(input_tokens=1, cache_creation_input_tokens=2, cache_read_input_tokens=None,
                                     output_tokens=4)
        reports = {
            "claude": lambda: usage.add_claude_code("agent", {"modelUsage": {
                "big": {"inputTokens": 10, "cacheCreationInputTokens": 20, "cacheReadInputTokens": 70, "outputTokens": 5},
                "small": {"inputTokens": 1, "outputTokens": 1}}}),
            "codex": lambda: usage.add_openai("agent", {"input_tokens": 100, "cached_input_tokens": 70, "output_tokens": 5}),
            "openai": lambda: usage.add_openai("agent", {"prompt_tokens": 100, "completion_tokens": 5,
                                                         "prompt_tokens_details": {"cached_tokens": 70}}),
            "api": lambda: usage.add_anthropic("agent", types.SimpleNamespace(
                **vars(used), iterations=[types.SimpleNamespace(**vars(used), type="message"),
                                          types.SimpleNamespace(**vars(used), type="compaction")])),
        }
        wanted = {"claude": (11, 20, 70, 6), "codex": (30, 0, 70, 5), "openai": (30, 0, 70, 5), "api": (2, 4, 0, 8)}
        for backend, report in reports.items():
            report()
            tokens = self.saved()["tokens"]["agent"]
            self.assertEqual(tuple(tokens[kind] for kind in usage.KINDS), wanted[backend], backend)

    def test_a_round_is_one_line_of_counts_and_the_next_starts_afresh(self):
        box = ToolBox([ToolSpec("run", "Run.", {"type": "object"}, lambda arguments: "secret text")], print, 9,
                      types.SimpleNamespace(show=lambda name, arguments: None))
        box.call("run", {"command": "lake build"})
        box.call("run", {"command": "grep -rn x .lake/packages"})
        usage.add("agent", input=1000, output=5)
        line = self.saved()
        self.assertEqual(line["tools"], {
            "run (lake)": {"calls": 1, "characters": 11, "repeat_calls": 0, "seen_before": 0, "carried": 11},
            "run (other)": {"calls": 1, "characters": 11, "repeat_calls": 0, "seen_before": 0}})
        self.assertNotIn("secret", self.path.read_text())
        self.assertIn("the agent read 1,000 (0 of them from the cache) and wrote 5", self.said)
        self.assertIsNone(usage.save(self.path))
        self.assertEqual(len(self.path.read_text().splitlines()), 1)

    def test_what_the_agent_is_given_again(self):
        line = "theorem norm_smul_le : True"
        texts = {"read_file": f"7\t{line}\nend", "run": f"{line}\na line it has not seen yet"}
        box = ToolBox([ToolSpec(name, "", {"type": "object"}, lambda arguments, text=text: text)
                       for name, text in texts.items()], print, 9, types.SimpleNamespace(show=lambda name, arguments: None))
        box.call("read_file", {"path": "A.lean"})
        box.call("run", {"command": "cat A.lean"})          # the same line, by another tool
        box.call("read_file", {"path": "A.lean"})           # the same call, with the same answer
        texts_read, texts_run = len(texts["read_file"]), len(texts["run"])
        saved = self.saved()["tools"]
        self.assertEqual(saved["read_file"], {"calls": 2, "characters": 2 * texts_read, "repeat_calls": 1,
                                              "seen_before": len(line), "carried": 2 * texts_read})
        self.assertEqual(saved["run (other)"], {"calls": 1, "characters": texts_run, "repeat_calls": 0,
                                                "seen_before": len(line), "carried": texts_run})
        self.assertIn("1 of 3 calls repeated an earlier one", self.said)

    def test_a_new_conversation_has_seen_nothing(self):
        for _ in range(2):
            ToolBox([ToolSpec("search", "", {"type": "object"}, lambda arguments: "a line of twenty characters")], print,
                    9, types.SimpleNamespace(show=lambda name, arguments: None)).call("search", {"pattern": "x"})
        self.assertEqual(self.saved()["tools"]["search"], {"calls": 2, "characters": 54, "repeat_calls": 0,
                                                           "seen_before": 0})


if __name__ == "__main__":
    unittest.main()
