// node --test tests/ : lighting layers (Phase 2, D7). extract_layer.mjs's mapping on a synthetic layer export (two
// nodes in one atlas, glb builder as lightmap_audit.test.mjs), and the viewer's pure part (light_layers_plan.js): the
// ?lights= weights, the K-slot plan with its merged slot, per-node slot choice, the sampler room, the instance rows.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { Document, NodeIO } from '@gltf-transform/core';
import { ALL_EXTENSIONS } from '@gltf-transform/extensions';
import sharp from 'sharp';
import { EpicLightmapTextures, EpicLightmap, EPIC_LIGHTMAP_TEXTURES } from '../epic_lightmaps.mjs';
import { extractLayer, layerMapping, glbJson, nodeKeys, peakOf, finishIndex } from '../extract_layer.mjs';
import { parseLightsParam, parseWeight, planSlots, slotWeight, nodeSlots, layerRoom, materialSamplers, instanceRows,
  nodeKeys as viewerKeys, shadowReserve, BLACK, K_QUEST, K_DESKTOP } from '../viewer/light_layers_plan.js';

const W = 64, H = 64;
// two quads in one atlas: "Lamp" lit by the layer (LogL range up to 2^4), "Wall" black (scale 0, LogL at -16)
const NODES = {
  Wall: { sb: [0.5, 1, 0, 0], s: [0, 0, 0, 0], a: [0, 0, 0, -16] },
  Lamp: { sb: [0.5, 1, 0.5, 0], s: [1, 1, 1, 12], a: [0, 0, 0, -8] },
};

async function buildGlb(file) {
  const px = Buffer.alloc(W * H * 4, 128);
  const png = await sharp(px, { raw: { width: W, height: H, channels: 4 } }).png().toBuffer();
  const doc = new Document();
  const buf = doc.createBuffer();
  doc.createExtension(EpicLightmapTextures);
  const tex = doc.createTexture('HQ_Lightmap0_1').setImage(new Uint8Array(png)).setMimeType('image/png');
  const scene = doc.createScene();
  for (const [name, n] of Object.entries(NODES)) {
    const prim = doc.createPrimitive()
      .setAttribute('POSITION', doc.createAccessor().setType('VEC3').setBuffer(buf).setArray(new Float32Array([0, 0, 0, 1, 0, 0, 1, 1, 0])))
      .setAttribute('TEXCOORD_1', doc.createAccessor().setType('VEC2').setBuffer(buf).setArray(new Float32Array([0, 0, 1, 0, 1, 1])));
    const lm = new EpicLightmap(doc.getGraph(), name).setTexture(tex);
    lm.getTextureInfo().setTexCoord(1);
    lm.set('lightmapScale', n.s).set('lightmapAdd', n.a).set('coordinateScaleBias', n.sb);
    scene.addChild(doc.createNode(name).setMesh(doc.createMesh(name).addPrimitive(prim)).setExtension(EPIC_LIGHTMAP_TEXTURES, lm));
  }
  const io = new NodeIO().registerExtensions([EpicLightmapTextures, ...ALL_EXTENSIONS]);
  fs.writeFileSync(file, await io.writeBinary(doc));
}

test('extract_layer maps each node to its atlas, scale / add / scale-bias, and a peak', async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'wslayer-'));
  try {
    const glb = path.join(dir, 'scene.glb');
    await buildGlb(glb);
    const out = await extractLayer({ glbPath: glb, outRoot: path.join(dir, 'scene_c', 'layers'), id: 'Kitchen', png: true });
    assert.deepEqual(out.textures, ['Kitchen/lm_0.png']);
    assert.ok(fs.statSync(path.join(dir, 'scene_c', 'layers', 'Kitchen', 'lm_0.png')).size > 0);
    assert.deepEqual(Object.keys(out.nodes).sort(), ['Lamp', 'Wall']);
    for (const [k, n] of Object.entries(NODES)) {
      const e = out.nodes[k];
      assert.equal(e.t, 0); assert.equal(e.uv, 1);
      assert.deepEqual(e.s, n.s); assert.deepEqual(e.a, n.a); assert.deepEqual(e.sb, n.sb);
      assert.equal(e.s1, undefined);
    }
    assert.equal(out.nodes.Wall.peak, 0, 'black node');
    assert.ok(out.nodes.Lamp.peak > 10, `lit node peak ${out.nodes.Lamp.peak}`);
    const written = JSON.parse(fs.readFileSync(path.join(dir, 'scene_c', 'layers', 'Kitchen.json'), 'utf8'));
    assert.deepEqual(written, out);
    // the index: groups from light_layers.py + the layers present
    fs.mkdirSync(path.join(dir, 'P', 'WebShip', 'three', 'layers'), { recursive: true });
    fs.cpSync(path.join(dir, 'scene_c'), path.join(dir, 'P', 'WebShip', 'three', 'scene_c'), { recursive: true });
    fs.copyFileSync(path.join(dir, 'scene_c', 'layers', 'Kitchen.json'), path.join(dir, 'P', 'WebShip', 'three', 'scene_c', 'layers', 'base.json'));
    fs.writeFileSync(path.join(dir, 'P', 'WebShip', 'three', 'layers', 'layers.json'), JSON.stringify({
      version: 1, groups: [{ name: 'Kitchen', id: 'Kitchen', lamps: ['Spot_1'], shade_materials: [] }, { name: 'Hall', id: 'Hall', lamps: ['Spot_2'], shade_materials: [] }],
      merged: [], layers: ['base', 'Kitchen', 'Hall'] }));
    const { index, missing } = finishIndex(path.join(dir, 'P'));
    assert.deepEqual(missing, ['Hall']);
    assert.equal(index.base, 'layers/base.json');
    assert.deepEqual(index.groups.map(g => g.layer), ['layers/Kitchen.json', null]);
  } finally { fs.rmSync(dir, { recursive: true, force: true }); }
});

test('node keys: name, #k for repeats; the same rule in the viewer; lightmap extras', () => {
  const json = { nodes: [{ name: 'Chair' }, { name: 'Chair' }, {}, { name: 'Chair' }] };
  assert.deepEqual(nodeKeys(json.nodes), ['Chair', 'Chair#1', 'node2', 'Chair#2']);
  assert.deepEqual(viewerKeys(json.nodes.map(n => n.name)), ['Chair', 'Chair#1', 'node2', 'Chair#2']);
  const m = layerMapping({ nodes: [{ name: 'A', extensions: { EPIC_lightmap_textures: { lightmap: 0 } } }, { name: 'B' }],
    textures: [{ source: 3 }],
    extensions: { EPIC_lightmap_textures: { lightmaps: [{ texture: { index: 0, texCoord: 1 }, lightmapScale: [1, 1, 1, 1],
      lightmapAdd: [0, 0, 0, 0], coordinateScaleBias: [1, 1, 0, 0], lightmapScale1: [2, 2, 2], lightmapAdd1: [-1, -1, -1] }] } } });
  assert.deepEqual(m.images, [3]);
  assert.deepEqual(Object.keys(m.nodes), ['A']);
  assert.deepEqual(m.nodes.A.s1, [2, 2, 2]);
  assert.equal(peakOf([0, 0, 0, 0], [0, 0, 0, -16]), 0);
});

test('?lights= weights: names / ids, all, percent, clamped; bare 0 ignored', () => {
  const groups = [{ name: 'Kitchen', id: 'Kitchen' }, { name: 'Living room', id: 'Living_room' }, { name: 'Hall', id: 'Hall' }];
  assert.deepEqual(parseLightsParam(null, groups), [1, 1, 1]);
  assert.deepEqual(parseLightsParam('0', groups), [1, 1, 1]);
  assert.deepEqual(parseLightsParam('kitchen:0,Living_room:0.5', groups), [0, 0.5, 1]);
  assert.deepEqual(parseLightsParam('all:0,hall:50%', groups), [0, 0, 0.5]);
  assert.deepEqual(parseLightsParam('Living room:7,Nope:0,Hall:x', groups), [1, 1, 1]);
  assert.equal(parseWeight('-2'), 0);
  assert.equal(parseWeight(''), null);
});

const idx = n => ({ groups: Array.from({ length: n }, (_, i) => ({ name: `G${i}`, id: `G${i}`, layer: `layers/G${i}.json` })), merged: [] });

test('K-slot plan: one slot per group up to K, then a merged last slot', () => {
  const four = planSlots(idx(4), K_QUEST);
  assert.equal(four.slots.length, 4); assert.equal(four.warning, null);
  const six = idx(6);
  six.merged = [{ id: '_merged_4', k: 4, groups: ['G3', 'G4', 'G5'], layer: 'layers/_merged_4.json' }];
  const q = planSlots(six, K_QUEST);
  assert.equal(q.slots.length, 4);
  assert.deepEqual(q.slots.map(s => s.groups), [[0], [1], [2], [3, 4, 5]]);
  assert.equal(q.slots[3].layer, 'layers/_merged_4.json');
  assert.match(q.warning, /3 groups switch together/);
  assert.equal(planSlots(six, K_DESKTOP).slots.length, 6, 'desktop: every group its own slot');
  // no merged bake: the extra groups are not switchable (they stay off, as in the base)
  const bare = planSlots(idx(6), K_QUEST);
  assert.deepEqual(bare.dropped, [4, 5]); assert.match(bare.warning, /no merged bake/);
  // a group whose layer wasn't baked is no slot
  const gap = idx(3); gap.groups[1].layer = null;
  assert.deepEqual(planSlots(gap, K_QUEST).slots.map(s => s.groups), [[0], [2]]);
  // the merged slot's weight = its groups' mean
  assert.equal(slotWeight(q.slots[3], [1, 1, 1, 0, 1, 0.5]), 0.5);
});

test('per node: only the layers that light it, brightest first, within the room', () => {
  assert.deepEqual(nodeSlots([0, 5, undefined, 2, 9], 8), { use: [4, 1, 3], dropped: 0 });
  assert.deepEqual(nodeSlots([0, 5, undefined, 2, 9], 2), { use: [4, 1], dropped: 1 });
  // texture units: 16 - maps - base lightmap - probe cube (- data texture) - reserve
  const m = { map: {}, normalMap: {}, roughnessMap: {}, metalnessMap: {} };
  assert.equal(materialSamplers(m), 4);
  assert.equal(layerRoom(m, { opts: { maxTextures: 16, reserve: 0 } }), 10);
  assert.equal(layerRoom(m, { instanced: true, opts: { maxTextures: 16, reserve: 2 } }), 7);
  assert.equal(shadowReserve({ lights: [{ type: 'spot', mobility: 'stationary', cast_shadows: true },
    { type: 'point', mobility: 'static', cast_shadows: true }, { type: 'sky', mobility: 'stationary', cast_shadows: true }] }), 1);
});

test('instance rows: 3 texels per layer, base first, black where a copy is missing, one atlas or -1', () => {
  const base = { 'Chair': { t: 0, sb: [1, 2, 3, 4], s: [5, 6, 7, 8], a: [9, 10, 11, 12] }, 'Chair#1': { t: 0, sb: [0, 0, 0, 0], s: [1, 1, 1, 1], a: [2, 2, 2, 2] } };
  const lamp = { 'Chair': { t: 1, sb: [7, 7, 7, 7], s: [1, 1, 1, 1], a: [0, 0, 0, 0] } };
  const split = { 'Chair': { t: 0, sb: [0, 0, 0, 0], s: [0, 0, 0, 0], a: [0, 0, 0, 0] }, 'Chair#1': { t: 2, sb: [0, 0, 0, 0], s: [0, 0, 0, 0], a: [0, 0, 0, 0] } };
  const r = instanceRows(['Chair', 'Chair#1'], [base, lamp, split]);
  assert.equal(r.width, 9); assert.equal(r.height, 2);
  assert.deepEqual(r.textures, [0, 1, -1]);
  const texel = (row, col) => [...r.data.slice((row * r.width + col) * 4, (row * r.width + col) * 4 + 4)];
  assert.deepEqual(texel(0, 0), [1, 2, 3, 4]); assert.deepEqual(texel(0, 2), [9, 10, 11, 12]);
  assert.deepEqual(texel(0, 3), [7, 7, 7, 7]);
  assert.deepEqual(texel(1, 5), BLACK.a, 'Chair#1 is not in the lamp layer: black');
});

test('lightmap.js: the layered GLSL patch (uniform and instanced copies) declares and sums every bound layer', async () => {
  const THREE = await import('three');
  const { makeMaterial } = await import('../viewer/lightmap.js');
  const compile = m => {
    const sh = { uniforms: {}, vertexShader: THREE.ShaderLib.physical.vertexShader, fragmentShader: THREE.ShaderLib.physical.fragmentShader };
    m.onBeforeCompile(sh); return sh;
  };
  const w = [{ value: 1 }, { value: 0.5 }];
  const slot = i => ({ tex: new THREE.Texture(), sb: [1, 1, 0, 0], s: [1, 1, 1, 1], a: [0, 0, 0, 0], w: w[i] });
  const lm = { texture: { index: -1, texCoord: 1 }, coordinateScaleBias: [1, 1, 0, 0], lightmapScale: [1, 1, 1, 1], lightmapAdd: [0, 0, 0, 0],
               wsLayers: { slots: [slot(0), slot(1)] } };
  const s = compile(makeMaterial(new THREE.MeshStandardMaterial(), new THREE.Texture(), lm, 'L/a', null));
  for (const i of [0, 1]) {
    assert.match(s.fragmentShader, new RegExp(`uniform sampler2D wsLayerMap${i};`));
    assert.match(s.fragmentShader, new RegExp(`lightMapIrradiance \\+= wsLayerW${i} \\*`));
    assert.equal(s.uniforms[`wsLayerW${i}`], w[i], 'the shared switch object');
  }
  // the layers are added after the base decode and before three adds the lightmap to the irradiance
  const f = s.fragmentShader;
  assert.ok(f.indexOf('vec3 lightMapIrradiance =') < f.indexOf('wsLayerW0 *') && f.indexOf('wsLayerW1 *') < f.indexOf('irradiance += lightMapIrradiance'));
  assert.match(f, /uniform vec4 uLmScaleBias;/);
  // instanced copies: every entry from the data texture, the instance index from the vertex shader
  const data = new THREE.DataTexture(new Float32Array(9 * 4 * 2), 9, 2, THREE.RGBAFormat, THREE.FloatType);
  const ilm = { ...lm, instanced: true, wsLayers: { slots: [{ tex: new THREE.Texture(), w: w[0] }, { tex: new THREE.Texture(), w: w[1] }], data } };
  const si = compile(makeMaterial(new THREE.MeshStandardMaterial(), new THREE.Texture(), ilm, 'L/i', null));
  assert.match(si.vertexShader, /vWsInst = float\( gl_InstanceID \);/);
  assert.match(si.fragmentShader, /vec4 uLmScaleBias = texelFetch\( wsLayerData, ivec2\( 0, wsInst \), 0 \);/);
  assert.match(si.fragmentShader, /texelFetch\( wsLayerData, ivec2\( 8, wsInst \), 0 \)/);
  assert.doesNotMatch(si.fragmentShader, /uniform vec4 uLmScaleBias;|attribute vec4 wsLmSB/);
  assert.equal(si.uniforms.wsLayerData.value, data);
  // no room: a material with every map bound gets fewer layers (16 units)
  const full = new THREE.MeshPhysicalMaterial();
  for (const k of ['map', 'normalMap', 'roughnessMap', 'metalnessMap', 'aoMap', 'emissiveMap', 'alphaMap', 'bumpMap',
    'displacementMap', 'clearcoatMap', 'clearcoatNormalMap', 'clearcoatRoughnessMap', 'sheenColorMap']) full[k] = new THREE.Texture();
  const sf = compile(makeMaterial(full, new THREE.Texture(), lm, 'L/full', null));
  assert.match(sf.fragmentShader, /wsLayerMap0;/); assert.doesNotMatch(sf.fragmentShader, /wsLayerMap1;/);
});

test('lightmap_node.js: the layered decode builds (uniform and instanced copies), the switch has its TSL twin', async () => {
  const THREE = await import('three');
  const { makeNodeMaterial } = await import('../viewer/lightmap_node.js');
  const w = { value: 0.25 };
  const lm = { texture: { index: -1, texCoord: 1 }, coordinateScaleBias: [1, 1, 0, 0], lightmapScale: [1, 1, 1, 1], lightmapAdd: [0, 0, 0, 0],
               wsLayers: { slots: [{ tex: new THREE.Texture(), sb: [1, 1, 0, 0], s: [1, 1, 1, 1], a: [0, 0, 0, 0], w }] } };
  const m = makeNodeMaterial(new THREE.MeshStandardMaterial(), new THREE.Texture(), lm, 'N/a', null);
  assert.equal(m.lmLayers.length, 1);
  assert.ok(w.node && w.node.value === 0.25, 'shared TSL uniform');
  assert.ok(m.setupLightMap({}));
  const data = new THREE.DataTexture(new Float32Array(6 * 4), 6, 1, THREE.RGBAFormat, THREE.FloatType);
  const mi = makeNodeMaterial(new THREE.MeshStandardMaterial(), new THREE.Texture(),
    { ...lm, instanced: true, wsLayers: { slots: [{ tex: new THREE.Texture(), w }], data } }, 'N/i', null);
  assert.ok(mi.setupLightMap({}));
  assert.ok(!mi.lmScaleBias.isAttributeNode, 'instanced layered copies read the base from the data texture');
});

test('review fixes: shadow reserve counts the baked sun, transmission takes a unit, unkeyed scenes get no switches', async () => {
  const data = { lights: [{ type: 'directional', mobility: 'static', intensity: 3, cast_shadows: true },
    { type: 'spot', mobility: 'stationary', cast_shadows: true }] };
  assert.equal(shadowReserve(data), 2);
  assert.equal(shadowReserve(data, { bakedSun: false }), 1);
  assert.equal(materialSamplers({ map: {}, transmission: 0.5 }), 2);
  // a scene_c compressed before the layers: no extras.wsKey anywhere -> null (no order-based guessing)
  const { loadLightLayers } = await import('../viewer/light_layers.js');
  const files = { 'layers.json': { base: 'layers/base.json', groups: [{ name: 'A', id: 'A', layer: 'layers/A.json' }], merged: [] },
                  'layers/base.json': { textures: [], nodes: {} }, 'layers/A.json': { textures: [], nodes: {} } };
  const saved = globalThis.fetch;
  globalThis.fetch = async u => { const f = files[u.replace(/^x\//, '')]; return { ok: !!f, status: f ? 200 : 404, json: async () => f }; };
  const warn = console.warn; let said = '';
  console.warn = m => { said += m; };
  try {
    const gltf = { parser: { json: { nodes: [{ name: 'StaticMeshComponent0' }, { name: 'StaticMeshComponent0' }] }, associations: new Map() } };
    assert.equal(await loadLightLayers({ url: 'x/', gltf, entries: [], make: () => null }), null);
    assert.match(said, /recompress with compress\.mjs/);
  } finally { globalThis.fetch = saved; console.warn = warn; }
});
