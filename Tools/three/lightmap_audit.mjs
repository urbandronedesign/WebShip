// Measured quality of the baked lightmaps in a WebShip scene.glb (UE glTF exporter, EPIC_lightmap_textures), per
// lightmapped node: numbers instead of eyeballing the viewer.
//   node Tools/three/lightmap_audit.mjs <Project> [--glb <path>] [--out <json>] [--report <md>] [--worst 20]
// reads <Project>/WebShip/three/scene.glb (the UNCOMPRESSED export: compress.mjs re-encodes the lightmaps as UASTC,
// so a scene_c audit would measure the KTX2 encoder, not the bake), writes WebShip/three/lightmap_audit.json and
// WebShip/reports/bake_quality.md, prints "WEBSHIP_LMAUDIT PASS|FAIL ...".
// Per node: rasterise its lightmap-UV triangles into its atlas (coefficient-0 half) = the coverage mask, decode those
// texels exactly as viewer/lightmap.js does, then measure: waste of the allocated tile, black share, noise, clipping,
// UV islands, seam texels, DXT block signature. Per atlas: coverage / allocation share, pooled blockiness.
import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { NodeIO } from '@gltf-transform/core';
import { ALL_EXTENSIONS } from '@gltf-transform/extensions';
import { MeshoptDecoder } from 'meshoptimizer';
import sharp from 'sharp';
import { EpicLightmapTextures, EPIC_LIGHTMAP_TEXTURES } from './epic_lightmaps.mjs';
import { SRGB_LUT } from './lightmap_codec.mjs';

// Decode constants, copied from viewer/lightmap.js DECODE (= UE GetLightMapColorHQ, LightmapCommon.ush):
//   LogL = lm0.a + lm1.a / 255 - 0.5 / 255; LogL = LogL * Scale.w + Add.w; UVW = lm0.rgb^2 * Scale.rgb + Add.rgb;
// where lm0.rgb is what UE's shader samples: the exported RGB bytes are sRGB-ENCODED (UE's glTF exporter; the viewer
// loads them as sRGB textures, viewer/lightmap_decode.js), so lm0.rgb = SRGB_LUT[byte], and the alpha (LogL) is as is.
// Read as linear (what this audit did until 2026-12) every colour came out too bright and the dark ones far too bright.
//   L = max(exp2(LogL) - 0.01858136, 0); colour = L * Directionality * UVW.
// Directionality: UE computes max(0, dot(SH, (N.yzx, 1))) from coefficient 1's RGB and the surface normal; the
// exporter writes only coefficient 0's scale/add, so the viewer uses UE's constant 0.6 (its value when the
// directional term is off) and so do we: no normal is needed, coefficient 1 contributes its alpha (LogL's low bits)
// only. Units are UE's (the viewer's extra * PI is three's irradiance convention, left out here).
const LOGL_BIAS = 0.5 / 255, LOGL_FLOOR = 0.01858136, DIRECTIONALITY = 0.6;
// luminance of the decoded colour: Rec.709 weights on the linear light (the PNG's RGB is sRGB-encoded: decoded first)
const LUMA = [0.2126, 0.7152, 0.0722];
// black: decoded luminance under max(BLACK_ABS, BLACK_REL * the node's own p95). Relative to the node so a dim but
// lit corner isn't "black"; the absolute floor makes a node that is black everywhere (p95 ~ 0) score 1.
const BLACK_ABS = 0.002, BLACK_REL = 0.01;
const NOISE_EPS = 1e-4;              // |L - median3x3| / (mean3x3 + eps)
const BLOCK = 4;                     // DXT/BC block edge, aligned on the atlas origin

export const THRESHOLDS = {
  black: `L < max(${BLACK_ABS}, ${BLACK_REL} * node p95)`, noise: `median over fully covered 3x3 of |L - med3x3| / (mean3x3 + ${NOISE_EPS})`,
  clip: 'any of raw R,G,B == 255 in the coefficient-0 half', islands: '4-connected components of the coverage mask (texel-centre rasterisation: a chart thinner than a texel can split)',
  edge: 'covered texels with an uncovered 4-neighbour', blockiness: `mean |dL| across ${BLOCK}-texel block boundaries / mean |dL| inside blocks`,
  waste: '1 - covered / allocated, allocated = round(sb0*W) * round(sb1*H/2)', directionality: DIRECTIONALITY,
  luminance: 'Rec.709 of the decoded linear colour (UE units, no PI)',
};

const pct = (sorted, p) => sorted.length ? sorted[Math.min(sorted.length - 1, Math.max(0, Math.round(p * (sorted.length - 1))))] : null;
const median = a => { if (!a.length) return null; const s = Float64Array.from(a).sort(); return pct(s, 0.5); };
const r4 = v => (v === null || v === undefined || !Number.isFinite(v)) ? v ?? null : +v.toPrecision(4);

// UV accessor -> Float32Array (glTF-Transform's getElement denormalises normalized integer accessors)
function floats(acc) {
  const n = acc.getCount(), k = acc.getElementSize(), out = new Float32Array(n * k), el = [];
  if (!acc.getNormalized() && acc.getArray() instanceof Float32Array) return acc.getArray();
  for (let i = 0; i < n; i++) { acc.getElement(i, el); for (let c = 0; c < k; c++) out[i * k + c] = el[c]; }
  return out;
}

// texel centres (i + 0.5, j + 0.5) inside or ON the triangle (edge functions, either winding)
export function rasterise(ax, ay, bx, by, cx, cy, mask, mx0, my0, mw, mh, W, Hh) {
  const area = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax);
  if (area === 0 || !Number.isFinite(area)) return;
  const s = area > 0 ? 1 : -1, eps = -1e-7 * Math.abs(area);
  const x0 = Math.max(0, Math.ceil(Math.min(ax, bx, cx) - 0.5)), x1 = Math.min(W - 1, Math.floor(Math.max(ax, bx, cx) - 0.5));
  const y0 = Math.max(0, Math.ceil(Math.min(ay, by, cy) - 0.5)), y1 = Math.min(Hh - 1, Math.floor(Math.max(ay, by, cy) - 0.5));
  for (let j = y0; j <= y1; j++) {
    const py = j + 0.5;
    for (let i = x0; i <= x1; i++) {
      const px = i + 0.5;
      const w0 = s * ((bx - ax) * (py - ay) - (by - ay) * (px - ax));
      const w1 = s * ((cx - bx) * (py - by) - (cy - by) * (px - bx));
      const w2 = s * ((ax - cx) * (py - cy) - (ay - cy) * (px - cx));
      if (w0 >= eps && w1 >= eps && w2 >= eps) mask[(j - my0) * mw + (i - mx0)] = 1;
    }
  }
}

// The coverage of one mesh's lightmap UVs in its atlas (coefficient-0 half, W x Hh texels): every texel whose centre
// lies in or on one of its triangles. sb = the entry's coordinateScaleBias, attr = 'TEXCOORD_<n>'. Returns the mask
// over the UVs' bounding box { mask, mx0, my0, mw, mh } (mask[(y - my0) * mw + x - mx0] = 1), the triangle count and
// the skipped / missing primitive counts, or { error }. Shared with denoise_lightmaps.mjs.
export function lightmapCoverage(mesh, sb, attr, W, Hh) {
  const out = { triangles: 0 };
  // glTF UV (0,0) = the image's first row (three loads glTF textures with flipY false; sharp's rows start at the top):
  // texel = (u' * W, v' * H/2), u' = u*sb0 + sb2, v' = v*sb1 + sb3; the shader's * (1, 0.5) is the H/2
  const tris = [];
  let bx0 = Infinity, by0 = Infinity, bx1 = -Infinity, by1 = -Infinity;
  for (const prim of mesh.listPrimitives()) {
    if (prim.getMode() !== 4) { out.skippedPrimitives = (out.skippedPrimitives || 0) + 1; continue; }   // TRIANGLES only
    const uv = prim.getAttribute(attr);
    if (!uv) { out.missingUv = (out.missingUv || 0) + 1; continue; }
    const f = floats(uv), n = uv.getCount(), xy = new Float32Array(n * 2);
    for (let i = 0; i < n; i++) {
      const x = xy[i * 2] = (f[i * 2] * sb[0] + sb[2]) * W, y = xy[i * 2 + 1] = (f[i * 2 + 1] * sb[1] + sb[3]) * Hh;
      if (x < bx0) bx0 = x; if (x > bx1) bx1 = x; if (y < by0) by0 = y; if (y > by1) by1 = y;
    }
    const idx = prim.getIndices() ? prim.getIndices().getArray() : null;
    const cnt = idx ? idx.length : n;
    tris.push({ xy, idx, cnt });
    out.triangles += Math.floor(cnt / 3);
  }
  if (!tris.length) return { ...out, error: `no ${attr}` };
  const mx0 = Math.max(0, Math.floor(bx0)), my0 = Math.max(0, Math.floor(by0));
  const mx1 = Math.min(W - 1, Math.ceil(bx1)), my1 = Math.min(Hh - 1, Math.ceil(by1));
  if (mx1 < mx0 || my1 < my0) return { ...out, error: 'UVs outside the atlas' };
  const mw = mx1 - mx0 + 1, mh = my1 - my0 + 1, mask = new Uint8Array(mw * mh);
  for (const { xy, idx, cnt } of tris) for (let t = 0; t + 2 < cnt; t += 3) {
    const a = idx ? idx[t] : t, b = idx ? idx[t + 1] : t + 1, c = idx ? idx[t + 2] : t + 2;
    rasterise(xy[a * 2], xy[a * 2 + 1], xy[b * 2], xy[b * 2 + 1], xy[c * 2], xy[c * 2 + 1], mask, mx0, my0, mw, mh, W, Hh);
  }
  return { ...out, mask, mx0, my0, mw, mh };
}

async function decodeAtlas(texture) {
  const { data, info } = await sharp(Buffer.from(texture.getImage()), { limitInputPixels: false })
    .ensureAlpha().raw().toBuffer({ resolveWithObject: true });
  if (info.channels !== 4) throw new Error(`lightmap ${texture.getName()}: ${info.channels} channels`);
  if (info.height % 2) throw new Error(`lightmap ${texture.getName()}: odd height ${info.height}`);
  return { name: texture.getName(), W: info.width, H: info.height, px: data };
}

function auditNode(node, lm, atlas) {
  const { W, H, px } = atlas, Hh = H / 2;
  const sb = lm.get('coordinateScaleBias'), sc = lm.get('lightmapScale'), ad = lm.get('lightmapAdd');
  const tc = lm.getTextureInfo().getTexCoord() || 0, attr = `TEXCOORD_${tc}`;
  const mesh = node.getMesh();
  const rec = { node: node.getName(), mesh: mesh ? mesh.getName() : null, texture: atlas.name, atlas: `${W}x${H}`,
    texCoord: tc, coordinateScaleBias: sb, triangles: 0 };
  if (!mesh) return { ...rec, error: 'no mesh' };
  // a constant entry (Cycles tiny props, Docs/PLAN_BLENDER_BAKE.md 6e item 3: scale 0, bias = a 4 x 4 tile's centre): one
  // value, no coverage / noise / edges to measure (its direction rides on coefficient 1)
  if (sb[0] === 0 && sb[1] === 0) {
    const x = Math.min(W - 1, Math.max(0, Math.floor(sb[2] * W))), y = Math.min(Hh - 1, Math.max(0, Math.floor(sb[3] * Hh)));
    const o = (y * W + x) * 4, o1 = ((y + Hh) * W + x) * 4;
    const logL = (px[o + 3] / 255 + px[o1 + 3] / 255 / 255 - LOGL_BIAS) * sc[3] + ad[3];
    const l = Math.max(2 ** logL - LOGL_FLOOR, 0) * DIRECTIONALITY;
    let lum = 0;
    for (let ch = 0; ch < 3; ch++) { const v = SRGB_LUT[px[o + ch]]; lum += LUMA[ch] * l * (v * v * sc[ch] + ad[ch]); }
    return { ...rec, constant: true, allocated: 16, covered: 1, luminance: { mean: lum, p5: lum, p50: lum, p95: lum, max: lum },
      blackShare: lum < BLACK_ABS ? 1 : 0, clipShare: 0, noise: null, noiseSamples: 0 };
  }
  const uvc = lightmapCoverage(mesh, sb, attr, W, Hh);
  rec.triangles = uvc.triangles;
  if (uvc.skippedPrimitives) rec.skippedPrimitives = uvc.skippedPrimitives;
  if (uvc.missingUv) rec.missingUv = uvc.missingUv;
  if (uvc.error) return { ...rec, error: uvc.error };
  const { mask, mx0, my0, mw, mh } = uvc;

  // the allocated tile: sb maps the node's [0,1] lightmap UVs onto its tile of the coefficient-0 half
  const tx0 = sb[2] * W, ty0 = sb[3] * Hh, tw = Math.round(sb[0] * W), th = Math.round(sb[1] * Hh);
  rec.allocated = tw * th;
  rec.tile = [+tx0.toFixed(2), +ty0.toFixed(2), tw, th];

  // decode every covered texel
  const L = new Float32Array(mw * mh).fill(NaN);
  let covered = 0, clipped = 0, outside = 0, cx0 = Infinity, cy0 = Infinity, cx1 = -1, cy1 = -1;
  for (let j = 0; j < mh; j++) for (let i = 0; i < mw; i++) {
    const k = j * mw + i;
    if (!mask[k]) continue;
    const x = mx0 + i, y = my0 + j, o = (y * W + x) * 4, o1 = ((y + Hh) * W + x) * 4;
    covered++;
    if (x < cx0) cx0 = x; if (x > cx1) cx1 = x; if (y < cy0) cy0 = y; if (y > cy1) cy1 = y;
    if (x < Math.floor(tx0) || x >= Math.ceil(tx0) + tw || y < Math.floor(ty0) || y >= Math.ceil(ty0) + th) outside++;
    if (px[o] === 255 || px[o + 1] === 255 || px[o + 2] === 255) clipped++;
    const logL = (px[o + 3] / 255 + px[o1 + 3] / 255 / 255 - LOGL_BIAS) * sc[3] + ad[3];
    const l = Math.max(2 ** logL - LOGL_FLOOR, 0) * DIRECTIONALITY;
    let lum = 0;
    for (let ch = 0; ch < 3; ch++) { const v = SRGB_LUT[px[o + ch]]; lum += LUMA[ch] * l * (v * v * sc[ch] + ad[ch]); }
    L[k] = lum;
  }
  rec.covered = covered;
  if (!covered) return { ...rec, error: 'no texel centre covered (UV triangles thinner than a texel)' };
  rec.waste = rec.allocated > 0 ? 1 - covered / rec.allocated : null;
  rec.coverageBox = [cx0, cy0, cx1 - cx0 + 1, cy1 - cy0 + 1];
  rec.outsideTile = outside;   // > 0: the UVs leave [0,1] or sb isn't the tile (flagged)
  if (outside) rec.tileMismatch = true;

  const vals = new Float32Array(covered);
  for (let k = 0, n = 0; k < L.length; k++) if (mask[k]) vals[n++] = L[k];
  vals.sort();
  let sum = 0; for (const v of vals) sum += v;
  const p95 = pct(vals, 0.95), thr = Math.max(BLACK_ABS, BLACK_REL * p95);
  let black = 0; for (const v of vals) { if (v < thr) black++; else break; }   // sorted
  rec.luminance = { mean: sum / covered, p5: pct(vals, 0.05), p50: pct(vals, 0.5), p95, max: vals[covered - 1] };
  rec.blackShare = black / covered;
  rec.clipShare = clipped / covered;

  // noise, edges, blockiness in one sweep over the mask
  const nb = new Float32Array(9), ratios = [];
  let edge = 0, across = 0, nAcross = 0, inside = 0, nInside = 0;
  const cov = (i, j) => i >= 0 && j >= 0 && i < mw && j < mh && mask[j * mw + i] === 1;
  for (let j = 0; j < mh; j++) for (let i = 0; i < mw; i++) {
    const k = j * mw + i;
    if (!mask[k]) continue;
    if (!cov(i - 1, j) || !cov(i + 1, j) || !cov(i, j - 1) || !cov(i, j + 1)) edge++;
    if (cov(i + 1, j)) { const d = Math.abs(L[k + 1] - L[k]); if ((mx0 + i + 1) % BLOCK === 0) { across += d; nAcross++; } else { inside += d; nInside++; } }
    if (cov(i, j + 1)) { const d = Math.abs(L[k + mw] - L[k]); if ((my0 + j + 1) % BLOCK === 0) { across += d; nAcross++; } else { inside += d; nInside++; } }
    if (i > 0 && j > 0 && i < mw - 1 && j < mh - 1) {
      let full = true, m = 0, s9 = 0;
      for (let dj = -1; dj <= 1 && full; dj++) for (let di = -1; di <= 1; di++) {
        const kk = k + dj * mw + di;
        if (!mask[kk]) { full = false; break; }
        nb[m++] = L[kk]; s9 += L[kk];
      }
      if (full) { nb.sort(); ratios.push(Math.abs(L[k] - nb[4]) / (s9 / 9 + NOISE_EPS)); }
    }
  }
  rec.noise = ratios.length ? median(ratios) : null;
  rec.noiseSamples = ratios.length;
  rec.edgeTexels = edge;
  rec.edgeShare = edge / covered;
  // a flat region has no gradient on either side: eps keeps it at 1 (no signature) instead of 0/0. Its absolute part
  // ignores steps far below "black": Serre_GRP01's near-black nodes (L ~ 1e-6) scored 4081 on 8-bit rounding alone
  const bEps = 0.01 * BLACK_ABS + 1e-3 * (sum / covered);
  rec.blockiness = nAcross && nInside ? (across / nAcross + bEps) / (inside / nInside + bEps) : null;
  rec._block = { across, nAcross, inside, nInside };

  // islands: 4-connected components (iterative flood fill)
  const seen = new Uint8Array(mask.length), stack = new Int32Array(mask.length);
  let islands = 0;
  for (let k0 = 0; k0 < mask.length; k0++) {
    if (!mask[k0] || seen[k0]) continue;
    islands++;
    let sp = 0; stack[sp++] = k0; seen[k0] = 1;
    while (sp) {
      const k = stack[--sp], i = k % mw;
      if (i > 0 && mask[k - 1] && !seen[k - 1]) { seen[k - 1] = 1; stack[sp++] = k - 1; }
      if (i < mw - 1 && mask[k + 1] && !seen[k + 1]) { seen[k + 1] = 1; stack[sp++] = k + 1; }
      if (k >= mw && mask[k - mw] && !seen[k - mw]) { seen[k - mw] = 1; stack[sp++] = k - mw; }
      if (k + mw < mask.length && mask[k + mw] && !seen[k + mw]) { seen[k + mw] = 1; stack[sp++] = k + mw; }
    }
  }
  rec.islands = islands;
  rec.islandsPer1kTris = rec.triangles ? islands / rec.triangles * 1000 : null;
  rec._mask = { mask, mx0, my0, mw, mh };
  return rec;
}

// the core, without files: { nodes[], atlases[], summary, thresholds, elapsed }
export async function audit({ glbPath, log = console.log } = {}) {
  const t0 = Date.now();
  await MeshoptDecoder.ready;
  const io = new NodeIO().registerExtensions([EpicLightmapTextures, ...ALL_EXTENSIONS])
    .registerDependencies({ 'meshopt.decoder': MeshoptDecoder });
  const doc = await io.read(glbPath);
  const root = doc.getRoot();
  const used = root.listExtensionsUsed().map(e => e.extensionName);
  if (used.includes('KHR_texture_basisu') || root.listTextures().some(t => t.getMimeType() === 'image/ktx2'))
    throw new Error(`${path.basename(glbPath)} is compressed (KTX2): this tool reads the uncompressed export (WebShip/three/scene.glb)`);
  const meshNodes = root.listNodes().filter(n => n.getMesh());
  const lit = root.listNodes().map(n => [n, n.getExtension(EPIC_LIGHTMAP_TEXTURES)]).filter(([, l]) => l && l.getTexture());
  log(`${meshNodes.length} mesh nodes, ${lit.length} lightmapped (read in ${((Date.now() - t0) / 1000).toFixed(1)} s)`);

  const atlases = new Map();   // Texture -> decoded atlas + accumulators
  for (const [, l] of lit) if (!atlases.has(l.getTexture())) {
    const a = await decodeAtlas(l.getTexture());
    a.union = new Uint8Array(a.W * a.H / 2); a.nodes = 0; a.allocated = 0; a.block = { across: 0, nAcross: 0, inside: 0, nInside: 0 };
    atlases.set(l.getTexture(), a);
  }
  const nodes = [];
  lit.forEach(([node, l], n) => {
    const a = atlases.get(l.getTexture());
    const r = auditNode(node, l, a);
    a.nodes++;
    if (!r.error && r.constant) a.allocated += r.allocated;      // a constant tile (tiny prop): no coverage to merge
    else if (!r.error) {
      a.allocated += r.allocated;
      const { mask, mx0, my0, mw, mh } = r._mask;
      for (let j = 0; j < mh; j++) for (let i = 0; i < mw; i++) if (mask[j * mw + i]) a.union[(my0 + j) * a.W + mx0 + i] = 1;
      for (const k in a.block) a.block[k] += r._block[k];
    }
    delete r._mask; delete r._block;
    nodes.push(r);
    if ((n + 1) % 100 === 0) log(`  ${n + 1}/${lit.length} nodes (${((Date.now() - t0) / 1000).toFixed(1)} s)`);
  });

  const atlasOut = [...atlases.values()].map(a => {
    let u = 0; for (const v of a.union) u += v;
    const half = a.W * a.H / 2, b = a.block, eps = 1e-12;
    return { texture: a.name, size: `${a.W}x${a.H}`, nodes: a.nodes, coveredShare: r4(u / half), allocatedShare: r4(a.allocated / half),
      blockiness: b.nAcross && b.nInside ? r4((b.across / b.nAcross + eps) / (b.inside / b.nInside + eps)) : null };
  });
  const ok = nodes.filter(r => !r.error);
  const med = k => r4(median(ok.map(r => r[k]).filter(v => v !== null && v !== undefined)));
  const summary = {
    meshNodes: meshNodes.length, lightmapped: lit.length, audited: ok.length, errors: nodes.length - ok.length,
    atlases: atlasOut.length, tileMismatch: ok.filter(r => r.tileMismatch).length,
    totals: { triangles: ok.reduce((s, r) => s + r.triangles, 0), covered: ok.reduce((s, r) => s + r.covered, 0),
      allocated: ok.reduce((s, r) => s + r.allocated, 0) },
    medians: Object.fromEntries(['waste', 'blackShare', 'noise', 'clipShare', 'islands', 'edgeShare', 'blockiness', 'islandsPer1kTris']
      .map(k => [k, med(k)])),
  };
  for (const r of ok) {    // rounded for the JSON (raw values only feed the sort above)
    for (const k of ['waste', 'blackShare', 'clipShare', 'noise', 'edgeShare', 'blockiness', 'islandsPer1kTris']) r[k] = r4(r[k]);
    for (const k in r.luminance) r.luminance[k] = r4(r.luminance[k]);
  }
  return { glb: path.basename(glbPath), nodes, atlases: atlasOut, summary, thresholds: THRESHOLDS,
    elapsed: +((Date.now() - t0) / 1000).toFixed(1) };
}

const fmt = v => v === null || v === undefined ? '-' : typeof v === 'number' ? (Number.isInteger(v) ? String(v) : v.toPrecision(3)) : String(v);
const esc = s => String(s ?? '-').replace(/\|/g, '\\|');

export function report(res, { title = 'Lightmap bake quality', exported = null, worst = 20 } = {}) {
  const s = res.summary, ok = res.nodes.filter(r => !r.error);
  const lines = [`# ${title}`, '',
    `Measured from \`${res.glb}\`${exported ? ` (exported ${exported})` : ''} by \`Tools/three/lightmap_audit.mjs\` in ${res.elapsed} s.`, '',
    `${s.lightmapped} of ${s.meshNodes} mesh nodes carry a lightmap, in ${s.atlases} atlas${s.atlases === 1 ? '' : 'es'}; ` +
    `${s.audited} audited${s.errors ? `, ${s.errors} could not be (see the JSON: \`error\`)` : ''}. ` +
    `Their UVs cover ${s.totals.covered.toLocaleString('en')} texels of ${s.totals.allocated.toLocaleString('en')} allocated ` +
    `(${fmt(1 - s.totals.covered / s.totals.allocated)} wasted overall). Medians per node: waste ${fmt(s.medians.waste)}, ` +
    `black ${fmt(s.medians.blackShare)}, noise ${fmt(s.medians.noise)}, clipped ${fmt(s.medians.clipShare)}, ` +
    `islands ${fmt(s.medians.islands)}, seam texels ${fmt(s.medians.edgeShare)}, blockiness ${fmt(s.medians.blockiness)}.` +
    (s.tileMismatch ? ` ${s.tileMismatch} node(s) have texels outside their allocated tile (UVs outside [0,1]).` : ''), '',
    '## Atlases', '', '| Texture | Size | Nodes | Covered | Allocated | Blockiness |', '|---|---|---:|---:|---:|---:|',
    ...res.atlases.map(a => `| ${esc(a.texture)} | ${a.size} | ${a.nodes} | ${fmt(a.coveredShare)} | ${fmt(a.allocatedShare)} | ${fmt(a.blockiness)} |`), ''];
  const table = (head, key, rows, cols) => {
    lines.push(`## Worst ${rows.length}: ${head}`, '', `| Node | Mesh | ${key} | ${cols.map(c => c[0]).join(' | ')} |`,
      `|---|---|---:|${cols.map(() => '---:').join('|')}|`,
      ...rows.map(r => `| ${esc(r.node)} | ${esc(r.mesh)} | ${fmt(r[key])} | ${cols.map(c => fmt(c[1](r))).join(' | ')} |`), '');
  };
  const top = (key, filter = () => true) => ok.filter(r => r[key] !== null && filter(r)).sort((a, b) => b[key] - a[key]).slice(0, worst);
  const lum = r => r.luminance.p50, cov = r => r.covered;
  table('black share', 'blackShare', top('blackShare'), [['covered', cov], ['L p50', lum], ['L p95', r => r.luminance.p95]]);
  table('noise', 'noise', top('noise'), [['covered', cov], ['L mean', r => r.luminance.mean], ['tile', r => `${r.tile[2]}x${r.tile[3]}`]]);
  table('waste (allocated >= 64 texels)', 'waste', top('waste', r => r.allocated >= 64), [['covered', cov], ['allocated', r => r.allocated], ['islands', r => r.islands]]);
  table('blockiness', 'blockiness', top('blockiness'), [['covered', cov], ['texture', r => r.texture], ['L p50', lum]]);
  // >= 50 triangles: a 2-triangle card is 500 per 1000 with one island (Serre_GRP01: most of the first 20 rows)
  table('islands per 1000 triangles (>= 50 triangles)', 'islandsPer1kTris', top('islandsPer1kTris', r => r.triangles >= 50), [['islands', r => r.islands], ['triangles', r => r.triangles], ['seam share', r => r.edgeShare]]);
  lines.push('## What this means', '',
    '- **Black share**: texels that decoded to (almost) no light. A high value usually means inverted or back-facing faces, geometry buried in or under other meshes, or a part no light reaches; check the mesh in UE before raising quality.',
    '- **Noise**: how much each texel differs from its 3x3 neighbourhood median. High values mean Lightmass had too few samples for that lightmap resolution: raise the Lightmass quality (or the indirect samples) rather than the resolution.',
    '- **Waste**: the share of the allocated lightmap tile that no triangle uses. High waste on a large tile is resolution paid for and never seen: pack the lightmap UVs tighter or lower that mesh\'s lightmap resolution.',
    '- **Blockiness**: light steps on 4-texel block boundaries against steps inside blocks. Clearly above 1 means block-compressed (DXT) lightmaps were read back into the export, so the block artefacts are baked into the web lightmap.',
    '- **Islands per 1000 triangles**: separate UV charts. Many islands mean many seams, each a place where the light can jump between neighbouring faces; seam texels shows the share of texels on a chart edge.',
    '- **Clipped**: texels whose raw colour hit 255; the colour there is saturated and has lost its hue.', '');
  return lines.join('\n');
}

// CLI
if (process.argv[1] && import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href) {
  const args = process.argv.slice(2), project = args[0];
  const opt = (name, def) => { const i = args.indexOf('--' + name); return i > 0 ? args[i + 1] : def; };
  if (!project || project.startsWith('--')) {
    console.error('usage: node lightmap_audit.mjs <ProjectDir> [--glb <path>] [--out <json>] [--report <md>] [--worst 20]');
    process.exit(2);
  }
  const dir = path.join(project, 'WebShip', 'three');
  const glb = opt('glb', path.join(dir, 'scene.glb'));
  const out = opt('out', path.join(dir, 'lightmap_audit.json'));
  const md = opt('report', path.join(project, 'WebShip', 'reports', 'bake_quality.md'));
  try {
    if (!fs.existsSync(glb)) throw new Error(`no ${glb} (export the lit scene first)`);
    const res = await audit({ glbPath: glb });
    if (!res.summary.lightmapped) throw new Error('no lightmapped node (exported without bExportLightmaps?)');
    if (!res.summary.audited) throw new Error('no lightmapped node could be audited');
    let scene = {};
    try { scene = JSON.parse(fs.readFileSync(path.join(path.dirname(glb), 'scene.json'), 'utf8')); } catch { /* optional */ }
    const exported = scene.time || scene.exported || (d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')} ` +
      `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`)(fs.statSync(glb).mtime)   // file time, local;
    const title = `Lightmap bake quality: ${scene.map || path.basename(path.resolve(project))}`;
    fs.mkdirSync(path.dirname(out), { recursive: true });
    fs.writeFileSync(out, JSON.stringify({ map: scene.map || null, exported, ...res }, null, 1) + '\n');
    fs.mkdirSync(path.dirname(md), { recursive: true });
    fs.writeFileSync(md, report(res, { title, exported, worst: Number(opt('worst', 20)) }));
    const s = res.summary;
    console.log(`wrote ${out}\nwrote ${md}`);
    console.log(`WEBSHIP_LMAUDIT PASS ${s.audited}/${s.lightmapped} lightmapped nodes, ${s.atlases} atlases, waste ${fmt(s.medians.waste)} ` +
      `black ${fmt(s.medians.blackShare)} noise ${fmt(s.medians.noise)} blockiness ${fmt(s.medians.blockiness)} (medians), ${res.elapsed} s`);
  } catch (e) {
    console.error(e.stack || e);
    console.log(`WEBSHIP_LMAUDIT FAIL ${e.message}`);
    process.exit(1);
  }
}
