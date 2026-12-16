"""What the writer uploads (workspace.py): a new patch set is exactly the change's parent plus the
agent's allowed changes, whatever earlier patch sets contained.

Run from Writer/: python3 -m unittest discover -s tests
"""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "writer"))
from workspace import Workspace  # noqa: E402

CHANGE_ID = "Change-Id: I" + "0" * 40


class Uploading(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.ws = Workspace(Path(folder.name) / "data")
        self.ws.root.mkdir(parents=True)
        self.ws.git("init", "-q")
        self.write({"A.lean": "original\n", "B.lean": "b\n", "C.lean": "c\n"})
        self.ws.git("add", "-A")
        self.commit("parent")
        self.base = self.ws.git("rev-parse", "HEAD").strip()

    def write(self, files):
        for name, text in files.items():
            (self.ws.root / name).write_text(text)

    def commit(self, message):
        self.ws.git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", message)

    def tree(self):
        return {name: self.ws.git("show", f"HEAD:{name}")
                for name in self.ws.git("ls-tree", "-r", "--name-only", "HEAD").split()}

    def test_a_revision_can_delete_or_undo_what_an_earlier_patch_set_did(self):
        # Patch set 1 adds X.lean and edits A.lean.
        self.write({"X.lean": "added in patch set 1\n", "A.lean": "edited in patch set 1\n"})
        self.ws.git("add", "-A")
        self.commit(f"patch set 1\n\n{CHANGE_ID}")
        # The revision deletes X.lean, puts A.lean back as in the parent, and edits B.lean.
        (self.ws.root / "X.lean").unlink()
        self.write({"A.lean": "original\n", "B.lean": "b, revised\n"})
        changed, deleted = self.ws.changes(self.base)
        self.ws.amend(self.base, changed + deleted, f"patch set 2\n\n{CHANGE_ID}", "t", "t@example.com")
        self.assertEqual(self.tree(), {"A.lean": "original\n", "B.lean": "b, revised\n", "C.lean": "c\n"})
        self.assertEqual(self.ws.git("rev-parse", "HEAD~1").strip(), self.base)   # the same parent

    def test_only_the_files_given_are_uploaded(self):
        self.write({"A.lean": "edited in patch set 1\n"})
        self.ws.git("add", "-A")
        self.commit(f"patch set 1\n\n{CHANGE_ID}")
        self.write({"B.lean": "b, revised\n", "C.lean": "c, but the task may not change it\n"})
        self.ws.amend(self.base, ["A.lean", "B.lean"], f"patch set 2\n\n{CHANGE_ID}", "t", "t@example.com")
        self.assertEqual(self.tree(), {"A.lean": "edited in patch set 1\n", "B.lean": "b, revised\n", "C.lean": "c\n"})

    def test_a_new_change_is_the_parent_plus_its_files(self):
        self.write({"A.lean": "edited\n"})
        (self.ws.root / "B.lean").unlink()
        self.ws.commit(["A.lean", "B.lean"], "a new change", "t", "t@example.com")
        self.assertEqual(self.tree(), {"A.lean": "edited\n", "C.lean": "c\n"})

    def test_an_empty_list_is_refused_rather_than_staging_everything(self):
        self.write({"A.lean": "edited\n"})
        with self.assertRaises(ValueError):
            self.ws.commit([], "nothing", "t", "t@example.com")
        with self.assertRaises(ValueError):
            self.ws.amend(self.base, [], "nothing", "t", "t@example.com")


if __name__ == "__main__":
    unittest.main()
