// Post-load pass over the glTF's materials for the KHR extensions the UE exporter can write (Python side:
// webship/materials_features.py): clearcoat (M_WS_ClearCoat), sheen (M_WS_Cloth), transmission.
//  - clearcoat / sheen are cheap in three's physical material and stay; their roughness gets a floor / a default
//    (Twinmotion's clear coat is 0.05 = a mirror film, and a glTF without sheenRoughness loads as 0).
//  - transmission renders the whole scene a second time into a texture, behind every transmissive material: too
//    much for a headset. There it is replaced by the clear-glass look (lightmap.js: opacity + Fresnel, no veil);
//    on the desktop it stays. ?glass=real keeps transmission everywhere, ?glass=clear forces the clear look.
import * as THREE from 'three';

const COAT_ROUGH_MIN = 0.15;
const SHEEN_ROUGH_DEFAULT = 0.5;
const GLASS_ALPHA = 0.08;           // = lightmap.js GLASS_ALPHA (a different module: not exported there)

// pure: which treatment for transmission. headset = Quest browser / native app build.
export function glassMode(param, headset) {
  if (param === 'real') return 'real';
  if (param === 'clear') return 'clear';
  return headset ? 'clear' : 'real';
}

// pure: roughness / sheen values after the pass, from the material's own numbers
export function featureValues(m) {
  const out = {};
  if (m.clearcoat > 0 && m.clearcoatRoughness < COAT_ROUGH_MIN) out.clearcoatRoughness = COAT_ROUGH_MIN;
  const sheen = m.sheenColor && (m.sheenColor.r + m.sheenColor.g + m.sheenColor.b) > 0 && m.sheen > 0;
  if (sheen && !(m.sheenRoughness > 0)) out.sheenRoughness = SHEEN_ROUGH_DEFAULT;
  return out;
}

// the see-through look of lightmap.js makeClearGlass, dimmed by the tint of the transmissive material
function toClearGlass(m) {
  const c = m.color, lum = c ? 0.2126 * c.r + 0.7152 * c.g + 0.0722 * c.b : 1;
  m.transmission = 0;
  m.transmissionMap = null;
  m.thickness = 0;
  m.thicknessMap = null;
  m.attenuationDistance = Infinity;
  m.transparent = true;
  m.opacity = Math.min(0.6, GLASS_ALPHA + 0.5 * (1 - lum));
  if (c) c.setRGB(0, 0, 0);
  m.metalness = 0;
  m.metalnessMap = null;
  if ('ior' in m) m.ior = 1.5;
  m.blending = THREE.CustomBlending;
  m.blendSrc = THREE.OneFactor;
  m.blendDst = THREE.OneMinusSrcAlphaFactor;
  m.blendSrcAlpha = THREE.OneFactor;
  m.blendDstAlpha = THREE.OneMinusSrcAlphaFactor;
  m.depthWrite = false;
  m.userData.wsGlass = true;
  m.needsUpdate = true;
}

export function applyMaterialFeatures(root, { params, headset }) {
  const mode = glassMode(params.get('glass'), headset);
  const seen = new Set(), n = { coat: 0, sheen: 0, glass: 0 };
  root.traverse(o => {
    if (!o.isMesh) return;
    for (const m of [].concat(o.material)) {
      if (!m || seen.has(m)) continue;
      seen.add(m);
      const v = featureValues(m);
      if (v.clearcoatRoughness !== undefined) { m.clearcoatRoughness = v.clearcoatRoughness; n.coat++; }
      if (v.sheenRoughness !== undefined) { m.sheenRoughness = v.sheenRoughness; n.sheen++; }
      if (mode === 'clear' && m.transmission > 0 && !m.userData.wsGlass) { toClearGlass(m); n.glass++; }
    }
  });
  return { mode, ...n };
}
