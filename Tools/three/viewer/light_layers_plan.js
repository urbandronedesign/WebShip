// Lighting layers (light_layers.js), the pure part: no three.js import, so node tests load it as is.
//   parseLightsParam  ?lights=Kitchen:0,Hall:0.5,all:1 -> a weight per group
//   planSlots         which layer textures a material binds: K slots (4 Quest, 8 desktop); more groups than K -> the
//                     groups from the K-th on share the last slot through a merged bake (_merged_K, baked together)
//   nodeSlots         per node, only the layers that light it (peak > 0), the brightest first, within the sampler room
//   materialSamplers  texture units a lightmapped material already uses (three caps a material at the GPU's
//                     MAX_TEXTURE_IMAGE_UNITS, 16 on most GPUs and on the Quest)
//   scenario*         lighting scenarios (Phase 2, D2): which base the layers are summed with (the list, ?scene=, the
//                     paths, the lights a scenario brings, the base slot of the instance rows)
import { DIRECTIONALITY_OFF, coef1 } from './lightmap_decode.js';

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

// groups: [{ name, id }]. Returns an array of weights (default 1 = every group on; `start`, when given, is the
// starting array instead, e.g. bakeWeights for ?lights=baked). Entries without ":" are ignored: a bare ?lights=0 keeps
// its older meaning (no live lights, main.js), and "baked" is read by the caller.
export function parseLightsParam(str, groups, def = 1, start = null) {
  const w = start ? groups.map((g, i) => start[i]) : groups.map(() => def);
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

// ---- lighting scenarios (Phase 2, D2; light_layers.js setScenario) --------------------------------------------------
// A scenario is another BASE (the same map copy, the base state, lit by another lighting preset: light_layers.py
// scenario_state), so swapping it replaces exactly the base slot: per node the base lightmap's texture and its scale /
// add / scale-bias (+ coefficient 1), for instanced copies the first 3 texels of each row; the lamp layers' slots and
// weights stay. index.scenarios = [{ id, label, layer, lights, sky }] (extract_layer.mjs --finish, paths relative to
// scene_c); the real bake is index.base with the scene's own lights.json.

// the Scenes page: the real bake first (id null), then the scenarios that were extracted
export function scenarioList(index) {
  const real = { id: null, label: (index && index.base_label) || 'Day', layer: index && index.base, lights: null, sky: null,
                 exposure: index && index.base_exposure != null ? index.base_exposure : null };
  return [real, ...((index && index.scenarios) || []).filter(s => s && s.id && s.layer)];
}

// ?scene=<id | label | base>: { id } (null = the real bake) or { id: null, unknown: the text } when nothing matches.
// Ids first (golden_hour), then labels ("Golden hour"; spaces, "-" and "_" alike, any case); "base" and the real bake's
// label name the real bake.
export function parseSceneParam(str, index) {
  const norm = v => String(v || '').trim().toLowerCase().replace(/[\s_-]+/g, '_');
  const q = norm(str);
  if (!q) return { id: null };
  const list = scenarioList(index);
  const hit = list.find(s => s.id && norm(s.id) === q) || list.find(s => norm(s.label) === q);
  if (hit) return { id: hit.id };
  if (q === 'base') return { id: null };
  return { id: null, unknown: String(str) };
}

// absolute urls of a scenario's files (url = the scene_c folder, ending with "/"): its layer json, its lights.json (null:
// the scene's own) and the folder its lights.json names the sky in (lights.json "sky.hdri" is relative to it)
export function scenarioUrls(url, s) {
  const lights = s && s.lights ? url + s.lights : null;
  return { layer: s && s.layer ? url + s.layer : null, lights, root: lights ? lights.replace(/[^/]*$/, '') : null };
}

// The lights.json the viewer uses under a scenario: the scene's own (the lamps, as lights.js and the lamp switches
// attached them) with the scenario's directional lights (its sun: another direction, colour, intensity; hdri.py aims
// every directional light at the HDRI's sun) and its sky. A light switched off in that bake (affects_world false: a
// night preset keeps the sun's intensity and turns it off) gets intensity 0. No sky in the scenario: sky null.
export function scenarioLights(main, scen) {
  const lights = ((main && main.lights) || []).filter(l => l.type !== 'directional')
    .concat(((scen && scen.lights) || []).filter(l => l.type === 'directional'));
  return lightsOn({ ...(main || {}), lights, sky: (scen && scen.sky) || null });
}

// lights.json with a directional light switched off in its bake (affects_world false: the sun a night preset turns off,
// keeping its intensity) at intensity 0, so neither the unlit sun nor a live sun adds it. Lamps keep their authored
// intensity even when off (a fast bake's lamps_off): the Lights switches multiply it (light_layers.js attachLights).
// A missing key (exports before the field) = on: the lights as they were.
export function lightsOn(data) {
  if (!data || !Array.isArray(data.lights)) return data;
  return { ...data, lights: data.lights.map(l => (l && l.type === 'directional' && l.affects_world === false
    ? { ...l, intensity: 0 } : l)) };
}

// a Static directional light that is on (lightmap.js setUnlitSun's sun): main.js sets up the unlit meshes' sun at load
// when any scenario has one and the real bake has none (their materials fix it when they compile)
export function hasStaticSun(lights) {
  return (lights || []).some(l => l && l.type === 'directional' && String(l.mobility || '').toLowerCase().includes('static') &&
    l.intensity > 0 && l.affects_world !== false);
}

// After a switch the probes are captured again: the meshes without a lightmap still wear the previous scenario's probe
// light (per-mesh SH), so it is cleared first, else the new probes would see day-lit plants at night. Then the
// capture, the probes' SH and every mesh's irradiance from them.
export async function refreshProbes({ clearIrradiance, recapture, probeSH, reevaluate }) {
  clearIrradiance();
  await recapture();
  await probeSH();
  reevaluate();
}

// The load-time ?scene=<id> (main.js): the load is the real bake's - its probes wait (deferProbes) and the exposure is
// measured on it like every load - then finish() makes the one switch to the scenario: the switch captures the probes
// (once: for the scenario) and scales the exposure by 2^(EV scenario - EV real). id null: nothing waits, no switch.
export function scenarioStart(id) {
  return { id, deferProbes: id != null, async finish({ switchTo }) { if (id != null) await switchTo(id); } };
}

// the exposure factor of a switch: UE's manual exposure bias of each bake's preset (EV, hdri_exposure), so the viewer's
// exposure x 2^(to - from): a night stays as dark (or as bright) as UE showed it. Unknown on either side: 1.
export function exposureFactor(fromEV, toEV) {
  return Number.isFinite(fromEV) && Number.isFinite(toEV) ? 2 ** (toEV - fromEV) : 1;
}

// Quest: at most `max` scenarios' lightmaps resident. lru = scenario ids, most recent first (the real bake, null, is
// never counted: the scene needs it). Entering `id` puts it first; returns { lru, evict: the ids to drop, oldest first,
// never `id` }. max Infinity (desktop): nothing is evicted.
export function lruTouch(lru, id, max) {
  const next = id === null ? [...lru] : [id, ...lru.filter(x => x !== id)];
  const evict = next.length > max ? next.slice(max).filter(x => x !== id).reverse() : [];
  return { lru: next.filter(x => !evict.includes(x)), evict };
}

// a node's base values from a layer entry (extract_layer.mjs: s, a, sb, s1?, a1?): the 4-vectors the shaders read.
// Coefficient 1 is always given (dir): a material compiled with the directional term keeps it, so an entry without it
// gets UE's constant Directionality (scale 0, add.w = 0.6), which decodes as the non-directional lightmap.
export function baseValues(e) {
  const b = e || BLACK;
  const dir = b.s1 && b.a1 ? coef1({ lightmapScale1: b.s1, lightmapAdd1: b.a1 })
    : { scale: [0, 0, 0, 0], add: [0, 0, 0, DIRECTIONALITY_OFF] };
  return { sb: b.sb, s: b.s, a: b.a, s1: dir.scale, a1: dir.add };
}

// An instanced mesh's rows (instanceRows' layout) with the base slot - texels 0..2 of each row - rewritten from another
// base's entries; the layer slots are not touched. Returns the texture index of the new base (its copies in one atlas),
// or -1 and nothing written when they are spread over several atlases (the mesh keeps its current base then).
export function replaceBaseRows(data, width, keys, nodes) {
  const ts = new Set(keys.map(k => nodes[k]).filter(Boolean).map(e => e.t));
  if (ts.size !== 1) return -1;
  keys.forEach((k, j) => {
    const e = nodes[k] || BLACK;
    [e.sb, e.s, e.a].forEach((v, c) => data.set(v, ((j * width) + c) * 4));
  });
  return [...ts][0];
}

// Which groups the real bake (the scene's own lightmaps) has on: per group 1 when every lamp of the group found in
// lights.json was on in the bake, 0 when every one was off ("affects_world": false), null when unknown (no lamp found,
// or some on and some off). light_layers.js loads the layers lazily only when the start weights equal these: the
// scene's own lightmaps are then the start state already. Serre_GRP01 baked every lamp off while the switches start
// at 1 (on), so its layers must load at start to show the lamps the viewer starts with.
export function bakeWeights(groups, lights) {
  const byName = new Map((lights || []).filter(l => l && (l.name || l.label)).map(l => [l.name || l.label, l]));
  return (groups || []).map(g => {
    const found = (g.lamps || []).map(n => byName.get(n)).filter(Boolean);
    if (!found.length) return null;
    const on = found.filter(l => l.affects_world !== false).length;
    return on === found.length ? 1 : on === 0 ? 0 : null;
  });
}
// ?lights= asks for the bake's own state ("baked" among its parts: ?lights=baked, ?lights=baked,IES:1)
export const wantsBaked = str => String(str || '').split(',').some(p => p.trim().toLowerCase() === 'baked');
