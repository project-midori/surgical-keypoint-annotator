"""Command-line tools for the instance-based annotations (no server needed). Run from the "annotation tool" folder.

  # legacy points.json -> native 2.0 file (points kept UNASSOCIATED for review in the UI; legacy file untouched)
  python -m instrument_annotator.cli migrate --dataset DATASET
  #   ... optionally turn every legacy handle into its own (needs_review) ring-forceps instance:
  python -m instrument_annotator.cli migrate --dataset DATASET \
      --handles-as-instances ring_handled_forceps --out data/annotations/midori_photos.json --force

  # exports (written to exports/ by default)
  python -m instrument_annotator.cli export --dataset DATASET --format legacy
  python -m instrument_annotator.cli export --dataset DATASET --format legacy \
      --types thumb_forceps --map thumb_forceps:base=handle          # thumb forceps base -> "handle" field
  python -m instrument_annotator.cli export --dataset DATASET --format counting --types ring_handled_forceps
  python -m instrument_annotator.cli export --dataset DATASET --format heatmap
  python -m instrument_annotator.cli export --dataset DATASET --format coco

  python -m instrument_annotator.cli validate --dataset DATASET
  python -m instrument_annotator.cli migrate-schema --dataset DATASET --schema thumb_forceps [--apply]
  python -m instrument_annotator.cli check-config

  # instrument types: one small JSON file per type (see config/instrument_types/)
  python -m instrument_annotator.cli add-instrument config/instrument_types/mayo_scissors.json [--replace]
  python -m instrument_annotator.cli show-instrument thumb_forceps [--out config/instrument_types/thumb_forceps.json]
  python -m instrument_annotator.cli list-instruments
  python -m instrument_annotator.cli list-classes                       # the whole category / type / subtype tree

  # classes: main categories, sub-categories and subtypes
  python -m instrument_annotator.cli add-category --id needle_holders --name "Needle holders"
  python -m instrument_annotator.cli add-category --id hemostatic_forceps --name "Hemostatic forceps" --parent forceps
  python -m instrument_annotator.cli add-subtype --type mayo_scissors --id tungsten_carbide --name "Tungsten carbide"

  # datasets: register an image folder + create its manifest.csv (what each image contains)
  python -m instrument_annotator.cli new-dataset --id tray_set_2 --images data/images/tray_set_2
  python -m instrument_annotator.cli manifest-template --dataset tray_set_2 --out data/images/tray_set_2/manifest_new.csv
"""
import argparse
import csv
import json
import sys
from pathlib import Path

from instrument_annotator import core

ROOT = Path(__file__).resolve().parents[1]          # the project folder ("annotation tool")
DATASETS = Path("config/datasets.json")
INSTRUMENTS = Path("config/instruments.json")
LABEL_EXPORTS = Path("exports")


def _rel(p):
    p = Path(p)
    return p if p.is_absolute() else ROOT / p


def _dataset(a):
    dcfg = core.load_json(_rel(a.datasets))
    errs = [i for i in core.validate_datasets_config(dcfg) if i["level"] == "error"]
    if errs:
        sys.exit("invalid datasets config: " + "; ".join(i["message"] for i in errs))
    for d in dcfg["datasets"]:
        if a.dataset in (None, d["id"]):
            return d
    sys.exit(f"unknown dataset '{a.dataset}' (have: {', '.join(d['id'] for d in dcfg['datasets'])})")


def _instruments(a):
    p = _rel(a.instruments)
    return core.load_json(p) if p.exists() else core.default_instrument_config()


def _annotations(a, ds):
    p = _rel(a.annotations or ds["annotations"])
    if not p.exists():
        sys.exit(f"{p} does not exist (run `migrate` first?)")
    ann = core.load_json(p)
    if core.is_legacy_format(ann):
        sys.exit(f"{p} is a legacy points file; run `migrate` first")
    return ann, p


def _protect(out, force, *protected):
    out = Path(out).resolve()
    for p in protected:
        if p and out == Path(p).resolve():
            sys.exit(f"refusing to overwrite {p}: original annotation files are never overwritten by this tool")
    if out.exists() and not force:
        sys.exit(f"{out} exists; pass --force to overwrite it")


def cmd_migrate(a):
    ds = _dataset(a)
    src = a.legacy or ds.get("legacy_labels")
    if not src:
        sys.exit("no legacy file: pass --legacy or set legacy_labels in the dataset")
    legacy = core.load_json(_rel(src))
    out = _rel(a.out or ds["annotations"])
    _protect(out, a.force, _rel(src))
    ann = core.migrate_legacy(legacy, ds, ROOT, src)
    n_conv = 0
    if a.handles_as_instances:
        for rec in ann["images"].values():
            n_conv += core.legacy_handles_to_instances(rec, _instruments(a), a.handles_as_instances,
                                                       field=a.handle_field)
    core.atomic_write_json(out, ann)
    n_pts = sum(len(v) for r in ann["images"].values() for v in (r.get("legacy_points") or {}).values())
    print(f"{out}: {len(ann['images'])} images, {n_pts} unassociated legacy points"
          + (f", {n_conv} '{a.handle_field}' points turned into needs_review instances" if n_conv else "")
          + f"\n(source {src} was not modified)")


def cmd_export(a):
    ds = _dataset(a)
    ann, ann_path = _annotations(a, ds)
    cfg = _instruments(a)
    kw = dict(types=a.types or None, categories=a.categories or None, field_maps=core.parse_field_maps(a.map),
              include_legacy=not a.no_legacy_points, min_visibility=a.min_visibility)
    if a.format == "native":
        kw = {}
    elif a.format in ("heatmap", "coco"):
        kw = {"types": kw["types"], "categories": kw["categories"]}
        if a.format == "coco":
            kw.update(bbox_pad_frac=a.bbox_pad, completed_only=a.completed_only)
    elif a.format == "counting":
        kw = {k: kw[k] for k in ("types", "categories", "min_visibility")}
    else:
        kw.pop("categories")
    data = core.run_export(a.format, ann, cfg, ds, ROOT, **kw)
    out = _rel(a.out or (LABEL_EXPORTS / f"{ds['id']}_{a.format}.json"))
    _protect(out, a.force, ann_path, _rel(ds["legacy_labels"]) if ds.get("legacy_labels") and not a.allow_overwrite_legacy else None)
    core.atomic_write_json(out, data, indent=None if a.format in ("legacy", "coco") else 1)
    print(f"wrote {out}")


def cmd_import_coco(a):
    """Convert a file written by `export --format coco` back to a native annotation file (and, with --config-out, the
    instrument configuration stored in it). Never overwrites an existing file."""
    ann, cfg = core.import_coco(core.load_json(_rel(a.file)))
    outputs = [(_rel(a.out), ann)] + ([(_rel(a.config_out), cfg)] if a.config_out else [])
    for path, _ in outputs:
        if path.exists():
            sys.exit(f"{path} already exists; choose a new file name (import-coco never overwrites)")
    for path, data in outputs:
        core.atomic_write_json(path, data)
        print(f"wrote {path}")


def cmd_validate(a):
    ds = _dataset(a)
    ann, _ = _annotations(a, ds)
    res = core.validate_annotations(ann, _instruments(a), ds, ROOT, core.dataset_images(ds, ROOT))
    levels = {"error": 0, "warning": 1, "info": 2}
    for i in sorted(res["issues"], key=lambda i: (levels[i["level"]], i.get("image", ""))):
        if levels[i["level"]] <= levels[a.level]:
            where = " ".join(str(i[k]) for k in ("image", "instance", "keypoint", "schema") if k in i)
            print(f"{i['level']:7} {i['code']:30} {where}: {i['message']}")
    print(json.dumps(res["summary"]))
    sys.exit(1 if res["summary"].get("errors") else 0)


def cmd_migrate_schema(a):
    ds = _dataset(a)
    ann, p = _annotations(a, ds)
    rep = core.migrate_schema_instances(ann, _instruments(a), a.schema, allow_drop=a.allow_drop,
                                        dry_run=not a.apply)
    if rep["applied"] and rep["migrated"]:
        bak = p.with_name(p.stem + ".before_migration.json")
        _protect(bak, a.force)
        bak.write_text(p.read_text(encoding="utf-8"), encoding="utf-8")
        ann["revision"] = int(ann.get("revision", 0)) + 1
        core.atomic_write_json(p, ann)
        print(f"backup of the previous file: {bak}")
    print(json.dumps(rep, indent=1))
    if rep["dropped"] and not a.allow_drop:
        print("keypoints with data would be dropped; re-run with --allow-drop to accept", file=sys.stderr)


def cmd_check_config(a):
    issues = core.validate_instrument_config(_instruments(a))
    for i in issues:
        print(f"{i['level']:7} {i['code']:28} {i['message']}")
    print("OK" if not any(i["level"] == "error" for i in issues) else "INVALID")
    sys.exit(1 if any(i["level"] == "error" for i in issues) else 0)


def _all_annotations(a):
    out = []
    try:
        dcfg = core.load_json(_rel(a.datasets))
    except OSError:
        return out
    for d in dcfg.get("datasets", []):
        try:
            f = core.safe_path(ROOT, d["annotations"])
            if f.exists():
                out.append(core.load_json(f))
        except (core.AnnotationError, OSError, ValueError, KeyError):
            pass
    return out


def cmd_add_instrument(a):
    defs = []
    for f in a.files:
        d = core.load_json(_rel(f))
        defs.extend(d if isinstance(d, list) else [d])
    cfg = _instruments(a)
    new, rep = core.add_instrument_definitions(cfg, defs, replace=a.replace, annotations_list=_all_annotations(a))
    for w in rep.get("warnings", []):
        print("warning:", w["message"])
    for b in rep["bumped"]:
        print(f"schema {b['schema']}: v{b['from']} -> v{b['to']} ({b['instances_on_old_version']} instances stay on "
              f"v{b['from']} until migrated)")
    if a.dry_run:
        print(f"dry run: would add {rep['added']}, replace {rep['replaced']}")
        return
    core.atomic_write_json(_rel(a.instruments), new)
    print(f"added {rep['added'] or '-'}, replaced {rep['replaced'] or '-'} -> {_rel(a.instruments)}\n"
          "If the annotator page is open, reload it (F5) to see the change.")


def cmd_show_instrument(a):
    d = core.type_to_definition(_instruments(a), a.type)
    if a.out:
        out = _rel(a.out)
        _protect(out, a.force)
        core.atomic_write_json(out, d, indent=2)
        print(f"wrote {out}")
    else:
        print(json.dumps(d, indent=2, ensure_ascii=False))


def _save_config(a, old, new, what):
    out, rep = core.apply_config_update(old, new, _all_annotations(a))
    core.atomic_write_json(_rel(a.instruments), out)
    for w in rep.get("warnings", []):
        print("warning:", w["message"])
    print(f"{what} -> {_rel(a.instruments)}\nIf the annotator page is open, reload it (F5).")


def cmd_add_category(a):
    cfg = _instruments(a)
    idx = core.index_config(cfg)
    if a.id in idx["categories"]:
        sys.exit(f"category '{a.id}' already exists")
    if a.parent and a.parent not in idx["categories"]:
        sys.exit(f"unknown parent category '{a.parent}' (have: {', '.join(idx['categories'])})")
    new = json.loads(json.dumps(cfg))
    new["categories"].append({"id": a.id, "name": a.name or a.id.replace("_", " ").capitalize(), "parent": a.parent,
                              "description": a.description or "", "archived": False})
    _save_config(a, cfg, new, f"added category '{a.id}'" + (f" under '{a.parent}'" if a.parent else ""))


def cmd_add_subtype(a):
    cfg = _instruments(a)
    new = json.loads(json.dumps(cfg))
    t = next((x for x in new["instrument_types"] if x["id"] == a.type), None)
    if t is None:
        sys.exit(f"unknown instrument type '{a.type}'")
    if any(st["id"] == a.id for st in t.get("subtypes", [])):
        sys.exit(f"'{a.type}' already has subtype '{a.id}'")
    t.setdefault("subtypes", []).append({"id": a.id, "name": a.name or a.id.replace("_", " ").capitalize()})
    _save_config(a, cfg, new, f"added subtype '{a.id}' to '{a.type}'")


def cmd_list_classes(a):
    cfg = _instruments(a)
    idx = core.index_config(cfg)
    kids = {}
    for c in cfg["categories"]:
        kids.setdefault(c.get("parent"), []).append(c)

    def show(parent, depth):
        for c in kids.get(parent, []):
            print("  " * depth + f"[category] {c['name']} ({c['id']})" + (" (archived)" if c.get("archived") else ""))
            for t in cfg["instrument_types"]:
                if t.get("category") == c["id"]:
                    n = len(idx["schemas"].get(t["keypoint_schema"], {}).get("keypoints", []))
                    print("  " * (depth + 1) + f"[type] {t['name']} ({t['id']}), {n} keypoints"
                          + (" (archived)" if t.get("archived") else ""))
                    for st in t.get("subtypes", []):
                        print("  " * (depth + 2) + f"[subtype] {st.get('name', st['id'])} ({st['id']})")
            show(c["id"], depth + 1)
    show(None, 0)


def cmd_list_instruments(a):
    idx = core.index_config(_instruments(a))
    for t in idx["types"].values():
        s = idx["schemas"].get(t["keypoint_schema"], {})
        kps = ", ".join(k["id"] for k in s.get("keypoints", []))
        print(f"{t['id']:24} {t.get('name', ''):24} category={t.get('category')}  keypoints=[{kps}]"
              f"{'  (archived)' if t.get('archived') else ''}")


def _write_manifest(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows(rows)


def cmd_new_dataset(a):
    dpath = _rel(a.datasets)
    dcfg = core.load_json(dpath) if dpath.exists() else core.default_datasets_config()
    if any(d["id"] == a.id for d in dcfg["datasets"]):
        sys.exit(f"dataset '{a.id}' already exists in {dpath}")
    if not core.ID_RE.match(a.id):
        sys.exit("dataset id: lower case letters, digits, _ and - only")
    img_dir = a.images.replace("\\", "/").rstrip("/")
    core.safe_path(ROOT, img_dir)
    (ROOT / img_dir).mkdir(parents=True, exist_ok=True)
    manifest = f"{img_dir}/manifest.csv"
    ds = {"id": a.id, "name": a.name or a.id.replace("_", " ").capitalize(),
          "annotations": f"data/annotations/{a.id}.json", "manifest": manifest,
          "images": {"globs": [f"{img_dir}/**/*"], "list": [], "exclude": []},
          "expected_count": {"source": "manifest"}, "metadata_rules": [],
          "default_instrument_type": a.default_type}
    cfg = _instruments(a)
    types = [t["id"] for t in cfg["instrument_types"] if not t.get("archived")]
    if a.default_type not in types:
        sys.exit(f"--default-type must be one of: {', '.join(types)}")
    mpath = _rel(manifest)
    if not mpath.exists():
        _write_manifest(mpath, core.manifest_template_rows(core.dataset_images(ds, ROOT), types, img_dir))
        print(f"wrote {mpath} (fill in the counts per image)")
    dcfg["datasets"].append(ds)
    errs = [i for i in core.validate_datasets_config(dcfg) if i["level"] == "error"]
    if errs:
        sys.exit("; ".join(i["message"] for i in errs))
    core.atomic_write_json(dpath, dcfg)
    print(f"added dataset '{a.id}' to {dpath}; reload the annotator page and pick it in the dataset selector")


def cmd_manifest_template(a):
    ds = _dataset(a)
    cfg = _instruments(a)
    types = [t["id"] for t in cfg["instrument_types"] if not t.get("archived")]
    mdir = Path(ds["manifest"]).parent.as_posix() if ds.get("manifest") else "."
    out = _rel(a.out or (ds.get("manifest") or f"{a.dataset}_manifest.csv"))
    _protect(out, a.force)
    _write_manifest(out, core.manifest_template_rows(core.dataset_images(ds, ROOT), types, mdir))
    print(f"wrote {out}")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--datasets", default=str(DATASETS))
    p.add_argument("--instruments", default=str(INSTRUMENTS))
    sub = p.add_subparsers(dest="cmd", required=True)

    m = sub.add_parser("migrate", help="legacy points.json -> native 2.0 file")
    m.add_argument("--dataset")
    m.add_argument("--legacy", help="legacy points.json (default: the dataset's legacy_labels)")
    m.add_argument("--out", help="native output (default: dataset annotations path)")
    m.add_argument("--handles-as-instances", metavar="TYPE", help="make one needs_review instance per legacy point")
    m.add_argument("--handle-field", default="handle")
    m.add_argument("--force", action="store_true")
    m.set_defaults(fn=cmd_migrate)

    e = sub.add_parser("export", help="export annotations")
    e.add_argument("--dataset")
    e.add_argument("--annotations", help="native file (default: the dataset's)")
    e.add_argument("--format", choices=core.EXPORTERS, required=True)
    e.add_argument("--types", nargs="*", default=[], help="instrument type ids to include (default all)")
    e.add_argument("--categories", nargs="*", default=[], help="category ids (incl. sub-categories)")
    e.add_argument("--map", action="append", default=[], metavar="TYPE:kp=field,...",
                   help="legacy field mapping per type (default: schema legacy_fields)")
    e.add_argument("--min-visibility", type=int, default=1, choices=(1, 2))
    e.add_argument("--no-legacy-points", action="store_true", help="legacy export: skip unassociated legacy points")
    e.add_argument("--out")
    e.add_argument("--force", action="store_true")
    e.add_argument("--allow-overwrite-legacy", action="store_true",
                   help="allow --out to be the dataset's legacy points file (deliberate regeneration)")
    e.add_argument("--bbox-pad", type=float, default=0.02,
                   help="coco: box padding as a fraction of the shorter image side (default 0.02)")
    e.add_argument("--completed-only", action="store_true",
                   help="coco: only completed images in images/annotations (the rest is kept under 'native')")
    e.set_defaults(fn=cmd_export)

    ic = sub.add_parser("import-coco", help="convert a COCO export back to the native annotation format")
    ic.add_argument("file")
    ic.add_argument("--out", required=True, help="new native annotation file")
    ic.add_argument("--config-out", help="also write the instrument configuration stored in the COCO file")
    ic.set_defaults(fn=cmd_import_coco)

    v = sub.add_parser("validate", help="validate a dataset's annotations")
    v.add_argument("--dataset")
    v.add_argument("--annotations")
    v.add_argument("--level", choices=("error", "warning", "info"), default="warning")
    v.set_defaults(fn=cmd_validate)

    s = sub.add_parser("migrate-schema", help="move instances to the current version of a keypoint schema")
    s.add_argument("--dataset")
    s.add_argument("--annotations")
    s.add_argument("--schema", required=True)
    s.add_argument("--apply", action="store_true", help="write the result (default: dry run)")
    s.add_argument("--allow-drop", action="store_true")
    s.add_argument("--force", action="store_true")
    s.set_defaults(fn=cmd_migrate_schema)

    c = sub.add_parser("check-config", help="validate the instrument configuration")
    c.set_defaults(fn=cmd_check_config)

    ai = sub.add_parser("add-instrument", help="add/update instrument types from definition files")
    ai.add_argument("files", nargs="+", help="JSON definition files (one object, or a list of objects)")
    ai.add_argument("--replace", action="store_true", help="update types/schemas that already exist")
    ai.add_argument("--dry-run", action="store_true")
    ai.set_defaults(fn=cmd_add_instrument)

    si = sub.add_parser("show-instrument", help="print one instrument type as a definition file")
    si.add_argument("type")
    si.add_argument("--out")
    si.add_argument("--force", action="store_true")
    si.set_defaults(fn=cmd_show_instrument)

    li = sub.add_parser("list-instruments", help="list instrument types and their keypoints")
    li.set_defaults(fn=cmd_list_instruments)

    lc = sub.add_parser("list-classes", help="show the category / instrument type / subtype tree")
    lc.set_defaults(fn=cmd_list_classes)

    ac = sub.add_parser("add-category", help="add a main category or (with --parent) a sub-category")
    ac.add_argument("--id", required=True, help="lower case id, e.g. needle_holders")
    ac.add_argument("--name", help="display name")
    ac.add_argument("--parent", help="parent category id (makes it a sub-category)")
    ac.add_argument("--description")
    ac.set_defaults(fn=cmd_add_category)

    asb = sub.add_parser("add-subtype", help="add a subtype to an instrument type")
    asb.add_argument("--type", required=True, help="instrument type id")
    asb.add_argument("--id", required=True, help="lower case subtype id, e.g. curved")
    asb.add_argument("--name", help="display name")
    asb.set_defaults(fn=cmd_add_subtype)

    nd = sub.add_parser("new-dataset", help="register an image folder as a dataset (+ manifest.csv template)")
    nd.add_argument("--id", required=True)
    nd.add_argument("--images", required=True, help="image folder, relative to the project folder")
    nd.add_argument("--name")
    nd.add_argument("--default-type", default="thumb_forceps")
    nd.set_defaults(fn=cmd_new_dataset)

    mt = sub.add_parser("manifest-template", help="write a manifest CSV with one row per image of a dataset")
    mt.add_argument("--dataset", required=True)
    mt.add_argument("--out")
    mt.add_argument("--force", action="store_true")
    mt.set_defaults(fn=cmd_manifest_template)

    a = p.parse_args(argv)
    try:
        a.fn(a)
    except core.AnnotationError as err:
        msgs = "; ".join(i["message"] for i in err.issues) if err.issues else ""
        sys.exit(f"error: {err}" + (f": {msgs}" if msgs else ""))


if __name__ == "__main__":
    main()
