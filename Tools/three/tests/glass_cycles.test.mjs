// node --test tests/ : Cycles glass in the viewer (Docs/PLAN_BLENDER_BAKE.md "W + G"): the marker's `cycles` response
// (viewer/transparency.js glassResponse / responseTR / responseUniforms / GLASS_CYCLES_GLSL, lightmap.js makeMaterial),
// its injection into scene.glb (cycles_lightmaps.mjs injectGlass) and its survival through compress.mjs's dedup + write.
// The numbers are the Blender side's (Tools/blender/webship_export/glass_response.py, its test): one model, two twins.
import test from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from 'three';
import { Document, NodeIO } from '@gltf-transform/core';
import { ALL_EXTENSIONS } from '@gltf-transform/extensions';
import { dedup } from '@gltf-transform/functions';
import { GLASS_OPTS, glassMarker, glassResponse, responseTR, responseUniforms, fresnelDielectric, factorValue,
  GLASS_CYCLES_GLSL, surfaceM2, markGlassAreas, GLASS_LINEAR_MIN_M2 } from '../viewer/transparency.js';
import { injectGlass, MI_LEAF } from '../cycles_lightmaps.mjs';

const near = (a, b, e = 1e-6) => assert.ok(Math.abs(a - b) < e, `${a} vs ${b}`);
// the Pavilion garden's two glasses as the export writes them
const FAKE = { model: 'mix', factor: { kind: 'facing', blend: 0.2 }, t: [0.9663, 0], r: [0.0114, 0.8], tint: [0.9657, 0.97, 0.9308] };
const WATER = { model: 'fresnel', ior: 1.1, tint: [1, 1, 1] };
const MARK = { v: 1, thin: true, double_sided: false, ior: 1.5, tint: [1, 1, 1], opacity: 0.15, fresnel: 0.5, roughness: 0, specular: 0.5 };
const loaded = (name, marker, o = {}) => {
  const m = new THREE.MeshPhysicalMaterial({ name, transparent: true, depthWrite: false, color: 0x000000, metalness: 0,
    opacity: marker.opacity, roughness: 0, side: marker.double_sided ? THREE.DoubleSide : THREE.FrontSide, ...o });
  m.userData.webship_glass = marker;
  return m;
};
const compile = m => {
  const sh = { uniforms: {}, vertexShader: THREE.ShaderLib.physical.vertexShader, fragmentShader: THREE.ShaderLib.physical.fragmentShader };
  m.onBeforeCompile(sh); return sh;
};

test('response: read and cleaned; absent or unreadable -> null (the UE look stays)', () => {
  assert.deepEqual(glassResponse(WATER), { model: 'fresnel', ior: 1.1, tint: [1, 1, 1] });
  assert.deepEqual(glassResponse(FAKE), { model: 'mix', factor: { kind: 'facing', p: 0.2 }, t: [0.9663, 0], r: [0.0114, 0.8], tint: [0.9657, 0.97, 0.9308] });
  for (const bad of [null, 'x', {}, { model: 'fresnel', ior: 0.5 }, { model: 'mix', factor: { kind: 'noise', blend: 0.2 }, t: [1, 0], r: [0, 1] },
    { model: 'mix', factor: { kind: 'facing', blend: 0.2 }, t: [1], r: [0, 1] }, { model: 'mix', factor: { kind: 'constant' }, t: [1, 0], r: [0, 1] }])
    assert.equal(glassResponse(bad), null, JSON.stringify(bad));
  assert.equal(glassMarker(loaded('MI_x', MARK)).response, null, 'a marker without `cycles`');
  assert.equal(glassResponse({ ...WATER, roughness: 0.5 }), null, 'frosted glass (the Classroom\'s frostedGlass): the UE look');
  assert.ok(glassResponse({ ...WATER, roughness: 0.055 }), 'the pool\'s 0.055 is clear');
  assert.equal(glassResponse({ ...WATER, scatter: true }), null, 'frosted by a bump: the UE look');
  assert.ok(glassResponse({ ...WATER, scatter: false }));
  assert.deepEqual(glassMarker(loaded('MI_x', { ...MARK, cycles: WATER })).response, glassResponse(WATER));
});

test('response: the Blender side\'s numbers (glass_response.py): Fresnel, Blender\'s facing, T and R', () => {
  near(fresnelDielectric(1, 1.5), 0.04); near(fresnelDielectric(1, 1.1), (0.1 / 2.1) ** 2); assert.ok(fresnelDielectric(0, 1.5) > 0.999);
  near(fresnelDielectric(0.0698, 1.1), 0.51, 0.02);
  near(factorValue({ kind: 'facing', p: 0.5 }, 0.3), 0.7);
  near(factorValue({ kind: 'facing', p: 0.2 }, 0.5), 1 - 0.5 ** 0.4);
  const f = glassResponse(FAKE), w = glassResponse(WATER);
  let [T, R] = responseTR(f, 1); near(T, 0.9663); near(R, 0.0114);
  [T, R] = responseTR(f, 0.5); const k = 1 - 0.5 ** 0.4; near(T, 0.9663 * (1 - k)); near(R, 0.0114 * (1 - k) + 0.8 * k);
  [T, R] = responseTR(w, 0.26); near(T + R, 1); near(R, fresnelDielectric(0.26, 1.1));
  // the pool at the Camera view (0.68 m over the water): near the horizon mostly mirror, at the frame's foot mostly bed
  assert.ok(responseTR(w, 0.07)[1] > 0.4 && responseTR(w, 0.27)[1] < 0.1);
  assert.deepEqual(responseUniforms(w), { c0: [0, 0, 1.1, 1], c1: [0, 0, 0, 0] });
  const u = responseUniforms(f); assert.deepEqual(u.c0.slice(0, 3), [1, 1, 0.2]); assert.deepEqual(u.c1, [0.9663, 0, 0.0114, 0.8]);
});

test('wiring: a Cycles pane is a white mirror weighed by R, alpha 1 - T, both faces; the sheet one pass; linear on the desktop tier; ?glasscycles=0 the UE look', async () => {
  const { makeMaterial } = await import('../viewer/lightmap.js');
  const quest = makeMaterial(loaded('MI_glass_q', { ...MARK, cycles: FAKE }), null, null, -1, null);
  assert.ok('WS_GLASS_MARKER' in quest.defines && !('WS_GLASS_CYCLES' in quest.defines), 'not linear (Quest tier): the UE look');
  GLASS_OPTS.blend = true;
  const pane = makeMaterial(loaded('MI_glass_architectural__Cube_024_0_TwoSided', { ...MARK, cycles: FAKE }, { normalMap: new THREE.Texture() }), null, null, -1, null);
  assert.equal(pane.normalMap, null, 'the reflection on the geometric normal');
  assert.ok('WS_GLASS_CYCLES' in pane.defines && !('WS_GLASS_MARKER' in pane.defines) && !('WS_GLASS_FRESNEL' in pane.defines));
  assert.equal(pane.metalness, 1); assert.deepEqual(pane.color.toArray(), [1, 1, 1]);
  assert.ok('WS_NO_DIRECT' in pane.defines, 'no live sun on a Cycles pane');
  assert.equal(pane.side, THREE.DoubleSide); assert.equal(pane.forceSinglePass, false, 'a slab pane: back faces then front');
  assert.equal(pane.blendSrc, THREE.OneFactor); assert.equal(pane.blendDst, THREE.OneMinusSrcAlphaFactor);
  const sh = compile(pane);
  assert.ok(sh.fragmentShader.includes(GLASS_CYCLES_GLSL) && sh.fragmentShader.includes('uniform vec4 uWsGlassC0;'));
  assert.deepEqual(sh.uniforms.uWsGlassC1.value.toArray(), [0.9663, 0, 0.0114, 0.8]);
  const pool = makeMaterial(loaded('MI_water__Plane_002_0_TwoSided', { ...MARK, double_sided: true, cycles: WATER }, { roughness: 0.055 }), null, null, -1, null);
  assert.equal(pool.forceSinglePass, true, 'a sheet: one pass');
  assert.deepEqual(compile(pool).uniforms.uWsGlassC0.value.toArray(), [0, 0, 1.1, 1]);
  assert.notEqual(pane.customProgramCacheKey(), makeMaterial(loaded('MI_plain', MARK), null, null, -1, null).customProgramCacheKey());
  assert.equal(pool.polygonOffset, true, 'a sheet gives way to what floats on it');
  assert.equal(pane.transmission, 0, 'blended (Quest tier): no transmission pass');
  GLASS_OPTS.linear = true;
  try {
    const lin = makeMaterial(loaded('MI_glass_architectural__Cube_026_0_TwoSided', { ...MARK, cycles: FAKE }), null, null, -1, null);
    assert.ok('WS_GLASS_LINEAR' in lin.defines && lin.transmission === 1 && lin.thickness === 0);
    const lsh = compile(lin);
    assert.ok(!lsh.fragmentShader.includes('#include <transmission_fragment>'), 'three\'s own transmission term is not added');
    assert.ok(GLASS_CYCLES_GLSL.includes('transmissionSamplerMap') && GLASS_CYCLES_GLSL.includes('gl_FragColor.rgb * wsR + wsBehind * wsT'));
    assert.notEqual(lin.customProgramCacheKey(), pane.customProgramCacheKey());
    GLASS_OPTS.blend = false;
    const small = loaded('MI_wallClock_Glass', { ...MARK, cycles: WATER });
    small.userData.wsGlassM2 = 0.05;
    const clock = makeMaterial(small, null, null, -1, null);
    assert.ok('WS_GLASS_MARKER' in clock.defines && !(clock.transmission > 0), 'small glass: no transmission pass, the UE look');
  } finally { GLASS_OPTS.linear = false; }
  GLASS_OPTS.blend = false;
  GLASS_OPTS.cycles = false;
  try {
    const ue = makeMaterial(loaded('MI_glass_off', { ...MARK, cycles: FAKE }), null, null, -1, null);
    assert.ok('WS_GLASS_MARKER' in ue.defines && !('WS_GLASS_CYCLES' in ue.defines) && ue.metalness === 0);
  } finally { GLASS_OPTS.cycles = true; }
});

test('linear glass loaded as a MeshStandardMaterial (no KHR_materials_* extension) becomes physical: transmission works', async () => {
  const { makeMaterial, needsPhysical } = await import('../viewer/lightmap.js');
  // Vol3's pendant bells: a glTF material with no physical extension, so GLTFLoader makes it standard; three ignores
  // `transmission` there and the linear composite's view behind (transmissionSamplerMap) read black
  const std = (name, cycles, m2) => {
    const m = new THREE.MeshStandardMaterial({ name, transparent: true, depthWrite: false, color: 0x000000, opacity: 0.043, roughness: 0.02 });
    m.userData.webship_glass = { ...MARK, cycles }; if (m2 !== undefined) m.userData.wsGlassM2 = m2; m.userData.keep = { a: 1 };
    return m;
  };
  const MIX = { model: 'mix', factor: { kind: 'ior', ior: 1.5 }, t: [0.8889, 0], r: [0, 1], tint: [0.8889, 0.8889, 0.8889] };
  assert.equal(needsPhysical(std('MI_bell', MIX, 2.58)), false, 'Quest tier (no linear): stays standard');
  GLASS_OPTS.linear = true;
  try {
    const src = std('MI_Ceilng_Lamp_Glass', MIX, 2.58);
    assert.equal(needsPhysical(src), true);
    assert.equal(needsPhysical(std('MI_small', MIX, 0.5)), false, 'small glass: no transmission pass');
    assert.equal(needsPhysical(std('MI_plain', null, 3)), false, 'no Cycles response');
    const bell = makeMaterial(src, null, null, -1, null);
    assert.ok(bell.isMeshPhysicalMaterial, 'physical');
    assert.ok(bell.transmission === 1 && bell.thickness === 0 && 'WS_GLASS_LINEAR' in bell.defines);
    assert.equal(bell.name, 'MI_Ceilng_Lamp_Glass'); assert.deepEqual(bell.userData.keep, { a: 1 });
    assert.equal(bell.roughness, 0.02, 'the standard fields carried over');
    assert.ok(src.isMeshStandardMaterial && !src.isMeshPhysicalMaterial, 'the source left alone');
  } finally { GLASS_OPTS.linear = false; }
});

test('injection: MI_<leaf>[_<n>_TwoSided] of a marked material takes the leaf\'s response; others untouched', () => {
  assert.equal(MI_LEAF.exec('MI_water__Plane_002_0_TwoSided')[1], 'water__Plane_002');
  assert.equal(MI_LEAF.exec('MI_black_glossy')[1], 'black_glossy');
  const json = { materials: [
    { name: 'MI_water__Plane_002_0_TwoSided', extras: { webship_glass: { ...MARK } } },
    { name: 'MI_glass_architectural__Cube_024_0_TwoSided', extras: { webship_glass: { ...MARK } } },
    { name: 'MI_water_copy_0_TwoSided' },                                    // no marker: not glass in the export
    { name: 'MI_glass_architectural__Cube_099_0_TwoSided', extras: { webship_glass: { ...MARK } } }] };
  const n = injectGlass(json, { water__Plane_002: WATER, glass_architectural__Cube_024: FAKE, water_copy: WATER });
  assert.equal(n, 2);
  assert.deepEqual(json.materials[0].extras.webship_glass.cycles, WATER);
  assert.deepEqual(json.materials[1].extras.webship_glass.cycles, FAKE);
  assert.equal(json.materials[2].extras, undefined);
  assert.equal(json.materials[3].extras.webship_glass.cycles, undefined, 'a leaf the sidecar does not name');
  assert.equal(injectGlass({ materials: [] }, null), 0);
});

test('compress: the response survives dedup and the write; two panes differing only in it stay apart', async () => {
  const doc = new Document();
  const mk = marker => doc.createMaterial('MI_g').setAlphaMode('BLEND').setExtras({ webship_glass: marker });
  const a = mk({ ...MARK, cycles: FAKE }), a2 = mk({ ...MARK, cycles: FAKE }), b = mk({ ...MARK, cycles: WATER });
  const buf = doc.createBuffer(), sc = doc.createScene();
  for (const m of [a, a2, b]) {
    const prim = doc.createPrimitive().setMaterial(m).setAttribute('POSITION',
      doc.createAccessor().setBuffer(buf).setType('VEC3').setArray(new Float32Array([0, 0, 0, 1, 0, 0, 0, 0, 1])));
    sc.addChild(doc.createNode().setMesh(doc.createMesh().addPrimitive(prim)));
  }
  await doc.transform(dedup());
  assert.equal(doc.getRoot().listMaterials().length, 2);
  const { json } = await new NodeIO().registerExtensions(ALL_EXTENSIONS).writeJSON(doc);
  assert.deepEqual(json.materials.map(m => m.extras.webship_glass.cycles.model).sort(), ['fresnel', 'mix']);
});

test('surface: a world area per Cycles-glass source, summed over its meshes and instances', () => {
  // a 2 x 1 quad (two triangles) scaled x3 on x: 6 m2
  const quad = [0, 0, 0, 2, 0, 0, 2, 1, 0, 0, 1, 0], idx = [0, 1, 2, 0, 2, 3];
  near(surfaceM2(quad, idx, new THREE.Matrix4().makeScale(3, 1, 1).elements), 6);
  near(surfaceM2(quad, idx, new THREE.Matrix4().elements, 4), 8, 1e-9);
  const g = new THREE.PlaneGeometry(2, 2), pane = loaded('MI_pane', { ...MARK, cycles: FAKE }), other = loaded('MI_plain', MARK);
  const a = new THREE.Mesh(g, pane), b = new THREE.Mesh(g, pane), c = new THREE.Mesh(g, other);
  b.scale.set(2, 2, 1);
  const n = markGlassAreas([{ mesh: a, src: pane }, { mesh: b, src: pane }, { mesh: c, src: other }]);
  assert.equal(n, 1); near(pane.userData.wsGlassM2, 4 + 16, 1e-6); assert.equal(other.userData.wsGlassM2, undefined);
  assert.ok(GLASS_LINEAR_MIN_M2 > 0.05 && GLASS_LINEAR_MIN_M2 < 4);
  assert.equal(GLASS_OPTS.minM2, GLASS_LINEAR_MIN_M2, '?glassm2= starts from the constant');
});
