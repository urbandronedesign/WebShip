// Headless check of a collision.glb with the viewer's own walker (physics.js):
//   node Tools/three/test_walk.mjs <Project>   (after `npm install` in Tools/three)
// 1. the visitor lands on walkable floor at the start and stays there;
// 2. walking 8 s in 16 directions never passes through a solid triangle (checked with a ray at knee and chest
//    height between consecutive positions) and never falls out of the model;
// 3. teleport rays: 5 m ahead and down hit walkable floor; a ray at a wall is refused.
import fs from 'node:fs';
import path from 'node:path';
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { MeshoptDecoder } from 'meshoptimizer';
import { bakeCollider } from './viewer/collision_load.js';
import { MeshBVH, acceleratedRaycast } from 'three-mesh-bvh';
import { createWalker, teleportTarget, HEIGHT, WALK } from './viewer/physics.js';

THREE.Mesh.prototype.raycast = acceleratedRaycast;

const project = process.argv[2];
const NAME = process.argv[3] || 'collision';   // collision_raw = the unsimplified reference
if (!project) { console.error('usage: node test_walk.mjs <Project> [collision|collision_raw] [x,y,z start, glTF m]'); process.exit(2); }
const dir = path.join(project, 'WebShip', 'three');
const info = JSON.parse(fs.readFileSync(path.join(dir, NAME + '.json'), 'utf8'));
const buf = fs.readFileSync(path.join(dir, NAME + '.glb'));
const gltf = await new GLTFLoader().setMeshoptDecoder(MeshoptDecoder).parseAsync(buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength), '');
bakeCollider(gltf.scene);              // a packed file (compress.mjs) back to float world positions, as the viewer does
let collider = null;
gltf.scene.traverse(o => { if (o.isMesh && o.name === 'solid') collider = o; });
collider.geometry.boundsTree = new MeshBVH(collider.geometry);
collider.material = new THREE.MeshBasicMaterial({ side: THREE.DoubleSide });   // as the viewer: rays hit both sides

const fails = [];
const b = info.bounds_gltf, s = info.start;
const startArg = process.argv[4];           // optional "x,y,z" (glTF m) when the map has no usable PlayerStart
const start = startArg ? new THREE.Vector3(...startArg.split(',').map(Number))
  : s && s.walkable_under_start ? new THREE.Vector3(...s.floor_gltf)
  : new THREE.Vector3((b.min[0] + b.max[0]) / 2, b.max[1] - HEIGHT - 0.1, (b.min[2] + b.max[2]) / 2);
const walker = createWalker(collider);
const DT = 1 / 300;                       // the viewer: 5 sub-steps of a 60 Hz frame

function floorBelow(p) {
  const r = new THREE.Raycaster(new THREE.Vector3(p.x, p.y + 0.5, p.z), new THREE.Vector3(0, -1, 0), 0, 3);
  const t = teleportTarget(r, collider);
  return t.point;
}

// 1. settle
walker.placeOnFloor(start);
for (let i = 0; i < 600; i++) walker.step(DT, null);
const settled = walker.feet();
const fl = floorBelow(settled);
const settleMsg = `start ${startArg ? startArg : s ? s.label : '(model middle)'}: feet y ${settled.y.toFixed(3)}, ` +
  (fl ? `walkable floor at ${fl.y.toFixed(3)}` : 'NO walkable floor below') + `, onGround ${walker.onGround}`;
if (!walker.onGround || !fl || Math.abs(fl.y - settled.y) > 0.08) fails.push('settle: ' + settleMsg);

// 2. walk
const ray = new THREE.Raycaster();
let tunnels = 0, maxDist = 0, fell = 0;
const dists = [];
for (let k = 0; k < 16; k++) {
  const a = (k / 16) * Math.PI * 2;
  const dirv = new THREE.Vector3(Math.cos(a), 0, Math.sin(a));
  walker.placeOnFloor(settled);
  for (let i = 0; i < 300; i++) walker.step(DT, null);
  const origin = walker.feet().clone();
  let prev = origin.clone();
  for (let i = 0; i < 8 * 300; i++) {
    walker.step(DT, dirv.clone().multiplyScalar(WALK * DT));
    const now = walker.feet();
    for (const h of [0.5, 1.3]) {
      const from = prev.clone().setY(prev.y + h), to = now.clone().setY(now.y + h);
      const len = from.distanceTo(to);
      if (len > 1e-6) {
        ray.set(from, to.clone().sub(from).normalize()); ray.far = len; ray.firstHitOnly = true;
        if (ray.intersectObject(collider, false).length) tunnels++;
      }
    }
    if (now.y < b.min[1] - 1) { fell++; break; }
    prev = now.clone();
  }
  const d = walker.feet().distanceTo(origin);
  dists.push(d.toFixed(1)); maxDist = Math.max(maxDist, d);
}
if (tunnels) fails.push(`walk: passed through solid triangles ${tunnels} times`);
if (fell) fails.push(`walk: fell out of the model in ${fell} of 16 directions`);
if (maxDist < 0.5) fails.push('walk: could not move (stuck at the start)');

// 3. teleport
const eye = walker.eye(new THREE.Vector3());
walker.placeOnFloor(settled); for (let i = 0; i < 300; i++) walker.step(DT, null); walker.eye(eye);
let okTele = 0;
for (let k = 0; k < 16; k++) {
  const a = (k / 16) * Math.PI * 2;
  for (const down of [0.5, 1, 2]) {          // about 14, 27 and 45 degrees below the horizon
    const r = new THREE.Raycaster(eye.clone(), new THREE.Vector3(Math.cos(a) * 2, -down, Math.sin(a) * 2).normalize());
    if (teleportTarget(r, collider).point) { okTele++; break; }
  }
}
if (!okTele) fails.push('teleport: no walkable floor hit in any direction');
const wallRay = new THREE.Raycaster(eye.clone(), new THREE.Vector3(1, 0, 0));
const wallT = teleportTarget(wallRay, collider);

console.log(`${info.map}: ${info.solid_triangles} solid / ${info.walkable_triangles} walkable triangles`);
console.log('  ' + settleMsg);
console.log(`  walk 8 s x 16 directions: distances ${dists.join(' ')} m; through-wall ${tunnels}, fell ${fell}`);
console.log(`  teleport: ${okTele}/16 floor rays accepted; horizontal ray +X from the eye: ${wallT.point ? 'accepted: BUG' : wallT.reason}`);
if (wallT.point) fails.push('teleport: a horizontal ray was accepted as walkable');
console.log(fails.length ? 'FAIL\n  ' + fails.join('\n  ') : 'PASS');
process.exit(fails.length ? 1 : 0);
