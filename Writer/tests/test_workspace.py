"""What the writer uploads (workspace.py): a new patch set is exactly the change's parent plus the
agent's allowed changes, whatever earlier patch sets contained; and bringing a change up to date
with the latest main (Workspace.onto), resolving a conflict in the root file's imports itself.

Run from Writer/: python3 -m unittest discover -s tests
"""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "writer"))
from workspace import ROOT_FILE, Workspace, merge_root_imports  # noqa: E402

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


ROOT = "import Init\nimport PhyslibFrontier.A\nimport PhyslibFrontier.C\n"


class BringingUpToDate(unittest.TestCase):
    """main moves on after a change's patch set: the writer puts the change onto the latest main."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.ws = Workspace(Path(folder.name) / "data")
        self.ws.root.mkdir(parents=True)
        self.ws.git("init", "-q")
        self.write({ROOT_FILE: ROOT, "Notes.md": "one\ntwo\nthree\n", "Old.lean": "old\n"})
        self.commit("base")
        self.base = self.head()

    def write(self, files):
        for name, text in files.items():
            (self.ws.root / name).write_text(text)

    def commit(self, message):
        self.ws.git("add", "-A")
        self.ws.git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", message)

    def head(self):
        return self.ws.git("rev-parse", "HEAD").strip()

    def branches(self, change: dict, main: dict, delete: str | None = None):
        """A patch set making `change` (and deleting `delete`) on the base, and main moving on with `main`."""
        self.write(change)
        if delete:
            (self.ws.root / delete).unlink()
        self.commit(f"the change\n\n{CHANGE_ID}")
        patch_set = self.head()
        self.ws.git("checkout", "-q", "--detach", self.base)
        self.write(main)
        self.commit("main moves on")
        return patch_set, self.head()

    def files(self):
        return {p.name: p.read_text() for p in self.ws.root.iterdir() if p.is_file()}

    def test_without_conflicts_the_change_lands_on_the_latest_main(self):
        patch_set, main = self.branches({"B.lean": "new\n"}, {"Other.md": "from main\n"}, delete="Old.lean")
        self.assertEqual(self.ws.onto(patch_set, main), ([], False))
        self.assertEqual(self.ws.changes(main), (["B.lean"], ["Old.lean"]))   # only the change's own files
        self.ws.commit(["B.lean", "Old.lean"], f"the change, up to date\n\n{CHANGE_ID}", "t", "t@example.com")
        self.assertEqual(self.ws.git("rev-parse", "HEAD~1").strip(), main)   # on the latest main
        self.assertEqual(sorted(self.ws.git("ls-tree", "--name-only", "HEAD").split()),
                         ["B.lean", "Notes.md", "Other.md", ROOT_FILE])

    def test_a_conflict_in_the_root_files_imports_is_resolved_here(self):
        patch_set, main = self.branches(
            {ROOT_FILE: ROOT.replace("A\n", "A\nimport PhyslibFrontier.B\n"), "B.lean": "b\n"},
            {ROOT_FILE: ROOT.replace("A\n", "A\nimport PhyslibFrontier.Ab\n"), "Ab.lean": "ab\n"})
        self.assertEqual(self.ws.onto(patch_set, main), ([], True))
        self.assertEqual(self.files()[ROOT_FILE], "import Init\nimport PhyslibFrontier.A\nimport PhyslibFrontier.Ab\n"
                                                  "import PhyslibFrontier.B\nimport PhyslibFrontier.C\n")
        self.assertEqual(self.ws.marked([ROOT_FILE]), [])

    def test_other_conflicts_are_left_marked_for_the_agent(self):
        patch_set, main = self.branches({"Notes.md": "one\nTWO, the change's\nthree\n"},
                                        {"Notes.md": "one\nTWO, main's\nthree\n"})
        conflicts, resolved = self.ws.onto(patch_set, main)
        self.assertEqual((conflicts, resolved), (["Notes.md"], False))
        self.assertEqual(self.ws.marked(["Notes.md"]), ["Notes.md"])
        self.assertIn("TWO, main's", self.files()["Notes.md"])
        self.assertIn("TWO, the change's", self.files()["Notes.md"])
        self.assertFalse((self.ws.git_dir / "CHERRY_PICK_HEAD").exists())
        self.assertEqual(self.ws.git("diff", "--cached", "--name-only"), "")   # nothing staged

    def test_a_snapshot_tells_whether_anything_changed(self):
        before = self.ws.snapshot()
        self.assertEqual(self.ws.snapshot(), before)
        self.write({"Notes.md": "changed\n"})
        self.assertNotEqual(self.ws.snapshot(), before)


class MergingRootImports(unittest.TestCase):
    def test_both_sides_imports_sorted_with_removals_kept(self):
        base = "import Init\nimport M.A\nimport M.B\n"
        ours = "import Init\nimport M.A\nimport M.B\nimport M.D\n"          # main added D
        theirs = "import Init\nimport M.A\nimport M.C\n"                     # the change removed B, added C
        self.assertEqual(merge_root_imports(base, ours, theirs), "import Init\nimport M.A\nimport M.C\nimport M.D\n")

    def test_a_change_that_edited_more_than_imports_is_left_to_the_agent(self):
        base = "/- header -/\nimport M.A\n"
        self.assertIsNone(merge_root_imports(base, base + "import M.B\n", "/- new header -/\nimport M.A\nimport M.C\n"))


if __name__ == "__main__":
    unittest.main()
