"""HTTP tests for instrument_annotator/server.py against a throw-away project folder."""
import json
import shutil
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from instrument_annotator import core
from instrument_annotator.server import make_server
from tests.test_annotation_core import kp, thumb_full, write_png

REPO = Path(__file__).resolve().parents[1]


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "data/labels").mkdir(parents=True)
        (self.tmp / "data/photos/b").mkdir(parents=True)
        (self.tmp / ".git").mkdir()
        (self.tmp / ".git/config").write_text("secret")
        write_png(self.tmp / "data/photos/b/3_a.png", 40, 30)
        write_png(self.tmp / "data/photos/b/x.png", 20, 10)
        self.legacy = {"data/photos/b/3_a.png": {"tip": [[1, 2], [3, 4]], "handle": [[5, 6], [7, 8]]}}
        (self.tmp / "data/labels/points.json").write_text(json.dumps(self.legacy))
        core.atomic_write_json(self.tmp / "data/labels/datasets.json", {"datasets": [
            {"id": "t", "name": "Test", "annotations": "data/labels/instances.json", "legacy_labels": "data/labels/points.json",
             "images": {"globs": ["data/photos/b/*.png"]}, "expected_count": {"source": "filename", "pattern": r"^(\d+)_"},
             "default_instrument_type": "thumb_forceps"}]})
        self.srv, self.store = make_server(0, self.tmp, "data/labels/datasets.json", "data/labels/instruments.json",
                                           "data/labels/.backups", max_bytes=200_000, quiet=True)
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def req(self, method, path, body=None, headers=None, raw=None):
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        r = urllib.request.Request(self.base + path, data=data, method=method,
                                   headers={"Content-Type": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(r) as resp:
                txt = resp.read()
                return resp.status, (json.loads(txt) if txt and "json" in resp.headers.get("Content-Type", "") else txt)
        except urllib.error.HTTPError as e:
            txt = e.read()
            try:
                return e.code, json.loads(txt)
            except ValueError:
                return e.code, txt

    def save(self, path, rec, base_rev):
        return self.req("POST", "/api/images/save", {"dataset": "t", "path": path, "base_rev": base_rev, "record": rec})

    def test_state_bootstraps_config_and_migrates_legacy_in_memory(self):
        code, st = self.req("GET", "/api/state")
        self.assertEqual(code, 200)
        self.assertTrue((self.tmp / "data/labels/instruments.json").exists())     # created from the templates
        self.assertFalse((self.tmp / "data/labels/instances.json").exists())     # nothing written yet
        self.assertEqual(st["dataset"]["id"], "t")
        self.assertEqual([i["path"] for i in st["images"]], ["data/photos/b/3_a.png", "data/photos/b/x.png"])
        a = st["images"][0]
        self.assertEqual((a["derived_expected"], a["header"]["width"], a["header"]["height"]), (3, 40, 30))
        rec = st["annotations"]["images"]["data/photos/b/3_a.png"]
        self.assertEqual((rec["instances"], rec["legacy_points"]), ([], self.legacy["data/photos/b/3_a.png"]))

    def test_save_load_revisions_and_conflicts(self):
        _, st = self.req("GET", "/api/state")
        path = "data/photos/b/x.png"
        rec = core.new_image_record(path)
        rec["instances"] = [{"instance_id": "inst_001", "instrument_type": "thumb_forceps", "subtype": None,
                             "keypoint_schema": "thumb_forceps", "schema_version": 1, "status": "complete",
                             "keypoints": {"base": kp(1, 1), "grip_center": kp(5, 5), "tip_a": kp(30, 9, 1),
                                           "tip_b": {"x": None, "y": None, "visibility": 0}}}]
        code, out = self.save(path, rec, 0)
        self.assertEqual(code, 200, out)
        self.assertEqual(out["rev"], 1)
        self.assertIn("missing_required_keypoint", [i["code"] for i in out["issues"]])  # tip_b unlabelled
        disk = core.load_json(self.tmp / "data/labels/instances.json")
        saved = disk["images"][path]
        self.assertEqual((saved["rev"], saved["width"], saved["height"]), (1, 20, 10))  # dims filled by server
        self.assertEqual(saved["instances"][0]["keypoints"]["tip_b"], {"x": None, "y": None, "visibility": 0})
        self.assertEqual(disk["schema_version"], "2.0")
        # the legacy image got migrated into the file too (in-memory migration persisted on first save)
        self.assertIn("legacy_points", disk["images"]["data/photos/b/3_a.png"])
        # stale base revision -> 409 with the server copy, nothing overwritten
        rec2 = json.loads(json.dumps(rec))
        rec2["instances"] = []
        code, out = self.save(path, rec2, 0)
        self.assertEqual(code, 409)
        self.assertEqual(out["server_rev"], 1)
        self.assertEqual(len(out["server_record"]["instances"]), 1)
        self.assertEqual(len(core.load_json(self.tmp / "data/labels/instances.json")["images"][path]["instances"]), 1)
        code, out = self.save(path, rec2, 1)
        self.assertEqual((code, out["rev"]), (200, 2))
        _, st = self.req("GET", "/api/state")
        self.assertEqual(st["annotations"]["images"][path]["instances"], [])
        self.assertEqual(st["annotations"]["images"][path]["rev"], 2)
        self.assertTrue(list((self.tmp / "data/labels/.backups").glob("instances.*.json")))
        # the legacy points file is never touched
        self.assertEqual(json.loads((self.tmp / "data/labels/points.json").read_text()), self.legacy)

    def test_counts_from_annotations(self):
        dcfg = core.load_json(self.tmp / "data/labels/datasets.json")
        dcfg["datasets"][0]["counts_from_annotations"] = True
        core.atomic_write_json(self.tmp / "data/labels/datasets.json", dcfg)
        path = "data/photos/b/x.png"
        rec = core.new_image_record(path)
        rec["instances"] = [{"instance_id": f"inst_00{i}", "instrument_type": "thumb_forceps", "subtype": None,
                             "keypoint_schema": "thumb_forceps", "schema_version": 1, "status": "complete",
                             "keypoints": thumb_full(i)} for i in (1, 2)]
        code, out = self.save(path, rec, 0)                       # in progress: no counts yet
        self.assertEqual((code, out["counts"]["expected_count"]), (200, None))
        rec["status"] = "complete"
        code, out = self.save(path, rec, 1)
        want = {"expected_count": 2, "expected_count_source": "annotations",
                "expected_count_by_category": {"forceps": 2}, "expected_count_by_type": {"thumb_forceps": 2}}
        self.assertEqual((code, out["counts"]), (200, want))
        saved = core.load_json(self.tmp / "data/labels/instances.json")["images"][path]
        self.assertEqual({k: saved[k] for k in want}, want)
        rec["status"] = "in_progress"                            # reopened: the automatic counts go away
        code, out = self.save(path, rec, 2)
        self.assertEqual((out["counts"]["expected_count"], out["counts"]["expected_count_by_type"]), (None, {}))

    def test_input_validation(self):
        self.req("GET", "/api/state")
        self.assertEqual(self.save("../etc/passwd", {"instances": []}, 0)[0], 422)
        self.assertEqual(self.save("data/photos/b/nope.png", {"instances": []}, 0)[0], 422)  # not in dataset
        self.assertEqual(self.save("data/photos/b/x.png", {"instances": "x"}, 0)[0], 422)
        self.assertEqual(self.save("data/photos/b/x.png", {"instances": [{"keypoints": {"a": {"x": "1"}}}]}, 0)[0], 422)
        self.assertEqual(self.req("POST", "/api/images/save", raw=b"{not json")[0], 400)
        self.assertEqual(self.req("POST", "/api/images/save", raw=b"x" * 300_000)[0], 413)
        self.assertEqual(self.req("POST", "/api/images/save", {"dataset": "t", "path": "data/photos/b/x.png", "record": {}},
                                  headers={"Origin": "http://evil.example"})[0], 403)
        self.assertEqual(self.req("GET", "/api/state?dataset=nope")[0], 422)
        self.assertEqual(self.req("GET", "/api/nope")[0], 404)
        # files: only images, only inside the project folder, no hidden paths
        for bad in ("/.git/config", "/files/.git/config", "/files/%2egit/config", "/files/../secret.png",
                    "/files/..%2fsecret.png", "/files/data/labels/datasets.json", "/files/data/labels/.backups/",
                    "/files/C:/Windows/win.ini", "/data/photos/b/x.png"):
            self.assertEqual(self.req("GET", bad)[0], 404, bad)
        code, page = self.req("GET", "/")
        self.assertEqual(code, 200)
        self.assertIn(b"Surgical Instrument Annotator", page)
        self.assertEqual(self.req("GET", "/view.js")[0], 200)
        code, body = self.req("GET", "/files/data/photos/b/x.png")
        self.assertEqual(code, 200)
        self.assertTrue(body.startswith(b"\x89PNG"))

    def test_instrument_config_update_versioning_and_conflict(self):
        _, cfg = self.req("GET", "/api/instruments")
        new = json.loads(json.dumps(cfg))
        thumb = next(s for s in new["keypoint_schemas"] if s["id"] == "thumb_forceps")
        thumb["keypoints"][2]["required"] = False
        code, out = self.req("PUT", "/api/instruments", {"base_revision": cfg["revision"], "config": new})
        self.assertEqual(code, 200, out)
        self.assertEqual(out["report"]["bumped"][0], {"schema": "thumb_forceps", "from": 1, "to": 2,
                                                      "instances_on_old_version": 0, "dropped_keypoints": [],
                                                      "renamed_keypoints": {}})
        self.assertEqual(out["config"]["revision"], cfg["revision"] + 1)
        # second writer with the old base revision is refused
        code, out2 = self.req("PUT", "/api/instruments", {"base_revision": cfg["revision"], "config": new})
        self.assertEqual(code, 409)
        # invalid config -> 422 with issues, file unchanged
        bad = json.loads(json.dumps(out["config"]))
        bad["instrument_types"][0]["keypoint_schema"] = "ghost"
        code, out3 = self.req("PUT", "/api/instruments", {"base_revision": out["config"]["revision"], "config": bad})
        self.assertEqual(code, 422)
        self.assertIn("invalid_schema_reference", [i["code"] for i in out3["issues"]])
        self.assertEqual(core.load_json(self.tmp / "data/labels/instruments.json")["revision"], out["config"]["revision"])

    def test_schema_migration_endpoint(self):
        _, st = self.req("GET", "/api/state")
        path = "data/photos/b/x.png"
        rec = core.new_image_record(path)
        rec["instances"] = [{"instance_id": "inst_001", "instrument_type": "thumb_forceps", "keypoint_schema": "thumb_forceps",
                             "schema_version": 1, "status": "complete", "keypoints": thumb_full(-95)}]
        rec["instances"][0]["keypoints"] = {k: kp(min(v["x"], 19), min(v["y"], 9)) for k, v in rec["instances"][0]["keypoints"].items()}
        self.assertEqual(self.save(path, rec, 0)[0], 200)
        cfg = st["instruments"]
        new = json.loads(json.dumps(cfg))
        thumb = next(s for s in new["keypoint_schemas"] if s["id"] == "thumb_forceps")
        thumb["keypoints"] = [k for k in thumb["keypoints"] if k["id"] != "grip_center"]
        thumb["skeleton"] = [["base", "tip_a"], ["base", "tip_b"]]
        code, out = self.req("PUT", "/api/instruments", {"base_revision": cfg["revision"], "config": new})
        self.assertEqual((code, out["report"]["bumped"][0]["instances_on_old_version"]), (200, 1))
        code, dry = self.req("POST", "/api/migrate-schema", {"dataset": "t", "schema_id": "thumb_forceps", "dry_run": True})
        self.assertEqual((dry["migrated"], dry["applied"], len(dry["dropped"])), (1, False, 1))
        code, rep = self.req("POST", "/api/migrate-schema", {"dataset": "t", "schema_id": "thumb_forceps", "dry_run": False,
                                                             "allow_drop": True})
        self.assertTrue(rep["applied"])
        inst = core.load_json(self.tmp / "data/labels/instances.json")["images"][path]["instances"][0]
        self.assertEqual((inst["schema_version"], set(inst["keypoints"])), (2, {"base", "tip_a", "tip_b"}))

    def test_exports_and_validate(self):
        self.req("GET", "/api/state")
        code, leg = self.req("GET", "/api/export?dataset=t&format=legacy")
        self.assertEqual(code, 200)
        self.assertEqual(leg["data/photos/b/3_a.png"], self.legacy["data/photos/b/3_a.png"])
        for fmt in ("native", "counting", "heatmap", "coco"):
            code, out = self.req("GET", f"/api/export?dataset=t&format={fmt}&types=thumb_forceps")
            self.assertEqual(code, 200, (fmt, out))
        self.assertEqual(self.req("GET", "/api/export?dataset=t&format=yolo")[0], 422)
        code, v = self.req("POST", "/api/validate", {"dataset": "t"})
        self.assertEqual(code, 200)
        self.assertIn("legacy_unassociated_points", [i["code"] for i in v["issues"]])


if __name__ == "__main__":
    unittest.main()
