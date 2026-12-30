// The native Quest app (webxr-to-native) must take the Quest Browser's paths everywhere: the decisions the viewer makes
// from the device, fed the host's user agent / GPU, against the Quest Browser's. Pure: no renderer, no headset.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { questFromGpu, nativeUa, nativeControllerProfiles, withProfiles, XR_OPTIONAL_FEATURES, VRBUTTON_FEATURES,
  BUNDLED_PROFILES } from '../viewer/native.js';
import { chooseTier, xrScaleFor } from '../viewer/quality.js';
import { foliageTier, grassThinOptions } from '../viewer/grass_thin.js';
import { windOptions } from '../viewer/wind.js';
import { probeSizeFor } from '../viewer/reflections.js';
import { ssrOptions } from '../viewer/ssr.js';
import { hostJson } from '../native/build.mjs';
import { QUEST_UA } from './visual/shots.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
// webxr-to-native's navigator.userAgent (host/js/natives.cpp), the same on every headset
export const HOST_UA = 'Mozilla/5.0 (X11; Linux x86_64; Quest 3) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 VR Safari/537.36 OculusBrowser/40.0 webxr-host/0.1';
const QUEST2_UA = QUEST_UA.replace('Quest 3', 'Quest 2');
const ADRENO740 = 'Adreno (TM) 740', ADRENO650 = 'Adreno (TM) 650';

test('the GPU names the headset: Adreno 7xx = Quest 3 / 3S, 6xx = Quest 2 / Pro, else unknown', () => {
  assert.equal(questFromGpu(ADRENO740), 'quest3');
  assert.equal(questFromGpu(ADRENO650), 'quest2');
  assert.equal(questFromGpu('ANGLE (NVIDIA, NVIDIA GeForce RTX 4090 Direct3D11 vs_5_0 ps_5_0, D3D11)'), null);
  assert.equal(questFromGpu(''), null);
});

test('framebuffer scale: the app gets the Quest Browser\'s on each headset', () => {
  assert.equal(xrScaleFor(nativeUa(HOST_UA, ADRENO740)), xrScaleFor(QUEST_UA));        // 1.0
  assert.equal(xrScaleFor(nativeUa(HOST_UA, ADRENO650)), xrScaleFor(QUEST2_UA));       // 0.85 (the host says Quest 3)
  assert.equal(xrScaleFor(nativeUa(HOST_UA, ADRENO650)), 0.85);
  assert.equal(nativeUa(HOST_UA, 'some desktop GPU'), HOST_UA);                        // a desktop render: untouched
});

test('the tiers, foliage budget, SSR, wind, probes: the Quest Browser\'s answers', () => {
  for (const gpu of [ADRENO740, ADRENO650]) {
    const ua = nativeUa(HOST_UA, gpu);
    for (const hasHd of [false, true]) {
      assert.deepEqual(chooseTier({ ua, gpu, hasHd, native: true }).tier, chooseTier({ ua: QUEST_UA, gpu, hasHd }).tier);
      assert.equal(chooseTier({ ua, gpu, hasHd, native: true }).tier, 'quest');
    }
    // even without the WS_NATIVE flag the host's user agent takes the headset path
    assert.equal(chooseTier({ ua, gpu, hasHd: true }).tier, 'quest');
    const t = foliageTier({ ua, gpu, native: true });
    assert.equal(t, foliageTier({ ua: QUEST_UA, gpu }));
    assert.deepEqual(grassThinOptions(null, { tier: t }), grassThinOptions(null, { tier: foliageTier({ ua: QUEST_UA, gpu }) }));
    assert.deepEqual(ssrOptions(null, null, { tier: t }).on, ssrOptions(null, null, { tier: 'quest' }).on);
    assert.deepEqual(windOptions(null, ua), windOptions(null, QUEST_UA));
    assert.equal(/OculusBrowser|Quest/i.test(ua), true);                    // main.js headset tests (probes, glass, light layers, particles)
    assert.equal(probeSizeFor({ vr: /OculusBrowser|Quest/i.test(ua) }), probeSizeFor({ vr: true }));
  }
});

test('controllers: Touch Plus on a Quest 3 (the browser\'s profile), the host\'s own elsewhere', () => {
  assert.deepEqual(nativeControllerProfiles(ADRENO740)[0], 'meta-quest-touch-plus');
  assert.equal(nativeControllerProfiles(ADRENO650), null);
  assert.equal(nativeControllerProfiles('desktop'), null);
  for (const id of nativeControllerProfiles(ADRENO740)) assert.ok(BUNDLED_PROFILES.includes(id), id);
  const src = { handedness: 'left', targetRayMode: 'tracked-pointer', gamepad: { n: 1 }, hand: null, profiles: ['oculus-touch-v3'] };
  const w = withProfiles(src, ['meta-quest-touch-plus']);
  assert.deepEqual(w.profiles, ['meta-quest-touch-plus']);
  src.gamepad = { n: 2 };
  assert.equal(w.gamepad.n, 2);                                             // live: the factory reads it every frame
  assert.equal(w.handedness, 'left');
});

test('the app asks for the session features the web page asks for (layers: projection layer + multiview)', () => {
  const vrb = fs.readFileSync(path.join(HERE, '..', 'node_modules', 'three', 'examples', 'jsm', 'webxr', 'VRButton.js'), 'utf8');
  const m = /optionalFeatures:\s*\[([\s\S]*?)\.\.\./.exec(vrb);
  assert.ok(m, 'VRButton optionalFeatures not found');
  assert.deepEqual(m[1].match(/'[^']+'/g).map(s => s.slice(1, -1)), VRBUTTON_FEATURES);
  assert.ok(XR_OPTIONAL_FEATURES.includes('layers') && XR_OPTIONAL_FEATURES.includes('hand-tracking'));
  const main = fs.readFileSync(path.join(HERE, '..', 'viewer', 'main.js'), 'utf8');
  assert.match(main, /optionalFeatures: PAGE_FEATURES/);
  assert.match(main, /optionalFeatures: XR_OPTIONAL_FEATURES/);
});

test('native mode changes only what it must: every WS_NATIVE branch of main.js is a known one', () => {
  const main = fs.readFileSync(path.join(HERE, '..', 'viewer', 'main.js'), 'utf8');
  // NATIVE in a device test (NATIVE || /Quest/.test(UA)) is redundant with the host's UA; the others are the list in
  // Docs/THREE_NATIVE.md: transcoder path, UA (Quest 2), no touch controls (no page), no VR button, input-profile paths, offerSession + quit
  const uses = main.split('\n').filter(l => /\bNATIVE\b/.test(l) && !/^\s*\/\//.test(l))
    .map(l => l.trim()).filter(l => !/NATIVE \|\| \/OculusBrowser\|Quest\/i\.test\(UA\)|native: NATIVE,$|native: NATIVE \?|\.\.\.\(NATIVE \? \{ quest: true \}/.test(l));
  const known = ['const NATIVE = !!globalThis.WS_NATIVE;', 'const BASIS_PATH = NATIVE ? NATIVE_PATHS.basis',
    'const UA = NATIVE ? nativeUa(', 'const touch = NATIVE ? null : createTouch', 'const vrb = NATIVE ? null : VRButton', 'if (NATIVE && xr) {'];
  assert.equal(uses.length, known.length, uses.join('\n'));
  uses.forEach((l, i) => assert.ok(l.startsWith(known[i]), l));
});

test('host.json: VR at launch, the browser\'s rate, no foveation override, canvas text, the page\'s query', () => {
  const h = hostJson({ name: 'Serre', pkg: 'com.webship.serre' });
  assert.equal(h.xr.autoEnter, true);
  assert.equal(h.xr.preferredRate, 72);
  assert.equal(h.xr.baseSpace, 'local-floor');
  assert.equal('foveation' in h.xr, false);
  assert.equal(h.web.canvasText, true);
  assert.equal('query' in h.web, false);
  assert.deepEqual(h.network.allow, []);
  assert.equal(hostJson({ name: 'a', pkg: 'b', query: '?tour=auto&hz=90' }).web.query, '?tour=auto&hz=90');
  assert.equal(hostJson({ name: 'a', pkg: 'b', query: 'tour=auto' }).web.query, '?tour=auto');
  assert.equal(hostJson({ name: 'a', pkg: 'b', rate: '90' }).xr.preferredRate, 90);
});

test('parity.mjs: a decision line keeps the choice and blanks the timings; the native side uses the host\'s UA', async () => {
  const { decisionLine, parseArgs, HOST_UA: PARITY_UA } = await import('../native/parity.mjs');
  assert.equal(PARITY_UA, HOST_UA);
  assert.equal(decisionLine('[webship] tier quest: a headset'), '[webship] tier quest: a headset');
  assert.equal(decisionLine('[webship] scenario lights: 120 ms, of which 3 probes re-captured in 40.5 ms'),
    '[webship] scenario lights: #ms, of which 3 probes re-captured in #ms');
  assert.equal(decisionLine('[webship] plant ambient: visibility {"open":0.495,"msRays":127.1,"ms":264.9}'),
    '[webship] plant ambient: visibility {"open":0.495,"msRays":#,"ms":#}');
  assert.equal(decisionLine('loading 3 MB'), null);
  assert.equal(decisionLine('[webship] perf 13.9 ms med'), null);
  const o = parseArgs(['E:/P', '--stops', '2', '--web-ua', 'desktop']);
  assert.equal(o.project, 'E:/P'); assert.equal(o.stops, 2); assert.equal(o.webUa, null); assert.equal(o.threshold, 0.98);
  assert.equal(parseArgs(['P']).webUa, QUEST_UA);
});
