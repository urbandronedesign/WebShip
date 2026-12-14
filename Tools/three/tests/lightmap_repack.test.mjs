// node --test tests/ : lightmap_repack.mjs (Docs/PLAN_BLENDER_BAKE.md "L3 texel density"): a placement whose lightmap UV
// charts the light bake scaled apart gets the same per-chart map on its glTF lightmap UVs; charts found by box across
// primitives and split vertices; a shared mesh is copied for the node; a chart the bake does not know refuses the node.
import test from 'node:test';
import assert from 'node:assert/strict';
import { applyRepacks, meshCharts, pairCharts, readAccessor } from '../lightmap_repack.mjs';

// one mesh, two primitives: chart A (a quad, u 0.1..0.3, v 0.1..0.3) split over both primitives with duplicated
// vertices (Unreal splits at a material section), chart B (a quad, u 0.5..0.9, v 0.5..0.9) in the second one
function scene(nodes = 1) {
  const uv0 = [0.1, 0.1, 0.3, 0.1, 0.3, 0.3];                      // A, first triangle
  const uv1 = [0.1, 0.1, 0.3, 0.3, 0.1, 0.3, 0.5, 0.5, 0.9, 0.5, 0.9, 0.9, 0.5, 0.9];   // A's second triangle, then B
  const idx1 = [0, 1, 2, 3, 4, 5, 3, 5, 6];
  const pos0 = new Float32Array(9), pos1 = new Float32Array(21);
  const f32 = a => Buffer.from(new Float32Array(a).buffer);
  const u16 = a => { const b = Buffer.alloc(a.length * 2); a.forEach((v, i) => b.writeUInt16LE(v, 2 * i)); return b; };
  const parts = [f32(uv0), f32(uv1), Buffer.from(pos0.buffer), Buffer.from(pos1.buffer), u16(idx1), Buffer.alloc(2)];
  let at = 0; const bufferViews = [];
  for (const p of parts.slice(0, 5)) { bufferViews.push({ buffer: 0, byteOffset: at, byteLength: p.length }); at += p.length; }
  const bin = Buffer.concat(parts);
  const json = {
    buffers: [{ byteLength: bin.length }], bufferViews,
    accessors: [
      { bufferView: 0, componentType: 5126, count: 3, type: 'VEC2' }, { bufferView: 1, componentType: 5126, count: 7, type: 'VEC2' },
      { bufferView: 2, componentType: 5126, count: 3, type: 'VEC3' }, { bufferView: 3, componentType: 5126, count: 7, type: 'VEC3' },
      { bufferView: 4, componentType: 5123, count: 9, type: 'SCALAR' }],
    meshes: [{ name: 'ground', primitives: [{ attributes: { POSITION: 2, TEXCOORD_1: 0 } }, { attributes: { POSITION: 3, TEXCOORD_1: 1 }, indices: 4 }] }],
    nodes: Array.from({ length: nodes }, (_, i) => ({ name: `n${i}`, mesh: 0 })),
  };
  return { json, bin };
}
// the bake's charts (glTF convention): A grows 2 x and moves to the origin corner, B shrinks to a quarter
const charts = [{ box: [0.1, 0.1, 0.3, 0.3], s: 2, o: [-0.19, -0.19] }, { box: [0.5, 0.5, 0.9, 0.9], s: 0.25, o: [0.5, 0.5] }];

test('charts by equal UV corners, across primitives and split vertices', () => {
  const { json, bin } = scene();
  const mc = meshCharts(json, bin, 0, 1);
  assert.equal(mc.boxes.length, 2);
  const boxes = mc.boxes.map(b => b.map(v => +v.toFixed(5)));
  assert.deepEqual(boxes, [[0.1, 0.1, 0.3, 0.3], [0.5, 0.5, 0.9, 0.9]]);
  assert.deepEqual(pairCharts(mc.boxes, charts, 1e-4), [0, 1]);
  assert.deepEqual(pairCharts([[0.12, 0.12, 0.2, 0.2]], charts, 1e-4), [0], 'a piece of a chart takes the box containing it');
  assert.deepEqual(pairCharts([[0.95, 0.95, 0.99, 0.99]], charts, 1e-4), [-1]);
});

test('the node\'s lightmap UVs take the bake\'s per-chart map', () => {
  const { json, bin } = scene();
  const r = applyRepacks(json, bin, [{ node: 0, texCoord: 1, uv_repack: { charts, tol: 1e-4 } }]);
  assert.equal(r.rewritten, 1); assert.equal(r.failed.length, 0);
  assert.equal(r.json.buffers[0].byteLength, r.bin.length);
  const a = readAccessor(r.json, r.bin, r.json.meshes[0].primitives[0].attributes.TEXCOORD_1);
  const b = readAccessor(r.json, r.bin, r.json.meshes[0].primitives[1].attributes.TEXCOORD_1);
  const near = (x, y) => assert.ok(Math.abs(x - y) < 1e-6, `${x} vs ${y}`);
  near(a[0], 0.01); near(a[1], 0.01); near(a[2], 0.41); near(a[5], 0.41);          // A: 2 uv - 0.19
  near(b[6], 0.625); near(b[7], 0.625); near(b[10], 0.725); near(b[11], 0.725);    // B: uv / 4 + 0.5
  // the original accessors are untouched (another node may read them)
  assert.equal(readAccessor(r.json, r.bin, 0)[0], new Float32Array([0.1])[0]);
});

test('a mesh another node draws is copied for the repacked node', () => {
  const { json, bin } = scene(2);
  const r = applyRepacks(json, bin, [{ node: 1, texCoord: 1, uv_repack: { charts, tol: 1e-4 } }]);
  assert.equal(r.rewritten, 1);
  assert.equal(r.json.nodes[0].mesh, 0);
  assert.equal(r.json.nodes[1].mesh, 1);
  assert.equal(r.json.meshes[1].name, 'ground_l3');
  assert.equal(r.json.meshes[0].primitives[0].attributes.TEXCOORD_1, 0, 'the other node keeps the old layout');
  assert.notEqual(r.json.meshes[1].primitives[0].attributes.TEXCOORD_1, 0);
});

test('a chart the bake does not know refuses the node (nothing written)', () => {
  const { json, bin } = scene();
  const r = applyRepacks(json, bin, [{ node: 0, texCoord: 1, uv_repack: { charts: [charts[0]], tol: 1e-4 } }]);
  assert.equal(r.rewritten, 0);
  assert.equal(r.failed.length, 1);
  assert.match(r.failed[0].why, /1 of 2/);
  assert.equal(r.bin, bin);
});

test('nodes without uv_repack are left alone', () => {
  const { json, bin } = scene();
  const r = applyRepacks(json, bin, [{ node: 0, texCoord: 1 }]);
  assert.equal(r.rewritten, 0); assert.equal(r.failed.length, 0); assert.equal(r.bin, bin);
});
