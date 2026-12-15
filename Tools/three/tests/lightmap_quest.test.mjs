// node --test tests/ : the Quest tier's own lightmap set (Docs/PLAN_BLENDER_BAKE.md "the Quest lightmap set"; owner
// 2026-12-15: one export carries both sets, the viewer picks by tier, each device downloads only its own). Checked: the
// packer (light_bake.pack_tiles' rule), the tile resampling, the Quest set built from desktop atlases, the entry each tier
// draws and the textures it needs (never the other set's), the glTF-Transform round trip of webshipQuest (compress.mjs),
// the compress policy (both sets are lightmaps) and the instancing / merge carrying the Quest entry as _LMQ_*.
import test from 'node:test';
import assert from 'node:assert/strict';
import { Document, NodeIO } from '@gltf-transform/core';
import { ALL_EXTENSIONS } from '@gltf-transform/extensions';
import { mortonXY, atlasShape, packTiles, scaleBias, resampleTile, buildQuestSet, setBytes } from '../lightmap_quest.mjs';
import { entryForSet, setTextureIndices } from '../viewer/lightmap_decode.js';
import { lmEntryAttributes } from '../viewer/lightmap.js';
import { EpicLightmapTextures, EpicLightmap, EPIC_LIGHTMAP_TEXTURES } from '../epic_lightmaps.mjs';
import { classifyTextures } from '../texture_policy.mjs';
import { planMerge, applyMerge } from '../merge_static.mjs';

test('packer: light_bake.pack_tiles\' rule (largest first on a Z-order curve, power-of-two atlases)', () => {
  assert.deepEqual(mortonXY(0), [0, 0]); assert.deepEqual(mortonXY(1), [1, 0]); assert.deepEqual(mortonXY(2), [0, 1]);
  assert.deepEqual(mortonXY(5), [3, 0]);
  assert.deepEqual(atlasShape(16), [4, 4]); assert.deepEqual(atlasShape(32), [8, 4]);
  const { places, shapes } = packTiles([64, 256, 64, 128], 256);
  assert.deepEqual(places[1], [0, 0, 0], 'the largest first, alone in its atlas');
  assert.deepEqual(shapes[0], [256, 256]);
  assert.deepEqual(places[3], [1, 0, 0]);
  assert.deepEqual(places[0], [1, 128, 0]);
  assert.deepEqual(places[2], [1, 192, 0]);
  assert.deepEqual(shapes[1], [256, 128]);
  assert.deepEqual(scaleBias(128, 0, 64, 256, 128), [62 / 256, 62 / 128, 129 / 256, 1 / 128]);
  assert.throws(() => packTiles([48], 256), /power of two/);
});

test('resampleTile: the inner region box-filtered, the padding the nearest inner texel', () => {
  const W = 16, src = new Float32Array(W * W);
  for (let y = 0; y < W; y++) for (let x = 0; x < W; x++) src[y * W + x] = x < 8 ? 1 : 3;   // left half 1, right half 3
  const out = resampleTile(src, W, 1, 0, 0, 16, 8);           // 14 inner -> 6 inner
  assert.equal(out.length, 64);
  assert.ok(Math.abs(out[1 * 8 + 1] - 1) < 1e-6 && Math.abs(out[1 * 8 + 6] - 3) < 1e-6, 'the edges keep their values');
  const mean = out.reduce((a, b) => a + b, 0) / out.length;
  assert.ok(Math.abs(mean - 2) < 0.2, `the mean is kept: ${mean}`);
  assert.equal(out[0], out[1 * 8 + 1], 'padding = the nearest inner texel');
  const same = resampleTile(src, W, 1, 0, 0, 16, 16);
  assert.deepEqual([...same.subarray(17, 31)], [...src.subarray(17, 31)], 'the same size: unchanged inside');
});

test('buildQuestSet: tiles cut from two desktop atlases, resampled, packed; the rest of an atlas its mean', () => {
  const mk = (W, v) => ({ W, H: W, rgb: new Float32Array(W * W * 3).fill(v), dir: null, mask: null });
  const src = [mk(64, 2), mk(32, 5)];
  const tiles = [{ key: 'a', atlas: 0, x: 0, y: 0, res: 64, rq: 32 }, { key: 'b', atlas: 1, x: 0, y: 0, res: 32, rq: 16 },
    { key: 'c', atlas: 1, x: 0, y: 0, res: 32, rq: 32 }];
  const q = buildQuestSet(tiles, src, 64);
  assert.equal(q.atlases.length, 1);
  const A = q.atlases[0];
  assert.deepEqual([A.W, A.H], [64, 64]);
  const at = (x, y) => A.rgb[(y * A.W + x) * 3];
  const ta = q.tiles.a.tile, tb = q.tiles.b.tile, tc = q.tiles.c.tile;
  assert.equal(at(ta[0] + 5, ta[1] + 5), 2);
  assert.equal(at(tb[0] + 3, tb[1] + 3), 5);
  assert.equal(at(tc[0] + 9, tc[1] + 9), 5);
  assert.deepEqual(q.tiles.a.scale_bias, scaleBias(ta[0], ta[1], 32, 64, 64));
  const free = at(63, 63);                                // a texel no tile covers: the atlas' covered mean
  assert.ok(free > 2 && free < 5, `outside the tiles: the mean (${free})`);
  const b = setBytes([[2048, 2048]], 2);
  assert.ok(Math.abs(b.residentMB - (4194304 * (8 / 3 + 16 / 3)) / 1048576) < 1e-9, 'MB: two 8 bpp halves + mips, + the mask');
});

// an export with both sets: entries 0, 1 on desktop atlases (textures 0, 1), their Quest twins on texture 2; entry 2 the tiny
// props' atlas (texture 3), shared
const LMS = [
  { texture: { index: 0, texCoord: 1 }, lightmapScale: [1, 1, 1, 1], lightmapAdd: [0, 0, 0, 0], coordinateScaleBias: [0.5, 0.5, 0, 0],
    lightmapScale1: [1, 1, 1, 0], lightmapAdd1: [0, 0, 0, 0.28],
    webshipQuest: { texture: { index: 2, texCoord: 1 }, lightmapScale: [2, 2, 2, 2], lightmapAdd: [0, 0, 0, 1], coordinateScaleBias: [0.25, 0.25, 0, 0],
      lightmapScale1: [3, 3, 3, 0], lightmapAdd1: [0, 0, 0, 0.28] } },
  { texture: { index: 1, texCoord: 1 }, lightmapScale: [1, 1, 1, 1], lightmapAdd: [0, 0, 0, 0], coordinateScaleBias: [0.5, 0.5, 0.5, 0],
    webshipSunMask: { index: 4, texCoord: 1 },
    webshipQuest: { texture: { index: 2, texCoord: 1 }, lightmapScale: [2, 2, 2, 2], lightmapAdd: [0, 0, 0, 1], coordinateScaleBias: [0.25, 0.25, 0.5, 0],
      webshipSunMask: { index: 5, texCoord: 1 } } },
  { texture: { index: 3, texCoord: 1 }, lightmapScale: [1, 1, 1, 1], lightmapAdd: [0, 0, 0, 0], coordinateScaleBias: [1, 1, 0, 0] },
];

test('the tier pick: each set\'s entry and textures, never the other set\'s', () => {
  assert.equal(entryForSet(LMS[0], 'desktop'), LMS[0], 'desktop: the entry as it is');
  const q = entryForSet(LMS[0], 'quest');
  assert.deepEqual([q.texture.index, q.coordinateScaleBias[0], q.lightmapScale1[0], q.quest], [2, 0.25, 3, true]);
  assert.equal(q.webshipQuest, undefined);
  const q1 = entryForSet(LMS[1], 'quest');
  assert.equal(q1.webshipSunMask.index, 5, 'the Quest set\'s own sun mask');
  assert.equal(q1.lightmapScale1, undefined, 'no direction in the Quest entry: none taken from the desktop one');
  assert.equal(entryForSet(LMS[2], 'quest'), LMS[2], 'an entry without a Quest twin (tiny props): shared');
  assert.deepEqual([...setTextureIndices(LMS, 'desktop')].sort(), [0, 1, 3, 4]);
  assert.deepEqual([...setTextureIndices(LMS, 'quest')].sort(), [2, 3, 5], 'the Quest tier loads none of 0, 1, 4');
  assert.deepEqual([...setTextureIndices(LMS.map(({ webshipQuest, ...l }) => l), 'quest')].sort(), [0, 1, 3, 4],
    'a single-set export (Lightmass, old exports): unchanged on the Quest tier');
});

test('the tier pick: per-instance / per-vertex entries _LMQ_* on the Quest tier, _LM_* elsewhere', () => {
  const has = names => n => names.includes(n);
  const both = ['_LM_SB', '_LM_SCALE', '_LM_ADD', '_LMQ_SB', '_LMQ_SCALE', '_LMQ_ADD', '_LMQ_SCALE1', '_LMQ_ADD1'];
  assert.deepEqual(lmEntryAttributes(has(both), 'quest').renames.map(r => r[0]), ['_LMQ_SB', '_LMQ_SCALE', '_LMQ_ADD', '_LMQ_SCALE1', '_LMQ_ADD1']);
  assert.equal(lmEntryAttributes(has(both), 'quest').directional, true);
  assert.deepEqual(lmEntryAttributes(has(both), 'desktop').renames.map(r => r[0]), ['_LM_SB', '_LM_SCALE', '_LM_ADD']);
  assert.deepEqual(lmEntryAttributes(has(['_LM_SB', '_LM_SCALE', '_LM_ADD']), 'quest').renames.map(r => r[0]), ['_LM_SB', '_LM_SCALE', '_LM_ADD'],
    'no Quest attributes (a single-set export): the main ones');
});

const PNG1 = Uint8Array.from(Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==', 'base64'));

function twoSetDoc(nodes = 1) {
  const doc = new Document();
  const buf = doc.createBuffer();
  doc.createExtension(EpicLightmapTextures);
  const tex = doc.createTexture('Lightmap_Cycles_0').setImage(PNG1).setMimeType('image/png');
  const qt = doc.createTexture('Lightmap_Cycles_Quest_0').setImage(PNG1).setMimeType('image/png');
  const mesh = doc.createMesh('m').addPrimitive(doc.createPrimitive()
    .setAttribute('POSITION', doc.createAccessor().setType('VEC3').setBuffer(buf).setArray(new Float32Array([0, 0, 0, 1, 0, 0, 1, 1, 0])))
    .setAttribute('TEXCOORD_1', doc.createAccessor().setType('VEC2').setBuffer(buf).setArray(new Float32Array([0, 0, 1, 0, 1, 1])))
    .setMaterial(doc.createMaterial('mat')));
  const scene = doc.createScene();
  for (let i = 0; i < nodes; i++) {
    const lm = new EpicLightmap(doc.getGraph(), `n${i}`).setTexture(tex).setQuestTexture(qt);
    lm.getTextureInfo().setTexCoord(1);
    lm.getQuestTextureInfo().setTexCoord(1);
    lm.set('lightmapScale', [1, 1, 1, 16]).set('lightmapAdd', [0, 0, 0, -8]).set('coordinateScaleBias', [0.5, 0.5, i * 0.1, 0]);
    lm.set('quest', { lightmapScale: [2, 2, 2, 8], lightmapAdd: [0, 0, 0, -4], coordinateScaleBias: [0.25, 0.25, i * 0.05, 0] });
    scene.addChild(doc.createNode(`n${i}`).setMesh(mesh).setTranslation([i * 0.1, 0, 0]).setExtension(EPIC_LIGHTMAP_TEXTURES, lm));
  }
  return doc;
}

test('epic_lightmaps.mjs: webshipQuest survives read -> write (compress.mjs\'s round trip), both textures kept', async () => {
  const io = new NodeIO().registerExtensions([EpicLightmapTextures, ...ALL_EXTENSIONS]);
  const first = await io.writeBinary(twoSetDoc());
  const again = await io.writeBinary(await io.readBinary(first));
  for (const glb of [first, again]) {
    const json = (await io.binaryToJSON(glb)).json;
    const e = json.extensions[EPIC_LIGHTMAP_TEXTURES].lightmaps[0];
    assert.equal(json.images[json.textures[e.texture.index].source].name, 'Lightmap_Cycles_0');
    assert.equal(json.images[json.textures[e.webshipQuest.texture.index].source].name, 'Lightmap_Cycles_Quest_0');
    assert.deepEqual(e.webshipQuest.coordinateScaleBias, [0.25, 0.25, 0, 0]);
    assert.equal(e.webshipQuest.texture.texCoord, 1);
  }
});

test('compress policy: both sets are lightmaps (UASTC, full size)', () => {
  const pol = classifyTextures(twoSetDoc(), null, {});
  const byName = Object.fromEntries([...pol].map(([t, p]) => [t.getName(), p.cls]));
  assert.deepEqual(byName, { Lightmap_Cycles_0: 'lightmap', Lightmap_Cycles_Quest_0: 'lightmap' });
});

test('merge_static: the Quest entry goes per vertex as _LMQ_* beside _LM_*', () => {
  const doc = twoSetDoc(3);
  const plan = planMerge(doc, { cellM: 50 });
  assert.equal(plan.groups.length, 1);
  applyMerge(doc, plan);
  const prim = doc.getRoot().listMeshes().flatMap(m => m.listPrimitives()).find(p => p.getAttribute('_LMQ_SB'));
  assert.ok(prim && prim.getAttribute('_LM_SB'), 'both sets\' entries on the merged mesh');
  const sb = prim.getAttribute('_LMQ_SB').getArray();
  assert.deepEqual([...sb.slice(0, 4)].map(v => +v.toFixed(3)), [0.25, 0.25, 0, 0]);
  assert.deepEqual([...sb.slice(sb.length - 4)].map(v => +v.toFixed(3)), [0.25, 0.25, 0.1, 0], 'the third node\'s Quest tile');
});
