import unittest
from observatory import goal_files, goal_transitions, inventory, source_file


class ObservatoryTest(unittest.TestCase):
    def test_nested_comments_and_strings(self):
        text = '/- def false1 := 1 /- lemma false2 := 2 -/ -/\n-- theorem false3\nnoncomputable def real := "lemma fake"\nlemma x : True := trivial\nimport PhyslibFrontier.Basic\n'
        result = source_file(text)
        self.assertEqual(result["definitions"], 1)
        self.assertEqual(result["results"], 1)
        self.assertEqual(result["imports"], ["PhyslibFrontier.Basic"])

    def test_inventory_separates_goal_evidence(self):
        paths = {
            "PhyslibFrontier/QM/Foo.lean": "def x := 1\nlemma y : True := trivial\n",
            "PhyslibFrontier/QM/Bar.lean": "import PhyslibFrontier.QM.Foo\n",
            "Goals/g1/Goal.md": "", "Goals/g1/Evidence/Basic.md": "",
            "Goals/g1/Evidence/Challenge.lean": "def challenge : Prop := True",
            "Goals/g1/Evidence/Solution.lean": "lemma solution : challenge := trivial",
            "Goals/g2/Goal.md": "", "Goals/g2/Evidence/Basic.md": "",
            "Goals/g3/Goal.md": "", "Goals/README.md": "",
            "Directions/lamb-shift.md": "",
            "Papers/2601.12345/_defaults.json": "{}",
            "Papers/2601.12345/links.jsonl": '{"relation":"exactMatch"}\n{"relation":"noMatch"}\n',
        }
        state = inventory(paths, paths.__getitem__)
        self.assertEqual(state["library"]["files"], 2)
        self.assertEqual(state["library"]["results"], 1)
        self.assertEqual(state["subjects"]["QM"]["definitions"], 1)
        self.assertEqual(state["most_imported"], {"PhyslibFrontier.QM.Foo": 1})
        self.assertEqual(state["science"], {"goals": 3, "solution_evidence": 1, "partial_evidence": 1,
                                             "no_evidence": 1, "complete_evidence": 1, "directions": 1, "papers": 1,
                                             "annotation_records": 2, "invalid_annotation_records_or_files": 0})

    def test_solution_file_and_literature_relations(self):
        paths = {"Goals/g/Goal.md": "", "Goals/g/Evidence/Solution.lean": "",
                 "Papers/2601.12345/_defaults.json": "{}", "Papers/2601.12345/links.jsonl": '{"relation":"noMatch"}',
                 "Papers/2601.99999/links.jsonl": '{"relation":"exactMatch"}'}
        result = inventory(paths, paths.__getitem__)
        self.assertEqual(result["science"]["solution_evidence"], 1)
        self.assertEqual(result["science"]["complete_evidence"], 0)
        self.assertEqual(result["science"]["papers"], 1)
        self.assertEqual(result["literature_relations"], {"noMatch": 1})

    def test_goal_transitions_and_left_censoring(self):
        snapshots = [(100, {"old"}, set()), (200, {"old", "new"}, {"old"}),
                     (300, {"old", "new"}, {"old", "new"})]
        result = goal_transitions(snapshots, 150)
        self.assertEqual(result["observed_completion_seconds"], [100])
        self.assertEqual(result["completion_events_missing_creation"], 1)
        self.assertEqual(sum(x["new_solution_evidence"] for x in result["events"]), 2)
        self.assertEqual(goal_files(["Goals/g/Goal.md", "Goals/g/Evidence/Solution.lean"]), ({"g"}, {"g"}))

    def test_invalid_paper_file(self):
        paths = {"Papers/2601.12345/_defaults.json": "{}", "Papers/2601.12345/links.jsonl": "not JSON"}
        result = inventory(paths, paths.__getitem__)
        self.assertEqual(result["science"]["invalid_annotation_records_or_files"], 1)
        self.assertEqual(result["science"]["annotation_records"], 0)


if __name__ == "__main__":
    unittest.main()
