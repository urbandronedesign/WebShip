// Capsule walker over a three-mesh-bvh collider (three-mesh-bvh's character controller approach): move, then push
// the capsule segment out of every triangle closer than the radius; grounded when the push-out pointed up.
// Shared by the viewer (main.js) and the headless test (Tests/three/test_walk.mjs).
import * as THREE from 'three';

export const RADIUS = 0.3, HEIGHT = 1.75, EYE = 1.65;
export const WALK = 1.6, RUN = 3.5, JUMP = 4.0, GRAVITY = -9.81;
export const WALKABLE_NY = 0.7071;

export function createWalker(collider) {
  // position = centre of the capsule's top sphere; the segment runs down to the bottom sphere's centre
  const player = new THREE.Object3D();
  const segment = new THREE.Line3(new THREE.Vector3(), new THREE.Vector3(0, -(HEIGHT - 2 * RADIUS), 0));
  const velocity = new THREE.Vector3();
  const tmpBox = new THREE.Box3(), tmpSeg = new THREE.Line3(), tmpMat = new THREE.Matrix4();
  const v1 = new THREE.Vector3(), v2 = new THREE.Vector3();
  const w = { player, velocity, onGround: false };

  w.feet = () => new THREE.Vector3(player.position.x, player.position.y - (HEIGHT - RADIUS), player.position.z);
  w.eye = (out = new THREE.Vector3()) => out.copy(player.position).add(new THREE.Vector3(0, EYE - (HEIGHT - RADIUS), 0));
  w.placeOnFloor = p => { player.position.set(p.x, p.y + HEIGHT - RADIUS + 0.02, p.z); velocity.set(0, 0, 0); };
  w.jump = () => { if (w.onGround) { velocity.y = JUMP; w.onGround = false; } };

  // move: horizontal displacement for this step (metres, world space)
  w.step = (dt, move) => {
    velocity.y += w.onGround ? 0 : dt * GRAVITY;
    player.position.addScaledVector(velocity, dt);
    if (move) player.position.add(move);
    player.updateMatrixWorld();

    tmpMat.copy(collider.matrixWorld).invert();
    tmpSeg.copy(segment);
    tmpSeg.start.applyMatrix4(player.matrixWorld).applyMatrix4(tmpMat);
    tmpSeg.end.applyMatrix4(player.matrixWorld).applyMatrix4(tmpMat);
    tmpBox.makeEmpty(); tmpBox.expandByPoint(tmpSeg.start); tmpBox.expandByPoint(tmpSeg.end);
    tmpBox.min.addScalar(-RADIUS); tmpBox.max.addScalar(RADIUS);
    collider.geometry.boundsTree.shapecast({
      intersectsBounds: box => box.intersectsBox(tmpBox),
      intersectsTriangle: tri => {
        const d = tri.closestPointToSegment(tmpSeg, v1, v2);
        if (d < RADIUS) {
          const dir = v2.sub(v1).normalize();
          tmpSeg.start.addScaledVector(dir, RADIUS - d);
          tmpSeg.end.addScaledVector(dir, RADIUS - d);
        }
      },
    });
    const newPos = v1.copy(tmpSeg.start).applyMatrix4(collider.matrixWorld);
    const delta = v2.subVectors(newPos, player.position);
    w.onGround = delta.y > Math.abs(dt * velocity.y * 0.25);
    const offset = Math.max(0, delta.length() - 1e-5);
    delta.normalize().multiplyScalar(offset);
    player.position.add(delta);
    if (!w.onGround) { delta.normalize(); velocity.addScaledVector(delta, -delta.dot(velocity)); }
    else velocity.set(0, 0, 0);
  };
  return w;
}

// teleport target: first hit on the SOLID mesh (so the roof top can't be reached from inside); null + reason when
// that triangle isn't walkable
export function teleportTarget(raycaster, collider) {
  raycaster.firstHitOnly = true;
  const hit = raycaster.intersectObject(collider, false)[0];
  if (!hit) return { point: null, reason: 'nothing hit' };
  // the face normal of the triangle as stored (glTF CCW = outward), not flipped towards the ray: a ray hitting the
  // underside of a floor slab must not count as walkable
  const n = hit.face.normal.clone().transformDirection(collider.matrixWorld);
  if (n.y < WALKABLE_NY) {
    return { point: null, reason: `not walkable (slope ${Math.round(Math.acos(Math.min(1, Math.abs(n.y))) * 180 / Math.PI)}°)` };
  }
  const why = standProblem(hit.point, collider);
  return why ? { point: null, reason: why } : { point: hit.point, reason: '' };
}

// can a visitor stand here? Floor under the feet (at least 3 of 4 points 20 cm around, walkable, within 15 cm in
// height: not a lamp shade or a picture-frame top) and room for the capsule (nothing within 90% of the radius)
const _down = new THREE.Vector3(0, -1, 0);
export function standProblem(p, collider) {
  const ray = new THREE.Raycaster();
  ray.firstHitOnly = true;
  let support = 0;
  for (const [dx, dz] of [[0.2, 0], [-0.2, 0], [0, 0.2], [0, -0.2]]) {
    ray.set(new THREE.Vector3(p.x + dx, p.y + 0.3, p.z + dz), _down);
    ray.far = 0.45;
    const h = ray.intersectObject(collider, false)[0];
    if (h && Math.abs(h.point.y - p.y) < 0.15 &&
        h.face.normal.clone().transformDirection(collider.matrixWorld).y >= WALKABLE_NY) support++;
  }
  if (support < 3) return 'no floor to stand on';
  const inv = new THREE.Matrix4().copy(collider.matrixWorld).invert();
  const seg = new THREE.Line3(new THREE.Vector3(p.x, p.y + RADIUS + 0.05, p.z),
                              new THREE.Vector3(p.x, p.y + HEIGHT - RADIUS, p.z));
  seg.start.applyMatrix4(inv); seg.end.applyMatrix4(inv);
  const box = new THREE.Box3().setFromPoints([seg.start, seg.end]);
  box.min.addScalar(-RADIUS); box.max.addScalar(RADIUS);
  const a = new THREE.Vector3(), b = new THREE.Vector3();
  let blocked = false;
  collider.geometry.boundsTree.shapecast({
    intersectsBounds: bx => bx.intersectsBox(box),
    intersectsTriangle: tri => { if (tri.closestPointToSegment(seg, a, b) < RADIUS * 0.9) { blocked = true; return true; } },
  });
  return blocked ? 'no room to stand' : '';
}
