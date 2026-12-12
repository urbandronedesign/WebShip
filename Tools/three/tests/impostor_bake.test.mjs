// node --test tests/ : the impostor bake (impostor_bake.mjs) and the hemi-octahedral math it shares with the viewer
// (viewer/impostor_math.js), Docs/VEGETATION.md plan item 7. No browser: the mapping, the atlas layout, the species
// grouping on an in-memory glTF-Transform document, the image helpers and the impostors.json contract.
import test from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from 'three';
import { Document } from '@gltf-transform/core';
import { EXTMeshGPUInstancing } from '@gltf-transform/extensions';
import { hemiOctEncode, hemiOctDecode, frameDir, frameBasis, nearestFrame, frameWeights, cellRect, switchDistance, depth01,
  framePoint } from '../viewer/impostor_math.js';
import { atlasLayout, frameHalf, speciesId, geometryToPlant, mat4Mul, invert4, mat4FromTRS, mat4Apply, dilateCells,
  downsampleWeighted, boxDown, speciesEntry, buildManifest, validateManifest, collectSpecies, selectSpecies,
  isFoliageMaterial, boundingSphere } from '../impostor_bake.mjs';

const rng = seed => () => { seed = (seed * 1664525 + 1013904223) >>> 0; return seed / 2 ** 32; };
const near = (a, b, eps = 1e-9) => Math.abs(a - b) <= eps;
const hemiDirs = (n, seed = 3) => {
  const r = rng(seed), out = [];
  while (out.length < n) {
    const v = [r() * 2 - 1, r(), r() * 2 - 1], l = Math.hypot(...v);
    if (l > 1e-3 && l <= 1) out.push(v.map(x => x / l));
  }
  return out;
};

test('hemi-octahedral encode / decode round-trip over the upper hemisphere', () => {
  for (const d of hemiDirs(2000)) {
    const [u, v] = hemiOctEncode(...d);
    assert.ok(u >= 0 && u <= 1 && v >= 0 && v <= 1, `uv in range for ${d}`);
    const e = hemiOctDecode(u, v);
    for (let k = 0; k < 3; k++) assert.ok(near(e[k], d[k], 1e-9), `round trip ${d} -> ${e}`);
  }
  // fixed points: straight up is the centre, the horizon is the square's border
  assert.deepEqual(hemiOctEncode(0, 1, 0), [0.5, 0.5]);
  for (const [x, z] of [[1, 0], [0, 1], [-1, 0], [0, -1], [Math.SQRT1_2, Math.SQRT1_2]]) {
    const [u, v] = hemiOctEncode(x, 0, z);
    assert.ok(u === 0 || u === 1 || v === 0 || v === 1, `horizon (${x}, 0, ${z}) on the border: ${u}, ${v}`);
  }
  // below the horizon folds onto it
  const [u, v] = hemiOctEncode(0.6, -0.8, 0);
  assert.ok(u === 1 || v === 1 || u === 0 || v === 0);
});

for (const n of [8, 12]) test(`frame (i, j) <-> direction for a ${n} x ${n} grid: every cell maps back to itself`, () => {
  for (let j = 0; j < n; j++) for (let i = 0; i < n; i++) {
    const d = frameDir(i, j, n);
    assert.ok(near(Math.hypot(...d), 1, 1e-12));
    assert.ok(d[1] >= 0);
    assert.deepEqual(nearestFrame(d, n), { i, j });
    const w = frameWeights(d, n), sum = w.reduce((s, x) => s + x.w, 0);
    assert.ok(near(sum, 1, 1e-9));
    const top = w.reduce((a, b) => (b.w > a.w ? b : a));
    assert.deepEqual([top.i, top.j, +top.w.toFixed(9)], [i, j, 1], `full weight on the frame itself (${i}, ${j})`);
    // the outer ring looks along the horizon
    if (i === 0 || j === 0 || i === n - 1 || j === n - 1) assert.ok(near(d[1], 0, 1e-12), `border frame (${i}, ${j}) is a horizon view`);
  }
});

test('frame weights: three frames inside the grid, non-negative, summing to 1, for any direction', () => {
  for (const d of hemiDirs(500, 9)) {
    const w = frameWeights(d, 8);
    assert.equal(w.length, 3);
    for (const f of w) { assert.ok(f.w >= -1e-12); assert.ok(f.i >= 0 && f.i < 8 && f.j >= 0 && f.j < 8); }
    assert.ok(near(w.reduce((s, x) => s + x.w, 0), 1, 1e-9));
  }
});

test('frame basis = three Object3D.lookAt with camera.up = upRef (the capture page builds its cameras that way)', () => {
  const dirs = [...hemiDirs(200, 5), [0, 1, 0], [1e-4, 1, 0]].map(d => { const l = Math.hypot(...d); return d.map(x => x / l); });
  for (const d of dirs) {
    const { right, up, upRef } = frameBasis(d);
    const cam = new THREE.OrthographicCamera();
    cam.up.fromArray(upRef);
    cam.position.fromArray(d).multiplyScalar(5);
    cam.lookAt(0, 0, 0);
    cam.updateMatrixWorld(true);
    const e = cam.matrixWorld.elements;
    for (let k = 0; k < 3; k++) {
      assert.ok(near(e[k], right[k], 1e-6), `right ${d}`);
      assert.ok(near(e[4 + k], up[k], 1e-6), `up ${d}`);
      assert.ok(near(e[8 + k], d[k], 1e-6), `camera z = dir ${d}`);
    }
  }
});

test('depth01 and framePoint invert each other; the bounding sphere stays inside [0, 1]', () => {
  const c = [0.1, 1.2, -0.3], half = 2;
  for (const d of hemiDirs(50, 11)) {
    const p = [c[0] + 0.7, c[1] - 1.1, c[2] + 0.4];
    const { right, up } = frameBasis(d);
    const rel = [0, 1, 2].map(k => p[k] - c[k]);
    const s = 0.5 + rel.reduce((a, x, k) => a + x * right[k], 0) / (2 * half);
    const t = 0.5 - rel.reduce((a, x, k) => a + x * up[k], 0) / (2 * half);
    const z = depth01(p, c, d, half);
    assert.ok(z > 0 && z < 1);
    const q = framePoint(s, t, z, c, d, half);
    for (let k = 0; k < 3; k++) assert.ok(near(q[k], p[k], 1e-9));
  }
});

test('atlas layout: sizes, mip levels stop at 4-pixel cells, bad input refused', () => {
  assert.deepEqual(atlasLayout({ grid: 8, cell: 128, ss: 2 }), { grid: 8, cell: 128, ss: 2, atlasPx: 1024, renderPx: 2048, levels: 6 });
  assert.equal(atlasLayout({ grid: 12, cell: 256, ss: 1 }).atlasPx, 3072);
  assert.equal(atlasLayout({ grid: 12, cell: 256, ss: 1 }).levels, 7);
  assert.deepEqual(cellRect(3, 5, 128), { x: 384, y: 640, w: 128, h: 128 });
  assert.throws(() => atlasLayout({ cell: 100 }));
  assert.throws(() => atlasLayout({ grid: 1 }));
  assert.throws(() => atlasLayout({ ss: 3 }));
  // the frame keeps a margin: the sphere's projection ends marginPx inside the cell
  const h = frameHalf(1, 128, 3);
  assert.ok(h > 1);
  assert.ok(near((1 / h) * 64, 61, 1e-9));
});

test('switch distance grows with the plant and shrinks with the cell size', () => {
  assert.ok(switchDistance(2, 128) > switchDistance(1, 128));
  assert.ok(switchDistance(1, 256) < switchDistance(1, 128));
  // one texel of a 1 m half frame over 128 px = 1.5 px of 1080 at 60 degrees
  const d = switchDistance(1, 128);
  const px = (2 * 1 * 1080) / (2 * d * Math.tan(Math.PI / 6)) / 128;
  assert.ok(near(px, 1.5, 1e-9));
});

test('species ids are file-safe and unique', () => {
  const taken = new Set();
  assert.equal(speciesId('Tall_grass_01_LOD0_instances', taken), 'tall_grass_01_lod0');
  assert.equal(speciesId('Tall grass 01 LOD0', taken), 'tall_grass_01_lod0_2');
  assert.equal(speciesId('../evil\\name', taken), 'evil_name');
  assert.equal(speciesId('', taken), 'species');
});

test('geometry -> plant space: the prototype maps to a pure translation, another placement to its relative transform', () => {
  const P = mat4FromTRS([5, 1, -2], [0, Math.sin(0.4), 0, Math.cos(0.4)], [0.01, 0.01, 0.01]);   // quantized-like scale
  const G = geometryToPlant(P);
  const p2w = mat4Mul(P, invert4(G));
  const I = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 5, 1, -2, 1];
  for (let k = 0; k < 16; k++) assert.ok(near(p2w[k], I[k], 1e-9), `element ${k}`);
  // a second placement rotated 90 degrees about Y: a plant-space point maps where the geometry does
  const W = mat4FromTRS([10, 0, 0], [0, Math.SQRT1_2, 0, Math.SQRT1_2], [0.02, 0.02, 0.02]);
  const geo = [30, 70, -10];
  const viaPlant = mat4Apply(mat4Mul(W, invert4(G)), mat4Apply(G, geo)), direct = mat4Apply(W, geo);
  for (let k = 0; k < 3; k++) assert.ok(near(viaPlant[k], direct[k], 1e-9));
});

test('bounding sphere holds every point', () => {
  const r = rng(4), pts = [];
  for (let i = 0; i < 300; i++) pts.push(r() * 3, r() * 5 - 1, r());
  const { center, radius } = boundingSphere(pts);
  for (let i = 0; i < pts.length; i += 3) assert.ok(Math.hypot(pts[i] - center[0], pts[i + 1] - center[1], pts[i + 2] - center[2]) <= radius + 1e-12);
});

test('dilation fills the empty texels from the silhouette, stays inside its cell, leaves the alpha alone', () => {
  const size = 16, cell = 8, d = new Uint8Array(size * size * 4);
  const put = (x, y, rgba) => d.set(rgba, (y * size + x) * 4);
  put(3, 3, [200, 100, 50, 255]);        // cell (0, 0)
  put(12, 4, [10, 220, 30, 255]);        // cell (1, 0)
  const alpha = Array.from({ length: size * size }, (_, i) => d[i * 4 + 3]);
  dilateCells(d, d, size, cell);
  for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) {
    const i = (y * size + x) * 4;
    assert.equal(d[i + 3], alpha[y * size + x], 'alpha unchanged');
    if (y < 8) assert.deepEqual([...d.subarray(i, i + 3)], x < 8 ? [200, 100, 50] : [10, 220, 30], `texel ${x},${y} from its own cell`);
  }
  // limited rings + a flat fill beyond
  const e = new Uint8Array(size * size * 4);
  e.set([200, 100, 50, 255], (3 * size + 3) * 4);
  dilateCells(e, e, size, cell, { all: true, rings: 1, fill: [1, 2, 3, 4] });
  assert.deepEqual([...e.subarray((4 * size + 4) * 4, (4 * size + 4) * 4 + 4)], [200, 100, 50, 255], 'ring 1 copies the neighbour (all channels)');
  assert.deepEqual([...e.subarray((7 * size + 7) * 4, (7 * size + 7) * 4 + 4)], [1, 2, 3, 4], 'beyond the rings: the flat fill');
});

test('normal downsample is weighted by coverage; box mips fall back to the plain mean on empty blocks', () => {
  const w = 4, h = 2, data = new Uint8Array(w * h * 4), cov = new Uint8Array(w * h * 4);
  // block 0: one covered texel (normal up) among three empty ones carrying garbage
  data.set([128, 255, 128, 10], 0); cov[3] = 255;
  data.set([0, 0, 0, 0], 4); data.set([0, 0, 0, 0], 16); data.set([0, 0, 0, 0], 20);
  const out = downsampleWeighted(data, cov, w, h, 2);
  assert.deepEqual([...out.subarray(0, 4)], [128, 255, 128, 10]);
  assert.deepEqual([...out.subarray(4, 8)], [128, 128, 255, 128], 'no coverage: a flat up-facing default');
  const plain = boxDown({ data: new Uint8Array([0, 0, 0, 0, 255, 255, 255, 255, 0, 0, 0, 0, 255, 255, 255, 255]), width: 2, height: 2 });
  assert.deepEqual([...plain.data], [128, 128, 128, 128]);
});

// an in-memory export: two identical palm meshes (one species), a grass mesh instanced 3x, a merged mesh and a rock
function sceneDoc() {
  const doc = new Document();
  const buf = doc.createBuffer();
  const leaf = doc.createMaterial('MI_Palm_2').setExtras({ wsWind: { amplitude_m: 0.03, speed: 1 } });
  const grassMat = doc.createMaterial('MI_Grass').setExtras({ wsWind: true });
  const rockMat = doc.createMaterial('MI_Rock');
  const prim = (mat, s = 1) => doc.createPrimitive().setMaterial(mat)
    .setAttribute('POSITION', doc.createAccessor().setType('VEC3').setBuffer(buf).setArray(new Float32Array([0, 0, 0, s, 0, 0, 0, 2 * s, 0, 0, 0, s])))
    .setIndices(doc.createAccessor().setType('SCALAR').setBuffer(buf).setArray(new Uint16Array([0, 1, 2, 0, 2, 3])));
  const palmA = doc.createMesh('Palm_A').addPrimitive(prim(leaf));
  const palmB = doc.createMesh('Palm_B').addPrimitive(prim(doc.createMaterial('MI_Palm_7').setExtras({ wsWind: true })));
  const grass = doc.createMesh('Grass_instances').addPrimitive(prim(grassMat, 0.5));
  const merged = doc.createMesh('merge_1').addPrimitive(prim(leaf, 3)).setExtras({ wsSources: 4 });
  const rock = doc.createMesh('Rock').addPrimitive(prim(rockMat, 2));
  const scene = doc.createScene();
  scene.addChild(doc.createNode('PalmA').setMesh(palmA).setTranslation([1, 0, 0]));
  scene.addChild(doc.createNode('PalmA2').setMesh(palmA).setTranslation([4, 0, 0]).setRotation([0, Math.SQRT1_2, 0, Math.SQRT1_2]));
  scene.addChild(doc.createNode('PalmB').setMesh(palmB).setTranslation([8, 0, 0]));
  const inst = doc.createExtension(EXTMeshGPUInstancing).createInstancedMesh()
    .setAttribute('TRANSLATION', doc.createAccessor().setType('VEC3').setBuffer(buf).setArray(new Float32Array([0, 0, 0, 2, 0, 0, 0, 0, 2])));
  scene.addChild(doc.createNode('Grass').setMesh(grass).setExtension('EXT_mesh_gpu_instancing', inst));
  scene.addChild(doc.createNode('Merged').setMesh(merged));
  scene.addChild(doc.createNode('Rock').setMesh(rock));
  return doc;
}

test('species: identical meshes group (material copy suffixes ignored), instances count, merged meshes and non-plants skipped', () => {
  assert.ok(isFoliageMaterial({ wsWind: false }, 'x') && isFoliageMaterial({}, 'MI_Imp_Palm') && !isFoliageMaterial({}, 'MI_Rock'));
  const sp = collectSpecies(sceneDoc());
  assert.equal(sp.length, 2);
  const palm = sp.find(s => s.meshNames.includes('Palm_A')), grass = sp.find(s => s.meshNames.includes('Grass_instances'));
  assert.deepEqual(palm.meshNames, ['Palm_A', 'Palm_B']);
  assert.deepEqual(palm.meshIndices, [0, 1]);
  assert.equal(palm.placements, 3);
  assert.equal(palm.triangles, 2);
  assert.deepEqual(palm.nodeIndices.sort(), [0, 1, 2]);
  assert.equal(grass.placements, 3);
  // plant space = world axes at the prototype's pivot: the prototype (PalmA, unrotated, at x = 1) needs no rotation
  assert.deepEqual(palm.g, [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]);
  assert.ok(near(palm.radius, Math.sqrt(1.5), 1e-9));   // box centre (0.5, 1, 0.5) to a corner point
  // the ranking: triangles x placements, then the order in the file
  assert.deepEqual(selectSpecies(sp, { maxSpecies: 1 }).map(s => s.meshNames[0]), ['Palm_A']);
  assert.equal(selectSpecies(sp, { minRadius: 0.7 }).length, 1);
});

test('impostors.json contract: every key the viewer relies on, and the checks catch a broken entry', () => {
  const layout = atlasLayout({ grid: 8, cell: 128, ss: 2 });
  const sp = collectSpecies(sceneDoc());
  sp.forEach((s, k) => { s.id = `s${k}`; });
  const entries = sp.map(s => speciesEntry(s, layout, { albedo: `impostors/${s.id}_albedo.ktx2`, normal: `impostors/${s.id}_normal.ktx2` }, { bytes: 1 }));
  const m = buildManifest(entries, layout, { source: 'scene.gltf' });
  assert.deepEqual(validateManifest(m), []);
  assert.equal(m.version, 1);
  assert.equal(m.layout, 'hemi-octahedral');
  assert.equal(m.alpha_cutoff, 0.5);
  const e = m.species[0];
  for (const k of ['id', 'albedo', 'normal', 'grid', 'cell_px', 'atlas_px', 'levels', 'center', 'radius', 'half', 'geometry_to_plant',
    'meshes', 'mesh_indices', 'nodes', 'materials', 'placements', 'triangles', 'switch_m']) assert.ok(k in e, `entry has ${k}`);
  assert.ok(e.half >= e.radius && e.switch_m > 0);
  assert.ok(JSON.parse(JSON.stringify(m)), 'plain JSON');
  const bad = JSON.parse(JSON.stringify(m));
  bad.species[0].atlas_px = 999; delete bad.species[1].geometry_to_plant; bad.species.push({ ...bad.species[0] });
  const errs = validateManifest(bad);
  assert.ok(errs.some(x => /atlas_px/.test(x)) && errs.some(x => /geometry_to_plant/.test(x)) && errs.some(x => /duplicate/.test(x)), errs.join('; '));
});
