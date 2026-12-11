"""Temporary counting / group-box labeller. Run from anywhere; see README.md."""
import argparse
import csv
import json
import mimetypes
import os
import shutil
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

TOOL_DIR = Path(__file__).resolve().parent
REPO_DIR = TOOL_DIR.parent
OUTPUT_DIR = REPO_DIR / "data" / "hand_labels"
LABELS_PATH = OUTPUT_DIR / "labels.json"
CSV_PATH = OUTPUT_DIR / "summary.csv"
PROPOSALS_DIR = OUTPUT_DIR / "proposals"

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
CSV_COLUMNS = ["set", "photo", "count", "boxes", "unsure", "done", "note"]
DEFAULT_PORT = 8790
SAVE_LOCK = threading.Lock()


def read_json(path, default):
    if not path.is_file():
        return default

    return json.loads(path.read_text(encoding="utf-8"))


def write_atomically(path, text):
    partial_path = path.with_name(path.name + ".part")
    partial_path.write_text(text, encoding="utf-8")
    os.replace(partial_path, path)


def load_sets():
    return {entry["id"]: entry for entry in read_json(TOOL_DIR / "sets.json", [])}


def photo_names(photo_set):
    folder = REPO_DIR / photo_set["folder"]
    if "files" in photo_set:
        return [name for name in photo_set["files"] if (folder / name).is_file()]

    return sorted(
        path.relative_to(folder).as_posix()
        for path in folder.glob(photo_set.get("pattern", "**/*"))
        if path.suffix.lower() in IMAGE_SUFFIXES
    )


def load_proposals(set_id):
    """Map photo name to [x, y, w, h] boxes; accepts that map or a COCO file."""
    raw = read_json(PROPOSALS_DIR / f"{set_id}.json", {})
    if "annotations" not in raw:
        return raw

    names = {image["id"]: image["file_name"] for image in raw["images"]}
    boxes = {}
    for annotation in raw["annotations"]:
        name = names[annotation["image_id"]]
        boxes.setdefault(name, []).append(annotation["bbox"])

    return boxes


def instrument_lines(photo_set):
    """Map photo name to the keypoints of each instrument already annotated."""
    if "annotations" not in photo_set:
        return {}

    images = read_json(REPO_DIR / photo_set["annotations"], {}).get("images", {})

    return {
        Path(path).name: [
            {
                "id": instance["instance_id"],
                "points": [
                    [point["x"], point["y"]]
                    for point in instance["keypoints"].values()
                    if point["x"] is not None
                ],
            }
            for instance in record["instances"]
        ]
        for path, record in images.items()
    }


def describe_set(photo_set):
    return {
        **photo_set,
        "photos": photo_names(photo_set),
        "proposals": load_proposals(photo_set["id"]),
        "instruments": instrument_lines(photo_set),
    }


def save_record(set_id, photo, record):
    with SAVE_LOCK:
        labels = read_json(LABELS_PATH, {})
        labels.setdefault(set_id, {})[photo] = record

        write_atomically(LABELS_PATH, json.dumps(labels, indent=1))
        write_summary(labels)


def write_summary(labels):
    with CSV_PATH.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(CSV_COLUMNS)
        for set_id, records in labels.items():
            for photo, record in sorted(records.items()):
                writer.writerow([
                    set_id,
                    photo,
                    record.get("count"),
                    len(record.get("boxes", [])),
                    record.get("unsure", False),
                    record.get("done", False),
                    record.get("note", ""),
                ])


def prepare_output():
    PROPOSALS_DIR.mkdir(parents=True, exist_ok=True)
    for photo_set in load_sets().values():
        folder = REPO_DIR / photo_set["folder"]
        if OUTPUT_DIR in folder.parents:
            folder.mkdir(parents=True, exist_ok=True)

    # Ignoring itself keeps the labels out of git on every branch, so
    # removing the experimental branch never touches them.
    (OUTPUT_DIR / ".gitignore").write_text("*\n", encoding="utf-8")

    if LABELS_PATH.is_file():
        shutil.copy(LABELS_PATH, LABELS_PATH.with_name("labels.backup.json"))


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/":
            self._send_file(TOOL_DIR / "index.html")
        elif url.path == "/api/state":
            self._send_json({
                "sets": [describe_set(entry) for entry in load_sets().values()],
                "labels": read_json(LABELS_PATH, {}),
            })
        elif url.path == "/photo":
            self._send_photo(parse_qs(url.query))
        else:
            self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self):
        # A JSON content type cannot be sent cross-site without a preflight.
        if self.headers.get("Content-Type") != "application/json":
            self.send_error(HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
            return

        length = int(self.headers["Content-Length"])
        body = json.loads(self.rfile.read(length))
        save_record(body["set"], body["photo"], body["record"])
        self._send_json({"ok": True})

    def log_message(self, *args):
        pass

    def _send_photo(self, query):
        photo_set = load_sets().get(query.get("set", [""])[0])
        name = query.get("name", [""])[0]
        if photo_set is None or name not in photo_names(photo_set):
            self.send_error(HTTPStatus.NOT_FOUND)
            return

        self._send_file(REPO_DIR / photo_set["folder"] / name)

    def _send_file(self, path):
        content_type = mimetypes.guess_type(path.name)[0]
        self._send(path.read_bytes(), content_type)

    def _send_json(self, data):
        self._send(json.dumps(data).encode(), "application/json")

    def _send(self, payload, content_type):
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    port = parser.parse_args().port

    prepare_output()
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"Open http://localhost:{port}/   labels -> {OUTPUT_DIR}")
    server.serve_forever()


if __name__ == "__main__":
    main()
