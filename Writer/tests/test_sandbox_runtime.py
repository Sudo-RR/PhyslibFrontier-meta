"""Which Docker runtime the writer's sandbox uses (writer/sandbox.py): gVisor on KVM when Docker has it
(runsc-kvm), else gVisor (runsc), else none, an ordinary container. Run from Writer/: python3 -m unittest
discover -s tests
"""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "writer"))
import sandbox  # noqa: E402


def runtime_with(runtimes: str):
    with tempfile.TemporaryDirectory() as folder, mock.patch.object(sandbox, "docker", return_value=runtimes):
        return sandbox.Sandbox({"sandbox": {}}, {}, Path(folder), Path(folder) / "state").runtime


class RuntimeTest(unittest.TestCase):
    def test_gvisor_on_kvm_comes_first(self):
        self.assertEqual(runtime_with('{"runc":{},"runsc":{},"runsc-kvm":{}}'), "runsc-kvm")

    def test_gvisor_without_kvm(self):
        self.assertEqual(runtime_with('{"runc":{},"runsc":{}}'), "runsc")

    def test_no_gvisor(self):
        self.assertIsNone(runtime_with('{"runc":{}}'))


if __name__ == "__main__":
    unittest.main()
