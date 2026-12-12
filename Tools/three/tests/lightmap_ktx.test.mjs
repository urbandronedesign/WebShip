// node --test tests/ : the lightmap atlas goes into the KTX2 as what it is, an sRGB-encoded RGB + linear alpha texture
// (lightmap_ktx.mjs), so that ktx's mip chain filters the light, not the codes, and the DFD agrees with the viewer's
// LIGHTMAP_COLOR_SPACE. Needs KTX-Software (ktx.exe, as compress.mjs): skipped without it.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import sharp from 'sharp';
import { read } from 'ktx-parse';
import { lightmapKtxParams, encodeLightmapKtx } from '../lightmap_ktx.mjs';
import { ktx2Info } from '../texture_policy.mjs';
import { srgbToLinear } from '../viewer/lightmap_decode.js';

const ktxBin = path.join(process.env.LOCALAPPDATA || '', 'WebShip', 'KTX-Software-4.4.2', 'bin');
if (fs.existsSync(path.join(ktxBin, 'ktx.exe'))) process.env.PATH = ktxBin + path.delimiter + process.env.PATH;
const have = !spawnSync('ktx', ['--version']).error;
const skip = have ? false : 'no ktx (KTX-Software 4.3+) installed';

// 8x8 checker of (0,0,0,0) and (255,255,255,255) texels
const checker = async () => {
  const d = Buffer.alloc(8 * 8 * 4);
  for (let y = 0; y < 8; y++) for (let x = 0; x < 8; x++) d.fill((x + y) & 1 ? 255 : 0, (y * 8 + x) * 4, (y * 8 + x) * 4 + 4);
  return new Uint8Array(await sharp(d, { raw: { width: 8, height: 8, channels: 4 } }).png().toBuffer());
};

test('the ktx arguments: an sRGB RGBA8 format, sRGB transfer function, mips filtered by ktx, UASTC without RDO', () => {
  const p = lightmapKtxParams({ src: 'a.png', dst: 'b.ktx2', filter: 'lanczos4' });
  const at = k => p[p.indexOf(k) + 1];
  assert.equal(at('--format'), 'R8G8B8A8_SRGB');
  assert.equal(at('--assign-tf'), 'srgb');
  assert.ok(p.includes('--generate-mipmap'));
  assert.equal(at('--encode'), 'uastc');
  assert.ok(!p.includes('--uastc-rdo'));   // the log-luminance in alpha must stay precise
});

test('the KTX2 is tagged sRGB and keeps its mip chain (what the viewer sets on the texture)', { skip }, async () => {
  const k = await encodeLightmapKtx(await checker());
  const info = ktx2Info(k), c = read(k);
  assert.equal(info.levels, 4);                            // 8, 4, 2, 1
  assert.equal(c.vkFormat, 0);                             // UASTC: undefined VkFormat, the DFD carries the colour model
  assert.equal(c.dataFormatDescriptor[0].transferFunction, 2);   // KHR_DF_TRANSFER_SRGB
});

test('mips average the light, not the codes: RGB through the sRGB curve, alpha (LogL) as is', { skip }, async () => {
  const k = await encodeLightmapKtx(await checker(), { encode: 'none' });
  const c = read(k);
  assert.equal(c.vkFormat, 43);                            // VK_FORMAT_R8G8B8A8_SRGB
  assert.equal(c.levels.length, 4);
  const lvl = c.levels[1].levelData;                       // 4x4
  assert.equal(lvl.length, 4 * 4 * 4);
  // black and white texels in equal parts = linear 0.5 = sRGB code 188 (a mip of the codes would be 127 / 128)
  const lin = srgbToLinear(lvl[0] / 255);
  assert.ok(Math.abs(lin - 0.5) < 0.02, `rgb code ${lvl[0]} = linear ${lin}`);
  assert.ok(lvl[0] >= 180 && lvl[0] <= 195, `rgb code ${lvl[0]}`);
  assert.ok(lvl[3] >= 126 && lvl[3] <= 129, `alpha ${lvl[3]}: averaged as is`);
  // and the base level is untouched
  assert.equal(c.levels[0].levelData[0], 0); assert.equal(c.levels[0].levelData[4], 255);
});
