// node --test tests/ : lightmap_audit.mjs on a synthetic scene, one node per defect.
// One lightmap atlas, 128x128 (top half = coefficient 0, four 32x32 tiles per row, two rows), five quads:
//   A black (LogL at its floor), B noisy (random LogL per texel), C wasted (UVs cover a 4x4 corner of the tile),
//   D blocky (LogL constant per 4x4 block), E flat (the reference). 128 wide rather than 64: five 32x32 tiles don't
//   fit in a 64x64 coefficient-0 half.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { Document, NodeIO } from '@gltf-transform/core';
import { ALL_EXTENSIONS } from '@gltf-transform/extensions';
import sharp from 'sharp';
import { EpicLightmapTextures, EpicLightmap, EPIC_LIGHTMAP_TEXTURES } from '../epic_lightmaps.mjs';
import { audit } from '../lightmap_audit.mjs';

const W = 128, H = 128, T = 32;
// tile origin (texels, coefficient-0 half) and the alpha (LogL) of each texel in it
let seed = 7;
const rnd = () => ((seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648);
const blockA = new Map();
const NODES = {
  A: { at: [0, 0], a: () => 0 },
  B: { at: [32, 0], a: () => 100 + Math.floor(rnd() * 100) },
  C: { at: [64, 0], a: () => 160, uvMax: 4 / T },
  D: { at: [96, 0], a: (x, y) => { const k = `${x >> 2},${y >> 2}`; if (!blockA.has(k)) blockA.set(k, 100 + Math.floor(rnd() * 100)); return blockA.get(k); } },
  E: { at: [0, 32], a: () => 160 },
};

async function buildGlb(file) {
  const px = Buffer.alloc(W * H * 4);
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {   // neutral: RGB 200, and coefficient 1 = 128
    const o = (y * W + x) * 4; px[o] = px[o + 1] = px[o + 2] = 200; px[o + 3] = 128;
  }
  for (const n of Object.values(NODES)) for (let j = 0; j < T; j++) for (let i = 0; i < T; i++) {
    const x = n.at[0] + i, y = n.at[1] + j;
    px[(y * W + x) * 4 + 3] = n.a(x, y);
  }
  const png = await sharp(px, { raw: { width: W, height: H, channels: 4 } }).png().toBuffer();
  const doc = new Document();
  const buf = doc.createBuffer();
  doc.createExtension(EpicLightmapTextures);
  const tex = doc.createTexture('HQ_Lightmap0_1').setImage(new Uint8Array(png)).setMimeType('image/png');
  const scene = doc.createScene();
  for (const [name, n] of Object.entries(NODES)) {
    const m = n.uvMax || 1;
    const prim = doc.createPrimitive()
      .setAttribute('POSITION', doc.createAccessor().setType('VEC3').setBuffer(buf)
        .setArray(new Float32Array([0, 0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0])))
      .setAttribute('TEXCOORD_1', doc.createAccessor().setType('VEC2').setBuffer(buf)
        .setArray(new Float32Array([0, 0, m, 0, m, m, 0, m])))
      .setIndices(doc.createAccessor().setType('SCALAR').setBuffer(buf).setArray(new Uint16Array([0, 1, 2, 0, 2, 3])));
    const lm = new EpicLightmap(doc.getGraph(), name).setTexture(tex);
    lm.getTextureInfo().setTexCoord(1);
    // LogL in [-8, 8]: alpha 0 decodes to 2^-8 - 0.0186 < 0 = black
    lm.set('lightmapScale', [1, 1, 1, 16]).set('lightmapAdd', [0, 0, 0, -8])
      .set('coordinateScaleBias', [T / W, T / (H / 2), n.at[0] / W, n.at[1] / (H / 2)]);
    scene.addChild(doc.createNode(name).setMesh(doc.createMesh(name).addPrimitive(prim)).setExtension(EPIC_LIGHTMAP_TEXTURES, lm));
  }
  const io = new NodeIO().registerExtensions([EpicLightmapTextures, ...ALL_EXTENSIONS]);
  fs.writeFileSync(file, await io.writeBinary(doc));
}

test('lightmap_audit finds each synthetic defect', async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'lmaudit-'));
  const glb = path.join(dir, 'scene.glb');
  try {
    await buildGlb(glb);
    const res = await audit({ glbPath: glb, log: () => {} });
    const by = Object.fromEntries(res.nodes.map(r => [r.node, r]));
    assert.deepEqual(Object.keys(by).sort(), ['A', 'B', 'C', 'D', 'E']);
    for (const r of res.nodes) {
      assert.equal(r.error, undefined, `${r.node}: ${r.error}`);
      assert.equal(r.islands, 1, `${r.node} islands`);
      assert.equal(r.allocated, 1024, `${r.node} allocated`);
      assert.ok(!r.tileMismatch, `${r.node} outside its tile`);
    }
    const maxBy = k => res.nodes.reduce((m, r) => ((r[k] ?? -1) > (m[k] ?? -1) ? r : m)).node;
    assert.equal(maxBy('blackShare'), 'A'); assert.ok(by.A.blackShare > 0.9, `A black ${by.A.blackShare}`);
    assert.equal(maxBy('noise'), 'B');
    assert.equal(maxBy('waste'), 'C'); assert.ok(by.C.waste > 0.8, `C waste ${by.C.waste}`);
    assert.equal(by.C.covered, 16);
    assert.equal(maxBy('blockiness'), 'D'); assert.ok(by.D.blockiness > 1.5, `D blockiness ${by.D.blockiness}`);
    assert.ok(by.E.blockiness < 1.2, `E blockiness ${by.E.blockiness}`);
    assert.equal(by.E.covered, 1024); assert.equal(by.E.blackShare, 0); assert.equal(by.E.noise, 0);
    assert.equal(res.summary.atlases, 1);
  } finally { fs.rmSync(dir, { recursive: true, force: true }); }
});
