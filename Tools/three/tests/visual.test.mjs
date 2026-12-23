// The visual gate's metrics, headless: SSIM / PSNR on synthetic images, the diff, the report writer.
import test from 'node:test';
import assert from 'node:assert/strict';
import { ssim, psnr, toGrey, diffPixels, blackShare, blackWarning } from './visual/ssim.mjs';
import { report } from './visual/compare.mjs';

const W = 64, H = 48;
// deterministic texture: gradient + a checker, so the windows have variance
const base = () => { const d = new Uint8Array(W * H); for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) d[y * W + x] = (x * 3 + y * 2 + (((x >> 2) + (y >> 2)) & 1) * 60) & 255; return { width: W, height: H, data: d }; };
const noised = (img, amp) => { let s = 12345; const d = img.data.map(v => { s = (s * 1103515245 + 12345) >>> 0; return Math.max(0, Math.min(255, v + ((s >>> 16) % (2 * amp + 1)) - amp)); }); return { ...img, data: Uint8Array.from(d) }; };
const shifted = (img, dx) => { const d = new Uint8Array(img.data.length); for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) d[y * W + x] = img.data[y * W + Math.min(W - 1, x + dx)]; return { ...img, data: d }; };

test('an image against itself: SSIM 1, PSNR infinite', () => {
  const a = base();
  assert.equal(ssim(a, a), 1);
  assert.equal(psnr(a, a), Infinity);
});

test('noise and a shift lower SSIM below 0.99, PSNR stays sane', () => {
  const a = base(), n = noised(a, 25), s = shifted(a, 3);
  assert.ok(ssim(a, n) < 0.99, `noised ${ssim(a, n)}`);
  assert.ok(ssim(a, s) < 0.99, `shifted ${ssim(a, s)}`);
  const p = psnr(a, n);
  assert.ok(p > 15 && p < 40, `psnr ${p}`);
  assert.ok(ssim(a, noised(a, 2)) > ssim(a, n), 'less noise, more similar');
});

test('different sizes throw; grey conversion and the diff', () => {
  assert.throws(() => ssim(base(), { width: 8, height: 8, data: new Uint8Array(64) }));
  assert.deepEqual([...toGrey(Uint8Array.from([255, 255, 255, 0, 0, 0]), 2, 1, 3)], [255, 0]);
  assert.deepEqual([...diffPixels(Uint8Array.from([10, 10, 10, 255]), Uint8Array.from([20, 10, 70, 255]), 4, 4)], [40, 0, 240, 255]);
});

test('an almost black view warns, a dark but readable one does not', () => {
  const img = black => Uint8Array.from({ length: 1000 }, (_, i) => (i < black ? 3 : 120));
  assert.equal(blackShare(img(860)), 0.86);
  assert.match(blackWarning('00_start', blackShare(img(860))), /00_start is 86% black.*start point/);
  assert.equal(blackWarning('00_start', blackShare(img(513))), null);
  assert.equal(blackWarning('00_start', null), null, 'no measure, no warning');
});

test('the report: table, PASS / FAIL per view, stats deltas', () => {
  const md = report({ dirA: 'A', dirB: 'B', threshold: 0.97,
    results: [{ view: '00_start', ssim: 0.99, psnr: 40, pass: true }, { view: '01_x', ssim: 0.5, psnr: 18.2, pass: false }, { view: '02_y', ssim: null, psnr: null, pass: false, note: 'missing in B' }],
    statsA: [{ view: '00_start', calls: 100, tris: 5000, seconds: 12, exposure: 1.2, errors: [] }],
    statsB: [{ view: '00_start', calls: 90, tris: 5000, seconds: 13, exposure: 1.2, errors: [] }] });
  assert.match(md, /\| 00_start \| 0\.9900 \| 40\.0 \| PASS \|/);
  assert.match(md, /\| 01_x \| 0\.5000 \| 18\.2 \| FAIL \|/);
  assert.match(md, /missing in B/);
  assert.match(md, /\*\*FAIL\*\*: 1 of 3/);
  assert.match(md, /100 -> 90 \(-10\)/);
});
