// The Blender look (viewer/look.js, Docs/PLAN_BLENDER_BAKE.md L1): the shaper (the same constants as the add-on's
// look.py), the strip -> 3D texture layout, the CPU lookup, the inverse the SSR history uses, a LUT PNG through sharp,
// look_export.py's look.json, and the GLSL chunk compiled and run in headless Chrome (WebGL2: a 3D texture, the same
// call three makes) against the CPU lookup. The Chrome part is skipped without Chrome + puppeteer-core.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { createRequire } from 'node:module';
import * as THREE from 'three';
import { SHAPER, lookMode, shaperEncode, shaperDecode, lutData, lookupCPU, lookDiagonal, lookInverse, lookChunk,
  makeLutTexture, installLook, LOOK_UNIFORMS } from '../viewer/look.js';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.join(HERE, '..', '..', '..');
const srgb = c => { c = Math.min(1, Math.max(0, c)); return c <= 0.0031308 ? 12.92 * c : 1.055 * c ** (1 / 2.4) - 0.055; };

// a Standard LUT built here (the sRGB curve, clipped): strip bytes RGBA, width n*n, height n
function standardStrip(n) {
  const px = new Uint8Array(n * n * n * 4);
  for (let g = 0; g < n; g++) for (let x = 0; x < n * n; x++) {
    const r = x % n, b = Math.floor(x / n), p = (g * n * n + x) * 4;
    [r, g, b].forEach((i, k) => { px[p + k] = Math.round(255 * srgb(shaperDecode(i / (n - 1)))); });
    px[p + 3] = 255;
  }
  return px;
}

test('the shaper is the add-on\'s (look.py constants) and round-trips', () => {
  const py = fs.readFileSync(path.join(ROOT, 'Tools', 'blender', 'webship_export', 'look.py'), 'utf8');
  assert.equal(Number(/^SHAPER_LO = (\S+)/m.exec(py)[1]), SHAPER.lo);
  assert.equal(Number(/^SHAPER_HI = (\S+)/m.exec(py)[1]), SHAPER.hi);
  for (const x of [3.1e-5, 0.001, 0.18, 1, 7.5, 500]) assert.ok(Math.abs(shaperDecode(shaperEncode(x)) / x - 1) < 1e-12, String(x));
  assert.equal(shaperEncode(0), 0);
  assert.equal(shaperEncode(-3), 0);
  assert.equal(shaperEncode(1e9), 1);
  assert.equal(shaperEncode(1) * 64, 40);                       // 1.0 is node 40 of 65: Standard's clip on a node
});

test('?look= picks the look', () => {
  assert.equal(lookMode(null, true), 'blender');
  assert.equal(lookMode('aces', true), 'aces');
  assert.equal(lookMode('blender', false), 'aces');             // nothing to show: ACES
  assert.equal(lookMode(null, false), 'aces');
});

test('strip -> 3D texture layout, CPU lookup = the sRGB curve on a Standard LUT', () => {
  const n = 65, data = lutData(standardStrip(n), n);
  // node (r, g, b) = (3, 10, 50) lands at r + n (g + n b)
  const p = (3 + n * (10 + n * 50)) * 4;
  assert.deepEqual([data[p], data[p + 1], data[p + 2], data[p + 3]],
    [3, 10, 50].map(i => Math.round(255 * srgb(shaperDecode(i / 64)))).concat(255));
  let worst = 0;
  for (let i = 0; i < 300; i++) {
    const x = 2 ** (-14 + (i * 16) / 299), c = [x, x * 0.37, Math.min(600, x * 3)];
    const o = lookupCPU(data, n, c[0], c[1], c[2]);
    for (let k = 0; k < 3; k++) worst = Math.max(worst, Math.abs(o[k] - srgb(c[k])) * 255);
  }
  assert.ok(worst < 0.75, `within 0.75 of an 8-bit level: ${worst}`);
  assert.deepEqual(lookupCPU(data, n, 4, 4, 4), [1, 1, 1]);
  assert.throws(() => lutData(new Uint8Array(10), n));
});

test('the inverse (SSR history) undoes the look on the grey axis', () => {
  const n = 65, data = lutData(standardStrip(n), n), diag = lookDiagonal(data, n);
  for (const x of [0.0005, 0.01, 0.18, 0.5, 0.9]) {
    const y = srgb(x), lin = y <= 0.04045 ? y / 12.92 : ((y + 0.055) / 1.055) ** 2.4;   // what CustomToneMapping returns
    const back = lookInverse(diag, lin);
    assert.ok(Math.abs(Math.log2(back / x)) < (x < 0.001 ? 0.1 : 0.03), `${x} -> ${back}`);   // 8-bit steps in the toe
  }
  assert.ok(Math.abs(lookInverse(diag, 1) - 1) < 1e-9, 'white maps back to the clip (1.0), not to 512');
});

test('a LUT PNG decoded by sharp gives the same texture data (the browser decodes it the same way: no colour conversion)', async () => {
  const sharp = (await import('sharp')).default;
  const n = 17, strip = standardStrip(n);
  const png = await sharp(Buffer.from(strip), { raw: { width: n * n, height: n, channels: 4 } }).removeAlpha().png().toBuffer();
  const { data, info } = await sharp(png).ensureAlpha().raw().toBuffer({ resolveWithObject: true });
  assert.equal(info.width, n * n);
  assert.deepEqual(lutData(data, n), lutData(strip, n));
});

test('installLook: CustomToneMapping samples the LUT, every ShaderLib entry carries ONE texture', () => {
  const chunk0 = THREE.ShaderChunk.tonemapping_pars_fragment;
  const n = 5, look = { n, shaper: SHAPER, texture: makeLutTexture(THREE, lutData(standardStrip(n), n), n) };
  try {
    assert.equal(installLook(THREE, look), THREE.CustomToneMapping);
    assert.match(THREE.ShaderChunk.tonemapping_pars_fragment, /uniform highp sampler3D wsLookLut;/);
    assert.doesNotMatch(THREE.ShaderChunk.tonemapping_pars_fragment, /CustomToneMapping\( vec3 color \) \{ return color; \}/);
    const u = THREE.UniformsUtils.clone(THREE.ShaderLib.physical.uniforms);
    assert.equal(u.wsLookLut.value, look.texture, 'cloned per material, still the same texture');
    assert.equal(LOOK_UNIFORMS.wsLookLut.value, look.texture);
    assert.ok(THREE.ShaderLib.backgroundCube.uniforms.wsLookLut, 'the sky background is tone mapped by the look too');
  } finally {
    THREE.ShaderChunk.tonemapping_pars_fragment = chunk0;
    for (const k of Object.keys(THREE.ShaderLib)) if (THREE.ShaderLib[k].uniforms) delete THREE.ShaderLib[k].uniforms.wsLookLut;
    LOOK_UNIFORMS.wsLookLut.value = null;
  }
});

test('look_export.py: look.json from the sidecar row (exposure scale = 2^exposure / per_watt)', () => {
  const py = process.env.WEBSHIP_PYTHON || 'C:/Program Files/Epic Games/UE_5.9/Engine/Binaries/ThirdParty/Python3/Win64/python.exe';
  if (!fs.existsSync(py)) return;
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'wslook-'));
  try {
    const proj = path.join(tmp, 'P'), three = path.join(proj, 'WebShip', 'three'), ex = path.join(tmp, 'export');
    fs.mkdirSync(three, { recursive: true }); fs.mkdirSync(ex);
    const lut = { file: 'look_lut.png', size: 65, shaper: { kind: 'log2', lo: -15, hi: 9 }, encoding: 'srgb8', includes_exposure: false };
    const row = { view_transform: 'AgX', look: 'AgX - Punchy', exposure: 1, gamma: 1, display_device: 'sRGB',
      use_curve_mapping: false, curve: null, white_balance: null, film_transparent: false,
      compositor: { used: true, tree: 'T', glare: [{ name: 'Glare', type: 'Fog Glow', muted: false }], not_reproduced: ['CompositorNodeLensdist'] }, lut };
    fs.writeFileSync(path.join(ex, 'webship_blender.json'), JSON.stringify({ look: row }));
    fs.writeFileSync(path.join(ex, 'look_lut.png'), 'png');
    fs.writeFileSync(path.join(proj, 'WebShip', 'intake.json'), JSON.stringify({ host: 'Blender', blender_lights: { per_watt: 4 },
      steps: { import: { sidecar: path.join(ex, 'webship_blender.json') } } }));
    const run = () => execFileSync(py, [path.join(ROOT, 'Tools', 'three', 'look_export.py'), proj], { encoding: 'utf8' });
    assert.match(run(), /WEBSHIP_LOOK PASS AgX/);
    const j = JSON.parse(fs.readFileSync(path.join(three, 'look.json'), 'utf8'));
    assert.equal(j.exposure_scale, 0.5);                       // 2^1 / 4
    assert.equal(j.glare.length, 1);
    assert.deepEqual(j.not_reproduced[0].nodes, ['CompositorNodeLensdist']);
    assert.ok(fs.existsSync(path.join(three, 'look_lut.png')));
    // a Twinmotion scene: SKIP and the stale files go
    fs.writeFileSync(path.join(proj, 'WebShip', 'intake.json'), JSON.stringify({ host: 'Twinmotion' }));
    assert.match(run(), /WEBSHIP_LOOK SKIP not a Blender scene.*removed look\.json, look_lut\.png/);
    assert.ok(!fs.existsSync(path.join(three, 'look.json')));
  } finally { fs.rmSync(tmp, { recursive: true, force: true }); }
});

function chrome() {
  const c = [process.env.CHROME_PATH, 'C:/Program Files/Google/Chrome/Application/chrome.exe', 'C:/Program Files (x86)/Google/Chrome/Application/chrome.exe'];
  return c.find(p => p && fs.existsSync(p));
}

test('the GLSL chunk compiles in WebGL2 and matches the CPU lookup (headless Chrome)', async t => {
  const exe = chrome();
  let puppeteer;
  try { puppeteer = createRequire(import.meta.url)('puppeteer-core'); } catch { puppeteer = null; }
  if (!exe || !puppeteer) { t.skip('no Chrome / puppeteer-core'); return; }
  const n = 65, data = lutData(standardStrip(n), n);
  // a few colours, as GL floats, through toneMappingExposure 0.5
  const cols = [[0.001, 0.02, 0.18], [0.3, 0.9, 1.5], [0.18, 0.18, 0.18], [3, 0.05, 0.6]];
  const browser = await puppeteer.launch({ executablePath: exe, headless: 'new', args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader'] });
  try {
    const page = await browser.newPage();
    const res = await page.evaluate((chunk, lut, n, cols) => {
      const gl = document.createElement('canvas').getContext('webgl2');
      if (!gl) return { error: 'no webgl2' };
      const sh = (type, src) => { const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s);
        if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s)); return s; };
      const vs = sh(gl.VERTEX_SHADER, '#version 300 es\nin vec2 p; void main(){ gl_Position = vec4(p, 0.0, 1.0); }');
      // three's prefix gives sampler3D its precision and declares toneMappingExposure (tonemapping_pars_fragment)
      const fs = sh(gl.FRAGMENT_SHADER, `#version 300 es
precision highp float; precision highp sampler3D;
uniform float toneMappingExposure; uniform vec3 uCol; out vec4 o;
${chunk}
void main(){ o = vec4( CustomToneMapping( uCol ), 1.0 ); }`);
      const pr = gl.createProgram(); gl.attachShader(pr, vs); gl.attachShader(pr, fs); gl.linkProgram(pr);
      if (!gl.getProgramParameter(pr, gl.LINK_STATUS)) return { error: gl.getProgramInfoLog(pr) };
      gl.useProgram(pr);
      const tex = gl.createTexture(); gl.bindTexture(gl.TEXTURE_3D, tex);
      gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
      gl.texImage3D(gl.TEXTURE_3D, 0, gl.RGBA8, n, n, n, 0, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array(lut));
      for (const k of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_3D, k, gl.LINEAR);
      for (const k of [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T, gl.TEXTURE_WRAP_R]) gl.texParameteri(gl.TEXTURE_3D, k, gl.CLAMP_TO_EDGE);
      gl.uniform1i(gl.getUniformLocation(pr, 'wsLookLut'), 0);
      gl.uniform1f(gl.getUniformLocation(pr, 'toneMappingExposure'), 0.5);
      if (!gl.getExtension('EXT_color_buffer_float')) return { error: 'no float target' };
      const rb = gl.createRenderbuffer(); gl.bindRenderbuffer(gl.RENDERBUFFER, rb);
      gl.renderbufferStorage(gl.RENDERBUFFER, gl.RGBA32F, 1, 1);
      const fb = gl.createFramebuffer(); gl.bindFramebuffer(gl.FRAMEBUFFER, fb);
      gl.framebufferRenderbuffer(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.RENDERBUFFER, rb);
      if (gl.checkFramebufferStatus(gl.FRAMEBUFFER) !== gl.FRAMEBUFFER_COMPLETE) return { error: 'no float target (incomplete)' };
      gl.viewport(0, 0, 1, 1);
      const b = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, b);
      gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
      const loc = gl.getAttribLocation(pr, 'p'); gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
      const out = [];
      for (const c of cols) {
        gl.uniform3f(gl.getUniformLocation(pr, 'uCol'), c[0], c[1], c[2]);
        gl.drawArrays(gl.TRIANGLES, 0, 3);
        const px = new Float32Array(4); gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.FLOAT, px);
        out.push([px[0], px[1], px[2]]);
      }
      return { out };
    }, lookChunk(n), Array.from(data), n, cols);
    if (res.error && /no webgl2|no float/.test(res.error)) { t.skip(res.error); return; }
    assert.ok(!res.error, res.error);
    res.out.forEach((got, i) => {
      const want = lookupCPU(data, n, ...cols[i].map(x => x * 0.5));
      got.forEach((g, k) => assert.ok(Math.abs(srgb(g) - want[k]) * 255 < 1, `colour ${i}.${k}: GPU ${srgb(g) * 255} CPU ${want[k] * 255}`));
    });
  } finally { await browser.close(); }
});
