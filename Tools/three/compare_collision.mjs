// How far a simplified collision.glb is from the unsimplified reference (collision_raw.glb, exported with
// WEBSHIP_COLLISION_TOLERANCE_CM=0): points sampled on each surface (area-weighted), distance to the other mesh.
//   node Tools/three/compare_collision.mjs <Project> [samples]
import fs from 'node:fs';
import path from 'node:path';
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { MeshoptDecoder } from 'meshoptimizer';
import { bakeCollider } from './viewer/collision_load.js';
import { MeshBVH } from 'three-mesh-bvh';

const project = process.argv[2];
const N = Number(process.argv[3] || 50000);
const dir = path.join(project, 'WebShip', 'three');

async function load(name) {
  const buf = fs.readFileSync(path.join(dir, name));
  const g = await new GLTFLoader().setMeshoptDecoder(MeshoptDecoder).parseAsync(buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength), '');
  bakeCollider(g.scene);                 // packed (compress.mjs) or raw: float world positions
  let m; g.scene.traverse(o => { if (o.isMesh && o.name === 'solid') m = o; });
  m.geometry.boundsTree = new MeshBVH(m.geometry);
  return m.geometry;
}

function samples(geo, n) {
  const pos = geo.attributes.position, idx = geo.index, tri = new THREE.Triangle();
  const areas = new Float64Array(idx.count / 3); let total = 0;
  for (let i = 0; i < areas.length; i++) {
    tri.setFromAttributeAndIndices(pos, idx.getX(3 * i), idx.getX(3 * i + 1), idx.getX(3 * i + 2));
    total += tri.getArea(); areas[i] = total;
  }
  const out = []; let seed = 12345;
  const rnd = () => ((seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648);
  for (let k = 0; k < n; k++) {
    const r = rnd() * total; let lo = 0, hi = areas.length - 1;
    while (lo < hi) { const mid = (lo + hi) >> 1; if (areas[mid] < r) lo = mid + 1; else hi = mid; }
    tri.setFromAttributeAndIndices(pos, idx.getX(3 * lo), idx.getX(3 * lo + 1), idx.getX(3 * lo + 2));
    let u = rnd(), v = rnd(); if (u + v > 1) { u = 1 - u; v = 1 - v; }
    const p = tri.a.clone().multiplyScalar(1 - u - v).addScaledVector(tri.b, u).addScaledVector(tri.c, v);
    out.push(p);
  }
  return { points: out, area: total };
}

function distances(points, geo) {
  const target = {};
  const d = points.map(p => geo.boundsTree.closestPointToPoint(p, target).distance).sort((a, b) => a - b);
  const q = f => d[Math.min(d.length - 1, Math.floor(f * d.length))];
  const over = t => d.filter(x => x > t).length / d.length;
  return { p50: q(0.5), p95: q(0.95), p99: q(0.99), max: d[d.length - 1], over2cm: over(0.02), over5cm: over(0.05),
           over20cm: over(0.2), far: points.map((p, i) => [p, 0]).length && null };
}

const raw = await load('collision_raw.glb');
const simp = await load('collision.glb');
const a = samples(raw, N), b = samples(simp, N);
const fmt = r => `median ${(r.p50 * 100).toFixed(2)} cm, p95 ${(r.p95 * 100).toFixed(2)}, p99 ${(r.p99 * 100).toFixed(1)}, ` +
  `max ${(r.max * 100).toFixed(1)} cm; > 2 cm ${(r.over2cm * 100).toFixed(2)}%, > 5 cm ${(r.over5cm * 100).toFixed(2)}%, ` +
  `> 20 cm ${(r.over20cm * 100).toFixed(2)}%`;
console.log(`surface area: raw ${a.area.toFixed(1)} m2, simplified ${b.area.toFixed(1)} m2`);
console.log('raw -> simplified (surface missing in the simplified mesh): ' + fmt(distances(a.points, simp)));
console.log('simplified -> raw (surface the simplified mesh made up):    ' + fmt(distances(b.points, raw)));

// where the worst raw -> simplified gaps are (grouped in 50 cm cells)
const target = {};
const cells = new Map();
for (const p of a.points) {
  const dd = simp.boundsTree.closestPointToPoint(p, target).distance;
  if (dd > 0.05) {
    const k = [p.x, p.y, p.z].map(x => Math.floor(x / 0.5) * 0.5).join(',');
    cells.set(k, (cells.get(k) || 0) + 1);
  }
}
console.log('cells (50 cm, glTF m) with most raw surface > 5 cm from the simplified mesh:',
  [...cells.entries()].sort((x, y) => y[1] - x[1]).slice(0, 10));
