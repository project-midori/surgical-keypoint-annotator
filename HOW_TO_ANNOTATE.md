# How to annotate (quick guide)

![The annotator: numbered parts](docs/img/01_main_screen.png)

1 dataset · 2 images (green ✓ = done) · 3 instruments in this image · 4 instrument type · 5 subtype · 6 keypoints in
click order · 7 visibility · 8 location (cursor, point, files) · 9 count · 10 Save / Save & Next · 11 manage classes ·
12 save status. New classes (categories, types, subtypes): see [ADDING_CLASSES.md](ADDING_CLASSES.md).

## 1. Start
```bash
cd surgical-keypoint-annotator
python -m instrument_annotator.server
```
Open **http://localhost:8780/** (or double-click `start_annotator.bat`). Keep the terminal open; `Ctrl+C` stops it.
If it says *port is already in use*: `python -m instrument_annotator.server --port 8781` and open that port.

## 2. Pick the dataset
Top bar → dataset dropdown (e.g. **Sample trays**). The **left** list shows all its images; a green ✓ = done.
The tool opens on the first image that is not done yet.

## 3. Annotate one image
1. **Instrument type** (right panel), e.g. *Thumb forceps*. The *subtype* box (5) only shows for types that have
   subtypes (not for `probe` or `unclear_tool`).
2. Press **N** (or **+ Add instance**).
3. Click the keypoints in the order shown under **Keypoints** (1, 2, 3…). It moves to the next one by itself.
   - Shift+click = **occluded** (hidden, but you know where it is)
   - **U** = **unknown** (can't be located, skip it)
   - closed tips on the same spot: **Alt+click**
4. After the last keypoint the next click starts the next instrument of the same type.
   Change the type in the dropdown whenever a different instrument comes next.
5. Check **Count** (`annotated / expected`, orange = doesn't match the manifest yet).

## 4. Save
- **✓ Save & Next →** (green, under the image, or `Ctrl+Enter`): saves, puts a **green ✓** on the image in the left
  list, and opens the next unfinished image.
- **💾 Save** (`Ctrl+S`): saves without moving on. Changes are also saved automatically; the pill at the top right
  says **Saved**.

## 5. Fix mistakes
| Want to | Do |
|---|---|
| move a point | drag it |
| re-place one keypoint | click its row in **Keypoints** (or press its number), then click the image |
| change visibility | select the point → **Visible / Occluded / Unknown** |
| remove one point | select it → `Delete` |
| remove one instrument | select it → **Delete** (left) or `Shift+Delete` |
| remove all instruments of this image | **Clear all** (left, under Instances) |
| undo / redo | `Ctrl+Z` / `Ctrl+Y` |

## Where is everything? (Location panel, right side)
- **Cursor**: the position under the mouse, in image pixels (x from the left, y from the top).
- **Selected**: the selected keypoint and its x, y. Each placed keypoint also shows its (x, y) in the Keypoints list.
- **Image**: the image file and its size.
- **Saved to**: the full path of the JSON file your annotations are written to.

| What | Location |
|---|---|
| your annotations (one JSON per dataset) | `data/annotations/<dataset>.json` (e.g. `sample_trays.json`) |
| images | `data/images/<dataset>/` |
| expected counts per image | `data/images/<dataset>/manifest.csv` |
| instrument types | `config/instruments.json` (edit with ⚙ *Manage instrument definitions* or `config/instrument_types/`) |
| datasets | `config/datasets.json` |
| backups | `data/annotations/.backups/` |

The JSON stays on disk when you close the page or stop the server; reopening continues where you stopped.

## Your own images
```powershell
python -m instrument_annotator.cli new-dataset --id my_trays --images data/images/my_trays
```
Copy the photos into `data/images/my_trays/`, fill in `manifest.csv` (count per instrument type), reload the page,
pick the dataset. A new instrument type: see `config/instrument_types/README.md`. Everything else: `README.md`.
