"""Core logic of the Surgical Instrument Annotator (standard library only).

Everything that is not HTTP or UI lives here, so the server, the CLI and the tests share one implementation:

  * instrument configuration  (categories, keypoint schemas, instrument types)  -> config/instruments.json
  * dataset configuration     (image lists, expected-count rules, metadata rules) -> config/datasets.json
  * native annotation format  (schema_version "2.0", instance based)            -> data/annotations/<dataset>.json
  * validation, legacy migration (tip/handle points.json -> 2.0) and the exports (native, legacy, counting,
    heatmap, COCO)
  * reading image width/height/EXIF orientation from JPEG/PNG headers (no PIL needed)

Formats are documented in README.md.
"""
from __future__ import annotations

import copy
import csv
import datetime as _dt
import fnmatch
import glob
import hashlib
import json
import math
import os
import re
import struct
import xml.etree.ElementTree as ET
from pathlib import Path, PureWindowsPath

ANNOTATION_FORMAT = "surgical-instrument-annotations"
ANNOTATION_SCHEMA_VERSION = "2.0"
CONFIG_FORMAT = "surgical-instrument-config"
CONFIG_VERSION = 1

VISIBILITY = (0, 1, 2)  # COCO: 0 unlabelled / not locatable, 1 occluded but inferable, 2 visible
INSTANCE_STATUS = ("in_progress", "complete", "needs_review")
IMAGE_STATUS = ("not_started", "in_progress", "complete", "skipped")
REVIEW_STATUS = ("unreviewed", "approved", "needs_changes")
ARRANGEMENTS = ("unspecified", "spread_out", "partially_overlapping", "packed")
VIEWPOINTS = ("unspecified", "overhead", "oblique", "side")
UNKNOWN_SUBTYPE = "unknown"  # annotator looked but could not tell; null = not annotated

# Keys the UI uses itself; keypoint shortcuts must avoid them (lower-case).
RESERVED_SHORTCUTS = set("0 n s h v o u a d e z y r f ? + - = [ ] tab enter escape delete backspace space "
                         "arrowleft arrowright arrowup arrowdown".split())
ID_RE = re.compile(r"^[a-z0-9][a-z0-9_\-]{0,63}$")
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
# Changes to these fields change what an annotation *means* -> new schema version + migration.
STRUCTURAL_FIELDS = ("counting_keypoint", "skeleton", "symmetric_pairs", "allow_coincident")


class AnnotationError(ValueError):
    """Bad input that must be rejected (structure, paths); carries a list of issues if available."""

    def __init__(self, message, issues=None):
        super().__init__(message)
        self.issues = issues or []


def now_iso():
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def issue(level, code, message, **ref):
    d = {"level": level, "code": code, "message": message}
    d.update({k: v for k, v in ref.items() if v is not None})
    return d


# ============================================================================ file helpers
def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def atomic_write_json(path, data, indent=1):
    """Write via a temp file + os.replace so a crash never leaves a half-written file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=indent, ensure_ascii=False)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def file_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def safe_path(root, rel, must_exist=False):
    """Resolve repo-relative `rel` under `root`; reject absolute paths, '..' escapes and hidden components."""
    if not isinstance(rel, str) or not rel or "\x00" in rel:
        raise AnnotationError(f"invalid path: {rel!r}")
    rel_p = Path(rel.replace("\\", "/"))
    if rel_p.is_absolute() or rel_p.drive or PureWindowsPath(rel.replace("\\", "/")).drive or any(part == ".." for part in rel_p.parts):
        raise AnnotationError(f"path must be relative to the repo root: {rel!r}")
    if any(part.startswith(".") for part in rel_p.parts):
        raise AnnotationError(f"hidden paths are not allowed: {rel!r}")
    root = Path(root).resolve()
    full = (root / rel_p).resolve()
    if full != root and root not in full.parents:
        raise AnnotationError(f"path escapes the repo root: {rel!r}")
    if must_exist and not full.exists():
        raise AnnotationError(f"no such file: {rel!r}")
    return full


# ============================================================================ image headers
def image_header(path):
    """(width, height, exif_orientation) from a JPEG/PNG header, or None. Raw (unrotated) pixel size."""
    try:
        with open(path, "rb") as f:
            head = f.read(26)
            if head[:8] == b"\x89PNG\r\n\x1a\n" and head[12:16] == b"IHDR":
                w, h = struct.unpack(">II", head[16:24])
                return {"width": w, "height": h, "orientation": 1}
            if head[:2] != b"\xff\xd8":
                return None
            f.seek(2)
            return _jpeg_header(f)
    except OSError:
        return None


def _jpeg_header(f):
    orientation = 1
    while True:
        b = f.read(1)
        while b and b != b"\xff":
            b = f.read(1)
        while b == b"\xff":
            b = f.read(1)
        if not b:
            return None
        marker = b[0]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            continue
        if marker == 0xD9:
            return None
        seg_len = struct.unpack(">H", f.read(2))[0]
        data = f.read(seg_len - 2)
        if marker == 0xE1 and data[:6] == b"Exif\x00\x00":
            orientation = _exif_orientation(data[6:]) or orientation
        elif marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            h, w = struct.unpack(">HH", data[1:5])
            return {"width": w, "height": h, "orientation": orientation}


def _exif_orientation(tiff):
    try:
        endian = {b"II": "<", b"MM": ">"}[tiff[:2]]
        ifd = struct.unpack(endian + "I", tiff[4:8])[0]
        n = struct.unpack(endian + "H", tiff[ifd:ifd + 2])[0]
        for i in range(n):
            e = tiff[ifd + 2 + 12 * i: ifd + 14 + 12 * i]
            if struct.unpack(endian + "H", e[:2])[0] == 0x0112:
                return struct.unpack(endian + "H", e[8:10])[0]
    except (KeyError, struct.error, IndexError):
        return None
    return None


# ============================================================================ instrument configuration
def _kp(id_, name, description, color, shortcut, required=True):
    return {"id": id_, "name": name, "description": description, "color": color, "shortcut": shortcut,
            "required": required}


def default_instrument_config():
    """Initial templates. Research conventions, editable in the GUI; nothing here is hardcoded elsewhere."""
    cats = [("forceps", "Forceps"), ("scissors", "Scissors"), ("needle_holders", "Needle holders"),
            ("retractors", "Retractors"), ("probes", "Probes"), ("other", "Other instruments")]
    ring = {
        "id": "ring_forceps", "name": "Ring-handled (handle + tip)", "version": 1,
        "description": "Two keypoints for ring-handled instruments. Compatible with the legacy points.json "
                       "convention (handle = counting point, tip = jaw end).",
        "keypoints": [
            _kp("handle", "Handle", "Midpoint between the two finger rings belonging to the SAME instrument. "
                "Check that both rings belong to this instrument before clicking.", "#0b84f3", "2"),
            _kp("tip", "Tip", "Distal endpoint of the jaws (the very end, not mid-jaw).", "#e5484d", "1"),
        ],
        "counting_keypoint": "handle",
        "skeleton": [["handle", "tip"]],
        "symmetric_pairs": [],
        "allow_coincident": [],
        "legacy_fields": {"handle": "handle", "tip": "tip"},
        "history": [],
    }
    thumb = {
        "id": "thumb_forceps", "name": "Thumb forceps (base + grip + 2 tips)", "version": 1,
        "description": "Four keypoints for tweezer-like forceps joined at the proximal end.",
        "keypoints": [
            _kp("base", "Base", "Centre of the joined proximal end.", "#7c3aed", "1"),
            _kp("grip_center", "Grip centre", "Midpoint between both arms at the longitudinal centre of the "
                "gripping (serrated) region.", "#0ea5a4", "2"),
            _kp("tip_a", "Tip A", "Distal endpoint of the first arm. If the arms cannot be told apart, "
                "either tip may be A (Tip A/B are interchangeable).", "#f97316", "3"),
            _kp("tip_b", "Tip B", "Distal endpoint of the second arm. For closed forceps Tip B may be placed "
                "on the same point as Tip A.", "#eab308", "4"),
        ],
        "counting_keypoint": "base",
        "skeleton": [["base", "grip_center"], ["grip_center", "tip_a"], ["grip_center", "tip_b"]],
        "symmetric_pairs": [["tip_a", "tip_b"]],
        "allow_coincident": [["tip_a", "tip_b"]],
        "legacy_fields": {"base": "handle"},
        "history": [],
    }
    return {
        "format": CONFIG_FORMAT,
        "config_version": CONFIG_VERSION,
        "revision": 1,
        "updated_at": now_iso(),
        "categories": [{"id": i, "name": n, "parent": None, "description": "", "archived": False} for i, n in cats],
        "keypoint_schemas": [ring, thumb],
        "instrument_types": [
            {"id": "ring_handled_forceps", "name": "Ring-handled forceps", "category": "forceps",
             "keypoint_schema": "ring_forceps", "color": "#0b84f3",
             "description": "Scissor-like forceps with two finger rings (e.g. Kelly, Pean, sponge forceps).",
             "instructions": "One instance per physical instrument. Click the handle (between the rings of the "
                             "same instrument) first, then the tip. Packed trays: use the same rules; mark a "
                             "keypoint occluded (Shift+click or O) when it is hidden but its position is "
                             "reliably inferable, or unlabelled (U) when it is not.",
             "subtypes": [{"id": "straight", "name": "Straight"}, {"id": "curved", "name": "Curved"}],
             "reference_images": [], "archived": False},
            {"id": "thumb_forceps", "name": "Thumb forceps", "category": "forceps",
             "keypoint_schema": "thumb_forceps", "color": "#7c3aed",
             "description": "Tweezer-like forceps (two arms joined at the proximal end).",
             "instructions": "Click Base, Grip centre, Tip A, Tip B. Closed forceps: Tip A and Tip B may coincide. "
                             "Partially open: click each tip where it actually is.",
             "subtypes": [{"id": "toothed", "name": "Toothed"}, {"id": "non_toothed", "name": "Non-toothed"}],
             "reference_images": [], "archived": False},
        ],
    }


def index_config(cfg):
    return {
        "categories": {c["id"]: c for c in cfg.get("categories", []) if isinstance(c, dict) and "id" in c},
        "schemas": {s["id"]: s for s in cfg.get("keypoint_schemas", []) if isinstance(s, dict) and "id" in s},
        "types": {t["id"]: t for t in cfg.get("instrument_types", []) if isinstance(t, dict) and "id" in t},
    }


def schema_definition(schema, version=None):
    """The schema as it was at `version` (current if None/current); None if unknown."""
    if version is None or version == schema.get("version"):
        return schema
    for snap in schema.get("history", []):
        if snap.get("version") == version:
            return snap
    return None


def keypoint_ids(defn):
    return [k["id"] for k in defn.get("keypoints", [])]


def structural_signature(schema):
    return json.dumps({
        "keypoints": [[k.get("id"), bool(k.get("required", True))] for k in schema.get("keypoints", [])],
        **{f: schema.get(f) for f in STRUCTURAL_FIELDS},
    }, sort_keys=True)


def category_ancestors(cfg_idx, cat_id):
    out, seen = [], set()
    while cat_id and cat_id not in seen:
        seen.add(cat_id)
        out.append(cat_id)
        cat_id = (cfg_idx["categories"].get(cat_id) or {}).get("parent")
    return out


def _check_pairs(pairs, ids, what, sid, issues, allow_self=False):
    if not isinstance(pairs, list):
        issues.append(issue("error", "invalid_" + what, f"{what} must be a list of pairs", schema=sid))
        return
    seen = set()
    for p in pairs:
        if not (isinstance(p, list) and len(p) == 2 and all(isinstance(x, str) for x in p)):
            issues.append(issue("error", "invalid_" + what, f"{what} entry {p!r} must be [id, id]", schema=sid))
            continue
        for x in p:
            if x not in ids:
                issues.append(issue("error", "inconsistent_" + what,
                                    f"{what} {p} refers to unknown keypoint '{x}'", schema=sid))
        if p[0] == p[1] and not allow_self:
            issues.append(issue("error", "inconsistent_" + what, f"{what} {p} connects a keypoint to itself",
                                schema=sid))
        key = tuple(sorted(p))
        if key in seen:
            issues.append(issue("warning", "duplicate_" + what, f"{what} {p} is listed twice", schema=sid))
        seen.add(key)


def validate_schema(s, issues):
    sid = s.get("id")
    if not isinstance(sid, str) or not ID_RE.match(sid):
        issues.append(issue("error", "invalid_id", f"keypoint schema id {sid!r} must match {ID_RE.pattern}"))
    if not isinstance(s.get("version"), int) or s["version"] < 1:
        issues.append(issue("error", "invalid_schema_version", "schema version must be an integer >= 1", schema=sid))
    kps = s.get("keypoints")
    if not isinstance(kps, list) or not kps:
        issues.append(issue("error", "no_keypoints", "a keypoint schema needs at least one keypoint", schema=sid))
        kps = []
    ids, shortcuts = [], {}
    for k in kps:
        if not isinstance(k, dict):
            issues.append(issue("error", "invalid_keypoint", "keypoint must be an object", schema=sid))
            continue
        kid = k.get("id")
        if not isinstance(kid, str) or not ID_RE.match(kid):
            issues.append(issue("error", "invalid_id", f"keypoint id {kid!r} must match {ID_RE.pattern}", schema=sid))
        if kid in ids:
            issues.append(issue("error", "duplicate_keypoint_id", f"keypoint id '{kid}' is used twice", schema=sid))
        ids.append(kid)
        if not k.get("name"):
            issues.append(issue("warning", "missing_name", f"keypoint '{kid}' has no display name", schema=sid))
        if k.get("color") and not COLOR_RE.match(str(k["color"])):
            issues.append(issue("error", "invalid_color", f"keypoint '{kid}' colour must be #rrggbb", schema=sid))
        sc = k.get("shortcut")
        if sc:
            scl = str(sc).lower()
            if len(scl) != 1:
                issues.append(issue("error", "invalid_shortcut", f"shortcut {sc!r} must be a single key", schema=sid))
            elif scl in RESERVED_SHORTCUTS:
                issues.append(issue("error", "reserved_shortcut",
                                    f"shortcut '{sc}' of '{kid}' is reserved by the tool", schema=sid))
            elif scl in shortcuts:
                issues.append(issue("error", "duplicate_shortcut",
                                    f"shortcut '{sc}' used by '{shortcuts[scl]}' and '{kid}'", schema=sid))
            shortcuts[scl] = kid
    ck = s.get("counting_keypoint")
    if ck not in ids:
        issues.append(issue("error", "invalid_counting_keypoint",
                            f"counting keypoint {ck!r} is not one of the schema's keypoints", schema=sid))
    _check_pairs(s.get("skeleton", []), ids, "skeleton", sid, issues)
    _check_pairs(s.get("symmetric_pairs", []), ids, "symmetric_pairs", sid, issues)
    _check_pairs(s.get("allow_coincident", []), ids, "allow_coincident", sid, issues)
    lf = s.get("legacy_fields", {}) or {}
    if not isinstance(lf, dict) or any(k not in ids or not isinstance(v, str) or not v for k, v in lf.items()):
        issues.append(issue("error", "invalid_legacy_fields",
                            "legacy_fields must map keypoint ids to legacy field names", schema=sid))


def validate_instrument_config(cfg):
    """List of issues; any 'error' means the config must not be saved."""
    issues = []
    if not isinstance(cfg, dict):
        return [issue("error", "invalid_config", "configuration must be a JSON object")]
    for key in ("categories", "keypoint_schemas", "instrument_types"):
        if not isinstance(cfg.get(key), list):
            issues.append(issue("error", "invalid_config", f"'{key}' must be a list"))
    if issues:
        return issues
    for key, what in (("categories", "category"), ("keypoint_schemas", "keypoint schema"),
                      ("instrument_types", "instrument type")):
        seen = set()
        for item in cfg[key]:
            if not isinstance(item, dict):
                issues.append(issue("error", "invalid_config", f"every {what} must be an object"))
                continue
            i = item.get("id")
            if i in seen:
                issues.append(issue("error", "duplicate_id", f"duplicate {what} id '{i}'"))
            seen.add(i)
    if issues:
        return issues
    idx = index_config(cfg)
    for c in cfg["categories"]:
        if not isinstance(c.get("id"), str) or not ID_RE.match(c["id"]):
            issues.append(issue("error", "invalid_id", f"category id {c.get('id')!r} must match {ID_RE.pattern}"))
        if not c.get("name"):
            issues.append(issue("warning", "missing_name", f"category '{c.get('id')}' has no name"))
        p = c.get("parent")
        if p is not None and p not in idx["categories"]:
            issues.append(issue("error", "invalid_parent_category", f"category '{c['id']}' has unknown parent '{p}'"))
        # cycle check
        cur, seen = c.get("id"), set()
        while cur is not None:
            if cur in seen:
                issues.append(issue("error", "category_cycle", f"category '{c['id']}' is its own ancestor"))
                break
            seen.add(cur)
            cur = (idx["categories"].get(cur) or {}).get("parent")
    for s in cfg["keypoint_schemas"]:
        validate_schema(s, issues)
        for snap in s.get("history", []) or []:
            if not isinstance(snap, dict) or not isinstance(snap.get("version"), int):
                issues.append(issue("error", "invalid_history", "schema history entries need a version",
                                    schema=s.get("id")))
    for t in cfg["instrument_types"]:
        tid = t.get("id")
        if not isinstance(tid, str) or not ID_RE.match(tid):
            issues.append(issue("error", "invalid_id", f"instrument type id {tid!r} must match {ID_RE.pattern}"))
        if not t.get("name"):
            issues.append(issue("warning", "missing_name", f"instrument type '{tid}' has no name"))
        if t.get("category") not in idx["categories"]:
            issues.append(issue("error", "invalid_category",
                                f"instrument type '{tid}' has unknown category {t.get('category')!r}"))
        if t.get("keypoint_schema") not in idx["schemas"]:
            issues.append(issue("error", "invalid_schema_reference",
                                f"instrument type '{tid}' uses unknown keypoint schema {t.get('keypoint_schema')!r}"))
        if t.get("color") and not COLOR_RE.match(str(t["color"])):
            issues.append(issue("error", "invalid_color", f"instrument type '{tid}' colour must be #rrggbb"))
        sub_ids = set()
        for st in t.get("subtypes", []) or []:
            sid = st.get("id") if isinstance(st, dict) else None
            if not isinstance(sid, str) or not ID_RE.match(sid) or sid == UNKNOWN_SUBTYPE:
                issues.append(issue("error", "invalid_subtype", f"subtype id {sid!r} of '{tid}' is invalid "
                                    f"('{UNKNOWN_SUBTYPE}' is built in)"))
            if sid in sub_ids:
                issues.append(issue("error", "duplicate_id", f"subtype '{sid}' of '{tid}' is listed twice"))
            sub_ids.add(sid)
    return issues


def schema_usage(annotations_list):
    """{schema_id: {version: n_instances}} over several native annotation files."""
    use = {}
    for ann in annotations_list:
        for rec in (ann or {}).get("images", {}).values():
            for inst in rec.get("instances", []) or []:
                d = use.setdefault(inst.get("keypoint_schema"), {})
                v = inst.get("schema_version")
                d[v] = d.get(v, 0) + 1
    return use


def type_usage(annotations_list):
    use = {}
    for ann in annotations_list:
        for rec in (ann or {}).get("images", {}).values():
            for inst in rec.get("instances", []) or []:
                use[inst.get("instrument_type")] = use.get(inst.get("instrument_type"), 0) + 1
    return use


def apply_config_update(old, new, annotations_list=(), renames=None):
    """Merge an edited configuration into the stored one, never silently invalidating annotations.

    * Version and history of existing schemas are owned by the server: the client's values are ignored.
    * A structural change to a schema (keypoint ids / order / required flags, counting keypoint, skeleton,
      symmetric or coincident pairs) bumps its version and keeps the previous definition as a history snapshot
      with a migration map {old_keypoint_id: new_keypoint_id | null}. Existing instances keep their version
      until they are migrated explicitly (migrate_schema_instances).
    * `renames` = {schema_id: {old_kp_id: new_kp_id}} lets the editor express keypoint renames.
    * Deleting a schema/type/category that annotations or other definitions still use is refused (archive it).
    Returns (config, report); raises AnnotationError with issues on invalid input.
    """
    new = copy.deepcopy(new)
    renames = renames or {}
    report = {"bumped": [], "notes": []}
    old_idx, new_idx = index_config(old), index_config(new)
    s_use, t_use = schema_usage(annotations_list), type_usage(annotations_list)
    errors = []
    for sid in old_idx["schemas"]:
        if sid not in new_idx["schemas"] and sum(s_use.get(sid, {}).values()):
            errors.append(issue("error", "schema_in_use", f"keypoint schema '{sid}' is used by annotations; "
                                "it cannot be deleted"))
    for tid in old_idx["types"]:
        if tid not in new_idx["types"] and t_use.get(tid):
            errors.append(issue("error", "type_in_use", f"instrument type '{tid}' is used by {t_use[tid]} "
                                "instances; archive it instead of deleting"))
    for s in new.get("keypoint_schemas", []):
        prev = old_idx["schemas"].get(s.get("id"))
        if prev is None:
            s["version"] = 1
            s["history"] = []
            continue
        s["history"] = copy.deepcopy(prev.get("history", []))
        s["version"] = prev["version"]
        if structural_signature(prev) != structural_signature(s):
            rmap = renames.get(s["id"], {})
            new_ids = set(keypoint_ids(s))
            migration = {}
            for kid in keypoint_ids(prev):
                tgt = rmap.get(kid, kid)
                migration[kid] = tgt if tgt in new_ids else None
            snap = {k: copy.deepcopy(prev.get(k)) for k in ("version", "keypoints", "legacy_fields", *STRUCTURAL_FIELDS)}
            snap["retired_at"] = now_iso()
            snap["migration_to_next"] = migration
            s["history"].append(snap)
            s["version"] = prev["version"] + 1
            used = sum(n for v, n in s_use.get(s["id"], {}).items() if v == prev["version"])
            dropped = [k for k, v in migration.items() if v is None]
            report["bumped"].append({"schema": s["id"], "from": prev["version"], "to": s["version"],
                                     "instances_on_old_version": used, "dropped_keypoints": dropped,
                                     "renamed_keypoints": {k: v for k, v in migration.items() if v and v != k}})
    issues = validate_instrument_config(new)
    errors += [i for i in issues if i["level"] == "error"]
    if errors:
        raise AnnotationError("invalid configuration", errors)
    new["format"] = CONFIG_FORMAT
    new["config_version"] = CONFIG_VERSION
    new["revision"] = int(old.get("revision", 0)) + 1
    new["updated_at"] = now_iso()
    report["warnings"] = [i for i in issues if i["level"] != "error"]
    return new, report


def migrate_instance(inst, schema):
    """Bring one instance to the schema's current version following the history chain.

    Returns (instance, dropped) where dropped lists keypoints that had data and no longer exist.
    """
    inst = copy.deepcopy(inst)
    dropped = []
    v = inst.get("schema_version")
    chain = {snap["version"]: snap for snap in schema.get("history", [])}
    if v == schema["version"]:
        return inst, dropped
    if v not in chain:
        raise AnnotationError(f"instance {inst.get('instance_id')}: schema {schema['id']} has no version {v}")
    while v != schema["version"]:
        snap = chain.get(v)
        if snap is None:
            raise AnnotationError(f"broken history for schema {schema['id']} at version {v}")
        mig = snap.get("migration_to_next", {})
        kps = {}
        for kid, kp in (inst.get("keypoints") or {}).items():
            tgt = mig.get(kid, kid)
            if tgt is None:
                if kp and kp.get("visibility", 0) > 0:
                    dropped.append(kid)
                continue
            kps[tgt] = kp
        inst["keypoints"] = kps
        v = v + 1
    inst["schema_version"] = schema["version"]
    inst["keypoint_schema"] = schema["id"]
    return inst, dropped


def migrate_schema_instances(ann, cfg, schema_id, allow_drop=False, dry_run=False):
    """Explicit migration of every instance of `schema_id` to its current version. Returns a report."""
    schema = index_config(cfg)["schemas"].get(schema_id)
    if schema is None:
        raise AnnotationError(f"unknown keypoint schema '{schema_id}'")
    report = {"schema": schema_id, "to_version": schema["version"], "migrated": 0, "dropped": [],
              "applied": False}
    plan = []
    for path, rec in ann.get("images", {}).items():
        for i, inst in enumerate(rec.get("instances", []) or []):
            if inst.get("keypoint_schema") != schema_id or inst.get("schema_version") == schema["version"]:
                continue
            new_inst, dropped = migrate_instance(inst, schema)
            plan.append((path, i, new_inst))
            report["migrated"] += 1
            if dropped:
                report["dropped"].append({"image": path, "instance": inst.get("instance_id"), "keypoints": dropped})
    if dry_run or (report["dropped"] and not allow_drop):
        return report
    for path, i, new_inst in plan:
        if new_inst.get("status") == "complete":  # a migrated instance should be looked at again
            new_inst["status"] = "needs_review"
        new_inst["updated_at"] = now_iso()
        ann["images"][path]["instances"][i] = new_inst
        ann["images"][path]["rev"] = int(ann["images"][path].get("rev", 0)) + 1
    report["applied"] = True
    return report


# ============================================================================ datasets
def default_datasets_config():
    return {"datasets": []}


def validate_datasets_config(dcfg):
    issues = []
    if not isinstance(dcfg, dict) or not isinstance(dcfg.get("datasets"), list):
        return [issue("error", "invalid_datasets", "datasets.json must be {\"datasets\": [...]}")]
    seen = set()
    for d in dcfg["datasets"]:
        if not isinstance(d, dict) or not isinstance(d.get("id"), str) or not ID_RE.match(d["id"]):
            issues.append(issue("error", "invalid_id", f"dataset id {d.get('id') if isinstance(d, dict) else d!r}"))
            continue
        if d["id"] in seen:
            issues.append(issue("error", "duplicate_id", f"dataset '{d['id']}' defined twice"))
        seen.add(d["id"])
        if not isinstance(d.get("annotations"), str):
            issues.append(issue("error", "invalid_dataset", f"dataset '{d['id']}' needs an 'annotations' path"))
    return issues


def dataset_images(ds, root):
    """Repo-relative image paths of a dataset: explicit list + globs + already-annotated keys. Sorted, unique."""
    root = Path(root).resolve()
    spec = ds.get("images", {}) or {}
    paths = set()
    for p in spec.get("list", []) or []:
        safe_path(root, p)
        paths.add(p.replace("\\", "/"))
    exts = tuple(e.lower() for e in spec.get("extensions", [".jpg", ".jpeg", ".png"]))
    for pattern in spec.get("globs", []) or []:
        pp = Path(pattern.replace("\\", "/"))
        if pp.is_absolute() or pp.drive or ".." in pp.parts:
            raise AnnotationError(f"image glob must be relative to the repo root: {pattern!r}")
        for full in glob.glob(str(root / pattern), recursive=True):
            full = Path(full).resolve()
            if root not in full.parents:
                continue
            rel = full.relative_to(root).as_posix()
            if rel.lower().endswith(exts) and not any(part.startswith(".") for part in Path(rel).parts):
                paths.add(rel)
    if ds.get("manifest"):                      # every image named in the manifest belongs to the dataset
        mdir = Path(ds["manifest"]).parent
        try:
            for key in load_manifest(safe_path(root, ds["manifest"])):
                rel = (mdir / key).as_posix()
                safe_path(root, rel)
                paths.add(rel)
        except (AnnotationError, OSError):
            pass
    excl = spec.get("exclude", []) or []
    return sorted(p for p in paths if not any(fnmatch.fnmatch(p, e) for e in excl))


# ============================================================================ manifests (per-image contents)
_MANIFEST_CACHE = {}
MANIFEST_META = ("arrangement", "viewpoint", "notes", "total")


def load_manifest(path):
    """Per-image contents of a dataset: {image_key: {"counts": {type_id: n}, "arrangement", "viewpoint", "notes",
    "total"}}. image_key is the image path relative to the manifest's folder.

    CSV (one row per image; one column per instrument type id; empty cell = not specified, 0 = none present):
        image,ring_handled_forceps,thumb_forceps,mayo_scissors,arrangement,viewpoint,notes
        tray_01.png,1,1,1,spread_out,overhead,
    JSON:
        {"images": {"tray_01.png": {"counts": {"ring_handled_forceps": 1}, "arrangement": "spread_out"}}}
    'total' (optional) overrides the sum of the counts (e.g. when some instruments have no type yet).
    """
    path = Path(path)
    m = path.stat().st_mtime_ns
    c = _MANIFEST_CACHE.get(path)
    if c and c[0] == m:
        return c[1]
    entries = {}
    if path.suffix.lower() == ".csv":
        with open(path, newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            heads = [h.strip() for h in (reader.fieldnames or []) if h]
            if "image" not in heads:
                raise AnnotationError(f"manifest {path.name}: the first row must be a header with an 'image' column")
            for line, row in enumerate(reader, 2):
                row = {k.strip(): (v or "").strip() for k, v in row.items() if k}
                img = row.pop("image", "").replace("\\", "/")
                if not img or img.startswith("#"):
                    continue
                e = {"counts": {}}
                for k in MANIFEST_META:
                    v = row.pop(k, "")
                    if v:
                        e[k] = v
                for k, v in row.items():
                    if v == "":
                        continue
                    try:
                        e["counts"][k] = int(v)
                    except ValueError:
                        raise AnnotationError(f"manifest {path.name} line {line}: '{img}' column '{k}' = {v!r} "
                                              "is not a whole number")
                entries[img] = e
    else:
        data = load_json(path)
        items = data.get("images", data) if isinstance(data, dict) else {}
        for img, e in items.items():
            e = dict(e or {})
            e["counts"] = {k: int(v) for k, v in (e.get("counts") or {}).items()}
            entries[img.replace("\\", "/")] = e
    for img, e in entries.items():
        if "total" in e:
            try:
                e["total"] = int(e["total"])
            except (TypeError, ValueError):
                raise AnnotationError(f"manifest {path.name}: '{img}' total must be a whole number")
    _MANIFEST_CACHE[path] = (m, entries)
    return entries


def manifest_entry(path, ds, root):
    """The manifest row of an image, or None (no manifest / image not listed)."""
    if not ds or not ds.get("manifest") or root is None:
        return None
    try:
        entries = load_manifest(safe_path(root, ds["manifest"]))
    except (AnnotationError, OSError):
        return None
    mdir = Path(ds["manifest"]).parent.as_posix().rstrip("/")
    key = path[len(mdir) + 1:] if mdir not in ("", ".") and path.startswith(mdir + "/") else path
    return entries.get(key) or entries.get(Path(path).name)


def expected_by_type(path, ds, root):
    """{instrument_type: expected count} from the manifest ({} if none)."""
    e = manifest_entry(path, ds, root)
    return dict(e["counts"]) if e else {}


def derive_expected(path, ds, root):
    """(expected_count, expected_by_category, source) from the dataset's expected-count rule.

    Rules ('expected_count' in datasets.json):
      {"source": "filename", "pattern": "^(\\d+)_", "default": 10}   regex on the file name (legacy behaviour)
      {"source": "xml", "dir": "...", "object_tag": "object", "name_tag": "name", "category_map": {...},
       "ignore_names": [...]}                                         count objects in a sidecar XML (VOC/OSI26 style)
      {"source": "fixed", "value": 10}
      {"source": "manifest"}                                          total of the image's row in ds["manifest"]
      {"source": "none"}
    A dataset with a "manifest" and no rule uses the manifest.
    """
    rule = ds.get("expected_count") or {"source": "manifest" if ds.get("manifest") else "none"}
    src = rule.get("source", "none")
    name = Path(path).name
    if src == "filename":
        m = re.search(rule.get("pattern", r"^(\d+)_"), name)
        if m:
            return int(m.group(rule.get("group", 1))), {}, "filename"
        d = rule.get("default")
        return (int(d), {}, "filename_default") if d is not None else (None, {}, "none")
    if src == "fixed":
        return int(rule["value"]), {}, "fixed"
    if src == "manifest":
        e = manifest_entry(path, ds, root)
        if not e:
            return None, {}, "manifest_missing"
        return (e["total"] if "total" in e else sum(e["counts"].values())), {}, "manifest"
    if src == "xml":
        try:
            xml_path = _sidecar_xml(path, rule, root)
        except AnnotationError:
            xml_path = None
        if xml_path is None or not xml_path.exists():
            d = rule.get("default")
            return (int(d), {}, "xml_missing_default") if d is not None else (None, {}, "xml_missing")
        try:
            tree = ET.parse(xml_path)
        except ET.ParseError:
            return None, {}, "xml_invalid"
        cmap, ignore = rule.get("category_map", {}) or {}, set(rule.get("ignore_names", []) or [])
        total, by_cat = 0, {}
        for obj in tree.getroot().iter(rule.get("object_tag", "object")):
            nm = (obj.findtext(rule.get("name_tag", "name")) or "").strip()
            if nm in ignore:
                continue
            total += 1
            cat = cmap.get(nm)
            if cat:
                by_cat[cat] = by_cat.get(cat, 0) + 1
        return total, by_cat, "xml"
    return None, {}, "none"


def _sidecar_xml(path, rule, root):
    p = Path(path)
    if rule.get("dir"):
        rel = (Path(rule["dir"]) / (p.stem + ".xml")).as_posix()
    else:
        rel = p.with_suffix(".xml").as_posix()
    return safe_path(root, rel)


def apply_metadata_rules(rec, path, ds, root=None):
    """Initial image metadata: the manifest's arrangement/viewpoint, else dataset 'metadata_rules'
    ([{field, pattern, value}], first match per field)."""
    done = set()
    e = manifest_entry(path, ds, root)
    for f in ("arrangement", "viewpoint"):
        if e and e.get(f):
            rec[f] = e[f]
            done.add(f)
    for r in ds.get("metadata_rules", []) or []:
        f = r.get("field")
        if f in done or f not in ("arrangement", "viewpoint"):
            continue
        if re.search(r.get("pattern", ".*"), path):
            rec[f] = r.get("value")
            done.add(f)
    return rec


# ============================================================================ native annotations
def new_annotation_file(ds=None):
    return {"format": ANNOTATION_FORMAT, "schema_version": ANNOTATION_SCHEMA_VERSION, "revision": 0,
            "updated_at": now_iso(),
            "dataset": {"id": (ds or {}).get("id"), "name": (ds or {}).get("name")}, "images": {}}


def new_image_record(path, ds=None, root=None, dims=None):
    ds = ds or {}
    rec = {"image_id": image_id_for(path), "width": None, "height": None,
           "expected_count": None, "expected_count_source": None, "expected_count_by_category": {},
           "expected_count_by_type": {}, "arrangement": "unspecified", "viewpoint": "unspecified",
           "status": "not_started", "review_status": "unreviewed", "annotator": None, "reviewer": None,
           "created_at": now_iso(), "updated_at": now_iso(), "notes": "", "rev": 0, "next_instance": 1,
           "instances": []}
    if dims:
        rec["width"], rec["height"] = dims.get("width"), dims.get("height")
    apply_metadata_rules(rec, path, ds, root)
    return rec


def image_id_for(path):
    p = Path(path)
    return (p.parent.name + "/" + p.stem) if p.parent.name else p.stem


def is_legacy_format(d):
    return (isinstance(d, dict) and "images" not in d and "schema_version" not in d and
            all(isinstance(v, dict) and all(isinstance(x, list) for x in v.values()) for v in d.values()))


def check_record_structure(rec):
    """Hard structural checks for a record sent by a client. Raises AnnotationError."""
    if not isinstance(rec, dict):
        raise AnnotationError("image record must be an object")
    if not isinstance(rec.get("instances", []), list):
        raise AnnotationError("'instances' must be a list")
    for inst in rec.get("instances", []):
        if not isinstance(inst, dict):
            raise AnnotationError("every instance must be an object")
        if not isinstance(inst.get("keypoints", {}), dict):
            raise AnnotationError(f"instance {inst.get('instance_id')}: 'keypoints' must be an object")
        for kid, kp in inst.get("keypoints", {}).items():
            if not isinstance(kp, dict):
                raise AnnotationError(f"instance {inst.get('instance_id')}: keypoint '{kid}' must be an object")
            for c in ("x", "y"):
                v = kp.get(c)
                if v is not None and (not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v)):
                    raise AnnotationError(f"instance {inst.get('instance_id')}: {kid}.{c} must be a number or null")
    lp = rec.get("legacy_points")
    if lp is not None and not (isinstance(lp, dict) and all(isinstance(v, list) for v in lp.values())):
        raise AnnotationError("'legacy_points' must map field names to point lists")
    for w in ("width", "height"):
        v = rec.get(w)
        if v is not None and (not isinstance(v, int) or isinstance(v, bool) or v <= 0):
            raise AnnotationError(f"'{w}' must be a positive integer or null")


def instance_located(kp):
    return (isinstance(kp, dict) and kp.get("visibility") in (1, 2)
            and isinstance(kp.get("x"), (int, float)) and isinstance(kp.get("y"), (int, float)))


def effective_expected(rec, derived=None):
    """Expected total: an explicit value on the record wins over the dataset rule."""
    if rec.get("expected_count") is not None:
        return rec["expected_count"]
    return derived


COUNT_FIELDS = ("expected_count", "expected_count_source", "expected_count_by_category", "expected_count_by_type")
COUNT_SOURCE_ANNOTATIONS = "annotations"
COCO_NATIVE_VERSION = 1
COCO_CATEGORY_IDS_FILE = "config/coco_category_ids.json"


def instance_counts(rec, cfg):
    """(total, by_category, by_type) of an image's instances. A type counts towards its category and every
    ancestor category, the same rule validate_image_record checks expected_count_by_category with."""
    idx = index_config(cfg)
    by_cat, by_type = {}, {}
    instances = rec.get("instances") or []
    for inst in instances:
        tid = inst.get("instrument_type")
        if tid is None:
            continue
        by_type[tid] = by_type.get(tid, 0) + 1
        t = idx["types"].get(tid)
        for c in category_ancestors(idx, t.get("category")) if t else []:
            by_cat[c] = by_cat.get(c, 0) + 1
    return len(instances), by_cat, by_type


def apply_annotation_counts(rec, cfg):
    """Fill an image's expected counts (total, per category, per type) from its own instances, for datasets
    with "counts_from_annotations": true. Only a complete image gets counts; when it is reopened the counts this
    function wrote are cleared again. Counts typed in by hand (expected_count_source "manual") are left alone.
    Changes rec in place; returns True if anything changed."""
    src = rec.get("expected_count_source")
    if src not in (None, COUNT_SOURCE_ANNOTATIONS):
        return False
    before = {k: rec.get(k) for k in COUNT_FIELDS}
    if rec.get("status") == "complete":
        total, by_cat, by_type = instance_counts(rec, cfg)
        rec.update(expected_count=total, expected_count_source=COUNT_SOURCE_ANNOTATIONS,
                   expected_count_by_category=by_cat, expected_count_by_type=by_type)
    elif src == COUNT_SOURCE_ANNOTATIONS:
        rec.update(expected_count=None, expected_count_source=None, expected_count_by_category={},
                   expected_count_by_type={})
    return before != {k: rec.get(k) for k in COUNT_FIELDS}


def validate_image_record(path, rec, cfg, derived_expected=None, derived_by_cat=None, dup_frac=0.01,
                          derived_by_type=None):
    """Semantic checks for one image. Never raises; returns issues (error/warning/info)."""
    out = []
    idx = index_config(cfg)
    W, H = rec.get("width"), rec.get("height")
    if not W or not H:
        out.append(issue("info", "unknown_dimensions", "image width/height unknown; bounds not checked", image=path))
    if rec.get("status", "not_started") not in IMAGE_STATUS:
        out.append(issue("error", "invalid_status", f"invalid image status {rec.get('status')!r}", image=path))
    if rec.get("review_status", "unreviewed") not in REVIEW_STATUS:
        out.append(issue("error", "invalid_review_status", f"invalid review status {rec.get('review_status')!r}",
                         image=path))
    if rec.get("arrangement", "unspecified") not in ARRANGEMENTS:
        out.append(issue("warning", "invalid_arrangement", f"unknown arrangement {rec.get('arrangement')!r}", image=path))
    if rec.get("viewpoint", "unspecified") not in VIEWPOINTS:
        out.append(issue("warning", "invalid_viewpoint", f"unknown viewpoint {rec.get('viewpoint')!r}", image=path))
    ids = set()
    counting_pts = []  # (type, instance_id, x, y)
    instances = rec.get("instances", []) or []
    for inst in instances:
        iid = inst.get("instance_id")
        ref = {"image": path, "instance": iid}
        if not iid:
            out.append(issue("error", "missing_instance_id", "instance without instance_id", image=path))
        elif iid in ids:
            out.append(issue("error", "duplicate_instance_id", f"instance id '{iid}' is used twice", **ref))
        ids.add(iid)
        if inst.get("status", "in_progress") not in INSTANCE_STATUS:
            out.append(issue("error", "invalid_status", f"invalid instance status {inst.get('status')!r}", **ref))
        t = idx["types"].get(inst.get("instrument_type"))
        if t is None:
            out.append(issue("error", "invalid_instrument_type",
                             f"unknown instrument type {inst.get('instrument_type')!r}", **ref))
            continue
        if t.get("archived"):
            out.append(issue("info", "archived_type", f"instrument type '{t['id']}' is archived", **ref))
        sub = inst.get("subtype")
        if sub not in (None, UNKNOWN_SUBTYPE) and sub not in {s["id"] for s in t.get("subtypes", []) or []}:
            out.append(issue("warning", "invalid_subtype", f"subtype {sub!r} is not defined for '{t['id']}'", **ref))
        schema = idx["schemas"].get(inst.get("keypoint_schema"))
        if schema is None:
            out.append(issue("error", "invalid_schema_reference",
                             f"unknown keypoint schema {inst.get('keypoint_schema')!r}", **ref))
            continue
        if schema["id"] != t.get("keypoint_schema"):
            out.append(issue("warning", "schema_type_mismatch", f"instance uses schema '{schema['id']}' but type "
                             f"'{t['id']}' now uses '{t.get('keypoint_schema')}'", **ref))
        defn = schema_definition(schema, inst.get("schema_version"))
        if defn is None:
            out.append(issue("error", "invalid_schema_reference",
                             f"schema '{schema['id']}' has no version {inst.get('schema_version')!r}", **ref))
            continue
        if inst.get("schema_version") != schema["version"]:
            out.append(issue("warning", "schema_outdated", f"instance uses {schema['id']} v{inst.get('schema_version')}"
                             f"; current is v{schema['version']} (migrate in the instrument manager)", **ref))
        kp_ids = keypoint_ids(defn)
        kps = inst.get("keypoints", {}) or {}
        for kid, kp in kps.items():
            kref = dict(ref, keypoint=kid)
            if kid not in kp_ids:
                out.append(issue("error", "unknown_keypoint", f"keypoint '{kid}' is not in schema "
                                 f"{schema['id']} v{defn['version'] if 'version' in defn else '?'}", **kref))
                continue
            v = kp.get("visibility")
            if v not in VISIBILITY:
                out.append(issue("error", "invalid_visibility", f"visibility {v!r} must be 0, 1 or 2", **kref))
                continue
            x, y = kp.get("x"), kp.get("y")
            if v > 0:
                if not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
                    out.append(issue("error", "missing_coordinates", f"visibility {v} needs x and y", **kref))
                    continue
                if W and H and not (0 <= x <= W and 0 <= y <= H):
                    out.append(issue("error", "out_of_bounds", f"({x}, {y}) is outside the {W}x{H} image", **kref))
            elif x is not None or y is not None:
                out.append(issue("warning", "unlabelled_has_coordinates",
                                 "visibility 0 keypoint has coordinates; they are ignored on export", **kref))
        status = inst.get("status", "in_progress")
        missing_req = [k["id"] for k in defn["keypoints"] if k.get("required", True) and not instance_located(kps.get(k["id"]))]
        unaddressed = [k for k in kp_ids if k not in kps]
        if status == "complete" and missing_req:
            out.append(issue("warning", "missing_required_keypoint",
                             f"complete instance lacks required keypoint(s): {', '.join(missing_req)}", **ref))
        elif status != "complete" and unaddressed:
            out.append(issue("info", "incomplete_instance", f"not yet addressed: {', '.join(unaddressed)}", **ref))
        if not any(instance_located(kp) for kp in kps.values()):
            out.append(issue("warning", "empty_instance", "instance has no located keypoint", **ref))
        allowed = {tuple(sorted(p)) for p in defn.get("allow_coincident", []) or []}
        located = [(k, kps[k]) for k in kp_ids if instance_located(kps.get(k))]
        for i in range(len(located)):
            for j in range(i + 1, len(located)):
                (a, pa), (b, pb) = located[i], located[j]
                if math.hypot(pa["x"] - pb["x"], pa["y"] - pb["y"]) < 1.0 and tuple(sorted((a, b))) not in allowed:
                    out.append(issue("warning", "coincident_keypoints", f"'{a}' and '{b}' coincide but the schema "
                                     "does not allow it", **ref))
        ck = defn.get("counting_keypoint")
        if instance_located(kps.get(ck)):
            counting_pts.append((t["id"], iid, kps[ck]["x"], kps[ck]["y"]))
    # possible duplicates: same type, counting keypoints almost on top of each other
    r = dup_frac * min(W, H) if W and H else 20
    for i in range(len(counting_pts)):
        for j in range(i + 1, len(counting_pts)):
            a, b = counting_pts[i], counting_pts[j]
            if a[0] == b[0] and math.hypot(a[2] - b[2], a[3] - b[3]) < r:
                out.append(issue("warning", "possible_duplicate_instance",
                                 f"'{a[1]}' and '{b[1]}' have counting keypoints {math.hypot(a[2]-b[2], a[3]-b[3]):.0f}px "
                                 "apart; same instrument annotated twice?", image=path, instance=b[1]))
    exp = effective_expected(rec, derived_expected)
    n = len(instances)
    if exp is not None and n != exp and rec.get("status") != "not_started":
        out.append(issue("warning", "count_mismatch", f"{n} instances annotated, {exp} expected (review; not "
                         "auto-corrected)", image=path))
    by_cat_exp = rec.get("expected_count_by_category") or derived_by_cat or {}
    if by_cat_exp:
        got = {}
        for inst in instances:
            t = idx["types"].get(inst.get("instrument_type"))
            for c in category_ancestors(idx, t.get("category")) if t else []:
                got[c] = got.get(c, 0) + 1
        for c, e in by_cat_exp.items():
            if got.get(c, 0) != e and rec.get("status") != "not_started":
                out.append(issue("warning", "category_count_mismatch",
                                 f"category '{c}': {got.get(c, 0)} annotated, {e} expected", image=path))
    by_type_exp = rec.get("expected_count_by_type") or derived_by_type or {}
    if by_type_exp:
        got = {}
        for inst in instances:
            got[inst.get("instrument_type")] = got.get(inst.get("instrument_type"), 0) + 1
        for t, e in by_type_exp.items():
            if t not in idx["types"]:
                out.append(issue("warning", "unknown_expected_type",
                                 f"expected counts name unknown instrument type '{t}' (manifest / metadata)", image=path))
            elif got.get(t, 0) != e and rec.get("status") != "not_started":
                out.append(issue("warning", "type_count_mismatch",
                                 f"{idx['types'][t].get('name', t)}: {got.get(t, 0)} annotated, {e} expected", image=path))
        for t, n in got.items():
            if t not in by_type_exp and t in idx["types"] and rec.get("status") != "not_started":
                out.append(issue("info", "type_not_in_expected",
                                 f"{idx['types'][t].get('name', t)}: {n} annotated but not listed in the expected counts",
                                 image=path))
    lp = rec.get("legacy_points") or {}
    n_legacy = sum(len(v) for v in lp.values())
    if n_legacy:
        out.append(issue("warning", "legacy_unassociated_points",
                         f"{n_legacy} legacy points not yet associated with an instance", image=path))
    if rec.get("status") == "complete" and any(i.get("status") != "complete" for i in instances):
        out.append(issue("warning", "image_complete_with_open_instances",
                         "image marked complete but some instances are not", image=path))
    return out


def validate_annotations(ann, cfg, ds=None, root=None, image_paths=None):
    """Whole-file validation: structure + every image + configuration. Returns {issues, summary}."""
    issues = [dict(i, scope="config") for i in validate_instrument_config(cfg)]
    if not isinstance(ann, dict) or not isinstance(ann.get("images"), dict):
        return {"issues": [issue("error", "invalid_annotations", "annotation file must have an 'images' object")],
                "summary": {}}
    if ann.get("schema_version") != ANNOTATION_SCHEMA_VERSION:
        issues.append(issue("error", "unsupported_format", f"schema_version {ann.get('schema_version')!r} is not "
                            f"{ANNOTATION_SCHEMA_VERSION}"))
    for path, rec in sorted(ann["images"].items()):
        try:
            check_record_structure(rec)
        except AnnotationError as e:
            issues.append(issue("error", "invalid_record", str(e), image=path))
            continue
        d_exp, d_cat = (derive_expected(path, ds, root)[:2] if ds and root else (None, {}))
        issues += validate_image_record(path, rec, cfg, d_exp, d_cat,
                                        derived_by_type=expected_by_type(path, ds, root) if ds and root else None)
    summary = {"images": len(ann["images"]),
               "instances": sum(len(r.get("instances", []) or []) for r in ann["images"].values()),
               "errors": sum(i["level"] == "error" for i in issues),
               "warnings": sum(i["level"] == "warning" for i in issues),
               "info": sum(i["level"] == "info" for i in issues)}
    if image_paths is not None:
        summary["images_without_record"] = len(set(image_paths) - set(ann["images"]))
    return {"issues": issues, "summary": summary}


# ============================================================================ legacy migration
def migrate_legacy(legacy, ds=None, root=None, source_path=None):
    """Legacy {path: {"tip": [[x,y]], "handle": [[x,y]]}} -> native 2.0 file.

    Points are NOT paired into instances (array order does not establish which tip belongs to which handle);
    they are kept per image under 'legacy_points' for manual association in the UI
    (or see legacy_handles_to_instances). The legacy file itself is never modified.
    """
    if not is_legacy_format(legacy):
        raise AnnotationError("input is not in the legacy point-array format")
    prefix = (ds or {}).get("legacy_path_prefix") or ""   # legacy keys are relative to another repo root
    ann = new_annotation_file(ds)
    if source_path:
        ann["migrated_from"] = {"path": str(source_path), "format": "legacy-points-v1", "at": now_iso()}
        try:
            ann["migrated_from"]["sha256"] = file_sha256(Path(root or ".") / source_path)
        except OSError:
            pass
    for key, fields in legacy.items():
        path = prefix + key
        dims = image_header(Path(root) / path) if root else None
        rec = new_image_record(path, ds, root, dims)
        rec["legacy_points"] = {k: [list(p[:2]) for p in v] for k, v in fields.items()}
        if ds and root:
            exp, by_cat, src = derive_expected(path, ds, root)
            rec["expected_count"], rec["expected_count_source"] = exp, src
            if by_cat:
                rec["expected_count_by_category"] = by_cat
        rec["status"] = "in_progress" if any(fields.values()) else "not_started"
        rec["notes"] = "Migrated from legacy point arrays; tip/handle points are unassociated."
        ann["images"][path] = rec
    return ann


def legacy_handles_to_instances(rec, cfg, type_id, field="handle", keypoint=None, visibility=2):
    """Turn each legacy point of `field` into its own instance (one point = one instrument, which is what a
    counting point means), leaving all other legacy points unassociated. Instances are marked needs_review."""
    idx = index_config(cfg)
    t = idx["types"].get(type_id)
    if t is None:
        raise AnnotationError(f"unknown instrument type '{type_id}'")
    schema = idx["schemas"][t["keypoint_schema"]]
    keypoint = keypoint or schema["counting_keypoint"]
    if keypoint not in keypoint_ids(schema):
        raise AnnotationError(f"keypoint '{keypoint}' not in schema '{schema['id']}'")
    pts = (rec.get("legacy_points") or {}).get(field, [])
    n = int(rec.get("next_instance", 1))
    for x, y in pts:
        rec.setdefault("instances", []).append({
            "instance_id": f"inst_{n:03d}", "instrument_type": type_id, "subtype": None,
            "keypoint_schema": schema["id"], "schema_version": schema["version"],
            "keypoints": {keypoint: {"x": x, "y": y, "visibility": visibility}},
            "notes": f"created from legacy '{field}' point", "status": "needs_review", "source": "legacy",
            "created_at": now_iso(), "updated_at": now_iso()})
        n += 1
    rec["next_instance"] = n
    if rec.get("legacy_points"):
        rec["legacy_points"].pop(field, None)
        if not any(rec["legacy_points"].values()):
            rec.pop("legacy_points")
    return len(pts)


# ============================================================================ exports
def _select_instances(rec, idx, types=None, categories=None, statuses=None):
    for inst in rec.get("instances", []) or []:
        t = idx["types"].get(inst.get("instrument_type"))
        if t is None:
            continue
        if types and t["id"] not in types:
            continue
        if categories and not set(category_ancestors(idx, t.get("category"))) & set(categories):
            continue
        if statuses and inst.get("status") not in statuses:
            continue
        yield inst, t


def _xy(v):
    return int(v) if isinstance(v, float) and v.is_integer() else v


def export_native(ann):
    return copy.deepcopy(ann)


def export_legacy(ann, cfg, types=None, field_maps=None, include_legacy=True, min_visibility=1, strip_prefix=""):
    """Legacy {path: {field: [[x, y], ...]}} for the existing CoLSR / DINOv2 scripts.

    field_maps = {type_id: {keypoint_id: legacy_field}}; default per type = its schema's legacy_fields, else
    {counting_keypoint: "handle"}. Unassociated legacy points are appended unchanged (include_legacy).
    Every image gets every field that appears anywhere (as the training scripts index pts["handle"] directly).
    strip_prefix (the dataset's legacy_path_prefix) is removed from image keys, giving back the original keys.
    """
    idx = index_config(cfg)
    field_maps = field_maps or {}
    out, all_fields = {}, set()
    for t in idx["types"].values():  # every field a selected type maps to is always present, even if empty
        s = idx["schemas"].get(t.get("keypoint_schema"))
        if s and (not types or t["id"] in types) and any(
                i.get("instrument_type") == t["id"] for r in ann.get("images", {}).values() for i in r.get("instances", []) or []):
            all_fields |= set((field_maps.get(t["id"]) or s.get("legacy_fields") or {s["counting_keypoint"]: "handle"}).values())
    for path, rec in ann.get("images", {}).items():
        e = {}
        if include_legacy:
            for f, pts in (rec.get("legacy_points") or {}).items():
                e.setdefault(f, []).extend([list(p[:2]) for p in pts])
        for inst, t in _select_instances(rec, idx, types):
            schema = idx["schemas"].get(inst.get("keypoint_schema"))
            if schema is None:
                continue
            defn = schema_definition(schema, inst.get("schema_version")) or schema
            fmap = field_maps.get(t["id"]) or defn.get("legacy_fields") or {defn["counting_keypoint"]: "handle"}
            for kid, f in fmap.items():
                kp = (inst.get("keypoints") or {}).get(kid)
                if instance_located(kp) and kp["visibility"] >= min_visibility:
                    e.setdefault(f, []).append([_xy(kp["x"]), _xy(kp["y"])])
        out[path[len(strip_prefix):] if strip_prefix and path.startswith(strip_prefix) else path] = e
        all_fields |= set(e)
    for e in out.values():
        for f in all_fields:
            e.setdefault(f, [])
    return out


def _schema_entry(defn, sid):
    kps = defn["keypoints"]
    ids = [k["id"] for k in kps]
    return {"id": sid, "version": defn["version"], "keypoints": ids, "names": [k.get("name", k["id"]) for k in kps],
            "required": [bool(k.get("required", True)) for k in kps],
            "counting_keypoint": defn["counting_keypoint"], "counting_index": ids.index(defn["counting_keypoint"]),
            "skeleton": [[ids.index(a), ids.index(b)] for a, b in defn.get("skeleton", [])],
            "flip_pairs": [[ids.index(a), ids.index(b)] for a, b in defn.get("symmetric_pairs", [])],
            "allow_coincident": [[ids.index(a), ids.index(b)] for a, b in defn.get("allow_coincident", [])]}


def export_counting(ann, cfg, types=None, categories=None, min_visibility=1, ds=None, root=None):
    """One counting point per reliably localized instrument (the type's counting keypoint).

    annotated_count = number of instances (instruments) annotated; localized_count = number of counting points
    with visibility >= min_visibility. They differ when a counting keypoint is hidden: keep both.
    """
    idx = index_config(cfg)
    images = {}
    for path, rec in sorted(ann.get("images", {}).items()):
        pts, insts = [], []
        for inst, t in _select_instances(rec, idx, types, categories):
            schema = idx["schemas"].get(inst.get("keypoint_schema"))
            defn = schema_definition(schema, inst.get("schema_version")) if schema else None
            if defn is None:
                continue
            kp = (inst.get("keypoints") or {}).get(defn["counting_keypoint"])
            ok = instance_located(kp) and kp["visibility"] >= min_visibility
            if ok:
                pts.append([_xy(kp["x"]), _xy(kp["y"])])
            insts.append({"instance_id": inst.get("instance_id"), "instrument_type": t["id"],
                          "category": t.get("category"), "counting_keypoint": defn["counting_keypoint"],
                          "point": [_xy(kp["x"]), _xy(kp["y"])] if ok else None,
                          "visibility": (kp or {}).get("visibility", 0)})
        d_exp = derive_expected(path, ds, root)[0] if ds and root else None
        images[path] = {"width": rec.get("width"), "height": rec.get("height"),
                        "expected_count": effective_expected(rec, d_exp),
                        "expected_count_by_type": rec.get("expected_count_by_type")
                        or (expected_by_type(path, ds, root) if ds and root else {}),
                        "annotated_count": len(insts), "localized_count": len(pts),
                        "points": pts, "instances": insts, "status": rec.get("status")}
    return {"format": "instrument-counting-points", "schema_version": ANNOTATION_SCHEMA_VERSION,
            "exported_at": now_iso(), "filters": {"types": types, "categories": categories,
                                                  "min_visibility": min_visibility},
            "counting_keypoints": {t["id"]: idx["schemas"][t["keypoint_schema"]]["counting_keypoint"]
                                   for t in idx["types"].values() if t.get("keypoint_schema") in idx["schemas"]},
            "images": images}


def export_heatmap(ann, cfg, types=None, categories=None, ds=None, root=None):
    """Ordered keypoints per instance, for multi-channel heatmaps and instance-aware association.

    Keypoints are [x, y, v] in schema order; hidden ones are [null, null, 0]. Every schema version used is
    listed under 'schemas' (key "<schema>@<version>") with keypoint order, skeleton and flip pairs as indices.
    """
    idx = index_config(cfg)
    schemas, images = {}, []
    for path, rec in sorted(ann.get("images", {}).items()):
        insts = []
        for inst, t in _select_instances(rec, idx, types, categories):
            schema = idx["schemas"].get(inst.get("keypoint_schema"))
            defn = schema_definition(schema, inst.get("schema_version")) if schema else None
            if defn is None:
                continue
            key = f"{schema['id']}@{defn['version']}"
            schemas.setdefault(key, _schema_entry(defn, schema["id"]))
            kps = inst.get("keypoints") or {}
            arr = []
            for k in keypoint_ids(defn):
                kp = kps.get(k)
                arr.append([_xy(kp["x"]), _xy(kp["y"]), kp["visibility"]] if instance_located(kp) else [None, None, 0])
            insts.append({"instance_uid": f"{rec.get('image_id') or path}/{inst.get('instance_id')}",
                          "instance_id": inst.get("instance_id"), "instrument_type": t["id"],
                          "category": t.get("category"), "category_path": category_ancestors(idx, t.get("category")),
                          "subtype": inst.get("subtype"), "schema": key, "keypoints": arr,
                          "status": inst.get("status")})
        d_exp = derive_expected(path, ds, root)[0] if ds and root else None
        images.append({"path": path, "image_id": rec.get("image_id"), "width": rec.get("width"),
                       "height": rec.get("height"), "expected_count": effective_expected(rec, d_exp),
                       "expected_count_by_type": rec.get("expected_count_by_type")
                       or (expected_by_type(path, ds, root) if ds and root else {}),
                       "arrangement": rec.get("arrangement"), "viewpoint": rec.get("viewpoint"),
                       "instances": insts})
    return {"format": "instrument-keypoint-heatmap", "schema_version": ANNOTATION_SCHEMA_VERSION,
            "exported_at": now_iso(), "coordinate_system": "full-resolution, unrotated pixels; origin top-left",
            "visibility": {"0": "unlabelled / not locatable", "1": "occluded, inferable", "2": "visible"},
            "instrument_types": {t["id"]: {"name": t.get("name"), "category": t.get("category"),
                                           "keypoint_schema": t.get("keypoint_schema")} for t in idx["types"].values()},
            "schemas": schemas, "images": images}


def coco_category_ids(cfg, known=None):
    """{type_id: COCO category id}. Known ids are never changed or reused; new types get the next free number."""
    ids = dict(known or {})
    next_id = max(ids.values(), default=0) + 1
    for t in cfg.get("instrument_types", []):
        if t["id"] not in ids:
            ids[t["id"]] = next_id
            next_id += 1
    return ids


def _stored_coco_category_ids(cfg, root):
    """coco_category_ids() with the ids kept in config/coco_category_ids.json. Types that are new are appended and the
    file is rewritten, so an export can change that file (commit it)."""
    path = Path(root) / COCO_CATEGORY_IDS_FILE
    known = load_json(path) if path.exists() else {}
    ids = coco_category_ids(cfg, known)
    if ids != known:
        atomic_write_json(path, ids)
    return ids


def _coco_keypoints(inst, schema):
    """(flat [x, y, v] list, state per keypoint, xs, ys) in the schema's keypoint order."""
    kps, flat, states, xs, ys = inst.get("keypoints") or {}, [], [], [], []
    for k in keypoint_ids(schema):
        kp = kps.get(k)
        if instance_located(kp):
            flat += [float(kp["x"]), float(kp["y"]), int(kp["visibility"])]
            states.append("visible" if kp["visibility"] == 2 else "occluded")
            xs.append(kp["x"])
            ys.append(kp["y"])
        else:
            flat += [0, 0, 0]
            states.append("absent" if kp is None else "unknown")
    return flat, states, xs, ys


def _coco_instance(inst, idx, selected):
    """(fields of the COCO annotation, None), or (None, reason) if the instance cannot be a COCO annotation."""
    t = idx["types"].get(inst.get("instrument_type"))
    if t is None:
        return None, "unknown_type"
    if t["id"] not in selected:
        return None, "filtered_out"
    schema = idx["schemas"][t["keypoint_schema"]]
    if inst.get("keypoint_schema") != schema["id"]:
        return None, "schema_mismatch"
    try:
        current, _ = migrate_instance(inst, schema)
    except AnnotationError:
        return None, "schema_mismatch"
    flat, states, xs, ys = _coco_keypoints(current, schema)
    if not xs:
        return None, "no_located_keypoint"
    return {"type": t["id"], "keypoints": flat, "keypoint_states": states, "xs": xs, "ys": ys}, None


def _derived_box(xs, ys, width, height, pad):
    """COCO [x, y, w, h] of the located keypoints, `pad` pixels wider on every side, cut off at the image border."""
    x0, y0 = max(0.0, min(xs) - pad), max(0.0, min(ys) - pad)
    x1, y1 = max(xs) + pad, max(ys) + pad
    if width and height:
        x1, y1 = min(float(width), x1), min(float(height), y1)
    return [round(x0, 2), round(y0, 2), round(x1 - x0, 2), round(y1 - y0, 2)]


def export_coco(ann, cfg, types=None, categories=None, bbox_pad_frac=0.02, min_box=None, category_ids=None,
                completed_only=False, ds=None, root=None):
    """COCO keypoints, plus everything else under "native" keys so that import_coco() returns the exact input.

    Categories = instrument types (keypoints/skeleton of the CURRENT schema version). No boxes or masks are
    annotated: 'bbox' is the extent of the located keypoints padded by bbox_pad_frac * min(width, height),
    'segmentation' is empty. What cannot or should not be a COCO annotation (no located keypoint, unknown type,
    filtered out, unfinished image with completed_only) is kept under coco["native"], never dropped.
    """
    idx = index_config(cfg)
    sel_types = [t for t in idx["types"].values() if (not types or t["id"] in types)
                 and (not categories or set(category_ancestors(idx, t.get("category"))) & set(categories))]
    category_ids = category_ids or coco_category_ids(cfg)
    cats = []
    for t in sorted(sel_types, key=lambda t: category_ids[t["id"]]):
        schema = idx["schemas"][t["keypoint_schema"]]
        ids = keypoint_ids(schema)
        cats.append({"id": category_ids[t["id"]], "name": t["id"], "display_name": t.get("name"),
                     "supercategory": t.get("category"), "keypoints": ids,
                     "skeleton": [[ids.index(a) + 1, ids.index(b) + 1] for a, b in schema.get("skeleton", [])],
                     "keypoint_schema": f"{schema['id']}@{schema['version']}",
                     "flip_pairs": [[ids.index(a) + 1, ids.index(b) + 1] for a, b in schema.get("symmetric_pairs", [])]})
    selected = {t["id"] for t in sel_types}
    order = {path: i for i, path in enumerate(ann.get("images", {}))}
    images, annos, other_images, other_instances = [], [], [], []
    skipped = 0
    for n, (path, rec) in enumerate(sorted(ann.get("images", {}).items()), 1):
        if completed_only and rec.get("status") != "complete":
            other_images.append({"index": order[path], "path": path, "record": rec})
            continue
        W, H = rec.get("width"), rec.get("height")
        record = {**rec, "instances": []} if "instances" in rec else dict(rec)
        native = {"index": order[path], "path": path, "record": record}
        row = manifest_entry(path, ds, root) if ds and root else None
        if row:
            native["dataset_manifest"] = row
        images.append({"id": n, "file_name": path, "width": W, "height": H, "image_key": rec.get("image_id"),
                       "annotation_status": rec.get("status"), "native": native})
        pad = bbox_pad_frac * min(W, H) if W and H else (min_box or 20)
        for position, inst in enumerate(rec.get("instances") or []):
            fields, reason = _coco_instance(inst, idx, selected)
            if reason:
                other_instances.append({"image_id": n, "index": position, "reason": reason, "instance": inst})
                skipped += reason != "filtered_out"
                continue
            bbox = _derived_box(fields["xs"], fields["ys"], W, H, pad)
            annos.append({"id": len(annos) + 1, "image_id": n, "category_id": category_ids[fields["type"]],
                          "keypoints": fields["keypoints"], "num_keypoints": len(fields["xs"]), "bbox": bbox,
                          "area": round(bbox[2] * bbox[3], 2), "iscrowd": 0, "segmentation": [],
                          "bbox_source": "derived_from_keypoints", "area_source": "derived_from_bbox",
                          "instance_id": inst.get("instance_id"), "subtype": inst.get("subtype"),
                          "status": inst.get("status"), "keypoint_states": fields["keypoint_states"],
                          "native": {"index": position, "instance": inst}})
    header = {**ann, "images": {}} if "images" in ann else dict(ann)
    coco = {"info": {"description": "Surgical instrument keypoints exported from the annotation tool. "
                     "Bounding boxes and areas are NOT manually annotated: bbox = extent of located keypoints "
                     f"padded by {bbox_pad_frac} x min(image side); area = bbox area; no segmentation. "
                     "Unlabelled keypoints are (0, 0, 0).", "date_created": now_iso(),
                     "version": ANNOTATION_SCHEMA_VERSION, "skipped_instances": skipped,
                     "completed_only": completed_only, "bbox_pad_frac": bbox_pad_frac},
            "images": images, "annotations": annos, "categories": cats,
            "native": {"version": COCO_NATIVE_VERSION, "annotation_file": header, "instrument_config": cfg,
                       "unexported_images": other_images, "unexported_instances": other_instances}}
    if import_coco(json.loads(json.dumps(coco))) != (ann, cfg):
        raise AnnotationError("COCO export does not convert back to the original annotations")
    return coco


def import_coco(coco):
    """(annotations, instrument config) exactly as they were when export_coco() wrote the file."""
    native = coco.get("native") or {}
    if native.get("version") != COCO_NATIVE_VERSION:
        raise AnnotationError("this COCO file has no 'native' block from this tool, so it cannot be converted back")
    instances = {}
    for a in coco["annotations"]:
        instances.setdefault(a["image_id"], []).append((a["native"]["index"], a["native"]["instance"]))
    for other in native["unexported_instances"]:
        instances.setdefault(other["image_id"], []).append((other["index"], other["instance"]))
    records = [(u["index"], u["path"], u["record"]) for u in native["unexported_images"]]
    for image in coco["images"]:
        record = dict(image["native"]["record"])
        if "instances" in record:
            record["instances"] = [inst for _, inst in sorted(instances.get(image["id"], []), key=lambda p: p[0])]
        records.append((image["native"]["index"], image["native"]["path"], record))
    ann = dict(native["annotation_file"])
    if "images" in ann:
        ann["images"] = {path: record for _, path, record in sorted(records, key=lambda r: r[0])}
    return ann, native["instrument_config"]


EXPORTERS = ("native", "legacy", "counting", "heatmap", "coco")


def run_export(fmt, ann, cfg, ds=None, root=None, types=None, categories=None, field_maps=None,
               include_legacy=True, min_visibility=1, bbox_pad_frac=0.02, completed_only=False):
    if fmt == "native":
        return export_native(ann)
    if fmt == "legacy":
        return export_legacy(ann, cfg, types, field_maps, include_legacy, min_visibility,
                             strip_prefix=(ds or {}).get("legacy_path_prefix") or "")
    if fmt == "counting":
        return export_counting(ann, cfg, types, categories, min_visibility, ds, root)
    if fmt == "heatmap":
        return export_heatmap(ann, cfg, types, categories, ds, root)
    if fmt == "coco":
        ids = _stored_coco_category_ids(cfg, root) if root else None
        return export_coco(ann, cfg, types, categories, bbox_pad_frac=bbox_pad_frac, category_ids=ids,
                           completed_only=completed_only, ds=ds, root=root)
    raise AnnotationError(f"unknown export format '{fmt}' (choose from {', '.join(EXPORTERS)})")


def parse_field_maps(specs):
    """['ring_handled_forceps:handle=handle,tip=tip', 'thumb_forceps:base=handle'] -> {type: {kp: field}}."""
    out = {}
    for s in specs or []:
        if ":" not in s:
            raise AnnotationError(f"field map {s!r} must look like TYPE:keypoint=field[,keypoint=field]")
        t, rest = s.split(":", 1)
        m = {}
        for pair in rest.split(","):
            if "=" not in pair:
                raise AnnotationError(f"field map entry {pair!r} must be keypoint=field")
            k, f = pair.split("=", 1)
            m[k.strip()] = f.strip()
        out[t.strip()] = m
    return out


# ============================================================================ instrument definition files
PALETTE = ("#2563eb", "#dc2626", "#16a34a", "#f59e0b", "#7c3aed", "#0ea5a4", "#db2777", "#65a30d", "#ea580c", "#0891b2")
AUTO_KEYS = "123456789bcgijklmpqtwx"


def type_to_definition(cfg, type_id):
    """One instrument type (+ its keypoint schema and category) as a compact, hand-editable definition."""
    idx = index_config(cfg)
    t = idx["types"].get(type_id)
    if t is None:
        raise AnnotationError(f"unknown instrument type '{type_id}'")
    s = idx["schemas"][t["keypoint_schema"]]
    c = idx["categories"].get(t.get("category")) or {}
    d = {"id": t["id"], "name": t.get("name", ""), "category": t.get("category"),
         "category_name": c.get("name"), "category_parent": c.get("parent"),
         "color": t.get("color"), "description": t.get("description", ""), "instructions": t.get("instructions", ""),
         "subtypes": [{"id": x["id"], "name": x.get("name", x["id"])} for x in t.get("subtypes", []) or []],
         "reference_images": t.get("reference_images", []) or []}
    if s["id"] != t["id"]:
        d["keypoint_schema"] = s["id"]
    d.update({"keypoints": [{k: kp.get(k) for k in ("id", "name", "description", "color", "shortcut", "required")}
                            for kp in s["keypoints"]],
              "counting_keypoint": s["counting_keypoint"], "skeleton": s.get("skeleton", []),
              "interchangeable": s.get("symmetric_pairs", []), "may_coincide": s.get("allow_coincident", []),
              "legacy_fields": s.get("legacy_fields", {})})
    return {k: v for k, v in d.items() if v not in (None, "", [], {}) or k in ("keypoints", "skeleton")}


def _as_subtypes(items):
    out = []
    for x in items or []:
        if isinstance(x, str):
            out.append({"id": re.sub(r"[^a-z0-9_-]+", "_", x.lower()).strip("_"), "name": x.replace("_", " ").capitalize()})
        else:
            out.append({"id": x["id"], "name": x.get("name", x["id"])})
    return out


def definition_parts(d, cfg):
    """Compact definition -> (category or None, schema or None, instrument_type). Fills colours/shortcuts."""
    if not isinstance(d, dict) or not d.get("id"):
        raise AnnotationError("an instrument definition needs at least an 'id'")
    idx = index_config(cfg)
    tid = d["id"]
    cat_id = d.get("category") or "other"
    cat = None
    if cat_id not in idx["categories"]:
        cat = {"id": cat_id, "name": d.get("category_name") or cat_id.replace("_", " ").capitalize(),
               "parent": d.get("category_parent"), "description": "", "archived": False}
    sid = d.get("keypoint_schema") or tid
    schema = None
    if d.get("keypoints"):
        kps, used = [], set(RESERVED_SHORTCUTS)
        for i, k in enumerate(d["keypoints"]):
            if isinstance(k, str):
                k = {"id": k}
            kid = k["id"]
            kp = {"id": kid, "name": k.get("name") or kid.replace("_", " ").capitalize(),
                  "description": k.get("description", ""), "color": k.get("color") or PALETTE[i % len(PALETTE)],
                  "shortcut": k.get("shortcut"), "required": k.get("required", True)}
            if kp["shortcut"]:
                used.add(str(kp["shortcut"]).lower())
            kps.append(kp)
        for kp in kps:
            if not kp["shortcut"]:
                kp["shortcut"] = next((c for c in AUTO_KEYS if c not in used), "")
                used.add(kp["shortcut"])
        schema = {"id": sid, "name": d.get("keypoint_schema_name") or f"{d.get('name', tid)} keypoints", "version": 1,
                  "description": d.get("keypoint_schema_description", ""), "keypoints": kps,
                  "counting_keypoint": d.get("counting_keypoint") or kps[0]["id"],
                  "skeleton": [list(p) for p in d.get("skeleton", [])],
                  "symmetric_pairs": [list(p) for p in d.get("interchangeable", d.get("symmetric_pairs", []))],
                  "allow_coincident": [list(p) for p in d.get("may_coincide", d.get("allow_coincident", []))],
                  "legacy_fields": dict(d.get("legacy_fields", {})), "history": []}
    elif sid not in idx["schemas"]:
        raise AnnotationError(f"'{tid}': give 'keypoints', or 'keypoint_schema' naming an existing schema")
    n_types = len(idx["types"])
    t = {"id": tid, "name": d.get("name") or tid.replace("_", " ").capitalize(), "category": cat_id,
         "keypoint_schema": sid, "color": d.get("color") or PALETTE[n_types % len(PALETTE)],
         "description": d.get("description", ""), "instructions": d.get("instructions", ""),
         "subtypes": _as_subtypes(d.get("subtypes")), "reference_images": list(d.get("reference_images", [])),
         "archived": bool(d.get("archived", False))}
    return cat, schema, t


def add_instrument_definitions(cfg, definitions, replace=False, annotations_list=()):
    """Merge compact definitions into the configuration (same safety rules as the editor: schema versions,
    no silent invalidation). Returns (new_config, report)."""
    new = copy.deepcopy(cfg)
    added, replaced = [], []
    for d in definitions:
        cat, schema, t = definition_parts(d, new)
        idx = index_config(new)
        if cat:
            new["categories"].append(cat)
        if schema:
            old = idx["schemas"].get(schema["id"])
            if old is None:
                new["keypoint_schemas"].append(schema)
            elif replace or old.get("id") == t["id"] and t["id"] not in idx["types"]:
                i = new["keypoint_schemas"].index(old)
                schema["version"], schema["history"] = old["version"], old.get("history", [])
                new["keypoint_schemas"][i] = schema
            elif structural_signature(old) != structural_signature(schema):
                raise AnnotationError(f"keypoint schema '{schema['id']}' already exists with different keypoints; "
                                      "use --replace to update it (creates a new schema version)")
        if t["id"] in idx["types"]:
            if not replace:
                raise AnnotationError(f"instrument type '{t['id']}' already exists; use --replace to update it")
            new["instrument_types"][new["instrument_types"].index(idx["types"][t["id"]])] = t
            replaced.append(t["id"])
        else:
            new["instrument_types"].append(t)
            added.append(t["id"])
    out, report = apply_config_update(cfg, new, annotations_list)
    report.update({"added": added, "replaced": replaced})
    return out, report


def manifest_template_rows(images, type_ids, manifest_dir):
    """CSV rows (header first) for a new manifest: one row per image, empty count cells to fill in."""
    header = ["image", *type_ids, "arrangement", "viewpoint", "notes"]
    rows = [header]
    mdir = Path(manifest_dir).as_posix().rstrip("/")
    for p in images:
        key = p[len(mdir) + 1:] if mdir not in ("", ".") and p.startswith(mdir + "/") else p
        rows.append([key] + [""] * len(type_ids) + ["", "", ""])
    return rows
