// Phones and tablets, the pure part (viewer/touch.js). In a browser: tests/visual/touch_session.mjs.
import test from 'node:test';
import assert from 'node:assert/strict';
import { STICK, GAIN, stickVector, dragLook, viewFov, panelScale } from '../viewer/touch.js';

const near = (a, b, d = 1e-6) => assert.ok(Math.abs(a - b) <= d, `${a} != ${b}`);

test('stick: nothing near the centre, forward is up, full push is the maximum in any direction and beyond the circle', () => {
  assert.deepEqual(stickVector(0, 0), { x: 0, y: 0 });
  assert.deepEqual(stickVector(3, 3), { x: 0, y: 0 });
  const up = stickVector(0, -STICK.radius); near(up.x, 0); near(up.y, STICK.max);
  const right = stickVector(500, 0); near(right.x, STICK.max); near(right.y, 0);
  const diag = stickVector(-300, 300); near(Math.hypot(diag.x, diag.y), STICK.max); assert.ok(diag.x < 0 && diag.y < 0);
  const half = stickVector(0, -STICK.radius / 2); assert.ok(half.y > 0.4 && half.y < 1);
});

test('drag: the picture follows the finger, and the view never tips over', () => {
  const r = dragLook(0, 0, 100, 0, 75, 800); assert.ok(r.yaw > 0); near(r.pitch, 0);      // finger right = the head turns left
  assert.ok(dragLook(0, 0, 0, 50, 75, 800).pitch > 0);                                     // finger down = looks up
  // at the centre of the view a point moves GAIN times as far as the finger
  near(Math.tan(dragLook(0, 0, 0, 1, 75, 800).pitch) * 400 / Math.tan(75 * Math.PI / 360), GAIN, 1e-3);
  assert.ok(dragLook(0, 0, 0, 1e5, 75, 800).pitch < Math.PI / 2);
  assert.ok(dragLook(0, 0, 0, -1e5, 75, 800).pitch > -Math.PI / 2);
});

test('field of view: unchanged on a wide view, higher on a phone held upright, never over 95', () => {
  for (const a of [16 / 9, 4 / 3, 1, 844 / 390]) assert.equal(viewFov(a), 75);
  assert.equal(viewFov(390 / 844), 95);
  assert.ok(viewFov(0.7) > 75 && viewFov(0.7) < 95);
});

test('menu: fits every screen, buttons a finger can press', () => {
  for (const [w, h] of [[320, 568], [390, 844], [844, 390], [820, 1180], [1180, 820]]) {
    const dist = 0.25, fov = viewFov(w / h), s = panelScale({ fov, aspect: w / h, heightPx: h, dist });
    const px = h / (2 * dist * Math.tan(fov * Math.PI / 360)) * s / 1000;                  // screen pixels per panel mm
    assert.ok(360 * px <= w * 0.95 && 270 * px <= h * 0.87, `${w} x ${h}: ${360 * px} x ${270 * px}`);
    assert.ok(32 * px >= 26, `${w} x ${h}: a button is ${32 * px} px high`);
    assert.ok(px <= 1.8 + 1e-9);
  }
});
