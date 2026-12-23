LAYOUT_PROBES_JS = r"""
const vm = require('vm');
const fs = require('fs');

const src = fs.readFileSync(process.argv[2], 'utf8');

function StubResizeObserver() { this.observe = () => {}; this.disconnect = () => {}; }
function StubMutationObserver() { this.observe = () => {}; this.disconnect = () => {}; }

const document = {
  documentElement: {},
  fonts: { ready: Promise.resolve() },
  querySelectorAll: () => [],
  createElementNS: () => ({
    setAttribute() {},
    appendChild() {},
    remove() {},
    getBBox: () => ({ width: 0, height: 0 }),
  }),
};
const sandbox = {
  console,
  window: {},
  document,
  requestAnimationFrame: (fn) => setTimeout(fn, 0),
  getComputedStyle: () => ({ getPropertyValue: () => '' }),
  ResizeObserver: StubResizeObserver,
  MutationObserver: StubMutationObserver,
};
sandbox.window.document = document;
sandbox.window.CSS = { escape: (s) => String(s) };
sandbox.Render = {
  esc: (s) => String(s),
  slug: (s) => String(s),
  cap: (s) => s.charAt(0).toUpperCase() + s.slice(1),
  anchored: (o) => o.html,
};
sandbox.window.Render = sandbox.Render;
vm.createContext(sandbox);
vm.runInContext(src, sandbox, { filename: process.argv[2] });

const _ = sandbox.window.Render.diagram._;
const results = {};

{
  const nodes = [{ id: 'a' }, { id: 'b' }, { id: 'c' }, { id: 'd' }];
  const edges = [
    { from: 'a', to: 'b' },
    { from: 'a', to: 'c' },
    { from: 'b', to: 'd' },
    { from: 'c', to: 'd' },
  ];
  const layout = _.layered(nodes, edges, {});
  results.ranks = Object.fromEntries(nodes.map((n) => [n.id, layout.rank.get(n.id)]));
}
{
  const nodes = [{ id: 'a' }, { id: 'b' }, { id: 'c' }];
  const edges = [{ from: 'a', to: 'b' }, { from: 'b', to: 'c' }, { from: 'c', to: 'a' }];
  results.backCount = _.layered(nodes, edges, {}).back.size;
}
{
  const nodes = [{ id: 'a' }, { id: 'b' }, { id: 'c' }, { id: 'd' }];
  const edges = [{ from: 'a', to: 'b' }, { from: 'b', to: 'c' }, { from: 'c', to: 'd' }];
  // A single-file chain never needs a second half-column: cols2 == 2 is one
  // whole node-width, not the old cols == 1.
  results.cols2 = _.layered(nodes, edges, {}).cols2;
}
{
  const values = [6, 6, 4, 3, 2, 2, 1];
  const w = 16; const h = 9;
  const rects = _.squarify(values, w, h);
  results.squarifyArea = w * h;
  results.squarifyTotal = rects.reduce((s, r) => s + r.w * r.h, 0);
  results.squarifyRatios = rects.map((r, i) => (r.w * r.h) / values[i]);
}
{
  results.ticks = _.ticks(-3, 47, 5);
}
{
  const over = { nodes: 10, edges: 2, ids: ['a', 'b'] };
  const dup = { nodes: 2, edges: 1, ids: ['a', 'a'] };
  const ok = { nodes: 2, edges: 1, ids: ['a', 'b'] };
  results.overBudget = _.check('dependency', {}, over);
  results.duplicateIds = _.check('dependency', {}, dup);
  results.withinBudget = _.check('dependency', {}, ok);
}
{
  // p(0) -> q,r (1) -> s (2) -> t (3): a rank-skipping edge (p->t, span 3)
  // now gets its own 2-dummy chain instead of a margin lane -- layered() no
  // longer has ANY lane edges of its own (isLane is a swimlane-only concept
  // once a layout carries chainOf).
  const nodes = [{ id: 'p' }, { id: 'q' }, { id: 'r' }, { id: 's' }, { id: 't' }];
  const edges = [
    { from: 'p', to: 'q' },
    { from: 'p', to: 'r' },
    { from: 'q', to: 's' },
    { from: 'r', to: 's' },
    { from: 's', to: 't', label: 'ships' },
    { from: 'p', to: 't' },
  ];
  const layout = _.layered(nodes, edges, {});
  results.laneCount = _.laneEdges(layout, edges).length;
  const ptInfo = layout.chainOf.get(edges[5]);
  results.ptSpan = ptInfo.span;
  results.ptChainLength = ptInfo.chain.length;
  results.ptRev = ptInfo.rev;
}
{
  // fanFrac spreads siblings evenly, but an odd-sized fan's middle slot
  // must NOT land at exactly 0.5 (its box's own centre) -- that is the
  // exact coincidence a barycenter-centred sibling elsewhere can also
  // land on (R3). n === 1 has no sibling to spread from and stays centred.
  results.fanFracOddMiddle = _.fanFrac(1, 3);
  results.fanFracEven = [_.fanFrac(0, 2), _.fanFrac(1, 2)];
  results.fanFracSingle = _.fanFrac(0, 1);
}
{
  // A parent with two children centres over them (half-column placement):
  // A's own centre lands exactly on the midpoint of B and C's centres.
  const nodes = [{ id: 'A' }, { id: 'B' }, { id: 'C' }];
  const edges = [{ from: 'A', to: 'B' }, { from: 'A', to: 'C' }];
  const layout = _.layered(nodes, edges, {});
  // every real node is 2 half-columns wide
  const centerOf = (id) => layout.pos.get(id).col + 1;
  results.parentCenter = centerOf('A');
  results.childMidpoint = (centerOf('B') + centerOf('C')) / 2;
}
{
  // A 2-cycle's back edge (B->A) is reversed for layering (layFrom is its
  // OWN target, e.to), never lane-routed: span 1 needs no dummy at all.
  const nodes = [{ id: 'A' }, { id: 'B' }];
  const edges = [{ from: 'A', to: 'B' }, { from: 'B', to: 'A' }];
  const layout = _.layered(nodes, edges, {});
  const info = layout.chainOf.get(edges[1]);
  results.backRev = info.rev;
  results.backSpan = info.span;
  results.backChain = info.chain;
  results.backIsLane = _.isLane(layout, edges[1]);
}
{
  // Crafted 3-rank fan-in/fan-out (within the 9-node/12-edge budget) whose
  // barycenter-only ordering leaves 4 crossings; the transpose pass (exact
  // crossing count, dummies included) brings the SAME graph down to 2.
  const nodes = [
    { id: 'a0' }, { id: 'a1' }, { id: 'a2' }, { id: 'a3' },
    { id: 'b0' }, { id: 'b1' }, { id: 'b2' }, { id: 'c0' }, { id: 'c1' },
  ];
  const edges = [
    { from: 'a0', to: 'b0' }, { from: 'a0', to: 'b2' }, { from: 'a1', to: 'b2' },
    { from: 'a2', to: 'b0' }, { from: 'a2', to: 'b1' }, { from: 'a3', to: 'b2' },
    { from: 'a3', to: 'b0' }, { from: 'b0', to: 'c1' }, { from: 'b1', to: 'c1' },
    { from: 'b2', to: 'c0' },
  ];
  const layout = _.layered(nodes, edges, {});
  const byRank = new Map();
  for (const [id, p] of layout.pos) {
    if (!byRank.has(p.rank)) byRank.set(p.rank, []);
    byRank.get(p.rank).push([id, p.col]);
  }
  for (const arr of byRank.values()) arr.sort((x, y) => x[1] - y[1]);
  const orderOf = new Map();
  for (const arr of byRank.values()) arr.forEach(([id], i) => orderOf.set(id, i));
  const ranks = [...byRank.keys()].sort((x, y) => x - y);
  let crossings = 0;
  for (let r = 0; r < ranks.length - 1; r += 1) {
    const pairs = edges
      .filter((e) => (
        layout.pos.get(e.from).rank === ranks[r]
        && layout.pos.get(e.to).rank === ranks[r + 1]
      ))
      .map((e) => [orderOf.get(e.from), orderOf.get(e.to)])
      .sort((x, y) => x[0] - y[0]);
    for (let i = 0; i < pairs.length; i += 1) {
      for (let j = i + 1; j < pairs.length; j += 1) {
        if (pairs[j][1] < pairs[i][1]) crossings += 1;
      }
    }
  }
  results.transposeCrossings = crossings;
}
{
  // Per-channel tracks: a 3-way fan (busy) vs. a single straight edge
  // (quiet) one rank later -- each channel sizes to its OWN load.
  const nodes = [{ id: 'A' }, { id: 'B' }, { id: 'C' }, { id: 'D' }, { id: 'E' }];
  const edges = [
    { from: 'A', to: 'B' }, { from: 'A', to: 'C' },
    { from: 'A', to: 'D' }, { from: 'D', to: 'E' },
  ];
  const layout = _.layered(nodes, edges, {});
  results.busyTracks = layout.channels[0].tracks;
  results.quietTracks = layout.channels[1].tracks;
}
{
  // Port rule regression (R9/R10): a decision-shaped root fanning to two
  // children sits at a DIFFERENT half-column than either child (hop.straight
  // is false -- this is a real elbow candidate, not the trivial same-column
  // case), but each child's own box still overlaps the root's box on the
  // cross axis, exactly the reported S-bend shape. route() must draw each
  // edge as ONE straight segment landing inside that overlap, not an elbow
  // toward the root's own raw centre (which sits outside the left child's
  // box entirely here). A minimal fake DOM stands in for real layout: only
  // the two things route()/wires() actually read, getBoundingClientRect()
  // and a scriptable document.createElementNS('g'), are the pieces under
  // test -- everything else about drawing (paths, markers, labels) is
  // exercised for real, just against rects this test controls directly.
  const nodes = [{ id: 'root' }, { id: 'left' }, { id: 'right' }];
  const edges = [{ from: 'root', to: 'left' }, { from: 'root', to: 'right' }];
  const layout = _.layered(nodes, edges, {});

  const rects = {
    root: { left: 150, top: 0, width: 300, height: 50 }, // x: 150-450
    left: { left: 50, top: 100, width: 200, height: 50 }, // x: 50-250 (overlaps root)
    right: { left: 350, top: 100, width: 200, height: 50 }, // x: 350-550 (overlaps root)
  };
  const nodeEls = nodes.map((n) => ({
    dataset: { id: n.id }, getBoundingClientRect: () => rects[n.id],
  }));
  const canvasRect = { left: 0, top: 0, width: 1000, height: 1000 };
  const svg = {
    textContent: '',
    setAttribute() {},
    appendChild() {},
    querySelectorAll: () => [],
  };
  const fig = {
    dataset: {},
    querySelector: (sel) => {
      if (sel === '.dg-wires') return svg;
      if (sel !== '.dg-canvas') return null;
      return {
        getBoundingClientRect: () => canvasRect,
        scrollWidth: 1000, scrollHeight: 1000, clientWidth: 1000, clientHeight: 1000,
      };
    },
    querySelectorAll: (sel) => (sel === '.dg-node[data-id]' ? nodeEls : []),
  };
  document.createElementNS = () => {
    const attrs = {}; let html = '';
    return {
      setAttribute(k, v) { attrs[k] = v; },
      getAttribute(k) { return attrs[k]; },
      set innerHTML(v) { html = v; },
      get innerHTML() { return html; },
      querySelector(sel) {
        if (sel !== '.dg-line') return null;
        const m = /<path class="dg-line" d="([^"]*)"/.exec(html);
        return m ? { getAttribute: () => m[1] } : null;
      },
    };
  };

  // route() never hands its drawn <g> elements back out, so capture them at
  // the one seam that does: svg.appendChild.
  const edgeD = {};
  const drawn = [];
  svg.appendChild = (g) => drawn.push(g);
  _.route(fig, layout, edges, { dir: 'TB' });
  function pointsOf(d) {
    const cmds = d.match(/[MVHL][^MVHL]*/g) || [];
    let cur = null; const pts = [];
    for (const c of cmds) {
      const cmd = c[0];
      const nums = c.slice(1).trim().split(/\s+/).map(Number);
      if (cmd === 'M') cur = { x: nums[0], y: nums[1] };
      else if (cmd === 'V') cur = { x: cur.x, y: nums[0] };
      else if (cmd === 'H') cur = { x: nums[0], y: cur.y };
      else cur = { x: nums[0], y: nums[1] };
      pts.push({ ...cur });
    }
    return pts;
  }
  for (const g of drawn) {
    const line = g.querySelector('.dg-line');
    const pts = pointsOf(line.getAttribute('d'));
    const to = g.getAttribute('data-to');
    edgeD[to] = pts;
  }
  results.portRuleLeftPoints = edgeD.left.length;
  results.portRuleLeftX = edgeD.left.map((p) => p.x);
  results.portRuleRightPoints = edgeD.right.length;
  results.portRuleRightX = edgeD.right.map((p) => p.x);
}

"""
