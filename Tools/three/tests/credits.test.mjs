// Credits page logic, headless (viewer/credits.js pure parts): parsing, labels, paging, the page definition.
import test from 'node:test';
import assert from 'node:assert/strict';
import { parseCredits, creditLabel, pageItems, pageCount, creditsPage, PER_PAGE } from '../viewer/credits.js';

const c = (n, extra = {}) => ({ name: `Model ${n}`, author: `Author ${n}`, licence: 'CC BY', count: 1, ...extra });

test('parseCredits: clean entries, junk dropped, urls only http(s), count at least 1', () => {
  const l = parseCredits({ credits: [c(1, { url: 'https://example.com/m' }), c(2, { url: 'javascript:alert(1)', count: 0 }),
    { name: '  ', author: '' }, null, 'x', { name: 'Only name' }, c(3, { licence: undefined })] });
  assert.deepEqual(l.map(x => x.name), ['Model 1', 'Model 2', 'Only name', 'Model 3']);
  assert.equal(l[0].url, 'https://example.com/m');
  assert.equal(l[1].url, '');                                         // never a script URL
  assert.equal(l[1].count, 1);
  assert.equal(l[2].author, 'Unknown author');
  assert.equal(l[3].licence, '');
  assert.deepEqual(parseCredits(null), []);
  assert.deepEqual(parseCredits({ credits: 'x' }), []);
  assert.deepEqual(parseCredits({}), []);
});

test('creditLabel: name, author, licence', () => {
  assert.equal(creditLabel(parseCredits({ credits: [c(1)] })[0]), 'Model 1 - Author 1 (CC BY)');
  assert.equal(creditLabel({ name: 'A', author: 'B', licence: '' }), 'A - B');
});

test('pageItems: PER_PAGE entries then More when there are several pages; wraps', () => {
  const l = parseCredits({ credits: Array.from({ length: 14 }, (_, i) => c(i + 1)) });
  assert.equal(pageCount(l.length), 3);
  const p0 = pageItems(l, 0), p2 = pageItems(l, 2);
  assert.equal(p0.length, PER_PAGE + 1);
  assert.deepEqual(p0.at(-1), { id: 'more', label: 'More (1/3)' });
  assert.equal(p2.length, 2 + 1);                                     // 14 = 6 + 6 + 2
  assert.equal(pageItems(l, 3)[0].id, 'c0');                          // wraps to the first page
  const few = pageItems(l.slice(0, 3), 0);
  assert.deepEqual(few.map(x => x.id), ['c0', 'c1', 'c2']);           // one page: no More button
});

test('creditsPage: More turns the page and notifies; entries do nothing', () => {
  const l = parseCredits({ credits: Array.from({ length: 8 }, (_, i) => c(i + 1)) });
  const d = creditsPage(l);
  let changed = 0; d.onChange(() => changed++);
  assert.equal(d.max, PER_PAGE + 1);
  assert.equal(d.items()[0].id, 'c0');
  assert.equal(d.press('c0'), false);
  assert.equal(d.press('more'), true);
  assert.equal(changed, 1);
  assert.equal(d.items()[0].id, 'c6');
  assert.match(d.status(), /^8 models/);
  assert.equal(creditsPage(l.slice(0, 1)).status().startsWith('1 model:'), true);
});
