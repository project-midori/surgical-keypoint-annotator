"""Renames the images of one folder to 1.jpeg, 2.jpeg, ... and carries the change into the dataset's annotation
file. It also writes each annotated image's counts (expected_count, expected_count_by_category,
expected_count_by_type) from its instances.

    python tools/renumber_images.py                      # dataset and folder thumb_forceps
    python tools/renumber_images.py --dry-run            # only print what would change
    python tools/renumber_images.py --dataset thumb_forceps --folder data/images/my_images/thumb_forceps

Order: images that are already numbered keep their place, then every other name in natural order, so
"... 14.44.44.jpeg" < "... 14.44.44 (1).jpeg" < "... (2)" < "... (10)". Running it again after new photos are
added gives the new photos the next free numbers. The extension is kept (lower-cased): converting JPEG to PNG
would need an image library, would make the files several times larger and would not change a single pixel.

Close the annotator page first (unsaved edits in an open page belong to the old file names). Before anything
changes, a copy of the annotation file and an old -> new name map (CSV) go to data/annotations/.backups/.

Use it for datasets whose counts come from the annotations (thumb_forceps, depressors). A dataset with a manifest
(probes, sample_trays) keeps its manifest rows under the old names, and this tool does not rename them. See the
README, "Renumbering photos", for the rest (what stops it, what to do after a crash).
"""
import argparse
import csv
import json
import re
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from instrument_annotator import core  # noqa: E402

IMAGE_EXTS = (".jpg", ".jpeg", ".png")


def sort_key(path):
    """Numbered names first, by number; every other name after them in natural order (digits compared as numbers)."""
    stem = path.stem
    if stem.isdigit():
        return (0, int(stem), [])
    return (1, 0, [(0, int(t), "") if t.isdigit() else (1, 0, t.lower()) for t in re.findall(r"\d+|\D+", stem)])


def plan_renames(folder):
    """[(old Path, new Path)] for every image of the folder, in numbering order."""
    images = sorted((p for p in folder.iterdir()
                     if p.is_file() and p.suffix.lower() in IMAGE_EXTS and not p.name.startswith(".")), key=sort_key)
    return [(p, folder / f"{n}{p.suffix.lower()}") for n, p in enumerate(images, 1)]


def rename_files(pairs):
    """Two passes through temporary names, so 3.jpeg -> 1.jpeg and 1.jpeg -> 3.jpeg cannot collide.
    Undoes what it did if a rename fails."""
    moves = [(old, old.with_name(f".renumber_tmp_{i}{old.suffix}"), new)
             for i, (old, new) in enumerate(pairs) if old != new]
    done = []
    try:
        for old, tmp, _ in moves:
            old.rename(tmp)
            done.append((tmp, old))
        for _, tmp, new in moves:
            if new.exists():
                raise FileExistsError(f"{new} already exists")
            tmp.rename(new)
            done.append((new, tmp))
    except Exception:
        for src, dst in reversed(done):
            src.rename(dst)
        raise


def main():
    """Plan the new names, check them against the annotation file, back up, rename the photos, write the labels."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--dataset", default="thumb_forceps", help="dataset id in config/datasets.json")
    ap.add_argument("--folder", default="data/images/my_images/thumb_forceps", help="image folder, repo-relative")
    ap.add_argument("--datasets", default="config/datasets.json")
    ap.add_argument("--instruments", default="config/instruments.json")
    ap.add_argument("--dry-run", action="store_true", help="print the plan, change nothing")
    a = ap.parse_args()

    ds = next((d for d in core.load_json(ROOT / a.datasets)["datasets"] if d["id"] == a.dataset), None)
    if ds is None:
        sys.exit(f"unknown dataset '{a.dataset}' in {a.datasets}")
    cfg = core.load_json(ROOT / a.instruments)
    ann_path = core.safe_path(ROOT, ds["annotations"], must_exist=True)
    ann = core.load_json(ann_path)
    folder = core.safe_path(ROOT, a.folder, must_exist=True)
    if not folder.is_dir():
        sys.exit(f"{a.folder} is not a folder")

    pairs = plan_renames(folder)
    rel = lambda p: p.relative_to(ROOT).as_posix()  # noqa: E731
    mapping = {rel(old): rel(new) for old, new in pairs}
    folder_rel = rel(folder) + "/"
    stale = [k for k in ann["images"] if k.startswith(folder_rel) and "/" not in k[len(folder_rel):]
             and k not in mapping]
    if stale:
        sys.exit("annotations name images that are not in the folder (nothing changed):\n  " + "\n  ".join(stale))
    in_dataset = set(core.dataset_images(ds, ROOT))
    outside = [old for old in mapping if old not in in_dataset]
    if outside:
        sys.exit(f"{len(outside)} image(s) of {a.folder} are not part of dataset '{a.dataset}', e.g. {outside[0]}")

    before = json.dumps(ann["images"])
    images = {}
    for key, rec in ann["images"].items():
        new_key = mapping.get(key, key)
        if new_key != key:
            rec["image_id"] = core.image_id_for(new_key)
        images[new_key] = rec
    order = {new: i for i, new in enumerate(mapping.values())}
    images = dict(sorted(images.items(), key=lambda kv: (kv[0] in order, order.get(kv[0], 0))))

    counted, not_complete = [], []
    for key in mapping.values():
        rec = images.get(key)
        if rec is None:
            continue
        core.apply_annotation_counts(rec, cfg)
        if rec.get("expected_count_source") == core.COUNT_SOURCE_ANNOTATIONS:
            counted.append(key)
        elif rec.get("status") != "complete":
            not_complete.append(key)

    renamed = [(o, n) for o, n in mapping.items() if o != n]
    for old, new in mapping.items():
        rec = images.get(new)
        if rec and rec.get("expected_count_source") == core.COUNT_SOURCE_ANNOTATIONS:
            note = f"{rec['expected_count']} instances  {rec['expected_count_by_type']}  {rec['expected_count_by_category']}"
        elif rec:
            note = f"no counts written (status {rec.get('status')}, count source {rec.get('expected_count_source')})"
        else:
            note = "not annotated"
        print(f"{Path(old).name:45} -> {Path(new).name:10} {note}")
    print(f"\n{len(renamed)} of {len(mapping)} image(s) renamed, {len(counted)} counted from their instances.")
    if not_complete:
        print(f"{len(not_complete)} annotated image(s) are not marked complete, so they get no counts yet: "
              + ", ".join(Path(k).name for k in not_complete))
    if a.dry_run:
        print("dry run: nothing changed")
        return
    if json.dumps(images) == before and not renamed:
        print("nothing to change")
        return

    bak_dir = ann_path.parent / ".backups"
    bak_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    bak = bak_dir / f"renumber.{ann_path.stem}.{stamp}.json"   # not matched by the server's rolling backup clean-up
    shutil.copy2(ann_path, bak)
    map_csv = bak_dir / f"renumber.{ann_path.stem}.{stamp}.rename_map.csv"
    with open(map_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["old", "new"])
        w.writerows(mapping.items())

    rename_files([(old, new) for old, new in pairs])
    ann["images"] = images
    ann["revision"] = int(ann.get("revision", 0)) + 1
    ann["updated_at"] = core.now_iso()
    core.atomic_write_json(ann_path, ann)
    print(f"written {rel(ann_path)}\nbackup {rel(bak)}\nname map {rel(map_csv)}\n"
          "Reload the annotator page (F5) to see the new names.")


if __name__ == "__main__":
    main()
