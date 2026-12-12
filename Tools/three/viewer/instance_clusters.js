// Spatial clusters of one InstancedMesh's instances (Docs/VEGETATION.md plan item 7: "spatially clustered InstancedMesh
// so frustum culling works"). three culls an InstancedMesh as ONE bounding sphere over all its instances: Serre's grass
// (508 instances over 48 x 56 m) spans the whole greenhouse and is never culled, and it cannot switch to impostors per
// area either. Splitting the instance list into compact clusters, one InstancedMesh each, gives every cluster its own
// sphere (culling) and its own distance (impostor switch).
//
// Pure and import-free (no three): plain arrays in, plain arrays out, so tests/instance_clusters.test.mjs runs it under
// node and the viewer can build its InstancedMeshes from the result. Instance matrices are column-major 4 x 4 (three's
// instanceMatrix.array layout); the instance position is the matrix's translation (elements 12, 13, 14).
//
// Method 'kd' (default): recursive median split along the longer horizontal extent (x or z; y too with axes 'xyz') until
// a cluster holds at most maxInstances AND spans at most maxExtentM metres. Balanced, deterministic (ties broken by the
// instance index). Method 'grid': square cells of cellM metres on x / z, a cell = a cluster (simple; uneven counts).
//
// Every per-instance attribute is carried by index: { name: { array, itemSize } } in, the same shape per cluster out,
// so whatever the viewer has on the instances (wind phase, colour variation, light-layer rows...) follows without this
// file knowing about it.

export const CLUSTER_DEFAULTS = { method: 'kd', maxInstances: 64, maxExtentM: 12, cellM: 8, axes: 'xz' };

const AX = { x: 0, y: 1, z: 2 };

// world-space box of a local box under a column-major matrix (8 corners)
export function transformBox(min, max, m) {
  const lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
  for (let c = 0; c < 8; c++) {
    const x = c & 1 ? max[0] : min[0], y = c & 2 ? max[1] : min[1], z = c & 4 ? max[2] : min[2];
    for (let k = 0; k < 3; k++) {
      const v = m[k] * x + m[4 + k] * y + m[8 + k] * z + m[12 + k];
      if (v < lo[k]) lo[k] = v; if (v > hi[k]) hi[k] = v;
    }
  }
  return { min: lo, max: hi };
}

// a * b, column-major 4 x 4
export function mul4(a, b) {
  const o = new Array(16);
  for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++) {
    o[c * 4 + r] = a[r] * b[c * 4] + a[4 + r] * b[c * 4 + 1] + a[8 + r] * b[c * 4 + 2] + a[12 + r] * b[c * 4 + 3];
  }
  return o;
}

// Split instances into clusters.
//   count       number of instances
//   matrices    instance matrices, 16 floats each (Float32Array / array; three's instanceMatrix.array)
//   opts.baseMatrix   the mesh's world matrix (16 floats; default identity): positions and bounds come out in world space
//   opts.localBounds  { min: [x,y,z], max: [x,y,z] } of the geometry: the cluster bounds then hold every member's whole
//                     box, not only its pivot (three: geometry.boundingBox)
//   opts.attributes   { name: { array, itemSize } } per-instance data to carry (three: InstancedBufferAttribute)
//   opts.method / maxInstances / maxExtentM / cellM / axes   see above
// -> [{ indices: Uint32Array (ascending), matrices: Float32Array (16 per member, as given), attributes: { name: { array,
//      itemSize } }, bounds: { min, max } (world), center: [x,y,z], radius }]   clusters ordered by their first index
export function clusterInstances(count, matrices, opts = {}) {
  const o = { ...CLUSTER_DEFAULTS, ...opts };
  const base = o.baseMatrix || null;
  const pos = new Float64Array(count * 3);
  for (let i = 0; i < count; i++) {
    let m = matrices.subarray ? matrices.subarray(i * 16, i * 16 + 16) : matrices.slice(i * 16, i * 16 + 16);
    if (base) m = mul4(base, m);
    pos[i * 3] = m[12]; pos[i * 3 + 1] = m[13]; pos[i * 3 + 2] = m[14];
  }
  const groups = [];
  const all = Array.from({ length: count }, (_, i) => i);
  if (o.method === 'grid') {
    const cell = o.cellM > 0 ? o.cellM : CLUSTER_DEFAULTS.cellM;
    const cells = new Map();
    for (const i of all) {
      const key = Math.floor(pos[i * 3] / cell) + ',' + Math.floor(pos[i * 3 + 2] / cell);
      if (!cells.has(key)) cells.set(key, []);
      cells.get(key).push(i);
    }
    groups.push(...cells.values());
  } else {
    const axes = [...(o.axes || 'xz')].map(a => AX[a]).filter(a => a !== undefined);
    const maxN = Math.max(1, o.maxInstances | 0), maxE = o.maxExtentM > 0 ? o.maxExtentM : Infinity;
    const stack = [all];
    while (stack.length) {
      const ids = stack.pop();
      let best = -1, bestExt = -1;
      for (const a of axes) {
        let lo = Infinity, hi = -Infinity;
        for (const i of ids) { const v = pos[i * 3 + a]; if (v < lo) lo = v; if (v > hi) hi = v; }
        if (hi - lo > bestExt) { bestExt = hi - lo; best = a; }
      }
      if (ids.length <= 1 || (ids.length <= maxN && bestExt <= maxE) || bestExt <= 0) { groups.push(ids); continue; }
      const s = [...ids].sort((p, q) => pos[p * 3 + best] - pos[q * 3 + best] || p - q);
      const h = s.length >> 1;
      stack.push(s.slice(h), s.slice(0, h));
    }
  }
  const attrs = Object.entries(o.attributes || {});
  const lb = o.localBounds;
  const out = groups.filter(g => g.length).map(g => {
    const indices = Uint32Array.from(g).sort();
    const n = indices.length;
    const mats = new Float32Array(n * 16);
    const lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
    indices.forEach((src, k) => {
      for (let e = 0; e < 16; e++) mats[k * 16 + e] = matrices[src * 16 + e];
      let b;
      if (lb) {
        let m = Array.from(mats.subarray(k * 16, k * 16 + 16));
        if (base) m = mul4(base, m);
        b = transformBox(lb.min, lb.max, m);
      } else {
        const p = [pos[src * 3], pos[src * 3 + 1], pos[src * 3 + 2]];
        b = { min: p, max: p };
      }
      for (let a = 0; a < 3; a++) { if (b.min[a] < lo[a]) lo[a] = b.min[a]; if (b.max[a] > hi[a]) hi[a] = b.max[a]; }
    });
    const attributes = {};
    for (const [name, { array, itemSize }] of attrs) {
      const Ctor = array.constructor && array.constructor.BYTES_PER_ELEMENT ? array.constructor : Float32Array;
      const arr = new Ctor(n * itemSize);
      indices.forEach((src, k) => { for (let c = 0; c < itemSize; c++) arr[k * itemSize + c] = array[src * itemSize + c]; });
      attributes[name] = { array: arr, itemSize };
    }
    const center = [0, 1, 2].map(a => (lo[a] + hi[a]) / 2);
    const radius = Math.hypot(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]) / 2;
    return { indices, matrices: mats, attributes, bounds: { min: lo, max: hi }, center, radius };
  });
  return out.sort((a, b) => a.indices[0] - b.indices[0]);
}

// The same for a three InstancedMesh, duck-typed (no three import): mesh.count, mesh.instanceMatrix.array, the geometry's
// boundingBox (computed by the caller if needed) and every geometry attribute flagged isInstancedBufferAttribute, plus
// mesh.instanceColor. baseMatrix: mesh.matrixWorld.elements (call updateMatrixWorld first) for world-space bounds.
export function clusterInstancedMesh(mesh, opts = {}) {
  const attributes = {};
  const ga = (mesh.geometry && mesh.geometry.attributes) || {};
  for (const [name, a] of Object.entries(ga)) if (a && a.isInstancedBufferAttribute) attributes[name] = { array: a.array, itemSize: a.itemSize };
  if (mesh.instanceColor) attributes.instanceColor = { array: mesh.instanceColor.array, itemSize: mesh.instanceColor.itemSize };
  const bb = mesh.geometry && mesh.geometry.boundingBox;
  const localBounds = bb ? { min: [bb.min.x, bb.min.y, bb.min.z], max: [bb.max.x, bb.max.y, bb.max.z] } : undefined;
  const baseMatrix = mesh.matrixWorld ? Array.from(mesh.matrixWorld.elements) : undefined;
  return clusterInstances(mesh.count, mesh.instanceMatrix.array, { localBounds, baseMatrix, ...opts, attributes: { ...attributes, ...(opts.attributes || {}) } });
}
