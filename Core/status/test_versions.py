import base64
import json
import unittest
from unittest.mock import Mock

from versions import pinned_versions


class VersionsTest(unittest.TestCase):
    def test_reads_one_commit(self):
        main = "a" * 40
        manifest = {"packages": [{"name": "Physlib", "rev": "b" * 40},
                                 {"name": "mathlib", "rev": "c" * 40}]}
        get = Mock(return_value={"revision": main})
        content = Mock(side_effect=[base64.b64encode(b"leanprover/lean4:v4.36.0\n"),
                                    base64.b64encode(json.dumps(manifest).encode())])
        result = pinned_versions(get, content, "x/y")
        self.assertEqual(result, {"revision": main, "lean": "leanprover/lean4:v4.36.0",
                                  "physlib": "b" * 40, "mathlib": "c" * 40})
        self.assertEqual(get.call_args.args[0], "/projects/x%2Fy/branches/main")
        self.assertTrue(all(f"/commits/{main}/" in call.args[0] for call in content.call_args_list))

    def test_reuses_immutable_snapshot(self):
        previous = {"revision": "a" * 40, "lean": "lean", "mathlib": None, "physlib": None}
        content = Mock()
        self.assertEqual(pinned_versions(Mock(return_value={"revision": "a" * 40}), content,
                                         "P", previous), previous)
        content.assert_not_called()

    def test_invalid_revision(self):
        with self.assertRaises(ValueError):
            pinned_versions(Mock(return_value={"revision": "main"}), Mock(), "P")

    def test_missing_pins_are_not_invented(self):
        content = Mock(side_effect=[base64.b64encode(b"leanprover/lean4:v4.36.0\n"),
                                    base64.b64encode(b'{"packages": []}')])
        result = pinned_versions(Mock(return_value={"revision": "a" * 40}), content, "P")
        self.assertIsNone(result["physlib"])
        self.assertIsNone(result["mathlib"])


if __name__ == "__main__":
    unittest.main()
