// Ground-projected sky, headless (viewer/backdrop.js): the lights.json sky.backdrop contract (webship/backdrop.py
// viewer_backdrop), ?backdrop=0|1, the clamp under the far plane, and the mesh against three's own GroundedSkybox.
import test from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from 'three';
import { GroundedSkybox } from 'three/addons/objects/GroundedSkybox.js';
import { backdropParams, makeBackdrop, syncBackdrop, BACKDROP_RES, FAR_FRACTION } from '../viewer/backdrop.js';

// as lights_export writes it: UE projection centre (1234, -500, 470) cm, ground 300 cm, 1250 m dome, a photo ground
const SKY = { hdri: 'sky.hdr', intensity: 1, sun_uv: [0.3, 0.4],
  backdrop: { projection_center: [12.34, 4.7, -5.0], ground_y: 3.0, height: 1.7, radius: 1250.0, photo_ground: true } };

test('backdropParams: the contract as written, the ground under P', () => {
  const p = backdropParams(SKY);
  assert.deepEqual(p.position, [12.34, 4.7, -5.0]);
  assert.equal(p.height, 1.7);
  assert.equal(p.radius, 1250);
  assert.equal(p.clamped, false);
  assert.ok(Math.abs(p.position[1] - p.height - SKY.backdrop.ground_y) < 1e-9);   // GroundedSkybox's floor is height below P
  assert.match(p.why, /ground-projected from 1\.70 m, radius 1250 m/);
});

test('backdropParams: none, broken or ?backdrop=0 -> the plain background', () => {
  assert.equal(backdropParams(null), null);
  assert.equal(backdropParams({ hdri: 'sky.hdr' }), null);                 // a plain dome: no key
  assert.equal(backdropParams(SKY, { param: '0' }), null);
  for (const bad of [{ height: 0 }, { height: -1 }, { radius: 0 }, { projection_center: [1, 2] },
                     { projection_center: [1, 'x', 3] }, { height: NaN }]) {
    assert.equal(backdropParams({ backdrop: { ...SKY.backdrop, ...bad } }), null, JSON.stringify(bad));
  }
});

test('backdropParams: a sky-only image only with ?backdrop=1 (its UE ground is synthetic)', () => {
  const tinted = { backdrop: { ...SKY.backdrop, photo_ground: false } };
  assert.equal(backdropParams(tinted), null);
  const p = backdropParams(tinted, { param: '1' });
  assert.equal(p.photo, false);
  assert.match(p.why, /forced by \?backdrop=1/);
});

test('backdropParams: the radius stays under the camera far plane', () => {
  const p = backdropParams({ backdrop: { ...SKY.backdrop, radius: 5000 } }, { far: 2000 });
  assert.equal(p.radius, FAR_FRACTION * 2000);
  assert.equal(p.clamped, true);
  assert.match(p.why, /UE 5000 m, clamped/);
  // a sphere smaller than GroundedSkybox's flattening (1.5 x height) has no sky: refused, not a broken mesh
  assert.equal(backdropParams({ backdrop: { ...SKY.backdrop, height: 50, radius: 70 } }), null);
});

test('makeBackdrop: a GroundedSkybox at P, floor at the ground, drawn first, never in the depth or picking', () => {
  const tex = new THREE.Texture();
  const p = backdropParams(SKY);
  const m = makeBackdrop(GroundedSkybox, tex, p, 16);
  assert.ok(m instanceof GroundedSkybox);
  assert.equal(m.material.map, tex);
  assert.deepEqual(m.position.toArray(), p.position);
  assert.equal(m.renderOrder, -1e6);
  assert.equal(m.material.depthTest, false);
  assert.equal(m.material.depthWrite, false);
  assert.equal(m.frustumCulled, false);
  m.geometry.computeBoundingBox();
  const bb = m.geometry.boundingBox;
  assert.ok(Math.abs(m.position.y + bb.min.y - SKY.backdrop.ground_y) < 1e-6, `floor at ${m.position.y + bb.min.y}`);
  assert.ok(Math.abs(bb.max.y - p.radius) < 1e-6);
  const hits = [];
  m.raycast(new THREE.Raycaster(), hits);
  assert.equal(hits.length, 0);
  assert.ok(BACKDROP_RES.headset < BACKDROP_RES.desktop);
});

test('syncBackdrop: the background turn and intensity', () => {
  const m = makeBackdrop(GroundedSkybox, new THREE.Texture(), backdropParams(SKY), 8);
  const scene = new THREE.Scene();
  scene.backgroundRotation.set(0, 1.25, 0);
  scene.backgroundIntensity = 0.4;
  syncBackdrop(m, scene);
  assert.equal(m.rotation.y, 1.25);
  assert.deepEqual(m.material.color.toArray(), [0.4, 0.4, 0.4]);
  syncBackdrop(null, scene);                                      // no backdrop: nothing to do
});

test('GroundedSkybox UVs match the equirect background lookup (same image, same yaw)', () => {
  // three's background samples u = atan2(z, x) / 2pi + .5, v = asin(y) / pi + .5; the sphere's own UVs must agree where
  // it is not flattened, or the projected sky would be turned against the background it replaces
  const m = makeBackdrop(GroundedSkybox, new THREE.Texture(), backdropParams(SKY), 16);
  const pos = m.geometry.getAttribute('position'), uv = m.geometry.getAttribute('uv');
  let checked = 0;
  for (let i = 0; i < pos.count; i++) {
    const x = pos.getX(i), y = pos.getY(i), z = pos.getZ(i);
    if (y < 0.1 * SKY.backdrop.radius || Math.hypot(x, z) < 1) continue;      // above the horizon, off the pole
    const r = Math.hypot(x, y, z);
    const u = Math.atan2(z / r, x / r) / (2 * Math.PI) + 0.5, v = Math.asin(y / r) / Math.PI + 0.5;
    const du = Math.abs(((uv.getX(i) - u) % 1 + 1.5) % 1 - 0.5);              // the seam: 0 and 1 are the same u
    assert.ok(du < 1e-6 && Math.abs(uv.getY(i) - v) < 1e-6, `vertex ${i}: uv ${uv.getX(i)},${uv.getY(i)} vs ${u},${v}`);
    checked++;
  }
  assert.ok(checked > 50);
});
