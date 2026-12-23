"""Tests for instrument_annotator/core.py (standard library only).

    python -m unittest discover -s tests -t .        # from the project folder
"""
import copy
import json
import struct
import tempfile
import unittest
import zlib
from pathlib import Path

from instrument_annotator import core

REPO = Path(__file__).resolve().parents[1]
MIDORI_POINTS = REPO / "third_party/project-midori/data/labels/points.json"
PREFIX = "third_party/project-midori/"


def dataset(ds_id):
    return next(d for d in core.load_json(REPO / "config/datasets.json")["datasets"] if d["id"] == ds_id)


def kp(x, y, v=2):
    return {"x": x, "y": y, "visibility": v}


def inst(iid, type_id="thumb_forceps", schema="thumb_forceps", version=1, kps=None, status="complete", subtype=None):
    return {"instance_id": iid, "instrument_type": type_id, "subtype": subtype, "keypoint_schema": schema,
            "schema_version": version, "keypoints": kps or {}, "status": status}


def thumb_full(dx=0):
    return {"base": kp(100 + dx, 100), "grip_center": kp(150 + dx, 200), "tip_a": kp(200 + dx, 400), "tip_b": kp(220 + dx, 400)}


def record(instances, w=1000, h=800, **kw):
    r = {"image_id": "x/a", "width": w, "height": h, "status": "in_progress", "review_status": "unreviewed",
         "arrangement": "unspecified", "viewpoint": "unspecified", "instances": instances, "rev": 1}
    r.update(kw)
    return r


def codes(issues, level=None):
    return [i["code"] for i in issues if level is None or i["level"] == level]


def write_png(path, w, h):
    raw = b"".join(b"\x00" + b"\x00\x00\x00" * w for _ in range(h))
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def write_jpeg_header(path, w, h, orientation=None):
    """A JPEG with only the segments the header reader needs (APP1 Exif + SOF0)."""
    out = b"\xff\xd8"
    if orientation is not None:
        tiff = b"II*\x00" + struct.pack("<I", 8) + struct.pack("<H", 1) + struct.pack("<HHIHH", 0x0112, 3, 1, orientation, 0) + b"\x00" * 4
        app1 = b"Exif\x00\x00" + tiff
        out += b"\xff\xe1" + struct.pack(">H", len(app1) + 2) + app1
    sof = struct.pack(">BHHB", 8, h, w, 3) + b"\x01\x11\x00\x02\x11\x00\x03\x11\x00"
    out += b"\xff\xc0" + struct.pack(">H", len(sof) + 2) + sof + b"\xff\xd9"
    path.write_bytes(out)


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.cfg = core.default_instrument_config()

    def test_default_config_is_valid_and_has_both_templates(self):
        self.assertEqual([i for i in core.validate_instrument_config(self.cfg) if i["level"] == "error"], [])
        idx = core.index_config(self.cfg)
        ring, thumb = idx["schemas"]["ring_forceps"], idx["schemas"]["thumb_forceps"]
        self.assertEqual(core.keypoint_ids(ring), ["handle", "tip"])
        self.assertEqual(ring["counting_keypoint"], "handle")
        self.assertEqual(core.keypoint_ids(thumb), ["base", "grip_center", "tip_a", "tip_b"])
        self.assertEqual(thumb["counting_keypoint"], "base")
        self.assertEqual(thumb["skeleton"], [["base", "grip_center"], ["grip_center", "tip_a"], ["grip_center", "tip_b"]])
        self.assertEqual(thumb["symmetric_pairs"], [["tip_a", "tip_b"]])
        self.assertIn(["tip_a", "tip_b"], thumb["allow_coincident"])
        # legacy muscle memory: 1 = tip, 2 = handle
        self.assertEqual({k["id"]: k["shortcut"] for k in ring["keypoints"]}, {"handle": "2", "tip": "1"})

    def test_repo_config_files_are_valid(self):
        cfg = core.load_json(REPO / "config/instruments.json")
        self.assertFalse([i for i in core.validate_instrument_config(cfg) if i["level"] == "error"])
        self.assertFalse(core.validate_datasets_config(core.load_json(REPO / "config/datasets.json")))

    def test_config_round_trip_through_disk(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "sub" / "instruments.json"
            core.atomic_write_json(p, self.cfg)
            self.assertEqual(core.load_json(p), self.cfg)
            self.assertEqual([x.name for x in p.parent.iterdir()], ["instruments.json"])  # no temp files left

    def test_invalid_configurations_are_reported(self):
        def errs(mut):
            c = copy.deepcopy(self.cfg)
            mut(c)
            return codes(core.validate_instrument_config(c), "error")
        thumb = lambda c: c["keypoint_schemas"][1]
        self.assertIn("duplicate_keypoint_id", errs(lambda c: thumb(c)["keypoints"].append(dict(thumb(c)["keypoints"][0]))))
        self.assertIn("invalid_counting_keypoint", errs(lambda c: thumb(c).update(counting_keypoint="nope")))
        self.assertIn("inconsistent_skeleton", errs(lambda c: thumb(c)["skeleton"].append(["base", "ghost"])))
        self.assertIn("inconsistent_skeleton", errs(lambda c: thumb(c)["skeleton"].append(["base", "base"])))
        self.assertIn("duplicate_shortcut", errs(lambda c: thumb(c)["keypoints"][1].update(shortcut="1")))
        self.assertIn("reserved_shortcut", errs(lambda c: thumb(c)["keypoints"][1].update(shortcut="n")))
        self.assertIn("invalid_color", errs(lambda c: thumb(c)["keypoints"][1].update(color="red")))
        self.assertIn("invalid_schema_reference", errs(lambda c: c["instrument_types"][0].update(keypoint_schema="nope")))
        self.assertIn("invalid_category", errs(lambda c: c["instrument_types"][0].update(category="nope")))
        self.assertIn("duplicate_id", errs(lambda c: c["instrument_types"].append(dict(c["instrument_types"][0]))))
        self.assertIn("invalid_id", errs(lambda c: c["instrument_types"][0].update(id="Bad Id")))
        self.assertIn("category_cycle", errs(lambda c: (c["categories"][0].update(parent="scissors"),
                                                         c["categories"][1].update(parent="forceps"))))
        self.assertIn("invalid_subtype", errs(lambda c: c["instrument_types"][0]["subtypes"].append({"id": "unknown"})))
        self.assertEqual(codes(core.validate_instrument_config([]), "error"), ["invalid_config"])
        self.assertIn("invalid_config", codes(core.validate_instrument_config({"categories": 3})))

    def test_cosmetic_edit_keeps_version(self):
        new = copy.deepcopy(self.cfg)
        new["keypoint_schemas"][1]["keypoints"][0].update(name="Hinge", color="#123456", description="changed")
        out, rep = core.apply_config_update(self.cfg, new)
        self.assertEqual(out["keypoint_schemas"][1]["version"], 1)
        self.assertEqual(rep["bumped"], [])
        self.assertEqual(out["revision"], self.cfg["revision"] + 1)

    def test_structural_edit_bumps_version_with_migration_map(self):
        ann = {"images": {"a.jpg": record([inst("inst_001", kps=thumb_full())])}}
        new = copy.deepcopy(self.cfg)
        s = new["keypoint_schemas"][1]
        s["keypoints"] = [k for k in s["keypoints"] if k["id"] != "grip_center"]   # remove a keypoint
        s["skeleton"] = [["base", "tip_a"], ["base", "tip_b"]]
        s["keypoints"][0]["id"] = "joint"                                          # rename base -> joint
        s["counting_keypoint"] = "joint"
        s["skeleton"] = [["joint", "tip_a"], ["joint", "tip_b"]]
        s["legacy_fields"] = {"joint": "handle"}                                   # the editor updates references
        s["version"] = 99                                                          # client cannot set versions
        out, rep = core.apply_config_update(self.cfg, new, [ann], renames={"thumb_forceps": {"base": "joint"}})
        s2 = core.index_config(out)["schemas"]["thumb_forceps"]
        self.assertEqual(s2["version"], 2)
        self.assertEqual(s2["history"][0]["version"], 1)
        self.assertEqual(s2["history"][0]["migration_to_next"],
                         {"base": "joint", "grip_center": None, "tip_a": "tip_a", "tip_b": "tip_b"})
        self.assertEqual(rep["bumped"][0]["instances_on_old_version"], 1)
        self.assertEqual(rep["bumped"][0]["dropped_keypoints"], ["grip_center"])
        # the old instance is still valid against its own version, with an 'outdated' warning
        issues = core.validate_image_record("a.jpg", ann["images"]["a.jpg"], out)
        self.assertNotIn("error", [i["level"] for i in issues])
        self.assertIn("schema_outdated", codes(issues))
        # explicit migration: dry run reports the dropped data, nothing changes without allow_drop
        rep = core.migrate_schema_instances(ann, out, "thumb_forceps")
        self.assertFalse(rep["applied"])
        self.assertEqual(rep["dropped"][0]["keypoints"], ["grip_center"])
        self.assertEqual(ann["images"]["a.jpg"]["instances"][0]["schema_version"], 1)
        rep = core.migrate_schema_instances(ann, out, "thumb_forceps", allow_drop=True)
        i2 = ann["images"]["a.jpg"]["instances"][0]
        self.assertTrue(rep["applied"])
        self.assertEqual(i2["schema_version"], 2)
        self.assertEqual(set(i2["keypoints"]), {"joint", "tip_a", "tip_b"})
        self.assertEqual(i2["keypoints"]["joint"], kp(100, 100))
        self.assertEqual(i2["status"], "needs_review")
        self.assertNotIn("schema_outdated", codes(core.validate_image_record("a.jpg", ann["images"]["a.jpg"], out)))

    def test_two_successive_bumps_migrate_through_the_chain(self):
        c1 = self.cfg
        c2 = copy.deepcopy(c1)
        c2["keypoint_schemas"][0]["keypoints"].reverse()             # reorder: v2
        c2, _ = core.apply_config_update(c1, c2)
        c3 = copy.deepcopy(c2)
        c3["keypoint_schemas"][0]["keypoints"][0]["required"] = False  # required flag: v3
        c3, _ = core.apply_config_update(c2, c3)
        ring = core.index_config(c3)["schemas"]["ring_forceps"]
        self.assertEqual(ring["version"], 3)
        old = inst("inst_001", "ring_handled_forceps", "ring_forceps", 1, {"handle": kp(1, 2), "tip": kp(3, 4)})
        new, dropped = core.migrate_instance(old, ring)
        self.assertEqual((new["schema_version"], dropped), (3, []))
        self.assertEqual(new["keypoints"], old["keypoints"])

    def test_deleting_used_definitions_is_refused(self):
        ann = {"images": {"a.jpg": record([inst("inst_001", kps=thumb_full())])}}
        new = copy.deepcopy(self.cfg)
        new["instrument_types"] = [t for t in new["instrument_types"] if t["id"] != "thumb_forceps"]
        with self.assertRaises(core.AnnotationError) as cm:
            core.apply_config_update(self.cfg, new, [ann])
        self.assertIn("type_in_use", codes(cm.exception.issues))
        new = copy.deepcopy(self.cfg)
        new["instrument_types"][1]["archived"] = True                # archiving is fine
        out, _ = core.apply_config_update(self.cfg, new, [ann])
        self.assertIn("archived_type", codes(core.validate_image_record("a.jpg", ann["images"]["a.jpg"], out)))

    def test_new_type_can_share_a_schema_and_category_is_independent(self):
        new = copy.deepcopy(self.cfg)
        new["categories"].append({"id": "kelly", "name": "Kelly", "parent": "forceps"})
        new["instrument_types"].append({"id": "kelly_clamp", "name": "Kelly clamp", "category": "kelly",
                                        "keypoint_schema": "ring_forceps", "subtypes": []})
        out, rep = core.apply_config_update(self.cfg, new)
        self.assertEqual(rep["bumped"], [])
        idx = core.index_config(out)
        self.assertEqual(core.category_ancestors(idx, "kelly"), ["kelly", "forceps"])


class AnnotationValidationTests(unittest.TestCase):
    def setUp(self):
        self.cfg = core.default_instrument_config()

    def test_complete_instance_is_clean(self):
        issues = core.validate_image_record("a.jpg", record([inst("inst_001", kps=thumb_full())]), self.cfg, 1)
        self.assertEqual([i for i in issues if i["level"] != "info"], [])

    def test_closed_forceps_tips_may_coincide_but_others_may_not(self):
        k = thumb_full()
        k["tip_b"] = dict(k["tip_a"])
        self.assertNotIn("coincident_keypoints", codes(core.validate_image_record("a", record([inst("i1", kps=k)]), self.cfg)))
        k["grip_center"] = dict(k["base"])
        self.assertIn("coincident_keypoints", codes(core.validate_image_record("a", record([inst("i1", kps=k)]), self.cfg)))

    def test_visibility_rules(self):
        k = thumb_full()
        k["tip_b"] = {"x": None, "y": None, "visibility": 0}    # hidden: null coordinates are fine
        k["grip_center"] = kp(150, 200, 1)                      # occluded but inferable
        self.assertEqual(codes(core.validate_image_record("a", record([inst("i1", kps=k)]), self.cfg), "error"), [])
        # tip_b is required, so a *complete* instance with it unlabelled gets a (non-blocking) warning
        self.assertIn("missing_required_keypoint", codes(core.validate_image_record("a", record([inst("i1", kps=k)]), self.cfg), "warning"))
        bad = dict(k, tip_a={"x": 1, "y": 1, "visibility": 3})
        self.assertIn("invalid_visibility", codes(core.validate_image_record("a", record([inst("i1", kps=bad)]), self.cfg), "error"))
        bad = dict(k, tip_a={"x": None, "y": None, "visibility": 2})
        self.assertIn("missing_coordinates", codes(core.validate_image_record("a", record([inst("i1", kps=bad)]), self.cfg), "error"))
        bad = dict(k, tip_b={"x": 5, "y": 5, "visibility": 0})
        self.assertIn("unlabelled_has_coordinates", codes(core.validate_image_record("a", record([inst("i1", kps=bad)]), self.cfg)))

    def test_instance_keeps_identity_with_missing_keypoints(self):
        k = {"base": kp(10, 10)}
        issues = core.validate_image_record("a", record([inst("i1", kps=k, status="in_progress")]), self.cfg)
        self.assertEqual(codes(issues, "error"), [])
        self.assertIn("incomplete_instance", codes(issues, "info"))

    def test_structural_errors(self):
        r = record([inst("i1", kps=thumb_full()), inst("i1", kps=thumb_full(500))])
        self.assertIn("duplicate_instance_id", codes(core.validate_image_record("a", r, self.cfg), "error"))
        r = record([inst("i1", type_id="nope", kps=thumb_full())])
        self.assertIn("invalid_instrument_type", codes(core.validate_image_record("a", r, self.cfg), "error"))
        r = record([inst("i1", schema="nope", kps=thumb_full())])
        self.assertIn("invalid_schema_reference", codes(core.validate_image_record("a", r, self.cfg), "error"))
        r = record([inst("i1", version=7, kps=thumb_full())])
        self.assertIn("invalid_schema_reference", codes(core.validate_image_record("a", r, self.cfg), "error"))
        r = record([inst("i1", kps=dict(thumb_full(), ghost=kp(1, 1)))])
        self.assertIn("unknown_keypoint", codes(core.validate_image_record("a", r, self.cfg), "error"))
        r = record([inst("i1", kps=dict(thumb_full(), tip_a=kp(5000, 10)))])
        self.assertIn("out_of_bounds", codes(core.validate_image_record("a", r, self.cfg), "error"))
        r = record([inst("i1", kps=thumb_full(), status="done")])
        self.assertIn("invalid_status", codes(core.validate_image_record("a", r, self.cfg), "error"))
        r = record([inst("i1", kps={})])
        self.assertIn("empty_instance", codes(core.validate_image_record("a", r, self.cfg)))
        r = record([inst("i1", kps=thumb_full(), subtype="banana")])
        self.assertIn("invalid_subtype", codes(core.validate_image_record("a", r, self.cfg)))
        for ok in (None, "unknown", "toothed"):
            r = record([inst("i1", kps=thumb_full(), subtype=ok)])
            self.assertNotIn("invalid_subtype", codes(core.validate_image_record("a", r, self.cfg)))

    def test_possible_duplicate_instances(self):
        r = record([inst("i1", kps=thumb_full()), inst("i2", kps=thumb_full(2))])
        self.assertIn("possible_duplicate_instance", codes(core.validate_image_record("a", r, self.cfg)))
        r = record([inst("i1", kps=thumb_full()), inst("i2", kps=thumb_full(300))])
        self.assertNotIn("possible_duplicate_instance", codes(core.validate_image_record("a", r, self.cfg)))

    def test_count_validation(self):
        two = [inst("i1", kps=thumb_full()), inst("i2", kps=thumb_full(300))]
        self.assertNotIn("count_mismatch", codes(core.validate_image_record("a", record(two), self.cfg, 2)))
        self.assertIn("count_mismatch", codes(core.validate_image_record("a", record(two), self.cfg, 3), "warning"))
        # an explicit expected_count on the record overrides the dataset rule
        self.assertNotIn("count_mismatch", codes(core.validate_image_record("a", record(two, expected_count=2), self.cfg, 3)))
        # untouched images are not flagged
        self.assertNotIn("count_mismatch", codes(core.validate_image_record("a", record([], status="not_started"), self.cfg, 3)))
        # per category (forceps is the parent of both default types)
        r = record(two + [inst("i3", "ring_handled_forceps", "ring_forceps", 1, {"handle": kp(900, 700), "tip": kp(800, 700)})],
                   expected_count_by_category={"forceps": 3, "scissors": 1})
        cats = [i["message"] for i in core.validate_image_record("a", r, self.cfg) if i["code"] == "category_count_mismatch"]
        self.assertEqual(len(cats), 1)
        self.assertIn("scissors", cats[0])

    def test_record_structure_check_rejects_garbage(self):
        for bad in ([], {"instances": {}}, {"instances": [3]}, {"instances": [{"keypoints": []}]},
                    {"instances": [{"keypoints": {"a": {"x": "1"}}}]}, {"instances": [{"keypoints": {"a": {"x": float("nan")}}}]},
                    {"instances": [], "width": -1}, {"instances": [], "legacy_points": {"tip": 1}}):
            with self.assertRaises(core.AnnotationError, msg=repr(bad)):
                core.check_record_structure(bad)
        core.check_record_structure(record([inst("i1", kps=thumb_full())]))


@unittest.skipUnless(MIDORI_POINTS.exists(), "project-midori clone not present in third_party/")
class LegacyAndExportTests(unittest.TestCase):
    """Uses the real project-midori points.json (read-only) through the midori_photos dataset."""

    def setUp(self):
        self.cfg = core.default_instrument_config()
        self.legacy = core.load_json(MIDORI_POINTS)
        self.ds = dataset("midori_photos")

    def test_migration_keeps_points_unassociated_and_does_not_touch_source(self):
        before = MIDORI_POINTS.read_bytes()
        ann = core.migrate_legacy(self.legacy, self.ds, REPO, self.ds["legacy_labels"])
        self.assertEqual(MIDORI_POINTS.read_bytes(), before)
        self.assertEqual(ann["schema_version"], "2.0")
        self.assertEqual(set(ann["images"]), {PREFIX + k for k in self.legacy})   # keys re-rooted under the prefix
        self.assertEqual(set(ann["images"]), set(self.ds["images"]["list"]))
        for path, rec in ann["images"].items():
            self.assertEqual(rec["instances"], [])                               # no pairing by array order
            self.assertEqual(rec["legacy_points"], self.legacy[path[len(PREFIX):]])
        r = ann["images"][PREFIX + "data/photos/batch2/5_h_spread.jpg"]
        self.assertEqual((r["expected_count"], r["expected_count_source"], r["arrangement"]), (5, "filename", "spread_out"))
        r = ann["images"][PREFIX + "data/photos/batch1/IMG_20261118_102723.jpg"]
        self.assertEqual((r["expected_count"], r["expected_count_source"], r["arrangement"]), (10, "filename_default", "packed"))
        self.assertIn("legacy_unassociated_points", codes(core.validate_image_record("p", r, self.cfg, 10)))
        with self.assertRaises(core.AnnotationError):
            core.migrate_legacy(ann)                                             # already native

    def test_legacy_export_reproduces_points_json_exactly(self):
        ann = core.migrate_legacy(self.legacy, self.ds, REPO)
        out = core.run_export("legacy", ann, self.cfg, self.ds, REPO)             # prefix stripped again
        self.assertEqual(out, self.legacy)
        self.assertEqual(json.dumps(out), json.dumps(self.legacy))

    def test_handles_to_instances_and_association_round_trip(self):
        ann = core.migrate_legacy(self.legacy, self.ds, REPO)
        for rec in ann["images"].values():
            core.legacy_handles_to_instances(rec, self.cfg, "ring_handled_forceps")
        path = PREFIX + "data/photos/batch2/3_h.jpg"
        rec = ann["images"][path]
        self.assertEqual(len(rec["instances"]), 3)
        self.assertEqual({i["status"] for i in rec["instances"]}, {"needs_review"})
        self.assertEqual(set(rec["legacy_points"]), {"tip"})                      # tips stay unassociated
        out = core.export_legacy(ann, self.cfg, strip_prefix=PREFIX)
        for p in self.legacy:                                                    # same multiset of points
            for f in ("tip", "handle"):
                self.assertEqual(sorted(map(tuple, out[p][f])), sorted(map(tuple, self.legacy[p][f])), (p, f))
        # manual association: attach a legacy tip to instance 2
        tip = rec["legacy_points"]["tip"].pop(1)
        rec["instances"][1]["keypoints"]["tip"] = kp(*tip)
        cnt = core.export_counting(ann, self.cfg, ds=self.ds, root=REPO)["images"][path]
        self.assertEqual((cnt["annotated_count"], cnt["localized_count"], cnt["expected_count"]), (3, 3, 3))
        heat = core.export_heatmap(ann, self.cfg)
        img = next(i for i in heat["images"] if i["path"] == path)
        self.assertEqual(img["instances"][1]["keypoints"][1], list(tip) + [2])   # tip linked to its handle
        self.assertEqual(img["instances"][0]["keypoints"][1], [None, None, 0])



class ExportTests(unittest.TestCase):
    def setUp(self):
        self.cfg = core.default_instrument_config()

    def _thumb_ann(self):
        k_closed = thumb_full(400)
        k_closed["tip_b"] = dict(k_closed["tip_a"])
        hidden = {"base": {"x": None, "y": None, "visibility": 0}, "grip_center": kp(700, 300, 1),
                  "tip_a": kp(750, 500), "tip_b": kp(760, 500)}
        return {"schema_version": "2.0", "images": {"img/a.jpg": record([
            inst("inst_001", kps=thumb_full()), inst("inst_002", kps=k_closed), inst("inst_003", kps=hidden),
            inst("inst_004", "ring_handled_forceps", "ring_forceps", 1, {"handle": kp(900, 100), "tip": kp(900, 600, 1)}),
        ], expected_count=4)}}

    def test_counting_export_separates_annotated_and_localized(self):
        out = core.export_counting(self._thumb_ann(), self.cfg, types=["thumb_forceps"])
        img = out["images"]["img/a.jpg"]
        self.assertEqual((img["annotated_count"], img["localized_count"], img["expected_count"]), (3, 2, 4))
        self.assertEqual(img["points"], [[100, 100], [500, 100]])
        self.assertIsNone(img["instances"][2]["point"])
        cat = core.export_counting(self._thumb_ann(), self.cfg, categories=["forceps"])["images"]["img/a.jpg"]
        self.assertEqual(cat["annotated_count"], 4)
        vis2 = core.export_counting(self._thumb_ann(), self.cfg, min_visibility=2)["images"]["img/a.jpg"]
        self.assertEqual(vis2["localized_count"], 3)

    def test_legacy_export_type_and_field_mapping(self):
        ann = self._thumb_ann()
        out = core.export_legacy(ann, self.cfg, types=["thumb_forceps"])
        self.assertEqual(out["img/a.jpg"], {"handle": [[100, 100], [500, 100]]})   # default: base -> handle
        out = core.export_legacy(ann, self.cfg, types=["thumb_forceps"],
                                 field_maps=core.parse_field_maps(["thumb_forceps:base=handle,tip_a=tip"]))
        self.assertEqual(out["img/a.jpg"]["tip"], [[200, 400], [600, 400], [750, 500]])
        out = core.export_legacy(ann, self.cfg, types=["ring_handled_forceps"], min_visibility=2)
        self.assertEqual(out["img/a.jpg"], {"handle": [[900, 100]], "tip": []})
        with self.assertRaises(core.AnnotationError):
            core.parse_field_maps(["no_colon"])

    def test_heatmap_export(self):
        out = core.export_heatmap(self._thumb_ann(), self.cfg)
        sch = out["schemas"]["thumb_forceps@1"]
        self.assertEqual(sch["keypoints"], ["base", "grip_center", "tip_a", "tip_b"])
        self.assertEqual(sch["skeleton"], [[0, 1], [1, 2], [1, 3]])
        self.assertEqual(sch["flip_pairs"], [[2, 3]])
        self.assertEqual(sch["counting_index"], 0)
        img = out["images"][0]
        self.assertEqual((img["width"], img["height"]), (1000, 800))
        self.assertEqual(img["instances"][2]["keypoints"][0], [None, None, 0])
        self.assertEqual(img["instances"][2]["keypoints"][1], [700, 300, 1])
        self.assertEqual(len({i["instance_uid"] for i in img["instances"]}), 4)
        self.assertEqual(img["instances"][0]["category_path"], ["forceps"])

    def test_coco_export_is_valid(self):
        coco = core.export_coco(self._thumb_ann(), self.cfg)
        self.assertEqual({c["name"] for c in coco["categories"]}, {"thumb_forceps", "ring_handled_forceps"})
        cats = {c["id"]: c for c in coco["categories"]}
        thumb = next(c for c in coco["categories"] if c["name"] == "thumb_forceps")
        self.assertEqual(thumb["skeleton"], [[1, 2], [2, 3], [2, 4]])            # 1-based
        self.assertEqual(len({a["id"] for a in coco["annotations"]}), len(coco["annotations"]))
        img_ids = {i["id"] for i in coco["images"]}
        for a in coco["annotations"]:
            k = len(cats[a["category_id"]]["keypoints"])
            self.assertEqual(len(a["keypoints"]), 3 * k)
            self.assertIn(a["image_id"], img_ids)
            vs = a["keypoints"][2::3]
            self.assertEqual(a["num_keypoints"], sum(v > 0 for v in vs))
            for x, y, v in zip(a["keypoints"][0::3], a["keypoints"][1::3], vs):
                if v == 0:
                    self.assertEqual((x, y), (0, 0))
            x, y, w, h = a["bbox"]
            self.assertTrue(w > 0 and h > 0 and x >= 0 and y >= 0 and x + w <= 1000 and y + h <= 800)
            self.assertEqual(a["bbox_source"], "derived_from_keypoints")
            self.assertEqual(a["iscrowd"], 0)
        hidden = next(a for a in coco["annotations"] if a["instance_id"] == "inst_003")
        self.assertEqual(hidden["keypoints"][:3], [0, 0, 0])
        self.assertIn("NOT manually annotated", coco["info"]["description"])
        json.dumps(coco)  # serialisable

    def _awkward_ann(self):
        ann = self._thumb_ann()
        path, rec = next(iter(ann["images"].items()))
        rec["notes"] = "image note"
        extra = copy.deepcopy(rec["instances"][0])
        extra.update(instance_id="inst_900", notes="instance note", instrument_type="not_a_type")
        empty = copy.deepcopy(rec["instances"][0])
        empty.update(instance_id="inst_901", keypoints={k: {"x": None, "y": None, "visibility": 0}
                                                       for k in empty["keypoints"]})
        rec["instances"] += [extra, empty]
        ann["images"]["zz/unfinished.png"] = {**copy.deepcopy(rec), "status": "in_progress"}
        return ann

    def test_coco_export_converts_back_without_loss(self):
        ann = self._awkward_ann()
        original = copy.deepcopy(ann)
        for options in ({}, {"completed_only": True}, {"types": ["thumb_forceps"]}):
            coco = json.loads(json.dumps(core.export_coco(ann, self.cfg, **options)))
            self.assertEqual(core.import_coco(coco), (original, self.cfg), options)
        self.assertEqual(ann, original)

    def test_coco_export_keeps_untrainable_instances_aside(self):
        coco = core.export_coco(self._awkward_ann(), self.cfg)
        reasons = {i["reason"] for i in coco["native"]["unexported_instances"]}
        self.assertTrue({"unknown_type", "no_located_keypoint"} <= reasons)
        self.assertNotIn("inst_901", {a["instance_id"] for a in coco["annotations"]})

    def test_coco_export_completed_only(self):
        coco = core.export_coco(self._awkward_ann(), self.cfg, completed_only=True)
        self.assertTrue(all(i["annotation_status"] == "complete" for i in coco["images"]))
        self.assertIn("zz/unfinished.png", [u["path"] for u in coco["native"]["unexported_images"]])

    def test_coco_category_ids_never_change(self):
        known = {"gone_type": 1, "thumb_forceps": 7}
        ids = core.coco_category_ids(self.cfg, known)
        self.assertEqual((ids["gone_type"], ids["thumb_forceps"]), (1, 7))
        self.assertEqual(len(set(ids.values())), len(ids))

    def test_import_coco_rejects_foreign_files(self):
        with self.assertRaises(core.AnnotationError):
            core.import_coco({"images": [], "annotations": [], "categories": []})

    def test_run_export_rejects_unknown_format(self):
        with self.assertRaises(core.AnnotationError):
            core.run_export("yolo", {"images": {}}, self.cfg)


class ImageAndDatasetTests(unittest.TestCase):
    def test_image_header_png_and_jpeg_with_orientation(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            write_png(d / "a.png", 7, 5)
            self.assertEqual(core.image_header(d / "a.png"), {"width": 7, "height": 5, "orientation": 1})
            write_jpeg_header(d / "b.jpg", 4000, 3000, orientation=6)
            self.assertEqual(core.image_header(d / "b.jpg"), {"width": 4000, "height": 3000, "orientation": 6})
            write_jpeg_header(d / "c.jpg", 640, 480)
            self.assertEqual(core.image_header(d / "c.jpg"), {"width": 640, "height": 480, "orientation": 1})
            (d / "x.jpg").write_bytes(b"not an image")
            self.assertIsNone(core.image_header(d / "x.jpg"))
            self.assertIsNone(core.image_header(d / "missing.jpg"))

    def test_safe_path(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(core.safe_path(d, "a/b.jpg"), (Path(d) / "a/b.jpg").resolve())
            for bad in ("../x", "a/../../x", "/etc/passwd", "C:/x", ".git/config", "data/.backups/x", "", "a\x00b"):
                with self.assertRaises(core.AnnotationError, msg=bad):
                    core.safe_path(d, bad)

    def test_expected_count_rules(self):
        fn = {"expected_count": {"source": "filename", "pattern": r"^(\d+)_", "default": 10}}
        self.assertEqual(core.derive_expected("p/11_v.jpg", fn, "."), (11, {}, "filename"))
        self.assertEqual(core.derive_expected("p/IMG_1.jpg", fn, "."), (10, {}, "filename_default"))
        self.assertEqual(core.derive_expected("p/x.jpg", {"expected_count": {"source": "fixed", "value": 4}}, "."), (4, {}, "fixed"))
        self.assertEqual(core.derive_expected("p/x.jpg", {}, "."), (None, {}, "none"))
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "ann").mkdir()
            (Path(d) / "ann" / "t1.xml").write_text(
                "<annotation><object><name>kelly</name></object><object><name>adson</name></object>"
                "<object><name>adson</name></object><object><name>tray</name></object></annotation>")
            rule = {"expected_count": {"source": "xml", "dir": "ann", "category_map": {"kelly": "forceps", "adson": "forceps"},
                                       "ignore_names": ["tray"]}}
            self.assertEqual(core.derive_expected("img/t1.jpg", rule, d), (3, {"forceps": 3}, "xml"))
            self.assertEqual(core.derive_expected("img/t2.jpg", rule, d), (None, {}, "xml_missing"))
            (Path(d) / "ann" / "t3.xml").write_text("<annotation><object>")
            self.assertEqual(core.derive_expected("img/t3.jpg", rule, d)[2], "xml_invalid")

    def test_dataset_images_globs_list_and_exclusions(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "imgs" / ".hidden").mkdir(parents=True)
            for n in ("a.jpg", "b.JPG", "c.txt", ".hidden/d.jpg"):
                (d / "imgs" / n).write_bytes(b"")
            ds = {"images": {"globs": ["imgs/**/*"], "list": ["other/z.jpg"], "exclude": ["imgs/b*"]}}
            self.assertEqual(core.dataset_images(ds, d), ["imgs/a.jpg", "other/z.jpg"])
            with self.assertRaises(core.AnnotationError):
                core.dataset_images({"images": {"globs": ["../*.jpg"]}}, d)


if __name__ == "__main__":
    unittest.main()


class AnnotationCountTests(unittest.TestCase):
    def setUp(self):
        self.cfg = core.default_instrument_config()

    def test_counts_by_type_and_category_on_complete_image(self):
        rec = record([inst("inst_001", kps=thumb_full()), inst("inst_002", kps=thumb_full(300)),
                      inst("inst_003", "ring_handled_forceps", "ring_handled_forceps")], status="complete")
        self.assertTrue(core.apply_annotation_counts(rec, self.cfg))
        self.assertEqual((rec["expected_count"], rec["expected_count_source"]), (3, "annotations"))
        self.assertEqual(rec["expected_count_by_type"], {"thumb_forceps": 2, "ring_handled_forceps": 1})
        self.assertEqual(rec["expected_count_by_category"], {"forceps": 3})
        self.assertFalse(core.apply_annotation_counts(rec, self.cfg))           # unchanged the second time
        self.assertNotIn("count_mismatch", codes(core.validate_image_record("x/a.png", rec, self.cfg)))

    def test_incomplete_image_gets_no_counts_and_reopening_clears_them(self):
        rec = record([inst("inst_001", kps=thumb_full())])
        self.assertFalse(core.apply_annotation_counts(rec, self.cfg))
        self.assertIsNone(rec.get("expected_count"))
        rec["status"] = "complete"
        core.apply_annotation_counts(rec, self.cfg)
        self.assertEqual(rec["expected_count"], 1)
        rec["status"] = "in_progress"
        self.assertTrue(core.apply_annotation_counts(rec, self.cfg))
        self.assertEqual((rec["expected_count"], rec["expected_count_source"], rec["expected_count_by_type"],
                          rec["expected_count_by_category"]), (None, None, {}, {}))

    def test_manual_counts_are_left_alone(self):
        rec = record([inst("inst_001", kps=thumb_full())], status="complete", expected_count=4,
                     expected_count_source="manual", expected_count_by_type={"thumb_forceps": 4})
        self.assertFalse(core.apply_annotation_counts(rec, self.cfg))
        self.assertEqual((rec["expected_count"], rec["expected_count_by_type"]), (4, {"thumb_forceps": 4}))
