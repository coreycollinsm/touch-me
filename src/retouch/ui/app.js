const $ = id => document.getElementById(id);
const KNOBS = [
  ["Picture", [["light", "Light"], ["color", "Color"], ["pop", "Subject pop"]]],
  ["Skin", [["redness", "Redness"], ["blemishes", "Blemishes"], ["evening", "Skin evening"]]],
  ["Teeth", [["whitening", "Whitening"], ["stains", "Stain evening"]]],
];
const KEYS = KNOBS.flatMap(g => g[1].map(k => k[0]));
const same = (a, b) => KEYS.every(k => a[k] === b[k]) && sameCaptions(a.captions, b.captions);
const clamp = (x, a, b) => Math.min(b, Math.max(a, x));

const S = {
  session: "", videos: [], sel: null, profiles: [], def: "", shared: null,
  view: "side", zoom: 1, pan: [0, 0], wipe: .5, folder: null,
  running: false, left: null, queue: {}, saved: {}, moving: 0,
};
const cur = () => S.videos.find(v => v.id === S.sel);
const eff = v => (v && v.own) || S.shared;
const prof = name => S.profiles.find(p => p.name === name) || S.profiles[0];
const last = v => Math.max(0, v.n - 1);
const isSaved = v => !!S.saved[v.id] && same(S.saved[v.id].v, eff(v).v) && (!eff(v).v.captions.on || !v.cap || v.cap.mark === S.saved[v.id].words);
const lookKey = v => (isSaved(v) ? S.saved[v.id].output + " " : "") + KEYS.map(k => eff(v).v[k]).join();
const wanted = v => isSaved(v) || v.frames.has(v.f);
const inClip = v => !!v.clip && v.clip.key === lookKey(v) && v.f >= v.clip.first && v.f < v.clip.first + v.clip.count;
const queued = v => S.queue[v.id] || {};
const toDo = () => S.videos.filter(v => v.n && !v.broken && !isSaved(v) && queued(v).status !== "noface");
const clock = s => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

/* ---------- talking to the engine ---------- */
async function call(path, data) {
  let r;
  try {
    r = await fetch("/api/" + path, data && { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) });
  } catch {
    toast("touch-me isn't running anymore. Type touchme in Terminal to start it again.", null, true);
    throw new Error("stopped");
  }
  if (r.ok) return r;
  const { error } = await r.json(); toast(error); throw new Error(error);
}
const post = async (path, data = {}) => (await call(path, data)).json();
const picture = async r => createImageBitmap(await r.blob());

// Keeps the most recent pictures; 4K ones take a lot of memory.
class Pictures extends Map {
  put(k, v) { this.delete(k); this.set(k, v); if (this.size > 12) this.delete(this.keys().next().value); }
}
const originals = new Pictures(), looks = new Pictures();
const at = v => `${v.id}/${v.f}`;

let busyUntil = 0, loading = false, retouching = false, moved = 0;
/* Fetches whatever the current frame still needs, one thing at a time. */
async function fill() {
  const v = cur(); if (!v || !v.n) return;
  fillCaptions(v);
  if (!loading && !playing && !originals.has(at(v)) && performance.now() - moved > 80 && v.failed !== v.f) {
    loading = true; const k = at(v), f = v.f;
    try { originals.put(k, await picture(await call(`frame?id=${v.id}&n=${f}`))); } catch { v.failed = f; }
    loading = false; dirty = true;
  }
  const saved = isSaved(v);
  if (!retouching && !playing && wanted(v) && (saved || !S.running) && !(saved && v.failed === v.f) && (looks.get(at(v)) || {}).key !== lookKey(v)) {
    retouching = true; const k = at(v), f = v.f, key = lookKey(v);
    try {
      if (saved) looks.put(k, { key, box: [0, 0, v.w, v.h], image: await picture(await call(`frame?id=${v.id}&n=${f}&saved=1`)) });
      else {
      const r = await call("preview", { id: v.id, n: f, settings: eff(v).v }), box = r.headers.get("X-Box");
      if (box) looks.put(k, { key, box: box.split(",").map(Number), image: await picture(r) });
      else { v.frames.delete(f); v.noface.add(f); renderMarks(); }
      }
    } catch { v.frames.delete(f); if (saved) v.failed = f; renderMarks(); }
    retouching = false; dirty = true;
  }
}

/* What survives a page reload, for as long as touch-me keeps running. */
function remember() {
  sessionStorage.setItem("touchme", JSON.stringify({ session: S.session, sel: S.sel, view: S.view, shared: S.shared,
    videos: S.videos.map(v => ({ id: v.id, own: v.own, f: v.f, frames: [...v.frames] })) }));
}
function useState(st) { S.profiles = st.profiles; S.def = st.default; S.folder = st.folder; useProgress(st); }
function useProgress(p) { S.running = p.running; S.left = p.left; S.saved = p.saved; S.moving = p.moving; S.queue = Object.fromEntries(p.queue.map(q => [q.id, q])); }

/* ---------- queue ---------- */
function addVideo(info, old = {}) {
  const v = { ...info, n: 0, f: old.f || 0, own: old.own || null, frames: new Set(old.frames), noface: new Set() };
  S.videos.push(v); S.sel ??= v.id; openStrip(v);
  return v;
}
async function openStrip(v) {
  try {
    const r = await call("strip?id=" + v.id);
    v.thumbs = +r.headers.get("X-Thumbs"); v.strip = await picture(r); v.n = +r.headers.get("X-Frames"); v.f = Math.min(v.f, last(v));
  } catch { v.broken = true; }
  render();
}
async function pickVideos() {
  $("add").disabled = $("add2").disabled = true;
  try {
    const { added, problems } = await post("add"), vs = added.map(i => addVideo(i));
    if (vs.length) select(vs[0].id);
    if (problems.length) toast(problems.join(" "));
  } finally { $("add").disabled = $("add2").disabled = false; }
}
function removeVideo(v) {
  stopFilm(); const i = S.videos.indexOf(v); S.videos.splice(i, 1);
  if (S.sel === v.id) S.sel = (S.videos[i] || S.videos[i - 1] || {}).id ?? null;
  render();
  const gone = setTimeout(() => post("remove", { id: v.id }), 6000);
  toast(`Removed ${v.name} from the list`, () => { clearTimeout(gone); S.videos.splice(i, 0, v); select(v.id); });
}
function select(id) { stopFilm(); S.sel = id; S.zoom = 1; S.pan = [0, 0]; render(); }

function statusOf(v) {
  if (v.broken) return ["warn", "Can't be opened"];
  if (!v.n) return ["", "Opening"];
  const q = queued(v);
  if (q.status === "running") return ["", `Retouching, ${Math.floor(q.p * 100)}%`];
  if (q.status === "waiting") return ["", "Waiting"];
  if (isSaved(v)) return ["ok", "Saved"];
  if (q.status === "failed") return ["warn", q.message];
  if (q.status === "noface") return ["warn", "No face found, nothing saved"];
  if (S.saved[v.id]) return ["warn", "Settings changed since saving"];
  if (q.status === "stopped") return ["warn", "Stopped, nothing saved"];
  return ["", (v.own ? "Own settings" : "Ready") + (eff(v).v.captions.on ? ", captions on" : "")];
}
function drawThumb(g, v, i, x, y, w, h) {
  const tw = v.strip.width / v.thumbs, th = v.strip.height, k = Math.min(tw / w, th / h);
  g.drawImage(v.strip, i * tw + (tw - w * k) / 2, (th - h * k) / 2, w * k, h * k, x, y, w, h);
}
function renderList() {
  $("list").replaceChildren(...S.videos.map(v => {
    const li = document.createElement("li"); li.className = "item" + (v.id === S.sel ? " on" : "");
    const b = document.createElement("button"); b.className = "pick"; b.dataset.id = v.id;
    if (v.id === S.sel) b.setAttribute("aria-current", "true");
    const c = document.createElement("canvas"); c.width = c.height = 88;
    if (v.strip) drawThumb(c.getContext("2d"), v, 0, 0, 0, 88, 88);
    const d = document.createElement("div"), [cls, txt] = statusOf(v);
    const n = document.createElement("b"); n.textContent = n.title = v.name;
    const m = document.createElement("small"); m.textContent = `${clock(v.dur)}, ${Math.min(v.w, v.h) >= 2160 ? "4K" : Math.min(v.w, v.h) + "p"}, ${Math.round(v.fps)} fps`;
    const s = document.createElement("small"); s.className = cls; s.textContent = txt;
    d.style.minWidth = 0; d.append(n, m, s);
    if (queued(v).status === "running") { const p = document.createElement("progress"); p.value = queued(v).p; d.append(p); }
    b.append(c, d); b.onclick = () => select(v.id); li.append(b);
    if (S.running) return li;
    const r = document.createElement("button"); r.className = "rm"; r.textContent = "×"; r.setAttribute("aria-label", `Remove ${v.name}`); r.onclick = () => removeVideo(v); li.append(r);
    return li;
  }));
}

function renderFolder() {
  $("saveNote").textContent = S.folder ? `Results are saved in ${S.folder}` : "Results are saved next to each original.";
  $("outReset").hidden = !S.folder; $("outPick").disabled = $("outReset").disabled = S.running;
}
$("outPick").onclick = async () => { $("outPick").disabled = true; try { useState(await post("set_folder")); renderFolder(); } finally { $("outPick").disabled = false; } };
$("outReset").onclick = async () => { useState(await post("set_folder", { clear: true })); renderFolder(); $("outPick").focus(); };

/* ---------- running the queue ---------- */
async function startRun() {
  await finishTyping(); stopFilm(); useProgress(await post("run", { videos: toDo().map(v => ({ id: v.id, settings: eff(v).v })) }));
  render(); followRun();
}
async function followRun() {
  while (S.running) {
    await new Promise(r => setTimeout(r, 500));
    const before = JSON.stringify(Object.values(S.queue).map(q => q.status));
    try { useProgress(await (await call("progress")).json()); } catch { return; }
    if (!S.running || before !== JSON.stringify(Object.values(S.queue).map(q => q.status))) render(); else { renderList(); renderRun(); }
  }
  const all = Object.values(S.queue), done = all.filter(q => q.status === "done").length;
  toast(all.some(q => q.status === "stopped") ? `Stopped. ${done} of ${all.length} videos were saved.` : `${done} of ${all.length} videos saved.`);
}
$("go").onclick = startRun;
$("stop").onclick = async () => { $("stop").disabled = true; $("stop").textContent = "Stopping"; try { await post("stop"); } finally { $("stop").disabled = false; $("stop").textContent = "Stop"; } };
function renderRun() {
  const all = Object.values(S.queue), n = toDo().length, i = all.findIndex(q => q.status === "running");
  const total = all.reduce((s, q) => s + (q.status === "running" ? q.p : q.status === "waiting" ? 0 : 1), 0) / Math.max(1, all.length);
  const mins = S.left === null ? "estimating time" : S.left < 60 ? "less than a minute left" : `about ${Math.ceil(S.left / 60)} min left`;
  $("runText").textContent = S.running ? `Video ${Math.max(0, i) + 1} of ${all.length}, ${mins}` : "";
  $("runBar").hidden = $("stop").hidden = !S.running; $("runBar").value = total; $("go").hidden = S.running; $("go").disabled = !n;
  $("go").textContent = n ? `Retouch ${n} video${n > 1 ? "s" : ""}` : S.videos.some(isSaved) ? "All saved" : "Retouch";
  document.title = S.running ? `${Math.floor(total * 100)}% touch-me` : "touch-me";
}

/* ---------- settings ---------- */
function buildSliders() {
  $("sliders").innerHTML = KNOBS.map(([g, ks]) => `<h3>${g}</h3>` + ks.map(([k, n]) =>
    `<div class="sl"><div><label for="k-${k}">${n}</label><output id="o-${k}"></output></div><input type="range" id="k-${k}" min="0" max="100"></div>`).join("")).join("");
  KEYS.forEach(k => $("k-" + k).addEventListener("input", e => {
    const v = cur(), s = eff(v); keepLive(); s.v = { ...s.v, [k]: +e.target.value };
    changed(); renderSettings(); renderList(); renderRun(); renderMarks();
  }));
}
/* Changing a setting while a clip or saved video is showing carries on with a live still. */
function keepLive() {
  const v = cur(); if (!v || S.running) return;
  if (inClip(v) || isSaved(v)) { stopFilm(); v.frames.add(v.f); }
}
function changed() { dirty = true; remember(); }
function renderSettings() {
  const v = cur(), s = eff(v), p = prof(s.profile), edited = !same(s.v, p.v), own = !!(v && v.own);
  $("fs").disabled = !v || S.running; $("lockNote").hidden = !S.running;
  document.querySelectorAll("[data-scope]").forEach(b => b.setAttribute("aria-pressed", (b.dataset.scope === "own") === own));
  const others = S.videos.filter(x => x.own && x !== v).length;
  $("scopeNote").textContent = own ? "Changes here only affect this video."
    : others ? `Changes affect every video except the ${others} with own settings.` : "Changes here affect every video.";
  $("applyAll").hidden = !own || S.videos.length < 2;
  $("profile").replaceChildren(...S.profiles.map(q => new Option(q.name + (q.name === s.profile && edited ? " (edited)" : "") + (q.name === S.def ? " · default" : ""), q.name, false, q.name === s.profile)));
  const links = [];
  if (edited) { links.push(["Save as new", () => openSave()]); if (!p.builtin) links.push([`Update ${p.name}`, () => saveProfile(p.name, s.v, `Updated ${p.name}`, () => saveProfile(p.name, p.v))]); }
  else {
    if (S.def !== p.name) links.push(["Make default", () => makeDefault(p.name, `touch-me will start with ${p.name}`)]);
    if (!p.builtin) links.push(["Delete", () => delProfile(p)]);
  }
  $("profLinks").replaceChildren(...links.map(([t, f]) => { const b = document.createElement("button"); b.type = "button"; b.className = "text"; b.textContent = t; b.onclick = f; return b; }));
  KEYS.forEach(k => { const x = s.v[k], r = $("k-" + k); r.value = x; r.style.setProperty("--v", x + "%"); $("o-" + k).textContent = x || "Off"; });
  $("reset").style.visibility = edited ? "visible" : "hidden";
  renderCaptions(v, s.v.captions);
}
async function saveProfile(name, v, text, undo) {
  useState(await post("save_profile", { name, settings: v })); render(); if (text) toast(text, undo);
}
async function makeDefault(name, text) { useState(await post("default_profile", { name })); render(); if (text) toast(text); }
async function delProfile(p) {
  const def = S.def, users = [S.shared, ...S.videos.map(v => v.own)].filter(s => s && s.profile === p.name);
  useState(await post("delete_profile", { name: p.name })); users.forEach(s => s.profile = S.profiles[0].name); render();
  toast(`Deleted ${p.name}. Slider positions were kept.`, async () => {
    await saveProfile(p.name, p.v); users.forEach(s => s.profile = p.name); if (def === p.name) await makeDefault(def); render();
  });
}
function openSave() { $("pname").value = ""; $("perr").textContent = ""; $("pdef").checked = false; $("dlg").showModal(); $("pname").focus(); }
$("dlgForm").onsubmit = async e => {
  const n = $("pname").value.trim();
  const err = !n ? "Give the profile a name." : S.profiles.some(p => p.name.toLowerCase() === n.toLowerCase()) ? "That name is already used." : "";
  if (err) { e.preventDefault(); $("perr").textContent = err; return; }
  const s = eff(cur()), def = $("pdef").checked;
  await saveProfile(n, s.v); s.profile = n; if (def) await makeDefault(n);
  render(); toast(`Saved ${n}`);
};
$("pname").oninput = () => { $("perr").textContent = ""; };
$("pcancel").onclick = () => $("dlg").close();
$("profile").onchange = e => { keepLive(); const s = eff(cur()); s.profile = e.target.value; s.v = { ...prof(s.profile).v }; render(); };
$("reset").onclick = () => { keepLive(); const s = eff(cur()); s.v = { ...prof(s.profile).v }; render(); };
document.querySelectorAll("[data-scope]").forEach(b => b.onclick = () => {
  const v = cur(); if ((b.dataset.scope === "own") === !!v.own) return;
  if (v.own) { v.kept = v.own; v.own = null; } else v.own = v.kept || { profile: S.shared.profile, v: { ...S.shared.v } };
  render();
});
$("applyAll").onclick = () => {
  const old = S.shared, owns = S.videos.map(v => [v, v.own]), s = cur().own;
  S.shared = { profile: s.profile, v: { ...s.v } }; S.videos.forEach(v => v.own = null); render();
  toast("All videos now use these settings", () => { S.shared = old; owns.forEach(([v, o]) => v.own = o); render(); });
};

/* ---------- preview ---------- */
function preview() {
  const v = cur(); if (!v || !v.n || S.running) return;
  stopFilm(); v.frames.add(v.f); v.noface.delete(v.f); renderMarks(); renderOver(); fill(); remember();
}
let making = null; // the video a two-second preview is being made for
async function makeClip() {
  const v = cur(); if (!v || !v.n || S.running || making) return;
  stopFilm(); making = v; S.moving = 0; dirty = true;
  const key = lookKey(v), watch = setInterval(async () => {
    try { S.moving = (await (await call("progress")).json()).moving; } catch { } const b = $("moveBar"); if (b) b.value = S.moving;
  }, 300);
  try {
    const r = await call("two_seconds", { id: v.id, n: v.f, settings: eff(v).v });
    if (r.headers.get("Content-Type") !== "video/mp4") {
      if ((await r.json()).face === false) toast("No face was found in these 2 seconds.");
    } else {
      if (v.clip) URL.revokeObjectURL(v.clip.url);
      v.clip = { key, first: +r.headers.get("X-First"), count: +r.headers.get("X-Frames"), url: URL.createObjectURL(await r.blob()) };
      if (key !== lookKey(v)) toast("The settings changed while that was being made. Preview 2 seconds again to see them.");
      else if (v === cur()) { making = null; stopFilm(); v.f = v.clip.first; play(); }
    }
  } finally { clearInterval(watch); making = null; renderMarks(); dirty = true; }
}

/* ---------- playing ---------- */
// One hidden video element feeds both panes. With two sides, the result is its right half.
const film = document.createElement("video"); film.playsInline = true;
let playing = false, reel = null; // reel: what is loaded in it
for (const e of ["seeked", "loadeddata", "pause"]) film.addEventListener(e, () => { dirty = true; });
film.addEventListener("ended", () => pause());

function stopFilm() {
  playing = false; if (!reel) return;
  if (reel.abort) { reel.abort.abort(); URL.revokeObjectURL(film.src); }
  reel = null; film.pause(); film.removeAttribute("src"); film.load(); dirty = true;
}
function pause() { playing = false; film.pause(); if (reel && !reel.clip) stopFilm(); dirty = true; }
function play() {
  const v = cur(); if (!v || !v.n || making === v) return;
  if (playing) return pause();
  if (!isSaved(v) && inClip(v)) { loadClip(v); film.currentTime = (v.f - v.clip.first + .1) / v.fps; }
  else stream(v);
  playing = true; film.play().catch(() => { }); dirty = true;
}
function loadClip(v) {
  if (reel && reel.clip === v.clip) return;
  stopFilm(); reel = { v, clip: v.clip, two: true }; film.loop = true; film.src = v.clip.url;
}
async function stream(v) {
  stopFilm(); if (v.f >= last(v)) v.f = 0;
  const me = reel = { v, two: isSaved(v), from: v.f, abort: new AbortController() }, source = new MediaSource();
  film.loop = false; film.src = URL.createObjectURL(source);
  const event = (t, n) => new Promise(r => t.addEventListener(n, r, { once: true }));
  try {
    await event(source, "sourceopen");
    const r = await fetch(`/api/play?id=${v.id}&n=${v.f}${me.two ? "&saved=1" : ""}`, { signal: me.abort.signal });
    if (!r.ok) throw new Error((await r.json()).error);
    const buffer = source.addSourceBuffer(`video/mp4; codecs="${r.headers.get("X-Codecs")}"`), reader = r.body.getReader();
    for (;;) {
      const { done, value } = await reader.read(); if (done || me !== reel) break;
      buffer.appendBuffer(value); await event(buffer, "updateend");
      // Stay a little ahead, not a whole long video ahead.
      while (me === reel && buffer.buffered.length && buffer.buffered.end(buffer.buffered.length - 1) - film.currentTime > 12) await new Promise(r => setTimeout(r, 250));
    }
    if (me === reel && source.readyState === "open") source.endOfStream();
  } catch (e) { if (me === reel) { pause(); toast(e.message || "This video can't be played."); } }
}
/* The frame on screen right now, going by the video element's clock. */
function filmFrame() {
  const v = reel.v;
  return Math.min(last(v), reel.clip ? reel.clip.first + Math.min(reel.clip.count - 1, Math.floor(film.currentTime * v.fps + .001)) : reel.from + Math.floor(film.currentTime / v.dur * v.n + .001));
}
const filmShows = v => reel && reel.v === v && film.readyState >= 2 && (playing || (reel.clip && inClip(v) && !v.frames.has(v.f)));

function renderOver() {
  const v = cur(), o = $("over"); if (!v) return;
  const look = looks.get(at(v)), saved = isSaved(v), want = wanted(v);
  const state = v.broken ? "broken" : !v.n ? "opening" : making === v ? "moving" : playing ? (reel.two ? "" : "plain") : saved ? (look && look.key === lookKey(v) ? "" : v.failed === v.f ? "gone" : "loading")
    : want ? (look ? "" : "working") : inClip(v) ? "" : S.running ? "paused" : v.noface.has(v.f) ? "noface" : "ask";
  // Quick updates still show for a moment, so it's clear the picture followed the slider.
  const now = performance.now(), behind = want && !saved && !playing && look && look.key !== lookKey(v);
  if (behind) busyUntil = now + 350;
  $("busy").hidden = !(state === "" && now < busyUntil); if (now < busyUntil) dirty = true;
  $("pvFrame").hidden = saved || state === "" || playing; $("pvFrame").disabled = state !== "ask";
  $("pvClip").hidden = saved; $("pvClip").disabled = S.running || !!making || !v.n;
  if ($("play").classList.toggle("on", playing) !== ($("play").ariaLabel === "Pause")) { $("play").ariaLabel = playing ? "Pause" : "Play"; $("play").title = `${$("play").ariaLabel} (space)`; }
  $("play").disabled = !v.n || making === v;
  $("savedAs").textContent = saved ? `Saved as ${S.saved[v.id].output}` : ""; $("reveal").hidden = !saved;
  const still = want && !saved && !playing && !making;
  const live = saved ? "This is the saved video. Move a slider to try something else." : playing && reel.two || (state === "" && !still) ? "Showing 2 seconds with these settings." : state === "" ? "Live: the preview follows the sliders." : state === "working" || state === "moving" ? "Making the preview." : "Preview a frame to see your changes live.";
  const words = captionsLive(v); $("tagNew").textContent = words && !(filmShows(v) ? reel.two : look && want) ? "Captions only" : "Retouched";
  if ($("live").textContent !== live) { $("live").textContent = live; $("live").classList.toggle("on", state === "" && !saved); }
  const face = words && (state === "ask" || state === "plain") ? "" : state; // the picture is worth seeing for its captions
  if (o.dataset.state === face) return; o.dataset.state = face;
  if (face === "") o.innerHTML = "";
  else if (state === "ask") { o.innerHTML = `<button class="primary">Preview this frame</button>`; o.firstChild.onclick = preview; }
  else if (state === "working") o.innerHTML = `<span>Retouching this frame</span><progress></progress>`;
  else if (state === "moving") { o.innerHTML = `<span>Retouching 2 seconds</span><progress id="moveBar" value="0"></progress><button>Cancel</button>`; o.lastChild.onclick = () => post("cancel"); }
  else o.innerHTML = { "": "", plain: "<span>Not retouched yet</span>", loading: "", gone: "<span>The saved video can't be opened</span>", paused: "<span>Previews are paused while the queue runs</span>", opening: "<span>Opening the video</span>", noface: "<span>No face found in this frame</span>", broken: "<span>This video can't be opened</span>" }[state];
}
function renderMarks() {
  const v = cur(); if (!v) return;
  const bar = v.clip && document.createElement("i");
  if (bar) { bar.style.left = v.clip.first / Math.max(1, last(v)) * 100 + "%"; bar.style.width = v.clip.count / v.n * 100 + "%"; bar.className = v.clip.key === lookKey(v) ? "" : "old"; }
  $("marks").replaceChildren(...(bar ? [bar] : []), ...[...v.frames].map(f => { const b = document.createElement("button"); b.style.left = f / Math.max(1, last(v)) * 100 + "%"; b.setAttribute("aria-label", `Previewed frame ${f + 1}`); b.onclick = () => seek(f); return b; }));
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
function paint([g, w, h], v, from, look, dim, right) {
  const [x, y, iw, ih] = place(v, w, h), full = originals.get(at(v)), moving = filmShows(v);
  g.save(); g.imageSmoothingQuality = "high"; g.beginPath(); g.rect(from, 0, w, h); g.clip();
  // Until the sharp frame arrives, show the nearest thumbnail.
  if (moving) { const fw = film.videoWidth / (reel.two ? 2 : 1); g.drawImage(film, right && reel.two ? fw : 0, 0, fw, film.videoHeight, x, y, iw, ih); }
  else if (full) g.drawImage(full, x, y, iw, ih);
  else if (v.strip) drawThumb(g, v, Math.min(v.thumbs - 1, Math.floor(v.f / v.n * v.thumbs)), x, y, iw, ih);
  if (look && full && !moving) { const [x0, y0, x1, y1] = look.box, k = iw / v.w; g.drawImage(look.image, x + x0 * k, y + y0 * k, (x1 - x0) * k, (y1 - y0) * k); }
  if (right) drawCaption(g, v, x, y, iw, ih, from);
  if (dim) { g.fillStyle = "rgba(13,13,13,.82)"; g.fillRect(from, 0, w, h); }
  g.restore();
}
function drawStage() {
  const v = cur(); if (!v) return;
  const look = wanted(v) && looks.get(at(v)), wipe = S.view === "wipe", result = (filmShows(v) ? reel.two : look) || captionsLive(v), split = result ? S.wipe : .5;
  shown = null; const b = fitCanvas($("cvB")); b[0].clearRect(0, 0, b[1], b[2]);
  if (wipe) { paint(b, v, 0); b[0].clearRect(b[1] * split, 0, b[1], b[2]); }
  else { const a = fitCanvas($("cvA")); a[0].clearRect(0, 0, a[1], a[2]); paint(a, v, 0); }
  paint(b, v, wipe ? b[1] * split : 0, look, !result, true); hideCaption();
  $("wipe").style.left = split * 100 + "%"; $("wipe").setAttribute("aria-valuenow", Math.round(split * 100)); $("wipe").style.visibility = result ? "" : "hidden";
}
function drawStrip() {
  const v = cur(); if (!v) return;
  const [g, w, h] = fitCanvas($("strip")); g.clearRect(0, 0, w, h); if (!v.strip) return;
  const n = Math.max(1, Math.ceil(w / (h * (v.w > v.h ? 1.6 : .8)))), cw = w / n;
  for (let i = 0; i < n; i++) drawThumb(g, v, Math.floor((i + .5) / n * v.thumbs), i * cw, 0, cw - 1, h);
  if (captionsLive(v)) { // where the captions are
    const d = devicePixelRatio || 1; g.fillStyle = "rgba(0,0,0,.55)"; g.fillRect(0, h - 7 * d, w, 7 * d); g.fillStyle = "#8ab8ff";
    for (const c of v.cap.list) g.fillRect(c.start / v.dur * w, h - 5 * d, Math.max(1, (Math.min(c.end, v.dur) - c.start) / v.dur * w - d), 3 * d);
  }
}
function renderTime() {
  const v = cur(); if (!v) return; const now = v.n ? v.f / v.n * v.dur : 0;
  $("time").innerHTML = v.n ? `${clock(now)} / ${clock(v.dur)}<span>Frame ${v.f + 1} of ${v.n}</span>` : "";
  $("playhead").style.left = v.f / Math.max(1, last(v)) * 100 + "%";
  const t = $("timeline"); t.setAttribute("aria-valuemax", v.n); t.setAttribute("aria-valuenow", v.f + 1); t.setAttribute("aria-valuetext", `${clock(now)}, frame ${v.f + 1}`);
}
function seek(f) {
  const v = cur(); if (!v || !v.n) return;
  if (playing) pause(); v.f = clamp(f, 0, last(v));
  if (!isSaved(v) && inClip(v)) { loadClip(v); film.currentTime = (v.f - v.clip.first + .5) / v.fps; }
  moved = performance.now(); v.failed = null; dirty = true; }

let dirty = true;
function render() {
  $("app").classList.toggle("none", !cur()); $("stage").classList.toggle("wipe-view", S.view === "wipe");
  document.querySelectorAll("[data-view]").forEach(b => b.setAttribute("aria-pressed", b.dataset.view === S.view));
  renderList(); renderFolder(); renderRun(); renderSettings(); renderMarks(); drawStrip(); dirty = true; remember();
}
function loop() {
  if (playing && reel && film.readyState >= 2) { reel.v.f = filmFrame(); dirty = true; }
  fill();
  if (dirty) {
    dirty = false; renderTime(); renderOver(); drawStage();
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
drag($("wipe"), e => { S.wipe = clamp(across(e, $("paneB")), .02, .98); dirty = true; });
for (const id of ["cvA", "cvB"]) {
  drag($(id), (e, dx, dy) => { const v = cur(), c = $(id), k = Math.min(c.clientWidth / v.w, c.clientHeight / v.h) * S.zoom; S.pan = [S.pan[0] + dx / (v.w * k), S.pan[1] + dy / (v.h * k)]; dirty = true; });
  $(id).addEventListener("wheel", e => { e.preventDefault(); zoom(Math.exp(-e.deltaY * (e.ctrlKey ? .01 : .002))); }, { passive: false });
}
const zoom = f => { S.zoom = clamp(S.zoom * f, 1, 8); dirty = true; };
$("zoomIn").onclick = () => zoom(1.5); $("zoomOut").onclick = () => zoom(1 / 1.5); $("zoomFit").onclick = () => { S.zoom = 1; dirty = true; };
document.querySelectorAll("[data-view]").forEach(b => b.onclick = () => { S.view = b.dataset.view; render(); });
$("add").onclick = $("add2").onclick = pickVideos;
$("back").onclick = () => seek(cur().f - 1); $("fwd").onclick = () => seek(cur().f + 1);
$("pvFrame").onclick = preview; $("pvClip").onclick = makeClip; $("play").onclick = play; $("reveal").onclick = () => post("reveal", { id: S.sel });
document.addEventListener("keydown", e => {
  if ($("dlg").open || !cur() || e.metaKey || e.ctrlKey || e.altKey) return;
  const dir = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
  if (e.target === $("wipe") && dir) { S.wipe = clamp(S.wipe + dir * .02, .02, .98); dirty = true; e.preventDefault(); return; }
  if (e.target.matches("input, select") || e.target.isContentEditable || e.target === $("cap")) return;
  if (e.key === " " && !e.target.matches("button")) { play(); e.preventDefault(); }
  if (dir) { seek(cur().f + dir * (e.shiftKey ? 10 : 1)); e.preventDefault(); }
});

let toastTimer;
function toast(text, undo, stay) {
  const t = $("toast"); t.textContent = text; clearTimeout(toastTimer);
  if (undo) { const b = document.createElement("button"); b.textContent = "Undo"; b.onclick = () => { t.classList.remove("on"); undo(); }; t.append(b); }
  t.classList.add("on"); if (!stay) toastTimer = setTimeout(() => t.classList.remove("on"), Math.max(5000, text.length * 70));
}

(async () => {
  const st = await (await call("state")).json(); useState(st); S.session = st.session;
  let old = {}; try { old = JSON.parse(sessionStorage.getItem("touchme")) || {}; } catch { }
  if (old.session !== st.session) old = {};
  S.shared = old.shared || { profile: S.def, v: { ...prof(S.def).v } }; S.view = old.view || "side";
  st.videos.forEach(i => addVideo(i, (old.videos || []).find(o => o.id === i.id)));
  if (S.videos.some(v => v.id === old.sel)) S.sel = old.sel;
  buildSliders(); buildCaptions(); render(); addEventListener("resize", () => { drawStrip(); dirty = true; }); addEventListener("pagehide", remember); loop(); if (S.running) followRun();
})();
