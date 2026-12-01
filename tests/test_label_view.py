"""Runs the node tests of instrument_annotator/static/view.js and syntax-checks the page's inline script."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


@unittest.skipUnless(NODE, "node is not installed")
class ViewMathTests(unittest.TestCase):
    def test_label_view_js(self):
        r = subprocess.run([NODE, str(REPO / "tests/test_label_view.js")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_page_script_parses(self):
        html = (REPO / "instrument_annotator/static/index.html").read_text(encoding="utf-8")
        scripts = re.findall(r"<script>(.*?)</script>", html, flags=re.S)
        self.assertEqual(len(scripts), 1)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "page.js"
            p.write_text(scripts[0], encoding="utf-8")
            r = subprocess.run([NODE, "--check", str(p)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
