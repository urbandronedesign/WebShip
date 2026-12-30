// Denoise and dilate the baked lightmaps of a WebShip scene.glb (UE glTF exporter, EPIC_lightmap_textures), before
// compress.mjs:
//   node Tools/three/denoise_lightmaps.mjs <Project> [--strength 1] [--no-dilate] [--radius 8] [--dry] [--glb <path>]
// (--strength default: intake.json "web" denoise_strength, else 1; export-all.ps1 skips the step when "web" denoise is false)
// reads <Project>/WebShip/three/scene.glb, keeps the export as scene_raw.glb next to it, writes scene.glb back with
// each lightmap atlas replaced; prints "WEBSHIP_DENOISE PASS|FAIL ...".
// Per atlas (the coefficient-0 half; the bottom half is coefficient 1):
//   1. coverage: every lightmapped node's lightmap-UV triangles rasterised into the atlas (lightmap_audit.mjs
//      lightmapCoverage), each texel tagged with the lightmap entry that covers it (each entry has its own Scale / Add)
//   2. decode the covered texels to linear colour L * UVW (lightmap_codec.mjs; the directionality is not in it)
//   3. dilate: every uncovered texel takes the colour of its nearest covered texel (8-connected), so the denoiser
//      never sees the padding colour and bilinear / mip sampling at a chart edge reads the chart's own light
//   4. Open Image Denoise, RTLightmap filter (made for lightmaps, HDR only; RT if it fails), on a PFM mosaic where each
//      lightmap entry's charts sit in their own tile with their own dilation (mosaic(): neighbours in the atlas are
//      unrelated objects, and a thin chart denoised among them takes their light). Tiles are ISLANDS (8-connected
//      components of one entry's coverage); islands under 4x4 skip the denoiser. Then the guard (entryGuard): an
//      entry the denoiser made noisier, or that is seam-dominated or tiny, keeps its baked texels (still dilated)
//   5. blend with --strength (1 = the denoiser's output), dilate again from the denoised charts, re-encode: coefficient
//      0 (rgb + LogL) and coefficient 1's alpha (LogL's low bits); coefficient 1's rgb (the directional SH) is kept
//   6. replace the PNG in the GLB's binary chunk in place: the glTF JSON is carried over as parsed, so every field this
//      tool does not know (lightmapScale1 / lightmapAdd1, extras, other extensions) survives as is
// Padding texels also take their source's coefficient-1 rgb (the directional SH). --no-guard / --no-islands turn
// the guard / the island tiles off (measurements), --guard-seam its seam-share limit (1 = no seam rule); --restore puts scene_raw.glb back over a denoised scene.glb.
// Uncovered texels further than --radius from a chart keep their bytes. --no-dilate writes back the covered texels only
// (the denoiser still reads a dilated atlas). Without the OIDN binary: dilation only, said so.
// OIDN: WEBSHIP_OIDN (a path; a .mjs / .js runs with node: the tests' fake), else
// oidn-*\bin\oidnDenoise.exe (newest) where setup-pc.ps1 puts it (tool_paths.mjs), else oidnDenoise on PATH.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { pathToFileURL } from 'node:url';
import { NodeIO } from '@gltf-transform/core';
import { ALL_EXTENSIONS } from '@gltf-transform/extensions';
import { MeshoptDecoder } from 'meshoptimizer';
import sharp from 'sharp';
import { EpicLightmapTextures, EPIC_LIGHTMAP_TEXTURES } from './epic_lightmaps.mjs';
import { toolRoots } from './tool_paths.mjs';
import { lightmapCoverage } from './lightmap_audit.mjs';
import { decodeTexel, encodeTexel, LUMA709 } from './lightmap_codec.mjs';

// the audit's noise / blockiness, on the atlas's union coverage (lightmap_audit.mjs: luminance with the constant
// directionality 0.6, median over fully covered 3x3 of |L - med3x3| / (mean3x3 + 1e-4), blocks of 4)
const DIRECTIONALITY = 0.6, NOISE_EPS = 1e-4, BLOCK = 4;
export const MARKER = 'webship_denoise';   // asset.extras key: this scene.glb is the denoised one, scene_raw.glb its source

// ------------------------------------------------------------------------------------------------ GLB in / out
export function parseGlb(buf) {
  if (buf.readUInt32LE(0) !== 0x46546c67) throw new Error('not a GLB (magic)');
  const total = buf.readUInt32LE(8);
  let o = 12, json = null, bin = null;
  while (o < total) {
    const len = buf.readUInt32LE(o), type = buf.readUInt32LE(o + 4);
    const body = buf.subarray(o + 8, o + 8 + len);
    if (type === 0x4e4f534a) json = JSON.parse(body.toString('utf8'));
    else if (type === 0x004e4942 && !bin) bin = body;
    o += 8 + len;
  }
  if (!json) throw new Error('GLB without a JSON chunk');
  return { json, bin };
}

// replace whole bufferViews of the GLB's binary buffer (buffer 0): replace = Map(bufferView index -> bytes). Every range
// after a replaced view moves by a multiple of 16 (the new bytes are zero-padded to that), so all alignments hold. Any
// JSON object with buffer 0 and a byteOffset is a range (bufferViews, EXT_meshopt_compression's fallback views...):
// all are moved, whatever extension they belong to.
export function rebuildGlb(json, bin, replace) {
  const ranges = [];
  (function walk(v) {
    if (Array.isArray(v)) { v.forEach(walk); return; }
    if (!v || typeof v !== 'object') return;
    if (v.buffer === 0 && typeof v.byteLength === 'number') ranges.push(v);
    for (const k in v) walk(v[k]);
  })(json);
  const binLen = json.buffers[0].byteLength;
  const edits = [...replace].map(([i, bytes]) => {
    const bv = json.bufferViews[i];
    if (bv.buffer !== 0) throw new Error(`bufferView ${i} is not in the GLB's binary chunk`);
    const off = bv.byteOffset || 0, len = bv.byteLength;
    const delta = Math.ceil((bytes.length - len) / 16) * 16;
    return { bv, off, len, bytes, delta };
  }).sort((a, b) => a.off - b.off);
  for (const r of ranges) {   // a range that overlaps a replaced one would be cut in two: refuse
    const ro = r.byteOffset || 0, re = ro + r.byteLength;
    for (const e of edits) if (r !== e.bv && ro < e.off + e.len && re > e.off) throw new Error('a buffer range overlaps a lightmap image');
  }
  const parts = [];
  let at = 0;
  for (const e of edits) {
    parts.push(bin.subarray(at, e.off), e.bytes);
    const pad = e.len + e.delta - e.bytes.length;
    if (pad) parts.push(Buffer.alloc(pad));
    at = e.off + e.len;
  }
  parts.push(bin.subarray(at, binLen));
  const shift = off => { let d = 0; for (const e of edits) if (off >= e.off + e.len) d += e.delta; return d; };
  const moved = ranges.map(r => [r, (r.byteOffset || 0) + shift(r.byteOffset || 0)]);
  for (const [r, off] of moved) if (r.byteOffset !== undefined || off) r.byteOffset = off;
  for (const e of edits) e.bv.byteLength = e.bytes.length;
  const newBin = Buffer.concat(parts);
  json.buffers[0].byteLength = newBin.length;
  const pad4 = (b, fill) => { const p = (4 - (b.length % 4)) % 4; return p ? Buffer.concat([b, Buffer.alloc(p, fill)]) : b; };
  const j = pad4(Buffer.from(JSON.stringify(json), 'utf8'), 0x20), b = pad4(newBin, 0);
  const head = Buffer.alloc(12), jh = Buffer.alloc(8), bh = Buffer.alloc(8);
  head.writeUInt32LE(0x46546c67, 0); head.writeUInt32LE(2, 4); head.writeUInt32LE(12 + 8 + j.length + 8 + b.length, 8);
  jh.writeUInt32LE(j.length, 0); jh.writeUInt32LE(0x4e4f534a, 4);
  bh.writeUInt32LE(b.length, 0); bh.writeUInt32LE(0x004e4942, 4);
  return Buffer.concat([head, jh, j, bh, b]);
}

// ------------------------------------------------------------------------------------------------ PFM
// Portable float map, RGB: "PF\nW H\n-1.0\n" (negative scale = little endian), rows from the BOTTOM up
export function writePfm(file, rgb, W, H) {
  const head = Buffer.from(`PF\n${W} ${H}\n-1.0\n`, 'ascii'), body = Buffer.alloc(W * H * 12);
  for (let y = 0; y < H; y++) {
    const row = H - 1 - y;
    for (let x = 0; x < W * 3; x++) body.writeFloatLE(rgb[y * W * 3 + x], (row * W * 3 + x) * 4);
  }
  fs.writeFileSync(file, Buffer.concat([head, body]));
}

export function readPfm(file) {
  const buf = fs.readFileSync(file);
  let o = 0;
  const token = () => {
    while (/\s/.test(String.fromCharCode(buf[o]))) o++;
    const s = o; while (!/\s/.test(String.fromCharCode(buf[o]))) o++;
    return buf.toString('ascii', s, o);
  };
  const kind = token(), W = Number(token()), H = Number(token()), scale = Number(token());
  o++;   // the single whitespace after the scale
  const ch = kind === 'PF' ? 3 : kind === 'Pf' ? 1 : 0;
  if (!ch) throw new Error(`${file}: not a PFM (${kind})`);
  const le = scale < 0, out = new Float32Array(W * H * 3);
  for (let y = 0; y < H; y++) {
    const row = H - 1 - y;
    for (let x = 0; x < W; x++) for (let c = 0; c < 3; c++) {
      const at = o + ((row * W + x) * ch + (ch === 3 ? c : 0)) * 4;
      out[(y * W + x) * 3 + c] = le ? buf.readFloatLE(at) : buf.readFloatBE(at);
    }
  }
  return { W, H, rgb: out };
}

// ------------------------------------------------------------------------------------------------ OIDN
export function findOidn() {
  if (process.env.WEBSHIP_OIDN) {   // set but wrong: an error, not a silent dilation-only run
    if (!fs.existsSync(process.env.WEBSHIP_OIDN)) throw new Error(`WEBSHIP_OIDN points at a missing file: ${process.env.WEBSHIP_OIDN}`);
    return process.env.WEBSHIP_OIDN;
  }
  for (const base of toolRoots()) {
    try {
      const dirs = fs.readdirSync(base).filter(d => /^oidn-\d/i.test(d))
        .sort((a, b) => b.localeCompare(a, 'en', { numeric: true }));
      for (const d of dirs) {
        const exe = path.join(base, d, 'bin', process.platform === 'win32' ? 'oidnDenoise.exe' : 'oidnDenoise');
        if (fs.existsSync(exe)) return exe;
      }
    } catch { /* no folder */ }
  }
  for (const p of (process.env.PATH || '').split(path.delimiter)) {
    const exe = path.join(p, process.platform === 'win32' ? 'oidnDenoise.exe' : 'oidnDenoise');
    if (p && fs.existsSync(exe)) return exe;
  }
  return null;
}

// RTLightmap (HDR), else RT (HDR). Returns the filter used.
function runOidn(exe, inPfm, outPfm, log) {
  const viaNode = /\.m?js$/i.test(exe);
  for (const filter of ['RTLightmap', 'RT']) {
    const args = ['-f', filter, '--hdr', inPfm, '-o', outPfm];
    const r = spawnSync(viaNode ? process.execPath : exe, viaNode ? [exe, ...args] : args, { encoding: 'utf8', maxBuffer: 64 << 20 });
    if (r.status === 0 && fs.existsSync(outPfm)) return filter;
    log(`  oidnDenoise -f ${filter} failed (exit ${r.status}${r.error ? `, ${r.error.message}` : ''}): ${(r.stderr || r.stdout || '').trim().split('\n').slice(-2).join(' | ')}`);
  }
  throw new Error('oidnDenoise failed with both RTLightmap and RT');
}

// ------------------------------------------------------------------------------------------------ dilation
// Multi-source breadth-first fill, 8-connected: src[t] = the covered texel nearest to t (in steps), dist[t] = the steps
// (0 on a covered texel; 65535 where no chart is reachable, i.e. an atlas without coverage). covered: Uint8Array W*H.
export function dilationMap(covered, W, H) {
  const n = W * H, src = new Int32Array(n).fill(-1), dist = new Uint16Array(n).fill(65535), queue = new Int32Array(n);
  let qh = 0, qt = 0;
  for (let t = 0; t < n; t++) if (covered[t]) { src[t] = t; dist[t] = 0; queue[qt++] = t; }
  while (qh < qt) {
    const t = queue[qh++], x = t % W, y = (t - x) / W, d = dist[t] + 1;
    for (let dy = -1; dy <= 1; dy++) {
      const yy = y + dy;
      if (yy < 0 || yy >= H) continue;
      for (let dx = -1; dx <= 1; dx++) {
        const xx = x + dx;
        if ((!dx && !dy) || xx < 0 || xx >= W) continue;
        const u = yy * W + xx;
        if (src[u] >= 0) continue;
        src[u] = src[t]; dist[u] = Math.min(d, 65534); queue[qt++] = u;
      }
    }
  }
  return { src, dist };
}

// rgb (3 per texel) of every uncovered texel := its source's (in place)
export function dilate(rgb, map) {
  const { src, dist } = map;
  for (let t = 0; t < src.length; t++) if (dist[t] > 0 && src[t] >= 0) {
    const s = src[t] * 3, o = t * 3;
    rgb[o] = rgb[s]; rgb[o + 1] = rgb[s + 1]; rgb[o + 2] = rgb[s + 2];
  }
  return rgb;
}

// ------------------------------------------------------------------------------------------------ metrics
function metrics(rgb, covered, W, H) {
  const L = new Float32Array(W * H);
  for (let t = 0; t < L.length; t++) L[t] = DIRECTIONALITY * (LUMA709[0] * rgb[t * 3] + LUMA709[1] * rgb[t * 3 + 1] + LUMA709[2] * rgb[t * 3 + 2]);
  const ratios = [], nb = new Float32Array(9);
  let across = 0, nAcross = 0, inside = 0, nInside = 0;
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
    const k = y * W + x;
    if (!covered[k]) continue;
    if (x + 1 < W && covered[k + 1]) { const d = Math.abs(L[k + 1] - L[k]); if ((x + 1) % BLOCK === 0) { across += d; nAcross++; } else { inside += d; nInside++; } }
    if (y + 1 < H && covered[k + W]) { const d = Math.abs(L[k + W] - L[k]); if ((y + 1) % BLOCK === 0) { across += d; nAcross++; } else { inside += d; nInside++; } }
    if (x === 0 || y === 0 || x === W - 1 || y === H - 1) continue;
    let full = true, m = 0, s9 = 0;
    for (let dy = -1; dy <= 1 && full; dy++) for (let dx = -1; dx <= 1; dx++) {
      const kk = k + dy * W + dx;
      if (!covered[kk]) { full = false; break; }
      nb[m++] = L[kk]; s9 += L[kk];
    }
    if (full) { nb.sort(); ratios.push(Math.abs(L[k] - nb[4]) / (s9 / 9 + NOISE_EPS)); }
  }
  const r = Float32Array.from(ratios).sort(), q = p => (r.length ? r[Math.round(p * (r.length - 1))] : null);
  let sum = 0; for (const v of r) sum += v;
  // the median is the audit's statistic, but on an atlas most 3x3 windows are flat (Serre_GRP01: median 0 on three of
  // four atlases), so the mean and the 90th percentile say more about the noisy minority
  return { noise: q(0.5), noiseP90: q(0.9), noiseMean: r.length ? sum / r.length : null, noiseSamples: r.length,
    blockiness: nAcross && nInside ? (across / nAcross + 1e-12) / (inside / nInside + 1e-12) : null };
}

// ------------------------------------------------------------------------------------------------ islands + mosaic
// Islands: the 8-connected components of the coverage, a texel joining only texels of its own lightmap entry.
// id[t] = the island of covered texel t (-1 uncovered); list[i] = { e, x0, y0, x1, y1, count }.
export function islands(owner, W, H) {
  const n = owner.length, id = new Int32Array(n).fill(-1), stack = new Int32Array(n), list = [];
  for (let t0 = 0; t0 < n; t0++) {
    if (owner[t0] < 0 || id[t0] >= 0) continue;
    const e = owner[t0], k = list.length, isl = { e, x0: W, y0: H, x1: -1, y1: -1, count: 0 };
    let sp = 0; stack[sp++] = t0; id[t0] = k;
    while (sp) {
      const t = stack[--sp], x = t % W, y = (t - x) / W;
      isl.count++;
      if (x < isl.x0) isl.x0 = x; if (x > isl.x1) isl.x1 = x; if (y < isl.y0) isl.y0 = y; if (y > isl.y1) isl.y1 = y;
      for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) {
        const xx = x + dx, yy = y + dy;
        if ((!dx && !dy) || xx < 0 || yy < 0 || xx >= W || yy >= H) continue;
        const u = yy * W + xx;
        if (owner[u] === e && id[u] < 0) { id[u] = k; stack[sp++] = u; }
      }
    }
    list.push(isl);
  }
  return { id, list };
}

// The atlas packs unrelated charts side by side: denoised as one image, a thin chart takes light from its neighbour in
// the atlas (Serre_GRP01's play equipment, 2-3 texel strips, got noisier). So the texels go into a mosaic: one tile per
// key (an island, or with --no-islands a whole lightmap entry), MARGIN texels of room around its bounding box and GAP
// texels between tiles (shelf packing), and the dilation inside the mosaic fills a tile from its own texels.
// key[t] = the tile of atlas texel t (-1 = not in the mosaic); pos[t] = its mosaic texel.
const MARGIN = 8, GAP = 8, MIN_ISLAND = 4;
export function mosaic(key, W, H) {
  const box = new Map();
  for (let t = 0; t < key.length; t++) {
    const e = key[t];
    if (e < 0) continue;
    const x = t % W, y = (t - x) / W;
    const b = box.get(e);
    if (!b) box.set(e, [x, y, x, y]);
    else { if (x < b[0]) b[0] = x; if (y < b[1]) b[1] = y; if (x > b[2]) b[2] = x; if (y > b[3]) b[3] = y; }
  }
  const tiles = [...box].map(([e, b]) => ({ e, x0: b[0], y0: b[1], w: b[2] - b[0] + 1 + 2 * MARGIN, h: b[3] - b[1] + 1 + 2 * MARGIN }))
    .sort((a, b) => b.h - a.h || b.w - a.w);
  const MW = Math.max(W, ...tiles.map(t => t.w + 2 * GAP));
  let x = GAP, y = GAP, rowH = 0;
  for (const t of tiles) {
    if (x + t.w + GAP > MW) { x = GAP; y += rowH + GAP; rowH = 0; }
    t.mx = x; t.my = y; x += t.w + GAP; rowH = Math.max(rowH, t.h);
  }
  const MH = y + rowH + GAP, byE = new Map(tiles.map(t => [t.e, t]));
  const pos = new Int32Array(key.length).fill(-1), covered = new Uint8Array(MW * MH);
  for (let t = 0; t < key.length; t++) {
    const e = key[t];
    if (e < 0) continue;
    const tl = byE.get(e), ax = t % W, ay = (t - ax) / W;
    const p = (tl.my + MARGIN + ay - tl.y0) * MW + tl.mx + MARGIN + ax - tl.x0;
    pos[t] = p; covered[p] = 1;
  }
  return { MW, MH, pos, covered, tiles: tiles.length };
}

// ------------------------------------------------------------------------------------------------ the entry guard
// Per lightmap entry, on its own covered texels: the audit's noise (median over 3x3 windows of the SAME entry of
// |L - med3x3| / (mean3x3 + 1e-4)) of the baked colour and of the denoised one, and its seam share (covered texels
// with an 8-neighbour not covered by the entry). An entry keeps its baked texels (still dilated) when the denoiser made
// it noisier (after > before * 1.05 + 1e-4: the tolerance absorbs float noise on flat entries, median 0), when it is
// seam-dominated (seam share > GUARD_SEAM: thin strips, where the denoiser mostly sees padding) or tiny (< GUARD_MIN
// covered texels: too few windows to judge), or has no 3x3 window of its own at all ('unjudged'). Returns Map(e -> { covered, seam, before, after, reason|null }).
// Serre_GRP01 measured (2026-12-11): the seam rule (0.6) kept 261 of 442 entries and 1 of 79 noisy nodes improved;
// the noisier-only guard (seam rule off) on whole-entry tiles: zero regressions, 46 of 79 improved, node noise p90
// 0.0295 -> 0.0154. Island tiles made the thin Motion_play charts worse (15 regressions): off by default.
export const GUARD_SEAM = 1, GUARD_MIN = 64, ISLANDS_DEFAULT = false;
export function entryGuard(rgbBefore, rgbAfter, owner, W, H, seamMax = GUARD_SEAM) {
  const lumOf = rgb => { const L = new Float32Array(W * H); for (let t = 0; t < L.length; t++) L[t] = DIRECTIONALITY * (LUMA709[0] * rgb[t * 3] + LUMA709[1] * rgb[t * 3 + 1] + LUMA709[2] * rgb[t * 3 + 2]); return L; };
  const L0 = lumOf(rgbBefore), L1 = lumOf(rgbAfter), st = new Map(), nb0 = new Float32Array(9), nb1 = new Float32Array(9);
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
    const k = y * W + x, e = owner[k];
    if (e < 0) continue;
    let r = st.get(e);
    if (!r) st.set(e, r = { covered: 0, seamN: 0, r0: [], r1: [] });
    r.covered++;
    let full = true, m = 0, s0 = 0, s1 = 0;
    for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) {
      const xx = x + dx, yy = y + dy, kk = yy * W + xx;
      if (xx < 0 || yy < 0 || xx >= W || yy >= H || owner[kk] !== e) { full = false; continue; }
      if (full) { nb0[m] = L0[kk]; nb1[m] = L1[kk]; m++; s0 += L0[kk]; s1 += L1[kk]; }
    }
    if (!full) { r.seamN++; continue; }
    nb0.sort(); nb1.sort();
    r.r0.push(Math.abs(L0[k] - nb0[4]) / (s0 / 9 + NOISE_EPS));
    r.r1.push(Math.abs(L1[k] - nb1[4]) / (s1 / 9 + NOISE_EPS));
  }
  const med = a => { if (!a.length) return null; const s = Float64Array.from(a).sort(); return s[Math.round(0.5 * (s.length - 1))]; };
  const out = new Map();
  for (const [e, r] of st) {
    const before = med(r.r0), after = med(r.r1), seam = r.seamN / r.covered;
    // no 3x3 window inside the entry (a strip 1-2 texels thick): nothing to judge the denoiser by, so it is kept
    const reason = r.covered < GUARD_MIN ? 'tiny' : seam > seamMax ? 'seams' : before === null || after === null ? 'unjudged'
      : after > before * 1.05 + 1e-4 ? 'noisier' : null;
    out.set(e, { covered: r.covered, seam, before, after, reason });
  }
  return out;
}

// ------------------------------------------------------------------------------------------------ one atlas
// px: the atlas RGBA (W x H, modified in place). texels: owner (Int32 entry index per top-half texel, -1 = uncovered).
async function processAtlas({ px, W, H, owner, entries, oidn, strength, writeDilated, radius, tmp, name, log,
  useIslands = ISLANDS_DEFAULT, guard = true, guardSeam = GUARD_SEAM }) {
  const Hh = H / 2, n = W * Hh, covered = new Uint8Array(n);
  const rgb = new Float32Array(n * 3), kk = new Float32Array(n), tex = new Float32Array(5);
  for (let t = 0; t < n; t++) {
    const e = owner[t];
    if (e < 0) continue;
    covered[t] = 1;
    decodeTexel(px, t * 4, px[(t + n) * 4 + 3], entries[e], tex);
    rgb[t * 3] = tex[0]; rgb[t * 3 + 1] = tex[1]; rgb[t * 3 + 2] = tex[2]; kk[t] = tex[3];
  }
  const before = metrics(rgb, covered, W, Hh);
  const map = dilationMap(covered, W, Hh);
  let filter = null, out = rgb, islandStats = null, kept = [], guardStats = null;
  if (oidn) {
    // the denoiser reads a mosaic, not the atlas: one tile per island (or per entry), dilated from itself only.
    // Islands under MIN_ISLAND texels on a side skip the denoiser: a strip that thin is all edge, its tile all padding
    const isl = islands(owner, W, Hh), key = new Int32Array(n).fill(-1);
    const small = isl.list.map(i => useIslands && (i.x1 - i.x0 + 1 < MIN_ISLAND || i.y1 - i.y0 + 1 < MIN_ISLAND));
    for (let t = 0; t < n; t++) if (covered[t] && !small[isl.id[t]]) key[t] = useIslands ? isl.id[t] : owner[t];
    islandStats = { islands: isl.list.length, small: small.filter(Boolean).length,
      smallTexels: isl.list.reduce((s, i, k) => s + (small[k] ? i.count : 0), 0) };
    out = rgb.slice();
    if (key.some(v => v >= 0)) {
      const mo = mosaic(key, W, Hh), mRgb = new Float32Array(mo.MW * mo.MH * 3);
      for (let t = 0; t < n; t++) if (key[t] >= 0) mRgb.set(rgb.subarray(t * 3, t * 3 + 3), mo.pos[t] * 3);
      dilate(mRgb, dilationMap(mo.covered, mo.MW, mo.MH));
      const inP = path.join(tmp, `${name}_in.pfm`), outP = path.join(tmp, `${name}_out.pfm`);
      writePfm(inP, mRgb, mo.MW, mo.MH);
      filter = runOidn(oidn, inP, outP, log);
      const den = readPfm(outP);
      if (den.W !== mo.MW || den.H !== mo.MH) throw new Error(`oidnDenoise returned ${den.W}x${den.H} for ${mo.MW}x${mo.MH}`);
      fs.rmSync(inP, { force: true }); fs.rmSync(outP, { force: true });
      const s = Math.min(Math.max(strength, 0), 1);
      // NaN / infinite -> the baked value; negative -> 0
      for (let t = 0; t < n; t++) if (key[t] >= 0) for (let c = 0; c < 3; c++) {
        const v = den.rgb[mo.pos[t] * 3 + c], o = rgb[t * 3 + c];
        out[t * 3 + c] = Math.max(0, Number.isFinite(v) ? s * v + (1 - s) * o : o);
      }
    }
    // the guard: entries the denoiser did not help keep their baked texels. Judged on what would be written (a trial
    // encode + decode of the covered texels: the 8-bit quantisation adds its own steps to a smoothed chart)
    const trial = Buffer.from(px), written8 = new Float32Array(n * 3);
    for (let t = 0; t < n; t++) if (covered[t]) {
      trial[(t + n) * 4 + 3] = encodeTexel([out[t * 3], out[t * 3 + 1], out[t * 3 + 2]], kk[t], entries[owner[t]], trial, t * 4);
      decodeTexel(trial, t * 4, trial[(t + n) * 4 + 3], entries[owner[t]], tex);
      written8[t * 3] = tex[0]; written8[t * 3 + 1] = tex[1]; written8[t * 3 + 2] = tex[2];
    }
    guardStats = entryGuard(rgb, written8, owner, W, Hh, guardSeam);
    if (guard) {
      const back = new Set();
      for (const [e, g] of guardStats) if (g.reason) { back.add(e); kept.push({ e, ...g }); }
      for (let t = 0; t < n; t++) if (covered[t] && back.has(owner[t])) { out[t * 3] = rgb[t * 3]; out[t * 3 + 1] = rgb[t * 3 + 1]; out[t * 3 + 2] = rgb[t * 3 + 2]; }
    }
  }
  dilate(out, map);   // the padding takes the (denoised) chart edge
  // re-encode: covered texels, and (dilation on) uncovered ones within the radius, with their source's entry and split
  const clamp = { uvw: 0, logL: 0 }, flags = {};
  let written = 0, dilated = 0;
  for (let t = 0; t < n; t++) {
    const d = map.dist[t];
    if (d > 0 && (!writeDilated || d > radius)) continue;
    const s = map.src[t];
    if (s < 0) continue;
    // a covered texel whose colour is exactly the decoded one (a kept entry, the guard, dilation-only, a denoiser that
    // changed nothing) keeps its original bytes: re-encoding from float32 can be one sRGB code off in the darkest codes
    if (d === 0 && out[t * 3] === rgb[t * 3] && out[t * 3 + 1] === rgb[t * 3 + 1] && out[t * 3 + 2] === rgb[t * 3 + 2]) continue;
    flags.uvw = 0; flags.logL = 0;
    px[(t + n) * 4 + 3] = encodeTexel([out[t * 3], out[t * 3 + 1], out[t * 3 + 2]], kk[s], entries[owner[s]], px, t * 4, flags);
    // a padding texel takes its source's directional SH too (coefficient 1's rgb: never rewritten on a covered texel)
    if (d > 0) for (let c = 0; c < 3; c++) px[(t + n) * 4 + c] = px[(s + n) * 4 + c];
    clamp.uvw += flags.uvw; clamp.logL += flags.logL;
    written++; if (d > 0) dilated++;
  }
  // after: decoded from the bytes as written (the 8-bit quantisation included); off = covered texels whose written
  // luminance misses the target by more than 2 % (plus a floor at 0.1 % of the atlas mean: near-black texels)
  const after = new Float32Array(n * 3), lum = (a, t) => LUMA709[0] * a[t * 3] + LUMA709[1] * a[t * 3 + 1] + LUMA709[2] * a[t * 3 + 2];
  let cov = 0, mean = 0, off = 0;
  for (let t = 0; t < n; t++) if (covered[t]) { cov++; mean += lum(out, t); }
  mean /= Math.max(cov, 1);
  for (let t = 0; t < n; t++) if (covered[t]) {
    decodeTexel(px, t * 4, px[(t + n) * 4 + 3], entries[owner[t]], tex);
    after[t * 3] = tex[0]; after[t * 3 + 1] = tex[1]; after[t * 3 + 2] = tex[2];
    const want = lum(out, t);
    if (Math.abs(lum(after, t) - want) > 0.02 * want + 1e-3 * mean) off++;
  }
  return { covered: cov, dilated, written, clampedUvw: clamp.uvw, clampedLogL: clamp.logL, off, filter, before, after: metrics(after, covered, W, Hh),
    islands: islandStats, entriesJudged: guardStats ? guardStats.size : 0, kept, guard: guardStats };
}

// ------------------------------------------------------------------------------------------------ the whole file
// src -> dst (dst = null: nothing written). Returns { atlases[], oidn, elapsed }.
export async function denoiseGlb({ src, dst = null, oidn = findOidn(), strength = 1, dilate: writeDilated = true, radius = 8,
  marker = null, log = console.log, islands: useIslands = ISLANDS_DEFAULT, guard = true, guardSeam = GUARD_SEAM } = {}) {
  const t0 = Date.now();
  const buf = fs.readFileSync(src);
  const { json, bin } = parseGlb(buf);
  const lms = json.extensions && json.extensions[EPIC_LIGHTMAP_TEXTURES] && json.extensions[EPIC_LIGHTMAP_TEXTURES].lightmaps;
  if (!lms || !lms.length) throw new Error(`${path.basename(src)}: no ${EPIC_LIGHTMAP_TEXTURES} lightmaps (exported without bExportLightmaps?)`);
  if ((json.extensionsUsed || []).includes('KHR_texture_basisu')) throw new Error(`${path.basename(src)} is compressed (KTX2): denoise the export (scene.glb) before compress`);
  // geometry through glTF-Transform (read only: the output is the JSON above, not glTF-Transform's write). Its node
  // list is json.nodes in order.
  await MeshoptDecoder.ready;
  const io = new NodeIO().registerExtensions([EpicLightmapTextures, ...ALL_EXTENSIONS]).registerDependencies({ 'meshopt.decoder': MeshoptDecoder });
  const doc = await io.readBinary(new Uint8Array(buf.buffer, buf.byteOffset, buf.byteLength));
  const docNodes = doc.getRoot().listNodes();
  if (docNodes.length !== (json.nodes || []).length) throw new Error('node lists differ between the JSON and glTF-Transform');

  const imageOf = l => json.textures[l.texture.index].source;
  const atlases = new Map();   // image index -> { image, entries: Set, nodes: [[node, entry]] }
  lms.forEach((l, e) => {
    const im = imageOf(l);
    if (!atlases.has(im)) atlases.set(im, { image: im, entries: new Set(), nodes: [] });
    atlases.get(im).entries.add(e);
  });
  (json.nodes || []).forEach((nd, i) => {
    const x = nd.extensions && nd.extensions[EPIC_LIGHTMAP_TEXTURES];
    if (x && lms[x.lightmap] && docNodes[i].getMesh()) atlases.get(imageOf(lms[x.lightmap])).nodes.push([docNodes[i], x.lightmap]);
  });
  log(`${lms.length} lightmap entries in ${atlases.size} atlas${atlases.size === 1 ? '' : 'es'}; ` +
    (oidn ? `Open Image Denoise: ${oidn}` : 'NO Open Image Denoise binary: dilation only (THREE_VIEWER.md section 1)'));

  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'webship-oidn-'));
  const replace = new Map(), results = [];
  try {
    for (const a of atlases.values()) {
      const ta = Date.now(), img = json.images[a.image];
      if (img.bufferView === undefined) throw new Error(`lightmap image ${img.name || a.image} is not in the GLB (uri)`);
      const bv = json.bufferViews[img.bufferView];
      const bytes = bin.subarray(bv.byteOffset || 0, (bv.byteOffset || 0) + bv.byteLength);
      const meta = await sharp(bytes).metadata();
      if (meta.depth && meta.depth !== 'uchar') throw new Error(`lightmap ${img.name}: ${meta.depth} samples (8-bit expected)`);
      const { data, info } = await sharp(bytes, { limitInputPixels: false }).ensureAlpha().raw().toBuffer({ resolveWithObject: true });
      const W = info.width, H = info.height, Hh = H / 2;
      if (H % 2) throw new Error(`lightmap ${img.name}: odd height ${H}`);
      const owner = new Int32Array(W * Hh).fill(-1);
      let conflicts = 0, errors = 0;
      for (const [node, e] of a.nodes) {
        const l = lms[e];
        const c = lightmapCoverage(node.getMesh(), l.coordinateScaleBias, `TEXCOORD_${l.texture.texCoord || 0}`, W, Hh);
        if (c.error) { errors++; continue; }
        for (let j = 0; j < c.mh; j++) for (let i = 0; i < c.mw; i++) if (c.mask[j * c.mw + i]) {
          const t = (c.my0 + j) * W + c.mx0 + i;
          if (owner[t] >= 0 && owner[t] !== e) conflicts++;
          owner[t] = e;
        }
      }
      const name = img.name || `image${a.image}`;
      const px = Buffer.from(data);   // a copy: the original bytes stay readable
      const r = await processAtlas({ px, W, H, owner, entries: lms, oidn, strength, writeDilated, radius, tmp, name: `a${a.image}`, log,
        useIslands, guard, guardSeam });
      const nodeNames = new Map();
      for (const [node, e] of a.nodes) nodeNames.set(e, [...(nodeNames.get(e) || []), node.getName()]);
      for (const k of r.kept) k.nodes = nodeNames.get(k.e) || [];
      r.guardNodes = r.guard ? [...r.guard].map(([e, g]) => ({ e, nodes: nodeNames.get(e) || [], ...g })) : [];
      delete r.guard;
      if (dst) replace.set(img.bufferView, await sharp(px, { raw: { width: W, height: H, channels: 4 } }).png().toBuffer());
      const rec = { texture: name, size: `${W}x${H}`, nodes: a.nodes.length, entries: a.entries.size, ...r,
        coverageErrors: errors, ownerConflicts: conflicts, seconds: +((Date.now() - ta) / 1000).toFixed(1) };
      results.push(rec);
      const f = v => (v === null ? '-' : v.toPrecision(3));
      log(`  ${name} ${rec.size}: noise median ${f(r.before.noise)} -> ${f(r.after.noise)}, p90 ${f(r.before.noiseP90)} -> ` +
        `${f(r.after.noiseP90)}, mean ${f(r.before.noiseMean)} -> ${f(r.after.noiseMean)}; blockiness ${f(r.before.blockiness)} -> ` +
        `${f(r.after.blockiness)}; ${r.covered} covered + ${r.dilated} dilated texels` +
        `${r.clampedUvw || r.clampedLogL ? `, clamped ${r.clampedUvw} hue / ${r.clampedLogL} level (${r.off} covered > 2 % off)` : ''}` +
        `${conflicts ? `, ${conflicts} texels claimed by two entries` : ''}${errors ? `, ${errors} nodes without coverage` : ''}` +
        (r.islands ? `; ${r.islands.islands} islands, ${r.islands.small} under ${MIN_ISLAND}x${MIN_ISLAND} kept as baked (${r.islands.smallTexels} texels)` +
          `; kept ${r.kept.length} of ${r.entriesJudged} entries (${['noisier', 'seams', 'tiny', 'unjudged'].map(k => `${r.kept.filter(x => x.reason === k).length} ${k}`).join(', ')})` : '') +
        ` (${r.filter || 'dilation only'}, ${rec.seconds} s)`);
    }
  } finally { fs.rmSync(tmp, { recursive: true, force: true }); }
  const elapsed = +((Date.now() - t0) / 1000).toFixed(1);
  if (dst) {
    if (marker) {
      json.asset = json.asset || {};
      json.asset.extras = { ...(json.asset.extras || {}), [MARKER]: marker({ filter: results.map(r => r.filter).find(Boolean) || null }) };
    }
    const out = rebuildGlb(json, bin, replace);
    // written next to it, then swapped in: a failed write never leaves half a scene.glb. Windows refuses the swap
    // while another process has the file open (a copy, a server, an audit): retried for a while, then given up
    const part = dst + '.part';
    fs.writeFileSync(part, out);
    for (let i = 0; ; i++) {
      try { fs.renameSync(part, dst); break; } catch (e) {
        if (!['EPERM', 'EBUSY', 'EACCES'].includes(e.code) || i >= 30) {
          fs.rmSync(part, { force: true });
          throw new Error(`${path.basename(dst)} is in use by another program (${e.code}): close it and run again`);
        }
        Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 1000);
      }
    }
  }
  return { atlases: results, oidn, elapsed };
}

// ------------------------------------------------------------------------------------------------ CLI
if (process.argv[1] && import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href) {
  const args = process.argv.slice(2), project = args[0];
  const opt = (name, def) => { const i = args.indexOf('--' + name); return i > 0 ? args[i + 1] : def; };
  if (!project || project.startsWith('--')) {
    console.error('usage: node denoise_lightmaps.mjs <ProjectDir> [--strength 1] [--no-dilate] [--radius 8] [--dry] [--glb <path>] ' +
      '[--no-guard] [--guard-seam 1] [--islands | --no-islands] [--restore]');
    process.exit(2);
  }
  try {
    const glb = opt('glb', path.join(project, 'WebShip', 'three', 'scene.glb'));
    const raw = path.join(path.dirname(glb), path.basename(glb, '.glb') + '_raw.glb');
    if (!fs.existsSync(glb)) throw new Error(`no ${glb} (export the lit scene first)`);
    // --strength, else intake.json "web" denoise_strength, else 1
    const web = (() => { try { return JSON.parse(fs.readFileSync(path.join(project, 'WebShip', 'intake.json'), 'utf8').replace(/^\uFEFF/, '')).web || {}; } catch { return {}; } })();
    const strength = Number(opt('strength', web.denoise_strength ?? 1)), radius = Number(opt('radius', 8));
    if (!(strength >= 0 && strength <= 1)) throw new Error('--strength is 0..1');
    // scene.glb denoised by an earlier run (its marker) -> start again from scene_raw.glb, which is left as is; a fresh
    // export (no marker) is copied to scene_raw.glb first. So the raw copy is only ever the exporter's file.
    const head = parseGlb(readHead(glb)).json;
    const done = head.asset && head.asset.extras && head.asset.extras[MARKER];
    if (done && !fs.existsSync(raw)) throw new Error(`${path.basename(glb)} is already denoised and ${path.basename(raw)} is missing: export again`);
    const src = done ? raw : glb;
    const dry = args.includes('--dry');
    if (args.includes('--restore')) {   // denoising turned off (export-all.ps1, "web" denoise false): back to the export
      if (done) { if (!dry) fs.copyFileSync(raw, glb); console.log(`WEBSHIP_DENOISE PASS restored ${path.basename(raw)} over ${path.basename(glb)}`); }
      else console.log(`WEBSHIP_DENOISE PASS ${path.basename(glb)} is the export as is (nothing to restore)`);
      process.exit(0);
    }
    console.log(`${dry ? 'DRY RUN: ' : ''}${path.basename(src)} -> ${path.basename(glb)}${done ? ' (re-run: from the raw copy)' : `, raw copy ${path.basename(raw)}`}; ` +
      `strength ${strength}, dilation ${args.includes('--no-dilate') ? 'off' : `${radius} texels`}`);
    if (!dry && !done) fs.copyFileSync(glb, raw);
    const res = await denoiseGlb({ src, dst: dry ? null : glb, strength, radius, dilate: !args.includes('--no-dilate'),
      guard: !args.includes('--no-guard'), islands: args.includes('--islands') ? true : (args.includes('--no-islands') ? false : ISLANDS_DEFAULT), guardSeam: Number(opt('guard-seam', GUARD_SEAM)),
      marker: ({ filter }) => ({ time: new Date().toISOString(), raw: path.basename(raw), filter, strength,
        dilate: args.includes('--no-dilate') ? 0 : radius, guard: !args.includes('--no-guard'), islands: args.includes('--islands') ? true : (args.includes('--no-islands') ? false : ISLANDS_DEFAULT) }) });
    const a = res.atlases, f = v => (v === null || v === undefined ? '-' : v.toPrecision(3));
    const mean = k => { const v = a.map(k).filter(x => x !== null); return v.length ? v.reduce((s, x) => s + x, 0) / v.length : null; };
    // the entries the denoiser hurt most (after / before noise), kept by the guard or not
    const judged = a.flatMap(r => r.guardNodes.map(g => ({ ...g, texture: r.texture })))
      .filter(g => g.before !== null && g.after !== null && g.after > g.before * 1.05 + 1e-4)
      .sort((x, y) => (y.after - y.before) - (x.after - x.before));
    if (judged.length) {
      console.log(`worst ${Math.min(10, judged.length)} of ${judged.length} entries the denoiser made noisier (` +
        `${args.includes('--no-guard') ? 'guard OFF: shipped denoised' : 'kept as baked'}):`);
      for (const g of judged.slice(0, 10)) console.log(`  ${g.texture} entry ${g.e} (${g.nodes.join(', ') || '-'}): noise ${f(g.before)} -> ${f(g.after)}, ` +
        `${g.covered} texels, seams ${f(g.seam)}${g.reason && g.reason !== 'noisier' ? `, also ${g.reason}` : ''}`);
    }
    const kept = a.reduce((s, r) => s + r.kept.length, 0), judgedN = a.reduce((s, r) => s + r.entriesJudged, 0);
    if (dry) console.log('(dry run: nothing written)');
    console.log(`WEBSHIP_DENOISE PASS ${a.length} atlases, ${res.oidn ? a[0] && a[0].filter : 'dilation only (no OIDN)'}, ` +
      (res.oidn ? `kept ${kept} entries of ${judgedN} as baked${args.includes('--no-guard') ? ' (guard off)' : ''}, ` : '') +
      `noise p90 ${f(mean(r => r.before.noiseP90))} -> ${f(mean(r => r.after.noiseP90))}, mean ${f(mean(r => r.before.noiseMean))} -> ` +
      `${f(mean(r => r.after.noiseMean))} (averaged over atlases), ${res.elapsed} s`);
  } catch (e) {
    console.error(e.stack || e);
    console.log(`WEBSHIP_DENOISE FAIL ${e.message}`);
    process.exit(1);
  }
}

// the GLB header + JSON chunk only (the marker check must not read 500 MB)
function readHead(file) {
  const fd = fs.openSync(file, 'r');
  try {
    const h = Buffer.alloc(20); fs.readSync(fd, h, 0, 20, 0);
    const jl = h.readUInt32LE(12), b = Buffer.alloc(20 + jl);
    fs.readSync(fd, b, 0, 20 + jl, 0);
    b.writeUInt32LE(20 + jl, 8);   // a GLB of the JSON chunk alone, for parseGlb
    return b;
  } finally { fs.closeSync(fd); }
}
