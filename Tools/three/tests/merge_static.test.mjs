// node --test tests/ : merge_static.mjs planMerge / applyMerge on a small in-memory scene, and the viewer's attribute
// detection (viewer/lightmap.js lmEntryAttributes).
// Six nodes, each one triangle (3 vertices): A1, A2 (material A, lightmap texture T, cell 0) and A3 (A + T, 20 m away:
// another cell), M (A + T, cell 0, mirrored: scale x -1), G (A + T, grabbable "SM_Cup*"), O (material B).
// Expected: groups {A1, A2, M} (cell 0) and nothing for A3 (alone in its cell); G and O kept apart.
import test from 'node:test';
import assert from 'node:assert/strict';
import { Document } from '@gltf-transform/core';
import { EpicLightmapTextures, EpicLightmap } from '../epic_lightmaps.mjs';
import { planMerge, applyMerge, variantsNamesOf } from '../merge_static.mjs';
import { lmEntryAttributes } from '../viewer/lightmap.js';
import { SH_DC } from '../viewer/lightmap_decode.js';

const LM = 'EPIC_lightmap_textures';

function scene() {
  const doc = new Document();
  const buf = doc.createBuffer();
  doc.createExtension(EpicLightmapTextures);
  const T = doc.createTexture('Lightmap_0').setMimeType('image/png').setImage(new Uint8Array(8));
  const matA = doc.createMaterial('M_Floor'), matB = doc.createMaterial('M_Other');
  const sc = doc.createScene('scene');
  const acc = (type, arr) => doc.createAccessor().setBuffer(buf).setType(type).setArray(arr);
  const tri = (name, mat, t, s = [1, 1, 1]) => {
    const prim = doc.createPrimitive().setMaterial(mat)
      .setAttribute('POSITION', acc('VEC3', new Float32Array([0, 0, 0, 1, 0, 0, 0, 0, 1])))
      .setAttribute('NORMAL', acc('VEC3', new Float32Array([0, 1, 0, 0, 1, 0, 0, 1, 0])))
      .setAttribute('TEXCOORD_0', acc('VEC2', new Float32Array([0, 0, 1, 0, 0, 1])))
      .setAttribute('TEXCOORD_1', acc('VEC2', new Float32Array([0, 0, 0.5, 0, 0, 0.5])))
      .setIndices(acc('SCALAR', new Uint16Array([0, 2, 1])));             // (0,0,0) (0,0,1) (1,0,0): faces +y
    const node = doc.createNode(name).setMesh(doc.createMesh(name).addPrimitive(prim)).setTranslation(t).setScale(s);
    sc.addChild(node);
    return node;
  };
  return { doc, T, matA, matB, tri };
}

function build() {
  const s = scene();
  const { doc, T, matA, matB, tri } = s;
  const entry = (i, directional = true) => {
    const p = new EpicLightmap(doc.getGraph(), `lm${i}`).setTexture(T);
    p.getTextureInfo().setTexCoord(1);
    p.set('coordinateScaleBias', [0.25, 0.25, 0.1 * i, 0.05 * i]);
    p.set('lightmapScale', [1 + i, 2 + i, 3 + i, 4 + i]);
    p.set('lightmapAdd', [-i, -0.5 * i, 0, 0.25 * i]);
    if (directional) { p.set('lightmapScale1', [i, i, i, i]); p.set('lightmapAdd1', [-i, -i, -i, -i]); }
    return p;
  };
  const nodes = {
    A1: tri('A1', matA, [1, 0, 1]), A2: tri('A2', matA, [3, 0, 2]), A3: tri('A3', matA, [21, 0, 1]),
    M: tri('M', matA, [5, 0, 5], [-1, 1, 1]), G: tri('SM_Cup2', matA, [2, 0, 6]), O: tri('O', matB, [4, 0, 4]),
  };
  Object.values(nodes).forEach((n, i) => { if (n.getName() !== 'O') n.setExtension(LM, entry(i + 1)); });
  return { ...s, nodes };
}

const variantsNames = variantsNamesOf({ grabbable: ['SM_Cup*'], groups: [{ name: 'Sofa', targets: ['/Game/M/MI_Sofa.MI_Sofa'] }] });

test('variantsNamesOf: material base names and the grabbable patterns', () => {
  assert.deepEqual(variantsNames, { materials: ['MI_Sofa'], nodes: ['SM_Cup*'] });
});

test('planMerge: one group per cell + material + lightmap texture; grabbable, other material and lone nodes kept', () => {
  const { doc } = build();
  const plan = planMerge(doc, { cellM: 8, variantsNames });
  assert.equal(plan.groups.length, 1);
  const g = plan.groups[0];
  assert.deepEqual(g.items.map(it => it.node.getName()), ['A1', 'A2', 'M']);
  assert.deepEqual(g.cell, [0, 0, 0]);
  assert.equal(g.texCoord, 1);
  assert.equal(g.directional, true);
  assert.equal(g.verts, 9);
  assert.equal(plan.skipped.grabbable, 1);
  // A3 is alone in cell (2, 0, 0); O alone with material B
  assert.ok(!plan.groups.some(x => x.items.some(it => ['A3', 'O', 'SM_Cup2'].includes(it.node.getName()))));
  // 0 disables
  assert.equal(planMerge(doc, { cellM: 0 }).groups.length, 0);
  // maxVerts below two triangles: nothing to merge
  assert.equal(planMerge(doc, { cellM: 8, variantsNames, maxVerts: 5 }).groups.length, 0);
  // shared geometry over sharedMaxVerts stays (A2 reusing A1's vertices: both kept, M alone in the cell)
  const { doc: d2, nodes: n2 } = build();
  n2.A2.getMesh().listPrimitives()[0].setAttribute('POSITION', n2.A1.getMesh().listPrimitives()[0].getAttribute('POSITION'));
  const p2 = planMerge(d2, { cellM: 8, variantsNames, sharedMaxVerts: 2 });
  assert.equal(p2.groups.length, 0);
  assert.equal(p2.skipped['shared geometry over sharedMaxVerts'], 2);
  assert.equal(planMerge(d2, { cellM: 8, variantsNames, sharedMaxVerts: 3 }).groups[0].items.length, 3);
  // light layers: the keyed lightmapped nodes stay apart (all of them with true, else those in the set)
  const { doc: d3, nodes: n3 } = build();
  n3.A1.setExtras({ wsKey: 'A1' }); n3.A2.setExtras({ wsKey: 'A2' }); n3.M.setExtras({ wsKey: 'M' });
  assert.equal(planMerge(d3, { cellM: 8, variantsNames, layeredKeys: true }).groups.length, 0);
  assert.deepEqual(planMerge(d3, { cellM: 8, variantsNames, layeredKeys: new Set(['M']) }).groups[0].items.map(it => it.node.getName()), ['A1', 'A2']);
  // a variant target material is never merged
  doc.getRoot().listMaterials()[0].setName('MI_Sofa_SM_Sofa');
  assert.equal(planMerge(doc, { cellM: 8, variantsNames: variantsNamesOf({ groups: [{ targets: ['MI_Sofa'] }] }) }).groups.length, 0);
});

test('applyMerge: world-space geometry, per-vertex lightmap entries, winding of the mirrored node, removed sources', () => {
  const { doc, nodes } = build();
  const entries = { A1: nodes.A1.getExtension(LM), A2: nodes.A2.getExtension(LM), M: nodes.M.getExtension(LM) };
  entries.M.set('lightmapScale1', [3, 3, 3]); entries.M.set('lightmapAdd1', [-3, -3, -3]);   // an older 3-component export
  const { record, created } = applyMerge(doc, planMerge(doc, { cellM: 8, variantsNames }));
  assert.equal(created.length, 1);
  const node = created[0];
  assert.equal(node.getName(), 'merge_0_0_0_0');
  assert.deepEqual(node.getTranslation(), [0, 0, 0]);
  assert.equal(node.getExtension(LM), entries.A1);                   // the first source's entry: texture + texCoord
  assert.deepEqual(node.getMesh().getExtras(), { wsSources: 3 });     // texture_policy.mjs weighs the mesh by it
  const names = doc.getRoot().listNodes().map(n => n.getName()).sort();
  assert.deepEqual(names, ['A3', 'O', 'SM_Cup2', 'merge_0_0_0_0']);
  assert.equal(record.nodesBefore, 6); assert.equal(record.nodesAfter, 4);
  assert.equal(record.drawCallsBefore, 6); assert.equal(record.drawCallsAfter, 4);
  assert.equal(record.sourceNodes, 3); assert.equal(record.removedNodes, 3); assert.equal(record.cells, 1);
  assert.deepEqual(record.byMaterial, { M_Floor: { sources: 3, meshes: 1 } });

  const prim = node.getMesh().listPrimitives()[0];
  const pos = prim.getAttribute('POSITION').getArray();
  assert.equal(prim.getAttribute('POSITION').getCount(), 9);
  assert.deepEqual([...pos.slice(0, 9)], [1, 0, 1, 2, 0, 1, 1, 0, 2]);   // A1 at (1, 0, 1)
  assert.deepEqual([...pos.slice(18, 27)], [5, 0, 5, 4, 0, 5, 5, 0, 6]); // M: x mirrored about 5
  assert.deepEqual([...prim.getAttribute('TEXCOORD_1').getArray().slice(0, 6)], [0, 0, 0.5, 0, 0, 0.5]);
  // per-vertex entries = each source's
  const vec = (name, v) => [...prim.getAttribute(name).getArray().slice(v * 4, v * 4 + 4)];
  const f32 = a => [...new Float32Array(a)];
  for (const [i, src] of [[0, 'A1'], [3, 'A2'], [6, 'M']]) for (let k = 0; k < 3; k++) {
    const l = entries[src];
    assert.deepEqual(vec('_LM_SB', i + k), f32(l.get('coordinateScaleBias')));
    assert.deepEqual(vec('_LM_SCALE', i + k), f32(l.get('lightmapScale')));
    assert.deepEqual(vec('_LM_ADD', i + k), f32(l.get('lightmapAdd')));
    const pad = (a, w) => (a.length > 3 ? a : [...a, w]);                // lightmap_decode.js coef1(): scale.w 0, add.w SH_DC
    assert.deepEqual(vec('_LM_SCALE1', i + k), f32(pad(l.get('lightmapScale1'), 0)));
    assert.deepEqual(vec('_LM_ADD1', i + k), f32(pad(l.get('lightmapAdd1'), SH_DC)));
  }
  // winding: every triangle's geometric normal points the way of its vertex normal (up), the mirrored one too
  const idx = prim.getIndices().getArray(), nrm = prim.getAttribute('NORMAL').getArray();
  assert.ok(idx instanceof Uint16Array);
  assert.deepEqual([...idx.slice(0, 3)], [0, 2, 1]);
  assert.deepEqual([...idx.slice(6, 9)], [6, 7, 8]);                      // M's triangle flipped
  for (let t = 0; t < idx.length; t += 3) {
    const p = k => [0, 1, 2].map(c => pos[idx[t + k] * 3 + c]);
    const [a, b, c] = [p(0), p(1), p(2)];
    const u = [b[0] - a[0], b[1] - a[1], b[2] - a[2]], v = [c[0] - a[0], c[1] - a[1], c[2] - a[2]];
    const ny = u[2] * v[0] - u[0] * v[2];
    assert.ok(ny * nrm[idx[t] * 3 + 1] > 0, `triangle ${t / 3} faces its normal`);
  }
});

test('applyMerge: a node with two primitives keeps the one that is not merged', () => {
  const { doc, nodes, matB } = build();
  const extra = nodes.A2.getMesh().listPrimitives()[0].clone().setMaterial(matB).setAttribute('TEXCOORD_1', null);
  nodes.A2.getMesh().addPrimitive(extra);
  nodes.A2.setExtension(LM, null);                                        // unlit: both of its primitives
  nodes.A1.setExtension(LM, null);
  nodes.M.setExtension(LM, null);
  nodes.A2.getMesh().setExtras({ tag: 1 });
  const plan = planMerge(doc, { cellM: 8, variantsNames });
  // unlit material A: A1, A2, M (signatures equal: POSITION, NORMAL, TEXCOORD_0, TEXCOORD_1); B: A2's extra + O
  const byMat = Object.fromEntries(plan.groups.map(g => [g.material.getName(), g.items.map(it => it.node.getName())]));
  assert.deepEqual(byMat.M_Floor, ['A1', 'A2', 'M']);
  assert.equal(byMat.M_Other, undefined);                                 // A2's extra lacks TEXCOORD_1: not O's signature
  const { record } = applyMerge(doc, plan);
  assert.equal(record.partialNodes, 1);
  assert.deepEqual(nodes.A2.getMesh().listPrimitives(), [extra]);
  assert.deepEqual(nodes.A2.getMesh().getExtras(), { tag: 1 });
  const merged = doc.getRoot().listNodes().find(n => n.getName().startsWith('merge_'));
  assert.equal(merged.getMesh().listPrimitives()[0].getAttribute('_LM_SB'), null);
});

test('viewer: lmEntryAttributes finds the per-instance names and GLTFLoader\'s lower-cased per-vertex names', () => {
  const has = names => n => names.includes(n);
  assert.equal(lmEntryAttributes(has(['position', 'uv1'])), null);
  assert.deepEqual(lmEntryAttributes(has(['_LM_SB', '_LM_SCALE', '_LM_ADD'])),
    { renames: [['_LM_SB', 'wsLmSB'], ['_LM_SCALE', 'wsLmScale'], ['_LM_ADD', 'wsLmAdd']], directional: false });
  assert.deepEqual(lmEntryAttributes(has(['_lm_sb', '_lm_scale', '_lm_add', '_lm_scale1', '_lm_add1'])), {
    renames: [['_lm_sb', 'wsLmSB'], ['_lm_scale', 'wsLmScale'], ['_lm_add', 'wsLmAdd'], ['_lm_scale1', 'wsLmScale1'], ['_lm_add1', 'wsLmAdd1']],
    directional: true });
  // already renamed (a second applyEpicLightmaps over the same geometry): nothing to rename, still per-attribute
  assert.deepEqual(lmEntryAttributes(has(['wsLmSB', 'wsLmScale', 'wsLmAdd'])), { renames: [], directional: false });
});

test('applyMerge: non-uniform mirrored scale, normals by the inverse transpose, tangent w flipped; uint32 above 65535', () => {
  const doc = new Document(), buf = doc.createBuffer(), sc = doc.createScene(), mat = doc.createMaterial('M');
  const acc = (type, arr) => doc.createAccessor().setBuffer(buf).setType(type).setArray(arr);
  const r = Math.SQRT1_2;
  const node = (name, t, s, verts = 3) => {
    const pos = new Float32Array(verts * 3), nrm = new Float32Array(verts * 3), tan = new Float32Array(verts * 4);
    for (let i = 0; i < verts; i++) {
      pos.set([i % 3 === 1 ? 0.5 : 0, i % 3 === 2 ? 0.5 : 0, (i % 3) * 0.1], i * 3);
      nrm.set([r, r, 0], i * 3); tan.set([r, -r, 0, 1], i * 4);
    }
    const prim = doc.createPrimitive().setMaterial(mat).setAttribute('POSITION', acc('VEC3', pos))
      .setAttribute('NORMAL', acc('VEC3', nrm)).setAttribute('TANGENT', acc('VEC4', tan))
      .setIndices(acc('SCALAR', new Uint32Array(Array.from({ length: verts - (verts % 3) }, (_, i) => i))));
    const n = doc.createNode(name).setMesh(doc.createMesh(name).addPrimitive(prim)).setTranslation(t).setScale(s);
    sc.addChild(n);
    return n;
  };
  node('P', [1, 1, 1], [1, 1, 1]); node('Q', [2, 1, 1], [-2, 1, 1]);
  let { created } = applyMerge(doc, planMerge(doc, { cellM: 8 }));
  const prim = created[0].getMesh().listPrimitives()[0];
  const near = (a, b) => a.every((v, i) => Math.abs(v - b[i]) < 1e-6);
  const n = prim.getAttribute('NORMAL').getArray(), tg = prim.getAttribute('TANGENT').getArray();
  const k = 1 / Math.hypot(0.5, 1), kt = 1 / Math.hypot(2, 1);
  assert.ok(near([...n.slice(0, 3)], [r, r, 0]));
  assert.ok(near([...n.slice(9, 12)], [-0.5 * k, k, 0]), `Q normal ${[...n.slice(9, 12)]}`);   // diag(-1/2, 1, 1) * n
  assert.ok(near([...tg.slice(12, 16)], [-2 * kt, -kt, 0, -1]), `Q tangent ${[...tg.slice(12, 16)]}`);
  assert.ok(near([...tg.slice(0, 4)], [r, -r, 0, 1]));
  assert.ok(prim.getIndices().getArray() instanceof Uint16Array);

  const d2 = new Document(), b2 = d2.createBuffer(), s2 = d2.createScene(), m2 = d2.createMaterial('M');
  for (const [name, x] of [['B1', 1], ['B2', 2]]) {
    const v = 40002, pos = new Float32Array(v * 3);
    for (let i = 0; i < v; i++) pos.set([(i % 100) / 100, Math.floor(i / 100) / 1000, 0], i * 3);
    const prim = d2.createPrimitive().setMaterial(m2)
      .setAttribute('POSITION', d2.createAccessor().setBuffer(b2).setType('VEC3').setArray(pos));
    s2.addChild(d2.createNode(name).setMesh(d2.createMesh(name).addPrimitive(prim)).setTranslation([x, 0, 0]));
  }
  ({ created } = applyMerge(d2, planMerge(d2, { cellM: 8, maxVerts: 100000 })));
  const p2 = created[0].getMesh().listPrimitives()[0];
  assert.equal(p2.getAttribute('POSITION').getCount(), 80004);
  assert.ok(p2.getIndices().getArray() instanceof Uint32Array);
  assert.equal(p2.getIndices().getCount(), 80004);
  assert.equal(Math.max(...p2.getIndices().getArray().slice(-3)), 80003);
});

test('planMerge: larger than the cell, other extensions / cameras kept apart; partial copy keeps the mesh extras', () => {
  const { doc, nodes } = build();
  nodes.A2.setScale([10, 1, 1]);                                          // 10 m wide: over an 8 m cell
  const plan = planMerge(doc, { cellM: 8, variantsNames });
  assert.equal(plan.skipped['larger than the cell'], 1);
  assert.deepEqual(plan.groups[0].items.map(it => it.node.getName()), ['A1', 'M']);
  nodes.M.setCamera(doc.createCamera('cam'));
  const p2 = planMerge(doc, { cellM: 8, variantsNames });
  assert.equal(p2.skipped['other extension'], 1);
  assert.equal(p2.groups.length, 0);
});
