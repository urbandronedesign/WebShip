// node --test tests/ : screen-space reflections on the desktop WebGL path (viewer/ssr.js): the switches per tier, the fade
// and blend weights, the screen clip and hit test of the march, the ACES inverse of the history pass against three's own
// curve, the shader wiring (an SSR material is the ?ssr=0 material plus the march, nothing else), and the three.js
// internals the pipeline leans on.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import * as THREE from 'three';
import { ssrOptions, SSR_OPTS, SSR_MARCH, SSR_ROUGH, roughFade, edgeFade, facingFade, distanceFade, hitConfidence, blendRadiance,
  coneLod, screenClip, crosses, thickness, linearDepth, acesForward, acesInverse, ACES_IN, ACES_OUT, ssrDefines, patchSsr,
  SPEC_OCC_LINE, SSR_PARS_GLSL, ssrWanted, marchSteps, ign, precisionFade, planarity, edgeDepthFade, nearFade } from '../viewer/ssr.js';
import { SPEC_OCC_GLSL } from '../viewer/lightmap_decode.js';

const near = (a, b, e = 1e-6) => assert.ok(Math.abs(a - b) < e, `${a} vs ${b}`);

test('switches: on for the desktop tier, off for the Quest tier, ?ssr forces, WebGPU never; ?ssrq=half', () => {
  assert.equal(ssrOptions(null, null, { tier: 'hd' }).on, true);
  assert.equal(ssrOptions(null, null, { tier: 'quest' }).on, false);
  assert.equal(ssrOptions('1', null, { tier: 'quest' }).on, true, '?ssr=1 forces it on, also on the Quest tier');
  assert.equal(ssrOptions('0', null, { tier: 'hd' }).on, false);
  assert.equal(ssrOptions('1', null, { tier: 'hd', webgpu: true }).on, false, '?post= keeps its own SSR');
  assert.equal(ssrOptions(null, 'half', { tier: 'hd' }).half, true);
  assert.equal(ssrOptions(null, 'full', { tier: 'hd' }).half, false);
  assert.equal(ssrOptions(null, null, { tier: 'hd' }).half, false, 'full by default');
  assert.equal(ssrOptions('yes', 'x', { tier: 'hd' }).on, true, 'anything else: the tier default');
  for (const o of [ssrOptions(null, null, { tier: 'hd' }), ssrOptions('0', null), ssrOptions(null, null, { tier: 'quest' })]) assert.ok(o.why);
});

test('weights: roughness fade (full below 0.3, none at 0.6), edges, facing, distance; the product is the confidence', () => {
  near(roughFade(0), 1); near(roughFade(SSR_ROUGH[0]), 1); near(roughFade(SSR_ROUGH[1]), 0); near(roughFade(1), 0);
  assert.ok(roughFade(0.45) > 0 && roughFade(0.45) < 1);
  near(edgeFade(0.5, 0.5), 1); near(edgeFade(0, 0.5), 0); near(edgeFade(0.5, 1), 0); assert.ok(edgeFade(0.04, 0.5) < 1);
  near(facingFade(-1), 1); near(facingFade(0), 1); near(facingFade(1), 0);
  near(distanceFade(0, 30), 1); near(distanceFade(30, 30), 0); near(distanceFade(17, 30), 1);
  assert.equal(hitConfidence({ hit: false, u: 0.5, v: 0.5, t: 1, len: 30, dz: -1, rough: 0 }), 0);
  near(hitConfidence({ hit: true, u: 0.5, v: 0.5, t: 1, len: 30, dz: -1, rough: 0 }), 1);
  near(hitConfidence({ hit: true, u: 0.5, v: 0.5, t: 1, len: 30, dz: -1, rough: 0.45 }), roughFade(0.45));
});

test('blend: the reflection replaces the probe by the confidence, the probe stays where it misses', () => {
  assert.deepEqual(blendRadiance([1, 2, 3], [5, 5, 5], 0), [1, 2, 3]);
  assert.deepEqual(blendRadiance([1, 2, 3], [5, 5, 5], 1), [5, 5, 5]);
  assert.deepEqual(blendRadiance([1, 1, 1], [3, 3, 3], 0.5), [2, 2, 2]);
});

test('march: the screen clip, the hit test with its thickness, the depth and the rough / grazing mip', () => {
  near(screenClip([10, 10], [110, 10], 100, 100), 0.9);
  near(screenClip([10, 10], [10, -90], 100, 100), 0.1);
  near(screenClip([10, 10], [50, 50], 100, 100), 1);
  near(screenClip([10, 10], [10, 10], 100, 100), 1, 1e-9);
  assert.ok(crosses(4.9, 5.1, 5), 'the ray went behind the front');
  assert.ok(!crosses(4.5, 4.9, 5), 'still in front');
  assert.ok(!crosses(5 + thickness(5) + 0.01, 6, 5), 'behind the surface by more than its thickness: passed behind');
  assert.ok(crosses(5.05, 5.06, 5), 'inside the thickness');
  assert.ok(thickness(20) > thickness(2));
  near(linearDepth(0, 0.05, 2000), 0.05, 1e-9); near(linearDepth(1, 0.05, 2000), 2000, 1e-6);
  near(coneLod(0, 10, 10, 1.3, 720, 6), 0);
  assert.ok(coneLod(0.5, 10, 10, 1.3, 720, 6) > coneLod(0.2, 10, 10, 1.3, 720, 6));
  near(coneLod(1, 1000, 1, 1.3, 720, 6), 6);
  assert.ok(coneLod(0, 10, 10, 1.3, 720, 6, 0.05) > 2, 'a grazing reflector blurs');
  near(coneLod(0, 10, 10, 1.3, 720, 6, 0.9), 0);
  for (const m of [SSR_MARCH.full, SSR_MARCH.half]) assert.ok(m.steps > 0 && m.refine > 0 && m.len > 0);
  assert.ok(SSR_MARCH.half.steps < SSR_MARCH.full.steps);
  assert.deepEqual(Object.keys(ssrDefines(false)).sort(), ['WS_SSR', 'WS_SSR_LEN', 'WS_SSR_MIN_STEPS', 'WS_SSR_R0', 'WS_SSR_R1', 'WS_SSR_REFINE', 'WS_SSR_STEPS', 'WS_SSR_STRIDE']);
  assert.equal(ssrDefines(true).WS_SSR_STEPS, String(SSR_MARCH.half.steps));
});

test('history pass: the ACES inverse undoes three\'s curve below its white (in gamut); the matrices are three\'s', () => {
  for (const e of [1, 7.1295]) {
    for (const c of [[0.01, 0.02, 0.03], [0.2, 0.1, 0.05], [0.05, 0.06, 0.04]].map(v => v.map(x => x / e * 2))) {
      const back = acesInverse(acesForward(c, e), e);
      c.forEach((x, i) => near(back[i], x, 1e-4 * Math.max(1, x)));
    }
  }
  // three's chunk holds the same numbers (columns, GLSL order)
  const chunk = THREE.ShaderChunk.tonemapping_pars_fragment;
  for (const m of [ACES_IN, ACES_OUT]) for (const col of m) {
    const re = new RegExp(col.map(x => x.toFixed(5).replace('.', '\\.').replace('-', '\\-\\s*')).join(',\\s*'));
    assert.match(chunk, re, `three's ACES matrix column ${col}`);
  }
  assert.match(chunk, /0\.0245786/); assert.match(chunk, /0\.983729/); assert.match(chunk, /0\.4329510/); assert.match(chunk, /0\.238081/);
  assert.match(chunk, /toneMappingExposure \/ 0\.6/);
});

test('three internals: an XR-flagged render target is tone mapped and encoded like the canvas (r186)', () => {
  const require = createRequire(import.meta.url);
  const root = path.resolve(path.dirname(require.resolve('three')), '..');
  const progs = fs.readFileSync(path.join(root, 'src/renderers/webgl/WebGLPrograms.js'), 'utf8');
  assert.match(progs, /currentRenderTarget === null \|\| currentRenderTarget\.isXRRenderTarget === true/);
  assert.match(progs, /currentRenderTarget\.isXRRenderTarget === true \? currentRenderTarget\.texture\.colorSpace/);
  const rend = fs.readFileSync(path.join(root, 'src/renderers/WebGLRenderer.js'), 'utf8');
  assert.match(rend, /material\.transparent === true && material\.side === DoubleSide && material\.forceSinglePass === false/);
  assert.match(rend, /object\.onBeforeRender\( _this, scene, camera, geometry, material, group \);[\s\S]{0,400}forceSinglePass/);
});

test('shader wiring: ?ssr=0 materials compile exactly as before; an SSR material is that text plus the march', async () => {
  const { makeMaterial } = await import('../viewer/lightmap.js');
  const tex = new THREE.Texture(), lm = { texture: { index: 0 }, coordinateScaleBias: [1, 1, 0, 0], lightmapScale: [1, 1, 1, 1], lightmapAdd: [0, 0, 0, 0] };
  const probe = { index: 0, envMap: new THREE.Texture(), box: new THREE.Box3(new THREE.Vector3(), new THREE.Vector3(1, 1, 1)), position: new THREE.Vector3() };
  const compile = m => {
    const sh = { uniforms: {}, vertexShader: THREE.ShaderLib.physical.vertexShader, fragmentShader: THREE.ShaderLib.physical.fragmentShader };
    m.onBeforeCompile(sh); return sh;
  };
  assert.equal(SPEC_OCC_GLSL.split(SPEC_OCC_LINE).length, 2, 'the probe line ssr.js replaces is lightmap_decode.js\'s');
  const sh9 = new THREE.SphericalHarmonics3().coefficients;
  const mk = (on, name) => {
    Object.assign(SSR_OPTS, { on, half: false });
    const src = new THREE.MeshStandardMaterial({ name, roughness: 0.2 });
    try { return [makeMaterial(src, tex, lm, 0, probe), makeMaterial(src, null, null, -1, probe, { id: 'ssr-' + name, sh: sh9 })]; }
    finally { Object.assign(SSR_OPTS, { on: false, half: false }); }
  };
  const off = mk(false, 'ssr_off'), on = mk(true, 'ssr_on');
  off.forEach((m, i) => {
    const a = compile(m), b = compile(on[i]);
    assert.doesNotMatch(a.fragmentShader, /wsSsr|WS_SSR/, 'no trace of the march with ?ssr=0');
    assert.ok(!('uWsSsrOn' in a.uniforms));
    assert.ok(!/ssr/.test(m.customProgramCacheKey()));
    assert.ok(!Object.keys(m.defines || {}).some(k => k.startsWith('WS_SSR')));
    assert.equal(b.fragmentShader, patchSsr(a.fragmentShader), 'SSR = the same text + the march');
    assert.ok(b.fragmentShader.includes(SSR_PARS_GLSL));
    assert.ok('uWsSsrOn' in b.uniforms && 'uWsSsrHist' in b.uniforms);
    assert.match(on[i].customProgramCacheKey(), /-ssr$/);
    assert.equal(on[i].defines.WS_SSR_STEPS, String(SSR_MARCH.full.steps));
    assert.equal(a.vertexShader, b.vertexShader);
  });
  assert.throws(() => patchSsr('void main() {}'), /specular-occlusion line/);
  assert.equal(ssrWanted({ on: true, foliage: true }), false, 'foliage never marches');
  assert.equal(ssrWanted({ on: true, foliage: false }), true);
  assert.equal(ssrWanted({ on: false, foliage: false }), false);
});

test('artefact guards: steps follow the ray on screen, a stable per-pixel start, soft confidence on depth gap / edges / contact', () => {
  const m = SSR_MARCH.full;
  assert.equal(marchSteps(10, m), m.minSteps, 'a short ray: the minimum');
  assert.equal(marchSteps(m.stride * 30, m), 30, 'one step per stride');
  assert.equal(marchSteps(1e5, m), m.steps, 'capped');
  // interleaved gradient noise: in (0, 1), stable, neighbours differ, roughly uniform
  const v = [];
  for (let y = 0; y < 64; y++) for (let x = 0; x < 64; x++) v.push(ign(x + 0.5, y + 0.5));
  assert.ok(v.every(x => x >= 0 && x < 1));
  assert.equal(ign(10.5, 20.5), ign(10.5, 20.5));
  assert.notEqual(ign(10.5, 20.5), ign(11.5, 20.5));
  const mean = v.reduce((a, b) => a + b, 0) / v.length;
  near(mean, 0.5, 0.03);
  const hist = [0, 0, 0, 0]; v.forEach(x => hist[Math.floor(x * 4)]++);
  hist.forEach(h => assert.ok(Math.abs(h - v.length / 4) < v.length * 0.05, `bins ${hist}`));
  // the depth gap the bisection left: none = sure, a thickness = gone, smooth between
  near(precisionFade(0, 0.1), 1); near(precisionFade(0.1, 0.1), 0);
  const p = precisionFade(0.05, 0.1); assert.ok(p > 0 && p < 1);
  // 1 / depth is linear on screen for a plane: a slanted floor (depth 2, 4 = 1 / 0.5, 1 / 0.25 ...) is flat
  near(planarity(1 / 0.6, 1 / 0.5, 1 / 0.4, 2, 2), 0, 1e-9);
  near(edgeDepthFade(planarity(1 / 0.6, 1 / 0.5, 1 / 0.4, 2, 2)), 1);
  // a blade at 2 m in front of a floor at 8 m: an edge, faded out
  assert.ok(planarity(8, 2, 8, 2, 2) > 1); near(edgeDepthFade(planarity(8, 2, 8, 2, 2)), 0);
  // a hit right beside where the ray left the surface: faded; far enough: kept
  near(nearFade(0), 0); near(nearFade(50), 1); assert.ok(nearFade(5) > 0 && nearFade(5) < 1);
});
