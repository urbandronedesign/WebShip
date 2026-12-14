// node --test tests/ : viewer/impostors.js (Docs/VEGETATION.md plan item 7, viewer half): the URL switches, the cross-fade
// maths (band, complementary screen door, conservative lists), the stale-file rule, the impostor shader wiring on the plant's
// own lit material (and nothing of the mesh side's fade in it), the mesh side's fade, and on a real three scene: the
// clusters carry every per-instance attribute by index, re-copy a re-evaluated one, the impostors' rows and lists, hold.
import test from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from 'three';
import { makeMaterial, setUnlitSun } from '../viewer/lightmap.js';
import { A2C } from '../viewer/foliage.js';
import { framePoint, depth01, frameDir, frameBasis, frameWeights } from '../viewer/impostor_math.js';
import { IMPOSTOR, CLUSTER, impostorOptions, clustersOptions, fadeBand, fadeFraction, ign, meshKeeps, impostorKeeps, splitLists, clusterSide,
  shouldCluster, checkSpecies, speciesClass, patchMeshFade, makeImpostorMaterial, patchImpostorShader, impostorGeometry, installVegetation,
  MESH_FADE_VERT_MAIN, IMP_VERT_BEGIN } from '../viewer/impostors.js';

const compile = m => {
  const sh = { uniforms: {}, vertexShader: THREE.ShaderLib.physical.vertexShader, fragmentShader: THREE.ShaderLib.physical.fragmentShader };
  m.onBeforeCompile(sh); return sh;
};
setUnlitSun([{ type: 'directional', mobility: 'static', intensity: 6, color: [1, 1, 1], direction: [-0.58, -0.11, 0.81] }], { shadowed: true });
const probe = { index: 0, envMap: new THREE.Texture(), box: new THREE.Box3(new THREE.Vector3(), new THREE.Vector3(1, 1, 1)), position: new THREE.Vector3() };
const sh9 = () => new THREE.SphericalHarmonics3().coefficients;
let uid = 0;
const leafSrc = (name = 'MI_TallGrass01') => {
  const m = new THREE.MeshStandardMaterial({ side: THREE.DoubleSide, alphaTest: 0.33 });
  m.name = name; m.userData.wsWind = { amplitude_m: 0.03, speed: 1 }; return m;
};
const leafMat = (name, inst = true) => makeMaterial(leafSrc(name), null, null, -1, probe,
  inst ? { id: 'imp' + uid++, sh: sh9(), ambInst: true } : { id: 'imp' + uid++, sh: sh9(), amb: new THREE.Vector4(1, 1, 1, 1) });
const spec = () => ({ albedo: new THREE.Texture(), normal: new THREE.Texture(), frame: new THREE.Vector4(0, 0.5, 0, 0.6), grid: new THREE.Vector4(8, 1 / 8, IMPOSTOR.grow, 0),
  geoInv: new THREE.Matrix4(), aoY: new THREE.Vector2(0, 1), canC: new THREE.Vector3(), canH: new THREE.Vector3(), gCof: new THREE.Matrix3() });

test('the switches: ?imp, ?impgrass, ?impblend, ?clusters', () => {
  assert.deepEqual(impostorOptions('0'), { on: false, k: 1, grass: false, blend: 3 });
  assert.equal(impostorOptions(null).on, true); assert.equal(impostorOptions(null).k, 1);
  assert.equal(impostorOptions('2').k, 2); assert.equal(impostorOptions('0.5').k, 0.5);
  assert.equal(impostorOptions('x').k, 1); assert.equal(impostorOptions('-1').k, 1);
  assert.equal(impostorOptions(null).grass, IMPOSTOR.classes.grass, 'the grass default');
  assert.equal(impostorOptions(null, { grass: '1' }).grass, true); assert.equal(impostorOptions(null, { grass: '0' }).grass, false);
  assert.equal(impostorOptions(null, { blend: '1' }).blend, 1); assert.equal(impostorOptions(null).blend, 3);
  assert.deepEqual(clustersOptions('0'), { on: false }); assert.deepEqual(clustersOptions(null), { on: true });
  assert.ok(shouldCluster(508, 48) && !shouldCluster(508, 5) && !shouldCluster(4, 48) && !shouldCluster(CLUSTER.minInstances, 48));
  assert.equal(speciesClass({ materials: ['MI_Bark_7', 'MI_Leaf_9'] }), 'leaf');
  assert.equal(speciesClass({ materials: ['MI_TallGrass01'] }), 'grass');
  assert.equal(speciesClass({ materials: ['MI_Clovers01'] }), 'grass', 'ground cover with the grass');
});

test('the cross-fade: a band centred on the switch distance, the shares, a complementary screen door, no state', () => {
  const b = fadeBand(10);
  assert.ok(Math.abs(b.far - b.near - b.width) < 1e-12 && Math.abs((b.near + b.far) / 2 - 10) < 1e-12);
  assert.equal(b.width, IMPOSTOR.band * 10);
  assert.equal(fadeBand(1).width, IMPOSTOR.bandMinM, 'a short switch keeps a minimum band');
  assert.equal(fadeFraction(b.near, 10), 0); assert.equal(fadeFraction(b.far, 10), 1); assert.ok(Math.abs(fadeFraction(10, 10) - 0.5) < 1e-12);
  assert.equal(fadeFraction(0, 10), 0); assert.equal(fadeFraction(100, 10), 1);
  // monotonic and a function of the distance only (hysteresis-free: the same d gives the same f whichever way it was reached)
  let prev = -1;
  for (let d = 0; d <= 20; d += 0.25) { const f = fadeFraction(d, 10); assert.ok(f >= prev); prev = f; }
  // the screen door: at every pixel and every f exactly one side draws (0 < f < 1), the mesh alone at f = 0, the impostor
  // alone at f = 1; and over many pixels the impostor's share is f
  for (const f of [0, 0.1, 0.37, 0.5, 0.9, 1]) {
    let imp = 0, n = 0;
    for (let y = 0.5; y < 64; y++) for (let x = 0.5; x < 64; x++) {
      const t = ign(x, y);
      assert.ok(t >= 0 && t < 1);
      const m = meshKeeps(t, f), i = impostorKeeps(t, f);
      assert.ok(m !== i, `pixel ${x},${y} f ${f}: mesh ${m} impostor ${i}`);
      imp += i; n++;
    }
    assert.ok(Math.abs(imp / n - f) < 0.02, `share ${imp / n} at f ${f}`);
  }
  // the GLSL uses the same noise and the same comparisons
  assert.match(MESH_FADE_VERT_MAIN, /clamp\( \( distance\( wsFM\[ 3 \]\.xyz, uWsImpEye \) - uWsImpFade\.x \) \* uWsImpFade\.y, 0\.0, 1\.0 \)/);
  assert.match(IMP_VERT_BEGIN, /clamp\( \( distance\( wsImpPW\[ 3 \]\.xyz, uWsImpEye \) - uWsImpFade\.x \) \* uWsImpFade\.y, 0\.0, 1\.0 \)/);
});

test('the lists: conservative on both sides of the band, every member drawn by at least one side; whole clusters', () => {
  const near = 4, far = 6, dist = Float32Array.from({ length: 101 }, (_, i) => i * 0.1);
  const { mesh, imp } = splitLists(dist, near, far, 1);
  for (let i = 0; i < dist.length; i++) {
    const f = fadeFraction(dist[i], 5, { band: 0.4, bandMinM: 0 });
    if (f < 1) assert.ok(mesh.includes(i), `mesh list holds ${dist[i]} m`);
    if (f > 0) assert.ok(imp.includes(i), `impostor list holds ${dist[i]} m`);
    if (dist[i] < near - 1) assert.ok(!imp.includes(i));
    if (dist[i] > far + 1) assert.ok(!mesh.includes(i));
  }
  assert.equal(clusterSide(1, 1, near, far, 1), 'near');
  assert.equal(clusterSide(10, 1, near, far, 1), 'far');
  assert.equal(clusterSide(5, 3, near, far, 1), 'split');
  assert.equal(clusterSide(2.8, 0.4, near, far, 1), 'split', 'within the margin: per member');
  assert.equal(clusterSide(2.5, 0.4, near, far, 1), 'near');
});

test('stale files: a species whose mesh names or nodes do not match scene.gltf is skipped', () => {
  const json = { meshes: [{ name: 'Tall_grass_01_LOD0' }, { name: 'Palm_A' }, { name: 'Palm_B' }], nodes: [{ mesh: 0 }, { mesh: 1 }, { mesh: 2 }, { mesh: 0 }] };
  const sp = (o) => ({ id: 'x', switch_m: 5, half: 0.5, grid: 8, geometry_to_plant: new Array(16).fill(0), ...o });
  const m = { version: 1, layout: 'hemi-octahedral', species: [
    sp({ id: 'grass', meshes: ['Tall_grass_01_LOD0'], mesh_indices: [0], nodes: [0, 3] }),
    sp({ id: 'palm', meshes: ['Palm_A', 'Palm_B'], mesh_indices: [1, 2], nodes: [1, 2] }),
    sp({ id: 'renamed', meshes: ['Tall_grass_02'], mesh_indices: [0], nodes: [0] }),
    sp({ id: 'moved', meshes: ['Palm_A'], mesh_indices: [1], nodes: [0] }),
    sp({ id: 'gone', meshes: ['X'], mesh_indices: [9], nodes: [0] }),
    sp({ id: 'half', meshes: ['Palm_A'], mesh_indices: [1], nodes: [1], half: 0 }) ] };
  const r = checkSpecies(m, json);
  assert.deepEqual(r.ok.map(s => s.id), ['grass', 'palm']);
  assert.deepEqual(r.skipped.map(s => s.id), ['renamed', 'moved', 'gone', 'half']);
  assert.match(r.skipped[0].why, /Tall_grass_01_LOD0/);
  assert.equal(checkSpecies({ version: 2, layout: 'hemi-octahedral', species: [] }, json).skipped[0].id, '*');
  assert.equal(checkSpecies(null, json).ok.length, 0);
});

test('the quad\'s frame coordinates follow impostor_math.js: a plant-space point maps back through framePoint', () => {
  // the GLSL wsImpFrameUv, in JS: s = q . right / 2 half + 0.5, t = 0.5 - q . up / 2 half (t from the top of the cell)
  const n = 8, half = 0.7, c = [0.1, 0.6, -0.2];
  for (const [i, j] of [[0, 0], [3, 5], [7, 2], [4, 4], [7, 7]]) {
    const d = frameDir(i, j, n), { right, up } = frameBasis(d);
    const P = [0.3, 0.9, 0.1], q = P.map((x, k) => x - c[k]);
    const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
    const s = dot(q, right) / (2 * half) + 0.5, t = 0.5 - dot(q, up) / (2 * half);
    const back = framePoint(s, t, depth01(P, c, d, half), c, d, half);
    back.forEach((x, k) => assert.ok(Math.abs(x - P[k]) < 1e-9, `frame ${i},${j}: ${back} vs ${P}`));
  }
  // the vertex shader's frame choice is frameWeights' (b, the diagonal's other corner, b + 1)
  assert.match(IMP_VERT_BEGIN, /vec2 mid = f\.x > f\.y \? b \+ vec2\( 1\.0, 0\.0 \) : b \+ vec2\( 0\.0, 1\.0 \);/);
  assert.match(IMP_VERT_BEGIN, /min\( 1\.0 - f\.x, 1\.0 - f\.y \)/); assert.match(IMP_VERT_BEGIN, /abs\( f\.x - f\.y \)/); assert.match(IMP_VERT_BEGIN, /min\( f\.x, f\.y \)/);
  const w = frameWeights([0.3, 0.5, 0.8].map(x => x / Math.hypot(0.3, 0.5, 0.8)), n);
  assert.ok(Math.abs(w.reduce((a, x) => a + x.w, 0) - 1) < 1e-12);
});

test('the impostor material: the plant\'s own lit program, the atlas colour and normal, the rebuilt point for shadow / AO / canopy', () => {
  A2C.on = true;
  try {
    const tpl = leafMat('MI_TallGrass01', true);
    // the mesh side's fade is chained on the template first (as at install): the impostor must not inherit it
    const eye = { value: new THREE.Vector3() }, fade = { value: new THREE.Vector4(4, 1, 1, 0) };
    assert.ok(patchMeshFade(tpl, { uWsImpEye: eye, uWsImpFade: fade }));
    assert.ok(!patchMeshFade(tpl, { uWsImpEye: eye, uWsImpFade: fade }), 'once');
    const sp = spec();
    const imp = makeImpostorMaterial(tpl, sp, { eye, fade, cutoff: 0.5 });
    assert.equal(imp.alphaTest, 0.5, 'the contract\'s cutoff');
    assert.equal(imp.map, sp.albedo);
    assert.equal(imp.normalMap, null); assert.equal(imp.roughnessMap, null);
    assert.equal(imp.alphaToCoverage, true, 'A2C as the plant');
    assert.match(imp.customProgramCacheKey(), /-imp3$/);
    assert.doesNotMatch(imp.customProgramCacheKey(), /impfade/);
    assert.ok(imp.defines.WS_PLANT_AMB_INST !== undefined && imp.defines.WS_TRANSLUCENT !== undefined, 'the template\'s defines');
    const s = compile(imp), v = s.vertexShader, f = s.fragmentShader;
    // the template's pieces: item 2 per instance, item 3, item 5's jitter, A2C, its uniforms by reference
    assert.match(v, /attribute vec4 wsPlantAmb;/);
    assert.match(f, /reflectedLight\.directDiffuse \+= directLight\.color \* \( uWsLeafT/);
    assert.match(f, /diffuseColor\.a = clamp\( \( diffuseColor\.a - alphaTest \) \/ max\( fwidth/);
    assert.equal(s.uniforms.wsSh.value, compile(tpl).uniforms.wsSh.value, 'the plant\'s SH array itself');
    assert.equal(s.uniforms.uWsImpEye, eye); assert.equal(s.uniforms.uWsImpNormal.value, sp.normal);
    // the quad, the atlas, the normal, the per-pixel shadow / AO
    assert.match(v, /vec3 transformed = wsImpP;/);
    assert.match(v, /vec3 objectNormal = wsImpD;/);
    // the box-projected probe's world position: the card's point through its placement (model x instance), as the card
    // is drawn (Fidelity pass: it used to leave the instance out, every card at the mesh's origin)
    assert.match(v, /vWsPos = \( wsImpPW \* vec4\( transformed, 1\.0 \) \)\.xyz;/);
    assert.doesNotMatch(v, /uWsImpGeoInv \* vec4\( transformed/);
    assert.doesNotMatch(v, /#include <beginnormal_vertex>|#include <begin_vertex>/);
    assert.ok(f.indexOf('vec4 a = texture2D( map, uv );') > f.indexOf('#include <map_pars_fragment>'), 'the atlas sampler declared first');
    assert.doesNotMatch(f, /#include <map_fragment>/);
    assert.ok(f.indexOf('normal = normalize( ( viewMatrix * vec4( wsImpNw, 0.0 ) ).xyz );') > f.indexOf('#include <normal_fragment_maps>'));
    assert.match(f, /directionalShadowMatrix\[ i \] \* vec4\( wsImpPw \+ wsImpNw \*/);
    assert.doesNotMatch(f, /vDirectionalShadowCoord\[ i \] \)/, 'no shadow lookup on the quad\'s plane');
    assert.match(f, /\*= 1\.0 - uWsLeafVar\.z \* pow\( wsImpDepth, uWsLeafVar\.w \);/);
    assert.doesNotMatch(f, /\*= vWsLeafVar\.w;/);
    assert.ok(f.indexOf('if ( wsImpDither() >= vWsImpF ) discard;') < f.indexOf('wsImpSample( vWsImpA'), 'the screen door first');
    // none of the mesh side's fade
    assert.doesNotMatch(v + f, /vWsImpF > 0\.0 && wsImpDither\(\) < vWsImpF|vWsImpF >= 1\.0/);
    // ?impblend=1: the nearest frame
    const near = makeImpostorMaterial(tpl, sp, { eye, fade, nearest: true });
    assert.match(compile(near).vertexShader, /#define WS_IMP_NEAREST/);
    assert.match(near.customProgramCacheKey(), /-imp1$/);
    // a plain plant (no instancing of its ambient): its uniform
    assert.match(compile(makeImpostorMaterial(leafMat('MI_Fern01', false), sp, { eye, fade })).vertexShader, /uniform vec4 uWsPlantAmb;/);
    // a tree leaf with canopy normals: the canopy blend reads the impostor's own canopy normal
    const fc = compile(makeImpostorMaterial(leafMat('MI_Leaf01', true), sp, { eye, fade })).fragmentShader;
    assert.match(fc, /vec3 wsCN = normalize\( wsImpCanopyN \+ vec3/);
    assert.match(fc, /varying vec3 vWsCanopyN;/, 'the varying declaration left alone');
  } finally { A2C.on = false; }
});

test('the mesh side: collapsed past the band, the screen door in it, an own cache key', () => {
  const m = leafMat('MI_TallGrass04', true), key = m.customProgramCacheKey();
  patchMeshFade(m, { uWsImpEye: { value: new THREE.Vector3() }, uWsImpFade: { value: new THREE.Vector4() } });
  assert.equal(m.customProgramCacheKey(), key + '-impfade');
  const s = compile(m);
  assert.match(s.vertexShader, /if \( vWsImpF >= 1\.0 \) gl_Position = vec4\( 0\.0, 0\.0, 2\.0, 1\.0 \);/);
  assert.ok(s.vertexShader.indexOf('vWsImpF >= 1.0') > s.vertexShader.lastIndexOf('gl_Position = projectionMatrix'), 'after the wind\'s own gl_Position');
  assert.match(s.fragmentShader, /if \( vWsImpF > 0\.0 && wsImpDither\(\) < vWsImpF \) discard;/);
  // a shader whose text three moved: the impostor patch throws instead of shipping a silent no-op
  assert.throws(() => patchImpostorShader({ vertexShader: 'void main() {}', fragmentShader: 'void main() {}' }), /impostors\.js/);
});

// ---- on a real three scene (no WebGL: install, lists and copies only)
function grassScene(n = 200, { extent = 40 } = {}) {
  const root = new THREE.Group();
  root.position.set(1, 0, 2); root.updateMatrixWorld(true);
  const geo = new THREE.BoxGeometry(0.4, 0.8, 0.4).translate(0, 0.4, 0);
  const mat = leafMat('MI_TallGrass01', true);
  const mesh = new THREE.InstancedMesh(geo, mat, n);
  mesh.name = 'Tall_grass_01_LOD0';
  const m4 = new THREE.Matrix4(), q = new THREE.Quaternion();
  let seed = 7; const r = () => ((seed = (seed * 1664525 + 1013904223) >>> 0) / 2 ** 32);
  for (let i = 0; i < n; i++) { q.setFromAxisAngle(new THREE.Vector3(0, 1, 0), r() * 6); m4.compose(new THREE.Vector3(r() * extent, 0, r() * extent), q, new THREE.Vector3(1, 1, 1).multiplyScalar(0.8 + r() * 0.4)); mesh.setMatrixAt(i, m4); }
  mesh.geometry = mesh.geometry.clone();
  const amb = new THREE.InstancedBufferAttribute(Float32Array.from({ length: 4 * n }, (_, k) => k * 0.25), 4);
  mesh.geometry.setAttribute('wsPlantAmb', amb);
  mesh.instanceColor = new THREE.InstancedBufferAttribute(Float32Array.from({ length: 3 * n }, (_, k) => (k % 7) / 7), 3);
  mesh.castShadow = true; mesh.receiveShadow = true;
  root.add(mesh);
  const parser = { associations: new Map([[mesh, { nodes: 5 }]]), json: { meshes: [{ name: 'Tall_grass_01_LOD0' }], nodes: [0, 1, 2, 3, 4, { mesh: 0 }].map(x => (typeof x === 'object' ? x : {})) } };
  const scene = new THREE.Scene(); scene.add(root); scene.updateMatrixWorld(true);
  const entries = [{ mesh, slot: 0, src: leafSrc('MI_TallGrass01'), tex: null }];
  return { scene, root, mesh, amb, parser, entries };
}
const rowsOf = (a, i) => Array.from(a.array.slice(i * a.itemSize, (i + 1) * a.itemSize));
const manifest = (o = {}) => ({ version: 1, layout: 'hemi-octahedral', alpha_cutoff: 0.5, species: [{ id: 'tall_grass_01_lod0', meshes: ['Tall_grass_01_LOD0'], mesh_indices: [0], nodes: [5],
  switch_m: 6, half: 0.5, radius: 0.45, center: [0, 0.4, 0], grid: 8, cell_px: 128, levels: 6, materials: ['MI_TallGrass01'],
  geometry_to_plant: [2, 0, 0, 0, 0, 2, 0, 0, 0, 0, 2, 0, 0, 0, 0, 1], albedo: 'impostors/a.ktx2', normal: 'impostors/n.ktx2', ...o }] });
const ktx2 = { loadAsync: async () => new THREE.DataTexture(new Uint8Array(4), 1, 1) };

test('clusters (?imp=0): every instance in one cluster, every per-instance attribute carried by index, the source hidden', async () => {
  const { scene, root, mesh, amb, parser, entries } = grassScene();
  const veg = installVegetation({ scene, visual: root, parser, entries, ktx2, sideUrl: '', opts: { imp: impostorOptions('0'), clusters: clustersOptions(null), irr: true } });
  await veg.ready;
  assert.equal(mesh.visible, false);
  assert.ok(veg.units.length > 1 && veg.stats.clusters === veg.units.length);
  const seen = new Uint8Array(mesh.count);
  for (const u of veg.units) {
    const cm = u.prims[0].cm;
    assert.equal(cm.material, mesh.material, 'the source\'s material (a getter)');
    assert.equal(cm.parent, mesh.parent); assert.ok(cm.matrixWorld.equals(mesh.matrixWorld));
    assert.equal(cm.castShadow, true); assert.equal(cm.count, u.idx.length);
    u.idx.forEach((src, k) => {
      seen[src]++;
      assert.deepEqual(rowsOf(cm.instanceMatrix, k), rowsOf(mesh.instanceMatrix, src));
      assert.deepEqual(rowsOf(cm.geometry.getAttribute('wsPlantAmb'), k), rowsOf(amb, src));
      assert.deepEqual(rowsOf(cm.instanceColor, k), rowsOf(mesh.instanceColor, src));
    });
    assert.equal(cm.geometry.getAttribute('position'), mesh.geometry.getAttribute('position'), 'vertex data shared, not copied');
    assert.ok(cm.boundingSphere.radius < 20, 'a compact sphere');
  }
  assert.ok(seen.every(x => x === 1));
  // a re-evaluation (a lighting scenario) of the source's attribute reaches the clusters
  amb.array.fill(9); amb.needsUpdate = true;
  for (let f = 0; f < 20; f++) veg.update(new THREE.Vector3(), 'frozen');
  for (const u of veg.units) assert.ok(u.prims[0].cm.geometry.getAttribute('wsPlantAmb').array.every(x => x === 9));
  // the probes' onBeforeRender swap of the source runs from the clusters
  let called = 0; mesh.onBeforeRender = () => { called++; };
  veg.units[0].prims[0].cm.onBeforeRender();
  assert.equal(called, 1);
});

test('?clusters=0 and ?imp=0: nothing is touched; a small or short InstancedMesh stays one', async () => {
  const a = grassScene();
  const veg = installVegetation({ scene: a.scene, visual: a.root, parser: a.parser, entries: a.entries, ktx2, sideUrl: '', opts: { imp: impostorOptions('0'), clusters: clustersOptions('0'), irr: true } });
  await veg.ready;
  assert.equal(veg.units.length, 0); assert.equal(a.mesh.visible, true);
  const b = grassScene(200, { extent: 5 });
  const v2 = installVegetation({ scene: b.scene, visual: b.root, parser: b.parser, entries: b.entries, ktx2, sideUrl: '', opts: { imp: impostorOptions('0'), clusters: clustersOptions(null), irr: true } });
  await v2.ready;
  assert.equal(v2.units.length, 0, 'a 5 m patch is not split');
});

test('impostors: rows = instance x inverse(geometry_to_plant), the source\'s attributes by index; lists by distance; shader mode; hold', async () => {
  const { scene, root, mesh, amb, parser, entries } = grassScene(200);
  const veg = installVegetation({ scene, visual: root, parser, entries, ktx2, sideUrl: '', fetchJson: async () => manifest(),
    opts: { imp: impostorOptions(null, { grass: '1' }), clusters: clustersOptions(null), irr: true } });
  await veg.ready;
  assert.equal(veg.species.length, 1);
  const sp = veg.species[0];
  assert.equal(sp.S, 6); assert.deepEqual(sp.band, fadeBand(6));
  const im = veg.units.find(u => u.impSrc).impSrc.mesh;
  assert.equal(im.castShadow, false, 'impostors cast no shadow (the shadow map holds the meshes)');
  assert.ok(im.material.userData.wsImpostor && im.material.userData.template === mesh.material);
  assert.ok(mesh.material.userData.wsImpFade, 'the meshes fade');
  const Ginv = new THREE.Matrix4().fromArray(manifest().species[0].geometry_to_plant).invert();
  const full = veg.units[0].impSrc.full;
  const M = new THREE.Matrix4().fromArray(mesh.instanceMatrix.array, 3 * 16).multiply(Ginv);
  assert.deepEqual(Array.from(full.slice(3 * 16, 4 * 16)), Array.from(new Float32Array(M.elements)));
  // the shadow map pending: every mesh instance and every impostor, the shaders switch (fade on)
  const eye = new THREE.Vector3(0, 1.7, 0).applyMatrix4(mesh.matrixWorld);
  veg.update(eye, 'pending');
  assert.equal(sp.fade.value.z, 1);
  assert.equal(im.count, mesh.count);
  for (const u of veg.units) assert.equal(u.prims[0].cm.count, u.idx.length);
  // frozen: the lists. Every instance nearer than far + margin keeps its mesh, beyond near - margin its impostor
  veg.update(eye, 'frozen');
  const meshRows = new Set(), impRows = new Set();
  for (const u of veg.units) { const cm = u.prims[0].cm; if (cm.visible) for (let k = 0; k < cm.count; k++) meshRows.add(cm.instanceMatrix.array.slice(k * 16, k * 16 + 16).join()); }
  for (let k = 0; k < im.count; k++) impRows.add(im.instanceMatrix.array.slice(k * 16, k * 16 + 16).join());
  const p = new THREE.Vector3(), m4 = new THREE.Matrix4();
  let nearN = 0, farN = 0;
  for (let i = 0; i < mesh.count; i++) {
    mesh.getMatrixAt(i, m4); p.setFromMatrixPosition(m4.premultiply(mesh.matrixWorld));
    const d = p.distanceTo(eye), f = fadeFraction(d, 6);
    const row = mesh.instanceMatrix.array.slice(i * 16, i * 16 + 16).join();
    const irow = full.slice(i * 16, i * 16 + 16).join();
    if (f < 1) assert.ok(meshRows.has(row), `mesh of ${d.toFixed(2)} m`);
    if (f > 0) assert.ok(impRows.has(irow), `impostor of ${d.toFixed(2)} m`);
    if (d < sp.band.near - IMPOSTOR.marginM) { assert.ok(!impRows.has(irow)); nearN++; }
    if (d > sp.band.far + IMPOSTOR.marginM) { assert.ok(!meshRows.has(row)); farN++; }
  }
  assert.ok(nearN > 0 && farN > 0, `both sides in the test (${nearN} near, ${farN} far)`);
  // the impostors' per-instance ambient is the source's row of the same instance
  const ia = im.geometry.getAttribute('wsPlantAmb');
  for (let k = 0; k < im.count; k++) {
    const i = [...Array(mesh.count).keys()].find(j => full.slice(j * 16, j * 16 + 16).join() === im.instanceMatrix.array.slice(k * 16, k * 16 + 16).join());
    assert.deepEqual(rowsOf(ia, k), rowsOf(amb, i));
  }
  // hold: a shadow-map redraw / probe re-capture: every mesh instance, no impostor, no fade, at once
  veg.hold(true);
  assert.equal(sp.fade.value.z, 0); assert.equal(im.visible, false);
  for (const u of veg.units) { assert.equal(u.prims[0].cm.count, u.idx.length); assert.equal(u.prims[0].cm.visible, true); }
  veg.update(eye, 'frozen');
  assert.equal(im.visible, false, 'held until released');
  veg.hold(false); veg.update(eye, 'frozen');
  assert.equal(sp.fade.value.z, 1); assert.ok(im.visible);
  // the head: scene.onBeforeRender takes THIS render's camera (in WebXR three's XR camera, the centre between the eyes)
  const cam = new THREE.PerspectiveCamera(); cam.position.set(3, 2, 1); cam.updateMatrixWorld(true);
  scene.onBeforeRender(null, scene, cam);
  assert.deepEqual(veg.eye.value.toArray(), [3, 2, 1]);
});

test('impostors: a stale contract, the grass class off, ?irr=0: no impostor, the meshes as they were', async () => {
  for (const [why, o] of [['stale', { fetchJson: async () => manifest({ meshes: ['Tall_grass_02'] }) }],
    ['grass off', { fetchJson: async () => manifest(), grass: '0' }], ['irr', { fetchJson: async () => manifest(), irr: false }]]) {
    const { scene, root, mesh, parser, entries } = grassScene(100);
    let loaded = 0;
    const veg = installVegetation({ scene, visual: root, parser, entries, ktx2: { loadAsync: async () => { loaded++; return new THREE.DataTexture(new Uint8Array(4), 1, 1); } },
      sideUrl: '', fetchJson: o.fetchJson, opts: { imp: impostorOptions(null, { grass: o.grass ?? '1' }), clusters: clustersOptions(null), irr: o.irr ?? true } });
    await veg.ready;
    assert.equal(veg.species.length, 0, why); assert.equal(loaded, 0, why);
    assert.ok(!mesh.material.userData.wsImpFade, why);
    if (why === 'stale') assert.match(veg.stats.skipped[0].why, /Tall_grass_02/);
  }
});

test('the quad geometry: four corners in the frame plane, the plant\'s sphere for culling', () => {
  const g = impostorGeometry([0, 1, 0], 0.5);
  assert.equal(g.getAttribute('position').count, 4); assert.equal(g.index.count, 6);
  assert.ok(Math.abs(g.boundingSphere.radius - 0.5 * IMPOSTOR.grow * Math.SQRT2) < 1e-12);
  assert.deepEqual(g.boundingSphere.center.toArray(), [0, 1, 0]);
});
