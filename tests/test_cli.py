import os
import subprocess
import sys
import tempfile
import unittest

import common


class CliTests(unittest.TestCase):
    def run_cli(self, *args):
        if not os.path.exists(common.DEMO):
            self.skipTest("demo/demo_before.wav missing (make it with train/demo.py)")
        out = os.path.join(tempfile.mkdtemp(dir=os.environ.get("TMPDIR")), "out.wav")
        r = subprocess.run(
            [sys.executable, os.path.join(common.APP, "pokervoice.py"), "--file", common.DEMO, out, *args],
            capture_output=True, text=True, cwd=common.ROOT, timeout=300,
        )
        return r, out

    def test_file_mode_fast_preset(self):
        r, out = self.run_cli("--preset", "fast")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertGreaterEqual(sum(l.startswith("muted") for l in r.stdout.splitlines()), 1)
        self.assertTrue(os.path.getsize(out) > 1000)

    def test_explicit_flags_override_preset(self):
        r, _ = self.run_cli("--preset", "fast", "--threshold", "1.1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("0 mutes", r.stdout)

    def test_unknown_preset_rejected(self):
        r, _ = self.run_cli("--preset", "turbo")
        self.assertNotEqual(r.returncode, 0)


if __name__ == "__main__":
    unittest.main()
