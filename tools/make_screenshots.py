"""Regenerates the guide screenshots in docs/img/ (needs node >= 22 and Chrome/Edge).

Works on a throw-away copy of the project (config + sample trays) with an example sub-category
("Hemostatic forceps" under Forceps) and type ("Kelly forceps") added, so your real files are not touched.

    python tools/make_screenshots.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from instrument_annotator import core  # noqa: E402
from instrument_annotator.server import make_server  # noqa: E402
from tests.run_browser_e2e import CHROME, NODE, free_port  # noqa: E402

OUT = ROOT / "docs" / "img"


def main():
    if not (NODE and CHROME):
        sys.exit("needs node and Chrome/Edge")
    tmp = Path(tempfile.mkdtemp(prefix="annot_shots_"))
    try:
        shutil.copytree(ROOT / "config", tmp / "config")
        shutil.copytree(ROOT / "data/images/sample_trays", tmp / "data/images/sample_trays")
        cfg = core.load_json(tmp / "config/instruments.json")
        cfg["categories"].append({"id": "hemostatic_forceps", "name": "Hemostatic forceps", "parent": "forceps",
                                  "description": "Clamps for vessels", "archived": False})
        cfg, _ = core.add_instrument_definitions(cfg, [{
            "id": "kelly_forceps", "name": "Kelly forceps", "category": "hemostatic_forceps",
            "keypoint_schema": "ring_forceps", "color": "#db2777", "subtypes": ["straight", "curved"],
            "description": "Hemostatic clamp, ring handles.", "instructions": "Handle first, then tip."}])
        core.atomic_write_json(tmp / "config/instruments.json", cfg)
        ds = json.loads((tmp / "config/datasets.json").read_text(encoding="utf-8"))
        ds["datasets"] = [d for d in ds["datasets"] if d["id"] == "sample_trays"]
        core.atomic_write_json(tmp / "config/datasets.json", ds)
        port = free_port()
        srv, _ = make_server(port, tmp, quiet=True)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        OUT.mkdir(parents=True, exist_ok=True)
        env = dict(os.environ, PORT=str(port), OUT=str(OUT), CHROME=CHROME,
                   REF=str(tmp / "data/images/sample_trays/reference_annotations.json"))
        r = subprocess.run([NODE, str(ROOT / "tools/screenshots.mjs")], env=env, text=True, capture_output=True, timeout=300)
        srv.shutdown()
        print(r.stdout, r.stderr)
        shutil.rmtree(OUT / ".prof", ignore_errors=True)
        sys.exit(r.returncode)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
