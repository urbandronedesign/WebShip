// Coverage-preserving alpha mipmaps for alpha-tested colour maps (foliage cards: alphaMode MASK), used by compress.mjs
// before the KTX2 encoding. Pure functions over raw RGBA8 (no I/O) so that tests/alpha_mips.test.mjs can run them on a
// synthetic texture.
//
// Why: a plain mip chain averages the alpha, and a thin blade (grass, a palm frond's leaflet) is mostly transparent around
// it, so its averaged alpha falls under the material's alphaCutoff a few levels down and the blade disappears: the far
// grass thins out to nothing (Serre_GRP01, Docs/VEGETATION.md item 6). Castano's fix ("Computing Alpha Mipmaps", 2010,
// used by NVTT and most engines): scale each level's alpha so that the fraction of texels at or above the cutoff equals
// the top level's, found by a binary search on the scale. The fraction is counted on bilinear samples by default (as
// NVTT does; see bilinearSamples: a plain texel count still left the far grass at 57 %). A level is built from the
// previous level BEFORE its scaling (the scales do not compound), and only the alpha is scaled: the colour is untouched.
//
// The colour of a level is averaged in linear light and weighted by alpha: the texels around a cut-out carry whatever the
// bake left there (often black), and an unweighted average darkens every leaf's edge as soon as the coverage scaling
// makes those edge texels visible.

// three's alpha test: discard when alpha < alphaTest, so a texel is kept when a8 / 255 >= cutoff
export const cutoffByte = cutoff => Math.max(0, Math.min(256, Math.ceil(cutoff * 255 - 1e-6)));

// histogram of an RGBA8 buffer's alpha (256 bins)
export function alphaHistogram(rgba) {
  const h = new Float64Array(256);
  for (let i = 3; i < rgba.length; i += 4) h[rgba[i]]++;
  return h;
}

// fraction of texels kept by the alpha test, the alpha scaled by `scale` first (as scaleAlpha writes it: rounded, clamped)
export function coverageOf(hist, cutoff, scale = 1) {
  const cb = cutoffByte(cutoff);
  let kept = 0, n = 0;
  for (let a = 0; a < 256; a++) {
    if (!hist[a]) continue;
    n += hist[a];
    if (Math.min(255, Math.round(a * scale)) >= cb) kept += hist[a];
  }
  return n ? kept / n : 0;
}

// the alpha scale whose coverage is closest to `target` (Castano: binary search; the coverage only grows with the scale).
// Returns { scale, coverage }.
export function coverageScale(hist, cutoff, target) {
  const cov = s => coverageOf(hist, cutoff, s);
  const c1 = cov(1);
  if (!(target > 0) || !(target < 1) || Math.abs(c1 - target) < 1e-9) return { scale: 1, coverage: c1 };
  // 256: any alpha >= 1 reaches 255 (the most a scale can do); 0: nothing kept
  let lo = 0, hi = 256;
  for (let i = 0; i < 40; i++) {
    const mid = (lo + hi) / 2;
    if (cov(mid) >= target) hi = mid; else lo = mid;
  }
  // the coverage is a step function: the two sides of the step, the closer one wins (ties: the larger, so nothing thins)
  const cHi = cov(hi), cLo = cov(lo);
  return Math.abs(cLo - target) < Math.abs(cHi - target) ? { scale: lo, coverage: cLo } : { scale: hi, coverage: cHi };
}

// writes the scaled alpha into rgba (in place)
export function scaleAlpha(rgba, scale) {
  if (scale === 1) return rgba;
  for (let i = 3; i < rgba.length; i += 4) rgba[i] = Math.min(255, Math.round(rgba[i] * scale));
  return rgba;
}

// The GPU does not test texels: it tests bilinear blends of them (and of two levels, trilinear). A blade one texel wide
// blends with the transparent texels beside it, so a level whose texel count is right still thins on screen (Serre's far
// grass: 36 % of the unfiltered coverage with the plain chain, 57 % with texel-counted scaling, measured on an ID mask).
// NVTT's version of Castano's method counts bilinear samples instead, 2 x 2 per texel (offsets 1/4 and 3/4: weights 9/16,
// 3/16, 3/16, 1/16 of the texel and its neighbours toward the sample, edges clamped). On a large level a regular lattice
// of texels stands for the whole (at most MAX_TEXELS texels: 262,144 samples, a coverage step of 4e-6).
const MAX_TEXELS = 65536;
export function bilinearSamples({ data, width, height }) {
  const step = Math.max(1, Math.ceil(Math.sqrt(width * height / MAX_TEXELS)));
  const nx = Math.ceil(width / step), ny = Math.ceil(height / step), n = nx * ny * 4;
  const c = [new Uint8Array(n), new Uint8Array(n), new Uint8Array(n), new Uint8Array(n)];   // self, x neighbour, y neighbour, diagonal
  const A = (x, y) => data[(Math.min(height - 1, Math.max(0, y)) * width + Math.min(width - 1, Math.max(0, x))) * 4 + 3];
  let k = 0;
  for (let y = 0; y < height; y += step) for (let x = 0; x < width; x += step) for (const [dx, dy] of [[-1, -1], [1, -1], [-1, 1], [1, 1]]) {
    c[0][k] = A(x, y); c[1][k] = A(x + dx, y); c[2][k] = A(x, y + dy); c[3][k] = A(x + dx, y + dy); k++;
  }
  return c;
}
// fraction of the bilinear samples kept by the alpha test, the alpha scaled first as scaleAlpha writes it
export function bilinearCoverage(c, cutoff, scale = 1) {
  const q = new Float32Array(256);
  for (let a = 0; a < 256; a++) q[a] = Math.min(255, Math.round(a * scale));
  const t = cutoff * 255 * 16 - 1e-3, n = c[0].length;
  let kept = 0;
  for (let i = 0; i < n; i++) if (9 * q[c[0][i]] + 3 * q[c[1][i]] + 3 * q[c[2][i]] + q[c[3][i]] >= t) kept++;
  return n ? kept / n : 0;
}
// the scale whose bilinear coverage is closest to target (same search as coverageScale)
export function bilinearScale(c, cutoff, target) {
  const cov = s => bilinearCoverage(c, cutoff, s);
  const c1 = cov(1);
  if (!(target > 0) || !(target < 1) || Math.abs(c1 - target) < 1e-9) return { scale: 1, coverage: c1 };
  let lo = 0, hi = 256;
  for (let i = 0; i < 32; i++) { const mid = (lo + hi) / 2; if (cov(mid) >= target) hi = mid; else lo = mid; }
  const cHi = cov(hi), cLo = cov(lo);
  return Math.abs(cLo - target) < Math.abs(cHi - target) ? { scale: lo, coverage: cLo } : { scale: hi, coverage: cHi };
}

const LIN = new Float32Array(256);
for (let i = 0; i < 256; i++) { const c = i / 255; LIN[i] = c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4; }
const toSrgb8 = l => { const c = l <= 0.0031308 ? l * 12.92 : 1.055 * l ** (1 / 2.4) - 0.055; return Math.max(0, Math.min(255, Math.round(c * 255))); };

// area weights of a 1D box reduction src -> dst (dst = floor(src / 2), at least 1): every destination texel covers
// src / dst source texels, fractional at the ends when the source side is odd
function boxWeights(src, dst) {
  const r = src / dst, out = [];
  for (let d = 0; d < dst; d++) {
    const a = d * r, b = (d + 1) * r, w = [];
    for (let s = Math.floor(a); s < Math.min(src, Math.ceil(b)); s++) {
      const ov = Math.min(b, s + 1) - Math.max(a, s);
      if (ov > 1e-9) w.push([s, ov]);
    }
    out.push(w);
  }
  return out;
}

// one level down (KTX2 sizes: max(1, floor(side / 2))): box filter, the colour in linear light weighted by alpha.
// { data: Uint8Array RGBA, width, height } -> same shape
export function downsample({ data, width, height }) {
  const w2 = Math.max(1, width >> 1), h2 = Math.max(1, height >> 1);
  const wx = boxWeights(width, w2), wy = boxWeights(height, h2);
  const out = new Uint8Array(w2 * h2 * 4);
  for (let y = 0; y < h2; y++) for (let x = 0; x < w2; x++) {
    let r = 0, g = 0, b = 0, a = 0, rp = 0, gp = 0, bp = 0, wt = 0;
    for (const [sy, fy] of wy[y]) for (const [sx, fx] of wx[x]) {
      const i = (sy * width + sx) * 4, f = fx * fy, al = data[i + 3] / 255;
      const lr = LIN[data[i]], lg = LIN[data[i + 1]], lb = LIN[data[i + 2]];
      rp += lr * al * f; gp += lg * al * f; bp += lb * al * f;     // alpha-weighted
      r += lr * f; g += lg * f; b += lb * f;                        // plain: the fully transparent blocks
      a += al * f; wt += f;
    }
    const o = (y * w2 + x) * 4;
    if (a > 1e-6) { out[o] = toSrgb8(rp / a); out[o + 1] = toSrgb8(gp / a); out[o + 2] = toSrgb8(bp / a); }
    else { out[o] = toSrgb8(r / wt); out[o + 1] = toSrgb8(g / wt); out[o + 2] = toSrgb8(b / wt); }
    out[o + 3] = Math.max(0, Math.min(255, Math.round(a / wt * 255)));
  }
  return { data: out, width: w2, height: h2 };
}

// the number of levels of a full chain (KTX2 / GL: down to 1x1)
export const levelCount = (w, h) => Math.floor(Math.log2(Math.max(w, h, 1))) + 1;

// the full chain of a cut-out colour map: level 0 is the input (not copied, not changed); every other level's alpha is
// scaled to the top level's coverage at `cutoff`. coverage: false = a plain chain (same filter, for A/B and tests).
// measure: 'bilinear' (default, what the GPU tests) or 'texel' (Castano's plain texel count).
// -> { levels: [{ data, width, height, scale, coverage, coverageBefore }], target }
export function coverageMipChain(top, cutoff, { coverage = true, measure = 'bilinear' } = {}) {
  const bil = measure === 'bilinear';
  const target = bil ? bilinearCoverage(bilinearSamples(top), cutoff) : coverageOf(alphaHistogram(top.data), cutoff);
  const levels = [{ ...top, scale: 1, coverage: target, coverageBefore: target }];
  const n = levelCount(top.width, top.height);
  let prev = top;                                    // unscaled: each level is filtered from the previous one as it was
  for (let i = 1; i < n; i++) {
    const lv = downsample(prev);
    prev = lv;
    const smp = bil ? bilinearSamples(lv) : alphaHistogram(lv.data);
    const before = bil ? bilinearCoverage(smp, cutoff) : coverageOf(smp, cutoff);
    const { scale, coverage: after } = !coverage ? { scale: 1, coverage: before }
      : bil ? bilinearScale(smp, cutoff, target) : coverageScale(smp, cutoff, target);
    const data = scale === 1 ? lv.data : scaleAlpha(Uint8Array.from(lv.data), scale);
    levels.push({ data, width: lv.width, height: lv.height, scale, coverage: after, coverageBefore: before });
  }
  return { levels, target };
}

// the alpha cutoff a cut-out colour map is tested against: its MASK materials' (glTF default 0.5); several different
// cutoffs: the most common (ties: the lowest, which keeps the most) and a note. mats: [{ alphaMode, alphaCutoff }]
export function cutoffFor(mats) {
  const counts = new Map();
  for (const m of mats) if (m.alphaMode === 'MASK') { const c = m.alphaCutoff ?? 0.5; counts.set(c, (counts.get(c) || 0) + 1); }
  if (!counts.size) return { cutoff: null, mixed: false };
  const best = [...counts].sort((a, b) => b[1] - a[1] || a[0] - b[0])[0][0];
  return { cutoff: best, mixed: counts.size > 1 };
}
