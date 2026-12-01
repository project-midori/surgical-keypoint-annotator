"""Browser end-to-end test of the annotator page (optional: needs node >= 22 and Chrome/Chromium/Edge).

Builds a throw-away project folder (the instrument config, two synthetic photos and a small legacy points
file), starts the server on it and runs tests/e2e_browser.mjs, which clicks through the
UI in headless Chrome: instances, auto-advance, occlusion, Alt+click coincident tips, drag, zoom, undo/redo,
deletion, legacy association, recovery, save conflicts, the instrument manager (new type, schema version bump,
migration), exports, metadata and dataset switching. Nothing in the real project folder is touched.

    python -m unittest tests.run_browser_e2e            # skipped if node or a browser is missing
    E2E_KEEP=1 python -m unittest tests.run_browser_e2e # keep the temp folder + screenshots
"""
import json
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

from instrument_annotator.server import make_server
from tests.test_annotation_core import write_png

REPO = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
CANDIDATES = [os.environ.get("CHROME"), shutil.which("chromium"), shutil.which("google-chrome"), shutil.which("chrome"),
              r"C:\Program Files\Google\Chrome\Application\chrome.exe",
              r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
              "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"]
CHROME = next((c for c in CANDIDATES if c and Path(c).exists()), None)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def pattern_png(path, w, h, seed):
    write_png(path, w, h)  # plain image is enough for coordinates; content does not matter


@unittest.skipUnless(NODE and CHROME, "needs node and a Chrome/Chromium/Edge executable")
class BrowserE2E(unittest.TestCase):
    def test_ui_end_to_end(self):
        tmp = Path(tempfile.mkdtemp(prefix="annot_e2e_"))
        try:
            (tmp / "data/labels").mkdir(parents=True)
            (tmp / "data/photos/t").mkdir(parents=True)
            shutil.copy(REPO / "config/instruments.json", tmp / "data/labels/instruments.json")
            pattern_png(tmp / "data/photos/t/2_a.png", 1200, 900, 0)
            pattern_png(tmp / "data/photos/t/3_b_spread.png", 900, 1200, 3)
            (tmp / "data/labels/points.json").write_text(json.dumps({"data/photos/t/3_b_spread.png": {
                "tip": [[100, 1000], [400, 1050], [700, 1000]], "handle": [[120, 200], [420, 220], [690, 210]]}}))
            (tmp / "data/labels/datasets.json").write_text(json.dumps({"datasets": [
                {"id": "e2e", "name": "E2E test", "annotations": "data/labels/instances.json",
                 "legacy_labels": "data/labels/points.json", "images": {"globs": ["data/photos/t/*.png"]},
                 "expected_count": {"source": "filename", "pattern": r"^(\d+)_"},
                 "metadata_rules": [{"field": "arrangement", "pattern": r"_spread\.", "value": "spread_out"}],
                 "default_instrument_type": "ring_handled_forceps"},
                {"id": "second", "name": "Second dataset", "annotations": "data/labels/second.json",
                 "images": {"list": ["data/photos/t/2_a.png"]}}]}))
            port = free_port()
            srv, _ = make_server(port, tmp, "data/labels/datasets.json", "data/labels/instruments.json",
                                 "data/labels/.backups", quiet=True)
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                env = dict(os.environ, E2E_ROOT=str(tmp), E2E_OUT=str(tmp), E2E_PORT=str(port), CHROME=CHROME)
                r = subprocess.run([NODE, str(REPO / "tests/e2e_browser.mjs")], env=env, capture_output=True,
                                   text=True, timeout=300)
            finally:
                srv.shutdown()
                srv.server_close()
            print(r.stdout[-3000:])
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        finally:
            if os.environ.get("E2E_KEEP"):
                print("kept", tmp)
            else:
                shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
