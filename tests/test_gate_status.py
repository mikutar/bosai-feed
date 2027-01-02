import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from detail_gate import DetailGate


class Status(unittest.TestCase):
    def test_cli_never_creates_or_changes_ledger(self):
        with TemporaryDirectory() as d:
            path = Path(d) / "gate.db"
            def check(expected):
                before = path.read_bytes() if path.exists() else None
                cli = Path(__file__).resolve().parents[1] / "gate_status.py"
                result = subprocess.run([sys.executable, str(cli), str(path)], capture_output=True)
                self.assertEqual(result.returncode, expected, result.stderr)
                self.assertEqual(path.read_bytes() if path.exists() else None, before)
            check(2)
            gate = DetailGate(path)
            gate.initialize()
            check(0)
            self.assertTrue(gate.reserve(8, 512))
            check(1)
            self.assertFalse(gate.reserve(8, 512))
            gate.busy(600)
            check(0)
            self.assertFalse(gate.reserve(8, 512))
