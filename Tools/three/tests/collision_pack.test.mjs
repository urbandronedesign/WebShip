// node --test tests/ : collision_pack.mjs on a small collision.glb laid out as webship/collision_export.py writes it
// (two meshes "solid" / "walkable" sharing one float POSITION accessor, uint32 indices, nodes at the origin), read back
// the way the viewer reads it (GLTFLoader + MeshoptDecoder, then viewer/collision_load.js bakeCollider).
import test from 'node:test';
import assert from 'node:assert/strict';
import { Document, NodeIO } from '@gltf-transform/core';
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { MeshoptDecoder } from 'meshoptimizer';
import { packCollision, isPacked, glbJson } from '../collision_pack.mjs';
import { bakeCollider } from '../viewer/collision_load.js';

// a 40 x 30 m floor grid (walkable) plus a wall (solid only), offset far from the origin like a real map
async function rawGlb() {
  const P = [], solid = [], walk = [], N = 20, X0 = 120, Z0 = 230, Y0 = 80;
  for (let j = 0; j <= N; j++) for (let i = 0; i <= N; i++) P.push(X0 + 2 * i, Y0 + 0.01 * Math.sin(i + j), Z0 + 1.5 * j);
  for (let j = 0; j < N; j++) for (let i = 0; i < N; i++) {
    const a = j * (N + 1) + i, b = a + 1, c = a + N + 1, d = c + 1;
    solid.push(a, c, b, b, c, d); walk.push(a, c, b, b, c, d);      // facing +y
  }
  const w0 = P.length / 3;
  P.push(X0, Y0, Z0 - 1, X0 + 40, Y0, Z0 - 1, X0 + 40, Y0 + 3, Z0 - 1, X0, Y0 + 3, Z0 - 1);   // a wall 1 m before the floor (no shared corner)
  solid.push(w0, w0 + 1, w0 + 2, w0, w0 + 2, w0 + 3);
  const doc = new Document(), buf = doc.createBuffer(), sc = doc.createScene();
  const pos = doc.createAccessor().setType('VEC3').setArray(new Float32Array(P)).setBuffer(buf);
  for (const [name, idx] of [['solid', solid], ['walkable', walk]]) {
    const prim = doc.createPrimitive().setAttribute('POSITION', pos)
      .setIndices(doc.createAccessor().setType('SCALAR').setArray(new Uint32Array(idx)).setBuffer(buf));
    sc.addChild(doc.createNode(name).setMesh(doc.createMesh(name).addPrimitive(prim)));
  }
  return { bytes: await new NodeIO().writeBinary(doc), P, solid, walk };
}

async function load(bytes) {
  const g = await new GLTFLoader().setMeshoptDecoder(MeshoptDecoder)
    .parseAsync(bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength), '');
  bakeCollider(g.scene);
  const out = {};
  g.scene.traverse(o => { if (o.isMesh) out[o.name] = o; });
  return out;
}

test('collision pack: smaller, same triangles within the 16-bit step, walkable kept apart, world space after bakeCollider', async () => {
  const { bytes, P, solid, walk } = await rawGlb();
  const { bytes: packed, stats } = await packCollision(bytes);
  assert.ok(isPacked(glbJson(packed)) && !isPacked(glbJson(bytes)));
  assert.ok(packed.byteLength < bytes.byteLength / 2, `${packed.byteLength} vs ${bytes.byteLength}`);
  assert.equal(stats.solidTriangles, 20 * 20 * 2 + 2); assert.equal(stats.walkableTriangles, 800);
  assert.ok(stats.maxError_mm <= stats.step_mm / 2 + 1e-6, JSON.stringify(stats));
  const raw = await load(bytes), got = await load(packed);
  // one shared position buffer survives the round trip (the floor is not stored twice)
  assert.equal(got.solid.geometry.attributes.position, got.walkable.geometry.attributes.position);
  assert.equal(got.solid.geometry.attributes.position.array.constructor, Float32Array);
  assert.ok(got.solid.matrixWorld.equals(new THREE.Matrix4()), 'identity transforms after the bake');
  assert.equal(got.solid.geometry.index.count, raw.solid.geometry.index.count);
  // every packed vertex sits within half a step of a raw one
  const gp = got.solid.geometry.attributes.position, nearest = [];
  let worst = 0;
  for (let i = 0; i < gp.count; i++) {
    let best = Infinity, bj = -1;
    for (let j = 0; j < P.length; j += 3) {
      const d = Math.hypot(gp.getX(i) - P[j], gp.getY(i) - P[j + 1], gp.getZ(i) - P[j + 2]);
      if (d < best) { best = d; bj = j / 3; }
    }
    nearest.push(bj); worst = Math.max(worst, best);
  }
  // the same triangles: each packed one, through its vertices' nearest raw vertices, is one of the raw triangles
  const tri = (idx, map = i => i) => { const out = []; for (let t = 0; t < idx.length; t += 3) out.push([map(idx[t]), map(idx[t + 1]), map(idx[t + 2])].sort((x, y) => x - y).join()); return out.sort(); };
  assert.deepEqual(tri(got.solid.geometry.index.array, i => nearest[i]), tri(solid));
  assert.deepEqual(tri(got.walkable.geometry.index.array, i => nearest[i]), tri(walk));
  // half a step per axis (maxError_mm is per axis), plus float32 rounding of a world coordinate near 250 m
  assert.ok(worst * 1000 <= Math.sqrt(3) * stats.step_mm / 2 + 0.05, `worst ${worst * 1000} mm`);
  // the walkable triangles are exactly the floor, the wall stays solid-only
  const wy = new Set(); const wp = got.walkable.geometry, wi = wp.index;
  for (let t = 0; t < wi.count; t++) wy.add(Math.round(wp.attributes.position.getY(wi.getX(t))));
  assert.deepEqual([...wy], [80]);
  assert.equal(got.walkable.geometry.index.count / 3, 800);
});

test('collision pack: refuses a file that is not the exporter layout', async () => {
  const doc = new Document(), buf = doc.createBuffer();
  const pos = doc.createAccessor().setType('VEC3').setArray(new Float32Array(9)).setBuffer(buf);
  doc.createScene().addChild(doc.createNode('solid').setMesh(doc.createMesh('solid').addPrimitive(doc.createPrimitive().setAttribute('POSITION', pos))));
  await assert.rejects(packCollision(await new NodeIO().writeBinary(doc)), /"solid" and "walkable"/);
});

test('bakeCollider leaves a raw export (float, nodes at the origin) as it is', async () => {
  const { bytes } = await rawGlb();
  const before = await new GLTFLoader().parseAsync(bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength), '');
  let attr; before.scene.traverse(o => { if (o.isMesh && o.name === 'solid') attr = o.geometry.attributes.position; });
  bakeCollider(before.scene);
  let after; before.scene.traverse(o => { if (o.isMesh && o.name === 'solid') after = o.geometry.attributes.position; });
  assert.equal(after, attr);
});
