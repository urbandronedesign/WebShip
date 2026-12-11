// Tour logic, headless (viewer/tour.js pure parts): stop parsing + ordering, yaw from a direction, the fade state
// machine and the autoplay with a fake clock, the key map. The placement + DOM wiring are checked in the viewer.
import test from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from 'three';
import { parseStops, yawFromDirection, turnBetween, createFader, createAutoplay, keyAction, FADE_MS } from '../viewer/tour.js';

const stop = (name, order, extra = {}) => ({ name, position: [1, 1.6, 2], direction: [1, 0, 0], fov: 70, order, ...extra });

test('parseStops: ordered by "order" (file order breaks ties), directions normalised, bad entries dropped', () => {
  const s = parseStops({ stops: [
    stop('C', 2), stop('A', 0), stop('B', 1, { direction: [0, 0, 5] }),
    { name: 'no position', direction: [1, 0, 0], order: 3 },
    { name: 'NaN', position: [0, NaN, 0], direction: [1, 0, 0], order: 4 },
    stop('D', 2),                                                    // same order as C: C first (file order)
    stop('E', undefined),                                            // no order: its file position (6)
  ] });
  assert.deepEqual(s.map(x => x.name), ['A', 'B', 'C', 'D', 'E']);
  assert.deepEqual(s[1].direction, [0, 0, 1]);
  assert.equal(s[0].fov, 70);
  assert.equal(parseStops({ stops: [{ ...stop('X', 0), fov: undefined }] })[0].fov, 90);   // a default
  assert.deepEqual(parseStops(null), []);
  assert.deepEqual(parseStops({}), []);
  assert.deepEqual(parseStops({ stops: 'x' }), []);
});

test('yawFromDirection: rig.rotation.y that turns -Z to look along the direction', () => {
  for (const d of [[0, 0, -1], [1, 0, 0], [0, 0, 1], [-1, 0, 0], [0.6, 0.3, -0.8], [-0.2, -0.5, 0.3]]) {
    const yaw = yawFromDirection(d);
    const f = new THREE.Vector3(0, 0, -1).applyEuler(new THREE.Euler(0, yaw, 0));
    const h = Math.hypot(d[0], d[2]);
    assert.ok(Math.abs(f.x - d[0] / h) < 1e-9 && Math.abs(f.z - d[2] / h) < 1e-9, `direction ${d}`);
    assert.equal(f.y, 0);                                            // only about the vertical: never a pitch
  }
  assert.equal(yawFromDirection([0, 1, 0]), null);                   // straight up: no heading
  assert.equal(yawFromDirection([0, -1, 0]), null);
});

test('turnBetween: the shortest signed turn', () => {
  const near = (a, b) => assert.ok(Math.abs(a - b) < 1e-9, `${a} vs ${b}`);
  near(turnBetween(0, 1), 1);
  near(turnBetween(3, -3), 2 * Math.PI - 6);                         // across +-PI: the short way round
  near(turnBetween(-3, 3), -(2 * Math.PI - 6));
  near(turnBetween(1, 1 + 2 * Math.PI), 0);
  assert.ok(Math.abs(turnBetween(0, Math.PI)) - Math.PI < 1e-9);
});

test('fader: out 350 ms, arrive once at black, in 350 ms, idle', () => {
  const f = createFader(FADE_MS);
  assert.equal(f.busy(), false);
  assert.deepEqual(f.tick(0), { alpha: 0, arrive: null, idle: true });
  f.start(3, 1000);
  assert.equal(f.busy(), true);
  let r = f.tick(1000 + FADE_MS / 2);
  assert.ok(Math.abs(r.alpha - 0.5) < 1e-9 && r.arrive === null && !r.idle);
  r = f.tick(1000 + FADE_MS);
  assert.deepEqual(r, { alpha: 1, arrive: 3, idle: false });         // the placement tick: fully black, now fading back in
  r = f.tick(1000 + FADE_MS + 100);
  assert.equal(r.arrive, null);                                      // arrives exactly once
  assert.ok(r.alpha < 1 && r.alpha > 0);
  r = f.tick(1000 + 2 * FADE_MS);
  assert.deepEqual(r, { alpha: 0, arrive: null, idle: true });
  assert.equal(f.busy(), false);
});

test('fader: the alpha reaches 1 at the arrive tick of a fast clock, and a restart keeps the alpha (no flash)', () => {
  const f = createFader(100);
  f.start(1, 0);
  const r = f.tick(1000);                                            // a long frame past the end of the fade-out
  assert.equal(r.arrive, 1);
  assert.equal(r.alpha, 1);
  const f2 = createFader(100);
  f2.start(1, 0);
  assert.ok(Math.abs(f2.tick(50).alpha - 0.5) < 1e-9);
  f2.start(2, 50);                                                   // retarget mid fade-out: still at 0.5, finishes at t = 100
  assert.ok(Math.abs(f2.tick(50).alpha - 0.5) < 1e-9);
  assert.equal(f2.tick(99).arrive, null);
  assert.equal(f2.tick(100).arrive, 2);
  f2.start(0, 150);                                                  // mid fade-IN (alpha 0.5): goes back out from 0.5
  const m = f2.tick(150);
  assert.ok(Math.abs(m.alpha - 0.5) < 1e-9 && m.arrive === null);
  assert.equal(f2.tick(200).arrive, 0);
});

test('autoplay: dwell after ARRIVAL, wraps, never while busy, stops on input', () => {
  const a = createAutoplay({ count: 3, dwellMs: 8000 });
  assert.equal(a.tick(0, false), -1);                                // not started
  a.start(0, 0);                                                     // standing at stop 0
  assert.equal(a.active, true);
  assert.equal(a.tick(7999, false), -1);
  assert.equal(a.tick(8000, true), -1);                              // busy (a fade running): wait
  assert.equal(a.tick(8000, false), 1);                              // dwell over: stop 1
  assert.equal(a.tick(8001, false), -1);                             // asked once; waits for the arrival
  assert.equal(a.tick(30000, false), -1);
  a.arrived(9000, 1);                                                // the dwell starts when the jump arrives
  assert.equal(a.tick(16999, false), -1);
  assert.equal(a.tick(17000, false), 2);
  a.arrived(18000, 2);
  assert.equal(a.tick(26000, false), 0);                             // wraps
  a.arrived(27000, 0);
  a.stop();                                                          // any key / click / wheel
  assert.equal(a.active, false);
  assert.equal(a.tick(1e9, false), -1);
  a.arrived(28000, 1);                                               // an arrival after stop() does not restart it
  assert.equal(a.tick(1e9, false), -1);
});

test('autoplay: from no stop (-1) it goes to stop 0 first; one stop never plays', () => {
  const a = createAutoplay({ count: 4, dwellMs: 1000 });
  a.start(0, -1);
  assert.equal(a.tick(1000, false), 0);
  const one = createAutoplay({ count: 1, dwellMs: 1000 });
  one.start(0, 0);
  assert.equal(one.active, false);
  assert.equal(one.tick(5000, false), -1);
});

test('keyAction: 1-9 jump (visitor mode, stop must exist), N next, P previous (visitor mode)', () => {
  assert.deepEqual(keyAction('Digit1', 5, true), { go: 0 });
  assert.deepEqual(keyAction('Numpad5', 5, true), { go: 4 });
  assert.equal(keyAction('Digit6', 5, true), null);                  // no sixth stop: the key is not ours
  assert.equal(keyAction('Digit0', 5, true), null);
  assert.equal(keyAction('Digit1', 5, false), null);                 // ?debug=1: 1 is "shaded"
  assert.deepEqual(keyAction('KeyN', 5, false), { next: true });
  assert.deepEqual(keyAction('KeyN', 5, true), { next: true });
  assert.deepEqual(keyAction('KeyP', 5, true), { prev: true });
  assert.equal(keyAction('KeyP', 5, false), null);                   // ?debug=1: P is "probes"
  assert.equal(keyAction('KeyW', 5, true), null);
});
