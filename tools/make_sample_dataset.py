"""Builds the sample dataset data/images/sample_trays/ (pure Python, no PIL):

  tray_01.png ... tray_05.png   synthetic trays with ring-handled forceps, thumb forceps and Mayo scissors
  manifest.csv                  what each image contains: exact count per instrument type + arrangement/viewpoint
  reference_annotations.json    the true keypoints (native 2.0 format), to compare your annotations against

and registers the "sample_trays" dataset in config/datasets.json (if missing).

    python tools/make_sample_dataset.py
"""
import csv
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
from make_demo_images import DARK, METAL, Canvas, curve, ring_forceps, thumb_forceps  # noqa: E402

from instrument_annotator import core  # noqa: E402

OUT_REL = "data/images/sample_trays"
OUT = ROOT / OUT_REL
TYPES = ("ring_handled_forceps", "thumb_forceps", "mayo_scissors")


def kp(x, y):
    return {"x": round(x, 1), "y": round(y, 1), "visibility": 2}


def blade(c, a, b, r0, r1):
    n = max(1, int(math.hypot(b[0] - a[0], b[1] - a[1]) / 2))
    for col, extra in ((DARK, 3), (METAL, 0)):
        for k in range(n + 1):
            t = k / n
            c.disc(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, r0 + (r1 - r0) * t + extra, col)


def scissors(c, pivot, direction_deg, length=420, open_deg=14, ring_spread=70):
    """Mayo scissors: rings behind the pivot, two blades in front. Returns the true keypoints."""
    a = math.radians(direction_deg)
    ux, uy, nx, ny = math.cos(a), math.sin(a), -math.sin(a), math.cos(a)
    px, py = pivot
    rings = [(px - ux * length * 0.55 + nx * ring_spread * 0.5 * s, py - uy * length * 0.55 + ny * ring_spread * 0.5 * s)
             for s in (1, -1)]
    half = math.radians(open_deg) / 2
    tips = [(px + length * 0.5 * math.cos(a + half * s), py + length * 0.5 * math.sin(a + half * s)) for s in (1, -1)]
    for (rx, ry) in rings:
        c.stroke([(rx + ux * 30, ry + uy * 30), (px, py)], 6)
        c.stroke([(rx + 30 * math.cos(t / 30 * 2 * math.pi), ry + 30 * math.sin(t / 30 * 2 * math.pi)) for t in range(31)], 5)
    for (tx, ty) in tips:
        blade(c, (px, py), (tx, ty), 9, 2.5)
    c.disc(px, py, 12, DARK)
    c.disc(px, py, 8, METAL)
    return {"pivot": kp(px, py), "ring_1": kp(*rings[0]), "ring_2": kp(*rings[1]),
            "tip_1": kp(*tips[0]), "tip_2": kp(*tips[1])}


def ring(c, handle, tip, spread=70):
    ring_forceps(c, handle, tip, spread)
    return {"handle": kp(*handle), "tip": kp(*tip)}


def thumb(c, base, tip_a, tip_b):
    thumb_forceps(c, base, tip_a, tip_b)
    mid = ((tip_a[0] + tip_b[0]) / 2, (tip_a[1] + tip_b[1]) / 2)
    grip = (base[0] + (mid[0] - base[0]) * 0.62, base[1] + (mid[1] - base[1]) * 0.62)
    return {"base": kp(*base), "grip_center": kp(*grip), "tip_a": kp(*tip_a), "tip_b": kp(*tip_b)}


# image name -> (arrangement, notes, [(type, draw function, args)])
TRAYS = {
    "tray_01.png": ("spread_out", "one of each type", [
        ("ring_handled_forceps", ring, ((230, 170), (1010, 230))),
        ("thumb_forceps", thumb, ((200, 470), (1000, 400), (980, 560))),
        ("mayo_scissors", scissors, ((640, 760), 0)),
    ]),
    "tray_02.png": ("spread_out", "closed thumb forceps and closed scissors (coincident tips)", [
        ("thumb_forceps", thumb, ((180, 160), (960, 260), (960, 260))),
        ("thumb_forceps", thumb, ((200, 420), (1000, 380), (970, 520))),
        ("mayo_scissors", scissors, ((640, 730), 0, 420, 0)),
    ]),
    "tray_03.png": ("packed", "three ring forceps side by side plus scissors", [
        ("ring_handled_forceps", ring, ((240, 150), (1020, 190))),
        ("ring_handled_forceps", ring, ((240, 300), (1020, 330))),
        ("ring_handled_forceps", ring, ((240, 450), (1020, 470))),
        ("mayo_scissors", scissors, ((700, 720), 4)),
    ]),
    "tray_04.png": ("partially_overlapping", "instruments crossing each other", [
        ("ring_handled_forceps", ring, ((260, 640), (1040, 700))),
        ("thumb_forceps", thumb, ((180, 160), (1000, 560), (980, 640))),
        ("mayo_scissors", scissors, ((760, 300), -150)),
        ("mayo_scissors", scissors, ((520, 420), 35, 420, 20)),
    ]),
    "tray_05.png": ("spread_out", "two scissors, no forceps", [
        ("mayo_scissors", scissors, ((640, 260), 0)),
        ("mayo_scissors", scissors, ((640, 640), 180, 420, 10)),
    ]),
}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    cfg = core.load_json(ROOT / "config/instruments.json")
    idx = core.index_config(cfg)
    missing = [t for t in TYPES if t not in idx["types"]]
    if missing:
        sys.exit(f"add these instrument types first: {missing}\n"
                 "  python -m instrument_annotator.cli add-instrument config/instrument_types/mayo_scissors.json")
    ds = {"id": "sample_trays", "name": "Sample trays (3 instrument types, exact counts)",
          "description": "Synthetic trays from tools/make_sample_dataset.py. manifest.csv lists exactly what each image "
                         "contains; reference_annotations.json holds the true keypoints.",
          "annotations": "data/annotations/sample_trays.json", "manifest": f"{OUT_REL}/manifest.csv",
          "images": {"globs": [f"{OUT_REL}/*.png"], "list": [], "exclude": []},
          "expected_count": {"source": "manifest"}, "metadata_rules": [], "default_instrument_type": "mayo_scissors"}
    ref = core.new_annotation_file(ds)
    rows = [["image", *TYPES, "arrangement", "viewpoint", "notes"]]
    for name, (arrangement, notes, items) in TRAYS.items():
        c = Canvas(1200, 900)
        rec = core.new_image_record(f"{OUT_REL}/{name}", dims={"width": 1200, "height": 900})
        counts = {t: 0 for t in TYPES}
        for n, (tid, fn, args) in enumerate(items, 1):
            kps = fn(c, *args)
            schema = idx["schemas"][idx["types"][tid]["keypoint_schema"]]
            rec["instances"].append({"instance_id": f"inst_{n:03d}", "instrument_type": tid, "subtype": None,
                                     "keypoint_schema": schema["id"], "schema_version": schema["version"],
                                     "keypoints": kps, "notes": "", "status": "complete", "source": "reference"})
            counts[tid] += 1
        c.save(OUT / name)
        rec.update({"next_instance": len(items) + 1, "arrangement": arrangement, "viewpoint": "overhead",
                    "status": "complete", "notes": notes})
        ref["images"][f"{OUT_REL}/{name}"] = rec
        rows.append([name, *[counts[t] for t in TYPES], arrangement, "overhead", notes])
    with open(OUT / "manifest.csv", "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows(rows)
    res = core.validate_annotations(ref, cfg)
    errs = [i for i in res["issues"] if i["level"] == "error"]
    assert not errs, errs
    core.atomic_write_json(OUT / "reference_annotations.json", ref)

    dpath = ROOT / "config/datasets.json"
    dcfg = core.load_json(dpath)
    if not any(d["id"] == "sample_trays" for d in dcfg["datasets"]):
        dcfg["datasets"].insert(1, ds)
        core.atomic_write_json(dpath, dcfg)
        print("registered dataset 'sample_trays' in config/datasets.json")
    print(f"wrote {len(TRAYS)} images, manifest.csv and reference_annotations.json to {OUT}")
    for r in rows:
        print("  " + ",".join(map(str, r)))


if __name__ == "__main__":
    main()
