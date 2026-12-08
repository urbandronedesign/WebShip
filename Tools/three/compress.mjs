// GPU compression of a WebShip scene.glb (Tools/editor/ws_gltf.py):
//   node Tools/three/compress.mjs <Project> [--cap 2048] [--color etc1s|uastc]
// reads <Project>/WebShip/three/scene.glb, writes scene_c.glb next to it (the viewer prefers it; ?raw=1 loads the
// original). Textures -> KTX2 (KHR_texture_basisu; transcoded on the device to BC7/BC3 on desktop, ASTC on Quest):
//   lightmaps (EPIC_lightmap_textures)  UASTC, full size, no RDO (log-luminance in alpha must stay precise)
//   normal maps                         UASTC + RDO, capped
//   other maps                          ETC1S (default) or UASTC, capped
// Meshes -> EXT_meshopt_compression, positions / texcoords quantized to 16 bits (lightmap UVs address 4096 atlases).
// Needs KTX-Software 4.3+ (ktx.exe): %LOCALAPPDATA%\WebShip\KTX-Software-4.4.2\bin, else on PATH.
import fs from 'node:fs';
import path from 'node:path';
import { NodeIO } from '@gltf-transform/core';
import { ALL_EXTENSIONS } from '@gltf-transform/extensions';
import { dedup, prune, meshopt, listTextureSlots } from '@gltf-transform/functions';
import { toktx, Mode } from '@gltf-transform/cli';
import { MeshoptEncoder, MeshoptDecoder } from 'meshoptimizer';
import sharp from 'sharp';
import { EpicLightmapTextures } from './epic_lightmaps.mjs';

const args = process.argv.slice(2);
const project = args[0];
const opt = (name, def) => { const i = args.indexOf('--' + name); return i > 0 ? args[i + 1] : def; };
const cap = Number(opt('cap', 2048));
const normalCap = Number(opt('normal-cap', 1024));
const colorMode = opt('color', 'etc1s');
if (!project) { console.error('usage: node compress.mjs <Project> [--cap 2048] [--color etc1s|uastc]'); process.exit(2); }

const ktxBin = path.join(process.env.LOCALAPPDATA || '', 'WebShip', 'KTX-Software-4.4.2', 'bin');
if (fs.existsSync(path.join(ktxBin, 'ktx.exe'))) process.env.PATH = ktxBin + path.delimiter + process.env.PATH;

const dir = path.join(project, 'WebShip', 'three');
const src = path.join(dir, 'scene.glb'), dst = path.join(dir, opt('out', 'scene_c.glb'));
await MeshoptEncoder.ready;
const io = new NodeIO()
  .registerExtensions([EpicLightmapTextures, ...ALL_EXTENSIONS])   // ours first: KHR_texture_basisu rewrites its textures after
  .registerDependencies({ 'meshopt.encoder': MeshoptEncoder, 'meshopt.decoder': MeshoptDecoder });

const t0 = Date.now();
const doc = await io.read(src);
const lmBefore = doc.getRoot().listNodes().filter(n => n.getExtension('EPIC_lightmap_textures')).length;
// a lightmap texture must be used as a lightmap only (first version read the wrong textures: base colours became
// "lightmaps" and were encoded as such)
const lmTextures = new Set(doc.getRoot().listNodes().map(n => n.getExtension('EPIC_lightmap_textures'))
  .filter(Boolean).map(l => l.getTexture()));
for (const t of lmTextures) {
  const slots = listTextureSlots(t);
  if (slots.length !== 1 || slots[0] !== 'lightmapTexture') throw new Error(`lightmap texture ${t.getName()} also used as ${slots}`);
  if (!/lightmap/i.test(t.getName())) throw new Error(`lightmap texture is named ${t.getName()}: wrong texture?`);
}
console.log(`lightmap textures: ${[...lmTextures].map(t => t.getName()).join(', ')}`);
const sizes = () => doc.getRoot().listTextures().reduce((s, t) => s + t.getImage().byteLength, 0);
const before = { textures: doc.getRoot().listTextures().length, textureBytes: sizes() };

const sizeCap = [cap, cap];
const doKtx = !args.includes('--no-ktx'), doMeshopt = !args.includes('--no-meshopt');
// keepAttributes: no material reads the lightmap UVs (TEXCOORD_1), so a default prune deletes them (first version:
// every mesh lost them and the lightmaps were sampled at UV 0)
const steps = [dedup(), prune({ keepAttributes: true })];
if (doKtx) steps.push(
  toktx({ encoder: sharp, mode: Mode.UASTC, slots: /^lightmapTexture$/, level: 2, rdo: false, zstd: 18 }),
  toktx({ encoder: sharp, mode: Mode.UASTC, slots: /^normalTexture$/, level: 2, rdo: true, rdoLambda: 1, zstd: 18,
          resize: [normalCap, normalCap] }),
  colorMode === 'uastc'
    ? toktx({ encoder: sharp, mode: Mode.UASTC, level: 2, rdo: true, rdoLambda: 2, zstd: 18, resize: sizeCap })
    : toktx({ encoder: sharp, mode: Mode.ETC1S, quality: 255, compression: 2, resize: sizeCap }));
if (doMeshopt) steps.push(meshopt({ encoder: MeshoptEncoder, level: 'medium', quantizePosition: 16, quantizeTexcoord: 16 }));
await doc.transform(...steps);

const lmAfter = doc.getRoot().listNodes().filter(n => n.getExtension('EPIC_lightmap_textures')).length;
const notKtx = !doKtx ? [] : doc.getRoot().listTextures().filter(t => t.getMimeType() !== 'image/ktx2').map(t => t.getName() || t.getURI());
if (lmAfter !== lmBefore) throw new Error(`lightmapped nodes ${lmBefore} -> ${lmAfter}: the lightmap extension was lost`);
// every lightmapped primitive must still have its lightmap UV set
let missingUv = 0;
for (const node of doc.getRoot().listNodes()) {
  const lm = node.getExtension('EPIC_lightmap_textures'), mesh = node.getMesh();
  if (!lm || !mesh) continue;
  const attr = `TEXCOORD_${lm.getTextureInfo().getTexCoord()}`;
  for (const prim of mesh.listPrimitives()) if (!prim.getAttribute(attr)) missingUv++;
}
if (missingUv) throw new Error(`${missingUv} lightmapped primitives lost their lightmap UVs`);
await io.write(dst, doc);
const out = {
  src: fs.statSync(src).size, dst: fs.statSync(dst).size, seconds: Math.round((Date.now() - t0) / 1000),
  texturesBefore: before.textures, textureMBBefore: +(before.textureBytes / 1e6).toFixed(1),
  texturesAfter: doc.getRoot().listTextures().length, textureMBAfter: +(sizes() / 1e6).toFixed(1),
  lightmappedNodes: lmAfter, notKtx2: notKtx, cap, colorMode,
};
fs.writeFileSync(path.join(dir, 'scene_c.json'), JSON.stringify(out, null, 2) + '\n');
console.log(`${(out.src / 1e6).toFixed(1)} MB -> ${(out.dst / 1e6).toFixed(1)} MB in ${out.seconds} s; textures ` +
  `${out.textureMBBefore} -> ${out.textureMBAfter} MB (${out.texturesAfter}); lightmapped nodes ${lmAfter}; ` +
  `not KTX2: ${notKtx.length ? notKtx.join(', ') : 'none'}`);
