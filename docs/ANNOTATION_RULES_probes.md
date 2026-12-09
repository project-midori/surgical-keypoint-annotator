# Annotation rules: probe set

54 photos in `data/images/my_images/probes/`, 150 instruments: 135 slender tools, 13 retractors, 2 unclear tools.
Dataset in the annotator: **Probe set**. Labels are saved to `data/annotations/probe_set.json`.

## Start

```bash
python -m instrument_annotator.server     # restart it if it was already running
```
Open http://localhost:8780/?dataset=probe_set and enter your annotator ID.

## Order (numbers are the end of the file name)

1. **Single tool (18):** 15.19.04, 04 (1), 05, 05 (1), 05 (2), 06 (1), and 15.19.07 (1) to (11), plus 07 (15).
2. **Groups (28):** all the others.
3. **Mixed (8):** 15.19.07 (14), (20), (32), (34), (35), (36), (37), (38).

## What counts

- One instance per physical instrument, including instruments cut off by the photo edge.
- No label for paper squares, tape, tray, drape, or the cork plug on the tube.
- The Count panel must match the manifest before you mark an image complete. If you disagree with the manifest,
  do not add or drop an instance to make it fit: write an image note and leave the image incomplete.

## Types and keypoints (click in this order)

| Instrument | Type, subtype | 1st point | 2nd point | Mid |
|---|---|---|---|---|
| Probe with an eye | slender, eyed_probe | Tip: thin end without the eye | Back: far end of the eye paddle, not the hole | no |
| Probe with no eye | slender, plain_probe | see "Probe ends you cannot tell apart" | | no |
| Hook | slender, hook | Tip: outermost point of the bend | Back: end of the handle | no |
| Curette | slender, curette | Tip: outermost point of the spoon rim | Back: end of the handle | no |
| Hollow tube | slender, hollow_tube | Tip: curved open end | Back: end of the metal at the straight end, not the plug | **yes**, apex of the bend |
| Rake, 1 prong | retractor, rake | Working end: tip of the prong | Back end: outer edge of the loop | no |
| Rake, 2 prongs | retractor, rake | Working end: midway between the prong tips | Back end: outer edge of the loop | no |
| Blade with ring-and-loop handle | retractor, loop_blade | Working end: middle of the blade's far edge | Back end: outer edge of the loop | no |
| Angled blade, other handle (07 (10)) | retractor, handled_blade | Working end: far end of the blade | Back end: far end of the handle | **yes**, the corner |
| Beaded-tip wire with two rings | unclear | End 1: beaded tip | End 2: outer edge of the end ring | none |

Put each point on the centre line of the metal, at its outermost visible edge. Never click the shadow.

## Visibility

| Case | What to do |
|---|---|
| End is visible | click |
| End is hidden under another tool, and you can tell where it is from the shaft | Shift+click (occluded) |
| End is hidden and you would be guessing | `U` (unknown) |
| End is outside the photo | `U` (unknown). Never click the photo edge as a stand-in |

`unclear` is for an instrument whose **kind** you cannot tell. A hidden end alone does not make a tool unclear.

## Probe ends you cannot tell apart

Some probes lie on edge, so the eye paddle looks as thin as the other end.
1. Zoom in and look for the eye hole or a flattened, longer thickening. If you find it, that end is Back.
2. If you cannot, set subtype **unknown**, put Tip on the end nearer the top of the photo (left end if level),
   and write `ends_ambiguous` in the instance notes.

## Tool controls

- `N` new instance. Click Tip, click Back, then **press Enter** when there is no Mid. Without Enter, your next
  click is saved as Mid of the same tool.
- **Check the subtype for every instrument.** The last choice carries over to the next one.
- If the **Tip** is outside the photo: press `2`, click Back, press `U`, then Enter.
- Flat-on-its-side view: write `pose=edge` in the instance notes.
- `R` flags an instance you are unsure about.
- Zoom with the wheel before placing thin tips.

## Photos that need care

| Photo | Note |
|---|---|
| 15.19.07 (24) | right-hand probe: **Tip** is outside the top edge |
| 15.19.07 (25) | lowest probe: **Tip** is outside the bottom edge |
| 15.19.07 (31) | one probe: **Back** (eye end) is outside the bottom edge |
| 15.19.06 (1) | no eye visible: likely an `ends_ambiguous` case |
| 15.19.07 (40), (41), (42) | probes lying against or across each other: trace each shaft from one end to the other |
| 15.19.07 (8) | curette handle touches the left edge but its end is inside the photo: click it |

For cut-off tools the checker warns "missing required keypoint". That is expected.
