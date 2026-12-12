// Impostors for the web, export half (Docs/VEGETATION.md plan item 7): hemi-octahedral impostor atlases of the foliage
// species of an export, written next to it as scene_c/impostors/<id>_albedo.ktx2 + <id>_normal.ktx2 and
// scene_c/impostors.json (the contract the viewer reads; documented in Docs/VEGETATION.md "Plan item 7, export half").
//
//   node impostor_bake.mjs <Project> [--grid 8] [--cell 128] [--ss 2] [--max-species 24] [--min-worth 4000]
//        [--min-radius 0.3] [--only id,id] [--png <dir>] [--survey] [--port 0] [--no-ktx]
//
// What it does:
// 1. reads scene_c/scene.gltf (the compressed export: what the viewer loads, so mesh / node indices match) with
//    glTF-Transform and groups its foliage meshes into SPECIES: meshes whose decoded geometry, index list and material
//    names are identical (Serre: the nine Tropical_palm_1_* meshes are one species). Foliage = a primitive whose material
//    is a plant for the viewer (wind.js isFoliage: extras.wsWind or an MI_Imp_* card). Merged meshes (merge_static.mjs,
//    extras.wsSources: many plants, one origin) are not species.
// 2. ranks them by triangles x placements (the vertex work an impostor saves) and keeps the top --max-species with at
//    least --min-worth and a bounding radius of at least --min-radius metres.
// 3. renders each one in headless Chrome (impostor_capture.js: three's GLTFLoader on the same file, unlit) into a
//    grid x grid atlas of cell x cell pixel views, supersampled ss x; here: box-filtered down (anti-aliased silhouette,
//    colour weighted by coverage), the colour dilated into the transparent texels per cell (no dark fringe when a far mip
//    or a bilinear tap reaches past the silhouette), coverage-preserving alpha mips (alpha_mips.mjs, as compress.mjs does
//    for the cut-out colour maps), mips stopped at 4-pixel cells (a cell never blends with its neighbour), then KTX2
//    UASTC + zstd with `ktx create` (KTX-Software, the same encoder settings as compress.mjs).
// --survey: print the species table (triangles, placements, radius, distance to the start, a start-view screen-area
// proxy) and stop. Prints WEBSHIP_IMPOSTORS PASS/FAIL. Only ADDS files to scene_c (impostors/, impostors.json); a re-run
// replaces those two; compress.mjs re-creates scene_c, so run this after it (export-all.ps1 step "impostors").
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import http from 'node:http';
import crypto from 'node:crypto';
import { spawn } from 'node:child_process';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { coverageMipChain, downsample } from './alpha_mips.mjs';
import { switchDistance, SWITCH_RULE } from './viewer/impostor_math.js';

const here = path.dirname(fileURLToPath(import.meta.url));
export const IMPOSTOR_DEFAULTS = { grid: 8, cell: 128, ss: 2, maxSpecies: 24, minWorth: 4000, minRadius: 0.3,
  alphaCutoff: 0.5, marginPx: 3, minCellPx: 4, dilateRings: 4 };

// ------------------------------------------------------------------------------------------------ pure parts (tested)

// a material is a plant for the viewer (wind.js isFoliage, on glTF-Transform's material: extras instead of userData)
export function isFoliageMaterial(extras, name) {
  const w = extras && extras.wsWind;
  return w === false || w === true || (!!w && typeof w === 'object') || /^MI_Imp_/.test(name || '');
}

// species id: file-safe, lower case, unique within `taken` (a Set, updated)
export function speciesId(name, taken) {
  const base = String(name || 'species').replace(/_instances$/, '').replace(/[^A-Za-z0-9]+/g, '_').replace(/^_+|_+$/g, '').toLowerCase() || 'species';
  let id = base, k = 2;
  while (taken.has(id)) id = `${base}_${k++}`;
  taken.add(id);
  return id;
}

// atlas sizes and mip count: the atlas is grid x cell pixels, rendered at ss x that; mips stop when a cell would be
// smaller than minCellPx (cells are powers of two wide, so a box-filtered level never mixes two cells down to there)
export function atlasLayout({ grid = IMPOSTOR_DEFAULTS.grid, cell = IMPOSTOR_DEFAULTS.cell, ss = IMPOSTOR_DEFAULTS.ss, minCellPx = IMPOSTOR_DEFAULTS.minCellPx } = {}) {
  if (!(grid >= 2) || !Number.isInteger(grid)) throw new Error(`grid must be an integer >= 2 (got ${grid})`);
  if (!(cell >= 8) || (cell & (cell - 1))) throw new Error(`cell must be a power of two >= 8 (got ${cell})`);
  if (!(ss >= 1) || (ss & (ss - 1))) throw new Error(`ss must be a power of two >= 1 (got ${ss})`);
  let levels = 1;
  while ((cell >> levels) >= minCellPx) levels++;
  return { grid, cell, ss, atlasPx: grid * cell, renderPx: grid * cell * ss, levels };
}

// the frame half-size (metres) for a bounding radius: the sphere fits inside the cell with marginPx pixels to spare, so
// bilinear taps and the first mips at the cell's border read transparent texels
export function frameHalf(radius, cell, marginPx = IMPOSTOR_DEFAULTS.marginPx) {
  return radius * (cell / 2) / (cell / 2 - marginPx);
}

// column-major 4 x 4 helpers
export function mat4Mul(a, b) {
  const o = new Array(16);
  for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++) o[c * 4 + r] = a[r] * b[c * 4] + a[4 + r] * b[c * 4 + 1] + a[8 + r] * b[c * 4 + 2] + a[12 + r] * b[c * 4 + 3];
  return o;
}
export function mat4Apply(m, p) { return [0, 1, 2].map(k => m[k] * p[0] + m[4 + k] * p[1] + m[8 + k] * p[2] + m[12 + k]); }
export function mat4FromTRS(t = [0, 0, 0], q = [0, 0, 0, 1], s = [1, 1, 1]) {
  const [x, y, z, w] = q;
  const xx = x * x, yy = y * y, zz = z * z, xy = x * y, xz = x * z, yz = y * z, wx = w * x, wy = w * y, wz = w * z;
  return [(1 - 2 * (yy + zz)) * s[0], 2 * (xy + wz) * s[0], 2 * (xz - wy) * s[0], 0,
    2 * (xy - wz) * s[1], (1 - 2 * (xx + zz)) * s[1], 2 * (yz + wx) * s[1], 0,
    2 * (xz + wy) * s[2], 2 * (yz - wx) * s[2], (1 - 2 * (xx + yy)) * s[2], 0, t[0], t[1], t[2], 1];
}

// geometry -> plant space: the prototype placement's world matrix with its translation removed (plant space = world axes,
// origin at the prototype's pivot). A placement W then draws the impostor with plantToWorld = W x inverse(this).
export function geometryToPlant(world) { const g = Array.from(world); g[12] = g[13] = g[14] = 0; return g; }

// bounding sphere (centre of the box, radius over the points) of plant-space points, flat [x,y,z,...]
export function boundingSphere(pts) {
  const lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
  for (let i = 0; i < pts.length; i += 3) for (let k = 0; k < 3; k++) { const v = pts[i + k]; if (v < lo[k]) lo[k] = v; if (v > hi[k]) hi[k] = v; }
  const c = [0, 1, 2].map(k => (lo[k] + hi[k]) / 2);
  let r2 = 0;
  for (let i = 0; i < pts.length; i += 3) r2 = Math.max(r2, (pts[i] - c[0]) ** 2 + (pts[i + 1] - c[1]) ** 2 + (pts[i + 2] - c[2]) ** 2);
  return { center: c, radius: Math.sqrt(r2), min: lo, max: hi };
}

// ss x ss box filter of a linear RGBA buffer weighted by a coverage buffer's alpha (the normal atlas: a texel's normal /
// depth is the mean over the samples that hit the plant, not blended with the empty background)
export function downsampleWeighted(data, weight, w, h, ss) {
  const w2 = w / ss, h2 = h / ss, out = new Uint8Array(w2 * h2 * 4);
  for (let y = 0; y < h2; y++) for (let x = 0; x < w2; x++) {
    const acc = [0, 0, 0, 0]; let wt = 0;
    for (let dy = 0; dy < ss; dy++) for (let dx = 0; dx < ss; dx++) {
      const i = ((y * ss + dy) * w + x * ss + dx) * 4, a = weight[i + 3] / 255;
      for (let c = 0; c < 4; c++) acc[c] += data[i + c] * a;
      wt += a;
    }
    const o = (y * w2 + x) * 4;
    if (wt > 0) for (let c = 0; c < 4; c++) out[o + c] = Math.round(acc[c] / wt);
    else out.set([128, 128, 255, 128], o);
  }
  return out;
}

// 2 x 2 box filter of linear RGBA (normal atlas mips), weighted by `weight`'s alpha at the same size (the albedo level the
// new one is filtered from: an edge texel's normal comes from the plant, not from the flat fill around it); no weight
// in the block: the plain mean
export function boxDown({ data, width, height }, weight = null) {
  const w2 = Math.max(1, width >> 1), h2 = Math.max(1, height >> 1), out = new Uint8Array(w2 * h2 * 4);
  for (let y = 0; y < h2; y++) for (let x = 0; x < w2; x++) {
    const acc = [0, 0, 0, 0], pl = [0, 0, 0, 0]; let wt = 0;
    for (let dy = 0; dy < 2; dy++) for (let dx = 0; dx < 2; dx++) {
      const i = (Math.min(height - 1, y * 2 + dy) * width + Math.min(width - 1, x * 2 + dx)) * 4, a = weight ? weight[i + 3] / 255 : 1;
      for (let c = 0; c < 4; c++) { acc[c] += data[i + c] * a; pl[c] += data[i + c]; }
      wt += a;
    }
    for (let c = 0; c < 4; c++) out[(y * w2 + x) * 4 + c] = Math.round(wt > 0 ? acc[c] / wt : pl[c] / 4);
  }
  return { data: out, width: w2, height: h2 };
}

// Fills the colour (or all four channels, `all`) of every texel whose mask alpha is 0 from its covered neighbours, cell by
// cell (a cell never takes its neighbour's colours), ring after ring up to `rings` texels from the silhouette; whatever
// stays unreached gets one flat value, `fill` or else the cell's mean (flat areas cost next to nothing once encoded: a
// dilation over the whole empty cell made the normal atlases 40 % larger for texels the alpha test never shows). The
// mask's alpha is not changed. In place on `data`; mask = the albedo (its alpha says what is covered).
export function dilateCells(data, mask, size, cell, { all = false, rings = Infinity, fill = null } = {}) {
  const nch = all ? 4 : 3;
  for (let cy = 0; cy < size; cy += cell) for (let cx = 0; cx < size; cx += cell) {
    const known = new Uint8Array(cell * cell);
    const mean = new Float64Array(4); let nk = 0;
    for (let y = 0; y < cell; y++) for (let x = 0; x < cell; x++) {
      const i = ((cy + y) * size + cx + x) * 4;
      if (mask[i + 3] > 0) { known[y * cell + x] = 1; nk++; for (let c = 0; c < nch; c++) mean[c] += data[i + c]; }
    }
    if (nk === cell * cell) continue;
    let frontier = true;
    for (let pass = 0; frontier && pass < Math.min(cell, rings); pass++) {
      frontier = false;
      const add = [];
      for (let y = 0; y < cell; y++) for (let x = 0; x < cell; x++) {
        if (known[y * cell + x]) continue;
        const s = [0, 0, 0, 0]; let n = 0;
        for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) {
          const xx = x + dx, yy = y + dy;
          if (xx < 0 || yy < 0 || xx >= cell || yy >= cell || !known[yy * cell + xx]) continue;
          const j = ((cy + yy) * size + cx + xx) * 4;
          for (let c = 0; c < nch; c++) s[c] += data[j + c];
          n++;
        }
        if (n) add.push([x, y, s.map(v => Math.round(v / n))]);
      }
      for (const [x, y, s] of add) {
        const i = ((cy + y) * size + cx + x) * 4;
        for (let c = 0; c < nch; c++) data[i + c] = s[c];
        known[y * cell + x] = 1; frontier = true;
      }
    }
    if (!nk && !fill) continue;
    const flat = fill || Array.from(mean, v => Math.round(v / nk));
    for (let y = 0; y < cell; y++) for (let x = 0; x < cell; x++) if (!known[y * cell + x]) {
      const i = ((cy + y) * size + cx + x) * 4;
      for (let c = 0; c < nch; c++) data[i + c] = flat[c];
    }
  }
  return data;
}

// one species' entry of impostors.json (the contract; see the header of viewer/impostor_math.js for the frame conventions)
export function speciesEntry(s, layout, files, extra = {}) {
  const half = frameHalf(s.radius, layout.cell);
  return {
    id: s.id,
    albedo: files.albedo, normal: files.normal,
    grid: layout.grid, cell_px: layout.cell, atlas_px: layout.atlasPx, levels: layout.levels,
    center: s.center.map(v => +v.toFixed(4)), radius: +s.radius.toFixed(4), half: +half.toFixed(4),
    geometry_to_plant: s.g.map(v => +v.toPrecision(9)),
    meshes: s.meshNames, mesh_indices: s.meshIndices, nodes: s.nodeIndices, materials: s.materials,
    placements: s.placements, triangles: s.triangles,
    switch_m: +switchDistance(half, layout.cell).toFixed(2),
    ...extra,
  };
}

// the whole file. Any entry missing a key the viewer relies on is a bug here, so tests check validateManifest.
export function buildManifest(species, layout, meta = {}) {
  return { version: 1, generator: 'impostor_bake.mjs', frame: 'gltf-metres', layout: 'hemi-octahedral',
    conventions: 'viewer/impostor_math.js', alpha_cutoff: IMPOSTOR_DEFAULTS.alphaCutoff, switch_rule: { ...SWITCH_RULE },
    ...meta, species };
}
const ENTRY_KEYS = { id: 'string', albedo: 'string', normal: 'string', grid: 'number', cell_px: 'number', atlas_px: 'number',
  levels: 'number', center: 'array3', radius: 'number', half: 'number', geometry_to_plant: 'array16', meshes: 'array',
  mesh_indices: 'array', nodes: 'array', placements: 'number', triangles: 'number', switch_m: 'number' };
export function validateManifest(m) {
  const errs = [];
  if (!m || m.version !== 1) errs.push('version must be 1');
  if (m && m.layout !== 'hemi-octahedral') errs.push('layout must be hemi-octahedral');
  if (!m || !Array.isArray(m.species)) { errs.push('species must be an array'); return errs; }
  const ids = new Set();
  for (const s of m.species) {
    for (const [k, t] of Object.entries(ENTRY_KEYS)) {
      const v = s[k];
      const ok = t === 'array' ? Array.isArray(v) : t === 'array3' ? Array.isArray(v) && v.length === 3 : t === 'array16' ? Array.isArray(v) && v.length === 16 : typeof v === t;
      if (!ok) errs.push(`${s.id}: ${k} must be ${t}`);
    }
    if (ids.has(s.id)) errs.push(`duplicate id ${s.id}`); ids.add(s.id);
    if (s.atlas_px !== s.grid * s.cell_px) errs.push(`${s.id}: atlas_px != grid x cell_px`);
    if (!(s.half >= s.radius)) errs.push(`${s.id}: half < radius`);
    if (Array.isArray(s.meshes) && Array.isArray(s.mesh_indices) && s.meshes.length !== s.mesh_indices.length) errs.push(`${s.id}: meshes / mesh_indices length`);
  }
  return errs;
}

// ------------------------------------------------------------------------------------------------ scene reading

async function readScene(gltf) {
  const { NodeIO } = await import('@gltf-transform/core');
  const { ALL_EXTENSIONS } = await import('@gltf-transform/extensions');
  const { MeshoptDecoder } = await import('meshoptimizer');
  const { EpicLightmapTextures } = await import('./epic_lightmaps.mjs');
  await MeshoptDecoder.ready;
  const io = new NodeIO().registerExtensions([EpicLightmapTextures, ...ALL_EXTENSIONS]).registerDependencies({ 'meshopt.decoder': MeshoptDecoder });
  return io.read(gltf);
}

// species of a glTF-Transform document: [{ key, meshes: [Mesh], meshIndices, meshNames, nodeIndices, placements: [world
// matrix], triangles, materials, points (plant space of the prototype) ... }]
export function collectSpecies(doc) {
  const root = doc.getRoot();
  const meshes = root.listMeshes(), nodes = root.listNodes();
  const meshIdx = new Map(meshes.map((m, i) => [m, i]));
  const byMesh = new Map();                           // Mesh -> { nodeIndices, placements }
  nodes.forEach((n, ni) => {
    const mesh = n.getMesh(); if (!mesh) return;
    const W = n.getWorldMatrix();
    const inst = n.getExtension('EXT_mesh_gpu_instancing');
    const e = byMesh.get(mesh) || { nodeIndices: [], placements: [] };
    e.nodeIndices.push(ni);
    if (inst) {
      const T = inst.getAttribute('TRANSLATION'), R = inst.getAttribute('ROTATION'), S = inst.getAttribute('SCALE');
      const cnt = (T || R || S).getCount();
      for (let i = 0; i < cnt; i++) e.placements.push(mat4Mul(W, mat4FromTRS(T ? T.getElement(i, []) : undefined, R ? R.getElement(i, []) : undefined, S ? S.getElement(i, []) : undefined)));
    } else e.placements.push(Array.from(W));
    byMesh.set(mesh, e);
  });
  const groups = new Map();
  for (const [mesh, e] of byMesh) {
    const prims = mesh.listPrimitives();
    if (!prims.some(p => p.getMaterial() && isFoliageMaterial(p.getMaterial().getExtras(), p.getMaterial().getName()))) continue;
    if (mesh.getExtras() && mesh.getExtras().wsSources) continue;          // merged: many plants, one origin
    const h = crypto.createHash('sha1');
    let tri = 0;
    for (const p of prims) {
      const pos = p.getAttribute('POSITION'), idx = p.getIndices();
      const pa = pos.getArray(); h.update(Buffer.from(pa.buffer, pa.byteOffset, pa.byteLength));
      if (idx) { const ia = idx.getArray(); h.update(Buffer.from(ia.buffer, ia.byteOffset, ia.byteLength)); tri += idx.getCount() / 3; }
      else tri += pos.getCount() / 3;
      h.update(String(p.getMaterial() && p.getMaterial().getName()).replace(/_\d+$/, '') + '|');
    }
    const key = h.digest('hex');
    const g = groups.get(key) || { key, meshes: [], meshIndices: [], meshNames: [], nodeIndices: [], placements: [], triangles: tri,
      materials: [...new Set(prims.map(p => p.getMaterial() && p.getMaterial().getName()).filter(Boolean))] };
    g.meshes.push(mesh); g.meshIndices.push(meshIdx.get(mesh)); g.meshNames.push(mesh.getName());
    g.nodeIndices.push(...e.nodeIndices);
    // the prototype's placement first (the capture frame); per mesh its own placements
    g.placements.push(...e.placements);
    if (!g.protoPlacement) g.protoPlacement = e.placements[0];
    groups.set(key, g);
  }
  const out = [];
  for (const g of groups.values()) {
    const proto = g.meshes[0];
    const G = geometryToPlant(g.protoPlacement);
    const pts = [];
    for (const p of proto.listPrimitives()) {
      const a = p.getAttribute('POSITION'), v = [];
      for (let i = 0; i < a.getCount(); i++) { a.getElement(i, v); pts.push(...mat4Apply(G, v)); }   // getElement: normalized ints come out as floats
    }
    const bs = boundingSphere(pts);
    out.push({ ...g, g: G, center: bs.center, radius: bs.radius, bboxMin: bs.min, bboxMax: bs.max, placementsList: g.placements, placements: g.placements.length, protoMeshIndex: g.meshIndices[0] });
  }
  return out;
}

// start-view proxies: distance of each placement to the start eye, and the screen area its bounding sphere covers in the
// start view (1920 x 1080, the viewer's 75 degree vertical fov), summed: an UPPER bound of the species' overdraw there
export function startViewStats(species, start, { w = 1920, h = 1080, fovDeg = 75 } = {}) {
  if (!start) return;
  const eye = [start.floor_gltf[0], start.floor_gltf[1] + 1.7, start.floor_gltf[2]], fw = start.forward_gltf;
  const t = Math.tan(fovDeg * Math.PI / 360), fpx = (h / 2) / t, aspect = w / h;
  for (const s of species) {
    let dmin = Infinity, px = 0, inView = 0;
    const ds = [], gInv = invert4(s.g), cGeo = mat4Apply(gInv, s.center);
    for (const W of s.placementsList) {
      const c = mat4Apply(W, cGeo);
      const scale = Math.cbrt(Math.abs(det3(W)) / Math.abs(det3(s.g)) || 1);
      const r = s.radius * scale;
      const v = [c[0] - eye[0], c[1] - eye[1], c[2] - eye[2]], d = Math.hypot(...v);
      ds.push(d); dmin = Math.min(dmin, d);
      const z = v[0] * fw[0] + v[1] * fw[1] + v[2] * fw[2];
      if (z <= -r) continue;
      const right = [-fw[2], 0, fw[0]], x = v[0] * right[0] + v[2] * right[2], y = v[1];
      const zz = Math.max(z, 0.05);
      if (Math.abs(x) - r > zz * t * aspect || Math.abs(y) - r > zz * t) continue;
      inView++;
      const rp = d <= r ? Infinity : fpx * r / Math.sqrt(d * d - r * r);
      px += Math.min(w * h, Math.PI * rp * rp);
    }
    ds.sort((a, b) => a - b);
    Object.assign(s, { startMinM: dmin, startMedianM: ds[ds.length >> 1], startInView: inView, startPx: px });
  }
}
const det3 = m => m[0] * (m[5] * m[10] - m[9] * m[6]) - m[4] * (m[1] * m[10] - m[9] * m[2]) + m[8] * (m[1] * m[6] - m[5] * m[2]);
export function invert4(m) {
  const [a00, a01, a02, a03, a10, a11, a12, a13, a20, a21, a22, a23, a30, a31, a32, a33] = m;
  const b00 = a00 * a11 - a01 * a10, b01 = a00 * a12 - a02 * a10, b02 = a00 * a13 - a03 * a10, b03 = a01 * a12 - a02 * a11,
    b04 = a01 * a13 - a03 * a11, b05 = a02 * a13 - a03 * a12, b06 = a20 * a31 - a21 * a30, b07 = a20 * a32 - a22 * a30,
    b08 = a20 * a33 - a23 * a30, b09 = a21 * a32 - a22 * a31, b10 = a21 * a33 - a23 * a31, b11 = a22 * a33 - a23 * a32;
  const det = b00 * b11 - b01 * b10 + b02 * b09 + b03 * b08 - b04 * b07 + b05 * b06;
  if (!det) return null;
  const d = 1 / det;
  return [(a11 * b11 - a12 * b10 + a13 * b09) * d, (a02 * b10 - a01 * b11 - a03 * b09) * d, (a31 * b05 - a32 * b04 + a33 * b03) * d, (a22 * b04 - a21 * b05 - a23 * b03) * d,
    (a12 * b08 - a10 * b11 - a13 * b07) * d, (a00 * b11 - a02 * b08 + a03 * b07) * d, (a32 * b02 - a30 * b05 - a33 * b01) * d, (a20 * b05 - a22 * b02 + a23 * b01) * d,
    (a10 * b10 - a11 * b08 + a13 * b06) * d, (a01 * b08 - a00 * b10 - a03 * b06) * d, (a30 * b04 - a31 * b02 + a33 * b00) * d, (a21 * b02 - a20 * b04 - a23 * b00) * d,
    (a11 * b07 - a10 * b09 - a12 * b06) * d, (a00 * b09 - a01 * b07 + a02 * b06) * d, (a31 * b01 - a30 * b03 - a32 * b00) * d, (a20 * b03 - a21 * b01 + a22 * b00) * d];
}

export function selectSpecies(species, { maxSpecies, minWorth, minRadius, only } = {}) {
  const ranked = [...species].sort((a, b) => b.triangles * b.placements - a.triangles * a.placements || a.meshIndices[0] - b.meshIndices[0]);
  if (only && only.length) return ranked.filter(s => only.includes(s.id));
  return ranked.filter(s => s.triangles * s.placements >= (minWorth ?? 0) && s.radius >= (minRadius ?? 0)).slice(0, maxSpecies ?? Infinity);
}

// ------------------------------------------------------------------------------------------------ the run

const MIME = { '.js': 'text/javascript', '.mjs': 'text/javascript', '.html': 'text/html', '.json': 'application/json',
  '.gltf': 'model/gltf+json', '.bin': 'application/octet-stream', '.ktx2': 'image/ktx2', '.wasm': 'application/wasm', '.png': 'image/png' };
function startServer(roots, page) {
  const srv = http.createServer((req, res) => {
    const url = decodeURIComponent(req.url.split('?')[0]);
    if (url === '/' || url === '/bake.html') { res.writeHead(200, { 'Content-Type': 'text/html' }); res.end(page); return; }
    for (const [prefix, dir] of roots) {
      if (!url.startsWith(prefix)) continue;
      const f = path.resolve(dir, '.' + url.slice(prefix.length - 1));
      if (!f.startsWith(path.resolve(dir)) || !fs.existsSync(f) || !fs.statSync(f).isFile()) break;
      res.writeHead(200, { 'Content-Type': MIME[path.extname(f)] || 'application/octet-stream', 'Cache-Control': 'no-store' });
      fs.createReadStream(f).pipe(res);
      return;
    }
    res.writeHead(404); res.end();
  });
  return new Promise(res => srv.listen(0, '127.0.0.1', () => res(srv)));
}
const PAGE = `<!doctype html><html><head><meta charset="utf-8"><link rel="icon" href="data:,"><script type="importmap">
{"imports":{"three":"/three/build/three.module.js","three/addons/":"/three/examples/jsm/"}}</script></head>
<body style="margin:0;background:#000"><script type="module" src="/tools/impostor_capture.js"></script></body></html>`;

const runKtx = params => new Promise(res => {
  const p = spawn('ktx', params); let err = '';
  p.stderr.on('data', d => { err += d; });
  p.on('close', code => res({ code, err })); p.on('error', e => res({ code: -1, err: e.message }));
});

async function writeLevels(sharp, levels, tmp, stem) {
  const files = [];
  for (let i = 0; i < levels.length; i++) {
    const f = path.join(tmp, `${stem}_${i}.png`);
    await sharp(Buffer.from(levels[i].data.buffer, levels[i].data.byteOffset, levels[i].data.length),
      { raw: { width: levels[i].width, height: levels[i].height, channels: 4 } }).png({ compressionLevel: 1 }).toFile(f);
    files.push(f);
  }
  return files;
}

export async function main(argv) {
  const args = argv.slice();
  const project = args[0];
  if (!project || project.startsWith('--')) throw new Error('usage: impostor_bake.mjs <Project> [--grid 8] [--cell 128] [--ss 2] [--max-species 24] [--min-worth 4000] [--min-radius 0.3] [--only id,id] [--png dir] [--survey] [--no-ktx]');
  const opt = (name, def) => { const i = args.indexOf('--' + name); return i > 0 ? args[i + 1] : def; };
  const three = path.join(project, 'WebShip', 'three'), scDir = path.join(three, 'scene_c'), gltf = path.join(scDir, 'scene.gltf');
  if (!fs.existsSync(gltf)) throw new Error(`no ${gltf}: run the compress step first`);
  const layout = atlasLayout({ grid: Number(opt('grid', IMPOSTOR_DEFAULTS.grid)), cell: Number(opt('cell', IMPOSTOR_DEFAULTS.cell)), ss: Number(opt('ss', IMPOSTOR_DEFAULTS.ss)) });
  const t0 = Date.now();
  const doc = await readScene(gltf);
  const species = collectSpecies(doc);
  const taken = new Set();
  for (const s of [...species].sort((a, b) => a.meshIndices[0] - b.meshIndices[0])) s.id = speciesId(s.meshNames[0], taken);
  let start = null;
  try { start = JSON.parse(fs.readFileSync(path.join(three, 'collision.json'), 'utf8').replace(/^﻿/, '')).start; } catch { /* no start: no start-view numbers */ }
  startViewStats(species, start);
  const sel = selectSpecies(species, { maxSpecies: Number(opt('max-species', IMPOSTOR_DEFAULTS.maxSpecies)), minWorth: Number(opt('min-worth', IMPOSTOR_DEFAULTS.minWorth)),
    minRadius: Number(opt('min-radius', IMPOSTOR_DEFAULTS.minRadius)), only: opt('only', '') ? opt('only', '').split(',') : null });
  const allTri = species.reduce((n, s) => n + s.triangles * s.placements, 0);
  console.log(`foliage species: ${species.length} (${(allTri / 1e6).toFixed(2)} M triangles placed); selected ${sel.length}; read in ${((Date.now() - t0) / 1000).toFixed(1)} s`);
  const fmt = s => `${s.id.padEnd(30)} tri ${String(s.triangles).padStart(6)} x ${String(s.placements).padStart(4)} = ${((s.triangles * s.placements) / 1000).toFixed(1).padStart(6)}k  r ${s.radius.toFixed(2).padStart(5)} m` +
    (s.startMinM !== undefined ? `  start: nearest ${s.startMinM.toFixed(1).padStart(5)} m, median ${s.startMedianM.toFixed(1).padStart(5)} m, in view ${String(s.startInView).padStart(4)}, area ${(s.startPx / 1e6).toFixed(2).padStart(5)} Mpx` : '') +
    (sel.includes(s) ? '  *' : '');
  for (const s of [...species].sort((a, b) => b.triangles * b.placements - a.triangles * a.placements)) console.log('  ' + fmt(s));
  if (args.includes('--survey')) { console.log('WEBSHIP_IMPOSTORS PASS survey only'); return; }
  if (!sel.length) { console.log('WEBSHIP_IMPOSTORS PASS no species to bake'); return; }

  const { default: sharp } = await import('sharp');
  const ktxBin = path.join(process.env.LOCALAPPDATA || '', 'WebShip', 'KTX-Software-4.4.2', 'bin');
  if (fs.existsSync(path.join(ktxBin, 'ktx.exe'))) process.env.PATH = ktxBin + path.delimiter + process.env.PATH;
  const doKtx = !args.includes('--no-ktx');
  const pngDir = opt('png', null);
  if (pngDir) fs.mkdirSync(pngDir, { recursive: true });
  const { findChrome } = await import('./tests/visual/shots.mjs');
  const chrome = findChrome();
  if (!chrome) throw new Error('no Chrome found (set CHROME_PATH)');
  let puppeteer;
  try { puppeteer = (await import('puppeteer-core')).default; }
  catch { puppeteer = (await import('node:module')).createRequire(import.meta.url)('puppeteer-core'); }
  const threeMod = path.dirname(path.dirname(fileURLToPath(import.meta.resolve('three'))));
  const srv = await startServer([['/three/', threeMod], ['/scene/', scDir], ['/tools/', here]], PAGE);
  const port = srv.address().port;
  const outDir = path.join(scDir, 'impostors'), tmpOut = path.join(scDir, '.impostors_tmp');
  fs.rmSync(tmpOut, { recursive: true, force: true }); fs.mkdirSync(tmpOut, { recursive: true });
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'ws-impostor-'));
  const entries = [], failures = [];
  let browser, bakeMs = 0, encodeMs = 0;
  try {
    browser = await puppeteer.launch({ executablePath: chrome, headless: 'new', userDataDir: fs.mkdtempSync(path.join(os.tmpdir(), 'ws-impostor-chrome-')),
      args: ['--use-angle=d3d11', '--ignore-gpu-blocklist', '--no-sandbox'] });
    const page = await browser.newPage();
    const logs = [];
    page.on('console', m => { if (m.type() === 'error' || m.type() === 'warning') logs.push(m.text()); });
    page.on('pageerror', e => logs.push(String(e)));
    await page.goto(`http://127.0.0.1:${port}/bake.html`);
    await page.waitForFunction('window.__impostor && window.__impostor.ready', { timeout: 60000 });
    await page.evaluate(u => window.__impostor.open(u), `/scene/scene.gltf`);
    for (const s of sel) {
      const half = frameHalf(s.radius, layout.cell);
      const tb = Date.now();
      let r;
      try {
        r = await page.evaluate(spec => window.__impostor.bake(spec), { meshIndex: s.protoMeshIndex, matrix: s.g, center: s.center, half,
          grid: layout.grid, cellPx: layout.cell, ss: layout.ss });
      } catch (e) { failures.push(`${s.id}: ${e.message.split('\n')[0]}`); continue; }
      bakeMs += Date.now() - tb;
      const te = Date.now();
      const W = r.size;
      const aSS = new Uint8Array(Buffer.from(r.albedo, 'base64')), nSS = new Uint8Array(Buffer.from(r.normal, 'base64'));
      let alb = { data: aSS, width: W, height: W };
      for (let k = layout.ss; k > 1; k >>= 1) alb = downsample(alb);          // alpha-weighted colour, averaged alpha
      const nrm = { data: downsampleWeighted(nSS, aSS, W, W, layout.ss), width: layout.atlasPx, height: layout.atlasPx };
      dilateCells(alb.data, alb.data, layout.atlasPx, layout.cell, { rings: IMPOSTOR_DEFAULTS.dilateRings });
      dilateCells(nrm.data, alb.data, layout.atlasPx, layout.cell, { all: true, rings: IMPOSTOR_DEFAULTS.dilateRings, fill: [128, 128, 255, 128] });
      const cov = coverageMipChain(alb, IMPOSTOR_DEFAULTS.alphaCutoff);
      const aLevels = cov.levels.slice(0, layout.levels);
      const nLevels = [nrm];
      while (nLevels.length < layout.levels) nLevels.push(boxDown(nLevels[nLevels.length - 1], cov.levels[nLevels.length - 1].data));
      const files = { albedo: `impostors/${s.id}_albedo.ktx2`, normal: `impostors/${s.id}_normal.ktx2` };
      let bytes = 0;
      if (pngDir) {
        await sharp(Buffer.from(alb.data), { raw: { width: alb.width, height: alb.height, channels: 4 } }).png().toFile(path.join(pngDir, `${s.id}_albedo.png`));
        await sharp(Buffer.from(alb.data), { raw: { width: alb.width, height: alb.height, channels: 4 } }).flatten({ background: '#808080' }).png().toFile(path.join(pngDir, `${s.id}_albedo_on_grey.png`));
        await sharp(Buffer.from(nrm.data), { raw: { width: nrm.width, height: nrm.height, channels: 4 } }).removeAlpha().png().toFile(path.join(pngDir, `${s.id}_normal.png`));
        await sharp(Buffer.from(nrm.data), { raw: { width: nrm.width, height: nrm.height, channels: 4 } }).extractChannel(3).png().toFile(path.join(pngDir, `${s.id}_depth.png`));
      }
      if (doKtx) {
        const threads = String(Math.max(2, Math.round(os.cpus().length / 2)));
        const aFiles = await writeLevels(sharp, aLevels, tmp, `${s.id}_a`), nFiles = await writeLevels(sharp, nLevels, tmp, `${s.id}_n`);
        const aOut = path.join(tmpOut, path.basename(files.albedo)), nOut = path.join(tmpOut, path.basename(files.normal));
        const ra = await runKtx(['create', '--levels', String(aLevels.length), '--encode', 'uastc', '--uastc-quality', '2', '--uastc-rdo', '--zstd', '18',
          '--assign-tf', 'srgb', '--assign-primaries', 'bt709', '--format', 'R8G8B8A8_SRGB', '--threads', threads, ...aFiles, aOut]);
        const rn = await runKtx(['create', '--levels', String(nLevels.length), '--encode', 'uastc', '--uastc-quality', '2', '--zstd', '18',
          '--assign-tf', 'linear', '--assign-primaries', 'none', '--format', 'R8G8B8A8_UNORM', '--threads', threads, ...nFiles, nOut]);
        for (const f of [...aFiles, ...nFiles]) fs.rmSync(f, { force: true });
        if (ra.code !== 0 || rn.code !== 0) { failures.push(`${s.id}: ktx create failed: ${(ra.err || rn.err).trim().split('\n')[0]}`); continue; }
        bytes = fs.statSync(aOut).size + fs.statSync(nOut).size;
      }
      encodeMs += Date.now() - te;
      const e = speciesEntry(s, layout, files, { coverage: +cov.target.toFixed(4), bytes });
      entries.push(e);
      console.log(`  baked ${s.id}: ${r.triangles} triangles drawn per view, ${r.ms} ms in the page, ${(bytes / 1e6).toFixed(2)} MB, coverage ${(100 * cov.target).toFixed(1)} %, switch ${e.switch_m} m`);
    }
    if (logs.length) console.warn(`page messages (${logs.length}): ${[...new Set(logs)].slice(0, 5).join(' | ')}`);
  } finally {
    if (browser) await browser.close().catch(() => {});
    srv.close();
    fs.rmSync(tmp, { recursive: true, force: true });
  }
  const manifest = buildManifest(entries, layout, { source: 'scene.gltf', source_sha1: crypto.createHash('sha1').update(fs.readFileSync(gltf)).digest('hex'),
    created: new Date().toISOString() });
  const errs = validateManifest(manifest);
  if (errs.length) failures.push(...errs);
  if (doKtx) {                                          // swap in the new set only now: a failed run leaves the last one
    fs.rmSync(outDir, { recursive: true, force: true });
    fs.renameSync(tmpOut, outDir);
    fs.writeFileSync(path.join(scDir, 'impostors.json'), JSON.stringify(manifest, null, 1));
  } else fs.rmSync(tmpOut, { recursive: true, force: true });
  const mb = entries.reduce((n, e) => n + e.bytes, 0) / 2 ** 20;
  const secs = ((Date.now() - t0) / 1000).toFixed(1);
  console.log(`impostors: ${entries.length} species, ${entries.length * 2} atlases (${layout.atlasPx} px, ${layout.grid}x${layout.grid} views of ${layout.cell} px, ${layout.levels} levels), ` +
    `${mb.toFixed(2)} MB added to scene_c; render ${(bakeMs / 1000).toFixed(1)} s, encode ${(encodeMs / 1000).toFixed(1)} s, total ${secs} s`);
  if (failures.length) { console.log(`WEBSHIP_IMPOSTORS FAIL ${failures.length} failed: ${failures.slice(0, 3).join('; ')}`); process.exitCode = 1; return; }
  console.log(`WEBSHIP_IMPOSTORS PASS ${entries.length} species, ${mb.toFixed(1)} MB, ${secs} s`);
}

if (process.argv[1] && import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href) {
  main(process.argv.slice(2)).catch(e => { console.error(e.stack || e.message); console.log(`WEBSHIP_IMPOSTORS FAIL ${e.message}`); process.exitCode = 1; });
}
