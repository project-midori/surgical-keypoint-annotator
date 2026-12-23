# Annotation rules: flat metal depressors

63 photos in `data/images/my_images/depressors/` (`1.jpeg` to `63.jpeg`). Dataset in the annotator: **Depressors**.

**Keypoint labels exist for photos `1` to `48` only (152 depressors).** Photos `49` to `63`, the nested stacks, were
counted by hand (a count and a group box per photo) with the temporary labeller on the branch
`experimental/temp-labelling`. Those counts are in `data/hand_labels/labels.json`, which git does not track.
The annotator shows photos `49` to `63` as not started; that is intended.
These instruments are **not** malleable spatulas: do not use the `retractor` type for them.

Diagrams: [where the points go](img/rules/depressor_points.svg), [hidden and cut-off ends](img/rules/depressor_hidden.svg).

## Class and subtypes

One class, `depressor`, in the `Depressors` category. Set the subtype for **every** instance.

| Subtype | Recognise it by |
|---|---|
| `plain` | two rounded ends, no notch |
| `notched` | a small keyhole notch in one end |
| `unknown` | the end that would show the notch is hidden or outside the photo |

The last subtype you chose carries over to the next instance, so check it each time.

## Keypoints

| Order | Keypoint | `notched` | `plain` |
|---|---|---|---|
| 1 (counting) | Bulb end | the end **without** the notch | the end with the narrow neck just behind it |
| 2 | Far end | midway between the two lobe tips, across the mouth of the notch | the other rounded end |

Click the outermost point of each end, on the centre line.

## What counts

- One instance for each physical piece, including pieces that are partly hidden or cut by the photo edge.
- Ignore the white paper squares, stamped lettering and reflections.
- Judge the shape by its outline. The dark and bright bands on the metal are reflections.

## Visibility

- **Visible:** you can see the end.
- **Occluded** (Shift+click): the end is hidden, but the visible outline shows where it must be.
- **Unknown** (`U`): you would have to guess, or the end is outside the photo.
- Cut-off first point: press `2`, click the far end, press `U`, then Enter.

## When you cannot tell the subtype

Do not guess: set it to `unknown` and write the reason in the instance notes. If you cannot tell which end is the
bulb end either, press `R` and leave the photo incomplete.

## Order of work

1. Single pieces.
2. Groups that lie apart.
3. Crossed and overlapping piles.
4. Nested stacks last (`49.jpeg` to `63.jpeg`). Not keypoint-labelled so far, see the top of this page.

## Nested stacks

These rules apply if photos `49` to `63` are keypoint-labelled later.

- Pick the end of the stack where each piece's rim is most clearly separate, and count the rims there.
- Zoom in. Make one instance per rim and follow that piece to its other end.
- If you cannot follow it, mark the other end Unknown.
- Complete the photo only if **every** piece has an instance. Otherwise flag it and leave it incomplete.
- If you still know the true number of pieces in a stack, write it in the image notes.
- A "possible duplicate" warning is expected where two rims nearly touch. Check it, then keep both.

## Before training

- Export with `--completed-only --bbox-pad 0.06` (see Exports in the README). Boxes are built from the two end
  points, and the default padding makes an upright depressor's box about a third of its real width.
- To train plain and notched as separate classes, use the `subtype` field of each COCO annotation: the export
  has one `depressor` class.
- Keep photos of the same arrangement together in one split (training or validation), never both.

## Exceptions in the saved labels

Three end points that were first left unknown (`U`) were set on 22 December 2026:

| Photo | Instance | Point | Saved as |
|---|---|---|---|
| `33` | `inst_001` | Bulb end | on the left edge of the photo (x = 0), visible |
| `43` | `inst_007` | Far end | inside the photo, occluded |
| `45` | `inst_006` | Far end | inside the photo, visible |

The point on photo `33` sits on the photo edge, which the rules above do not allow for a cut-off end. Do not copy
it as a pattern: on new photos use `U`.
