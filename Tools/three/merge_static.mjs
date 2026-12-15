// Draw-call merge at compress time (compress.mjs, after the instancing pass): static mesh nodes that share a material,
// a lightmap TEXTURE and its UV channel, and a grid cell of cellM metres become ONE mesh in world space. Serre_GRP01:
// 3,485 mesh nodes, 723 after instancing, still one draw call per primitive each (1,039).
// Each source node's lightmap entry (coordinateScaleBias, lightmapScale / Add, and the directional lightmapScale1 /
// Add1 when present) goes PER VERTEX: _LM_SB, _LM_SCALE, _LM_ADD (_LM_SCALE1, _LM_ADD1), vec4 each, the same names as
// the instancing pass's per-instance attributes; viewer/lightmap.js reads both the same way. The merged node keeps the
// first source's EPIC_lightmap_textures entry for the texture and its texCoord only.
// Left alone: instanced, skinned, morphed or animated nodes (or under an animated node), grabbables and their
// descendants (variants.json "grabbable", node names, as viewer/grab.js), variant targets (variants.json "groups"
// targets, material names, as viewer/variants.js: exact or "<name>_" prefix), BLEND materials (sorted per object),
// mirror-like materials (viewer/mirrors.js looks for one flat mesh), non-triangle primitives, JOINTS / WEIGHTS.
// Light layers (viewer/light_layers.js): a layer's entries are per node (extras.wsKey) and per instance; a merged mesh
// has neither, so with layers (layeredKeys: the keys a layer index lists, or true = every keyed node) the lightmapped
// nodes they cover are kept apart. A merged lightmapped node lists its sources' keys (extras.wsMergedKeys) only to show
// what it holds. Every merged mesh carries extras.wsSources = its source count (texture_policy.mjs weighs it by that).
// A node with several primitives may be merged in part: the rest stays on the node (a copy of its mesh).
// Pure on a glTF-Transform Document: planMerge() decides, applyMerge() rewrites (tests/merge_static.test.mjs).
import { SH_DC } from './viewer/lightmap_decode.js';   // coef1()'s default for a 3-component lightmapAdd1's w
const LM = 'EPIC_lightmap_textures';
// extensions a merged node may drop or carry; any other one (and a camera) keeps the node apart
const KNOWN_EXT = new Set([LM, 'EXT_mesh_gpu_instancing']);
// shared geometry (a mesh drawn by several nodes, or vertices dedup() shares between primitives: one model under several
// materials) is stored once; merged, it is copied per use in world space. Only up to this many vertices per primitive
// is it merged when shared. Serre_GRP01, 6 m cells, geometry after meshopt: 0 -> 47 fewer draw calls for +1.2 MB,
// 1000 -> 159 for +2.4 MB, 3000 -> 191 for +4.9 MB, no limit -> 261 for +14.9 MB
const SHARED_MAX = 1000;
export const MERGE_DEFAULTS = { cellM: 8, maxVerts: 65536, sharedMaxVerts: SHARED_MAX };

// the variant options' material library (webship/gltf_scene.py material_library, the Blender add-on's swatches): nodes
// WS_MatLib_<n> that only carry a material to the viewer (viewer/material_library.js removes them at load). Never merged,
// instanced or culled: the viewer finds them by name, and their material must stay theirs
export const LIBRARY_PREFIX = 'WS_MatLib_';
export const isLibraryNode = n => String((n && n.getName && n.getName()) || '').startsWith(LIBRARY_PREFIX);
// the library's material names (compress.mjs pins them: a 1 cm swatch must not rank its textures as a tiny prop's)
export function libraryMaterialNames(doc) {
  const out = new Set();
  for (const n of doc.getRoot().listNodes()) {
    if (!isLibraryNode(n) || !n.getMesh()) continue;
    for (const p of n.getMesh().listPrimitives()) if (p.getMaterial() && p.getMaterial().getName()) out.add(p.getMaterial().getName());
  }
  return [...out];
}

// variants.json -> the names that must stay separate
export function variantsNamesOf(json) {
  const base = p => (p ? String(p).split('/').pop().split('.').pop() : null);
  const materials = [];
  for (const g of (json && json.groups) || []) for (const t of g.targets || []) if (base(t)) materials.push(base(t));
  return { materials, nodes: ((json && json.grabbable) || []).map(String) };
}

// grab.js: wildcards (* ?), case-insensitive, also against the name without a trailing copy number. GLTFLoader
// sanitises node names (PropertyBinding.sanitizeNodeName: spaces -> _, no [ ] . : /), so the glTF name is sanitised too
export const wildcard = p => new RegExp('^' + p.replace(/[.+^${}()|[\]\\]/g, '\\$&').replace(/\*/g, '.*').replace(/\?/g, '.') + '$', 'i');
export const sanitize = n => String(n || '').replace(/\s/g, '_').replace(/[[\].:/]/g, '');

export const isMirrorLike = m => m && m.getMetallicFactor() >= 0.9 && m.getRoughnessFactor() <= 0.15;
export const mul3 = (m, x, y, z, w) => [m[0] * x + m[4] * y + m[8] * z + m[12] * w, m[1] * x + m[5] * y + m[9] * z + m[13] * w,
  m[2] * x + m[6] * y + m[10] * z + m[14] * w];
const det3 = m => m[0] * (m[5] * m[10] - m[9] * m[6]) - m[4] * (m[1] * m[10] - m[9] * m[2]) + m[8] * (m[1] * m[6] - m[5] * m[2]);
// inverse transpose of the upper 3x3 (column-major 3x3 out), for normals under non-uniform scale
function normalMatrix(m) {
  const a = m[0], b = m[1], c = m[2], d = m[4], e = m[5], f = m[6], g = m[8], h = m[9], i = m[10];
  const A = e * i - f * h, B = -(d * i - f * g), C = d * h - e * g;
  const D = -(b * i - c * h), E = a * i - c * g, F = -(a * h - b * g);
  const G = b * f - c * e, H = -(a * f - c * d), I = a * e - b * d;
  const det = a * A + b * B + c * C;
  if (!det) return [1, 0, 0, 0, 1, 0, 0, 0, 1];
  // inverse = adj^T / det; its transpose = cofactor matrix / det (columns: A B C, D E F, G H I)
  return [A / det, B / det, C / det, D / det, E / det, F / det, G / det, H / det, I / det];
}
// an accessor's values as floats (denormalised), tightly packed
function floats(acc) {
  const arr = acc.getArray();
  if (arr instanceof Float32Array && !acc.getNormalized()) return arr;
  const n = acc.getCount(), k = acc.getElementSize(), out = new Float32Array(n * k), el = [];
  for (let i = 0; i < n; i++) out.set(acc.getElement(i, el), i * k);
  return out;
}
const signature = prim => prim.listSemantics().map((s, i) => `${s}:${prim.listAttributes()[i].getType()}`).sort().join(',');

// sharedMaxVerts: see SHARED_MAX above (Infinity: merge shared meshes too).
// -> { cellM, groups: [{ cell: [ix, iy, iz], material, lmTexture, texCoord, directional, items: [{ node, prim, verts }],
//      verts }], skipped: { reason: count } } (only groups of 2+ primitives, each under maxVerts)
export function planMerge(doc, { cellM = MERGE_DEFAULTS.cellM, variantsNames = null, maxVerts = MERGE_DEFAULTS.maxVerts,
                                 sharedMaxVerts = MERGE_DEFAULTS.sharedMaxVerts, layeredKeys = null } = {}) {
  const root = doc.getRoot();
  const skipped = {}, skip = r => { skipped[r] = (skipped[r] || 0) + 1; };
  if (!(cellM > 0)) return { cellM, groups: [], skipped };
  const grabRe = ((variantsNames && variantsNames.nodes) || []).map(wildcard);
  const grabbed = n => { const s = sanitize(n.getName()); return grabRe.some(r => r.test(s) || r.test(s.replace(/\d+$/, ''))); };
  const variantMats = (variantsNames && variantsNames.materials) || [];
  const variantTarget = m => !!m && variantMats.some(t => m.getName() === t || m.getName().startsWith(t + '_'));
  const animated = new Set();
  for (const a of root.listAnimations()) for (const ch of a.listChannels()) if (ch.getTargetNode()) animated.add(ch.getTargetNode());
  const ancestry = n => { const out = []; for (let p = n; p; p = p.getParentNode()) out.push(p); return out; };

  const byKey = new Map();
  for (const node of root.listNodes()) {
    const mesh = node.getMesh();
    if (!mesh) continue;
    if (isLibraryNode(node)) { skip('material library'); continue; }
    if (node.getSkin()) { skip('skinned'); continue; }
    if (node.getExtension('EXT_mesh_gpu_instancing')) { skip('instanced'); continue; }
    if (node.getCamera() || node.listExtensions().some(e => !KNOWN_EXT.has(e.extensionName))) { skip('other extension'); continue; }
    const up = ancestry(node);
    if (up.some(n => animated.has(n))) { skip('animated'); continue; }
    if (up.some(grabbed)) { skip('grabbable'); continue; }
    const lm = node.getExtension(LM);
    if (lm && !lm.getTexture()) { skip('lightmap without texture'); continue; }
    const key = lm && (node.getExtras() || {}).wsKey;
    if (lm && layeredKeys && (layeredKeys === true ? !!key : layeredKeys.has(key))) { skip('light layers'); continue; }
    const users = mesh.listParents().filter(p => p.propertyType === 'Node').length;
    const m = node.getWorldMatrix();
    // the node's world-bounds centre picks the cell: all its primitives land in the same one
    let lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
    for (const prim of mesh.listPrimitives()) {
      const pos = prim.getAttribute('POSITION'); if (!pos) continue;
      const mn = pos.getMin([]), mx = pos.getMax([]);
      for (let c = 0; c < 8; c++) {
        const w = mul3(m, c & 1 ? mx[0] : mn[0], c & 2 ? mx[1] : mn[1], c & 4 ? mx[2] : mn[2], 1);
        for (let k = 0; k < 3; k++) { lo[k] = Math.min(lo[k], w[k]); hi[k] = Math.max(hi[k], w[k]); }
      }
    }
    if (!isFinite(lo[0])) continue;
    // bigger than a cell (a 25 m wall): it would drag the merged mesh's bounds centre, where the viewer picks the
    // mesh's one probe and one SH irradiance
    if (Math.max(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]) > cellM) { skip('larger than the cell'); continue; }
    const cell = [0, 1, 2].map(k => Math.floor((lo[k] + hi[k]) / 2 / cellM));
    for (const prim of mesh.listPrimitives()) {
      const mat = prim.getMaterial();
      if (prim.getMode() !== 4) { skip('not triangles'); continue; }
      if (prim.listTargets().length) { skip('morph targets'); continue; }
      if (!prim.getAttribute('POSITION')) continue;
      // shared geometry: the mesh has other nodes, or its vertices other primitives (dedup: the same model under
      // another material, e.g. the car paints)
      const pos = prim.getAttribute('POSITION');
      if ((users > 1 || pos.listParents().filter(p => p.propertyType === 'Primitive').length > 1) && pos.getCount() > sharedMaxVerts) {
        skip('shared geometry over sharedMaxVerts'); continue;
      }
      if (prim.listSemantics().some(s => /^(JOINTS|WEIGHTS)_/.test(s))) { skip('joints / weights'); continue; }
      if (variantTarget(mat)) { skip('variant target'); continue; }
      if (mat && mat.getAlphaMode() === 'BLEND') { skip('blend material'); continue; }
      if (isMirrorLike(mat)) { skip('mirror-like material'); continue; }
      const texCoord = lm ? lm.getTextureInfo().getTexCoord() : -1;
      if (lm && !prim.getAttribute(`TEXCOORD_${texCoord}`)) { skip('no lightmap UVs'); continue; }
      const directional = !!(lm && lm.get('lightmapScale1') && lm.get('lightmapAdd1'));
      const lmTexture = lm ? lm.getTexture() : null;
      // the Quest set (webshipQuest): its texture is part of the group too, and its entry goes per vertex as _LMQ_*
      const q = lm && lm.get('quest') && lm.getQuestTexture ? lm.getQuestTexture() : null;
      const qDir = !!(q && lm.get('quest').lightmapScale1 && lm.get('quest').lightmapAdd1);
      const key = [cell.join('_'), mat ? mat.getName() + '#' + root.listMaterials().indexOf(mat) : '-',
        lmTexture ? root.listTextures().indexOf(lmTexture) : '-', q ? root.listTextures().indexOf(q) : '-', qDir,
        texCoord, directional, signature(prim)].join('|');
      if (!byKey.has(key)) byKey.set(key, { cell, material: mat, lmTexture, questTexture: q, questDirectional: qDir, texCoord, directional, items: [] });
      byKey.get(key).items.push({ node, prim, verts: prim.getAttribute('POSITION').getCount() });
    }
  }
  // split by maxVerts (greedy, in node order); a chunk of one primitive stays as it is
  const groups = [];
  for (const g of byKey.values()) {
    let chunk = [], verts = 0;
    const flush = () => { if (chunk.length > 1) groups.push({ ...g, items: chunk, verts }); chunk = []; verts = 0; };
    for (const it of g.items) {
      if (it.verts > maxVerts) { skip('over maxVerts'); continue; }
      if (verts + it.verts > maxVerts) flush();
      chunk.push(it); verts += it.verts;
    }
    flush();
  }
  return { cellM, groups, skipped };
}

// rewrites the document; returns the "merge" record for scene_c.json
export function applyMerge(doc, plan) {
  const root = doc.getRoot();
  const buf = root.listBuffers()[0] || doc.createBuffer();
  const meshNodes = () => root.listNodes().filter(n => n.getMesh());
  const drawCalls = () => meshNodes().reduce((s, n) => s + n.getMesh().listPrimitives().length, 0);
  const nodesBefore = meshNodes().length, primsBefore = drawCalls();
  const merged = new Map();                       // source node -> Set of its merged primitives
  const perCell = new Map(), byMaterial = new Map(), created = [];
  for (const g of plan.groups) {
    const total = g.items.reduce((s, it) => s + it.verts, 0);
    const sem = g.items[0].prim.listSemantics();
    const types = Object.fromEntries(sem.map(s => [s, g.items[0].prim.getAttribute(s).getType()]));
    const out = Object.fromEntries(sem.map(s => [s, new Float32Array(total * g.items[0].prim.getAttribute(s).getElementSize())]));
    const lmNames = g.lmTexture ? ['_LM_SB', '_LM_SCALE', '_LM_ADD', ...(g.directional ? ['_LM_SCALE1', '_LM_ADD1'] : []),
      ...(g.questTexture ? ['_LMQ_SB', '_LMQ_SCALE', '_LMQ_ADD', ...(g.questDirectional ? ['_LMQ_SCALE1', '_LMQ_ADD1'] : [])] : [])] : [];
    const lmOut = Object.fromEntries(lmNames.map(n => [n, new Float32Array(total * 4)]));
    const idx = [];
    let base = 0;
    for (const { node, prim, verts } of g.items) {
      const m = node.getWorldMatrix(), nm = normalMatrix(m), flip = det3(m) < 0;
      for (const s of sem) {
        const src = floats(prim.getAttribute(s)), dst = out[s], k = prim.getAttribute(s).getElementSize();
        if (s === 'POSITION') for (let i = 0; i < verts; i++) dst.set(mul3(m, src[i * 3], src[i * 3 + 1], src[i * 3 + 2], 1), (base + i) * 3);
        else if (s === 'NORMAL' || s === 'TANGENT') for (let i = 0; i < verts; i++) {
          const x = src[i * k], y = src[i * k + 1], z = src[i * k + 2];
          // normals: inverse transpose; tangents follow the surface (M); the bitangent sign w flips with a mirror
          const v = s === 'NORMAL' ? [nm[0] * x + nm[3] * y + nm[6] * z, nm[1] * x + nm[4] * y + nm[7] * z, nm[2] * x + nm[5] * y + nm[8] * z]
            : mul3(m, x, y, z, 0);
          const l = Math.hypot(v[0], v[1], v[2]) || 1;
          dst.set([v[0] / l, v[1] / l, v[2] / l], (base + i) * k);
          if (k === 4) dst[(base + i) * 4 + 3] = (src[i * 4 + 3] < 0 ? -1 : 1) * (flip ? -1 : 1);
        } else dst.set(src.subarray(0, verts * k), base * k);
      }
      if (g.lmTexture) {
        const l = node.getExtension(LM);
        const vals = { _LM_SB: l.get('coordinateScaleBias'), _LM_SCALE: l.get('lightmapScale'), _LM_ADD: l.get('lightmapAdd'),
          _LM_SCALE1: l.get('lightmapScale1'), _LM_ADD1: l.get('lightmapAdd1') };
        // a 3-component coefficient 1 (older exports): w as lightmap_decode.js coef1() reads it (scale 0, add SH_DC)
        if (g.directional) {
          vals._LM_SCALE1 = [...vals._LM_SCALE1.slice(0, 3), vals._LM_SCALE1.length > 3 ? vals._LM_SCALE1[3] : 0];
          vals._LM_ADD1 = [...vals._LM_ADD1.slice(0, 3), vals._LM_ADD1.length > 3 ? vals._LM_ADD1[3] : SH_DC];
        }
        const q = l.get('quest');
        if (g.questTexture && q) {
          Object.assign(vals, { _LMQ_SB: q.coordinateScaleBias, _LMQ_SCALE: q.lightmapScale, _LMQ_ADD: q.lightmapAdd });
          if (g.questDirectional) {
            vals._LMQ_SCALE1 = [...q.lightmapScale1.slice(0, 3), q.lightmapScale1.length > 3 ? q.lightmapScale1[3] : 0];
            vals._LMQ_ADD1 = [...q.lightmapAdd1.slice(0, 3), q.lightmapAdd1.length > 3 ? q.lightmapAdd1[3] : SH_DC];
          }
        }
        for (const n of lmNames) for (let i = 0; i < verts; i++) lmOut[n].set(vals[n], (base + i) * 4);
      }
      // indices: a negative determinant mirrors the triangle, the winding flips back (the merged node has none)
      const ind = prim.getIndices();
      const src = ind ? ind.getArray() : null, n = ind ? src.length : verts;
      for (let t = 0; t + 2 < n; t += 3) {
        const a = src ? src[t] : t, b = src ? src[t + 1] : t + 1, c = src ? src[t + 2] : t + 2;
        if (flip) idx.push(base + a, base + c, base + b); else idx.push(base + a, base + b, base + c);
      }
      if (!merged.has(node)) merged.set(node, new Set());
      merged.get(node).add(prim);
      base += verts;
    }
    const prim = doc.createPrimitive().setMaterial(g.material)
      .setIndices(doc.createAccessor().setType('SCALAR').setBuffer(buf).setArray(total > 65535 ? new Uint32Array(idx) : new Uint16Array(idx)));
    for (const s of sem) prim.setAttribute(s, doc.createAccessor().setType(types[s]).setBuffer(buf).setArray(out[s]));
    for (const n of lmNames) prim.setAttribute(n, doc.createAccessor().setType('VEC4').setBuffer(buf).setArray(lmOut[n]));
    const cellName = g.cell.join('_'), k = perCell.get(cellName) || 0;
    perCell.set(cellName, k + 1);
    const name = `merge_${cellName}_${k}`;
    const sources = new Set(g.items.map(it => it.node));
    const node = doc.createNode(name).setMesh(doc.createMesh(name).addPrimitive(prim).setExtras({ wsSources: sources.size }));
    if (g.lmTexture) {
      node.setExtension(LM, g.items[0].node.getExtension(LM));
      const keys = [...sources].map(n => (n.getExtras() || {}).wsKey).filter(Boolean);
      if (keys.length) node.setExtras({ wsMergedKeys: keys });
    }
    // under the root of the scene(s) holding the first source (world space: identity transform)
    let top = g.items[0].node; while (top.getParentNode()) top = top.getParentNode();
    const scenes = root.listScenes().filter(sc => sc.listChildren().includes(top));
    for (const sc of scenes.length ? scenes : root.listScenes().slice(0, 1)) sc.addChild(node);
    created.push(node);
    const mn = g.material ? g.material.getName() : '(none)', bm = byMaterial.get(mn) || { sources: 0, meshes: 0 };
    bm.sources += g.items.length; bm.meshes++; byMaterial.set(mn, bm);
  }
  // the sources: gone when all their primitives went, else they keep the rest in a copy of the mesh (it may be shared
  // with nodes that weren't merged). The copy holds CLONES of the rest primitives, never the primitives themselves: a
  // primitive in two meshes is quantized once (quantize() visits it with the first mesh, rescales that mesh's nodes,
  // then finds it already 16-bit under the second mesh and leaves that mesh's nodes at scale 1), so every node of the
  // other mesh drew its quantized [-1, 1] box: Serre_GRP01's socket props 15-20 times too big. Nodes that shared a
  // mesh and lost the same primitives share one copy (they stay one mesh, as before the merge).
  let removed = 0, partial = 0;
  const copies = new Map();                       // mesh -> Map(rest key -> copy)
  for (const [node, prims] of merged) {
    const mesh = node.getMesh(), all = mesh.listPrimitives(), rest = all.filter(p => !prims.has(p));
    if (rest.length) {
      const restKey = rest.map(p => all.indexOf(p)).join(',');
      if (!copies.has(mesh)) copies.set(mesh, new Map());
      let copy = copies.get(mesh).get(restKey);
      if (!copy) {
        copy = doc.createMesh(mesh.getName()).setExtras({ ...mesh.getExtras() });
        for (const p of rest) copy.addPrimitive(p.clone());
        copies.get(mesh).set(restKey, copy);
      }
      node.setMesh(copy); partial++;
    } else if (node.listChildren().length) { node.setMesh(null); node.setExtension(LM, null); removed++; }
    else { node.dispose(); removed++; }
  }
  for (const mesh of root.listMeshes()) if (!mesh.listParents().some(p => p.propertyType === 'Node')) mesh.dispose();
  const record = {
    cell_m: plan.cellM, cells: perCell.size, mergedMeshes: created.length, sourceNodes: merged.size, removedNodes: removed,
    partialNodes: partial, nodesBefore, nodesAfter: meshNodes().length, drawCallsBefore: primsBefore, drawCallsAfter: drawCalls(),
    skipped: plan.skipped,
    byMaterial: Object.fromEntries([...byMaterial].sort((a, b) => b[1].sources - a[1].sources).slice(0, 10)),
  };
  return { record, created };
}

// a primitive must belong to ONE mesh before quantize() (see the partial merge above: a shared primitive is quantized
// with its first mesh only, and the other meshes' nodes keep the wrong scale). applyMerge() no longer shares one; this
// is the guard before meshopt in compress.mjs, for any later step that might: every mesh after the first gets a clone
// (the accessors stay shared, quantize() clones them per primitive). -> how many primitives were cloned
export function unsharePrimitives(doc) {
  let n = 0;
  for (const mesh of doc.getRoot().listMeshes()) for (const prim of mesh.listPrimitives()) {
    const owners = prim.listParents().filter(p => p.propertyType === 'Mesh');
    if (owners.length < 2 || owners[0] === mesh) continue;
    mesh.swap(prim, prim.clone()); n++;
  }
  return n;
}
