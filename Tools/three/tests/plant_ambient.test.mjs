// node --test tests/ : the occluded plant ambient (viewer/plant_ambient.js, probes.js plantVis, lightmap.js WS_PLANT_AMB;
// Docs/VEGETATION.md plan item 2): the visibility math and its clamps, the per-instance SH ratio, UE's capture mixing, the
// floor ray on a synthetic lightmapped plane, the whole pass with the GPU read-back replaced by a JS one, and that
// ?plantamb=0 / non-foliage / lightmapped materials keep the old path.
import test from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from 'three';
import { PLANT_AMB, PLANT_AMB_OPTS, plantAmbOptions, leafSpecFor, LEAF_SPEC_OLD, visibility, openRatio, smoothVisibility,
  instanceAmbient, floorChroma, shadeRef, shadeChroma, ambientColour, heightWeight, crownAdjust, mixingWeight, mixingAlpha, mixedReflection, plantQueries, floorHits, computePlantVisibility } from '../viewer/plant_ambient.js';
import { createIrradianceField, attachIrradiance, PLANT_AMB_ATTR } from '../viewer/probes.js';
import { makeMaterial, LM_OPTS } from '../viewer/lightmap.js';

const near = (a, b, e = 1e-6) => Math.abs(a - b) < e;
const shOf = (r, g, b) => { const s = new THREE.SphericalHarmonics3(); s.coefficients[0].set(r, g, b); s.coefficients[1].set(0.1, 0.1, 0.1); return s; };

test('visibility: floor / probe ratio over the open room\'s, clamped to [visMin, 1]; missing data keeps the open room', () => {
  assert.equal(visibility(0.5, 1, 0.5), 1, 'as open as the open room');
  assert.ok(near(visibility(0.2, 1, 0.5), 0.4));
  assert.equal(visibility(3, 1, 0.5), 1, 'a sun speck never brightens');
  assert.equal(visibility(0.01, 1, 0.5), PLANT_AMB.visMin, 'no plant goes black');
  assert.equal(visibility(0.01, 1, 0.5, { min: 0.1 }), 0.1);
  for (const [f, r, o] of [[NaN, 1, 0.5], [0.3, 0, 0.5], [0.3, 1, null], [0.3, 1, 0]]) assert.equal(visibility(f, r, o), 1);
  assert.ok(PLANT_AMB.visMin > 0 && PLANT_AMB.visMin < 1);
});

test('openRatio: the median of the probes\' ratios, ignoring the probes with no floor', () => {
  assert.equal(openRatio([0.5, NaN, 0.1, 6, null, 0.6]), 0.55);
  assert.equal(openRatio([0.2, 0.9, 0.4]), 0.4);
  assert.equal(openRatio([NaN, 0, -1]), null);
});

test('smoothVisibility: neighbours within the radius averaged (tent), isolated plants unchanged', () => {
  const pts = [[0, 0, 0], [0.2, 5, 0], [10, 0, 10]];
  const v = smoothVisibility(pts, [1, 0.4, 0.3], 0.5);
  assert.ok(near(v[0], (1 + 0.6 * 0.4) / 1.6, 1e-6), `pair: ${v[0]}`);
  assert.ok(near(v[1], (0.4 + 0.6 * 1) / 1.6, 1e-6));
  assert.ok(near(v[2], 0.3), 'alone');
  assert.deepEqual(Array.from(smoothVisibility(pts, [1, 0.4, 0.3], 0)), [1, 0.4, 0.3].map(Math.fround), 'radius 0: off');
});

test('instanceAmbient: the instance\'s band 0 over the mesh\'s, per channel, clamped, x visibility', () => {
  const m = new THREE.Vector3(1, 2, 4);
  assert.deepEqual(instanceAmbient(new THREE.Vector3(2, 2, 2), m, 1), [2, 1, 0.5]);
  assert.deepEqual(instanceAmbient(new THREE.Vector3(2, 2, 2), m, 0.5), [1, 0.5, 0.25]);
  const [lo, hi] = PLANT_AMB.ratio;
  assert.deepEqual(instanceAmbient(new THREE.Vector3(100, 0, 4), m, 1), [hi, lo, 1]);
  assert.deepEqual(instanceAmbient(new THREE.Vector3(1, 1, 1), new THREE.Vector3(0, 0, 0), 0.7), [0.7, 0.7, 0.7], 'a black mesh SH: no ratio');
});

test('UE capture mixing: local band 0 x visibility over the capture\'s, capped; faded in by roughness 0.1 -> 0.3', () => {
  const c = new THREE.Vector3(1, 1, 1);
  assert.ok(near(mixingWeight(c, c, 0.4), 0.4), 'unoccluded = the capture: weight = visibility');
  assert.ok(near(mixingWeight(new THREE.Vector3(0.5, 0.5, 0.5), c, 1), 0.5), 'a darker spot than the capture');
  assert.equal(mixingWeight(new THREE.Vector3(3, 3, 3), c, 1), PLANT_AMB.mixCap, 'never above the capture');
  assert.equal(mixingWeight(c, null, 0.6), 0.6, 'no probe SH: the visibility alone');
  assert.equal(mixingAlpha(0.05), 0); assert.equal(mixingAlpha(0.1), 0);
  assert.ok(near(mixingAlpha(0.2), 0.5)); assert.equal(mixingAlpha(0.3), 1); assert.equal(mixingAlpha(0.6), 1);
  assert.ok(near(mixedReflection(0.3, 0.6), 0.3, 1e-12), 'a leaf (roughness 0.6) takes the weight');
  assert.equal(mixedReflection(0.3, 0.05), 1, 'a mirror-like surface keeps the capture');
});

test('leafSpecFor and ?plantamb: 1 with the mixing, the old 0.25 without it, ?leafspec=<k> wins', () => {
  assert.equal(leafSpecFor({ override: null, plantAmb: true }), 1);
  assert.equal(leafSpecFor({ override: null, plantAmb: false }), LEAF_SPEC_OLD);
  assert.equal(LEAF_SPEC_OLD, 0.25);
  assert.equal(leafSpecFor({ override: 0.6, plantAmb: true }), 0.6);
  assert.equal(leafSpecFor({ override: 0, plantAmb: false }), 0);
  assert.equal(LM_OPTS.leafSpec, null, 'no override by default');
  assert.equal(plantAmbOptions('0').on, false); assert.equal(plantAmbOptions(null).on, true);
});

test('?plantamb modes: floor (default) / item2 / bake / 0, then comma-separated tweaks', () => {
  const cs = { chromaCap: 0.25, sunAt: 0 };
  const floor = { on: true, bakeDiffuse: true, chroma: 1, plainFloor: true, retryCentre: true, height: null, ...cs };
  for (const p of [null, undefined, '', '1', 'floor', 'nonsense']) assert.deepEqual(plantAmbOptions(p), floor, `default for ${p}`);
  assert.deepEqual(PLANT_AMB_OPTS, floor, 'the module default is the floor mode');
  assert.deepEqual(plantAmbOptions('item2'), { on: true, bakeDiffuse: false, chroma: 0, plainFloor: false, retryCentre: false, height: null, ...cs },
    'item 2 as shipped: the probes\' colour and level');
  assert.deepEqual(plantAmbOptions('bake'), { on: true, bakeDiffuse: true, chroma: 0, plainFloor: false, retryCentre: false, height: null, ...cs });
  assert.deepEqual(plantAmbOptions('0'), { on: false, bakeDiffuse: false, chroma: 0, plainFloor: false, retryCentre: false, height: null, ...cs });
  assert.deepEqual(plantAmbOptions('item2,c0.5,lbake,pf,retry,h2-6-0.5'),
    { on: true, bakeDiffuse: true, chroma: 0.5, plainFloor: true, retryCentre: true, height: [2, 6, 0.5], ...cs });
  assert.deepEqual([plantAmbOptions('cap0').chromaCap, plantAmbOptions('cap0.1,sun1.5').sunAt], [0, 1.5]);
  assert.deepEqual(plantAmbOptions('c0,lprobe,nopf,noretry'), { ...floor, chroma: 0, bakeDiffuse: false, plainFloor: false, retryCentre: false },
    'tweaks without a mode apply to the default');
  assert.equal(plantAmbOptions('c3').chroma, 1, 'the floor colour\'s mix is capped at 1');
});

test('floorChroma: the floor irradiance over its luminance; nothing usable -> null', () => {
  const c = floorChroma(0.4, 0.3, 0.2), L = 0.2126 * 0.4 + 0.7152 * 0.3 + 0.0722 * 0.2;
  assert.ok(near(c[0], 0.4 / L) && near(c[1], 0.3 / L) && near(c[2], 0.2 / L));
  assert.ok(near(0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2], 1, 1e-12), 'luminance 1');
  for (const x of [[0, 0, 0], [NaN, 1, 1], [-1, 1, 1], [Infinity, 1, 1]]) assert.equal(floorChroma(...x), null, `${x}`);
});

test('ambientColour: the band 0\'s luminance kept, its chroma mixed from the probes\' (0) to the floor\'s (1)', () => {
  const c0 = new THREE.Vector3(1, 1.1, 1.4), L = 0.2126 + 0.7152 * 1.1 + 0.0722 * 1.4, warm = floorChroma(1, 0.78, 0.64);
  const lumOf = v => 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2];
  assert.deepEqual(ambientColour(c0, warm, 0), [1, 1.1, 1.4], 'mix 0: the probes\' band 0');
  assert.deepEqual(ambientColour(c0, null, 1), [1, 1.1, 1.4], 'no floor colour: unchanged');
  const t = ambientColour(c0, warm, 1);
  assert.ok(near(lumOf(t), L, 1e-12), 'same luminance');
  assert.ok(near(t[1] / t[0], 0.78, 1e-12) && near(t[2] / t[0], 0.64, 1e-12), `the floor's chroma ${t}`);
  const h = ambientColour(c0, warm, 0.5);
  assert.ok(near(lumOf(h), L, 1e-12) && h[2] / h[0] < 1.4 && h[2] / h[0] > 0.64, 'half way');
  assert.deepEqual(ambientColour(new THREE.Vector3(0, 0, 0), warm, 1), [0, 0, 0], 'black stays black');
});

test('heightWeight + crownAdjust: a tall plant\'s crown blended toward the open room (off by default)', () => {
  assert.equal(heightWeight(10), 0, 'no setting: none');
  assert.equal(heightWeight(1, [2, 6, 0.5]), 0); assert.equal(heightWeight(2, [2, 6, 0.5]), 0);
  assert.ok(near(heightWeight(4, [2, 6, 0.5]), 0.25)); assert.equal(heightWeight(6, [2, 6, 0.5]), 0.5); assert.equal(heightWeight(20, [2, 6, 0.5]), 0.5);
  assert.equal(heightWeight(NaN, [2, 6, 0.5]), 0);
  assert.deepEqual(crownAdjust(0.4, 1, 0), { vis: 0.4, mix: 1 });
  assert.deepEqual(crownAdjust(0.4, 1, 0.5), { vis: 0.7, mix: 0.5 });
  assert.deepEqual(crownAdjust(0.4, 1, 1), { vis: 1, mix: 0 });
});

// a flat lightmapped floor (y = 0, 20 x 20 m) whose lightmap UV (channel 1) is the world xz / 20 + 0.5
function floor({ sb = [0.5, 0.5, 0.25, 0.1] } = {}) {
  const g = new THREE.PlaneGeometry(20, 20).rotateX(-Math.PI / 2);
  const p = g.getAttribute('position'), uv1 = new Float32Array(p.count * 2);
  for (let i = 0; i < p.count; i++) { uv1[2 * i] = p.getX(i) / 20 + 0.5; uv1[2 * i + 1] = p.getZ(i) / 20 + 0.5; }
  g.setAttribute('uv1', new THREE.BufferAttribute(uv1, 2));
  const mesh = new THREE.Mesh(g, new THREE.MeshStandardMaterial());
  mesh.updateMatrixWorld(true);
  const tex = new THREE.Texture(); tex.channel = 1;
  const lm = { coordinateScaleBias: sb, lightmapScale: [1, 1, 1, 1], lightmapAdd: [0, 0, 0, 0] };
  return { mesh, entry: { mesh, slot: 0, src: mesh.material, tex, lm, lmIndex: 0 } };
}

test('floorHits: the first lightmapped surface below, its lightmap coordinate (coefficient 0, top half) and normal', () => {
  const f = floor();
  const hi = floor(); hi.mesh.position.y = 5; hi.mesh.scale.set(0.1, 1, 0.1); hi.mesh.updateMatrixWorld(true);   // a 2 x 2 m shelf at 5 m
  const [a, b, c, d] = floorHits([new THREE.Vector3(2, 1, -4), new THREE.Vector3(0, 6, 0), new THREE.Vector3(0, -1, 0), new THREE.Vector3(30, 1, 0)],
    [f.entry, hi.entry, { mesh: new THREE.Mesh(new THREE.BoxGeometry()), tex: null }]);
  assert.ok(a && near(a.point.y, 0, 1e-5) && near(a.normal.y, 1, 1e-6));
  // uv1 = (2 / 20 + 0.5, -4 / 20 + 0.5) = (0.6, 0.3); x scale-bias, then the top half
  assert.ok(near(a.uv[0], 0.6 * 0.5 + 0.25, 1e-5) && near(a.uv[1], (0.3 * 0.5 + 0.1) * 0.5, 1e-5), `uv ${a.uv}`);
  assert.ok(a.tex === f.entry.tex && a.sc1 === null, 'no coefficient 1 scale / add: the constant directionality');
  assert.ok(b && near(b.point.y, 5, 1e-5) && b.tex === hi.entry.tex, 'the nearest surface below wins');
  assert.equal(c, null, 'nothing below');
  assert.equal(d, null, 'outside every surface');
});

test('plantQueries: one per instance (bounds centre, just above its lowest point), one per plain mesh', () => {
  const g = new THREE.BoxGeometry(1, 2, 1).translate(0, 1, 0);
  const im = new THREE.InstancedMesh(g, new THREE.MeshStandardMaterial(), 2);
  im.setMatrixAt(0, new THREE.Matrix4().makeTranslation(3, 0, 0)); im.setMatrixAt(1, new THREE.Matrix4().makeTranslation(-2, 1, 4));
  const plain = new THREE.Mesh(g, im.material); plain.position.set(0, 2, 0);
  const q = plantQueries([im, plain]);
  assert.equal(q.length, 3);
  assert.deepEqual(q[0].origin.toArray(), [3, PLANT_AMB.rayUp, 0]);
  assert.deepEqual(q[1].origin.toArray(), [-2, 1 + PLANT_AMB.rayUp, 4]);
  assert.ok(q[2].index === -1 && near(q[2].origin.y, 2 + PLANT_AMB.rayUp, 1e-9));
});

// one probe over the floor: its SH is uniform (band 0 only), so the probes' irradiance on the floor is ref = PI * c0 x 0.886 / PI ...
// whatever it is, the calibration divides it out: a plant over a floor as bright as the floor under the probe is open (1)
test('computePlantVisibility: calibrated on the floor under the probes, clamped, per instance', () => {
  const f = floor();
  const probe = { index: 0, position: new THREE.Vector3(0, 1.2, 0), sh: shOf(1, 1, 1),
                  box: new THREE.Box3(new THREE.Vector3(-10, -1, -10), new THREE.Vector3(10, 3, 10)) };
  const field = createIrradianceField([probe]);
  const g = new THREE.BoxGeometry(0.2, 0.4, 0.2).translate(0, 0.2, 0);
  const im = new THREE.InstancedMesh(g, new THREE.MeshStandardMaterial(), 3);
  [[0, 0], [4, 0], [-6, 6]].forEach(([x, z], i) => im.setMatrixAt(i, new THREE.Matrix4().makeTranslation(x, 0, z)));
  // the floor's decoded irradiance by world x: 2 at the probe (open), half of it at x = 4, nearly nothing at x = -6
  const E = x => (x > 3 ? 1 : x < -3 ? 0.05 : 2);
  const read = (r, hits) => Float32Array.from(hits.flatMap(h => (h ? [E(h.point.x), E(h.point.x), E(h.point.x)] : [NaN, NaN, NaN])));
  const r = computePlantVisibility({ renderer: null, entries: [f.entry], meshes: [im], field, probes: [probe], read });
  const v = r.vis.get(im);
  assert.equal(r.stats.calHit, 1); assert.equal(r.stats.hit, 3);
  assert.ok(near(v[0], 1) && near(v[1], 0.5, 1e-5) && near(v[2], PLANT_AMB.visMin), `vis ${Array.from(v)}`);
  assert.ok(r.open > 0);
  assert.equal(computePlantVisibility({ renderer: null, entries: [f.entry], meshes: [im], field, probes: [probe], read: () => null }), null,
    'no float read-back: off');
});

test('attachIrradiance with plantVis: an instanced vec4 per plant (band-0 ratio x visibility, mixing weight); without: the old path', () => {
  const probes = [0, 1].map(i => ({ index: i, position: new THREE.Vector3(5 + 10 * i, 1.7, 5), sh: shOf(1 + i, 1 + i, 1 + i),
    box: new THREE.Box3(new THREE.Vector3(10 * i, -0.5, 0), new THREE.Vector3(10 * (i + 1), 3, 10)) }));
  const field = createIrradianceField(probes);
  const make = (s, tex, lm, lmIndex, probe, irr) => {
    const m = new THREE.MeshStandardMaterial();
    if (irr) m.userData.irr = irr; else m.userData.wsMake = { src: s, lmIndex, probe };
    return m;
  };
  const src = new THREE.MeshStandardMaterial();
  const g = new THREE.BoxGeometry(0.2, 0.2, 0.2);
  const im = new THREE.InstancedMesh(g, make(src, null, null, -1, probes[0]), 2);
  im.setMatrixAt(0, new THREE.Matrix4().makeTranslation(5, 1.7, 5)); im.setMatrixAt(1, new THREE.Matrix4().makeTranslation(15, 1.7, 5));
  const other = new THREE.Mesh(g, make(src, null, null, -1, probes[0])); other.position.set(5, 1.7, 5); other.updateMatrixWorld(true);
  const plain = new THREE.Mesh(g, make(src, null, null, -1, probes[0])); plain.position.set(5, 1.7, 5); plain.updateMatrixWorld(true);
  const plantVis = new Map([[im, Float32Array.of(1, 0.5)], [plain, Float32Array.of(0.6)]]);
  attachIrradiance([{ mesh: im, slot: 0, src }, { mesh: plain, slot: 0, src }, { mesh: other, slot: 0, src }], field, make, { plantVis });
  // the instanced mesh: its SH = the mean of its instances (1.5), each instance its own band 0 over it, x visibility
  assert.ok(im.material.userData.irr.ambInst && !im.material.userData.irr.amb);
  assert.ok(im.geometry !== g && im.geometry.getAttribute('position') === g.getAttribute('position'), 're-wrapped, attributes shared');
  assert.ok(!g.getAttribute(PLANT_AMB_ATTR), 'the shared glTF geometry untouched');
  const a = im.geometry.getAttribute(PLANT_AMB_ATTR);
  assert.ok(a.isInstancedBufferAttribute && a.itemSize === 4 && a.count === 2);
  const m0 = im.material.userData.irr.sh[0].x;
  assert.ok(near(m0, 1.5, 1e-9), `mesh SH ${m0}`);
  assert.ok(near(a.getX(0), 1 / 1.5, 1e-6) && near(a.getX(1), 2 / 1.5 * 0.5, 1e-6), `rgb ${a.getX(0)} ${a.getX(1)}`);
  assert.ok(near(a.getW(0), 1, 1e-6) && near(a.getW(1), Math.min(1, 2 * 0.5 / 1), 1e-6), 'mixing: instance band 0 x vis over the probe\'s');
  // a plain mesh: a uniform vec4 (its SH is already its own)
  const amb = plain.material.userData.irr.amb;
  assert.ok(amb && amb.isVector4 && near(amb.x, 0.6) && near(amb.w, 0.6, 1e-6));
  // a mesh with no visibility: the old per-mesh SH copy, nothing else
  assert.ok(!other.material.userData.irr.amb && !other.material.userData.irr.ambInst);
});

test('attachIrradiance: the visibility pass\'s band 0 reused once, the open room\'s ratio in the mixing, ?plantamb=bake in the diffuse', () => {
  const probes = [{ index: 0, position: new THREE.Vector3(5, 1.7, 5), sh: shOf(2, 2, 2), box: new THREE.Box3(new THREE.Vector3(0, -0.5, 0), new THREE.Vector3(10, 3, 10)) }];
  const field = createIrradianceField(probes);
  const make = (s, tex, lm, lmIndex, probe, irr) => { const m = new THREE.MeshStandardMaterial(); if (irr) m.userData.irr = irr; else m.userData.wsMake = { src: s, lmIndex, probe }; return m; };
  const src = new THREE.MeshStandardMaterial(), g = new THREE.BoxGeometry(0.2, 0.2, 0.2);
  const run = () => {
    const im = new THREE.InstancedMesh(g, make(src, null, null, -1, probes[0]), 2);
    im.setMatrixAt(0, new THREE.Matrix4().makeTranslation(4, 1, 4)); im.setMatrixAt(1, new THREE.Matrix4().makeTranslation(6, 1, 6));
    const h = attachIrradiance([{ mesh: im, slot: 0, src }], field, make, { plantVis: new Map([[im, Float32Array.of(1, 1)]]),
      plantC0: new Map([[im, Float32Array.of(1, 1, 1, NaN, NaN, NaN)]]), plantOpen: 0.5 });
    return { im, a: im.geometry.getAttribute(PLANT_AMB_ATTR), h };
  };
  const saved = { ...PLANT_AMB_OPTS };
  Object.assign(PLANT_AMB_OPTS, plantAmbOptions('item2'));
  try {
  const { a, h } = run();
  assert.ok(near(a.getX(0), 0.5, 1e-6), 'instance 0: the given band 0 (1) over the mesh\'s (2)');
  assert.ok(near(a.getX(1), 1, 1e-6), 'instance 1: no given band 0, the field\'s');
  assert.ok(near(a.getW(0), 0.25, 1e-6) && near(a.getW(1), 0.5, 1e-6), 'mixing: band 0 x vis x the open ratio over the probe\'s');
  h.reevaluate();
  assert.ok(near(a.getX(0), 1, 1e-6), 're-evaluated (new probes): the field, not the stale band 0');
  PLANT_AMB_OPTS.bakeDiffuse = true;
  const b = run().a; assert.ok(near(b.getX(1), 0.5, 1e-6), 'bake: the diffuse at the open ratio too');
  } finally { Object.assign(PLANT_AMB_OPTS, saved); }
});

const leaf = (name = 'MI_Leaf01') => { const m = new THREE.MeshStandardMaterial({ side: THREE.DoubleSide, alphaTest: 0.33 }); m.name = name; m.userData.wsWind = { amplitude_m: 0.03 }; return m; };
const compile = m => { const s = { uniforms: {}, vertexShader: THREE.ShaderLib.physical.vertexShader, fragmentShader: THREE.ShaderLib.physical.fragmentShader }; m.onBeforeCompile(s); return s; };
const probe = { index: 0, envMap: new THREE.Texture(), box: new THREE.Box3(new THREE.Vector3(), new THREE.Vector3(1, 1, 1)), position: new THREE.Vector3() };
const sh9 = () => new THREE.SphericalHarmonics3().coefficients;

test('lightmap.js: a plant\'s SH x its rgb and the probe x its mixing; non-foliage, lightmapped and ?plantamb=0 unchanged', () => {
  const amb = new THREE.Vector4(0.5, 0.5, 0.5, 0.3);
  const m = makeMaterial(leaf('MI_PA1'), null, null, -1, probe, { id: 'pa1', sh: sh9(), amb });
  assert.ok('WS_PLANT_AMB' in m.defines && !('WS_PLANT_AMB_INST' in m.defines));
  assert.equal(m.envMapIntensity, 1);
  assert.match(m.customProgramCacheKey(), /-pa(?!i)/);
  const s = compile(m);
  assert.ok(s.uniforms.uWsPlantAmb.value === amb);
  assert.match(s.fragmentShader, /shGetIrradianceAt\( wsN, wsSh \), vec3\( 0\.0 \) \) \* vWsPlantAmb\.rgb/);
  const mix = s.fragmentShader.indexOf('iblRadiance *= mix( 1.0, vWsPlantAmb.a');
  assert.ok(mix > 0 && mix < s.fragmentShader.indexOf('radiance += iblRadiance * saturate'), 'mixed before the specular occlusion adds it');
  assert.match(s.vertexShader, /vWsPlantAmb = uWsPlantAmb;|#else\nvWsPlantAmb = uWsPlantAmb;/);
  // instanced: the attribute, no uniform
  const mi = makeMaterial(leaf('MI_PA2'), null, null, -1, probe, { id: 'pa2', sh: sh9(), ambInst: true });
  assert.ok('WS_PLANT_AMB_INST' in mi.defines); assert.match(mi.customProgramCacheKey(), /-pai/);
  const si = compile(mi);
  assert.match(si.vertexShader, /attribute vec4 wsPlantAmb;/); assert.ok(!si.uniforms.uWsPlantAmb);
  // not a plant: the same irr leaves it alone
  const prop = new THREE.MeshStandardMaterial(); prop.name = 'MI_Sign';
  const p = makeMaterial(prop, null, null, -1, probe, { id: 'pa3', sh: sh9(), amb });
  assert.ok(!('WS_PLANT_AMB' in p.defines)); assert.equal(p.envMapIntensity, 1);
  assert.doesNotMatch(compile(p).fragmentShader, /vWsPlantAmb/);
  // lightmapped: no irr at all
  const lm = { texture: { index: 0 }, coordinateScaleBias: [1, 1, 0, 0], lightmapScale: [1, 1, 1, 1], lightmapAdd: [0, 0, 0, 0] };
  const lit = makeMaterial(leaf('MI_PA4'), new THREE.Texture(), lm, 0, probe, { id: 'pa4', sh: sh9(), amb });
  assert.ok(!('WS_PLANT_AMB' in lit.defines)); assert.doesNotMatch(compile(lit).fragmentShader, /vWsPlantAmb/);
  // ?plantamb=0: no visibility reaches the material (probes.js gets no plantVis) and the reflection is the old 0.25
  PLANT_AMB_OPTS.on = false;
  try {
    const old = makeMaterial(leaf('MI_PA5'), null, null, -1, probe, { id: 'pa5', sh: sh9() });
    assert.equal(old.envMapIntensity, LEAF_SPEC_OLD);
    assert.ok(!('WS_PLANT_AMB' in old.defines)); assert.doesNotMatch(compile(old).fragmentShader, /vWsPlantAmb/);
    assert.doesNotMatch(old.customProgramCacheKey(), /-pa/);
  } finally { PLANT_AMB_OPTS.on = true; }
  // ?leafspec=<k>: an override on top
  LM_OPTS.leafSpec = 0.6;
  try { assert.equal(makeMaterial(leaf('MI_PA6'), null, null, -1, probe, { id: 'pa6', sh: sh9() }).envMapIntensity, 0.6); }
  finally { LM_OPTS.leafSpec = null; }
});

// ---- the item 9 follow-up (VEGETATION.md "Plant ambient from the bake"): the floor's colour, a sunk plant, plain meshes
test('computePlantVisibility: the floor\'s colour per plant (smoothed, luminance 1), its height; a sunk plant asks from its centre', () => {
  const f = floor();
  const probe = { index: 0, position: new THREE.Vector3(0, 1.2, 0), sh: shOf(1, 1, 1),
                  box: new THREE.Box3(new THREE.Vector3(-10, -1, -10), new THREE.Vector3(10, 3, 10)) };
  const field = createIrradianceField([probe]);
  const g = new THREE.BoxGeometry(0.2, 0.4, 0.2).translate(0, 0.2, 0);
  const im = new THREE.InstancedMesh(g, new THREE.MeshStandardMaterial(), 3);
  // a warm floor east of x = 3, a neutral one elsewhere; a 4 m palm sunk 1.5 m into the floor (its base under it)
  [[0, 0, 0], [5, 0, 0], [-5, 0, 0]].forEach(([x, y, z], i) => im.setMatrixAt(i, new THREE.Matrix4().makeTranslation(x, y, z)));
  const palm = new THREE.Mesh(new THREE.BoxGeometry(1, 4, 1).translate(0, 1, 0), im.material); palm.position.set(-5, -0.5, 5); palm.updateMatrixWorld(true);
  const E = x => (x > 3 ? [1, 0.78, 0.5] : [2, 2, 2]);
  const read = (r, hits) => Float32Array.from(hits.flatMap(h => (h ? E(h.point.x) : [NaN, NaN, NaN])));
  const saved = { ...PLANT_AMB_OPTS };
  PLANT_AMB_OPTS.chromaCap = 0;                                   // the raw floor colour here (the hold: the next test)
  try {
    const r = computePlantVisibility({ renderer: null, entries: [f.entry], meshes: [im, palm], field, probes: [probe], read });
    const c = r.c0.chroma.get(im), h = r.c0.height.get(im);
    assert.ok(r.c0.chroma === r.chroma && r.c0.height === r.height, 'riding on the c0 map (main.js passes it on as it is)');
    const L = 0.2126 + 0.7152 * 0.78 + 0.0722 * 0.5;
    assert.ok(near(c[3], 1 / L, 1e-5) && near(c[4] / c[3], 0.78, 1e-5) && near(c[5] / c[3], 0.5, 1e-5), `warm floor ${Array.from(c.slice(3, 6))}`);
    assert.ok(near(c[0], 1, 1e-5) && near(c[1], 1, 1e-5) && near(c[2], 1, 1e-5), 'neutral floor: luminance 1 white');
    assert.ok(near(h[0], 0.4, 1e-6), 'the instance\'s height');
    assert.equal(r.stats.hit, 4, 'the sunk palm found the floor from its centre');
    assert.ok(Number.isFinite(c[6]) && Number.isFinite(r.c0.chroma.get(palm)[0]) && near(r.c0.height.get(palm)[0], 4, 1e-6));
    Object.assign(PLANT_AMB_OPTS, plantAmbOptions('item2'));
    const o = computePlantVisibility({ renderer: null, entries: [f.entry], meshes: [im, palm], field, probes: [probe], read });
    assert.equal(o.stats.hit, 3, 'item2: no retry (as shipped)');
    assert.ok(Number.isNaN(o.c0.chroma.get(palm)[0]) && o.vis.get(palm)[0] === 1, 'no floor: no colour, the open room');
  } finally { Object.assign(PLANT_AMB_OPTS, saved); }
});

test('attachIrradiance, floor mode: each plant\'s SH scaled per channel to the floor\'s colour at its band 0\'s level x vis x open', () => {
  const probes = [{ index: 0, position: new THREE.Vector3(5, 1.7, 5), sh: shOf(1, 1.1, 1.4), box: new THREE.Box3(new THREE.Vector3(0, -0.5, 0), new THREE.Vector3(10, 3, 10)) }];
  const field = createIrradianceField(probes);
  const make = (s, tex, lm, lmIndex, probe, irr) => { const m = new THREE.MeshStandardMaterial(); if (irr) m.userData.irr = irr; else m.userData.wsMake = { src: s, lmIndex, probe }; return m; };
  const src = new THREE.MeshStandardMaterial(), g = new THREE.BoxGeometry(0.2, 0.2, 0.2);
  const im = new THREE.InstancedMesh(g, make(src, null, null, -1, probes[0]), 2);
  im.setMatrixAt(0, new THREE.Matrix4().makeTranslation(4, 1, 4)); im.setMatrixAt(1, new THREE.Matrix4().makeTranslation(6, 1, 6));
  const plain = new THREE.Mesh(g, make(src, null, null, -1, probes[0])); plain.position.set(5, 1.7, 5); plain.updateMatrixWorld(true);
  const warm = floorChroma(1, 0.78, 0.64), cw = Float32Array.of(...warm, NaN, NaN, NaN);
  const c0 = new Map([[im, Float32Array.of(2, 2.2, 2.8, NaN, NaN, NaN)], [plain, Float32Array.of(2, 2.2, 2.8)]]);
  c0.chroma = new Map([[im, cw], [plain, Float32Array.of(...warm)]]);
  c0.height = new Map([[im, Float32Array.of(0.4, 0.4)], [plain, Float32Array.of(5)]]);
  attachIrradiance([{ mesh: im, slot: 0, src }, { mesh: plain, slot: 0, src }], field, make,
    { plantVis: new Map([[im, Float32Array.of(0.5, 1)], [plain, Float32Array.of(1)]]), plantC0: c0, plantOpen: 0.5 });
  const a = im.geometry.getAttribute(PLANT_AMB_ATTR), m0 = im.material.userData.irr.sh[0];
  // the shader multiplies the WHOLE SH by rgb: band 0 x rgb = the target, bands 1-2 scaled with it (their shape kept)
  const t = ambientColour(new THREE.Vector3(2, 2.2, 2.8), warm, 1).map(x => x * 0.5 * 0.5);   // x vis 0.5 x open 0.5
  assert.ok(near(a.getX(0) * m0.x, t[0], 1e-5) && near(a.getY(0) * m0.y, t[1], 1e-5) && near(a.getZ(0) * m0.z, t[2], 1e-5),
    `instance 0 ${[a.getX(0) * m0.x, a.getY(0) * m0.y, a.getZ(0) * m0.z]} vs ${t}`);
  assert.ok(near(a.getY(0) * m0.y / (a.getX(0) * m0.x), 0.78, 1e-5), 'the floor\'s g/r');
  assert.ok(near(a.getX(1), 0.5, 1e-5) && near(a.getZ(1), 0.5, 1e-5), 'no floor colour: the probes\' own, x open');
  // a plain mesh (pf): the floor point's band 0 (2, 2.2, 2.8) over its own SH (the probe's here: 1, 1.1, 1.4), floor colour
  const amb = plain.material.userData.irr.amb, s0 = plain.material.userData.irr.sh[0];
  const tp = ambientColour(new THREE.Vector3(2, 2.2, 2.8), warm, 1).map(x => x * 0.5);
  assert.ok(near(amb.x * s0.x, tp[0], 1e-5) && near(amb.y * s0.y, tp[1], 1e-5) && near(amb.z * s0.z, tp[2], 1e-5), `plain ${amb.toArray()}`);
  assert.ok(near(amb.w, Math.min(1, (0.2126 * 2 + 0.7152 * 2.2 + 0.0722 * 2.8) * 0.5 / (0.2126 + 0.7152 * 1.1 + 0.0722 * 1.4)), 1e-5),
    'the mixing from the floor point\'s band 0');
});

test('shadeRef + shadeChroma: the floor colour held within 25 % of the shaded floor\'s (the bake\'s direct sun not counted twice)', () => {
  const shade = floorChroma(1, 0.85, 0.76), sun = floorChroma(1, 0.52, 0.19);
  const ref = shadeRef([shade, floorChroma(1, 0.8, 0.7), floorChroma(1, 0.9, 0.8), null]);
  assert.ok(near(ref[1] / ref[0], 0.85, 1e-12) && near(ref[2] / ref[0], 0.76, 1e-12), 'median g/r, b/r');
  assert.ok(near(0.2126 * ref[0] + 0.7152 * ref[1] + 0.0722 * ref[2], 1, 1e-12));
  assert.equal(shadeRef([null]), null);
  const h = shadeChroma(sun, ref, 0.25);
  assert.ok(near(h[1] / h[0], 0.85 * 0.75, 1e-12) && near(h[2] / h[0], 0.76 * 0.75, 1e-12), `a sun-lit reading held at -25 % ${h}`);
  assert.ok(near(0.2126 * h[0] + 0.7152 * h[1] + 0.0722 * h[2], 1, 1e-12));
  const n = floorChroma(1, 0.9, 0.7);
  assert.deepEqual(shadeChroma(n, ref, 0.25).map(x => +x.toFixed(12)), n.map(x => +x.toFixed(12)), 'within the hold: unchanged');
  assert.equal(shadeChroma(sun, ref, 0), sun, 'cap 0: as it is'); assert.equal(shadeChroma(sun, null, 0.25), sun);
});

test('computePlantVisibility: a plant over a sun patch takes the shade\'s colour within the hold; sun<k> takes it outright', () => {
  const f = floor();
  const probe = { index: 0, position: new THREE.Vector3(0, 1.2, 0), sh: shOf(1, 1, 1), box: new THREE.Box3(new THREE.Vector3(-10, -1, -10), new THREE.Vector3(10, 3, 10)) };
  const field = createIrradianceField([probe]);
  const g = new THREE.BoxGeometry(0.2, 0.4, 0.2).translate(0, 0.2, 0);
  const im = new THREE.InstancedMesh(g, new THREE.MeshStandardMaterial(), 4);
  [[0, 0], [-4, 0], [-4, 4], [5, 0]].forEach(([x, z], i) => im.setMatrixAt(i, new THREE.Matrix4().makeTranslation(x, 0, z)));
  // the probe's floor: open (1 x); west of x = -3 a shaded floor (0.4 x, b/r 0.76); east of x = 3 a sun patch (3 x, b/r 0.19)
  const E = x => (x > 3 ? [3, 1.56, 0.57].map(v => v * 1.6) : x < -3 ? [0.4, 0.34, 0.304] : [1, 1, 1]);
  const read = (r, hits) => Float32Array.from(hits.flatMap(h => (h ? E(h.point.x) : [NaN, NaN, NaN])));
  const saved = { ...PLANT_AMB_OPTS };
  try {
    let r = computePlantVisibility({ renderer: null, entries: [f.entry], meshes: [im], field, probes: [probe], read });
    let c = r.c0.chroma.get(im);
    assert.ok(near(r.stats.shadeRef[2] / r.stats.shadeRef[0], 0.76, 1e-2), `shade ref ${r.stats.shadeRef}`);
    assert.ok(near(c[11] / c[9], 0.76 * 0.75, 1e-5) && near(c[10] / c[9], 0.85 * 0.75, 1e-3), `sun patch held ${Array.from(c.slice(9))}`);
    Object.assign(PLANT_AMB_OPTS, plantAmbOptions('floor,sun1.5'));
    r = computePlantVisibility({ renderer: null, entries: [f.entry], meshes: [im], field, probes: [probe], read });
    c = r.c0.chroma.get(im);
    assert.ok(near(c[11] / c[9], 0.76, 1e-2) && r.stats.sunlit === 1, 'sun1.5: the shade\'s colour outright');
  } finally { Object.assign(PLANT_AMB_OPTS, saved); }
});
