// Image metrics for the visual gate (tests/visual.test.mjs): SSIM + PSNR on grey images, pure JS. Decoding is sharp's job
// (compare.mjs); everything here takes { width, height, data } with data = Uint8Array of ONE grey byte per pixel.

// Rec.601 luma of an interleaved 8-bit buffer with `channels` (1..4) per pixel
export function toGrey(data, width, height, channels) {
  const g = new Uint8Array(width * height);
  if (channels < 3) { for (let i = 0; i < g.length; i++) g[i] = data[i * channels]; return g; }
  for (let i = 0; i < g.length; i++) {
    const o = i * channels;
    g[i] = Math.round(0.299 * data[o] + 0.587 * data[o + 1] + 0.114 * data[o + 2]);
  }
  return g;
}

// Mean SSIM over uniform windows (default 8x8, stride 4; standard K1 = 0.01, K2 = 0.03, L = 255). Both images the same size.
export function ssim(a, b, { win = 8, stride = 4 } = {}) {
  if (a.width !== b.width || a.height !== b.height) throw new Error(`size mismatch ${a.width}x${a.height} vs ${b.width}x${b.height}`);
  const { width: w, height: h } = a, A = a.data, B = b.data;
  const C1 = (0.01 * 255) ** 2, C2 = (0.03 * 255) ** 2, n = win * win;
  let sum = 0, count = 0;
  for (let y = 0; y + win <= h; y += stride) {
    for (let x = 0; x + win <= w; x += stride) {
      let sa = 0, sb = 0, saa = 0, sbb = 0, sab = 0;
      for (let j = 0; j < win; j++) {
        const o = (y + j) * w + x;
        for (let i = 0; i < win; i++) {
          const p = A[o + i], q = B[o + i];
          sa += p; sb += q; saa += p * p; sbb += q * q; sab += p * q;
        }
      }
      const ma = sa / n, mb = sb / n;
      const va = saa / n - ma * ma, vb = sbb / n - mb * mb, cov = sab / n - ma * mb;
      sum += ((2 * ma * mb + C1) * (2 * cov + C2)) / ((ma * ma + mb * mb + C1) * (va + vb + C2));
      count++;
    }
  }
  return count ? sum / count : 1;
}

// Share of near-black pixels (grey under 16 of 255), 0..1, and the warning of a view that is almost only black. The limit
// is measured: over 58 distinct start / stop shots of our exports the darkest good one is 0.51 black, the G4 gallery
// that started in a closed unlit room 0.86 (2026-12-23).
export const BLACK_LIMIT = 0.7;
export function blackShare(grey) {
  let n = 0;
  for (const v of grey) if (v < 16) n++;
  return grey.length ? n / grey.length : 0;
}
export function blackWarning(view, share) {
  if (!(share >= BLACK_LIMIT)) return null;
  return `${view} is ${Math.round(share * 100)}% black: the start point or tour stop may be in a closed, unlit room. ` +
    'Check the best-quality area and the start point.';
}

// PSNR in dB (255 peak); Infinity for identical images
export function psnr(a, b) {
  if (a.data.length !== b.data.length) throw new Error('size mismatch');
  let se = 0;
  for (let i = 0; i < a.data.length; i++) { const d = a.data[i] - b.data[i]; se += d * d; }
  const mse = se / a.data.length;
  return mse === 0 ? Infinity : 10 * Math.log10((255 * 255) / mse);
}

// |a - b| per channel, times `gain` (clamped), same layout as the inputs (RGB or RGBA; alpha kept opaque)
export function diffPixels(a, b, channels, gain = 4) {
  const out = new Uint8Array(a.length);
  for (let i = 0; i < a.length; i++) {
    out[i] = (channels === 4 && i % 4 === 3) ? 255 : Math.min(255, Math.abs(a[i] - b[i]) * gain);
  }
  return out;
}
