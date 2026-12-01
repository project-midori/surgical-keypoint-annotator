// Takes the annotated screenshots used in the guides (docs/img/). Started by tools/make_screenshots.py.
// Env: PORT (running annotator), OUT (folder for the PNGs), REF (reference_annotations.json), CHROME.
import { spawn } from "node:child_process";
import fs from "node:fs";
import path from "node:path";

const { PORT, OUT, REF, CHROME } = process.env;
const DBG = +PORT + 1, sleep = ms => new Promise(r => setTimeout(r, ms));
const chrome = spawn(CHROME, ["--headless=new", `--remote-debugging-port=${DBG}`, `--user-data-dir=${path.join(OUT, ".prof")}`, "about:blank"], { stdio: "ignore" });
let ws;
try {
  let list;
  for (let i = 0; i < 60; i++) { try { list = await (await fetch(`http://127.0.0.1:${DBG}/json/list`)).json(); if (list.length) break; } catch { } await sleep(200); }
  ws = new WebSocket(list.find(t => t.type === "page").webSocketDebuggerUrl);
  await new Promise(r => ws.onopen = r);
  let id = 0; const pend = new Map(); const errs = [];
  ws.onmessage = e => { const m = JSON.parse(e.data); if (m.id) pend.get(m.id)?.(m);
    if (m.method === "Runtime.exceptionThrown") errs.push(m.params.exceptionDetails.exception?.description);
    if (m.method === "Page.javascriptDialogOpening") send("Page.handleJavaScriptDialog", { accept: true }); };
  const send = (method, params = {}) => new Promise(r => { const i = ++id; pend.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
  const ev = async x => { const r = await send("Runtime.evaluate", { expression: x, returnByValue: true, awaitPromise: true }); if (r.result.exceptionDetails) throw new Error(x + "\n" + JSON.stringify(r.result.exceptionDetails)); return r.result.result.value; };
  const waitFor = async (x, ms = 8000) => { for (let t = 0; t < ms; t += 100) { if (await ev(x)) return true; await sleep(100); } throw new Error("timeout: " + x); };
  const shot = async name => { await sleep(250); const r = await send("Page.captureScreenshot", { format: "png" }); fs.writeFileSync(path.join(OUT, name), Buffer.from(r.result.data, "base64")); console.log("wrote", name); };
  const key = async (k, mods = 0) => { for (const type of ["keyDown", "keyUp"]) await send("Input.dispatchKeyEvent", { type, key: k, modifiers: mods, text: type === "keyDown" && k.length === 1 ? k : undefined, windowsVirtualKeyCode: k === "Escape" ? 27 : k.toUpperCase().charCodeAt(0) }); };
  const scr = (x, y) => ev(`(() => { const r = document.getElementById("overlay").getBoundingClientRect(); const p = LV.imageToScreen(S.view, ${x}, ${y}); return [r.left + p[0], r.top + p[1]]; })()`);
  const click = async (x, y, mods = 0) => { const [sx, sy] = await scr(x, y);
    for (const type of ["mousePressed", "mouseReleased"]) await send("Input.dispatchMouseEvent", { type, x: sx, y: sy, button: "left", clickCount: 1, modifiers: mods }); await sleep(40); };
  const setType = t => ev(`(() => { const s = document.getElementById("typeSel"); s.value = "${t}"; s.dispatchEvent(new Event("change")); })()`);
  const saved = () => waitFor("S.dirty.size === 0 && S.saving.size === 0");
  // numbered red boxes + labels drawn on top of the page (inside the open dialog if there is one)
  await send("Page.addScriptToEvaluateOnNewDocument", { source: `window.__callouts = (items) => {
    document.querySelectorAll(".__co").forEach(e => e.remove());
    const host = document.querySelector("dialog[open]") || document.body;
    const hostR = host === document.body ? { left: 0, top: 0 } : host.getBoundingClientRect();
    for (const it of items) {
      const el = document.querySelector(it.sel); if (!el) { console.error("callout target missing: " + it.sel); continue; }
      const r = el.getBoundingClientRect(), pad = it.pad ?? 4;
      const box = document.createElement("div"); box.className = "__co";
      Object.assign(box.style, { position: "absolute", left: (r.left - hostR.left - pad) + "px", top: (r.top - hostR.top - pad) + "px",
        width: (r.width + 2 * pad) + "px", height: (r.height + 2 * pad) + "px", border: "3px solid #ff2d6f", borderRadius: "10px",
        zIndex: 99999, pointerEvents: "none", boxShadow: "0 0 0 2px rgba(0,0,0,.45)" });
      const tag = document.createElement("div"); tag.className = "__co";
      tag.textContent = it.n + "  " + it.text;
      const pos = it.at || "tl";
      Object.assign(tag.style, { position: "absolute", zIndex: 100000, pointerEvents: "none", background: "#ff2d6f", color: "#fff",
        font: "700 13px Segoe UI, sans-serif", padding: "3px 9px", borderRadius: "999px", whiteSpace: "nowrap", boxShadow: "0 2px 6px rgba(0,0,0,.5)" });
      host.appendChild(box); host.appendChild(tag);
      const tw = tag.offsetWidth, th = tag.offsetHeight;
      let x = r.left - hostR.left - pad, y = r.top - hostR.top - pad - th - 2;
      if (pos === "bl") y = r.bottom - hostR.top + pad + 2;
      if (pos === "tr") x = r.right - hostR.left + pad - tw;
      if (pos === "br") { x = r.right - hostR.left + pad - tw; y = r.bottom - hostR.top + pad + 2; }
      if (pos === "in") { x = r.left - hostR.left + 6; y = r.top - hostR.top + 6; }
      if (pos === "l") { x = r.left - hostR.left - pad - tw - 6; y = r.top - hostR.top; }
      tag.style.left = Math.max(2, x) + "px"; tag.style.top = Math.max(2, y) + "px";
    }
  };` });
  await send("Runtime.enable"); await send("Page.enable");
  await send("Emulation.setDeviceMetricsOverride", { width: 1500, height: 1330, deviceScaleFactor: 1, mobile: false });
  const ref = JSON.parse(fs.readFileSync(REF, "utf8")).images;
  const R = n => ref[`data/images/sample_trays/${n}`].instances;
  const annotate = async (inst, upto) => {
    await setType(inst.instrument_type); await key("Escape"); await key("n");
    const sc = await ev(`S.schemas.get(S.types.get("${inst.instrument_type}").keypoint_schema).keypoints.map(k => k.id)`);
    for (const k of sc.slice(0, upto ?? sc.length)) { const p = inst.keypoints[k]; await click(p.x, p.y, k.endsWith("_2") && sc.includes(k.replace("_2", "_1")) && inst.keypoints[k.replace("_2", "_1")].x === p.x ? 1 : 0); }
  };

  // ---------------------------------------------------------------- 1. main screen
  await send("Page.navigate", { url: `http://127.0.0.1:${PORT}/?dataset=sample_trays&image=data/images/sample_trays/tray_01.png` });
  await waitFor("typeof S !== 'undefined' && S.imgOk");
  for (const inst of R("tray_01.png")) await annotate(inst);
  await ev(`document.getElementById("btnSaveNext").click()`);
  await waitFor("S.path.endsWith('tray_02.png') && S.imgOk");
  const t2 = R("tray_02.png");
  await annotate(t2[1]);
  await annotate(t2[0], 2);                 // second thumb forceps half done: next keypoint highlighted
  await ev(`document.getElementById("ipNotes") && 0`);
  await saved();
  const hover = t2[0].keypoints.tip_a; const [hx, hy] = await scr(hover.x, hover.y);
  await send("Input.dispatchMouseEvent", { type: "mouseMoved", x: hx, y: hy });
  await sleep(200);
  await ev(`window.__callouts([
    {sel: "#dsSel", n: "1", text: "Dataset", at: "bl"},
    {sel: "#imgList", n: "2", text: "Images: green ✓ = saved & done", at: "tl"},
    {sel: "#instSection", n: "3", text: "Instruments in this image · + Add · Delete · Clear all", at: "tl", pad: 2},
    {sel: "#typeSel", n: "4", text: "Instrument type (grouped by category)", at: "tl"},
    {sel: "#subSel", n: "5", text: "Subtype (optional)", at: "bl"},
    {sel: "#instPanel", n: "6", text: "Keypoints: click them in this order", at: "tl", pad: 0},
    {sel: "#visBox", n: "7", text: "Visible / Occluded / Unknown", at: "tl"},
    {sel: ".loc", n: "8", text: "Location: cursor, point, files", at: "tl"},
    {sel: "#counts", n: "9", text: "Count: annotated / expected", at: "tl"},
    {sel: "#saveBar", n: "10", text: "Save · Save & Next", at: "tr", pad: 2},
    {sel: "#btnCfg", n: "11", text: "Manage instrument definitions (classes)", at: "tl"},
    {sel: "#saveStatus", n: "12", text: "Saved?", at: "bl"}
  ])`);
  await shot("01_main_screen.png");
  await ev(`window.__callouts([])`);

  // ---------------------------------------------------------------- 2. categories tab
  await ev(`document.getElementById("btnCfg").click()`);
  await waitFor("document.getElementById('dlgCfg').open");
  await ev(`document.querySelector('#cfgTabs [data-tab=categories]').click()`);
  await sleep(200);
  await ev(`(() => { const rows = [...document.querySelectorAll("#cfgBody table.grid tr")]; const r = rows.find(tr => tr.cells[0] && tr.cells[0].textContent.trim() === "hemostatic_forceps"); r.id = "__hemo"; })()`);
  await ev(`window.__callouts([
    {sel: "#cfgTabs [data-tab=categories]", n: "1", text: "Categories tab", at: "bl"},
    {sel: "#__hemo", n: "2", text: "Sub-category: Parent = Forceps", at: "tl", pad: 2},
    {sel: "#cfgBody [data-a=addCat]", n: "3", text: "+ Category: new main class", at: "bl"},
    {sel: "#cfgSave", n: "4", text: "Save configuration", at: "tl"}
  ])`);
  await shot("02_categories.png");
  await ev(`window.__callouts([])`);

  // ---------------------------------------------------------------- 3. instrument types tab
  await ev(`document.querySelector('#cfgTabs [data-tab=types]').click()`);
  await ev(`(() => { CM.sel.types = CM.W.instrument_types.findIndex(t => t.id === "kelly_forceps"); renderCfg(); })()`);
  await sleep(200);
  await ev(`(() => { const f = document.querySelector("#cfgBody .form"); const lab = [...f.children].find(e => e.textContent === "Subtypes"); lab.nextElementSibling.id = "__subs";
    const k = [...f.children].find(e => e.textContent === "Keypoint schema"); k.nextElementSibling.id = "__schema"; })()`);
  await ev(`window.__callouts([
    {sel: "#cfgBody [data-a=newType]", n: "1", text: "+ New instrument type", at: "tl"},
    {sel: "#cfgBody [data-b$='.category']", n: "2", text: "Its category (main class / sub-category)", at: "tr"},
    {sel: "#__schema", n: "3", text: "Its keypoints (shared or own copy)", at: "tr", pad: 2},
    {sel: "#__subs", n: "4", text: "Subtypes: + Subtype", at: "tr", pad: 2},
    {sel: "#cfgSave", n: "5", text: "Save", at: "tl"}
  ])`);
  await shot("03_instrument_types.png");
  await ev(`window.__callouts([])`);

  // ---------------------------------------------------------------- 4. keypoint schema tab
  await ev(`document.querySelector('[data-a=editSchema]').click()`);
  await ev(`(() => { CM.sel.schemas = CM.W.keypoint_schemas.findIndex(s => s.id === "mayo_scissors"); renderCfg(); })()`);
  await sleep(200);
  await ev(`(() => { document.querySelector("#cfgBody table.grid").id = "__kptable"; })()`);
  await ev(`window.__callouts([
    {sel: "#__kptable", n: "1", text: "Keypoints in click order: name, colour, key, placement rule", at: "tl", pad: 2},
    {sel: "#cfgBody [data-a=kpAdd]", n: "2", text: "+ Keypoint", at: "l"},
    {sel: "#cfgBody [data-b$='.counting_keypoint']", n: "3", text: "Counting keypoint", at: "br"}
  ])`);
  await shot("04_keypoints.png");
  await ev(`window.__callouts([])`);
  await ev(`document.getElementById("cfgClose").click()`);

  // ---------------------------------------------------------------- 5. new class in the annotator
  await setType("kelly_forceps");
  await ev(`(() => { const s = document.getElementById("subSel"); s.value = "curved"; s.dispatchEvent(new Event("change")); })()`);
  await key("Escape");
  await ev(`window.__callouts([
    {sel: "#typeSel", n: "1", text: "New type appears here after F5", at: "tl"},
    {sel: "#subSel", n: "2", text: "with its subtypes", at: "br"},
    {sel: "#instPanel", n: "3", text: "and its keypoints", at: "br", pad: 0}
  ])`);
  await send("Emulation.setDeviceMetricsOverride", { width: 1500, height: 760, deviceScaleFactor: 1, mobile: false });
  await shot("05_new_type_in_annotator.png");
  console.log("page errors:", errs.length ? errs : "none");
} catch (e) {
  console.error("FAILED", e.stack || e);
  process.exitCode = 1;
} finally {
  try { ws && ws.close(); } catch { }
  chrome.kill();
}
