// node --test tests/ : lightmap_codec.mjs (UE HQ texel encode = the inverse of the decode) and denoise_lightmaps.mjs
// (dilation, the GLB rewrite that keeps every field, the pipeline with a fake and, when installed, the real OIDN).
// The scene is lightmap_audit.test.mjs's fixture (one 128x128 atlas, five 32x32 tiles: A black, B noisy, C wasted,
// D blocky, E flat), rebuilt here, plus F: a 32x2 noisy strip (no 3x3 window of its own: the default guard keeps it
// as 'unjudged'; the measurement configuration --islands --guard-seam 0.6 skips it as a thin island and keeps it for
// its seams), plus a lightmapScale1 / lightmapAdd1 the tools here do not know.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { Document, NodeIO } from '@gltf-transform/core';
import { ALL_EXTENSIONS } from '@gltf-transform/extensions';
import sharp from 'sharp';
import { EpicLightmapTextures, EpicLightmap, EPIC_LIGHTMAP_TEXTURES } from '../epic_lightmaps.mjs';
import { audit } from '../lightmap_audit.mjs';
import { decodeTexel, encodeTexel, SRGB_LUT, linearToSrgb } from '../lightmap_codec.mjs';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { denoiseGlb, dilationMap, dilate, findOidn, parseGlb, rebuildGlb, writePfm, readPfm, islands } from '../denoise_lightmaps.mjs';

const TOOL = fileURLToPath(new URL('../denoise_lightmaps.mjs', import.meta.url));

let seed = 7;
const rnd = () => ((seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648);
const randEntry = () => ({
  lightmapScale: [0.2 + rnd(), 0.2 + rnd(), 0.2 + rnd(), 2 + rnd() * 14],
  lightmapAdd: [rnd() * 0.8, rnd() * 0.8, rnd() * 0.8, -10 + rnd() * 6],
});

test('codec: the sRGB transfer of the RGB bytes: all 256 codes round-trip, alpha is not converted', () => {
  // UE's glTF exporter writes the atlas RGB sRGB-encoded (viewer/lightmap_decode.js): the byte -> linear -> byte pair must
  // be the identity on every code, or an unchanged texel would drift when the tool re-encodes it
  for (let b = 0; b < 256; b++) assert.equal(Math.round(linearToSrgb(SRGB_LUT[b]) * 255), b, `code ${b}`);
  assert.equal(SRGB_LUT[0], 0); assert.ok(Math.abs(SRGB_LUT[255] - 1) < 1e-12);
  assert.ok(Math.abs(SRGB_LUT[128] - 0.2158605) < 1e-6);   // the textbook value of sRGB 128: 0.2159, not 0.5
  // end to end on one texel: rgb bytes (128, 128, 128) with unit UVW range decode to L * 0.2159^2, alpha enters LogL only
  const e = { lightmapScale: [1, 1, 1, 1], lightmapAdd: [0, 0, 0, 0] }, px = Uint8Array.of(128, 128, 128, 255), o = new Float64Array(5);
  decodeTexel(px, 0, 0, e, o);
  const L = 2 ** (1 - 0.5 / 255) - 0.01858136;
  assert.ok(Math.abs(o[0] - L * SRGB_LUT[128] ** 2) < 1e-9, `${o[0]}`);
});

test('codec: decode(encode(decode(x))) == decode(x), black and saturated texels included', () => {
  // Float64 scratch: the codec itself is exact. (A float32 colour cannot resolve the darkest sRGB codes against a large
  // Add: see the next test.)
  const px = new Uint8Array(4), out = new Float64Array(5), back = new Float64Array(5);
  let n = 0, worst = 0;
  for (let e = 0; e < 50; e++) {
    const entry = randEntry();
    for (let i = 0; i < 400; i++) {
      // random, plus the corners: black (a0 = a1 = 0, rgb 0), saturated (255 everywhere), the a1 = 255 carry
      const corner = i % 8;
      const b = corner === 0 ? [0, 0, 0, 0, 0] : corner === 1 ? [255, 255, 255, 255, 255] : corner === 2 ? [rnd() * 256 | 0, 0, 255, 37, 255]
        : [0, 1, 2, 3, 4].map(() => rnd() * 256 | 0);
      px.set(b.slice(0, 4));
      decodeTexel(px, 0, b[4], entry, out);
      const enc = new Uint8Array(4), flags = {};
      const a1 = encodeTexel([out[0], out[1], out[2]], out[3], entry, enc, 0, flags);
      decodeTexel(enc, 0, a1, entry, back);
      assert.ok(!flags.uvw, `texel ${b} hue clamped`);
      for (let c = 0; c < 3; c++) {
        const err = Math.abs(back[c] - out[c]), tol = 1e-5 * Math.max(out[c], 1e-6) + 1e-9;
        worst = Math.max(worst, err / Math.max(out[c], 1e-6));
        assert.ok(err <= tol, `entry ${e} texel ${b} ch ${c}: ${out[c]} -> ${back[c]}`);
      }
      // the stored bytes: rgb identical; LogL as a value (a0, a1) = (x, 255) and (x + 1, 0) are the same number. A
      // texel that decodes to black has no hue and no level left to keep: it re-encodes as (grey, a0 = a1 = 0)
      if (out[4] === 0) { assert.equal(enc[3], 0); assert.equal(a1, 0); n++; continue; }
      for (let c = 0; c < 3; c++) assert.equal(enc[c], b[c]);
      assert.ok(Math.abs((enc[3] * 255 + a1) - (b[3] * 255 + b[4])) <= 0 || (enc[3] === b[3] + 1 && a1 === 0 && b[4] === 255),
        `LogL bytes ${b[3]},${b[4]} -> ${enc[3]},${a1}`);
      n++;
    }
  }
  assert.ok(n === 20000 && worst < 1e-5);
});

test('codec: with float32 colours (the pipeline\'s) a texel comes back within one code at the dark end, exact elsewhere', () => {
  // sRGB codes 0..3 are 3e-4 apart in linear (1/12.92 of a code), under float32's resolution of L * UVW when Add is large:
  // such a texel may come back one code off in the byte, 1e-6 off in the colour. The pipeline therefore does not re-encode
  // a texel it did not change (denoise_lightmaps.mjs), so kept texels stay byte-identical regardless
  const px = new Uint8Array(4), out = new Float32Array(5), back = new Float32Array(5), enc = new Uint8Array(4);
  let off = 0;
  for (let e = 0; e < 50; e++) {
    const entry = randEntry();
    for (let i = 0; i < 400; i++) {
      const b = [0, 1, 2, 3].map(() => rnd() * 256 | 0);
      px.set(b); decodeTexel(px, 0, 100, entry, out);
      if (out[4] === 0) continue;
      const a1 = encodeTexel([out[0], out[1], out[2]], out[3], entry, enc, 0);
      decodeTexel(enc, 0, a1, entry, back);
      for (let c = 0; c < 3; c++) {
        if (enc[c] !== b[c]) { off++; assert.ok(b[c] <= 3 && Math.abs(enc[c] - b[c]) <= 1, `code ${b[c]} -> ${enc[c]}`); }
        assert.ok(Math.abs(back[c] - out[c]) <= 1e-5 * out[c] + 2e-6 * out[4], `ch ${c}: ${out[c]} -> ${back[c]}`);
      }
    }
  }
  assert.ok(off < 100, `${off} off-by-one texels`);
});

test('codec: a new colour encodes within the 8-bit quantisation (1/255 in the sqrt UVW and the LogL domain)', () => {
  const entry = { lightmapScale: [1, 1, 1, 16], lightmapAdd: [0, 0, 0, -8] };
  const enc = new Uint8Array(4), back = new Float32Array(5);
  for (let i = 0; i < 2000; i++) {
    const uvw = [0.2 + 0.7 * rnd(), 0.2 + 0.7 * rnd(), 0.2 + 0.7 * rnd()], L = 2 ** (-6 + 12 * rnd());
    const k = 0.2126 * uvw[0] + 0.7152 * uvw[1] + 0.0722 * uvw[2];
    const a1 = encodeTexel(uvw.map(u => u * L), k, entry, enc, 0);
    decodeTexel(enc, 0, a1, entry, back);
    for (let c = 0; c < 3; c++) {
      // s = sqrt(uvw) is the LINEAR value, stored as an sRGB byte: the step is not 1/255 but (d linear / d code) =
      // slope(v) / 255, with slope the sRGB EOTF's derivative at v = OETF(s): 1/12.92 in the dark, 2.28 at white. Rounding
      // to the nearest code is off by at most half that step (taken at the upper neighbour, the larger slope), so
      // uvw = s^2 is within 2 s h + h^2, h = 0.5 slope(v + 0.5/255) / 255. Same bound as the old uniform one, with the
      // step the encoding actually has (at s = 0.45..0.95 the half step is 0.0028..0.0043, was 0.0020)
      const s = Math.sqrt(uvw[c]), vv = Math.min(linearToSrgb(s) + 0.5 / 255, 1);
      const slope = vv <= 0.04045 ? 1 / 12.92 : 2.4 / 1.055 * ((vv + 0.055) / 1.055) ** 1.4;
      const h = 0.5 * slope / 255, tol = (2 * s * h + h * h) / uvw[c] + 1e-4;
      assert.ok(Math.abs(back[c] - L * uvw[c]) / (L * uvw[c]) <= tol, `${uvw[c]} * ${L} -> ${back[c]}`);
    }
  }
  // black: L = 0 encodes at the bottom of the range and decodes to 0
  const a1 = encodeTexel([0, 0, 0], 1, entry, enc, 0);
  decodeTexel(enc, 0, a1, entry, back);
  assert.deepEqual([...back.slice(0, 3)], [0, 0, 0]);
  assert.equal(enc[3], 0); assert.equal(a1, 0);
});

test('codec: a hue just outside the lightmap\'s UVW range is written exactly by moving the split, not clamped', () => {
  // UVW range [0.5, 1] per channel; the colour (0.95, 1.8, 1.8) split at k = luma / 2 is L = 2, UVW (0.475, 0.9, 0.9):
  // red below 0.5. At L in [1.81, 1.9] it fits (green one code short of the top: 1.8 / L <= 0.5 + 0.5 (254/255)^2)
  const entry = { lightmapScale: [0.5, 0.5, 0.5, 16], lightmapAdd: [0.5, 0.5, 0.5, -8] };
  const enc = new Uint8Array(4), back = new Float32Array(5), flags = {};
  const c = [0.95, 1.8, 1.8], k = (0.2126 * 0.95 + 0.7152 * 1.8 + 0.0722 * 1.8) / 2;
  const a1 = encodeTexel(c, k, entry, enc, 0, flags);
  decodeTexel(enc, 0, a1, entry, back);
  assert.ok(!flags.uvw && !flags.logL, JSON.stringify(flags));
  for (let i = 0; i < 3; i++) assert.ok(Math.abs(back[i] - c[i]) / c[i] < 0.01, `${c} -> ${[...back.slice(0, 3)]}`);
  assert.ok(enc[0] < 255 && enc[1] < 255 && enc[2] < 255, `moved texel written as ${[...enc]}: reads as clipped`);
  // a hue no split can hold (green above red by more than the range allows) is flagged
  encodeTexel([0.1, 1, 1], 1, entry, enc, 0, flags);
  assert.equal(flags.uvw, 1);
});

test('dilation: uncovered texels take the nearest covered colour, covered texels keep theirs', () => {
  const W = 24, H = 16, cov = new Uint8Array(W * H), rgb = new Float32Array(W * H * 3);
  const put = (x, y, v) => { cov[y * W + x] = 1; rgb.set(v, (y * W + x) * 3); };
  for (let y = 3; y < 7; y++) for (let x = 2; x < 6; x++) put(x, y, [1, 0, 0]);
  for (let y = 9; y < 14; y++) for (let x = 15; x < 21; x++) put(x, y, [0, 0.5 + x / 100, y / 100]);   // a gradient
  put(12, 1, [0, 0, 1]);
  const orig = rgb.slice();
  const map = dilationMap(cov, W, H);
  dilate(rgb, map);
  for (let t = 0; t < W * H; t++) {
    const x = t % W, y = (t / W) | 0;
    if (cov[t]) { assert.deepEqual([...rgb.slice(t * 3, t * 3 + 3)], [...orig.slice(t * 3, t * 3 + 3)]); assert.equal(map.dist[t], 0); continue; }
    // 8-connected steps = Chebyshev distance: the colour is that of one of the nearest covered texels
    let best = Infinity; const near = [];
    for (let u = 0; u < W * H; u++) if (cov[u]) {
      const d = Math.max(Math.abs(u % W - x), Math.abs(((u / W) | 0) - y));
      if (d < best) { best = d; near.length = 0; }
      if (d === best) near.push(u);
    }
    assert.equal(map.dist[t], best, `(${x},${y}) distance`);
    assert.ok(near.some(u => [0, 1, 2].every(c => rgb[t * 3 + c] === orig[u * 3 + c])), `(${x},${y}) colour`);
  }
});

test('PFM: write / read round trip, rows bottom-up', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'pfm-'));
  try {
    const W = 5, H = 3, rgb = Float32Array.from({ length: W * H * 3 }, (_, i) => i * 0.37 + 1e-3 * i * i);
    writePfm(path.join(dir, 'a.pfm'), rgb, W, H);
    const buf = fs.readFileSync(path.join(dir, 'a.pfm'));
    assert.equal(buf.toString('ascii', 0, 12), 'PF\n5 3\n-1.0\n');
    assert.equal(buf.readFloatLE(12), rgb[(H - 1) * W * 3]);   // first stored row = the image's last
    const back = readPfm(path.join(dir, 'a.pfm'));
    assert.equal(back.W, W); assert.equal(back.H, H); assert.deepEqual([...back.rgb], [...rgb]);
  } finally { fs.rmSync(dir, { recursive: true, force: true }); }
});

// ---------------------------------------------------------------------------------- the audit fixture, with extras
const W = 128, H = 128, T = 32;
function nodesDef() {
  let s = 7;
  const r = () => ((s = (s * 1103515245 + 12345) % 2147483648) / 2147483648);
  const blockA = new Map();
  return {
    A: { at: [0, 0], a: () => 0 },
    B: { at: [32, 0], a: () => 100 + Math.floor(r() * 100) },
    C: { at: [64, 0], a: () => 160, uvMax: 4 / T },
    D: { at: [96, 0], a: (x, y) => { const k = `${x >> 2},${y >> 2}`; if (!blockA.has(k)) blockA.set(k, 100 + Math.floor(r() * 100)); return blockA.get(k); } },
    E: { at: [0, 32], a: () => 160 },
    F: { at: [32, 32], a: () => 100 + Math.floor(r() * 100), rows: 2, uv: [1, 2 / T] },
  };
}

async function buildGlb(file) {
  const NODES = nodesDef(), px = Buffer.alloc(W * H * 4);
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
    const o = (y * W + x) * 4; px[o] = px[o + 1] = px[o + 2] = 200; px[o + 3] = 128;
  }
  for (let y = H / 2; y < H; y++) for (let x = 0; x < W; x++) px[(y * W + x) * 4] = (x * 7 + y * 3) & 255;   // SH rgb: a pattern
  for (const n of Object.values(NODES)) for (let j = 0; j < (n.rows || T); j++) for (let i = 0; i < T; i++) {
    const x = n.at[0] + i, y = n.at[1] + j;
    px[(y * W + x) * 4 + 3] = n.a(x, y);
  }
  const png = await sharp(px, { raw: { width: W, height: H, channels: 4 } }).png().toBuffer();
  const doc = new Document();
  const buf = doc.createBuffer();
  doc.createExtension(EpicLightmapTextures);
  const tex = doc.createTexture('HQ_Lightmap0_1').setImage(new Uint8Array(png)).setMimeType('image/png');
  const scene = doc.createScene();
  for (const [name, n] of Object.entries(NODES)) {
    const [mu, mv] = n.uv || [n.uvMax || 1, n.uvMax || 1];
    const prim = doc.createPrimitive()
      .setAttribute('POSITION', doc.createAccessor().setType('VEC3').setBuffer(buf)
        .setArray(new Float32Array([0, 0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0])))
      .setAttribute('TEXCOORD_1', doc.createAccessor().setType('VEC2').setBuffer(buf)
        .setArray(new Float32Array([0, 0, mu, 0, mu, mv, 0, mv])))
      .setIndices(doc.createAccessor().setType('SCALAR').setBuffer(buf).setArray(new Uint16Array([0, 1, 2, 0, 2, 3])));
    const lm = new EpicLightmap(doc.getGraph(), name).setTexture(tex);
    lm.getTextureInfo().setTexCoord(1);
    lm.set('lightmapScale', [1, 1, 1, 16]).set('lightmapAdd', [0, 0, 0, -8])
      .set('coordinateScaleBias', [T / W, T / (H / 2), n.at[0] / W, n.at[1] / (H / 2)]);
    scene.addChild(doc.createNode(name).setMesh(doc.createMesh(name).addPrimitive(prim)).setExtension(EPIC_LIGHTMAP_TEXTURES, lm));
  }
  const io = new NodeIO().registerExtensions([EpicLightmapTextures, ...ALL_EXTENSIONS]);
  // fields glTF-Transform's EPIC_lightmap_textures does not know, added to the JSON: they must survive the rewrite
  const { json, bin } = parseGlb(Buffer.from(await io.writeBinary(doc)));
  json.extensions[EPIC_LIGHTMAP_TEXTURES].lightmaps.forEach((l, i) => {
    l.lightmapScale1 = [0.5, 0.25, 0.125, 0]; l.lightmapAdd1 = [-0.25, -0.125, 0.0625, 0.282095]; l.extras = { probe: i };
  });
  json.extras = { keepMe: true };
  fs.writeFileSync(file, rebuildGlb(json, bin, new Map()));
}

async function pixels(file) {
  const { json, bin } = parseGlb(fs.readFileSync(file));
  const bv = json.bufferViews[json.images[0].bufferView];
  return (await sharp(bin.subarray(bv.byteOffset || 0, (bv.byteOffset || 0) + bv.byteLength)).ensureAlpha().raw().toBuffer());
}

async function runPipeline(oidn, opts = {}) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'denoise-'));
  const src = path.join(dir, 'scene_raw.glb'), dst = path.join(dir, 'scene.glb');
  await buildGlb(src);
  const res = await denoiseGlb({ src, dst, oidn, log: () => {}, marker: () => ({ test: 1 }), ...opts });
  return { dir, src, dst, res };
}

// the fixture's coverage (texel centres): A B D E full tiles, C its 4x4 corner, F 32x2
const RECTS = { A: [0, 0, 32, 32], B: [32, 0, 32, 32], C: [64, 0, 4, 4], D: [96, 0, 32, 32], E: [0, 32, 32, 32], F: [32, 32, 32, 2] };
const coveredBy = (x, y) => Object.keys(RECTS).find(k => { const [x0, y0, w, h] = RECTS[k]; return x >= x0 && x < x0 + w && y >= y0 && y < y0 + h; });
const ENTRY = { A: 0, B: 1, C: 2, D: 3, E: 4, F: 5 };

// a fake oidnDenoise (node script): mode 'copy' = identity, 'nan' = NaN / negative output
function fakeOidn(dir, mode = 'copy') {
  const fake = path.join(dir, `fake_oidn_${mode}.mjs`);
  fs.writeFileSync(fake, `import fs from 'node:fs';
const a = process.argv.slice(2);
fs.writeFileSync(${JSON.stringify(path.join(dir, 'args.json'))}, JSON.stringify(a));
const inP = a[a.indexOf('--hdr') + 1], outP = a[a.indexOf('-o') + 1];
const b = fs.readFileSync(inP);
if (${JSON.stringify(mode)} === 'nan') {
  let o = 0; for (let nl = 0; nl < 3; o++) if (b[o] === 10) nl++;
  for (let i = 0; o + i * 4 < b.length; i++) b.writeFloatLE(i % 3 === 0 ? NaN : i % 3 === 1 ? -5 : Infinity, o + i * 4);
}
fs.writeFileSync(outP, b);
`);
  return fake;
}

test('pipeline with a fake oidnDenoise: every lightmap entry and unknown field survives, only the lightmap bytes change', async () => {
  const dir0 = fs.mkdtempSync(path.join(os.tmpdir(), 'fakeoidn-'));
  const fake = fakeOidn(dir0);
  process.env.WEBSHIP_OIDN = fake;   // the way the CLI and export-all.ps1 are pointed at it
  const found = findOidn();
  delete process.env.WEBSHIP_OIDN;
  assert.equal(found, fake);
  const { dir, src, dst, res } = await runPipeline(found);
  try {
    const args = JSON.parse(fs.readFileSync(path.join(dir0, 'args.json'), 'utf8'));
    assert.deepEqual(args.slice(0, 2), ['-f', 'RTLightmap']);
    assert.ok(args.includes('--hdr'));
    assert.equal(res.atlases.length, 1);
    assert.equal(res.atlases[0].filter, 'RTLightmap');
    assert.equal(res.atlases[0].covered, 4 * 1024 + 16 + 64);
    assert.ok(res.atlases[0].dilated > 0);
    // the shipped defaults: whole-entry tiles (no island skipped), the noisier-only guard (GUARD_SEAM 1). Kept as
    // baked: C (16 texels < GUARD_MIN 64) and F (a 2-texel strip: no 3x3 window inside the entry, nothing to judge
    // the denoiser by). The identity denoiser makes nothing noisier, so no 'noisier' entry
    assert.equal(res.atlases[0].islands.islands, 6);
    assert.equal(res.atlases[0].islands.small, 0);
    assert.deepEqual(res.atlases[0].kept.map(k => [k.e, k.reason]).sort(), [[ENTRY.C, 'tiny'], [ENTRY.F, 'unjudged']]);
    assert.deepEqual(res.atlases[0].kept.find(k => k.e === ENTRY.F).nodes, ['F']);

    const a = parseGlb(fs.readFileSync(src)).json, b = parseGlb(fs.readFileSync(dst)).json;
    assert.deepEqual(b.extensions, a.extensions);            // every entry, lightmapScale1 / lightmapAdd1 / extras
    assert.deepEqual(b.nodes, a.nodes);
    assert.deepEqual(b.extras, { keepMe: true });
    assert.deepEqual(b.asset.extras.webship_denoise, { test: 1 });
    assert.deepEqual(b.accessors, a.accessors);
    assert.equal(b.bufferViews.length, a.bufferViews.length);

    // geometry and the bake as the audit reads them: identity denoiser -> same numbers
    const before = await audit({ glbPath: src, log: () => {} }), after = await audit({ glbPath: dst, log: () => {} });
    for (const r of before.nodes) {
      const s = after.nodes.find(x => x.node === r.node);
      for (const k of ['covered', 'triangles', 'islands', 'blackShare', 'noise', 'waste']) assert.equal(s[k], r[k], `${r.node} ${k}`);
    }

    // bytes: coefficient 1's rgb untouched on covered texels; texels further than 8 from a chart untouched; covered
    // texels decode to the same colour (identity denoiser: the re-encode is exact)
    const p0 = await pixels(src), p1 = await pixels(dst), Hh = H / 2;
    for (let y = 0; y < Hh; y++) for (let x = 0; x < W; x++) if (coveredBy(x, y)) {
      for (let c = 0; c < 3; c++) assert.equal(p1[((y + Hh) * W + x) * 4 + c], p0[((y + Hh) * W + x) * 4 + c], `SH (${x},${y})`);
    }
    // a padding texel takes its source's SH: (33,45) is dilated from one of E's (31,43..47), all 2 steps away (8-connected)
    const sh = (p, x, y) => [0, 1, 2].map(c => p[((y + Hh) * W + x) * 4 + c]).join();
    assert.ok([43, 44, 45, 46, 47].some(y => sh(p1, 33, 45) === sh(p0, 31, y)), `SH ${sh(p1, 33, 45)}`);
    assert.ok([43, 44, 45, 46, 47].every(y => sh(p0, 33, 45) !== sh(p0, 31, y)));   // (the pattern differs there)
    const near = (x, y) => [[0, 0, 128, 32], [0, 32, 32, 32], [32, 32, 32, 2]].some(([x0, y0, w, h]) => x >= x0 - 8 && x < x0 + w + 8 && y >= y0 - 8 && y < y0 + h + 8);
    for (let y = 0; y < Hh; y++) for (let x = 0; x < W; x++) if (!near(x, y)) {
      for (const o of [(y * W + x) * 4, ((y + Hh) * W + x) * 4]) for (let c = 0; c < 4; c++) assert.equal(p1[o + c], p0[o + c], `(${x},${y})`);
    }
    const entry = a.extensions[EPIC_LIGHTMAP_TEXTURES].lightmaps[0], d0 = new Float32Array(5), d1 = new Float32Array(5);
    for (let y = 0; y < Hh; y++) for (let x = 0; x < 128; x++) {
      if (!coveredBy(x, y)) continue;
      const o = (y * W + x) * 4, o1 = ((y + Hh) * W + x) * 4;
      decodeTexel(p0, o, p0[o1 + 3], entry, d0); decodeTexel(p1, o, p1[o1 + 3], entry, d1);
      for (let c = 0; c < 3; c++) assert.ok(Math.abs(d1[c] - d0[c]) <= 1e-5 * d0[c] + 1e-9, `(${x},${y}) ${d0[c]} -> ${d1[c]}`);
    }
    // dilation: right of E (alpha 160) the padding was the background (alpha 128): within 8 texels it is E's now,
    // beyond it is left alone
    assert.equal(p0[(45 * W + 33) * 4 + 3], 128);
    assert.equal(p1[(45 * W + 33) * 4 + 3], 160);
    assert.equal(p1[(45 * W + 39) * 4 + 3], 160);
    assert.equal(p1[(45 * W + 40) * 4 + 3], 128);
    // a WEBSHIP_OIDN that points nowhere is an error, not a silent dilation-only run
    process.env.WEBSHIP_OIDN = path.join(dir0, 'missing.exe');
    try { assert.throws(() => findOidn(), /missing file/); } finally { delete process.env.WEBSHIP_OIDN; }
  } finally {
    fs.rmSync(dir, { recursive: true, force: true }); fs.rmSync(dir0, { recursive: true, force: true });
  }
});

test('measurement configuration (islands on, seam guard 0.6): the thin strip skips the denoiser, kept for its seams', async () => {
  const dir0 = fs.mkdtempSync(path.join(os.tmpdir(), 'fakeisl-'));
  const { dir, res } = await runPipeline(fakeOidn(dir0), { islands: true, guardSeam: 0.6 });
  try {
    // islands: one per node; F (32x2) is under 4x4 and skips the denoiser. Guard: C is tiny, F seam-dominated (every
    // texel of a 2-texel strip touches an uncovered one), which the seam rule catches before 'unjudged'
    assert.equal(res.atlases[0].islands.islands, 6);
    assert.equal(res.atlases[0].islands.small, 1);
    assert.equal(res.atlases[0].islands.smallTexels, 64);
    assert.deepEqual(res.atlases[0].kept.map(k => [k.e, k.reason]).sort(), [[ENTRY.C, 'tiny'], [ENTRY.F, 'seams']]);
    // the same configuration from the command line
    const proj = path.join(dir, 'proj'), three = path.join(proj, 'WebShip', 'three');
    fs.mkdirSync(three, { recursive: true });
    await buildGlb(path.join(three, 'scene.glb'));
    const r = spawnSync(process.execPath, [TOOL, proj, '--islands', '--guard-seam', '0.6'], { encoding: 'utf8',
      env: { ...process.env, WEBSHIP_OIDN: fakeOidn(dir0) } });
    assert.equal(r.status, 0, r.stdout + r.stderr);
    assert.match(r.stdout, /6 islands, 1 under 4x4 kept as baked \(64 texels\); kept 2 of 6 entries \(0 noisier, 1 seams, 1 tiny, 0 unjudged\)/);
    // and the defaults: no island skipped, F unjudged
    const d = spawnSync(process.execPath, [TOOL, proj], { encoding: 'utf8', env: { ...process.env, WEBSHIP_OIDN: fakeOidn(dir0) } });
    assert.match(d.stdout, /6 islands, 0 under 4x4 kept as baked \(0 texels\); kept 2 of 6 entries \(0 noisier, 0 seams, 1 tiny, 1 unjudged\)/);
  } finally { fs.rmSync(dir, { recursive: true, force: true }); fs.rmSync(dir0, { recursive: true, force: true }); }
});

test('pipeline without a denoiser: dilation only', async () => {
  const { dir, res } = await runPipeline(null);
  try {
    assert.equal(res.atlases[0].filter, null);
    assert.ok(res.atlases[0].dilated > 0);
  } finally { fs.rmSync(dir, { recursive: true, force: true }); }
});

const real = process.env.WEBSHIP_OIDN ? null : findOidn();
test('pipeline with Open Image Denoise: the noisy node gets quieter, the flat one stays flat', { skip: real ? false : 'no oidnDenoise installed' }, async () => {
  const { dir, src, dst, res } = await runPipeline(real);
  try {
    assert.equal(res.atlases[0].filter, 'RTLightmap');
    const before = await audit({ glbPath: src, log: () => {} }), after = await audit({ glbPath: dst, log: () => {} });
    const by = (r, n) => r.nodes.find(x => x.node === n);
    assert.ok(by(after, 'B').noise < 0.5 * by(before, 'B').noise, `B noise ${by(before, 'B').noise} -> ${by(after, 'B').noise}`);
    assert.ok(by(after, 'E').noise <= 0.01, `E noise ${by(after, 'E').noise}`);
    // the guard (defaults): the tiny C and the unjudgeable strip F kept as baked, B denoised. D (constant 4x4 blocks)
    // may be kept as 'noisier': smoothing a blocky chart raises the median 3x3 statistic (it did with OIDN 2.5.1 CPU)
    const kept = new Map(res.atlases[0].kept.map(k => [k.e, k.reason]));
    assert.equal(kept.get(ENTRY.C), 'tiny');
    assert.equal(kept.get(ENTRY.F), 'unjudged');
    assert.ok(!kept.has(ENTRY.B) && !kept.has(ENTRY.E) && !kept.has(ENTRY.A), `kept ${[...kept]}`);
    assert.ok(!kept.has(ENTRY.D) || kept.get(ENTRY.D) === 'noisier');
    const p0 = await pixels(src), p1 = await pixels(dst), entry = parseGlb(fs.readFileSync(src)).json.extensions[EPIC_LIGHTMAP_TEXTURES].lightmaps[0];
    const d0 = new Float32Array(5), d1 = new Float32Array(5), Hh = H / 2;
    for (let y = 32; y < 34; y++) for (let x = 32; x < 64; x++) {
      const o = (y * W + x) * 4, o1 = ((y + Hh) * W + x) * 4;
      decodeTexel(p0, o, p0[o1 + 3], entry, d0); decodeTexel(p1, o, p1[o1 + 3], entry, d1);
      for (let c = 0; c < 3; c++) assert.ok(Math.abs(d1[c] - d0[c]) <= 1e-5 * d0[c] + 1e-9, `F (${x},${y}) ${d0[c]} -> ${d1[c]}`);
    }
    console.log(`  B noise ${by(before, 'B').noise} -> ${by(after, 'B').noise}, E ${by(before, 'E').noise} -> ${by(after, 'E').noise}, ` +
      `D blockiness ${by(before, 'D').blockiness} -> ${by(after, 'D').blockiness}`);
  } finally { fs.rmSync(dir, { recursive: true, force: true }); }
});

test('pipeline with a denoiser returning NaN, infinite and negative values: finite output, guard on and off', async () => {
  const dir0 = fs.mkdtempSync(path.join(os.tmpdir(), 'fakenan-'));
  try {
    for (const guard of [true, false]) {
      const { dir, dst, res } = await runPipeline(fakeOidn(dir0, 'nan'), { guard });
      try {
        assert.equal(res.atlases[0].filter, 'RTLightmap');
        const p1 = await pixels(dst), entry = parseGlb(fs.readFileSync(dst)).json.extensions[EPIC_LIGHTMAP_TEXTURES].lightmaps[0];
        const d = new Float32Array(5), Hh = H / 2;
        for (let y = 0; y < Hh; y++) for (let x = 0; x < W; x++) if (coveredBy(x, y)) {
          decodeTexel(p1, (y * W + x) * 4, p1[((y + Hh) * W + x) * 4 + 3], entry, d);
          for (let c = 0; c < 3; c++) assert.ok(Number.isFinite(d[c]) && d[c] >= 0, `(${x},${y}) ${d[c]}`);
        }
        if (!guard) assert.equal(res.atlases[0].kept.length, 0);
      } finally { fs.rmSync(dir, { recursive: true, force: true }); }
    }
  } finally { fs.rmSync(dir0, { recursive: true, force: true }); }
});

test('islands: 8-connected, one entry at a time', () => {
  const W2 = 6, H2 = 4, o = Int32Array.from([
    0, 0, -1, 1, 1, -1,
    -1, 0, -1, -1, 1, -1,
    -1, -1, 0, -1, -1, 2,
    0, -1, -1, 2, 2, -1,
  ]);
  const { id, list } = islands(o, W2, H2);
  // entry 0: (0,0)(1,0)(1,1) and (2,2) touch diagonally -> one island; (0,3) alone. Entry 1: one. Entry 2: (5,2) and
  // (3,3)(4,3) touch diagonally -> one
  assert.equal(list.length, 4);
  assert.equal(id[0], id[2 * W2 + 2]);
  assert.notEqual(id[0], id[3 * W2]);
  assert.equal(id[2 * W2 + 5], id[3 * W2 + 3]);
  assert.deepEqual(list.map(i => [i.e, i.count]).sort(), [[0, 1], [0, 4], [1, 3], [2, 3]]);
});

test('rebuildGlb: two images of different new sizes and the views after them move, aligned, bytes intact', () => {
  // buffer: img0 (10 bytes) | v1 floats (8) | img2 (20) | v3 (12) | a meshopt-like range on buffer 0 (8), unaligned gaps
  const parts = [[0, 10], [16, 8], [24, 20], [48, 12], [64, 8]];
  const bin = Buffer.alloc(72);
  for (let i = 0; i < bin.length; i++) bin[i] = (i * 37 + 11) & 255;
  const json = {
    asset: { version: '2.0' }, buffers: [{ byteLength: 72 }],
    bufferViews: parts.slice(0, 4).map(([o, l]) => ({ buffer: 0, byteOffset: o, byteLength: l })),
    images: [{ bufferView: 0, mimeType: 'image/png' }, { bufferView: 2, mimeType: 'image/png' }],
    extensions: { X_ranges: { fallback: { buffer: 0, byteOffset: 64, byteLength: 8 } } },
  };
  const img0 = Buffer.from(Array.from({ length: 37 }, (_, i) => 200 - i)), img2 = Buffer.from([1, 2, 3]);
  const out = rebuildGlb(JSON.parse(JSON.stringify(json)), bin, new Map([[0, img0], [2, img2]]));
  const { json: j, bin: b } = parseGlb(out);
  const view = v => b.subarray(v.byteOffset || 0, (v.byteOffset || 0) + v.byteLength);
  assert.deepEqual([...view(j.bufferViews[0])], [...img0]);
  assert.deepEqual([...view(j.bufferViews[2])], [...img2]);
  for (const [k, [o, l]] of [[1, parts[1]], [3, parts[3]]]) {
    assert.deepEqual([...view(j.bufferViews[k])], [...bin.subarray(o, o + l)], `view ${k}`);
    assert.equal((j.bufferViews[k].byteOffset - o) % 16, 0, `view ${k} alignment`);
  }
  const fb = j.extensions.X_ranges.fallback;
  assert.deepEqual([...view(fb)], [...bin.subarray(64, 72)]);
  assert.equal((fb.byteOffset - 64) % 16, 0);
  assert.equal(j.buffers[0].byteLength, b.length - ((4 - (j.buffers[0].byteLength % 4)) % 4));
});

test('CLI: a second run starts again from scene_raw.glb and writes the same bytes; --restore puts the export back', async () => {
  const proj = fs.mkdtempSync(path.join(os.tmpdir(), 'denoisecli-'));
  try {
    const three = path.join(proj, 'WebShip', 'three'), glb = path.join(three, 'scene.glb'), raw = path.join(three, 'scene_raw.glb');
    fs.mkdirSync(three, { recursive: true });
    await buildGlb(glb);
    const exported = fs.readFileSync(glb);
    const env = { ...process.env, WEBSHIP_OIDN: fakeOidn(proj) };
    const run = (...a) => {
      const r = spawnSync(process.execPath, [TOOL, proj, ...a], { encoding: 'utf8', env });
      assert.equal(r.status, 0, r.stdout + r.stderr);
      return r.stdout;
    };
    // the marker's time is the only difference between two runs
    const strip = f => { const { json, bin } = parseGlb(fs.readFileSync(f)); delete json.asset.extras.webship_denoise.time; return [JSON.stringify(json), bin]; };
    const out1 = run();
    assert.match(out1, /WEBSHIP_DENOISE PASS 1 atlases, RTLightmap, kept 2 entries of 6 as baked/);   // C tiny, F unjudged
    assert.deepEqual(fs.readFileSync(raw), exported);
    const first = strip(glb);
    assert.match(run(), /re-run: from the raw copy/);
    const second = strip(glb);
    assert.equal(second[0], first[0]);
    assert.ok(second[1].equals(first[1]), 'binary chunk differs between runs');
    assert.deepEqual(fs.readFileSync(raw), exported);
    assert.match(run('--restore'), /WEBSHIP_DENOISE PASS restored/);
    assert.deepEqual(fs.readFileSync(glb), exported);
    assert.match(run('--restore'), /nothing to restore/);
    // a WEBSHIP_OIDN pointing nowhere fails the step
    const r = spawnSync(process.execPath, [TOOL, proj], { encoding: 'utf8', env: { ...env, WEBSHIP_OIDN: path.join(proj, 'nope.exe') } });
    assert.equal(r.status, 1);
    assert.match(r.stdout, /WEBSHIP_DENOISE FAIL WEBSHIP_OIDN points at a missing file/);
  } finally { fs.rmSync(proj, { recursive: true, force: true }); }
});
