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
//   colour maps with a cut-out          UASTC near or far (foliage cards: alpha-tested PNG base colour; "web" alpha_uastc), with
//                                       coverage-preserving alpha mips (alpha_mips.mjs; "web" alpha_coverage_mips, --no-coverage-mips)
// near = used by a mesh whose bounds meet intake "zones".play; a texture shared with a far material is near.
// The policy is texture_policy.mjs (keys documented there and in Docs/THREE_VIEWER.md). Every KTX2 carries its mip chain
// (toktx --generate-mipmap, filter "web" mip_filter; the cut-out colour maps: their own chain, see coverageMipsStep).
// Meshes -> EXT_meshopt_compression, positions / texcoords quantized to 16 bits (lightmap UVs address 4096 atlases).
// Draw calls: 4+ copies of a mesh -> GPU instancing; then static nodes per material + lightmap texture + grid cell ->
// one merged mesh (merge_static.mjs; "web" merge_cell_m, --merge-cell-m, 0 = off). Small static props get extras.wsCullDistance
// (cull_small.mjs; "web" cull_small_m, cull_distance_m, 0 = off) for viewer/lod.js.
// Quality tiers (opt-in: intake "web" tiers: true, or --tiers; web_tiers.mjs): a second output scene_c_hd/ for the desktop from the
// same run and document: colour cap texture_cap_hd (2048), UASTC for near AND far colour within near_colour_mb_hd (400), normal
// maps normal_cap_hd (1024). Geometry and every texture encoded the same in both tiers exist once, in scene_c/ (the HD
// scene.gltf points at them); layers / probes / lights / collision stay in scene_c/ and the viewer reads them there.
// The Quest output is checked against the profile's web budgets (download MB, draw calls, Mpix): a WARN, never a failure.
// Needs KTX-Software 4.3+ (ktx.exe): %LOCALAPPDATA%\WebShip\KTX-Software-4.4.2\bin, else on PATH.
import fs from 'node:fs';
import os from 'node:os';
import { spawn } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { NodeIO, Logger } from '@gltf-transform/core';
import { ALL_EXTENSIONS, EXTMeshGPUInstancing } from '@gltf-transform/extensions';
import { dedup, prune, meshopt, listTextureSlots, fitWithin } from '@gltf-transform/functions';
import { toktx, Mode } from '@gltf-transform/cli';
import { MeshoptEncoder, MeshoptDecoder } from 'meshoptimizer';
import sharp from 'sharp';
import { EpicLightmapTextures } from './epic_lightmaps.mjs';
import { nearFirst } from './viewer/loading.js';
import { nodeKeys } from './extract_layer.mjs';
import { packCollisionFile } from './collision_pack.mjs';
import { coverageMipChain, cutoffFor } from './alpha_mips.mjs';
import { toksvigCandidates, encodeToksvigKtx } from './toksvig_mips.mjs';
import { encodeLightmapKtx } from './lightmap_ktx.mjs';
import { classifyTextures, materialExtents, mipFilter, ktx2Info, CLASSES, POLICY_DEFAULTS } from './texture_policy.mjs';
import { planMerge, applyMerge, unsharePrimitives, variantsNamesOf, MERGE_DEFAULTS, isLibraryNode, libraryMaterialNames } from './merge_static.mjs';
import { applyCull, CULL_DEFAULTS } from './cull_small.mjs';
import { autoCell, AUTO_CELL } from './viewer/reflections.js';
import { TIER_DEFAULTS, BUDGET_ITEMS, encodingKey, budgetsFor, webKeysFor, checkBudgets, shareFiles, foliageSplit } from './web_tiers.mjs';

const args = process.argv.slice(2);
const project = args[0];
const opt = (name, def) => { const i = args.indexOf('--' + name); return i > 0 ? args[i + 1] : def; };
// --cap, else <Project>/WebShip/intake.json "web": {"texture_cap"}, else the profile's "web" texture_cap (interior: 1024), else 2048
// one read, BOM-tolerant (PowerShell 5.1's -Encoding UTF8 writes one, and a silent fallback to the defaults once compressed
// Serre without its texture cap: 353 MB instead of 232); unreadable = a loud warning, not silence
const intakeAll = (() => {
  const f = path.join(args[0], 'WebShip', 'intake.json');
  if (!fs.existsSync(f)) return {};
  try { return JSON.parse(fs.readFileSync(f, 'utf8').replace(/^\uFEFF/, '')); }
  catch (e) { console.warn(`WARN intake.json unreadable (${e.message}): the defaults apply (no profile, no web keys)`); return {}; }
})();
const PROFILE_DIR = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', '..', 'Plugins', 'WebShip', 'Templates', 'Profiles');
const { web: intakeWeb, from: webKeysFrom } = webKeysFor(PROFILE_DIR, intakeAll);   // the profile's "web" keys, intake's over them
const cap = Number(opt('cap', intakeWeb.texture_cap || 2048));
const instanceMin = Number(opt('instance-min', intakeWeb.instance_min || 4));
const normalCap = Number(opt('normal-cap', intakeWeb.normal_cap || POLICY_DEFAULTS.normal_cap));
const intakeZones = intakeAll.zones || null;
const webCfg = { ...intakeWeb, normal_cap: normalCap };
const numOr = (v, d) => (v === undefined || v === null || v === '' ? d : Number(v));
const colorMode = opt('color', 'etc1s');
console.log(`web keys: ${webKeysFrom}; colour cap ${cap}, normal cap ${normalCap}`);
// (intakeAll: read above)
if (!project) { console.error('usage: node compress.mjs <Project> [--cap 2048] [--color etc1s|uastc]'); process.exit(2); }

const ktxBin = path.join(process.env.LOCALAPPDATA || '', 'WebShip', 'KTX-Software-4.4.2', 'bin');
if (fs.existsSync(path.join(ktxBin, 'ktx.exe'))) process.env.PATH = ktxBin + path.delimiter + process.env.PATH;

const dir = path.join(project, 'WebShip', 'three');
const single = args.includes('--glb');
const outDir = path.join(dir, 'scene_c'), hdDir = path.join(dir, 'scene_c_hd');
const tiers = !single && (args.includes('--tiers') || intakeWeb.tiers === true) && !args.includes('--no-tiers');
const hdCaps = { colour: Number(opt('cap-hd', numOr(intakeWeb.texture_cap_hd, TIER_DEFAULTS.texture_cap_hd))),
  normal: Number(opt('normal-cap-hd', numOr(intakeWeb.normal_cap_hd, TIER_DEFAULTS.normal_cap_hd))),
  nearColourMB: Number(opt('near-colour-mb-hd', numOr(intakeWeb.near_colour_mb_hd, TIER_DEFAULTS.near_colour_mb_hd))) };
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
const texIds = new Map();
const texKey = t => { if (!texIds.has(t)) texIds.set(t, texIds.size); return texIds.get(t); };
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
  .filter(Boolean).flatMap(l => [l.getTexture(), l.getQuestTexture()]).filter(Boolean));
for (const t of lmTextures) {
  const slots = listTextureSlots(t);
  if (slots.length !== 1 || !['lightmapTexture', 'questTexture'].includes(slots[0])) throw new Error(`lightmap texture ${t.getName()} also used as ${slots}`);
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
    if (!mesh || node.getSkin() || node.listChildren().length || isLibraryNode(node)) continue;   // the variants' swatches stay nodes
    const lm = node.getExtension('EPIC_lightmap_textures');
    if (lm && !lm.getTexture()) continue;
    const parent = node.getParentNode();
    // the Quest set's texture too: copies drawn from one desktop atlas but two Quest atlases are two instanced meshes
    const lmTex = lm ? (lm.getQuestTexture() ? `${texKey(lm.getTexture())}|${texKey(lm.getQuestTexture())}` : lm.getTexture()) : null;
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
      // coefficient 1 per instance too when every copy has it (Cycles tiny props, L2: their direction is there), padded to
      // vec4 as lightmap_decode.js coef1() reads a 3-component entry (scale w 0, add w SH_DC); the viewer then decodes
      // them directional (lightmap.js lmEntryAttributes: wsLmScale1 / wsLmAdd1)
      const s1 = nodes.map(nd => nd.getExtension('EPIC_lightmap_textures').get('lightmapScale1'));
      const a1 = nodes.map(nd => nd.getExtension('EPIC_lightmap_textures').get('lightmapAdd1'));
      if (s1.every(v => Array.isArray(v) && v.length >= 3) && a1.every(v => Array.isArray(v) && v.length >= 3)) {
        const S1 = new Float32Array(n * 4), A1 = new Float32Array(n * 4);
        nodes.forEach((nd, i) => {
          S1.set([...s1[i].slice(0, 3), s1[i].length > 3 ? s1[i][3] : 0], i * 4);
          A1.set([...a1[i].slice(0, 3), a1[i].length > 3 ? a1[i][3] : 0.282095], i * 4);
        });
        batch.setAttribute('_LM_SCALE1', doc.createAccessor().setType('VEC4').setArray(S1).setBuffer(buf))
          .setAttribute('_LM_ADD1', doc.createAccessor().setType('VEC4').setArray(A1).setBuffer(buf));
      }
      // the Quest set (cycles_lightmaps.mjs webshipQuest): the same attributes with _LMQ_ (viewer/lightmap.js on the Quest tier)
      if (nodes[0].getExtension('EPIC_lightmap_textures').get('quest')) {
        const qs = nodes.map(nd => nd.getExtension('EPIC_lightmap_textures').get('quest'));
        const put = (name, key, pad) => {
          const A = new Float32Array(n * 4);
          qs.forEach((q, i) => { const v = q[key]; A.set([...v.slice(0, 3), v.length > 3 ? v[3] : pad], i * 4); });
          batch.setAttribute(name, doc.createAccessor().setType('VEC4').setArray(A).setBuffer(buf));
        };
        put('_LMQ_SB', 'coordinateScaleBias', 0); put('_LMQ_SCALE', 'lightmapScale', 0); put('_LMQ_ADD', 'lightmapAdd', 0);
        if (qs.every(q => Array.isArray(q.lightmapScale1) && Array.isArray(q.lightmapAdd1))) {
          put('_LMQ_SCALE1', 'lightmapScale1', 0); put('_LMQ_ADD1', 'lightmapAdd1', 0.282095);
        }
      }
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
// each material's world size (texture_policy.mjs materialExtents: the normal_px_per_m caps, the near_colour_mb ranking),
// measured now: after the merge a merged mesh spans a whole cell, and its small props would read as one big surface
const materialSize = materialExtents(doc);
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

// the variant options' material library (merge_static.mjs isLibraryNode): pinned like a hero material, since only a 1 cm
// swatch draws it in the file and the size rule / near ranking would treat it as a tiny prop's (the target it replaces
// may be the floor). A material name is a glob without wildcards here (UE names: letters, digits, _)
{
  const lib = libraryMaterialNames(doc);
  if (lib.length) {
    webCfg.uastc_materials = [...(webCfg.uastc_materials || []), ...lib];
    console.log(`material library: ${lib.length} variant option materials pinned (${lib.join(', ')})`);
  }
}
// per-texture policy (texture_policy.mjs); a texture is tagged by a throw-away URI so that toktx's pattern selects its class
const policy = classifyTextures(doc, intakeZones, webCfg, { colorFar: colorMode, cap, materialSize });
console.log(`near colour UASTC: ~${policy.nearUastcMB.toFixed(0)} MB estimated (near_colour_mb ${numOr(webCfg.near_colour_mb, POLICY_DEFAULTS.near_colour_mb)}); ` +
  `${policy.demoted.length} textures demoted to ETC1S: over the near_colour_mb budget (fewest near meshes / smallest first)`);
if (policy.alphaCount) console.log(`alpha cut-out colour UASTC: ${policy.alphaCount} textures, ~${policy.alphaUastcMB.toFixed(0)} MB estimated before zstd (outside near_colour_mb; "web" alpha_uastc false = ETC1S)`);
{
  const small = [...policy.values()].filter(p => /^normal/.test(p.cls) && /\(small:/.test(p.reason));
  const pxm = numOr(webCfg.normal_px_per_m, POLICY_DEFAULTS.normal_px_per_m);
  console.log(`normal maps sized by their material (normal_px_per_m ${pxm}, normal_cap_min ${numOr(webCfg.normal_cap_min, POLICY_DEFAULTS.normal_cap_min)}): ` +
    `${small.length} of ${[...policy.values()].filter(p => /^normal/.test(p.cls)).length} under their class cap` +
    (small.length ? ` (${Object.entries(small.reduce((o, p) => ({ ...o, [p.cap]: (o[p.cap] || 0) + 1 }), {})).map(([c, n]) => `${n} at ${c}`).join(', ')})` : ''));
}
const filter = mipFilter(webCfg.mip_filter);
const rdoLambda = numOr(webCfg.uastc_rdo, POLICY_DEFAULTS.uastc_rdo), etc1sQ = numOr(webCfg.etc1s_quality, POLICY_DEFAULTS.etc1s_quality);
const TAG = '__ws_';
// texture -> class key; every texture of the policy gets a tagged URI, except a `reuse`d one (tiers: already encoded by the
// other tier, kept as it is: its URI matches no pattern and toktx skips KTX2 anyway)
const tagPolicy = pol => {
  const tg = new Map();
  if (doKtx) [...pol].forEach(([t, p], i) => {
    const ext = t.getMimeType() === 'image/png' ? 'png' : t.getMimeType() === 'image/ktx2' ? 'ktx2' : 'jpg';
    const key = `${p.cls}.${p.mode}`;
    // the cap travels in the tag (c<side>, c0 = the step's own): a normal map's cap is per texture (normal_px_per_m)
    t.setURI(p.reuse ? `reused_${i}.${ext}` : `${TAG}${key.replace('.', '_')}_c${p.cap || 0}_${i}.${ext}`);
    tg.set(t, key);
  });
  return tg;
};
// Coverage-preserving alpha mips (alpha_mips.mjs; Docs/VEGETATION.md item 6): a cut-out colour map (p.alpha) gets its mip
// chain built here, each level's alpha scaled so the alpha test keeps as many texels as at the top, and `ktx create` encodes
// that chain as given (one input file per level, --levels) instead of --generate-mipmap, which averages a thin blade's
// alpha under the cutoff a few levels down (the far grass thinned out). Same encoder settings as the colour UASTC steps
// below (level 2, RDO lambda, zstd 18, sRGB, the colour cap); toktx then skips these textures (already KTX2).
// "web" alpha_coverage_mips false or --no-coverage-mips: the old path (toktx's own mips). stats collects per-texture coverage.
const coverageMips = webCfg.alpha_coverage_mips !== false && !args.includes('--no-coverage-mips');
const runKtx = params => new Promise(res => {
  const p = spawn('ktx', params); let err = '';
  p.stderr.on('data', d => { err += d; });
  p.on('close', code => res({ code, err })); p.on('error', e => res({ code: -1, err: e.message }));
});
const ceil4 = v => (v <= 4 ? 4 : 4 * Math.ceil(v / 4));
const coverageMipsStep = (pol, colourCap, stats) => async doc => {
  const jobs = [...pol].filter(([t, p]) => p.alpha && p.mode === 'uastc' && !p.reuse && t.getMimeType() === 'image/png');
  if (!jobs.length) return;
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'ws-alphamips-'));
  const threads = Math.max(2, Math.round(os.cpus().length / 4));
  try {
    let next = 0;
    const work = async () => {
      for (let j = next++; j < jobs.length; j = next++) {
        const [t] = jobs[j];
        const mats = t.listParents().filter(m => m.propertyType === 'Material' && m.getBaseColorTexture() === t)
          .map(m => ({ alphaMode: m.getAlphaMode(), alphaCutoff: m.getAlphaCutoff() }));
        const { cutoff, mixed } = cutoffFor(mats);
        if (cutoff === null) continue;                     // not tested after all: toktx's own path
        const src = sharp(t.getImage(), { limitInputPixels: false });
        const meta = await src.metadata();
        // the size toktx would give it: fit within the colour cap, sides rounded up to a multiple of 4
        const [fw, fh] = fitWithin([meta.width, meta.height], [colourCap, colourCap]);
        const w = ceil4(fw), h = ceil4(fh);
        let img = src.ensureAlpha();
        if (w !== meta.width || h !== meta.height) img = img.resize(w, h, { fit: 'fill', kernel: 'lanczos3' });
        const { data } = await img.raw().toBuffer({ resolveWithObject: true });
        const { levels, target } = coverageMipChain({ data: new Uint8Array(data.buffer, data.byteOffset, data.length), width: w, height: h }, cutoff);
        const files = [];
        for (let i = 0; i < levels.length; i++) {
          const f = path.join(tmp, `${j}_${i}.png`);
          await sharp(Buffer.from(levels[i].data.buffer, levels[i].data.byteOffset, levels[i].data.length),
            { raw: { width: levels[i].width, height: levels[i].height, channels: 4 } }).png({ compressionLevel: 1 }).toFile(f);
          files.push(f);
        }
        const out = path.join(tmp, `${j}.ktx2`);
        const params = ['create', '--levels', String(levels.length), '--encode', 'uastc', '--uastc-quality', '2', '--uastc-rdo',
          ...(rdoLambda !== 1 ? ['--uastc-rdo-l', String(rdoLambda)] : []), '--zstd', '18',
          '--assign-tf', 'srgb', '--assign-primaries', 'bt709', '--format', 'R8G8B8A8_SRGB', '--threads', String(threads), ...files, out];
        const r = await runKtx(params);
        if (r.code !== 0) { console.warn(`WARN coverage mips: ktx failed on ${t.getName() || t.getURI()} (toktx's own mips instead): ${r.err.trim().split('\n')[0]}`); continue; }
        t.setImage(new Uint8Array(fs.readFileSync(out))).setMimeType('image/ktx2');
        if (t.getURI()) t.setURI(path.basename(t.getURI()) + '.ktx2');
        // the thinnest level of at least 16x16 texels, as a fraction of the top's coverage: where a plain chain lost the
        // blades (at a 1/3 cutoff a plain chain first widens them a little, then drops them a few levels before 1x1)
        const big = levels.filter(l => l.width * l.height >= 256), rel = v => (target > 0 ? v / target : 1);
        stats.push({ name: t.getName() || t.getURI(), cutoff, mixed, target, levels: levels.length,
          thinBefore: Math.min(...big.map(l => rel(l.coverageBefore))), thinAfter: Math.min(...big.map(l => rel(l.coverage))),
          worst: Math.max(...big.map(l => Math.abs(l.coverage - target))) });
        for (const f of files) fs.rmSync(f, { force: true });
      }
    };
    await Promise.all(Array.from({ length: Math.min(4, jobs.length) }, work));
  } finally { fs.rmSync(tmp, { recursive: true, force: true }); }
};
// Toksvig roughness mips (toksvig_mips.mjs; Docs/PLAN_BLENDER_BAKE.md 6e item 7): a metallicRoughness texture paired with
// exactly one normal map (same UV set, no transform, same aspect, roughnessFactor 1; toksvigCandidates) gets its own chain,
// green widened per level by the normal map's averaged-normal length, encoded as its policy says (ETC1S or UASTC) but
// linear; toktx then skips it (already KTX2). The rest keep toktx's chain and are listed. OFF by default until it has
// been through a full compress run and measured on Serre (2026-12-13): "web" toksvig_mips true or --toksvig turns it on.
const toksvigMips = (webCfg.toksvig_mips === true || args.includes('--toksvig')) && !args.includes('--no-toksvig');
const toksvigStep = (pol, colourCap, stats) => async doc => {
  const mats = [];
  for (const m of doc.getRoot().listMaterials()) {
    const mr = m.getMetallicRoughnessTexture();
    if (!mr) continue;
    const n = m.getNormalTexture(), mi = m.getMetallicRoughnessTextureInfo(), ni = m.getNormalTextureInfo();
    mats.push({ mr, normal: n, mrTexCoord: mi.getTexCoord(), nTexCoord: n ? ni.getTexCoord() : -1,
      mrTransform: !!mi.getExtension('KHR_texture_transform'), nTransform: !!(n && ni.getExtension('KHR_texture_transform')),
      roughnessFactor: m.getRoughnessFactor(), mrSize: mr.getSize(), nSize: n ? n.getSize() : null });
  }
  const cand = toksvigCandidates(mats);
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'ws-toksvig-'));
  try {
    for (const [t, c] of cand) {
      const p = pol.get(t), name = t.getName() || t.getURI();
      if (c.skip) { stats.push({ name, skip: c.skip }); continue; }
      if (!p || p.reuse || !['image/png', 'image/jpeg'].includes(t.getMimeType()) || !['image/png', 'image/jpeg'].includes(c.normal.getMimeType())) {
        stats.push({ name, skip: 'not a source image here (reused or already encoded)' }); continue;
      }
      const sz = t.getSize();
      const [fw, fh] = fitWithin(sz, [colourCap, colourCap]);
      const r = await encodeToksvigKtx({ sharp, runKtx, fs, path, tmp, tag: String(stats.length), mrImage: t.getImage(), normalImage: c.normal.getImage(),
        size: [ceil4(fw), ceil4(fh)], mode: p.mode, rdoLambda, etc1sQ, threads: Math.max(2, Math.round(os.cpus().length / 4)) });
      if (r.error) { console.warn(`WARN toksvig mips: ktx failed on ${name} (toktx's own mips instead): ${r.error}`); stats.push({ name, skip: 'ktx failed' }); continue; }
      t.setImage(r.ktx2).setMimeType('image/ktx2');
      if (t.getURI()) t.setURI(path.basename(t.getURI()) + '.ktx2');
      const far = r.stats[Math.min(3, r.stats.length - 1)];
      stats.push({ name, mode: p.mode, levels: r.stats.length + 1, roughL3: far && [+far.meanRoughPlain.toFixed(3), +far.meanRough.toFixed(3)] });
    }
  } finally { fs.rmSync(tmp, { recursive: true, force: true }); }
};
const logToksvig = (stats, label = '') => {
  if (!stats.length) return;
  const done = stats.filter(s => !s.skip), skip = stats.filter(s => s.skip);
  console.log(`${label}toksvig roughness mips: ${done.length} metallicRoughness textures` +
    (done.length ? ` (level 3 mean roughness plain -> adjusted: ${done.map(s => `${s.name} ${s.roughL3 ? s.roughL3.join(' -> ') : '-'}`).join('; ')})` : '') +
    (skip.length ? `; ${skip.length} kept toktx's chain: ${skip.map(s => `${s.name} (${s.skip})`).join(', ')}` : ''));
};
// Lightmaps: their own step (lightmap_ktx.mjs): the exported RGB is sRGB-encoded, so the KTX2 is an sRGB format and the mips
// are filtered in linear light; toktx would tag it linear (a lightmap has no material slot) and average the codes.
const lightmapStep = pol => async doc => {
  // X1's sun masks (texture_policy.mjs class sunmask) the same way, as linear data
  const jobs = [...pol].filter(([t, p]) => (p.cls === 'lightmap' || p.cls === 'sunmask') && p.mode === 'uastc' && !p.reuse && t.getMimeType() === 'image/png');
  let next = 0;
  await Promise.all(Array.from({ length: Math.min(2, jobs.length) }, async () => {
    for (let j = next++; j < jobs.length; j = next++) {
      const [t, p] = jobs[j];
      t.setImage(await encodeLightmapKtx(t.getImage(), { filter, threads: Math.max(2, Math.round(os.cpus().length / 4)), linear: p.cls === 'sunmask' })).setMimeType('image/ktx2');
      if (t.getURI()) t.setURI(path.basename(t.getURI()) + '.ktx2');
    }
  }));
};
const logCoverage = (stats, label = '') => {
  if (!stats.length) return;
  const avg = f => stats.reduce((n, s) => n + f(s), 0) / stats.length;
  const pct = v => (100 * v).toFixed(1) + ' %';
  const worstPlain = stats.reduce((a, b) => (b.thinBefore < a.thinBefore ? b : a));
  console.log(`${label}coverage-preserving alpha mips: ${stats.length} cut-out colour maps (cutoff ${[...new Set(stats.map(s => s.cutoff.toFixed(3)))].join(', ')}); ` +
    `thinnest level >= 16x16 keeps, of the top's coverage: ${pct(avg(s => s.thinBefore))} plain -> ${pct(avg(s => s.thinAfter))} (mean), ` +
    `worst plain ${pct(worstPlain.thinBefore)} (${worstPlain.name}); ` +
    `largest gap to the top on levels >= 16x16: ${pct(Math.max(...stats.map(s => s.worst)))}` +
    (stats.some(s => s.mixed) ? `; ${stats.filter(s => s.mixed).length} shared by materials with different cutoffs (the most common used)` : ''));
};
const ktxSteps = (pol, colourCap, stats = [], tkStats = []) => {
  const sizeCap = [colourCap, colourCap];
  const common = { encoder: sharp, mipmaps: true, filter };
  const uastc = (cls, extra) => toktx({ ...common, mode: Mode.UASTC, level: 2, zstd: 18, pattern: new RegExp(`^${TAG}${cls}_uastc_`), ...extra });
  // one toktx step per normal-map cap (toktx resizes a whole pattern to one size; the caps differ per texture)
  const normalCaps = [...new Set([...pol.values()].filter(p => /^normal/.test(p.cls)).map(p => p.cap || 0))];
  return [
    ...(coverageMips ? [coverageMipsStep(pol, colourCap, stats)] : []),
    ...(toksvigMips ? [toksvigStep(pol, colourCap, tkStats)] : []),
    lightmapStep(pol),
    ...normalCaps.map(c => uastc(`normal_(near|far)_uastc_c${c}`, { rdo: true, rdoLambda: 1, resize: c ? [c, c] : sizeCap,
      pattern: new RegExp(`^${TAG}normal_(near|far)_uastc_c${c}_`) })),
    uastc('colour_pinned', { rdo: true, rdoLambda, resize: sizeCap }),
    uastc('colour_near', { rdo: true, rdoLambda, resize: sizeCap }),
    uastc('colour_far', { rdo: true, rdoLambda, resize: sizeCap }),
    toktx({ ...common, mode: Mode.ETC1S, quality: etc1sQ, compression: 2, resize: sizeCap, pattern: new RegExp(`^${TAG}colour_(near|far)_etc1s_`) })];
};
// tiers: what each texture is before any encoding, to restore it for the second tier, and its encoding key under the Quest policy
const originals = new Map();
if (tiers) for (const t of doc.getRoot().listTextures()) originals.set(t, { image: t.getImage(), mime: t.getMimeType(), size: t.getSize() });
const questKeys = new Map();
if (tiers) for (const [t, p] of policy) questKeys.set(t, encodingKey(p, originals.get(t).size, cap));
const tagged = tagPolicy(policy);
const steps = [];
const covStats = [], tkStats = [];
if (doKtx) steps.push(...ktxSteps(policy, cap, covStats, tkStats));
// quantizeGeneric 16: the merged meshes' per-vertex lightmap entries (_LM_*, merge_static.mjs) inside [-1, 1] are
// quantized as generic attributes (12 bits by default: coordinateScaleBias off by a texel of a 4096 atlas)
// quantize() needs every primitive in one mesh (merge_static.mjs unsharePrimitives: a shared one is rescaled for its first
// mesh only); applyMerge() shares none any more, so a count here is a new step sharing them: said, and repaired
if (doMeshopt) { const n = unsharePrimitives(doc); if (n) console.warn(`WARN ${n} primitives belonged to several meshes: cloned before quantize`); }
if (doMeshopt) steps.push(meshopt({ encoder: MeshoptEncoder, level: 'medium', quantizePosition: 16, quantizeTexcoord: 16, quantizeGeneric: 16 }));
// quantize logs "Skipping _LM_x; out of [-1,1] range" once per merged mesh (those stay float, by design): counted, one line
const quiet = { n: 0 };
const docLogger = doc.getLogger();
doc.setLogger(new (class extends Logger {
  warn(text) { if (/Skipping _LMQ?_\w+; out of/.test(text)) quiet.n++; else super.warn(text); }
})(docLogger.verbosity ?? Logger.Verbosity.INFO));
await doc.transform(...steps);
doc.setLogger(docLogger);
logCoverage(covStats);
logToksvig(tkStats);
if (quiet.n) console.log(`quantize: ${quiet.n} per-vertex lightmap attributes outside [-1, 1] kept as float (merged meshes)`);

// per-class report: count and MB after compression, plus mips and codec read back from the KTX2 headers
const classReport = (pol, tg, label = '') => {
  const classes = {};
  for (const [t, p] of pol) {
    const key = tg.get(t) || p.cls, c = classes[key] = classes[key] || { count: 0, MB: 0, codec: new Set(), mips: [] };
    c.count++; c.MB += t.getImage().byteLength / 1e6;
    if (t.getMimeType() === 'image/ktx2') { const k = ktx2Info(t.getImage()); c.codec.add(`${k.codec}/${k.scheme}`); c.mips.push(k.levels); }
  }
  const textureClasses = Object.fromEntries(Object.entries(classes).sort().map(([k, c]) => [k, { label: CLASSES[k.split('.')[0]], count: c.count,
    MB: +c.MB.toFixed(2), codec: [...c.codec].join(' '), minMipLevels: c.mips.length ? Math.min(...c.mips) : null }]));
  const flat = [...pol].filter(([t]) => t.getMimeType() === 'image/ktx2' && ktx2Info(t.getImage()).levels < 2);
  const noMips = flat.filter(([t]) => Math.min(...t.getSize()) > 4).map(([t]) => t.getName() || t.getURI());
  for (const [k, c] of Object.entries(textureClasses)) console.log(`${label}  ${c.label.padEnd(22)} ${k.split('.')[1] || ''}`.padEnd(32 + label.length) +
    `${String(c.count).padStart(4)}  ${c.MB.toFixed(1).padStart(7)} MB  ${c.codec}  mips >= ${c.minMipLevels}`);
  if (noMips.length) console.warn(`WARNING: ${label}${noMips.length} KTX2 textures without mip levels: ${noMips.slice(0, 5).join(', ')}`);
  return { textureClasses, noMips };
};
const { textureClasses, noMips } = classReport(policy, tagged);
// tiers: keep the Quest encoding of every texture for the HD pass (a texture the HD policy encodes the same is not encoded again)
const questEncoded = new Map();
if (tiers) for (const t of doc.getRoot().listTextures()) questEncoded.set(t, { image: t.getImage(), mime: t.getMimeType() });
// colour pixels after the cap, for the Mpix budget (lightmaps and normal maps are not colour; read back from the KTX2 header)
const texMpix = t => { const [w, h] = t.getMimeType() === 'image/ktx2' ? (k => [k.width, k.height])(ktx2Info(t.getImage())) : (t.getSize() || [0, 0]); return w * h / 1e6; };
const colourMpix = pol => [...pol].filter(([, p]) => /^colour/.test(p.cls)).reduce((m, [t]) => m + texMpix(t), 0);
const questMpix = colourMpix(policy), questTextureMB = sizes() / 1e6;
// draw calls of the final document, as merge_static.mjs counts them (primitives of the mesh nodes; an instanced node is one)
const questDrawCalls = doc.getRoot().listNodes().reduce((n, nd) => n + (nd.getMesh() ? nd.getMesh().listPrimitives().length : 0), 0);
// the foliage's share of both (web_tiers.mjs foliageSplit; VEGETATION.md item 8): scene totals, the same textures as questMpix
const questFoliage = foliageSplit(doc, t => (/^colour/.test((policy.get(t) || {}).cls || '') ? texMpix(t) : 0));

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
// (scene_c.json "manifest"; also <tier dir>/manifest.json, the copy that gets published). `shared` (the HD tier): files that
// live in scene_c/ and are named by their relative path from the tier's folder ('../scene_c/scene_0.bin').
const NEAR_M = Number(opt('near-m', intakeWeb.near_radius_m || 20));
const makeManifest = (tierDir, texNear, shared = {}) => {
  const where = f => shared[f] ? path.join(tierDir, shared[f]) : path.join(tierDir, f);
  const size = f => fs.statSync(where(f)).size, name = f => shared[f] || f;
  const { partNearest = [], meshBytes = [] } = globalThis.__split || {};
  const parts = fs.readdirSync(outDir).filter(f => /^scene_\d+\.bin$/.test(f)).sort((a, b) => parseInt(a.slice(6)) - parseInt(b.slice(6)))
    .map((file, i) => ({ file: name(file), bytes: size(file), nearest_m: partNearest[i] ?? null }));
  const texFiles = [...doc.getRoot().listTextures()].map(t => t.getURI()).filter(Boolean);
  const textures = texFiles.sort((a, b) => parseInt(a.slice(4)) - parseInt(b.slice(4))).map(f => ({ file: name(f), bytes: size(f) }));
  [...doc.getRoot().listTextures()].forEach(t => { const e = textures.find(x => x.file === name(t.getURI())); if (e) e.near = texNear(t); });
  const sum = (a, f = x => x.bytes) => a.reduce((s, x) => s + f(x), 0);
  const geoTotal = sum(meshBytes), geoNear = sum(meshBytes.filter(m => m.nearest_m !== null && m.nearest_m <= NEAR_M));
  const texTotal = sum(textures), texNear_ = sum(textures.filter(t => t.near));
  return { gltf: { file: 'scene.gltf', bytes: fs.statSync(path.join(tierDir, 'scene.gltf')).size }, parts, textures,
    near: { radius_m: NEAR_M, start: startPoint, geometry_fraction: geoTotal ? +(geoNear / geoTotal).toFixed(3) : null,
            texture_fraction: texTotal ? +(texNear_ / texTotal).toFixed(3) : null } };
};
const logManifest = (m, label = '') => console.log(`${label}manifest: ${m.parts.length} parts, ${m.textures.length} textures; near (${m.near.radius_m} m of the start): geometry ` +
  `${m.near.geometry_fraction === null ? 'n/a' : (100 * m.near.geometry_fraction).toFixed(0) + '%'} (uncompressed), ` +
  `textures ${m.near.texture_fraction === null ? 'n/a' : (100 * m.near.texture_fraction).toFixed(0) + '%'} of the bytes`);
let manifest = null;
if (!single) {
  manifest = makeManifest(outDir, isNearTexture);
  fs.writeFileSync(path.join(outDir, 'manifest.json'), JSON.stringify(manifest) + '\n');
  logManifest(manifest);
}

// ---- the desktop tier (scene_c_hd/): the same document, textures encoded again under the HD caps. Needs the Quest output written
// first (its files are what the HD tier shares); everything the Quest pass did to the document (merge, quantization, the buffer
// split) stays, so the geometry is the same bytes and shareFiles() keeps one copy.
fs.rmSync(hdDir, { recursive: true, force: true });                        // a stale tier of an earlier run never outlives its opt-in
let hdRecord = null, hdManifest = null;
if (tiers) {
  const th = Date.now();
  for (const [t, o] of originals) t.setImage(o.image).setMimeType(o.mime);   // the sources again (a texture toktx failed on is one already)
  // normal_px_per_m 0: the desktop tier keeps every normal map at normal_cap_hd (the size rule is a download lever of the Quest tier)
  const webHd = { ...webCfg, normal_cap: hdCaps.normal, normal_cap_near: hdCaps.normal, near_colour_mb: hdCaps.nearColourMB, normal_px_per_m: 0 };
  const policyHd = classifyTextures(doc, intakeZones, webHd, { colorFar: 'uastc', cap: hdCaps.colour, budgetAll: true, materialSize });
  let reused = 0;
  for (const [t, p] of policyHd) {
    const q = questEncoded.get(t);
    // encoded the same under the Quest policy (lightmaps; a colour map under both caps): the Quest bytes, not another toktx run
    if (doKtx && q && q.mime === 'image/ktx2' && encodingKey(p, originals.get(t).size, hdCaps.colour) === questKeys.get(t)) { t.setImage(q.image).setMimeType(q.mime); p.reuse = true; reused++; }
  }
  const taggedHd = tagPolicy(policyHd);
  console.log(`HD tier: colour cap ${hdCaps.colour}, normals ${hdCaps.normal}, UASTC colour ~${policyHd.nearUastcMB.toFixed(0)} MB estimated (near_colour_mb_hd ${hdCaps.nearColourMB}); ` +
    `${policyHd.demoted.length} textures demoted to ETC1S; ${reused} of ${policyHd.size} textures reuse the Quest encoding`);
  const covStatsHd = [];
  const tkStatsHd = [];
  if (doKtx) await doc.transform(...ktxSteps(policyHd, hdCaps.colour, covStatsHd, tkStatsHd));
  logCoverage(covStatsHd, 'HD ');
  logToksvig(tkStatsHd, 'HD ');
  const { textureClasses: hdClasses } = classReport(policyHd, taggedHd, 'HD ');
  const isNearHd = t => { const p = policyHd.get(t); return !p || !/_far$/.test(p.cls); };
  [...doc.getRoot().listTextures()].sort((a, b) => Number(isNearHd(b)) - Number(isNearHd(a))).forEach((t, i) =>
    t.setURI(`tex/${i}.${t.getMimeType() === 'image/ktx2' ? 'ktx2' : t.getMimeType() === 'image/png' ? 'png' : 'jpg'}`));
  fs.mkdirSync(path.join(hdDir, 'tex'), { recursive: true });
  await io.write(path.join(hdDir, 'scene.gltf'), doc);
  const own = fs.readdirSync(hdDir, { recursive: true }).filter(f => fs.statSync(path.join(hdDir, f)).isFile())
    .reduce((n, f) => n + fs.statSync(path.join(hdDir, f)).size, 0);
  const { shared, sharedBytes } = shareFiles(outDir, hdDir);
  hdManifest = makeManifest(hdDir, isNearHd, shared);
  fs.writeFileSync(path.join(hdDir, 'manifest.json'), JSON.stringify(hdManifest) + '\n');
  logManifest(hdManifest, 'HD ');
  hdRecord = { dir: 'scene_c_hd', cap: hdCaps.colour, normalCap: hdCaps.normal, nearColourMB: hdCaps.nearColourMB, colorFar: 'uastc',
    textureClasses: hdClasses, reusedTextures: reused, nearColourDemoted: policyHd.demoted.length, nearColourUastcMB: +policyHd.nearUastcMB.toFixed(1),
    colourMpix: +colourMpix(policyHd).toFixed(1), sharedFiles: Object.keys(shared).length, sharedMB: +(sharedBytes / MB).toFixed(1),
    ownMB: +((own - sharedBytes) / MB).toFixed(1), seconds: Math.round((Date.now() - th) / 1000) };
  // the Quest viewer finds the tier by this key of the published manifest (scene_c.json is not published)
  manifest.tiers = { hd: { dir: 'scene_c_hd' } };
  fs.writeFileSync(path.join(outDir, 'manifest.json'), JSON.stringify(manifest) + '\n');
}

// collision.glb packed for the download (collision_pack.mjs: 16-bit positions + meshopt; the viewer reads it through
// viewer/collision_load.js). Before the limits below, which count it. An already packed file is left alone.
let collisionPack = null;
try {
  collisionPack = await packCollisionFile(path.join(dir, 'collision.glb'), path.join(dir, 'collision.json'));
  console.log(collisionPack.skipped ? `collision: ${collisionPack.skipped}` : `collision: packed ${(collisionPack.rawBytes / MB).toFixed(1)} -> ` +
    `${(collisionPack.bytes / MB).toFixed(1)} MB (${collisionPack.vertices} vertices, step ${collisionPack.step_mm} mm)`);
} catch (e) { console.warn(`WARN collision.glb not packed (${e.message}): it ships raw`); }
// GitHub Pages limits on what make_site publishes
const walk = d => fs.readdirSync(d, { withFileTypes: true }).flatMap(e => e.isDirectory() ? walk(path.join(d, e.name))
  : [{ path: path.join(d, e.name), size: fs.statSync(path.join(d, e.name)).size }]);
const sceneFiles = single ? [{ path: dst, size: fs.statSync(dst).size }] : walk(outDir);
const hdFiles = tiers ? walk(hdDir) : [];                       // what the HD tier holds of its own (the rest is scene_c/'s)
const dataFiles = ['collision.glb', 'collision.json', 'probes.json', 'lights.json', 'sky.hdr', 'variants.json'].map(f => path.join(dir, f))
  .filter(f => fs.existsSync(f)).map(f => ({ path: f, size: fs.statSync(f).size }));
const published = [...sceneFiles, ...hdFiles,
  ...dataFiles,
  ...walk(path.join(path.dirname(fileURLToPath(import.meta.url)), 'viewer'))];
const sceneBytes = sceneFiles.reduce((s, f) => s + f.size, 0), siteBytes = published.reduce((s, f) => s + f.size, 0);
const biggest = published.reduce((m, f) => (f.size > m.size ? f : m), { size: 0 });
const over = published.filter(f => f.size > fileLimit);
const limits = { fileLimitMB: fileLimit / MB, siteLimitMB: siteLimit / MB, files: sceneFiles.length,
  biggestFile: path.relative(dir, biggest.path), biggestMB: +(biggest.size / MB).toFixed(1), siteMB: +(siteBytes / MB).toFixed(1) };
// web budgets of the profile (Quest tier): download = scene_c/ without the light layers (loaded on demand) + the data files the
// first load reads; draw calls; colour Mpix after the cap. A WARN, never a failure.
const budgets = (() => {
  const { limits: lim, from } = budgetsFor(PROFILE_DIR, intakeAll);
  const dl = [...sceneFiles.filter(f => !/^layers([\\/]|\.json$)/.test(path.relative(outDir, f.path))), ...dataFiles].reduce((n, f) => n + f.size, 0);
  const c = checkBudgets(lim, { download_mb: +(dl / MB).toFixed(1), draw_calls: questDrawCalls, mpix: +questMpix.toFixed(1) });
  return { profile: intakeAll.profile || null, from, ...c, foliage: questFoliage };
})();
const out = {
  src: fs.statSync(src).size, dst: sceneBytes, limits, seconds: Math.round((Date.now() - t0) / 1000),
  texturesBefore: before.textures, textureMBBefore: +(before.textureBytes / 1e6).toFixed(1),
  texturesAfter: doc.getRoot().listTextures().length, textureMBAfter: +questTextureMB.toFixed(1),
  lightmappedNodes: lmAfter, notKtx2: notKtx, cap, colorMode, textureClasses, nearColourDemoted: policy.demoted.length, nearColourDemotedNames: policy.demoted.map(t => t.getName() || t.getURI()), nearColourUastcMB: +policy.nearUastcMB.toFixed(1),
  normalsSized: [...policy].filter(([, p]) => /^normal/.test(p.cls) && /\(small:/.test(p.reason)).map(([t, p]) => ({ name: t.getName() || t.getURI(), cap: p.cap, size_m: +p.size.toFixed(2) })), texturesWithoutMips: noMips.length, instancedMeshes: instanced, instancedNodes: instanceNodes, lightmappedInstanced: globalThis.__lmInstanced, merge: mergeRecord, cull: cullRecord, collisionPack, manifest, budgets: budgets.items, budgetsFrom: budgets.from, budgetsFoliage: budgets.foliage,
  tiers: tiers ? { quest: { dir: 'scene_c', cap, colorMode, MB: +(sceneBytes / MB).toFixed(1), textureMB: +questTextureMB.toFixed(1), colourMpix: +questMpix.toFixed(1), drawCalls: questDrawCalls },
    hd: { ...hdRecord, MB: +(hdRecord.ownMB + hdRecord.sharedMB).toFixed(1) } } : null,
};
fs.writeFileSync(path.join(dir, 'scene_c.json'), JSON.stringify(out, null, 2) + '\n');
console.log(`${(out.src / 1e6).toFixed(1)} MB -> ${(out.dst / 1e6).toFixed(1)} MB in ${out.seconds} s; textures ` +
  `${out.textureMBBefore} -> ${out.textureMBAfter} MB (${out.texturesAfter}); lightmapped nodes ${lmAfter}; ` +
  `not KTX2: ${notKtx.length ? notKtx.join(', ') : 'none'}`);
console.log(`GitHub Pages: ${limits.files} scene files, biggest ${limits.biggestFile} ${limits.biggestMB} MB ` +
  `(limit ${limits.fileLimitMB}), site ${limits.siteMB} MB (limit ${limits.siteLimitMB})`);
if (tiers) console.log(`tiers: Quest ${(sceneBytes / MB).toFixed(1)} MB (colour cap ${cap}), HD ${out.tiers.hd.MB} MB (colour cap ${hdCaps.colour}; ${out.tiers.hd.ownMB} MB of its own, ` +
  `${out.tiers.hd.sharedMB} MB shared with scene_c/ in ${out.tiers.hd.sharedFiles} files), ${hdRecord.seconds} s for the HD tier`);
{
  const b = budgets.items, f = k => `${k} ${b[k].value}/${b[k].limit}${b[k].over ? ' OVER' : ''}`;
  console.log(`budgets (${budgets.from}): ${BUDGET_ITEMS.map(f).join(', ')}`);
  const fd = budgets.foliage.draw_calls, fm = budgets.foliage.mpix;
  console.log(`  of which foliage (scene totals, not a frame): draw calls ${fd.grass + fd.plant} (grass ${fd.grass}, other plants ${fd.plant}), ` +
    `Mpix ${(fm.grass + fm.plant).toFixed(1)} (grass ${fm.grass}, other plants ${fm.plant}); overdraw needs a render: viewer ?overdraw=1`);
  if (budgets.warnings.length) console.warn(`WARN budgets over (Quest tier): ${budgets.warnings.join('; ')}`);
}
if (over.length || siteBytes > siteLimit) {
  if (over.length) console.error(`OVER THE FILE LIMIT (${limits.fileLimitMB} MB): ` +
    over.map(f => `${path.relative(dir, f.path)} ${(f.size / MB).toFixed(0)} MB`).join(', ') +
    ' (collision: raise "web" collision_tolerance_cm; scene: split is automatic, a lone texture over the limit needs a lower texture_cap)');
  if (siteBytes > siteLimit) console.error(`OVER THE SITE LIMIT: ${limits.siteMB} MB > ${limits.siteLimitMB} MB ` +
    '(lower "web" texture_cap / normal_cap, grass_keep, max_tris)');
  process.exit(3);
}
