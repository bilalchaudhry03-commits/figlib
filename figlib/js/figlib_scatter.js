/* figlib_scatter.js -- copies scattered in a region, clear of obstacles and of each other.
   From figlib (python -m figlib.jslib); load with <script src="figlib_scatter.js">.

   const r = figlibScatter(group, {
     n: 45, r: 19,                         // how many, and each copy's radius (canvas units)
     bbox: [x0, y0, x1, y1],               // where to sample centres
     inside: (x, y) => ...,                // true where a centre may go (in the cytoplasm, ...)
     avoid: [[x, y, rad], ...],            // circles to keep clear of; figlibCell's drawers return these
     gap: 6,                               // extra space between copies
     placed: [],                           // share one array across calls (nucleus, then cytoplasm)
     rnd: figlibRandom(7),                 // share one generator across calls; deterministic
     draw: (x, y, i, rnd) => ...,          // must append exactly ONE element to `group` per copy
   });                                     // -> {placed: k, positions}

   Each call ADDS n to the group's data-expected-count, so when the region is too full and fewer
   than n fit, `python -m figlib.check_layout` fails with COUNT instead of the figure quietly
   showing fewer copies than its caption, or its argument, says. Give each call's copies a group
   of their own (or share one group between calls that should be counted together). */
window.figlibRandom = function (seed) {
  let s = seed || 1;
  return () => { s = (s * 16807) % 2147483647; return (s - 1) / 2147483646; };
};

window.figlibScatter = function (group, o) {
  const rnd = o.rnd || figlibRandom(o.seed || 1);
  const [x0, y0, x1, y1] = o.bbox, r = o.r, gap = o.gap ?? 6;
  const avoid = o.avoid || [], placed = o.placed || [];
  const want = parseInt(group.getAttribute("data-expected-count") || "0", 10) + o.n;
  group.setAttribute("data-expected-count", String(want));
  let k = 0, tries = 0;
  const limit = o.tries || 50000;
  while (k < o.n && tries++ < limit) {
    const x = x0 + rnd() * (x1 - x0), y = y0 + rnd() * (y1 - y0);
    if (!o.inside(x, y)) continue;
    if (placed.some(q => Math.hypot(q[0] - x, q[1] - y) < 2 * r + gap)) continue;
    if (avoid.some(a => Math.hypot(a[0] - x, a[1] - y) < a[2] + r)) continue;
    placed.push([x, y]);
    o.draw(x, y, k, rnd);
    k++;
  }
  return {placed: k, positions: placed};
};
