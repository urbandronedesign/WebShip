// node --test tests/ : viewer/probes.js irradianceAt on a synthetic 2 x 2 x 1 probe grid laid out as autoProbes makes
// it (10 m cells, probe at eye height over the cell centre, box = the cell from the floor to the ceiling).
import test from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from 'three';
import { createIrradianceField, attachIrradiance } from '../viewer/probes.js';

const S = 10, EYE = 1.7;
function grid() {
  const probes = [];
  for (const [ix, iz] of [[0, 0], [1, 0], [0, 1], [1, 1]]) {
    const sh = new THREE.SphericalHarmonics3();
    // a distinct value per probe and per coefficient
    sh.coefficients.forEach((c, j) => c.set(ix + 10 * iz + j, 2 * ix - iz, j * (iz + 1)));
    probes.push({ index: probes.length, position: new THREE.Vector3((ix + 0.5) * S, EYE, (iz + 0.5) * S), sh,
                  box: new THREE.Box3(new THREE.Vector3(ix * S, -0.5, iz * S), new THREE.Vector3((ix + 1) * S, 3, (iz + 1) * S)) });
  }
  return probes;
}
const lerp = (shs, ws) => {
  const out = new THREE.SphericalHarmonics3();
  shs.forEach((s, i) => s.coefficients.forEach((c, j) => out.coefficients[j].addScaledVector(c, ws[i])));
  return out;
};
const close = (a, b, msg) => a.coefficients.forEach((c, j) =>
  assert.ok(c.distanceTo(b.coefficients[j]) < 1e-9, `${msg}: coefficient ${j} ${c.toArray()} vs ${b.coefficients[j].toArray()}`));

test('irradianceAt: a probe position returns that probe', () => {
  const probes = grid(), f = createIrradianceField(probes);
  for (const p of probes) close(f.irradianceAt(p.position), p.sh, `probe ${p.index}`);
});

test('irradianceAt: bilinear between the probes (height ignored on a single layer)', () => {
  const [a, b, c, d] = grid(), f = createIrradianceField([a, b, c, d]);
  close(f.irradianceAt(new THREE.Vector3(10, EYE, 5)), lerp([a.sh, b.sh], [0.5, 0.5]), 'edge middle');
  close(f.irradianceAt(new THREE.Vector3(7.5, 0.3, 5)), lerp([a.sh, b.sh], [0.75, 0.25]), 'quarter, near the floor');
  close(f.irradianceAt(new THREE.Vector3(10, EYE, 10)), lerp([a.sh, b.sh, c.sh, d.sh], [0.25, 0.25, 0.25, 0.25]), 'centre');
  const x = 0.3, z = 0.6;                                   // general point: (5 + 10x, 5 + 10z)
  close(f.irradianceAt(new THREE.Vector3(5 + 10 * x, 2.5, 5 + 10 * z)),
        lerp([a.sh, b.sh, c.sh, d.sh], [(1 - x) * (1 - z), x * (1 - z), (1 - x) * z, x * z]), 'bilinear');
});

test('irradianceAt: outside the grid clamps to its edge', () => {
  const [a, b, c, d] = grid(), f = createIrradianceField([a, b, c, d]);
  close(f.irradianceAt(new THREE.Vector3(-30, EYE, 5)), a.sh, 'beyond a corner probe');
  close(f.irradianceAt(new THREE.Vector3(-30, 40, 10)), lerp([a.sh, c.sh], [0.5, 0.5]), 'beyond an edge, far above');
  close(f.irradianceAt(new THREE.Vector3(50, -9, 50)), d.sh, 'beyond the far corner');
});

test('irradianceAt: a wall in the collider hides the probe behind it', () => {
  const [a, b] = grid(), f0 = createIrradianceField([a, b]);
  // a wall at x = 8, between the two probes, the full height
  const wall = new THREE.Mesh(new THREE.PlaneGeometry(40, 40).rotateY(Math.PI / 2), new THREE.MeshBasicMaterial({ side: THREE.DoubleSide }));
  wall.position.set(8, 0, 5); wall.updateMatrixWorld(true);
  const f = createIrradianceField([a, b], { collider: wall });
  const p = new THREE.Vector3(9, EYE, 5);                   // b's side of the wall
  close(f.irradianceAt(p), b.sh, 'behind the wall');
  close(f0.irradianceAt(p), lerp([a.sh, b.sh], [0.6, 0.4]), 'without the collider');
});

test('attachIrradiance: swaps the shared lightmap-less material per mesh, re-evaluates after 20 cm', () => {
  const probes = grid(), f = createIrradianceField(probes);
  const src = new THREE.MeshStandardMaterial();
  const made = [];
  const make = (s, tex, lm, lmIndex, probe, irr) => {
    const m = new THREE.MeshStandardMaterial();
    if (irr) m.userData.irr = irr; else m.userData.wsMake = { src: s, lmIndex, probe };
    made.push(m);
    return m;
  };
  const mesh = new THREE.Mesh(new THREE.BoxGeometry(0.2, 0.2, 0.2), make(src, null, null, -1, null));
  mesh.position.set(5, EYE, 5); mesh.updateMatrixWorld(true);
  attachIrradiance([{ mesh, slot: 0, src }], f, make);
  const irr = mesh.material.userData.irr;
  assert.ok(irr, 'own copy');
  close({ coefficients: irr.sh }, probes[0].sh, 'at probe 0');
  mesh.position.set(5.15, EYE, 5); mesh.updateMatrixWorld(true); mesh.onBeforeRender();
  close({ coefficients: irr.sh }, probes[0].sh, 'moved 15 cm: not re-evaluated');
  mesh.position.set(15, EYE, 5); mesh.updateMatrixWorld(true); mesh.onBeforeRender();
  close({ coefficients: irr.sh }, probes[1].sh, 'moved to probe 1');
  // a later shared material (grab.js unbaking, variants.js) is swapped on the next draw
  mesh.material = make(src, null, null, -1, null);
  mesh.onBeforeRender();
  assert.equal(mesh.material.userData.irr, made.at(-1).userData.irr);
  assert.ok(mesh.material.userData.irr.sh === irr.sh, 'same SH storage');
});

test('lightmap.js / lightmap_node.js: the per-mesh SH copy', async () => {
  const { makeMaterial } = await import('../viewer/lightmap.js');
  const { makeNodeMaterial } = await import('../viewer/lightmap_node.js');
  const src = new THREE.MeshStandardMaterial(), sh = new THREE.SphericalHarmonics3().coefficients;
  const base = makeMaterial(src, null, null, -1, null);
  assert.ok(base.userData.wsMake && base.userData.wsMake.src === src);
  const own = makeMaterial(src, null, null, -1, null, { id: 'm1', sh });
  assert.ok(own !== base && !own.userData.wsMake);
  const shader = { uniforms: {}, vertexShader: THREE.ShaderLib.physical.vertexShader,
                   fragmentShader: THREE.ShaderLib.physical.fragmentShader };
  own.onBeforeCompile(shader);
  assert.ok(shader.uniforms.wsSh.value === sh);
  assert.match(shader.fragmentShader, /uniform vec3 wsSh\[ 9 \];/);
  assert.match(shader.fragmentShader, /shGetIrradianceAt\( wsN, wsSh \)/);
  assert.doesNotMatch(shader.fragmentShader, /mix\( uWsGround, uWsSky/);
  const nb = makeNodeMaterial(src, null, null, -1, null), no = makeNodeMaterial(src, null, null, -1, null, { id: 'm1', sh });
  assert.ok(nb.userData.wsMake && !no.userData.wsMake && no.irrSh && !nb.irrSh);
  assert.ok(src.userData.wsMake === undefined, 'the glTF material untouched');
});
