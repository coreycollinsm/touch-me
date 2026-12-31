/* The Captions tab, and the captions laid over the video. The engine draws them, so what
   shows here is what gets saved. Loaded before app.js, which it shares names with. */
const STYLES = [["clean", "Clean"], ["boxed", "Boxed"], ["bold", "Bold"], ["highlight", "Highlight"], ["quiet", "Quiet"]];
const COLORS = [["#ffffff", "White"], ["#ffd84d", "Yellow"], ["#7ee08a", "Green"], ["#7cc4ff", "Blue"], ["#ff9ec4", "Pink"]];
const EARLY = .04; // as in the engine
const ui = { tab: "look", part: "style", listed: "", now: -1 };

const capOf = v => eff(v).v.captions;
const sameCaptions = (a, b) => (!a.on && !b.on) || ["on", "style", "size", "color", "length", "fillers", "file"].every(k => a[k] === b[k]);
const layout = c => [c.style, c.length, c.fillers].join(); // what decides how words are grouped
const captionsLive = v => !!v && capOf(v).on && !!v.cap && v.cap.list.length > 0 && !isSaved(v);

/* ---------- talking to the engine ---------- */
let asking = Promise.resolve(); // changes are sent one at a time, in order
function changeCaptions(v, change) {
  const job = asking.then(async () => {
    const c = capOf(v), send = change && change();
    if (change && !send) return;
    const got = await post("captions", { id: v.id, settings: { captions: c }, change: send || null });
    v.cap = { ...got, layout: layout(c) }; dirty = true;
  });
  asking = job.catch(() => { });
  return job;
}
let listening = false;
async function fillCaptions(v) {
  const c = capOf(v);
  if (!c.on || listening || S.running || v.deaf || typing || (v.cap && v.cap.layout === layout(c))) return;
  listening = true; renderCaptions(cur(), capOf(cur()));
  try { await changeCaptions(v); } catch { v.deaf = true; }
  listening = false; render();
}

/* ---------- drawn captions ---------- */
const stickers = new Map(), fetching = new Set();
const stickerKey = (v, at, said) => [v.id, JSON.stringify([capOf(v).style, capOf(v).size, capOf(v).color]), v.cap.list[at].text, said].join("|");
function sticker(v, at, said) {
  const key = stickerKey(v, at, said), have = stickers.get(key);
  if (have) { stickers.delete(key); stickers.set(key, have); return have; }
  if (fetching.size < 3 && !fetching.has(key) && v.cap.layout === layout(capOf(v))) {
    fetching.add(key);
    (async () => {
      try {
        const r = await fetch("/api/sticker", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ id: v.id, settings: { captions: capOf(v) }, at, said, whole: v.cap.whole }) });
        if (r.ok) {
          const [w, h, ex, ey, x, y] = r.headers.get("X-Place").split(",").map(Number);
          stickers.set(key, { image: await picture(r), w, h, ex, ey, home: [x, y] });
          if (stickers.size > 80) stickers.delete(stickers.keys().next().value);
        }
      } finally { fetching.delete(key); dirty = true; }
    })();
  }
}
const sayingAt = (v, at, t) => capOf(v).style === "highlight" ? Math.max(0, v.cap.list[at].says.filter(s => s - EARLY <= t).length - 1) : 0;
const captionAt = (v, t) => v.cap.list.findIndex(c => t >= c.start - EARLY && t < c.end - EARLY);

let shown = null, lastDrawn = null; // the caption on screen: its sticker and where the picture is
/* Only once nothing was drawn: hiding it, even briefly, would take the keyboard away from it. */
function hideCaption() { if (!shown && !$("cap").classList.contains("held")) $("cap").hidden = true; }
function drawCaption(g, v, x, y, iw, ih, from) {
  if (!captionsLive(v)) return;
  const t = v.f / v.n * v.dur, at = captionAt(v, t);
  if (at !== ui.now) { ui.now = at; markLine(); }
  if (playing) for (let next = Math.max(0, at); next < Math.min(v.cap.list.length, at + 3); next++) { // be ready for what's coming
    const said = next === at ? sayingAt(v, at, t) : 0; sticker(v, next, said);
    if (next === at && said + 1 < v.cap.list[at].says.length && capOf(v).style === "highlight") sticker(v, at, said + 1);
  }
  if (at < 0) return;
  // While a new version is being drawn, the last one stays up instead of blinking.
  const s = sticker(v, at, sayingAt(v, at, t)) || (lastDrawn && lastDrawn.v === v && lastDrawn.at === at && lastDrawn.s);
  if (!s) return;
  lastDrawn = { v, at, s };
  const [sx, sy] = spot(v, s, v.cap.position || s.home);
  g.drawImage(s.image, x + sx * iw, y + sy * ih, s.w * iw, s.h * ih);
  shown = { v, s, iw, ih };
  const d = devicePixelRatio || 1, box = $("cap"), css = { left: x + (sx + s.ex) * iw, top: y + (sy + s.ey) * ih, width: (s.w - 2 * s.ex) * iw, height: (s.h - 2 * s.ey) * ih };
  for (const k in css) box.style[k] = css[k] / d + "px";
  box.hidden = S.running; $("guide").style.left = (x + iw / 2) / d + "px";
}
/* Where the picture's corner goes. The same rule as the engine: stay inside, with a small margin. */
function spot(v, s, [mid, bottom]) {
  const m = .02 * Math.min(v.w, v.h), mx = m / v.w - s.ex, my = m / v.h - s.ey;
  return [Math.max(mx, Math.min(mid - s.w / 2, 1 - s.w - mx)), Math.max(my, Math.min(bottom - s.h + s.ey, 1 - s.h - my))];
}
function moveCaption(x, y) {
  const { v, s } = shown; if (Math.abs(x - .5) < .02) x = .5;
  const [sx, sy] = spot(v, s, [x, y]);
  v.cap.position = [clamp(sx + s.w / 2, 0, 1), clamp(sy + s.h - s.ey, 0, 1)]; dirty = true;
  $("guide").hidden = !($("cap").classList.contains("held") && Math.abs(v.cap.position[0] - .5) < .001);
}
const keepPosition = v => changeCaptions(v, () => ({ kind: "move", to: v.cap.position })).then(() => { renderList(); renderRun(); renderCaptions(cur(), capOf(cur())); });

/* ---------- the word list ---------- */
let typing = null; // {v, row, box, timer}
function sendTyping(done) {
  if (!typing) return Promise.resolve();
  const { v, row, box } = typing; clearTimeout(typing.timer);
  return changeCaptions(v, () => {
    const c = v.cap.list[row], text = box.textContent;
    if (!c || (text.trim() === c.text && !(done && v.cap.whole))) return null;
    if (!done && !text.trim()) return null;
    return { kind: "retype", at: row, text, typing: !done, whole: v.cap.whole, version: v.cap.version };
  });
}
async function finishTyping() {
  if (!typing) return; const job = sendTyping(true), { v } = typing; typing = null;
  try { await job; } catch { }
  // Let a line that grew too long settle into its new shape.
  if (v.cap && v.cap.whole) await changeCaptions(v).catch(() => { });
  ui.listed = ""; render();
}
async function reshape(v, row, make, focusAt) {
  const text = typing && typing.box.textContent;
  await sendTyping(true).catch(() => { }); typing = null;
  await changeCaptions(v, () => ({ ...make(text), version: v.cap.version, whole: v.cap.whole })).catch(() => { });
  ui.listed = ""; render(); const [at, caret] = focusAt(v.cap.list); focusLine(at, caret);
}
function focusLine(at, caret = 0) {
  const li = $("lines").children[at]; if (!li) return;
  const box = li.lastChild; box.focus(); getSelection().collapse(box.firstChild || box, Math.min(caret, box.textContent.length));
}
function listLines(v) {
  $("lines").replaceChildren(...v.cap.list.map((c, row) => {
    const li = document.createElement("li"), time = document.createElement("time"), box = document.createElement("div");
    time.textContent = clock(c.start); box.textContent = c.text; li.className = c.mine ? "mine" : ""; li.append(time, box);
    box.contentEditable = S.running ? "false" : "plaintext-only"; box.spellcheck = true;
    box.setAttribute("role", "textbox"); box.setAttribute("aria-label", `Caption at ${clock(c.start)}`);
    box.onfocus = () => { if (S.running) return; const at = v.cap.list[row]; jumpTo(v, at); };
    box.oninput = () => {
      if (typing) clearTimeout(typing.timer);
      typing = { v, row, box, timer: setTimeout(() => sendTyping(false).catch(() => { }), 350) }; li.className = "mine now";
    };
    box.onblur = () => { if (typing && typing.box === box) finishTyping(); };
    box.onkeydown = e => {
      const pick = getSelection(), caret = pick.anchorOffset;
      if (e.key === "Enter") {
        e.preventDefault(); const n = box.textContent.slice(0, caret).trim().split(/\s+/).filter(Boolean).length;
        if (n && n < box.textContent.trim().split(/\s+/).length) reshape(v, row, () => ({ kind: "split", at: row, word: n }), list => {
          const first = list.findIndex((x, i) => i > row && x.start >= c.says[0]); return [first, 0]; });
      } else if (e.key === "Backspace" && caret === 0 && pick.isCollapsed && row) {
        e.preventDefault(); const length = v.cap.list[row - 1].text.length;
        reshape(v, row, () => ({ kind: "join", at: row }), () => [row - 1, length + 1]);
      } else if (e.key === "Escape") box.blur();
    };
    return li;
  }));
  markLine();
}
function jumpTo(v, c) { const f = Math.ceil((c.start + .001) / v.dur * v.n); if (v === cur() && captionAt(v, v.f / v.n * v.dur) !== v.cap.list.indexOf(c)) seek(f); }
function markLine() {
  [...$("lines").children].forEach((li, i) => li.classList.toggle("now", i === ui.now));
  const li = $("lines").children[ui.now]; if (li && playing) li.scrollIntoView({ block: "nearest" });
}

/* ---------- the tab ---------- */
function setCaptions(change) {
  const v = cur(), s = eff(v); keepLive(); s.v = { ...s.v, captions: { ...s.v.captions, ...change } };
  if (change.on) S.videos.forEach(x => x.deaf = false);
  changed(); render();
}
function renderCaptions(v, c) {
  const press = (name, value) => document.querySelectorAll(`[data-${name}]`).forEach(b => b.setAttribute("aria-pressed", b.dataset[name] === String(value)));
  const words = ui.tab === "captions" && c.on && ui.part === "words";
  press("tab", ui.tab); press("part", ui.part); press("style", c.style); press("len", c.length);
  $("lookPane").hidden = ui.tab !== "look"; $("capPane").hidden = ui.tab !== "captions"; $("general").hidden = words;
  $("capPane").firstElementChild.classList.toggle("first", words); if (words) $("reset").style.visibility = "hidden";
  $("capOn").checked = c.on; $("capOpts").hidden = !c.on; $("capStyle").hidden = ui.part !== "style"; $("capWords").hidden = ui.part !== "words";
  const none = v && v.cap && !v.cap.list.length;
  $("capNote").textContent = !c.on ? "touch-me listens to the video on your Mac and writes the words for you." : !v ? "" : v.deaf ? "The words couldn't be made. Turn captions off and on to try again."
    : !v.cap ? (S.running ? "The words will be here when the queue is done." : "Listening to the video...") : none ? (v.cap.edited ? "All captions were deleted." : "No speech was found in this video.") : "";
  $("capNote").hidden = !$("capNote").textContent;
  $("capSize").value = c.size; $("capSize").style.setProperty("--v", c.size + "%"); $("capSizeOut").textContent = c.size;
  $("capFillers").checked = c.fillers; $("capFile").checked = c.file;
  $("colorLab").textContent = c.style === "highlight" ? "Color of the spoken word" : "Text color";
  const color = c.color || (c.style === "highlight" ? "#ffd84d" : "#ffffff");
  $("swatches").querySelectorAll("button").forEach(b => b.setAttribute("aria-pressed", b.dataset.color === color));
  $("capHome").hidden = !captionsLive(v) || !v.cap.position; $("capHome").disabled = S.running;
  $("capReset").hidden = !(v && v.cap && v.cap.edited);
  const listed = v && v.cap ? [v.id, v.cap.version, v.cap.layout, S.running].join() : "";
  if (listed !== ui.listed && !typing) { ui.listed = listed; if (v && v.cap) listLines(v); else $("lines").replaceChildren(); drawStrip(); }
}
function buildCaptions() {
  const button = (data, value) => { const b = document.createElement("button"); b.type = "button"; b.dataset[data] = value; return b; };
  $("cards").append(...STYLES.map(([key, name]) => {
    const b = button("style", key);
    b.className = "card"; b.innerHTML = `<span><i class="${key}">${key === "bold" ? "HEY, YOU" : "Hey, do <b>you</b>"}</i></span>${name}`;
    b.onclick = () => setCaptions({ style: key, color: null }); return b;
  }));
  $("swatches").append(...COLORS.map(([color, name]) => {
    const b = button("color", color); b.style.setProperty("--c", color); b.ariaLabel = name; b.onclick = () => setCaptions({ color }); return b;
  }));
  const any = document.createElement("input"); any.type = "color"; any.ariaLabel = any.title = "Another color";
  any.oninput = () => setCaptions({ color: any.value }); $("swatches").append(any);
  const each = (name, act) => document.querySelectorAll(`[data-${name}]`).forEach(b => b.onclick = () => act(b.dataset[name]));
  each("tab", x => { ui.tab = x; render(); }); each("part", x => { ui.part = x; render(); }); each("len", x => setCaptions({ length: +x }));
  $("capOn").onchange = () => setCaptions({ on: $("capOn").checked });
  $("capSize").oninput = () => setCaptions({ size: +$("capSize").value });
  $("capFillers").onchange = () => setCaptions({ fillers: $("capFillers").checked });
  $("capFile").onchange = () => setCaptions({ file: $("capFile").checked });
  const edit = kind => { const v = cur(); return changeCaptions(v, () => ({ kind })).then(() => { ui.listed = ""; render(); }); };
  $("capReset").onclick = async () => { await edit("reset"); toast("Your edits were undone", () => edit("undo")); };
  $("capHome").onclick = () => { cur().cap.position = null; dirty = true; keepPosition(cur()); };

  const box = $("cap");
  box.onpointerdown = e => {
    if (e.button || !shown) return; e.preventDefault(); box.focus({ preventScroll: true });
    const { v, s, iw, ih } = shown, d = devicePixelRatio || 1, [sx, sy] = spot(v, s, v.cap.position || s.home), from = [sx + s.w / 2, sy + s.h - s.ey];
    let went = false; box.setPointerCapture(e.pointerId); box.classList.add("held");
    box.onpointermove = m => { if (!shown || (!went && Math.hypot(m.clientX - e.clientX, m.clientY - e.clientY) < 3)) return; went = true; moveCaption(from[0] + (m.clientX - e.clientX) * d / iw, from[1] + (m.clientY - e.clientY) * d / ih); };
    box.onpointerup = box.onpointercancel = () => { box.onpointermove = box.onpointerup = box.onpointercancel = null; box.classList.remove("held"); $("guide").hidden = true; dirty = true; if (went) keepPosition(v); };
  };
  let settle;
  box.onkeydown = e => {
    const go = { ArrowLeft: [-.03, 0], ArrowRight: [.03, 0], ArrowUp: [0, -.01], ArrowDown: [0, .01] }[e.key]; if (!go || !shown) return;
    e.preventDefault(); const { v, s } = shown, [sx, sy] = spot(v, s, v.cap.position || s.home);
    moveCaption(sx + s.w / 2 + go[0], sy + s.h - s.ey + go[1]); clearTimeout(settle); settle = setTimeout(() => keepPosition(v), 500);
  };
}
