// The Quest tier's own lightmap set (Docs/PLAN_BLENDER_BAKE.md "the Quest lightmap set"; owner 2026-12-15: one export
// carries both sets, the viewer picks by tier and each device downloads only its own). The bake is made once, at the
// desktop allocation; light_bake.py records per placement the tile the Quest tier should get (bake.json placements'
// res_quest, from texel_density.plan_auto: the charts lowered where the error curve says it costs least, under the
// Quest caps). This file cuts every desktop tile out of its atlas, resamples it to its Quest size and packs the Quest
// tiles into their own atlases with light_bake.pack_tiles' rule (powers of two, largest first, a Z-order curve, the
// smallest power-of-two square or 2:1 rectangle, at most `max` a side). cycles_lightmaps.mjs encodes them like the desktop
// atlases and writes each node's Quest entry as webshipQuest (epic_lightmaps.mjs).
//
// A tile is res x res texels, its UVs 0..1 on the inner res - 2 (one texel of padding a side, light_bake.PAD): the
// inner region is resampled (box: each Quest texel the mean of the desktop texels it covers) and the padding copies the
// nearest inner texel, as the bake's dilation leaves it. Pure (typed arrays), no three.js: node tests load it as is.

export const PAD = 1;

export function mortonXY(i) {
  let x = 0, y = 0, b = 0;
  while (i) {
    x |= (i & 1) << b; i = Math.floor(i / 2);
    y |= (i & 1) << b; i = Math.floor(i / 2);
    b++;
  }
  return [x, y];
}

export function atlasShape(used) {
  let m = 0;
  while (2 ** m < used) m++;
  return [2 ** Math.floor((m + 1) / 2), 2 ** Math.floor(m / 2)];
}

const isPow2 = n => Number.isInteger(n) && n > 0 && (n & (n - 1)) === 0;

// sizes: [res] -> { places: [[atlas, x, y (from the top row)]], shapes: [[w, h]] } (light_bake.pack_tiles)
export function packTiles(sizes, max) {
  const order = sizes.map((s, i) => i).sort((a, b) => sizes[b] - sizes[a] || a - b);
  const places = new Array(sizes.length), used = [];
  let cur = -1, cursor = max * max;
  for (const i of order) {
    const s = sizes[i];
    if (!isPow2(s) || s > max) throw new Error(`tile ${i}: size ${s} is not a power of two up to ${max}`);
    if (cursor + s * s > max * max) { used.push(0); cur++; cursor = 0; }
    const [x, y] = mortonXY(cursor);
    places[i] = [cur, x, y];
    cursor += s * s;
    used[cur] = cursor;
  }
  return { places, shapes: used.map(atlasShape) };
}

// glTF / viewer coordinateScaleBias of a tile (light_bake.scale_bias "gltf")
export function scaleBias(x, yTop, res, W, H, pad = PAD) {
  const inner = res - 2 * pad;
  return [inner / W, inner / H, (x + pad) / W, (yTop + pad) / H];
}

// one tile of an atlas (src: W wide, ch channels, row 0 = the top) resampled to rq x rq -> Float32Array rq * rq * ch
export function resampleTile(src, W, ch, x, y, res, rq) {
  const out = new Float32Array(rq * rq * ch);
  const n0 = res - 2 * PAD, n1 = Math.max(rq - 2 * PAD, 1), s = n0 / n1;
  const acc = new Float64Array(ch);
  for (let j = 0; j < n1; j++) {
    const y0 = Math.floor(j * s), y1 = Math.max(y0 + 1, Math.ceil((j + 1) * s));
    for (let i = 0; i < n1; i++) {
      const x0 = Math.floor(i * s), x1 = Math.max(x0 + 1, Math.ceil((i + 1) * s));
      acc.fill(0);
      let cnt = 0;
      for (let yy = y0; yy < Math.min(y1, n0); yy++) for (let xx = x0; xx < Math.min(x1, n0); xx++) {
        const p = ((y + PAD + yy) * W + (x + PAD + xx)) * ch;
        for (let c = 0; c < ch; c++) acc[c] += src[p + c];
        cnt++;
      }
      const q = ((j + PAD) * rq + (i + PAD)) * ch;
      for (let c = 0; c < ch; c++) out[q + c] = cnt ? acc[c] / cnt : 0;
    }
  }
  // the padding: the nearest inner texel
  for (let j = 0; j < rq; j++) for (let i = 0; i < rq; i++) {
    if (j >= PAD && j < rq - PAD && i >= PAD && i < rq - PAD) continue;
    const jj = Math.min(Math.max(j, PAD), rq - PAD - 1), ii = Math.min(Math.max(i, PAD), rq - PAD - 1);
    const q = (j * rq + i) * ch, r = (jj * rq + ii) * ch;
    for (let c = 0; c < ch; c++) out[q + c] = out[r + c];
  }
  return out;
}

// tiles: [{ key, atlas, x, y, res, rq }] (desktop atlas index and tile, Quest size); atlases[a] = { W, H, rgb (3 ch),
// dir (4 ch) | null, mask: { k, W, px (1 ch, 0..255) } | null } (the desktop atlases as cycles_lightmaps.mjs read them).
// -> { atlases: [{ W, H, rgb, dir, mask }], tiles: { key: { atlas, scale_bias, tile } } }. Texels outside every tile get
// their atlas' mean (as the bake's fill: no black under bilinear / mips). Tiles of different desktop atlases may share a
// Quest atlas when their directions are alike (all with dir or all without): a desktop atlas without dir never mixes
// with one that has it.
export function buildQuestSet(tiles, atlases, max = 2048) {
  const groups = new Map();                     // dir or not: separate Quest atlases (two encodings)
  for (const t of tiles) {
    const k = atlases[t.atlas].dir ? 'dir' : 'flat';
    if (!groups.has(k)) groups.set(k, []);
    groups.get(k).push(t);
  }
  const outAtlases = [], outTiles = {};
  for (const [kind, list] of groups) {
    const { places, shapes } = packTiles(list.map(t => t.rq), max);
    const base = outAtlases.length;
    const withMask = list.some(t => atlases[t.atlas].mask);
    const k = withMask ? Math.max(...list.filter(t => atlases[t.atlas].mask).map(t => atlases[t.atlas].mask.k)) : 0;
    for (const [w, h] of shapes) {
      outAtlases.push({ W: w, H: h, rgb: new Float32Array(w * h * 3), dir: kind === 'dir' ? new Float32Array(w * h * 4) : null,
        mask: withMask ? { k, W: w * k, H: h * k, px: new Uint8Array(w * k * h * k).fill(255) } : null, covered: new Uint8Array(w * h) });
    }
    list.forEach((t, i) => {
      const [a, x, y] = places[i], A = outAtlases[base + a], S = atlases[t.atlas];
      const put = (dst, Wd, ch, data, rq, xo, yo) => {
        for (let j = 0; j < rq; j++) dst.set(data.subarray(j * rq * ch, (j + 1) * rq * ch), ((yo + j) * Wd + xo) * ch);
      };
      put(A.rgb, A.W, 3, resampleTile(S.rgb, S.W, 3, t.x, t.y, t.res, t.rq), t.rq, x, y);
      if (A.dir) put(A.dir, A.W, 4, resampleTile(S.dir, S.W, 4, t.x, t.y, t.res, t.rq), t.rq, x, y);
      if (A.mask && S.mask) {
        const sm = resampleTile(Float32Array.from(S.mask.px), S.mask.W, 1, t.x * S.mask.k, t.y * S.mask.k, t.res * S.mask.k, t.rq * A.mask.k);
        const rk = t.rq * A.mask.k;
        for (let j = 0; j < rk; j++) for (let ii = 0; ii < rk; ii++) A.mask.px[(y * A.mask.k + j) * A.mask.W + x * A.mask.k + ii] = Math.round(sm[j * rk + ii]);
      }
      for (let j = 0; j < t.rq; j++) A.covered.fill(1, (y + j) * A.W + x, (y + j) * A.W + x + t.rq);
      outTiles[t.key] = { atlas: base + a, scale_bias: scaleBias(x, y, t.rq, A.W, A.H), tile: [x, y, t.rq, t.rq] };
    });
  }
  for (const A of outAtlases) {                // outside the tiles: the atlas' mean
    const n = A.W * A.H, m = [0, 0, 0], md = [0, 0, 0, 0];
    let c = 0;
    for (let t = 0; t < n; t++) if (A.covered[t]) {
      for (let k = 0; k < 3; k++) m[k] += A.rgb[3 * t + k];
      if (A.dir) for (let k = 0; k < 4; k++) md[k] += A.dir[4 * t + k];
      c++;
    }
    for (let t = 0; t < n; t++) if (!A.covered[t]) {
      for (let k = 0; k < 3; k++) A.rgb[3 * t + k] = c ? m[k] / c : 0;
      if (A.dir) for (let k = 0; k < 4; k++) A.dir[4 * t + k] = c ? md[k] / c : (k === 3 ? 1 : 0);
    }
    delete A.covered;
  }
  return { atlases: outAtlases, tiles: outTiles };
}

// texels and MB of a set: resident = two 8 bpp halves (HQ coefficients 0 and 1) + mips, sun masks 8 bpp + mips
export function setBytes(shapes, maskScale = 0) {
  const tex = shapes.reduce((n, [w, h]) => n + w * h, 0);
  return { texels: tex, residentMB: (tex * 2 * 4 / 3 + tex * maskScale * maskScale * 4 / 3) / 1048576 };
}
