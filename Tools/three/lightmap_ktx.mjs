// The lightmap atlas -> KTX2 (compress.mjs). A lightmap is not a glTF material slot, so @gltf-transform's toktx cannot tell
// its colour space (no slot -> no --assign-tf, format R8G8B8A8_UNORM) and generated the mip chain on the exported bytes as if
// they were linear. They are not: UE's glTF exporter writes the atlas RGB sRGB-ENCODED and alpha (LogL) as is
// (viewer/lightmap_decode.js, Docs/VEGETATION.md "Floor brightness: viewer vs UE"). Mips of encoded bytes average the
// codes, not the light: a texel pair of linear 0.1 / 0.9 gave sRGB-code 0.5 (linear 0.21) instead of 0.5 (code 0.74),
// every minified lightmap came out too dark and its colour (the sqrt UVW) shifted.
// So the lightmap is encoded here with the format the data really is: R8G8B8A8_SRGB, transfer function sRGB. ktx's mip
// generation then filters RGB in linear light and alpha as is (an sRGB format's alpha is linear by definition), and the
// KTX2's DFD says sRGB, which is what the viewer sets on the texture anyway (LIGHTMAP_COLOR_SPACE): three's KTX2Loader
// then picks the sRGB GPU format, the GPU decodes before filtering, and the shader reads UE's values. The alpha mips
// average LogL as is (UE builds no mips for lightmaps, so there is no engine behaviour to match; averaging the log
// is a geometric mean of the light, slightly low only across strong gradients at coarse levels, and it keeps the two
// LogL halves' meaning the same at every level).
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawn } from 'node:child_process';
import sharp from 'sharp';

// ktx create arguments for one lightmap PNG. encode: 'uastc' (the shipped one: level 2, zstd 18, no RDO: the log-luminance
// in alpha must stay precise) or 'none' (raw texels: tests read the mip chain back exactly).
// linear: a linear-data texture of the same family (X1's sun visibility mask: V in R, linear by definition), R8G8B8A8_UNORM
// with the linear transfer function, its mips averaging V itself
export function lightmapKtxParams({ src, dst, filter = 'lanczos4', encode = 'uastc', threads = 2, mipmaps = true, linear = false }) {
  return ['create', ...(mipmaps ? ['--generate-mipmap', '--mipmap-filter', filter] : []),
    ...(encode === 'uastc' ? ['--encode', 'uastc', '--uastc-quality', '2', '--zstd', '18'] : []),
    ...(linear ? ['--assign-tf', 'linear', '--assign-primaries', 'bt709', '--format', 'R8G8B8A8_UNORM']
      : ['--assign-tf', 'srgb', '--assign-primaries', 'bt709', '--format', 'R8G8B8A8_SRGB']), '--threads', String(threads), src, dst];
}

const runKtx = params => new Promise(res => {
  const p = spawn('ktx', params); let err = '';
  p.stderr.on('data', d => { err += d; });
  p.on('close', code => res({ code, err })); p.on('error', e => res({ code: -1, err: e.message }));
});
const ceil4 = v => (v <= 4 ? 4 : 4 * Math.ceil(v / 4));

// PNG bytes -> KTX2 bytes. A side that is not a multiple of 4 is resized up (as toktx would), which a lightmap atlas never is.
export async function encodeLightmapKtx(png, opts = {}) {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'ws-lmktx-'));
  try {
    let img = sharp(Buffer.from(png.buffer, png.byteOffset, png.byteLength), { limitInputPixels: false });
    // a grey mask (X1) to RGB first: V in every channel, so any transcoded format's R holds it
    if (opts.linear) img = img.toColourspace('srgb');
    img = img.ensureAlpha();
    const { width, height } = await img.metadata();
    if (width % 4 || height % 4) img = img.resize(ceil4(width), ceil4(height), { fit: 'fill', kernel: 'lanczos3' });
    const src = path.join(tmp, 'in.png'), dst = path.join(tmp, 'out.ktx2');
    await img.png({ compressionLevel: 1 }).toFile(src);
    const r = await runKtx(lightmapKtxParams({ ...opts, src, dst }));
    if (r.code !== 0) throw new Error(`ktx create failed on a lightmap: ${r.err.trim().split('\n')[0]}`);
    return new Uint8Array(fs.readFileSync(dst));
  } finally { fs.rmSync(tmp, { recursive: true, force: true }); }
}
