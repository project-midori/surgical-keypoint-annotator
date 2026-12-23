# Adding classes: categories, sub-categories, instrument types, subtypes

## The class tree

```
Category (main class)            e.g. Forceps, Scissors, Needle holders, Retractors, Probes, Other
└── Sub-category (optional)      e.g. Forceps › Hemostatic forceps            (a category with a parent)
    └── Instrument type          e.g. Kelly forceps        ← what you pick and annotate; has the KEYPOINTS
        └── Subtype (optional)   e.g. Straight / Curved     ("Unknown" and "unspecified" always exist)
```

| Level | What it is for | Has keypoints? | Picked while annotating? |
|---|---|---|---|
| **Category / sub-category** | grouping and counting by class (e.g. "how many forceps") | no | no; follows from the type |
| **Instrument type** | the thing you click keypoints on | **yes** (its keypoint schema) | yes: *Instrument type* dropdown |
| **Subtype** | optional finer label | no (same keypoints as its type) | optional: *Subtype* dropdown |

Use a **new instrument type** when the instrument needs **different keypoints**. Use a **subtype** when it's the same
instrument with the same keypoints but a variant (straight / curved, toothed / non-toothed).

Running `python -m instrument_annotator.cli list-classes` prints the current tree:

```
[category] Forceps (forceps)
  [type] Ring-handled forceps (ring_handled_forceps), 2 keypoints
    [subtype] Straight (straight)
    [subtype] Curved (curved)
  [type] Thumb forceps (thumb_forceps), 4 keypoints
    [subtype] Toothed (toothed)
    [subtype] Non-toothed (non_toothed)
  [category] Hemostatic forceps (hemostatic_forceps)          <- sub-category
    [type] Kelly forceps (kelly_forceps), 2 keypoints
[category] Scissors (scissors)
  [type] Mayo scissors (mayo_scissors), 5 keypoints
...
```

## Which file?

**All classes live in one file: `config/instruments.json`.** Everything below just writes to it.

| You want to add | Goes into `config/instruments.json` under | Easiest way |
|---|---|---|
| main class (category) | `"categories"` (with `"parent": null`) | `cli add-category`, or ⚙ → *Categories* → **+ Category** |
| sub-category | `"categories"` (with `"parent": "<main id>"`) | `cli add-category --parent ...`, or *Parent* column |
| instrument type (+ its keypoints) | `"instrument_types"` + `"keypoint_schemas"` | a file in `config/instrument_types/` + `cli add-instrument`, or ⚙ → *Instrument types* → **+ New** |
| subtype | `"subtypes"` inside the instrument type | `cli add-subtype`, or *Instrument types* → **+ Subtype** |

Other files you may touch for a new class: the **`manifest.csv`** of a dataset gets a column per instrument type
(exact count per image), see `README.md` → *Add a dataset with exact contents per image*.

After any change: **reload the annotator page (F5)**.

---

## Option A: in the page (⚙ Manage instrument definitions)

Bottom left of the annotator → **⚙ Manage instrument definitions**. Edits are only written when you press
**Save configuration**.

### Main class / sub-category: *Categories* tab
![Categories tab](docs/img/02_categories.png)

1. Open the **Categories** tab.
2. **+ Category** adds a row. Give it an **ID** (lower case, e.g. `needle_holders`) and a **Name**.
3. For a **sub-category**, set **Parent** (e.g. *Forceps*), like *Hemostatic forceps* in the screenshot.
   Leave *none (top level)* for a main class.
4. **Save configuration**.

### Instrument type and subtypes: *Instrument types* tab
![Instrument types tab](docs/img/03_instrument_types.png)

1. **+ New** (or **Duplicate** a similar type).
2. ID (fixed once saved), display name, **Category**: pick the main class or sub-category.
3. **Keypoint schema**: reuse an existing one (*Kelly forceps* reuses the ring-forceps handle + tip), or press
   **Own copy** and then **Edit schema** to give it its own keypoints.
4. **Subtypes**: **+ Subtype**, then fill in ID and name.
5. Colour, description and annotation instructions (shown to the annotator), then **Save configuration**.

### Keypoints of a type: *Keypoint schemas* tab
![Keypoint schemas tab](docs/img/04_keypoints.png)

- **+ Keypoint**, then set name, colour, one-key shortcut, *Req.* (required) and the **placement instruction**
  the annotator sees ("Centre of the screw", ...). ↑↓ set the click order.
- **Counting keypoint**: the one point used to count instruments.
- **Skeleton** (lines drawn between points), **Interchangeable pairs** (left/right that can't be told apart),
  **May coincide** (closed tips).

### Result while annotating
![New type in the annotator](docs/img/05_new_type_in_annotator.png)

After saving (and F5), the new type is in the **Instrument type** dropdown, grouped under its category, with its
**Subtype** options and its numbered **Keypoints**.

---

## Option B: commands (no JSON editing)

Run from the repository folder (`surgical-keypoint-annotator`):

```powershell
# main class
python -m instrument_annotator.cli add-category --id needle_holders --name "Needle holders"
# sub-category under Forceps
python -m instrument_annotator.cli add-category --id hemostatic_forceps --name "Hemostatic forceps" --parent forceps
# subtype of an existing type
python -m instrument_annotator.cli add-subtype --type mayo_scissors --id tungsten_carbide --name "Tungsten carbide"
# new instrument type (with keypoints) from a definition file, see below
python -m instrument_annotator.cli add-instrument config/instrument_types/kelly_forceps.json
# check the result
python -m instrument_annotator.cli list-classes
python -m instrument_annotator.cli check-config
```

Invalid input is refused with the reason (unknown parent, duplicate ID, bad ID such as `Bad Id`, ...).

### Definition file for a new instrument type (`config/instrument_types/<id>.json`)

New type with **its own keypoints**, in a sub-category:
```json
{
  "id": "kelly_forceps",
  "name": "Kelly forceps",
  "category": "hemostatic_forceps",
  "category_name": "Hemostatic forceps",
  "category_parent": "forceps",
  "subtypes": ["straight", "curved"],
  "description": "Hemostatic clamp with ring handles.",
  "instructions": "Handle first (between the rings), then the box lock, then the tip.",
  "keypoints": [
    {"id": "handle",   "name": "Handle",   "description": "Midpoint between the two finger rings."},
    {"id": "box_lock", "name": "Box lock", "description": "Centre of the joint."},
    {"id": "tip",      "name": "Tip",      "description": "Distal end of the jaws."}
  ],
  "counting_keypoint": "handle",
  "skeleton": [["handle", "box_lock"], ["box_lock", "tip"]]
}
```
If the category does not exist yet it is created (`category_name`, `category_parent` optional).

New type that **reuses the keypoints of an existing type** (only the class is new):
```json
{"id": "kelly_forceps", "name": "Kelly forceps", "category": "hemostatic_forceps",
 "keypoint_schema": "ring_forceps", "subtypes": ["straight", "curved"]}
```

Then `python -m instrument_annotator.cli add-instrument config/instrument_types/kelly_forceps.json`
(`--replace` to update it later, `--dry-run` to only check). More fields: `config/instrument_types/README.md`.

---

## Option C: edit `config/instruments.json` by hand

Possible, but options A/B check everything for you. The three lists look like this:

```json
{
  "categories": [
    {"id": "forceps", "name": "Forceps", "parent": null, "description": "", "archived": false},
    {"id": "hemostatic_forceps", "name": "Hemostatic forceps", "parent": "forceps", "description": "", "archived": false}
  ],
  "keypoint_schemas": [
    {"id": "ring_forceps", "name": "Ring-handled (handle + tip)", "version": 1,
     "keypoints": [{"id": "handle", "name": "Handle", "description": "...", "color": "#0b84f3", "shortcut": "2", "required": true},
                   {"id": "tip", "name": "Tip", "description": "...", "color": "#e5484d", "shortcut": "1", "required": true}],
     "counting_keypoint": "handle", "skeleton": [["handle", "tip"]], "symmetric_pairs": [], "allow_coincident": [],
     "legacy_fields": {"handle": "handle", "tip": "tip"}, "history": []}
  ],
  "instrument_types": [
    {"id": "kelly_forceps", "name": "Kelly forceps", "category": "hemostatic_forceps", "keypoint_schema": "ring_forceps",
     "color": "#db2777", "description": "", "instructions": "",
     "subtypes": [{"id": "straight", "name": "Straight"}, {"id": "curved", "name": "Curved"}],
     "reference_images": [], "archived": false}
  ]
}
```

Stop the server while editing by hand, then run `python -m instrument_annotator.cli check-config` (it must say
`OK`) and start the server again.

---

## Rules worth knowing

- **IDs** are lower case `a-z 0-9 _ -` and are stored in every annotation, so don't rename them; change the
  display **name** instead.
- A class that is already used in annotations **can't be deleted**; tick **Archived** to hide it from the dropdown
  (existing annotations stay valid).
- Changing the **keypoints** of a type that already has annotations creates a new schema version. Old annotations
  keep the old version until you press **Migrate** in the *Keypoint schemas* tab.
- **Counts by class:** the dataset `manifest.csv` has one column per **instrument type**. In *Image details* you
  can also set an expected count per **category** (`forceps=3`); a category counts all types in it and in its
  sub-categories.
- **Exports:** COCO uses the type as `category` and the category as `supercategory`; the heatmap export lists the
  full `category_path` (e.g. `["hemostatic_forceps", "forceps"]`) and the subtype.

Screenshots are regenerated with `python tools/make_screenshots.py` (uses a temporary copy; your files are not
changed).
