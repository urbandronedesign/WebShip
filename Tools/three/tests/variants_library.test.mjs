// node --test tests/ : the variant options' material library. viewer/material_library.js takeLibrary (the WS_MatLib_
// swatches leave the scene, their materials are kept), viewer/variants.js variantModel (options resolved among the scene's
// materials then the library's, "(n/a)" only for what neither has, the default option, the targets' slots keep their
// lightmap entries), and the compress side: merge_static.mjs / cull_small.mjs leave the swatches alone, their materials
// are listed for pinning.
import test from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from 'three';
import { Document } from '@gltf-transform/core';
import { takeLibrary, isLibraryObject, LIBRARY_PREFIX } from '../viewer/material_library.js';
import { variantModel } from '../viewer/variants.js';
import { planMerge, isLibraryNode, libraryMaterialNames, LIBRARY_PREFIX as MERGE_PREFIX } from '../merge_static.mjs';
import { applyCull } from '../cull_small.mjs';

const mat = name => Object.assign(new THREE.MeshStandardMaterial(), { name });
const mesh = (name, m) => Object.assign(new THREE.Mesh(new THREE.BufferGeometry(), m), { name });

test('one prefix: the viewer and compress agree with the exporters (WS_MatLib_)', () => {
  assert.equal(LIBRARY_PREFIX, 'WS_MatLib_');
  assert.equal(MERGE_PREFIX, LIBRARY_PREFIX);
});

test('takeLibrary: swatches removed (plain mesh nodes and a group with primitives), materials kept once, scene untouched', () => {
  const root = new THREE.Group();
  const floor = mesh('SM_Floor', mat('MI_Floor'));
  const marble = mat('MI_Marble'), linen = mat('M_Fabric');
  const s0 = mesh('WS_MatLib_0', marble);
  const s1 = new THREE.Group(); s1.name = 'WS_MatLib_1';
  s1.add(mesh('WS_MatLib_1_0', linen), mesh('WS_MatLib_1_1', marble));      // a multi-primitive node: a group of meshes
  root.add(floor, s0, s1);
  const lib = takeLibrary(root);
  assert.deepEqual(lib.map(m => m.name), ['MI_Marble', 'M_Fabric']);
  assert.deepEqual(root.children.map(o => o.name), ['SM_Floor']);
  let left = 0; root.traverse(o => { if (isLibraryObject(o)) left++; });
  assert.equal(left, 0, 'nothing named WS_MatLib_ is left to draw, capture or shadow');
  assert.deepEqual(takeLibrary(new THREE.Group()), []);
  assert.deepEqual(takeLibrary(null), []);
});

// entries as lightmap.js applyEpicLightmaps makes them: one per standard-material slot, with the slot's lightmap
function entries() {
  const floorM = mat('MI_M_Floor_0_TwoSided'), wallM = mat('MI_Wall'), sofaM = mat('MI_Sofa_SM_Sofa'), wood = mat('MI_Wood');
  const lm = { lightmapScale: [1, 1, 1, 1] }, tex = new THREE.Texture();
  const e = (name, src, lmIndex) => ({ mesh: mesh(name, src), slot: 0, src, tex, lm, lmIndex });
  return [e('SM_Floor', floorM, 0), e('SM_Floor2', floorM, 1), e('SM_Wall', wallM, 2), e('SM_Sofa', sofaM, 3), e('SM_Shelf', wood, 4)];
}
const DATA = { groups: [
  { name: 'Floor', targets: ['/Game/B/MI_M_Floor_0_TwoSided.MI_M_Floor_0_TwoSided'], default: 2,
    options: [{ name: 'Oak', material: null }, { name: 'Wood', material: '/Game/B/MI_Wood.MI_Wood' },
              { name: 'Marble', material: '/Game/B/MI_Marble.MI_Marble' }, { name: 'Linen', material: '/Game/B/M_Fabric.M_Fabric' }] },
  { name: 'Sofa', targets: ['/Game/A/MI_Sofa.MI_Sofa'], options: [{ name: 'Original', material: null }, { name: 'Linen', material: '/Game/A/M_Fabric.M_Fabric' }] },
  { name: 'Ghost', targets: ['/Game/A/M_None.M_None'], options: [{ name: 'Original', material: null }, { name: 'Wood', material: '/Game/B/MI_Wood.MI_Wood' }] },
] };

test('variantModel: options from the scene, then the library; n/a only when neither has it; default by its source index', () => {
  const ent = entries();
  const lib = [mat('MI_Marble')];
  const m = variantModel(DATA, ent, lib);
  assert.deepEqual(m.map(g => g.name), ['Floor'], 'Sofa has only the original left, Ghost wears nothing: both hidden');
  const floor = m[0];
  assert.deepEqual(floor.slots.map(e => e.mesh.name), ['SM_Floor', 'SM_Floor2']);
  assert.deepEqual(floor.options.map(o => o.name), ['Oak', 'Wood', 'Marble']);
  assert.equal(floor.options[1].material, ent[4].src, 'a material the scene wears');
  assert.equal(floor.options[2].material, lib[0], 'a material only the library carries');
  assert.equal(floor.initial, 2, 'default 2 (Marble) is option 2 of those kept');
  // without the library the Marble option is n/a: it is filtered, and the default falls back to the first
  const bare = variantModel(DATA, entries(), []);
  assert.deepEqual(bare[0].options.map(o => o.name), ['Oak', 'Wood']);
  assert.equal(bare[0].initial, 0);
  // the author's view keeps n/a options and groups with no mesh
  const all = variantModel(DATA, entries(), [], { showUnavailable: true });
  assert.deepEqual(all.map(g => g.name), ['Floor', 'Sofa', 'Ghost']);
  assert.equal(all[0].options[3].material, null);
  assert.equal(all[0].initial, 0, 'a default whose material is n/a is not selected');
  // the library makes the Sofa's Linen available: the per-mesh named target (MI_Sofa_SM_Sofa) matches MI_Sofa
  const withLinen = variantModel(DATA, entries(), [mat('M_Fabric')]);
  assert.deepEqual(withLinen.map(g => g.name), ['Floor', 'Sofa']);
  assert.deepEqual(withLinen[1].slots.map(e => e.mesh.name), ['SM_Sofa']);
});

test('variantModel: a swap keeps the slot entry (lightmap texture, entry, index): only the source material changes', () => {
  const ent = entries();
  const m = variantModel(DATA, ent, [mat('MI_Marble')]);
  const slot = m[0].slots[0], before = { tex: slot.tex, lm: slot.lm, lmIndex: slot.lmIndex };
  // what createVariants.select does to an entry before remaking the material through ctx.make(e.src, e.tex, e.lm, e.lmIndex, ...)
  slot.src = m[0].options[2].material;
  assert.equal(slot.src.name, 'MI_Marble');
  assert.deepEqual({ tex: slot.tex, lm: slot.lm, lmIndex: slot.lmIndex }, before);
  assert.equal(slot.orig.name, 'MI_M_Floor_0_TwoSided', 'the original stays reachable for "Oak"');
  // a second model over the same (swapped) entries still matches the targets by the original material
  assert.deepEqual(variantModel(DATA, ent, [])[0].slots.length, 2);
});

// compress side: two swatches (each its own material) beside two ordinary nodes of one material in one cell
function doc() {
  const d = new Document();
  const buf = d.createBuffer();
  const sc = d.createScene('scene');
  const acc = (type, arr) => d.createAccessor().setBuffer(buf).setType(type).setArray(arr);
  const tri = (name, m, t) => {
    const prim = d.createPrimitive().setMaterial(m)
      .setAttribute('POSITION', acc('VEC3', new Float32Array([0, 0, 0, 0.01, 0, 0, 0, 0, 0.01])))
      .setIndices(acc('SCALAR', new Uint16Array([0, 2, 1])));
    const n = d.createNode(name).setMesh(d.createMesh(name).addPrimitive(prim)).setTranslation(t);
    sc.addChild(n);
    return n;
  };
  const a = d.createMaterial('M_Prop'), lib0 = d.createMaterial('MI_Marble'), lib1 = d.createMaterial('M_Fabric');
  tri('Prop1', a, [0, 0, 0]); tri('Prop2', a, [1, 0, 0]);
  tri('WS_MatLib_0', lib0, [0, 0, 0]); tri('WS_MatLib_1', lib1, [0, 0, 0]); tri('WS_MatLib_2', a, [0, 0, 0]);
  return d;
}

test('compress: swatches are never merged or culled, and their materials are listed for pinning', () => {
  const d = doc();
  assert.ok(isLibraryNode(d.getRoot().listNodes().find(n => n.getName() === 'WS_MatLib_0')));
  assert.ok(!isLibraryNode(d.getRoot().listNodes().find(n => n.getName() === 'Prop1')));
  const plan = planMerge(d, { cellM: 8 });
  assert.equal(plan.skipped['material library'], 3);
  assert.ok(plan.groups.every(g => g.items.every(it => !it.node.getName().startsWith('WS_MatLib_'))));
  assert.deepEqual(plan.groups.map(g => g.items.map(it => it.node.getName())), [['Prop1', 'Prop2']]);
  const r = applyCull(d, { smallM: 0.35, distanceM: 12 });
  assert.equal(r.skipped['material library'], 3);
  assert.ok(r.nodes.every(x => !x.node.getName().startsWith('WS_MatLib_')));
  assert.deepEqual(libraryMaterialNames(d).sort(), ['MI_Marble', 'M_Fabric', 'M_Prop'].sort());
});
