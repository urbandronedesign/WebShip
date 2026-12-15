// Cycles lightmaps into the web export (Docs/PLAN_BLENDER_BAKE.md C3, decision BC3): the Node half of export-all.ps1's
// `cyclesmaps` step. The light bake (Tools/blender/webship_export/light_bake.py) writes linear EXR atlases of Cycles
// irradiance in Blender's units + bake.json; cyclesmaps.py pairs its placements with the nodes of scene.glb (Unreal's
// glTF export of the level imported from the same USD). This file encodes each atlas into UNREAL'S HQ LIGHTMAP FORMAT,
// the one viewer/lightmap_decode.js already decodes, and points the matched nodes at it, so the viewer, light layers,
// compress.mjs (KTX2), the audit and the Quest app take Cycles lightmaps with no new path.
//
// The encode (per atlas, one EPIC_lightmap_textures entry per node: shared texture + Scale / Add, its own scale / bias):
//   colour c = EXR rgb x gain / 0.6                       (an atlas without a direction: C3)
//            = EXR rgb x gain / (SH_DC x k)               (C4, MonoSH: the bake's WSLM_<n>_dir.exr, rgba = d, k)
//     gain = intake blender_lights.per_watt: Unreal's units (the intake converted Blender's lights with it; the rest of
//            the export, Lightmass fallbacks, probes, sky, is in those units; PLAN_BLENDER_BAKE 6c's unit rule)
//     / 0.6: the viewer multiplies by DIRECTIONALITY_OFF when an entry has no coefficient 1 (lightmapScale1 / Add1)
//     C4: the bake gives E(n) = E(n0) (1 + d . n) / k per texel (light_bake.solve_monosh, k = 1 + d . n0, d in Blender's
//         world frame); Unreal's decode is L UVW max(0, dot(SH, (N.yzx, 1))) with SH.w = SH_DC (GetLightMapColorHQ,
//         GPULightmass ConvertToLightSample: coefficient 1 = the luminance SH's L1 over its L0, the colour carries L0),
//         so SH.xyz = SH_DC x d in UE's (y, z, x) = glTF (z, y, x), and c = E(n0) / (SH_DC k): the decode at n0 is E(n0)
//         exactly, a tilted normal reads E(n0) (1 + d . n) / k (encodeDirAtlas)
//   top half    coefficient 0 = lightmap_codec.mjs encodeTexel(c, k = 1): sRGB byte of sqrt UVW, LogL high byte
//   bottom half coefficient 1 = rgb 128 (C3: never read) or SH.xyz through lightmapScale1 / Add1 (C4: per atlas, the
//               0.1 / 99.9th percentiles of each component over the lit texels, as Lightmass' min / max; sRGB-encoded
//               as Unreal's glTF exporter writes both halves), alpha = LogL low byte (encodeTexel's second return)
//   Scale / Add per atlas from its texels: UVW in [0, s_c] (s_c = the 99.9th percentile of the channel, >= 1: a few
//   saturated texels move L instead of clipping their hue, encodeTexel), LogL from the black point to the brightest.
// Row 0 of the encoded image = the EXR's top row = glTF v 0, which is what bake.json's scale_bias (the viewer's
// coordinateScaleBias) addresses; the viewer samples (uv * sb.xy + sb.zw) * (1, 0.5).
//
// The source: scene.glb as Unreal exported it, kept as scene_lightmass.glb (asset.extras.webship_cycles marks the
// swapped scene.glb; a re-run starts again from the kept copy, and a scene.glb denoised by an earlier run starts from
// its scene_raw.glb). Unmatched nodes keep their Lightmass lightmap (listed in cyclesmaps.json): never left unlit.
// L3 (texel density): a placement whose lightmap UV charts the bake scaled apart (bake.json uv_repack) gets the same
// per-chart map on its node's lightmap UVs first (lightmap_repack.mjs); a node whose charts cannot all be paired is
// left without a Cycles lightmap and reported (its tile holds the new layout).
// X1 (Docs/PLAN_BLENDER_BAKE.md "X1 sun"): a bake that took its sun out of the atlases (bake.json sun, per atlas sun_file:
// the sun's visibility V at sun_scale x the atlas, same UVs) gets one more texture per atlas, Lightmap_Cycles_<n>_sun
// (8-bit grey PNG, linear V), named by each of that atlas' lightmap entries as webshipSunMask { index, texCoord } (the
// entry's own coordinateScaleBias addresses it: uv' = uv * sb.xy + sb.zw over the whole mask), and asset.extras
// .webship_cycles.sun = { to_sun (glTF frame), irradiance (three's units), mask_scale } for the viewer
// (lightmap_decode.js SUN_MASK). --sun-scale <k> resamples the masks to k x the atlas (k <= the bake's; a box filter):
// the A/B of the mask's density from one bake.
//   node cycles_lightmaps.mjs <ProjectDir> [--python <python.exe>] [--bake <dir>] [--restore] [--keep-png] [--no-dir] [--sun-scale k]
// --no-dir: ignore the bake's direction (C3's encode, constant 0.6), for A/B.
// --restore: the Unreal export back over a swapped scene.glb (the baker went back to Lightmass).
// Last line: WEBSHIP_CYCLESMAPS PASS|FAIL <summary>.
import fs from 'node:fs';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { encodeTexel, LUMA709, linearToSrgb } from './lightmap_codec.mjs';
import { DIRECTIONALITY_OFF, LOG_BLACK_POINT, SH_DC } from './viewer/lightmap_decode.js';
import { parseGlb, rebuildGlb } from './denoise_lightmaps.mjs';
import { applyRepacks } from './lightmap_repack.mjs';
import { buildQuestSet, setBytes } from './lightmap_quest.mjs';

export const MARKER = 'webship_cycles';            // asset.extras key of a scene.glb carrying Cycles lightmaps
export const EXT = 'EPIC_lightmap_textures';
export const COEF1_NEUTRAL = 128;                   // coefficient 1's rgb of an atlas without a direction (never read)
const HERE = path.dirname(fileURLToPath(import.meta.url));

// ------------------------------------------------------------------------------------------------ EXR in
// three.js' EXRLoader (a devDependency, as for compress.mjs): any compression Blender writes. Returns rgb (3 floats a
// texel) with row 0 = the EXR's TOP row (EXRLoader hands the rows bottom-up, for GL).
// readExr4: all four channels (C4's WSLM_<n>_dir.exr: d.xyz, k), same row order.
export async function readExr4(file) {
  const { EXRLoader } = await import('three/examples/jsm/loaders/EXRLoader.js');
  const { FloatType } = await import('three');
  const l = new EXRLoader(); l.setDataType(FloatType);
  const b = fs.readFileSync(file);
  const r = l.parse(b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength));
  const W = r.width, H = r.height, n = r.data.length / (W * H), px = new Float32Array(W * H * 4);
  for (let y = 0; y < H; y++) {
    const src = (H - 1 - y) * W;
    for (let x = 0; x < W; x++) {
      const s = (src + x) * n, d = (y * W + x) * 4;
      for (let c = 0; c < 4; c++) px[d + c] = c < n ? r.data[s + c] : 1;
    }
  }
  return { W, H, px };
}
export async function readExr(file) {
  const { EXRLoader } = await import('three/examples/jsm/loaders/EXRLoader.js');
  const { FloatType } = await import('three');
  const l = new EXRLoader(); l.setDataType(FloatType);
  const b = fs.readFileSync(file);
  const r = l.parse(b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength));
  const W = r.width, H = r.height, n = r.data.length / (W * H), rgb = new Float32Array(W * H * 3);
  for (let y = 0; y < H; y++) {
    const src = (H - 1 - y) * W;
    for (let x = 0; x < W; x++) {
      const s = (src + x) * n, d = (y * W + x) * 3;
      rgb[d] = r.data[s]; rgb[d + 1] = r.data[s + 1]; rgb[d + 2] = r.data[s + 2];
    }
  }
  return { W, H, rgb };
}

// ------------------------------------------------------------------------------------------------ the encode
const quantile = (vals, q) => {
  if (!vals.length) return 0;
  const a = Float64Array.from(vals).sort();
  return a[Math.min(a.length - 1, Math.max(0, Math.floor(q * (a.length - 1))))];
};

// Scale / Add of one atlas for colours c (already x gain / 0.6): UVW = c / luma709(c) per channel in [0, s_c],
// LogL from log2(black point) to log2(max L + black point).
// The hue range ignores texels darker than 2 % of the median luminance (L2): the hue of a near-black texel is noise (OIDN's
// RTLightmap leaves a few with UVW 14 in blue on the Classroom), and the range is shared by every texel's 8-bit sqrt UVW;
// those few clip their hue, which nobody sees at that level.
export function atlasRange(rgb, { uvwQuantile = 0.999, darkShare = 0.02 } = {}) {
  const per = [[], [], []];
  let Lmax = 0;
  const step = Math.max(1, Math.floor(rgb.length / 3 / 400000));   // a sample is enough for the percentile
  const Ls = [];
  for (let i = 0, t = 0; i < rgb.length; i += 3, t++) {
    if (t % step) continue;
    const L = LUMA709[0] * Math.max(0, rgb[i]) + LUMA709[1] * Math.max(0, rgb[i + 1]) + LUMA709[2] * Math.max(0, rgb[i + 2]);
    if (L > 1e-6) Ls.push(L);
  }
  const floor = Math.max(1e-6, darkShare * quantile(Ls, 0.5));
  for (let i = 0, t = 0; i < rgb.length; i += 3, t++) {
    const r = Math.max(0, rgb[i]), g = Math.max(0, rgb[i + 1]), b = Math.max(0, rgb[i + 2]);
    const L = LUMA709[0] * r + LUMA709[1] * g + LUMA709[2] * b;
    if (L > Lmax) Lmax = L;
    if (L > floor && t % step === 0) { per[0].push(r / L); per[1].push(g / L); per[2].push(b / L); }
  }
  const s = per.map(v => Math.max(1, Math.ceil(quantile(v, uvwQuantile) * 64) / 64));
  const addW = Math.log2(LOG_BLACK_POINT);
  const top = Math.log2(Math.max(Lmax, 1e-3) * 1.02 + LOG_BLACK_POINT);
  return { lightmapScale: [s[0], s[1], s[2], Math.max(top - addW, 1)], lightmapAdd: [0, 0, 0, addW], maxLuminance: Lmax };
}

// rgb (W x H, top row first, Blender units) -> { png: RGBA bytes W x 2H, entry: {lightmapScale, lightmapAdd}, clip }
export function encodeAtlas(rgb, W, H, gain = 1, opts = {}) {
  const k = gain / DIRECTIONALITY_OFF;
  const c = new Float32Array(rgb.length);
  for (let i = 0; i < rgb.length; i++) c[i] = Math.max(0, rgb[i]) * k;
  const range = atlasRange(c, opts);
  const entry = { lightmapScale: range.lightmapScale, lightmapAdd: range.lightmapAdd };
  const px = new Uint8Array(W * 2 * H * 4);
  const off = W * H * 4, v3 = [0, 0, 0];
  let clipUvw = 0, clipL = 0;
  for (let t = 0; t < W * H; t++) {
    v3[0] = c[3 * t]; v3[1] = c[3 * t + 1]; v3[2] = c[3 * t + 2];
    const cl = {};
    const a1 = encodeTexel(v3, 1, entry, px, 4 * t, cl);
    if (cl.uvw) clipUvw++;
    if (cl.logL) clipL++;
    const o1 = off + 4 * t;
    px[o1] = COEF1_NEUTRAL; px[o1 + 1] = COEF1_NEUTRAL; px[o1 + 2] = COEF1_NEUTRAL; px[o1 + 3] = a1;
  }
  return { px, width: W, height: 2 * H, entry, maxLuminance: range.maxLuminance,
    clip: { uvw: clipUvw / (W * H), logL: clipL / (W * H) } };
}

// C4 (MonoSH): rgb (W x H, Blender units, E(n0)) + dir (W x H x 4: d in Blender's world frame, k = 1 + d . n0) ->
// { px, width W, height 2H, entry (+ lightmapScale1 / Add1), clip }. Coefficient 1's range per atlas: the 0.1 / 99.9th
// percentiles of each SH component over texels brighter than 2 % of the median (Lightmass dampens dark texels' share of
// the min / max the same way), widened to at least +-1e-3; components outside clamp.
export function encodeDirAtlas(rgb, dir, W, H, gain = 1, opts = {}) {
  const N = W * H, c = new Float32Array(N * 3), sh = new Float32Array(N * 3);
  for (let t = 0; t < N; t++) {
    const k = dir[4 * t + 3] > 1e-3 ? dir[4 * t + 3] : 1;
    const g = gain / (SH_DC * k);
    for (let ch = 0; ch < 3; ch++) c[3 * t + ch] = Math.max(0, rgb[3 * t + ch]) * g;
    const d = blenderToGltf([dir[4 * t], dir[4 * t + 1], dir[4 * t + 2]]);
    sh[3 * t] = SH_DC * d[2]; sh[3 * t + 1] = SH_DC * d[1]; sh[3 * t + 2] = SH_DC * d[0];
  }
  const range = atlasRange(c, opts);
  // the SH range over the lit texels (the hue's floor rule: 2 % of the median luminance)
  const step = Math.max(1, Math.floor(N / 400000)), Ls = [];
  for (let t = 0; t < N; t += step) { const L = LUMA709[0] * c[3 * t] + LUMA709[1] * c[3 * t + 1] + LUMA709[2] * c[3 * t + 2]; if (L > 1e-6) Ls.push(L); }
  const floor = Math.max(1e-6, 0.02 * quantile(Ls, 0.5));
  const per = [[], [], []];
  for (let t = 0; t < N; t += step) {
    const L = LUMA709[0] * c[3 * t] + LUMA709[1] * c[3 * t + 1] + LUMA709[2] * c[3 * t + 2];
    if (L > floor) for (let ch = 0; ch < 3; ch++) per[ch].push(sh[3 * t + ch]);
  }
  const lo = [], hi = [];
  for (let ch = 0; ch < 3; ch++) {
    let a = quantile(per[ch], 0.001), b = quantile(per[ch], 0.999);
    if (!(b - a > 2e-3)) { const m = 0.5 * (a + b); a = m - 1e-3; b = m + 1e-3; }
    lo.push(a); hi.push(b);
  }
  const entry = { lightmapScale: range.lightmapScale, lightmapAdd: range.lightmapAdd,
    lightmapScale1: [hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2], 0], lightmapAdd1: [lo[0], lo[1], lo[2], SH_DC] };
  const px = new Uint8Array(W * 2 * H * 4), off = N * 4, v3 = [0, 0, 0];
  let clipUvw = 0, clipL = 0, clipSh = 0;
  for (let t = 0; t < N; t++) {
    v3[0] = c[3 * t]; v3[1] = c[3 * t + 1]; v3[2] = c[3 * t + 2];
    const cl = {};
    const a1 = encodeTexel(v3, 1, entry, px, 4 * t, cl);
    if (cl.uvw) clipUvw++;
    if (cl.logL) clipL++;
    const o1 = off + 4 * t;
    let clipped = false;
    for (let ch = 0; ch < 3; ch++) {
      const lin = (sh[3 * t + ch] - lo[ch]) / (hi[ch] - lo[ch]);
      if (lin < -1e-6 || lin > 1 + 1e-6) clipped = true;
      px[o1 + ch] = Math.round(255 * linearToSrgb(Math.min(1, Math.max(0, lin))));
    }
    if (clipped) clipSh++;
    px[o1 + 3] = a1;
  }
  return { px, width: W, height: 2 * H, entry, maxLuminance: range.maxLuminance,
    clip: { uvw: clipUvw / N, logL: clipL / N, sh: clipSh / N } };
}

// ------------------------------------------------------------------------------------------------ tiny props (L2)
// Placements under the bake's tiny_m (thumbtacks, chair feet, paper balls: Docs/PLAN_BLENDER_BAKE.md 6e item 3) have no
// tile: bake.json gives each one colour and an L1 direction, E(n) = rgb x (1 + d . n) (d in Blender's world frame). They
// go into ONE small atlas of constant TINY_TILE x TINY_TILE tiles (a UASTC / BC block each: block compression keeps
// them exact), addressed with coordinateScaleBias [0, 0, u, v] = the tile's centre: every UV of the mesh reads that
// one point (zero derivatives, so always mip 0; bilinear and the viewer's bicubic taps stay inside the tile).
// The direction rides on coefficient 1, the format's own directional term, which the viewer already decodes:
//   dir = max(0, dot(SH, (n.zyx, 1))) with SH.w = SH_DC (lightmap_decode.js), so
//   colour c = rgb x gain / SH_DC (instead of / 0.6) and SH.xyz = SH_DC x d_gltf.zyx  =>  irradiance = rgb x gain x (1 + d . n)
// SH.xyz is stored like Lightmass' (coefficient 1 rgb, sRGB-encoded as the exporter writes both halves) through this
// atlas' lightmapScale1 / lightmapAdd1 = [2k] / [-k] (k = the largest |SH| component).
export const TINY_TILE = 4;                         // light_bake.py TINY_TILE
export const TINY_ATLAS_NAME = 'Lightmap_Cycles_tiny';
const blenderToGltf = d => [d[0], d[2], -d[1]];

// rows: [{ rgb, dir }] (bake.json tiny) -> { px (W x 2H RGBA), width W, height 2H, entry (+ lightmapScale1 / Add1),
// sb: [coordinateScaleBias per row] }
export function encodeTiny(rows, gain = 1) {
  const n = rows.length, per = Math.max(1, Math.ceil(Math.sqrt(n)));
  let W = TINY_TILE; while (W < per * TINY_TILE) W *= 2;
  const cols = W / TINY_TILE;
  let H = TINY_TILE; while (H < Math.ceil(n / cols) * TINY_TILE) H *= 2;
  const c = new Float32Array(W * H * 3), sh = new Float32Array(W * H * 3), sb = [];
  let k = 1e-3;
  rows.forEach((r, i) => {
    const x = (i % cols) * TINY_TILE, y = Math.floor(i / cols) * TINY_TILE;
    const col = r.rgb.map(v => Math.max(0, v) * gain / SH_DC);
    const d = blenderToGltf(r.dir || [0, 0, 0]);
    const s = [SH_DC * d[2], SH_DC * d[1], SH_DC * d[0]];
    k = Math.max(k, ...s.map(Math.abs));
    for (let yy = y; yy < y + TINY_TILE; yy++) for (let xx = x; xx < x + TINY_TILE; xx++) {
      c.set(col, 3 * (yy * W + xx)); sh.set(s, 3 * (yy * W + xx));
    }
    sb.push([0, 0, (x + TINY_TILE / 2) / W, (y + TINY_TILE / 2) / H]);
  });
  const range = atlasRange(c);
  const entry = { lightmapScale: range.lightmapScale, lightmapAdd: range.lightmapAdd,
    lightmapScale1: [2 * k, 2 * k, 2 * k], lightmapAdd1: [-k, -k, -k] };
  const px = new Uint8Array(W * 2 * H * 4), off = W * H * 4, v3 = [0, 0, 0];
  for (let t = 0; t < W * H; t++) {
    v3[0] = c[3 * t]; v3[1] = c[3 * t + 1]; v3[2] = c[3 * t + 2];
    const a1 = encodeTexel(v3, 1, entry, px, 4 * t);
    const o1 = off + 4 * t;
    for (let ch = 0; ch < 3; ch++) {
      const lin = Math.min(1, Math.max(0, (sh[3 * t + ch] + k) / (2 * k)));
      px[o1 + ch] = Math.round(255 * linearToSrgb(lin));
    }
    px[o1 + 3] = a1;
  }
  return { px, width: W, height: 2 * H, entry, sb, maxLuminance: range.maxLuminance, tiles: n };
}

// ------------------------------------------------------------------------------------------------ the swap
// json / bin = the source GLB (parseGlb), match = cyclesmaps.py's output, atlases = [{ png (bytes), entry }] by index.
// Adds one image + texture per atlas (at the end of the binary chunk) and one lightmap entry per matched node.
// A scene.glb with no lightmaps at all (an exterior lit dynamically in Unreal: no Lightmass bake) gets the extension,
// and a matched node without an entry (cyclesmaps.py `new_entry`: its channel found by the bake's UV signature) gets one.
// Returns { json, bin } (bin: a new Buffer) and the counts.
export function injectCycles(json, bin, match, atlases, { name = 'Lightmap_Cycles', quest = null } = {}) {
  if (!(json.extensions && json.extensions[EXT])) {
    if (!match.matched.some(m => m.new_entry)) throw new Error('scene.glb has no EPIC_lightmap_textures and no node was matched on its own UVs');
    json.extensions = Object.assign(json.extensions || {}, { [EXT]: { lightmaps: [] } });
    json.extensionsUsed = [...new Set([...(json.extensionsUsed || []), EXT])];
  }
  const root = json.extensions[EXT];
  json.images = json.images || []; json.textures = json.textures || [];
  const binLen = json.buffers[0].byteLength;
  const parts = [bin.subarray(0, binLen)];
  let at = binLen;
  json.samplers = json.samplers || [];
  // the lightmaps' own sampler when there is one (linear, clamped by default), else a linear one
  const first = root.lightmaps[0];
  let sampler = first && json.textures[first.texture.index] ? json.textures[first.texture.index].sampler : undefined;
  if (sampler === undefined) { json.samplers.push({ magFilter: 9729, minFilter: 9987 }); sampler = json.samplers.length - 1; }
  const texOf = [];
  atlases.forEach((a, i) => {
    const pad = (16 - (at % 16)) % 16;
    if (pad) { parts.push(Buffer.alloc(pad)); at += pad; }
    json.bufferViews.push({ buffer: 0, byteOffset: at, byteLength: a.png.length });
    parts.push(Buffer.from(a.png)); at += a.png.length;
    const nm = a.name || `${name}_${i}`;
    json.images.push({ name: nm, mimeType: 'image/png', bufferView: json.bufferViews.length - 1 });
    json.textures.push({ name: nm, source: json.images.length - 1, sampler });
    texOf.push(json.textures.length - 1);
  });
  // X1: the sun masks, one texture per masked atlas (the lightmaps' sampler: linear, clamped)
  const maskOf = [];
  atlases.forEach((a, i) => {
    if (!a || !a.sunPng) return;
    const pad = (16 - (at % 16)) % 16;
    if (pad) { parts.push(Buffer.alloc(pad)); at += pad; }
    json.bufferViews.push({ buffer: 0, byteOffset: at, byteLength: a.sunPng.length });
    parts.push(Buffer.from(a.sunPng)); at += a.sunPng.length;
    const nm = `${a.name || `${name}_${i}`}_sun`;
    json.images.push({ name: nm, mimeType: 'image/png', bufferView: json.bufferViews.length - 1 });
    json.textures.push({ name: nm, source: json.images.length - 1, sampler });
    maskOf[i] = json.textures.length - 1;
  });
  // the Quest set (lightmap_quest.mjs): its atlases (and sun masks) as more textures; every matched node with a Quest
  // tile gets webshipQuest on its entry (epic_lightmaps.mjs), the viewer's Quest tier reads that one
  const qTex = [], qMask = [];
  for (const a of (quest && quest.atlases) || []) {
    for (const [bytes, nm, list] of [[a.png, a.name, qTex], [a.sunPng, `${a.name}_sun`, qMask]]) {
      if (!bytes) { list.push(undefined); continue; }
      const pad = (16 - (at % 16)) % 16;
      if (pad) { parts.push(Buffer.alloc(pad)); at += pad; }
      json.bufferViews.push({ buffer: 0, byteOffset: at, byteLength: bytes.length });
      parts.push(Buffer.from(bytes)); at += bytes.length;
      json.images.push({ name: nm, mimeType: 'image/png', bufferView: json.bufferViews.length - 1 });
      json.textures.push({ name: nm, source: json.images.length - 1, sampler });
      list.push(json.textures.length - 1);
    }
  }
  let swapped = 0, added = 0, questEntries = 0;
  for (const m of match.matched) {
    const n = json.nodes[m.node];
    if (n && m.new_entry && !(n.extensions && n.extensions[EXT])) n.extensions = Object.assign(n.extensions || {}, { [EXT]: {} });
    const e = n && n.extensions && n.extensions[EXT];
    const a = atlases[m.atlas];
    if (!e || !a) throw new Error(`match names node ${m.node} / atlas ${m.atlas}, which the scene / bake do not have`);
    root.lightmaps.push({ name: `cycles_${m.key}`, texture: { index: texOf[m.atlas], texCoord: m.texCoord },
      lightmapScale: a.entry.lightmapScale, lightmapAdd: a.entry.lightmapAdd, coordinateScaleBias: m.scale_bias,
      ...(a.entry.lightmapScale1 ? { lightmapScale1: a.entry.lightmapScale1, lightmapAdd1: a.entry.lightmapAdd1 } : {}),
      ...(maskOf[m.atlas] !== undefined ? { webshipSunMask: { index: maskOf[m.atlas], texCoord: m.texCoord } } : {}) });
    const qt = quest && quest.tiles && quest.tiles[m.key];
    if (qt) {
      const qa = quest.atlases[qt.atlas];
      root.lightmaps[root.lightmaps.length - 1].webshipQuest = { texture: { index: qTex[qt.atlas], texCoord: m.texCoord },
        lightmapScale: qa.entry.lightmapScale, lightmapAdd: qa.entry.lightmapAdd, coordinateScaleBias: qt.scale_bias,
        ...(qa.entry.lightmapScale1 ? { lightmapScale1: qa.entry.lightmapScale1, lightmapAdd1: qa.entry.lightmapAdd1 } : {}),
        ...(qMask[qt.atlas] !== undefined ? { webshipSunMask: { index: qMask[qt.atlas], texCoord: m.texCoord } } : {}) };
      questEntries++;
    }
    e.lightmap = root.lightmaps.length - 1;
    swapped++;
    if (m.new_entry) added++;
  }
  // non-receivers (cyclesmaps.py: glass, emission-only) lose their lightmap: their own material and the viewer's
  // fill; camera-invisible helpers are not drawn (the node keeps its transform, without its mesh)
  let unlit = 0, hidden = 0;
  for (const u of match.unmatched_nodes || []) {
    const n = json.nodes[u.node];
    if (!n || (u.fallback !== 'none' && u.fallback !== 'hidden')) continue;
    if (n.extensions && n.extensions[EXT]) { delete n.extensions[EXT]; if (!Object.keys(n.extensions).length) delete n.extensions; }
    if (u.fallback === 'hidden') { delete n.mesh; hidden++; } else unlit++;
  }
  // entries no node points at any more (the Lightmass ones every node left) are dropped, so compress.mjs prunes their
  // atlases (an image with no texture use is pruned) and the download holds only what is drawn
  const used = new Set(json.nodes.map(n => n.extensions && n.extensions[EXT] && n.extensions[EXT].lightmap).filter(v => v !== undefined));
  const remap = new Map(), keep = [];
  root.lightmaps.forEach((l, i) => { if (used.has(i)) { remap.set(i, keep.length); keep.push(l); } });
  root.lightmaps = keep;
  for (const n of json.nodes) if (n.extensions && n.extensions[EXT]) n.extensions[EXT].lightmap = remap.get(n.extensions[EXT].lightmap);
  json.buffers[0].byteLength = at;
  return { json, bin: Buffer.concat(parts), swapped, added, entries: keep.length, unlit, hidden, masks: maskOf.filter(v => v !== undefined).length, questEntries };
}

// Cycles' glass (Docs/PLAN_BLENDER_BAKE.md "W + G"): every material carrying the export's glass marker whose Unreal
// name points at a Blender material with a response (cyclesmaps.py glass_by_leaf: {USD material prim leaf: response})
// gets it as extras.webship_glass.cycles (viewer/transparency.js glassResponse). The instance is MI_<leaf>, with
// Unreal's "_<n>_TwoSided" suffix when it made one. Returns how many materials took one.
export const MI_LEAF = /^MI_(.+?)(_\d+_TwoSided)?$/;
export function injectGlass(json, glassByLeaf) {
  let n = 0;
  for (const m of json.materials || []) {
    let k = m.extras && m.extras.webship_glass;
    // the USD prim's leaf: Unreal names the instance MI_<leaf>, or keeps a leaf already named MI_... (Vol3)
    const bare = String(m.name || '').replace(/_\d+_TwoSided$/, '');
    const leaf = [(MI_LEAF.exec(m.name || '') || [])[1], bare].find(l => l && glassByLeaf && glassByLeaf[l]);
    if (!leaf) continue;
    if (!k || typeof k !== 'object') {
      // a Blender glass the Unreal intake did not make a WebShip glass (usd_glass.py takes Principled transmission; a
      // thin Mix(Fresnel, Transparent, Glossy) stays a translucent instance): its marker made here, so the viewer
      // draws it as glass (Vol3's pendant bells: the heuristic clear look reflected the kitchen probe unscaled)
      if (m.alphaMode !== 'BLEND') continue;
      const r = glassByLeaf[leaf];
      const bc = (m.pbrMetallicRoughness && m.pbrMetallicRoughness.baseColorFactor) || [1, 1, 1, 1];
      k = { v: 1, ior: r.factor && r.factor.ior ? r.factor.ior : (r.ior || 1.5), tint: r.tint || bc.slice(0, 3),
            double_sided: !!m.doubleSided, opacity: bc[3] ?? 0.05, fresnel: 1, specular: 0.5, from: 'cycles_lightmaps' };
      m.extras = Object.assign(m.extras || {}, { webship_glass: k });
    }
    k.cycles = glassByLeaf[leaf];
    n++;
  }
  return n;
}

// the lightmap textures still referenced, and which of them are Cycles' (for the report: Lightmass atlases left)
export function lightmapTextures(json) {
  const root = (json.extensions && json.extensions[EXT]) || { lightmaps: [] };
  const used = new Set(root.lightmaps.map(l => l.texture.index));
  return [...used].map(t => ({ texture: t, name: json.textures[t].name || json.images[json.textures[t].source].name }));
}

// GLB writer: the same layout rebuildGlb produces, with the given bin as the whole binary chunk
function writeGlb(json, bin) {
  json.buffers[0].byteLength = bin.length;
  return rebuildGlb(json, bin, new Map());
}

// ------------------------------------------------------------------------------------------------ CLI
function readHead(file) {
  const fd = fs.openSync(file, 'r');
  try {
    const h = Buffer.alloc(20); fs.readSync(fd, h, 0, 20, 0);
    const jl = h.readUInt32LE(12), b = Buffer.alloc(20 + jl);
    fs.readSync(fd, b, 0, 20 + jl, 0);
    b.writeUInt32LE(20 + jl, 8);
    return parseGlb(b).json;
  } finally { fs.closeSync(fd); }
}
const extrasOf = j => (j.asset && j.asset.extras) || {};

// X1: a bake's mask PNG (8-bit grey, sun_scale x the atlas) as a grey PNG at k x the atlas (k <= the bake's: a box filter
// over the bake's texels, so every texel of the result averages the same number of baked ones)
export function boxDownsample(px, W, H, f) {
  if (f === 1) return px;
  const w = W / f, h = H / f, out = new Uint8Array(w * h);
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
    let s = 0;
    for (let j = 0; j < f; j++) for (let i = 0; i < f; i++) s += px[(y * f + j) * W + x * f + i];
    out[y * w + x] = Math.round(s / (f * f));
  }
  return out;
}
export async function maskPng(file, atlasW, atlasH, bakedScale, scale) {
  const sharp = (await import('sharp')).default;
  const { data, info } = await sharp(file, { limitInputPixels: false }).extractChannel(0).raw().toBuffer({ resolveWithObject: true });
  if (info.width !== atlasW * bakedScale || info.height !== atlasH * bakedScale) {
    throw new Error(`${file}: ${info.width}x${info.height}, expected ${bakedScale} x the atlas ${atlasW}x${atlasH}`);
  }
  const k = scale || bakedScale;
  if (!(k <= bakedScale && bakedScale % k === 0)) throw new Error(`--sun-scale ${k}: the bake's masks are x${bakedScale} (1, 2 or 4 dividing it)`);
  const px = boxDownsample(new Uint8Array(data.buffer, data.byteOffset, data.length), info.width, info.height, bakedScale / k);
  const png = await sharp(Buffer.from(px.buffer, px.byteOffset, px.byteLength), { raw: { width: atlasW * k, height: atlasH * k, channels: 1 }, limitInputPixels: false })
    .toColourspace('b-w').png({ compressionLevel: 9 }).toBuffer();
  return { png, px, width: atlasW * k, height: atlasH * k, scale: k };
}

async function pngOf(px, width, height) {
  const sharp = (await import('sharp')).default;
  return sharp(Buffer.from(px.buffer, px.byteOffset, px.byteLength), { raw: { width, height, channels: 4 }, limitInputPixels: false })
    .png({ compressionLevel: 6 }).toBuffer();
}

if (process.argv[1] && import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href) {
  const args = process.argv.slice(2), project = args[0];
  const opt = (k, d) => { const i = args.indexOf('--' + k); return i > 0 ? args[i + 1] : d; };
  if (!project || project.startsWith('--')) {
    console.error('usage: node cycles_lightmaps.mjs <ProjectDir> [--python <python.exe>] [--bake <dir>] [--restore] [--keep-png]');
    process.exit(2);
  }
  try {
    const t0 = Date.now();
    const three = path.join(project, 'WebShip', 'three');
    const glb = path.join(three, 'scene.glb'), kept = path.join(three, 'scene_lightmass.glb'), raw = path.join(three, 'scene_raw.glb');
    if (!fs.existsSync(glb)) throw new Error(`no ${glb} (run the gltf step first)`);
    const ex = extrasOf(readHead(glb));
    if (args.includes('--restore')) {
      if (ex[MARKER] && fs.existsSync(kept)) { fs.copyFileSync(kept, glb); console.log(`WEBSHIP_CYCLESMAPS PASS restored ${path.basename(kept)} over scene.glb (baker lightmass)`); }
      else console.log('WEBSHIP_CYCLESMAPS PASS scene.glb carries no Cycles lightmaps (nothing to restore)');
      process.exit(0);
    }
    // the Unreal export to start from (never a scene.glb this step or the denoiser already changed)
    let src;
    if (ex[MARKER]) {
      if (!fs.existsSync(kept)) throw new Error('scene.glb already carries Cycles lightmaps and scene_lightmass.glb is missing: run the gltf step again');
      src = kept;
    } else if (ex.webship_denoise) {
      if (!fs.existsSync(raw)) throw new Error('scene.glb is denoised and scene_raw.glb is missing: run the gltf step again');
      fs.copyFileSync(raw, kept); src = kept;
    } else { fs.copyFileSync(glb, kept); src = kept; }
    const bakeDir = opt('bake', path.join(project, 'WebShip', 'cycles'));
    const bakeJson = path.join(bakeDir, 'bake.json');
    if (!fs.existsSync(bakeJson)) throw new Error(`no ${bakeJson} (the Cycles bake did not run)`);
    // 1. the pairing (Python: cyclesmaps.py match)
    const matchFile = path.join(three, 'cyclesmaps.json');
    const py = opt('python', process.env.WEBSHIP_PYTHON || 'python');
    const r = spawnSync(py, [path.join(HERE, 'cyclesmaps.py'), 'match', src, bakeJson, matchFile, '--intake',
      path.join(project, 'WebShip', 'intake.json')], { encoding: 'utf8' });
    if (r.status !== 0) throw new Error(`cyclesmaps.py match failed (${r.status}): ${(r.stderr || r.stdout || '').trim().split('\n').slice(-3).join(' | ')}`);
    process.stdout.write(r.stdout);
    const match = JSON.parse(fs.readFileSync(matchFile, 'utf8'));
    if (!match.matched.length) throw new Error('no node of scene.glb matched a baked placement (another level or another bake? see cyclesmaps.json)');
    // 2. the atlases, encoded
    const atlases = [], srcData = [];
    for (const a of match.atlases) {
      const { W, H, rgb } = await readExr(a.file);
      if (W !== a.width || H !== a.height) throw new Error(`${a.file}: ${W}x${H}, bake.json says ${a.width}x${a.height}`);
      // C4: the bake's direction (MonoSH) when it wrote one, else C3's constant-directionality encode
      let dir = null;
      if (a.dir_file && !args.includes('--no-dir')) {
        const dr = await readExr4(a.dir_file);
        if (dr.W !== W || dr.H !== H) throw new Error(`${a.dir_file}: ${dr.W}x${dr.H}, the atlas is ${W}x${H}`);
        dir = dr.px;
      }
      const enc = dir ? encodeDirAtlas(rgb, dir, W, H, match.gain) : encodeAtlas(rgb, W, H, match.gain);
      const png = await pngOf(enc.px, enc.width, enc.height);
      if (args.includes('--keep-png')) fs.writeFileSync(path.join(bakeDir, 'lightmaps', `WSLM_${a.index}_hq.png`), png);
      atlases[a.index] = { png, entry: enc.entry, clip: enc.clip, maxLuminance: enc.maxLuminance, W, H };
      srcData[a.index] = { W, H, rgb, dir, mask: null };
      // X1: the sun's visibility (the bake's sun_file), at --sun-scale or the bake's density
      if (a.sun_file && match.sun) {
        const m = await maskPng(a.sun_file, W, H, a.sun_scale || 1, opt('sun-scale') ? Number(opt('sun-scale')) : null);
        atlases[a.index].sunPng = m.png;
        atlases[a.index].sunScale = m.scale;
        srcData[a.index].mask = { k: m.scale, W: m.width, H: m.height, px: m.px };
        console.log(`atlas ${a.index}: sun mask ${m.width}x${m.height} (x${m.scale} of the atlas, baked x${a.sun_scale}), PNG ${(m.png.length / 1048576).toFixed(2)} MB`);
      }
      console.log(`atlas ${a.index}: ${W}x${H} -> HQ ${enc.width}x${enc.height}, PNG ${(png.length / 1048576).toFixed(1)} MB, ` +
        `scale ${enc.entry.lightmapScale.map(v => +v.toFixed(3)).join('/')}, add w ${enc.entry.lightmapAdd[3].toFixed(3)}, ` +
        `clipped hue ${(100 * enc.clip.uvw).toFixed(2)} %, level ${(100 * enc.clip.logL).toFixed(2)} %` +
        (dir ? `; directional (C4): SH scale ${enc.entry.lightmapScale1.slice(0, 3).map(v => +v.toFixed(3)).join('/')}, ` +
               `add ${enc.entry.lightmapAdd1.slice(0, 3).map(v => +v.toFixed(3)).join('/')}, clipped ${(100 * enc.clip.sh).toFixed(2)} %` : ', no direction (constant 0.6)'));
    }
    // 2a. the Quest tier's own set (lightmap_quest.mjs): every matched placement's tile at its res_quest (bake.json, the
    // automatic budget's Quest allocation), packed into Quest atlases of at most 2048, encoded the same way; only when
    // some tile differs (else one set serves both tiers, as before). The tiny props' atlas is shared by both sets.
    const quest = { atlases: [], tiles: {} };
    if (!args.includes('--no-quest')) {
      const bake = JSON.parse(fs.readFileSync(bakeJson, 'utf8'));
      const byKey = new Map(bake.placements.map(p => [p.key, p]));
      const tiles = [];
      for (const m of match.matched) {
        const p = byKey.get(m.key);
        if (!p || p.tiny || p.atlas === null || p.atlas === undefined || !srcData[p.atlas]) continue;
        tiles.push({ key: m.key, atlas: p.atlas, x: p.tile[0], y: p.tile[1], res: p.res, rq: Math.min(p.res_quest || p.res, p.res) });
      }
      if (tiles.some(t => t.rq < t.res)) {
        const tq = Date.now();
        const qs = buildQuestSet(tiles, srcData, Number(opt('quest-max', 2048)));
        for (const [i, A] of qs.atlases.entries()) {
          const enc = A.dir ? encodeDirAtlas(A.rgb, A.dir, A.W, A.H, match.gain) : encodeAtlas(A.rgb, A.W, A.H, match.gain);
          const png = await pngOf(enc.px, enc.width, enc.height);
          let sunPng = null;
          if (A.mask) {
            const sharp = (await import('sharp')).default;
            sunPng = await sharp(Buffer.from(A.mask.px.buffer, A.mask.px.byteOffset, A.mask.px.byteLength), { raw: { width: A.mask.W, height: A.mask.H, channels: 1 }, limitInputPixels: false })
              .toColourspace('b-w').png({ compressionLevel: 9 }).toBuffer();
          }
          quest.atlases.push({ png, entry: enc.entry, sunPng, sunScale: A.mask ? A.mask.k : null, W: A.W, H: A.H, name: `Lightmap_Cycles_Quest_${i}` });
        }
        quest.tiles = qs.tiles;
        const dk = atlases.filter(Boolean).map(a => [a.W, a.H]), qk = qs.atlases.map(a => [a.W, a.H]);
        const ms = atlases.reduce((k, a) => (a && a.sunScale ? a.sunScale : k), 0);
        const db = setBytes(dk, ms), qb = setBytes(qk, ms);
        quest.record = { tiles: tiles.length, lowered: tiles.filter(t => t.rq < t.res).length, atlases: qk,
          resident_mb: +qb.residentMB.toFixed(2), png_mb: +(quest.atlases.reduce((n, a) => n + a.png.length + (a.sunPng ? a.sunPng.length : 0), 0) / 1048576).toFixed(2),
          desktop: { atlases: dk, resident_mb: +db.residentMB.toFixed(2) } };
        console.log(`Quest set: ${tiles.length} tiles (${quest.record.lowered} lowered) -> ${qk.map(a => a.join('x')).join(', ')}, ` +
          `${quest.record.resident_mb} MB resident (desktop ${quest.record.desktop.resident_mb} MB), PNG ${quest.record.png_mb} MB, ${((Date.now() - tq) / 1000).toFixed(1)} s`);
      } else console.log('Quest set: none (every tile at its desktop size: one set for both tiers)');
    }
    // 2b. tiny props (L2): one constant tile each in a small directional atlas, after the real ones
    const tinyRows = match.matched.filter(m => m.tiny);
    if (tinyRows.length) {
      const enc = encodeTiny(tinyRows.map(m => m.tiny), match.gain);
      const ti = atlases.length;
      tinyRows.forEach((m, i) => { m.atlas = ti; m.scale_bias = enc.sb[i]; });
      const png = await pngOf(enc.px, enc.width, enc.height);
      atlases[ti] = { png, entry: enc.entry, name: TINY_ATLAS_NAME, W: enc.width, H: enc.height / 2, tiny: true };
      console.log(`tiny props: ${tinyRows.length} placements off the atlas -> ${TINY_ATLAS_NAME} ${enc.width}x${enc.height} ` +
        `(${TINY_TILE}x${TINY_TILE} constant tiles, colour + L1 direction on coefficient 1), PNG ${(png.length / 1024).toFixed(1)} KB`);
    }
    // 3. the swap; L3 first: nodes whose lightmap UV charts the bake scaled apart get the same map on their UVs, and
    // a node whose charts cannot all be paired gets no Cycles lightmap (its tile holds the new layout)
    const parsed = parseGlb(fs.readFileSync(src));
    const rp = applyRepacks(parsed.json, parsed.bin, match.matched);
    const { json, bin } = rp;
    if (rp.failed.length) {
      const bad = new Set(rp.failed.map(f => f.node));
      match.matched = match.matched.filter(m => !bad.has(m.node));
      for (const f of rp.failed) console.log(`L3 repack: node ${f.node} (${json.nodes[f.node].name}) left without a Cycles lightmap: ${f.why}`);
    }
    if (rp.rewritten || rp.failed.length) console.log(`L3 repack: ${rp.rewritten} node${rp.rewritten === 1 ? '' : 's'} with lightmap UV charts scaled apart, ${rp.failed.length} failed`);
    const lmBefore = lightmapTextures(json).length;
    const out = injectCycles(json, bin, match, atlases, { quest });
    const sunScale = atlases.reduce((k, a) => (a && a.sunScale ? a.sunScale : k), null);
    const nGlass = injectGlass(out.json, match.glass);
    if (nGlass) console.log(`glass: ${nGlass} materials draw Cycles' glass response (${Object.keys(match.glass).length} in the sidecar)`);
    const left = lightmapTextures(out.json).filter(t => !/Cycles/.test(t.name));
    const c = match.counts;
    out.json.asset.extras = Object.assign(out.json.asset.extras || {}, { [MARKER]: {
      time: new Date().toISOString(), source: path.basename(src), bake: path.resolve(bakeDir), gain: match.gain,
      matched: c.matched, lightmapped: c.lightmapped_nodes, fallback_lightmass: c.fallback_lightmass, atlases: atlases.length,
      ...(quest.record ? { quest: quest.record } : {}),
      ...(out.masks && match.sun ? { sun: { ...match.sun, mask_scale: sunScale, masks: out.masks } } : {}) } });
    if (out.masks) console.log(`X1: ${out.masks} sun masks (x${sunScale}); the sun ${match.sun.light} live in the viewer, ` +
      `irradiance ${match.sun.irradiance.map(v => +v.toFixed(3)).join('/')} (three's units), toward ${match.sun.to_sun.join(', ')} (glTF)`);
    fs.writeFileSync(glb, writeGlb(out.json, out.bin));
    const mb = atlases.reduce((s, a) => s + a.png.length, 0) / 1048576;
    console.log(`scene.glb: ${out.swapped} nodes on ${atlases.length} Cycles atlas${atlases.length > 1 ? 'es' : ''} (${mb.toFixed(1)} MB PNG), ` +
      `${lmBefore} Lightmass atlases before, ${left.length} still used by fallback nodes (${left.map(t => t.name).join(', ') || '-'})`);
    const tinyNote = c.tiny ? ` (${c.tiny} tiny props as one colour + direction)` : '';
    const warn = c.unmatched ? `; ${c.fallback_lightmass} nodes keep Lightmass, ${c.fallback_unlit} unlit fill, ${c.refused_uv} refused on their UVs, ` +
      `${out.unlit} non-receivers without a lightmap, ${out.hidden} camera-invisible not drawn (cyclesmaps.json)` : '';
    const of = out.added ? `${c.mesh_nodes} mesh nodes (${out.added} without a Lightmass lightmap: new entries)` : `${c.lightmapped_nodes} lightmapped nodes`;
    const rpNote = rp.rewritten || rp.failed.length ? `; L3: ${rp.rewritten} nodes' lightmap UVs repacked` +
      (rp.failed.length ? `, ${rp.failed.length} REFUSED (no Cycles lightmap)` : '') : '';
    console.log(`WEBSHIP_CYCLESMAPS PASS ${c.matched - rp.failed.length} of ${of} on Cycles lightmaps x ${match.gain} ` +
      `(Unreal units)${tinyNote}${warn}${rpNote}; ${c.unused_placements} of ${c.placements} placements unused; ${((Date.now() - t0) / 1000).toFixed(1)} s`);
  } catch (e) {
    console.error(e.stack || e);
    console.log(`WEBSHIP_CYCLESMAPS FAIL ${e.message}`);
    process.exit(1);
  }
}
