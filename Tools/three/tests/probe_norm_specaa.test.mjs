// node --test tests/ : PLAN_BLENDER_BAKE 6e item 4 (probe normalisation by the lightmap's irradiance) and item 7 (specular
// anti-aliasing: Tokuyoshi-Kaplanyan in the material, Toksvig roughness mips at export). JS twins, options, the calibration,
// the shader wiring (off = the text as before), and the GLSL chunks compiled and run in headless Chrome against the twins.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { createRequire } from 'node:module';
import * as THREE from 'three';
import { probeNorm, probeNormOptions, PROBE_NORM, PROBE_NORM_GLSL, SO_AO_LINE, patchProbeNorm, specOcclusion, SPEC_OCC_GLSL,
  specAARoughness, specAAOptions, SPEC_AA, SPEC_AA_GLSL, SPEC_AA_THREE, specAAChunk } from '../viewer/lightmap_decode.js';
import { probeShUniform, calibrateProbeNorm } from '../viewer/probes.js';
import { SSR_OPTS, SPEC_OCC_LINE } from '../viewer/ssr.js';
import { toksvigAdd, widenRoughness, toksvigChain, unitNormals, toksvigCandidates } from '../toksvig_mips.mjs';

const near = (a, b, e = 1e-6) => assert.ok(Math.abs(a - b) < e, `${a} vs ${b}`);

test('probeNorm: the ratio clamped, the glossy exponent, the occlusion left for Lagarde, no-op without SH', () => {
  const o = { lo: 0.25, hi: 2, glossy: 0.3, rough: [0.05, 0.35] };
  near(probeNorm(1, 1, 0.8, o).f, 1); near(probeNorm(1, 1, 0.8, o).ao, 1);
  near(probeNorm(0.5, 1, 0.8, o).f, 0.5); near(probeNorm(0.5, 1, 0.8, o).ao, 1);       // rough: all of it in f
  near(probeNorm(0.1, 1, 0.8, o).f, 0.25); near(probeNorm(0.1, 1, 0.8, o).ao, 0.4);     // the clamp's rest goes to ao
  near(probeNorm(10, 1, 0.8, o).f, 2); near(probeNorm(10, 1, 0.8, o).ao, 1);
  // a mirror: ratio^0.3
  near(probeNorm(0.5, 1, 0, o).f, 0.5 ** 0.3); near(probeNorm(0.5, 1, 0, o).ao, 0.5 / 0.5 ** 0.3);
  // rough: f x Lagarde(ao) = the ratio itself (no double darkening: ao x ratio would be 0.01)
  near(probeNorm(0.1, 1, 0.9, o).f * specOcclusion(probeNorm(0.1, 1, 0.9, o).ao, 0.7, 0.9), 0.1, 2e-3);
  assert.deepEqual(probeNorm(0.3, 0, 0.5, o), { f: 1, ao: null });
});

test('probeNormOptions / specAAOptions: defaults, off, tuning', () => {
  assert.equal(probeNormOptions('0').on, false);
  assert.deepEqual([probeNormOptions(null).lo, probeNormOptions(null).hi, probeNormOptions(null).glossy], [0.25, 1, 0.3]);
  const t = probeNormOptions('0.5,4,1'); assert.deepEqual([t.on, t.lo, t.hi, t.glossy], [true, 0.5, 4, 1]);
  assert.equal(probeNormOptions('4,1').hi, 1, 'lo > hi ignored');
  assert.equal(specAAOptions('0').on, false);
  assert.deepEqual(specAAOptions(null), { on: true, sigma2: 0.5, kappa: 0.3 });
  assert.deepEqual(specAAOptions('0.15,0.2'), { on: true, sigma2: 0.15, kappa: 0.2 });
});

test('specAARoughness: flat normal = the roughness, variance widens it, capped by kappa', () => {
  const o = { sigma2: 0.5, kappa: 0.3 }, z = [0, 0, 0];
  near(specAARoughness(0.3, z, z, o), 0.3);
  const r = specAARoughness(0.1, [0.2, 0, 0], [0, 0.2, 0], o);
  near(r, Math.pow(0.1 ** 4 + 2 * 0.5 * 0.08, 0.25));
  assert.ok(r > 0.1);
  near(specAARoughness(0.0525, [5, 0, 0], z, o), Math.pow(0.0525 ** 4 + 0.3, 0.25), 1e-9);
  near(specAARoughness(1, [5, 0, 0], z, o), 1);
});

test('toksvig: the added alpha^2 from the mean normal length, the chain keeps level 0 and widens bumpy mips only', () => {
  near(toksvigAdd(1), 0); assert.ok(toksvigAdd(0.9) > toksvigAdd(0.99)); near(toksvigAdd(0.1, 0.25), 0.25);
  near(widenRoughness(0.5, 0), 0.5); assert.ok(widenRoughness(0.1, 0.05) > 0.1);
  // 8x8: roughness 0.2 everywhere; normals alternate +-45 degrees in x on the left half, flat on the right
  const W = 8, mr = new Uint8Array(W * W * 4), nm = new Uint8Array(W * W * 4);
  for (let y = 0; y < W; y++) for (let x = 0; x < W; x++) {
    const i = 4 * (y * W + x);
    mr.set([255, 51, 0, 255], i);
    const s = x < 4 ? (x % 2 ? 1 : -1) * Math.SQRT1_2 : 0, z = x < 4 ? Math.SQRT1_2 : 1;
    nm.set([Math.round((s * 0.5 + 0.5) * 255), 128, Math.round((z * 0.5 + 0.5) * 255), 255], i);
  }
  const { levels } = toksvigChain({ data: mr, width: W, height: W }, unitNormals({ data: nm, width: W, height: W }));
  assert.equal(levels.length, 4);
  assert.deepEqual(Array.from(levels[0].data), Array.from(mr), 'level 0 untouched');
  const l1 = levels[1];
  assert.ok(l1.data[1] > 60, `bumpy half widened: ${l1.data[1]}`);
  assert.ok(Math.abs(l1.data[4 * 3 + 1] - 51) <= 1, `flat half kept: ${l1.data[4 * 3 + 1]}`);
  assert.equal(l1.data[0], 255); assert.equal(l1.data[2], 0);
});

test('toksvigCandidates: one normal map, same UVs, no transform, factor 1, same aspect', () => {
  const ok = { normal: 'n1', mrTexCoord: 0, nTexCoord: 0, mrTransform: false, nTransform: false, roughnessFactor: 1, mrSize: [512, 512], nSize: [1024, 1024] };
  const c = toksvigCandidates([{ ...ok, mr: 'a' }, { ...ok, mr: 'a' }, { ...ok, mr: 'b' }, { ...ok, mr: 'b', normal: 'n2' },
    { ...ok, mr: 'c', roughnessFactor: 0.5 }, { ...ok, mr: 'd', nTexCoord: 1 }, { ...ok, mr: 'e', normal: null }, { ...ok, mr: 'f', nSize: [512, 256] }]);
  assert.deepEqual(c.get('a'), { normal: 'n1' });
  assert.match(c.get('b').skip, /different normal maps/); assert.match(c.get('c').skip, /roughnessFactor/);
  assert.match(c.get('d').skip, /UV sets/); assert.match(c.get('e').skip, /without a normal map/); assert.match(c.get('f').skip, /aspect/);
});

test('probe SH uniform: zero until calibrated, then the SH x k; calibrateProbeNorm takes the median of the readings', async () => {
  const sh = new THREE.SphericalHarmonics3(); sh.coefficients[0].set(1, 1, 1);
  const p = { sh, position: new THREE.Vector3(0, 1.2, 0), box: new THREE.Box3(new THREE.Vector3(-3, 0, -3), new THREE.Vector3(3, 3, 3)) };
  const u = probeShUniform(p);
  assert.ok(u.every(v => v.lengthSq() === 0), 'uncalibrated: zero');
  // a lightmapped floor at y = 0 under the probe; the read-back stubbed: 9 readings, irradiance = 3 x the SH's (+ one outlier)
  const floor = new THREE.Mesh(new THREE.PlaneGeometry(12, 12).rotateX(-Math.PI / 2), new THREE.MeshStandardMaterial());
  floor.geometry.setAttribute('uv1', floor.geometry.getAttribute('uv'));
  floor.updateMatrixWorld();
  const tex = new THREE.Texture(); tex.channel = 0;
  const entries = [{ mesh: floor, slot: 0, src: floor.material, tex, lm: { coordinateScaleBias: [1, 1, 0, 0], lightmapScale: [1, 1, 1, 1], lightmapAdd: [0, 0, 0, 0] } }];
  const e = new THREE.Vector3(), up = sh.getIrradianceAt(new THREE.Vector3(0, 1, 0), e).x;
  const read = (r, hits) => { const out = new Float32Array(hits.length * 3); hits.forEach((h, i) => out.fill(i === 0 ? 100 * up : 3 * up, 3 * i, 3 * i + 3)); return out; };
  const r = await calibrateProbeNorm({ renderer: null, entries, probes: [p], read });
  assert.equal(r.hits, 9);
  near(p.wsPnK, 3, 1e-4); near(u[0].x, 3, 1e-4);
});

const lm = { texture: { index: 0 }, coordinateScaleBias: [1, 1, 0, 0], lightmapScale: [1, 1, 1, 1], lightmapAdd: [0, 0, 0, 0] };
const probe = { index: 0, envMap: new THREE.Texture(), box: new THREE.Box3(new THREE.Vector3(), new THREE.Vector3(1, 1, 1)), position: new THREE.Vector3() };
const compile = m => {
  const sh = { uniforms: {}, vertexShader: THREE.ShaderLib.physical.vertexShader, fragmentShader: THREE.ShaderLib.physical.fragmentShader };
  m.onBeforeCompile(sh); return sh;
};

test('shader wiring: normalisation only on lightmapped + probe materials; off = the text as before', async () => {
  const { makeMaterial } = await import('../viewer/lightmap.js');
  const tex = new THREE.Texture(), sh9 = new THREE.SphericalHarmonics3().coefficients;
  const mk = (pn, saa, name) => {
    const was = [PROBE_NORM.on, SPEC_AA.on];
    PROBE_NORM.on = pn; SPEC_AA.on = saa;
    try {
      const src = new THREE.MeshStandardMaterial({ name, roughness: 0.2 });
      return [makeMaterial(src, tex, lm, 0, probe), makeMaterial(src, null, null, -1, probe, { id: 'pn-' + name, sh: sh9 }), makeMaterial(src, tex, lm, 0, null)];
    } finally { [PROBE_NORM.on, SPEC_AA.on] = was; }
  };
  const off = mk(false, false, 'off'), pn = mk(true, false, 'pn'), saa = mk(false, true, 'saa');
  const [a, b] = [compile(off[0]), compile(pn[0])];
  assert.doesNotMatch(a.fragmentShader, /wsProbeSh|pnRaw|uWsSpecAA/, '?probenorm=0&specaa=0: no trace');
  assert.ok(a.fragmentShader.includes('#include <lights_physical_fragment>'));
  assert.equal(b.fragmentShader, patchProbeNorm(a.fragmentShader.replace('#include <common>', '#include <common>\nuniform vec3 wsProbeSh[ 9 ];\nuniform vec3 uWsPn;\nuniform vec2 uWsPnR;')));
  assert.ok('wsProbeSh' in b.uniforms && 'uWsPn' in b.uniforms && b.uniforms.wsProbeSh.value === probeShUniform(probe));
  assert.match(pn[0].customProgramCacheKey(), /-pn/);
  // the SH material (no lightmap: ratio 1 by construction) and the probe-less one: not compiled in
  for (const m of [pn[1], pn[2]]) assert.doesNotMatch(compile(m).fragmentShader, /pnRaw/);
  // the probe line SSR replaces is still there exactly once after the patch
  assert.equal(b.fragmentShader.split(SPEC_OCC_LINE).length, 2);
  const s = compile(saa[0]);
  assert.ok(!s.fragmentShader.includes('#include <lights_physical_fragment>') && s.fragmentShader.includes('saaVar'));
  assert.ok(!s.fragmentShader.includes(SPEC_AA_THREE), 'three\'s geometric term replaced');
  assert.match(saa[2].customProgramCacheKey(), /-saa/);
  assert.equal(specAAChunk(THREE.ShaderChunk.lights_physical_fragment).split(SPEC_AA_GLSL).length, 2);
  assert.ok(SPEC_OCC_GLSL.includes(SO_AO_LINE));
  assert.ok(!SSR_OPTS.on);
});

function chrome() {
  const c = [process.env.CHROME_PATH, 'C:/Program Files/Google/Chrome/Application/chrome.exe', 'C:/Program Files (x86)/Google/Chrome/Application/chrome.exe'];
  return c.find(p => p && fs.existsSync(p));
}

test('the GLSL chunks compile in WebGL2 and match their JS twins (headless Chrome)', async t => {
  const exe = chrome();
  let puppeteer;
  try { puppeteer = createRequire(import.meta.url)('puppeteer-core'); } catch { puppeteer = null; }
  if (!exe || !puppeteer) { t.skip('no Chrome / puppeteer-core'); return; }
  // the probe normalisation: irradiance (lm), the probe's SH (band 0 only: the stub returns it), roughness
  const pnCases = [[0.5, 1, 0.8], [0.1, 1, 0.8], [10, 1, 0.8], [0.5, 1, 0], [0.3, 2, 0.2], [1, 0, 0.5]];
  // specular AA: perceptual roughness, the normal's change per pixel in x and y
  const aaCases = [[0.3, 0, 0], [0.1, 0.2, 0.2], [0.0525, 2, 0], [0.6, 0.05, 0.1]];
  const browser = await puppeteer.launch({ executablePath: exe, headless: 'new', args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader'] });
  try {
    const page = await browser.newPage();
    const res = await page.evaluate((pnBody, aaBody, pnCases, aaCases) => {
      const gl = document.createElement('canvas').getContext('webgl2');
      if (!gl || !gl.getExtension('EXT_color_buffer_float')) return { error: 'no webgl2 / float target' };
      const sh = (type, src) => { const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s);
        if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s) + src); return s; };
      const vs = sh(gl.VERTEX_SHADER, '#version 300 es\nin vec2 p; void main(){ gl_Position = vec4(p, 0.0, 1.0); }');
      const prog = body => {
        const fs = sh(gl.FRAGMENT_SHADER, `#version 300 es
precision highp float;
#define saturate( a ) clamp( a, 0.0, 1.0 )
struct PM { float roughness; };
uniform vec4 uIn; uniform vec3 wsProbeSh[ 9 ]; uniform vec3 uWsPn; uniform vec2 uWsPnR; uniform float uWsSoRef; uniform vec2 uWsSpecAA;
out vec4 o;
vec3 shGetIrradianceAt( in vec3 n, in vec3 c[ 9 ] ) { return c[ 0 ]; }
vec3 inverseTransformDirection( in vec3 d, in mat4 m ) { return d; }
void main() { mat4 viewMatrix = mat4( 1.0 ); vec3 geometryNormal = vec3( 0.0, 0.0, 1.0 ); PM material; ${body} }`);
        const pr = gl.createProgram(); gl.attachShader(pr, vs); gl.attachShader(pr, fs); gl.linkProgram(pr);
        if (!gl.getProgramParameter(pr, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(pr));
        return pr;
      };
      const rb = gl.createRenderbuffer(); gl.bindRenderbuffer(gl.RENDERBUFFER, rb); gl.renderbufferStorage(gl.RENDERBUFFER, gl.RGBA32F, 2, 2);
      const fb = gl.createFramebuffer(); gl.bindFramebuffer(gl.FRAMEBUFFER, fb);
      gl.framebufferRenderbuffer(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.RENDERBUFFER, rb);
      gl.viewport(0, 0, 2, 2);
      const b = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, b);
      gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
      const draw = (pr, set) => {
        gl.useProgram(pr);
        const loc = gl.getAttribLocation(pr, 'p'); gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
        set(n => gl.getUniformLocation(pr, n));
        gl.drawArrays(gl.TRIANGLES, 0, 3);
        const px = new Float32Array(16); gl.readPixels(0, 0, 2, 2, gl.RGBA, gl.FLOAT, px);
        return Array.from(px.slice(0, 4));
      };
      const pn = prog(pnBody), aa = prog(aaBody), out = { pn: [], aa: [] };
      for (const [lmv, pr, r] of pnCases) out.pn.push(draw(pn, u => {
        gl.uniform4f(u('uIn'), lmv, r, 0, 0); gl.uniform3fv(u('wsProbeSh[0]'), new Float32Array(27).fill(0).fill(pr, 0, 3));
        gl.uniform3f(u('uWsPn'), 0.3, 0.25, 2); gl.uniform2f(u('uWsPnR'), 0.05, 0.35); gl.uniform1f(u('uWsSoRef'), 1e9);
      }));
      for (const [r, gx, gy] of aaCases) out.aa.push(draw(aa, u => { gl.uniform4f(u('uIn'), r, gx, gy, 0); gl.uniform2f(u('uWsSpecAA'), 0.5, 0.3); }));
      return out;
    }, `vec3 irradiance = vec3( uIn.x ); vec3 iblRadiance = vec3( 1.0 ); material.roughness = uIn.y;
      ${SO_AO_LINE}${PROBE_NORM_GLSL}
      o = vec4( iblRadiance.x, soAo, 0.0, 1.0 );`,
    `vec3 normal = vec3( uIn.y * gl_FragCoord.x, uIn.z * gl_FragCoord.y, 1.0 ); material.roughness = uIn.x;
      ${SPEC_AA_GLSL}
      o = vec4( material.roughness, 0.0, 0.0, 1.0 );`, pnCases, aaCases);
    if (res.error) { t.skip(res.error); return; }
    const o = { lo: 0.25, hi: 2, glossy: 0.3, rough: [0.05, 0.35] };
    pnCases.forEach(([lmv, pr, r], i) => {
      const want = probeNorm(lmv, pr, r, o);
      near(res.pn[i][0], want.f, 1e-4);
      if (want.ao !== null) near(res.pn[i][1], want.ao, 1e-4); else near(res.pn[i][1], 0, 1e-6);   // soRef huge: the old ao = 0
    });
    aaCases.forEach(([r, gx, gy], i) => near(res.aa[i][0], specAARoughness(r, [gx, 0, 0], [0, gy, 0], { sigma2: 0.5, kappa: 0.3 }), 1e-4));
  } finally { await browser.close(); }
});
