// Cycles lightmaps into the web export (Docs/PLAN_BLENDER_BAKE.md C3, decision BC3): the Node half of export-all.ps1's
// `cyclesmaps` step. The light bake (Tools/blender/webship_export/light_bake.py) writes linear EXR atlases of Cycles
// irradiance in Blender's units + bake.json; cyclesmaps.py pairs its placements with the nodes of scene.glb (Unreal's
// glTF export of the level imported from the same USD). This file encodes each atlas into UNREAL'S HQ LIGHTMAP FORMAT,
// the one viewer/lightmap_decode.js already decodes, and points the matched nodes at it, so the viewer, light layers,
// compress.mjs (KTX2), the audit and the Quest app take Cycles lightmaps with no new path.
//
// The encode (per atlas, one EPIC_lightmap_textures entry per node: shared texture + Scale / Add, its own scale / bias):
//   colour c = EXR rgb x gain / 0.6
//     gain = intake blender_lights.per_watt: Unreal's units (the intake converted Blender's lights with it; the rest of
//            the export, Lightmass fallbacks, probes, sky, is in those units; PLAN_BLENDER_BAKE 6c's unit rule)
//     / 0.6: the viewer multiplies by DIRECTIONALITY_OFF when an entry has no coefficient 1 (lightmapScale1 / Add1):
//            C4 brings the directional term; until then coefficient 1 is neutral (rgb 128, never read)
//   top half    coefficient 0 = lightmap_codec.mjs encodeTexel(c, k = 1): sRGB byte of sqrt UVW, LogL high byte
//   bottom half coefficient 1 = rgb 128, alpha = LogL low byte (encodeTexel's second return)
//   Scale / Add per atlas from its texels: UVW in [0, s_c] (s_c = the 99.9th percentile of the channel, >= 1: a few
//   saturated texels move L instead of clipping their hue, encodeTexel), LogL from the black point to the brightest.
// Row 0 of the encoded image = the EXR's top row = glTF v 0, which is what bake.json's scale_bias (the viewer's
// coordinateScaleBias) addresses; the viewer samples (uv * sb.xy + sb.zw) * (1, 0.5).
//
// The source: scene.glb as Unreal exported it, kept as scene_lightmass.glb (asset.extras.webship_cycles marks the
// swapped scene.glb; a re-run starts again from the kept copy, and a scene.glb denoised by an earlier run starts from
// its scene_raw.glb). Unmatched nodes keep their Lightmass lightmap (listed in cyclesmaps.json): never left unlit.
//   node cycles_lightmaps.mjs <ProjectDir> [--python <python.exe>] [--bake <dir>] [--restore] [--keep-png]
// --restore: the Unreal export back over a swapped scene.glb (the baker went back to Lightmass).
// Last line: WEBSHIP_CYCLESMAPS PASS|FAIL <summary>.
import fs from 'node:fs';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { encodeTexel, LUMA709 } from './lightmap_codec.mjs';
import { DIRECTIONALITY_OFF, LOG_BLACK_POINT } from './viewer/lightmap_decode.js';
import { parseGlb, rebuildGlb } from './denoise_lightmaps.mjs';

export const MARKER = 'webship_cycles';            // asset.extras key of a scene.glb carrying Cycles lightmaps
export const EXT = 'EPIC_lightmap_textures';
export const COEF1_NEUTRAL = 128;                   // coefficient 1's rgb until C4 (no lightmapScale1: never read)
const HERE = path.dirname(fileURLToPath(import.meta.url));

// ------------------------------------------------------------------------------------------------ EXR in
// three.js' EXRLoader (a devDependency, as for compress.mjs): any compression Blender writes. Returns rgb (3 floats a
// texel) with row 0 = the EXR's TOP row (EXRLoader hands the rows bottom-up, for GL).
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
export function atlasRange(rgb, { uvwQuantile = 0.999 } = {}) {
  const per = [[], [], []];
  let Lmax = 0;
  const step = Math.max(1, Math.floor(rgb.length / 3 / 400000));   // a sample is enough for the percentile
  for (let i = 0, t = 0; i < rgb.length; i += 3, t++) {
    const r = Math.max(0, rgb[i]), g = Math.max(0, rgb[i + 1]), b = Math.max(0, rgb[i + 2]);
    const L = LUMA709[0] * r + LUMA709[1] * g + LUMA709[2] * b;
    if (L > Lmax) Lmax = L;
    if (L > 1e-6 && t % step === 0) { per[0].push(r / L); per[1].push(g / L); per[2].push(b / L); }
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

// ------------------------------------------------------------------------------------------------ the swap
// json / bin = the source GLB (parseGlb), match = cyclesmaps.py's output, atlases = [{ png (bytes), entry }] by index.
// Adds one image + texture per atlas (at the end of the binary chunk) and one lightmap entry per matched node.
// Returns { json, bin } (bin: a new Buffer) and the counts.
export function injectCycles(json, bin, match, atlases, { name = 'Lightmap_Cycles' } = {}) {
  const root = json.extensions && json.extensions[EXT];
  if (!root) throw new Error('scene.glb has no EPIC_lightmap_textures: export the lit scene (a baked map) first');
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
    json.images.push({ name: `${name}_${i}`, mimeType: 'image/png', bufferView: json.bufferViews.length - 1 });
    json.textures.push({ name: `${name}_${i}`, source: json.images.length - 1, sampler });
    texOf.push(json.textures.length - 1);
  });
  let swapped = 0;
  for (const m of match.matched) {
    const n = json.nodes[m.node];
    const e = n && n.extensions && n.extensions[EXT];
    const a = atlases[m.atlas];
    if (!e || !a) throw new Error(`match names node ${m.node} / atlas ${m.atlas}, which the scene / bake do not have`);
    root.lightmaps.push({ name: `cycles_${m.key}`, texture: { index: texOf[m.atlas], texCoord: m.texCoord },
      lightmapScale: a.entry.lightmapScale, lightmapAdd: a.entry.lightmapAdd, coordinateScaleBias: m.scale_bias });
    e.lightmap = root.lightmaps.length - 1;
    swapped++;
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
  return { json, bin: Buffer.concat(parts), swapped, entries: keep.length, unlit, hidden };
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
    const atlases = [];
    for (const a of match.atlases) {
      const { W, H, rgb } = await readExr(a.file);
      if (W !== a.width || H !== a.height) throw new Error(`${a.file}: ${W}x${H}, bake.json says ${a.width}x${a.height}`);
      const enc = encodeAtlas(rgb, W, H, match.gain);
      const png = await pngOf(enc.px, enc.width, enc.height);
      if (args.includes('--keep-png')) fs.writeFileSync(path.join(bakeDir, 'lightmaps', `WSLM_${a.index}_hq.png`), png);
      atlases[a.index] = { png, entry: enc.entry, clip: enc.clip, maxLuminance: enc.maxLuminance, W, H };
      console.log(`atlas ${a.index}: ${W}x${H} -> HQ ${enc.width}x${enc.height}, PNG ${(png.length / 1048576).toFixed(1)} MB, ` +
        `scale ${enc.entry.lightmapScale.map(v => +v.toFixed(3)).join('/')}, add w ${enc.entry.lightmapAdd[3].toFixed(3)}, ` +
        `clipped hue ${(100 * enc.clip.uvw).toFixed(2)} %, level ${(100 * enc.clip.logL).toFixed(2)} %`);
    }
    // 3. the swap
    const { json, bin } = parseGlb(fs.readFileSync(src));
    const lmBefore = lightmapTextures(json).length;
    const out = injectCycles(json, bin, match, atlases);
    const left = lightmapTextures(out.json).filter(t => !/Cycles/.test(t.name));
    const c = match.counts;
    out.json.asset.extras = Object.assign(out.json.asset.extras || {}, { [MARKER]: {
      time: new Date().toISOString(), source: path.basename(src), bake: path.resolve(bakeDir), gain: match.gain,
      matched: c.matched, lightmapped: c.lightmapped_nodes, fallback_lightmass: c.fallback_lightmass, atlases: atlases.length } });
    fs.writeFileSync(glb, writeGlb(out.json, out.bin));
    const mb = atlases.reduce((s, a) => s + a.png.length, 0) / 1048576;
    console.log(`scene.glb: ${out.swapped} nodes on ${atlases.length} Cycles atlas${atlases.length > 1 ? 'es' : ''} (${mb.toFixed(1)} MB PNG), ` +
      `${lmBefore} Lightmass atlases before, ${left.length} still used by fallback nodes (${left.map(t => t.name).join(', ') || '-'})`);
    const warn = c.unmatched ? `; ${c.fallback_lightmass} nodes keep Lightmass, ${c.fallback_unlit} unlit fill, ${c.refused_uv} refused on their UVs, ` +
      `${out.unlit} non-receivers without a lightmap, ${out.hidden} camera-invisible not drawn (cyclesmaps.json)` : '';
    console.log(`WEBSHIP_CYCLESMAPS PASS ${c.matched} of ${c.lightmapped_nodes} lightmapped nodes on Cycles lightmaps x ${match.gain} ` +
      `(Unreal units)${warn}; ${c.unused_placements} of ${c.placements} placements unused; ${((Date.now() - t0) / 1000).toFixed(1)} s`);
  } catch (e) {
    console.error(e.stack || e);
    console.log(`WEBSHIP_CYCLESMAPS FAIL ${e.message}`);
    process.exit(1);
  }
}
