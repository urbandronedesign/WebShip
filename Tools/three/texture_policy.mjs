// Per-texture KTX2 encoding policy of compress.mjs, a pure function over a glTF-Transform Document so that
// tests/compress_policy.test.mjs can run it on a small in-memory scene. intake.json "web" keys (all optional):
//   uastc_near      true   colour textures of materials drawn inside the play zone: UASTC (RDO, zstd) instead of ETC1S
//   uastc_materials []     material name globs (* ?) forced to UASTC and to the near caps: hero materials (floors, counters)
//   etc1s_quality   255    ETC1S quality (1-255) of the far colour textures
//   uastc_rdo       2      UASTC RDO lambda of colour textures
//   normal_cap_near = normal_cap  largest side of the normal maps of near materials: no automatic upsizing, the key opts in
//   normal_cap      1024   largest side of the other normal maps (compress.mjs --normal-cap wins)
//   near_colour_mb  120    budget of the near UASTC colour set (pixels x 1 byte, 8 bpp); the rest falls back to ETC1S,
//                          most near meshes first (a merged mesh counts its sources), then most pixels (uastc_materials
//                          are kept and count first)
//   mip_filter      lanczos4  ktx "--mipmap-filter" (lanczos = lanczos4)
//   alpha_uastc     true   colour maps that carry a cut-out (PNG base colour of an alphaMode MASK material: foliage cards)
//                          are UASTC near or far, outside near_colour_mb (counted apart: alphaUastcMB). ETC1S codes alpha
//                          as a second low-quality slice: leaf edges block and crawl under the alpha test.
// A texture shared by a near and a far material is near. A lightmap is never near or far (UASTC, full size, no RDO).
import { listTextureSlots } from '@gltf-transform/functions';

export const POLICY_DEFAULTS = {
  uastc_near: true, uastc_materials: [], etc1s_quality: 255, uastc_rdo: 2,
  normal_cap: 1024, near_colour_mb: 120, mip_filter: 'lanczos4', alpha_uastc: true,
};
// class id -> label, in the order of the report
export const CLASSES = {
  lightmap: 'lightmaps UASTC', normal_near: 'normals near', normal_far: 'normals far',
  colour_pinned: 'colour pinned UASTC', colour_near: 'colour near', colour_far: 'colour far',
};
const MIP_FILTERS = new Set(['box', 'tent', 'bell', 'b-spline', 'mitchell', 'lanczos3', 'lanczos4', 'lanczos6', 'lanczos12',
  'blackman', 'kaiser', 'gaussian', 'catmullrom', 'quadratic_interp', 'quadratic_approx', 'quadratic_mix']);

export function mipFilter(name) {
  const f = String(name || POLICY_DEFAULTS.mip_filter).toLowerCase();
  const g = f === 'lanczos' ? 'lanczos4' : f;
  if (!MIP_FILTERS.has(g)) throw new Error(`"web" mip_filter ${name}: expected one of ${[...MIP_FILTERS].join(', ')}`);
  return g;
}

const globRe = g => new RegExp('^' + String(g).replace(/[.+^${}()|[\]\\]/g, '\\$&').replace(/\*/g, '.*').replace(/\?/g, '.') + '$', 'i');

// the play zone as a glTF-frame box in x / z: intake "zones".play is UE centimetres [X, Y]; glTF = (X, Z, Y) / 100,
// so UE X -> glTF x and UE Y -> glTF z (height is not bounded)
// "near" is the play zone shrunk by zones.play_margin_m (prep's culling comfort, not where a visitor stands); no margin
// recorded: the box as is. A box smaller than twice the margin collapses to its centre line.
export function playBox(zones) {
  const p = zones && zones.play;
  if (!p || !p.min || !p.max) return null;
  const m = Number(zones.play_margin_m) || 0;
  const lo = (a, b) => (a + m >= b - m ? (a + b) / 2 : a + m), hi = (a, b) => (a + m >= b - m ? (a + b) / 2 : b - m);
  return { minX: lo(p.min[0] / 100, p.max[0] / 100), maxX: hi(p.min[0] / 100, p.max[0] / 100),
           minZ: lo(p.min[1] / 100, p.max[1] / 100), maxZ: hi(p.min[1] / 100, p.max[1] / 100) };
}

const mulPoint = (m, x, y, z) => [m[0] * x + m[4] * y + m[8] * z + m[12], m[1] * x + m[5] * y + m[9] * z + m[13],
                                  m[2] * x + m[6] * y + m[10] * z + m[14]];
const maxScale = m => Math.max(Math.hypot(m[0], m[1], m[2]), Math.hypot(m[4], m[5], m[6]), Math.hypot(m[8], m[9], m[10]));
function meshBounds(mesh, cache) {            // local box of a mesh from its POSITION accessors
  if (cache.has(mesh)) return cache.get(mesh);
  const lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
  for (const prim of mesh.listPrimitives()) {
    const a = prim.getAttribute('POSITION');
    if (!a) continue;
    const mn = a.getMin([0, 0, 0]), mx = a.getMax([0, 0, 0]);
    for (let i = 0; i < 3; i++) { lo[i] = Math.min(lo[i], mn[i]); hi[i] = Math.max(hi[i], mx[i]); }
  }
  const b = lo[0] <= hi[0] ? { lo, hi } : null;
  cache.set(mesh, b);
  return b;
}

// does the node draw anything inside the box (x / z only)? An EXT_mesh_gpu_instancing node: any instance, as a circle
// around its translation (half the mesh diagonal, times its scale) so that its rotation does not matter.
function nodeNear(node, box, cache) {
  const mesh = node.getMesh(), b = mesh && meshBounds(mesh, cache);
  if (!b) return false;
  const m = node.getWorldMatrix();
  const inst = node.getExtension('EXT_mesh_gpu_instancing');
  const T = inst && inst.getAttribute('TRANSLATION');
  if (T) {
    const S = inst.getAttribute('SCALE'), half = Math.hypot(b.hi[0] - b.lo[0], b.hi[1] - b.lo[1], b.hi[2] - b.lo[2]) / 2;
    const ws = maxScale(m), v = [0, 0, 0];
    for (let i = 0; i < T.getCount(); i++) {
      T.getElement(i, v);
      const p = mulPoint(m, v[0], v[1], v[2]);
      let s = 1;
      if (S) { S.getElement(i, v); s = Math.max(Math.abs(v[0]), Math.abs(v[1]), Math.abs(v[2])); }
      const r = half * s * ws;
      if (p[0] + r >= box.minX && p[0] - r <= box.maxX && p[2] + r >= box.minZ && p[2] - r <= box.maxZ) return true;
    }
    return false;
  }
  let lx = Infinity, hx = -Infinity, lz = Infinity, hz = -Infinity;
  for (const x of [b.lo[0], b.hi[0]]) for (const y of [b.lo[1], b.hi[1]]) for (const z of [b.lo[2], b.hi[2]]) {
    const p = mulPoint(m, x, y, z);
    lx = Math.min(lx, p[0]); hx = Math.max(hx, p[0]); lz = Math.min(lz, p[2]); hz = Math.max(hz, p[2]);
  }
  return hx >= box.minX && lx <= box.maxX && hz >= box.minZ && lz <= box.maxZ;
}

// the materials that read a texture: its parents, up through extension properties (transmission, clearcoat...)
function materialsOf(texture) {
  const out = new Set(), seen = new Set(), todo = [texture];
  while (todo.length) {
    const p = todo.pop();
    for (const q of p.listParents()) {
      if (seen.has(q)) continue;
      seen.add(q);
      const t = q.propertyType;
      if (t === 'Material') out.add(q);
      else if (t !== 'Root' && t !== 'Node') todo.push(q);    // TextureInfo / extension properties; a Node holds a lightmap
    }
  }
  return out;
}

// -> Map<Texture, { cls, mode: 'uastc' | 'etc1s', cap: number | null, rdo: boolean, reason }>
// zonesBox: intake "zones" (or its playBox()); webCfg: intake "web" merged over POLICY_DEFAULTS by the caller or here.
// opts.colorFar: 'etc1s' | 'uastc' (compress.mjs --color). opts.budgetAll: the far UASTC colour maps count in near_colour_mb.
export function classifyTextures(doc, zonesBox, webCfg = {}, opts = {}) {
  const cfg = { ...POLICY_DEFAULTS, ...webCfg };
  const box = zonesBox && zonesBox.play ? playBox(zonesBox) : zonesBox || null;
  const root = doc.getRoot(), cache = new Map();
  const pins = (cfg.uastc_materials || []).map(globRe);
  const nearMat = new Map();            // material -> number of near nodes drawing it
  if (box) for (const node of root.listNodes()) {
    if (!node.getMesh() || !nodeNear(node, box, cache)) continue;
    // a merged mesh (merge_static.mjs) counts as the nodes it replaced (extras.wsSources), so merging doesn't demote
    // its textures in the near_colour_mb ranking
    const weight = Number((node.getMesh().getExtras() || {}).wsSources) || 1;
    for (const prim of node.getMesh().listPrimitives()) if (prim.getMaterial()) nearMat.set(prim.getMaterial(), (nearMat.get(prim.getMaterial()) || 0) + weight);
  }
  const lm = new Set(root.listNodes().map(n => n.getExtension('EPIC_lightmap_textures')).filter(Boolean)
    .map(l => l.getTexture()).filter(Boolean));
  const out = new Map();
  const texCap = Number(opts.cap) || Infinity;
  const estBytes = t => {                    // UASTC is 8 bpp: one byte per pixel after the resize to the cap
    const sz = t.getSize();
    if (!sz) return 0;
    const k = Math.min(1, texCap / Math.max(sz[0], sz[1]));
    return Math.ceil(sz[0] * k / 4) * 4 * Math.ceil(sz[1] * k / 4) * 4;
  };
  // a colour map with a cut-out: the exporter writes a base colour PNG only when its baked alpha is not constant, and
  // MASK means the alpha is tested (a BLEND material's alpha is a smooth ramp, ETC1S copes)
  const cutout = (t, mats) => t.getMimeType() === 'image/png' && mats.some(m => m.getAlphaMode() === 'MASK' && m.getBaseColorTexture() === t);
  for (const t of root.listTextures()) {
    if (lm.has(t)) { out.set(t, { cls: 'lightmap', mode: 'uastc', cap: null, rdo: false, reason: 'lightmap' }); continue; }
    const mats = [...materialsOf(t)];
    const users = mats.reduce((n, m) => n + (nearMat.get(m) || 0), 0);
    const pinned = mats.some(m => pins.some(r => r.test(m.getName())));
    const near = pinned || mats.some(m => nearMat.has(m));
    const slots = listTextureSlots(t);
    if (slots.length && slots.every(s => s === 'normalTexture')) {
      out.set(t, { cls: near ? 'normal_near' : 'normal_far', mode: 'uastc', cap: near && cfg.normal_cap_near != null ? Number(cfg.normal_cap_near) : cfg.normal_cap,
        rdo: true, reason: pinned ? 'pinned' : near ? 'near' : 'far' });
    } else if (cfg.alpha_uastc && cutout(t, mats)) out.set(t, { cls: near ? 'colour_near' : 'colour_far', mode: 'uastc', cap: null,
      rdo: true, reason: 'alpha cut-out', alpha: true, users, bytes: estBytes(t) });
    else if (pinned) out.set(t, { cls: 'colour_pinned', mode: 'uastc', cap: null, rdo: true, reason: 'pinned', users, bytes: estBytes(t) });
    else if (near && cfg.uastc_near) out.set(t, { cls: 'colour_near', mode: 'uastc', cap: null, rdo: true, reason: 'near', users, bytes: estBytes(t) });
    else out.set(t, { cls: near ? 'colour_near' : 'colour_far', mode: opts.colorFar === 'uastc' ? 'uastc' : 'etc1s',
      cap: null, rdo: true, reason: near ? 'near (uastc_near off)' : 'far', users, bytes: estBytes(t) });
  }
  // budget of the near UASTC colour set: pinned first, then the textures most near meshes draw, then the biggest
  const budget = Number(cfg.near_colour_mb) * 1e6;
  let used = 0;
  // opts.budgetAll (the desktop tier, compress.mjs tiers): the far colour maps that are UASTC count in the budget too; they rank
  // last (no near mesh draws them), so the near ones keep their UASTC first
  const near = [...out].filter(([, p]) => !p.alpha).filter(([, p]) => p.cls === 'colour_pinned' || (p.cls === 'colour_near' && p.mode === 'uastc') ||
      (opts.budgetAll && p.cls === 'colour_far' && p.mode === 'uastc'))
    .sort((a, b) => (b[1].cls === 'colour_pinned') - (a[1].cls === 'colour_pinned') || b[1].users - a[1].users || b[1].bytes - a[1].bytes);
  out.demoted = [];
  for (const [t, p] of near) {
    if (p.cls === 'colour_pinned' || used + p.bytes <= budget || !(budget >= 0)) { used += p.bytes; continue; }
    p.mode = 'etc1s'; p.reason = 'demoted: near_colour_mb budget';
    out.demoted.push(t);
  }
  out.nearUastcMB = used / 1e6;
  out.alphaUastcMB = [...out].filter(([, p]) => p.alpha).reduce((n, [, p]) => n + p.bytes, 0) / 1e6;
  out.alphaCount = [...out].filter(([, p]) => p.alpha).length;
  return out;
}

// ---- KTX2 header: what a compressed texture actually is
const KTX2_SCHEME = ['none', 'BasisLZ', 'zstd', 'zlib'];
const KTX2_MODEL = { 163: 'ETC1S', 166: 'UASTC' };
export function ktx2Info(img) {
  const dv = new DataView(img.buffer, img.byteOffset, img.byteLength);
  const dfd = dv.getUint32(48, true);                         // dfdByteOffset; the colour model byte sits 12 bytes in
  const scheme = dv.getUint32(44, true);
  return { width: dv.getUint32(20, true), height: dv.getUint32(24, true), levels: Math.max(1, dv.getUint32(40, true)),
    scheme: KTX2_SCHEME[scheme] || String(scheme), codec: KTX2_MODEL[dv.getUint8(dfd + 12)] || `model ${dv.getUint8(dfd + 12)}` };
}
