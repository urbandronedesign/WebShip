// node --test tests/ : cycles_lightmaps.mjs (Docs/PLAN_BLENDER_BAKE.md C3): Cycles irradiance -> Unreal's HQ lightmap
// format, checked against the VIEWER's own decode (viewer/lightmap_decode.js, the bytes read through the sRGB texture as
// the GPU does), the EXR row order (a Blender-written fixture), and the swap into a GLB (entries, textures, what is
// dropped, what stays).
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import sharp from 'sharp';
import { fileURLToPath } from 'node:url';
import { encodeAtlas, atlasRange, injectCycles, readExr, lightmapTextures, COEF1_NEUTRAL, EXT } from '../cycles_lightmaps.mjs';
import { decodeTexel, exportedTexel, DIRECTIONALITY_OFF, hasDirectional } from '../viewer/lightmap_decode.js';
import { parseGlb, rebuildGlb } from '../denoise_lightmaps.mjs';

const FIX = fileURLToPath(new URL('./fixtures/cycles_rows.exr', import.meta.url));
let seed = 11;
const rnd = () => ((seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648);
const luma = c => 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];

// the viewer's value for texel t of an encoded atlas: three's irradiance / PI = L * 0.6 * UVW (what a white surface shows)
function viewerValue(enc, t) {
  const top = enc.px.subarray(4 * t, 4 * t + 4), bot = enc.px.subarray(4 * (t + enc.width * enc.height / 2), 4 * (t + enc.width * enc.height / 2) + 4);
  return decodeTexel(exportedTexel(top), exportedTexel(bot), enc.entry, null).map(v => v / Math.PI);
}

test('encode -> the viewer decode: the colour x gain, within the HQ format quantisation', () => {
  const W = 64, H = 64, rgb = new Float32Array(W * H * 3);
  for (let t = 0; t < W * H; t++) {
    const L = 10 ** (-3 + 4.5 * rnd());                      // 1e-3 .. 30, Blender units
    const hue = [0.3 + rnd(), 0.3 + rnd(), 0.3 + rnd() * 2]; // warm to sky-blue
    const k = L / luma(hue);
    rgb.set(hue.map(h => h * k), 3 * t);
  }
  rgb.set([0, 0, 0], 0);                                     // a black texel
  rgb.set([0, 0, 3], 3);                                     // pure blue: UVW far outside any sane range
  const gain = 3.14;
  const enc = encodeAtlas(rgb, W, H, gain);
  assert.equal(enc.width, W); assert.equal(enc.height, 2 * H);
  assert.ok(!hasDirectional(enc.entry), 'no coefficient 1 entry: the viewer uses the constant 0.6');
  const errL = [], errC = [];
  for (let t = 2; t < W * H; t++) {
    const want = [0, 1, 2].map(c => rgb[3 * t + c] * gain), got = viewerValue(enc, t);
    errL.push(Math.abs(luma(got) / luma(want) - 1));
    const m = Math.max(...want);
    errC.push(Math.max(...[0, 1, 2].map(c => Math.abs(got[c] - want[c]) / m)));
  }
  errL.sort((a, b) => a - b); errC.sort((a, b) => a - b);
  // LogL: 16 bits over ~11 stops; UVW: 8-bit sqrt through sRGB (~1 % near the top of its range), which also moves the
  // luminance a little (L carries luma709(c) exactly, the decoded UVW's luma is 1 within its quantisation): 0.3 % = 0.005 stop
  assert.ok(errL[errL.length >> 1] < 0.005 && errL[errL.length - 1] < 0.02, `luminance error median ${errL[errL.length >> 1]} max ${errL[errL.length - 1]}`);
  assert.ok(errC[errC.length >> 1] < 0.01 && errC[errC.length - 1] < 0.04, `colour error median ${errC[errC.length >> 1]} max ${errC[errC.length - 1]}`);
  assert.ok(luma(viewerValue(enc, 0)) < 1e-6, 'black stays black');
  // pure blue: outside the hue range the entry can hold, the luminance is kept (L moves, the hue clamps)
  const blue = viewerValue(enc, 1);
  assert.ok(Math.abs(luma(blue) / (0.0722 * 3 * gain) - 1) < 0.25, `saturated texel keeps its level: ${blue}`);
  // coefficient 1: neutral rgb, LogL's low byte in alpha
  const o1 = 4 * W * H;
  assert.deepEqual([...enc.px.subarray(o1, o1 + 3)], [COEF1_NEUTRAL, COEF1_NEUTRAL, COEF1_NEUTRAL]);
});

test('the range: UVW scale from the 99.9th percentile (>= 1), LogL from the black point to the brightest texel', () => {
  const rgb = Float32Array.from([1, 1, 1, 0.5, 0.5, 2, 0, 0, 0, 8, 6, 4]);
  const r = atlasRange(rgb, { uvwQuantile: 1 });
  assert.ok(r.lightmapScale[2] >= 2 / (0.2126 * 0.5 + 0.7152 * 0.5 + 0.0722 * 2) - 1e-9, 'blue range holds the blue texel');
  assert.ok(r.lightmapScale[0] >= 1 && r.lightmapScale[1] >= 1);
  assert.equal(r.lightmapAdd[0], 0);
  assert.ok(Math.abs(2 ** (r.lightmapScale[3] + r.lightmapAdd[3]) - 0.01858136 - luma([8, 6, 4]) * 1.02) < 1e-6, 'the top of LogL');
  assert.ok(DIRECTIONALITY_OFF === 0.6);
});

test('readExr: a Blender-written EXR comes out with its TOP row first (glTF v 0)', async () => {
  const { W, H, rgb } = await readExr(FIX);   // written by light_bake.write_atlas_files: top row red 2, bottom green 0.5
  assert.equal(W, 4); assert.equal(H, 3);
  assert.deepEqual([...rgb.subarray(0, 3)], [2, 0, 0]);
  assert.deepEqual([...rgb.subarray(3 * W * (H - 1), 3 * W * (H - 1) + 3)], [0, 0.5, 0]);
  assert.deepEqual([...rgb.subarray(3 * W, 3 * W + 3)], [0, 0, 0]);   // the middle row's first texel
  assert.deepEqual([...rgb.subarray(3 * W + 3, 3 * W + 6)], [0.25, 0.25, 1]);
});

// a GLB like Unreal's export: 3 nodes with lightmaps on two Lightmass atlases, one node without
async function fixtureGlb() {
  const png = await sharp({ create: { width: 4, height: 8, channels: 4, background: { r: 10, g: 20, b: 30, alpha: 1 } } }).png().toBuffer();
  const bin = Buffer.concat([png, Buffer.alloc((16 - png.length % 16) % 16), png]);
  const off2 = png.length + (16 - png.length % 16) % 16;
  const entry = t => ({ name: 'e', texture: { index: t, texCoord: 1 }, lightmapScale: [1, 1, 1, 8], lightmapAdd: [0, 0, 0, -5],
    coordinateScaleBias: [0.5, 0.5, 0, 0], lightmapScale1: [1, 1, 1, 0], lightmapAdd1: [0, 0, 0, 0.28] });
  const json = {
    asset: { version: '2.0', generator: 'Unreal Engine 5.9.0' }, buffers: [{ byteLength: bin.length }],
    bufferViews: [{ buffer: 0, byteOffset: 0, byteLength: png.length }, { buffer: 0, byteOffset: off2, byteLength: png.length }],
    images: [{ name: 'HQ_Lightmap0_1', mimeType: 'image/png', bufferView: 0 }, { name: 'HQ_Lightmap0_2', mimeType: 'image/png', bufferView: 1 }],
    samplers: [{ magFilter: 9729, minFilter: 9987 }],
    textures: [{ source: 0, sampler: 0 }, { source: 1, sampler: 0 }],
    meshes: [{ name: 'SM_A', primitives: [] }],
    nodes: [{ name: 'a_0', mesh: 0, extensions: { [EXT]: { lightmap: 0 } } }, { name: 'b_0', mesh: 0, extensions: { [EXT]: { lightmap: 1 } } },
      { name: 'c_0', mesh: 0, extensions: { [EXT]: { lightmap: 2 } } }, { name: 'd_0', mesh: 0 }],
    extensions: { [EXT]: { lightmaps: [entry(0), entry(0), entry(1)] } }, extensionsUsed: [EXT],
  };
  return parseGlb(rebuildGlb(json, bin, new Map()));
}

test('injectCycles: matched nodes on the Cycles atlas, the others keep Lightmass, orphaned entries dropped', async () => {
  const { json, bin } = await fixtureGlb();
  const rgb = new Float32Array(8 * 8 * 3).fill(0.4);
  const enc = encodeAtlas(rgb, 8, 8, 2);
  const png = await sharp(Buffer.from(enc.px), { raw: { width: 8, height: 16, channels: 4 } }).png().toBuffer();
  const match = { matched: [{ node: 0, key: 'k0', atlas: 0, scale_bias: [0.25, 0.25, 0.5, 0], texCoord: 1 },
    { node: 2, key: 'k2', atlas: 0, scale_bias: [0.25, 0.25, 0, 0.5], texCoord: 2 }] };
  const out = injectCycles(json, bin, match, [{ png, entry: enc.entry }]);
  assert.equal(out.swapped, 2);
  const root = out.json.extensions[EXT];
  const lmOf = i => root.lightmaps[out.json.nodes[i].extensions[EXT].lightmap];
  assert.deepEqual(lmOf(0).coordinateScaleBias, [0.25, 0.25, 0.5, 0]);
  assert.equal(lmOf(2).texture.texCoord, 2);
  assert.ok(!hasDirectional(lmOf(0)), 'no coefficient 1 on a Cycles entry (C4)');
  assert.ok(hasDirectional(lmOf(1)), 'the fallback node keeps its Lightmass entry as it was');
  assert.equal(out.json.textures[lmOf(0).texture.index].name, 'Lightmap_Cycles_0');
  assert.equal(root.lightmaps.length, 3, 'two Cycles entries + the one Lightmass entry still used (two dropped)');
  assert.equal(out.json.nodes[3].extensions, undefined, 'a node without a lightmap is left alone');
  // atlas 2 (HQ_Lightmap0_2) has no user any more: compress.mjs prunes it
  assert.deepEqual(lightmapTextures(out.json).map(t => t.name).sort(), ['HQ_Lightmap0_1', 'Lightmap_Cycles_0']);
  // the GLB written back reads, and the new image's bytes are the PNG
  const back = parseGlb(rebuildGlb(out.json, out.bin, new Map()));
  const im = back.json.images.find(i => i.name === 'Lightmap_Cycles_0'), bv = back.json.bufferViews[im.bufferView];
  assert.equal(bv.byteOffset % 4, 0);
  const { data, info } = await sharp(back.bin.subarray(bv.byteOffset, bv.byteOffset + bv.byteLength)).raw().toBuffer({ resolveWithObject: true });
  assert.equal(info.height, 16);
  assert.deepEqual([...data.subarray(0, 4)], [...enc.px.subarray(0, 4)]);
  // the untouched Lightmass image is still where its bufferView says
  const lm1 = back.json.bufferViews[back.json.images[0].bufferView];
  assert.equal((await sharp(back.bin.subarray(lm1.byteOffset, lm1.byteOffset + lm1.byteLength)).metadata()).width, 4);
});

test('injectCycles: a non-receiver loses its lightmap, a camera-invisible helper loses its mesh (C3b)', async () => {
  const { json, bin } = await fixtureGlb();
  const rgb = new Float32Array(8 * 8 * 3).fill(0.4);
  const enc = encodeAtlas(rgb, 8, 8, 2);
  const png = await sharp(Buffer.from(enc.px), { raw: { width: 8, height: 16, channels: 4 } }).png().toBuffer();
  const mesh2 = json.nodes[2].mesh;
  const match = { matched: [{ node: 0, key: 'k0', atlas: 0, scale_bias: [0.25, 0.25, 0.5, 0], texCoord: 1 }],
    unmatched_nodes: [{ node: 1, fallback: 'none' }, { node: 2, fallback: 'hidden' }] };
  const out = injectCycles(json, bin, match, [{ png, entry: enc.entry }]);
  assert.equal(out.unlit, 1);
  assert.equal(out.hidden, 1);
  assert.ok(!(out.json.nodes[1].extensions && out.json.nodes[1].extensions[EXT]), 'the glass / shade node has no lightmap');
  assert.equal(out.json.nodes[2].mesh, undefined, 'the portal is not drawn');
  assert.ok(mesh2 !== undefined);
  assert.equal(out.json.extensions[EXT].lightmaps.length, 1, 'only the Cycles entry is left');
});

test('injectCycles: a scene with no Lightmass bake (dynamic exterior) gets the extension and new node entries', async () => {
  const { json, bin } = await fixtureGlb();
  delete json.extensions; delete json.extensionsUsed;
  for (const n of json.nodes) delete n.extensions;
  const rgb = new Float32Array(8 * 8 * 3).fill(0.4);
  const enc = encodeAtlas(rgb, 8, 8, 2);
  const png = await sharp(Buffer.from(enc.px), { raw: { width: 8, height: 16, channels: 4 } }).png().toBuffer();
  const out = injectCycles(json, bin, { matched: [{ node: 3, key: 'k3', atlas: 0, scale_bias: [0.5, 0.5, 0, 0], texCoord: 1, new_entry: true }] },
    [{ png, entry: enc.entry }]);
  assert.equal(out.swapped, 1); assert.equal(out.added, 1);
  assert.ok(out.json.extensionsUsed.includes(EXT));
  const e = out.json.extensions[EXT].lightmaps[out.json.nodes[3].extensions[EXT].lightmap];
  assert.equal(e.texture.texCoord, 1);
  assert.equal(out.json.textures[e.texture.index].name, 'Lightmap_Cycles_0');
  assert.equal(out.json.nodes[0].extensions, undefined, 'unmatched nodes stay without a lightmap');
});

test('injectCycles refuses a scene without lightmaps and a match naming what is not there', async () => {
  const { json, bin } = await fixtureGlb();
  assert.throws(() => injectCycles({ ...json, extensions: {} }, bin, { matched: [] }, []), /EPIC_lightmap_textures/);
  assert.throws(() => injectCycles(json, bin, { matched: [{ node: 3, key: 'x', atlas: 0, scale_bias: [1, 1, 0, 0], texCoord: 1 }] },
    [{ png: Buffer.alloc(8), entry: { lightmapScale: [1, 1, 1, 1], lightmapAdd: [0, 0, 0, 0] } }]), /node 3/);
});

test('fixture exists', () => { assert.ok(fs.statSync(FIX).size > 100); });

// L2 (Docs/PLAN_BLENDER_BAKE.md 6e item 3): tiny props off the atlas, one constant tile each carrying a colour and an L1
// direction on coefficient 1; the viewer's own directional decode must give rgb x gain x (1 + d . n) x PI
test('tiny props: constant tiles, colour + direction through the viewer decode', async () => {
  const { encodeTiny, TINY_TILE } = await import('../cycles_lightmaps.mjs');
  const rows = [{ rgb: [0.2, 0.15, 0.1], dir: [0, 0, 0.8] },        // lit from above (Blender +Z)
                { rgb: [0.05, 0.05, 0.06], dir: [0.5, -0.3, 0] },
                { rgb: [1.5, 1.4, 1.2], dir: [0, 0, 0] }];
  const gain = 3.14, enc = encodeTiny(rows, gain);
  const W = enc.width, Hh = enc.height / 2;
  assert.ok(hasDirectional(enc.entry), 'the tiny atlas carries coefficient 1 scale / add');
  assert.equal(enc.sb.length, 3);
  rows.forEach((r, i) => {
    const sb = enc.sb[i];
    assert.equal(sb[0], 0); assert.equal(sb[1], 0);
    // the tile centre is a texel corner: the four texels around it (and the whole tile) are one value
    const cx = sb[2] * W, cy = sb[3] * Hh;
    assert.ok(Number.isInteger(cx) && Number.isInteger(cy) && cx % TINY_TILE === TINY_TILE / 2);
    const tex = (x, y) => [exportedTexel(enc.px.subarray(4 * (y * W + x), 4 * (y * W + x) + 4)),
                           exportedTexel(enc.px.subarray(4 * ((y + Hh) * W + x), 4 * ((y + Hh) * W + x) + 4))];
    const ref = Buffer.from(enc.px.subarray(4 * ((cy - 2) * W + cx - 2), 4 * ((cy - 2) * W + cx - 2) + 4)).toString('hex');
    for (let y = cy - 2; y < cy + 2; y++) for (let x = cx - 2; x < cx + 2; x++)
      assert.equal(Buffer.from(enc.px.subarray(4 * (y * W + x), 4 * (y * W + x) + 4)).toString('hex'), ref, 'constant tile');
    const [t0, t1] = tex(cx, cy);
    const dg = [r.dir[0], r.dir[2], -r.dir[1]];                   // Blender -> glTF
    for (const n of [[0, 1, 0], [0, -1, 0], [1, 0, 0], [0, 0, 1]]) {
      const want = r.rgb.map(v => v * gain * Math.max(0, 1 + dg[0] * n[0] + dg[1] * n[1] + dg[2] * n[2]) * Math.PI);
      const got = decodeTexel(t0, t1, enc.entry, n);
      const L = c => 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
      assert.ok(Math.abs(L(got) - L(want)) <= 0.03 * L(want) + 1e-3, `tiny ${i} n ${n}: ${got} vs ${want}`);
    }
  });
});

// L2: a few near-black texels with a noisy hue (OIDN RTLightmap leaves some) must not widen the atlas' shared UVW range
test('atlasRange: near-black texels do not set the hue range', () => {
  const n = 10000, rgb = new Float32Array(n * 3);
  for (let t = 0; t < n; t++) rgb.set([1, 1, 1], 3 * t);
  for (let t = 0; t < 50; t++) rgb.set([0, 0, 1e-4], 3 * t);    // 0.5 %: pure blue, 1e-4 of the median
  const r = atlasRange(rgb);
  assert.ok(r.lightmapScale[2] < 1.5, `blue range ${r.lightmapScale[2]}`);
  const r0 = atlasRange(rgb, { darkShare: 0 });
  assert.ok(r0.lightmapScale[2] > 5, 'without the floor the dark texels set it');
});
