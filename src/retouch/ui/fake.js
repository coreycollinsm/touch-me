// Stand-ins for the design review: illustrated videos and made-up timings.
// The real version replaces this file with calls to the Python engine.
const Fake = (() => {
  const people = {
    ana: { skin: [226, 176, 150], hair: "#3a2720", bg: ["#8fa3a8", "#56676d"], top: "#3d5a52", long: true, spots: [[-.3, .2, .03], [-.36, .32, .022], [.3, .26, .028], [.08, -.5, .024], [-.12, -.56, .018], [.2, .62, .024], [.37, .38, .018]] },
    ben: { skin: [178, 122, 90], hair: "#1b1614", bg: ["#c2b59f", "#7f7362"], top: "#39445c", long: false, spots: [[.28, .24, .028], [.35, .34, .02], [-.26, .3, .026], [-.05, -.52, .022], [-.2, .6, .02]] },
    cam: { skin: [238, 196, 174], hair: "#a5683a", bg: ["#5a5f73", "#2f3342"], top: "#c9c2b4", long: true, spots: [[-.22, .26, .026], [.26, .2, .024], [.33, .3, .03], [.14, -.54, .02], [0, .66, .022]] },
  };
  const pool = [
    { name: "kitchen-intro.mov", w: 2160, h: 3840, fps: 30, dur: 17.4, who: "ana" },
    { name: "interview-window.mov", w: 3840, h: 2160, fps: 30, dur: 42, who: "ben" },
    { name: "evening-update.mov", w: 2160, h: 3840, fps: 60, dur: 9.2, who: "cam" },
    { name: "desk-closeup.mov", w: 3840, h: 2160, fps: 30, dur: 12, who: null },
    { name: "interview-take-2.mov", w: 3840, h: 2160, fps: 30, dur: 31, who: "ben" },
    { name: "outtake.mov", w: 2160, h: 3840, fps: 30, dur: 6.5, who: "ana" },
  ];
  const strength = v => 1 - Math.pow(1 - v / 100, 1.6);
  const rgb = (c, a = 1) => `rgba(${c.map(Math.round)},${a})`;
  const mix = (a, b, t) => a.map((x, i) => x + (b[i] - x) * t);

  // Draws a frame into a box 'w' by 'h'. Settings of null means the original.
  function draw(c, w, h, video, t, set) {
    c.save(); c.beginPath(); c.rect(0, 0, w, h); c.clip();
    const p = people[video.who];
    const g = c.createLinearGradient(0, 0, w, h);
    (p ? p.bg : ["#a39a8c", "#6d655a"]).forEach((x, i) => g.addColorStop(i, x));
    c.fillStyle = g; c.fillRect(0, 0, w, h);
    if (!p) { desk(c, w, h, t); c.restore(); return; }
    const k = set ? { r: strength(set.redness), b: strength(set.blemishes), e: strength(set.evening), w: strength(set.whitening), s: strength(set.stains) } : { r: 0, b: 0, e: 0, w: 0, s: 0 };
    const S = Math.min(w * .3, h * .29);
    const el = (x, y, rx, ry, f, rot = 0) => { c.fillStyle = f; c.beginPath(); c.ellipse(x, y, rx, ry, rot, 0, 7); c.fill(); };
    const glow = (x, y, r, col, a) => { const q = c.createRadialGradient(x, y, 0, x, y, r); q.addColorStop(0, rgb(col, a)); q.addColorStop(1, rgb(col, 0)); c.fillStyle = q; c.fillRect(x - r, y - r, 2 * r, 2 * r); };
    c.fillStyle = "rgba(255,255,255,.13)"; c.fillRect(w * .68, 0, w * .22, h * .6);
    c.translate(w / 2 + Math.sin(t * .8) * S * .12, h * .46 + Math.sin(t * 1.3) * S * .03);
    c.rotate(Math.sin(t * .6) * .05); c.scale(S, S);
    const skin = p.skin, shade = mix(skin, [90, 40, 30], .28);
    if (p.long) { el(0, .05, 1.02, 1.3, p.hair); c.fillStyle = p.hair; c.fillRect(-1.0, 0, 2, 1.35); }
    c.fillStyle = p.top; c.beginPath(); c.moveTo(-2.1, 4); c.quadraticCurveTo(-1.9, 1.75, -.5, 1.55); c.lineTo(.5, 1.55); c.quadraticCurveTo(1.9, 1.75, 2.1, 4); c.fill();
    c.fillStyle = rgb(shade); c.fillRect(-.36, .8, .72, .8); el(0, 1.58, .42, .2, rgb(shade));
    el(-.8, .08, .13, .22, rgb(shade)); el(.8, .08, .13, .22, rgb(shade));
    // Face, with everything on the skin kept inside its outline
    c.save(); c.beginPath(); c.moveTo(0, -1.05); c.bezierCurveTo(.62, -1.05, .84, -.55, .8, .05); c.bezierCurveTo(.77, .62, .42, 1.12, 0, 1.12);
    c.bezierCurveTo(-.42, 1.12, -.77, .62, -.8, .05); c.bezierCurveTo(-.84, -.55, -.62, -1.05, 0, -1.05); c.clip();
    c.fillStyle = rgb(skin); c.fillRect(-1, -1.2, 2, 2.5);
    glow(-.25, -.5, .8, [255, 245, 230], .22); glow(.75, .5, .9, [90, 40, 25], .22);
    [[-.5, -.35, .3], [.42, -.62, .28], [-.2, .72, .3], [.5, .6, .26], [-.55, .1, .22]].forEach(([x, y, r], i) => glow(x, y, r, i % 2 ? [120, 70, 40] : [150, 80, 55], .3 * (1 - k.e)));
    [[-.45, .3, .38], [.47, .3, .38], [0, .24, .22], [0, .92, .26]].forEach(([x, y, r]) => glow(x, y, r, [205, 45, 45], .5 * (1 - k.r)));
    for (let i = 0; i < 90; i++) { const a = i * 2.4, r = Math.sqrt(i / 90); el(Math.cos(a) * r * .72, Math.sin(a) * r * .95, .006, .006, rgb([80, 35, 20], .22)); }
    p.spots.forEach(([x, y, r]) => { glow(x, y, r * 2.4, [190, 30, 35], .55 * (1 - k.b)); glow(x, y, r, [150, 20, 30], .8 * (1 - k.b)); });
    el(-.52, .52, .017, .017, "rgba(70,40,28,.9)"); // a mole, which stays
    c.restore();
    // Hair, brows, eyes, nose
    c.fillStyle = p.hair; c.beginPath(); c.moveTo(-.86, .02); c.bezierCurveTo(-1.0, -1.0, -.4, -1.32, .05, -1.3); c.bezierCurveTo(.7, -1.3, 1.0, -.8, .86, .02);
    c.bezierCurveTo(.78, -.45, .55, -.72, .1, -.8); c.bezierCurveTo(-.3, -.86, -.72, -.6, -.86, .02); c.fill();
    const blink = (t % 3.7) < .14 ? .12 : 1;
    for (const s of [-1, 1]) {
      c.strokeStyle = p.hair; c.lineWidth = .06; c.lineCap = "round"; c.beginPath(); c.moveTo(s * .16, -.24); c.quadraticCurveTo(s * .34, -.36, s * .52, -.24); c.stroke();
      el(s * .34, -.04, .14, .075 * blink, "#f3eee9"); el(s * .34 + .015, -.04, .062, .068 * blink, "#4b372a"); el(s * .34 + .015, -.04, .03, .035 * blink, "#120d0a");
      c.lineWidth = .025; c.beginPath(); c.moveTo(s * .19, -.03); c.quadraticCurveTo(s * .34, -.04 - .13 * blink, s * .5, -.03); c.stroke();
    }
    c.strokeStyle = rgb(shade, .9); c.lineWidth = .03; c.beginPath(); c.moveTo(-.1, .34); c.quadraticCurveTo(0, .41, .1, .34); c.stroke();
    // Mouth and teeth
    const open = .1 + .045 * Math.sin(t * 5) * Math.sin(t * 1.1);
    const lip = () => { c.beginPath(); c.moveTo(-.3, .6); c.quadraticCurveTo(0, .58, .3, .6); c.quadraticCurveTo(0, .72 + open * 1.5, -.3, .6); };
    c.fillStyle = "#401518"; lip(); c.fill(); c.save(); lip(); c.clip();
    const tooth = mix([226, 200, 138], [246, 241, 228], k.w);
    for (let i = -4; i < 4; i++) {
      const stain = [.5, .15, .75, .2, 0, .45, .1, .6][i + 4] * (1 - k.s);
      c.fillStyle = rgb(mix(tooth, [176, 136, 72], stain)); c.fillRect(i * .066 + .003, .57, .06, .12);
    }
    c.restore(); c.strokeStyle = rgb(mix(skin, [165, 45, 55], .65)); c.lineWidth = .05; c.lineJoin = "round"; lip(); c.closePath(); c.stroke();
    c.restore();
  }

  function desk(c, w, h, t) {
    c.fillStyle = "#7b5a3e"; c.fillRect(0, h * .55, w, h);
    c.save(); c.translate(w * (.4 + .02 * Math.sin(t * .5)), h * .5); c.fillStyle = "#23262b"; c.fillRect(0, 0, w * .34, h * .28);
    c.fillStyle = "#b9c7cf"; c.fillRect(w * .01, h * .015, w * .32, h * .23); c.restore();
    c.fillStyle = "#e9e4da"; c.fillRect(w * .18, h * .6, w * .09, h * .17); c.beginPath(); c.lineWidth = h * .015; c.strokeStyle = "#e9e4da"; c.arc(w * .27, h * .68, h * .04, -1.4, 1.4); c.stroke();
  }

  return { pool, draw, folder: "~/Movies/Retouched", frameMs: 1400, clipMs: 4200, tweakMs: 350, videoMs: v => 3000 + v.dur * 220,
    minutes: v => v.dur * v.fps / 4.7 / 60 };
})();
