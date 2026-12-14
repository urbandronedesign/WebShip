// Light switches at runtime through baked lighting layers (Phase 2, D7; webship/light_layers.py, tm-step.ps1 -Step
// bakelayers, Tools/three/extract_layer.mjs). Lighting is linear: the scene lit by sun + sky + lamp groups is the sum
// of separate bakes, so every lightmapped material shows
//     base + sum_i w_i * layer_i
// base = the bake with sun + sky and every lamp group off, layer_i = group i's lamps alone (no sun, black sky), w_i =
// its switch (0 / 1) or dimmer. Each layer is decoded on its own (lightmap.js / lightmap_node.js: its own LogL range,
// i.e. its own scale / add) and only then summed: the HQ encoding is not linear, the decoded light is.
// scene_c/layers.json absent = no feature (and nothing loaded). Its data, per layer: layers/<id>.json { textures,
// nodes: { key: { t, uv, s, a, sb, s1?, a1?, peak } } } + the atlases layers/<id>/lm_<k>.ktx2.
// Per node: the base replaces the scene's own lightmap (same UVs: the layers are bakes of the same map), then up to K
// layers (K = 4 on the Quest, 8 on the desktop; light_layers_plan.js planSlots), only those that light the node (peak),
// brightest first, within the texture units the material has left (layerRoom). More groups than K: the groups from the
// K-th on are one slot ("Other lights"), baked together (_merged_K), switched together.
// Instanced copies (compress.mjs EXT_mesh_gpu_instancing, one lightmap entry per copy): the per-copy entries of EVERY
// layer, the base included, go into one float data texture (row = the copy, 3 texels per layer: sb, scale, add) read
// in the fragment shader; the copies are found by their keys (extras.wsInstanceOf). Assumption: in each layer all the
// copies of one instanced mesh sit in ONE atlas (they do in the real bake: compress.mjs only instances copies that share
// their lightmap texture, and the layer bakes are the same map with the same lightmap sizes); a layer where they don't is
// left off that mesh (warned), and a mesh whose base breaks it keeps the real map's lightmap.
// Lamp shades: the emissive materials of each group (layers.json shade_materials) get emissiveIntensity * w; the live
// (unbaked) lights of lights.json whose label is a lamp of a group follow the switch (attachLights).
// Not following the switches: the reflection probes (captured once) and the probes' irradiance on meshes without a
// lightmap (probes.js); both see the lights as they were at load.
// Lighting scenarios (Phase 2, D2; layers.json "scenarios", light_layers.py scenario_state): another BASE, baked on the
// same copy with another lighting preset (golden hour, night: its sky, sun, exposure). setScenario(id) swaps the base
// slot only - per node the base texture and scale / add / scale-bias (lay.base, shared by every material made from the
// entry: nothing is re-made or recompiled), for instanced copies the first 3 texels of each row - so the lamp layers
// keep their slots and weights. Then main.js's environment hook (setEnvironment) swaps the sky and the unbaked sun from
// the scenario's lights.json and re-captures the probes. ?scene=<id> = initialScenario, then one setScenario at the end
// of the load (main.js: the real bake is loaded and measured first, its probes wait for that switch).
import * as THREE from 'three';
import { parseLightsParam, planSlots, slotWeight, nodeSlots, instanceRows, LAYER_OPTS, K_QUEST, K_DESKTOP,
  scenarioList, parseSceneParam, scenarioUrls, baseValues, replaceBaseRows, lruTouch, hasStaticSun, bakeWeights, wantsBaked } from './light_layers_plan.js';
import { LIGHTMAP_COLOR_SPACE } from './lightmap_decode.js';

// Does any scenario have a Static sun that is on? (main.js, before the materials compile: the unlit meshes' sun is
// fixed then.) url = the scene_c folder; no layers / unreadable: false.
export async function scenarioSuns(url) {
  const index = await fetch(url + 'layers.json').then(r => (r.ok ? r.json() : null)).catch(() => null);
  for (const s of scenarioList(index).filter(x => x.id)) {
    const u = scenarioUrls(url, s);
    const data = u.lights ? await fetch(u.lights).then(r => (r.ok ? r.json() : null)).catch(() => null) : null;
    if (data && hasStaticSun(data.lights)) return true;
  }
  return false;
}

// ?scene=<id | label>: the scenario to switch to at the end of the load (main.js, light_layers_plan.js scenarioStart).
// url = the scene_c folder. Returns null (the real bake, or no such scenario: warned) or { id, label }.
export async function initialScenario(url, param) {
  if (!param) return null;
  const res = await fetch(url + 'layers.json').catch(() => null);
  if (!res || !res.ok) { console.warn(`[webship] ?scene=${param}: no lighting layers (scene_c/layers.json)`); return null; }
  const index = await res.json();
  const p = parseSceneParam(param, index);
  if (p.unknown) console.warn(`[webship] ?scene=${p.unknown}: no such scenario (${scenarioList(index).map(s => s.id || s.label).join(', ')})`);
  if (!p.id) return null;
  const s = scenarioList(index).find(x => x.id === p.id);
  return { id: s.id, label: s.label };
}

// opts: { url: folder of scene_c (ends with /), gltf, entries (lightmap.js), make, ktx2 (KTX2Loader), quest, param
// (?lights=), maxTextures, maxTextureSize (the instance data texture's rows), reserve (texture units for shadow maps),
// probeFor (() => (mesh => probe | null): the materials made after the probe capture keep their probe), eager }.
// Returns null without layers.json, or when the scene's nodes carry no keys (compressed before the layers existed).
// Node keys come only from compress.mjs's extras (wsKey / wsInstanceOf): matching by name order would hand a
// repeated name (StaticMeshComponent0...) another node's entry.
// Loaded on the FIRST SWITCH when the start state is the bake's: the base and every layer are a full set of lightmap
// atlases (Serre_GRP01: 36 MB on disk of a 283 MB site), and when every switch starts where the real bake had its lamps
// (bakeWeights of lights.json: on = 1, off = 0) the scene's own lightmaps already show that state, so nothing is
// missing until a switch moves. Only layers.json (a few kB) is read at start, for the switch panel. The first press then
// fetches the layers, remakes the layered materials (one shader compile for them: a short hitch) and applies the switch;
// the panel shows the new state at once. Loaded at start (eager) otherwise: a switch starting away from the bake (the
// default 1 on a map baked with its lamps off, as Serre_GRP01; ?lights= moving one), a group whose bake state is
// unknown, ?scene= (a scenario at start swaps the base), opts.eager (?layers=eager, an A/B of the two paths).
// ?lights=baked starts every switch at the bake's state (then the named ones, ?lights=baked,IES:1).
// bakeLights: the scene's lights.json data (main.js mainLights; its lamps keep "affects_world").
export async function loadLightLayers({ url, gltf, entries, make, ktx2, quest = false, param = '', maxTextures = 16, maxTextureSize = 4096, reserve = 0, probeFor = () => () => null, eager = false, bakeLights = null }) {
  const res = await fetch(url + 'layers.json').catch(() => null);
  if (!res || !res.ok) return null;
  const index = await res.json();
  const K = quest ? K_QUEST : K_DESKTOP;
  const plan = planSlots(index, K);
  if (plan.warning) console.warn('[webship] light layers: ' + plan.warning);
  if (!index.base || !plan.slots.length) { console.warn('[webship] light layers: layers.json without a base or groups'); return null; }
  LAYER_OPTS.maxTextures = maxTextures;
  LAYER_OPTS.reserve = reserve;
  const getJson = async f => { const r = await fetch(url + f); if (!r.ok) throw new Error(`${f}: ${r.status}`); return r.json(); };
  let base = null, layers = null;                // the base and slot layer jsons: materialise()

  // textures, once per (file, uv channel); each FILE fetched once (an atlas read through two UV channels used to be
  // downloaded twice, Serre_GRP01: 65 MB fetched for 36 MB of layers): the second channel gets a clone (same data)
  const texCache = new Map(), fileCache = new Map(), claimed = new Set();
  const bitmaps = new THREE.ImageBitmapLoader().setOptions({ premultiplyAlpha: 'none', colorSpaceConversion: 'none' });
  const loadFile = file => {
    if (!fileCache.has(file)) fileCache.set(file, file.endsWith('.ktx2') ? ktx2.loadAsync(url + 'layers/' + file)
      : bitmaps.loadAsync(url + 'layers/' + file).then(b => new THREE.Texture(b)));
    return fileCache.get(file);
  };
  const texture = (layer, t, channel) => {
    const file = layer.textures[t], k = `${file}/${channel}`;
    if (!texCache.has(k)) {
      const p = loadFile(file).then(t0 => (claimed.has(file) ? t0.clone() : (claimed.add(file), t0)));
      texCache.set(k, p.then(tex => {
        tex.colorSpace = LIGHTMAP_COLOR_SPACE;   // the same exporter: sRGB-encoded RGB (lightmap_decode.js)
        tex.flipY = false;
        tex.channel = channel;
        tex.needsUpdate = true;
        return tex;
      }));
    }
    return texCache.get(k);
  };

  // the switches: one shared uniform object per slot (lightmap_node.js adds its TSL twin as .node)
  const bake = bakeWeights(index.groups, bakeLights && bakeLights.lights);
  const weights = parseLightsParam(param, index.groups, 1, wantsBaked(param) ? bake.map(b => b ?? 1) : null);
  const asBaked = weights.every((w, i) => bake[i] !== null && w === bake[i]);
  const W = plan.slots.map(s => ({ value: slotWeight(s, weights) }));
  // glTF node of each lightmapped mesh, and its key(s)
  const parser = gltf.parser, json = parser.json;
  if (!(json.nodes || []).some(n => n.extras && (n.extras.wsKey || n.extras.wsInstanceOf))) {
    console.warn('[webship] light layers: scene_c has no node keys (compressed before the lighting layers): ' +
                 'recompress with compress.mjs; no light switches');
    return null;
  }

  const nodeOf = new Map();               // mesh -> glTF node index: materialise()
  const stats = { nodes: 0, instanced: 0, unmatched: 0, droppedLayers: 0, bound: 0 };
  // the base slot of every layered node, for setScenario: { key | keys, uv, base (lay.base), data, width }
  const records = [];
  const setTex = (h, tex) => { h.tex.value = tex; for (const n of h.texNodes || []) n.value = tex; };
  const done = new Map();                        // node -> { tex, lm, lmIndex } | null (no layers: keep as is)
  async function layered(e) {
    const n = nodeOf.get(e.mesh);
    if (n === undefined) return null;
    if (done.has(n)) return done.get(n);
    const extras = json.nodes[n].extras || {};
    let out = null;
    if (e.lm.instanced) {
      const keys = extras.wsInstanceOf;
      if (Array.isArray(keys) && keys.length > maxTextureSize) {
        console.warn(`[webship] light layers: ${e.mesh.name}: ${keys.length} copies, more rows than the GPU's ` +
                     `${maxTextureSize}-texel textures: left as baked`);
      } else if (Array.isArray(keys) && keys.length === e.mesh.count && keys.every(k => base.nodes[k])) {
        const peaks = layers.map(l => Math.max(0, ...keys.map(k => (l.nodes[k] || {}).peak || 0)));
        let use = nodeSlots(peaks, K).use;
        const rows0 = instanceRows(keys, [base.nodes, ...use.map(s => layers[s].nodes)]);
        // a layer whose copies are in different atlases can't be one sampler: left off this mesh
        const split = use.filter((s, i) => rows0.textures[i + 1] < 0);
        stats.droppedLayers += split.length;
        use = use.filter(s => !split.includes(s));
        const rows = split.length ? instanceRows(keys, [base.nodes, ...use.map(s => layers[s].nodes)]) : rows0;
        if (rows.textures[0] >= 0) {
          const data = new THREE.DataTexture(rows.data, rows.width, rows.height, THREE.RGBAFormat, THREE.FloatType);
          data.minFilter = data.magFilter = THREE.NearestFilter;
          data.needsUpdate = true;
          const uv = base.nodes[keys[0]].uv;
          const slots = await Promise.all(use.map(async (s, i) => ({ tex: await texture(layers[s], rows.textures[i + 1], uv), w: W[s] })));
          const tex = await texture(base, rows.textures[0], uv), hold = { tex: { value: tex } };
          records.push({ keys, uv, base: hold, data, width: rows.width });
          out = { tex, lm: { ...e.lm, wsLayers: { slots, data, base: hold } }, key: keys[0] };
          stats.instanced++;
        }
      }
    } else {
      const key = extras.wsKey, b = key && base.nodes[key];
      if (b) {
        const use = nodeSlots(layers.map(l => (l.nodes[key] || {}).peak), K).use;
        const slots = await Promise.all(use.map(async s => {
          const l = layers[s].nodes[key];
          return { tex: await texture(layers[s], l.t, b.uv), sb: l.sb, s: l.s, a: l.a, s1: l.s1, a1: l.a1, w: W[s] };
        }));
        const tex = await texture(base, b.t, b.uv), v = baseValues(b), vec = a => ({ value: new THREE.Vector4(...a) });
        const hold = { tex: { value: tex }, sb: vec(v.sb), s: vec(v.s), a: vec(v.a), s1: vec(v.s1), a1: vec(v.a1) };
        records.push({ key, uv: b.uv, base: hold });
        const lm = { texture: { index: -1, texCoord: b.uv }, lightmapScale: b.s, lightmapAdd: b.a, coordinateScaleBias: b.sb,
                     wsLayers: { slots, base: hold } };
        if (b.s1 && b.a1) Object.assign(lm, { lightmapScale1: b.s1, lightmapAdd1: b.a1 });
        out = { tex, lm, key };
      }
    }
    if (out) { stats.nodes++; stats.bound += out.lm.wsLayers.slots.length; } else stats.unmatched++;
    done.set(n, out);
    return out;
  }
  // the layer data, the layered materials: once, at the first switch (or at start when eager). Every texture is loaded
  // before any material changes, then all are swapped in one go, so no frame shows half the scene on the new path.
  let ready = false, loading = null;
  async function materialise() {
    const t0 = performance.now();
    [base, ...layers] = await Promise.all([getJson(index.base), ...plan.slots.map(s => getJson(s.layer))]);
    bases.set(null, base);
    for (const [obj, assoc] of parser.associations) {
      if (!obj || !obj.isObject3D || !assoc || assoc.nodes === undefined) continue;
      const meshes = obj.isMesh ? [obj] : obj.children.filter(c => c.isMesh && !(parser.associations.get(c) || {}).nodes);
      for (const m of meshes) nodeOf.set(m, assoc.nodes);
    }
    const swap = [];
    for (const e of entries) {
      if (!e.tex) continue;                      // no lightmap, or a grabbed prop (grab.js unbakes it)
      const l = await layered(e);
      if (l) swap.push([e, l]);
    }
    const pf = probeFor();
    for (const [e, l] of swap) {
      Object.assign(e, { tex: l.tex, lm: l.lm, lmIndex: `${e.lmIndex}|layers:${l.key}` });
      const mat = make(e.src, e.tex, e.lm, e.lmIndex, pf(e.mesh), null, e.mesh);
      if (Array.isArray(e.mesh.material)) e.mesh.material[e.slot] = mat; else e.mesh.material = mat;
    }
    ready = true;
    console.log(`[webship] light layers loaded in ${(performance.now() - t0).toFixed(0)} ms: ${summary()}`);
  }
  const ensure = () => loading || (loading = materialise().catch(err => {
    loading = null;                              // a failed fetch: the next press tries again
    console.warn('[webship] light layers: not loaded', err);
    throw err;
  }));

  // lamp shades: emissive x the group's weight
  const shades = [];
  index.groups.forEach((g, gi) => (g.shade_materials || []).forEach(name => {
    for (const e of entries) {
      const m = e.orig || e.src;
      if (m.name === name || m.name.startsWith(name + '_')) shades.push({ e, gi, base: m.emissiveIntensity });
    }
  }));
  let lamps = [];
  const listeners = new Set();
  function apply() {
    plan.slots.forEach((s, i) => { W[i].value = slotWeight(s, weights); if (W[i].node) W[i].node.value = W[i].value; });
    for (const { e, gi, base: b } of shades) {
      const live = Array.isArray(e.mesh.material) ? e.mesh.material[e.slot] : e.mesh.material;
      for (const m of new Set([e.orig || e.src, e.src, live])) if (m && 'emissiveIntensity' in m) m.emissiveIntensity = b * weights[gi];
    }
    // intensity only: hiding a light would change the light count and recompile every material
    for (const { light, gi, base: b } of lamps) { light.intensity = b * weights[gi]; }
    listeners.forEach(f => f());
  }
  // a switch moved: on the layers when they are there, else the panel now and the light once they are
  function update() {
    if (ready) { apply(); return; }
    listeners.forEach(f => f());
    ensure().then(apply, () => {});
  }
  const summary = () => !ready ? `${plan.slots.length} switches (${index.groups.length} groups), loaded on the first switch` :
    `${plan.slots.length} switches (${index.groups.length} groups), ${stats.nodes} nodes layered ` +
    `(${stats.instanced} instanced), ${(stats.bound / Math.max(stats.nodes, 1)).toFixed(1)} layers per node` +
    (stats.unmatched ? `, ${stats.unmatched} nodes not in the base layer (kept as baked)` : '') +
    (stats.droppedLayers ? `, ${stats.droppedLayers} instanced layers left off (copies in several atlases)` : '');

  // ---- lighting scenarios: which base the layers are summed with (null = the real bake, index.base)
  const scenarios = scenarioList(index);
  const bases = new Map();                       // scenario id -> its layer json, loaded on first use (null: materialise)
  let current = null, busy = null, environment = null;
  const saidNoLights = new Set();                // a scenario without lights.json: said once
  // Quest: at most 2 scenarios' lightmap sets resident (the real bake's always is); the least recently used other one
  // is disposed when a third is entered and reloads (from the browser cache) on return. Desktop keeps all.
  const MAX_RESIDENT = quest ? 2 : Infinity;
  let lru = [];
  function evict(id) {
    const L = bases.get(id);
    if (!L) return;
    let n = 0;
    for (const f of L.textures) for (const k of [...texCache.keys()]) {
      if (!k.startsWith(f + '/')) continue;
      const p = texCache.get(k);
      texCache.delete(k);
      p.then(t => t.dispose(), () => {});
      n++;
    }
    for (const f of L.textures) { fileCache.delete(f); claimed.delete(f); }
    bases.delete(id);
    console.log(`[webship] lighting scenario ${id}: ${n} lightmaps released (Quest keeps ${MAX_RESIDENT} scenarios resident)`);
  }
  // the base slot of every record to `id`'s bake: every texture loaded first, then all values written at once (no
  // frame shows half a switch). A node missing from that bake goes black (its scale 0); instanced copies spread over
  // several of its atlases keep the current base (warned).
  async function swapBase(id) {
    const s = scenarios.find(x => x.id === id);
    if (!s) throw new Error(`no lighting scenario ${id}`);
    if (!bases.has(id)) bases.set(id, await getJson(s.layer));
    const L = bases.get(id);
    let missing = 0, kept = 0;
    const jobs = await Promise.all(records.map(async r => {
      if (r.keys) {
        const ts = new Set(r.keys.map(k => L.nodes[k]).filter(Boolean).map(e => e.t));
        return ts.size === 1 ? { r, tex: await texture(L, [...ts][0], r.uv) } : { r, tex: null };
      }
      const e = L.nodes[r.key];
      return { r, e, tex: e ? await texture(L, e.t, r.uv) : null };
    }));
    for (const { r, e, tex } of jobs) {
      if (r.keys) {
        if (!tex || replaceBaseRows(r.data.image.data, r.width, r.keys, L.nodes) < 0) { kept++; continue; }
        r.data.needsUpdate = true;
        setTex(r.base, tex);
        continue;
      }
      const v = baseValues(e);
      for (const k of ['sb', 's', 'a', 's1', 'a1']) r.base[k].value.fromArray(v[k]);
      if (tex) setTex(r.base, tex); else missing++;
    }
    if (kept) console.warn(`[webship] scenario ${s.label}: ${kept} instanced meshes keep the previous base (copies in several atlases)`);
    if (missing) console.warn(`[webship] scenario ${s.label}: ${missing} nodes not in its bake (black)`);
    return s;
  }

  // a switch away from the real bake at start, or asked for: the layers now
  if (eager || !asBaked) { await ensure(); apply(); }
  else console.log('[webship] light layers: ' + summary());

  return {
    index, slots: plan.slots, scenarios,
    get summary() { return summary(); },
    loaded: () => ready,
    load: () => ensure().then(() => { apply(); }),
    scenario: () => current,
    // main.js: async (lights.json of the scenario | null = the scene's own, folder of its sky | null, the scenario
    // entry switched to, the one switched from: { id, label, exposure }) after a base swap
    setEnvironment(f) { environment = f; },
    // switch to scenario `id` (null = the real bake): the base, then (environment, default) the sky / sun / probes.
    // One at a time: a press during a switch waits for it, then runs.
    setScenario(id = null, { environment: env = true } = {}) {
      const run = async () => {
        if (id === current) return;
        await ensure();
        const t0 = performance.now();
        const from = scenarios.find(x => x.id === current);
        const s = await swapBase(id);
        current = id;
        const t = lruTouch(lru, id, MAX_RESIDENT);
        lru = t.lru;
        t.evict.forEach(evict);
        if (env && environment) {
          const u = scenarioUrls(url, s);
          const data = u.lights ? await fetch(u.lights).then(r => (r.ok ? r.json() : null)).catch(() => null) : null;
          if (s.id && !data && !saidNoLights.has(s.id)) {
            saidNoLights.add(s.id);
            console.warn(`[webship] scenario ${s.label}: no lights.json, the real bake's sky and sun stay`);
          }
          await environment(s.id ? data : null, s.id ? u.root : null, s, from);
        }
        console.log(`[webship] lighting scenario ${s.label} in ${(performance.now() - t0).toFixed(0)} ms`);
        listeners.forEach(f => f());
      };
      busy = (busy || Promise.resolve()).then(run, run);
      return busy;
    },
    weight: si => slotWeight(plan.slots[si], weights),
    // a slot's groups all to w (0..1)
    set(si, w) { for (const gi of plan.slots[si].groups) weights[gi] = w; update(); },
    toggle(si) { this.set(si, this.weight(si) > 0 ? 0 : 1); },
    all(w) { for (const s of plan.slots) for (const gi of s.groups) weights[gi] = w; update(); },
    onChange(f) { listeners.add(f); },
    // lights.js addUnbakedLights's result: its lights whose label is a lamp of a group follow that group
    attachLights(unbaked) {
      if (!unbaked || !unbaked.group) return;
      const groupOf = new Map();
      index.groups.forEach((g, gi) => (g.lamps || []).forEach(l => groupOf.set(l, gi)));
      lamps = [];
      unbaked.group.traverse(o => { if (o.isLight && groupOf.has(o.name)) lamps.push({ light: o, gi: groupOf.get(o.name), base: o.intensity }); });
      apply();
    },
  };
}
