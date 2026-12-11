// GPU compression of a WebShip scene.glb (Tools/editor/ws_gltf.py):
//   node Tools/three/compress.mjs <Project> [--cap 2048] [--color etc1s|uastc]
// reads <Project>/WebShip/three/scene.glb, writes the folder scene_c/ next to it: scene.gltf + scene_<n>.bin (geometry
// in parts of at most BIN_MB) + tex/<n>.ktx2, so that no file comes near GitHub's 100 MB file limit (a single
// scene_c.glb was 142 MB for Serre_GRP01). --glb writes the old single scene_c.glb instead (the viewer reads either;
// ?raw=1 loads the original). GitHub Pages limits, checked after the write (exit 3 when over):
//   every published file <= intake.json "web" file_limit_mb (default 100, GitHub refuses larger files)
//   the published site (scene_c/ + collision + json + sky + viewer) <= "web" site_limit_mb (default 1024) Textures -> KTX2 (KHR_texture_basisu; transcoded on the device to BC7/BC3 on desktop, ASTC on Quest):
//   lightmaps (EPIC_lightmap_textures)  UASTC, full size, no RDO (log-luminance in alpha must stay precise)
//   normal maps                         UASTC (+ RDO flag, ignored by ktx for normals), capped: normal_cap (normal_cap_near opts in)
//   colour maps, near the play zone     UASTC + RDO (intake "web" uastc_near, uastc_materials), capped texture_cap
//   colour maps, far                    ETC1S (default quality 255) or UASTC (--color), capped texture_cap
// near = used by a mesh whose bounds meet intake "zones".play; a texture shared with a far material is near.
// The policy is texture_policy.mjs (keys documented there and in Docs/THREE_VIEWER.md). Every KTX2 carries its mip chain
// (toktx --generate-mipmap, filter "web" mip_filter).
// Meshes -> EXT_meshopt_compression, positions / texcoords quantized to 16 bits (lightmap UVs address 4096 atlases).
// Draw calls: 4+ copies of a mesh -> GPU instancing; then static nodes per material + lightmap texture + grid cell ->
// one merged mesh (merge_static.mjs; "web" merge_cell_m, --merge-cell-m, 0 = off). Small static props get extras.wsCullDistance
// (cull_small.mjs; "web" cull_small_m, cull_distance_m, 0 = off) for viewer/lod.js.
// Needs KTX-Software 4.3+ (ktx.exe): %LOCALAPPDATA%\WebShip\KTX-Software-4.4.2\bin, else on PATH.
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { NodeIO, Logger } from '@gltf-transform/core';
import { ALL_EXTENSIONS, EXTMeshGPUInstancing } from '@gltf-transform/extensions';
import { dedup, prune, meshopt, listTextureSlots } from '@gltf-transform/functions';
import { toktx, Mode } from '@gltf-transform/cli';
import { MeshoptEncoder, MeshoptDecoder } from 'meshoptimizer';
import sharp from 'sharp';
import { EpicLightmapTextures } from './epic_lightmaps.mjs';
import { nearFirst } from './viewer/loading.js';
import { nodeKeys } from './extract_layer.mjs';
import { classifyTextures, mipFilter, ktx2Info, CLASSES, POLICY_DEFAULTS } from './texture_policy.mjs';
import { planMerge, applyMerge, variantsNamesOf, MERGE_DEFAULTS } from './merge_static.mjs';
import { applyCull, CULL_DEFAULTS } from './cull_small.mjs';
import { autoCell, AUTO_CELL } from './viewer/reflections.js';

const args = process.argv.slice(2);
const project = args[0];
const opt = (name, def) => { const i = args.indexOf('--' + name); return i > 0 ? args[i + 1] : def; };
// --cap, else <Project>/WebShip/intake.json "web": {"texture_cap"} (Quest 3: 1024), else 2048
const intakeWeb = (() => { try { return JSON.parse(fs.readFileSync(path.join(args[0], 'WebShip', 'intake.json'), 'utf8')).web || {}; } catch { return {}; } })();
const cap = Number(opt('cap', intakeWeb.texture_cap || 2048));
const instanceMin = Number(opt('instance-min', intakeWeb.instance_min || 4));
const normalCap = Number(opt('normal-cap', intakeWeb.normal_cap || POLICY_DEFAULTS.normal_cap));
const intakeZones = (() => { try { return JSON.parse(fs.readFileSync(path.join(args[0], 'WebShip', 'intake.json'), 'utf8')).zones || null; } catch { return null; } })();
const webCfg = { ...intakeWeb, normal_cap: normalCap };
const numOr = (v, d) => (v === undefined || v === null || v === '' ? d : Number(v));
const colorMode = opt('color', 'etc1s');
if (!project) { console.error('usage: node compress.mjs <Project> [--cap 2048] [--color etc1s|uastc]'); process.exit(2); }

const ktxBin = path.join(process.env.LOCALAPPDATA || '', 'WebShip', 'KTX-Software-4.4.2', 'bin');
if (fs.existsSync(path.join(ktxBin, 'ktx.exe'))) process.env.PATH = ktxBin + path.delimiter + process.env.PATH;

const dir = path.join(project, 'WebShip', 'three');
const single = args.includes('--glb');
const outDir = path.join(dir, 'scene_c');
const src = path.join(dir, 'scene.glb'), dst = single ? path.join(dir, opt('out', 'scene_c.glb')) : path.join(outDir, 'scene.gltf');
const MB = 2 ** 20;
const fileLimit = Number(opt('file-limit-mb', intakeWeb.file_limit_mb || 100)) * MB;
const siteLimit = Number(opt('site-limit-mb', intakeWeb.site_limit_mb || 1024)) * MB;
const BIN_MB = Number(opt('bin-mb', 40));   // uncompressed geometry per .bin (meshopt makes it smaller)
await MeshoptEncoder.ready;
const io = new NodeIO()
  .registerExtensions([EpicLightmapTextures, ...ALL_EXTENSIONS])   // ours first: KHR_texture_basisu rewrites its textures after
  .registerDependencies({ 'meshopt.encoder': MeshoptEncoder, 'meshopt.decoder': MeshoptDecoder });

const t0 = Date.now();
const doc = await io.read(src);
// lighting layers (extract_layer.mjs, viewer/light_layers.js): every lightmapped node keeps its key in the export (name,
// "#k" for the k-th repeat) as extras.wsKey, and an instanced node lists its copies' keys (extras.wsInstanceOf, instance
// order), so the layers' per-node entries still find their node after dedup / instancing
{
  const keys = nodeKeys(doc.getRoot().listNodes().map(n => ({ name: n.getName() })));
  doc.getRoot().listNodes().forEach((n, i) => {
    if (n.getExtension('EPIC_lightmap_textures')) n.setExtras({ ...n.getExtras(), wsKey: keys[i] });
  });
}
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
      inst.setExtras({ wsInstanceOf: nodes.map(nd => nd.getExtras().wsKey) });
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

// what the merge and the distance cull must leave alone: variants.json (grabbables, variant targets) and the light layers
let variantsNames = null, layeredKeys = null;
{
  const variantsJson = ['variants.json', path.join('..', 'variants.json')].map(f => path.join(dir, f)).find(f => fs.existsSync(f));
  variantsNames = null;
  if (!variantsJson) console.log('variants.json: none found');
  else try { variantsNames = variantsNamesOf(JSON.parse(fs.readFileSync(variantsJson, 'utf8'))); }
  catch (e) { console.warn(`variants.json: ${variantsJson} unreadable (${e.message}): treated as none`); }
  // light layers (planned: three/layers/layers.json by light_layers.py; extracted: scene_c/layers.json): their per-node
  // entries can't follow a merged mesh, so the keyed lightmapped nodes stay apart. The base layer's keys when it
  // can be read, else every keyed node. Layers baked AFTER a merge: re-run compress (the layers are kept).
  const layersIndex = [path.join(outDir, 'layers.json'), path.join(dir, 'layers', 'layers.json')].find(f => fs.existsSync(f));
  layeredKeys = null;
  if (layersIndex) {
    layeredKeys = true;
    try {
      const ix = JSON.parse(fs.readFileSync(path.join(outDir, 'layers.json'), 'utf8'));
      layeredKeys = new Set(Object.keys(JSON.parse(fs.readFileSync(path.join(outDir, ix.base), 'utf8')).nodes || {}));
    } catch { /* planned only, or no base yet: every keyed node */ }
    console.log(`light layers (${path.relative(dir, layersIndex)}): ${layeredKeys === true ? 'every keyed' : layeredKeys.size} lightmapped node${layeredKeys === true || layeredKeys.size !== 1 ? 's' : ''} kept apart`);
  }
}
// draw-call merge (merge_static.mjs): static nodes sharing a material + lightmap texture + UV channel, per grid cell of
// "web" merge_cell_m (default 8; 0 = off), one mesh each with the lightmap entries per vertex. After instancing (copies
// stay instanced), before the texture policy and the near-first split (they see the merged mesh's union bounds).
// The cell is capped at the automatic reflection probes' cell (viewer/reflections.js autoCell of collision.json's
// bounds, 2-6 m): the viewer picks ONE probe (and one SH irradiance) per mesh at its bounds centre, so a merged mesh
// wider than a probe cell would reflect / be lit from the wrong probe at its far end.
let mergeRecord = null;
{
  let want = Number(opt('merge-cell-m', numOr(intakeWeb.merge_cell_m, MERGE_DEFAULTS.cellM)));
  if (!Number.isFinite(want)) { console.warn('merge: merge_cell_m is not a number, merge off'); want = 0; }
  let probeCell = null;
  try {
    const b = JSON.parse(fs.readFileSync(path.join(dir, 'collision.json'), 'utf8')).bounds_gltf;
    if (b) probeCell = autoCell({ min: { x: b.min[0], z: b.min[2] }, max: { x: b.max[0], z: b.max[2] } });
  } catch { /* no collision.json: no cap */ }
  // no collision.json: the automatic probes' largest cell (they may grow past it to stay under 24 probes, and a
  // probes.json box or ?probecell= ignores it: the cap matches the automatic probes only)
  const cellM = want > 0 ? Math.min(want, probeCell ?? AUTO_CELL.max) : want;
  if (cellM > 0) {
    const lmCount = () => doc.getRoot().listNodes().filter(n => n.getExtension('EPIC_lightmap_textures')).length;
    const lm0 = lmCount(), tm = Date.now();
    const plan = planMerge(doc, { cellM, variantsNames, maxVerts: numOr(intakeWeb.merge_max_verts, MERGE_DEFAULTS.maxVerts),
      sharedMaxVerts: Number(opt('merge-shared-max-verts', numOr(intakeWeb.merge_shared_max_verts, MERGE_DEFAULTS.sharedMaxVerts))),
      layeredKeys });
    mergeRecord = applyMerge(doc, plan).record;
    lmBefore += lmCount() - lm0;                     // merged on purpose: n lightmapped nodes -> 1
    mergeRecord.probe_cell_m = probeCell; mergeRecord.seconds = +((Date.now() - tm) / 1000).toFixed(1);
    console.log(`merge: cell ${cellM.toFixed(1)} m${probeCell && probeCell < want ? ` (capped at the probe cell, merge_cell_m ${want})` : cellM < want ? ` (capped at the probes' largest automatic cell, no collision.json)` : ''}; ` +
      `${mergeRecord.sourceNodes} nodes -> ${mergeRecord.mergedMeshes} meshes in ${mergeRecord.cells} cells; mesh nodes ` +
      `${mergeRecord.nodesBefore} -> ${mergeRecord.nodesAfter}, draw calls (primitives) ${mergeRecord.drawCallsBefore} -> ` +
      `${mergeRecord.drawCallsAfter}; ${mergeRecord.seconds} s`);
    console.log(`  kept apart: ${Object.entries(plan.skipped).map(([k, v]) => `${k} ${v}`).join(', ') || 'none'}`);
    for (const [m, v] of Object.entries(mergeRecord.byMaterial)) console.log(`  ${m.padEnd(40)} ${v.sources} -> ${v.meshes}`);
  } else console.log(`merge: off (merge_cell_m ${want})`);
}

// distance cull of small props (cull_small.mjs): extras.wsCullDistance on static nodes whose world bounds are under "web"
// cull_small_m (default 0.35 m), at "web" cull_distance_m (default 12 m) scaled by size class; viewer/lod.js wraps them in a
// THREE.LOD. After the merge (merged meshes are skipped), before dedup / quantize (world bounds from the accessors' min/max).
// cull_distance_m 0 = off (--cull-distance-m wins).
let cullRecord = null;
{
  const distanceM = Number(opt('cull-distance-m', numOr(intakeWeb.cull_distance_m, CULL_DEFAULTS.distanceM)));
  const smallM = Number(opt('cull-small-m', numOr(intakeWeb.cull_small_m, CULL_DEFAULTS.smallM)));
  if (!Number.isFinite(distanceM) || !Number.isFinite(smallM)) console.warn('cull: cull_distance_m / cull_small_m is not a number, cull off');
  if (distanceM > 0 && smallM > 0) {
    const r = applyCull(doc, { smallM, distanceM, variantsNames, layeredKeys });
    cullRecord = { smallM, distanceM, culled: r.culled, byClass: r.byClass, skipped: r.skipped };
    console.log(`cull: ${r.culled} small nodes (< ${smallM} m) get a cull distance (${Object.entries(r.byClass).map(([k, v]) => `${k} ${v}`).join(', ')}; ${distanceM} m x class); ` +
      `kept: ${Object.entries(r.skipped).map(([k, v]) => `${k} ${v}`).join(', ') || 'none'}`);
  } else console.log(`cull: off (cull_distance_m ${distanceM}, cull_small_m ${smallM})`);
}

const sizeCap = [cap, cap];
const doKtx = !args.includes('--no-ktx'), doMeshopt = !args.includes('--no-meshopt');
// keepAttributes: no material reads the lightmap UVs (TEXCOORD_1), so a default prune deletes them (first version:
// every mesh lost them and the lightmaps were sampled at UV 0)
await doc.transform(dedup(), prune({ keepAttributes: true }));
// distance of every mesh to the start point (collision.json "start"), measured now: meshopt's quantization below moves
// scale into the node matrices. Placements: a plain node's world box; an instanced node's mesh box at each instance.
const startPoint = (() => {
  try {
    const ci = JSON.parse(fs.readFileSync(path.join(dir, 'collision.json'), 'utf8'));
    if (ci.start && ci.start.floor_gltf) return ci.start.floor_gltf;
    const b = ci.bounds_gltf; return b ? [0, 1, 2].map(k => (b.min[k] + b.max[k]) / 2) : null;
  } catch { return null; }
})();
const meshNearest = new Map();            // Mesh -> metres from the start point to its nearest placement
if (startPoint) {
  const placements = [];
  for (const node of doc.getRoot().listNodes()) {
    const mesh = node.getMesh(); if (!mesh) continue;
    let lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
    for (const prim of mesh.listPrimitives()) {
      const pos = prim.getAttribute('POSITION'); if (!pos) continue;
      const mn = pos.getMin([]), mx = pos.getMax([]);
      for (let k = 0; k < 3; k++) { lo[k] = Math.min(lo[k], mn[k]); hi[k] = Math.max(hi[k], mx[k]); }
    }
    if (!isFinite(lo[0])) continue;
    const inst = node.getExtension('EXT_mesh_gpu_instancing'), tr = inst && inst.getAttribute('TRANSLATION');
    if (tr) {
      const T = tr.getArray();
      for (let i = 0; i < T.length; i += 3) placements.push({ id: mesh, min: [0, 1, 2].map(k => lo[k] + T[i + k]), max: [0, 1, 2].map(k => hi[k] + T[i + k]) });
    } else {
      const m = node.getWorldMatrix(), min = [Infinity, Infinity, Infinity], max = [-Infinity, -Infinity, -Infinity];
      for (let c = 0; c < 8; c++) {
        const x = c & 1 ? hi[0] : lo[0], y = c & 2 ? hi[1] : lo[1], z = c & 4 ? hi[2] : lo[2];
        const w = [m[0] * x + m[4] * y + m[8] * z + m[12], m[1] * x + m[5] * y + m[9] * z + m[13], m[2] * x + m[6] * y + m[10] * z + m[14]];
        for (let k = 0; k < 3; k++) { min[k] = Math.min(min[k], w[k]); max[k] = Math.max(max[k], w[k]); }
      }
      placements.push({ id: mesh, min, max });
    }
  }
  for (const p of nearFirst(placements, startPoint)) if (!meshNearest.has(p.id)) meshNearest.set(p.id, p.nearest_m);   // nearest first
}

// per-texture policy (texture_policy.mjs); a texture is tagged by a throw-away URI so that toktx's pattern selects its class
const policy = classifyTextures(doc, intakeZones, webCfg, { colorFar: colorMode, cap });
console.log(`near colour UASTC: ~${policy.nearUastcMB.toFixed(0)} MB estimated (near_colour_mb ${numOr(webCfg.near_colour_mb, POLICY_DEFAULTS.near_colour_mb)}); ` +
  `${policy.demoted.length} textures demoted to ETC1S: over the near_colour_mb budget (fewest near meshes / smallest first)`);
const filter = mipFilter(webCfg.mip_filter);
const rdoLambda = numOr(webCfg.uastc_rdo, POLICY_DEFAULTS.uastc_rdo), etc1sQ = numOr(webCfg.etc1s_quality, POLICY_DEFAULTS.etc1s_quality);
const TAG = '__ws_';
const tagged = new Map();   // texture -> class key
if (doKtx) [...policy].forEach(([t, p], i) => {
  const ext = t.getMimeType() === 'image/png' ? 'png' : 'jpg';
  const key = `${p.cls}.${p.mode}`;
  t.setURI(`${TAG}${key.replace('.', '_')}_${i}.${ext}`);
  tagged.set(t, key);
});
const steps = [];
if (doKtx) {
  const common = { encoder: sharp, mipmaps: true, filter };
  const uastc = (cls, extra) => toktx({ ...common, mode: Mode.UASTC, level: 2, zstd: 18, pattern: new RegExp(`^${TAG}${cls}_uastc_`), ...extra });
  const sizeOf = cls => { const c = [...policy.values()].find(p => p.cls === cls); return c && c.cap ? [c.cap, c.cap] : sizeCap; };
  steps.push(
    uastc('lightmap', { rdo: false }),
    uastc('normal_near', { rdo: true, rdoLambda: 1, resize: sizeOf('normal_near') }),
    uastc('normal_far', { rdo: true, rdoLambda: 1, resize: sizeOf('normal_far') }),
    uastc('colour_pinned', { rdo: true, rdoLambda, resize: sizeCap }),
    uastc('colour_near', { rdo: true, rdoLambda, resize: sizeCap }),
    uastc('colour_far', { rdo: true, rdoLambda, resize: sizeCap }),
    toktx({ ...common, mode: Mode.ETC1S, quality: etc1sQ, compression: 2, resize: sizeCap, pattern: new RegExp(`^${TAG}colour_(near|far)_etc1s_`) }));
}
// quantizeGeneric 16: the merged meshes' per-vertex lightmap entries (_LM_*, merge_static.mjs) inside [-1, 1] are
// quantized as generic attributes (12 bits by default: coordinateScaleBias off by a texel of a 4096 atlas)
if (doMeshopt) steps.push(meshopt({ encoder: MeshoptEncoder, level: 'medium', quantizePosition: 16, quantizeTexcoord: 16, quantizeGeneric: 16 }));
// quantize logs "Skipping _LM_x; out of [-1,1] range" once per merged mesh (those stay float, by design): counted, one line
const quiet = { n: 0 };
const docLogger = doc.getLogger();
doc.setLogger(new (class extends Logger {
  warn(text) { if (/Skipping _LM_\w+; out of/.test(text)) quiet.n++; else super.warn(text); }
})(docLogger.verbosity ?? Logger.Verbosity.INFO));
await doc.transform(...steps);
doc.setLogger(docLogger);
if (quiet.n) console.log(`quantize: ${quiet.n} per-vertex lightmap attributes outside [-1, 1] kept as float (merged meshes)`);

// per-class report: count and MB after compression, plus mips and codec read back from the KTX2 headers
const classes = {};
for (const [t, p] of policy) {
  const key = tagged.get(t) || p.cls, c = classes[key] = classes[key] || { count: 0, MB: 0, codec: new Set(), mips: [] };
  c.count++; c.MB += t.getImage().byteLength / 1e6;
  if (t.getMimeType() === 'image/ktx2') { const k = ktx2Info(t.getImage()); c.codec.add(`${k.codec}/${k.scheme}`); c.mips.push(k.levels); }
}
const textureClasses = Object.fromEntries(Object.entries(classes).sort().map(([k, c]) => [k, { label: CLASSES[k.split('.')[0]], count: c.count,
  MB: +c.MB.toFixed(2), codec: [...c.codec].join(' '), minMipLevels: c.mips.length ? Math.min(...c.mips) : null }]));
const flat = [...policy].filter(([t]) => t.getMimeType() === 'image/ktx2' && ktx2Info(t.getImage()).levels < 2);
const noMips = flat.filter(([t]) => Math.min(...t.getSize()) > 4).map(([t]) => t.getName() || t.getURI());
for (const [k, c] of Object.entries(textureClasses)) console.log(`  ${c.label.padEnd(22)} ${k.split('.')[1] || ''}`.padEnd(32) +
  `${String(c.count).padStart(4)}  ${c.MB.toFixed(1).padStart(7)} MB  ${c.codec}  mips >= ${c.minMipLevels}`);
if (noMips.length) console.warn(`WARNING: ${noMips.length} KTX2 textures without mip levels: ${noMips.slice(0, 5).join(', ')}`);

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
// near = the policy's classification: everything but the far colour / normal maps (lightmaps and pinned materials count)
const isNearTexture = t => { const p = policy.get(t); return !p || !/_far$/.test(p.cls); };
if (!single) {
  // geometry in several buffers, each its own .bin; every texture its own file
  const root = doc.getRoot();
  const bufs = [root.listBuffers()[0] || doc.createBuffer()];
  let used = 0;
  const seen = new Set();
  const take = acc => {
    if (!acc || seen.has(acc)) return 0;
    seen.add(acc);
    const n = acc.getByteLength();
    if (used + n > BIN_MB * MB && used > 0) { bufs.push(doc.createBuffer()); used = 0; }
    acc.setBuffer(bufs[bufs.length - 1]);
    used += n;
    return n;
  };
  // the meshes nearest to the start point first, so the first .bin parts hold the geometry around the visitor (a
  // mesh's instance attributes go with it); meshes without a placement last
  const instAcc = new Map();
  for (const node of root.listNodes()) {
    const inst = node.getExtension('EXT_mesh_gpu_instancing');
    if (inst && node.getMesh()) instAcc.set(node.getMesh(), [...(instAcc.get(node.getMesh()) || []), ...inst.listAttributes()]);
  }
  const meshes = [...root.listMeshes()].sort((a, b) => (meshNearest.get(a) ?? Infinity) - (meshNearest.get(b) ?? Infinity));
  const partNearest = [], meshBytes = [];                 // per .bin: nearest mesh (m); per mesh: {bytes, nearest_m}
  for (const mesh of meshes) {
    let bytes = 0;
    for (const prim of mesh.listPrimitives()) {   // a primitive's data together
      bytes += take(prim.getIndices());
      for (const a of prim.listAttributes()) bytes += take(a);
    }
    for (const a of instAcc.get(mesh) || []) bytes += take(a);
    const d = meshNearest.get(mesh);
    if (d !== undefined) partNearest[bufs.length - 1] = Math.min(partNearest[bufs.length - 1] ?? Infinity, d);
    meshBytes.push({ bytes, nearest_m: d ?? null });
  }
  globalThis.__split = { partNearest, meshBytes };
  for (const a of root.listAccessors()) take(a);                                    // instances, animation...
  bufs.forEach((b, i) => b.setURI(`scene_${i}.bin`));
  for (const b of root.listBuffers()) if (!bufs.includes(b)) b.dispose();
  // texture files numbered near-first (the manifest says which are near)
  const texOrder = [...root.listTextures()].sort((a, b) => Number(isNearTexture(b)) - Number(isNearTexture(a)));
  texOrder.forEach((t, i) => t.setURI(`tex/${i}.${t.getMimeType() === 'image/ktx2' ? 'ktx2' :
    t.getMimeType() === 'image/png' ? 'png' : 'jpg'}`));
  // the lighting layers (tm-step.ps1 bakelayers) live in scene_c/ too: kept across a re-compress (same map, same keys)
  const keepLayers = ['layers', 'layers.json'].map(f => path.join(outDir, f)).filter(f => fs.existsSync(f));
  const stash = path.join(dir, '.scene_c_layers');
  fs.rmSync(stash, { recursive: true, force: true });
  if (keepLayers.length) { fs.mkdirSync(stash); for (const f of keepLayers) fs.renameSync(f, path.join(stash, path.basename(f))); }
  fs.rmSync(outDir, { recursive: true, force: true });
  if (keepLayers.length) {
    fs.mkdirSync(outDir, { recursive: true });
    for (const f of keepLayers) fs.renameSync(path.join(stash, path.basename(f)), f);
    fs.rmSync(stash, { recursive: true, force: true });
  }
  fs.mkdirSync(path.join(outDir, 'tex'), { recursive: true });
  if (fs.existsSync(path.join(dir, 'scene_c.glb'))) fs.rmSync(path.join(dir, 'scene_c.glb'));   // no stale single file
}
await io.write(dst, doc);

// manifest: what the viewer expects to download (progress by bytes) and what is near the start point
// (scene_c.json "manifest"; also scene_c/manifest.json, the copy that gets published)
let manifest = null;
if (!single) {
  const size = f => fs.statSync(path.join(outDir, f)).size;
  const NEAR_M = Number(opt('near-m', intakeWeb.near_radius_m || 20));
  const { partNearest = [], meshBytes = [] } = globalThis.__split || {};
  const parts = fs.readdirSync(outDir).filter(f => /^scene_\d+\.bin$/.test(f)).sort((a, b) => parseInt(a.slice(6)) - parseInt(b.slice(6)))
    .map((file, i) => ({ file, bytes: size(file), nearest_m: partNearest[i] ?? null }));
  const textures = fs.readdirSync(path.join(outDir, 'tex')).sort((a, b) => parseInt(a) - parseInt(b))
    .map(f => ({ file: 'tex/' + f, bytes: size('tex/' + f) }));
  const texList = [...doc.getRoot().listTextures()];
  texList.forEach(t => { const e = textures.find(x => x.file === t.getURI()); if (e) e.near = isNearTexture(t); });
  const sum = (a, f = x => x.bytes) => a.reduce((s, x) => s + f(x), 0);
  const geoTotal = sum(meshBytes), geoNear = sum(meshBytes.filter(m => m.nearest_m !== null && m.nearest_m <= NEAR_M));
  const texTotal = sum(textures), texNear = sum(textures.filter(t => t.near));
  manifest = { gltf: { file: 'scene.gltf', bytes: size('scene.gltf') }, parts, textures,
    near: { radius_m: NEAR_M, start: startPoint, geometry_fraction: geoTotal ? +(geoNear / geoTotal).toFixed(3) : null,
            texture_fraction: texTotal ? +(texNear / texTotal).toFixed(3) : null } };
  fs.writeFileSync(path.join(outDir, 'manifest.json'), JSON.stringify(manifest) + '\n');
  console.log(`manifest: ${parts.length} parts, ${textures.length} textures; near (${NEAR_M} m of the start): geometry ` +
    `${manifest.near.geometry_fraction === null ? 'n/a' : (100 * manifest.near.geometry_fraction).toFixed(0) + '%'} (uncompressed), ` +
    `textures ${manifest.near.texture_fraction === null ? 'n/a' : (100 * manifest.near.texture_fraction).toFixed(0) + '%'} of the bytes`);
}

// GitHub Pages limits on what make_site publishes
const walk = d => fs.readdirSync(d, { withFileTypes: true }).flatMap(e => e.isDirectory() ? walk(path.join(d, e.name))
  : [{ path: path.join(d, e.name), size: fs.statSync(path.join(d, e.name)).size }]);
const sceneFiles = single ? [{ path: dst, size: fs.statSync(dst).size }] : walk(outDir);
const published = [...sceneFiles,
  ...['collision.glb', 'collision.json', 'probes.json', 'lights.json', 'sky.hdr', 'variants.json'].map(f => path.join(dir, f))
    .filter(f => fs.existsSync(f)).map(f => ({ path: f, size: fs.statSync(f).size })),
  ...walk(path.join(path.dirname(fileURLToPath(import.meta.url)), 'viewer'))];
const sceneBytes = sceneFiles.reduce((s, f) => s + f.size, 0), siteBytes = published.reduce((s, f) => s + f.size, 0);
const biggest = published.reduce((m, f) => (f.size > m.size ? f : m), { size: 0 });
const over = published.filter(f => f.size > fileLimit);
const limits = { fileLimitMB: fileLimit / MB, siteLimitMB: siteLimit / MB, files: sceneFiles.length,
  biggestFile: path.relative(dir, biggest.path), biggestMB: +(biggest.size / MB).toFixed(1), siteMB: +(siteBytes / MB).toFixed(1) };
const out = {
  src: fs.statSync(src).size, dst: sceneBytes, limits, seconds: Math.round((Date.now() - t0) / 1000),
  texturesBefore: before.textures, textureMBBefore: +(before.textureBytes / 1e6).toFixed(1),
  texturesAfter: doc.getRoot().listTextures().length, textureMBAfter: +(sizes() / 1e6).toFixed(1),
  lightmappedNodes: lmAfter, notKtx2: notKtx, cap, colorMode, textureClasses, nearColourDemoted: policy.demoted.length, nearColourUastcMB: +policy.nearUastcMB.toFixed(1), texturesWithoutMips: noMips.length, instancedMeshes: instanced, instancedNodes: instanceNodes, lightmappedInstanced: globalThis.__lmInstanced, merge: mergeRecord, cull: cullRecord, manifest,
};
fs.writeFileSync(path.join(dir, 'scene_c.json'), JSON.stringify(out, null, 2) + '\n');
console.log(`${(out.src / 1e6).toFixed(1)} MB -> ${(out.dst / 1e6).toFixed(1)} MB in ${out.seconds} s; textures ` +
  `${out.textureMBBefore} -> ${out.textureMBAfter} MB (${out.texturesAfter}); lightmapped nodes ${lmAfter}; ` +
  `not KTX2: ${notKtx.length ? notKtx.join(', ') : 'none'}`);
console.log(`GitHub Pages: ${limits.files} scene files, biggest ${limits.biggestFile} ${limits.biggestMB} MB ` +
  `(limit ${limits.fileLimitMB}), site ${limits.siteMB} MB (limit ${limits.siteLimitMB})`);
if (over.length || siteBytes > siteLimit) {
  if (over.length) console.error(`OVER THE FILE LIMIT (${limits.fileLimitMB} MB): ` +
    over.map(f => `${path.relative(dir, f.path)} ${(f.size / MB).toFixed(0)} MB`).join(', ') +
    ' (collision: raise "web" collision_tolerance_cm; scene: split is automatic, a lone texture over the limit needs a lower texture_cap)');
  if (siteBytes > siteLimit) console.error(`OVER THE SITE LIMIT: ${limits.siteMB} MB > ${limits.siteLimitMB} MB ` +
    '(lower "web" texture_cap / normal_cap, grass_keep, max_tris)');
  process.exit(3);
}
