// node --test tests/ : quality tiers per device + web budgets per profile (Phase 2, E2): the pure parts (tier choice,
// budget check, encoding key, manifest keys), the profile files, and a small two-tier compress.mjs run (--no-ktx: no KTX
// binary needed; the geometry goes through meshopt, so the byte-sharing of the .bin parts is the real thing).
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { Document, NodeIO } from '@gltf-transform/core';
import sharp from 'sharp';
import { chooseTier } from '../viewer/quality.js';
import { createProgress, applyManifest, fileKey, collapseDots } from '../viewer/loading.js';
import { BUDGET_DEFAULTS, budgetsFor, webKeysFor, checkBudgets, encodingKey } from '../web_tiers.mjs';
import { classifyTextures } from '../texture_policy.mjs';

const here = path.dirname(fileURLToPath(import.meta.url));
const PROFILES = path.join(here, '..', '..', '..', 'Plugins', 'WebShip', 'Templates', 'Profiles');
const DESKTOP = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0 Safari/537.36';
const QUEST = 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 OculusBrowser/35.0 Quest 3 Mobile VR Safari/537.36';

test('tier choice: desktop GPU gets HD; headset, phone, software renderer and a missing HD tier get Quest', () => {
  const c = o => chooseTier({ hasHd: true, ua: DESKTOP, gpu: 'ANGLE (NVIDIA GeForce RTX 4070)', ...o });
  assert.equal(c({}).tier, 'hd');
  assert.equal(c({ ua: QUEST }).tier, 'quest');
  assert.equal(c({ native: true }).tier, 'quest');
  assert.equal(c({ ua: 'Mozilla/5.0 (Linux; Android 14; Pixel 8) Chrome/126.0 Mobile Safari/537.36' }).tier, 'quest');
  assert.equal(c({ coarse: true }).tier, 'quest');                                  // an iPad that says Macintosh
  assert.equal(c({ gpu: 'ANGLE (Google, Vulkan 1.3.0 (SwiftShader Device))' }).tier, 'quest');
  assert.equal(c({ gpu: 'llvmpipe (LLVM 15)' }).tier, 'quest');
  assert.equal(c({ gpu: '' }).tier, 'hd');                                          // unknown GPU string: desktop UA decides
  assert.equal(c({ hasHd: false }).tier, 'quest');
  assert.match(c({ hasHd: false }).why, /no HD tier/);
});

test('tier choice: ?tier= overrides the device, but not a missing HD tier', () => {
  assert.equal(chooseTier({ hasHd: true, ua: QUEST, query: 'hd' }).tier, 'hd');
  assert.equal(chooseTier({ hasHd: true, ua: DESKTOP, query: 'quest' }).tier, 'quest');
  assert.equal(chooseTier({ hasHd: true, ua: DESKTOP, query: 'bogus' }).tier, 'hd');       // not a tier name: ignored
  const none = chooseTier({ hasHd: false, ua: DESKTOP, query: 'hd' });
  assert.equal(none.tier, 'quest'); assert.match(none.why, /\?tier=hd/);
  assert.deepEqual(chooseTier(), { tier: 'quest', why: 'this export has no HD tier' });
});

test('budget check: over is strictly above the limit, every item reports limit / value / over', () => {
  const lim = { download_mb: 250, draw_calls: 900, mpix: 120 };
  const r = checkBudgets(lim, { download_mb: 250, draw_calls: 901, mpix: 60.5 });
  assert.deepEqual(r.items.download_mb, { limit: 250, value: 250, over: false });
  assert.deepEqual(r.items.draw_calls, { limit: 900, value: 901, over: true });
  assert.equal(r.items.mpix.over, false);
  assert.equal(r.warnings.length, 1);
  assert.match(r.warnings[0], /^draw_calls 901 > 900/);
  assert.equal(checkBudgets(lim, { download_mb: 1, draw_calls: 1, mpix: 1 }).warnings.length, 0);
});

test('budgets per profile: the four shipped profiles carry web.budgets; unknown / absent profile falls back to interior', () => {
  const want = { interior: [250, 900, 300], exterior: [350, 1200, 300], large_site: [350, 1200, 160], product: [150, 400, 60] };
  for (const [name, [dl, dc, mp]] of Object.entries(want))
    assert.deepEqual(budgetsFor(PROFILES, { profile: name }).limits, { download_mb: dl, draw_calls: dc, mpix: mp }, name);
  assert.deepEqual(budgetsFor(PROFILES, {}).limits, BUDGET_DEFAULTS);
  assert.deepEqual(budgetsFor(PROFILES, { profile: 'nope' }).limits, BUDGET_DEFAULTS);
  assert.deepEqual(budgetsFor(PROFILES, { profile: '../interior' }).limits, BUDGET_DEFAULTS);   // a name, never a path
  const o = budgetsFor(PROFILES, { profile: 'product', web: { budgets: { draw_calls: 777 } } }).limits;   // intake overrides one item
  assert.deepEqual(o, { download_mb: 150, draw_calls: 777, mpix: 60 });
});

test('web keys: the interior profile caps the Quest tier (a batch-made project has no intake "web"); intake wins key by key', () => {
  const none = webKeysFor(PROFILES, { profile: 'interior' });
  assert.equal(none.web.texture_cap, 1024); assert.equal(none.web.normal_cap, 512);
  assert.equal(none.web.budgets, undefined);                                   // budgets are budgetsFor's
  const own = webKeysFor(PROFILES, { profile: 'interior', web: { texture_cap: 2048, grass_keep: 0.15 } }).web;
  assert.equal(own.texture_cap, 2048); assert.equal(own.normal_cap, 512); assert.equal(own.grass_keep, 0.15);
  assert.deepEqual(webKeysFor(PROFILES, {}).web, {});
  assert.deepEqual(webKeysFor(PROFILES, { profile: '../interior' }).web, {}); // a name, never a path
  assert.equal(webKeysFor(PROFILES, { profile: 'interior', web: { texture_cap: null } }).web.texture_cap, 1024);
});

test('encoding key: the same under both caps for a small texture and a lightmap, different above the lower cap', () => {
  const colour = { cls: 'colour_near', mode: 'uastc', cap: null, rdo: true };
  assert.equal(encodingKey(colour, [512, 512], 1024), encodingKey(colour, [512, 512], 2048));
  assert.notEqual(encodingKey(colour, [4096, 4096], 1024), encodingKey(colour, [4096, 4096], 2048));
  assert.notEqual(encodingKey(colour, [512, 512], 1024), encodingKey({ ...colour, mode: 'etc1s' }, [512, 512], 1024));
  const lm = { cls: 'lightmap', mode: 'uastc', cap: null, rdo: false };
  assert.equal(encodingKey(lm, [4096, 2048], 256), encodingKey(lm, [4096, 2048], 4096));   // lightmaps never resize
  const nrm = { cls: 'normal_far', mode: 'uastc', cap: 1024, rdo: true };
  assert.notEqual(encodingKey(nrm, [2048, 2048], 1024), encodingKey({ ...nrm, cap: 2048 }, [2048, 2048], 1024));
});

test('HD policy: budgetAll counts far UASTC colour in near_colour_mb (near first), the Quest policy does not', () => {
  const doc = new Document(), buf = doc.createBuffer();
  const png = px => { const b = new Uint8Array(33), v = new DataView(b.buffer); b.set([137, 80, 78, 71, 13, 10, 26, 10], 0);
    v.setUint32(8, 13); b.set([73, 72, 68, 82], 12); v.setUint32(16, px); v.setUint32(20, px); return b; };
  const mk = (name, x) => {
    const t = doc.createTexture(name).setMimeType('image/png').setImage(png(1000));        // 1 Mpix = 1 MB of UASTC
    const m = doc.createMaterial(name).setBaseColorTexture(t);
    const pos = doc.createAccessor().setType('VEC3').setBuffer(buf).setArray(new Float32Array([x, 0, x, x + 1, 0, x, x + 1, 0, x + 1]));
    return doc.createNode(name).setMesh(doc.createMesh(name).addPrimitive(doc.createPrimitive().setAttribute('POSITION', pos).setMaterial(m)));
  };
  doc.createScene().addChild(mk('near', 2)).addChild(mk('far', 60));
  const zones = { play: { min: [0, 0], max: [1000, 1000] } };
  const by = m => Object.fromEntries([...m].map(([t, p]) => [t.getName(), p.mode]));
  assert.deepEqual(by(classifyTextures(doc, zones, { near_colour_mb: 1.2 }, { colorFar: 'uastc', cap: 2048 })), { near: 'uastc', far: 'uastc' });
  assert.deepEqual(by(classifyTextures(doc, zones, { near_colour_mb: 1.2 }, { colorFar: 'uastc', cap: 2048, budgetAll: true })), { near: 'uastc', far: 'etc1s' });
  assert.deepEqual(by(classifyTextures(doc, zones, { near_colour_mb: 5 }, { colorFar: 'uastc', cap: 2048, budgetAll: true })), { near: 'uastc', far: 'uastc' });
});

test('manifest keys: the HD tier names shared files by ../scene_c/..., and the fetched URL gets the same key', () => {
  assert.equal(collapseDots('scene_c_hd/../scene_c/scene_0.bin'), 'scene_c/scene_0.bin');
  assert.equal(collapseDots('scene_c/tex/1.ktx2'), 'scene_c/tex/1.ktx2');
  assert.equal(fileKey('https://x.io/scene/scene_c_hd/../scene_c/scene_0.bin?v=1'), 'scene_c/scene_0.bin');
  const p = createProgress();
  applyManifest(p, { gltf: { file: 'scene.gltf', bytes: 10 }, parts: [{ file: '../scene_c/scene_0.bin', bytes: 1000 }],
    textures: [{ file: '../scene_c/tex/0.ktx2', bytes: 500 }, { file: 'tex/1.ktx2', bytes: 700 }] }, 'scene_c_hd');
  const s = Object.fromEntries(p.snapshot().steps.map(x => [x.name, x.total]));
  assert.equal(s.scene, 1010); assert.equal(s.textures, 1200);
  p.expect('scene', fileKey('scene/scene_c/scene_0.bin'), 5000);            // Content-Length of the same file: first value wins, not added
  assert.equal(p.snapshot().steps.find(x => x.name === 'scene').total, 1010);
});

// ---- a small two-tier compress.mjs run
test('compress.mjs --tiers: scene_c_hd/ next to scene_c/, geometry stored once, both recorded, budgets in scene_c.json', async () => {
  const proj = fs.mkdtempSync(path.join(os.tmpdir(), 'ws-tiers-'));
  try {
    const three = path.join(proj, 'WebShip', 'three');
    fs.mkdirSync(three, { recursive: true });
    fs.writeFileSync(path.join(proj, 'WebShip', 'intake.json'), JSON.stringify({ profile: 'product', web: { tiers: true, merge_cell_m: 0, cull_distance_m: 0 } }));
    const doc = new Document(), buf = doc.createBuffer();
    const px = Buffer.alloc(64 * 64 * 3).map((_, i) => (i * 37) % 251);          // not a solid colour: prune folds a solid texture into the factor
    const img = await sharp(px, { raw: { width: 64, height: 64, channels: 3 } }).png().toBuffer();
    const tex = doc.createTexture('albedo').setMimeType('image/png').setImage(new Uint8Array(img));
    const mat = doc.createMaterial('M').setBaseColorTexture(tex);
    const N = 400, P = new Float32Array(N * 3).map((_, i) => Math.sin(i) * 3);
    const prim = doc.createPrimitive().setMaterial(mat)
      .setAttribute('POSITION', doc.createAccessor().setType('VEC3').setBuffer(buf).setArray(P))
      .setIndices(doc.createAccessor().setType('SCALAR').setBuffer(buf).setArray(new Uint16Array(Array.from({ length: 300 }, (_, i) => i))));
    doc.createScene().addChild(doc.createNode('m').setMesh(doc.createMesh('m').addPrimitive(prim)));
    await new NodeIO().write(path.join(three, 'scene.glb'), doc);
    const r = spawnSync(process.execPath, [path.join(here, '..', 'compress.mjs'), proj, '--no-ktx'], { encoding: 'utf8', cwd: path.join(here, '..') });
    assert.equal(r.status, 0, r.stdout + r.stderr);
    assert.match(r.stdout, /^tiers: Quest .* HD .*shared with scene_c\//m);
    assert.match(r.stdout, /^budgets \(profile product\): download_mb .*draw_calls 1\/400.*mpix/m);
    const q = JSON.parse(fs.readFileSync(path.join(three, 'scene_c', 'scene.gltf'), 'utf8'));
    const hd = JSON.parse(fs.readFileSync(path.join(three, 'scene_c_hd', 'scene.gltf'), 'utf8'));
    assert.ok(q.buffers.some(b => b.uri) && hd.buffers.length === q.buffers.length);
    for (const b of hd.buffers.filter(b => b.uri)) {                                           // the geometry is scene_c's: no .bin of its own
      assert.match(b.uri, /^\.\.\/scene_c\/scene_\d+\.bin$/);
      assert.ok(fs.existsSync(path.join(three, 'scene_c_hd', b.uri)));
      assert.ok(!fs.existsSync(path.join(three, 'scene_c_hd', path.basename(b.uri))));
    }
    const rec = JSON.parse(fs.readFileSync(path.join(three, 'scene_c.json'), 'utf8'));
    assert.deepEqual(Object.keys(rec.tiers), ['quest', 'hd']);
    assert.equal(rec.tiers.hd.dir, 'scene_c_hd'); assert.equal(rec.tiers.hd.cap, 2048); assert.ok(rec.tiers.hd.sharedFiles >= 2);
    assert.deepEqual(rec.budgets.draw_calls, { limit: 400, value: 1, over: false });
    assert.equal(rec.budgets.mpix.limit, 60);
    const man = JSON.parse(fs.readFileSync(path.join(three, 'scene_c', 'manifest.json'), 'utf8'));
    assert.deepEqual(man.tiers, { hd: { dir: 'scene_c_hd' } });             // what the viewer reads (scene_c.json is not published)
    const hman = JSON.parse(fs.readFileSync(path.join(three, 'scene_c_hd', 'manifest.json'), 'utf8'));
    assert.ok(hman.parts.every(p => p.file.startsWith('../scene_c/')) && hman.parts.every(p => p.bytes > 0));

    // without the opt-in the stale tier goes and nothing is recorded
    fs.writeFileSync(path.join(proj, 'WebShip', 'intake.json'), JSON.stringify({ profile: 'product', web: { merge_cell_m: 0, cull_distance_m: 0 } }));
    const r2 = spawnSync(process.execPath, [path.join(here, '..', 'compress.mjs'), proj, '--no-ktx'], { encoding: 'utf8', cwd: path.join(here, '..') });
    assert.equal(r2.status, 0, r2.stdout + r2.stderr);
    assert.ok(!fs.existsSync(path.join(three, 'scene_c_hd')));
    assert.equal(JSON.parse(fs.readFileSync(path.join(three, 'scene_c.json'), 'utf8')).tiers, null);
  } finally { fs.rmSync(proj, { recursive: true, force: true }); }
});

test('compress.mjs: an over-budget Quest output WARNs and still passes (exit 0)', async () => {
  const proj = fs.mkdtempSync(path.join(os.tmpdir(), 'ws-budget-'));
  try {
    const three = path.join(proj, 'WebShip', 'three');
    fs.mkdirSync(three, { recursive: true });
    fs.writeFileSync(path.join(proj, 'WebShip', 'intake.json'), JSON.stringify({ profile: 'product', web: { merge_cell_m: 0, cull_distance_m: 0, budgets: { draw_calls: 0 } } }));
    const doc = new Document(), buf = doc.createBuffer();
    const prim = doc.createPrimitive().setAttribute('POSITION', doc.createAccessor().setType('VEC3').setBuffer(buf).setArray(new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0])));
    doc.createScene().addChild(doc.createNode('m').setMesh(doc.createMesh('m').addPrimitive(prim)));
    await new NodeIO().write(path.join(three, 'scene.glb'), doc);
    const r = spawnSync(process.execPath, [path.join(here, '..', 'compress.mjs'), proj, '--no-ktx'], { encoding: 'utf8', cwd: path.join(here, '..') });
    assert.equal(r.status, 0, r.stdout + r.stderr);
    assert.match(r.stderr, /^WARN budgets over \(Quest tier\): draw_calls 1 > 0/m);
    assert.equal(JSON.parse(fs.readFileSync(path.join(three, 'scene_c.json'), 'utf8')).budgets.draw_calls.over, true);
  } finally { fs.rmSync(proj, { recursive: true, force: true }); }
});
