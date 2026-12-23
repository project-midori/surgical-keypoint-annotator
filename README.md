# Surgical Instrument Annotator

> **New here? Read [HOW_TO_ANNOTATE.md](HOW_TO_ANNOTATE.md)**: start, annotate, save, and where the files are.
> **New categories / sub-categories / instrument types / subtypes:** [ADDING_CLASSES.md](ADDING_CLASSES.md).

A standalone browser tool for annotating surgical instruments in tray photos as **instances with keypoints**:
one instance per physical instrument, each with the keypoints of its type (e.g. thumb forceps: base, grip
centre, tip A, tip B). Instrument types and their keypoint conventions are **configuration** you edit in the tool,
so a new instrument needs no code change. Python standard library only, no build step, no packages to install.

The tool was written by Jeewantha Sadaruwan ([original repository](https://github.com/JeewanthaSadaruwan/surgical-keypoint-annotator)). This copy keeps it unchanged in behaviour and adds the project-midori instrument types (probes, depressors), automatic image counts, `tools/renumber_images.py`, and a lossless COCO export with `import-coco`.

![Surgical Instrument Annotator](docs/img/01_main_screen.png)

*1 dataset · 2 images (green ✓ = done) · 3 instruments in this image · 4 instrument type · 5 subtype · 6 keypoints
in click order · 7 visibility · 8 location (cursor, point, files) · 9 count · 10 Save / Save & Next · 11 manage
classes · 12 save status*

Quick start:
```bash
git clone -b desan/thumb_forceps_data https://github.com/project-midori/surgical-keypoint-annotator.git
cd surgical-keypoint-annotator
python -m instrument_annotator.server        # then open http://localhost:8780/
```
(`-b desan/thumb_forceps_data` is the branch that holds this version until it is merged into `main`. The commands in this README work in any shell.)

```
surgical-keypoint-annotator/
├── instrument_annotator/      the tool (Python package)
│   ├── server.py              local web server + JSON API
│   ├── core.py                formats, validation, migrations, exports
│   ├── cli.py                 command line: migrate / export / import-coco / validate / migrate-schema
│   └── static/                the web page (index.html, view.js)
├── config/
│   ├── instruments.json       ALL instrument types, keypoint schemas, categories (what the tool reads)
│   ├── instrument_types/      one easy JSON file per instrument type -> added with `cli add-instrument`
│   ├── coco_category_ids.json fixed COCO category id of every instrument type (never changes; commit it)
│   └── datasets.json          which images belong to which dataset + where their expected counts come from
├── data/
│   ├── images/demo/           3 synthetic trays to try the tool on
│   ├── images/sample_trays/   5 synthetic trays (3 instrument types) + manifest.csv + reference_annotations.json
│   ├── images/my_images/      ← put your own photos here
│   └── annotations/           annotations written by the tool (one JSON file per dataset) + .backups/
├── docs/                      annotation rules for the probe and depressor sets, with point diagrams (img/rules/)
├── exports/                   default output folder of the CLI exports (created on demand)
├── tests/                     unit, server and browser tests
├── tools/                     make_demo_images.py, make_sample_dataset.py (regenerate the synthetic images),
│                              renumber_images.py (rename a photo folder to 1..N and update the labels)
├── start_annotator.bat        double-click launcher (Windows)
└── third_party/project-midori the original project, used read-only (its photos + points.json)
```

## Run it

```bash
cd surgical-keypoint-annotator
python -m instrument_annotator.server
```

Open **http://localhost:8780/**. Stop with `Ctrl+C`. Or double-click `start_annotator.bat`.

| Option | Default | |
|---|---|---|
| `--port` | 8780 | use another port if 8780 is busy |
| `--dataset` | first dataset | dataset opened first (the page also accepts `?dataset=…&image=…`) |
| `--root` | this folder | project folder; image/annotation paths are relative to it |
| `--datasets`, `--instruments` | `config/datasets.json`, `config/instruments.json` | relative to `--root` |
| `--backup-dir` / `--no-backup` | `data/annotations/.backups` | rolling backups |

It listens on 127.0.0.1 only. To annotate on a remote machine: `ssh -L 8780:127.0.0.1:8780 you@host`, then open the
same URL locally. Needs Python 3.8+; node is only used by the tests.

## Where things are defined (no code changes needed)

| What | File | How to change it |
|---|---|---|
| Instrument types, their keypoints, colours, shortcuts, skeleton, placement rules | `config/instruments.json` | **⚙ Manage instrument definitions** in the page, or write a small file in `config/instrument_types/` and run `cli add-instrument` |
| Which images form a dataset, where its annotations are saved | `config/datasets.json` | `cli new-dataset`, or edit the JSON |
| What each image contains (exact count per instrument type, arrangement, viewpoint) | `manifest.csv` in the image folder | edit in Excel / any text editor |
| Your annotations | `data/annotations/<dataset>.json` | written by the tool |

The Python/HTML code never has to change for a new instrument or dataset.

### Add a new instrument type
1. Copy a file in `config/instrument_types/` (e.g. `mayo_scissors.json`, or the template in that folder's
   `README.md`), set `id`, `name`, `category`, and list the `keypoints` in click order, each with a `description`
   (the placement rule the annotator sees). Optional: `counting_keypoint`, `skeleton`, `interchangeable`,
   `may_coincide`, `subtypes`, colours, shortcuts.
2. `python -m instrument_annotator.cli add-instrument config/instrument_types/my_instrument.json`
   (`--replace` to update an existing type, `--dry-run` to only check).
3. Reload the page (F5). `cli list-instruments` lists what exists; `cli show-instrument TYPE` prints any type in
   the same file format.

### Add a dataset with exact contents per image
```powershell
# 1. copy your photos to a folder, e.g. data/images/tray_set_2/
python -m instrument_annotator.cli new-dataset --id tray_set_2 --images data/images/tray_set_2 --default-type thumb_forceps
# 2. fill in data/images/tray_set_2/manifest.csv (created with one row per image), 3. reload the page
```

`manifest.csv`: one row per image, one column per instrument type id with the **exact count** (`0` = none of that
type, empty = not specified), plus optional `arrangement` (spread_out / partially_overlapping / packed),
`viewpoint` (overhead / oblique / side), `notes`, and `total` (overrides the sum). Example
(`data/images/sample_trays/manifest.csv`):

```csv
image,ring_handled_forceps,thumb_forceps,mayo_scissors,arrangement,viewpoint,notes
tray_01.png,1,1,1,spread_out,overhead,one of each type
tray_02.png,0,2,1,spread_out,overhead,closed thumb forceps and closed scissors (coincident tips)
tray_03.png,3,0,1,packed,overhead,three ring forceps side by side plus scissors
tray_04.png,1,1,2,partially_overlapping,overhead,instruments crossing each other
tray_05.png,0,0,2,spread_out,overhead,"two scissors, no forceps"
```

While annotating, the Count panel shows `annotated / expected` overall and per type (e.g. *Mayo scissors: 1 / 2* in
orange), and Checks lists type mismatches. A JSON manifest also works:
`{"images": {"tray_01.png": {"counts": {"mayo_scissors": 1}, "arrangement": "spread_out"}}}`.
Add more types later: add a column. A new instrument type needs its definition first (above).

### Sample dataset
`sample_trays` (made by `python tools/make_sample_dataset.py`): 5 synthetic trays with ring-handled forceps, thumb
forceps and Mayo scissors (spread, packed, overlapping, closed tips), `manifest.csv` with exact counts, and
`reference_annotations.json` with the true keypoints in the native format. Annotate it in the tool, then compare
against the reference.

## Datasets

The dataset selector in the header lists `config/datasets.json`:

| Dataset | Images | Annotations |
|---|---|---|
| `thumb_forceps` | `data/images/my_images/thumb_forceps/` | `data/annotations/thumb_forceps.json` |
| `probes` | `data/images/my_images/probes/` (exact counts in `manifest.csv`; every tool is saved as type `probe`; only lower-case `.jpg` / `.jpeg` are listed) | `data/annotations/probes.json` |
| `depressors` | `data/images/my_images/depressors/` (keypoints on photos 1 to 48; 49 to 63 are hand-counted only) | `data/annotations/depressors.json` |
| `demo` | `data/images/demo/*.png` (synthetic) | `data/annotations/demo.json` |
| `sample_trays` | `data/images/sample_trays/` (synthetic, exact counts in `manifest.csv`) | `data/annotations/sample_trays.json` |
| `my_images` | other photos in `data/images/my_images/**` | `data/annotations/my_images.json` |
| `midori_photos` | project-midori photos in `third_party/project-midori/data/photos/` | `data/annotations/midori_photos.json` |
| `example_xml_counts` | template for XML sidecar counts (e.g. OSI26) | `data/annotations/example_xml.json` |

To add your own: copy photos into `data/images/my_images/` and reload the page. Name a file `<count>_<name>.jpg`
(e.g. `5_tray_a.jpg`) and the expected count (5) is filled in automatically. Or add a dataset entry:

```json
{"id": "tray_set_2", "name": "Tray set 2", "annotations": "data/annotations/tray_set_2.json",
 "images": {"globs": ["data/images/tray_set_2/*.jpg"], "list": [], "exclude": []},
 "expected_count": {"source": "filename", "pattern": "^(\\d+)_", "default": null},
 "metadata_rules": [{"field": "arrangement", "pattern": "_spread", "value": "spread_out"}],
 "default_instrument_type": "thumb_forceps"}
```

- `manifest`: path of the dataset's `manifest.csv` / `.json` (see above); its images are added to the dataset
  automatically, and with `"expected_count": {"source": "manifest"}` the counts come from it.
- `expected_count.source`: `manifest`, `filename` (regex, group 1), `xml` (counts `<object>` elements in a sidecar XML;
  `dir`, `object_tag`, `name_tag`, `ignore_names`, `category_map` for per-category counts), `fixed` (`value`) or
  `none`. The XML reader is Pascal-VOC style; check the tag names against your OSI26 files.
- `metadata_rules` give a new image its initial arrangement / viewpoint (first matching rule per field).
- `"counts_from_annotations": true` (on for `thumb_forceps`, `depressors` and `my_images`): when an image is saved as complete, its `expected_count`,
  `expected_count_by_type` and `expected_count_by_category` are filled from its instances
  (`expected_count_source: "annotations"`); reopening the image clears them until it is complete again. Counts
  typed in by hand (Image details) are never overwritten. `python tools/renumber_images.py` renames a folder's
  images to `1.jpeg, 2.jpeg, …` and carries the new names into the annotation file (see
  [Renumbering photos](#renumbering-photos)).
- `legacy_labels` + `legacy_path_prefix`: import an old tip/handle `points.json` whose keys are relative to another
  folder (used by `midori_photos`). The old file is only read, never written.
- The project-midori photos are not in its git repo. Unzip its data zip into `third_party/project-midori/` (see its
  `docs/DATA.md`) to see them. Without photos, annotations show on a blank canvas.

### Renumbering photos

`tools/renumber_images.py` renames the photos of one folder to `1.jpeg, 2.jpeg, …` (extension kept, lower-cased) and
moves each photo's labels to its new name, so a label always stays with its photo. It also writes the counts of
complete images (`expected_count`, `expected_count_by_type`, `expected_count_by_category`) from their instances.

```bash
python tools/renumber_images.py --dry-run                                        # print the plan, change nothing
python tools/renumber_images.py                                                  # thumb_forceps (the default)
python tools/renumber_images.py --dataset depressors --folder data/images/my_images/depressors
```

| Option | Default | |
|---|---|---|
| `--dataset` | `thumb_forceps` | dataset id in `config/datasets.json` |
| `--folder` | `data/images/my_images/thumb_forceps` | image folder, relative to the project folder (sub-folders are not touched) |
| `--dry-run` | off | list `old -> new` and the counts, change nothing |
| `--datasets`, `--instruments` | `config/datasets.json`, `config/instruments.json` | other config files |

- **Order.** Photos that are already numbered keep their order; every other name follows in natural order
  (`… (2).jpeg` before `… (10).jpeg`). Running it again after new photos were added gives them the next free numbers;
  a second run without changes prints `nothing to change`.
- **Safety.** Before anything changes, a copy of the annotation file and an `old,new` name map go to
  `data/annotations/.backups/renumber.<dataset>.<time>.json` and `….rename_map.csv`. It stops without changing anything
  if the annotation file names a photo that is not in the folder (e.g. a deleted photo whose labels are still there),
  or if a photo is not part of the dataset (e.g. an upper-case `.JPG` in `probes`, whose pattern is lower-case).
  If a rename fails it puts the files back. The annotation file must already exist.
- **Close the annotator page first.** A page that stays open still holds the old names, and its next save can put the
  labels of the old photo onto the photo that now has that name. Reload with F5 afterwards.
- **Only for datasets whose counts come from the annotations** (`thumb_forceps`, `depressors`). Not for `probes` and
  `sample_trays`: their `manifest.csv` is keyed by the old file names and is not renamed, and the tool would replace the
  counts from the manifest by counts from the instances. Not for `my_images` folders whose names carry the count
  (`5_tray.jpg`): the page can no longer read that count from the name.
- If the tool is killed in the middle (a crash, power loss or Ctrl+C; an ordinary error is rolled back), hidden files
  `.renumber_tmp_<i>.<ext>` stay in the folder. They are photos: row `i` of the `rename_map.csv` (first data row = 0)
  names the original file. Rename them back by hand before running the tool again, which can overwrite them.

## Annotating

Layout: **left** = images (✓ complete, ◐ in progress, `annotated/expected`) and the instances of the current image
(`+ Add instance`); **centre** = image with keypoints, dashed skeletons and `#1`, `#2` labels; Previous · Zoom − ·
Fit · Zoom + · Next; **right** = instrument type and subtype, numbered keypoint checklist, Visible / Occluded / Unknown,
the count (`2 / 2`), checks and image details; **bottom** = Manage instrument definitions, Validate, Export.

1. Enter your annotator ID (top right). Pick the **instrument type**. The *subtype* selector only appears for types
   that have subtypes (not for `probe` or `unclear_tool`).
2. Press **N** (or **+ Add instance**). The first keypoint is highlighted in the checklist.
3. **Click** each keypoint on the image. It advances to the next keypoint automatically and draws the skeleton.
   Shift+click = occluded. `U` = the next keypoint is unknown (can't be located) and is skipped.
4. After the last keypoint the instance is complete (✓) and, with **Auto-next** on, the next click starts the next
   instrument of the same type. Switch type any time: several types can be in one image.
5. Fix things: click a keypoint to **select** it (never deletes), **drag** to move, press its number key and click
   to re-place it, use **Visible / Occluded / Unknown** to change its visibility, `Delete` clears it,
   `Shift+Delete` deletes the instance (asks first), `Ctrl+Z` / `Ctrl+Y` undo / redo.
6. Check the **Count** (`annotated / expected`, orange when they differ) and **Checks**, then **Mark image
   complete** and press `→`.

Everything autosaves (pill top right: Saved / Unsaved / Saving / Not saved).

### Thumb forceps
Select *Thumb forceps* (subtype *Toothed* / *Non-toothed* if you can tell, else leave unspecified or *Unknown*).
`N`, then **1 Base** (centre of the joined proximal end) → **2 Grip centre** (between the arms, halfway along the
gripping region) → **3 Tip A** → **4 Tip B**. Closed forceps: **Alt+click** on Tip A's position (or the `=Tip A`
button that appears in the Tip B row). Open forceps: click each tip where it is. Which arm is A doesn't matter.

### Ring-handled forceps
**1 Handle** = midpoint between the two finger rings of the *same* instrument (counting keypoint), **2 Tip** = the
very end of the jaws. Shortcuts keep the old tool's keys: `2` = handle, `1` = tip.

Same rules for spread-out, overlapping and packed trays. Don't guess: use Occluded if the position is reliably
inferable, Unknown if it is not.

### Keyboard

| Key | Action | Key | Action |
|---|---|---|---|
| `N` | new instance | `Enter` | complete instance |
| click / Shift+click / Alt+click | place next keypoint (visible / occluded / on top of another) | keypoint key (`1`–`4`…) | next click places/moves that keypoint |
| `V` `O` `U` | visible / occluded / unknown | `R` | flag instance for review |
| `Delete` | clear selected keypoint | `Shift+Delete` | delete instance |
| `Tab` `Shift+Tab` | next / previous instance | `Esc` | cancel / deselect |
| `Ctrl+Z` `Ctrl+Y` | undo / redo | `Ctrl+S` | save now |
| `←` `→` / `A` `D` | previous / next image | `+` `−` wheel | zoom (wheel at cursor; `=` also zooms in) |
| `0` / `F` | fit | right-drag, Space+drag | pan |
| `S` / `H` | skeleton / annotations on-off | `?` | help |
| `Ctrl+Enter` | save, mark the image annotated and open the next unfinished image | `[` `]` | previous / next instance (like `Shift+Tab` / `Tab`) |
| `Backspace` | same as `Delete` | | |

## Visibility (COCO)

| | Meaning | Stored |
|---|---|---|
| Visible (2) | visible and labelled | `{"x": 812.5, "y": 240, "visibility": 2}`, filled dot |
| Occluded (1) | hidden, position reliably inferable | `{"x": …, "y": …, "visibility": 1}`, hollow dashed ring |
| Unknown (0) | cannot be reliably located | `{"x": null, "y": null, "visibility": 0}`, not drawn |

Coordinates are full-resolution, **unrotated** image pixels (EXIF rotation ignored), independent of zoom and pan.

## Instrument definitions

**⚙ Manage instrument definitions** (bottom left):
- **Instrument types**: new / duplicate, name, category, keypoint schema (shared or *Own copy*), colour,
  description, annotation instructions (shown on the right while annotating), subtypes, reference image paths,
  archive.
- **Keypoint schemas**: add / remove / reorder keypoints (↑↓), name, colour, one-key shortcut, required, placement
  instructions, counting keypoint, skeleton pairs, interchangeable pairs, "may coincide" pairs, legacy export field.
- **Categories**: hierarchical (Forceps › …), independent of schemas; several types can share one schema.
- **Import / export** of `instruments.json`.

**Add a new instrument (e.g. Mayo scissors):** Instrument types → **+ New** → ID `mayo_scissors`, name, category
*Scissors*, colour, instructions → **Own copy** of a schema → **Edit schema**: set the keypoints (e.g. *Pivot*,
*Tip 1*, *Tip 2*, *Ring 1*, *Ring 2*), counting keypoint, skeleton → **Save configuration**. It appears in the
type selector straight away. Invalid definitions are rejected with the reason (duplicate IDs/shortcuts, skeleton
naming unknown keypoints, …).

**Schema versions:** structural changes (keypoints, order, required, counting keypoint, skeleton, pairs) create a new
schema version on save; the old definition and a migration map are kept. Existing instances keep their version until
you press **Migrate** in the schema editor (dry run first; dropping coordinates needs confirmation) or run
`python -m instrument_annotator.cli migrate-schema --dataset DATASET --schema SCHEMA [--apply]`.

## Exports

**Export annotations** (bottom right) downloads, or use the CLI (writes to `exports/`):

```powershell
python -m instrument_annotator.cli export --dataset demo --format native     # everything
python -m instrument_annotator.cli export --dataset demo --format counting   # one counting point per instrument
python -m instrument_annotator.cli export --dataset demo --format heatmap    # ordered [x,y,v] per instance + schemas
python -m instrument_annotator.cli export --dataset demo --format coco       # COCO keypoints
python -m instrument_annotator.cli export --dataset midori_photos --format legacy --types ring_handled_forceps
python -m instrument_annotator.cli export --dataset demo --format legacy --types thumb_forceps --map thumb_forceps:base=handle,tip_a=tip
python -m instrument_annotator.cli validate --dataset demo
```

Counting and heatmap exports also carry `expected_count_by_type` from the manifest.

- **legacy** = the old `{image: {"tip": [[x, y]], "handle": [[x, y]]}}` format used by project-midori's CoLSR /
  DINOv2 scripts (pass it with `--labels`). Choose per type which keypoint goes to which field. For
  `midori_photos` the keys come out exactly as in the original `points.json`.
- **counting** keeps `annotated_count` (instruments) separate from `localized_count` (counting points with enough
  visibility).
- **heatmap**: keypoints in schema order as `[x, y, v]` (hidden = `[null, null, 0]`), instance IDs, image sizes and
  schemas (skeleton, flip pairs as indices), for multi-channel heatmaps and instance association.
- **coco**: categories = instrument types with keypoints and skeleton. **Boxes are derived from the keypoints**, not
  annotated (`bbox_source: derived_from_keypoints`, also stated in `info`).
  - **Lossless.** Everything COCO has no field for is stored under `native` keys, including instruments that cannot
    be a COCO annotation (no located keypoint, unknown type, filtered out by `--types`), which are therefore not in
    `annotations`. Each export is converted back and compared before it is written.
  - `keypoint_states` separates `unknown` (marked by the annotator) from `absent` (never placed).
  - `--completed-only` puts only completed images in `images` / `annotations` (use it for training). The others are
    kept under `native.unexported_images`.
  - `--bbox-pad 0.06` widens the derived boxes (default 0.02 of the shorter image side; use 0.06 for depressors).
  - Both options exist only on the command line. The page's **Export annotations** button and
    `GET /api/export?format=coco` always export every image with padding 0.02.
  - Category ids come from `config/coco_category_ids.json` and never change, also when `--types` leaves types out.
    The first export after a new instrument type was added **appends the new type to that file**, so commit it.
  - The `native` keys: `native.annotation_file` (file header without the images), `native.instrument_config` (the
    full `config/instruments.json` of that moment), `native.unexported_images` (images left out by `--completed-only`),
    `native.unexported_instances` (instances that cannot be COCO annotations, each with a `reason`: `unknown_type`,
    `filtered_out`, `schema_mismatch` or `no_located_keypoint`), and `native` on every image and annotation (the
    original record or instance and its position).
  - Convert back: `python -m instrument_annotator.cli import-coco FILE.json --out labels.json [--config-out cfg.json]`
    (never overwrites). Tools that rewrite COCO files may drop the `native` keys, so keep the original labels too.

After labelling is finished, export each dataset:

```powershell
python -m instrument_annotator.cli export --dataset thumb_forceps --format coco --completed-only
python -m instrument_annotator.cli export --dataset probes --format coco --completed-only
python -m instrument_annotator.cli export --dataset depressors --format coco --completed-only --bbox-pad 0.06
```

## Annotation file format (`schema_version` 2.0)

```json
{"format": "surgical-instrument-annotations", "schema_version": "2.0", "revision": 12,
 "dataset": {"id": "demo", "name": "Demo trays (synthetic)"},
 "images": {
  "data/images/demo/2_thumb_forceps.png": {
   "image_id": "demo/2_thumb_forceps", "width": 1200, "height": 900,
   "expected_count": null, "expected_count_source": null, "expected_count_by_category": {},
   "arrangement": "spread_out", "viewpoint": "overhead", "status": "complete", "review_status": "unreviewed",
   "annotator": "jg", "created_at": "…", "updated_at": "…", "notes": "", "rev": 4, "next_instance": 3,
   "instances": [{
     "instance_id": "inst_001", "instrument_type": "thumb_forceps", "subtype": null,
     "keypoint_schema": "thumb_forceps", "schema_version": 1,
     "keypoints": {"base": {"x": 230, "y": 160, "visibility": 2},
                   "grip_center": {"x": 620, "y": 300, "visibility": 2},
                   "tip_a": {"x": 1030, "y": 300, "visibility": 2},
                   "tip_b": {"x": null, "y": null, "visibility": 0}},
     "notes": "", "status": "complete", "source": "manual"}]}}}
```

Instance status: `in_progress` / `complete` / `needs_review`. Image status: `not_started` / `in_progress` / `complete`
/ `skipped`. `rev` = per-image revision used for conflict detection. Legacy imports keep unpaired points under
`legacy_points` (shown as ◇): select an instance, choose its keypoint, click the ◇ to attach it.

## Data safety

Atomic writes; per-image revisions (a stale save gets a conflict dialog instead of overwriting newer work); debounced
autosave with status and retry; warning before closing with unsaved changes; unsaved edits mirrored in the browser and
offered back on reload (never applied silently); rolling backups in `data/annotations/.backups/` (at most one every 5 minutes per file, the newest 100 files named
`<dataset>.*.json` are kept, so keep manual copies elsewhere); localhost only,
cross-site writes refused, only image files inside the project folder are served.

## Tests

```powershell
python -m unittest discover -s tests -t .     # core, server, view maths (node), page syntax: ~5 s
python -m unittest tests.run_browser_e2e      # drives the page in headless Chrome/Edge (needs node 22+)
```

3 of the 57 unit tests (`LegacyAndExportTests`) are skipped unless the project-midori `data/labels/points.json` is in
`third_party/project-midori/`. `tools/renumber_images.py` has no automatic test.

## Known limitations

- The XML expected-count reader is generic (Pascal VOC style); verify it against the real OSI26 files.
- No bounding boxes, segmentation or classification beyond optional subtypes; COCO boxes are derived.
- Conflicts are resolved per image (no field merge). Undo history is lost on reload.
- The annotator ID is self-declared; no login.
- EXIF-rotated JPEGs are shown unrotated on purpose (coordinates must match the raw pixels).
