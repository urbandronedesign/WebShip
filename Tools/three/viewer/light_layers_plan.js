// Lighting layers (light_layers.js), the pure part: no three.js import, so node tests load it as is.
//   parseLightsParam  ?lights=Kitchen:0,Hall:0.5,all:1 -> a weight per group
//   planSlots         which layer textures a material binds: K slots (4 Quest, 8 desktop); more groups than K -> the
//                     groups from the K-th on share the last slot through a merged bake (_merged_K, baked together)
//   nodeSlots         per node, only the layers that light it (peak > 0), the brightest first, within the sampler room
//   materialSamplers  texture units a lightmapped material already uses (three caps a material at the GPU's
//                     MAX_TEXTURE_IMAGE_UNITS, 16 on most GPUs and on the Quest)

export const K_QUEST = 4, K_DESKTOP = 8;
export const PEAK_MIN = 1e-4;            // extract_layer.mjs peak: below this a layer is black on the node
// sampler room for the layers: maxTextures from renderer.capabilities; reserve = shadow maps of live lights (main.js)
export const LAYER_OPTS = { maxTextures: 16, reserve: 0 };

// "50%" / "0.5" / "1" -> 0..1; anything else -> null
export function parseWeight(v) {
  const s = String(v).trim();
  const n = s.endsWith('%') ? Number(s.slice(0, -1)) / 100 : Number(s);
  return s !== '' && Number.isFinite(n) ? Math.min(Math.max(n, 0), 1) : null;
}

// groups: [{ name, id }]. Returns an array of weights (default 1 = every group on, as the real map was baked).
// Entries without ":" are ignored: a bare ?lights=0 keeps its older meaning (no live lights, main.js).
export function parseLightsParam(str, groups, def = 1) {
  const w = groups.map(() => def);
  for (const part of String(str || '').split(',')) {
    const i = part.lastIndexOf(':');
    if (i <= 0) continue;
    const name = part.slice(0, i).trim().toLowerCase(), v = parseWeight(part.slice(i + 1));
    if (v === null) continue;
    if (name === 'all') { w.fill(v); continue; }
    const g = groups.findIndex(x => x.name.toLowerCase() === name || (x.id || '').toLowerCase() === name);
    if (g >= 0) w[g] = v;
  }
  return w;
}

// index = scene_c/layers.json: { groups: [{ name, id, layer }], merged: [{ id, k, groups: [names], layer }] }.
// Returns { slots: [{ layer, groups: [group index], name }], dropped: [group index], warning }.
export function planSlots(index, K) {
  const groups = (index.groups || []).map((g, gi) => ({ ...g, gi })).filter(g => g.layer);
  if (groups.length <= K) return { slots: groups.map(g => ({ layer: g.layer, groups: [g.gi], name: g.name })), dropped: [], warning: null };
  // the merged bake for this K, else one made for a smaller K (exact too, fewer own slots)
  const byName = new Map(index.groups.map((g, gi) => [g.name, gi]));
  const merged = (index.merged || []).filter(m => m.layer && m.k <= K).sort((a, b) => b.k - a.k)[0];
  if (merged) {
    const members = merged.groups.map(n => byName.get(n)).filter(gi => gi !== undefined);
    const own = groups.filter(g => !members.includes(g.gi)).slice(0, merged.k - 1);
    const slots = own.map(g => ({ layer: g.layer, groups: [g.gi], name: g.name }));
    slots.push({ layer: merged.layer, groups: members, name: `Other lights (${members.length})` });
    const dropped = groups.filter(g => !members.includes(g.gi) && !own.includes(g)).map(g => g.gi);
    return { slots, dropped, warning: `${groups.length} light groups for ${K} layer slots: ${members.length} groups switch together ` +
      `(${merged.id})` + (dropped.length ? `; ${dropped.length} more not switchable` : '') };
  }
  return { slots: groups.slice(0, K).map(g => ({ layer: g.layer, groups: [g.gi], name: g.name })),
           dropped: groups.slice(K).map(g => g.gi),
           warning: `${groups.length} light groups for ${K} layer slots and no merged bake: ${groups.length - K} groups stay as baked in the base (off)` };
}

// a slot's weight: the mean of its groups' (they are switched together, so all equal in practice)
export function slotWeight(slot, weights) {
  return slot.groups.reduce((s, gi) => s + weights[gi], 0) / Math.max(slot.groups.length, 1);
}

// peaks[s] = the node's peak in slot s's layer (undefined: not in that layer). Returns { use: [slot indices, brightest
// first], dropped: count over the room }
export function nodeSlots(peaks, room) {
  const lit = peaks.map((p, s) => [p, s]).filter(([p]) => p > PEAK_MIN).sort((a, b) => b[0] - a[0]).map(([, s]) => s);
  const n = Math.max(0, Math.min(lit.length, room));
  return { use: lit.slice(0, n), dropped: lit.length - n };
}

// texture units of a three.js standard material (one sampler per non-null map slot: a shared texture still takes two)
const MAP_SLOTS = ['map', 'normalMap', 'roughnessMap', 'metalnessMap', 'aoMap', 'emissiveMap', 'alphaMap', 'bumpMap',
  'displacementMap', 'clearcoatMap', 'clearcoatNormalMap', 'clearcoatRoughnessMap', 'sheenColorMap', 'sheenRoughnessMap',
  'transmissionMap', 'thicknessMap', 'specularIntensityMap', 'specularColorMap', 'iridescenceMap',
  'iridescenceThicknessMap', 'anisotropyMap'];
// + three's transmissionSamplerMap (the scene behind) on a transmissive material
export function materialSamplers(m) { return MAP_SLOTS.filter(k => m && m[k]).length + (m && m.transmission > 0 ? 1 : 0); }
// layers a material can bind: the GPU's units minus its maps, the base lightmap, the probe cube, the per-instance data
// texture (instanced copies) and the reserve
export function layerRoom(m, { instanced = false, opts = LAYER_OPTS } = {}) {
  return Math.max(0, opts.maxTextures - materialSamplers(m) - 2 - (instanced ? 1 : 0) - opts.reserve);
}

// node keys as extract_layer.mjs / compress.mjs make them: name, "#k" for the k-th repeat
export function nodeKeys(names) {
  const seen = new Map();
  return names.map((n, i) => {
    const name = n || `node${i}`;
    const k = seen.get(name) || 0;
    seen.set(name, k + 1);
    return k ? `${name}#${k}` : name;
  });
}

// the data texture rows of an instanced mesh (light_layers.js): per instance, 3 texels per layer (sb, scale, add), the
// base first then the slots. entries[l] = layer l's node map; keys = the instances' keys. A copy missing from a layer
// gets a black entry. Returns { data: Float32Array, width, height, textures: [texture index per layer, or -1 when the
// copies sit in different atlases of that layer] }.
export const BLACK = { sb: [0, 0, 0, 0], s: [0, 0, 0, 0], a: [0, 0, 0, -16] };
export function instanceRows(keys, entries) {
  const width = 3 * entries.length, height = keys.length, data = new Float32Array(width * height * 4);
  const textures = entries.map(m => {
    const ts = new Set(keys.map(k => m[k]).filter(Boolean).map(e => e.t));
    return ts.size === 1 ? [...ts][0] : -1;
  });
  keys.forEach((k, j) => entries.forEach((m, l) => {
    const e = m[k] || BLACK;
    [e.sb, e.s, e.a].forEach((v, c) => data.set(v, ((j * width) + 3 * l + c) * 4));
  }));
  return { data, width, height, textures };
}

// texture units shadow maps take in a lit material, so the layers leave them room: the live lights (lights.json: the
// unbaked = not Static lights that cast shadows; lights.js adds them) + the baked sun's static shadow map (main.js
// addBakedSun: a Static directional light; bakedSun false = ?sunshadow=0)
export function shadowReserve(lightData, { bakedSun = true } = {}) {
  const lights = (lightData && lightData.lights) || [];
  const live = lights.filter(l => l.cast_shadows && l.type !== 'sky' &&
    !String(l.mobility || '').toLowerCase().startsWith('static') && ['directional', 'spot', 'point'].includes(l.type)).length;
  const sun = bakedSun && lights.some(l => l.type === 'directional' && String(l.mobility || '').toLowerCase().includes('static') &&
    l.intensity > 0) ? 1 : 0;
  return live + sun;
}
