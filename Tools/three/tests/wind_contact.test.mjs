// node --test tests/ : foliage wind sway (B4, viewer/wind.js) and the contact shadow of grabbed objects (C4,
// viewer/contact_shadow.js): the pure functions (height weighting, amplitude cap, off, opacity / scale from height).
import test from 'node:test';
import assert from 'node:assert/strict';
import { swayWeight, windAmplitude, swayAmount, windOptions, foliageOf, isMergedMesh, noWindFor, WIND_DEFAULTS, QUEST_MAX_AMPLITUDE_M } from '../viewer/wind.js';
import { contactOpacity, contactScale, fadeStep, MAX_OPACITY, FADE_M } from '../viewer/contact_shadow.js';

test('sway weight grows with height above the base, trunks stay', () => {
  assert.equal(swayWeight(0), 0);
  assert.equal(swayWeight(-0.2), 0);
  assert.ok(swayWeight(0.2) < swayWeight(0.5) && swayWeight(0.5) < swayWeight(0.9));
  assert.equal(swayWeight(1), 1);
  assert.equal(swayWeight(5), 1);
});

test('amplitude: 0 is off, Quest caps it, junk is off', () => {
  assert.equal(windAmplitude(0), 0);
  assert.equal(windAmplitude('x'), 0);
  assert.equal(windAmplitude(-1), 0);
  assert.equal(windAmplitude(0.03), 0.03);
  assert.equal(windAmplitude(0.03, { quest: true }), QUEST_MAX_AMPLITUDE_M);
  assert.equal(windAmplitude(0.01, { quest: true }), 0.01);
});

test('sway amount: bounded by the amplitude, zero at the base and when off', () => {
  let max = 0;
  for (let t = 0; t < 60; t += 0.05) max = Math.max(max, Math.abs(swayAmount({ height: 2, time: t, phase: 1.7, amplitude: 0.03 })));
  assert.ok(max <= 0.03 + 1e-9 && max > 0.015, `max ${max}`);
  assert.equal(swayAmount({ height: 0, time: 3, phase: 0, amplitude: 0.03 }), 0);
  assert.equal(swayAmount({ height: 2, time: 3, phase: 0, amplitude: 0 }), 0);
  // a different instance phase moves at a different moment
  const a = swayAmount({ height: 1, time: 1, phase: 0, amplitude: 0.03 }), b = swayAmount({ height: 1, time: 1, phase: 2, amplitude: 0.03 });
  assert.notEqual(a, b);
});

test('options and foliage recognition', () => {
  assert.deepEqual(windOptions('0', ''), { off: true, override: null, quest: false });
  assert.equal(windOptions('0.05', 'Mozilla OculusBrowser').override, 0.05);
  assert.equal(windOptions('0.05', 'Mozilla OculusBrowser').quest, true);
  assert.equal(windOptions(null, '').off, false);
  assert.deepEqual(foliageOf({ userData: { wsWind: { amplitude_m: 0.05, speed: 2 } } }), { amplitude_m: 0.05, speed: 2 });
  assert.deepEqual(foliageOf({ name: 'MI_Imp_Ficus', userData: {} }), WIND_DEFAULTS);
  assert.equal(foliageOf({ name: 'M_Wall', userData: {} }), null);
  assert.equal(foliageOf(null), null);
});

test('contact shadow opacity: darkest on the surface, gone at 1 m, monotonic', () => {
  assert.equal(contactOpacity(0), MAX_OPACITY);
  assert.equal(contactOpacity(-0.1), MAX_OPACITY);
  assert.equal(contactOpacity(FADE_M), 0);
  assert.equal(contactOpacity(3), 0);
  assert.equal(contactOpacity(NaN), 0);
  let prev = Infinity;
  for (let h = 0; h <= 1; h += 0.1) { const o = contactOpacity(h); assert.ok(o <= prev + 1e-12); prev = o; }
});

test('contact shadow scale: footprint plus margin, widening with height, never a speck', () => {
  const low = contactScale(0.3, 0.2, 0), high = contactScale(0.3, 0.2, 1);
  assert.ok(low.x > 0.3 && low.z > 0.2);
  assert.ok(high.x > low.x && high.z > low.z);
  assert.equal(contactScale(0, 0, 0).x, 0.05);
});

test('contact shadow fade: in while held, out over a short time after the drop', () => {
  assert.equal(fadeStep(0, true, 1), 1);
  assert.ok(fadeStep(0, true, 0.01) > 0);
  assert.ok(fadeStep(1, false, 0.1) < 1 && fadeStep(1, false, 0.1) > 0);
  assert.equal(fadeStep(1, false, 1), 0);
});

test('merged meshes do not sway: the predicate and the wind-free source', () => {
  assert.equal(isMergedMesh({ userData: { wsSources: 12 } }), true);
  assert.equal(isMergedMesh({ userData: {}, parent: { userData: { wsSources: 3 } } }), true);
  assert.equal(isMergedMesh({ userData: {} }), false);
  assert.equal(isMergedMesh(null), false);
  const leaf = { name: 'MI_Imp_Ficus', userData: {}, clone() { return { name: this.name, userData: { ...this.userData }, clone: this.clone }; } };
  const merged = { userData: { wsSources: 4 } }, plain = { userData: {} };
  assert.equal(noWindFor(leaf, plain), leaf);
  const nw = noWindFor(leaf, merged);
  assert.notEqual(nw, leaf);
  assert.equal(foliageOf(nw), null);
  assert.equal(noWindFor(leaf, merged), nw);
  const wall = { name: 'M_Wall', userData: {} };
  assert.equal(noWindFor(wall, merged), wall);
});
