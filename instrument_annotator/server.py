"""Local server for the Surgical Instrument Annotator. Python standard library only.

    python -m instrument_annotator.server                 # from the "annotation tool" folder
    -> open http://localhost:8780/

Serves on 127.0.0.1 ONLY (from another machine: ssh -L 8780:127.0.0.1:8780 you@host). The UI comes from
instrument_annotator/static/, images from the project folder (--root) under /files/<path>, plus a JSON API.
The server's files are the source of truth; browsers only keep recovery copies.

API (JSON):
  GET  /api/state?dataset=ID              config + dataset image list + annotations
  POST /api/images/save                   {dataset, path, base_rev, record} -> {rev, issues} | 409 conflict
  GET  /api/instruments                   instrument configuration
  PUT  /api/instruments                   {base_revision, config, renames?} -> {config, report} | 409 | 422
  POST /api/validate                      {dataset, path?} -> {issues, summary}
  GET  /api/export?dataset=ID&format=...  native | legacy | counting | heatmap | coco
  POST /api/migrate-schema                {dataset, schema_id, dry_run, allow_drop}
"""
import argparse
import json
import mimetypes
import os
import shutil
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from instrument_annotator import core

PACKAGE = Path(__file__).resolve().parent
STATIC = PACKAGE / "static"
PROJECT = PACKAGE.parent                   # the "annotation tool" folder
MAX_BYTES = 5_000_000
IMAGE_TYPES = {".jpg", ".jpeg", ".png", ".bmp", ".gif", ".webp", ".tif", ".tiff"}


class Store:
    """All file access, serialized by one lock. Files are re-read when their mtime changes."""

    def __init__(self, root, datasets_path, instruments_path, backup_dir=None, backup_interval=300, backup_keep=100):
        self.root = Path(root).resolve()
        self.datasets_path = Path(datasets_path)
        self.instruments_path = Path(instruments_path)
        self.backup_dir = Path(backup_dir) if backup_dir else None
        self.backup_interval, self.backup_keep = backup_interval, backup_keep
        self.lock = threading.RLock()
        self._cache, self._last_backup, self._dims = {}, {}, {}
        if not self.instruments_path.exists():
            core.atomic_write_json(self.instruments_path, core.default_instrument_config())
        if not self.datasets_path.exists():
            core.atomic_write_json(self.datasets_path, core.default_datasets_config())

    # ------------------------------------------------------------------ generic
    def _read(self, path):
        path = Path(path)
        try:
            m = path.stat().st_mtime_ns
        except FileNotFoundError:
            return None
        c = self._cache.get(path)
        if c and c[0] == m:
            return c[1]
        data = core.load_json(path)
        self._cache[path] = (m, data)
        return data

    def _write(self, path, data):
        path = Path(path)
        self._backup(path)
        core.atomic_write_json(path, data)
        self._cache.pop(path, None)

    def _backup(self, path, force=False):
        if not self.backup_dir or not Path(path).exists():
            return
        now = time.time()
        if not force and now - self._last_backup.get(path, 0) < self.backup_interval:
            return
        self._last_backup[path] = now
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        path = Path(path)
        shutil.copy2(path, self.backup_dir / f"{path.stem}.{time.strftime('%Y%m%d-%H%M%S')}{path.suffix}")
        for p in sorted(self.backup_dir.glob(f"{path.stem}.*{path.suffix}"))[:-self.backup_keep]:
            p.unlink(missing_ok=True)

    # ------------------------------------------------------------------ config
    def instruments(self):
        return self._read(self.instruments_path)

    def datasets(self):
        d = self._read(self.datasets_path) or core.default_datasets_config()
        errs = [i for i in core.validate_datasets_config(d) if i["level"] == "error"]
        if errs:
            raise core.AnnotationError("invalid datasets config", errs)
        return d

    def dataset(self, ds_id):
        ds = self.datasets()["datasets"]
        if not ds:
            raise core.AnnotationError(f"no datasets configured in {self.datasets_path}")
        if ds_id is None:
            return ds[0]
        for d in ds:
            if d["id"] == ds_id:
                return d
        raise core.AnnotationError(f"unknown dataset '{ds_id}'")

    def annotations_path(self, ds):
        return core.safe_path(self.root, ds["annotations"])

    def annotations(self, ds):
        """Native annotations of a dataset. If the file does not exist yet but the dataset names a legacy points
        file, the legacy points are migrated in memory (nothing is written until the first save)."""
        ann = self._read(self.annotations_path(ds))
        if ann is not None:
            if core.is_legacy_format(ann):
                raise core.AnnotationError(f"{ds['annotations']} is in the legacy format; run "
                                           "`python -m instrument_annotator.cli migrate` first")
            return ann
        leg = ds.get("legacy_labels")
        if leg:
            lp = core.safe_path(self.root, leg)
            if lp.exists():
                return core.migrate_legacy(core.load_json(lp), ds, self.root, leg)
        return core.new_annotation_file(ds)

    def all_annotations(self):
        out = []
        for d in self.datasets()["datasets"]:
            try:
                out.append(self.annotations(d))
            except (core.AnnotationError, OSError, ValueError):
                pass
        return out

    def image_dims(self, rel):
        try:
            full = core.safe_path(self.root, rel)
            m = full.stat().st_mtime_ns
        except (core.AnnotationError, OSError):
            return None
        c = self._dims.get(rel)
        if c and c[0] == m:
            return c[1]
        h = core.image_header(full)
        self._dims[rel] = (m, h)
        return h

    # ------------------------------------------------------------------ operations
    def state(self, ds_id):
        with self.lock:
            ds = self.dataset(ds_id)
            ann = self.annotations(ds)
            images = []
            for p in sorted(set(core.dataset_images(ds, self.root)) | set(ann["images"])):
                exp, by_cat, src = core.derive_expected(p, ds, self.root)
                dims = self.image_dims(p)
                images.append({"path": p, "exists": dims is not None or (self.root / p).exists(),
                               "derived_expected": exp, "derived_expected_by_category": by_cat,
                               "derived_expected_source": src, "header": dims,
                               "derived_expected_by_type": core.expected_by_type(p, ds, self.root),
                               "defaults": core.apply_metadata_rules({}, p, ds, self.root)})
            return {"instruments": self.instruments(),
                    "datasets": [{"id": d["id"], "name": d.get("name", d["id"])} for d in self.datasets()["datasets"]],
                    "dataset": ds, "annotations": ann, "images": images, "project_root": str(self.root),
                    "constants": {"visibility": core.VISIBILITY, "instance_status": core.INSTANCE_STATUS,
                                  "image_status": core.IMAGE_STATUS, "review_status": core.REVIEW_STATUS,
                                  "arrangements": core.ARRANGEMENTS, "viewpoints": core.VIEWPOINTS,
                                  "unknown_subtype": core.UNKNOWN_SUBTYPE,
                                  "reserved_shortcuts": sorted(core.RESERVED_SHORTCUTS),
                                  "schema_version": core.ANNOTATION_SCHEMA_VERSION}}

    def save_image(self, ds_id, path, base_rev, record):
        with self.lock:
            ds = self.dataset(ds_id)
            core.safe_path(self.root, path)
            if path not in core.dataset_images(ds, self.root) and path not in self.annotations(ds)["images"]:
                raise core.AnnotationError(f"{path} is not part of dataset '{ds['id']}'")
            core.check_record_structure(record)
            ann = json.loads(json.dumps(self.annotations(ds)))  # private copy
            cur = ann["images"].get(path)
            cur_rev = int(cur.get("rev", 0)) if cur else 0
            if base_rev != cur_rev:
                return 409, {"error": "conflict", "message": f"{path} was changed elsewhere (server rev {cur_rev}, "
                             f"yours was based on {base_rev})", "server_record": cur, "server_rev": cur_rev}
            rec = dict(record)
            rec["rev"] = cur_rev + 1
            rec["updated_at"] = core.now_iso()
            rec.setdefault("created_at", (cur or {}).get("created_at") or core.now_iso())
            dims = self.image_dims(path)
            if dims and not rec.get("width"):
                rec["width"], rec["height"] = dims["width"], dims["height"]
            if ds.get("counts_from_annotations"):
                core.apply_annotation_counts(rec, self.instruments())
            ann["images"][path] = rec
            ann["revision"] = int(ann.get("revision", 0)) + 1
            ann["updated_at"] = rec["updated_at"]
            ann.setdefault("format", core.ANNOTATION_FORMAT)
            ann["schema_version"] = core.ANNOTATION_SCHEMA_VERSION
            self._write(self.annotations_path(ds), ann)
            exp, by_cat, _ = core.derive_expected(path, ds, self.root)
            return 200, {"rev": rec["rev"], "updated_at": rec["updated_at"], "file_revision": ann["revision"],
                         "counts": {k: rec.get(k) for k in core.COUNT_FIELDS},
                         "issues": core.validate_image_record(path, rec, self.instruments(), exp, by_cat,
                                                              derived_by_type=core.expected_by_type(path, ds, self.root))}

    def put_instruments(self, base_revision, cfg, renames=None):
        with self.lock:
            old = self.instruments()
            if base_revision != old.get("revision"):
                return 409, {"error": "conflict", "message": "the instrument configuration was changed elsewhere; "
                             "reload it and re-apply your edits", "config": old}
            new, report = core.apply_config_update(old, cfg, self.all_annotations(), renames)
            self._backup(self.instruments_path, force=True)
            core.atomic_write_json(self.instruments_path, new)
            self._cache.pop(self.instruments_path, None)
            return 200, {"config": new, "report": report}

    def validate(self, ds_id, path=None):
        with self.lock:
            ds = self.dataset(ds_id)
            ann = self.annotations(ds)
            if path:
                rec = ann["images"].get(path)
                if rec is None:
                    return {"issues": [], "summary": {}}
                exp, by_cat, _ = core.derive_expected(path, ds, self.root)
                return {"issues": core.validate_image_record(path, rec, self.instruments(), exp, by_cat,
                                                             derived_by_type=core.expected_by_type(path, ds, self.root))}
            return core.validate_annotations(ann, self.instruments(), ds, self.root, core.dataset_images(ds, self.root))

    def export(self, ds_id, fmt, **kw):
        with self.lock:
            ds = self.dataset(ds_id)
            return core.run_export(fmt, self.annotations(ds), self.instruments(), ds, self.root, **kw)

    def migrate_schema(self, ds_id, schema_id, dry_run=True, allow_drop=False):
        with self.lock:
            ds = self.dataset(ds_id)
            ann = json.loads(json.dumps(self.annotations(ds)))
            report = core.migrate_schema_instances(ann, self.instruments(), schema_id, allow_drop, dry_run)
            if report["applied"] and report["migrated"]:
                ann["revision"] = int(ann.get("revision", 0)) + 1
                self._backup(self.annotations_path(ds), force=True)
                self._write(self.annotations_path(ds), ann)
            return report


class _HTTPError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


class Handler(BaseHTTPRequestHandler):
    store: Store = None
    max_bytes = MAX_BYTES
    quiet = False

    # ------------------------------------------------------------------ helpers
    def _send(self, code, body, ctype, download=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        if download:
            self.send_header("Content-Disposition", f'attachment; filename="{download}"')
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, code, obj, download=None):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8", download)

    def _body(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise _HTTPError(400, "invalid Content-Length")
        if not 0 < n <= self.max_bytes:
            self.close_connection = True
            left = n if 0 < n <= 20 * self.max_bytes else 0  # drain so the client sees the 413, not a reset
            while left > 0:
                chunk = self.rfile.read(min(left, 1 << 16))
                if not chunk:
                    break
                left -= len(chunk)
            raise _HTTPError(413, f"request body must be 1..{self.max_bytes} bytes")
        try:
            return json.loads(self.rfile.read(n))
        except (ValueError, UnicodeDecodeError):
            raise _HTTPError(400, "invalid JSON")

    def _origin_ok(self):
        """Reject cross-site writes (another web page in the same browser posting to localhost)."""
        origin = self.headers.get("Origin")
        return not origin or (urlparse(origin).hostname or "") in ("localhost", "127.0.0.1", "::1")

    def _file(self, full):
        ctype = mimetypes.guess_type(str(full))[0] or "application/octet-stream"
        self._send(200, full.read_bytes(), ctype)

    def _static(self, path):
        if path in ("/", "/index.html"):
            return self._file(STATIC / "index.html")
        if path == "/view.js":
            return self._file(STATIC / "view.js")
        if path.startswith("/files/"):
            rel = unquote(path[len("/files/"):])
            try:
                full = core.safe_path(self.store.root, rel)
            except core.AnnotationError:
                return self._json(404, {"error": "not found"})
            if full.suffix.lower() not in IMAGE_TYPES or not full.is_file():
                return self._json(404, {"error": "not found"})
            return self._file(full)
        return self._json(404, {"error": "not found"})

    def _dispatch(self, method):
        url = urlparse(self.path)
        q = {k: v[-1] for k, v in parse_qs(url.query).items()}
        if method != "GET" and not self._origin_ok():
            return self._json(403, {"error": "cross-origin request refused"})
        try:
            route, st = (method, url.path), self.store
            if route == ("GET", "/api/state"):
                return self._json(200, st.state(q.get("dataset")))
            if route == ("GET", "/api/instruments"):
                return self._json(200, st.instruments())
            if route == ("PUT", "/api/instruments"):
                b = self._body()
                code, out = st.put_instruments(b.get("base_revision"), b.get("config"), b.get("renames"))
                return self._json(code, out)
            if route == ("POST", "/api/images/save"):
                b = self._body()
                if not isinstance(b, dict) or not isinstance(b.get("path"), str):
                    raise _HTTPError(400, "need {dataset, path, base_rev, record}")
                code, out = st.save_image(b.get("dataset"), b["path"], int(b.get("base_rev") or 0), b.get("record"))
                return self._json(code, out)
            if route == ("POST", "/api/validate"):
                b = self._body()
                return self._json(200, st.validate(b.get("dataset"), b.get("path")))
            if route == ("GET", "/api/export"):
                fmt = q.get("format", "native")
                types = [t for t in q.get("types", "").split(",") if t] or None
                cats = [c for c in q.get("categories", "").split(",") if c] or None
                kw = {}
                if fmt in ("heatmap", "coco"):
                    kw = {"types": types, "categories": cats}
                elif fmt == "counting":
                    kw = {"types": types, "categories": cats, "min_visibility": int(q.get("min_visibility", 1))}
                elif fmt == "legacy":
                    kw = {"types": types, "field_maps": core.parse_field_maps([m for m in q.get("maps", "").split(";") if m]),
                          "include_legacy": q.get("include_legacy", "1") != "0",
                          "min_visibility": int(q.get("min_visibility", 1))}
                ds = st.dataset(q.get("dataset"))
                return self._json(200, st.export(ds["id"], fmt, **kw), download=f"{ds['id']}_{fmt}.json")
            if route == ("POST", "/api/migrate-schema"):
                b = self._body()
                return self._json(200, st.migrate_schema(b.get("dataset"), b.get("schema_id"),
                                                         bool(b.get("dry_run", True)), bool(b.get("allow_drop"))))
            if url.path.startswith("/api/"):
                raise _HTTPError(404, "unknown API endpoint")
            if method == "GET":
                return self._static(url.path)
            raise _HTTPError(405, "method not allowed")
        except _HTTPError as e:
            return self._json(e.code, {"error": e.message})
        except core.AnnotationError as e:
            return self._json(422, {"error": str(e), "issues": e.issues})
        except (OSError, ValueError, KeyError, TypeError) as e:
            self.log_error("request failed: %r", e)
            return self._json(500, {"error": f"{type(e).__name__}: {e}"})

    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_PUT(self):
        self._dispatch("PUT")

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()

    def log_message(self, fmt, *args):  # quiet except for writes and errors
        if self.quiet:
            return
        text = " ".join(str(x) for x in args)
        if any(m in text for m in ("POST", "PUT")) or any(str(x)[:1] in "45" and str(x).isdigit() for x in args):
            super().log_message(fmt, *args)


class _Server(ThreadingHTTPServer):
    # On Windows SO_REUSEADDR lets a second server bind a port that is already in use, and the OLD one keeps
    # answering. Refuse instead, so "port busy" is reported clearly.
    allow_reuse_address = os.name != "nt"

    def server_bind(self):
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def make_server(port=8780, root=PROJECT, datasets="config/datasets.json", instruments="config/instruments.json",
                backup_dir="data/annotations/.backups", max_bytes=MAX_BYTES, quiet=False):
    """Server bound to 127.0.0.1. Relative config/backup paths are resolved against `root`."""
    root = Path(root).resolve()
    rel = lambda p: p if p is None or Path(p).is_absolute() else root / p
    store = Store(root, rel(datasets), rel(instruments), rel(backup_dir))
    handler = type("BoundHandler", (Handler,), {"store": store, "max_bytes": max_bytes, "quiet": quiet})
    srv = _Server(("127.0.0.1", port), handler)
    srv.daemon_threads = True
    return srv, store


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--port", type=int, default=8780)
    p.add_argument("--root", default=str(PROJECT), help="project folder; image and annotation paths are relative to it")
    p.add_argument("--datasets", default="config/datasets.json", help="dataset config (relative to --root)")
    p.add_argument("--instruments", default="config/instruments.json", help="instrument definitions (relative to --root)")
    p.add_argument("--dataset", default=None, help="dataset id opened by default")
    p.add_argument("--backup-dir", default="data/annotations/.backups")
    p.add_argument("--no-backup", action="store_true")
    p.add_argument("--max-bytes", type=int, default=MAX_BYTES)
    p.add_argument("--open", action="store_true", help="open the page in the default browser")
    a = p.parse_args()
    try:
        srv, store = make_server(a.port, a.root, a.datasets, a.instruments, None if a.no_backup else a.backup_dir, a.max_bytes)
    except OSError as e:
        raise SystemExit(f"Port {a.port} is already in use (an older annotator window may still be running: close it "
                         f"or press Ctrl+C in it). Or start on another port: python -m instrument_annotator.server "
                         f"--port {a.port + 1}\n({e})")
    url = f"http://localhost:{srv.server_address[1]}/" + (f"?dataset={a.dataset}" if a.dataset else "")
    print(f"Surgical Instrument Annotator\n  open        {url}\n  project     {store.root}\n"
          f"  instruments {store.instruments_path}\n  datasets    {store.datasets_path}\n"
          f"  backups     {store.backup_dir or 'disabled'}\n  stop with Ctrl+C")
    if a.open:
        import webbrowser
        threading.Timer(0.6, webbrowser.open, (url,)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
