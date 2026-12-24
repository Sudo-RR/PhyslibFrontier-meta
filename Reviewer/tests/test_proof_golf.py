"""The golfed proof check (Proof-Golf/check): what it accepts and rejects. The Lean parts run on a small project
without Mathlib, and are skipped where Lean isn't installed; .github/workflows/proof-golf.yml runs them.
Run from Reviewer/: python3 -m unittest discover -s tests
"""

import importlib.machinery
import importlib.util
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

GOLF = Path(__file__).resolve().parent.parent / "Proof-Golf"
_loader = importlib.machinery.SourceFileLoader("proof_golf", str(GOLF / "check"))
_spec = importlib.util.spec_from_loader("proof_golf", _loader)
pg = importlib.util.module_from_spec(_spec)
_loader.exec_module(pg)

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
    "shorter but slower": (with_proof("by\n  repeat (first | (have := h; fail) | omega)"), "Efficiency:"),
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


class Scope(unittest.TestCase):
    def test_one_library_file(self):
        self.assertEqual(pg.one_library_file(f"M\t{FILE}\n"), FILE)

    def test_anything_else(self):
        for changes in ("", f"A\t{FILE}\n", f"D\t{FILE}\n", f"T\t{FILE}\n", "M\tPhyslibFrontier.lean\n", "M\tlakefile.toml\n",
                        "M\tPhyslibFrontier/a.md\n", f"M\t{FILE}\nM\tPhyslibFrontier/B.lean\n", f"M\t{FILE}\nD\tREADME.md\n"):
            with self.subTest(changes), self.assertRaises(pg.Rejected):
                pg.one_library_file(changes)


class VerifierOutput(unittest.TestCase):
    def test_invalid_output(self):
        for code, output in (
            (1, '{"heartbeats": 42}'),
            (0, '{"heartbeats": -1}'),
            (0, '{"heartbeats": true}'),
            (0, '{}'),
            (0, '[]'),
            (0, 'not json'),
        ):
            with self.subTest(code=code, output=output):
                with patch.object(pg, "run", return_value=subprocess.CompletedProcess([], code, output, "")):
                    with self.assertRaises(pg.Rejected):
                        pg.golf(Path("."), "original", FILE, Path("."), Path("."))

    def test_valid_output(self):
        with patch.object(pg, "run", return_value=subprocess.CompletedProcess([], 0, '{"heartbeats": 42}', "")):
            self.assertEqual(pg.golf(Path("."), "original", FILE, Path("."), Path(".")), {"heartbeats": 42})


def alive(pid):
    state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(state) and not state.startswith("Z")    # killed but not yet collected counts as gone


class Timeout(unittest.TestCase):
    """A stand-in for `lake`: a command that starts another process and waits for it, as `lake` does with Lean."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        lake = self.folder / "lake"
        lake.write_text(f"#!/bin/sh\nsleep 300 &\necho $! > {self.folder}/child\nwait\n")
        lake.chmod(0o755)

    def assertStopped(self, start):
        self.assertLess(time.monotonic() - start, 30)
        child = int((self.folder / "child").read_text())
        for _ in range(50):
            if not alive(child):
                return
            time.sleep(0.1)
        os.kill(child, 9)
        self.fail("the process the command started is still running")

    def test_measurement(self):
        start = time.monotonic()
        with patch.dict(os.environ, {"PATH": f"{self.folder}:{os.environ['PATH']}"}), patch.object(pg, "TIMEOUT", 1), \
                self.assertRaises(subprocess.TimeoutExpired):
            pg.golf(self.folder, "original", FILE, self.folder, self.folder)
        self.assertStopped(start)

    def test_build_and_scripts(self):
        start = time.monotonic()
        with patch.object(pg, "COMMAND_TIMEOUT", 1), self.assertRaises(subprocess.TimeoutExpired):
            pg.command("Build", [str(self.folder / "lake")], self.folder, dict(os.environ))
        self.assertStopped(start)


class WholeCheck(unittest.TestCase):
    """`check` from a patch to a verdict, on a small git checkout, with the Lean comparison and commands recorded."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.project, self.patch = Path(folder.name, "project"), Path(folder.name, "golf.patch")
        (self.project / FILE).parent.mkdir(parents=True)
        (self.project / FILE).write_text(ORIGINAL)
        (self.project / "README.md").write_text("x\n")
        self.git("init", "-q")
        self.git("add", "-A")
        self.git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "x")
        self.steps = []
        self.fails = None           # the step that fails
        self.edit(FILE, with_proof("h.symm"))

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.project), *args], check=True, capture_output=True, text=True).stdout

    def edit(self, path, text):
        """Make the patch: `path` with this text (None deletes it)."""
        (self.project / path).unlink(missing_ok=True) if text is None else (self.project / path).write_text(text)
        self.git("add", "-A")
        self.patch.write_text(self.git("diff", "--cached"))
        self.git("reset", "-q", "--hard")

    def step(self, name):
        self.steps.append(name)
        if name == self.fails:
            raise pg.Rejected(name)
        if name == "timeout" or self.fails == f"timeout {name}":
            raise subprocess.TimeoutExpired(name, 1)

    def run_check(self):
        def command(criterion, args, project, env):
            source, base = Path(env["CI_SOURCE"]), Path(env["CI_BASE"])
            self.assertEqual((source / FILE).read_text(), with_proof("h.symm"))
            self.assertEqual((base / FILE).read_text(), ORIGINAL)
            self.assertEqual(Path(env["CI_CHANGED_FILES"]).read_text(), f"{FILE}\n")
            self.assertEqual((project / FILE).read_text(), with_proof("h.symm"))
            self.step(criterion)
        with patch.object(pg, "command", command), patch.object(pg, "compare", lambda *a: self.step("compare")):
            pg.check(self.project, self.patch)

    def assertRestored(self):
        self.assertEqual((self.project / FILE).read_text(), ORIGINAL)
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_every_ci_script_runs_and_security_comes_first(self):
        self.run_check()
        scripts = sorted(p.name for p in pg.CI_SCRIPTS.iterdir() if p.is_file() and os.access(p, os.X_OK))
        self.assertEqual(self.steps, [scripts[0], "compare", "Build", *scripts[1:]])
        self.assertEqual(scripts[0], "05-static-security")
        self.assertIn("80-question-evidence", scripts)
        self.assertRestored()

    def test_any_failure_rejects_stops_and_restores(self):
        self.run_check()
        everything = self.steps
        for index, name in enumerate(everything):
            for fails, error in ((name, pg.Rejected), (f"timeout {name}", subprocess.TimeoutExpired)):
                with self.subTest(fails):
                    self.steps, self.fails = [], fails
                    with self.assertRaises(error):
                        self.run_check()
                    self.assertEqual(self.steps, everything[:index + 1])
                    self.assertRestored()

    def test_other_changes_run_nothing(self):
        for name, path, text in (("another file", "README.md", "y\n"), ("deletes the file", FILE, None),
                                 ("a new file", "PhyslibFrontier/B.lean", "x\n"), ("build settings", "lakefile.toml", "x\n")):
            with self.subTest(name):
                self.steps = []
                self.edit(path, text)
                with self.assertRaises(pg.Rejected):
                    self.run_check()
                self.assertEqual(self.steps, [])
                self.assertRestored()

    def test_patch_that_does_not_apply(self):
        self.patch.write_text(self.patch.read_text().replace("have h2", "have h3"))
        with self.assertRaises(pg.Rejected):
            self.run_check()
        self.assertEqual(self.steps, [])
        self.assertRestored()

    def test_uncommitted_work_is_not_touched(self):
        (self.project / FILE).write_text("my work")
        with self.assertRaises(SystemExit):
            self.run_check()
        self.assertEqual((self.project / FILE).read_text(), "my work")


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
            try:
                pg.compare(project, FILE, Path(folder, "old"), Path(folder, "new"))
            except pg.Rejected as problem:
                return str(problem)
            return None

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
