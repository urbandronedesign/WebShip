// Scale check of a compressed scene against the scene it was compressed from (the guard compress.mjs lacked: Serre_GRP01
// shipped socket props 15-20 times too big and two plates at a third of their size, with every other step green).
//   node Tools/three/scale_check.mjs <Project> [--glb <file>] [--src <file>] [--tol 0.01]
// reads <Project>/WebShip/three/scene.glb (the file compress.mjs reads; --src scene_raw.glb works too: same geometry, the
// denoiser only rewrites lightmap pixels, but a scene_raw.glb can outlive a later export when the denoise step is off) and
// scene_c/scene.gltf (or --glb: a single file, relative to the three/ folder or absolute). Two measures:
//   bounds  every mesh node found by name in both, per material: the world box of the vertices its triangles USE (an
//           accessor's min / max covers every vertex, and a primitive that shares its vertices with another material's
//           primitive is compacted by quantize(), so min / max would report a size change that isn't one). Compared only
//           when both sides hold the same number of such nodes (a merged or instanced copy leaves the name: the area
//           measure covers it). A quantized mesh whose node had children moves to an unnamed child: it counts for the parent.
//           An instanced node maps its instances back to their names through extras.wsInstanceOf (lightmapped copies).
//   area    world-space triangle area per material over EVERYTHING (instances expanded, merged meshes included: their
//           names change, their material does not). Material names after dedup(): the source's identical materials are
//           folded the same way compress.mjs folds them, so a merged duplicate is not reported as lost.
// Prints the offenders and WEBSHIP_SCALECHECK PASS / FAIL (exit 0 / 1); export-all.ps1 fails the compress step on a FAIL.
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { NodeIO, PropertyType } from '@gltf-transform/core';
import { ALL_EXTENSIONS } from '@gltf-transform/extensions';
import { dedup } from '@gltf-transform/functions';
import { MeshoptDecoder } from 'meshoptimizer';
import { EpicLightmapTextures } from './epic_lightmaps.mjs';

export const SCALECHECK_DEFAULTS = { tol: 0.01, minExtentM: 0.002, minAreaM2: 1e-4 };

// column-major 4x4
const mul = (a, b) => {
  const o = new Array(16);
  for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++)
    o[c * 4 + r] = a[r] * b[c * 4] + a[4 + r] * b[c * 4 + 1] + a[8 + r] * b[c * 4 + 2] + a[12 + r] * b[c * 4 + 3];
  return o;
};
const trs = (t, q, s) => {
  const [x, y, z, w] = q, x2 = x + x, y2 = y + y, z2 = z + z;
  const xx = x * x2, xy = x * y2, xz = x * z2, yy = y * y2, yz = y * z2, zz = z * z2, wx = w * x2, wy = w * y2, wz = w * z2;
  return [(1 - (yy + zz)) * s[0], (xy + wz) * s[0], (xz - wy) * s[0], 0, (xy - wz) * s[1], (1 - (xx + zz)) * s[1], (yz + wx) * s[1], 0,
    (xz + wy) * s[2], (yz - wx) * s[2], (1 - (xx + yy)) * s[2], 0, t[0], t[1], t[2], 1];
};

// the node's placements in world space: its world matrix, times each instance's TRS when EXT_mesh_gpu_instancing
function placements(node) {
  const m = node.getWorldMatrix();
  const inst = node.getExtension('EXT_mesh_gpu_instancing');
  if (!inst) return [m];
  const T = inst.getAttribute('TRANSLATION'), R = inst.getAttribute('ROTATION'), S = inst.getAttribute('SCALE');
  const n = (T || R || S).getCount(), out = [];
  for (let i = 0; i < n; i++) {
    out.push(mul(m, trs(T ? T.getElement(i, []) : [0, 0, 0], R ? R.getElement(i, []) : [0, 0, 0, 1], S ? S.getElement(i, []) : [1, 1, 1])));
  }
  return out;
}

// the name a mesh node stands for: its own, or its parent's when quantize() moved the mesh to an unnamed child
const nameOf = node => node.getName() || (node.getParentNode() ? node.getParentNode().getName() : '') || '';
// "name#k" (extract_layer.mjs nodeKeys: the k-th repeat of a name) -> name
const baseKey = k => String(k).replace(/#\d+$/, '');

// -> { bounds: Map<"name|material", { count, tris, min, max }>, area: Map<material, m2>, triangles, skinned }
// Skinned nodes are left out (counted in "skinned"): their vertices are placed by the joints and inverse bind matrices,
// not by the node's matrix (glTF ignores it for a skinned mesh), and quantize() puts a skinned mesh's dequantisation INTO
// those matrices, so "node matrix x positions" reads the quantized [-1, 1] box. Blender's Classroom (2026-12-13): the
// rigged venetian blinds measured 0.85 m in scene.glb and exactly 2 m in scene_c, a FAIL with nothing changed on screen.
export function measure(doc) {
  const bounds = new Map(), area = new Map();
  let triangles = 0, skinned = 0;
  const posCache = new Map();
  const positions = acc => {                                 // denormalised floats (quantized accessors included)
    if (posCache.has(acc)) return posCache.get(acc);
    const n = acc.getCount(), out = new Float64Array(n * 3), el = [];
    for (let i = 0; i < n; i++) { acc.getElement(i, el); out[i * 3] = el[0]; out[i * 3 + 1] = el[1]; out[i * 3 + 2] = el[2]; }
    posCache.set(acc, out);
    return out;
  };
  for (const node of doc.getRoot().listNodes()) {
    const mesh = node.getMesh();
    if (!mesh) continue;
    if (node.getSkin()) { skinned++; continue; }
    const places = placements(node);
    const keys = node.getExtension('EXT_mesh_gpu_instancing')
      ? ((node.getExtras() || {}).wsInstanceOf || null)      // instances without names: area only
      : [nameOf(node)];
    // a node's count per key, once per node (not per primitive)
    const counted = new Set();
    for (const prim of mesh.listPrimitives()) {
      const pos = prim.getAttribute('POSITION');
      if (!pos) continue;
      const mat = prim.getMaterial() ? prim.getMaterial().getName() : '(none)';
      const P = positions(pos), ind = prim.getIndices(), I = ind ? ind.getArray() : null;
      const nIdx = I ? I.length : pos.getCount();
      const used = new Uint8Array(pos.getCount());
      for (let t = 0; t < nIdx; t++) used[I ? I[t] : t] = 1;
      const tri = prim.getMode() === 4;
      places.forEach((m, pi) => {
        // world positions of this placement
        const W = new Float64Array(P.length);
        for (let i = 0; i < P.length; i += 3) {
          const x = P[i], y = P[i + 1], z = P[i + 2];
          W[i] = m[0] * x + m[4] * y + m[8] * z + m[12];
          W[i + 1] = m[1] * x + m[5] * y + m[9] * z + m[13];
          W[i + 2] = m[2] * x + m[6] * y + m[10] * z + m[14];
        }
        if (tri) {
          let a2 = 0;
          for (let t = 0; t + 2 < nIdx; t += 3) {
            const a = (I ? I[t] : t) * 3, b = (I ? I[t + 1] : t + 1) * 3, c = (I ? I[t + 2] : t + 2) * 3;
            const ux = W[b] - W[a], uy = W[b + 1] - W[a + 1], uz = W[b + 2] - W[a + 2];
            const vx = W[c] - W[a], vy = W[c + 1] - W[a + 1], vz = W[c + 2] - W[a + 2];
            const cx = uy * vz - uz * vy, cy = uz * vx - ux * vz, cz = ux * vy - uy * vx;
            a2 += Math.sqrt(cx * cx + cy * cy + cz * cz);
          }
          area.set(mat, (area.get(mat) || 0) + a2 / 2);
          triangles += Math.floor(nIdx / 3);
        }
        if (!keys) return;
        const key = `${baseKey(keys[pi] ?? keys[0])}|${mat}`;
        const b = bounds.get(key) || { count: 0, tris: 0, min: [Infinity, Infinity, Infinity], max: [-Infinity, -Infinity, -Infinity] };
        for (let i = 0; i < used.length; i++) if (used[i]) for (let k = 0; k < 3; k++) {
          const v = W[i * 3 + k]; if (v < b.min[k]) b.min[k] = v; if (v > b.max[k]) b.max[k] = v;
        }
        b.tris += Math.floor(nIdx / 3);
        const ck = `${key}#${pi}`;
        if (!counted.has(ck)) { counted.add(ck); b.count++; }
        bounds.set(key, b);
      });
    }
  }
  return { bounds, area, triangles, skinned };
}

// src, out: measure() results -> { offenders: [{ kind, key, ... }], compared: { bounds, materials } }
export function compare(src, out, { tol = SCALECHECK_DEFAULTS.tol, minExtentM = SCALECHECK_DEFAULTS.minExtentM,
                                    minAreaM2 = SCALECHECK_DEFAULTS.minAreaM2 } = {}) {
  const offenders = [];
  let nb = 0;
  for (const [key, a] of src.bounds) {
    const b = out.bounds.get(key);
    if (!b || b.count !== a.count) continue;                 // merged / instanced away (area covers it)
    // a node that lost some of its triangles to a merged mesh (the merge's vertex cap takes a node's same-material
    // primitives only up to the cap: Blender's Classroom dustBin, 13 crumpled papers of which one stayed) has a smaller box
    // by construction: the area measure covers the geometry that moved
    if (b.tris !== a.tris) continue;
    nb++;
    const ea = [0, 1, 2].map(k => a.max[k] - a.min[k]), eb = [0, 1, 2].map(k => b.max[k] - b.min[k]);
    const size = Math.max(...ea, minExtentM / tol);           // tolerance: tol of the largest extent, at least minExtentM
    const bad = [0, 1, 2].some(k => Math.abs(ea[k] - eb[k]) > tol * size || Math.abs(a.min[k] - b.min[k]) > tol * size ||
                                    Math.abs(a.max[k] - b.max[k]) > tol * size);
    if (bad) {
      const ratio = Math.max(...eb) / (Math.max(...ea) || 1e-12);
      offenders.push({ kind: 'bounds', key, ratio: +ratio.toPrecision(4), src: ea.map(v => +v.toFixed(4)), out: eb.map(v => +v.toFixed(4)),
        shift: +Math.hypot(...[0, 1, 2].map(k => (a.min[k] + a.max[k] - b.min[k] - b.max[k]) / 2)).toFixed(4) });
    }
  }
  const mats = new Set([...src.area.keys(), ...out.area.keys()]);
  for (const m of mats) {
    const a = src.area.get(m) || 0, b = out.area.get(m) || 0;
    if (a < minAreaM2 && b < minAreaM2) continue;
    if (Math.abs(b - a) > tol * Math.max(a, b)) offenders.push({ kind: 'area', key: m, ratio: a ? +(b / a).toPrecision(4) : Infinity, src: +a.toFixed(4), out: +b.toFixed(4) });
  }
  return { offenders, compared: { bounds: nb, materials: mats.size } };
}

// fold the source's duplicate materials as compress.mjs's dedup() does (textures first: materials compare by reference)
export async function canonicalMaterials(doc) {
  await doc.transform(dedup({ propertyTypes: [PropertyType.TEXTURE, PropertyType.MATERIAL] }));
  return doc;
}

const isMain = process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);
if (isMain) {
  const args = process.argv.slice(2);
  const opt = (n, d) => { const i = args.indexOf('--' + n); return i >= 0 ? args[i + 1] : d; };
  const project = args[0];
  if (!project || project.startsWith('--')) { console.error('usage: node scale_check.mjs <Project> [--glb <file>] [--src <file>] [--tol 0.01]'); process.exit(2); }
  const dir = path.join(project, 'WebShip', 'three');
  const at = f => (path.isAbsolute(f) ? f : path.join(dir, f));
  const srcFile = at(opt('src', 'scene.glb'));
  const outFile = opt('glb', null) ? at(opt('glb')) : path.join(dir, 'scene_c', 'scene.gltf');
  const tol = Number(opt('tol', SCALECHECK_DEFAULTS.tol));
  for (const f of [srcFile, outFile]) if (!fs.existsSync(f)) { console.log(`WEBSHIP_SCALECHECK FAIL ${f} missing`); process.exit(1); }
  await MeshoptDecoder.ready;
  const io = new NodeIO().registerExtensions([EpicLightmapTextures, ...ALL_EXTENSIONS]).registerDependencies({ 'meshopt.decoder': MeshoptDecoder });
  const t0 = Date.now();
  const src = measure(await canonicalMaterials(await io.read(srcFile)));
  const out = measure(await io.read(outFile));
  const { offenders, compared } = compare(src, out, { tol });
  console.log(`scale check: ${path.basename(srcFile)} (${src.triangles} triangles) vs ${path.relative(dir, outFile)} (${out.triangles}); ` +
    `${compared.bounds} named node / material boxes, ${compared.materials} materials${src.skinned ? `, ${src.skinned} skinned nodes not measured` : ''}; tolerance ${(tol * 100).toFixed(1)} %; ${((Date.now() - t0) / 1000).toFixed(1)} s`);
  for (const o of offenders.slice(0, 40)) console.log(o.kind === 'bounds'
    ? `  bounds  ${o.key}: size x${o.ratio} (${o.src.join(' ')} m -> ${o.out.join(' ')} m), centre moved ${o.shift} m`
    : `  area    ${o.key}: x${o.ratio} (${o.src} -> ${o.out} m2)`);
  if (offenders.length > 40) console.log(`  ... ${offenders.length - 40} more`);
  const nb = offenders.filter(o => o.kind === 'bounds').length, na = offenders.length - nb;
  if (offenders.length) { console.log(`WEBSHIP_SCALECHECK FAIL ${nb} node boxes and ${na} materials changed size (tolerance ${(tol * 100).toFixed(1)} %)`); process.exit(1); }
  console.log(`WEBSHIP_SCALECHECK PASS ${compared.bounds} node boxes and ${compared.materials} materials within ${(tol * 100).toFixed(1)} %`);
}
