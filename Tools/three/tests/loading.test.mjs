// Loading experience, headless (viewer/loading.js pure parts): the byte progress aggregator + fetch counter, the URL ->
// step map, the near-first ordering compress.mjs uses, and the QR encoder (Reed-Solomon vector from the QR tutorials,
// full matrices produced by the segno library with the mask forced). The overlay / VR panel are checked in the viewer.
import test from 'node:test';
import assert from 'node:assert/strict';
import { createProgress, applyManifest, stepForUrl, fileKey, nearFirst, trackFetch, qrEncode, qrData, rsDivisor, rsRemainder, fmtMB } from '../viewer/loading.js';

// Reference matrices: segno 1.6 make(text, error='m', mode='byte', mask=<mask>), 14 / 26 / 122 / 213 bytes = exactly the
// capacity of versions 1 / 2 / 7 / 10 at level M (a fuller code has no padding bytes, where libraries differ).
const SEGNO = [
  { text: "!(/6=DKRY`gnu\"", version: 1, mask: 3, rows: [
    '111111101110001111111',
    '100000101100101000001',
    '101110100111101011101',
    '101110101101101011101',
    '101110100001001011101',
    '100000100100001000001',
    '111111101010101111111',
    '000000001001100000000',
    '101101110010001001011',
    '010001010010000000001',
    '110100110101000101001',
    '100110011101000100000',
    '100010111011110110000',
    '000000001000100000100',
    '111111101101000111110',
    '100000101110010100101',
    '101110100010100100110',
    '101110101100110011010',
    '101110101011100000000',
    '100000100000111101001',
    '111111101011011101100'
  ] },
  { text: "!(/6=DKRY`gnu\")07>ELSZahov", version: 2, mask: 5, rows: [
    '1111111000010000101111111',
    '1000001010101110101000001',
    '1011101011001000101011101',
    '1011101011000000001011101',
    '1011101001110000001011101',
    '1000001000111010001000001',
    '1111111010101010101111111',
    '0000000011001010000000000',
    '1000001011011011111001110',
    '0101100100011111100111000',
    '1010101111101011101100101',
    '1000100100110000001010001',
    '1000101011001100101010010',
    '1110110100001011000101000',
    '1001101100001101011011101',
    '1010110011110001110010111',
    '1001001000100011111110101',
    '0000000011010110100011100',
    '1111111001010010101010111',
    '1000001000010000100011000',
    '1011101000011111111111000',
    '1011101001110011111111111',
    '1011101000101000000101001',
    '1000001001101011110111001',
    '1111111010001000110101101'
  ] },
  { text: "!(/6=DKRY`gnu\")07>ELSZahov#*18?FMT[bipw$+29@GNU\\cjqx%,3:AHOV]dkry&-4;BIPW^elsz'.5<CJQX_fmt!(/6=DKRY`gnu\")07>ELSZahov#*18?F", version: 7, mask: 2, rows: [
    '111111100100100111110100000000101000101111111',
    '100000100110010111111011111000000001001000001',
    '101110101011111110111100101011111101001011101',
    '101110101101101010111010001001000001101011101',
    '101110101110011000001111110111100011101011101',
    '100000101100000111001000101110100100001000001',
    '111111101010101010101010101010101010101111111',
    '000000001111000001001000111101001111100000000',
    '101111100111000011111111100000110000101111100',
    '000000000010001110101110010001110001110001101',
    '110100101011011110111100110001010110000010000',
    '011010011111000011100000000001100000100001110',
    '011100101001100100100001110001010100001000100',
    '101101000000111111001101110010100100110010011',
    '000000111001100101111011111101000111001111000',
    '010111010110000010010101111010001111111111111',
    '000010101101100001110110100101100001110101011',
    '100111001011011111111011010110110001100111101',
    '100010101111011010100010100011010000011000010',
    '011110001100111001110000100111011010100110100',
    '010011111110000100101111110000000110111111010',
    '001010001101110010001000110011110001100010000',
    '001010101110110101101010101101101011101010110',
    '010110001001001000011000100100101100100010111',
    '100011111101001110101111111001010100111110011',
    '111011001111001000110011010111101000101001001',
    '000110100000100100101110010011011110110011100',
    '101001011101011000110111101001000110010111101',
    '000101101011000001101001100000010010010011101',
    '110001001001000000110100100101110101100100101',
    '111110101110101110001011001010101011010110000',
    '110110001101110111100011100110111101000001100',
    '101000111100100110100001011100110100101101001',
    '010010011000011100111111010010101000110001001',
    '000010100010111000100111100001011000010101110',
    '011110010011101110011111101111101000011001110',
    '100110101000111100001111100001100000111110111',
    '000000001011111011101000110101101101100011011',
    '111111100000011010001010101011100111101011000',
    '100000101011011000111000101010010000100010100',
    '101110101110100101001111101100010011111111001',
    '101110101110101000010100010010111000010111111',
    '101110101011000111000010001000010111100100110',
    '100000100011111001001000010101111101100001100',
    '111111101000000010000110110001100110011111110'
  ] },
  { text: "!(/6=DKRY`gnu\")07>ELSZahov#*18?FMT[bipw$+29@GNU\\cjqx%,3:AHOV]dkry&-4;BIPW^elsz'.5<CJQX_fmt!(/6=DKRY`gnu\")07>ELSZahov#*18?FMT[bipw$+29@GNU\\cjqx%,3:AHOV]dkry&-4;BIPW^elsz'.5<CJQX_fmt!(/6=DKRY`gnu\")07>ELSZahov#*18?FM", version: 10, mask: 7, rows: [
    '111111100011000101111001101001110111011101111011001111111',
    '100000100100001100010011101101011011001011000101001000001',
    '101110100100011101000101111000001010011011101011001011101',
    '101110100111010011100101001001100111010001010101001011101',
    '101110100100110111101011111111110100101001110101001011101',
    '100000101010101011001001101000110011001110111110001000001',
    '111111101010101010101010101010101010101010101010101111111',
    '000000000101101100110101001000100010101000000100000000000',
    '100101101101000111011111001111110100111010110110110100000',
    '100011010000100000111101001010001100100001000000000001110',
    '011011100110001000110110110010010111000010000011111010101',
    '001111010001101001111001001110010001111111010111010111001',
    '000000110010010111110010100011001000101110101011001011100',
    '010010000000010010001110000101001111000110000111010110001',
    '001110100100111000001110011111010001111111101001010110000',
    '010110000000000010000100110001000110101101111010001001000',
    '101100110000100111000010010100001111100101101101001100001',
    '010010001011000101110110011011000001101000001001001001100',
    '100010110011011111110010000110111010011111000011101110101',
    '011011011100000101000001110001011100011101100001011000010',
    '011111111101100110010001001010100000101111110010100011110',
    '000000010101010100100110000100010001000100011000000111001',
    '011101100110001010100001000010010011000000110010010101101',
    '110100000101001101100000111011001111111101010100011000011',
    '110110110011011100000010100110011110110111001111011110001',
    '110001010001000111101010010000011110010010010110000011010',
    '101011111100111011001101111111100000010011010000111111110',
    '000010001000010000000110111000101011110110101101100010000',
    '000110101000010000100010011010111011110000111001101010111',
    '011110001001101100100110001000111000001110010001100011100',
    '100111111011010100000111001111111010010011011001111111001',
    '001110000110010000110110000111011110110101111011101110001',
    '011011100110110000110010001110110101111110010111100101000',
    '001100000011101110010011011000001100010000000100110100000',
    '111000101110110000000100100001100010000111111011001010100',
    '110110010101001100010110101000101100101100001001011100011',
    '100000100111100101011011011100011001100110111010010100001',
    '001101011000000001100010000011100011010101001010111011011',
    '111110100001100001110000010101100010110100000010010110000',
    '011111000101101111100101001010101101000110101100111010011',
    '011100101100111001001101111100011101101101011110101100100',
    '000000011001100110110111010001001001011001000001011000100',
    '100000110101100010010110110011101001100001101001011000111',
    '110101000011100000111110011110010011101110111101100001010',
    '111100111101000010000100011101010001101111010011000101001',
    '100101000101101110010111010101010101100110011100001100000',
    '101001100000110010001001101101100011110011000011101111001',
    '111110011011110000100101000100100000110110000001110011010',
    '000000110001101101000101011111101111111011001100111110100',
    '000000001011110010110000001000110010000011011011100010011',
    '111111100100101010100111111010111011101110011000101011000',
    '100000101100101000000101011000111111101001001010100010001',
    '101110100000101110000011001111101010110100001000111110010',
    '101110101100001110000100001011111100101111010100010000111',
    '101110100101101010100101110111100100101111100101101111001',
    '100000100000010101001011000110010101111000010100100101000',
    '111111101011111101010000010100110110110010010100101000010'
  ] }
];

const MANIFEST = { gltf: { file: 'scene.gltf', bytes: 1000 }, parts: [{ file: 'scene_0.bin', bytes: 4000 }, { file: 'scene_1.bin', bytes: 3000 }],
  textures: [{ file: 'tex/0.ktx2', bytes: 2000 }, { file: 'tex/1.ktx2', bytes: 4000 }] };

test('progress: bytes per step against the manifest totals, percent over all of them', () => {
  const p = createProgress([{ name: 'scene' }, { name: 'textures' }]);
  applyManifest(p, MANIFEST);
  let s = p.snapshot();
  assert.equal(s.total, 14000); assert.equal(s.loaded, 0); assert.equal(s.percent, 0);
  p.received('scene', 4000); p.received('textures', 3000);
  s = p.snapshot();
  assert.equal(s.loaded, 7000); assert.equal(s.percent, 50); assert.equal(s.step, 'textures');
  assert.deepEqual(s.steps.map(x => [x.name, x.loaded, x.total]), [['scene', 4000, 8000], ['textures', 3000, 6000]]);
  p.finish('scene'); p.finish('textures');
  assert.equal(p.snapshot().percent, 100);
});

test('progress: more bytes than expected grow the total (never above 100 %); the first expectation of a file wins', () => {
  const p = createProgress([{ name: 'scene' }]);
  p.expect('scene', 'scene_c/a.bin', 100); p.expect('scene', 'scene_c/a.bin', 999);   // Content-Length after the manifest: ignored
  assert.equal(p.snapshot().total, 100);
  p.received('scene', 150);
  const s = p.snapshot();
  assert.equal(s.total, 150); assert.equal(s.percent, 100);
});

test('progress: steps without bytes count their weight; finishAll reaches 100', () => {
  const p = createProgress([{ name: 'scene' }, { name: 'probes', weight: 1000 }]);
  p.expect('scene', 'k', 1000);
  p.received('scene', 1000); p.finish('scene');
  assert.equal(p.snapshot().percent, 50);                  // probes (1000 virtual bytes) not done
  p.begin('probes'); assert.equal(p.snapshot().step, 'probes');
  p.finishAll();
  assert.equal(p.snapshot().percent, 100);
  assert.equal(p.snapshot().total, 1000);                  // virtual bytes are not shown as MB
});

test('progress: change listeners get a snapshot; MB formatting', () => {
  const p = createProgress([{ name: 'scene' }]); const seen = [];
  p.onChange(s => seen.push(s.percent));
  p.expect('scene', 'k', 200); p.received('scene', 100);
  assert.equal(seen.at(-1), 50);
  assert.equal(fmtMB(3 * 1048576), '3.0'); assert.equal(fmtMB(61.4 * 1048576), '61');
});

test('stepForUrl / fileKey: which step a request belongs to', () => {
  assert.equal(stepForUrl('scene/collision.glb'), 'collision');
  assert.equal(stepForUrl('https://x.github.io/a/scene/collision.json?v=2'), 'collision');
  assert.equal(stepForUrl('scene/scene_c/scene.gltf'), 'scene');
  assert.equal(stepForUrl('scene/scene_c/scene_3.bin'), 'scene');
  assert.equal(stepForUrl('scene/scene_c.glb'), 'scene');
  assert.equal(stepForUrl('scene/scene_c/tex/12.ktx2'), 'textures');
  assert.equal(stepForUrl('scene/probes.json'), 'probes');
  assert.equal(stepForUrl('scene/lights.json'), 'lights');
  assert.equal(stepForUrl('scene/sky.hdr'), 'lights');
  assert.equal(stepForUrl('https://cdn.jsdelivr.net/npm/three@0.186.1/build/three.module.js'), null);
  assert.equal(stepForUrl('site.json'), null);
  assert.equal(fileKey('https://x.io/a/scene/scene_c/scene_0.bin?x=1'), 'scene_c/scene_0.bin');
  assert.equal(fileKey('scene/scene_c/tex/1.ktx2'), 'scene_c/tex/1.ktx2');
});

test('trackFetch: counts the bytes of the scene responses, ignores the rest, restores fetch', async () => {
  const body = n => new Response(new Uint8Array(n), { headers: { 'content-length': String(n) } });
  const fake = { fetch: async url => (String(url).includes('x.js') ? body(10) : body(2500)) };
  const orig = fake.fetch, p = createProgress([{ name: 'scene' }, { name: 'textures' }]);
  const restore = trackFetch(p, fake);
  assert.notEqual(fake.fetch, orig);
  const r = await fake.fetch('scene/scene_c/scene_0.bin');
  assert.equal(p.snapshot().steps[0].total, 2500);         // Content-Length expected at once
  assert.equal((await r.arrayBuffer()).byteLength, 2500);  // the consumer still gets every byte
  await (await fake.fetch('scene/scene_c/tex/0.ktx2')).arrayBuffer();
  await (await fake.fetch('cdn/x.js')).arrayBuffer();
  const s = p.snapshot();
  assert.deepEqual(s.steps.map(x => x.loaded), [2500, 2500]);
  assert.equal(s.percent, 100);                            // every expected byte is in
  assert.equal(s.loaded, 5000);
  restore(); assert.equal(fake.fetch, orig);
});

test('nearFirst: boxes sorted by distance from the start point, ties keep the input order', () => {
  const box = (id, x0, x1, y = [0, 3], z = [0, 1]) => ({ id, min: [x0, y[0], z[0]], max: [x1, y[1], z[1]] });
  const items = [box('far', 100, 110), box('inside', -1, 1), box('tieB', 5, 6), box('near', 2, 3), box('tieA', -6, -5), box('above', -1, 1, [8, 9])];
  const r = nearFirst(items, [0, 1, 0]);
  assert.deepEqual(r.map(x => x.id), ['inside', 'near', 'tieB', 'tieA', 'above', 'far']);
  assert.deepEqual(r.map(x => x.nearest_m), [0, 2, 5, 5, 7, 100]);
  assert.equal(items[0].nearest_m, undefined);             // the input is not modified
  // distance is to the box, in 3D: 3-4-12 -> 13
  assert.equal(nearFirst([{ id: 'd', min: [3, 4, 12], max: [5, 6, 14] }], [0, 0, 0])[0].nearest_m, 13);
});

test('QR: Reed-Solomon of the tutorial vector (HELLO WORLD, version 1-M, 10 codewords)', () => {
  const data = [32, 91, 11, 120, 209, 114, 220, 77, 67, 64, 236, 17, 236, 17, 236, 17];
  assert.deepEqual(rsRemainder(data, rsDivisor(10)), [196, 35, 39, 119, 235, 215, 231, 226, 93, 23]);
});

test('QR: byte-mode data codewords (mode 0100, count, bytes, terminator, 0xEC / 0x11 padding)', () => {
  const d = qrData([...Buffer.from('HELLO WORLD')], 1);
  assert.equal(d.length, 16);
  assert.deepEqual(d.slice(0, 4), [0x40, 0xB4, 0x84, 0x54]);   // 0100 | 00001011 | 'H' 0x48 ...
  assert.deepEqual(d.slice(13), [0xEC, 0x11, 0xEC]);
});

test('QR: matrices equal the segno reference (versions 1, 2, 7, 10; mask forced)', () => {
  for (const r of SEGNO) {
    const q = qrEncode(r.text, { mask: r.mask });
    assert.equal(q.version, r.version);
    assert.equal(q.size, r.rows.length);
    assert.deepEqual(q.modules.map(row => row.map(b => (b ? '1' : '0')).join('')), r.rows, `version ${r.version}`);
  }
});

test('QR: the automatic mask yields a code with the fixed patterns; too long is refused', () => {
  const q = qrEncode('https://example.github.io/serre-grp01/?tour=auto');
  const m = q.modules, n = q.size;
  assert.ok(q.mask >= 0 && q.mask < 8);
  for (const [x0, y0] of [[0, 0], [n - 7, 0], [0, n - 7]])    // finder: dark ring, light ring, 3 x 3 core
    for (let d = 0; d < 7; d++) for (let e = 0; e < 7; e++) {
      const ring = Math.max(Math.abs(d - 3), Math.abs(e - 3));
      assert.equal(m[y0 + e][x0 + d], ring !== 2, `finder ${x0},${y0} ${d},${e}`);
    }
  for (let i = 8; i < n - 8; i++) { assert.equal(m[6][i], i % 2 === 0); assert.equal(m[i][6], i % 2 === 0); }   // timing
  assert.equal(m[n - 8][8], true);                          // the dark module
  // format information: 15 bits, a valid BCH(15,5) code word once the 0x5412 mask is removed (read the copy by the top-left finder)
  const bit = (x, y) => (m[y][x] ? 1 : 0);
  const xy = [[8, 0], [8, 1], [8, 2], [8, 3], [8, 4], [8, 5], [8, 7], [8, 8], [7, 8], [5, 8], [4, 8], [3, 8], [2, 8], [1, 8], [0, 8]];
  let f = 0; xy.forEach(([x, y], i) => { f |= bit(x, y) << i; });
  f ^= 0x5412;
  assert.equal(f >> 13, 0);                                 // level M = 00
  assert.equal((f >> 10) & 7, q.mask);
  let r = f >> 10; for (let i = 0; i < 10; i++) r = (r << 1) ^ ((r >>> 9) * 0x537);
  assert.equal(f & 0x3FF, r & 0x3FF);
  assert.throws(() => qrEncode('x'.repeat(214)), /do not fit/);
  assert.equal(qrEncode('x'.repeat(213)).version, 10);
});
