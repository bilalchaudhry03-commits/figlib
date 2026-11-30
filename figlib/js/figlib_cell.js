/* figlib_cell.js -- flat grey cell-biology context: chromatin, nucleolus, ER, Golgi, mitochondria.
   From figlib (python -m figlib.jslib); load with <script src="figlib_cell.js">.

   Context, not subject: everything is drawn in neutral greys so the figure's own protein, in a
   palette colour, stays the thing to look at. Each drawer appends to an SVG <g> and returns obstacle
   circles [[x, y, rad], ...] to hand to figlibScatter's `avoid`, so copies placed afterwards keep
   clear of the organelles:

     const g = document.getElementById("context"), avoid = [];
     avoid.push(...figlibCell.chromatin(g, {cx, cy, r: 110, rnd}));        // inside a nucleus of radius r
     avoid.push(...figlibCell.nucleolus(g, {x, y, r: 22}));
     avoid.push(...figlibCell.er(g, {cx, cy, r: 110, from: 100, to: 210}));  // sheets around the nucleus, degrees
     avoid.push(...figlibCell.golgi(g, {x, y, facing: -125}));            // stack faces `facing` degrees
     avoid.push(...figlibCell.mitochondrion(g, {x, y, len: 84, w: 32, deg: 70}));

   Colours: figlibCell.STYLE (ink_3 strokes, a near-white fill); override per call with
   {stroke, fill}. Drawn from the generals talk's S02 cell (2026-11-30). */
(function () {
  const NS = "http://www.w3.org/2000/svg";
  const STYLE = {stroke: "#8a8985", fill: "#f1f0ec", dense: "#d6d4cf"};
  function el(parent, tag, attrs) {
    const e = document.createElementNS(NS, tag);
    for (const k in attrs) e.setAttribute(k, attrs[k]);
    parent.appendChild(e);
    return e;
  }
  const col = (o, k) => o[k] || STYLE[k];
  function along(path, step, rad, out) {             // sample a drawn path into obstacle circles
    const L = path.getTotalLength(), pts = [];
    const at = [];
    for (let s = 0; s < L; s += step) at.push(s);
    at.push(L);                                      // the end too: a round cap reaches past the last step
    for (const s of at) {
      const p = path.getPointAtLength(s);
      pts.push([p.x, p.y]);
      out.push([p.x, p.y, rad]);
    }
    return pts;
  }
  const spline = P => P.map((p, i) => {            // Catmull-Rom through P
    if (i === 0) return `M${p[0]},${p[1]}`;
    const a = P[Math.max(i - 2, 0)], b = P[i - 1], d = P[Math.min(i + 1, P.length - 1)];
    return `C${b[0] + (p[0] - a[0]) / 6},${b[1] + (p[1] - a[1]) / 6} ` +
           `${p[0] - (d[0] - b[0]) / 6},${p[1] - (d[1] - b[1]) / 6} ${p[0]},${p[1]}`;
  }).join(" ");

  // Bead-on-string strands at random inside a nucleus of radius r centred (cx, cy).
  function chromatin(g, o) {
    let seed = o.seed || 7;                          // own generator, so figlib_scatter.js is optional
    const rnd = o.rnd || (() => { seed = (seed * 16807) % 2147483647; return (seed - 1) / 2147483646; });
    const out = [];
    for (let k = 0; k < (o.strands || 3); k++) {
      const P = [];
      let a = rnd() * 2 * Math.PI;
      for (let j = 0; j < 6; j++) {
        a += (rnd() - 0.5) * 2.4;
        const rr = 20 + rnd() * (o.r - 40);
        P.push([o.cx + rr * Math.cos(a), o.cy + rr * Math.sin(a)]);
      }
      const path = el(g, "path", {d: spline(P), fill: "none", stroke: col(o, "stroke"), "stroke-width": 2.5});
      for (const [x, y] of along(path, 13, 9, out))
        el(g, "circle", {cx: x, cy: y, r: 4.5, fill: col(o, "stroke")});
    }
    return out;
  }

  function nucleolus(g, o) {
    el(g, "circle", {cx: o.x, cy: o.y, r: o.r, fill: o.fill || STYLE.dense});
    return [[o.x, o.y, o.r + 2]];
  }

  // Wavy sheets hugging a nucleus (cx, cy, r) between angles `from` and `to` (degrees, clockwise from +x).
  function er(g, o) {
    const out = [], from = o.from ?? 100, to = o.to ?? 210;
    for (let j = 0; j < (o.sheets || 3); j++) {
      const rr = o.r + 24 + 18 * j, pts = [];
      for (let t = 0; t <= 1.0001; t += 0.02) {
        const ang = (from + (to - from) * t) * Math.PI / 180, w = rr + 3.5 * Math.sin(t * 22);
        pts.push(`${(o.cx + w * Math.cos(ang)).toFixed(1)},${(o.cy + w * Math.sin(ang)).toFixed(1)}`);
      }
      along(el(g, "path", {d: "M" + pts.join(" L"), fill: "none", stroke: col(o, "stroke"), "stroke-width": 4,
                           "stroke-linecap": "round"}), 10, 6, out);
    }
    return out;
  }

  // Four stacked cisternae (outlined arcs) and three vesicles, centred (x, y). The stack's convex side
  // points `facing` degrees (toward the nucleus, usually).
  function golgi(g, o) {
    const out = [], fd = o.facing ?? -125, mid = fd * Math.PI / 180;
    const cx = o.x - 68.5 * Math.cos(mid), cy = o.y - 68.5 * Math.sin(mid);   // the arcs' shared centre
    for (let j = 0; j < 4; j++) {
      const rr = 46 + 15 * j, half = (34 - 4 * j) * Math.PI / 180;
      const xa = cx + rr * Math.cos(mid - half), ya = cy + rr * Math.sin(mid - half);
      const xb = cx + rr * Math.cos(mid + half), yb = cy + rr * Math.sin(mid + half);
      const d = `M${xa},${ya} A${rr},${rr} 0 0 1 ${xb},${yb}`;
      el(g, "path", {d, fill: "none", stroke: col(o, "stroke"), "stroke-width": 12, "stroke-linecap": "round"});
      along(el(g, "path", {d, fill: "none", stroke: col(o, "fill"), "stroke-width": 7, "stroke-linecap": "round"}),
            8, 8, out);
    }
    const rot = (fd + 125) * Math.PI / 180, c = Math.cos(rot), s = Math.sin(rot);
    for (const [dx, dy] of [[-52.7, 46.1], [59.3, -37.9], [75.3, -7.9]]) {   // laid out for facing -125
      const x = o.x + c * dx - s * dy, y = o.y + s * dx + c * dy;
      el(g, "circle", {cx: x, cy: y, r: 7, fill: col(o, "fill"), stroke: col(o, "stroke"), "stroke-width": 2.5});
      out.push([x, y, 9]);
    }
    return out;
  }

  // A capsule with zig-zag cristae, length `len`, width `w`, centred (x, y), rotated `deg`.
  function mitochondrion(g, o) {
    const len = o.len || 84, w = o.w || 32, deg = o.deg || 0;
    const m = el(g, "g", {transform: `translate(${o.x},${o.y}) rotate(${deg})`});
    el(m, "rect", {x: -len / 2, y: -w / 2, width: len, height: w, rx: w / 2,
                   fill: col(o, "fill"), stroke: col(o, "stroke"), "stroke-width": 2.5});
    const z = [], n = 7;
    for (let i = 0; i <= n; i++) z.push(`${-len / 2 + w / 2 + i * (len - w) / n},${(i % 2 ? 1 : -1) * (w / 2 - 5)}`);
    el(m, "polyline", {points: z.join(" "), fill: "none", stroke: col(o, "stroke"), "stroke-width": 2,
                       "stroke-linejoin": "round"});
    const rad = deg * Math.PI / 180;
    return [-0.33, 0, 0.33].map(f => [o.x + f * len * Math.cos(rad), o.y + f * len * Math.sin(rad), w / 2 + 6]);
  }

  window.figlibCell = {STYLE, chromatin, nucleolus, er, golgi, mitochondrion};
})();
