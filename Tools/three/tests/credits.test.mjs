// Credits page logic, headless (viewer/credits.js pure parts): parsing, the page definition.
import test from 'node:test';
import assert from 'node:assert/strict';
import { parseCredits, creditsPage } from '../viewer/credits.js';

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

test('creditsPage: every model with its author and licence, as text', () => {
  const l = parseCredits({ credits: [...Array.from({ length: 7 }, (_, i) => c(i + 1)), c(8, { count: 3, licence: '' })] });
  const d = creditsPage(l);
  assert.equal(d.entries.length, 8);                                  // none left out: the panel splits them over sheets
  assert.deepEqual(d.entries[0], { title: 'Model 1', sub: 'Author 1, CC BY' });
  assert.deepEqual(d.entries[7], { title: 'Model 8 (x3)', sub: 'Author 8' });
  assert.match(d.status(), /^8 models/);
  assert.equal(creditsPage(l.slice(0, 1)).status().startsWith('1 model:'), true);
});
