import base64
import unittest
from unittest.mock import Mock

from versions import pinned_versions


class VersionsTest(unittest.TestCase):
    def test_reads_one_commit(self):
        main = "a" * 40
        get = Mock(return_value={"revision": main})
        content = Mock(return_value=base64.b64encode(b"leanprover/lean4:v4.36.0\n"))
        result = pinned_versions(get, content, "x/y")
        self.assertEqual(result, {"revision": main, "lean": "leanprover/lean4:v4.36.0"})
        content.assert_called_once()
        self.assertTrue(content.call_args.args[0].endswith("/files/lean-toolchain/content"))
        self.assertEqual(get.call_args.args[0], "/projects/x%2Fy/branches/main")
        self.assertTrue(all(f"/commits/{main}/" in call.args[0] for call in content.call_args_list))

    def test_reuses_immutable_snapshot(self):
        previous = {"revision": "a" * 40, "lean": "lean"}
        content = Mock()
        self.assertEqual(pinned_versions(Mock(return_value={"revision": "a" * 40}), content,
                                         "P", previous), previous)
        content.assert_not_called()

    def test_invalid_revision(self):
        with self.assertRaises(ValueError):
            pinned_versions(Mock(return_value={"revision": "main"}), Mock(), "P")

    def test_invalid_toolchain(self):
        content = Mock(return_value=base64.b64encode(b"first\nsecond"))
        with self.assertRaises(ValueError):
            pinned_versions(Mock(return_value={"revision": "a" * 40}), content, "P")


if __name__ == "__main__":
    unittest.main()
