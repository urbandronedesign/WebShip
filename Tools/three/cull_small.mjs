// Distance culling of small props, decided at compress time (compress.mjs, after the merge pass): a static mesh node
// whose world bounds are small gets extras.wsCullDistance (metres); viewer/lod.js wraps it in a THREE.LOD whose second
// level is empty, so the object is not drawn (nor frustum-tested) past that distance from the camera.
// Why only a cull and no LOD levels: the glTF exporter writes ONE LOD per mesh (webship/web_trim.py picks it: the first
// LOD under max_tris, impostor cards, or LOD0); there is no lower LOD in the file to switch to. When the exporter
// carries several LODs per mesh, this is where extras.wsLod would be written; until then a small object is either
// drawn or gone.
// Size classes scale the distance, because what makes a prop vanish unnoticed is its angular size: a 5 cm object at 12 m
// is a speck, a 30 cm one is still a clear shape. tiny (< a third of cull_small_m) x0.5, small (< two thirds) x0.75,
// medium (the rest, still under cull_small_m) x1.
// Never culled: nodes that other code looks up or moves (grabbables and their descendants, variant targets, light-layer
// keyed nodes, mirror-like surfaces), merged meshes (extras.wsSources: a 8 m cell is no small object), instanced, skinned,
// animated nodes, nodes with children (the LOD would take the children along), and everything at or over cull_small_m, which
// is where the big lightmap-less meshes (walls, ground) are. The Static sun's shadow is frozen once before the LODs
// go live (viewer/main.js), so a culled caster does not lose its shadow.
// Pure on a glTF-Transform Document (tests/cull_small.test.mjs).
import { wildcard, sanitize, isMirrorLike, mul3, isLibraryNode } from './merge_static.mjs';

export const CULL_DEFAULTS = { smallM: 0.35, distanceM: 12 };
export const SIZE_CLASSES = [
  { name: 'tiny', below: 1 / 3, scale: 0.5 },
  { name: 'small', below: 2 / 3, scale: 0.75 },
  { name: 'medium', below: 1, scale: 1 },
];

// -> { name, distance } for an object whose largest world side is `size`, or null when it is not small
export function sizeClassOf(size, { smallM = CULL_DEFAULTS.smallM, distanceM = CULL_DEFAULTS.distanceM } = {}) {
  if (!(smallM > 0) || !(distanceM > 0) || !(size >= 0) || size >= smallM) return null;
  const c = SIZE_CLASSES.find(k => size < smallM * k.below) || SIZE_CLASSES[SIZE_CLASSES.length - 1];
  return { name: c.name, distance: +(distanceM * c.scale).toFixed(2) };
}

// layeredKeys / variantsNames: as planMerge (merge_static.mjs)
// -> { smallM, distanceM, culled: n, byClass: {tiny, small, medium}, skipped: {reason: n}, nodes: [{node, size, class, distance}] }
// (nodes: the assigned ones; extras are set on them)
export function applyCull(doc, { smallM = CULL_DEFAULTS.smallM, distanceM = CULL_DEFAULTS.distanceM, variantsNames = null, layeredKeys = null } = {}) {
  const root = doc.getRoot();
  const skipped = {}, skip = r => { skipped[r] = (skipped[r] || 0) + 1; };
  const byClass = Object.fromEntries(SIZE_CLASSES.map(c => [c.name, 0])), nodes = [];
  const rec = () => ({ smallM, distanceM, culled: nodes.length, byClass, skipped, nodes });
  if (!(smallM > 0) || !(distanceM > 0)) return rec();
  const grabRe = ((variantsNames && variantsNames.nodes) || []).map(wildcard);
  const grabbed = n => { const s = sanitize(n.getName()); return grabRe.some(r => r.test(s) || r.test(s.replace(/\d+$/, ''))); };
  const variantMats = (variantsNames && variantsNames.materials) || [];
  const variantTarget = m => !!m && variantMats.some(t => m.getName() === t || m.getName().startsWith(t + '_'));
  const animated = new Set();
  for (const a of root.listAnimations()) for (const ch of a.listChannels()) if (ch.getTargetNode()) animated.add(ch.getTargetNode());
  const ancestry = n => { const out = []; for (let p = n; p; p = p.getParentNode()) out.push(p); return out; };

  for (const node of root.listNodes()) {
    const mesh = node.getMesh();
    if (!mesh) continue;
    if (isLibraryNode(node)) { skip('material library'); continue; }   // removed by the viewer at load (material_library.js)
    if ((mesh.getExtras() || {}).wsSources) { skip('merged'); continue; }
    if (node.getSkin()) { skip('skinned'); continue; }
    if (node.getExtension('EXT_mesh_gpu_instancing')) { skip('instanced'); continue; }
    if (node.listChildren().length) { skip('has children'); continue; }
    const up = ancestry(node);
    if (up.some(n => animated.has(n))) { skip('animated'); continue; }
    if (up.some(grabbed)) { skip('grabbable'); continue; }
    const key = node.getExtension('EPIC_lightmap_textures') && (node.getExtras() || {}).wsKey;
    if (key && layeredKeys && (layeredKeys === true || layeredKeys.has(key))) { skip('light layers'); continue; }
    const prims = mesh.listPrimitives();
    if (prims.some(p => variantTarget(p.getMaterial()))) { skip('variant target'); continue; }
    if (prims.some(p => isMirrorLike(p.getMaterial()))) { skip('mirror-like material'); continue; }
    const m = node.getWorldMatrix();
    const lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
    for (const prim of prims) {
      const pos = prim.getAttribute('POSITION'); if (!pos) continue;
      const mn = pos.getMin([]), mx = pos.getMax([]);
      for (let c = 0; c < 8; c++) {
        const w = mul3(m, c & 1 ? mx[0] : mn[0], c & 2 ? mx[1] : mn[1], c & 4 ? mx[2] : mn[2], 1);
        for (let k = 0; k < 3; k++) { lo[k] = Math.min(lo[k], w[k]); hi[k] = Math.max(hi[k], w[k]); }
      }
    }
    if (!isFinite(lo[0])) continue;
    const size = Math.max(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]);
    const cls = sizeClassOf(size, { smallM, distanceM });
    if (!cls) { skip('not small'); continue; }
    node.setExtras({ ...node.getExtras(), wsCullDistance: cls.distance });
    byClass[cls.name]++;
    nodes.push({ node, size, class: cls.name, distance: cls.distance });
  }
  return rec();
}
