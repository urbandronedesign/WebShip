// node --test tests/ : the Quest foliage budget (Docs/VEGETATION.md plan item 8): viewer/grass_thin.js (the stable
// per-instance threshold, the density curve, the coverage compensation, the conservative cluster lists, the per-tier
// defaults and the vertex patch), viewer/overdraw.js (the statistics, the heat legend, the class of a material) and the
// foliage split of the export's budgets (web_tiers.mjs foliageSplit); on a real three scene, the grass clusters' lists.
import test from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from 'three';
import { Document } from '@gltf-transform/core';
import { makeMaterial, setUnlitSun } from '../viewer/lightmap.js';
import { leafJitter } from '../viewer/foliage.js';
import { FOLIAGE_BUDGET, THIN_LIST, foliageTier, grassThinOptions, isGrassMaterialName, thinHash, thinThreshold, thinArea, thinScale, thinComp,
  thinCoverage, thinList, thinUntouched, thinUniformValues, patchThinVertex, patchThin, isThinPatched, THIN_VERT_DECL, THIN_VERT_MAIN, smoothstep } from '../viewer/grass_thin.js';
import { overdrawStats, overdrawMode, heat, materialClass } from '../viewer/overdraw.js';
import { installVegetation, impostorOptions, clustersOptions } from '../viewer/impostors.js';
import { foliageSplit, materialKind } from '../web_tiers.mjs';

const C = FOLIAGE_BUDGET.quest.grass;
const QUEST_UA = 'Mozilla/5.0 (X11; Linux x86_64; Quest 3) AppleWebKit/537.36 (KHTML, like Gecko) OculusBrowser/37.0.0.0 SamsungBrowser/4.0 Chrome/132.0.0.0 VR Safari/537.36';
const DESK_UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/132.0.0.0 Safari/537.36';
let seed = 11; const rnd = () => ((seed = (seed * 1664525 + 1013904223) >>> 0) / 2 ** 32);

test('tier defaults: the Quest budget on a headset, a phone, a software renderer or ?tier=quest; nothing thinned on a desktop GPU', () => {
  assert.equal(foliageTier({ ua: QUEST_UA }), 'quest');
  assert.equal(foliageTier({ native: true }), 'quest');
  assert.equal(foliageTier({ ua: DESK_UA, gpu: 'ANGLE (NVIDIA, NVIDIA GeForce RTX 5090 Direct3D11)' }), 'hd');
  assert.equal(foliageTier({ ua: DESK_UA, gpu: 'ANGLE (Google, Vulkan 1.3.0 (SwiftShader Device))' }), 'quest');
  assert.equal(foliageTier({ ua: DESK_UA, coarse: true }), 'quest');
  assert.equal(foliageTier({ ua: DESK_UA, query: 'quest' }), 'quest', '?tier=quest forces it, also on an export with one tier');
  assert.equal(foliageTier({ ua: QUEST_UA, query: 'hd' }), 'hd');
  // ?grassthin: unset = the tier's default, 0 = off, <k> = on at any tier with the distances x k
  assert.deepEqual(grassThinOptions(null, { tier: 'quest' }), { on: true, k: 1, curve: C });
  assert.equal(grassThinOptions(null, { tier: 'hd' }).on, false);
  assert.equal(grassThinOptions('0', { tier: 'quest' }).on, false);
  assert.deepEqual(grassThinOptions('1.5', { tier: 'hd' }), { on: true, k: 1.5, curve: C }, 'desktop optional');
  assert.equal(grassThinOptions('x', { tier: 'hd' }).on, false); assert.equal(grassThinOptions('-2', { tier: 'quest' }).k, 1);
  assert.equal(FOLIAGE_BUDGET.hd.grass, null);
  assert.equal(FOLIAGE_BUDGET.quest.impGrass, false, 'grass impostors stay off on the Quest too (VEGETATION.md item 8)');
  assert.ok(isGrassMaterialName('MI_TallGrass01') && isGrassMaterialName('MI_Clovers01') && isGrassMaterialName('MI_Weed03'));
  assert.ok(!isGrassMaterialName('MI_TropicalPalm01_14') && !isGrassMaterialName('MI_Imp_Grass'), 'an impostor card is not grass');
});

test('the threshold hash: stable per pivot (centimetres), independent of the order and of the colour jitter, uniform', () => {
  const p = [12.341, 80.2, -243.5];
  assert.equal(thinHash(p), thinHash([...p]));
  assert.equal(thinHash([12.3412, 80.2001, -243.5004]), thinHash(p), 'the same centimetre');
  assert.notEqual(thinHash([12.351, 80.2, -243.5]), thinHash(p), 'the next centimetre');
  // a list of pivots in any order: each keeps its value (the instance index plays no part)
  const pts = Array.from({ length: 200 }, () => [rnd() * 50, 80 + rnd(), rnd() * 50]);
  const a = new Map(pts.map(q => [q.join(), thinHash(q)]));
  for (const q of [...pts].reverse()) assert.equal(thinHash(q), a.get(q.join()));
  // uniform on [0, 1): mean and deciles over 20000 pivots
  const hs = Array.from({ length: 20000 }, () => thinHash([rnd() * 60, 80 + rnd() * 2, rnd() * 60]));
  assert.ok(hs.every(h => h >= 0 && h < 1));
  const mean = hs.reduce((s, h) => s + h, 0) / hs.length;
  assert.ok(Math.abs(mean - 0.5) < 0.01, `mean ${mean}`);
  for (let k = 1; k < 10; k++) { const f = hs.filter(h => h < k / 10).length / hs.length; assert.ok(Math.abs(f - k / 10) < 0.015, `decile ${k}: ${f}`); }
  // not the colour jitter's words (foliage.js uses pcg3d's first two): no correlation with the hue
  const hue = Array.from({ length: 2000 }, (_, i) => { const q = [i * 0.37, 80, i * 0.11]; return [thinHash(q), leafJitter(q).hue]; });
  const mx = hue.reduce((s, x) => s + x[0], 0) / hue.length, my = hue.reduce((s, x) => s + x[1], 0) / hue.length;
  const cov = hue.reduce((s, x) => s + (x[0] - mx) * (x[1] - my), 0), vx = hue.reduce((s, x) => s + (x[0] - mx) ** 2, 0), vy = hue.reduce((s, x) => s + (x[1] - my) ** 2, 0);
  assert.ok(Math.abs(cov / Math.sqrt(vx * vy)) < 0.06, 'uncorrelated with the hue jitter');
  // the GLSL takes the same word, the same quantisation and the same constants
  assert.match(THIN_VERT_MAIN, /wsThinPcg\( uvec3\( ivec3\( floor\( wsTP \* 100\.0 \+ 0\.5 \) \) \) \)\.z/);
  assert.match(THIN_VERT_DECL, /v = v \* 1664525u \+ 1013904223u;/);
});

test('the density curve: untouched to `near`, down to minT by `far`, monotone, x k, the optional cap', () => {
  assert.equal(thinThreshold(0, C), 1 + C.fade); assert.equal(thinThreshold(C.near, C), 1 + C.fade);
  assert.ok(Math.abs(thinThreshold(C.far, C) - C.minT) < 1e-12); assert.ok(Math.abs(thinThreshold(100, C) - C.minT) < 1e-12);
  let prev = Infinity;
  for (let d = 0; d < 40; d += 0.1) { const T = thinThreshold(d, C); assert.ok(T <= prev + 1e-12); prev = T; }
  for (const d of [3, 9, 12, 20]) assert.ok(Math.abs(thinThreshold(2 * d, C, 2) - thinThreshold(d, C)) < 1e-12, 'k scales the distances');
  const cap = { ...C, capM: 30 };
  assert.equal(thinThreshold(30, cap), 0); assert.equal(thinThreshold(20, cap), thinThreshold(20, C), 'the cap only acts in its last 10 %');
  // within near every clump is drawn at its own size
  for (let i = 0; i < 500; i++) assert.equal(thinScale(rnd() * C.near, rnd(), C), 1);
  // smoothstep as GLSL
  assert.equal(smoothstep(0, 1, -1), 0); assert.equal(smoothstep(0, 1, 2), 1); assert.equal(smoothstep(0, 1, 0.5), 0.5);
});

test('coverage compensation: the area kept (closed form) and the scale that keeps the field covered, capped', () => {
  // thinArea = E_h[clamp((T - h) / w, 0, 1)^2] by numeric integration, every regime
  for (const w of [0.05, C.fade, 0.3]) for (const T of [0, 0.02, w / 2, w, 0.3, 0.5, 0.9, 1, 1 + w / 2, 1 + w, 1.5]) {
    let s = 0; const N = 20000;
    for (let i = 0; i < N; i++) { const h = (i + 0.5) / N, f = Math.min(1, Math.max(0, (T - h) / w)); s += f * f; }
    assert.ok(Math.abs(thinArea(T, w) - s / N) < 1e-4, `T ${T} w ${w}: ${thinArea(T, w)} vs ${s / N}`);
  }
  assert.equal(thinArea(1 + C.fade, C.fade), 1);
  // over many hashed clumps at one distance: the mean of scale^2 (covered area) is 1 until the cap, never above
  for (const d of [0, C.near, (C.near + C.far) / 2, C.far - 2, C.far, 40]) {
    let s = 0, kept = 0; const N = 20000;
    for (let i = 0; i < N; i++) { const h = thinHash([i * 0.173, 80, i * 0.071]), x = thinScale(d, h, C); s += x * x; kept += x > 0; assert.ok(x <= C.maxScale + 1e-12); }
    const expect = thinCoverage(d, C);
    assert.ok(Math.abs(s / N - expect) < 0.03, `d ${d}: area ${s / N} expected ${expect}`);
    if (thinComp(thinThreshold(d, C), C) < C.maxScale) assert.ok(Math.abs(s / N - 1) < 0.03, `uncapped at ${d}: ${s / N}`);
    if (d >= C.far) assert.ok(Math.abs(kept / N - C.minT) < 0.02, `kept ${kept / N} at ${d}`);
  }
  // the far field keeps most of its coverage: the Quest curve's floor
  assert.ok(thinCoverage(100, C) > 0.7, `far coverage ${thinCoverage(100, C)}`);
  // a clump does not pop: its scale is continuous in the distance (no step over 0.05 per 5 cm)
  for (let i = 0; i < 50; i++) {
    const h = rnd(); let prev = thinScale(0, h, C);
    for (let d = 0.05; d < 40; d += 0.05) { const x = thinScale(d, h, C); assert.ok(Math.abs(x - prev) < 0.05, `h ${h} d ${d}: ${prev} -> ${x}`); prev = x; }
  }
});

test('the cluster lists are conservative: every clump the shader still draws within the margin is listed', () => {
  for (let trial = 0; trial < 20; trial++) {
    const n = 64, dist = new Float32Array(n), hash = new Float32Array(n);
    for (let i = 0; i < n; i++) { dist[i] = rnd() * 40; hash[i] = rnd(); }
    const keep = new Set(thinList(dist, hash, C));
    for (let i = 0; i < n; i++) {
      // the head moves up to the margin before the next rebuild: any distance within it
      for (const dd of [-THIN_LIST.marginM, -0.5, 0, 0.5]) {
        if (thinScale(Math.max(0, dist[i] + dd), hash[i], C) > 0) assert.ok(keep.has(i), `clump ${i} at ${dist[i]} (+${dd}) drawn by the shader, missing from the list`);
      }
    }
    assert.ok(keep.size < n || Math.min(...dist) < C.near, 'something is thinned');
  }
  // a cluster entirely inside near - margin is surely untouched; its list is everything
  assert.ok(thinUntouched(1, 2, C) && !thinUntouched(C.near, 2, C));
  const d = new Float32Array([0.5, 1, 2]), h = new Float32Array([0.99, 0.5, 0.01]);
  assert.deepEqual(thinList(d, h, C), [0, 1, 2]);
});

test('the vertex patch: after begin_vertex (before wind), collapsed after the last include, own cache key, throws on moved text', () => {
  setUnlitSun([{ type: 'directional', mobility: 'static', intensity: 6, color: [1, 1, 1], direction: [-0.58, -0.11, 0.81] }], { shadowed: true });
  const src = new THREE.MeshStandardMaterial({ side: THREE.DoubleSide, alphaTest: 0.33 });
  src.name = 'MI_TallGrass01'; src.userData.wsWind = { amplitude_m: 0.03, speed: 1 };
  const probe = { index: 0, envMap: new THREE.Texture(), box: new THREE.Box3(new THREE.Vector3(), new THREE.Vector3(1, 1, 1)), position: new THREE.Vector3() };
  const m = makeMaterial(src, null, null, -1, probe, { id: 'thin0', sh: new THREE.SphericalHarmonics3().coefficients, ambInst: true });
  const key = m.customProgramCacheKey();
  const v = thinUniformValues(grassThinOptions('2', { tier: 'hd' }), THREE);
  assert.deepEqual(v.a.toArray(), [C.near * 2, C.far * 2, C.minT, C.fade]); assert.deepEqual(v.b.toArray(), [C.maxScale, 0, 0, 1]);
  const u = { uWsThinEye: { value: new THREE.Vector3() }, uWsThinA: { value: v.a }, uWsThinB: { value: v.b } };
  assert.equal(patchThin(m, u), true); assert.equal(patchThin(m, u), false, 'once');
  assert.ok(isThinPatched(m) && !isThinPatched(m.clone()), 'a clone (probes.js copies) is not marked patched');
  assert.equal(m.customProgramCacheKey(), key + '-thin');
  const sh = { uniforms: {}, vertexShader: THREE.ShaderLib.physical.vertexShader, fragmentShader: THREE.ShaderLib.physical.fragmentShader };
  m.onBeforeCompile(sh);
  assert.equal(sh.uniforms.uWsThinA, u.uWsThinA);
  const vs = sh.vertexShader;
  assert.ok(vs.indexOf('transformed *= wsThinS;') > vs.indexOf('#include <begin_vertex>'));
  if (vs.includes('uWsWindT')) assert.ok(vs.indexOf('transformed *= wsThinS;') < vs.indexOf('mvPosition.xyz += ( viewMatrix * vec4( wsWD'), 'scaled before the sway');
  assert.ok(vs.indexOf('if ( wsThinS <= 0.0 ) gl_Position') > vs.lastIndexOf('gl_Position = projectionMatrix'), 'after every gl_Position write');
  assert.throws(() => patchThinVertex('void main() {}'), /grass_thin\.js/);
});

// ---- on a real three scene (no WebGL): the grass clusters' lists
function grassScene(n = 400, extent = 40) {
  const root = new THREE.Group(); root.updateMatrixWorld(true);
  const geo = new THREE.BoxGeometry(0.4, 0.8, 0.4).translate(0, 0.4, 0);
  const mat = new THREE.MeshStandardMaterial({ alphaTest: 0.33, side: THREE.DoubleSide }); mat.name = 'MI_TallGrass01'; mat.userData.wsWind = { amplitude_m: 0.03, speed: 1 };
  const mesh = new THREE.InstancedMesh(geo, mat, n); mesh.name = 'Tall_grass_01_LOD0';
  const m4 = new THREE.Matrix4();
  for (let i = 0; i < n; i++) { m4.makeTranslation(rnd() * extent, 0, rnd() * extent); mesh.setMatrixAt(i, m4); }
  root.add(mesh);
  const parser = { associations: new Map([[mesh, { nodes: 0 }]]), json: { meshes: [{ name: 'Tall_grass_01_LOD0' }], nodes: [{ mesh: 0 }] } };
  const scene = new THREE.Scene(); scene.add(root); scene.updateMatrixWorld(true);
  return { scene, root, mesh, parser, entries: [{ mesh, slot: 0, src: mat, tex: null }] };
}

test('grass clusters: lists thinned by distance once the shadow map is frozen, full otherwise; the material patched once; ?grassthin=0', async () => {
  const g = grassScene();
  const thin = grassThinOptions(null, { tier: 'quest' });
  const veg = installVegetation({ scene: g.scene, visual: g.root, parser: g.parser, entries: g.entries, ktx2: null, sideUrl: '',
    opts: { imp: impostorOptions('0'), clusters: clustersOptions(null), irr: true, thin } });
  await veg.ready; await Promise.resolve();
  assert.ok(veg.units.length > 1 && veg.units.every(u => u.grass && u.hash.length === u.idx.length));
  const eye = new THREE.Vector3(0, 1.7, 0);
  const listed = () => veg.units.reduce((s, u) => s + (u.prims[0].cm.visible ? u.prims[0].cm.count : 0), 0);
  for (let f = 0; f < 3; f++) veg.update(eye, 'pending');
  assert.equal(listed(), g.mesh.count, 'the shadow map pending: every clump (it must see the full field)');
  assert.ok(isThinPatched(g.mesh.material), 'the shader thins in every mode');
  for (let f = 0; f < 3; f++) veg.update(eye, 'frozen');
  const n1 = listed();
  assert.ok(n1 < g.mesh.count && n1 > g.mesh.count * C.minT * 0.7, `listed ${n1} of ${g.mesh.count}`);
  assert.equal(veg.stats.grassListed, veg.stats.grassInstances >= n1 ? veg.stats.grassListed : -1);
  // every listed row is a clump the shader may draw; every clump the shader draws is listed
  const P = new THREE.Vector3(), M = new THREE.Matrix4();
  for (const u of veg.units) {
    const cm = u.prims[0].cm, rows = new Set();
    if (cm.visible) for (let k = 0; k < cm.count; k++) { M.fromArray(cm.instanceMatrix.array, k * 16); rows.add(P.setFromMatrixPosition(M).toArray().map(x => x.toFixed(4)).join()); }
    for (let i = 0; i < u.idx.length; i++) {
      const p = u.pivots.subarray(3 * i, 3 * i + 3), d = Math.hypot(p[0] - eye.x, p[1] - eye.y, p[2] - eye.z);
      if (thinScale(d, u.hash[i], C) > 0) assert.ok(rows.has(Array.from(p).map(x => x.toFixed(4)).join()), 'a drawn clump is listed');
    }
  }
  // the same position again: the same lists (stable, no flicker); a lighting redraw: full again
  veg.update(eye, 'frozen'); assert.equal(listed(), n1);
  veg.hold(true); assert.equal(listed(), g.mesh.count); veg.hold(false);
  veg.update(eye, 'frozen'); assert.equal(listed(), n1);
  assert.match(veg.summary(), /grass thinned/);
  // off: no grass unit is thinned, nothing patched
  const h = grassScene();
  const v2 = installVegetation({ scene: h.scene, visual: h.root, parser: h.parser, entries: h.entries, ktx2: null, sideUrl: '',
    opts: { imp: impostorOptions('0'), clusters: clustersOptions(null), irr: true, thin: grassThinOptions('0', { tier: 'quest' }) } });
  await v2.ready; await Promise.resolve();
  for (let f = 0; f < 3; f++) v2.update(eye, 'frozen');
  assert.equal(v2.units.reduce((s, u) => s + u.prims[0].cm.count, 0), h.mesh.count);
  assert.ok(!isThinPatched(h.mesh.material));
});

test('overdraw: statistics over the counts, the switch, the heat legend, the class of a material', () => {
  // 10 pixels: 4 with foliage (1, 2, 3, 10 layers), every pixel 1 other layer
  const px = new Uint8Array(40);
  [1, 2, 3, 10].forEach((r, i) => { px[4 * i + (i % 2 ? 2 : 0)] = r; });   // grass (r) and other foliage (b) alternate
  for (let i = 0; i < 10; i++) px[4 * i + 1] = 1;
  const s = overdrawStats(px, 10);
  assert.equal(s.foliagePixels, 4); assert.equal(s.foliageCover, 0.4);
  assert.equal(s.meanFoliage, 1.6); assert.equal(s.meanFoliageCovered, 4); assert.equal(s.meanAll, 2.6);
  assert.equal(s.maxFoliage, 10); assert.equal(s.p95Foliage, 10); assert.equal(s.foliageShare, +(16 / 26).toFixed(2));
  assert.equal(s.grassFragments, 4); assert.equal(s.grassShare, 0.25);
  assert.equal(overdrawMode('1'), 'test'); assert.equal(overdrawMode('all'), 'all'); assert.equal(overdrawMode(null), null); assert.equal(overdrawMode('0'), null);
  assert.deepEqual(heat(0), [0, 0, 0]); assert.deepEqual(heat(1), [0, 0, 1]); assert.deepEqual(heat(5), [1, 1, 0]); assert.deepEqual(heat(40), [1, 1, 1]);
  const mk = (name, wind) => { const m = new THREE.MeshStandardMaterial(); m.name = name; if (wind) m.userData.wsWind = true; return m; };
  assert.equal(materialClass(mk('MI_TallGrass01', true)), 'grass');
  assert.equal(materialClass(mk('MI_TropicalPalm01_14', true)), 'plant');
  assert.equal(materialClass(mk('MI_Concrete', false)), 'other');
  const imp = mk('MI_TropicalPalm01_14', true); imp.userData.wsImpostor = true;
  assert.equal(materialClass(imp), 'impostor');
});

test('export budgets: the foliage part of draw calls and Mpix (scene totals), a shared texture counted as other', () => {
  const doc = new Document(), buf = doc.createBuffer();
  const tex = n => doc.createTexture(n).setMimeType('image/png');
  const tG = tex('grass'), tP = tex('palm'), tS = tex('shared'), tW = tex('wall');
  const mat = (name, t, wind) => { const m = doc.createMaterial(name).setBaseColorTexture(t); if (wind) m.setExtras({ wsWind: { amplitude_m: 0.03 } }); return m; };
  const mG = mat('MI_TallGrass01', tG, true), mP = mat('MI_TropicalPalm01_14', tP, true), mB = mat('MI_Bark_3', tS, true), mW = mat('MI_Wall', tW, false);
  mW.setMetallicRoughnessTexture(tS);
  const acc = doc.createAccessor().setArray(new Float32Array(9)).setType('VEC3').setBuffer(buf);
  const mesh = (...ms) => { const me = doc.createMesh(); for (const m of ms) me.addPrimitive(doc.createPrimitive().setAttribute('POSITION', acc).setMaterial(m)); return me; };
  const s = doc.createScene();
  s.addChild(doc.createNode('g').setMesh(mesh(mG)));
  s.addChild(doc.createNode('p').setMesh(mesh(mP, mB)));
  s.addChild(doc.createNode('w').setMesh(mesh(mW)));
  s.addChild(doc.createNode('w2').setMesh(mesh(mW)));
  const mp = new Map([[tG, 1], [tP, 4], [tS, 2], [tW, 8]]);
  const r = foliageSplit(doc, t => mp.get(t));
  assert.deepEqual(r.draw_calls, { grass: 1, plant: 2, other: 2 });
  assert.deepEqual(r.mpix, { grass: 1, plant: 4, other: 10 }, 'the bark texture shared with a wall is other');
  assert.equal(materialKind(doc.createMaterial('MI_Imp_Palm')), 'plant', 'an impostor card is foliage');
});
