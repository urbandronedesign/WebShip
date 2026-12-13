// Ambient sounds, headless: the effects.json "audio" list (new and old format), the distance model from radius_m, the
// export step's file plan + audio.json, the no-ffmpeg fallback, and that the packagers carry audio/. What it sounds like
// (positioning, the first-gesture start, the mute button) is checked in a browser.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { parseAudio, distanceModel, gainAt, pickSupport, safeFile, readMuted, writeMuted, createAudio, STORE_KEY, DEFAULT_RADIUS_M } from '../viewer/audio.js';
import { planAudio, buildAudioJson, ffmpegArgs, findFfmpeg, runAudio } from '../audio_export.mjs';
import { copyScene } from '../publish_files.mjs';

// the old effects.json of a real project (Serre): four sound anchors, no file
const OLD = { frame: 'gltf-metres', effects: [], audio: [
  { name: 'Birds', position: [1, 2, 3], asset: 'a' }, { name: 'Fountain', position: [4, 5, 6], asset: 'b' },
  { name: 'Wind', position: [7, 8, 9], asset: 'c' }, { name: 'Crowd', position: [0, 0, 0], asset: 'd' }] };
const NEW = { frame: 'gltf-metres', audio: [
  { name: 'Fountain', position: [1, 0, 2], asset: 'x', sound: 'fountain', file: 'audio/fountain.wav', volume: 0.5, radius_m: 20, loop: true, source: 'tm' },
  { name: 'Fountain 2', position: [5, 0, 2], file: 'audio/fountain.wav' },
  { name: 'Forest', position: [9, 0, 9], file: 'audio/forest.wav', volume: 3, radius_m: -1, loop: false },
  { name: 'Missing', position: [0, 0, 0], file: null }, { name: 'Bad', position: [1, 2], file: 'audio/x.wav' },
  { name: 'Evil', position: [1, 2, 3], file: '../../secret.wav' }, { name: 'Abs', position: [1, 2, 3], file: 'C:\\x.wav' }] };

test('an old effects.json (no file) and garbage give no sound and no error', () => {
  assert.deepEqual(parseAudio(OLD), []);
  for (const j of [null, undefined, {}, { audio: 'x' }, { audio: [null, 3, {}] }, []]) assert.deepEqual(parseAudio(j), []);
});

test('the new format: defaults, clamps, shared files, bad entries dropped, no path escapes', () => {
  const a = parseAudio(NEW);
  assert.deepEqual(a.map(x => x.name), ['Fountain', 'Fountain 2', 'Forest']);
  assert.deepEqual([a[0].volume, a[0].radius_m, a[0].loop], [0.5, 20, true]);
  assert.deepEqual([a[1].volume, a[1].radius_m, a[1].loop], [1, DEFAULT_RADIUS_M, true]);   // defaults
  assert.deepEqual([a[2].volume, a[2].radius_m, a[2].loop], [1, DEFAULT_RADIUS_M, false]);  // volume clamped, bad radius -> default
  assert.ok(!safeFile('../a.wav') && !safeFile('/a.wav') && !safeFile('C:/a.wav') && !safeFile('') && safeFile('a/b.ogg'));
  assert.equal(parseAudio(parseAudio(NEW) && { audio: [{ position: [0, 0, 0], file: 'a\\b.ogg' }] })[0].file, 'a/b.ogg');
});

test('distance model: linear, full volume within radius/4, silent at the radius', () => {
  const m = distanceModel(20);
  assert.deepEqual(m, { model: 'linear', refDistance: 5, maxDistance: 20, rolloff: 1 });
  assert.equal(gainAt(0, 20), 1); assert.equal(gainAt(5, 20), 1);
  assert.ok(Math.abs(gainAt(12.5, 20) - 0.5) < 1e-9);
  assert.equal(gainAt(20, 20), 0); assert.equal(gainAt(500, 20), 0);
  assert.equal(distanceModel(NaN).maxDistance, DEFAULT_RADIUS_M);
});

test('pickSupport: Ogg Opus only where the browser plays it, a WAV always', () => {
  assert.equal(pickSupport({ file: 'a.ogg' }, true), 'a.ogg');
  assert.equal(pickSupport({ file: 'a.ogg' }, false), null);
  assert.equal(pickSupport({ file: 'a.ogg', alt: 'a.wav' }, false), 'a.wav');
  assert.equal(pickSupport({ file: 'a.wav' }, false), 'a.wav');
});

test('the mute choice is remembered, and a broken store is harmless', () => {
  const m = new Map(), store = { getItem: k => m.get(k) ?? null, setItem: (k, v) => m.set(k, v) };
  assert.equal(readMuted(store), false);
  writeMuted(store, true); assert.equal(m.get(STORE_KEY), 'off'); assert.equal(readMuted(store), true);
  writeMuted(store, false); assert.equal(readMuted(store), false);
  const bad = { getItem() { throw new Error('denied'); }, setItem() { throw new Error('denied'); } };
  assert.equal(readMuted(bad), false); writeMuted(bad, true);
  assert.equal(readMuted(null), false);
});

test('createAudio: ?audio=0, no Web Audio, and a scene without sounds all resolve null', async () => {
  const quiet = { log() {}, warn() {} };
  assert.equal(await createAudio({ THREE: {}, camera: {}, scene: {}, param: '0', win: { AudioContext: class {} }, log: quiet }), null);
  assert.equal(await createAudio({ THREE: {}, camera: {}, scene: {}, win: {}, log: quiet }), null);
  assert.equal(await createAudio({ THREE: {}, camera: {}, scene: {}, win: { AudioContext: class {} }, fetchJson: async () => OLD, log: quiet }), null);
  assert.equal(await createAudio({ THREE: {}, camera: {}, scene: {}, win: { AudioContext: class {} }, fetchJson: async () => { throw new Error('404'); }, log: quiet }), null);
});

const exists = set => p => set.has(path.basename(p));

test('planAudio: one file per WAV (shared by emitters), unique output names, missing files reported', () => {
  const plan = planAudio(NEW, '/p/WebShip', exists(new Set(['fountain.wav'])));
  assert.equal(plan.files.length, 1); assert.equal(plan.files[0].out, 'fountain');
  assert.deepEqual(plan.entries.map(e => e.name), ['Fountain', 'Fountain 2']);
  assert.deepEqual(plan.missing, ['audio/forest.wav']);
  const both = planAudio({ audio: [{ position: [0, 0, 0], file: 'a/x.wav' }, { position: [0, 0, 0], file: 'b/x.wav' }] }, '/p', () => true);
  assert.deepEqual(both.files.map(f => f.out), ['x', 'x_2']);
  assert.deepEqual(planAudio(OLD, '/p', () => true).entries, []);
  assert.deepEqual(planAudio(null, '/p', () => true).entries, []);
});

test('audio.json: names finished with the written extension, and viewer-readable', () => {
  const plan = planAudio(NEW, '/p/WebShip', () => true);
  const j = buildAudioJson(plan, o => (o === 'fountain' ? '.ogg' : '.wav'), 'mixed');
  assert.deepEqual(j.audio.map(a => a.file), ['fountain.ogg', 'fountain.ogg', 'forest.wav']);
  assert.deepEqual(parseAudio(j).map(a => a.file), ['fountain.ogg', 'fountain.ogg', 'forest.wav']);   // survives its own parser
  assert.equal(j.frame, 'gltf-metres');
});

test('ffmpeg: mono Opus, metadata stripped; located through FFMPEG, else PATH, else nothing', () => {
  const a = ffmpegArgs('in.wav', 'out.ogg', '80k');
  assert.deepEqual(a.slice(a.indexOf('-ac'), a.indexOf('-ac') + 2), ['-ac', '1']);
  assert.ok(a.includes('libopus') && a.includes('80k') && a.at(-1) === 'out.ogg');
  assert.equal(findFfmpeg({ FFMPEG: 'X:\\ff.exe' }, e => e === 'X:\\ff.exe'), 'X:\\ff.exe');
  assert.equal(findFfmpeg({}, e => e === 'ffmpeg'), 'ffmpeg');
  assert.equal(findFfmpeg({}, () => false), null);
});

function wav(seconds = 0.1, rate = 8000) {              // a 16 bit mono sine
  const n = Math.round(seconds * rate), b = Buffer.alloc(44 + n * 2);
  b.write('RIFF', 0); b.writeUInt32LE(36 + n * 2, 4); b.write('WAVEfmt ', 8); b.writeUInt32LE(16, 16); b.writeUInt16LE(1, 20);
  b.writeUInt16LE(1, 22); b.writeUInt32LE(rate, 24); b.writeUInt32LE(rate * 2, 28); b.writeUInt16LE(2, 32); b.writeUInt16LE(16, 34);
  b.write('data', 36); b.writeUInt32LE(n * 2, 40);
  for (let i = 0; i < n; i++) b.writeInt16LE(Math.round(Math.sin(i * 0.2) * 12000), 44 + i * 2);
  return b;
}

test('runAudio without ffmpeg: WAVs shipped as they are + audio.json + a WARN; SKIP when nothing has a file; stale folder removed', () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'ws-audio-'));
  const ws = path.join(tmp, 'WebShip');
  fs.mkdirSync(path.join(ws, 'audio'), { recursive: true });
  fs.writeFileSync(path.join(ws, 'audio', 'fountain.wav'), wav());
  fs.writeFileSync(path.join(ws, 'effects.json'), JSON.stringify(NEW));
  const r = runAudio(tmp, { ffmpeg: null });
  assert.equal(r.status, 'PASS'); assert.match(r.text, /WARN: .*ffmpeg not found/); assert.match(r.text, /forest\.wav/);
  const out = path.join(ws, 'three', 'audio');
  assert.ok(fs.existsSync(path.join(out, 'fountain.wav')));
  const j = JSON.parse(fs.readFileSync(path.join(out, 'audio.json'), 'utf8'));
  assert.deepEqual(j.audio.map(a => a.file), ['fountain.wav', 'fountain.wav']);
  // the packagers carry the folder when its audio.json exists, and nothing when it does not
  const dest = path.join(tmp, 'site', 'scene');
  for (const f of ['collision.glb', 'collision.json']) fs.writeFileSync(path.join(ws, 'three', f), f);
  assert.ok(copyScene(path.join(ws, 'three'), dest).includes('audio/'));
  assert.ok(fs.existsSync(path.join(dest, 'audio', 'fountain.wav')));
  // an old effects.json: SKIP, and last export's sounds are gone
  fs.writeFileSync(path.join(ws, 'effects.json'), JSON.stringify(OLD));
  const s = runAudio(tmp, { ffmpeg: null });
  assert.equal(s.status, 'SKIP');
  assert.ok(!fs.existsSync(out));
  fs.rmSync(path.join(ws, 'effects.json'));
  assert.equal(runAudio(tmp, { ffmpeg: null }).status, 'SKIP');
  fs.rmSync(tmp, { recursive: true, force: true });
});
