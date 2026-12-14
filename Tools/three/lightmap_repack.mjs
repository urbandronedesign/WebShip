// L3 texel density (Docs/PLAN_BLENDER_BAKE.md, "L3 texel density"): a placement whose lightmap UV charts the light bake
// scaled apart (Tools/blender/webship_export/texel_density.py: the Pavilion's ground, whose garden chart held 1 % of its
// UV square next to a horizon ring of 79 %) was baked on the NEW layout, while Unreal's glTF still carries the layout
// the export wrote. This rewrites the node's lightmap UVs with the same per-chart map, so the tile holds what the node
// reads. The bake gives, per chart, its box in the ORIGINAL layout (glTF convention, v down) and uv' = s uv + o
// (bake.json placement `uv_repack`, passed through cyclesmaps.json by cyclesmaps.py match).
//
// Charts in the glTF: triangles sharing a corner of equal lightmap UV are one chart (union-find over every primitive of
// the mesh: a chart spans material sections, and Unreal splits vertices at normal / UV0 seams, which the UV key joins
// again). Each chart is paired with the bake's chart whose box equals its box within `tol` (a quarter texel at the
// layout's smallest resolution: charts are 2 texels apart there); a piece of a chart (Unreal dropped a degenerate
// triangle) takes the smallest box that contains it. A node whose charts cannot all be paired is NOT rewritten and is
// reported: the caller then gives it no Cycles lightmap (its tile was baked on the new layout).
//
// The new UVs go into a new float VEC2 accessor (a new buffer view at the end of the binary chunk). A mesh shared with
// another node is copied for this node first (its other users keep the old layout and their own tiles).

const COMP = { 5120: [Int8Array, 127], 5121: [Uint8Array, 255], 5122: [Int16Array, 32767], 5123: [Uint16Array, 65535],
  5125: [Uint32Array, 0], 5126: [Float32Array, 0] };
const NCOMP = { SCALAR: 1, VEC2: 2, VEC3: 3, VEC4: 4 };

// an accessor as a Float64Array (normalized integers scaled to 0..1), interleaved views handled
export function readAccessor(json, bin, index) {
  const a = json.accessors[index];
  const n = NCOMP[a.type], [T, norm] = COMP[a.componentType];
  const out = new Float64Array(a.count * n);
  if (a.bufferView === undefined) return out;
  const bv = json.bufferViews[a.bufferView];
  const base = (bv.byteOffset || 0) + (a.byteOffset || 0);
  const stride = bv.byteStride || T.BYTES_PER_ELEMENT * n;
  const dv = new DataView(bin.buffer, bin.byteOffset, bin.byteLength);
  const get = { 5120: (o) => dv.getInt8(o), 5121: (o) => dv.getUint8(o), 5122: (o) => dv.getInt16(o, true),
    5123: (o) => dv.getUint16(o, true), 5125: (o) => dv.getUint32(o, true), 5126: (o) => dv.getFloat32(o, true) }[a.componentType];
  for (let k = 0; k < a.count; k++) for (let c = 0; c < n; c++) {
    let v = get(base + k * stride + c * T.BYTES_PER_ELEMENT);
    if (a.normalized && norm) v = Math.max(v / norm, -1);
    out[k * n + c] = v;
  }
  return out;
}

// the triangles of a primitive (indices or 0..count-1); mode 4 only (null otherwise)
function triangles(json, bin, prim, count) {
  if ((prim.mode ?? 4) !== 4) return null;
  if (prim.indices === undefined) return Uint32Array.from({ length: count - (count % 3) }, (_, i) => i);
  return Uint32Array.from(readAccessor(json, bin, prim.indices));
}

// Charts of a mesh's lightmap channel: per primitive the UVs, triangles, and per vertex its chart; the charts' boxes
export function meshCharts(json, bin, meshIndex, texCoord, key = 1e-5) {
  const prims = json.meshes[meshIndex].primitives.map(pr => {
    const acc = pr.attributes[`TEXCOORD_${texCoord}`];
    if (acc === undefined) return null;
    const uv = readAccessor(json, bin, acc);
    return { pr, acc, uv, tri: triangles(json, bin, pr, uv.length / 2) };
  });
  if (prims.some(p => !p || !p.tri)) return null;
  // union-find over (primitive, triangle); a rounded UV key joins every triangle touching it
  const offs = []; let nT = 0;
  for (const p of prims) { offs.push(nT); nT += p.tri.length / 3; }
  const parent = Int32Array.from({ length: nT }, (_, i) => i);
  const find = x => { while (parent[x] !== x) { parent[x] = parent[parent[x]]; x = parent[x]; } return x; };
  const first = new Map();
  prims.forEach((p, pi) => {
    for (let t = 0; t < p.tri.length / 3; t++) for (let c = 0; c < 3; c++) {
      const v = p.tri[3 * t + c];
      const k = `${Math.round(p.uv[2 * v] / key)},${Math.round(p.uv[2 * v + 1] / key)}`;
      const T = offs[pi] + t;
      if (first.has(k)) { const a = find(T), b = find(first.get(k)); if (a !== b) parent[a] = b; } else first.set(k, T);
    }
  });
  const label = new Map(); const boxes = [];
  const triChart = new Int32Array(nT);
  for (let T = 0; T < nT; T++) {
    const r = find(T);
    if (!label.has(r)) { label.set(r, boxes.length); boxes.push([Infinity, Infinity, -Infinity, -Infinity]); }
    triChart[T] = label.get(r);
  }
  prims.forEach((p, pi) => {
    p.vChart = new Int32Array(p.uv.length / 2).fill(-1);
    for (let t = 0; t < p.tri.length / 3; t++) {
      const c = triChart[offs[pi] + t], b = boxes[c];
      for (let j = 0; j < 3; j++) {
        const v = p.tri[3 * t + j];
        p.vChart[v] = c;
        const u = p.uv[2 * v], w = p.uv[2 * v + 1];
        if (u < b[0]) b[0] = u; if (w < b[1]) b[1] = w; if (u > b[2]) b[2] = u; if (w > b[3]) b[3] = w;
      }
    }
  });
  return { prims, boxes };
}

// pair each glTF chart box with a bake chart: equal within tol, else the smallest bake box containing it (a piece)
export function pairCharts(gBoxes, bakeCharts, tol) {
  const out = [];
  for (const g of gBoxes) {
    let best = -1, bestD = Infinity;
    bakeCharts.forEach((c, i) => {
      const d = Math.max(...c.box.map((v, k) => Math.abs(v - g[k])));
      if (d < bestD) { bestD = d; best = i; }
    });
    if (best >= 0 && bestD <= tol) { out.push(best); continue; }
    let cont = -1, area = Infinity;
    bakeCharts.forEach((c, i) => {
      const b = c.box;
      if (g[0] >= b[0] - tol && g[1] >= b[1] - tol && g[2] <= b[2] + tol && g[3] <= b[3] + tol) {
        const a = (b[2] - b[0]) * (b[3] - b[1]);
        if (a < area) { area = a; cont = i; }
      }
    });
    out.push(cont);
  }
  return out;
}

// Rewrites the lightmap UVs of the matched nodes that carry `uv_repack`. Returns { json, bin, rewritten, failed:
// [{ node, why }] } (bin: a new Buffer when something was appended; json.buffers[0].byteLength follows it).
export function applyRepacks(json, bin, matched) {
  const rows = matched.filter(m => m.uv_repack);
  const parts = [bin.subarray(0, json.buffers[0].byteLength)];
  let at = json.buffers[0].byteLength;
  const users = new Map();
  for (const n of json.nodes) if (n.mesh !== undefined) users.set(n.mesh, (users.get(n.mesh) || 0) + 1);
  let rewritten = 0; const failed = [];
  for (const m of rows) {
    const node = json.nodes[m.node];
    const ch = m.uv_repack.charts, tol = m.uv_repack.tol;
    const mc = node && node.mesh !== undefined ? meshCharts(json, bin, node.mesh, m.texCoord) : null;
    if (!mc) { failed.push({ node: m.node, why: `no TEXCOORD_${m.texCoord} triangles` }); continue; }
    const pair = pairCharts(mc.boxes, ch, tol);
    const bad = pair.filter(p => p < 0).length;
    if (bad) { failed.push({ node: m.node, why: `${bad} of ${mc.boxes.length} lightmap UV charts match no baked chart` }); continue; }
    // a mesh other nodes draw too: this node gets its own copy (primitives with their own attribute maps)
    if (users.get(node.mesh) > 1) {
      const src = json.meshes[node.mesh];
      json.meshes.push({ ...src, name: `${src.name || 'mesh'}_l3`, primitives: src.primitives.map(pr => ({ ...pr, attributes: { ...pr.attributes } })) });
      users.set(node.mesh, users.get(node.mesh) - 1);
      node.mesh = json.meshes.length - 1;
      users.set(node.mesh, 1);
    }
    const prims = json.meshes[node.mesh].primitives;
    mc.prims.forEach((p, pi) => {
      const uv = new Float32Array(p.uv.length);
      for (let v = 0; v < uv.length / 2; v++) {
        const c = p.vChart[v];
        const x = c >= 0 ? ch[pair[c]] : null;
        uv[2 * v] = x ? x.s * p.uv[2 * v] + x.o[0] : p.uv[2 * v];
        uv[2 * v + 1] = x ? x.s * p.uv[2 * v + 1] + x.o[1] : p.uv[2 * v + 1];
      }
      const pad = (4 - (at % 4)) % 4;
      if (pad) { parts.push(Buffer.alloc(pad)); at += pad; }
      json.bufferViews.push({ buffer: 0, byteOffset: at, byteLength: uv.byteLength, target: 34962 });
      parts.push(Buffer.from(uv.buffer, uv.byteOffset, uv.byteLength)); at += uv.byteLength;
      json.accessors.push({ bufferView: json.bufferViews.length - 1, componentType: 5126, count: uv.length / 2, type: 'VEC2' });
      prims[pi].attributes[`TEXCOORD_${m.texCoord}`] = json.accessors.length - 1;
    });
    rewritten++;
  }
  if (!rewritten) return { json, bin, rewritten, failed };
  json.buffers[0].byteLength = at;
  return { json, bin: Buffer.concat(parts), rewritten, failed };
}
