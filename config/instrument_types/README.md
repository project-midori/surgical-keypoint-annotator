# Instrument type definitions

One JSON file per instrument type. The tool itself reads `config/instruments.json`; these files are the easy way to
write a new type and add it there:

```powershell
python -m instrument_annotator.cli add-instrument config/instrument_types/my_instrument.json
python -m instrument_annotator.cli add-instrument config/instrument_types/*.json --replace   # update existing ones
python -m instrument_annotator.cli list-instruments
python -m instrument_annotator.cli show-instrument thumb_forceps            # any existing type in this format
```

Then reload the annotator page (F5). The same things can also be edited in the page under
**⚙ Manage instrument definitions**; both change the same `config/instruments.json`.

## Fields

| Field | Required | Meaning |
|---|---|---|
| `id` | yes | lower case, `a-z 0-9 _ -`; stored in every annotation, so don't change it later |
| `name` | | display name (default: from the id) |
| `category` | | semantic group: `forceps`, `scissors`, `needle_holders`, `retractors`, `probes`, `other`, or a new id (created automatically; `category_name`, `category_parent` optional) |
| `color` | | instance colour `#rrggbb` (default: automatic) |
| `description`, `instructions` | | shown to the annotator in the right panel |
| `subtypes` | | `["straight", "curved"]` or `[{"id": "...", "name": "..."}]`; "unknown" is always available |
| `keypoints` | yes* | in click order. Each: `id` (required), `name`, `description` (placement rule shown while annotating), `color`, `shortcut` (one key; default 1, 2, 3, ...), `required` (default true) |
| `counting_keypoint` | | the one keypoint used to count instruments (default: the first keypoint) |
| `skeleton` | | lines to draw: `[["a", "b"], ...]` |
| `interchangeable` | | keypoint pairs that can't be told apart (left/right): `[["tip_1", "tip_2"]]` |
| `may_coincide` | | pairs allowed on the same point (closed instrument) |
| `legacy_fields` | | for the old points.json export: `{"pivot": "handle"}` |
| `keypoint_schema` | | reuse the keypoints of an existing type instead of listing them (*then `keypoints` is not needed) |

Changing the keypoints of a type that already has annotations creates a new schema version; old annotations keep
their version until you migrate them (Manage instrument definitions → Keypoint schemas → Migrate).

## Template

```json
{
  "id": "needle_holder",
  "name": "Needle holder",
  "category": "needle_holders",
  "description": "Ring-handled needle driver with short, strong jaws.",
  "instructions": "Click the handle (between the rings), the box lock, then the jaw tip.",
  "keypoints": [
    {"id": "handle",   "name": "Handle",   "description": "Midpoint between the two finger rings."},
    {"id": "box_lock", "name": "Box lock", "description": "Centre of the joint."},
    {"id": "tip",      "name": "Tip",      "description": "Distal end of the jaws."}
  ],
  "counting_keypoint": "handle",
  "skeleton": [["handle", "box_lock"], ["box_lock", "tip"]]
}
```
