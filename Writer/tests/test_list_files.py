"""The agent's `list_files` tool: every file of a small folder, and the subfolders with counts of a large one."""

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "writer"))
from tools import list_files  # noqa: E402
from workspace import Workspace  # noqa: E402


class ListFiles(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        ws = Workspace(Path(folder.name))
        ws.root.mkdir()
        ws.git("init", "-q")
        self.paths = ["Lib/Basic.lean", "Lib/Large/Deep/One.lean", "Other.lean",
                      *(f"Lib/Large/F{i:03}.lean" for i in range(list_files.MOST_FILES))]
        for path in self.paths:
            (ws.root / path).parent.mkdir(parents=True, exist_ok=True)
            (ws.root / path).write_text("")
        self.list = list_files.make(SimpleNamespace(workspace=ws)).func

    def test_a_small_folder_gives_every_file(self):
        self.assertEqual(self.list("Lib/Large/Deep"), "Lib/Large/Deep/One.lean")

    def test_a_large_folder_gives_its_own_files_and_counts_the_rest(self):
        said, *lines = self.list("Lib").splitlines()
        self.assertIn(f"{list_files.MOST_FILES + 2} files", said)
        self.assertEqual(lines, ["Lib/Basic.lean", f"Lib/Large/ ({list_files.MOST_FILES})", "Lib/Large/Deep/ (1)"])

    def test_the_whole_project(self):
        self.assertEqual(self.list(".").splitlines()[1:3], ["Other.lean", "Lib/ (1)"])

    def test_a_folder_with_no_files(self):
        self.assertEqual(self.list("Missing"), "No files.")


if __name__ == "__main__":
    unittest.main()
