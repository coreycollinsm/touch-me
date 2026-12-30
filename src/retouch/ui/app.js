const $ = id => document.getElementById(id);
const KNOBS = [
  ["Skin", [["redness", "Redness"], ["blemishes", "Blemishes"], ["evening", "Skin evening"]]],
  ["Teeth", [["whitening", "Whitening"], ["stains", "Stain evening"]]],
];
const KEYS = KNOBS.flatMap(g => g[1].map(k => k[0]));
const all = n => Object.fromEntries(KEYS.map(k => [k, n]));
const same = (a, b) => KEYS.every(k => a[k] === b[k]);
const clamp = (x, a, b) => Math.min(b, Math.max(a, x));

const S = {
  videos: [], sel: null, next: 0,
  profiles: [{ name: "Natural", builtin: true, v: all(50) }, { name: "Skin only", v: { ...all(50), whitening: 0, stains: 0 } }],
  def: "Natural", shared: { profile: "Natural", v: all(50) },
  view: "side", zoom: 1, pan: [0, 0], wipe: .5, playing: false, running: null, folder: null,
};
const cur = () => S.videos.find(v => v.id === S.sel);
const eff = v => (v && v.own) || S.shared;
const prof = name => S.profiles.find(p => p.name === name);
const frame = v => Math.min(Math.floor(v.t * v.fps + 1e-6), last(v));
const last = v => Math.round(v.dur * v.fps) - 1;
const inClip = v => v.clip && frame(v) >= v.clip[0] && frame(v) <= v.clip[1];
const finished = v => v.status === "done" && same(v.outV, eff(v).v);
const canShow = v => v.who && (finished(v) || inClip(v) || v.frames.has(frame(v)));
const clock = s => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
const waiting = () => S.videos.filter(v => !finished(v) && v.status !== "noface");

/* ---------- queue ---------- */
function addVideo() {
  const src = Fake.pool[S.next % Fake.pool.length];
  const round = Math.floor(S.next++ / Fake.pool.length);
  const v = { ...src, id: "v" + S.next, t: src.dur * .12, own: null, frames: new Set(), clip: null, status: "ready", p: 0 };
  if (round) v.name = v.name.replace(".", `-${round + 1}.`);
  S.videos.push(v); S.sel ??= v.id;
  return v;
}
function pickVideos() {
  const v = addVideo(); select(v.id);
  toast(`Added ${v.name}. The real version opens the Mac file picker here.`);
}
function removeVideo(v) {
  const i = S.videos.indexOf(v); S.videos.splice(i, 1);
  if (S.sel === v.id) S.sel = (S.videos[i] || S.videos[i - 1] || {}).id ?? null;
  S.playing = false; render();
  toast(`Removed ${v.name} from the list`, () => { S.videos.splice(i, 0, v); S.sel = v.id; render(); });
}
function select(id) { S.sel = id; S.playing = false; S.zoom = 1; S.pan = [0, 0]; render(); }

function statusOf(v) {
  if (v.status === "running") return ["", `Retouching, ${Math.floor(v.p * 100)}%`];
  if (v.status === "waiting") return ["", "Waiting"];
  if (v.status === "noface") return ["warn", "No face found, nothing saved"];
  if (v.status === "done") return finished(v) ? ["ok", "Saved"] : ["warn", "Settings changed since saving"];
  if (v.status === "stopped") return ["warn", "Stopped, nothing saved"];
  return ["", v.own ? "Own settings" : "Ready"];
}
function renderList() {
  $("list").replaceChildren(...S.videos.map(v => {
    const li = document.createElement("li"); li.className = "item" + (v.id === S.sel ? " on" : "");
    const b = document.createElement("button"); b.className = "pick"; b.dataset.id = v.id;
    if (v.id === S.sel) b.setAttribute("aria-current", "true");
    const c = document.createElement("canvas"); c.width = c.height = 88;
    const x = c.getContext("2d"), k = 88 / Math.min(v.w, v.h); x.translate((88 - v.w * k) / 2, (88 - v.h * k) / 2); Fake.draw(x, v.w * k, v.h * k, v, v.dur * .12, null);
    const d = document.createElement("div"), [cls, txt] = statusOf(v);
    const n = document.createElement("b"); n.textContent = n.title = v.name;
    const m = document.createElement("small"); m.textContent = `${clock(v.dur)}, 4K, ${v.fps} fps`;
    const s = document.createElement("small"); s.className = cls; s.textContent = txt; s.dataset.st = v.id;
    d.style.minWidth = 0; d.append(n, m, s);
    if (v.status === "running") { const p = document.createElement("progress"); p.value = v.p; p.dataset.pr = v.id; d.append(p); }
    b.append(c, d); b.onclick = () => select(v.id); li.append(b);
    if (!S.running) { const r = document.createElement("button"); r.className = "rm"; r.textContent = "×"; r.setAttribute("aria-label", `Remove ${v.name}`); r.onclick = () => removeVideo(v); li.append(r); }
    return li;
  }));
}

function renderFolder() {
  $("saveNote").textContent = S.folder ? `Results are saved in ${S.folder}` : "Results are saved next to each original.";
  $("outReset").hidden = !S.folder; $("outPick").disabled = $("outReset").disabled = !!S.running;
}
$("outPick").onclick = () => { S.folder = Fake.folder; renderFolder(); toast("Output folder changed. The real version opens the Mac folder picker here."); };
$("outReset").onclick = () => { S.folder = null; renderFolder(); $("outPick").focus(); };

/* ---------- running the queue ---------- */
function startRun() {
  const list = waiting(); if (!list.length) return;
  S.playing = false; S.videos.forEach(v => v.job = null);
  list.forEach(v => { v.status = "waiting"; v.p = 0; v.runV = { ...eff(v).v }; });
  S.running = { list, i: 0 }; list[0].status = "running"; render();
}
function stopRun() {
  S.running.list.forEach(v => { const was = v.status; if (was === "running" || was === "waiting") v.status = v.outV ? "done" : was === "running" ? "stopped" : "ready"; });
  S.running = null; render(); toast("Stopped. Videos that had finished are saved.");
}
function stepRun(dt) {
  const r = S.running, v = r.list[r.i];
  v.p += dt / Fake.videoMs(v);
  if (!v.who && v.p > .5) v.status = "noface";
  else if (v.p >= 1) { v.status = "done"; v.outV = v.runV; }
  else {
    const st = document.querySelector(`[data-st="${v.id}"]`), pr = document.querySelector(`[data-pr="${v.id}"]`);
    if (st) st.textContent = statusOf(v)[1]; if (pr) pr.value = v.p;
    return renderRunText();
  }
  if (++r.i < r.list.length) { r.list[r.i].status = "running"; render(); return; }
  const ok = r.list.filter(x => x.status === "done").length; S.running = null; render();
  toast(`${ok} of ${r.list.length} videos saved`);
}
function renderRunText() {
  const r = S.running, left = r.list.slice(r.i).reduce((m, v) => m + Fake.minutes(v) * (v.status === "running" ? 1 - v.p : 1), 0);
  $("runText").textContent = `Video ${r.i + 1} of ${r.list.length}, ${left < 1 ? "less than a minute" : "about " + Math.ceil(left) + " min"} left`;
  $("runBar").value = (r.i + r.list[r.i].p) / r.list.length;
}
function renderRun() {
  const n = waiting().length;
  if (S.running) {
    $("run").innerHTML = `<span id="runText"></span><progress id="runBar"></progress><button id="stop">Stop</button>`;
    $("stop").onclick = stopRun; renderRunText();
  } else {
    $("run").innerHTML = `<button class="primary" id="go"></button>`;
    $("go").textContent = n === 1 ? "Retouch 1 video" : n ? `Retouch ${n} videos` : S.videos.length ? "Nothing left to retouch" : "Retouch";
    $("go").disabled = !n; $("go").onclick = startRun;
  }
}

/* ---------- settings ---------- */
function buildSliders() {
  $("sliders").innerHTML = KNOBS.map(([g, ks]) => `<h3>${g}</h3>` + ks.map(([k, n]) =>
    `<div class="sl"><div><label for="k-${k}">${n}</label><output id="o-${k}"></output></div><input type="range" id="k-${k}" min="0" max="100"></div>`).join("")).join("");
  KEYS.forEach(k => $("k-" + k).addEventListener("input", e => {
    const v = cur(), s = eff(v); s.v = { ...s.v, [k]: +e.target.value };
    tweak(); renderSettings(); renderList(); renderRun();
  }));
}
function tweak() { const v = cur(); if (v) v.tweakAt = performance.now() + Fake.tweakMs; }
function renderSettings() {
  const v = cur(), s = eff(v), p = prof(s.profile), edited = !same(s.v, p.v), own = !!(v && v.own);
  $("fs").disabled = !!S.running || !v; $("lockNote").hidden = !S.running;
  document.querySelectorAll("[data-scope]").forEach(b => b.setAttribute("aria-pressed", (b.dataset.scope === "own") === own));
  const others = S.videos.filter(x => x.own && x !== v).length;
  $("scopeNote").textContent = own ? "Changes here only affect this video."
    : others ? `Changes affect every video except the ${others} with own settings.` : "Changes here affect every video.";
  $("applyAll").hidden = !own || S.videos.length < 2;
  $("profile").replaceChildren(...S.profiles.map(q => new Option(q.name + (q.name === s.profile && edited ? " (edited)" : "") + (q.name === S.def ? " · default" : ""), q.name, false, q.name === s.profile)));
  const links = [];
  if (edited) { links.push(["Save as new", () => openSave()]); if (!p.builtin) links.push([`Update ${p.name}`, () => { const old = p.v; p.v = { ...s.v }; render(); toast(`Updated ${p.name}`, () => { p.v = old; render(); }); }]); }
  else {
    if (S.def !== p.name) links.push(["Make default", () => { S.def = p.name; render(); toast(`touch-me will start with ${p.name}`); }]);
    if (!p.builtin) links.push(["Delete", () => delProfile(p)]);
  }
  $("profLinks").replaceChildren(...links.map(([t, f]) => { const b = document.createElement("button"); b.type = "button"; b.className = "text"; b.textContent = t; b.onclick = f; return b; }));
  KEYS.forEach(k => { const x = s.v[k], r = $("k-" + k); r.value = x; r.style.setProperty("--v", x + "%"); $("o-" + k).textContent = x || "Off"; });
  $("reset").style.visibility = edited ? "visible" : "hidden";
}
function delProfile(p) {
  const i = S.profiles.indexOf(p), def = S.def, users = [S.shared, ...S.videos.map(v => v.own)].filter(s => s && s.profile === p.name);
  S.profiles.splice(i, 1); users.forEach(s => s.profile = "Natural"); if (def === p.name) S.def = "Natural"; render();
  toast(`Deleted ${p.name}. Slider positions were kept.`, () => { S.profiles.splice(i, 0, p); users.forEach(s => s.profile = p.name); S.def = def; render(); });
}
function openSave() { $("pname").value = ""; $("perr").textContent = ""; $("pdef").checked = false; $("dlg").showModal(); $("pname").focus(); }
$("dlgForm").onsubmit = e => {
  const n = $("pname").value.trim();
  const err = !n ? "Give the profile a name." : S.profiles.some(p => p.name.toLowerCase() === n.toLowerCase()) ? "That name is already used." : "";
  if (err) { e.preventDefault(); $("perr").textContent = err; return; }
  const s = eff(cur()); S.profiles.push({ name: n, v: { ...s.v } }); s.profile = n; if ($("pdef").checked) S.def = n;
  render(); toast(`Saved ${n}`);
};
$("pname").oninput = () => { $("perr").textContent = ""; };
$("pcancel").onclick = () => $("dlg").close();
$("profile").onchange = e => { const s = eff(cur()); s.profile = e.target.value; s.v = { ...prof(s.profile).v }; tweak(); render(); };
$("reset").onclick = () => { const s = eff(cur()); s.v = { ...prof(s.profile).v }; tweak(); render(); };
document.querySelectorAll("[data-scope]").forEach(b => b.onclick = () => {
  const v = cur(); if ((b.dataset.scope === "own") === !!v.own) return;
  if (v.own) { v.kept = v.own; v.own = null; } else v.own = v.kept || { profile: S.shared.profile, v: { ...S.shared.v } };
  tweak(); render();
});
$("applyAll").onclick = () => {
  const old = S.shared, owns = S.videos.map(v => [v, v.own]), s = cur().own;
  S.shared = { profile: s.profile, v: { ...s.v } }; S.videos.forEach(v => v.own = null); render();
  toast("All videos now use these settings", () => { S.shared = old; owns.forEach(([v, o]) => v.own = o); render(); });
};

/* ---------- preview ---------- */
function preview(kind) {
  const v = cur(); if (!v || v.job || S.running) return;
  S.playing = false; v.miss = null;
  const f = frame(v), n = Math.round(2 * v.fps);
  v.job = { kind, f, p: 0, range: [Math.min(f, Math.max(0, last(v) - n)), Math.min(last(v), f + n)] }; render();
}
function stepJob(v, dt) {
  const j = v.job; j.p += dt / (j.kind === "clip" ? Fake.clipMs : Fake.frameMs);
  if (j.p < 1) { const b = $("jobBar"); if (b && v === cur()) b.value = j.p; return; }
  v.job = null;
  if (!v.who) v.miss = j.f;
  else if (j.kind === "clip") { v.clip = j.range; if (v === cur()) { v.t = j.range[0] / v.fps; S.playing = true; } }
  else { v.frames.add(j.f); if (v === cur()) v.t = j.f / v.fps; }
  render();
}
function renderOver() {
  const v = cur(), o = $("over"); if (!v) return;
  const key = [v.id, !!v.job, canShow(v), v.miss === frame(v), !!S.running, S.playing].join(); if (o.dataset.key === key) return; o.dataset.key = key;
  if (v.job) o.innerHTML = `<span>${v.job.kind === "clip" ? "Retouching 2 seconds" : "Retouching this frame"}</span><progress id="jobBar" value="0"></progress>`;
  else if (canShow(v)) o.innerHTML = "";
  else if (v.miss === frame(v)) o.innerHTML = `<span>No face found in this frame</span>`;
  else if (S.running) o.innerHTML = `<span>Previews are paused while the queue runs</span>`;
  else if (S.playing) o.innerHTML = `<span>Not retouched yet</span>`;
  else { o.innerHTML = `<button class="primary">Preview this frame</button>`; o.firstChild.onclick = () => preview("frame"); }
}
function renderMarks() {
  const v = cur(), out = []; if (!v) return;
  if (v.clip) { const i = document.createElement("i"); i.style.left = v.clip[0] / last(v) * 100 + "%"; i.style.width = (v.clip[1] - v.clip[0]) / last(v) * 100 + "%"; i.title = "Previewed clip"; out.push(i); }
  v.frames.forEach(f => { const b = document.createElement("button"); b.style.left = f / last(v) * 100 + "%"; b.setAttribute("aria-label", `Previewed frame at ${clock(f / v.fps)}`); b.onclick = () => seek(f); out.push(b); });
  $("marks").replaceChildren(...out);
}
function fitCanvas(c) {
  const d = devicePixelRatio || 1, w = Math.round(c.clientWidth * d), h = Math.round(c.clientHeight * d);
  if (c.width !== w || c.height !== h) { c.width = w; c.height = h; }
  return [c.getContext("2d"), w, h];
}
function place(v, w, h) {
  const k = Math.min(w / v.w, h / v.h) * S.zoom, iw = v.w * k, ih = v.h * k;
  const mx = Math.max(0, (iw - w) / 2 / iw), my = Math.max(0, (ih - h) / 2 / ih);
  S.pan = [clamp(S.pan[0], -mx, mx), clamp(S.pan[1], -my, my)];
  return [(w - iw) / 2 + S.pan[0] * iw, (h - ih) / 2 + S.pan[1] * ih, iw, ih];
}
function paint(c, v, x0, set, dim) {
  const [g, w, h] = c, [x, y, iw, ih] = place(v, w, h);
  g.save(); g.beginPath(); g.rect(x0, 0, w, h); g.clip();
  g.save(); g.translate(x, y); Fake.draw(g, iw, ih, v, frame(v) / v.fps, set); g.restore();
  if (dim) { g.fillStyle = "rgba(13,13,13,.82)"; g.fillRect(x0, 0, w, h); }
  g.restore();
}
function drawStage() {
  const v = cur(); if (!v) return;
  const shown = canShow(v) && !v.job;
  // Slider changes appear a moment later, as they would in the real version.
  if (!v.tweakAt || performance.now() > v.tweakAt) { v.tweakAt = 0; v.look = { ...eff(v).v }; }
  const b = fitCanvas($("cvB")), wipe = S.view === "wipe", at = shown ? S.wipe : .5;
  b[0].clearRect(0, 0, b[1], b[2]);
  if (wipe) { paint(b, v, 0, null); b[0].clearRect(b[1] * at, 0, b[1], b[2]); }
  else { const a = fitCanvas($("cvA")); a[0].clearRect(0, 0, a[1], a[2]); paint(a, v, 0, null); }
  paint(b, v, wipe ? b[1] * at : 0, shown ? v.look : null, !shown);
  $("wipe").style.left = at * 100 + "%"; $("wipe").setAttribute("aria-valuenow", Math.round(at * 100)); $("wipe").style.visibility = shown ? "" : "hidden";
}
function drawStrip() {
  const v = cur(); if (!v) return;
  const [g, w, h] = fitCanvas($("strip")), n = Math.max(1, Math.ceil(w / (h * (v.w > v.h ? 1.6 : .8)))), cw = w / n;
  g.clearRect(0, 0, w, h);
  for (let i = 0; i < n; i++) {
    const k = Math.max(cw / v.w, h / v.h);
    g.save(); g.beginPath(); g.rect(i * cw, 0, cw - 1, h); g.clip(); g.translate(i * cw + (cw - v.w * k) / 2, (h - v.h * k) / 2); Fake.draw(g, v.w * k, v.h * k, v, v.dur * (i + .5) / n, null); g.restore();
  }
}
function renderTime() {
  const v = cur(); if (!v) return; const f = frame(v);
  $("time").innerHTML = `${clock(f / v.fps)} / ${clock(v.dur)}<span>Frame ${f + 1} of ${last(v) + 1}</span>`;
  $("playhead").style.left = f / last(v) * 100 + "%";
  const t = $("timeline"); t.setAttribute("aria-valuemax", last(v) + 1); t.setAttribute("aria-valuenow", f + 1); t.setAttribute("aria-valuetext", `${clock(f / v.fps)}, frame ${f + 1}`);
  $("play").textContent = S.playing ? "Pause" : "Play";
  $("pvClip").disabled = !!v.job || !!S.running; $("pvFrame").disabled = $("pvClip").disabled || !!canShow(v);
}
function seek(f) { const v = cur(); if (!v) return; S.playing = false; v.t = clamp(f, 0, last(v)) / v.fps; }

function render() {
  $("app").classList.toggle("none", !cur()); $("stage").classList.toggle("wipe-view", S.view === "wipe");
  document.querySelectorAll("[data-view]").forEach(b => b.setAttribute("aria-pressed", b.dataset.view === S.view));
  renderList(); renderFolder(); renderRun(); renderSettings(); renderMarks(); renderTime(); drawStrip();
}
let then = performance.now();
function loop(now) {
  const dt = Math.min(now - then, 250); then = now;
  S.videos.forEach(v => v.job && stepJob(v, dt));
  if (S.running) stepRun(dt);
  const v = cur();
  if (v) {
    if (S.playing) {
      const loopClip = v.clip && !finished(v) && inClip(v); v.t += dt / 1000;
      if (loopClip && v.t * v.fps > v.clip[1]) v.t = v.clip[0] / v.fps;
      if (v.t >= v.dur) v.t = 0;
    }
    renderTime(); renderOver(); drawStage();
    $("zoomFit").textContent = S.zoom === 1 ? "Fit" : Math.round(S.zoom * 100) + "%"; $("stage").classList.toggle("zoomed", S.zoom > 1);
  }
  requestAnimationFrame(loop);
}

/* ---------- pointer and keys ---------- */
function drag(el, move, start) {
  el.addEventListener("pointerdown", e => {
    if (e.button || e.target.closest("button")) return;
    el.setPointerCapture(e.pointerId); if (start) start(e); move(e, 0, 0); let x = e.clientX, y = e.clientY;
    const m = q => { move(q, q.clientX - x, q.clientY - y); x = q.clientX; y = q.clientY; };
    el.addEventListener("pointermove", m);
    const end = () => { el.removeEventListener("pointermove", m); el.removeEventListener("pointerup", end); el.removeEventListener("pointercancel", end); };
    el.addEventListener("pointerup", end); el.addEventListener("pointercancel", end);
  });
}
const across = (e, el) => { const r = el.getBoundingClientRect(); return clamp((e.clientX - r.left) / r.width, 0, 1); };
drag($("timeline"), e => cur() && seek(Math.round(across(e, $("timeline")) * last(cur()))));
drag($("wipe"), e => S.wipe = clamp(across(e, $("paneB")), .02, .98));
for (const id of ["cvA", "cvB"]) {
  drag($(id), (e, dx, dy) => { const v = cur(), c = $(id), k = Math.min(c.clientWidth / v.w, c.clientHeight / v.h) * S.zoom; S.pan = [S.pan[0] + dx / (v.w * k), S.pan[1] + dy / (v.h * k)]; });
  $(id).addEventListener("wheel", e => { e.preventDefault(); zoom(Math.exp(-e.deltaY * (e.ctrlKey ? .01 : .002))); }, { passive: false });
}
const zoom = f => { S.zoom = clamp(S.zoom * f, 1, 8); };
$("zoomIn").onclick = () => zoom(1.5); $("zoomOut").onclick = () => zoom(1 / 1.5); $("zoomFit").onclick = () => { S.zoom = 1; };
document.querySelectorAll("[data-view]").forEach(b => b.onclick = () => { S.view = b.dataset.view; render(); });
$("add").onclick = $("add2").onclick = pickVideos;
$("play").onclick = () => { S.playing = !S.playing; };
$("back").onclick = () => seek(frame(cur()) - 1); $("fwd").onclick = () => seek(frame(cur()) + 1);
$("pvFrame").onclick = () => preview("frame"); $("pvClip").onclick = () => preview("clip");
document.addEventListener("keydown", e => {
  if ($("dlg").open || !cur() || e.metaKey || e.ctrlKey || e.altKey) return;
  const dir = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
  if (e.target === $("wipe") && dir) { S.wipe = clamp(S.wipe + dir * .02, .02, .98); e.preventDefault(); return; }
  if (e.target.matches("input, select")) return;
  if (dir) { seek(frame(cur()) + dir * (e.shiftKey ? 10 : 1)); e.preventDefault(); }
  if (e.key === " " && !e.target.matches("button")) { S.playing = !S.playing; e.preventDefault(); }
});

let toastTimer;
function toast(text, undo) {
  const t = $("toast"); t.textContent = text; clearTimeout(toastTimer);
  if (undo) { const b = document.createElement("button"); b.textContent = "Undo"; b.onclick = () => { t.classList.remove("on"); undo(); }; t.append(b); }
  t.classList.add("on"); toastTimer = setTimeout(() => t.classList.remove("on"), 5000);
}

addVideo(); addVideo(); addVideo(); addVideo();
cur().frames.add(frame(cur()));
buildSliders(); render(); addEventListener("resize", drawStrip); requestAnimationFrame(loop);
