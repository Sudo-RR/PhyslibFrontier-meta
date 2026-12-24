"""The golf check (CI-scripts/70-proof-golf): what it accepts and rejects, and that the reviewer and the writer
both give it the files as they were before the change. The parts that run Lean use a small project without
Mathlib, and are skipped where Lean isn't installed; .github/workflows/proof-golf.yml runs them.

Run from the repository root: python3 -m unittest discover -s Reviewer/tests
"""

import importlib.machinery
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "Reviewer" / "CI-scripts" / "70-proof-golf"
sys.path.insert(0, str(ROOT / "Reviewer" / "app"))
import sandbox  # noqa: E402
_loader = importlib.machinery.SourceFileLoader("proof_golf", str(SCRIPT))
golf = importlib.util.module_from_spec(importlib.util.spec_from_loader("proof_golf", _loader))
_loader.exec_module(golf)

FILE = "PhyslibFrontier/A.lean"
STATEMENT = "theorem target (a b : Nat) (h : a = b) : b + 0 = a := "
PROOF = "by\n  have h2 : b = a := by\n    simp [h]\n  simp [h2]"
BEFORE = "module\n\npublic section\n\nnamespace N\n\ntheorem first : 1 + 1 = 2 := by\n  rfl\n\n"
AFTER = "\n\ntheorem last : 2 + 2 = 4 := by\n  rfl\n\nend N\n"
ORIGINAL = BEFORE + STATEMENT + PROOF + AFTER


def with_proof(proof):
    return BEFORE + STATEMENT + proof + AFTER


# name: (the changed file, what the rejection says, or None if it is accepted)
CASES = {
    "shorter and faster": (with_proof("h.symm"), None),
    "original is the longer one": (None, "Length:"),            # see test_cases: the two files swapped
    "only a comment added": (with_proof(PROOF + " -- same"), "outside the proof"),
    "only a comment inside": (with_proof(PROOF.replace("simp [h]", "simp [h] -- same")), "Length:"),
    "shorter but slower": (with_proof("by\n  repeat (first | (have := h; fail) | omega)"), "Cost:"),
    "sorry": (with_proof("sorry"), "compile cleanly"),
    "wrong proof": (with_proof("h"), "compile cleanly"),
    "prints something": (with_proof("by\n  trace \"x\"\n  exact h.symm"), "compile cleanly"),
    "doesn't parse": (with_proof("by exact ("), "parse"),
    "statement weakened": (ORIGINAL.replace("b + 0 = a := ", "b + 0 = b := ").replace(PROOF, "rfl"), "outside the proof"),
    "hypothesis added": (ORIGINAL.replace("(h : a = b)", "(h : a = b) (h' : b = a)"), "outside the proof"),
    "attribute added": (ORIGINAL.replace("theorem target", "@[simp] theorem target"), "outside the proof"),
    "second lemma added after": (with_proof("h.symm\n\ntheorem extra : True := trivial"), "something after it"),
    "two proofs changed": (with_proof("h.symm").replace("2 + 2 = 4 := by\n  rfl", "2 + 2 = 4 := rfl"), "something after it"),
    "lemma renamed": (ORIGINAL.replace("target", "other"), "outside the proof"),
    "helper hidden in where": (with_proof("extra.symm\nwhere extra : a = b := h"), "declares"),
    "end of the file changed": (ORIGINAL + "\n-- x\n", "outside a proof"),
    "lemma deleted": (BEFORE + AFTER.lstrip(), "outside the proof"),
    "lemma added before": (ORIGINAL.replace("theorem target", "theorem extra : True := trivial\n\ntheorem target"), "outside the proof"),
    "import added": (ORIGINAL.replace("module\n", "module\n\npublic import Lean\n"), "outside the proof"),
    "doc-string added": (ORIGINAL.replace("theorem target", "/-- x -/ theorem target"), "outside the proof"),
    "option set for the lemma": (ORIGINAL.replace("theorem target", "set_option maxRecDepth 9 in theorem target"), "outside the proof"),
    "file cut short after the proof": (BEFORE + STATEMENT + "h.symm\n", "something after it"),
    "rest of the file commented out": (with_proof("h.symm /-") + "-/\n", "something after it"),
    "lemma added on the same line": (with_proof("h.symm theorem extra : True := trivial"), "something after it"),
    "axiom added after": (with_proof("h.symm\naxiom extra : False"), "something after it"),
    "instance added after": (with_proof("h.symm\ninstance extra : Inhabited Nat := ⟨1⟩"), "something after it"),
    "proof uses itself": (with_proof("target a b h"), "compile cleanly"),
    "proof uses a later lemma": (with_proof("last ▸ h.symm"), "compile cleanly"),
    "admit": (with_proof("by admit"), "compile cleanly"),
    "suggestion left in": (with_proof("by simp? [h]"), "compile cleanly"),
    "windows line endings in the proof": (with_proof("by\r\n  exact h.symm"), "Windows line endings"),
}


# The same, where the lemma itself is another kind: (original, replacement, verdict).
def around(declaration):
    return BEFORE + declaration + AFTER


OTHER_KINDS = {
    "windows line endings already there": (ORIGINAL.replace("\n", "\r\n"), with_proof("h.symm").replace("\n", "\r\n"),
                                           "Windows line endings"),
    "by equations": (around("theorem t : (n : Nat) → n + 0 = n\n  | 0 => by simp\n  | n + 1 => by simp"),
                     around("theorem t : (n : Nat) → n + 0 = n\n  | _ => rfl"), None),
    "with `open … in`": (around("open Nat in\ntheorem t : 0 + 1 = 1 := by\n  have h : 0 + 1 = 1 := by simp\n  exact h"),
                         around("open Nat in\ntheorem t : 0 + 1 = 1 := rfl"), None),
    "with an attribute": (around("@[simp] theorem t (n : Nat) : n + (0 + 1) - 1 = n := by\n  have h : 0 + 1 = 1 := by simp\n  rw [h, Nat.add_sub_cancel]"),
                          around("@[simp] theorem t (n : Nat) : n + (0 + 1) - 1 = n := rfl"), None),
    "with section variables": (around("variable {n : Nat} (h : n = 0) include h\n\ntheorem t : n + 1 = 1 := by\n  subst h\n  simp"),
                               around("variable {n : Nat} (h : n = 0) include h\n\ntheorem t : n + 1 = 1 := h ▸ rfl"), None),
    "ending with termination_by": (
        around("theorem t (n : Nat) : 0 ≤ n := by\n  cases n with\n  | zero => simp\n  | succ m => have := t m; omega\ntermination_by n"),
        around("theorem t (n : Nat) : 0 ≤ n := Nat.zero_le n"), None),
    "a definition": (around("def t : Nat := by\n  have h := 1\n  exact 1"), around("def t : Nat := 1"), "outside the proof"),
    "a definition's value": (around("def t : Nat := 1 + 1 + 1"), around("def t : Nat := 7"), "outside the proof"),
    "an instance": (around("instance t : Inhabited Nat := by\n  exact ⟨1⟩"), around("instance t : Inhabited Nat := ⟨1⟩"), "outside the proof"),
    "an example": (around("example : 1 = 1 := by\n  simp"), around("example : 1 = 1 := rfl"), "outside the proof"),
    "one of a mutual pair": (
        around("mutual\ntheorem s : 1 = 1 := by\n  simp\ntheorem t : 2 = 2 := by\n  simp\nend"),
        around("mutual\ntheorem s : 1 = 1 := rfl\ntheorem t : 2 = 2 := by\n  simp\nend"), "outside the proof"),
    "a proof inside a statement": (
        around("theorem t : (⟨0, by simp⟩ : Fin 1) = 0 := by\n  simp"),
        around("theorem t : (⟨0, by decide⟩ : Fin 1) = 0 := rfl"), "outside the proof"),
}


class Script(unittest.TestCase):
    """The script as CI runs it, up to where it needs Lean: `lake` here only says it was called."""

    def run_script(self, before, changed, task="golf"):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for path in ("lakefile.toml", "lean-toolchain", *before):
                (root / "base" / path).parent.mkdir(parents=True, exist_ok=True)
                (root / "base" / path).write_text("")
            (root / "changed-files.txt").write_text("".join(f"{path}\n" for path in changed))
            (root / "task.txt").write_text(task + "\n")
            (root / "lake").write_text("#!/bin/sh\necho lake was called\n")
            (root / "lake").chmod(0o755)
            env = {**os.environ, "CI_SOURCE": str(root / "source"), "CI_BASE": str(root / "base"),
                   "CI_CHANGED_FILES": str(root / "changed-files.txt"), "CI_TASK": str(root / "task.txt"),
                   "PATH": f"{root}:{os.environ['PATH']}"}
            return subprocess.run([str(SCRIPT)], capture_output=True, text=True, env=env)

    def test_it_runs_after_the_build(self):
        self.assertTrue(os.access(SCRIPT, os.X_OK))
        self.assertFalse(SCRIPT.name.startswith("0"))

    def test_other_tasks_pass_without_running_anything(self):
        for task in ("question", "direction", "paper", "clean-up", "bump", "attribution", ""):
            result = self.run_script([], [FILE, "lakefile.toml"], task)
            self.assertEqual((result.returncode, "lake was called" in result.stdout), (0, False), result.stdout)

    def test_only_one_modified_library_file_is_measured(self):
        other = "PhyslibFrontier/B.lean"
        for name, before, changed in (("nothing", [], []), ("added", [], [FILE]), ("deleted", [FILE], []),
                                      ("two modified", [FILE, other], [FILE, other]),
                                      ("one more deleted", [FILE, other], [FILE]),
                                      ("one more added", [FILE], [FILE, other]),
                                      ("the root file", ["PhyslibFrontier.lean"], ["PhyslibFrontier.lean"]),
                                      ("a build file too", [FILE], [FILE, "lakefile.toml"]),
                                      ("not Lean", ["PhyslibFrontier/a.md"], ["PhyslibFrontier/a.md"])):
            with self.subTest(name):
                result = self.run_script(before, changed)
                self.assertEqual(result.returncode, 1)
                self.assertIn("exactly one Lean file", result.stdout)
        result = self.run_script([FILE], [FILE])
        self.assertEqual(result.returncode, 1)
        self.assertIn("lake was called", result.stdout)     # in scope, so on to Lean

    def test_anything_but_a_clean_measurement_fails(self):
        for code, output in ((1, '{"heartbeats": 42}'), (0, '{"heartbeats": -1}'), (0, '{"heartbeats": true}'),
                             (0, "{}"), (0, "[]"), (0, "7"), (0, "not json"), (0, ""), (1, '{"problem": "x"}')):
            with self.subTest(code=code, output=output), self.assertRaises(golf.Rejected), \
                    mock.patch.object(golf.subprocess, "run", return_value=mock.Mock(returncode=code, stdout=output, stderr="")):
                golf.measure("original", FILE, Path("a"), Path("b"))

    def test_one_slow_run_of_the_new_proof_is_enough_to_fail(self):
        counts = {"original": iter([100, 101, 102]), "replacement": iter([90, 100, 90])}

        def measure(mode, *_):
            return {"declaration": "a", "original": 9, "replacement": 5} if mode == "compare" \
                else {"heartbeats": next(counts[mode])}
        with mock.patch.object(golf, "measure", measure), mock.patch.object(golf, "PARALLEL", 1), \
                self.assertRaisesRegex(golf.Rejected, "Cost"):
            golf.judge(FILE, Path("a"), Path("b"))


class Input(unittest.TestCase):
    """What the reviewer and the writer give the script, from a real git repository: the same, and only for `golf`."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        spec = importlib.util.spec_from_file_location("writer_workspace", ROOT / "Writer" / "writer" / "workspace.py")
        workspace = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(workspace)
        self.writer = workspace.Workspace(self.root / "writer")
        self.git, self.repo = self.writer.git, self.writer.root
        (self.repo / "PhyslibFrontier").mkdir(parents=True)
        for path in ("lakefile.toml", "lean-toolchain", FILE, "PhyslibFrontier/B.lean", "PhyslibFrontier/C.lean"):
            (self.repo / path).write_text(f"old {path}\n")
        self.git("init", "-q", "-b", "main")
        self.commit()
        self.base = self.git("rev-parse", "HEAD").strip()
        (self.repo / FILE).write_text("new\n")
        (self.repo / "PhyslibFrontier/B.lean").unlink()
        (self.repo / "PhyslibFrontier/D.lean").write_text("added\n")

    def commit(self):
        self.git("add", "-A")
        self.git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "x")

    @staticmethod
    def files(folder):
        return {p.relative_to(folder).as_posix(): p.read_text() for p in folder.rglob("*") if p.is_file()}

    def test_both_give_the_old_version_of_every_file_a_golf_touches(self):
        build = {path: f"old {path}\n" for path in ("lakefile.toml", "lean-toolchain")}
        touched = {path: f"old {path}\n" for path in (FILE, "PhyslibFrontier/B.lean")}
        expected = {"golf": {**build, **touched}, "clean-up": build, "question": build}
        for task, files in expected.items():
            with self.subTest(writer=task):
                self.writer.prepare_ci_input(self.base, self.root / "input", task)
                self.assertEqual(self.files(self.root / "input" / "base"), files)
                self.assertEqual((self.root / "input" / "changed-files.txt").read_text(),
                                 f"{FILE}\nPhyslibFrontier/D.lean\n")
        self.commit()
        self.git("update-ref", "refs/review-base/main", self.base)
        repo = sandbox.Repo.__new__(sandbox.Repo)
        repo.branch = "main"
        ci_input = self.root / "reviewer-input"
        ci_input.mkdir()
        with mock.patch.object(sandbox, "REPO", self.root / "writer" / "git"), mock.patch.object(sandbox, "CI_INPUT", ci_input), \
                mock.patch.object(sandbox, "give_to_runner"):
            for task, files in expected.items():     # one after another: nothing is left from the change before
                with self.subTest(reviewer=task):
                    repo.write_ci_input(self.git("rev-parse", "HEAD").strip(), task)
                    self.assertEqual(self.files(ci_input / "base"), files)


def verdict(project, path, original, replacement):
    """None if the golf is accepted, or why not. In a process of its own, since the script runs in the project's folder."""
    code = ("import importlib.machinery as m, importlib.util as u, pathlib as p, sys\n"
            "l = m.SourceFileLoader('golf', sys.argv[1]); g = u.module_from_spec(u.spec_from_loader('golf', l))\n"
            "l.exec_module(g)\n"
            "try: g.judge(sys.argv[2], p.Path(sys.argv[3]), p.Path(sys.argv[4]))\n"
            "except g.Rejected as problem: print(problem)")
    done = subprocess.run([sys.executable, "-c", code, str(SCRIPT), path, str(original), str(replacement)], cwd=project,
                          capture_output=True, text=True)
    if done.returncode:
        raise AssertionError(done.stderr)
    return done.stdout or None


@unittest.skipUnless(shutil.which("lake"), "Lean isn't installed")
class Proofs(unittest.TestCase):
    def verdict(self, original, replacement):
        """None if accepted, or why not."""
        with tempfile.TemporaryDirectory() as folder:
            project = Path(folder, "project")
            for name, text in (("project", None), ("old", original), ("new", replacement)):
                (Path(folder, name) / FILE).parent.mkdir(parents=True)
                if text:
                    (Path(folder, name) / FILE).write_bytes(text.encode())
            (project / "lakefile.toml").write_text('name = "PhyslibFrontier"\n[[lean_lib]]\nname = "PhyslibFrontier"\n')
            return verdict(project, FILE, Path(folder, "old", FILE), Path(folder, "new", FILE))

    def test_cases(self):
        files = [(ORIGINAL, new) if new else (with_proof("h.symm"), ORIGINAL) for new, _ in CASES.values()]
        files += [(original, replacement) for original, replacement, _ in OTHER_KINDS.values()]
        with ThreadPoolExecutor(os.cpu_count()) as pool:
            verdicts = list(pool.map(lambda pair: self.verdict(*pair), files))
        for (name, (_, _, expected)), verdict in zip(OTHER_KINDS.items(), verdicts[len(CASES):]):
            with self.subTest(name):
                if expected is None:
                    self.assertIsNone(verdict)
                else:
                    self.assertIn(expected, verdict or "accepted")
        # A private lemma's name looks internal to Lean, and must still be compared.
        private = [text.replace("theorem target", "private theorem target") for text in (ORIGINAL, with_proof("h.symm"))]
        self.assertIsNone(self.verdict(*private))
        for (name, (_, expected)), verdict in zip(CASES.items(), verdicts):
            with self.subTest(name):
                if expected is None:
                    self.assertIsNone(verdict)
                else:
                    self.assertIn(expected, verdict or "accepted")


if __name__ == "__main__":
    unittest.main()
