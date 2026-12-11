// Glass tint presets, photo mode and the pose in the URL, headless (viewer/glass.js, photo.js, pose.js pure parts).
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import * as THREE from 'three';
import { encodePose, decodePose, shareUrl, wrapDegrees } from '../viewer/pose.js';
import { photoFilename, parseSize, fitSize, toneMapPixel } from '../viewer/photo.js';
import { applyPreset, parsePresets, presetsOrDefault, presetFromParam, isGlass, createGlass, DEFAULT_PRESETS, GLASS_THICKNESS } from '../viewer/glass.js';

const q = s => new URLSearchParams(s);

test('pose: encode / decode round trip', () => {
  for (const p of [{ pos: [1.5, 0, -2.25], yaw: 90, pitch: 10 }, { pos: [-12.34, 3.2, 0.01], yaw: -135.5, pitch: -45.2 }, { pos: [0, 0, 0], yaw: 0, pitch: 0 }]) {
    const e = encodePose(p);
    const d = decodePose(q(`pos=${e.pos}&yaw=${e.yaw}&pitch=${e.pitch}`));
    assert.deepEqual(d.pos, p.pos);
    assert.equal(d.yaw, p.yaw);
    assert.equal(d.pitch, p.pitch);
  }
  assert.deepEqual(encodePose({ pos: [1.234567, 2, -0.001], yaw: 190, pitch: 120 }), { pos: '1.23,2,0', yaw: '-170', pitch: '89' });
  assert.equal(wrapDegrees(540), 180);
});

test('pose: bad input is refused part by part', () => {
  assert.equal(decodePose(q('')), null);
  assert.equal(decodePose(q('pos=1,2&yaw=x&pitch=')), null);
  assert.equal(decodePose(q('pos=1,2,NaN')), null);
  assert.equal(decodePose(q('pos=1,2,3,4')), null);
  assert.equal(decodePose(q('pos=1,2,1e9')), null);
  assert.equal(decodePose(q('pos=,,')), null);
  assert.deepEqual(decodePose(q('pos=1,2,3&yaw=abc&pitch=500')), { pos: [1, 2, 3], pitch: 89 });   // a bad yaw keeps the good pos
  assert.deepEqual(decodePose(q('yaw=270')), { yaw: -90 });
  assert.equal(encodePose(null), null);
  assert.equal(encodePose({ pos: [1, 2], yaw: 0, pitch: 0 }), null);
  assert.equal(encodePose({ pos: [1, 2, 3], yaw: Infinity, pitch: 0 }), null);
  assert.equal(shareUrl('https://x.test/?scene=night', { pos: [1, 2, NaN], yaw: 0, pitch: 0 }), null);
});

test('pose: the share link keeps the other parameters and replaces the old pose', () => {
  const u = shareUrl('http://localhost:8960/?scene=night&glass=bronze&pos=9,9,9&dir=1,0,0&yaw=5#frag', { pos: [1, 0, 2], yaw: 30, pitch: -5 });
  const p = new URL(u).searchParams;
  assert.equal(p.get('scene'), 'night');
  assert.equal(p.get('glass'), 'bronze');
  assert.equal(p.get('pos'), '1,0,2');
  assert.equal(p.get('yaw'), '30');
  assert.equal(p.get('pitch'), '-5');
  assert.equal(p.has('dir'), false);
  assert.ok(!u.includes('#') && !u.includes('%2C'));
  assert.deepEqual(decodePose(p).pos, [1, 0, 2]);
});

test('photo: file name, sizes and the CPU tone map', () => {
  assert.equal(photoFilename('Serre GRP01', new Date(2026, 11, 11, 9, 5, 7)), 'Serre_GRP01_20261211-090507.png');
  assert.equal(photoFilename('', new Date(2026, 0, 2, 3, 4, 5)), 'scene_20260102-030405.png');
  assert.equal(photoFilename('../../etc/passwd', new Date(2026, 0, 2, 3, 4, 5)), 'etc_passwd_20260102-030405.png');
  assert.deepEqual(parseSize('3840x2160'), [3840, 2160]);
  assert.equal(parseSize('3840'), null);
  assert.equal(parseSize('99999x10'), null);
  assert.deepEqual(fitSize([3840, 2160], 8192), [3840, 2160]);
  assert.deepEqual(fitSize([3840, 2160], 2048), [2048, 1152]);
  assert.deepEqual(toneMapPixel(0, 0, 0), [0, 0, 0]);
  const white = toneMapPixel(50, 50, 50);
  assert.deepEqual(white, [255, 255, 255]);
  const grey = toneMapPixel(0.18, 0.18, 0.18, 1);
  assert.ok(grey[0] > 90 && grey[0] < 140 && grey[0] === grey[1], `middle grey -> ${grey}`);
  assert.deepEqual(toneMapPixel(0.5, 0.5, 0.5, 1, 'none'), [188, 188, 188]);          // plain sRGB (no tone map)
  assert.ok(toneMapPixel(0.18, 0.18, 0.18, 2)[0] > grey[0]);                            // exposure brightens
});

// a material-like object with three's Color (setRGB) so the numbers are the real ones
const mat = (o = {}) => ({ color: new THREE.Color(1, 1, 1), opacity: 0.1, roughness: 0.05, transmission: 0, thickness: 0,
  attenuationColor: new THREE.Color(1, 1, 1), attenuationDistance: Infinity, userData: {}, ...o });
const presets = presetsOrDefault(null);
const P = id => presets.find(p => p.id === id);

test('glass: recognition', () => {
  assert.equal(isGlass(mat()), false);
  assert.equal(isGlass(mat({ userData: { wsGlass: true } })), true);          // the clear look / extras.wsGlass
  assert.equal(isGlass(mat({ transmission: 0.9 })), true);                    // KHR_materials_transmission
  assert.equal(isGlass(null), false);
  assert.equal(applyPreset(mat(), P('bronze')), null);                        // an opaque material is left alone
});

test('glass: a transmissive material gets colour + attenuation + roughness', () => {
  const m = mat({ transmission: 1, roughness: 0 });
  assert.equal(applyPreset(m, P('bronze')), 'transmission');
  assert.ok(Math.abs(m.color.r - P('bronze').tint[0]) < 1e-9);
  assert.ok(Math.abs(m.attenuationColor.g - P('bronze').attenuationColor[1]) < 1e-9);
  assert.equal(m.attenuationDistance, 0.6);
  assert.equal(m.thickness, GLASS_THICKNESS);
  assert.equal(m.roughness, 0.03);
  assert.equal(m.opacity, 0.1);                                               // transmission glass doesn't use the opacity
});

test('glass: the clear look (headset) takes colour + opacity only, premultiplied', () => {
  const m = mat({ userData: { wsGlass: true }, color: new THREE.Color(0, 0, 0), opacity: 0.08 });
  assert.equal(applyPreset(m, P('dark')), 'blend');
  assert.equal(m.opacity, 0.6);
  assert.ok(Math.abs(m.color.r - P('dark').tint[0] * 0.6) < 1e-9);
  assert.equal(m.transmission, 0);
  assert.equal(m.attenuationDistance, Infinity);                              // no attenuation without transmission
});

test('glass: switching presets and back to clear restores the material own values', () => {
  const m = mat({ userData: { wsGlass: true }, color: new THREE.Color(0, 0, 0), opacity: 0.08 });
  applyPreset(m, P('bronze')); applyPreset(m, P('blue_green'));
  assert.ok(Math.abs(m.opacity - 0.28) < 1e-9);                               // blue-green over bronze: not stacked on it
  assert.equal(applyPreset(m, P('clear')), 'restored');
  assert.equal(m.opacity, 0.08);
  assert.deepEqual([m.color.r, m.color.g, m.color.b], [0, 0, 0]);
  assert.equal(m.roughness, 0.05);
  const t = mat({ transmission: 1 });
  applyPreset(t, P('dark')); applyPreset(t, null);
  assert.equal(t.attenuationDistance, Infinity);
  assert.equal(t.thickness, 0);
  // a clone() copies userData through JSON: Infinity came back as null
  const c = mat({ transmission: 1, userData: { wsGlassOrig: { color: [1, 1, 1], attenuationDistance: null, thickness: 0 } } });
  c.attenuationDistance = 0.5; applyPreset(c, null);
  assert.equal(c.attenuationDistance, Infinity);
});

test('glass: presets file parsing and ?glass= values', () => {
  assert.equal(parsePresets(null), null);
  assert.equal(parsePresets({ presets: [{ label: 'no id' }] }), null);
  const p = parsePresets({ presets: [{ id: 'a', tint: '#ff0000', opacity: 7, roughness: 'x', attenuationDistance: -1 }, { id: 'a' }, { id: 'b', label: 'Bee', tint: 'red' }] });
  assert.deepEqual(p.map(x => x.id), ['a', 'b']);
  assert.equal(p[0].opacity, 1);                                              // clamped
  assert.equal('roughness' in p[0], false);
  assert.equal('attenuationDistance' in p[0], false);
  assert.equal('tint' in p[1], false);                                        // not a hex colour
  assert.ok(Math.abs(p[0].tint[0] - 1) < 1e-9 && p[0].tint[1] === 0);
  assert.equal(presetFromParam('Blue-green', presets), 'blue_green');
  assert.equal(presetFromParam('bronze', presets), 'bronze');
  assert.equal(presetFromParam('real', presets), null);                       // the transmission switch, not a preset
  assert.equal(presetFromParam('clear', presets), null);
  assert.equal(presetFromParam('nope', presets), null);
  assert.equal(presetFromParam(null, presets), null);
});

test('glass: Templates/Glass/presets.json is the built-in list', () => {
  const file = JSON.parse(readFileSync(new URL('../../../Plugins/WebShip/Templates/Glass/presets.json', import.meta.url), 'utf8'));
  assert.deepEqual(file.presets, DEFAULT_PRESETS);
  assert.deepEqual(file.presets.map(p => p.id), ['clear', 'light_grey', 'bronze', 'blue_green', 'dark']);
});

test('glass: the controller applies to the scene, to materials made later, and keeps the choice', () => {
  const root = new THREE.Group();
  const g1 = new THREE.MeshPhysicalMaterial({ transmission: 1 }), g2 = new THREE.MeshStandardMaterial();
  g2.userData.wsGlass = true; g2.transparent = true; g2.opacity = 0.08;
  const wall = new THREE.MeshStandardMaterial();
  for (const m of [g1, g2, wall]) root.add(new THREE.Mesh(new THREE.BoxGeometry(), m));
  let hook = null, changed = 0;
  const glass = createGlass({ root, presets, initial: 'bronze', setHook: f => { hook = f; }, onChange: () => changed++ });
  assert.equal(glass.count(), 2);
  assert.equal(g1.attenuationDistance, 0.6);
  assert.equal(g2.opacity, 0.35);
  assert.equal(wall.color.r, 1);
  // a variant / scenario switch builds a fresh glass material: the hook gives it the current preset
  const later = new THREE.MeshStandardMaterial(); later.userData.wsGlass = true; later.opacity = 0.08;
  hook(later);
  assert.equal(later.opacity, 0.35);
  assert.equal(glass.set('nope'), false);
  assert.equal(glass.set('dark'), true);
  assert.equal(later.opacity, 0.6);
  assert.equal(glass.current(), 'dark');
  assert.equal(changed, 1);
  glass.set('clear');
  assert.equal(g2.opacity, 0.08);
});
