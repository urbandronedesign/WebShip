// Packing of collision.glb (webship/collision_export.py writes it raw: float positions, uint32 indices) for the download:
// the viewer fetches it before anything else (viewer/main.js), and on Serre_GRP01 it was 37 MB of the first load.
// The collider needs positions only, so:
//   positions  quantized to 16 bits over ONE volume (KHR_mesh_quantization): the scene's bounds, one node transform
//              (translation + uniform scale) on both nodes. One volume, not one per mesh, because "solid" and "walkable"
//              share one vertex buffer (walkable is a subset of solid's triangles) and must keep sharing it: gltf-transform's
//              quantize() / reorder() clone a shared attribute per mesh, which stores the floor's vertices twice.
//              Step = the largest half side / 32767 (Serre: 53 m -> 1.6 mm; the walker's skin is 1 cm, collision_export's
//              own simplification tolerance is centimetres).
//   triangles  reordered for the vertex cache (meshopt reorderMesh on "solid"; "walkable" is re-derived from it in the
//              same order, so both index lists follow one vertex order), then EXT_meshopt_compression on every buffer.
// The viewer (viewer/collision_load.js bakeCollider) decodes it back to float positions in world space, so physics.js,
// reflections.js and the teleport code see what they saw before. An already packed file (EXT_meshopt_compression used)
// is left as it is: packing twice would quantize twice.
// Pure on bytes (packCollision) for tests/collision_pack.test.mjs; compress.mjs calls packCollisionFile().
import fs from 'node:fs';
import { NodeIO, Document } from '@gltf-transform/core';
import { EXTMeshoptCompression, KHRMeshQuantization } from '@gltf-transform/extensions';
import { MeshoptEncoder, MeshoptDecoder } from 'meshoptimizer';

const Q = 32767;

const io = () => new NodeIO().registerExtensions([EXTMeshoptCompression, KHRMeshQuantization])
  .registerDependencies({ 'meshopt.encoder': MeshoptEncoder, 'meshopt.decoder': MeshoptDecoder });

export function isPacked(json) {
  return (json.extensionsUsed || []).includes('EXT_meshopt_compression');
}

// glb bytes -> the glTF JSON chunk (no binary decode: enough to tell packed from raw)
export function glbJson(bytes) {
  const dv = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  if (dv.getUint32(0, true) !== 0x46546C67) throw new Error('not a .glb');
  const len = dv.getUint32(12, true);
  return JSON.parse(new TextDecoder().decode(bytes.subarray(20, 20 + len)));
}

// raw collision.glb bytes -> { bytes (packed .glb), stats }. Throws when the file is not the exporter's layout (meshes
// "solid" and "walkable" sharing one POSITION accessor) or when a walkable triangle is not one of solid's.
export async function packCollision(bytes) {
  await MeshoptEncoder.ready;
  const doc = await io().readBinary(bytes);
  const root = doc.getRoot();
  const prim = name => { const m = root.listMeshes().find(x => x.getName() === name); return m && m.listPrimitives()[0]; };
  const solid = prim('solid'), walk = prim('walkable');
  if (!solid || !walk) throw new Error('collision.glb needs the meshes "solid" and "walkable"');
  const posA = solid.getAttribute('POSITION');
  if (walk.getAttribute('POSITION') !== posA) throw new Error('"solid" and "walkable" do not share their positions');
  for (const n of root.listNodes()) {
    if (n.getMesh() && (n.getTranslation().some(v => v !== 0) || n.getScale().some(v => v !== 1) || n.getRotation()[3] !== 1 || n.getParentNode()))
      throw new Error(`node ${n.getName()} is not at the origin: collision.glb is expected in world space`);
  }
  const P = posA.getArray(), nv = posA.getCount();
  const sIdx = Uint32Array.from(solid.getIndices().getArray()), wIdx = walk.getIndices().getArray();
  // the walkable triangles by their vertex triple (rotation-free key: the reorder may rotate a triangle's corners)
  const key = (a, b, c) => { const m = Math.min(a, b, c); return m === a ? `${a},${b},${c}` : m === b ? `${b},${c},${a}` : `${c},${a},${b}`; };
  const walkSet = new Set();
  for (let i = 0; i < wIdx.length; i += 3) walkSet.add(key(wIdx[i], wIdx[i + 1], wIdx[i + 2]));
  const walkMark = new Uint8Array(sIdx.length / 3);
  let found = 0;
  for (let t = 0; t < walkMark.length; t++) if (walkSet.has(key(sIdx[3 * t], sIdx[3 * t + 1], sIdx[3 * t + 2]))) { walkMark[t] = 1; found++; }
  if (found < walkSet.size) throw new Error(`${walkSet.size - found} walkable triangles are not solid triangles`);
  // reorderMesh re-sorts the triangles in place (vertex-cache order) and returns old vertex -> new vertex; the walkable
  // mark follows each triangle through the remap (it stays the same three vertices), and walkable is then read off the
  // reordered solid list, so it shares solid's order too. A vertex past the largest index, or used by no triangle, is
  // dropped (remap shorter than the vertex count, or 0xffffffff).
  const before = sIdx.slice();
  const [remap0, unique] = MeshoptEncoder.reorderMesh(sIdx, true, true);
  const remap = i => (i < remap0.length ? remap0[i] : 0xffffffff);
  const walkKeys = new Set();
  for (let t = 0; t < walkMark.length; t++) if (walkMark[t]) walkKeys.add(key(remap(before[3 * t]), remap(before[3 * t + 1]), remap(before[3 * t + 2])));
  const wOut = [];
  for (let t = 0; t < sIdx.length / 3; t++) {
    const a = sIdx[3 * t], b = sIdx[3 * t + 1], c = sIdx[3 * t + 2];
    if (walkKeys.has(key(a, b, c))) wOut.push(a, b, c);
  }
  // positions in the new vertex order (vertices no triangle uses are dropped by the remap: 0xffffffff)
  const lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
  for (let i = 0; i < nv; i++) if (remap(i) !== 0xffffffff) for (let k = 0; k < 3; k++) { lo[k] = Math.min(lo[k], P[3 * i + k]); hi[k] = Math.max(hi[k], P[3 * i + k]); }
  const offset = [0, 1, 2].map(k => (lo[k] + hi[k]) / 2);
  const scale = Math.max(...[0, 1, 2].map(k => (hi[k] - lo[k]) / 2)) || 1;
  const q = new Int16Array(unique * 3);
  let err = 0;
  for (let i = 0; i < nv; i++) {
    const j = remap(i);
    if (j === 0xffffffff) continue;
    for (let k = 0; k < 3; k++) {
      const v = Math.round((P[3 * i + k] - offset[k]) / scale * Q);
      q[3 * j + k] = v;
      err = Math.max(err, Math.abs(v / Q * scale + offset[k] - P[3 * i + k]));
    }
  }
  // the packed document, written from scratch (nothing of the raw file but its asset / extras is needed)
  const out = new Document();
  out.getRoot().getAsset().generator = 'WebShip collision_pack';
  out.getRoot().setExtras(root.getExtras());
  const buf = out.createBuffer();
  const pos = out.createAccessor().setType('VEC3').setArray(q).setNormalized(true).setBuffer(buf);
  const scene = out.createScene();
  for (const [name, idx] of [['solid', sIdx], ['walkable', Uint32Array.from(wOut)]]) {
    const ind = out.createAccessor().setType('SCALAR').setArray(unique <= 65535 ? Uint16Array.from(idx) : idx).setBuffer(buf);
    const mesh = out.createMesh(name).addPrimitive(out.createPrimitive().setAttribute('POSITION', pos).setIndices(ind));
    scene.addChild(out.createNode(name).setMesh(mesh).setTranslation(offset).setScale([scale, scale, scale]));
  }
  out.createExtension(KHRMeshQuantization).setRequired(true);
  out.createExtension(EXTMeshoptCompression).setRequired(true)
    .setEncoderOptions({ method: EXTMeshoptCompression.EncoderMethod.QUANTIZE });
  const packed = await io().writeBinary(out);
  return { bytes: packed, stats: { rawBytes: bytes.byteLength, bytes: packed.byteLength, vertices: unique, verticesRaw: nv,
    solidTriangles: sIdx.length / 3, walkableTriangles: wOut.length / 3, scale, step_mm: +(scale / Q * 1000).toFixed(3), maxError_mm: +(err * 1000).toFixed(3) } };
}

// <dir>/collision.glb in place (and a "packed" record in collision.json). -> { skipped: reason } | stats
export async function packCollisionFile(glbPath, jsonPath) {
  if (!fs.existsSync(glbPath)) return { skipped: 'no collision.glb' };
  const raw = fs.readFileSync(glbPath);
  if (isPacked(glbJson(raw))) return { skipped: 'already packed' };
  const { bytes, stats } = await packCollision(new Uint8Array(raw.buffer, raw.byteOffset, raw.byteLength));
  fs.writeFileSync(glbPath, bytes);
  if (jsonPath && fs.existsSync(jsonPath)) {
    const j = JSON.parse(fs.readFileSync(jsonPath, 'utf8'));
    j.packed = { ...stats, by: 'Tools/three/collision_pack.mjs' };
    fs.writeFileSync(jsonPath, JSON.stringify(j, null, 2) + '\n');
  }
  return stats;
}
