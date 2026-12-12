// node --test tests/ : colour temperature as UE gives it to a light (viewer/lights.js kelvinToRGB = UE's
// FLinearColor::MakeFromColorTemperature, luminance 1), the old fit kept behind ?kelvin=fit, and the plants' real-time sun
// (lightmap.js setUnlitSun) tinted by it (Docs/VEGETATION.md "Plant ambient from the bake", the sun's normalisation).
import test from 'node:test';
import assert from 'node:assert/strict';
import { kelvinToRGB, kelvinUE, kelvinFit, KELVIN } from '../viewer/lights.js';
import { setUnlitSun } from '../viewer/lightmap.js';

const near = (a, b, e = 1e-3) => Math.abs(a - b) < e;
const lum = c => 0.2126 * c.r + 0.7152 * c.g + 0.0722 * c.b;

test('kelvinUE: UE\'s MakeFromColorTemperature, luminance 1 (3200 K = 1.679, 0.866, 0.325 as item 9 read it from UE)', () => {
  const c = kelvinUE(3200);
  assert.ok(near(c.r, 1.679) && near(c.g, 0.866) && near(c.b, 0.325), `${c.toArray()}`);
  for (const k of [2000, 2700, 3200, 4500, 5500, 6500, 9000, 15000]) assert.ok(near(lum(kelvinUE(k)), 1, 1e-3), `${k} K luminance ${lum(kelvinUE(k))}`);
  const d = kelvinUE(6500);
  assert.ok(near(d.r, 1.044) && near(d.g, 0.983) && near(d.b, 1.036), 'D65-ish: about white');
  assert.ok(kelvinUE(10000).b > kelvinUE(10000).r, 'cold: blue');
  assert.ok(kelvinUE(1000).b === 0 && kelvinUE(1000).r > 4, 'under ~1900 K the blue would go negative: clamped at 0');
  assert.deepEqual(kelvinUE(500).toArray(), kelvinUE(1000).toArray(), 'clamped to UE\'s 1000-15000 K');
});

test('kelvinToRGB: UE by default; ?kelvin=fit = the old Tanner Helland fit (largest channel 1: 0.57x UE at 3200 K)', () => {
  assert.equal(KELVIN.mode, 'ue', 'no location in node: the default');
  assert.deepEqual(kelvinToRGB(3200).toArray(), kelvinUE(3200).toArray());
  const f = kelvinToRGB(3200, 'fit');
  assert.deepEqual(f.toArray(), kelvinFit(3200).toArray());
  assert.ok(near(f.r, 1) && near(f.g, 0.477) && near(f.b, 0.198), `${f.toArray()}`);
  assert.ok(near(lum(f), 0.568), 'the 0.57x item 9 measured');
  // the two agree on the tint (within 8 % in g/r, b/r), not the level
  const u = kelvinUE(3200);
  assert.ok(Math.abs(f.g / f.r - u.g / u.r) / (u.g / u.r) < 0.08 && Math.abs(f.b / f.r - u.b / u.r) / (u.b / u.r) < 0.08);
});

test('setUnlitSun: the Static sun\'s colour = colour x UE\'s temperature (Serre: 6 lux at 3200 K)', () => {
  const s = setUnlitSun([{ type: 'directional', mobility: 'static', intensity: 6, color: [1, 1, 1], use_temperature: true, temperature: 3200,
    direction: [-0.58, -0.11, 0.81] }], { shadowed: true });
  assert.ok(near(s.color.r, 1.679) && near(s.color.g, 0.866) && near(s.color.b, 0.325) && s.intensity === 6);
  const n = setUnlitSun([{ type: 'directional', mobility: 'static', intensity: 6, color: [1, 0.5, 1], direction: [0, -1, 0] }], { shadowed: true });
  assert.deepEqual(n.color.toArray(), [1, 0.5, 1], 'no temperature: the colour as set');
});
