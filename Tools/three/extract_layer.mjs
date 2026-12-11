// Lighting layers (Phase 2, D7; webship/light_layers.py, tm-step.ps1 -Step bakelayers): from one layer's lit export,
// keep only what the viewer needs: its lightmap atlases and, per node, which atlas and which scale / add.
//   node Tools/three/extract_layer.mjs <Project> <id> [--png]
//     reads  <Project>/WebShip/three/layers/<id>/scene.glb (ws_gltf.py on the <Map>_Layer copy)
//     writes <Project>/WebShip/three/scene_c/layers/<id>/lm_<k>.ktx2  (UASTC, mips, no RDO: like compress.mjs's lightmaps;
//            --png keeps the exported PNGs instead, when KTX-Software is missing: heavier, still exact)
//            <Project>/WebShip/three/scene_c/layers/<id>.json         { id, textures: [file], nodes: { key: entry } }
//            + a lighting scenario's lights.json / sky.hdr (ws_lights.py next to its export) into layers/<id>/ as they are
//   node Tools/three/extract_layer.mjs <Project> --finish
//     writes <Project>/WebShip/three/scene_c/layers.json from layers/layers.json (the groups, light_layers.py) + the
//            layer files present; prints WEBSHIP_LAYERS_INDEX PASS|FAIL. Lighting scenarios (Phase 2, D2: one more base
//            per lighting preset, layer id scenario_<preset>): "scenarios": [{ id, label, layer, lights, sky, exposure }],
//            paths relative to scene_c like "base" (lights / sky null when that bake's lights.json / sky.hdr is missing),
//            exposure = the preset's EV (null: unknown), "base_exposure" the real bake's.
// Node entry: t = texture index, uv = lightmap UV channel, s / a = lightmapScale / lightmapAdd, sb = coordinateScaleBias,
// s1 / a1 = coefficient 1's scale / add when the export has them (lightmapScale1 / lightmapAdd1), peak = an upper bound of
// the decoded luminance (from s / a alone: no texel read), so the viewer skips the layers that are black on a node.
// Node key = its glTF name, "#k" appended for the k-th node of the same name (k >= 1, in node order): the same rule in
// compress.mjs (extras.wsKey, extras.wsInstanceOf), so the keys survive instancing.
// The real scene's export and scene_c/scene.gltf are not touched.
import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const LOG_BLACK_POINT = 0.01858136;           // lightmap_decode.js
const LIGHT_FILES = ['lights.json', 'sky.hdr'];  // lights_export.py's files, beside a scenario's export

// the JSON chunk of a .glb (the mapping needs no image decode)
export function glbJson(buf) {
  if (buf.readUInt32LE(0) !== 0x46546c67) throw new Error('not a .glb');
  const len = buf.readUInt32LE(12);
  if (buf.readUInt32LE(16) !== 0x4e4f534a) throw new Error('first .glb chunk is not JSON');
  return JSON.parse(buf.subarray(20, 20 + len).toString('utf8'));
}

// node index -> key (name, "#k" for repeats)
export function nodeKeys(nodes) {
  const seen = new Map();
  return nodes.map((n, i) => {
    const name = n.name || `node${i}`;
    const k = seen.get(name) || 0;
    seen.set(name, k + 1);
    return k ? `${name}#${k}` : name;
  });
}

// upper bound of L * UVW over the tile: LogL's alpha bytes at 1 (or 0 for a negative scale), sqrt(UVW) at 1
export function peakOf(s, a) {
  const hi = (1 + 1 / 255 - 0.5 / 255) * s[3] + a[3], lo = (0 - 0.5 / 255) * s[3] + a[3];
  const L = Math.max(2 ** Math.max(hi, lo) - LOG_BLACK_POINT, 0);
  return L * Math.max(0, s[0] + a[0], s[1] + a[1], s[2] + a[2], a[0], a[1], a[2]);
}

// the mapping from a layer's glTF JSON: { images: [image index per texture k], nodes: { key: entry } }
export function layerMapping(json) {
  const lms = ((json.extensions || {}).EPIC_lightmap_textures || {}).lightmaps || [];
  const keys = nodeKeys(json.nodes || []);
  const imageOf = ti => { const t = json.textures[ti]; return (t.extensions && t.extensions.KHR_texture_basisu || t).source; };
  const images = [], nodes = {};
  (json.nodes || []).forEach((n, i) => {
    const e = n.extensions && n.extensions.EPIC_lightmap_textures;
    const lm = e && lms[e.lightmap];
    if (!lm) return;
    const img = imageOf(lm.texture.index);
    let t = images.indexOf(img);
    if (t < 0) { t = images.length; images.push(img); }
    const r = v => v.map(x => +x.toPrecision(7));
    const entry = { t, uv: lm.texture.texCoord || 0, s: r(lm.lightmapScale), a: r(lm.lightmapAdd), sb: r(lm.coordinateScaleBias) };
    if (Array.isArray(lm.lightmapScale1) && Array.isArray(lm.lightmapAdd1)) { entry.s1 = r(lm.lightmapScale1); entry.a1 = r(lm.lightmapAdd1); }
    entry.peak = +peakOf(lm.lightmapScale, lm.lightmapAdd).toPrecision(4);
    nodes[keys[i]] = entry;
  });
  return { images, nodes };
}

// the image bytes of a .glb image (bufferView) or of a sibling file (uri)
function imageBytes(json, buf, glbPath, idx) {
  const im = json.images[idx];
  if (im.uri) return fs.readFileSync(path.join(path.dirname(glbPath), decodeURIComponent(im.uri)));
  const bv = json.bufferViews[im.bufferView];
  const binStart = 20 + buf.readUInt32LE(12) + 8;
  return buf.subarray(binStart + (bv.byteOffset || 0), binStart + (bv.byteOffset || 0) + bv.byteLength);
}

// UASTC like compress.mjs's lightmaps (texture_policy.mjs: level 2, zstd 18, no RDO, mips with the intake's filter),
// through glTF-Transform's toktx on the layer's own document (its lightmap slots declare RGBA linear)
async function toKtx2(glbPath, imageIdx, project) {
  const { NodeIO } = await import('@gltf-transform/core');
  const { ALL_EXTENSIONS } = await import('@gltf-transform/extensions');
  const { toktx, Mode } = await import('@gltf-transform/cli');
  const sharp = (await import('sharp')).default;
  const { EpicLightmapTextures } = await import('./epic_lightmaps.mjs');
  const { mipFilter } = await import('./texture_policy.mjs');
  const ktxBin = path.join(process.env.LOCALAPPDATA || '', 'WebShip', 'KTX-Software-4.4.2', 'bin');
  if (fs.existsSync(path.join(ktxBin, 'ktx.exe'))) process.env.PATH = ktxBin + path.delimiter + process.env.PATH;
  let web = {};
  try { web = JSON.parse(fs.readFileSync(path.join(project, 'WebShip', 'intake.json'), 'utf8').replace(/^\uFEFF/, '')).web || {}; } catch { /* defaults */ }
  const io = new NodeIO().registerExtensions([EpicLightmapTextures, ...ALL_EXTENSIONS]);
  const doc = await io.read(glbPath);
  const textures = doc.getRoot().listTextures();          // one per glTF image, in image order
  const want = new Map(imageIdx.map((img, k) => [textures[img], k]));
  for (const [t, k] of want) t.setURI(`__wslayer_${k}.png`);
  await doc.transform(toktx({ encoder: sharp, mipmaps: true, filter: mipFilter(web.mip_filter), mode: Mode.UASTC, level: 2,
                               zstd: 18, rdo: false, pattern: /^__wslayer_/ }));
  return [...want].sort((x, y) => x[1] - y[1]).map(([t]) => {
    if (t.getMimeType() !== 'image/ktx2') throw new Error(`${t.getName()} was not encoded to KTX2 (KTX-Software 4.3+ missing? --png keeps PNG)`);
    return Buffer.from(t.getImage());
  });
}

// one layer: returns the written JSON object
export async function extractLayer({ glbPath, outRoot, id, png = false, project = '' }) {
  const buf = fs.readFileSync(glbPath);
  const json = glbJson(buf);
  const { images, nodes } = layerMapping(json);
  if (!images.length) throw new Error(`${glbPath} has no lightmaps: was the ${id} copy baked?`);
  const dir = path.join(outRoot, id);
  fs.rmSync(dir, { recursive: true, force: true });
  fs.mkdirSync(dir, { recursive: true });
  const bytes = png ? images.map(i => imageBytes(json, buf, glbPath, i)) : await toKtx2(glbPath, images, project);
  const textures = bytes.map((b, k) => {
    const f = `lm_${k}.${png ? (json.images[images[k]].mimeType === 'image/jpeg' ? 'jpg' : 'png') : 'ktx2'}`;
    fs.writeFileSync(path.join(dir, f), b);
    return `${id}/${f}`;
  });
  // a scenario's sky and sun (the viewer swaps its background and unbaked sun with the base): copied as they are
  for (const f of LIGHT_FILES) {
    const src = path.join(path.dirname(glbPath), f);
    if (fs.existsSync(src)) fs.copyFileSync(src, path.join(dir, f));
  }
  const out = { id, textures, nodes };
  fs.writeFileSync(path.join(outRoot, `${id}.json`), JSON.stringify(out) + '\n');
  return out;
}

// scene_c/layers.json: the groups (light_layers.py) + the layers actually extracted
export function finishIndex(project) {
  const three = path.join(project, 'WebShip', 'three');
  const groups = JSON.parse(fs.readFileSync(path.join(three, 'layers', 'layers.json'), 'utf8'));
  const root = path.join(three, 'scene_c', 'layers');
  const have = id => fs.existsSync(path.join(root, `${id}.json`));
  const scen = groups.scenarios || [];
  const missing = [...(groups.layers || []), ...scen.map(s => s.layer_id)].filter(id => !have(id));
  if (!have('base')) throw new Error('no base layer extracted (scene_c/layers/base.json)');
  const file = (id, f) => fs.existsSync(path.join(root, id, f)) ? `layers/${id}/${f}` : null;
  const index = { ...groups, base: 'layers/base.json',
    groups: groups.groups.map(g => ({ ...g, layer: have(g.id) ? `layers/${g.id}.json` : null })),
    merged: (groups.merged || []).filter(m => have(m.id)).map(m => ({ ...m, layer: `layers/${m.id}.json` })),
    scenarios: scen.filter(s => have(s.layer_id)).map(s => ({ id: s.id, label: s.label, layer: `layers/${s.layer_id}.json`,
      lights: file(s.layer_id, 'lights.json'), sky: file(s.layer_id, 'sky.hdr'), exposure: s.exposure ?? null })),
    base_exposure: groups.base_exposure ?? null };
  delete index.layers;
  fs.writeFileSync(path.join(three, 'scene_c', 'layers.json'), JSON.stringify(index, null, 2) + '\n');
  return { index, missing };
}

async function main(argv) {
  const [project, id] = argv;
  if (!project || !id) { console.error('usage: node extract_layer.mjs <Project> <id> [--png] | <Project> --finish'); return 2; }
  try {
    if (id === '--finish') {
      const { index, missing } = finishIndex(project);
      const n = index.groups.filter(g => g.layer).length;
      console.log(`WEBSHIP_LAYERS_INDEX PASS ${n} of ${index.groups.length} groups, ${index.merged.length} merged layers, ` +
        `${index.scenarios.length} lighting scenarios` +
        (missing.length ? `; not baked: ${missing.join(', ')}` : '') + `: ${path.join(project, 'WebShip', 'three', 'scene_c', 'layers.json')}`);
      return 0;
    }
    const three = path.join(project, 'WebShip', 'three');
    const out = await extractLayer({ glbPath: path.join(three, 'layers', id, 'scene.glb'), outRoot: path.join(three, 'scene_c', 'layers'),
                                     id, png: argv.includes('--png'), project });
    const nodes = Object.values(out.nodes), lit = nodes.filter(e => e.peak > 1e-4).length;
    console.log(`WEBSHIP_LAYER_EXTRACT PASS ${id}: ${out.textures.length} lightmaps, ${nodes.length} nodes (${lit} lit by this layer)`);
    return 0;
  } catch (e) {
    console.log(id === '--finish' ? `WEBSHIP_LAYERS_INDEX FAIL ${e.message}` : `WEBSHIP_LAYER_EXTRACT FAIL ${id}: ${e.message}`);
    return 1;
  }
}

if (process.argv[1] && pathToFileURL(path.resolve(process.argv[1])).href === import.meta.url) process.exitCode = await main(process.argv.slice(2));
