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
import { ALL_EXTENSIONS, EXTMeshGPUInstancing } from '@gltf-transform/extensions';
import { dedup, prune, meshopt, listTextureSlots } from '@gltf-transform/functions';
import { toktx, Mode } from '@gltf-transform/cli';
import { MeshoptEncoder, MeshoptDecoder } from 'meshoptimizer';
import sharp from 'sharp';
import { EpicLightmapTextures } from './epic_lightmaps.mjs';

const args = process.argv.slice(2);
const project = args[0];
const opt = (name, def) => { const i = args.indexOf('--' + name); return i > 0 ? args[i + 1] : def; };
// --cap, else <Project>/WebShip/intake.json "web": {"texture_cap"} (Quest 3: 1024), else 2048
const intakeWeb = (() => { try { return JSON.parse(fs.readFileSync(path.join(args[0], 'WebShip', 'intake.json'), 'utf8')).web || {}; } catch { return {}; } })();
const cap = Number(opt('cap', intakeWeb.texture_cap || 2048));
const instanceMin = Number(opt('instance-min', intakeWeb.instance_min || 4));
const normalCap = Number(opt('normal-cap', intakeWeb.normal_cap || 1024));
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
let lmBefore = doc.getRoot().listNodes().filter(n => n.getExtension('EPIC_lightmap_textures')).length;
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

// GPU instancing (EXT_mesh_gpu_instancing; three's GLTFLoader makes an InstancedMesh): nodes that share a mesh, a
// parent and (if lightmapped) a lightmap texture, with no children, no skin. Serre_GRP01: thousands of grass clumps,
// one node and one draw call each. Lightmapped copies (chairs, benches, tables: each reads its own part of the atlas)
// carry their lightmap entry per instance: _LM_SB = coordinateScaleBias, _LM_SCALE = lightmapScale, _LM_ADD =
// lightmapAdd (vec4 each; GLTFLoader puts them on the geometry as instanced attributes, viewer/lightmap.js reads them).
// The instanced node keeps the first copy's EPIC_lightmap_textures entry for the texture and its UV channel.
let instanced = 0, instanceNodes = 0;
// identical meshes / materials merged first: the UE exporter writes a copy of a mesh per component when a material
// needs mesh data to bake, and copies only group if they share one mesh
await doc.transform(dedup());
{
  const root = doc.getRoot();
  const groups = new Map();
  for (const node of root.listNodes()) {
    const mesh = node.getMesh();
    if (!mesh || node.getSkin() || node.listChildren().length) continue;
    const lm = node.getExtension('EPIC_lightmap_textures');
    if (lm && !lm.getTexture()) continue;
    const parent = node.getParentNode();
    const lmTex = lm ? lm.getTexture() : null;
    if (!groups.has(mesh)) groups.set(mesh, new Map());
    const byParent = groups.get(mesh);
    if (!byParent.has(parent)) byParent.set(parent, new Map());
    const byLightmap = byParent.get(parent);
    if (!byLightmap.has(lmTex)) byLightmap.set(lmTex, []);
    byLightmap.get(lmTex).push(node);
  }
  const ext = doc.createExtension(EXTMeshGPUInstancing).setRequired(true);
  let lmInstanced = 0, lmInstanceNodes = 0;
  for (const [mesh, byParent] of groups) for (const [parent, byLightmap] of byParent) for (const [lmTex, nodes] of byLightmap) {
    if (nodes.length < instanceMin) continue;
    const n = nodes.length, T = new Float32Array(n * 3), R = new Float32Array(n * 4), S = new Float32Array(n * 3);
    nodes.forEach((nd, i) => { T.set(nd.getTranslation(), i * 3); R.set(nd.getRotation(), i * 4); S.set(nd.getScale(), i * 3); });
    const buf = root.listBuffers()[0];
    const batch = ext.createInstancedMesh()
      .setAttribute('TRANSLATION', doc.createAccessor().setType('VEC3').setArray(T).setBuffer(buf))
      .setAttribute('ROTATION', doc.createAccessor().setType('VEC4').setArray(R).setBuffer(buf))
      .setAttribute('SCALE', doc.createAccessor().setType('VEC3').setArray(S).setBuffer(buf));
    const inst = doc.createNode(`${mesh.getName() || 'mesh'}_instances`).setMesh(mesh).setExtension('EXT_mesh_gpu_instancing', batch);
    if (lmTex) {
      const SB = new Float32Array(n * 4), SC = new Float32Array(n * 4), AD = new Float32Array(n * 4);
      nodes.forEach((nd, i) => {
        const l = nd.getExtension('EPIC_lightmap_textures');
        SB.set(l.get('coordinateScaleBias'), i * 4); SC.set(l.get('lightmapScale'), i * 4); AD.set(l.get('lightmapAdd'), i * 4);
      });
      batch.setAttribute('_LM_SB', doc.createAccessor().setType('VEC4').setArray(SB).setBuffer(buf))
        .setAttribute('_LM_SCALE', doc.createAccessor().setType('VEC4').setArray(SC).setBuffer(buf))
        .setAttribute('_LM_ADD', doc.createAccessor().setType('VEC4').setArray(AD).setBuffer(buf));
      inst.setExtension('EPIC_lightmap_textures', nodes[0].getExtension('EPIC_lightmap_textures'));
      lmInstanced++; lmInstanceNodes += n;
    }
    if (parent) parent.addChild(inst); else for (const sc of root.listScenes()) if (sc.listChildren().includes(nodes[0])) sc.addChild(inst);
    for (const nd of nodes) nd.dispose();
    instanced++; instanceNodes += n;
  }
  if (!instanced) ext.dispose();
  console.log(`instancing: ${instanceNodes} nodes -> ${instanced} instanced meshes (min ${instanceMin}); ` +
              `lightmapped: ${lmInstanceNodes} nodes -> ${lmInstanced}`);
  globalThis.__lmInstanced = { lmInstanced, lmInstanceNodes };
  lmBefore -= lmInstanceNodes - lmInstanced;         // merged on purpose: n lightmapped nodes -> 1
}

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
  lightmappedNodes: lmAfter, notKtx2: notKtx, cap, colorMode, instancedMeshes: instanced, instancedNodes: instanceNodes, lightmappedInstanced: globalThis.__lmInstanced,
};
fs.writeFileSync(path.join(dir, 'scene_c.json'), JSON.stringify(out, null, 2) + '\n');
console.log(`${(out.src / 1e6).toFixed(1)} MB -> ${(out.dst / 1e6).toFixed(1)} MB in ${out.seconds} s; textures ` +
  `${out.textureMBBefore} -> ${out.textureMBAfter} MB (${out.texturesAfter}); lightmapped nodes ${lmAfter}; ` +
  `not KTX2: ${notKtx.length ? notKtx.join(', ') : 'none'}`);
