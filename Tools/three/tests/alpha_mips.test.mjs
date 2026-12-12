// node --test tests/ : alpha_mips.mjs, the coverage-preserving alpha mips of compress.mjs (Docs/VEGETATION.md item 6).
// The synthetic texture is what thins out in practice: thin grass blades (1-3 texels wide, soft edges) on a transparent
// card, tested at Serre's cutoff (1/3) and the glTF default (0.5).
import test from 'node:test';
import assert from 'node:assert/strict';
import { coverageMipChain, coverageOf, alphaHistogram, coverageScale, downsample, levelCount, cutoffFor, cutoffByte,
  bilinearSamples, bilinearCoverage } from '../alpha_mips.mjs';

// deterministic pseudo-random (no Math.random: a failing run must replay)
const rng = seed => () => { seed = (seed * 1664525 + 1013904223) >>> 0; return seed / 2 ** 32; };

// w x h RGBA8: blades from the bottom edge upward, alpha 255 in the core, a 1-texel soft rim, green-ish colour; black around
function grass(w, h, blades = 60, seed = 7) {
  const r = rng(seed), d = new Uint8Array(w * h * 4);
  for (let b = 0; b < blades; b++) {
    const x0 = r() * w, lean = (r() - 0.5) * 0.6, top = h * (0.2 + 0.7 * r()), half = 0.5 + r() * 1.0;
    for (let y = h - 1; y >= h - top; y--) {
      const t = (h - 1 - y) / top, cx = x0 + lean * (h - 1 - y), hw = half * (1 - t * 0.8);
      for (let x = Math.floor(cx - hw - 1); x <= Math.ceil(cx + hw + 1); x++) {
        if (x < 0 || x >= w) continue;
        const dist = Math.abs(x + 0.5 - cx) - hw, a = dist <= 0 ? 255 : dist < 1 ? Math.round(255 * (1 - dist)) : 0;
        const i = (y * w + x) * 4;
        if (a > d[i + 3]) { d[i] = 70; d[i + 1] = 110 + (b % 40); d[i + 2] = 40; d[i + 3] = a; }
      }
    }
  }
  return { data: d, width: w, height: h };
}

// bilinear (the default, what compress.mjs writes: the GPU tests bilinear blends) and texel (Castano's plain count)
const MEASURES = {
  bilinear: (l, cutoff) => bilinearCoverage(bilinearSamples(l), cutoff),
  texel: (l, cutoff) => coverageOf(alphaHistogram(l.data), cutoff),
};
for (const [measure, cov] of Object.entries(MEASURES)) for (const cutoff of [1 / 3, 0.5]) {
  test(`${measure} coverage at every level within 1 % of the top's (cutoff ${cutoff.toFixed(3)}), and a plain chain loses it`, () => {
    const top = grass(256, 256, 25);                   // sparse, like a tall-grass card (Serre: 3-10 % of the texels kept)
    const { levels, target } = coverageMipChain(top, cutoff, { measure });
    const plain = coverageMipChain(top, cutoff, { coverage: false, measure }).levels;
    assert.ok(target > 0.05 && target < 0.3, `synthetic coverage ${target}`);
    assert.equal(levels.length, levelCount(256, 256));
    assert.equal(levels.length, 9);
    for (const [i, l] of levels.entries()) {
      // recomputed from the written alpha, not the function's own report
      const c = cov(l, cutoff);
      assert.ok(Math.abs(c - l.coverage) < 1e-12, `level ${i}: reported ${l.coverage}, written ${c}`);
      // one texel is the finest step a level can take: below 10x10 texels the 1 % bound is not reachable
      const bound = Math.max(0.01, 1 / (l.width * l.height));
      assert.ok(Math.abs(c - target) <= bound, `level ${i} (${l.width}x${l.height}): coverage ${c.toFixed(4)} vs top ${target.toFixed(4)}`);
    }
    // the point of it: the plain chain thins once the blades are narrower than a texel (their averaged alpha falls under
    // the cutoff; at a low cutoff it first widens them a little), down to nothing before 1x1
    const thinnest = Math.min(...plain.filter(l => l.width >= 8).map(l => l.coverage));
    assert.ok(thinnest < target * 0.6, `plain chain, thinnest level >= 8x8: ${thinnest} vs top ${target}`);
    assert.equal(plain.at(-2).coverage, 0);
  });
}

test('bilinear coverage counts the blend: a one-texel blade\'s neighbours pass a low cutoff, not a high one', () => {
  const w = 16, h = 16, img = x0 => { const d = new Uint8Array(w * h * 4); for (let y = 0; y < h; y++) for (let x = x0; x < x0 + (x0 ? 1 : 8); x++) d[(y * w + x) * 4 + 3] = 255; return { data: d, width: w, height: h }; };
  const thin = img(5), wide = img(0);
  assert.equal(coverageOf(alphaHistogram(thin.data), 0.5), 1 / 16);
  // 2 x 2 samples per texel at 1/4 and 3/4: the blade's own 4 samples (weight 3/4) kept, the neighbours' (1/4) not, at 0.5
  assert.equal(bilinearCoverage(bilinearSamples(thin), 0.5), 1 / 16);
  assert.equal(bilinearCoverage(bilinearSamples(thin), 0.2), 2 / 16);   // + one sample on each side
  assert.equal(bilinearCoverage(bilinearSamples(wide), 0.5), 0.5);
});

test('the top level is untouched, every level is filtered from the previous one unscaled', () => {
  const top = grass(64, 32, 20, 3);
  const copy = Uint8Array.from(top.data);
  const { levels } = coverageMipChain(top, 1 / 3);
  assert.deepEqual(top.data, copy);
  assert.equal(levels[0].data, top.data);
  // level 2 of the chain = two plain downsamples (colour identical; only the alpha differs, by the scale)
  const l2 = downsample(downsample(top));
  for (let i = 0; i < l2.data.length; i += 4) assert.deepEqual([...levels[2].data.subarray(i, i + 3)], [...l2.data.subarray(i, i + 3)]);
  assert.deepEqual(levels.map(l => [l.width, l.height]), [[64, 32], [32, 16], [16, 8], [8, 4], [4, 2], [2, 1], [1, 1]]);
});

test('downsample: odd sides (KTX2 floor sizes), alpha-weighted colour, transparent blocks keep a plain average', () => {
  const d = new Uint8Array(3 * 1 * 4);
  d.set([255, 0, 0, 255, 0, 0, 0, 0, 0, 0, 0, 0]);        // 3x1: an opaque red texel, then transparent black
  const o = downsample({ data: d, width: 3, height: 1 });
  assert.equal(o.width, 1); assert.equal(o.height, 1);
  assert.deepEqual([...o.data.subarray(0, 3)], [255, 0, 0]);  // the transparent black does not darken the edge
  assert.equal(o.data[3], Math.round(255 / 3));
  const z = downsample({ data: new Uint8Array([10, 20, 30, 0, 10, 20, 30, 0, 10, 20, 30, 0, 10, 20, 30, 0]), width: 2, height: 2 });
  assert.deepEqual([...z.data], [10, 20, 30, 0]);
});

test('coverageScale: monotone search, nothing to do at 0 or full coverage', () => {
  const h = new Float64Array(256); h[0] = 50; h[40] = 30; h[200] = 20;     // coverage at 1/3: 0.2
  assert.equal(coverageOf(h, 1 / 3), 0.2);
  const s = coverageScale(h, 1 / 3, 0.5);
  assert.equal(s.coverage, 0.5); assert.ok(s.scale > 2 && s.scale < 2.2, `scale ${s.scale}`);   // round(40 s) >= 85
  assert.deepEqual(coverageScale(h, 1 / 3, 0), { scale: 1, coverage: 0.2 });
  assert.deepEqual(coverageScale(h, 1 / 3, 1), { scale: 1, coverage: 0.2 });
  assert.equal(cutoffByte(1 / 3), 85); assert.equal(cutoffByte(0.333), 85); assert.equal(cutoffByte(0.5), 128);
});

test('cutoffFor: the MASK materials\' cutoff, the most common when they differ', () => {
  assert.deepEqual(cutoffFor([{ alphaMode: 'MASK', alphaCutoff: 0.333 }]), { cutoff: 0.333, mixed: false });
  assert.deepEqual(cutoffFor([{ alphaMode: 'MASK' }]), { cutoff: 0.5, mixed: false });
  assert.deepEqual(cutoffFor([{ alphaMode: 'MASK', alphaCutoff: 0.5 }, { alphaMode: 'MASK', alphaCutoff: 0.3 }, { alphaMode: 'MASK', alphaCutoff: 0.3 }]),
    { cutoff: 0.3, mixed: true });
  assert.deepEqual(cutoffFor([{ alphaMode: 'OPAQUE' }]), { cutoff: null, mixed: false });
});
