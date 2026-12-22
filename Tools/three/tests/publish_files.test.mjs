// publish_files.json: the ONE list of what the viewer reads, shared by every package of it (the site: webship/three.py
// make_site; the native app: native/build.mjs; the preview: serve.py; the screenshot gate: tests/visual/shots.mjs).
// Static scan of the viewer's sources: a path literal the manifest doesn't account for fails here, before a package
// ships without the file (the native build of af3de67 lacked tour, effects, credits, glass presets and site.json).
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { loadPublishFiles, copyScene, siteInfo, sceneSource, optionalRegex } from '../publish_files.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const THREE = path.join(HERE, '..');
const ROOT = path.join(THREE, '..', '..');
const pf = loadPublishFiles();

// every string literal of the viewer's sources that looks like a path it loads: a file name with an extension the
// viewer fetches, a folder ("layers/"), or anything under scene/. Line comments are dropped first.
export function pathLiterals(src) {
  const code = src.split('\n').map(l => l.replace(/^\s*\/\/.*$/, '').replace(/\s\/\/ .*$/, '')).join('\n');
  const out = [];
  for (const m of code.matchAll(/'([^'\n]*)'|"([^"\n]*)"|`([^`\n]*)`/g)) {
    const s = m[1] ?? m[2] ?? m[3];
    if (!/^[\w${}[\].\/-]+$/.test(s)) continue;
    if (/\.(json|glb|gltf|hdr|ktx2|bin|png|jpe?g|webp|wasm|basis)$/.test(s) || /^[\w-]+(\/[\w-]*)*\/$/.test(s) || /^scene\//.test(s)) out.push(s);
  }
  return out;
}
const viewerFiles = fs.readdirSync(path.join(THREE, 'viewer')).filter(f => f.endsWith('.js'));
const found = new Map();                   // literal -> files
for (const f of viewerFiles) for (const s of pathLiterals(fs.readFileSync(path.join(THREE, 'viewer', f), 'utf8'))) {
  if (!found.has(s)) found.set(s, new Set()); found.get(s).add(f);
}
const entries = pf.viewer_reads.paths;

test('the scanner finds a fetch path, a template path and a folder, and skips comments and prose', () => {
  const src = "fetch('scene/tour.json'); // 'scene/nope.json'\nconst u = `scene/${d}/manifest.json`; load(url + 'layers/');\nthrow new Error('collision.glb needs a mesh');";
  assert.deepEqual(pathLiterals(src), ['scene/tour.json', 'scene/${d}/manifest.json', 'layers/']);
});

test('every path the viewer reads is in publish_files.json', () => {
  const missing = [...found.keys()].filter(s => !entries.some(e => e.literal === s));
  assert.deepEqual(missing, [], `add them to publish_files.json viewer_reads (and to scene.files when they live in scene/): ${missing.map(s => `${s} (${[...found.get(s)].join(', ')})`).join('; ')}`);
});

test('every viewer_reads entry is still in the sources (no stale entry)', () => {
  const stale = entries.filter(e => !found.has(e.literal)).map(e => e.literal);
  assert.deepEqual(stale, []);
});

test('every served path is carried by a package: scene files, scene folders, page files or native folders', () => {
  const sceneFiles = new Set(pf.scene.files.map(f => f.name)), sceneDirs = pf.scene.dirs.map(d => d.name);
  const page = new Set(pf.page.files.map(f => f.name)), native = pf.native.dirs.map(d => d.name);
  const carried = served => {
    if (page.has(served)) return true;
    if (native.some(d => served.startsWith(d))) return true;
    const m = /^scene\/(.*)$/.exec(served);
    if (!m) return false;
    if (m[1] === '' || sceneFiles.has(m[1])) return true;
    return sceneDirs.some(d => m[1] === d + '/' || m[1].startsWith(d + '/'));
  };
  const bad = [...entries, ...pf.viewer_reads.data].filter(e => !e.not_a_load && !e.dev && !carried(e.served));
  assert.deepEqual(bad.map(e => e.literal || e.from), []);
  // a dev-only path must really be kept out of the packages
  for (const e of entries.filter(x => x.dev)) assert.ok(pf.scene.never.includes(e.served.replace(/^scene\//, '')), e.literal);
});

test('the data-driven sky name is the one the exporter writes', () => {
  const py = fs.readFileSync(path.join(ROOT, 'Plugins', 'WebShip', 'Content', 'Python', 'webship', 'lights_export.py'), 'utf8');
  assert.match(py, /"hdri": "sky\.hdr"/);
  assert.ok(pf.scene.files.some(f => f.name === 'sky.hdr'));
});

test('every package reads the manifest instead of a list of its own', () => {
  const read = rel => fs.readFileSync(path.join(ROOT, ...rel.split('/')), 'utf8');
  assert.match(read('Plugins/WebShip/Content/Python/webship/three.py'), /publish_files\.json/);
  assert.doesNotMatch(read('Plugins/WebShip/Content/Python/webship/three.py'), /SCENE_FILES = \("/);
  assert.match(read('Tools/three/serve.py'), /publish_files\.json/);
  assert.match(read('Tools/three/native/build.mjs'), /copyScene/);
  assert.doesNotMatch(read('Tools/three/native/build.mjs'), /SCENE_FILES/);
  assert.match(read('Tools/three/tests/visual/shots.mjs'), /optionalRegex/);
});

test('copyScene: own files, the fallbacks, the folders with their marker, never the raw glb; site.json as make_site', () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'ws-pf-'));
  const proj = path.join(tmp, 'Proj_A'), three = path.join(proj, 'WebShip', 'three');
  fs.mkdirSync(path.join(three, 'scene_c', 'layers'), { recursive: true });
  fs.mkdirSync(path.join(three, 'scene_c_hd'));                    // no scene.gltf: not a tier, not copied
  for (const f of ['collision.glb', 'collision.json', 'lights.json', 'tour.json', 'glass_presets.json', 'scene.glb', 'scene_c/scene.gltf', 'scene_c/layers.json', 'scene_c/layers/base.json'])
    fs.writeFileSync(path.join(three, f), f);
  fs.writeFileSync(path.join(proj, 'WebShip', 'variants.json'), '{"project":1}');
  fs.writeFileSync(path.join(proj, 'WebShip', 'thumb.jpg'), 'jpg');
  fs.writeFileSync(path.join(proj, 'WebShip', 'intake.json'), '{"name":"The Greenhouse"}');
  const dest = path.join(tmp, 'out', 'scene');
  const copied = copyScene(three, dest);
  assert.deepEqual(copied.sort(), ['collision.glb', 'collision.json', 'glass_presets.json', 'lights.json', 'scene_c/', 'thumb.jpg', 'tour.json', 'variants.json'].sort());
  assert.equal(fs.readFileSync(path.join(dest, 'variants.json'), 'utf8'), '{"project":1}');
  assert.ok(fs.existsSync(path.join(dest, 'scene_c', 'layers', 'base.json')));
  assert.ok(!fs.existsSync(path.join(dest, 'scene.glb')));
  assert.deepEqual(siteInfo(proj, true), { title: 'The Greenhouse', thumb: 'scene/thumb.jpg' });
  fs.writeFileSync(path.join(three, 'variants.json'), '{"own":1}');   // WebShip/three's own wins
  assert.equal(fs.readFileSync(sceneSource(three, 'variants.json'), 'utf8'), '{"own":1}');
  fs.rmSync(path.join(three, 'collision.glb'));
  assert.throws(() => copyScene(three, dest), /collision\.glb missing/);
  fs.rmSync(tmp, { recursive: true, force: true });
});

test('copyScene: probes placed but not baked (probes_blender.json, no probes_blender/) copies the json, no folder', () => {
  // the marker sits BESIDE the folder (../probes_blender.json): path.join folds "probes_blender/.." away, so the old
  // check passed with no folder and cpSync threw (G4 galerie, 2026-12-22; make_site raised the same in Python)
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'ws-pf-'));
  const three = path.join(tmp, 'Proj_B', 'WebShip', 'three');
  fs.mkdirSync(path.join(three, 'scene_c'), { recursive: true });
  for (const f of ['collision.glb', 'collision.json', 'scene_c/scene.gltf', 'probes_blender.json']) fs.writeFileSync(path.join(three, f), f);
  const dest = path.join(tmp, 'out', 'scene');
  let copied = copyScene(three, dest);
  assert.ok(copied.includes('probes_blender.json') && !copied.includes('probes_blender/'), copied.join(' '));
  fs.mkdirSync(path.join(three, 'probes_blender'));
  fs.writeFileSync(path.join(three, 'probes_blender', 'p0.hdr'), 'hdr');
  copied = copyScene(three, path.join(tmp, 'out2', 'scene'));
  assert.ok(copied.includes('probes_blender/'));
  fs.rmSync(tmp, { recursive: true, force: true });
});

test('the optional files are the non-required ones (a 404 on them is not a problem)', () => {
  const re = optionalRegex();
  for (const p of ['/scene/tour.json', '/site.json', '/scene/scene_c/impostors.json', '/scene/variants.json']) assert.ok(re.test(p), p);
  for (const p of ['/scene/collision.glb', '/scene/collision.json', '/main.js']) assert.ok(!re.test(p), p);
});
