// node --test tests/ : the Serre_GRP01 scale bug (2026-12-11, socket props 15-20 times too big in scene_c). Two nodes share
// one mesh of two primitives; the merge takes one primitive of each node (each merges with a neighbour), and each node keeps
// the other in a copy of the mesh. When the copies held the SAME primitive object, quantize() (meshopt) rescaled the first
// copy's node only: the second node drew its quantized [-1, 1] box. Checked with scale_check.mjs's world measure.
import test from 'node:test';
import assert from 'node:assert/strict';
import { Document } from '@gltf-transform/core';
import { meshopt } from '@gltf-transform/functions';
import { MeshoptEncoder } from 'meshoptimizer';
import { planMerge, applyMerge, unsharePrimitives } from '../merge_static.mjs';
import { measure, compare } from '../scale_check.mjs';

function scene() {
  const doc = new Document();
  const buf = doc.createBuffer(), sc = doc.createScene('scene');
  const acc = (type, arr) => doc.createAccessor().setBuffer(buf).setType(type).setArray(arr);
  const tri = (mat, s) => doc.createPrimitive().setMaterial(mat)
    .setAttribute('POSITION', acc('VEC3', new Float32Array([0, 0, 0, s, 0, 0, 0, 0, s])))
    .setIndices(acc('SCALAR', new Uint16Array([0, 2, 1])));
  const paint = doc.createMaterial('Car_paint'), plastic = doc.createMaterial('Plastic');
  // the socket: 10 cm, two materials, one mesh for both copies (dedup's work)
  const socket = doc.createMesh('PRISE').addPrimitive(tri(plastic, 0.1)).addPrimitive(tri(paint, 0.1));
  sc.addChild(doc.createNode('PRISE_1').setMesh(socket).setTranslation([1, 0, 1]));
  sc.addChild(doc.createNode('PRISE_2').setMesh(socket).setTranslation([5, 0, 1]).setScale([1.58, 1.58, 1.58]));
  // a plastic neighbour for each socket in its cell: the plastic primitives merge, the paint stays on the sockets
  sc.addChild(doc.createNode('N_1').setMesh(doc.createMesh('N_1').addPrimitive(tri(plastic, 0.2))).setTranslation([1.5, 0, 1]));
  sc.addChild(doc.createNode('N_2').setMesh(doc.createMesh('N_2').addPrimitive(tri(plastic, 0.2))).setTranslation([5.5, 0, 1]));
  return doc;
}

test('a partially merged shared mesh keeps every node at its scale through quantize', async () => {
  await MeshoptEncoder.ready;
  const doc = scene();
  const before = measure(doc);
  const plan = planMerge(doc, { cellM: 4 });
  assert.equal(plan.groups.length, 2, 'one plastic group per cell');
  const { record } = applyMerge(doc, plan);
  assert.equal(record.partialNodes, 2);
  // no primitive in two meshes (the cause), the two sockets on one copy
  for (const m of doc.getRoot().listMeshes()) for (const p of m.listPrimitives())
    assert.equal(p.listParents().filter(q => q.propertyType === 'Mesh').length, 1);
  const n1 = doc.getRoot().listNodes().find(n => n.getName() === 'PRISE_1'), n2 = doc.getRoot().listNodes().find(n => n.getName() === 'PRISE_2');
  assert.equal(n1.getMesh(), n2.getMesh());
  assert.equal(unsharePrimitives(doc), 0);
  await doc.transform(meshopt({ encoder: MeshoptEncoder, level: 'medium', quantizePosition: 16 }));
  const { offenders, compared } = compare(before, measure(doc));
  assert.ok(compared.bounds >= 2, 'the sockets\' paint boxes are compared');
  assert.deepEqual(offenders, []);
});

test('unsharePrimitives: a primitive in two meshes gets a clone in the second', () => {
  const doc = new Document();
  const prim = doc.createPrimitive().setAttribute('POSITION', doc.createAccessor().setType('VEC3').setArray(new Float32Array(9)));
  const a = doc.createMesh('a').addPrimitive(prim), b = doc.createMesh('b').addPrimitive(prim);
  assert.equal(unsharePrimitives(doc), 1);
  assert.equal(a.listPrimitives()[0], prim);
  assert.notEqual(b.listPrimitives()[0], prim);
  assert.equal(b.listPrimitives()[0].getAttribute('POSITION'), prim.getAttribute('POSITION'));
});

// Blender's Classroom (2026-12-13): quantize() puts a skinned mesh's dequantisation into its inverse bind matrices, so
// node matrix x positions read the [-1, 1] box (a 0.85 m blind "became" 2 m). Skinned nodes are not measured.
test('a skinned mesh quantized by meshopt is not reported as resized', async () => {
  await MeshoptEncoder.ready;
  const doc = new Document();
  const buf = doc.createBuffer(), sc = doc.createScene('scene');
  const acc = (type, arr) => doc.createAccessor().setBuffer(buf).setType(type).setArray(arr);
  const blind = doc.createMaterial('MI_paintedBlind');
  const prim = doc.createPrimitive().setMaterial(blind)
    .setAttribute('POSITION', acc('VEC3', new Float32Array([0, 0, 0, 0.05, 0, 0, 0, 0, 0.85])))
    .setAttribute('JOINTS_0', acc('VEC4', new Uint16Array(12)))
    .setAttribute('WEIGHTS_0', acc('VEC4', new Float32Array([1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0])))
    .setIndices(acc('SCALAR', new Uint16Array([0, 1, 2])));
  const bone = doc.createNode('bone');
  const skin = doc.createSkin('rig').addJoint(bone)
    .setInverseBindMatrices(acc('MAT4', new Float32Array([1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1])));
  sc.addChild(bone);
  sc.addChild(doc.createNode('venitianBlind').setMesh(doc.createMesh('blind').addPrimitive(prim)).setSkin(skin)
    .setTranslation([3, 0, 1]));
  const before = measure(doc);
  assert.equal(before.skinned, 1);
  await doc.transform(meshopt({ encoder: MeshoptEncoder, level: 'medium', quantizePosition: 16 }));
  const after = measure(doc);
  assert.equal(after.skinned, 1);
  assert.deepEqual(compare(before, after).offenders, []);
});

test('a node that lost some same-material primitives to a merged mesh is not reported as resized (Classroom dustBin)', () => {
  const build = split => {
    const doc = new Document();
    const buf = doc.createBuffer(), sc = doc.createScene('scene');
    const acc = (type, arr) => doc.createAccessor().setBuffer(buf).setType(type).setArray(arr);
    const paper = doc.createMaterial('paper');
    const tri = x => doc.createPrimitive().setMaterial(paper)
      .setAttribute('POSITION', acc('VEC3', new Float32Array([x, 0, 0, x + 0.1, 0, 0, x, 0, 0.1])))
      .setIndices(acc('SCALAR', new Uint16Array([0, 2, 1])));
    const bin = doc.createMesh('SM_bin').addPrimitive(tri(0));
    if (!split) bin.addPrimitive(tri(0.2));
    sc.addChild(doc.createNode('dustBin').setMesh(bin));
    if (split) sc.addChild(doc.createNode('merged_cell').setMesh(doc.createMesh('M').addPrimitive(tri(0.2))));
    return doc;
  };
  const { offenders, compared } = compare(measure(build(false)), measure(build(true)));
  assert.deepEqual(offenders, [], 'the paper area is the same, only its node changed');
  assert.equal(compared.bounds, 0, 'the half-emptied node is left to the area measure');
});
