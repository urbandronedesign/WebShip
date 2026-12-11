// node --test tests/ : the directional lightmap decode (viewer/lightmap_decode.js) against a port of the engine's own
// encoder. Bake side = GPULightmass: LightmapEncoding.ush (SHBasisFunctionFloat, FL2SHAndCorrection,
// FinalizeLightmapSH: diffuse conv, correction, .yzwx) + LightmapEncoding.cpp (ConvertToLightSample: coefficient 1 =
// SH.xyz / (SH.w / 0.282095); QuantizeLightSamples: 8 bits over the lightmap's min / max, w forced to 0.282095).
// Decode side = LightmapCommon.ush GetLightMapColorHQ: Directionality = max(0, dot(SH, float4(WorldNormal.yzx, 1))).
import test from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from 'three';
import { decodeTexel, DECODE_GLSL, LOG_BLACK_POINT, SH_DC, DIRECTIONALITY_OFF } from '../viewer/lightmap_decode.js';
import { makeMaterial, LM_OPTS } from '../viewer/lightmap.js';

const ue = g => [g[0], g[2], g[1]];                    // glTF (x, y, z) -> UE (X, Y, Z) = (x, z, y)
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const norm = v => { const l = Math.hypot(...v); return v.map(x => x / l); };
const basis = v => [0.282095, -0.488603 * v[1], 0.488603 * v[2], -0.488603 * v[0]];   // SHBasisFunctionFloat
const CONV = basis([2 / 3, 2 / 3, 2 / 3]);

// lights: [{ lum, dir (glTF, towards the light) }] on a surface of geometric normal nGeom (glTF).
// Returns what the lightmap stores: ColorScale (folded into coefficient 0's L) and coefficient 1's rgb, unquantised.
function bake(lights, nGeom) {
  const sh = [0, 0, 0, 0];
  let correction = 0;
  for (const { lum, dir } of lights) {
    const d = ue(norm(dir)), tz = dot(d, ue(nGeom));
    if (tz <= 0) continue;
    basis(d).forEach((b, i) => { sh[i] += lum * b; });
    const t = basis([0, 0, tz]);
    correction += lum * (t[0] * CONV[0] + t[1] * CONV[1] + t[2] * CONV[2] + t[3] * CONV[3]);
  }
  const s = sh.map((v, i) => v * CONV[i] / Math.max(1e-4, correction));
  const enc = [s[1], s[2], s[3], s[0]];               // .yzwx
  const dirLuma0 = enc[3] / SH_DC;
  return { colorScale: dirLuma0, coef1: enc.slice(0, 3).map(v => v / Math.max(1e-4, dirLuma0)) };
}

// one texel: coefficient 0 fixed (L = 1 after decode, UVW = 1), coefficient 1 quantised over [lo, hi]
const LO = -0.6, HI = 0.6;
function texel(coef1) {
  const lm = {
    lightmapScale: [1, 1, 1, 1], lightmapAdd: [0, 0, 0, Math.log2(1 + LOG_BLACK_POINT)],
    lightmapScale1: [HI - LO, HI - LO, HI - LO, 0], lightmapAdd1: [LO, LO, LO, SH_DC],
  };
  // LogL: lm0.w + lm1.w / 255 - 0.5 / 255 = 0 -> lm0.w = 0, lm1.w = 0.5
  const lm0 = [1, 1, 1, 0], lm1 = [...coef1.map(v => Math.round((v - LO) / (HI - LO) * 255) / 255), 0.5];
  return { lm, lm0, lm1 };
}

const CASES = [
  { name: 'sun along the normal', nGeom: [0, 1, 0], lights: [{ lum: 5, dir: [0, 1, 0] }] },
  { name: 'low sun', nGeom: [0, 1, 0], lights: [{ lum: 5, dir: [0.9, 0.3, 0.2] }] },
  { name: 'wall, two lights', nGeom: [0, 0, 1], lights: [{ lum: 2, dir: [0.5, 0.4, 0.7] }, { lum: 1, dir: [-0.6, -0.2, 0.5] }] },
  { name: 'sky hemisphere', nGeom: [1, 0, 0], lights: Array.from({ length: 64 }, (_, i) => {
    const u = (i + 0.5) / 64, phi = i * 2.399963;     // cosine-weighted (Fibonacci) around +x
    const r = Math.sqrt(u), z = Math.sqrt(1 - u);
    return { lum: 1, dir: [z, r * Math.cos(phi), r * Math.sin(phi)] };
  }) },
];

test('directional decode = the engine formula, normal swizzled glTF -> UE', () => {
  for (const c of CASES) {
    const { coef1 } = bake(c.lights, c.nGeom);
    const { lm, lm0, lm1 } = texel(coef1);
    for (const n of [c.nGeom, norm([0.3, 0.8, -0.5]), norm([-0.7, 0.1, 0.7]), norm([0.2, -0.9, 0.4])]) {
      const got = decodeTexel(lm0, lm1, lm, n)[0];
      // the engine, written out in UE's frame: SH = Lightmap1 * Scale[1] + Add[1]; dot(SH, (N.yzx, 1))
      const sh = [0, 1, 2, 3].map(i => lm1[i] * lm.lightmapScale1[i] + lm.lightmapAdd1[i]);
      const N = ue(n);
      const want = Math.max(0, sh[0] * N[1] + sh[1] * N[2] + sh[2] * N[0] + sh[3]) * Math.PI;
      assert.ok(Math.abs(got - want) < 1e-9, `${c.name}: ${got} vs ${want}`);
      // and against the unquantised bake (8-bit coefficient 1 over a 1.2 range: < 0.003 per channel)
      const exact = Math.max(0, dot(coef1, [N[1], N[2], N[0]]) + SH_DC) * Math.PI;
      assert.ok(Math.abs(got - exact) < 0.01, `${c.name}: ${got} vs unquantised ${exact}`);
    }
    // constant: no normal, or no coefficient 1 in the entry
    assert.ok(Math.abs(decodeTexel(lm0, lm1, lm)[0] - DIRECTIONALITY_OFF * Math.PI) < 1e-9);
    const { lightmapScale1, lightmapAdd1, ...lm0only } = lm;
    assert.ok(Math.abs(decodeTexel(lm0, lm1, lm0only, c.nGeom)[0] - DIRECTIONALITY_OFF * Math.PI) < 1e-9);
  }
});

test('at the geometric normal, directional x ColorScale = 1 (the baked irradiance); the constant 0.6 is not', () => {
  for (const c of CASES) {
    const { colorScale, coef1 } = bake(c.lights, c.nGeom);
    const N = ue(c.nGeom);
    const directionality = dot(coef1, [N[1], N[2], N[0]]) + SH_DC;
    assert.ok(Math.abs(colorScale * directionality - 1) < 1e-6, `${c.name}: ${colorScale * directionality}`);
    // today's result relative to the directional one: 0.6 * ColorScale (logged for the docs)
    console.log(`  ${c.name}: constant / directional at the geometric normal = ${(DIRECTIONALITY_OFF * colorScale).toFixed(3)}`);
  }
});

test('GLSL decode: the engine expression, constants, and the shading normal', () => {
  assert.match(DECODE_GLSL, /vec4 lmSH = lm1 \* uLmScale1 \+ uLmAdd1;/);
  assert.match(DECODE_GLSL, /float lmDir = max\( 0\.0, dot\( lmSH, vec4\( lmN\.zyx, 1\.0 \) \) \);/);
  assert.match(DECODE_GLSL, /lmN = inverseTransformDirection\( normal, viewMatrix \)/);
  assert.match(DECODE_GLSL, /exp2\( lmLogL \) - 0\.01858136/);
  assert.match(DECODE_GLSL, /float lmDir = 0\.6;/);
  assert.match(DECODE_GLSL, /lmL \* lmDir \* lmUVW \* PI/);

  // the patched physical shader: the decode runs after normal_fragment_maps (`normal` = the perturbed normal)
  const lm = { coordinateScaleBias: [1, 1, 0, 0], lightmapScale: [1, 1, 1, 1], lightmapAdd: [0, 0, 0, 0],
               lightmapScale1: [1, 1, 1, 0], lightmapAdd1: [-0.5, -0.5, -0.5, SH_DC], texture: { index: 0 } };
  for (const directional of [true, false]) {
    LM_OPTS.directional = directional;
    const mat = makeMaterial(new THREE.MeshStandardMaterial({ normalMap: new THREE.Texture() }), new THREE.Texture(), lm,
                             `t${directional}`, null);
    const shader = { uniforms: {}, vertexShader: THREE.ShaderLib.physical.vertexShader,
                     fragmentShader: THREE.ShaderLib.physical.fragmentShader };
    mat.onBeforeCompile(shader);
    const fs = shader.fragmentShader;
    assert.ok(fs.indexOf('#include <normal_fragment_maps>') < fs.indexOf('vec4 lmSH'));
    assert.equal('WS_DIR_LM' in (mat.defines || {}), directional);
    assert.equal(!!shader.uniforms.uLmScale1, directional);
  }
  LM_OPTS.directional = true;
});
