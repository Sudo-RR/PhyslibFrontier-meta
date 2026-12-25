"""Finding existing declarations (writer/declarations.py): what it reads out of Lean files, that a search sees the
project's latest files, and that it runs in the sandbox.

Run from Writer/: python3 -m unittest discover -s tests
"""

import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

WRITER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WRITER / "writer"))
import declarations  # noqa: E402

try:
    import sandbox
    from agent import Context, make_tools
    LOADED = True
except ImportError:
    LOADED = False

MATHLIB = """/-! Norms. theorem notThis : a module comment -/
namespace Foo.Bar
/-- The norm of a scalar multiple. -/
@[simp]
theorem norm_smul_le (r : α) (x : β) :
    ‖r • x‖ ≤ ‖r‖ * ‖x‖ := by
  simp
section
lemma _root_.top_level : True := trivial
end
/- theorem commentedOut : False -/
instance : Inhabited Nat := ⟨0⟩
end Foo.Bar
def after (n : Nat) : Nat
  | 0 => 0
"""


class Reading(unittest.TestCase):
    def test_names_docstrings_and_statements(self):
        self.assertEqual(declarations.declarations(MATHLIB), [
            (5, "Foo.Bar.norm_smul_le", "The norm of a scalar multiple.",
             "theorem norm_smul_le (r : α) (x : β) : ‖r • x‖ ≤ ‖r‖ * ‖x‖", None),
            (9, "top_level", "", "lemma _root_.top_level : True", None),
            (14, "after", "", "def after (n : Nat) : Nat", None)])

    def test_what_to_additive_makes(self):
        read = lambda attribute: declarations.declarations(f"{attribute}\ntheorem mul_a : 1 = 1")[0][4]  # noqa: E731
        self.assertEqual([read(a) for a in ("@[to_additive]", "@[to_additive (attr := simp) add_b]", "@[simp,\n  to_additive]",
                                            "@[to_additive existing]", "/-- by to_additive -/", "")],
                         ["", "add_b", "", None, None, None])
        for name, given, made in (("mul_comm", "", "add_comm"), ("Fintype.prod_eq_single", "", "Fintype.sum_eq_single"),
                                  ("Submonoid.pow_mem", "", "AddSubmonoid.nsmul_mem"), ("CommMonoid", "", "AddCommMonoid"),
                                  ("Pi.mulSingle", "", "Pi.single"), ("one_le_inv", "", "nonneg_neg"), ("MulAction.a", "AddAction.b", "AddAction.b")):
            self.assertIn(made, declarations.additive_names(name, given))

    def test_nothing_unprintable_is_shown(self):
        self.assertEqual(declarations.clean("a\x1b[31m\u202eb\n c"), "a [31m b c")


class Searching(unittest.TestCase):
    """Run as the sandbox runs it: on its own, in the project folder, with no locale set."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        packages = self.root / ".lake" / "packages"
        self.write(packages / "mathlib" / "Mathlib" / "Norm.lean", MATHLIB)
        self.write(packages / "Physlib" / "Physlib" / "Mirror.lean", "/-- A plane mirror. -/\nstructure Mirror where\n")
        self.write(packages / "Physlib" / "PhyslibAlpha" / "Mirror.lean", "/-- A plane mirror. -/\ndef Alpha := 1\n")
        self.ours = self.root / "PhyslibFrontier" / "New.lean"
        self.write(self.ours, "/-- The old mirror. -/\ndef oldMirror := 1\n")
        self.index = packages / declarations.INDEX.name

    @staticmethod
    def write(path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def find(self, query):
        done = subprocess.run([sys.executable, "-I", str(WRITER / "writer" / "declarations.py"), query], cwd=self.root,
                              env={"LC_ALL": "C"}, capture_output=True, check=True)
        return done.stdout.decode()

    def test_by_meaning_name_and_type(self):
        for query in ("norm of a scalar multiple", "Foo.Bar.norm_smul_le", "‖a • b‖ ≤ ‖a‖ * ‖b‖"):
            self.assertEqual(self.find(query).splitlines()[:2],
                             ["Foo.Bar.norm_smul_le : theorem norm_smul_le (r : α) (x : β) : ‖r • x‖ ≤ ‖r‖ * ‖x‖",
                              "  .lake/packages/mathlib/Mathlib/Norm.lean:5"])
        self.assertEqual(self.find("zebra"), "No matches.\n")
        self.assertIn("describe the declaration", self.find('" ) the'))

    def test_an_exact_name_comes_first(self):
        self.write(self.ours, "".join(f"def mirror{n} (mirror : Mirror) := 1\n" for n in range(20)) + "namespace A\ndef mirror := 1\n")
        self.assertTrue(self.find("A.mirror").startswith("A.mirror : def mirror\n"))
        self.assertIn("A.mirror : def mirror\n", "".join(self.find("mirror").splitlines(True)[:4]))

    def test_a_lemma_made_by_to_additive_is_found_if_it_is_used(self):
        text = "class abbrev Foo := Bar\n\n@[to_additive]\ntheorem prod_eq_single : ∏ x, f x = f a := sorry\n\n@[to_additive]\ntheorem mul_unused : 1 = 1\n"
        self.write(self.root / ".lake" / "packages" / "mathlib" / "Mathlib" / "Prod.lean", text)
        self.write(self.ours, "def new := sum_eq_single\n")
        self.assertIn("sum_eq_single : made by `to_additive` from prod_eq_single : theorem", self.find("sum_eq_single"))
        self.assertNotIn("add_unused", self.find("add_unused"))
        self.assertTrue(self.find("Foo").startswith("Foo : class abbrev Foo\n"))

    def test_physlib_alpha_is_left_out(self):
        found = self.find("plane mirror")
        self.assertIn("Mirror : structure Mirror", found)
        self.assertNotIn("Alpha", found)

    def test_the_projects_files_are_read_again_when_they_change(self):
        self.assertIn("oldMirror", self.find("mirror"))
        self.write(self.ours, "/-- A curved mirror. -/\ndef newMirror := 1\n")
        self.write(self.ours.with_name("Another.lean"), "def anotherMirror := 1\n")
        found = self.find("mirror")
        self.assertNotIn("oldMirror", found)
        self.assertIn("newMirror", found)
        self.assertIn("anotherMirror", found)
        self.ours.unlink()
        self.assertNotIn("newMirror", self.find("mirror"))

    def test_a_damaged_index_is_made_again(self):
        self.find("mirror")
        self.index.write_bytes(b"not a database" * 100)
        self.assertIn("oldMirror", self.find("mirror"))
        self.assertEqual([p.name for p in self.index.parent.glob(".decl*")], [self.index.name])


@unittest.skipUnless(LOADED, "needs the writer's packages")
class Tool(unittest.TestCase):
    def test_it_runs_in_the_sandbox_without_a_shell_or_the_network(self):
        box = sandbox.Sandbox.__new__(sandbox.Sandbox)
        box.cfg = {"command_timeout_minutes": 60}
        query = "x'; rm -rf /work #"
        with mock.patch.object(box, "_ensure_dependencies", return_value=None), \
                mock.patch.object(box, "_work_mounts", return_value=["work"]), mock.patch.object(box, "_run") as ran:
            box.find_declaration(query)
        (command,), options = ran.call_args
        self.assertEqual(command, ["python3", "-I", "/declarations.py", query])
        self.assertEqual(options["network"], "none")
        self.assertTrue(options["mounts"][1].endswith("dst=/declarations.py,readonly"))

    def test_the_agent_is_told_when_a_search_fails(self):
        box = types.SimpleNamespace(find_declaration=lambda query: sandbox.Result(1, "no packages"))
        ctx = Context(workspace=None, sandbox=box, may_change=None, check=None, can_update_dependencies=False,
                      output_characters=1000)
        find = next(tool for tool in make_tools(ctx) if tool.name == "find_declaration")
        self.assertEqual(find.call({"query": "mirror"}), "Error: no packages")


if __name__ == "__main__":
    unittest.main()
