// node --test tests/ : X1, the exterior sun as a shadowmask (Docs/PLAN_BLENDER_BAKE.md "X1 sun"). The bake takes the sun's
// direct light out of the atlases and writes its visibility per atlas (light_bake.py, WSLM_<n>_sun.png); the web export
// carries the mask as a texture named by each lightmap entry (cycles_lightmaps.mjs webshipSunMask, epic_lightmaps.mjs),
// compress.mjs encodes it as linear data (texture_policy.mjs class sunmask, lightmap_ktx.mjs), and the viewer adds the sun
// live through three's directional loop times the mask, the near shadow map over it near the viewer (lightmap_decode.js
// SUN_MASK). Checked: the options, the near weight and box, the shader patch on three's own chunk, the mask resampling,
// the injection, the round trip through glTF-Transform and the compress policy.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import sharp from 'sharp';
import * as THREE from 'three';
import { Document, NodeIO } from '@gltf-transform/core';
import { ALL_EXTENSIONS } from '@gltf-transform/extensions';
import { SUN_MASK, sunMaskOptions, sunNearWeight, sunVisibility, sunNearBox, sunMaskBegin, SUN_SHADOW_THREE, SO_AO_LINE,
  SO_AO_SUN, SUN_MASK_GLSL, LM_OPTS } from '../viewer/lightmap_decode.js';
import { boxDownsample, maskPng, injectCycles, encodeAtlas, EXT } from '../cycles_lightmaps.mjs';
import { EpicLightmapTextures, EpicLightmap, EPIC_LIGHTMAP_TEXTURES } from '../epic_lightmaps.mjs';
import { classifyTextures } from '../texture_policy.mjs';
import { lightmapKtxParams } from '../lightmap_ktx.mjs';
import { parseGlb, rebuildGlb } from '../denoise_lightmaps.mjs';

test('options: on by default, ?sunmask=0 unmasked, =flat the old path, ?sunnear=radius[,px[,fade]]', () => {
  assert.deepEqual(sunMaskOptions(null, null), { on: true, flat: false, near: 0, mapSize: 2048, fade: 0.3, spec: 1 });
  assert.equal(sunMaskOptions(null, null, '0.5').spec, 0.5);
  assert.equal(sunMaskOptions('0', null).on, false);
  assert.equal(sunMaskOptions('0', null).flat, false);
  assert.equal(sunMaskOptions('flat', null).flat, true);
  const o = sunMaskOptions(null, '25,2500,0.5');
  assert.equal(o.near, 25);
  assert.equal(o.mapSize, 2048, 'a power of two');
  assert.equal(o.fade, 0.5);
  assert.equal(sunMaskOptions(null, '30,99999').mapSize, 8192, 'capped');
  assert.equal(sunMaskOptions(null, '-3').near, 0);
  assert.deepEqual(SUN_MASK, sunMaskOptions(null, null), 'the module default is the options default');
  assert.equal(LM_OPTS.sun, null);
  assert.equal(LM_OPTS.sunMasks, 0);
});

test('the near weight: 1 inside radius x (1 - fade), 0 past the radius, smooth between; V = mix(mask, shadow, w)', () => {
  const o = { on: true, near: 20, fade: 0.25 };
  assert.equal(sunNearWeight(5, o), 1);
  assert.equal(sunNearWeight(15, o), 1);
  assert.equal(sunNearWeight(20, o), 0);
  assert.equal(sunNearWeight(40, o), 0);
  assert.ok(Math.abs(sunNearWeight(17.5, o) - 0.5) < 1e-9);
  assert.equal(sunNearWeight(5, { near: 0, fade: 0.3 }), 0, 'no near map: the mask everywhere');
  assert.ok(Math.abs(sunVisibility(0.3, 0.9, 5, o) - 0.9) < 1e-12, 'near: the shadow map');
  assert.equal(sunVisibility(0.3, 0.9, 30, o), 0.3, 'far: the mask');
  assert.equal(sunVisibility(0.3, 0.9, 30, { on: false, near: 20, fade: 0.25 }), 1, '?sunmask=0: unshadowed far');
});

test('the near box: re-centred after a quarter radius, half-width 1.3 radius', () => {
  const o = { near: 20 };
  assert.deepEqual(sunNearBox({ x: 0, y: 0, z: 0 }, null, o), { recentre: true, half: 26 });
  assert.equal(sunNearBox({ x: 4, y: 0, z: 0 }, { x: 0, y: 0, z: 0 }, o).recentre, false);
  assert.equal(sunNearBox({ x: 4, y: 0, z: 3.1 }, { x: 0, y: 0, z: 0 }, o).recentre, true);
  // every point within the radius of a viewer a quarter radius off the centre is inside the box's half-width
  assert.ok(20 + 0.25 * 20 <= 26);
});

test('three\'s directional loop, patched: the mask in place of the shadow, the shadow map near, k x', () => {
  const begin = THREE.ShaderChunk.lights_fragment_begin;
  assert.ok(begin.includes(SUN_SHADOW_THREE), 'three r186 shadow line (update SUN_SHADOW_THREE when three changes)');
  const out = sunMaskBegin(begin);
  assert.ok(out.startsWith(SUN_MASK_GLSL), 'the prefix first: wsSunVis, wsSunNear, wsSunIrr');
  assert.match(out, /directLight\.color \*= uWsSunK \* mix\( wsSunVis, \( directLight\.visible && receiveShadow \) \? getShadow\( directionalShadowMap\[ i \]/);
  assert.ok(out.includes('#else\n\t\t' + SUN_SHADOW_THREE), 'an unmasked material keeps three\'s line');
  assert.match(out, /!\( defined\( USE_SHADOWMAP \) && \( UNROLLED_LOOP_INDEX < NUM_DIR_LIGHT_SHADOWS \) \)\n\t\tdirectLight\.color \*= uWsSunK \* wsSunVis;/);
  // only the directional loop: the point / spot loops keep their own shadow lines
  assert.equal(out.split('uWsSunK').length - 1, 2);
  assert.match(SUN_MASK_GLSL, /texture2D\( wsSunMask, vLightMapUv \* uLmScaleBias\.xy \+ uLmScaleBias\.zw \)\.r/);
  assert.throws(() => sunMaskBegin(begin.replace(SUN_SHADOW_THREE, '')), /three\.js lights_fragment_begin changed/);
  assert.ok(SO_AO_SUN.includes('irradiance + wsSunIrr') && SO_AO_LINE.includes('dot( irradiance,'));
});

test('the mask PNG: a box filter to the asked density, checked against the atlas size', async () => {
  const W = 8, H = 4, px = new Uint8Array(W * H);
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) px[y * W + x] = (x + y) % 2 ? 255 : 0;
  assert.deepEqual([...boxDownsample(px, W, H, 2)], new Array(8).fill(128), 'a checker averages to grey');
  assert.equal(boxDownsample(px, W, H, 1), px);
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'ws-sunmask-'));
  try {
    const f = path.join(tmp, 'WSLM_0_sun.png');
    await sharp(Buffer.from(px), { raw: { width: W, height: H, channels: 1 } }).png().toFile(f);
    const m = await maskPng(f, 4, 2, 2, 1);
    assert.equal(m.width, 4);
    assert.equal(m.height, 2);
    assert.equal((await sharp(m.png).metadata()).channels, 1, 'grey');
    const { data } = await sharp(m.png).extractChannel(0).raw().toBuffer({ resolveWithObject: true });
    assert.ok([...data].every(v => v === 128));
    assert.equal((await maskPng(f, 4, 2, 2, null)).width, 8, 'no --sun-scale: the bake\'s density');
    await assert.rejects(maskPng(f, 4, 2, 2, 4), /--sun-scale 4/);
    await assert.rejects(maskPng(f, 8, 4, 2, 1), /expected 2 x the atlas/);
  } finally { fs.rmSync(tmp, { recursive: true, force: true }); }
});

test('injectCycles: a masked atlas adds its _sun texture and every one of its entries names it; the tiny atlas none', async () => {
  const png = await sharp({ create: { width: 4, height: 8, channels: 4, background: { r: 10, g: 20, b: 30, alpha: 1 } } }).png().toBuffer();
  const json = {
    asset: { version: '2.0' }, buffers: [{ byteLength: png.length }],
    bufferViews: [{ buffer: 0, byteOffset: 0, byteLength: png.length }],
    images: [{ name: 'HQ_Lightmap0_1', mimeType: 'image/png', bufferView: 0 }],
    samplers: [{ magFilter: 9729, minFilter: 9987 }], textures: [{ source: 0, sampler: 0 }],
    meshes: [{ name: 'SM_A', primitives: [] }],
    nodes: [{ name: 'a', mesh: 0, extensions: { [EXT]: { lightmap: 0 } } }, { name: 'b', mesh: 0, extensions: { [EXT]: { lightmap: 0 } } }],
    extensions: { [EXT]: { lightmaps: [{ texture: { index: 0, texCoord: 1 }, lightmapScale: [1, 1, 1, 1], lightmapAdd: [0, 0, 0, 0], coordinateScaleBias: [1, 1, 0, 0] }] } },
    extensionsUsed: [EXT],
  };
  const { json: j0, bin } = parseGlb(rebuildGlb(json, Buffer.from(png), new Map()));
  const enc = encodeAtlas(new Float32Array(4 * 4 * 3).fill(0.3), 4, 4, 1);
  const hq = await sharp(Buffer.from(enc.px), { raw: { width: 4, height: 8, channels: 4 } }).png().toBuffer();
  const sunPng = await sharp(Buffer.alloc(64, 200), { raw: { width: 8, height: 8, channels: 1 } }).png().toBuffer();
  const match = { matched: [{ node: 0, key: 'a', atlas: 0, scale_bias: [0.5, 0.5, 0, 0], texCoord: 1 },
    { node: 1, key: 'b', atlas: 1, scale_bias: [0.25, 0.25, 0, 0], texCoord: 1 }] };
  const out = injectCycles(j0, bin, match, [{ png: hq, entry: enc.entry, sunPng }, { png: hq, entry: enc.entry, name: 'Lightmap_Cycles_tiny' }]);
  assert.equal(out.masks, 1);
  const root = out.json.extensions[EXT];
  const lmOf = i => root.lightmaps[out.json.nodes[i].extensions[EXT].lightmap];
  assert.deepEqual(lmOf(0).webshipSunMask.texCoord, 1);
  assert.equal(out.json.textures[lmOf(0).webshipSunMask.index].name, 'Lightmap_Cycles_0_sun');
  assert.equal(lmOf(1).webshipSunMask, undefined, 'the tiny props keep their sun');
  const back = parseGlb(rebuildGlb(out.json, out.bin, new Map()));
  const im = back.json.images.find(i => i.name === 'Lightmap_Cycles_0_sun'), bv = back.json.bufferViews[im.bufferView];
  const meta = await sharp(back.bin.subarray(bv.byteOffset, bv.byteOffset + bv.byteLength)).metadata();
  assert.equal(meta.width, 8);
});

const PNG1 = Uint8Array.from(Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==', 'base64'));

async function maskedDoc() {
  const doc = new Document();
  const buf = doc.createBuffer();
  doc.createExtension(EpicLightmapTextures);
  const tex = doc.createTexture('Lightmap_Cycles_0').setImage(PNG1).setMimeType('image/png');
  const mask = doc.createTexture('Lightmap_Cycles_0_sun').setImage(PNG1).setMimeType('image/png');
  const prim = doc.createPrimitive().setAttribute('POSITION', doc.createAccessor().setType('VEC3').setBuffer(buf)
    .setArray(new Float32Array([0, 0, 0, 1, 0, 0, 1, 1, 0])));
  const lm = new EpicLightmap(doc.getGraph(), 'm').setTexture(tex).setSunMask(mask);
  lm.getTextureInfo().setTexCoord(1);
  lm.getSunMaskInfo().setTexCoord(1);
  lm.set('lightmapScale', [1, 1, 1, 16]).set('lightmapAdd', [0, 0, 0, -8]).set('coordinateScaleBias', [0.5, 0.5, 0, 0]);
  doc.createScene().addChild(doc.createNode('n').setMesh(doc.createMesh('n').addPrimitive(prim)).setExtension(EPIC_LIGHTMAP_TEXTURES, lm));
  return doc;
}

test('epic_lightmaps.mjs: webshipSunMask survives read -> write (compress.mjs\'s round trip), the texture is kept', async () => {
  const io = new NodeIO().registerExtensions([EpicLightmapTextures, ...ALL_EXTENSIONS]);
  const first = await io.writeBinary(await maskedDoc());
  const again = await io.writeBinary(await io.readBinary(first));
  for (const glb of [first, again]) {
    const json = (await io.binaryToJSON(glb)).json;
    const e = json.extensions[EPIC_LIGHTMAP_TEXTURES].lightmaps[0];
    assert.equal(e.webshipSunMask.texCoord, 1);
    assert.equal(json.images[json.textures[e.webshipSunMask.index].source].name, 'Lightmap_Cycles_0_sun');
    assert.notEqual(e.webshipSunMask.index, e.texture.index);
  }
});

test('compress policy: the mask is class sunmask (UASTC, full size, no RDO) and encoded linear', async () => {
  const doc = await maskedDoc();
  const pol = classifyTextures(doc, null, {});
  const byName = Object.fromEntries([...pol].map(([t, p]) => [t.getName(), p]));
  assert.equal(byName.Lightmap_Cycles_0.cls, 'lightmap');
  assert.deepEqual({ cls: byName.Lightmap_Cycles_0_sun.cls, mode: byName.Lightmap_Cycles_0_sun.mode, cap: byName.Lightmap_Cycles_0_sun.cap,
    rdo: byName.Lightmap_Cycles_0_sun.rdo }, { cls: 'sunmask', mode: 'uastc', cap: null, rdo: false });
  const lin = lightmapKtxParams({ src: 'a.png', dst: 'a.ktx2', linear: true });
  assert.ok(lin.includes('R8G8B8A8_UNORM') && lin[lin.indexOf('--assign-tf') + 1] === 'linear');
  const srgb = lightmapKtxParams({ src: 'a.png', dst: 'a.ktx2' });
  assert.ok(srgb.includes('R8G8B8A8_SRGB'), 'lightmaps unchanged');
});
