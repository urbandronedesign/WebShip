// Adaptive-quality controller logic, headless: fake clock, no renderer (the wiring is checked in the viewer).
import test from 'node:test';
import assert from 'node:assert/strict';
import { median, percentile, xrScaleFor, createController } from '../viewer/quality.js';

// feed `ms` of frames of `dt` each; returns every value change as [t, value]
function run(c, t0, ms, dt) {
  const ch = []; let t = t0;
  for (; t < t0 + ms; t += dt) { const v = c.frame(t, dt); if (v !== null) ch.push([t, v]); }
  return { ch, t };
}
const vr = (o = {}) => createController({ targetHz: 90, value: 0.5, lo: 0.3, hi: 1, step: 0.1, dir: 1, ...o });

test('median and percentile', () => {
  assert.equal(median([3, 1, 2]), 2);
  assert.equal(median([4, 1, 2, 3]), 2.5);
  assert.equal(median([]), 0);
  assert.equal(percentile([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 0.95), 10);
});

test('rolling window: a spike does not move the median, the p95 shows it', () => {
  const c = vr(); let t = 0;
  for (let i = 0; i < 90; i++) { c.frame(t, i === 40 ? 40 : 11); t += 11; }
  const s = c.stats();
  assert.equal(s.median, 11);
  assert.ok(s.p95 <= 40 && s.n <= 91);
});

test('defaults by device string', () => {
  assert.equal(xrScaleFor('Mozilla/5.0 (X11; Linux) OculusBrowser/30.0 Quest 3 Mobile VR'), 1.0);
  assert.equal(xrScaleFor('... Quest 2 ...'), 0.85);
  assert.equal(xrScaleFor('... Quest Pro ...'), 1.0);
  assert.equal(xrScaleFor('some other headset'), 0.9);
  assert.equal(xrScaleFor(), 0.9);
});

test('lowers only after 1 s over target + 10 %, one step at a time', () => {
  const c = vr();
  assert.equal(run(c, 0, 900, 14).ch.length, 0);          // 900 ms over: not yet
  const r = run(c, 0, 3000, 14);                          // 14 ms > 11.1 * 1.1
  assert.ok(r.ch.length >= 2 && r.ch[0][0] >= 1000 && r.ch[0][0] < 1500);
  assert.equal(r.ch[0][1], 0.6);
  assert.ok(r.ch[1][0] - r.ch[0][0] >= 1000);             // a step per second at most
});

test('within 10 % of the target is not "over"', () => {
  const c = vr();
  assert.equal(run(c, 0, 5000, 11.1 * 1.09).ch.length, 0);
});

test('clamps at both ends', () => {
  const c = vr({ value: 0.95 });
  const down = run(c, 0, 8000, 20);
  assert.equal(c.value, 1);
  assert.equal(down.ch.at(-1)[1], 1);
  const u = vr({ value: 0.35, raiseBelow: 0.7 });
  run(u, 0, 30000, 5);
  assert.equal(u.value, 0.3);
});

test('raises only after 3 s under 70 % of target', () => {
  const c = vr({ value: 0.8 });
  assert.equal(run(c, 0, 2900, 6).ch.length, 0);          // 6 ms < 7.8 ms, but only 2.9 s
  const r = run(c, 2900, 4000, 6);
  assert.ok(r.ch.length >= 1 && r.ch[0][0] >= 3000);
  assert.ok(Math.abs(r.ch[0][1] - 0.7) < 1e-9);
});

test('no oscillation: a failed raise doubles the wait', () => {
  const c = vr({ value: 0.5, raiseBelow: 1.03 });
  let t = 0; const raises = [];
  for (let k = 0; k < 6; k++) {
    // fast (meets target) until it raises, then too slow until it lowers again
    const before = c.value;
    for (let i = 0; i < 4000 && c.value >= before; i++) { const v = c.frame(t, 11); t += 11; if (v !== null && v < before) { raises.push(t); break; } }
    let n = 0;
    while (c.value < before && n++ < 2000) { c.frame(t, 16); t += 16; }
    // lowered once back to the former value (or beyond)
    while (c.frame(t, 16) === null && n++ < 4000) t += 16;
  }
  assert.ok(c.backoff > 1, 'backoff grew');
  assert.ok(c.changes < 40, `bounded changes (${c.changes})`);
});

test('setTarget and bad frames', () => {
  const c = vr();
  c.setTarget(72);
  assert.equal(c.targetHz, 72);
  assert.equal(c.frame(0, 5000), null);                   // a 5 s pause is not a frame
  assert.equal(c.stats().n, 0);
});

test('desktop shape: pixel ratio steps down by 0.125 within [0.75, 2]', () => {
  const c = createController({ targetHz: 60, value: 2, lo: 0.75, hi: 2, step: 0.125, dir: -1 });
  const r = run(c, 0, 20000, 30);
  assert.equal(r.ch[0][1], 1.875);
  assert.equal(c.value, 0.75);
});
