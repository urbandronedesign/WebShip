// node --test tests/ : viewer/instance_clusters.js, the spatial clusters of one InstancedMesh (Docs/VEGETATION.md plan item
// 7: per-cluster culling and impostor switching). Every instance in exactly one cluster, the bounds hold their members'
// whole boxes, every per-instance attribute follows its instance; also on a real three InstancedMesh.
import test from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from 'three';
import { clusterInstances, clusterInstancedMesh, transformBox, mul4, CLUSTER_DEFAULTS } from '../viewer/instance_clusters.js';

const rng = seed => () => { seed = (seed * 1664525 + 1013904223) >>> 0; return seed / 2 ** 32; };

// n grass-like instances over a 48 x 56 m floor (Serre's grass spread): random yaw and scale, pivot on the floor
function field(n, seed = 1) {
  const r = rng(seed), m = new THREE.Matrix4(), q = new THREE.Quaternion(), mats = new Float32Array(n * 16);
  const phase = new Float32Array(n), tint = new Uint8Array(n * 3);
  for (let i = 0; i < n; i++) {
    const s = 0.6 + r() * 0.8;
    q.setFromAxisAngle(new THREE.Vector3(0, 1, 0), r() * Math.PI * 2);
    m.compose(new THREE.Vector3(r() * 48, r() * 0.5, r() * 56), q, new THREE.Vector3(s, s, s));
    m.toArray(mats, i * 16);
    phase[i] = i * 0.5; tint[i * 3] = i % 256; tint[i * 3 + 1] = (i * 7) % 256; tint[i * 3 + 2] = 3;
  }
  return { mats, phase, tint };
}
const LOCAL = { min: [-0.5, 0, -0.5], max: [0.5, 1.2, 0.5] };

function checkPartition(clusters, n) {
  const seen = new Uint8Array(n);
  for (const c of clusters) for (const i of c.indices) { assert.equal(seen[i], 0, `instance ${i} in two clusters`); seen[i] = 1; }
  assert.equal(seen.reduce((a, b) => a + b, 0), n, 'every instance in a cluster');
}

test('kd clusters: a partition, at most maxInstances each, compact, ordered and deterministic', () => {
  const n = 508, { mats } = field(n);
  const cl = clusterInstances(n, mats, { maxInstances: 40, maxExtentM: 10, localBounds: LOCAL });
  checkPartition(cl, n);
  for (const c of cl) {
    assert.ok(c.indices.length <= 40, `cluster of ${c.indices.length}`);
    for (let k = 1; k < c.indices.length; k++) assert.ok(c.indices[k] > c.indices[k - 1], 'indices ascending');
    // pivot extent (the split criterion) within 10 m on x and z
    const xs = [...c.indices].map(i => mats[i * 16 + 12]), zs = [...c.indices].map(i => mats[i * 16 + 14]);
    assert.ok(Math.max(...xs) - Math.min(...xs) <= 10 + 1e-6 && Math.max(...zs) - Math.min(...zs) <= 10 + 1e-6);
  }
  for (let k = 1; k < cl.length; k++) assert.ok(cl[k].indices[0] > cl[k - 1].indices[0], 'clusters ordered by first index');
  assert.ok(cl.length >= Math.ceil(n / 40) && cl.length < n / 4, `${cl.length} clusters`);
  const again = clusterInstances(n, mats, { maxInstances: 40, maxExtentM: 10, localBounds: LOCAL });
  assert.deepEqual(again.map(c => [...c.indices]), cl.map(c => [...c.indices]));
});

test('bounds hold every member box (local bounds under the instance and base matrices); the sphere holds the box', () => {
  const n = 300, { mats } = field(n, 5);
  const base = new THREE.Matrix4().compose(new THREE.Vector3(100, 80, 200), new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 1, 0), 0.7), new THREE.Vector3(1, 1, 1));
  const cl = clusterInstances(n, mats, { localBounds: LOCAL, baseMatrix: base.elements, maxInstances: 32 });
  checkPartition(cl, n);
  const im = new THREE.Matrix4(), box = new THREE.Box3();
  for (const c of cl) {
    const cb = new THREE.Box3(new THREE.Vector3(...c.bounds.min), new THREE.Vector3(...c.bounds.max)).expandByScalar(1e-4);
    for (const i of c.indices) {
      im.fromArray(mats, i * 16).premultiply(base);
      box.set(new THREE.Vector3(...LOCAL.min), new THREE.Vector3(...LOCAL.max)).applyMatrix4(im);
      assert.ok(cb.containsBox(box), `cluster box holds instance ${i}`);
    }
    const s = new THREE.Sphere(new THREE.Vector3(...c.center), c.radius + 1e-4);
    for (const corner of [c.bounds.min, c.bounds.max]) assert.ok(s.containsPoint(new THREE.Vector3(...corner)), 'the sphere holds the box');
  }
  // in world space: the base matrix moved them near (100, 80, 200)
  assert.ok(cl.every(c => c.bounds.min[1] > 79 && c.bounds.max[1] < 83));
});

test('per-instance attributes and matrices are carried by index, types kept', () => {
  const n = 200, { mats, phase, tint } = field(n, 9);
  const cl = clusterInstances(n, mats, { attributes: { aPhase: { array: phase, itemSize: 1 }, aTint: { array: tint, itemSize: 3 } }, maxInstances: 16 });
  checkPartition(cl, n);
  for (const c of cl) {
    assert.ok(c.attributes.aTint.array instanceof Uint8Array && c.attributes.aPhase.array instanceof Float32Array);
    assert.equal(c.attributes.aTint.itemSize, 3);
    c.indices.forEach((src, k) => {
      assert.equal(c.attributes.aPhase.array[k], phase[src]);
      assert.deepEqual([...c.attributes.aTint.array.subarray(k * 3, k * 3 + 3)], [...tint.subarray(src * 3, src * 3 + 3)]);
      assert.deepEqual([...c.matrices.subarray(k * 16, k * 16 + 16)], [...mats.subarray(src * 16, src * 16 + 16)]);
    });
  }
});

test('grid clusters: one per occupied cell, members in their cell', () => {
  const n = 400, { mats } = field(n, 2);
  const cl = clusterInstances(n, mats, { method: 'grid', cellM: 8 });
  checkPartition(cl, n);
  for (const c of cl) {
    const keys = new Set([...c.indices].map(i => `${Math.floor(mats[i * 16 + 12] / 8)},${Math.floor(mats[i * 16 + 14] / 8)}`));
    assert.equal(keys.size, 1);
  }
  assert.ok(cl.length <= 6 * 7);
});

test('edge cases: no instances, one instance, all on one spot', () => {
  assert.deepEqual(clusterInstances(0, new Float32Array(0)), []);
  const one = clusterInstances(1, new THREE.Matrix4().makeTranslation(1, 2, 3).toArray());
  assert.equal(one.length, 1);
  assert.deepEqual(one[0].bounds, { min: [1, 2, 3], max: [1, 2, 3] });
  const same = new Float32Array(100 * 16);
  for (let i = 0; i < 100; i++) new THREE.Matrix4().makeTranslation(5, 0, 5).toArray(same, i * 16);
  const cl = clusterInstances(100, same, { maxInstances: 10 });
  checkPartition(cl, 100);                                  // nothing to split along: kept as one, not an endless loop
  assert.equal(cl.length, 1);
});

test('helpers: transformBox and mul4 agree with three', () => {
  const a = new THREE.Matrix4().compose(new THREE.Vector3(1, 2, 3), new THREE.Quaternion(0.1, 0.5, 0.2, 0.8).normalize(), new THREE.Vector3(2, 1, 3));
  const b = new THREE.Matrix4().makeRotationX(0.4).setPosition(-3, 0, 1);
  const p = mul4(a.elements, b.elements), q = a.clone().multiply(b).elements;
  for (let k = 0; k < 16; k++) assert.ok(Math.abs(p[k] - q[k]) < 1e-12);
  const tb = transformBox([-1, 0, -1], [1, 2, 1], a.elements);
  const box = new THREE.Box3(new THREE.Vector3(-1, 0, -1), new THREE.Vector3(1, 2, 1)).applyMatrix4(a);
  for (let k = 0; k < 3; k++) { assert.ok(Math.abs(tb.min[k] - box.min.getComponent(k)) < 1e-9); assert.ok(Math.abs(tb.max[k] - box.max.getComponent(k)) < 1e-9); }
});

test('a three InstancedMesh: instanced attributes and instanceColor found and carried, world bounds from matrixWorld', () => {
  const n = 120, { mats, phase } = field(n, 4);
  const geo = new THREE.BoxGeometry(1, 1.2, 1).translate(0, 0.6, 0);
  geo.setAttribute('aPhase', new THREE.InstancedBufferAttribute(phase, 1));
  geo.computeBoundingBox();
  const mesh = new THREE.InstancedMesh(geo, new THREE.MeshBasicMaterial(), n);
  mesh.instanceMatrix.array.set(mats);
  for (let i = 0; i < n; i++) mesh.setColorAt(i, new THREE.Color(i / n, 0, 1 - i / n));
  mesh.position.set(0, 10, 0);
  mesh.updateMatrixWorld(true);
  const cl = clusterInstancedMesh(mesh, { maxInstances: CLUSTER_DEFAULTS.maxInstances });
  checkPartition(cl, n);
  for (const c of cl) {
    assert.ok('aPhase' in c.attributes && 'instanceColor' in c.attributes);
    assert.ok(!('position' in c.attributes), 'per-vertex attributes are not per-instance');
    c.indices.forEach((src, k) => {
      assert.equal(c.attributes.aPhase.array[k], phase[src]);
      assert.equal(c.attributes.instanceColor.array[k * 3], mesh.instanceColor.array[src * 3]);
    });
    assert.ok(c.bounds.min[1] >= 10 - 1e-6, 'the mesh offset applied');
  }
});
