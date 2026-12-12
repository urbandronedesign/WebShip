// Glass tint presets (Plugins/WebShip/Templates/Glass/presets.json; a project may carry its own copy as
// <scene>/glass_presets.json). The recognised glass is
//   * a material the viewer turned into the clear-glass look (lightmap.js makeClearGlass / material_features.js
//     toClearGlass: userData.wsGlass), or a loaded one marked with extras.wsGlass or with the export's own glass marker
//     extras.webship_glass (Docs/UE_TO_WEBXR.md section 9; GLTFLoader puts extras in userData), or
//   * a material that still has KHR_materials_transmission (the desktop keeps real transmission).
// A preset is applied to both kinds, to the materials of the scene and to every material made afterwards (variant or
// lighting scenario switches rebuild them: lightmap.js calls the hook), so the choice survives a switch.
// With transmission (desktop): colour + attenuation colour / distance + roughness. Without (the clear look, always on a
// headset): colour + opacity only, since there is no transmission pass to tint.
export const DEFAULT_PRESETS = [
  { id: 'clear', label: 'Clear' },
  { id: 'light_grey', label: 'Light grey', tint: '#c9cdd1', opacity: 0.18, attenuationColor: '#c9cdd1', attenuationDistance: 2.0, roughness: 0.02 },
  { id: 'bronze', label: 'Bronze', tint: '#8c6a47', opacity: 0.35, attenuationColor: '#8a5a2b', attenuationDistance: 0.6, roughness: 0.03 },
  { id: 'blue_green', label: 'Blue-green', tint: '#6db3a9', opacity: 0.28, attenuationColor: '#3f9c8f', attenuationDistance: 0.8, roughness: 0.03 },
  { id: 'dark', label: 'Dark', tint: '#1f2226', opacity: 0.6, attenuationColor: '#1a1c1f', attenuationDistance: 0.15, roughness: 0.03 },
];
export const GLASS_THICKNESS = 0.02;                      // m, when a transmissive material has none (attenuation needs it)

const hex = s => (typeof s === 'string' && /^#[0-9a-f]{6}$/i.test(s) ? [1, 3, 5].map(i => parseInt(s.slice(i, i + 2), 16) / 255) : null);
// sRGB hex -> linear, as three's Color.setHex does under ColorManagement
const lin = c => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
const toLinear = h => { const v = hex(h); return v && v.map(lin); };
const unit = v => typeof v === 'number' && Number.isFinite(v) ? Math.max(0, Math.min(1, v)) : null;

// the presets file -> clean presets; entries without an id are dropped, a bad number / colour is left out (the field
// then keeps the material's own value). Accepts { presets: [...] } or a bare array. Nothing usable -> null.
export function parsePresets(data) {
  const list = Array.isArray(data) ? data : data && Array.isArray(data.presets) ? data.presets : null;
  if (!list) return null;
  const seen = new Set(), out = [];
  for (const p of list) {
    if (!p || typeof p.id !== 'string' || !p.id || seen.has(p.id)) continue;
    seen.add(p.id);
    const q = { id: p.id, label: typeof p.label === 'string' && p.label ? p.label : p.id };
    const tint = toLinear(p.tint), att = toLinear(p.attenuationColor);
    if (tint) q.tint = tint;
    if (att) q.attenuationColor = att;
    if (unit(p.opacity) !== null) q.opacity = unit(p.opacity);
    if (unit(p.roughness) !== null) q.roughness = unit(p.roughness);
    if (typeof p.attenuationDistance === 'number' && p.attenuationDistance > 0) q.attenuationDistance = p.attenuationDistance;
    out.push(q);
  }
  return out.length ? out : null;
}
export const presetsOrDefault = data => parsePresets(data) || parsePresets(DEFAULT_PRESETS);

// ?glass=<value>: real / clear are the transmission switch (material_features.js), anything else is a preset id
export function presetFromParam(value, presets) {
  if (!value || value === 'real' || value === 'clear') return null;
  const v = value.toLowerCase().replace(/[\s-]+/g, '_');
  const p = presets.find(x => x.id === v || x.label.toLowerCase().replace(/[\s-]+/g, '_') === v);
  return p ? p.id : null;
}

export function isGlass(m) {
  return !!m && (!!(m.userData && (m.userData.wsGlass || m.userData.webship_glass)) || m.transmission > 0);
}

const rgb = c => (c ? [c.r, c.g, c.b] : null);
function snapshot(m) {
  return { color: rgb(m.color), opacity: m.opacity, roughness: m.roughness, transmission: m.transmission,
           thickness: m.thickness, attenuationColor: rgb(m.attenuationColor), attenuationDistance: m.attenuationDistance };
}
function restore(m, o) {
  if (o.color && m.color) m.color.setRGB(...o.color);
  if (o.opacity !== undefined) m.opacity = o.opacity;
  if (o.roughness !== undefined) m.roughness = o.roughness;
  if (o.thickness !== undefined) m.thickness = o.thickness;
  if (o.attenuationColor && m.attenuationColor) m.attenuationColor.setRGB(...o.attenuationColor);
  // Material.clone() copies userData through JSON, where Infinity becomes null
  if ('attenuationDistance' in m) m.attenuationDistance = o.attenuationDistance == null ? Infinity : o.attenuationDistance;
}

// PURE on a material-like object { color, opacity, roughness, transmission, thickness, attenuationColor,
// attenuationDistance, userData } (colours with setRGB). preset null / { original } puts the material's own look back.
// Returns 'transmission' | 'blend' | 'restored' | null (not glass).
export function applyPreset(m, preset) {
  if (!isGlass(m)) return null;
  m.userData = m.userData || {};
  const orig = m.userData.wsGlassOrig || (m.userData.wsGlassOrig = snapshot(m));
  restore(m, orig);
  if (!preset || !(preset.tint || preset.opacity != null || preset.roughness != null || preset.attenuationColor)) { m.needsUpdate = true; return 'restored'; }
  let kind;
  if (m.transmission > 0) {
    kind = 'transmission';
    if (preset.tint && m.color) m.color.setRGB(...preset.tint);
    if (preset.attenuationColor && m.attenuationColor) m.attenuationColor.setRGB(...preset.attenuationColor);
    if (preset.attenuationDistance && 'attenuationDistance' in m) m.attenuationDistance = preset.attenuationDistance;
    if (!(m.thickness > 0)) m.thickness = GLASS_THICKNESS;
  } else {
    // the clear look blends premultiplied (src ONE, dst 1 - alpha): the colour is what the glass adds, so it is the tint
    // scaled by the opacity; the opacity is how much of the view behind it is dimmed
    kind = 'blend';
    const a = preset.opacity != null ? preset.opacity : m.opacity;
    m.opacity = a;
    if (preset.tint && m.color) m.color.setRGB(preset.tint[0] * a, preset.tint[1] * a, preset.tint[2] * a);
    m.transparent = true;
  }
  if (preset.roughness != null) m.roughness = preset.roughness;
  m.needsUpdate = true;
  return kind;
}

// scene: the object to scan; setHook(fn): lightmap.js setGlassHook (every material made later passes through fn)
export function createGlass({ root, presets, initial = null, setHook, onChange = () => {} }) {
  let current = initial;
  const mats = new Set();
  const byId = id => presets.find(p => p.id === id) || null;
  function scan() {
    root.traverse(o => { if (o.isMesh) for (const m of [].concat(o.material)) if (isGlass(m)) mats.add(m); });
  }
  function applyAll() {
    scan();
    const p = byId(current);
    for (const m of mats) applyPreset(m, p);
  }
  if (setHook) setHook(m => { mats.add(m); applyPreset(m, byId(current)); });
  if (initial) applyAll();
  return {
    presets, current: () => current, count: () => { scan(); return mats.size; },
    set(id) {
      if (id !== null && !byId(id)) return false;
      current = id === 'clear' ? 'clear' : id;
      applyAll(); onChange(current);
      return true;
    },
    onChange(cb) { onChange = cb; },
  };
}
