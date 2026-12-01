"""Instrument definition files (add-instrument) and per-image manifests (exact counts per type)."""
import csv
import json
import tempfile
import unittest
from pathlib import Path

from instrument_annotator import core
from tests.test_annotation_core import codes, kp, record

REPO = Path(__file__).resolve().parents[1]
SCISSORS = REPO / "config/instrument_types/mayo_scissors.json"


def scissor_inst(iid, dx=0):
    return {"instance_id": iid, "instrument_type": "mayo_scissors", "keypoint_schema": "mayo_scissors",
            "schema_version": 1, "status": "complete",
            "keypoints": {"pivot": kp(500 + dx, 400), "ring_1": kp(300 + dx, 380), "ring_2": kp(300 + dx, 420),
                          "tip_1": kp(700 + dx, 395), "tip_2": kp(700 + dx, 405)}}


class DefinitionTests(unittest.TestCase):
    def setUp(self):
        self.cfg = core.default_instrument_config()

    def test_add_definition_file(self):
        d = core.load_json(SCISSORS)
        cfg, rep = core.add_instrument_definitions(self.cfg, [d])
        self.assertEqual(rep["added"], ["mayo_scissors"])
        idx = core.index_config(cfg)
        t, s = idx["types"]["mayo_scissors"], idx["schemas"]["mayo_scissors"]
        self.assertEqual((t["category"], t["keypoint_schema"]), ("scissors", "mayo_scissors"))
        self.assertEqual(core.keypoint_ids(s), ["pivot", "ring_1", "ring_2", "tip_1", "tip_2"])
        self.assertEqual(s["counting_keypoint"], "pivot")
        self.assertEqual(s["symmetric_pairs"], [["ring_1", "ring_2"], ["tip_1", "tip_2"]])
        self.assertEqual([x["id"] for x in t["subtypes"]], ["straight", "curved"])
        self.assertFalse([i for i in core.validate_instrument_config(cfg) if i["level"] == "error"])
        with self.assertRaises(core.AnnotationError):                       # already exists
            core.add_instrument_definitions(cfg, [d])
        d2 = dict(d, name="Mayo scissors (curved)")
        cfg2, rep2 = core.add_instrument_definitions(cfg, [d2], replace=True)
        self.assertEqual((rep2["replaced"], rep2["bumped"]), (["mayo_scissors"], []))   # cosmetic: no new version

    def test_minimal_definition_gets_defaults_and_new_category(self):
        cfg, _ = core.add_instrument_definitions(self.cfg, [{"id": "probe", "category": "dental_probes",
                                                             "keypoints": ["handle_end", "tip"]}])
        idx = core.index_config(cfg)
        s = idx["schemas"]["probe"]
        self.assertEqual([k["shortcut"] for k in s["keypoints"]], ["1", "2"])
        self.assertTrue(all(core.COLOR_RE.match(k["color"]) for k in s["keypoints"]))
        self.assertEqual(s["counting_keypoint"], "handle_end")
        self.assertEqual(idx["categories"]["dental_probes"]["name"], "Dental probes")

    def test_reuse_existing_schema(self):
        cfg, rep = core.add_instrument_definitions(self.cfg, [{"id": "kelly_clamp", "name": "Kelly clamp",
                                                               "keypoint_schema": "ring_forceps"}])
        self.assertEqual(core.index_config(cfg)["types"]["kelly_clamp"]["keypoint_schema"], "ring_forceps")
        with self.assertRaises(core.AnnotationError):
            core.add_instrument_definitions(self.cfg, [{"id": "x", "keypoint_schema": "nope"}])

    def test_invalid_definitions_rejected(self):
        for bad in ({"id": "x", "keypoints": ["a", "a"]},                    # duplicate keypoint
                    {"id": "x", "keypoints": ["a", "b"], "skeleton": [["a", "zz"]]},
                    {"id": "x", "keypoints": [{"id": "a", "shortcut": "n"}]},  # reserved key
                    {"id": "Bad Id", "keypoints": ["a"]}, {"name": "no id"}):
            with self.assertRaises(core.AnnotationError, msg=repr(bad)):
                core.add_instrument_definitions(self.cfg, [bad])

    def test_definition_round_trip(self):
        cfg, _ = core.add_instrument_definitions(self.cfg, [core.load_json(SCISSORS)])
        d = core.type_to_definition(cfg, "mayo_scissors")
        cfg2, rep = core.add_instrument_definitions(cfg, [d], replace=True)
        self.assertEqual(rep["bumped"], [])
        self.assertEqual(core.index_config(cfg2)["schemas"]["mayo_scissors"]["keypoints"],
                         core.index_config(cfg)["schemas"]["mayo_scissors"]["keypoints"])

    def test_repo_definition_files_are_valid(self):
        for f in sorted((REPO / "config/instrument_types").glob("*.json")):
            d = core.load_json(f)
            core.definition_parts(d, self.cfg)          # raises on a broken file


class ManifestTests(unittest.TestCase):
    def setUp(self):
        self.cfg, _ = core.add_instrument_definitions(core.default_instrument_config(), [core.load_json(SCISSORS)])
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "imgs").mkdir()
        with open(self.tmp / "imgs/manifest.csv", "w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerows([["image", "thumb_forceps", "mayo_scissors", "arrangement", "viewpoint", "notes"],
                                     ["a.png", "2", "1", "packed", "overhead", "x"],
                                     ["sub/b.png", "0", "", "", "", ""],
                                     ["c.png", "1", "1", "", "", ""]])
        self.ds = {"id": "t", "annotations": "ann.json", "manifest": "imgs/manifest.csv", "images": {}}

    def test_csv_manifest(self):
        m = core.load_manifest(self.tmp / "imgs/manifest.csv")
        self.assertEqual(m["a.png"], {"counts": {"thumb_forceps": 2, "mayo_scissors": 1}, "arrangement": "packed",
                                      "viewpoint": "overhead", "notes": "x"})
        self.assertEqual(m["sub/b.png"]["counts"], {"thumb_forceps": 0})   # empty cell = not specified
        self.assertEqual(core.derive_expected("imgs/a.png", self.ds, self.tmp), (3, {}, "manifest"))
        self.assertEqual(core.derive_expected("imgs/zzz.png", self.ds, self.tmp), (None, {}, "manifest_missing"))
        self.assertEqual(core.expected_by_type("imgs/a.png", self.ds, self.tmp), {"thumb_forceps": 2, "mayo_scissors": 1})
        rec = core.new_image_record("imgs/a.png", self.ds, self.tmp)
        self.assertEqual((rec["arrangement"], rec["viewpoint"]), ("packed", "overhead"))
        self.assertEqual(core.dataset_images(self.ds, self.tmp), ["imgs/a.png", "imgs/c.png", "imgs/sub/b.png"])

    def test_json_manifest_and_bad_cells(self):
        (self.tmp / "m.json").write_text(json.dumps({"images": {"a.png": {"counts": {"thumb_forceps": 1}, "total": 3}}}))
        ds = dict(self.ds, manifest="m.json")
        self.assertEqual(core.derive_expected("a.png", ds, self.tmp), (3, {}, "manifest"))
        (self.tmp / "bad.csv").write_text("image,thumb_forceps\na.png,two\n")
        with self.assertRaises(core.AnnotationError):
            core.load_manifest(self.tmp / "bad.csv")
        (self.tmp / "nohead.csv").write_text("a.png,1\n")
        with self.assertRaises(core.AnnotationError):
            core.load_manifest(self.tmp / "nohead.csv")

    def test_per_type_validation(self):
        by_type = core.expected_by_type("imgs/a.png", self.ds, self.tmp)
        thumb = {"instance_id": "i1", "instrument_type": "thumb_forceps", "keypoint_schema": "thumb_forceps",
                 "schema_version": 1, "status": "complete",
                 "keypoints": {"base": kp(10, 10), "grip_center": kp(50, 50), "tip_a": kp(90, 90), "tip_b": kp(95, 99)}}
        thumb2 = dict(thumb, instance_id="i2", keypoints={k: kp(v["x"] + 300, v["y"]) for k, v in thumb["keypoints"].items()})
        ok = record([thumb, thumb2, scissor_inst("i3")])
        issues = core.validate_image_record("imgs/a.png", ok, self.cfg, 3, derived_by_type=by_type)
        self.assertNotIn("type_count_mismatch", codes(issues))
        self.assertNotIn("count_mismatch", codes(issues))
        wrong = record([thumb, scissor_inst("i3"), scissor_inst("i4", 300)])   # total 3 is right, types are not
        issues = core.validate_image_record("imgs/a.png", wrong, self.cfg, 3, derived_by_type=by_type)
        msgs = [i["message"] for i in issues if i["code"] == "type_count_mismatch"]
        self.assertEqual(len(msgs), 2)
        self.assertNotIn("count_mismatch", codes(issues))
        issues = core.validate_image_record("imgs/a.png", ok, self.cfg, 3, derived_by_type={"ghost": 1})
        self.assertIn("unknown_expected_type", codes(issues))
        # a manual override on the record wins over the manifest
        issues = core.validate_image_record("imgs/a.png", record([thumb], expected_count_by_type={"thumb_forceps": 1}),
                                            self.cfg, None, derived_by_type=by_type)
        self.assertNotIn("type_count_mismatch", codes(issues))

    def test_manifest_template_rows(self):
        rows = core.manifest_template_rows(["imgs/a.png", "imgs/sub/b.png"], ["thumb_forceps", "mayo_scissors"], "imgs")
        self.assertEqual(rows[0], ["image", "thumb_forceps", "mayo_scissors", "arrangement", "viewpoint", "notes"])
        self.assertEqual([r[0] for r in rows[1:]], ["a.png", "sub/b.png"])


@unittest.skipUnless((REPO / "data/images/sample_trays/manifest.csv").exists(), "sample dataset not generated")
class SampleDatasetTests(unittest.TestCase):
    def test_reference_annotations_match_manifest(self):
        cfg = core.load_json(REPO / "config/instruments.json")
        ds = next(d for d in core.load_json(REPO / "config/datasets.json")["datasets"] if d["id"] == "sample_trays")
        ref = core.load_json(REPO / "data/images/sample_trays/reference_annotations.json")
        res = core.validate_annotations(ref, cfg, ds, REPO, core.dataset_images(ds, REPO))
        bad = [i for i in res["issues"] if i["level"] == "error" or i["code"].endswith("count_mismatch")]
        self.assertEqual(bad, [])
        self.assertEqual(res["summary"]["images"], 5)
        for path, rec in ref["images"].items():
            got = {}
            for i in rec["instances"]:
                got[i["instrument_type"]] = got.get(i["instrument_type"], 0) + 1
            exp = {k: v for k, v in core.expected_by_type(path, ds, REPO).items() if v}
            self.assertEqual(got, exp, path)
            hdr = core.image_header(REPO / path)
            self.assertEqual((hdr["width"], hdr["height"]), (rec["width"], rec["height"]))


if __name__ == "__main__":
    unittest.main()
