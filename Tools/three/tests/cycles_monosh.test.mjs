// node --test tests/ : C4, Cycles lightmaps as MonoSH (Docs/PLAN_BLENDER_BAKE.md C4, 6e item 6). The bake writes, per
// texel, E(n0) (the colour atlas) and d, k = 1 + d . n0 (WSLM_<n>_dir.exr) so that E(n) = E(n0) (1 + d . n) / k;
// cycles_lightmaps.mjs encodeDirAtlas puts it into Unreal's HQ coefficient 1. Checked against the VIEWER's own decode
// (lightmap_decode.js decodeTexel, bytes read as the sRGB texture gives them), at the geometric normal and tilted,
// plus the reconstruction modes and SH specular's JS twins.
import test from 'node:test';
import assert from 'node:assert/strict';
import { encodeDirAtlas, encodeAtlas } from '../cycles_lightmaps.mjs';
import { decodeTexel, exportedTexel, coef1, hasDirectional, SH_DC, dirLinear, dirNonLinear, lmDirParam, lmDirMode,
  shSpecOptions, shSpecProbeFactor, DECODE_GLSL, SH_SPEC_GLSL, LM_OPTS } from '../viewer/lightmap_decode.js';
import { bicubicChunk } from '../viewer/lightmap_bicubic.js';

let seed = 7;
const rnd = () => ((seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648);
const norm = v => { const m = Math.hypot(...v); return v.map(x => x / m); };
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const luma = c => 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
const b2g = v => [v[0], v[2], -v[1]];          // Blender world -> glTF

// a texel of an encoded atlas through the viewer's decode at glTF normal n (three's irradiance / PI)
function viewer(enc, t, n) {
  const N = enc.width * enc.height / 2;
  const top = enc.px.subarray(4 * t, 4 * t + 4), bot = enc.px.subarray(4 * (t + N), 4 * (t + N) + 4);
  return decodeTexel(exportedTexel(top), exportedTexel(bot), enc.entry, n).map(v => v / Math.PI);
}

function fixture(W, H) {
  const rgb = new Float32Array(W * H * 3), dir = new Float32Array(W * H * 4), n0s = [];
  for (let t = 0; t < W * H; t++) {
    const L = 10 ** (-1.5 + 2.5 * rnd());
    const hue = [0.6 + 0.4 * rnd(), 0.7 + 0.3 * rnd(), 0.6 + 0.6 * rnd()];
    const k0 = L / luma(hue);
    hue.forEach((h, c) => { rgb[3 * t + c] = h * k0; });
    const n0 = norm([rnd() - 0.5, rnd() - 0.5, rnd() - 0.5]);            // Blender frame
    const d = [3 * (rnd() - 0.5), 3 * (rnd() - 0.5), 3 * (rnd() - 0.5)];
    const k = 1 + dot(d, n0);
    if (k < 0.3) { d.fill(0); }
    dir.set([...d, 1 + dot(d, n0)], 4 * t);
    n0s.push(n0);
  }
  return { rgb, dir, n0s };
}

test('encodeDirAtlas -> the viewer decode at the geometric normal = E(n0) x gain (the baked value, no 0.6)', () => {
  const W = 32, H = 32, gain = 3.14, { rgb, dir, n0s } = fixture(W, H);
  const enc = encodeDirAtlas(rgb, dir, W, H, gain);
  assert.ok(hasDirectional(enc.entry), 'the entry carries coefficient 1');
  assert.equal(coef1(enc.entry).add[3], SH_DC);
  let worst = 0, n = 0;
  for (let t = 0; t < W * H; t++) {
    const got = viewer(enc, t, b2g(n0s[t]));
    const want = [0, 1, 2].map(c => rgb[3 * t + c] * gain);
    if (enc.clip.sh > 0.01) break;
    const e = Math.abs(luma(got) - luma(want)) / luma(want);
    worst = Math.max(worst, e); n++;
  }
  assert.ok(n === W * H, 'every texel checked');
  // 8-bit SH over the atlas range + the HQ quantisation: a few percent where |d| is large
  assert.ok(worst < 0.04, `worst relative error ${worst}`);
});

test('encodeDirAtlas -> the viewer decode at a tilted normal = E(n0) (1 + d . n) / k', () => {
  const W = 32, H = 32, { rgb, dir, n0s } = fixture(W, H);
  const enc = encodeDirAtlas(rgb, dir, W, H, 1);
  let sum = 0, cnt = 0;
  for (let t = 0; t < W * H; t++) {
    const d = [dir[4 * t], dir[4 * t + 1], dir[4 * t + 2]], k = dir[4 * t + 3];
    const n = norm(n0s[t].map(v => v + 0.4 * (rnd() - 0.5)));
    const lin = (1 + dot(d, n)) / k;
    if (lin < 0.2) continue;                                       // the decode clamps at 0; keep clear of it
    const want = luma([0, 1, 2].map(c => rgb[3 * t + c])) * lin;
    sum += Math.abs(luma(viewer(enc, t, b2g(n))) - want) / want; cnt++;
  }
  assert.ok(cnt > 500 && sum / cnt < 0.02, `mean relative error ${sum / cnt} over ${cnt}`);
});

test('a direction of 0 decodes like C3 (constant colour), and the C3 encode keeps 0.6', () => {
  const W = 4, H = 4, rgb = new Float32Array(W * H * 3).fill(0.5), dir = new Float32Array(W * H * 4);
  for (let t = 0; t < W * H; t++) dir[4 * t + 3] = 1;
  const a = encodeDirAtlas(rgb, dir, W, H, 1), b = encodeAtlas(rgb, W, H, 1);
  for (const n of [[0, 1, 0], [1, 0, 0], norm([1, 1, 1])]) {
    assert.ok(Math.abs(luma(viewer(a, 5, n)) - 0.5) < 0.01);
    assert.ok(Math.abs(luma(viewer(b, 5, null)) - 0.5) < 0.01);
  }
});

test('reconstruction modes: linear, geometric and non-linear agree at the geometric normal; NL has no negative lobe', () => {
  const sh = [0.1, 0.25, -0.05, SH_DC];          // coefficient 1 decoded; d (glTF) = (sh.z, sh.y, sh.x) / SH_DC
  const n0 = [0, 1, 0];
  assert.ok(Math.abs(dirNonLinear(sh, n0, n0) - dirLinear(sh, n0)) < 1e-12);
  // the non-linear one is never negative and keeps the sign of the slope around n0
  const down = [0, -1, 0], tilt = norm([0.3, 1, 0]);
  assert.ok(dirNonLinear(sh, down, n0) >= 0);
  assert.ok(Math.sign(dirNonLinear(sh, tilt, n0) - dirNonLinear(sh, n0, n0)) === Math.sign(dirLinear(sh, tilt) - dirLinear(sh, n0)));
  assert.equal(lmDirParam(null), null);
  assert.equal(lmDirParam('0'), 'geo');
  assert.equal(lmDirParam('nl'), 'nl');
  assert.equal(lmDirParam('1'), 'n');
  assert.equal(lmDirMode({ dirMode: null, cycles: false, directional: true }), 'n');
  assert.equal(lmDirMode({ dirMode: 'nl', cycles: true, directional: true }), 'nl');
  assert.equal(lmDirMode({ dirMode: 'n', cycles: true, directional: false }), 'geo', '?dirlm=0 on a Cycles scene');
});

test('SH specular options and the probe energy split', () => {
  assert.equal(shSpecOptions('0').on, false);
  const o = shSpecOptions('0.5,0.3,0.6,0.8');
  assert.deepEqual([o.k, o.rough, o.share], [0.5, [0.3, 0.6], 0.8]);
  const def = shSpecOptions(null);
  assert.ok(def.on && def.k === 1);
  // below rough0 the probe is untouched; fully rough, the probe gives up |d| / (1 + |d|) of itself
  assert.equal(shSpecProbeFactor(0.1, 1, def), 1);
  assert.ok(Math.abs(shSpecProbeFactor(0.9, 1, def) - 0.5) < 1e-12);
});

test('GLSL: the modes and SH specular sit inside the directional branch; bicubic still rewrites the decode', () => {
  for (const s of ['WS_LM_GEO', 'WS_LM_NL', 'nonPerturbedNormal', 'WS_SH_SPEC', 'wsShShare']) assert.ok(DECODE_GLSL.includes(s), s);
  assert.ok(SH_SPEC_GLSL.includes('BRDF_GGX( wsShL, geometryViewDir, geometryNormal, material )'));
  assert.ok(/lmL \* lmUVW/.test(SH_SPEC_GLSL), 'SH specular reads the decode product (bicubic sets lmL 1, lmUVW the filtered colour)');
  const bc = bicubicChunk(DECODE_GLSL);
  assert.ok(bc.includes('wsLmBicubic( lightMap,'));
  assert.ok(bc.includes('float lmL = 1.0;'));
  assert.equal(LM_OPTS.cycles, false, 'Lightmass by default');
});
