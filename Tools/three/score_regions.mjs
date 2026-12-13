// Per-region scores of viewer shots against a reference render (Docs/PLAN_BLENDER_BAKE.md L5(a); the gate tool of the
// 6d / 6e workstreams). One scene's regions live in a small JSON next to its reference (format: Docs/THREE_VIEWER.md
// section 9 "Region scores"); every shot is scored on:
//   whole   the full frame
//   regions named sets of rectangles (floor, desk tops, chrome, window wall, ...)
//   crops   single rectangles scored on their own (small props), also drawn 2x in a crop sheet
// Metrics (compare6.py / the L2 and 6e harnesses, ported): the median of the display-linear Rec.709 luma, in stops
// against the reference's median over the same pixels, and SSIM (11 x 11 Gaussian, sigma 1.5) on the sRGB-encoded luma.
// A region's SSIM is the mean of the WHOLE frame's SSIM map over its rectangles (its pixels judged with their
// surroundings, as the 6e table); a crop's SSIM is computed on the crop alone (as the L2 table).
//   node score_regions.mjs <regions.json> <out prefix> label=shot.png [label=shot.png ...]
//        [--ref <png>] [--ratio labelA/labelB ...] [--sheet 0]
// Writes <out prefix>.json, <out prefix>.md (a table per shot list), <out prefix>_crops2x.png (reference + each shot,
// a row per crop) and <out prefix>_side_by_side.png (reference | each shot). --ratio A/B adds, per region, log2 of
// shot A's median over shot B's (e.g. SSR on / off: how much SSR moves a region; 0 = the probe and SSR agree).
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));

// ---- pure metrics (exported for tests/score_regions.test.mjs) ----
const dec = v => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
export const encodeSrgb = x => { x = Math.min(Math.max(x, 0), 1); return x <= 0.0031308 ? 12.92 * x : 1.055 * x ** (1 / 2.4) - 0.055; };
const LUT = Float64Array.from({ length: 256 }, (_, i) => dec(i / 255));

// interleaved 8-bit RGB(A) -> { lin: display-linear luma, e: its sRGB encoding }
export function lumaPlanes(data, w, h, channels) {
  const lin = new Float64Array(w * h), e = new Float64Array(w * h);
  for (let i = 0; i < w * h; i++) {
    const o = i * channels;
    const y = 0.2126 * LUT[data[o]] + 0.7152 * LUT[data[o + 1]] + 0.0722 * LUT[data[o + 2]];
    lin[i] = y; e[i] = encodeSrgb(y);
  }
  return { lin, e, w, h };
}

function gauss(x, w, h) {
  const r = 5, s = 1.5, k = []; let t = 0;
  for (let i = -r; i <= r; i++) { k.push(Math.exp(-0.5 * (i / s) ** 2)); t += k[k.length - 1]; }
  for (let i = 0; i < k.length; i++) k[i] /= t;
  const refl = (i, n) => (i < 0 ? Math.min(-i, n - 1) : i >= n ? Math.max(2 * n - 2 - i, 0) : i);
  const a = new Float64Array(w * h), b = new Float64Array(w * h);
  for (let y = 0; y < h; y++) for (let xx = 0; xx < w; xx++) { let v = 0; for (let j = -r; j <= r; j++) v += k[j + r] * x[refl(y + j, h) * w + xx]; a[y * w + xx] = v; }
  for (let y = 0; y < h; y++) for (let xx = 0; xx < w; xx++) { let v = 0; for (let j = -r; j <= r; j++) v += k[j + r] * a[y * w + refl(xx + j, w)]; b[y * w + xx] = v; }
  return b;
}
// per-pixel SSIM of two planes of the same size (values 0..1)
export function ssimMap(A, B, w, h) {
  const c1 = 0.01 ** 2, c2 = 0.03 ** 2, n = w * h;
  const mul = (p, q) => { const o = new Float64Array(n); for (let i = 0; i < n; i++) o[i] = p[i] * q[i]; return o; };
  const ma = gauss(A, w, h), mb = gauss(B, w, h), aa = gauss(mul(A, A), w, h), bb = gauss(mul(B, B), w, h), ab = gauss(mul(A, B), w, h);
  const m = new Float64Array(n);
  for (let i = 0; i < n; i++) {
    const va = aa[i] - ma[i] ** 2, vb = bb[i] - mb[i] ** 2, cv = ab[i] - ma[i] * mb[i];
    m[i] = ((2 * ma[i] * mb[i] + c1) * (2 * cv + c2)) / ((ma[i] ** 2 + mb[i] ** 2 + c1) * (va + vb + c2));
  }
  return m;
}
const crop = (p, w, [x0, y0, x1, y1]) => {
  const cw = x1 - x0, ch = y1 - y0, o = new Float64Array(cw * ch);
  for (let y = 0; y < ch; y++) for (let x = 0; x < cw; x++) o[y * cw + x] = p[(y0 + y) * w + x0 + x];
  return o;
};
export const median = a => { const s = Float64Array.from(a).sort(); return s.length ? s[Math.floor(s.length / 2)] : NaN; };
export function rectIndices(rects, w, h) {
  const o = [];
  for (const [x0, y0, x1, y1] of rects) {
    for (let y = Math.max(0, y0); y < Math.min(h, y1); y++) for (let x = Math.max(0, x0); x < Math.min(w, x1); x++) o.push(y * w + x);
  }
  return o;
}
const stops = (a, b) => Math.log2(Math.max(a, 1e-6) / Math.max(b, 1e-6));

// the regions file -> { size, regions: {name: rects}, crops: {name: rect} } (validated)
export function readRegions(data) {
  const [W, H] = data.size || [1280, 720];
  const regions = {}, crops = {};
  for (const [k, v] of Object.entries(data.regions || {})) {
    const rs = Array.isArray(v[0]) ? v : [v];
    if (!rs.every(r => r.length === 4 && r[2] > r[0] && r[3] > r[1])) throw new Error(`region ${k}: [x0, y0, x1, y1] rectangles`);
    regions[k] = rs;
  }
  for (const [k, r] of Object.entries(data.crops || {})) {
    if (!(r.length === 4 && r[2] > r[0] && r[3] > r[1])) throw new Error(`crop ${k}: one [x0, y0, x1, y1] rectangle`);
    crops[k] = r;
  }
  return { W, H, regions, crops };
}

// scores of one image against the reference: { stops, ssim, median, regions: {k: {stops, ssim, median}}, crops: {...} }
export function scoreImage(ref, img, spec) {
  const { W, H, regions, crops } = spec;
  const sm = ssimMap(ref.e, img.e, W, H);
  const one = ix => {
    const a = median(ix.map(i => img.lin[i])), b = median(ix.map(i => ref.lin[i]));
    return { median: +a.toFixed(4), stops: +stops(a, b).toFixed(3), ssim: +(ix.reduce((s, i) => s + sm[i], 0) / ix.length).toFixed(4) };
  };
  const all = rectIndices([[0, 0, W, H]], W, H);
  const out = one(all);
  out.regions = Object.fromEntries(Object.entries(regions).map(([k, rs]) => [k, one(rectIndices(rs, W, H))]));
  out.crops = Object.fromEntries(Object.entries(crops).map(([k, r]) => {
    const cw = r[2] - r[0], ch = r[3] - r[1];
    const a = crop(img.lin, W, r), b = crop(ref.lin, W, r);
    const s = ssimMap(crop(ref.e, W, r), crop(img.e, W, r), cw, ch);
    return [k, { stops: +stops(median(a), median(b)).toFixed(3), ssim: +(s.reduce((x, y) => x + y, 0) / s.length).toFixed(4) }];
  }));
  const cs = Object.values(out.crops).map(c => c.ssim);
  out.crops_mean = cs.length ? +(cs.reduce((x, y) => x + y, 0) / cs.length).toFixed(4) : null;
  return out;
}

// a markdown table: one row per shot, whole + each region as "stops / SSIM", then the crops' mean
export function table(res) {
  const labels = Object.keys(res.shots);
  if (!labels.length) return '';
  const regs = Object.keys(res.shots[labels[0]].regions);
  const head = ['', 'whole', ...regs, 'crops mean'];
  const rows = labels.map(l => {
    const r = res.shots[l];
    return [l, `${r.stops} / ${r.ssim}`, ...regs.map(k => `${r.regions[k].stops} / ${r.regions[k].ssim}`), r.crops_mean ?? ''];
  });
  const crops = Object.keys(res.shots[labels[0]].crops);
  const t1 = [head, head.map(() => '---'), ...rows].map(r => `| ${r.join(' | ')} |`).join('\n');
  const t2 = crops.length ? '\n\nCrops (SSIM):\n\n' + [['', ...crops], ['---', ...crops.map(() => '---')],
    ...labels.map(l => [l, ...crops.map(k => res.shots[l].crops[k].ssim)])].map(r => `| ${r.join(' | ')} |`).join('\n') : '';
  const t3 = res.ratios && Object.keys(res.ratios).length ? '\n\nRatios (log2 of the medians):\n\n' +
    [['', 'whole', ...regs], ['---', '---', ...regs.map(() => '---')],
     ...Object.entries(res.ratios).map(([k, v]) => [k, v.whole, ...regs.map(g => v[g])])].map(r => `| ${r.join(' | ')} |`).join('\n') : '';
  return t1 + t2 + t3 + '\n';
}

// ---- CLI ----
async function main(argv) {
  const sharp = createRequire(path.join(HERE, 'package.json'))('sharp');
  const [regionsFile, outPrefix, ...rest] = argv;
  if (!regionsFile || !outPrefix) { console.error('usage: node score_regions.mjs <regions.json> <out prefix> label=shot.png ... [--ref png] [--ratio A/B] [--sheet 0]'); process.exit(2); }
  const data = JSON.parse(fs.readFileSync(regionsFile, 'utf8'));
  const spec = readRegions(data);
  let refPng = data.reference ? path.resolve(path.dirname(regionsFile), data.reference) : null, sheet = true;
  const items = [], ratioPairs = [];
  for (let i = 0; i < rest.length; i++) {
    if (rest[i] === '--ref') refPng = rest[++i];
    else if (rest[i] === '--ratio') ratioPairs.push(rest[++i].split('/'));
    else if (rest[i] === '--sheet') sheet = rest[++i] !== '0';
    else { const k = rest[i].indexOf('='); items.push([rest[i].slice(0, k), rest[i].slice(k + 1)]); }
  }
  const load = async p => {
    const { data: px, info } = await sharp(p).removeAlpha().raw().toBuffer({ resolveWithObject: true });
    if (info.width !== spec.W || info.height !== spec.H) throw new Error(`${p}: ${info.width}x${info.height}, the regions are for ${spec.W}x${spec.H}`);
    return lumaPlanes(px, info.width, info.height, info.channels);
  };
  const ref = await load(refPng);
  const res = { reference: refPng, regions_file: path.resolve(regionsFile), shots: {}, ratios: {} };
  for (const [label, file] of items) {
    const r = scoreImage(ref, await load(file), spec);
    r.file = file;
    res.shots[label] = r;
    console.log('SCORE', label, `whole ${r.stops}/${r.ssim}`, Object.entries(r.regions).map(([k, v]) => `${k} ${v.stops}/${v.ssim}`).join('  '), `crops ${r.crops_mean}`);
  }
  for (const [a, b] of ratioPairs) {
    const A = res.shots[a], B = res.shots[b];
    if (!A || !B) { console.warn(`--ratio ${a}/${b}: unknown label`); continue; }
    res.ratios[`${a}/${b}`] = { whole: +stops(A.median, B.median).toFixed(3),
      ...Object.fromEntries(Object.keys(A.regions).map(k => [k, +stops(A.regions[k].median, B.regions[k].median).toFixed(3)])) };
    console.log('RATIO', `${a}/${b}`, JSON.stringify(res.ratios[`${a}/${b}`]));
  }
  fs.mkdirSync(path.dirname(path.resolve(outPrefix)), { recursive: true });
  fs.writeFileSync(`${outPrefix}.json`, JSON.stringify(res, null, 1));
  fs.writeFileSync(`${outPrefix}.md`, table(res));
  if (!sheet || !items.length) return;
  // the crop sheet: a row per crop, the reference then each shot, 2x nearest, a caption row on top
  const files = [refPng, ...items.map(([, f]) => f)], names = ['reference', ...items.map(([l]) => l)];
  const crops = Object.entries(spec.crops);
  if (crops.length) {
    const cw = Math.max(...crops.map(([, r]) => r[2] - r[0])) * 2, cap = 22;
    const rows = crops.map(([, r]) => (r[3] - r[1]) * 2);
    const H = cap + rows.reduce((a, b) => a + b + 4, 0), W = files.length * (cw + 4);
    const parts = [{ input: Buffer.from(`<svg width="${W}" height="${cap}" xmlns="http://www.w3.org/2000/svg"><rect width="100%" height="100%" fill="#000"/>` +
      names.map((n, i) => `<text x="${i * (cw + 4) + 4}" y="16" fill="#fff" font-size="14" font-family="sans-serif">${n.replace(/[<&]/g, '')}</text>`).join('') + '</svg>'), left: 0, top: 0 }];
    let top = cap;
    for (const [k, r] of crops) {
      const w = r[2] - r[0], h = r[3] - r[1];
      for (const [i, f] of files.entries()) {
        const buf = await sharp(f).extract({ left: r[0], top: r[1], width: w, height: h }).resize(w * 2, h * 2, { kernel: 'nearest' }).png().toBuffer();
        parts.push({ input: buf, left: i * (cw + 4), top });
      }
      parts.push({ input: Buffer.from(`<svg width="${cw}" height="18" xmlns="http://www.w3.org/2000/svg"><text x="2" y="14" fill="#ff0" font-size="13" font-family="sans-serif">${k.replace(/[<&]/g, '')}</text></svg>`), left: 0, top });
      top += h * 2 + 4;
    }
    await sharp({ create: { width: W, height: H, channels: 3, background: '#000' } }).composite(parts).png().toFile(`${outPrefix}_crops2x.png`);
  }
  const sw = spec.W, parts = [];
  for (const [i, f] of files.entries()) {
    parts.push({ input: await sharp(f).removeAlpha().png().toBuffer(), left: i * sw, top: 0 });
    parts.push({ input: Buffer.from(`<svg width="${sw}" height="26" xmlns="http://www.w3.org/2000/svg"><rect width="100%" height="100%" fill="#000" fill-opacity="0.6"/><text x="6" y="19" fill="#fff" font-size="18" font-family="sans-serif">${names[i].replace(/[<&]/g, '')}</text></svg>`), left: i * sw, top: 0 });
  }
  await sharp({ create: { width: sw * files.length, height: spec.H, channels: 3, background: '#000' } }).composite(parts).png().toFile(`${outPrefix}_side_by_side.png`);
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) await main(process.argv.slice(2));
