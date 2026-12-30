// The menu panel's layout and hand logic, headless (viewer/panel_layout.js).
import test from 'node:test';
import assert from 'node:assert/strict';
import { PANEL, layoutPanel, paginate, grid, wrap, regionAt, nearestRegion, createPoke, createGate, besideHand, BESIDE } from '../viewer/panel_layout.js';

const tabs = n => Array.from({ length: n }, (_, i) => ({ id: 't' + i, label: 'Tab ' + i }));
const cells = n => Array.from({ length: n }, (_, i) => ({ text: 'Option ' + i, data: { i } }));
const overlap = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;

test('every target is at least 22 mm high, inside the panel, and none overlap (1 to 8 tabs)', () => {
  for (const n of [1, 4, 8]) for (const cols of [1, 2, 3]) {
    const rows = [{ type: 'label', text: 'Group' }, ...grid(cells(14), cols)];
    const page = { title: 'P', rows, footer: { type: 'buttons', cells: cells(2).map(c => ({ ...c, data: { f: c.data.i } })) } };
    const sheets = layoutPanel({ tabs: tabs(n), active: 't0', page }).sheets;
    for (let sheet = 0; sheet < sheets; sheet++) {
      const L = layoutPanel({ tabs: tabs(n), active: 't0', page, sheet });
      for (const r of L.regions) {
        assert.ok(r.h >= 22 && r.w >= 22, `${r.key} ${r.w} x ${r.h}`);
        assert.ok(r.x >= 0 && r.y >= 0 && r.x + r.w <= PANEL.w + 0.01 && r.y + r.h <= PANEL.h + 0.01, `${r.key} outside`);
      }
      L.regions.forEach((a, i) => L.regions.slice(i + 1).forEach(b => assert.ok(!overlap(a, b), `${a.key} over ${b.key}`)));
    }
  }
});

test('content buttons keep 12 mm between them', () => {
  const b = layoutPanel({ tabs: tabs(3), active: 't0', page: { title: 'P', rows: grid(cells(4), 2) } }).regions.filter(r => r.kind === 'button');
  assert.equal(Math.round(b[1].x - b[0].x - b[0].w), 12);
  assert.equal(Math.round(b[2].y - b[0].y - b[0].h), 12);
});

test('a long page is split over sheets: nothing lost, the group label is repeated, the pager stops at the ends', () => {
  const rows = [{ type: 'label', text: 'Floor' }, ...grid(cells(20), 2)];
  const page = { title: 'P', rows }, seen = new Set();
  const n = layoutPanel({ page }).sheets;
  assert.ok(n > 1);
  for (let sheet = 0; sheet < n; sheet++) {
    const L = layoutPanel({ page, sheet });
    assert.equal(L.texts.filter(t => t.text === 'Floor').length, 1);
    for (const r of L.regions) if (r.kind === 'button') seen.add(r.data.i);
    assert.equal(L.regions.find(r => r.icon === 'prev').disabled, sheet === 0);
    assert.equal(L.regions.find(r => r.icon === 'next').disabled, sheet === n - 1);
  }
  assert.equal(seen.size, 20);
  assert.equal(layoutPanel({ page, sheet: 99 }).sheet, n - 1);
  assert.equal(layoutPanel({ page: { title: 'P', rows: grid(cells(4), 2) } }).regions.some(r => r.icon === 'next'), false);
});

test('a label is never the last thing on a sheet', () => {
  const rows = []; for (let i = 0; i < 9; i++) rows.push({ type: 'label', text: 'G' + i }, ...grid(cells(2), 2));
  for (const s of paginate(rows, 210)) assert.notEqual(s.at(-1).type, 'label');
});

test('regionAt and nearestRegion skip disabled buttons; the nearest wins, within reach only', () => {
  const r = [{ x: 0, y: 0, w: 40, h: 30 }, { x: 52, y: 0, w: 40, h: 30 }, { x: 0, y: 42, w: 40, h: 30, disabled: true }];
  assert.equal(regionAt(r, 10, 10), r[0]);
  assert.equal(regionAt(r, 45, 10), null);
  assert.equal(regionAt(r, 10, 50), null);
  assert.equal(nearestRegion(r, 48, 10, 6), r[1]);
  assert.equal(nearestRegion(r, 46, 60, 6), null);
});

test('poke: one press per approach from the front; resting, sliding and reaching from behind press nothing', () => {
  const p = createPoke();
  assert.equal(p.step(0.05, 'a'), null);
  assert.equal(p.step(0.01, 'a'), null);
  assert.equal(p.step(0.002, 'a'), 'a');
  assert.equal(p.step(-0.01, 'a'), null);                             // pushed on through
  assert.equal(p.step(0.004, 'b'), null);                             // slid to the next button
  assert.equal(p.step(0.012, 'b'), null); assert.equal(p.step(0, 'b'), null);   // not far enough back
  p.step(0.03, 'b'); assert.equal(p.step(0, 'b'), 'b');
  p.step(0.03, null); assert.equal(p.step(0, null), null); assert.equal(p.step(-0.002, 'a'), null);   // went in beside a button
  p.step(null); assert.equal(p.step(0, 'a'), null);                   // tracking lost: must approach again
  p.step(-0.2, 'a'); assert.equal(p.step(-0.001, 'a'), null);         // from behind
});

test('palm gate: hysteresis, off without a hand', () => {
  const g = createGate(0.55, 0.35);
  assert.deepEqual([0.5, 0.6, 0.4, 0.3, 0.5, 0.9, null, 0.5].map(v => g(v)), [false, true, true, false, false, true, false, false]);
});

test('besideHand: on the inner side of the left hand, whatever way the visitor faces', () => {
  const near = (a, b) => a.forEach((v, i) => assert.ok(Math.abs(v - b[i]) < 1e-6, `${a} / ${b}`));
  near(besideHand([0, 1.6, 0], [0, 1.2, -0.4]), [BESIDE.side, 1.245, -0.4]);          // facing -Z: to the right (+X)
  near(besideHand([0, 1.6, 0], [0, 1.2, 0.4]), [-BESIDE.side, 1.245, 0.4]);           // facing +Z: right is -X
  near(besideHand([0, 1.6, 0], [0, 1.0, 0], 0), [BESIDE.side, 1.045, 0]);             // hand under the head: the head's yaw
});

test('wrap: words kept, no line over the width', () => {
  const t = 'Saves what you see and shows a link to this view as a QR code', l = wrap(t, 120);
  assert.equal(l.join(' '), t); assert.ok(l.length > 1 && l.every(x => x.length <= 26));
  assert.deepEqual(wrap('', 100), []);
});
