// End-to-end UI test: drives headless Chrome over the DevTools protocol (node >= 22, no npm packages)
// against a running label_server. Started by tests/run_browser_e2e.py, which builds a throw-away repo.
// Env: E2E_ROOT (served repo root), E2E_PORT, E2E_OUT (screenshots), CHROME (browser executable).
import { spawn } from "node:child_process";
import fs from "node:fs";
import path from "node:path";

const ROOT = process.env.E2E_ROOT, OUT = process.env.E2E_OUT || ROOT;
const PORT = +process.env.E2E_PORT, DBG = PORT + 1;
const CHROME = process.env.CHROME;
const SCR = OUT;
const URL0 = `http://127.0.0.1:${PORT}/`;
const sleep = ms => new Promise(r => setTimeout(r, ms));
const results = [];
const check = (name, cond, extra = "") => { results.push([cond ? "PASS" : "FAIL", name, extra]); console.log(cond ? "PASS" : "FAIL", name, extra); };

const chrome = spawn(CHROME, ["--headless=new", `--remote-debugging-port=${DBG}`, `--user-data-dir=${path.join(OUT, "chrome-profile")}`,
  "--window-size=1500,950", "--no-first-run", "--no-default-browser-check", "about:blank"], { stdio: "ignore" });
let ws;
try {
  let list;
  for (let i = 0; i < 50; i++) { try { list = await (await fetch(`http://127.0.0.1:${DBG}/json/list`)).json(); if (list.length) break; } catch { } await sleep(200); }
  const page = list.find(t => t.type === "page");
  ws = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise(r => ws.onopen = r);
  let id = 0; const pending = new Map(); const errors = []; const dialogs = [];
  ws.onmessage = ev => {
    const m = JSON.parse(ev.data);
    if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id); return; }
    if (m.method === "Runtime.exceptionThrown") errors.push(m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text);
    if (m.method === "Runtime.consoleAPICalled" && m.params.type === "error") errors.push(m.params.args.map(a => a.value ?? a.description).join(" "));
    if (m.method === "Page.javascriptDialogOpening") { dialogs.push(m.params.message); send("Page.handleJavaScriptDialog", { accept: true }); }
  };
  const send = (method, params = {}) => new Promise(r => { const i = ++id; pending.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
  const ev = async expr => { const r = await send("Runtime.evaluate", { expression: expr, returnByValue: true, awaitPromise: true }); if (r.result.exceptionDetails) throw new Error(expr + ": " + JSON.stringify(r.result.exceptionDetails)); return r.result.result.value; };
  const waitFor = async (expr, ms = 8000) => { for (let t = 0; t < ms; t += 100) { if (await ev(expr)) return true; await sleep(100); } return false; };
  const shot = async name => { const r = await send("Page.captureScreenshot", { format: "png" }); fs.writeFileSync(path.join(SCR, name), Buffer.from(r.result.data, "base64")); };
  const key = async (k, mods = 0, code) => {
    const vk = { Enter: 13, Delete: 46, Escape: 27, Tab: 9 }[k] || (k.length === 1 ? k.toUpperCase().charCodeAt(0) : 0);
    const text = k.length === 1 ? k : undefined;
    await send("Input.dispatchKeyEvent", { type: "keyDown", key: k, code: code || k, modifiers: mods, windowsVirtualKeyCode: vk, text });
    await send("Input.dispatchKeyEvent", { type: "keyUp", key: k, code: code || k, modifiers: mods, windowsVirtualKeyCode: vk });
  };
  const scr = async (x, y) => ev(`(() => { const r = document.getElementById("overlay").getBoundingClientRect(); const [sx, sy] = LV.imageToScreen(S.view, ${x}, ${y}); return [r.left + sx, r.top + sy]; })()`);
  const click = async (x, y, mods = 0) => {   // image coords
    const [sx, sy] = await scr(x, y);
    await send("Input.dispatchMouseEvent", { type: "mouseMoved", x: sx, y: sy, modifiers: mods });
    await send("Input.dispatchMouseEvent", { type: "mousePressed", x: sx, y: sy, button: "left", clickCount: 1, modifiers: mods });
    await send("Input.dispatchMouseEvent", { type: "mouseReleased", x: sx, y: sy, button: "left", clickCount: 1, modifiers: mods });
    await sleep(30);
  };
  const drag = async (x0, y0, x1, y1) => {
    const [a, b] = await scr(x0, y0), [c, d] = await scr(x1, y1);
    await send("Input.dispatchMouseEvent", { type: "mousePressed", x: a, y: b, button: "left", clickCount: 1 });
    for (let i = 1; i <= 5; i++) await send("Input.dispatchMouseEvent", { type: "mouseMoved", x: a + (c - a) * i / 5, y: b + (d - b) * i / 5, button: "left", buttons: 1 });
    await send("Input.dispatchMouseEvent", { type: "mouseReleased", x: c, y: d, button: "left", clickCount: 1 });
  };
  const disk = () => JSON.parse(fs.readFileSync(path.join(ROOT, "data/labels/instances.json"), "utf8"));
  const saved = () => waitFor("S.dirty.size === 0 && S.saving.size === 0", 6000);

  await send("Runtime.enable"); await send("Page.enable");
  await send("Emulation.setDeviceMetricsOverride", { width: 1500, height: 950, deviceScaleFactor: 1, mobile: false });
  await send("Page.navigate", { url: URL0 + "?dataset=e2e&image=data/photos/t/2_a.png" });
  check("page loads and image decodes", await waitFor("typeof S !== 'undefined' && S.rec && S.imgOk"));
  check("image size from file", (await ev("[S.imgW, S.imgH, S.rec.width]")).join() === "1200,900,1200");
  check("default type = dataset default", (await ev("S.typeId")) === "ring_handled_forceps");
  await shot("01_loaded.png");

  // ---- ring forceps instance: N, handle, tip; auto-advance + auto-next
  await key("n");
  await click(300, 200); await click(320, 700);
  let st = await ev("({n: S.rec.instances.length, inst: S.rec.instances[0], pending: S.pending})");
  check("ring instance with handle then tip (configured order)", st.n === 1 && Math.abs(st.inst.keypoints.handle.x - 300) < 2 && Math.abs(st.inst.keypoints.tip.y - 700) < 2, JSON.stringify(st.inst.keypoints));
  check("instance complete + auto-next pending", st.inst.status === "complete" && st.pending === true);
  check("saved to server", await saved());
  check("status pill says Saved", (await ev("document.getElementById('saveStatus').textContent")) === "Saved");
  let d = disk(); check("server file has instance + rev", d.images["data/photos/t/2_a.png"].instances.length === 1 && d.images["data/photos/t/2_a.png"].rev === 1 && d.schema_version === "2.0");

  // ---- thumb forceps: switch type, 4 keypoints, closed tips via Alt+click, occluded via Shift+click
  await ev(`(() => { const s = document.getElementById("typeSel"); s.value = "thumb_forceps"; s.dispatchEvent(new Event("change")); })()`);
  await key("Escape"); await key("n");
  await click(600, 150); await click(620, 400, 8 /*shift*/); await click(640, 700); await click(640, 700, 1 /*alt*/);
  st = await ev("S.rec.instances[1]");
  check("thumb instance 4 kps", st && Object.keys(st.keypoints).join() === "base,grip_center,tip_a,tip_b", JSON.stringify(st && st.keypoints));
  check("shift+click => occluded (v=1)", st.keypoints.grip_center.visibility === 1);
  check("alt+click => coincident tips allowed", st.keypoints.tip_a.x === st.keypoints.tip_b.x && st.keypoints.tip_a.y === st.keypoints.tip_b.y);
  check("instance ids unique", st.instance_id === "inst_002");
  check("big count shows annotated / expected", (await ev("document.querySelector('#counts .big').textContent.trim()")) === "2 / 2");
  await ev("selectInstance('inst_002')");
  check("keypoint checklist numbered with check marks",
    (await ev("[...document.querySelectorAll('#instPanel .kprow')].map(r => r.querySelector('.nm').firstChild.textContent.split(' ·')[0].trim() + (r.querySelector('.state').textContent.trim() || '-')).join('|')")) === "1. Base✓|2. Grip centre◐|3. Tip A✓|4. Tip B✓");
  await ev("selectInstance('inst_002', 'base')");
  await ev(`document.querySelector('#visBox [data-vis="1"]').click()`);
  check("Visibility control: Occluded on selected keypoint", (await ev("S.rec.instances[1].keypoints.base.visibility")) === 1);
  await ev(`document.querySelector('#visBox [data-vis="2"]').click()`);
  check("Visibility control: back to Visible", (await ev("S.rec.instances[1].keypoints.base.visibility")) === 2);
  check("instance list labels like 'Thumb forceps #2'", (await ev("[...document.querySelectorAll('#instList .nm')].map(e => e.textContent.trim()).join('|')")) === "Ring-handled forceps #1|Thumb forceps #2");
  await key("Escape"); await key("n");

  // ---- third thumb: base, then U for unlabelled grip, then tips
  await click(900, 150); await key("u"); await click(880, 700); await click(930, 710);
  st = await ev("S.rec.instances[2]");
  check("U marks keypoint unlabelled with null coords", st.keypoints.grip_center.visibility === 0 && st.keypoints.grip_center.x === null, JSON.stringify(st.keypoints));
  check("auto-advance skipped to tips after U", Math.abs(st.keypoints.tip_a.x - 880) < 2 && Math.abs(st.keypoints.tip_b.x - 930) < 2);
  await shot("02_annotated.png");

  // ---- clicking an existing keypoint selects it (no delete), drag moves it
  await key("Escape");
  await click(600, 150);
  st = await ev("({sel: S.selInst, kp: S.selKp, n: S.rec.instances.length, base: S.rec.instances[1].keypoints.base})");
  check("click on keypoint selects, does not delete", st.sel === "inst_002" && st.kp === "base" && st.n === 3 && Math.abs(st.base.x - 600) < 2);
  await drag(600, 150, 610, 170);
  st = await ev("S.rec.instances[1].keypoints.base");
  check("drag moves keypoint (full-res coords)", Math.abs(st.x - 610) < 1.5 && Math.abs(st.y - 170) < 1.5, JSON.stringify(st));

  // ---- zoom must not change stored coordinates; clicking at zoom stores full-res coords
  await ev("zoomBy(3.5, ...LV.imageToScreen(S.view, 1000, 300))");
  await key("Escape"); await key("n");
  await click(1000.4, 300.6);
  st = await ev("S.rec.instances[3].keypoints.base");
  check("placement while zoomed stores image coords", Math.abs(st.x - 1000.4) < 0.5 && Math.abs(st.y - 300.6) < 0.5, JSON.stringify(st));
  await key("0");
  // keypoint shortcut: '4' targets tip_b directly
  await key("4"); await click(1050, 650);
  st = await ev("S.rec.instances[3].keypoints");
  check("configurable shortcut targets keypoint", st.tip_b && Math.abs(st.tip_b.x - 1050) < 2 && !st.grip_center, JSON.stringify(st));

  // ---- undo / redo
  await key("z", 2 /*ctrl*/);
  check("undo removes last keypoint", !(await ev("'tip_b' in S.rec.instances[3].keypoints")));
  await key("y", 2);
  check("redo restores it", await ev("'tip_b' in S.rec.instances[3].keypoints"));

  // ---- Delete clears keypoint, Shift+Delete deletes instance with confirm
  await ev("selectInstance('inst_004', 'tip_b')");
  await key("Delete");
  check("Delete clears selected keypoint only", await ev("S.rec.instances.length === 4 && !('tip_b' in S.rec.instances[3].keypoints)"));
  const nd = dialogs.length;
  await key("Delete", 8);
  check("Shift+Delete asks then deletes instance", dialogs.length === nd + 1 && (await ev("S.rec.instances.length")) === 3, dialogs.at(-1));
  check("saved after edits", await saved());
  const vis = await ev("S.issues.get(S.path).map(i => i.code)");
  check("server validation: count mismatch (3 vs 2) + missing required", vis.includes("count_mismatch") && vis.includes("missing_required_keypoint"), vis.join(","));

  // ---- legacy image: diamonds, attach legacy point, one-instance-per-handle
  await key("d");
  check("next image is the legacy one", await waitFor("S.path === 'data/photos/t/3_b_spread.png' && S.imgOk"));
  check("legacy points present, unassociated", (await ev("S.rec.instances.length + ':' + S.rec.legacy_points.handle.length")) === "0:3");
  check("arrangement from metadata rule", (await ev("S.rec.arrangement")) === "spread_out");
  await ev(`(() => { const s = document.getElementById("typeSel"); s.value = "ring_handled_forceps"; s.dispatchEvent(new Event("change")); })()`);
  await shot("03_legacy.png");
  await ev(`document.querySelector("[data-l2i=handle]").click()`);
  st = await ev("({n: S.rec.instances.length, st: S.rec.instances.map(i => i.status), left: S.rec.legacy_points})");
  check("one needs_review instance per legacy handle; tips stay", st.n === 3 && st.st.every(s => s === "needs_review") && st.left.tip.length === 3 && !st.left.handle, JSON.stringify(st));
  await ev("selectInstance('inst_002')");
  await key("1");                               // tip shortcut (legacy-compatible key)
  await click(400, 1050);                       // click on the legacy tip diamond => attach
  st = await ev("({tip: S.rec.instances[1].keypoints.tip, left: S.rec.legacy_points.tip.length, src: S.rec.instances[1].source})");
  check("clicking a legacy point attaches it to the instance", st.tip && st.tip.x === 400 && st.tip.y === 1050 && st.left === 2 /* exact: legacy coords adopted */, JSON.stringify(st));
  check("saved", await saved());
  await shot("04_legacy_assoc.png");

  // ---- recovery: a local copy newer than server is offered, never auto-applied
  await ev(`(() => { const p = "data/photos/t/2_a.png"; const r = JSON.parse(JSON.stringify(S.ann.images[p])); r.instances = []; localStorage.setItem("sia:recovery:e2e:" + p, JSON.stringify({base_rev: S.ann.images[p].rev, saved_at: new Date().toISOString(), record: r})); })()`);
  await key("a");
  await waitFor("S.path === 'data/photos/t/2_a.png'");
  st = await ev("({banner: !document.getElementById('banner').hidden, text: document.getElementById('banner').textContent, n: S.rec.instances.length})");
  check("recovery offered, not applied", st.banner && /Unsaved changes/.test(st.text) && st.n === 3, st.text.slice(0, 80));
  await ev(`document.getElementById("rcDiscard").click()`);
  await ev(`(() => { const p = "data/photos/t/2_a.png"; const r = JSON.parse(JSON.stringify(S.ann.images[p])); r.instances = []; localStorage.setItem("sia:recovery:e2e:" + p, JSON.stringify({base_rev: 0, saved_at: new Date().toISOString(), record: r})); })()`);
  await ev("show(S.idx)");
  st = await ev("document.getElementById('banner').textContent");
  check("stale recovery (older base rev) not applied, flagged", /older/.test(st) && (await ev("S.rec.instances.length")) === 3);
  await ev(`document.getElementById("rcDiscard").click()`);
  check("banner really hides after Discard", (await ev("getComputedStyle(document.getElementById('banner')).display")) === "none");
  check("discard removes the local copy", (await ev("localStorage.getItem('sia:recovery:e2e:data/photos/t/2_a.png')")) === null);

  // ---- conflict: another writer bumps the rev, our next save gets 409 and a dialog
  await fetch(`http://127.0.0.1:${PORT}/api/images/save`, { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ dataset: "e2e", path: "data/photos/t/2_a.png", base_rev: d.images["data/photos/t/2_a.png"].rev + 3, record: {} }) }).catch(() => { });
  const serverRec = disk().images["data/photos/t/2_a.png"];
  const other = JSON.parse(JSON.stringify(serverRec)); other.notes = "edited by someone else";
  const r409 = await (await fetch(`http://127.0.0.1:${PORT}/api/images/save`, { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ dataset: "e2e", path: "data/photos/t/2_a.png", base_rev: serverRec.rev, record: other }) })).json();
  await ev("selectInstance('inst_001', 'tip')"); await key("o");
  check("conflict dialog shown on stale save", await waitFor("document.getElementById('dlgConflict').open", 5000));
  await shot("05_conflict.png");
  await ev(`document.getElementById("cfServer").click()`);
  check("use-server keeps the other edit", (await ev("S.rec.notes")) === "edited by someone else" && disk().images["data/photos/t/2_a.png"].notes === "edited by someone else");

  // ---- instrument manager: create a new type with its own 3-keypoint schema through the UI
  await ev(`document.getElementById("btnCfg").click()`);
  await ev(`document.querySelector('[data-a=newType]').click()`);
  await ev(`(() => { const set = (sel, v) => { const e = document.querySelector(sel); e.value = v; e.dispatchEvent(new Event("input", {bubbles:true})); e.dispatchEvent(new Event("change", {bubbles:true})); };
    const i = CM.W.instrument_types.length - 1;
    set('[data-b="instrument_types.' + i + '.id"]', "e2e_scissors"); set('[data-b="instrument_types.' + i + '.name"]', "Mayo scissors");
    set('[data-b="instrument_types.' + i + '.category"]', "scissors"); })()`);
  await ev(`document.querySelector('[data-a=forkSchema]').click()`);
  await shot("06_cfg_schema.png");
  await ev(`document.querySelector('[data-a=editSchema]') ? 0 : 0`);
  await ev(`(() => { CM.tab = "schemas"; CM.sel.schemas = CM.W.keypoint_schemas.findIndex(s => s.id === "e2e_scissors"); renderCfg(); })()`);
  await ev(`document.querySelector('[data-a=kpAdd]').click()`);
  await shot("07_cfg_schemas_tab.png");
  await ev(`document.getElementById("cfgSave").click()`);
  check("config saved with new type + schema", await waitFor("S.types.has('e2e_scissors') && S.schemas.get('e2e_scissors').keypoints.length === 3 && S.types.get('e2e_scissors').category === 'scissors'", 4000), await ev("document.getElementById('cfgMsg').textContent"));
  // structural edit of a used schema -> version bump, instances keep old version
  await ev(`(() => { CM.tab = "schemas"; CM.sel.schemas = CM.W.keypoint_schemas.findIndex(s => s.id === "thumb_forceps"); renderCfg(); })()`);
  await ev(`document.querySelectorAll('[data-a=kpDown]')[1].click()`);
  await ev(`document.getElementById("cfgSave").click()`);
  await waitFor("S.schemas.get('thumb_forceps').version === 2", 4000);
  const msg = await ev("document.getElementById('cfgMsg').textContent");
  check("structural change bumps schema version and reports old instances", /thumb_forceps v1 → v2/.test(msg) && /stay on v1/.test(msg), msg);
  await ev("renderCfg()");
  await shot("08_cfg_bump.png");
  await ev(`document.querySelector('[data-a=migrate]').click()`);
  check("explicit migration moves instances to v2", await waitFor("Object.values(S.ann.images).every(r => r.instances.every(i => i.keypoint_schema !== 'thumb_forceps' || i.schema_version === 2))", 5000));
  await ev(`document.getElementById("cfgClose").click()`);

  // new type usable immediately
  await ev(`(() => { const s = document.getElementById("typeSel"); s.value = "e2e_scissors"; s.dispatchEvent(new Event("change")); })()`);
  await key("Escape"); await key("n"); await click(100, 100); await click(150, 150); await click(200, 200);
  check("new type annotates with its own schema", (await ev("S.rec.instances.at(-1).instrument_type + ':' + Object.keys(S.rec.instances.at(-1).keypoints).length")) === "e2e_scissors:3");
  check("saved", await saved());

  // ---- export dialog + legacy export download through the API
  await ev(`document.getElementById("btnExport").click()`);
  await shot("09_export.png");
  await ev(`document.getElementById("dlgExport").close()`);
  const leg = await (await fetch(`http://127.0.0.1:${PORT}/api/export?dataset=e2e&format=legacy&types=ring_handled_forceps`)).json();
  check("legacy export has handle/tip arrays", Array.isArray(leg["data/photos/t/2_a.png"].handle) && leg["data/photos/t/3_b_spread.png"].tip.length === 3, JSON.stringify(leg["data/photos/t/3_b_spread.png"]));
  const coco = await (await fetch(`http://127.0.0.1:${PORT}/api/export?dataset=e2e&format=coco`)).json();
  check("coco export: one category per instrument type", coco.categories.length === (await ev("S.cfg.instrument_types.length")) && coco.annotations.length > 0, coco.categories.map(c => c.name).join(","));

  // ---- validate dialog, help dialog, image metadata
  await ev(`document.getElementById("btnValidate").click()`);
  await waitFor("document.querySelectorAll('#valBody tr').length > 1", 4000);
  await shot("10_validate.png");
  await ev(`document.getElementById("dlgValidate").close()`);
  await ev(`document.getElementById("metaBox").open = true`); await sleep(100);
  await ev(`(() => { const e = document.getElementById("mExp"); e.value = "4"; e.dispatchEvent(new Event("change")); })()`);
  check("expected count override saved", await saved() && disk().images["data/photos/t/2_a.png"].expected_count === 4 && disk().images["data/photos/t/2_a.png"].expected_count_source === "manual");
  await key("?"); await shot("11_help.png"); await ev(`document.getElementById("dlgHelp").close()`);

  // ---- Location panel + Clear all
  await ev(`show(S.images.findIndex(m => m.path === "data/photos/t/2_a.png"))`);
  await waitFor("S.imgOk", 4000);
  const [mx, my] = await scr(500, 400);
  await send("Input.dispatchMouseEvent", { type: "mouseMoved", x: mx, y: my });
  check("Location shows the cursor position in image pixels", /^x 50\d, y 40\d px$|^x 49\d, y 39\d px$|^x 50\d, y 39\d px$|^x 49\d, y 40\d px$/.test(await ev("document.getElementById('locCursor').textContent")), await ev("document.getElementById('locCursor').textContent"));
  await ev("selectInstance('inst_001', 'handle')");
  check("Location shows the selected keypoint", /^Handle: x \d+, y \d+$/.test(await ev("document.getElementById('locSel').textContent")), await ev("document.getElementById('locSel').textContent"));
  check("Location shows the full JSON path", (await ev("document.getElementById('locJson').textContent")).replaceAll(String.fromCharCode(92), "/").endsWith("data/labels/instances.json"));
  check("keypoint rows show coordinates", /\(\d+, \d+\)/.test(await ev("document.querySelector('#instPanel .kprow .xy').textContent")));
  const before = await ev("S.rec.instances.length");
  await ev(`document.getElementById("btnClearAll").click()`);
  check("Clear all removes every instance (after confirming)", (await ev("S.rec.instances.length")) === 0 && dialogs.at(-1).startsWith(`Remove all ${before} instance`));
  await key("z", 2);
  check("Clear all can be undone", (await ev("S.rec.instances.length")) === before);
  await saved();

  // ---- explicit Save, Save & Next, green check, persistence after closing
  await ev(`show(S.images.findIndex(m => m.path === "data/photos/t/2_a.png"))`);
  check("save bar names the JSON file", (await ev("document.getElementById('saveWhere').textContent")) === "Saving to data/labels/instances.json");
  await ev(`document.getElementById("btnSave").click()`);
  check("Save button: all saved", await saved() && (await ev("document.getElementById('saveStatus').textContent")) === "Saved");
  await ev(`document.getElementById("btnSaveNext").click()`);
  check("Save & Next moves to the next unfinished image", await waitFor("S.path === 'data/photos/t/3_b_spread.png'", 5000));
  check("image written to JSON as complete", disk().images["data/photos/t/2_a.png"].status === "complete");
  check("left list shows a green check for it", await ev(`(() => { const row = document.querySelector('#imgList [data-i="0"]'); const m = row.querySelector('.mark'); return m.textContent === "✓" && getComputedStyle(m).color === "rgb(34, 197, 94)"; })()`));
  const nInst = disk().images["data/photos/t/2_a.png"].instances.length;
  await ev("window.__beforeReload = 1");
  await send("Page.navigate", { url: URL0 + "?dataset=e2e" });            // like closing and reopening the page
  await waitFor("!window.__beforeReload && typeof S !== 'undefined' && S.rec && S.ann && S.images.length", 10000);
  check("after reopening: starts at the first unfinished image", (await ev("S.path")) === "data/photos/t/3_b_spread.png");
  check("after reopening: annotations and check mark are still there",
    (await ev("S.ann.images['data/photos/t/2_a.png'].status + ':' + S.ann.images['data/photos/t/2_a.png'].instances.length")) === `complete:${nInst}`
    && (await ev(`document.querySelector('#imgList [data-i="0"] .mark').textContent`)) === "✓");

  // ---- dataset switch
  await ev(`(() => { const s = document.getElementById("dsSel"); s.value = "second"; s.dispatchEvent(new Event("change")); })()`);
  check("dataset selector switches dataset", await waitFor("S.ds.id === 'second' && S.images.length === 1 && S.rec.instances.length === 0", 5000));
  await shot("12_second_dataset.png");

  check("no JS errors in the page", errors.length === 0, errors.join(" | "));
} catch (e) {
  console.log("FAIL exception", e.stack || e);
  results.push(["FAIL", "exception", String(e)]);
} finally {
  try { ws && ws.close(); } catch { }
  chrome.kill();
  const f = results.filter(r => r[0] === "FAIL").length;
  console.log(`\n${results.length - f}/${results.length} checks passed`);
  process.exit(f ? 1 : 0);
}
