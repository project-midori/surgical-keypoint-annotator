// node tests/test_label_view.js  (also run by tests/test_label_view.py when node is installed)
"use strict";
const assert = require("assert");
const LV = require("../instrument_annotator/static/view.js");

const near = (a, b, eps = 1e-9) => assert.ok(Math.abs(a - b) < eps, `${a} != ${b}`);
let n = 0;
const test = (name, fn) => { fn(); n++; };

test("image <-> screen round trip at any zoom/pan", () => {
  for (const v of [{ z: 1, tx: 0, ty: 0 }, { z: 0.137, tx: 25.5, ty: -310 }, { z: 7.5, tx: -12000, ty: 431 }]) {
    for (const [x, y] of [[0, 0], [4000, 3000], [1234.5, 87.25]]) {
      const [sx, sy] = LV.imageToScreen(v, x, y);
      const [ix, iy] = LV.screenToImage(v, sx, sy);
      near(ix, x, 1e-6); near(iy, y, 1e-6);
    }
  }
});

test("fit view centres the whole image", () => {
  const v = LV.fitView(4000, 3000, 816, 616, 8);
  near(v.z, 0.2);
  const [x0, y0] = LV.imageToScreen(v, 0, 0), [x1, y1] = LV.imageToScreen(v, 4000, 3000);
  near(x0, 8); near(y0, 8); near(x1, 808); near(y1, 608);
  const p = LV.fitView(3072, 4080, 1000, 500, 0);        // portrait in a wide viewer: height limits
  near(p.z, 500 / 4080); near(p.ty, 0); near(p.tx, (1000 - 3072 * p.z) / 2);
  assert.deepStrictEqual(LV.fitView(0, 0, 100, 100), { z: 1, tx: 0, ty: 0 });
});

test("zoom keeps the point under the cursor fixed; pan moves", () => {
  const v = { z: 0.25, tx: 10, ty: 20 }, sx = 333, sy = 222;
  const before = LV.screenToImage(v, sx, sy);
  const z = LV.zoomAt(v, 3, sx, sy);
  near(z.z, 0.75);
  const after = LV.screenToImage(z, sx, sy);
  near(after[0], before[0], 1e-9); near(after[1], before[1], 1e-9);
  assert.strictEqual(LV.zoomAt(v, 1e9, 0, 0).z, 40);       // clamped
  assert.deepStrictEqual(LV.pan(v, 5, -5), { z: 0.25, tx: 15, ty: 15 });
});

test("stored coordinates are full-resolution and independent of display scale", () => {
  // the same physical click at two zoom levels maps to the same stored pixel
  const a = { z: 0.1, tx: 0, ty: 0 }, b = { z: 2, tx: -3000, ty: -1000 };
  const img = [1789.3, 2044.8];
  const pa = LV.screenToImage(a, ...LV.imageToScreen(a, ...img)).map(LV.roundCoord);
  const pb = LV.screenToImage(b, ...LV.imageToScreen(b, ...img)).map(LV.roundCoord);
  assert.deepStrictEqual(pa, pb);
  assert.deepStrictEqual(pa, [1789.3, 2044.8]);
});

test("bounds and clamping", () => {
  assert.ok(LV.inBounds(0, 0, 10, 10) && LV.inBounds(10, 10, 10, 10));
  assert.ok(!LV.inBounds(-0.1, 5, 10, 10) && !LV.inBounds(5, 10.1, 10, 10));
  assert.deepStrictEqual(LV.clamp(-5, 50, 10, 20), [0, 20]);
});

const thumb = { keypoints: [{ id: "base" }, { id: "grip_center" }, { id: "tip_a" }, { id: "tip_b", required: false }] };

test("auto-advance order, unlabelled counts as addressed, status", () => {
  const inst = { keypoints: {}, status: "in_progress" };
  assert.strictEqual(LV.nextTarget(thumb, inst), "base");
  inst.keypoints.base = { x: 1, y: 1, visibility: 2 };
  inst.keypoints.grip_center = { x: null, y: null, visibility: 0 };
  assert.strictEqual(LV.nextTarget(thumb, inst), "tip_a");
  assert.strictEqual(LV.autoStatus(thumb, inst), "in_progress");
  inst.keypoints.tip_a = { x: 3, y: 3, visibility: 1 };
  inst.keypoints.tip_b = { x: 3, y: 3, visibility: 1 };       // closed forceps: coincident tips
  assert.strictEqual(LV.nextTarget(thumb, inst), null);
  assert.strictEqual(LV.autoStatus(thumb, inst), "complete");
  assert.deepStrictEqual(LV.missingRequired(thumb, inst), ["grip_center"]);
  inst.status = "needs_review";
  assert.strictEqual(LV.autoStatus(thumb, inst), "needs_review");
});

test("visibility semantics", () => {
  assert.ok(LV.located({ x: 0, y: 0, visibility: 2 }));
  assert.ok(LV.located({ x: 5, y: 5, visibility: 1 }));
  assert.ok(!LV.located({ x: null, y: null, visibility: 0 }));
  assert.ok(!LV.located({ x: 5, y: 5, visibility: 0 }));
  assert.ok(!LV.located(undefined));
});

test("hit testing picks the nearest within radius in screen pixels", () => {
  const v = { z: 0.5, tx: 0, ty: 0 };
  const items = [{ x: 100, y: 100, id: "a" }, { x: 110, y: 100, id: "b" }, { x: null, y: null, id: "hidden" }];
  assert.strictEqual(LV.hitTest(v, items, 54, 50, 9).id, "b");      // screen (55,50) is b
  assert.strictEqual(LV.hitTest(v, items, 49, 50, 9).id, "a");
  assert.strictEqual(LV.hitTest(v, items, 200, 200, 9), null);
});

test("instance ids are never reused", () => {
  const rec = { next_instance: 3, instances: [{ instance_id: "inst_001" }, { instance_id: "inst_003" }] };
  assert.deepStrictEqual(LV.nextInstanceId(rec), { id: "inst_004", next: 5 });
  assert.deepStrictEqual(LV.nextInstanceId({ instances: [] }), { id: "inst_001", next: 2 });
});

test("image status", () => {
  assert.strictEqual(LV.autoImageStatus({ status: "not_started", instances: [] }), "not_started");
  assert.strictEqual(LV.autoImageStatus({ status: "not_started", instances: [{}] }), "in_progress");
  assert.strictEqual(LV.autoImageStatus({ status: "in_progress", instances: [], legacy_points: { tip: [[1, 2]] } }), "in_progress");
  assert.strictEqual(LV.autoImageStatus({ status: "complete", instances: [] }), "complete");
});

console.log(`label_view.js: ${n} tests passed`);
