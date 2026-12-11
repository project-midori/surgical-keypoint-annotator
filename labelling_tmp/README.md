# Temporary labeller (branch `experimental/temp-labelling`)

    python3 labelling_tmp/server.py        # http://localhost:8790/

| Set | Task | Photos come from |
|---|---|---|
| Depressors 49-63 | hand count, group boxes | already in the repo |
| Hospitools General_Set | hand count, group boxes | `General_Major/General_Set/` in the Hospitools dataset |
| Loose bundle | hand count, group boxes | photos directly in Hospitools `General_Major/` |
| Per tool: depressors, loose bundle, General_Set | review one box per tool | same photos as above |
| Old ring stringers | group boxes | `../med_green/data/photos` |
| Mixed probes (optional) | type of each tool | already in the repo |

The Hospitools dataset is expected as a symlink at `data/hand_labels/photos/hospitools_general_set`.
Folders and file lists are in `sets.json`.

## Auto-proposed boxes

Put one file per set at `data/hand_labels/proposals/<set id>.json`, then reload. Either a COCO file or:

    {"49.jpeg": [[x, y, width, height]]}

Names are relative to the set's folder (`batch1/IMG_x.jpg` for the ring stringers). Coordinates are pixels of
the unrotated image (EXIF rotation ignored, as in the main annotator). Proposals appear on photos that have no
boxes yet, including ones already counted; those are marked `?` until you press Enter or edit a box.

A single tool can also be `{"xywh": [x, y, width, height], "label": "ring", "line": [x1, y1, x2, y2]}`.

## Reviewing per-tool boxes

Each tool has a line along its axis; click the line to select that tool's box. Del removes it, dragging inside
it moves it, dragging a corner resizes it, and dragging elsewhere draws a missing one. The line disappears once
a box is edited. **Enter accepts every remaining box**, so check the photo first.

## Output

`data/hand_labels/labels.json` (everything) and `summary.csv` (one row per photo). The folder ignores itself in
git, and the main annotator's files are only read.

## Revert

    git switch desan/thumb_forceps_data
    git branch -D experimental/temp-labelling

Your labels stay in `data/hand_labels/`. Move them somewhere else before deleting that folder.
