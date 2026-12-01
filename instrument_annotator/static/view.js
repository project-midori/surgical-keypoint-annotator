/* Pure helpers for label_points.html: view transform + instance logic. No DOM access, so they are unit-tested
 * with node (tests/test_label_view.js). Loaded in the browser as window.LabelView.
 *
 * Coordinate systems
 *   image  : full-resolution, UNROTATED pixels of the file (EXIF orientation ignored; the page uses
 *            `image-orientation: none`), origin top-left. This is what is stored.
 *   screen : CSS pixels inside the viewer element.
 *   view   : {z, tx, ty}  screen = image * z + t
 */
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.LabelView = factory();
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  const imageToScreen = (v, x, y) => [x * v.z + v.tx, y * v.z + v.ty];
  const screenToImage = (v, sx, sy) => [(sx - v.tx) / v.z, (sy - v.ty) / v.z];

  /** Fit the whole image in a viewer of vw x vh with a margin, centred. */
  function fitView(imgW, imgH, vw, vh, margin = 8) {
    if (!imgW || !imgH || vw <= 0 || vh <= 0) return { z: 1, tx: 0, ty: 0 };
    const z = Math.max(1e-4, Math.min((vw - 2 * margin) / imgW, (vh - 2 * margin) / imgH));
    return { z, tx: (vw - imgW * z) / 2, ty: (vh - imgH * z) / 2 };
  }

  /** Zoom by `factor` keeping the image point under screen (sx, sy) fixed. */
  function zoomAt(v, factor, sx, sy, minZ = 0.01, maxZ = 40) {
    const z = Math.min(maxZ, Math.max(minZ, v.z * factor));
    const [ix, iy] = screenToImage(v, sx, sy);
    return { z, tx: sx - ix * z, ty: sy - iy * z };
  }

  const pan = (v, dx, dy) => ({ z: v.z, tx: v.tx + dx, ty: v.ty + dy });

  /** Round a stored coordinate to 0.1 px. */
  const roundCoord = c => Math.round(c * 10) / 10;

  const inBounds = (x, y, w, h) => x >= 0 && y >= 0 && (!w || x <= w) && (!h || y <= h);
  const clamp = (x, y, w, h) => [Math.min(Math.max(0, x), w || Infinity), Math.min(Math.max(0, y), h || Infinity)];

  const located = kp => !!kp && (kp.visibility === 1 || kp.visibility === 2) &&
    typeof kp.x === "number" && typeof kp.y === "number";

  /** First keypoint of the schema the instance has not addressed yet (placed or explicitly unlabelled). */
  function nextTarget(schema, inst) {
    for (const k of schema.keypoints) if (!inst.keypoints || !(k.id in inst.keypoints)) return k.id;
    return null;
  }

  /** Instance status after an edit: complete once every keypoint is addressed (unless flagged for review). */
  function autoStatus(schema, inst) {
    if (inst.status === "needs_review") return "needs_review";
    return nextTarget(schema, inst) === null ? "complete" : "in_progress";
  }

  /** Required keypoints that are not located (visibility 0 or absent). */
  const missingRequired = (schema, inst) =>
    schema.keypoints.filter(k => k.required !== false && !located((inst.keypoints || {})[k.id])).map(k => k.id);

  /** Nearest hit within `radius` screen px. items: [{x, y, ...}] in image coords. */
  function hitTest(v, items, sx, sy, radius = 9) {
    let best = null, bd = radius;
    for (const it of items) {
      if (typeof it.x !== "number" || typeof it.y !== "number") continue;
      const [px, py] = imageToScreen(v, it.x, it.y);
      const d = Math.hypot(px - sx, py - sy);
      if (d <= bd) { bd = d; best = it; }
    }
    return best;
  }

  /** Next unused instance id ("inst_007"), never reusing ids of deleted instances. */
  function nextInstanceId(rec) {
    let n = Math.max(1, rec.next_instance || 1);
    const used = new Set((rec.instances || []).map(i => i.instance_id));
    while (used.has("inst_" + String(n).padStart(3, "0"))) n++;
    return { id: "inst_" + String(n).padStart(3, "0"), next: n + 1 };
  }

  /** Image status implied by its instances (manual 'complete'/'skipped' is kept). */
  function autoImageStatus(rec) {
    if (rec.status === "complete" || rec.status === "skipped") return rec.status;
    const n = (rec.instances || []).length + Object.values(rec.legacy_points || {}).reduce((a, b) => a + b.length, 0);
    return n ? "in_progress" : "not_started";
  }

  return { imageToScreen, screenToImage, fitView, zoomAt, pan, roundCoord, inBounds, clamp, located,
           nextTarget, autoStatus, missingRequired, hitTest, nextInstanceId, autoImageStatus };
});
