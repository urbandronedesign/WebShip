// node --test tests/ : distance culling of small props (Phase 2, C3): cull_small.mjs on an in-memory scene (which nodes
// get extras.wsCullDistance, which are left alone) and viewer/lod.js (the THREE.LOD wrapping, the shadow-state gate).
import test from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from 'three';
import { Document } from '@gltf-transform/core';
import { EXTMeshGPUInstancing } from '@gltf-transform/extensions';
import { EpicLightmapTextures, EpicLightmap } from '../epic_lightmaps.mjs';
import { applyCull, sizeClassOf, CULL_DEFAULTS } from '../cull_small.mjs';
import { variantsNamesOf } from '../merge_static.mjs';
import { installLod, shadowState, cullDistanceOf } from '../viewer/lod.js';

// a box of `size` metres per side at `t`, optionally scaled
function build() {
  const doc = new Document();
  const buf = doc.createBuffer();
  doc.createExtension(EpicLightmapTextures);
  const sc = doc.createScene('scene');
  const mat = doc.createMaterial('M_Prop');
  const acc = (type, arr) => doc.createAccessor().setBuffer(buf).setType(type).setArray(arr);
  const box = (name, size, { t = [0, 0, 0], s = [1, 1, 1], material = mat, parent = sc } = {}) => {
    const h = size / 2;
    const prim = doc.createPrimitive().setMaterial(material)
      .setAttribute('POSITION', acc('VEC3', new Float32Array([-h, -h, -h, h, h, h, h, -h, -h])))
      .setIndices(acc('SCALAR', new Uint16Array([0, 1, 2])));
    const node = doc.createNode(name).setMesh(doc.createMesh(name).addPrimitive(prim)).setTranslation(t).setScale(s);
    parent.addChild(node);
    return node;
  };
  return { doc, sc, mat, box };
}
const dist = n => (n.getExtras() || {}).wsCullDistance;

test('sizeClassOf: tiny / small / medium scale the distance, big and bad input are not small', () => {
  assert.deepEqual(sizeClassOf(0.05), { name: 'tiny', distance: 6 });
  assert.deepEqual(sizeClassOf(0.15), { name: 'small', distance: 9 });
  assert.deepEqual(sizeClassOf(0.30), { name: 'medium', distance: 12 });
  assert.equal(sizeClassOf(0.35), null);                                   // at the limit is not under it
  assert.equal(sizeClassOf(2), null);
  assert.equal(sizeClassOf(0.1, { smallM: 0 }), null);
  assert.equal(sizeClassOf(0.1, { distanceM: 0 }), null);
  assert.equal(sizeClassOf(NaN), null);
  assert.deepEqual(sizeClassOf(0.8, { smallM: 1, distanceM: 20 }), { name: 'medium', distance: 20 });
});

test('applyCull: small static nodes get a distance by size class, big ones and the off switch do not', () => {
  const { doc, box } = build();
  const tiny = box('Tiny', 0.05), small = box('Small', 0.15), med = box('Med', 0.3), wall = box('Wall', 3);
  const scaled = box('ScaledUp', 0.1, { s: [10, 10, 10] });                // world size 1 m: not small
  const r = applyCull(doc);
  assert.deepEqual([dist(tiny), dist(small), dist(med)], [6, 9, 12]);
  assert.equal(dist(wall), undefined);
  assert.equal(dist(scaled), undefined);                                   // judged in WORLD space, not in the mesh
  assert.equal(r.culled, 3);
  assert.deepEqual(r.byClass, { tiny: 1, small: 1, medium: 1 });
  assert.equal(r.skipped['not small'], 2);
  // off
  const b = build(); const n = b.box('Tiny', 0.05);
  assert.equal(applyCull(b.doc, { distanceM: 0 }).culled, 0);
  assert.equal(dist(n), undefined);
  assert.equal(CULL_DEFAULTS.smallM, 0.35);
});

test('applyCull: grabbables (and their children), variant targets, mirrors, merged, instanced, animated, parents are kept', () => {
  const { doc, sc, box } = build();
  const variantMat = doc.createMaterial('M_Chair_Red'), mirrorMat = doc.createMaterial('M_Chrome').setMetallicFactor(1).setRoughnessFactor(0.05);
  const cup = box('SM_Cup2', 0.1), onTable = box('Plate', 0.15);
  const holder = box('SM_Tray', 0.3);                                       // grabbable parent... has a child anyway
  const inTray = box('Spoon', 0.1, { parent: holder });
  const chair = box('Chair', 0.1, { material: variantMat });
  const mirror = box('Mirror', 0.1, { material: mirrorMat });
  const merged = box('merge_0_0', 0.1); merged.getMesh().setExtras({ wsSources: 3 });
  const inst = box('Grass_instances', 0.1);
  const gi = doc.createExtension(EXTMeshGPUInstancing);
  inst.setExtension('EXT_mesh_gpu_instancing', gi.createInstancedMesh().setAttribute('TRANSLATION',
    doc.createAccessor().setType('VEC3').setArray(new Float32Array([0, 0, 0, 1, 0, 0]))));
  const anim = box('Spinner', 0.1);
  const ch = doc.createAnimationChannel().setTargetNode(anim).setTargetPath('rotation')
    .setSampler(doc.createAnimationSampler().setInput(doc.createAccessor().setType('SCALAR').setArray(new Float32Array([0, 1])))
      .setOutput(doc.createAccessor().setType('VEC4').setArray(new Float32Array([0, 0, 0, 1, 0, 0, 0, 1]))));
  doc.createAnimation('spin').addChannel(ch);
  const names = variantsNamesOf({ grabbable: ['SM_Cup*', 'SM_Tray'], groups: [{ targets: ['/Game/M/M_Chair'] }] });
  const r = applyCull(doc, { variantsNames: names });
  assert.equal(dist(cup), undefined);
  assert.equal(dist(holder), undefined);
  assert.equal(dist(inTray), undefined);                                    // under a grabbable
  assert.equal(dist(chair), undefined);                                     // variant target: "M_Chair_Red" under "M_Chair"
  assert.equal(dist(mirror), undefined);
  assert.equal(dist(merged), undefined);
  assert.equal(dist(inst), undefined);
  assert.equal(dist(anim), undefined);
  assert.equal(dist(onTable), 9);
  assert.ok(r.skipped.grabbable >= 2 && r.skipped['variant target'] === 1 && r.skipped.merged === 1 && r.skipped.instanced === 1);
  assert.equal(sc.listChildren().length, 8);
});

test('applyCull: light-layer keyed lightmapped nodes are kept; without layers a lightmapped small prop is culled', () => {
  const mk = () => {
    const { doc, box } = build();
    const tex = doc.createTexture('Lightmap_0').setMimeType('image/png').setImage(new Uint8Array(8));
    const lamp = box('Lamp', 0.2), vase = box('Vase', 0.2);
    for (const [n, key] of [[lamp, 'Lamp'], [vase, 'Vase']]) {
      n.setExtension('EPIC_lightmap_textures', new EpicLightmap(doc.getGraph(), 'lm' + key).setTexture(tex)).setExtras({ wsKey: key });
    }
    return { doc, lamp, vase };
  };
  let m = mk();
  assert.equal(applyCull(m.doc, { layeredKeys: new Set(['Lamp']) }).culled, 1);
  assert.equal(dist(m.lamp), undefined); assert.equal(dist(m.vase), 9);
  assert.equal((m.vase.getExtras()).wsKey, 'Vase');                        // existing extras survive
  m = mk();
  assert.equal(applyCull(m.doc, { layeredKeys: true }).culled, 0);
  m = mk();
  assert.equal(applyCull(m.doc).culled, 2);
});

test('shadowState: the cull waits for the frozen sun shadow map and never runs with live shadows', () => {
  assert.equal(shadowState({ enabled: false, autoUpdate: true, needsUpdate: false }), 'free');
  assert.equal(shadowState(null), 'free');
  assert.equal(shadowState({ enabled: true, autoUpdate: false, needsUpdate: true }), 'pending');
  assert.equal(shadowState({ enabled: true, autoUpdate: false, needsUpdate: false }), 'frozen');
  assert.equal(shadowState({ enabled: true, autoUpdate: true, needsUpdate: false }), 'live');
});

test('installLod: a wrapped object keeps its world transform, vanishes past its distance, returns with hysteresis', () => {
  const root = new THREE.Group(), pivot = new THREE.Group();
  pivot.position.set(10, 0, 0); root.add(pivot);
  const mk = (name, dist, x) => {
    const m = new THREE.Mesh(new THREE.BoxGeometry(0.1, 0.1, 0.1), new THREE.MeshBasicMaterial());
    m.name = name; m.position.set(x, 1, 2); m.rotation.y = 0.5; m.scale.setScalar(2);
    if (dist) m.userData.wsCullDistance = dist;
    pivot.add(m); return m;
  };
  const near = mk('Near', 6, 0), kept = mk('Kept', 0, 1), held = mk('Held', 6, 2);
  root.updateMatrixWorld(true);
  const before = near.matrixWorld.clone();
  const lod = installLod(root, { exclude: o => o === held });
  assert.equal(lod.total, 1);
  assert.ok(near.parent.isLOD && !kept.parent.isLOD && !held.parent.isLOD);
  assert.ok(near.matrixWorld.equals(before), 'the object is where it was');
  assert.equal(cullDistanceOf(near), 6);
  const cam = new THREE.PerspectiveCamera();
  const look = x => { cam.position.set(x, 1, 2); cam.updateMatrixWorld(true); if (near.parent.autoUpdate) near.parent.update(cam); return lod.culled(); };   // the renderer only updates autoUpdate LODs
  assert.equal(look(10 + 5), 0);                                           // 5 m away
  assert.equal(look(10 + 6.5), 1); assert.equal(near.visible, false);      // past 6 m
  assert.equal(look(10 + 5.8), 1);                                         // inside the hysteresis band: still gone
  assert.equal(look(10 + 5.2), 0); assert.equal(near.visible, true);       // back under 90 % of 6 m
  // hold: everything drawn, no updates (a scenario switch re-renders the shadow map and the probes); release: culled again
  look(10 + 6.5);
  lod.hold(true); assert.equal(lod.culled(), 0); assert.equal(near.visible, true);
  look(10 + 6.5); assert.equal(near.visible, true, 'held: the camera is ignored');
  lod.hold(false); assert.equal(look(10 + 6.5), 1);
  // already wrapped / instanced / skinned objects are not wrapped again
  assert.equal(installLod(root, { exclude: o => o === held }).total, 0);
});
