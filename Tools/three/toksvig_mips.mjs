// Toksvig-style roughness mipmaps (Docs/PLAN_BLENDER_BAKE.md 6e item 7, the export half of specular anti-aliasing), used by
// compress.mjs before the KTX2 encoding. Pure functions over raw RGBA8 (no I/O) so that tests/specular_aa.test.mjs can run
// them on a synthetic texture.
//
// Why: a normal map's bumps average out in its own mips (the GPU's mip of a normal map is a shorter, smoother normal),
// so a bumpy glossy surface seen from afar shades as a smooth mirror and its highlight sparkles from pixel to pixel: the
// roughness the bumps stood for is lost. Toksvig (2005) reads it back from the length of the averaged normal: a mip texel
// whose source normals spread has a mean shorter than 1. Here as for GGX (Kaplanyan / Tokuyoshi, the vMF fit): with r =
// |mean of the unit source normals under the mip texel|, the spread is kappa = (3 r - r^3) / (1 - r^2) and the lobe
// widens by alpha^2 += 2 / kappa (capped, `cap`), alpha = perceptual roughness^2. The metallicRoughness texture's
// roughness (green) gets it per level, so the runtime samples the adjusted value at the mip the GPU picks; level 0 is
// untouched (a texel's own normal has no spread). Metalness (blue) and occlusion (red: an ORM texture) are box-filtered
// as a plain chain would.
// Safe only when the roughness texel and the normal texel cover the same surface: compress.mjs takes a metallicRoughness
// texture only when every material using it pairs it with ONE normal texture, through the same UV set, with no texture
// transform on either, at the same aspect ratio, and a roughnessFactor of 1 (a factor scales the stored value: the
// adjustment would be applied to the wrong roughness). The rest keep their plain chain and are listed.

// the GGX lobe's added alpha^2 for a mean normal length r (0..1]: 2 / kappa, kappa = (3r - r^3) / (1 - r^2)
export function toksvigAdd(r, cap = 0.25) {
  if (!(r < 1 - 1e-6)) return 0;
  const rr = Math.max(r, 1e-4);
  const kappa = (3 * rr - rr * rr * rr) / (1 - rr * rr);
  return Math.min(2 / kappa, cap);
}
// perceptual roughness (0..1) widened by add (alpha^2 units)
export function widenRoughness(rough, add) {
  const a = rough * rough;
  return Math.min(1, Math.sqrt(Math.sqrt(Math.min(1, a * a + add))));
}

// the unit normals of a normal map (RGBA8 or RGB8, tangent space, z reconstructed when the map's blue is flat) resampled to
// width x height by nearest texel (a normal map at another size than the roughness map: compress.mjs caps them apart)
export function unitNormals({ data, width, height, channels = 4 }, W = width, H = height) {
  const out = new Float32Array(W * H * 3);
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
    const sx = Math.min(width - 1, Math.floor((x + 0.5) * width / W)), sy = Math.min(height - 1, Math.floor((y + 0.5) * height / H));
    const i = (sy * width + sx) * channels;
    let nx = data[i] / 255 * 2 - 1, ny = data[i + 1] / 255 * 2 - 1, nz = data[i + 2] / 255 * 2 - 1;
    if (nz <= 0) nz = Math.sqrt(Math.max(0, 1 - nx * nx - ny * ny));
    const l = Math.hypot(nx, ny, nz) || 1;
    out.set([nx / l, ny / l, nz / l], 3 * (y * W + x));
  }
  return out;
}

// one 2x2 box step (odd sizes: the last row / column counted once), for n floats per texel
function boxDown(src, w, h, n) {
  const W = Math.max(1, w >> 1), H = Math.max(1, h >> 1), out = new Float32Array(W * H * n);
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
    const xs = [Math.min(w - 1, 2 * x), Math.min(w - 1, 2 * x + 1)], ys = [Math.min(h - 1, 2 * y), Math.min(h - 1, 2 * y + 1)];
    for (let c = 0; c < n; c++) {
      let s = 0;
      for (const yy of ys) for (const xx of xs) s += src[(yy * w + xx) * n + c];
      out[(y * W + x) * n + c] = s / 4;
    }
  }
  return { data: out, width: W, height: H };
}

// The chain: mr = { data: RGBA8, width, height } (the metallicRoughness texture at its encoded size), normals = unitNormals
// at the same size. Returns { levels: [{ data: Uint8Array RGBA8, width, height }], stats: [{ level, meanAdd, maxAdd,
// meanRough, meanRoughPlain }] }. Every level is built from level 0 (roughness and normals box-filtered level by level:
// the mean of means is the mean), and only green is adjusted.
export function toksvigChain(mr, normals, { cap = 0.25 } = {}) {
  const { width, height } = mr;
  let mrF = { data: Float32Array.from(mr.data, v => v / 255), width, height };
  let nF = { data: normals, width, height };
  const levels = [{ data: Uint8Array.from(mr.data), width, height }], stats = [];
  while (mrF.width > 1 || mrF.height > 1) {
    mrF = boxDown(mrF.data, mrF.width, mrF.height, 4);
    nF = boxDown(nF.data, nF.width, nF.height, 3);
    const n = mrF.width * mrF.height, out = new Uint8Array(n * 4);
    let sumAdd = 0, maxAdd = 0, sumR = 0, sumR0 = 0;
    for (let i = 0; i < n; i++) {
      const r = Math.hypot(nF.data[3 * i], nF.data[3 * i + 1], nF.data[3 * i + 2]);
      const add = toksvigAdd(r, cap), g0 = mrF.data[4 * i + 1], g = widenRoughness(g0, add);
      sumAdd += add; maxAdd = Math.max(maxAdd, add); sumR += g; sumR0 += g0;
      out[4 * i] = Math.round(mrF.data[4 * i] * 255);
      out[4 * i + 1] = Math.round(g * 255);
      out[4 * i + 2] = Math.round(mrF.data[4 * i + 2] * 255);
      out[4 * i + 3] = Math.round(mrF.data[4 * i + 3] * 255);
    }
    levels.push({ data: out, width: mrF.width, height: mrF.height });
    stats.push({ level: levels.length - 1, meanAdd: sumAdd / n, maxAdd, meanRough: sumR / n, meanRoughPlain: sumR0 / n });
  }
  return { levels, stats };
}

// Which metallicRoughness textures may take it (see the header). mats = [{ mr, normal, mrTexCoord, nTexCoord, mrTransform,
// nTransform, roughnessFactor, mrSize: [w, h], nSize: [w, h] }] per material using a metallicRoughness texture (textures as
// any comparable identity). Returns Map(mr -> { normal } | { skip: reason }).
export function toksvigCandidates(mats) {
  const by = new Map();
  for (const m of mats) { if (!by.has(m.mr)) by.set(m.mr, []); by.get(m.mr).push(m); }
  const out = new Map();
  for (const [mr, list] of by) {
    const normals = new Set(list.map(m => m.normal));
    const why = list.some(m => !m.normal) ? 'a user without a normal map'
      : normals.size > 1 ? 'shared by materials with different normal maps'
      : list.some(m => m.mrTexCoord !== m.nTexCoord) ? 'different UV sets'
      : list.some(m => m.mrTransform || m.nTransform) ? 'a texture transform'
      : list.some(m => m.roughnessFactor !== 1) ? 'a roughnessFactor other than 1'
      : list.some(m => !m.mrSize || !m.nSize || Math.abs(m.mrSize[0] / m.mrSize[1] - m.nSize[0] / m.nSize[1]) > 1e-3) ? 'different aspect ratios'
      : null;
    out.set(mr, why ? { skip: why } : { normal: list[0].normal });
  }
  return out;
}

// One texture's KTX2 with the Toksvig chain (compress.mjs; the I/O is injected so this module stays pure): mrImage /
// normalImage = encoded image bytes (PNG / JPEG), [w, h] = the size the encoder would give it, mode 'uastc' | 'etc1s' as
// the texture's policy says, linear (data, not colour). runKtx(params) -> { code, err }. Returns { ktx2: Uint8Array, stats }
// or { error }.
export async function encodeToksvigKtx({ sharp, runKtx, fs, path, tmp, tag, mrImage, normalImage, size: [w, h], mode = 'etc1s',
  rdoLambda = 2, etc1sQ = 255, threads = 2, cap = 0.25 }) {
  const raw = async (img, W, H) => {
    let s = sharp(img, { limitInputPixels: false }).ensureAlpha();
    const meta = await sharp(img).metadata();
    if (meta.width !== W || meta.height !== H) s = s.resize(W, H, { fit: 'fill', kernel: 'lanczos3' });
    const { data } = await s.raw().toBuffer({ resolveWithObject: true });
    return new Uint8Array(data.buffer, data.byteOffset, data.length);
  };
  const nMeta = await sharp(normalImage).metadata();
  const mr = { data: await raw(mrImage, w, h), width: w, height: h };
  const nRaw = { data: await raw(normalImage, nMeta.width, nMeta.height), width: nMeta.width, height: nMeta.height, channels: 4 };
  const { levels, stats } = toksvigChain(mr, unitNormals(nRaw, w, h), { cap });
  const files = [];
  for (let i = 0; i < levels.length; i++) {
    const f = path.join(tmp, `${tag}_${i}.png`);
    await sharp(Buffer.from(levels[i].data.buffer, levels[i].data.byteOffset, levels[i].data.length),
      { raw: { width: levels[i].width, height: levels[i].height, channels: 4 } }).png({ compressionLevel: 1 }).toFile(f);
    files.push(f);
  }
  const out = path.join(tmp, `${tag}.ktx2`);
  const enc = mode === 'uastc'
    ? ['--encode', 'uastc', '--uastc-quality', '2', '--uastc-rdo', ...(rdoLambda !== 1 ? ['--uastc-rdo-l', String(rdoLambda)] : []), '--zstd', '18']
    : ['--encode', 'basis-lz', '--clevel', '2', '--qlevel', String(etc1sQ)];
  const r = await runKtx(['create', '--levels', String(levels.length), ...enc, '--assign-tf', 'linear', '--format', 'R8G8B8A8_UNORM',
    '--threads', String(threads), ...files, out]);
  try {
    if (r.code !== 0) return { error: r.err.trim().split('\n')[0] };
    return { ktx2: new Uint8Array(fs.readFileSync(out)), stats };
  } finally { for (const f of [...files, out]) fs.rmSync(f, { force: true }); }
}
