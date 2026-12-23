"""The golfed proof check (Proof-Golf/check): what it accepts and rejects. The Lean parts run on a small project
without Mathlib, and are skipped where Lean isn't installed; .github/workflows/proof-golf.yml runs them.
Run from Reviewer/: python3 -m unittest discover -s tests
"""

import importlib.machinery
import importlib.util
import os
import shutil
import tempfile
import unittest
from unittest.mock import patch
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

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
                with patch.object(pg.subprocess, "run", return_value=subprocess.CompletedProcess([], code, output, "")):
                    with self.assertRaises(pg.Rejected):
                        pg.golf(Path("."), "original", FILE, Path("."), Path("."))

    def test_valid_output(self):
        with patch.object(pg.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, '{"heartbeats": 42}', "")):
            self.assertEqual(pg.golf(Path("."), "original", FILE, Path("."), Path(".")), {"heartbeats": 42})


@unittest.skipUnless(shutil.which("lake"), "Lean isn't installed")
class Proofs(unittest.TestCase):
    def verdict(self, original, replacement):
        """None if accepted, or why not."""
        with tempfile.TemporaryDirectory() as folder:
            project = Path(folder, "project")
            for name, text in (("project", None), ("old", original), ("new", replacement)):
                (Path(folder, name) / FILE).parent.mkdir(parents=True)
                if text:
                    (Path(folder, name) / FILE).write_text(text, encoding="utf-8")
            (project / "lakefile.toml").write_text('name = "PhyslibFrontier"\n[[lean_lib]]\nname = "PhyslibFrontier"\n')
            (project / "lean-toolchain").write_text("leanprover/lean4:v4.37.0\n")
            try:
                pg.compare(project, FILE, Path(folder, "old"), Path(folder, "new"))
            except pg.Rejected as problem:
                return str(problem)
            return None

    def test_cases(self):
        files = [(ORIGINAL, new) if new else (with_proof("h.symm"), ORIGINAL) for new, _ in CASES.values()]
        with ThreadPoolExecutor(os.cpu_count()) as pool:
            verdicts = list(pool.map(lambda pair: self.verdict(*pair), files))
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
