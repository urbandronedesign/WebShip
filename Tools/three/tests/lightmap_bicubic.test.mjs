// node --test tests/ : bicubic lightmap sampling (viewer/lightmap_bicubic.js, Docs/PLAN_BLENDER_BAKE.md 6e item 2):
// the 4-tap B-spline (its JS twin) against the direct 16-texel B-spline, the clamp to the tile, the constant tiles of
// the Cycles tiny props, and the chunk rewrite of the viewer's own decode (base + lighting layers).
import test from 'node:test';
import assert from 'node:assert/strict';
import { bicubicSample, bicubicChunk, BICUBIC_GLSL, BICUBIC } from '../viewer/lightmap_bicubic.js';
import { DECODE_GLSL, layerGLSL } from '../viewer/lightmap_decode.js';

const W = 32, H = 32;                    // the whole texture: coefficient 0 = rows 0..15, coefficient 1 = rows 16..31
const bsw = x => { x = Math.abs(x); return x < 1 ? (4 - 6 * x * x + 3 * x ** 3) / 6 : x < 2 ? (2 - x) ** 3 / 6 : 0; };

// a direct B-spline over the 4 x 4 texels around (u, v) of a function img (no clamping): the reference
function direct(img, u, v) {
  const x = u * W - 0.5, y = v * H - 0.5, x0 = Math.floor(x), y0 = Math.floor(y);
  let s = [0, 0, 0, 0];
  for (let j = y0 - 1; j <= y0 + 2; j++) for (let i = x0 - 1; i <= x0 + 2; i++) {
    const w = bsw(x - i) * bsw(y - j), t = img(i, j);
    s = s.map((v, k) => v + w * t[k]);
  }
  return s;
}

test('4 bilinear taps = the 16-texel cubic B-spline (inside a tile)', () => {
  const img = (i, j) => [Math.sin(i * 0.7) + j * 0.1, Math.cos(j * 0.3), i * j * 0.01, 1];
  const sb = [1, 1, 0, 0];                              // the whole half is one tile: no clamp inside
  for (const [u, v] of [[0.31, 0.17], [0.5, 0.25], [0.123, 0.377], [0.7, 0.3]]) {
    const [c0] = bicubicSample(img, [W, H], [u, v], sb);
    const ref = direct(img, u, v);
    c0.forEach((x, k) => assert.ok(Math.abs(x - ref[k]) < 1e-9, `${u},${v} ch ${k}: ${x} vs ${ref[k]}`));
  }
});

test('a linear ramp stays linear (the B-spline reproduces linear functions)', () => {
  const img = (i, j) => [i + 0.5, j + 0.5, 0, 0];
  const [c0] = bicubicSample(img, [W, H], [0.4, 0.2], [1, 1, 0, 0]);
  assert.ok(Math.abs(c0[0] - 0.4 * W) < 1e-9 && Math.abs(c0[1] - 0.2 * H) < 1e-9, `${c0}`);
});

test('taps never leave the tile: the next tile (another placement) is not read', () => {
  // an 8 x 8 tile at texels 8..15 (x) / 0..7 (y) of the top half, value 1; everything else 100
  const img = (i, j) => (i >= 8 && i < 16 && j >= 0 && j < 8) || (i >= 8 && i < 16 && j >= 16 && j < 24) ? [1, 1, 1, 1] : [100, 100, 100, 100];
  const sb = [6 / W, 6 / (H / 2), 9 / W, 1 / (H / 2)];   // the UVs 0..1 on the inner 6 texels (one padding texel a side)
  for (const [uu, vv] of [[0, 0], [1, 1], [0, 0.5], [1, 0], [0.5, 1]]) {
    const u = uu * sb[0] + sb[2], v = (vv * sb[1] + sb[3]) * 0.5;
    const [c0, c1] = bicubicSample(img, [W, H], [u, v], sb);
    assert.ok(Math.abs(c0[0] - 1) < 1e-9 && Math.abs(c1[0] - 1) < 1e-9, `edge uv ${uu},${vv}: ${c0[0]} / ${c1[0]}`);
  }
});

test('a constant tile (tiny props: scale 0, bias = the tile centre) reads its value exactly', () => {
  const img = (i, j) => (i >= 4 && i < 8 && j >= 4 && j < 8) || (i >= 4 && i < 8 && j >= 20 && j < 24) ? [0.25, 0.5, 0.75, 0.3] : [9, 9, 9, 9];
  const sb = [0, 0, 6 / W, 6 / (H / 2)];
  const [c0, c1] = bicubicSample(img, [W, H], [sb[2], sb[3] * 0.5], sb);
  assert.deepEqual(c0.map(v => +v.toFixed(12)), [0.25, 0.5, 0.75, 0.3]);
  assert.deepEqual(c1.map(v => +v.toFixed(12)), [0.25, 0.5, 0.75, 0.3]);
});

test('the decode chunk is rewritten: base + each lighting layer, nothing else, decoding in linear light', () => {
  assert.equal(BICUBIC.on, true);
  const base = bicubicChunk(DECODE_GLSL);
  assert.match(base, /vec4 lm0 = vec4\( 0\.0 \), lm1;\s*vec3 lm0C; wsLmBicubic\( lightMap, lmUv0, uLmScaleBias, uLmScale, uLmAdd, lm0C, lm1 \);/);
  assert.match(base, /vec3 lmUVW = lm0C;/);
  assert.match(base, /float lmL = 1\.0;/);
  assert.ok(!/texture2D\( lightMap/.test(base), 'no bilinear sample of the base left');
  const lay = bicubicChunk(DECODE_GLSL + layerGLSL(0) + layerGLSL(1, { dir: true }));
  assert.equal((lay.match(/wsLmBicubic\( wsLayerMap\d, lUv, lSB, lSc, lAd, l0C, l1 \)/g) || []).length, 2, 'both layers');
  assert.equal((lay.match(/float lL = 1\.0;/g) || []).length, 2);
  assert.ok(/\* \( l0C \) \*/.test(lay), 'the layer UVW is the filtered colour');
  assert.ok(/textureSize\( t, 0 \)/.test(BICUBIC_GLSL) && (BICUBIC_GLSL.match(/wsLmTap\( t,/g) || []).length === 4 &&
    (BICUBIC_GLSL.match(/textureGrad\(/g) || []).length === 2, '4 taps x 2 coefficients');
  assert.throws(() => bicubicChunk('float x = 1.0;'), /decode changed/);
});

test('linear-light filtering: a sun edge keeps its mean (the encoded-domain blur darkens it)', async () => {
  const { bicubicDecode } = await import('../viewer/lightmap_bicubic.js');
  const { encodeTexel } = await import('../lightmap_codec.mjs');
  // an atlas whose texels encode a hard sun edge: 0.05 left, 5 right (x 1), UE HQ like cycles_lightmaps.mjs writes it
  const sc = [1, 1, 1, 12], ad = [0, 0, 0, Math.log2(0.01858136)], entry = { lightmapScale: sc, lightmapAdd: ad };
  const val = i => (i < 16 ? 0.05 : 5);
  const px = new Uint8Array(W * H * 4);
  for (let j = 0; j < H / 2; j++) for (let i = 0; i < W; i++) {
    const v = val(i), o = 4 * (j * W + i), o1 = 4 * ((j + H / 2) * W + i);
    px[o1 + 3] = encodeTexel([v, v, v], 1, entry, px, o);
  }
  const srgb = b => { const v = b / 255; return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; };
  const img = (i, j) => { const o = 4 * (j * W + i); return [srgb(px[o]), srgb(px[o + 1]), srgb(px[o + 2]), px[o + 3] / 255]; };
  let lin = 0, n = 0;
  for (let k = 0; k < 64; k++) {
    const u = (8 + 16 * k / 64) / W;
    const [c] = bicubicDecode(img, [W, H], [u, 0.2], [1, 1, 0, 0], sc, ad);
    lin += c[1]; n++;
  }
  let ref = 0;
  for (let k = 0; k < 64; k++) ref += direct((i, j) => [val(i), val(i), val(i), 0], (8 + 16 * k / 64) / W, 0.2)[1];
  // the mean across the edge stays near the true (linear) mean of the texels it covers
  // the encoded-domain blur (every texel mixed as sqrt UVW / LogL, then decoded once)
  let enc = 0;
  for (let k = 0; k < 64; k++) {
    const [a, b] = bicubicSample(img, [W, H], [(8 + 16 * k / 64) / W, 0.2], [1, 1, 0, 0]);
    const L = Math.max(2 ** ((a[3] + b[3] / 255 - 0.5 / 255) * sc[3] + ad[3]) - 0.01858136, 0);
    enc += L * a[1] * a[1];
  }
  const eLin = Math.abs(lin - ref) / ref, eEnc = Math.abs(enc - ref) / ref;
  assert.ok(eLin < 0.03 && eLin < 0.5 * eEnc, `linear light ${lin / n}, encoded ${enc / n}, true ${ref / n}`);
});
