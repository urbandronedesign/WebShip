// Rooms for the viewer's Rooms list (viewer/rooms.js): <Project>/WebShip/three/rooms.json, found in the export's own
// files, so the headset only reads a small JSON (the segmentation is a few seconds of rays, not a Quest's job).
//   node rooms_export.mjs <Project> [--png <file>] [--cell <m>] [--out <file>]
// Step "rooms" of export-all.ps1, after compress (it reads collision.glb, the scene's node names and tour.json).
//   floor:  collision.glb's solid mesh, sampled per grid column (a ray down, every surface it meets): the floor-like ones
//           (walkable slope, not inside a closed solid) with their free height; neighbours join unless a wall stands
//           between them (sightFn: blocked at 2.2 m AND at 1.2 m). rooms_plan.mjs does the rest (zones, furniture tops,
//           the watershed split at doorways, sizes).
//   stand:  per room the first candidate (farthest from anything) the viewer's own teleport check accepts
//           (physics.js teleportTarget: walkable, 3 of 4 feet supported, room for the capsule).
//   facing: towards what named the room (the kitchen, the bed), else what the nearest tour stop in the room looks at,
//           else the longest open view from the standing eye (72 rays, judged over +-10 degrees: no doorway slit).
//   names:  rooms_plan.mjs classifyRooms over the scene's mesh nodes (scene.glb's JSON: node, mesh and material names
//           and boxes; scene_c/scene.gltf when there is no scene.glb), then the owner's <Project>/WebShip/rooms.json.
// --png: a top view of the result (rooms coloured, names, areas, standing points and their facing, tour stops) to check.
// Prints WEBSHIP_ROOMS PASS <summary> | SKIP <why> | FAIL <why>.
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { MeshoptDecoder } from 'meshoptimizer';
import { MeshBVH, acceleratedRaycast } from 'three-mesh-bvh';
import { bakeCollider } from './viewer/collision_load.js';
import { teleportTarget, WALKABLE_NY, EYE } from './viewer/physics.js';
import { parseStops } from './viewer/tour.js';
import { ROOM_DEFAULTS, segmentRooms, roomAtPoint, encodeGrid, longestView, classifyRooms, numberNames, orderRooms,
         applyOverrides, splitByUse } from './rooms_plan.mjs';

THREE.Mesh.prototype.raycast = acceleratedRaycast;

export const SIGHT_M = 2.2, MAX_CELLS = 450, VIEW_RAYS = 72, VIEW_MAX = 15, OBJECT_MAX_M = 8;

// ---- the scene's objects: world boxes from the glTF JSON alone (POSITION accessors carry min / max; a quantized one is
// dequantized by its normalized flag and the node's own scale). Instanced nodes are left out (their placements are in
// the binary): they are props repeated over the scene (lamps, chairs), not what names a room.
export function objectsOf(gltf) {
  const out = [];
  const nodes = gltf.nodes || [];
  const mul = (a, b) => {
    const o = new Array(16);
    for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++) o[c * 4 + r] = a[r] * b[c * 4] + a[4 + r] * b[c * 4 + 1] + a[8 + r] * b[c * 4 + 2] + a[12 + r] * b[c * 4 + 3];
    return o;
  };
  const local = n => {
    if (n.matrix) return n.matrix.slice();
    const t = n.translation || [0, 0, 0], q = n.rotation || [0, 0, 0, 1], s = n.scale || [1, 1, 1];
    const [x, y, z, w] = q, x2 = x + x, y2 = y + y, z2 = z + z;
    const xx = x * x2, xy = x * y2, xz = x * z2, yy = y * y2, yz = y * z2, zz = z * z2, wx = w * x2, wy = w * y2, wz = w * z2;
    return [(1 - (yy + zz)) * s[0], (xy + wz) * s[0], (xz - wy) * s[0], 0, (xy - wz) * s[1], (1 - (xx + zz)) * s[1], (yz + wx) * s[1], 0,
            (xz + wy) * s[2], (yz - wx) * s[2], (1 - (xx + yy)) * s[2], 0, t[0], t[1], t[2], 1];
  };
  const DIV = { 5120: 127, 5121: 255, 5122: 32767, 5123: 65535 };
  const walk = (ni, parentM, parentName) => {
    const n = nodes[ni];
    if (!n) return;
    const m = mul(parentM, local(n));
    const name = n.name || parentName || '';
    if (n.mesh != null && !(n.extensions && n.extensions.EXT_mesh_gpu_instancing)) {
      const mesh = gltf.meshes[n.mesh];
      const lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
      for (const p of mesh.primitives || []) {
        const acc = gltf.accessors[p.attributes && p.attributes.POSITION];
        if (!acc || !acc.min || !acc.max) continue;
        const k = acc.normalized ? DIV[acc.componentType] || 1 : 1;
        const a = acc.min.map(v => v / k), b = acc.max.map(v => v / k);
        for (let c = 0; c < 8; c++) {
          const v = [c & 1 ? b[0] : a[0], c & 2 ? b[1] : a[1], c & 4 ? b[2] : a[2]];
          for (let r = 0; r < 3; r++) {
            const wv = m[r] * v[0] + m[4 + r] * v[1] + m[8 + r] * v[2] + m[12 + r];
            if (wv < lo[r]) lo[r] = wv; if (wv > hi[r]) hi[r] = wv;
          }
        }
      }
      if (Number.isFinite(lo[0])) {
        const mats = (mesh.primitives || []).map(p => (gltf.materials && gltf.materials[p.material] || {}).name).filter(Boolean);
        out.push({ name, mesh: mesh.name || '', materials: [...new Set(mats)], min: lo, max: hi });
      }
    }
    for (const c of n.children || []) walk(c, m, n.name || parentName);
  };
  const I = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1];
  const scene = (gltf.scenes || [])[gltf.scene || 0];
  const roots = scene ? scene.nodes : nodes.map((_, i) => i);
  for (const r of roots) walk(r, I, '');
  return out;
}

// the JSON chunk of a .glb (the binary is not read: 150 MB scenes stay on disk)
export function glbJson(file) {
  const fd = fs.openSync(file, 'r');
  try {
    const h = Buffer.alloc(20);
    fs.readSync(fd, h, 0, 20, 0);
    if (h.readUInt32LE(0) !== 0x46546c67) throw new Error(`${file}: not a glb`);
    const len = h.readUInt32LE(12), b = Buffer.alloc(len);
    fs.readSync(fd, b, 0, len, 20);
    return JSON.parse(b.toString('utf8'));
  } finally { fs.closeSync(fd); }
}

async function loadCollider(dir) {
  const buf = fs.readFileSync(path.join(dir, 'collision.glb'));
  const gltf = await new GLTFLoader().setMeshoptDecoder(MeshoptDecoder)
    .parseAsync(buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength), '');
  bakeCollider(gltf.scene);                       // packed (compress.mjs) -> float world positions, as the viewer
  let col = null;
  gltf.scene.traverse(o => { if (o.isMesh && o.name === 'solid') col = o; });
  if (!col) throw new Error('collision.glb has no "solid" mesh');
  col.geometry.boundsTree = new MeshBVH(col.geometry);
  col.material = new THREE.MeshBasicMaterial({ side: THREE.DoubleSide });   // as the viewer: rays hit both sides
  col.updateMatrixWorld(true);
  return col;
}

// every column's floor-like surfaces: walkable (stored normal up), not inside a closed solid (the surface over it faces
// up too), with the free height up to the next surface (null = open sky)
export function sampleFloor(col, bounds, cell) {
  const w = Math.max(1, Math.ceil((bounds.max[0] - bounds.min[0]) / cell));
  const h = Math.max(1, Math.ceil((bounds.max[2] - bounds.min[2]) / cell));
  const origin = [bounds.min[0], bounds.min[2]];
  const ray = new THREE.Raycaster();
  ray.firstHitOnly = false;
  const top = bounds.max[1] + 1, down = new THREE.Vector3(0, -1, 0), from = new THREE.Vector3();
  const cols = new Array(w * h);
  for (let j = 0; j < h; j++) for (let i = 0; i < w; i++) {
    from.set(origin[0] + (i + 0.5) * cell, top, origin[1] + (j + 0.5) * cell);
    ray.set(from, down); ray.far = top - bounds.min[1] + 1;
    const hits = ray.intersectObject(col, false);
    const lv = [];
    for (let k = 0; k < hits.length; k++) {
      const hit = hits[k];
      if (hit.face.normal.y < WALKABLE_NY) continue;
      const above = k > 0 ? hits[k - 1] : null;
      if (above && above.face.normal.y > 0.1 && above.point.y - hit.point.y > 0.005) continue;   // inside a closed solid
      if (lv.length && Math.abs(lv[lv.length - 1].y - hit.point.y) < 0.02) continue;             // a doubled face
      lv.push({ y: hit.point.y, head: above ? above.point.y - hit.point.y : null });
    }
    cols[j * w + i] = lv;
  }
  return { w, h, cell, origin, cols };
}

// nothing between two neighbouring nodes: a horizontal ray at sight height (2.2 m over the higher floor, 85 % of the free
// height under a low ceiling; the taller of the two, so from a room into a wall's foot the ray is still at room height)
// OR one at waist height (1.2 m, half the free height) gets through: 'head' when only the low one does. A wall stops both;
// a door head only the high one, and so does a pendant lamp, which stopped the 2.2 m ray alone and cut Vol3's open plan
// into four "hallways": rooms_plan.mjs keeps the long lines of 'head' edges (door heads) and ignores the short rings.
export const WAIST_M = 1.2;
export function sightFn(col, floor) {
  const ray = new THREE.Raycaster();
  ray.firstHitOnly = true;
  const p = new THREE.Vector3(), d = new THREE.Vector3();
  const { cell, origin } = floor;
  const clear = (a, b, y) => {
    p.set(origin[0] + (a.i + 0.5) * cell, y, origin[1] + (a.j + 0.5) * cell);
    d.set(b.i - a.i, 0, b.j - a.j);
    ray.set(p, d); ray.far = cell;
    return ray.intersectObject(col, false).length === 0;
  };
  return (a, b) => {
    const heads = [a.head, b.head];
    const room = heads.some(x => x == null) ? Infinity : Math.max(...heads);
    const y0 = Math.max(a.y, b.y);
    if (clear(a, b, y0 + Math.min(SIGHT_M, 0.85 * room))) return true;
    return clear(a, b, y0 + Math.min(WAIST_M, 0.5 * room)) ? 'head' : false;
  };
}

// free distance along each of n horizontal directions from a point (angle 0 = +x, counter-clockwise seen from above:
// direction (cos a, 0, -sin a))
function freeViews(col, eye, n = VIEW_RAYS) {
  const ray = new THREE.Raycaster();
  ray.firstHitOnly = true;
  const out = [];
  for (let i = 0; i < n; i++) {
    const a = (2 * Math.PI * i) / n;
    ray.set(eye, new THREE.Vector3(Math.cos(a), 0, -Math.sin(a))); ray.far = VIEW_MAX;
    const hit = ray.intersectObject(col, false)[0];
    out.push(hit ? hit.distance : VIEW_MAX);
  }
  return out;
}
const angleDir = (i, n = VIEW_RAYS) => { const a = (2 * Math.PI * i) / n; return [Math.cos(a), 0, -Math.sin(a)]; };

// can a visitor stand there: the viewer's teleport check (a ray down from half a metre over the point, as a teleport arc
// lands), and the floor it finds is the node's own (not a table top over it)
function standFn(col) {
  const ray = new THREE.Raycaster(), from = new THREE.Vector3(), down = new THREE.Vector3(0, -1, 0);
  return (x, y, z) => {
    ray.set(from.set(x, y + 0.5, z), down); ray.far = 1.0;
    const t = teleportTarget(ray, col);
    return t.point && Math.abs(t.point.y - y) < 0.1 ? { x: t.point.x, y: t.point.y, z: t.point.z } : null;
  };
}

export async function exportRooms(project, opts = {}) {
  const dir = path.join(project, 'WebShip', 'three');
  const t0 = Date.now();
  if (!fs.existsSync(path.join(dir, 'collision.glb'))) return { skip: 'no collision.glb (run the collision step)' };
  const info = fs.existsSync(path.join(dir, 'collision.json')) ? JSON.parse(fs.readFileSync(path.join(dir, 'collision.json'), 'utf8')) : {};
  const col = await loadCollider(dir);
  col.geometry.computeBoundingBox();
  const bb = col.geometry.boundingBox;
  const bounds = info.bounds_gltf || { min: bb.min.toArray(), max: bb.max.toArray() };
  const longest = Math.max(bounds.max[0] - bounds.min[0], bounds.max[2] - bounds.min[2]);
  const cell = Math.max(Number(opts.cell) || ROOM_DEFAULTS.cell, longest / MAX_CELLS);
  const floor = sampleFloor(col, bounds, cell);
  const start = info.start && info.start.walkable_under_start ? info.start.floor_gltf : null;
  const seg = segmentRooms(floor, sightFn(col, floor), { cell, start, canStand: standFn(col) });

  // the tour's stops (their room: the floor under the eye)
  let stops = [];
  if (fs.existsSync(path.join(dir, 'tour.json'))) {
    try { stops = parseStops(JSON.parse(fs.readFileSync(path.join(dir, 'tour.json'), 'utf8'))); } catch { stops = []; }
  }
  for (const s of stops) s.room = roomAtPoint(seg, s.position, 2.5, 0.3);

  // the objects that name the rooms
  let objects = [], objFrom = 'none';
  const sceneGlb = path.join(dir, 'scene.glb'), sceneC = path.join(dir, 'scene_c', 'scene.gltf');
  try {
    if (fs.existsSync(sceneGlb)) { objects = objectsOf(glbJson(sceneGlb)); objFrom = 'scene.glb'; }
    else if (fs.existsSync(sceneC)) { objects = objectsOf(JSON.parse(fs.readFileSync(sceneC, 'utf8'))); objFrom = 'scene_c/scene.gltf'; }
  } catch (e) { objFrom = `unreadable (${e.message})`; }
  objects = objects.filter(ob => Math.max(...[0, 1, 2].map(k => ob.max[k] - ob.min[k])) <= OBJECT_MAX_M);
  const roomOf = ob => roomAtPoint(seg, [(ob.min[0] + ob.max[0]) / 2, ob.min[1] + 0.3, (ob.min[2] + ob.max[2]) / 2], 1.6, 1.2);
  const stopRooms = () => { for (const s of stops) s.room = roomAtPoint(seg, s.position, 2.5, 0.3); };
  // how much of the horizon a room sees from its standing eye (rays that meet nothing within 15 m): a covered balcony has
  // a roof (it is not "open") but half its rays go out to the landscape. Vol3's was a "Hallway" without it.
  const expose = () => { for (const R of seg.rooms) R.exposed = +(freeViews(col, new THREE.Vector3(R.stand.x, R.stand.y + EYE, R.stand.z)).filter(d => d >= VIEW_MAX).length / VIEW_RAYS).toFixed(2); };
  expose();
  let classes = classifyRooms(seg.rooms, objects, roomOf, stops);
  // an open plan holding a kitchen and a sofa far apart: one room per use (rooms_plan.mjs splitByUse), named again
  const before = seg.rooms.length;
  splitByUse(seg, classes.map(c => c.uses));
  if (seg.rooms.length !== before) { stopRooms(); expose(); classes = classifyRooms(seg.rooms, objects, roomOf, stops); }
  if (opts.verbose) for (const [r, R] of seg.rooms.entries()) console.log(`  room ${r}: ${R.area} m2, exposed ${R.exposed}, open ${R.open}, width ${R.width}, ${JSON.stringify(classes[r].score)}`);

  // per room: where to stand (rooms_plan.mjs: farthest from anything, accepted by the teleport check), which way to look:
  // at what named the room (the kitchen, the bed; a tour stop's own view can be of the next room: Vol3's kitchen camera
  // looks at the sofa), else at what the nearest tour stop in the room looks at (its eye + its direction, as far as it
  // sees, at most 8 m), else along the longest open view
  const look = (eye, target) => { const d = new THREE.Vector3(target[0] - eye.x, 0, target[2] - eye.z); return d.length() > 0.5 ? d.normalize() : null; };
  const rooms = [];
  seg.rooms.forEach((R, r) => {
    const p = R.stand;
    const eye = new THREE.Vector3(p.x, p.y + EYE, p.z);
    let direction = null, facing = 'view';
    if (classes[r].focus) { direction = look(eye, classes[r].focus); if (direction) facing = 'focus'; }
    const inRoom = stops.filter(s => s.room === r).sort((a, b) => Math.hypot(a.position[0] - p.x, a.position[2] - p.z) - Math.hypot(b.position[0] - p.x, b.position[2] - p.z));
    for (const st of direction ? [] : inRoom) {
      const se = new THREE.Vector3(...st.position), sd = new THREE.Vector3(...st.direction).normalize();
      const ray = new THREE.Raycaster(se, sd, 0.05, 8); ray.firstHitOnly = true;
      const hit = ray.intersectObject(col, false)[0];
      const target = se.clone().addScaledVector(sd, Math.max(1, hit ? hit.distance : 8));
      direction = look(eye, target.toArray());
      if (direction) { facing = `stop ${st.name}`; break; }
    }
    if (!direction) direction = new THREE.Vector3(...angleDir(longestView(freeViews(col, eye))));
    rooms.push({ seg: r, kind: classes[r].kind, label: classes[r].label, area: R.area, open: R.open, floorY: R.floorY,
                 yMin: R.yMin, yMax: R.yMax, bounds: R.bounds, width: R.width,
                 stand: [p.x, p.y, p.z].map(v => +v.toFixed(3)), direction: direction.toArray().map(v => +v.toFixed(4)), facing,
                 clear: p.clear, why: classes[r].why, score: classes[r].score });
  });
  numberNames(rooms);
  for (const R of rooms) R.autoId = R.id;

  // the owner's corrections
  const ovFile = path.join(project, 'WebShip', 'rooms.json');
  let ovLog = [];
  let final = rooms;
  if (fs.existsSync(ovFile)) {
    let ov = null;
    try { ov = JSON.parse(fs.readFileSync(ovFile, 'utf8').replace(/^﻿/, '')); } catch (e) { ovLog.push(`rooms.json unreadable: ${e.message}`); }
    if (ov) {
      const segToRoom = new Map(rooms.map((R, i) => [R.seg, i]));
      const res = applyOverrides(rooms, ov, p => { const s = roomAtPoint(seg, p, 2.5, 0.3); return segToRoom.has(s) ? segToRoom.get(s) : -1; });
      final = res.rooms; ovLog = ovLog.concat(res.log);
    }
  }
  final = orderRooms(final);

  // the grid the viewer reads: room index in the FINAL list + 1 (hidden and unstandable rooms leave their cells empty)
  const index = new Map(final.map((R, i) => [R.seg, i]));
  for (const nd of seg.nodes) nd.room = nd.room >= 0 && index.has(nd.room) ? index.get(nd.room) : -1;
  const grid = encodeGrid(seg);
  const json = {
    version: 1, frame: 'gltf-metres',
    about: 'Rooms for the viewer (rooms_export.mjs): stand = feet (metres), direction = facing; grid = per cell the room index + 1, run-length [value, run, ...], one layer per floor depth',
    rooms: final.map(R => {
      const e = { id: R.id, name: R.name, kind: R.kind, area_m2: R.area, stand: R.stand, direction: R.direction };
      if (R.open) e.open = true;
      if (R.floorY != null) e.floor_y = [R.yMin, R.yMax];
      if (R.bounds) e.bounds = R.bounds;
      if (R.why && R.why.length) e.why = R.why;
      if (R.renamed) e.auto_name = rooms.find(x => x.id === R.id)?.label;
      if (R.manual) e.manual = true;
      return e;
    }),
    grid,
    stats: { cell: +cell.toFixed(3), columns: floor.w * floor.h, zones: seg.zones, dropped: seg.dropped.length,
             objects: objects.length, objects_from: objFrom, stops: stops.length, overrides: ovLog,
             dropped_m2: seg.dropped.filter(d => d.area >= 1).map(d => `${d.why} ${d.area}`),
             seconds: +((Date.now() - t0) / 1000).toFixed(1) },
  };
  if (opts.png) await renderPng(opts.png, seg, final, stops, floor, path.basename(project), !!opts.debug);
  return { json, rooms: final, seg, stops };
}

// ---- the check picture: rooms coloured, other floor grey, names + areas, standing points (white dot, facing arrow),
// tour stops (yellow crosses)
async function renderPng(file, seg, rooms, stops, floor, title, debug = false) {
  const sharp = (await import('sharp')).default;
  const { w, h, cell, origin } = seg;
  const s = Math.max(2, Math.min(12, Math.floor(1000 / Math.max(w, h))));
  const W = w * s, H = h * s;
  const img = Buffer.alloc(W * H * 3, 18);
  const hue = r => { const a = (r * 137.508) % 360; return hsl(a, 0.55, 0.45); };
  const colours = rooms.map((_, r) => hue(r));
  const paint = (i, j, c) => {
    for (let y = j * s; y < (j + 1) * s; y++) for (let x = i * s; x < (i + 1) * s; x++) img.set(c, 3 * (y * W + x));
  };
  for (let c = 0; c < w * h; c++) {
    const i = c % w, j = Math.floor(c / w);
    let best = null;
    for (let k = seg.colStart[c]; k < seg.colStart[c + 1]; k++) { const nd = seg.nodes[k]; if (!best || nd.room >= 0 && (best.room < 0 || nd.y < best.y)) best = nd; }
    if (!best) continue;
    let col = best.room >= 0 ? colours[best.room] : best.stand ? [70, 70, 74] : [44, 44, 48];
    if (debug && best.room >= 0) { const k = Math.min(1, 0.35 + seg.dist[seg.nodes.indexOf(best)] / 1.5); col = col.map(v => Math.round(v * k)); }
    paint(i, j, col);
  }
  const X = x => ((x - origin[0]) / cell) * s, Z = z => ((z - origin[1]) / cell) * s;
  const esc = t => String(t).replace(/&/g, '&amp;').replace(/</g, '&lt;');
  let svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${H}"><style>text{font-family:Segoe UI,Arial,sans-serif;fill:#fff}</style>`;
  for (const st of stops) {
    const x = X(st.position[0]), y = Z(st.position[2]);
    svg += `<path d="M${x - 5} ${y - 5}L${x + 5} ${y + 5}M${x - 5} ${y + 5}L${x + 5} ${y - 5}" stroke="#ffd84a" stroke-width="2"/>`;
  }
  rooms.forEach(R => {
    const x = X(R.stand[0]), y = Z(R.stand[2]);
    const ax = x + R.direction[0] * 28, ay = y + R.direction[2] * 28;
    svg += `<line x1="${x}" y1="${y}" x2="${ax}" y2="${ay}" stroke="#fff" stroke-width="3"/><circle cx="${x}" cy="${y}" r="6" fill="#fff" stroke="#000" stroke-width="2"/>`;
    const lx = R.bounds ? (X(R.bounds.min[0]) + X(R.bounds.max[0])) / 2 : x, ly = R.bounds ? (Z(R.bounds.min[1]) + Z(R.bounds.max[1])) / 2 : y - 20;
    svg += `<text x="${lx}" y="${ly}" font-size="17" font-weight="700" text-anchor="middle" stroke="#000" stroke-width="4" paint-order="stroke">${esc(R.name)}</text>`;
    svg += `<text x="${lx}" y="${ly + 18}" font-size="13" text-anchor="middle" stroke="#000" stroke-width="3" paint-order="stroke">${R.area} m²${R.open ? ', open' : ''}</text>`;
  });
  svg += `<text x="8" y="${H - 10}" font-size="13" stroke="#000" stroke-width="3" paint-order="stroke">${esc(title)}: ${rooms.length} rooms, cell ${cell.toFixed(2)} m, top view (+x right, +z down). White dot = standing point + facing, yellow x = tour stop</text></svg>`;
  fs.mkdirSync(path.dirname(file), { recursive: true });
  await sharp(img, { raw: { width: W, height: H, channels: 3 } }).composite([{ input: Buffer.from(svg), top: 0, left: 0 }]).png().toFile(file);
}

function hsl(hDeg, s, l) {
  const c = (1 - Math.abs(2 * l - 1)) * s, hp = hDeg / 60, x = c * (1 - Math.abs((hp % 2) - 1)), m = l - c / 2;
  const [r, g, b] = hp < 1 ? [c, x, 0] : hp < 2 ? [x, c, 0] : hp < 3 ? [0, c, x] : hp < 4 ? [0, x, c] : hp < 5 ? [x, 0, c] : [c, 0, x];
  return [r, g, b].map(v => Math.round((v + m) * 255));
}

const isMain = process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);
if (isMain) {
  const args = process.argv.slice(2);
  const opt = (n, d) => { const i = args.indexOf('--' + n); return i >= 0 ? args[i + 1] : d; };
  const project = args[0];
  if (!project || project.startsWith('--')) { console.error('usage: node rooms_export.mjs <Project> [--png <file>] [--cell <m>] [--out <file>]'); process.exit(2); }
  try {
    const res = await exportRooms(project, { png: opt('png', null), cell: opt('cell', null), debug: args.includes('--debug'), verbose: args.includes('--verbose') });
    if (res.skip) {
      const stale = path.join(project, 'WebShip', 'three', 'rooms.json');
      if (fs.existsSync(stale)) fs.rmSync(stale);
      console.log(`WEBSHIP_ROOMS SKIP ${res.skip}`);
      process.exit(0);
    }
    const out = opt('out', path.join(project, 'WebShip', 'three', 'rooms.json'));
    fs.writeFileSync(out, JSON.stringify(res.json, null, 1));
    for (const R of res.rooms) {
      console.log(`  ${R.id.padEnd(22)} ${R.name.padEnd(24)} ${String(R.area).padStart(7)} m2  stand ${R.stand.join(', ')}  ` +
                  `facing ${R.facing || 'set'}${R.why && R.why.length ? `  (${R.why.join(', ')})` : ''}`);
    }
    const st = res.json.stats;
    if (st.dropped_m2.length) console.log(`  not rooms (>= 1 m2): ${st.dropped_m2.join('; ')}`);
    for (const l of st.overrides) console.log(`  rooms.json: ${l}`);
    console.log(`WEBSHIP_ROOMS PASS ${res.rooms.length} rooms (${res.rooms.map(R => R.name).join(', ')}); cell ${st.cell} m, ` +
                `${st.zones} zones, names from ${st.objects} objects (${st.objects_from}); ${st.seconds} s`);
  } catch (e) {
    console.log(`WEBSHIP_ROOMS FAIL ${e.message}`);
    console.error(e.stack);
    process.exit(1);
  }
}
