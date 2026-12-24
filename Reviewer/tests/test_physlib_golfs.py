"""The golfed proof check (Proof-Golf/check) on real proofs: golfs merged into Physlib, from its git history.

`physlib_golfs.json` holds each lemma's statement, its proof before and after the golf, the Physlib commit that golfed
it, and the verdict. The golfed proofs are the ones in Physlib today; the test puts the old one back, and checks the
step from it to today's. Not every merged golf is accepted: some have more tokens, or cost Lean more.

Needs a checkout of PhyslibFrontier with its dependencies downloaded, named by GOLF_PROJECT, and is skipped without;
.github/workflows/proof-golf.yml runs it. When Physlib is updated and a lemma here changes, replace that lemma.
"""

import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

try:
    from test_proof_golf import pg              # run by `unittest discover -s tests`
except ImportError:
    from tests.test_proof_golf import pg

GOLFS = json.loads((Path(__file__).parent / "physlib_golfs.json").read_text(encoding="utf-8"))
PROJECT = os.environ.get("GOLF_PROJECT")


@unittest.skipUnless(PROJECT, "GOLF_PROJECT isn't set")
class PhyslibGolfs(unittest.TestCase):
    def verdict(self, file, original, replacement):
        with tempfile.TemporaryDirectory() as folder:
            for name, text in (("old", original), ("new", replacement)):
                (Path(folder, name) / file).parent.mkdir(parents=True)
                (Path(folder, name) / file).write_text(text, encoding="utf-8")
            try:
                pg.compare(Path(PROJECT).resolve(), file, Path(folder, "old"), Path(folder, "new"))
            except pg.Rejected as problem:
                return str(problem)
            return "accepted"

    def judge(self, golf):
        """The verdict on the golf, and on each way of cheating with the same lemma."""
        today = (Path(PROJECT) / ".lake/packages/Physlib" / golf["file"]).read_text(encoding="utf-8")
        golfed = golf["statement"] + golf["golfed"]
        if today.count(golfed) != 1:
            return {"golf": "this lemma has changed in Physlib: replace it in physlib_golfs.json"}
        before = today.replace(golfed, golf["statement"] + golf["original"])
        changed = {
            "golf": golfed,
            "sorry": golf["statement"] + ":= sorry",
            "another lemma": golfed + "\n\nlemma extra_lemma : True := trivial",
            "an axiom": golf["statement"] + ":= by\n  exact extra_axiom.elim\naxiom extra_axiom : False",
            "another statement": "@[deprecated \"x\" (since := \"2026-01-01\")]\n" + golfed,
        }
        return {name: self.verdict(golf["file"], before, today.replace(golfed, text)) for name, text in changed.items()}

    def test_golfs(self):
        expected = {"sorry": "compile cleanly", "another lemma": "something after it", "an axiom": "something after it",
                    "another statement": "outside the proof"}
        with ThreadPoolExecutor(2) as pool:
            verdicts = list(pool.map(self.judge, GOLFS))
        for golf, found in zip(GOLFS, verdicts):
            with self.subTest(golf["lemma"]):
                self.assertTrue(found["golf"].startswith(golf["verdict"]), found["golf"])
            for name, why in expected.items():
                with self.subTest(golf["lemma"], cheat=name):
                    self.assertIn(why, found.get(name, ""))


if __name__ == "__main__":
    unittest.main()
