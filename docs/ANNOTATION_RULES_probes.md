# Annotation rules: probe set

54 photos in `data/images/my_images/probes/` (`1.jpeg` to `54.jpeg`), 150 instruments: 135 probes, 13 retractors
(rakes and blades), 2 unclear tools (beaded-tip wires). **All 150 are saved as the one type `probe`.** Dataset in
the annotator: **Probes**. Labels are saved to `data/annotations/probes.json`.

Diagrams: [where the points go](img/rules/probe_points.svg), [hidden and cut-off ends](img/rules/probe_hidden.svg).

## Start

```bash
python -m instrument_annotator.server
```
Open http://localhost:8780/?dataset=probes and enter your annotator ID.

## Order

1. **Single tool (18):** `1` to `5`, `7`, `12` to `22`, `26`.
2. **Groups (28):** all the others.
3. **Mixed (8):** `25`, `31`, `43`, `45` to `49`.

## What counts

- One instance per physical instrument, including instruments cut off by the photo edge.
- No label for paper squares, tape, tray, drape, or the cork plug on the tube.
- The Count panel must match the manifest before you mark an image complete. If you disagree with the manifest,
  do not add or drop an instance to make it fit: write an image note and leave the image incomplete.

## Types and keypoints (click in this order)

Every instrument in this set is the type **Probe**, which has no subtypes: probes, hooks, curettes and hollow
tubes, and also the rakes, the blades and the beaded-tip wire. The types *Hand-held retractor* and *Unclear tool*
stay registered in the tool but are not used in these labels. Tip is the working end of a rake or blade, and the
beaded end of the wire; Back is the far end of the handle or loop, or the outer edge of the end ring.
`manifest.csv` has one `probe` count per photo; the kind of tool is only in its notes.

| Instrument | Saved as | 1st point (Tip) | 2nd point (Back) | Mid |
|---|---|---|---|---|
| Probe with an eye | Probe | Tip: thin end without the eye | Back: far end of the eye paddle, not the hole | no |
| Probe with no eye | Probe | see "Probe ends you cannot tell apart" | | no |
| Hook | Probe | Tip: outermost point of the bend | Back: end of the handle | no |
| Curette | Probe | Tip: outermost point of the spoon rim | Back: end of the handle | no |
| Hollow tube | Probe | Tip: curved open end | Back: end of the metal at the straight end, not the plug | **yes**, apex of the bend |
| Rake, 1 prong | Probe | Working end: tip of the prong | Back end: outer edge of the loop | no |
| Rake, 2 prongs | Probe | Working end: midway between the prong tips | Back end: outer edge of the loop | no |
| Blade with ring-and-loop handle | Probe | Working end: middle of the blade's far edge | Back end: outer edge of the loop | no |
| Angled blade, other handle (`21`) | Probe | Working end: far end of the blade | Back end: far end of the handle | **yes**, the corner |
| Beaded-tip wire with two rings (`26`) | Probe | Beaded tip | Outer edge of the end ring | no |

Put each point on the centre line of the metal, at its outermost visible edge. Never click the shadow.

## Visibility

| Case | What to do |
|---|---|
| End is visible | click |
| End is hidden under another tool, and you can tell where it is from the shaft | Shift+click (occluded) |
| End is hidden and you would be guessing | `U` (unknown) |
| End is outside the photo | `U` (unknown). Never click the photo edge as a stand-in (six saved points are an exception, see the end of this page) |

A hidden end alone does not make a tool unclear. If you cannot tell the kind of an instrument at all, still save it
as Probe and describe it in the instance notes.

## Probe ends you cannot tell apart

Some probes lie on edge, so the eye paddle looks as thin as the other end.
1. Zoom in and look for the eye hole or a flattened, longer thickening. If you find it, that end is Back.
2. If you cannot, put Tip on the end nearer the top of the photo (left end if level),
   and write `ends_ambiguous` in the instance notes.

## Tool controls

- `N` new instance. Click Tip, click Back, then **press Enter** when there is no Mid. Without Enter, your next
  click is saved as Mid of the same tool.
- If the **Tip** is outside the photo: press `2`, click Back, press `U`, then Enter.
- Flat-on-its-side view: write `pose=edge` in the instance notes.
- `R` flags an instance you are unsure about.
- Zoom with the wheel before placing thin tips.

## Photos that need care

| Photo | Note |
|---|---|
| `35` | right-hand probe: **Tip** is outside the top edge |
| `36` | lowest probe: **Tip** is outside the bottom edge |
| `42` | one probe: **Back** (eye end) is outside the bottom edge |
| `7` | no eye visible: likely an `ends_ambiguous` case |
| `51`, `52`, `53` | probes lying against or across each other: trace each shaft from one end to the other |
| `19` | curette handle touches the left edge but its end is inside the photo: click it |

For cut-off tools the checker warns "missing required keypoint". That is expected.

## Exceptions in the saved labels

Three points that were first left unknown (`U`) were set on 22 December 2026, so no probe in the saved file lacks
a point:

| Photo | Instance | Point | Saved as |
|---|---|---|---|
| `35` | `inst_002` | Tip | on the top edge of the photo (y = 0), occluded |
| `36` | `inst_004` | Tip | on the bottom edge of the photo (y = 720), occluded |
| `42` | `inst_003` | Back | on the bottom edge of the photo (y = 1280), visible |

These points sit on the photo edge, not on the real end of the tool, and photo `42` marks its edge point as
visible while `35` and `36` mark theirs as occluded. Do not copy them as a pattern: on new photos use `U`.

Four instances still have the status `in_progress` although their photos are complete: `25` (`inst_003`), `35`
(`inst_002`), `36` (`inst_004`) and `42` (`inst_003`). Their points are final; the checker therefore warns
`image_complete_with_open_instances` for these photos.
