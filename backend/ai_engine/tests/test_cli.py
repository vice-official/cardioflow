import json
import os
from pathlib import Path
import subprocess
import sys
import unittest


class CardioFlowCliTest(unittest.TestCase):
    def test_demo_emits_synthetic_case(self):
        root = Path(__file__).resolve().parents[1]
        result = subprocess.run(
            [sys.executable, "-m", "cardioflow"],
            cwd=root,
            env={**os.environ, "PYTHONPATH": str(root / "src")},
            check=True,
            capture_output=True,
            text=True,
        )
        self.assertEqual(
            json.loads(result.stdout),
            {"case_id": "synthetic-001", "synthetic": True},
        )
