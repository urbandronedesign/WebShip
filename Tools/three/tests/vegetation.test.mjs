// node --test tests/ : the vegetation irradiance volume (viewer/vegetation.js, Docs/PLAN_BLENDER_BAKE.md X2; Blender side
// webship_export/veg_place.py + veg_volume.py): the material stem rule both sides share, the probe decode against
// veg_place.py's encode (numbers worked out here), the cascades' uniforms, the options, loading a synthetic volume,
// lightmap.js's plant path (no lightmap, no fill, the volume chunk, no directional lights, a2c), the vertex occlusion
// attribute's rename, and veg_vertex.mjs's GLB injection (stride 4, idempotent, refuses another scene).
import test from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from 'three';
import { VEG, materialStem, stemRow, decodeProbe, cascadeUniforms, vegOptions, loadVegetation, isVegMaterial, vegTranslucency,
  prepareVegetation, vegHasAttr, VEG_GLSL, VEG_FRAG_DECL } from '../viewer/vegetation.js';
import { makeMaterial } from '../viewer/lightmap.js';
import { A2C } from '../viewer/foliage.js';
import { inject, strided, ATTR } from '../veg_vertex.mjs';

const near = (a, b, e = 1e-6) => Math.abs(a - b) < e;
const compile = m => { const s = { uniforms: {}, vertexShader: THREE.ShaderLib.physical.vertexShader, fragmentShader: THREE.ShaderLib.physical.fragmentShader }; m.onBeforeCompile(s); return s; };

test('materialStem: Unreal\'s instance name back to the Blender material (veg_place.py stem_of_gltf_material)', () => {
  assert.equal(materialStem('MI_shrub_02_0_TwoSided'), 'shrub_02');
  assert.equal(materialStem('MI_grass_bermuda_01__Plane_027_0_TwoSided'), 'grass_bermuda_01');
  assert.equal(materialStem('MI_jacaranda_tree_trunk__jakaranda_01_remesh_003_v1_0_TwoSided'), 'jacaranda_tree_trunk');
  assert.equal(materialStem('MI_island_tree_02_leaves_v2_0_TwoSided'), 'island_tree_02_leaves_v2');
  assert.equal(materialStem('MI_fern_02_0'), 'fern_02');
  assert.equal(materialStem(''), '');
});

test('stemRow: the stem, else without the material bake\'s variant suffix (_v<n>, _i<n>)', () => {
  const stems = new Map([['island_tree_02_leaves', { translucency: 1 }], ['shrub_02', { translucency: 0.3 }]]);
  assert.equal(stemRow('MI_island_tree_02_leaves_v3_0_TwoSided', stems).translucency, 1);
  assert.equal(stemRow('MI_shrub_02_i2_v1_0_TwoSided', stems).translucency, 0.3);
  assert.equal(stemRow('MI_shrub_02_0_TwoSided', stems).translucency, 0.3);
  assert.equal(stemRow('MI_marble_v1_0_TwoSided', stems), null);
});

test('decodeProbe: sqrt-encoded colour x scale, d in [-1, 1], V; the values veg_place.encode_probe gives', () => {
  // encode_probe([0.25, 0.5, 1.0], [0.5, -0.5, 0], 0.6, scale 1): sqrt -> 0.5, 0.7071, 1 -> 128, 180, 255; V 153
  const p = decodeProbe([128, 180, 255, 153], [191, 64, 128, 255], 1);
  assert.ok(near(p.rgb[0], 0.2520, 1e-3) && near(p.rgb[1], 0.4983, 1e-3) && near(p.rgb[2], 1, 1e-9));
  assert.ok(near(p.d[0], 0.498, 1e-3) && near(p.d[1], -0.498, 1e-3) && near(p.d[2], 0.0039, 1e-3));
  assert.ok(near(p.v, 0.6));
  assert.equal(decodeProbe([255, 255, 255, 0], [128, 128, 128, 255], 3).rgb[0], 3);
});

test('cascadeUniforms: fine first, coarse last; one cascade serves as both', () => {
  const a = { origin: [0, 0, 0], cell: [0.5, 0.5, 0.5], dims: [4, 3, 5], slice: 0 }, b = { origin: [-1, 0, -1], cell: [1, 1, 1], dims: [3, 2, 3], slice: 6 };
  const two = cascadeUniforms({ cascades: [a, b] });
  assert.equal(two.c0, a); assert.equal(two.c1, b); assert.deepEqual(two.slices, [0, 6]); assert.equal(two.fine, true);
  const one = cascadeUniforms({ cascades: [b] });
  assert.equal(one.c0, b); assert.equal(one.c1, b); assert.equal(one.fine, false);
  assert.equal(cascadeUniforms({ cascades: [] }), null);
});

test('vegOptions: ?veg=0 off, ?vegao=k[,n] (default 0.8) / ?vegtrans (default 1) scale, never negative', () => {
  assert.deepEqual(vegOptions(null, null, null), { on: true, aoK: 0.8, aoNorm: 0, transK: 1 });
  assert.equal(vegOptions(null, '0.7,n', null).aoNorm, 1);
  assert.equal(vegOptions(null, '0.7,n', null).aoK, 0.7);
  assert.equal(vegOptions('0', null, null).on, false);
  assert.equal(vegOptions(null, '0.5', '2').aoK, 0.5);
  assert.equal(vegOptions(null, '0.5', '2').transK, 2);
  assert.equal(vegOptions(null, '-1', 'x').aoK, 0);
});

// a 2-cascade synthetic volume: W x H x D = 4 x 5 x (2*3 + 2*2)
const VOL = { version: 1, volume: { file: 'vegetation/volume.bin', format: 'rgba8', size: [4, 5, 10], scale: 2,
  cascades: [{ origin: [0, 0, 0], cell: [0.5, 0.5, 0.5], dims: [4, 3, 5], slice: 0 }, { origin: [-1, 0, -1], cell: [1, 1, 1], dims: [3, 2, 3], slice: 6 }] },
  sun: { to_sun: [0, 2, 0], rgb: [1, 0.9, 0.8] }, materials: { shrub_02: { translucency: 0.3 }, grass_bermuda_01: { translucency: 0.5 } },
  vertex: { attribute: '_WS_VEGAO' }, stats: { probes: 78 } };

async function loadSynthetic(data = VOL, bytes = 4 * 5 * 10 * 4) {
  return loadVegetation('scene/', { fetchJson: async () => data, fetchBin: async () => new ArrayBuffer(bytes) });
}

test('loadVegetation: the 3D texture and the shared uniforms; a short volume.bin is refused', async () => {
  assert.equal(await loadSynthetic(VOL, 100), null);
  VEG.on = false;
  const d = await loadSynthetic();
  assert.ok(d && VEG.on);
  assert.equal(VEG.attr, '_WS_VEGAO');
  const leaf = new THREE.MeshStandardMaterial({ name: 'MI_shrub_02_0_TwoSided' });
  assert.ok(isVegMaterial(leaf));
  assert.ok(near(vegTranslucency(leaf), 0.3));
  assert.ok(!isVegMaterial(new THREE.MeshStandardMaterial({ name: 'MI_marble_0_TwoSided' })));
  assert.equal(vegTranslucency(new THREE.MeshStandardMaterial({ name: 'MI_marble_0_TwoSided' })), 0);
});

test('prepareVegetation: _ws_vegao (GLTFLoader lower-cases it) becomes wsVegAo on plant geometries only', async () => {
  await loadSynthetic();
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute([0, 0, 0, 1, 0, 0, 0, 1, 0], 3));
  g.setAttribute('_ws_vegao', new THREE.Uint8BufferAttribute([255, 128, 200, 10, 0, 0], 2, true));
  const plant = new THREE.Mesh(g, new THREE.MeshStandardMaterial({ name: 'MI_grass_bermuda_01__Plane_027_0_TwoSided' }));
  const g2 = g.clone();
  const rock = new THREE.Mesh(g2, new THREE.MeshStandardMaterial({ name: 'MI_marble_0_TwoSided' }));
  const root = new THREE.Group(); root.add(plant, rock);
  assert.deepEqual(prepareVegetation(root), { meshes: 1, withAo: 1 });
  assert.ok(vegHasAttr(plant.geometry) && !plant.geometry.getAttribute('_ws_vegao'));
  assert.ok(!vegHasAttr(rock.geometry), 'not a plant: left alone');
});

test('lightmap.js: a plant material reads the volume: no lightmap, no fill, no directional lights, its translucency', async () => {
  await loadSynthetic();
  const src = new THREE.MeshStandardMaterial({ name: 'MI_shrub_02_0_TwoSided', alphaTest: 0.33, side: THREE.DoubleSide });
  const lm = { coordinateScaleBias: [1, 1, 0, 0], lightmapScale: [1, 1, 1, 1], lightmapAdd: [0, 0, 0, 0] };
  const tex = new THREE.Texture();
  A2C.on = true;
  const m = makeMaterial(src, tex, lm, 'vegtest', null);
  A2C.on = false;
  assert.ok('WS_VEG' in m.defines && 'WS_NO_DIRECT' in m.defines && !('WS_VEG_AO' in m.defines));
  assert.equal(m.lightMap, null, 'the vegetation constant lightmap is not read');
  assert.ok(!m.userData.wsMake, 'probes.js leaves it alone');
  assert.ok(m.customProgramCacheKey().endsWith('-veg') && m.customProgramCacheKey().includes('-a2c'));
  const sh = compile(m);
  assert.ok(sh.fragmentShader.includes('wsVegFetch( vWsPos, vA, vB )') && sh.fragmentShader.includes('uniform highp sampler3D uVegTex'));
  assert.ok(!sh.fragmentShader.includes('#include <lights_fragment_maps>'));
  assert.ok(near(sh.uniforms.uVegT.value, 0.3));
  assert.ok(sh.uniforms.uVegTex.value && sh.uniforms.uVegTex.value.isData3DTexture);
  // with the vertex attribute on its geometry: the occlusion varying, another program
  const g = new THREE.BufferGeometry(); g.setAttribute('wsVegAo', new THREE.Uint8BufferAttribute([255, 0], 2, true));
  const m2 = makeMaterial(src, tex, lm, 'vegtest', null, null, new THREE.Mesh(g, src));
  assert.ok('WS_VEG_AO' in m2.defines && m2.customProgramCacheKey().endsWith('-vegao'));
  const sh2 = compile(m2);
  assert.ok(sh2.vertexShader.includes('attribute vec2 wsVegAo;') && sh2.vertexShader.includes('vWsVegAo = wsVegAo;'));
  // ?vegao=0: the attribute is ignored
  VEG.aoK = 0;
  const m3 = makeMaterial(src, tex, lm, 'vegtest3', null, null, new THREE.Mesh(g, src));
  assert.ok(!('WS_VEG_AO' in m3.defines));
  VEG.aoK = 1;
  // not a plant: its lightmap as before
  const marble = makeMaterial(new THREE.MeshStandardMaterial({ name: 'MI_marble_0_TwoSided' }), tex, lm, 'vegtest', null);
  assert.ok(!('WS_VEG' in marble.defines) && marble.lightMap === tex);
  // ?veg=0
  VEG.on = false;
  const off = makeMaterial(new THREE.MeshStandardMaterial({ name: 'MI_shrub_02_0_TwoSided' }), tex, lm, 'vegtest-off', null);
  assert.ok(!('WS_VEG' in (off.defines || {})) && off.lightMap === tex);
  VEG.on = true;
});

test('VEG_GLSL: the sun term analytic in direction, the back of the leaf through uVegT, x PI (three\'s irradiance)', () => {
  assert.ok(VEG_GLSL.includes('irradiance += PI * ( vFront + uVegT * uVegK.y * vBack )'));
  assert.ok(VEG_GLSL.includes('max( vNs, 0.0 )') && VEG_GLSL.includes('max( - vNs, 0.0 )'));
  assert.ok(VEG_FRAG_DECL.includes('textureLod'), 'no implicit derivatives in the cascade branches');
});

// veg_vertex.mjs on a tiny GLB layout: one mesh, two primitives
function tinyGlb() {
  const json = { asset: { version: '2.0' }, buffers: [{ byteLength: 40 }], bufferViews: [{ buffer: 0, byteOffset: 0, byteLength: 36 }],
    accessors: [{ bufferView: 0, componentType: 5126, count: 3, type: 'VEC3' }, { bufferView: 0, componentType: 5126, count: 2, type: 'VEC3' }],
    meshes: [{ primitives: [{ attributes: { POSITION: 0 } }, { attributes: { POSITION: 1 } }] }] };
  return { json, bin: Buffer.alloc(40, 7) };
}

test('veg_vertex.mjs: stride-4 bytes per vertex (front, back, 0, 0); appended once, replaced on a second run', () => {
  assert.deepEqual([...strided(Buffer.from([1, 2, 3, 4]), 2)], [1, 2, 0, 0, 3, 4, 0, 0]);
  const { json, bin } = tinyGlb();
  const rows = [{ mesh: 0, primitive: 0, count: 3, offset: 0 }, { mesh: 0, primitive: 1, count: 2, offset: 6 }];
  const data = Buffer.from([10, 11, 12, 13, 14, 15, 20, 21, 22, 23]);
  const r = inject(json, bin, rows, data);
  assert.equal(r.added, 2); assert.equal(r.replaced, 0);
  const acc = json.accessors[json.meshes[0].primitives[0].attributes[ATTR]];
  assert.equal(acc.componentType, 5121); assert.equal(acc.normalized, true); assert.equal(acc.type, 'VEC2'); assert.equal(acc.count, 3);
  const bv = json.bufferViews[acc.bufferView];
  assert.equal(bv.byteStride, 4); assert.equal(bv.byteOffset % 16, 0);
  assert.deepEqual([...r.bin.subarray(bv.byteOffset, bv.byteOffset + 12)], [10, 11, 0, 0, 12, 13, 0, 0, 14, 15, 0, 0]);
  assert.equal(json.buffers[0].byteLength, r.bin.length);
  const n = json.accessors.length;
  const r2 = inject(json, r.bin, rows, data);
  assert.equal(r2.added, 0); assert.equal(r2.replaced, 2); assert.equal(json.accessors.length, n, 'no new accessor');
  assert.throws(() => inject(tinyGlb().json, tinyGlb().bin, [{ mesh: 0, primitive: 0, count: 4, offset: 0 }], data), /vertices/);
});
