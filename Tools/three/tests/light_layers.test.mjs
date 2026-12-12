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
  nodeKeys as viewerKeys, shadowReserve, BLACK, K_QUEST, K_DESKTOP, scenarioList, parseSceneParam, scenarioUrls,
  scenarioLights, baseValues, replaceBaseRows, lightsOn, exposureFactor, lruTouch, scenarioStart, hasStaticSun,
  refreshProbes } from '../viewer/light_layers_plan.js';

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

// ---- lighting scenarios (Phase 2, D2): another base per lighting preset, swapped under the same lamp layers

test('extract_layer copies a scenario bake\'s lights.json + sky.hdr; --finish lists the scenarios', async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'wsscen-'));
  try {
    const three = path.join(dir, 'P', 'WebShip', 'three'), root = path.join(three, 'scene_c', 'layers');
    for (const id of ['base', 'Kitchen', 'scenario_night', 'scenario_golden_hour']) {
      fs.mkdirSync(path.join(three, 'layers', id), { recursive: true });
      await buildGlb(path.join(three, 'layers', id, 'scene.glb'));
    }
    // the night bake exported its lights + sky (tm-step.ps1: ws_lights.py with WEBSHIP_THREE_OUT); golden hour's sky
    // is missing (no dome): lights only
    fs.writeFileSync(path.join(three, 'layers', 'scenario_night', 'lights.json'), JSON.stringify({ lights: [], sky: { hdri: 'sky.hdr' } }));
    fs.writeFileSync(path.join(three, 'layers', 'scenario_night', 'sky.hdr'), 'HDR');
    fs.writeFileSync(path.join(three, 'layers', 'scenario_golden_hour', 'lights.json'), JSON.stringify({ lights: [] }));
    for (const id of ['base', 'Kitchen', 'scenario_night', 'scenario_golden_hour']) {
      await extractLayer({ glbPath: path.join(three, 'layers', id, 'scene.glb'), outRoot: root, id, png: true });
    }
    assert.equal(fs.readFileSync(path.join(root, 'scenario_night', 'sky.hdr'), 'utf8'), 'HDR');
    assert.ok(fs.existsSync(path.join(root, 'scenario_night', 'lights.json')));
    assert.ok(!fs.existsSync(path.join(root, 'Kitchen', 'lights.json')), 'a lamp layer brings no lights');
    fs.writeFileSync(path.join(three, 'layers', 'layers.json'), JSON.stringify({
      version: 1, groups: [{ name: 'Kitchen', id: 'Kitchen', lamps: ['Spot_1'], shade_materials: [] }], merged: [],
      layers: ['base', 'Kitchen'], base_label: 'Day, partly cloudy', base_exposure: 1.5,
      scenarios: [{ id: 'golden_hour', label: 'Golden hour', layer_id: 'scenario_golden_hour', exposure: 1.5 },
                  { id: 'night', label: 'Night', layer_id: 'scenario_night', exposure: 3 },
                  { id: 'overcast', label: 'Overcast', layer_id: 'scenario_overcast' }] }));
    const { index, missing } = finishIndex(path.join(dir, 'P'));
    assert.deepEqual(missing, ['scenario_overcast']);
    assert.equal(index.base_label, 'Day, partly cloudy');
    assert.equal(index.base_exposure, 1.5);
    assert.deepEqual(index.scenarios, [
      { id: 'golden_hour', label: 'Golden hour', layer: 'layers/scenario_golden_hour.json', lights: 'layers/scenario_golden_hour/lights.json', sky: null, exposure: 1.5 },
      { id: 'night', label: 'Night', layer: 'layers/scenario_night.json', lights: 'layers/scenario_night/lights.json', sky: 'layers/scenario_night/sky.hdr', exposure: 3 }]);
    const written = JSON.parse(fs.readFileSync(path.join(three, 'scene_c', 'layers.json'), 'utf8'));
    assert.deepEqual(written.scenarios, index.scenarios);
    assert.equal(written.layers, undefined);
  } finally { fs.rmSync(dir, { recursive: true, force: true }); }
});

const SC_INDEX = { base: 'layers/base.json', base_label: 'Day, partly cloudy', groups: [], scenarios: [
  { id: 'golden_hour', label: 'Golden hour', layer: 'layers/scenario_golden_hour.json', lights: 'layers/scenario_golden_hour/lights.json', sky: null },
  { id: 'night', label: 'Night', layer: 'layers/scenario_night.json', lights: null, sky: null },
  { id: 'broken', label: 'Broken', layer: null }] };

test('scenarios: the list (real bake first), ?scene= parsing', () => {
  const list = scenarioList(SC_INDEX);
  assert.deepEqual(list.map(s => [s.id, s.label, s.layer]), [[null, 'Day, partly cloudy', 'layers/base.json'],
    ['golden_hour', 'Golden hour', 'layers/scenario_golden_hour.json'], ['night', 'Night', 'layers/scenario_night.json']]);
  assert.equal(scenarioList({ base: 'layers/base.json' })[0].label, 'Day');
  assert.equal(scenarioList({ base: 'b' }).length, 1, 'no scenarios: the real bake only');
  assert.deepEqual(parseSceneParam('night', SC_INDEX), { id: 'night' });
  assert.deepEqual(parseSceneParam('Golden-Hour', SC_INDEX), { id: 'golden_hour' });
  assert.deepEqual(parseSceneParam('golden hour', SC_INDEX), { id: 'golden_hour' });
  assert.deepEqual(parseSceneParam('base', SC_INDEX), { id: null });
  assert.deepEqual(parseSceneParam('Day, partly cloudy', SC_INDEX), { id: null });
  assert.deepEqual(parseSceneParam('', SC_INDEX), { id: null });
  assert.deepEqual(parseSceneParam(null, SC_INDEX), { id: null });
  assert.deepEqual(parseSceneParam('broken', SC_INDEX), { id: null, unknown: 'broken' }, 'a scenario without its layer');
  assert.deepEqual(parseSceneParam('dusk', SC_INDEX), { id: null, unknown: 'dusk' });
});

test('scenarios: urls, lights merged from the scenario (its sun, its sky), base values', () => {
  const url = 'scene/scene_c/';
  assert.deepEqual(scenarioUrls(url, SC_INDEX.scenarios[0]), { layer: 'scene/scene_c/layers/scenario_golden_hour.json',
    lights: 'scene/scene_c/layers/scenario_golden_hour/lights.json', root: 'scene/scene_c/layers/scenario_golden_hour/' });
  assert.deepEqual(scenarioUrls(url, SC_INDEX.scenarios[1]), { layer: 'scene/scene_c/layers/scenario_night.json', lights: null, root: null });
  const main = { frame: 'f', map: '/Game/M', sky: { hdri: 'sky.hdr', intensity: 1.5 }, lights: [
    { name: 'WS_Sun', type: 'directional', mobility: 'static', intensity: 3.14, direction: [0, -1, 0] },
    { name: 'Spot_1', type: 'spot', mobility: 'stationary', intensity: 800 }] };
  const night = { map: '/Game/M_Layer', sky: { hdri: 'sky.hdr', intensity: 3 }, lights: [
    { name: 'WS_Sun', type: 'directional', mobility: 'static', intensity: 3.14, affects_world: false, direction: [0.3, -0.2, 0] },
    { name: 'Spot_1', type: 'spot', mobility: 'stationary', intensity: 800, affects_world: false }] };
  const m = scenarioLights(main, night);
  assert.equal(m.frame, 'f'); assert.equal(m.map, '/Game/M');
  assert.deepEqual(m.sky, night.sky);
  assert.deepEqual(m.lights.map(l => [l.name, l.intensity]), [['Spot_1', 800], ['WS_Sun', 0]], 'the lamps stay the scene\'s; the sun is off');
  assert.deepEqual(m.lights[1].direction, [0.3, -0.2, 0]);
  assert.equal(main.lights[0].intensity, 3.14, 'the scene\'s own lights are not changed');
  assert.equal(scenarioLights(main, { lights: [] }).sky, null);
  assert.equal(scenarioLights(main, { lights: [{ ...main.lights[0], intensity: 6, affects_world: true }] }).lights[1].intensity, 6);
  const v = baseValues({ t: 0, sb: [1, 1, 0, 0], s: [1, 2, 3, 4], a: [0, 0, 0, -8], s1: [2, 2, 2], a1: [-1, -1, -1] });
  assert.deepEqual([v.sb, v.s, v.a], [[1, 1, 0, 0], [1, 2, 3, 4], [0, 0, 0, -8]]);
  assert.deepEqual(v.s1, [2, 2, 2, 0]); assert.equal(v.a1[3], 0.282095);
  const nd = baseValues({ t: 0, sb: [1, 1, 0, 0], s: [1, 1, 1, 1], a: [0, 0, 0, 0] });
  assert.deepEqual([nd.s1, nd.a1], [[0, 0, 0, 0], [0, 0, 0, 0.6]], 'no coefficient 1: the constant directionality');
  assert.deepEqual(baseValues(undefined).s, BLACK.s, 'a node not in the bake: black');
});

test('scenarios: only the base slot of the instance rows is replaced', () => {
  const keys = ['Chair', 'Chair#1'];
  const day = { Chair: { t: 0, sb: [1, 1, 0, 0], s: [1, 1, 1, 1], a: [0, 0, 0, 0] }, 'Chair#1': { t: 0, sb: [1, 1, 0.5, 0], s: [1, 1, 1, 1], a: [0, 0, 0, 0] } };
  const lamp = { Chair: { t: 2, sb: [9, 9, 9, 9], s: [8, 8, 8, 8], a: [7, 7, 7, 7] } };
  const rows = instanceRows(keys, [day, lamp]);
  const before = Float32Array.from(rows.data);
  const night = { Chair: { t: 3, sb: [2, 2, 2, 2], s: [3, 3, 3, 3], a: [4, 4, 4, 4] }, 'Chair#1': { t: 3, sb: [5, 5, 5, 5], s: [6, 6, 6, 6], a: [7, 7, 7, 7] } };
  assert.equal(replaceBaseRows(rows.data, rows.width, keys, night), 3);
  const texel = (j, c) => Array.from(rows.data.subarray(((j * rows.width) + c) * 4, ((j * rows.width) + c) * 4 + 4));
  assert.deepEqual([texel(0, 0), texel(0, 1), texel(0, 2)], [[2, 2, 2, 2], [3, 3, 3, 3], [4, 4, 4, 4]]);
  assert.deepEqual([texel(1, 0), texel(1, 1), texel(1, 2)], [[5, 5, 5, 5], [6, 6, 6, 6], [7, 7, 7, 7]]);
  for (let j = 0; j < keys.length; j++) for (let c = 3; c < rows.width; c++) {
    const i = ((j * rows.width) + c) * 4;
    assert.deepEqual(Array.from(rows.data.subarray(i, i + 4)), Array.from(before.subarray(i, i + 4)), `lamp slot texel ${j}/${c} untouched`);
  }
  // copies spread over two atlases of the new base: nothing written, -1
  const spread = { Chair: { ...night.Chair, t: 0 }, 'Chair#1': night['Chair#1'] };
  const snap = Float32Array.from(rows.data);
  assert.equal(replaceBaseRows(rows.data, rows.width, keys, spread), -1);
  assert.deepEqual(Array.from(rows.data), Array.from(snap));
  // a copy missing from the new base: black there
  assert.equal(replaceBaseRows(rows.data, rows.width, keys, { Chair: night.Chair }), 3);
  assert.deepEqual(texel(1, 2), BLACK.a);
});

test('scenarios: the base holder is shared by the materials (WebGL uniforms + lightMap, TSL nodes), so a swap needs no remake', async () => {
  const THREE = await import('three');
  const { makeMaterial } = await import('../viewer/lightmap.js');
  const { makeNodeMaterial } = await import('../viewer/lightmap_node.js');
  const v4 = a => ({ value: new THREE.Vector4(...a) });
  const day = new THREE.Texture(), night = new THREE.Texture();
  const base = { tex: { value: day }, sb: v4([1, 1, 0, 0]), s: v4([1, 1, 1, 1]), a: v4([0, 0, 0, 0]), s1: v4([2, 2, 2, 0]), a1: v4([-1, -1, -1, 0.28]) };
  const lm = { texture: { index: -1, texCoord: 1 }, coordinateScaleBias: [1, 1, 0, 0], lightmapScale: [1, 1, 1, 1], lightmapAdd: [0, 0, 0, 0],
               lightmapScale1: [2, 2, 2], lightmapAdd1: [-1, -1, -1],
               wsLayers: { slots: [{ tex: new THREE.Texture(), sb: [1, 1, 0, 0], s: [1, 1, 1, 1], a: [0, 0, 0, 0], w: { value: 1 } }], base } };
  const m1 = makeMaterial(new THREE.MeshStandardMaterial(), day, lm, 'S/a', null);
  const m2 = makeMaterial(new THREE.MeshStandardMaterial(), day, lm, 'S/b', { index: 0, envMap: null, box: new THREE.Box3(), position: new THREE.Vector3() });
  const sh = { uniforms: {}, vertexShader: THREE.ShaderLib.physical.vertexShader, fragmentShader: THREE.ShaderLib.physical.fragmentShader };
  m1.onBeforeCompile(sh);
  assert.equal(sh.uniforms.uLmScale, base.s, 'the holder object itself');
  assert.equal(sh.uniforms.uLmScale1, base.s1);
  base.tex.value = night;
  assert.equal(m1.lightMap, night); assert.equal(m2.lightMap, night, 'every material made from the entry follows');
  const n = makeNodeMaterial(new THREE.MeshStandardMaterial(), day, lm, 'S/n', null);
  assert.equal(n.lmTexNode.value, night);
  assert.deepEqual([...base.texNodes], [n.lmTexNode]);
  n.dispose();
  assert.equal(base.texNodes.size, 0, 'a disposed material leaves the holder');
  assert.equal(n.lmScale.value, base.s.value, 'the TSL uniform reads the shared Vector4');
  assert.ok(n.setupLightMap({}));
});

test('scenarios: exposure 2^(EV to - EV from), lights off in the bake, missing affects_world = on', () => {
  assert.equal(exposureFactor(1.5, 3), 2 ** 1.5);
  assert.equal(exposureFactor(3, 1.5), 2 ** -1.5);
  assert.equal(exposureFactor(1.5, 1.5), 1);
  assert.equal(exposureFactor(null, 3), 1, 'unknown: unchanged');
  assert.equal(exposureFactor(1.5, undefined), 1);
  let e = 0.8;                                        // day -> night -> day returns to the same exposure
  e *= exposureFactor(1.5, 3); e *= exposureFactor(3, 1.5);
  assert.ok(Math.abs(e - 0.8) < 1e-12);
  assert.equal(scenarioList({ base: 'b', base_exposure: 1.5 })[0].exposure, 1.5);
  assert.equal(scenarioList({ base: 'b' })[0].exposure, null);
  const old = { lights: [{ name: 'Sun', type: 'directional', intensity: 3 }, { name: 'Spot', type: 'spot', intensity: 9, affects_world: true }] };
  assert.deepEqual(lightsOn(old), old, 'an export without affects_world: every light on');
  const night = lightsOn({ lights: [{ name: 'Sun', type: 'directional', intensity: 3, affects_world: false },
    { name: 'Lamp_1', type: 'point', intensity: 800, affects_world: false }] });
  assert.equal(night.lights[0].intensity, 0, 'a sun off in the bake: 0');
  assert.equal(night.lights[1].intensity, 800, 'a lamp off in the bake keeps its intensity: the switches multiply it');
  assert.equal(lightsOn(null), null);
  assert.ok(hasStaticSun([{ type: 'directional', mobility: 'static', intensity: 6 }]));
  assert.ok(!hasStaticSun([{ type: 'directional', mobility: 'static', intensity: 6, affects_world: false }]));
  assert.ok(!hasStaticSun([{ type: 'directional', mobility: 'stationary', intensity: 6 }]));
  assert.ok(!hasStaticSun([{ type: 'point', mobility: 'static', intensity: 6 }]) && !hasStaticSun(undefined));
});

test('scenarios: Quest keeps 2 scenario lightmap sets, the least recently used other one goes', () => {
  let r = lruTouch([], 'night', 2);
  assert.deepEqual(r, { lru: ['night'], evict: [] });
  r = lruTouch(r.lru, null, 2);                       // the real bake is never counted
  assert.deepEqual(r, { lru: ['night'], evict: [] });
  r = lruTouch(r.lru, 'golden_hour', 2);
  assert.deepEqual(r, { lru: ['golden_hour', 'night'], evict: [] });
  r = lruTouch(r.lru, 'night', 2);                    // back to night: golden hour is now the older one
  assert.deepEqual(r, { lru: ['night', 'golden_hour'], evict: [] });
  r = lruTouch(r.lru, 'overcast', 2);
  assert.deepEqual(r, { lru: ['overcast', 'night'], evict: ['golden_hour'] });
  assert.deepEqual(lruTouch(['a', 'b', 'c'], 'd', Infinity).evict, [], 'desktop keeps all');
  assert.deepEqual(lruTouch(['a', 'b', 'c'], 'd', 1), { lru: ['d'], evict: ['c', 'b', 'a'] });
});

test('scenarios: load-time ?scene= measures on the real bake, then one switch captures the probes once', async () => {
  // a fake viewer following main.js: load (probes captured unless deferred), measure the exposure, then finish()
  async function load(sceneId) {
    const log = [], v = { exposure: 1, current: null, captured: false, captures: 0 };
    const EV = { null: 1.5, night: 3 };
    const capture = () => { v.captures++; v.captured = true; log.push(`capture:${v.current}`); };
    const start = scenarioStart(sceneId);
    if (!start.deferProbes) capture();                                   // the load's probe block
    v.exposure = 0.8; log.push(`measure:${v.current}`);                  // measureExposure on the start view
    await start.finish({ switchTo: async id => {                         // setScenario -> applyScenarioLights
      const from = v.current; v.current = id; log.push(`switch:${id}`);
      if (!v.captured) capture(); else { v.captures++; log.push(`recapture:${id}`); }
      v.exposure *= exposureFactor(EV[from], EV[id]);
    } });
    return { v, log };
  }
  const night = await load('night');
  assert.deepEqual(night.log, ['measure:null', 'switch:night', 'capture:night'], 'measured on the real bake, probes once');
  assert.equal(night.v.captures, 1);
  assert.ok(Math.abs(night.v.exposure - 0.8 * 2 ** 1.5) < 1e-12);
  const day = await load(null);
  assert.deepEqual(day.log, ['capture:null', 'measure:null'], 'no ?scene=: the load as before, no switch');
  assert.equal(day.v.exposure, 0.8);
});

test('scenarios: the probe refresh clears the old probe light before the capture', async () => {
  const log = [], sh = { v: 1 };                       // a fill mesh's SH, lit by the previous scenario's probes
  await refreshProbes({
    clearIrradiance: () => { sh.v = 0; log.push('clear'); },
    recapture: async () => log.push(`capture sees fill ${sh.v}`),
    probeSH: async () => log.push('sh'),
    reevaluate: () => { sh.v = 0.1; log.push('reevaluate'); },
  });
  assert.deepEqual(log, ['clear', 'capture sees fill 0', 'sh', 'reevaluate']);
  assert.equal(sh.v, 0.1);
});

test('scenarios: lightsOn keeps every lamp switchable (attachLights reads its intensity as the base)', async () => {
  const { loadLightLayers } = await import('../viewer/light_layers.js');
  assert.equal(typeof loadLightLayers, 'function');
  const data = lightsOn({ lights: [{ name: 'Spot_1', type: 'spot', intensity: 500, affects_world: false }] });
  // attachLights records base = the light's intensity as lights.js made it from these data, then light = base * w
  const base = data.lights[0].intensity;
  assert.equal(base * 1, 500, 'switched on, the lamp gives its authored light');
  assert.equal(base * 0, 0);
});

test('bake state per group (lights.json affects_world), ?lights=baked', async () => {
  const { bakeWeights, wantsBaked } = await import('../viewer/light_layers_plan.js');
  const groups = [{ name: 'A', lamps: ['a1', 'a2'] }, { name: 'B', lamps: ['b1'] }, { name: 'C', lamps: ['c1', 'c2'] }, { name: 'D', lamps: ['gone'] }];
  const lights = [{ name: 'a1' }, { name: 'a2', affects_world: true }, { name: 'b1', affects_world: false },
    { name: 'c1', affects_world: false }, { name: 'c2' }];
  assert.deepEqual(bakeWeights(groups, lights), [1, 0, null, null], 'on (no key = on), off, mixed, not in lights.json');
  assert.deepEqual(bakeWeights(groups, null), [null, null, null, null]);
  assert.ok(wantsBaked('baked') && wantsBaked('IES:1, Baked') && !wantsBaked('baked:1') && !wantsBaked(''));
  assert.deepEqual(parseLightsParam('baked,B:0.5', groups, 1, [1, 0, 1, 1]), [1, 0.5, 1, 1], 'the bake first, then the named ones');
});

test('lazy: only layers.json at start; the first switch fetches the layers, remakes the layered materials, applies', async () => {
  const THREE = await import('three');
  const { loadLightLayers } = await import('../viewer/light_layers.js');
  const node = { b: [0.5, 0.5, 0, 0], s: [1, 1, 1, 1], a: [0, 0, 0, 0] };
  const files = { 'layers.json': { base: 'layers/base.json', groups: [{ name: 'Lamps', id: 'Lamps', lamps: ['L1'], layer: 'layers/L.json' }], merged: [] },
    'layers/base.json': { textures: ['b/lm_0.ktx2'], nodes: { K: { t: 0, uv: 1, s: node.s, a: node.a, sb: node.b, peak: 1 } } },
    'layers/L.json': { textures: ['L/lm_0.ktx2'], nodes: { K: { t: 0, uv: 1, s: node.s, a: node.a, sb: node.b, peak: 2 } } } };
  const fetched = [];
  const saved = globalThis.fetch;
  globalThis.fetch = async u => { const k = u.replace(/^x\//, ''); fetched.push(k); const f = files[k]; return { ok: !!f, status: f ? 200 : 404, json: async () => f }; };
  const log = console.log; console.log = () => {};
  try {
    const mesh = new THREE.Mesh(new THREE.BufferGeometry(), new THREE.MeshStandardMaterial());
    const gltf = { parser: { json: { nodes: [{ name: 'K', extras: { wsKey: 'K' } }] }, associations: new Map([[mesh, { nodes: 0 }]]) } };
    const entries = [{ mesh, slot: 0, src: mesh.material, tex: new THREE.Texture(), lm: { texture: { index: 0, texCoord: 1 } }, lmIndex: 0 }];
    const made = [];
    const make = (src, tex, lm, idx, probe) => { made.push({ lm, idx, probe }); return new THREE.MeshStandardMaterial(); };
    const ktx2 = { loadAsync: async () => new THREE.Texture() };
    const probe = { id: 'p' };
    const lampOn = { lights: [{ name: 'L1', type: 'spot' }] }, lampOff = { lights: [{ name: 'L1', type: 'spot', affects_world: false }] };
    const opts = { url: 'x/', gltf, entries, make, ktx2, probeFor: () => () => probe, bakeLights: lampOn };
    const L = await loadLightLayers(opts);
    assert.deepEqual(fetched, ['layers.json'], 'nothing but the index at start');
    assert.equal(made.length, 0); assert.equal(L.loaded(), false);
    assert.match(L.summary, /loaded on the first switch/);
    let told = 0; L.onChange(() => told++);
    L.set(0, 0);
    assert.equal(L.weight(0), 0, 'the panel reads the new state at once');
    assert.ok(told >= 1, 'and is told before the layers arrive');
    await L.load();
    assert.deepEqual(fetched.slice(1).sort(), ['layers/L.json', 'layers/base.json']);
    assert.equal(made.length, 1); assert.ok(made[0].lm.wsLayers, 'the layered material'); assert.equal(made[0].probe, probe, 'keeps its probe');
    assert.equal(made[0].lm.wsLayers.slots[0].w.value, 0, 'the switch applied');
    assert.match(String(entries[0].lmIndex), /layers:K/);
    L.set(0, 1);
    assert.equal(made[0].lm.wsLayers.slots[0].w.value, 1, 'later switches act at once');
    assert.equal(made.length, 1, 'no second remake');
    // a start away from the bake loads at start (the scene must show it from the first frame): ?lights= moving a
    // switch, or the default 1 on a map baked with the lamp off (Serre_GRP01); unknown bake state too
    const reset = () => { fetched.length = 0; made.length = 0; entries[0].lmIndex = 0; entries[0].lm = { texture: { index: 0, texCoord: 1 } }; };
    reset();
    const E = await loadLightLayers({ ...opts, param: 'Lamps:0' });
    assert.equal(E.loaded(), true); assert.equal(made.length, 1); assert.equal(made[0].lm.wsLayers.slots[0].w.value, 0);
    reset();
    assert.equal((await loadLightLayers({ ...opts, bakeLights: lampOff })).loaded(), true, 'lamp off in the bake, switch at 1');
    reset();
    assert.equal((await loadLightLayers({ ...opts, bakeLights: null })).loaded(), true, 'no lights.json: unknown');
    reset();
    const B = await loadLightLayers({ ...opts, bakeLights: lampOff, param: 'baked' });
    assert.equal(B.loaded(), false, '?lights=baked: the switch starts off, as baked'); assert.equal(B.weight(0), 0);
    reset();
    assert.equal((await loadLightLayers({ ...opts, param: 'Lamps:1', eager: true })).loaded(), true, 'eager (?layers=eager)');
  } finally { globalThis.fetch = saved; console.log = log; }
});
