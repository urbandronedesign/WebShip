// Rooms of a scene, the pure half (no three, no files): tests/rooms.test.mjs drives it with synthetic floors,
// rooms_export.mjs with the columns it samples from collision.glb. The viewer only reads the result (viewer/rooms.js).
//
// The floor is a grid of COLUMNS (cell metres, glTF x / z); a column holds every floor-like surface a ray down it met
// (its LEVELS: y, and `head`, the free height above it, null = open sky). A level is a NODE; two 4-neighbouring nodes
// JOIN when their floors are within `step` (stairs, thresholds) and nothing stands between them at sight height
// (`sight(a, b)`, the caller's ray: walls and door heads block it, furniture does not). The nodes under a table or a
// bed are kept (low head: not standable, but part of the room's footprint), so a cluttered room stays one piece and
// its furniture does not fake narrow passages.
//   1. zones = the joined components (of the standable nodes; the others join the zone next to them). A zone mostly lying 0.2..1.6 m over another floor of the same columns is a
//      furniture top (a bed, a table), an open zone over another floor is a roof, a zone no visitor can climb to (within
//      `climb` of a reachable one) is a wardrobe top: none of them are rooms.
//   2. inside a zone, a door with no head over it (or one under the sight height) is the narrow part between two wide
//      parts: the distance to the zone's edge (8-neighbour chamfer) is the watershed field, the CORES are where it is at
//      least `core` (half the widest passage that still splits), each core of at least `minCore` m2 seeds a room, and
//      every node goes to the core it reaches first (a breadth-first flood from all cores at once). An L-shaped room
//      has one connected core: one room. Fragments under `minRoom` go to the neighbour they share the longest edge with.
//   3. a whole zone under `minRoom` (a closet, a wall's strip) is dropped, so is a room with nowhere to stand.
// Then per room: area, floor, open (most of it under the sky), the standing CANDIDATES (standable nodes, farthest from
// anything first, then nearest the room's widest point; the caller keeps the first a visitor can really stand on), and
// the name (nameRooms: what stands in the room), the owner's overrides (applyOverrides), the list order (orderRooms).
export const ROOM_DEFAULTS = {
  cell: 0.1,          // m: grid cell (rooms_export.mjs widens it on a large site: at most ~450 cells along the longest side)
  headroom: 1.9,      // m: a floor with this much free height (or open sky) over it is standable
  step: 0.35,         // m: neighbouring floors this close join (stairs, a threshold)
  climb: 1.5,         // m: a zone is reachable when it borders a reachable one within this (a podium's steps)
  core: 0.55,         // m: distance to the edge a room's core keeps; passages narrower than 2 x core split rooms
  minCore: 0.8,       // m2: a smaller core seeds no room (the bulge of an alcove)
  minRoom: 2.0,       // m2: smaller rooms are dropped (a closet) or, as a piece of a split, merged
  minWidth: 0.8,      // m: a room no 0.8 m circle fits in is a strip along something (a path's edge), not a room
  header: 0.5,        // m: door-head edges (sight 'head') held by walls this far apart are a doorway, else a lamp
  furniture: [0.2, 1.6],   // m: a zone this far over another floor in most of its columns is a furniture top
  clearMin: 0.35,     // m: a standing candidate keeps at least this to anything (the capsule's 0.3 m radius + slack)
  candidates: 40,     // standing candidates returned per room, best first
  tries: 80,          // standable nodes tried (canStand) before a piece counts as nowhere to stand
};

const SQRT2 = Math.SQRT2;

// floor: { w, h, cell, origin: [x0, z0], cols: Array(w * h) of [{ y, head }] (any order) }
// sight(a, b): nodes { i, j, y, head } of two 4-neighbouring columns; true = nothing between them at sight height
// opts: ROOM_DEFAULTS overrides, start: [x, y, z] (the main zone: the one holding it), canStand(x, y, z) -> point | null
// -> { rooms: [{ nodes: [node ids], area, floorY, yMin, yMax, open, bounds, peak, width, candidates: [{ x, y, z, clear }],
//                stand: { x, y, z, clear } | undefined }],
//      nodes: { i, j, y, head, stand, room } arrays, zones: count, dropped: [{ why, area }] }
export function segmentRooms(floor, sight, opts = {}) {
  const o = { ...ROOM_DEFAULTS, ...opts };
  const { w, h, cell } = floor;
  const [x0, z0] = floor.origin || [0, 0];
  const a1 = cell * cell;
  // ---- nodes, column by column (levels sorted bottom up: layer order for the viewer's grid)
  const colStart = new Int32Array(w * h + 1);
  const N = [];
  for (let c = 0; c < w * h; c++) {
    colStart[c] = N.length;
    const lv = (floor.cols[c] || []).filter(l => l && Number.isFinite(l.y)).slice().sort((p, q) => p.y - q.y);
    for (const l of lv) {
      const head = l.head == null ? null : l.head;
      N.push({ i: c % w, j: Math.floor(c / w), c, y: l.y, head, stand: head == null || head >= o.headroom, room: -1 });
    }
  }
  colStart[w * h] = N.length;
  const n = N.length;
  const nodesAt = (i, j) => {
    if (i < 0 || j < 0 || i >= w || j >= h) return [];
    const c = j * w + i, out = [];
    for (let k = colStart[c]; k < colStart[c + 1]; k++) out.push(k);
    return out;
  };
  // ---- joins (4-neighbours): adj = joined (step + sight). sight() may answer 'head': clear at waist height, blocked at
  // sight height (a door head, or a pendant lamp). The heads that line up over at least `header` metres are door heads:
  // the zone stays joined through them, but its distance field (the watershed below) sees them as an edge, so a doorway
  // splits two rooms even when it is wider than 2 x core. A pendant (a short ring of such edges) changes nothing.
  const adj = Array.from({ length: n }, () => []);
  const heads = [], walls = new Set();
  for (let a = 0; a < n; a++) {
    const A = N[a];
    for (const [di, dj] of [[1, 0], [0, 1]]) {
      for (const b of nodesAt(A.i + di, A.j + dj)) {
        const B = N[b];
        if (Math.abs(A.y - B.y) > o.step) continue;
        const s = sight(A, B);
        if (s) { adj[a].push(b); adj[b].push(a); }
        if (s === 'head' && A.stand && B.stand) heads.push([a, b]);     // a doorway is floor one can stand on
        if (!s) { walls.add(A.i + ',' + A.j); walls.add(B.i + ',' + B.j); }
      }
    }
  }
  const cut = doorHeads(N, heads, walls, cell, o.header);
  const adjD = cut.size ? adj.map((l, a) => l.filter(b => !cut.has(a < b ? a * n + b : b * n + a))) : adj;
  // ---- 1. zones: flooded over STANDABLE nodes only; the others (under a table, a bed, a wall's foot, the slats of a
  // blind) are then given to the zone that reaches them first. They never link two zones: Vol3's blinds, one slat 3 cm
  // over the next, made a ladder from the living room's floor to the roof when every node could join.
  const zone = new Int32Array(n).fill(-1);
  const zones = [];
  for (let s = 0; s < n; s++) {
    if (zone[s] >= 0 || !N[s].stand) continue;
    const z = zones.length, list = [s];
    zone[s] = z;
    for (let q = 0; q < list.length; q++) for (const b of adj[list[q]]) if (zone[b] < 0 && N[b].stand) { zone[b] = z; list.push(b); }
    zones.push({ nodes: list, keep: true, why: '' });
  }
  for (let front = zones.flatMap(Z => Z.nodes); front.length;) {
    const next = [];
    for (const a of front) for (const b of adj[a]) if (zone[b] < 0) { zone[b] = zone[a]; zones[zone[a]].nodes.push(b); next.push(b); }
    front = next;
  }
  const dropped = [];
  const zoneArea = z => zones[z].nodes.length * a1;
  for (const Z of zones) {
    const ns = Z.nodes;
    const stand = ns.filter(k => N[k].stand).length;
    if (!stand) { Z.keep = false; Z.why = 'nowhere to stand'; continue; }
    let over = 0, below = 0, open = 0;
    for (const k of ns) {
      const A = N[k];
      let fur = false, any = false;
      for (const b of nodesAt(A.i, A.j)) {
        if (b === k || N[b].y >= A.y) continue;
        any = true;
        const d = A.y - N[b].y;
        if (d >= o.furniture[0] && d <= o.furniture[1]) fur = true;
      }
      if (fur) over++;
      if (any) below++;
      if (A.head == null) open++;
    }
    if (over * 2 > ns.length) { Z.keep = false; Z.why = 'furniture top'; }
    else if (open * 2 > ns.length && below * 2 > ns.length) { Z.keep = false; Z.why = 'roof'; }
  }
  // reachable: from the zone with the most standable floor (or the one holding opts.start), across borders within climb
  const keptZ = zones.map((Z, z) => z).filter(z => zones[z].keep);
  if (keptZ.length) {
    let main = keptZ.reduce((m, z) => (zones[z].nodes.length > zones[m].nodes.length ? z : m), keptZ[0]);
    if (opts.start) {
      const s = nodeAtPoint(N, colStart, w, h, cell, x0, z0, opts.start, 1.0);
      if (s >= 0 && zone[s] >= 0 && zones[zone[s]].keep) main = zone[s];
    }
    const links = new Map();
    for (let a = 0; a < n; a++) {
      const A = N[a];
      for (const [di, dj] of [[1, 0], [0, 1], [-1, 0], [0, -1]]) {
        for (const b of nodesAt(A.i + di, A.j + dj)) {
          if (zone[a] < 0 || zone[b] < 0 || zone[a] === zone[b] || Math.abs(A.y - N[b].y) > o.climb) continue;
          if (!links.has(zone[a])) links.set(zone[a], new Set());
          links.get(zone[a]).add(zone[b]);
        }
      }
    }
    const seen = new Set([main]), todo = [main];
    while (todo.length) for (const b of links.get(todo.pop()) || []) if (!seen.has(b)) { seen.add(b); todo.push(b); }
    for (const z of keptZ) if (!seen.has(z)) { zones[z].keep = false; zones[z].why = 'out of reach'; }
  }
  for (const Z of zones) if (!Z.keep) dropped.push({ why: Z.why, area: +(Z.nodes.length * a1).toFixed(2) });

  // canStand(x, y, z) -> the feet point a visitor can stand on there, or null (rooms_export.mjs: physics.js teleportTarget)
  const canStand = opts.canStand || ((x, y, z) => ({ x, y, z }));
  const standCache = new Map();
  const standAt = k => {
    if (!standCache.has(k)) standCache.set(k, canStand(x0 + (N[k].i + 0.5) * cell, N[k].y, z0 + (N[k].j + 0.5) * cell));
    return standCache.get(k);
  };

  // ---- 2. the ARCHITECTURE's distance field: how far each node is from its zone's edge, where an edge is a wall, a door
  // head or the end of the floor, never furniture: two neighbours of one zone count as joined when sight says so (minus
  // the door heads) and also when both are furniture nodes (not standable: under a table, the table's own base blocks
  // the low ray). Vol3's dining table and chairs, as edges, pinched its open plan into four "rooms".
  const adjA = Array.from({ length: n }, () => []);
  for (let a = 0; a < n; a++) {
    const A = N[a];
    if (zone[a] < 0) continue;
    for (const [di, dj] of [[1, 0], [0, 1]]) {
      for (const b of nodesAt(A.i + di, A.j + dj)) {
        if (zone[b] !== zone[a] || Math.abs(A.y - N[b].y) > o.step) continue;
        const key = a < b ? a * n + b : b * n + a;
        if (cut.has(key)) continue;
        if (adj[a].includes(b) || (!A.stand && !N[b].stand)) { adjA[a].push(b); adjA[b].push(a); }
      }
    }
  }
  const dist = edgeDistance(N, adjA, colStart, w, h, cell, k => zone[k], o.step);

  // cores (dist >= core, at least minCore) seed rooms; every node goes to the core it reaches first (breadth-first over
  // adjA from all cores at once)
  const lists = [], ctx = { nodes: N, cell, dist, o, standAt };
  for (let z = 0; z < zones.length; z++) {
    const Z = zones[z];
    if (!Z.keep) continue;
    if (zoneArea(z) < o.minRoom) { Z.keep = false; dropped.push({ why: 'too small', area: +zoneArea(z).toFixed(2) }); continue; }
    const inZ = k => zone[k] === z;
    const coreOf = new Map();
    const cores = [];
    for (const s of Z.nodes) {
      if (dist[s] < o.core || coreOf.has(s)) continue;
      const list = [s];
      coreOf.set(s, cores.length);
      for (let q = 0; q < list.length; q++) for (const b of adjA[list[q]]) {
        if (inZ(b) && dist[b] >= o.core && !coreOf.has(b)) { coreOf.set(b, cores.length); list.push(b); }
      }
      cores.push(list);
    }
    const seeds = cores.filter(c => c.length * a1 >= o.minCore);
    for (const ks of grow(Z.nodes, seeds.length ? seeds : [Z.nodes], adjA, ctx)) lists.push(ks);
  }
  const seg = { nodes: N, colStart, zones: zones.length, dropped, w, h, cell, origin: [x0, z0], dist, adjA, o, standAt, canStand };
  seg.rooms = describe(seg, lists);
  return seg;
}

// the nodes split among seed sets: each node to the seed it reaches first (breadth-first over adj, inside `nodes`); then
// the pieces under minRoom or with nowhere a visitor can stand (canStand: the viewer's teleport check) merge into the
// neighbour sharing the longest edge with them. -> lists of node ids
function grow(nodes, seeds, adj, ctx) {
  const inSet = new Set(nodes);
  const label = new Map();
  let front = [];
  seeds.forEach((sd, r) => { for (const k of sd) if (inSet.has(k) && !label.has(k)) { label.set(k, r); front.push(k); } });
  while (front.length) {
    const next = [];
    for (const a of front) for (const b of adj[a]) if (inSet.has(b) && !label.has(b)) { label.set(b, label.get(a)); next.push(b); }
    front = next;
  }
  // what no seed reaches (behind a door head: a closet off the room) is a piece of its own, one per connected part
  let next = seeds.length;
  for (const s0 of nodes) {
    if (label.has(s0)) continue;
    const r = next++, comp = [s0];
    label.set(s0, r);
    for (let q = 0; q < comp.length; q++) for (const b of adj[comp[q]]) if (inSet.has(b) && !label.has(b)) { label.set(b, r); comp.push(b); }
  }
  const parts = new Map();
  for (const [k, r] of label) { if (!parts.has(r)) parts.set(r, []); parts.get(r).push(k); }
  if (parts.size < 2) return [...parts.values()];
  const { nodes: N, cell, dist, o, standAt } = ctx;
  const viable = new Map();
  const isViable = ks => {
    if (ks.length * cell * cell < o.minRoom) return false;
    if (!viable.has(ks)) viable.set(ks, spread(ks.filter(k => N[k].stand).sort((p, q) => dist[q] - dist[p]), o.tries).some(k => standAt(k)));
    return viable.get(ks);
  };
  for (let changed = true; changed && parts.size > 1;) {
    changed = false;
    for (const [r, ks] of [...parts].sort((p, q) => p[1].length - q[1].length)) {
      if (isViable(ks)) continue;
      const border = new Map();
      for (const a of ks) for (const b of adj[a]) { const rb = label.get(b); if (rb !== undefined && rb !== r) border.set(rb, (border.get(rb) || 0) + 1); }
      if (!border.size) continue;
      const to = [...border].sort((p, q) => q[1] - p[1])[0][0];
      for (const k of ks) label.set(k, to);
      parts.set(to, parts.get(to).concat(ks)); parts.delete(r);
      changed = true;
      break;
    }
  }
  return [...parts.values()];
}

// node lists -> rooms (sets node.room): area, floor, open, bounds, the widest point (peak), width, the standing candidates
// (standable nodes farthest from anything that is not standable floor of the same room, then nearest the peak) and the
// standing point (the first candidate canStand accepts). Lists under minRoom or with nowhere to stand are dropped.
function describe(seg, lists) {
  const { nodes: N, cell, origin: [x0, z0], dist, adjA, o, standAt, canStand, dropped } = seg;
  const a1 = cell * cell;
  for (const nd of N) nd.room = -1;
  let out = [];
  for (const ks of lists) {
    const area = ks.length * a1;
    const stands = ks.filter(k => N[k].stand);
    if (area < o.minRoom || !stands.length) { dropped.push({ why: !stands.length ? 'nowhere to stand' : 'too small', area: +area.toFixed(2) }); continue; }
    const ys = ks.map(k => N[k].y).sort((p, q) => p - q);
    const xs = ks.map(k => x0 + (N[k].i + 0.5) * cell), zs = ks.map(k => z0 + (N[k].j + 0.5) * cell);
    let peak = ks[0];
    for (const k of ks) if (dist[k] > dist[peak]) peak = k;
    if (2 * dist[peak] < o.minWidth) { dropped.push({ why: 'too narrow', area: +area.toFixed(2) }); continue; }
    for (const k of ks) N[k].room = out.length;
    out.push({
      nodes: ks, area: +area.toFixed(2),
      floorY: +median(stands.map(k => N[k].y)).toFixed(3), yMin: +ys[0].toFixed(3), yMax: +ys[ys.length - 1].toFixed(3),
      open: ks.filter(k => N[k].head == null).length * 2 > ks.length,
      bounds: { min: [+(minOf(xs) - cell / 2).toFixed(2), +(minOf(zs) - cell / 2).toFixed(2)],
                max: [+(maxOf(xs) + cell / 2).toFixed(2), +(maxOf(zs) + cell / 2).toFixed(2)] },
      peak: { x: x0 + (N[peak].i + 0.5) * cell, y: N[peak].y, z: z0 + (N[peak].j + 0.5) * cell, dist: +dist[peak].toFixed(2) },
      width: +(2 * dist[peak]).toFixed(2),                 // the widest circle that fits: a corridor's width
    });
  }
  // clearance: distance to the nearest node that is not standable floor of the same room (furniture counts here)
  const clear = edgeDistance(N, adjA, seg.colStart, seg.w, seg.h, cell, k => (N[k].stand && N[k].room >= 0 ? N[k].room : -1 - k), o.step);
  for (const R of out) {
    const px = R.peak.x, pz = R.peak.z;
    const need = Math.min(o.clearMin, maxOf(R.nodes.map(q => (N[q].stand ? clear[q] : 0))));   // a tight room: its best
    R.candidates = R.nodes.filter(k => N[k].stand && clear[k] >= need)
      .map(k => ({ x: x0 + (N[k].i + 0.5) * cell, y: N[k].y, z: z0 + (N[k].j + 0.5) * cell, clear: +clear[k].toFixed(2) }))
      .sort((p, q) => q.clear - p.clear || Math.hypot(p.x - px, p.z - pz) - Math.hypot(q.x - px, q.z - pz))
      .slice(0, o.candidates);
    for (const c of R.candidates) { const p = canStand(c.x, c.y, c.z); if (p) { R.stand = { x: p.x, y: p.y, z: p.z, clear: c.clear }; break; } }
    if (!R.stand) {
      const k = spread(R.nodes.filter(q => N[q].stand).sort((p, q) => clear[q] - clear[p]), o.tries).find(q => standAt(q));
      if (k !== undefined) { const p = standAt(k); R.stand = { x: p.x, y: p.y, z: p.z, clear: +clear[k].toFixed(2) }; }
    }
  }
  // a room nobody can stand in (every candidate refused) is no room
  for (const R of out) if (!R.stand) { dropped.push({ why: 'nowhere to stand', area: R.area }); for (const k of R.nodes) N[k].room = -1; }
  out = out.filter(R => R.stand);
  out.forEach((R, r) => { for (const k of R.nodes) N[k].room = r; });
  return out;
}

// ---- open plans: one room of the architecture holding two uses far apart (a kitchen and a sofa 5 m away) becomes one
// room per use, each node to the use whose objects it reaches first (breadth-first over the floor from the nodes under
// each use's objects). uses: per room index, [{ kind, points: [[x, y, z], ...] (the objects' footprint centres) }].
// Only uses in different FAMILIES split (a kitchen and its dining table stay together), at least `apart` metres between
// their objects' centres, in a room of at least 2 x minUse m2; a part that ends up under minRoom or with nowhere to stand
// goes back to its neighbour. -> new seg.rooms (and node.room), each room's `use` set to its kind (or null)
export const USE_FAMILY = { kitchen: 'cook', dining: 'cook', living: 'sit', office: 'work', classroom: 'work', bedroom: 'sleep',
                            bathroom: 'wash', laundry: 'wash' };
export function splitByUse(seg, uses, { apart = 3.0, minUse = 8 } = {}) {
  const { nodes: N, cell, origin: [x0, z0] } = seg;
  const lists = [];
  seg.rooms.forEach((R, r) => {
    const fam = new Map();
    for (const u of uses[r] || []) {
      const f = USE_FAMILY[u.kind];
      if (!f || !u.points.length) continue;
      if (!fam.has(f) || fam.get(f).score < u.score) fam.set(f, u);
    }
    const us = [...fam.values()];
    const centre = u => [0, 2].map(k => u.points.reduce((s, p) => s + p[k], 0) / u.points.length);
    const far = us.length > 1 && us.some((u, i) => us.some((v, j) => j > i && Math.hypot(...[0, 1].map(k => centre(u)[k] - centre(v)[k])) >= apart));
    if (!far || R.area < 2 * minUse) { lists.push({ nodes: R.nodes, use: null }); return; }
    // seeds: the room's nodes under each use's objects (the nearest node when none is under it)
    const seeds = us.map(u => {
      const set = new Set();
      for (const p of u.points) {
        let best = -1, bd = Infinity;
        for (const k of R.nodes) {
          const d = Math.hypot(x0 + (N[k].i + 0.5) * cell - p[0], z0 + (N[k].j + 0.5) * cell - p[2]);
          if (d < bd) { bd = d; best = k; }
        }
        if (best >= 0) set.add(best);
      }
      return [...set];
    });
    const parts = grow(R.nodes, seeds, seg.adjA, seg);
    for (const ks of parts) {
      // which use this part kept: the one whose seeds it holds most of
      const inPart = new Set(ks);
      let best = null, bn = 0;
      us.forEach((u, i) => { const c = seeds[i].filter(k => inPart.has(k)).length; if (c > bn) { bn = c; best = u.kind; } });
      lists.push({ nodes: ks, use: parts.length > 1 ? best : null });
    }
  });
  if (lists.length === seg.rooms.length) return seg.rooms;          // nothing split: the rooms as they were
  const rooms = describe(seg, lists.map(l => l.nodes));
  // describe drops lists: carry the uses over by node
  for (const R of rooms) { const l = lists.find(x => x.nodes === R.nodes); R.use = l ? l.use : null; }
  seg.rooms = rooms;
  return rooms;
}

// door heads: the 'head' edges grouped by the cells they touch (8-connected). A group is a door head when walls hold it at
// both ends: its cells next to a wall edge (walls: cells touching an edge blocked at both heights) lie at least `header`
// apart. A pendant lamp's ring floats in the room (Vol3's dining lamps, 0.6 m wide, were cut as "doors" by size alone).
// -> Set of edge keys (min * n + max)
function doorHeads(N, heads, walls, cell, header) {
  const n = N.length, cut = new Set();
  if (!heads.length) return cut;
  const byCell = new Map();
  heads.forEach(([a, b], e) => {
    for (const k of [a, b]) { const key = N[k].i + ',' + N[k].j; if (!byCell.has(key)) byCell.set(key, []); byCell.get(key).push(e); }
  });
  const nearWall = (i, j) => {
    for (let di = -1; di <= 1; di++) for (let dj = -1; dj <= 1; dj++) if (walls.has((i + di) + ',' + (j + dj))) return true;
    return false;
  };
  const seen = new Set();
  for (const start of byCell.keys()) {
    if (seen.has(start)) continue;
    const cells = [start], edges = new Set();
    seen.add(start);
    for (let q = 0; q < cells.length; q++) {
      const [i, j] = cells[q].split(',').map(Number);
      for (const e of byCell.get(cells[q])) edges.add(e);
      for (let di = -1; di <= 1; di++) for (let dj = -1; dj <= 1; dj++) {
        const key = (i + di) + ',' + (j + dj);
        if (byCell.has(key) && !seen.has(key)) { seen.add(key); cells.push(key); }
      }
    }
    const ends = cells.map(c => c.split(',').map(Number)).filter(([i, j]) => nearWall(i, j));
    let span = 0;
    for (let p = 0; p < ends.length; p++) for (let q = p + 1; q < ends.length; q++) {
      span = Math.max(span, Math.hypot(ends[p][0] - ends[q][0], ends[p][1] - ends[q][1]) * cell);
    }
    if (span >= header) for (const e of edges) { const [a, b] = heads[e]; cut.add(a < b ? a * n + b : b * n + a); }
  }
  return cut;
}

// at most n items of a sorted list, spread over all of it (the best first): a refused middle does not hide the edges
const spread = (list, n) => { if (list.length <= n) return list; const st = list.length / n; return Array.from({ length: n }, (_, i) => list[Math.floor(i * st)]); };

const median = v => { const s = v.slice().sort((p, q) => p - q); return s.length ? s[Math.floor(s.length / 2)] : 0; };
const maxOf = v => v.reduce((m, x) => (x > m ? x : m), -Infinity);
const minOf = v => v.reduce((m, x) => (x < m ? x : m), Infinity);

// distance (m) from each node to the edge of its group (group(k): nodes with the same value belong together; an edge
// node misses a joined 4-neighbour of its group): Dijkstra over the 8 neighbours (diagonal = sqrt 2 cells, only when
// both of its 4-neighbour paths are joined, so a diagonal never cuts a wall's corner). An edge node is half a cell away.
function edgeDistance(N, adj, colStart, w, h, cell, group, step) {
  const n = N.length, d = new Float64Array(n).fill(Infinity);
  const heap = new MinHeap();
  const joined = (a, b) => adj[a].includes(b);
  const g = new Array(n);
  for (let k = 0; k < n; k++) g[k] = group(k);
  const nb4 = a => adj[a].filter(b => g[b] === g[a]);
  for (let k = 0; k < n; k++) {
    if (nb4(k).length < 4) { d[k] = 0.5; heap.push(0.5, k); }
  }
  while (heap.size) {
    const [dk, a] = heap.pop();
    if (dk > d[a]) continue;
    const ns = nb4(a);
    for (const b of ns) if (d[a] + 1 < d[b]) { d[b] = d[a] + 1; heap.push(d[b], b); }
    // diagonals: through two joined 4-neighbours b (along i) and c (along j) to the node joined to both
    for (const b of ns) for (const c of ns) {
      if (N[b].j !== N[a].j || N[c].i !== N[a].i) continue;
      for (const e of adj[b]) {
        if (g[e] !== g[a] || N[e].i !== N[b].i || N[e].j !== N[c].j || !joined(c, e)) continue;
        if (d[a] + SQRT2 < d[e]) { d[e] = d[a] + SQRT2; heap.push(d[e], e); }
      }
    }
  }
  for (let k = 0; k < n; k++) d[k] *= cell;
  return d;
}

class MinHeap {
  constructor() { this.k = []; this.v = []; }
  get size() { return this.k.length; }
  push(key, val) {
    const k = this.k, v = this.v;
    let i = k.length; k.push(key); v.push(val);
    while (i > 0) { const p = (i - 1) >> 1; if (k[p] <= key) break; k[i] = k[p]; v[i] = v[p]; i = p; }
    k[i] = key; v[i] = val;
  }
  pop() {
    const k = this.k, v = this.v, top = [k[0], v[0]], lk = k.pop(), lv = v.pop();
    if (k.length) {
      let i = 0;
      for (;;) {
        let c = 2 * i + 1;
        if (c >= k.length) break;
        if (c + 1 < k.length && k[c + 1] < k[c]) c++;
        if (k[c] >= lk) break;
        k[i] = k[c]; v[i] = v[c]; i = c;
      }
      k[i] = lk; v[i] = lv;
    }
    return top;
  }
}

// the node under a point (x, feet or eye y, z): same column, the highest floor not above y + 0.3 and within `reach` under it
function nodeAtPoint(N, colStart, w, h, cell, x0, z0, p, reach) {
  const i = Math.floor((p[0] - x0) / cell), j = Math.floor((p[2] - z0) / cell);
  if (i < 0 || j < 0 || i >= w || j >= h) return -1;
  const c = j * w + i;
  let best = -1;
  for (let k = colStart[c]; k < colStart[c + 1]; k++) {
    const y = N[k].y;
    if (y <= p[1] + 0.3 && y >= p[1] - reach && (best < 0 || y > N[best].y)) best = k;
  }
  return best;
}

// the room at a point: the segmentation's own lookup (export side; the viewer reads the encoded grid, viewer/rooms.js)
// reach: how far under the point the floor may be (a tour stop's eye: ~2 m; an object's base: 0.5 m). -1 = none
export function roomAtPoint(seg, p, reach = 2.2, around = 0) {
  const { nodes, colStart, w, h, cell, origin } = seg;
  const k = nodeAtPoint(nodes, colStart, w, h, cell, origin[0], origin[1], p, reach);
  if (k >= 0 && nodes[k].room >= 0) return nodes[k].room;
  // around: the nearest room within this many metres (an object's centre over a wall's column, a stop at a doorway)
  const steps = Math.round(around / cell);
  for (let s = 1; s <= steps; s++) {
    for (let di = -s; di <= s; di++) for (let dj = -s; dj <= s; dj++) {
      if (Math.max(Math.abs(di), Math.abs(dj)) !== s) continue;
      const q = nodeAtPoint(nodes, colStart, w, h, cell, origin[0], origin[1], [p[0] + di * cell, p[1], p[2] + dj * cell], reach);
      if (q >= 0 && nodes[q].room >= 0) return nodes[q].room;
    }
  }
  return -1;
}

// ---- the grid the viewer reads (rooms.json "grid"): per column the rooms bottom up, one layer per depth, each layer
// run-length coded [value, run, value, run, ...] (value = room index + 1, 0 = none). Most scenes have one layer.
export function encodeGrid(seg) {
  const { nodes, colStart, w, h, cell, origin } = seg;
  const per = [];
  let depth = 0;
  for (let c = 0; c < w * h; c++) {
    const rs = [];
    for (let k = colStart[c]; k < colStart[c + 1]; k++) if (nodes[k].room >= 0 && !rs.includes(nodes[k].room)) rs.push(nodes[k].room);
    per.push(rs);
    depth = Math.max(depth, rs.length);
  }
  const layers = [];
  for (let L = 0; L < depth; L++) {
    const rle = [];
    for (let c = 0; c < w * h; c++) {
      const v = per[c][L] != null ? per[c][L] + 1 : 0;
      if (rle.length && rle[rle.length - 2] === v) rle[rle.length - 1]++;
      else rle.push(v, 1);
    }
    layers.push(rle);
  }
  return { origin: origin.map(v => +v.toFixed(4)), cell: +cell.toFixed(4), w, h, layers };
}

// ---- the facing direction: free[i] = free distance (m) along angle 2 PI i / n (the caller's rays at eye height); the
// longest view, judged over a window of +-`win` steps (its shortest ray), so a slit through a doorway does not win over
// the room. -> the angle's index
export function longestView(free, win = 2) {
  const n = free.length;
  let best = 0, bestV = -Infinity;
  for (let i = 0; i < n; i++) {
    let m = Infinity, sum = 0;
    for (let d = -win; d <= win; d++) { const v = free[(i + d + n) % n]; m = Math.min(m, v); sum += v; }
    const v = m + sum * 1e-3;                              // ties: the wider sum
    if (v > bestV) { bestV = v; best = i; }
  }
  return best;
}

// ---- names: what stands in the room. Tokens of the node name, the mesh name and the material names (split on _ - .
// spaces and camelCase, digits dropped, lower case); each class scores the weights of its words, once per object, times
// the object's size (a cup called Kitchen_Decor in the living room counts little next to a whole kitchen).
export const ROOM_WORDS = {
  kitchen:  { oven: 2, hob: 2, cooktop: 2, stove: 2, fridge: 2, refrigerator: 2, freezer: 1, dishwasher: 2, microwave: 1,
              extractor: 1, kitchen: 1.5, worktop: 1, countertop: 1, sink: 0.6 },
  bathroom: { bathtub: 3, bath: 2, tub: 1, shower: 3, toilet: 3, wc: 3, bidet: 3, washbasin: 2, basin: 1, vanity: 1,
              bathroom: 3, sink: 0.6, towel: 0.5 },
  bedroom:  { bed: 3, mattress: 2, wardrobe: 1, nightstand: 1, bedside: 1, bedroom: 3, headboard: 2 },
  living:   { sofa: 3, couch: 3, tv: 1.5, television: 1.5, armchair: 1.5, fireplace: 2, coffee: 1, coffe: 1, soundbar: 1,
              lounge: 3, living: 2, livingroom: 3 },
  office:   { desk: 2, office: 3, computer: 1, monitor: 1, keyboard: 1, study: 2 },
  dining:   { dining: 3, sideboard: 1 },
  classroom:{ blackboard: 5, chalkboard: 5, whiteboard: 2, classroom: 3, teacher: 1 },
  laundry:  { laundry: 3, washer: 2, dryer: 2, washing: 2 },
  hall:     { hall: 2, hallway: 3, corridor: 3, entrance: 3, entry: 2, foyer: 3, coat: 1, enter: 1 },
  garden:   { garden: 3, tree: 1, hedge: 1, lawn: 2, grass: 1, pool: 2 },
  terrace:  { terrace: 3, balcony: 3, patio: 3, deck: 1 },
};
export const ROOM_LABEL = { kitchen: 'Kitchen', bathroom: 'Bathroom', bedroom: 'Bedroom', living: 'Living room', office: 'Office',
  dining: 'Dining room', classroom: 'Classroom', laundry: 'Laundry', hall: 'Hallway', garden: 'Garden', terrace: 'Terrace',
  outside: 'Outside', room: 'Room' };
// list order (orderRooms): where a visitor goes first
const KIND_ORDER = ['living', 'kitchen', 'dining', 'classroom', 'bedroom', 'bathroom', 'office', 'laundry', 'hall', 'room',
                    'terrace', 'garden', 'outside'];
// open plans: two classes strong in one room share the name
const PAIRS = { 'kitchen+living': 'Kitchen & living room', 'dining+living': 'Living & dining room', 'dining+kitchen': 'Kitchen & dining room' };
const SCORE_MIN = 1.5;
const EXPOSED = 0.3;          // rooms_export.mjs R.exposed: the share of the horizon seen from the standing eye (indoors: 0-0.15)

export function tokens(...names) {
  const out = new Set();
  for (const s of names) {
    if (!s) continue;
    // words of each run of letters; a camelCase run also as one word ("blackBoard" -> black, board, blackboard)
    for (const run of String(s).split(/[^A-Za-z]+/)) {
      const parts = run.replace(/([a-z])([A-Z])/g, '$1 $2').split(' ').map(t => t.toLowerCase()).filter(Boolean);
      for (const t of parts) if (t.length > 1 || t === 'tv') out.add(t);
      if (parts.length > 1) out.add(parts.join(''));
    }
  }
  return out;
}

// rooms: segmentRooms' (open, area, width; exposed: the share of the horizon its standing eye sees, rooms_export.mjs)
// objects: [{ name, mesh?, materials?: [], min: [x, y, z], max }] (world, glTF metres); roomOf(object) -> room index | -1
// stops: tour stops [{ name, room }] (a stop's own name counts when it is a room word: "Kitchen view")
// A dining table is a table (not a coffee, bedside or side table) of at least 0.8 m with two chairs or more in the room.
// -> per room { kind, label, score: { kind: n }, why: [words], uses: [{ kind, score, points }] (splitByUse), focus:
//    [x, y, z] | null (the centre of what decided the name: the facing's fallback, rooms_export.mjs) }
const NOT_DINING = new Set(['coffee', 'coffe', 'bed', 'bedside', 'side', 'night', 'nightstand', 'tv', 'dressing', 'decor', 'deco', 'console']);
export function classifyRooms(rooms, objects, roomOf, stops = []) {
  const res = rooms.map(() => ({ score: {}, why: new Map(), pts: {}, top: {}, tables: [], chairs: 0, per: new Map() }));
  // cap: one word counts for at most two objects' worth in a class (eight school desks do not make an office of a classroom)
  const add = (r, cls, v, word, ob, cap = Infinity) => {
    const R = res[r];
    const key = cls + '|' + word, had = R.per.get(key) || 0;
    v = Math.min(v, cap - had);
    if (v <= 0) return;
    R.per.set(key, had + v);
    R.score[cls] = (R.score[cls] || 0) + v;
    R.why.set(word, (R.why.get(word) || 0) + v);
    if (ob && v >= 0.5) {
      const c = [(ob.min[0] + ob.max[0]) / 2, ob.min[1], (ob.min[2] + ob.max[2]) / 2];
      (R.pts[cls] = R.pts[cls] || []).push(c);
      if (!R.top[cls] || R.top[cls].v < v) R.top[cls] = { v, c: [c[0], (ob.min[1] + ob.max[1]) / 2, c[2]] };
    }
  };
  for (const ob of objects) {
    const r = roomOf(ob);
    if (r < 0) continue;
    const t = tokens(ob.name, ob.mesh, ...(ob.materials || []));
    const size = Math.max(...[0, 1, 2].map(k => ob.max[k] - ob.min[k]));
    // decor / props named after a room ("Kitchen_Decor" in the living room) speak for the room only a little
    const k = Math.min(1, Math.max(0.15, size / 0.8)) * (t.has('decor') || t.has('deco') ? 0.3 : 1);
    for (const [cls, words] of Object.entries(ROOM_WORDS)) {
      let best = 0, bw = '';
      for (const wd of t) if ((words[wd] || 0) > best) { best = words[wd]; bw = wd; }
      if (best) add(r, cls, best * k, bw, ob, 2 * best);
    }
    if (t.has('chair') || t.has('chairs')) res[r].chairs++;
    if (t.has('table') && size >= 0.8 && ![...t].some(x => NOT_DINING.has(x))) res[r].tables.push(ob);
  }
  res.forEach((R, r) => { if (R.tables.length && R.chairs >= 2) add(r, 'dining', 2.5, 'table + chairs', R.tables.sort((p, q) => q.max[0] - q.min[0] - p.max[0] + p.min[0])[0]); });
  for (const s of stops) {
    if (s.room == null || s.room < 0) continue;
    const t = tokens(s.name);
    for (const [cls, words] of Object.entries(ROOM_WORDS)) for (const wd of t) if (words[wd] >= 1.5) add(s.room, cls, 3, wd);
  }
  return rooms.map((R, r) => {
    const sc = Object.entries(res[r].score).filter(([c]) => c !== 'garden' && c !== 'terrace').sort((p, q) => q[1] - p[1]);
    let kind = 'room', label = null;
    if (!R.open && R.exposed >= EXPOSED) {
      // a roof over it, the landscape around it (a third of the horizon or more): a balcony, or a covered terrace
      kind = 'terrace'; label = R.area <= 20 ? 'Balcony' : 'Terrace';
    } else if (R.open) {
      // under the sky: a garden when plants or a lawn are there, a terrace when it says so or is small and next to rooms
      const g = res[r].score.garden || 0, te = res[r].score.terrace || 0;
      kind = te >= SCORE_MIN ? 'terrace' : g >= SCORE_MIN ? 'garden' : R.area <= 60 ? 'terrace' : 'outside';
    } else if (sc.length && sc[0][1] >= SCORE_MIN) {
      kind = sc[0][0];
      const second = sc[1];
      if (second && second[1] >= SCORE_MIN && second[1] >= 0.5 * sc[0][1]) {
        const key = [kind, second[0]].sort().join('+');
        if (PAIRS[key]) { label = PAIRS[key]; kind = key.split('+').includes('living') ? 'living' : key.split('+').includes('kitchen') ? 'kitchen' : kind; }
      }
    } else if (R.width != null && R.width < 1.8 && R.area < 15) kind = 'hall';   // narrow and empty: a corridor
    const why = [...res[r].why].sort((p, q) => q[1] - p[1]).slice(0, 4).map(([wd]) => wd);
    const uses = sc.filter(([, v]) => v >= SCORE_MIN).map(([c, v]) => ({ kind: c, score: v, points: res[r].pts[c] || [] }));
    const top = res[r].top[kind];
    return { kind, label: label || ROOM_LABEL[kind], score: Object.fromEntries(sc.map(([c, v]) => [c, +v.toFixed(2)])), why, uses,
             focus: top ? top.c : null };
  });
}

// "Bedroom", "Bedroom" -> "Bedroom 1", "Bedroom 2" (largest first); "Room" alone is numbered too ("Room 1"). Mutates
// .name; ids are slugs of the final names ("bedroom-2"), unique.
export function numberNames(rooms) {
  const by = new Map();
  rooms.forEach((R, r) => { const k = R.label; if (!by.has(k)) by.set(k, []); by.get(k).push(r); });
  for (const [label, rs] of by) {
    if (rs.length === 1 && label !== ROOM_LABEL.room) { rooms[rs[0]].name = label; continue; }
    rs.sort((p, q) => rooms[q].area - rooms[p].area).forEach((r, i) => { rooms[r].name = `${label} ${i + 1}`; });
  }
  const used = new Set();
  for (const R of rooms) {
    let id = R.name.toLowerCase().replace(/&/g, 'and').replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'room';
    for (let k = 2; used.has(id); k++) id = id.replace(/-\d+$/, '') + '-' + k;
    used.add(id);
    R.id = id;
  }
  return rooms;
}

export function orderRooms(rooms) {
  const rank = R => { const i = KIND_ORDER.indexOf(R.kind); return i < 0 ? KIND_ORDER.length : i; };
  return rooms.slice().sort((p, q) => (p.order ?? 1e9) - (q.order ?? 1e9) || rank(p) - rank(q) ||
                                      p.name.localeCompare(q.name, 'en', { numeric: true }));
}

// The owner's corrections (<Project>/WebShip/rooms.json "rooms"), applied after the automatic names:
//   { "id": "bedroom-2" | "at": [x, y, z], "name"?, "stand"?: [x, y, z] (feet), "direction"?: [x, y, z], "hide"?: true,
//     "order"?: n }
// "id" names a room as the last export named it; "at" (glTF metres, the eye or the feet) names the room around that
// point and survives a re-segmentation. An "at" in no room, with a name, adds a room of its own there (stand = at).
// roomAt(p) -> index | -1. -> { rooms (hidden ones removed), log: [what was done] }
export function applyOverrides(rooms, overrides, roomAt) {
  const log = [];
  const list = overrides && Array.isArray(overrides.rooms) ? overrides.rooms : [];
  const ok3 = v => Array.isArray(v) && v.length === 3 && v.every(Number.isFinite);
  const out = rooms.map(R => ({ ...R }));
  for (const e of list) {
    if (!e || typeof e !== 'object') continue;
    let r = -1;
    if (e.id != null) r = out.findIndex(R => R.id === String(e.id) || R.autoId === String(e.id));
    else if (ok3(e.at)) r = roomAt(e.at);
    if (r < 0) {
      if (ok3(e.at) && e.name) {
        out.push({ id: slug(e.name, out), name: String(e.name), kind: 'room', manual: true, area: 0, stand: e.at.slice(),
                   direction: ok3(e.direction) ? norm(e.direction) : null, ...(Number.isFinite(e.order) ? { order: e.order } : {}) });
        log.push(`added "${e.name}" at ${e.at.join(', ')}`);
      } else log.push(`no room for ${JSON.stringify(e.id != null ? e.id : e.at)}: ignored`);
      continue;
    }
    const R = out[r];
    if (e.hide) { R.hidden = true; log.push(`hid ${R.id}`); continue; }
    if (e.name) { log.push(`${R.id}: "${R.name}" -> "${e.name}"`); R.name = String(e.name); R.renamed = true; }
    if (ok3(e.stand)) { R.stand = e.stand.slice(); log.push(`${R.id}: standing point set`); }
    if (ok3(e.direction)) R.direction = norm(e.direction);
    if (Number.isFinite(e.order)) R.order = e.order;
  }
  return { rooms: out.filter(R => !R.hidden), log };
}
const norm = v => { const n = Math.hypot(...v) || 1; return v.map(c => +(c / n).toFixed(5)); };
const slug = (name, rooms) => {
  let id = String(name).toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'room';
  while (rooms.some(R => R.id === id)) id += '-2';
  return id;
};
