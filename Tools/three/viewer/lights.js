// Real-time lights for what the lightmaps don't hold (lights.json, Tools/editor/ws_lights.py):
//   Static      fully baked (direct + bounce): skipped.
//   Stationary  bounce baked, DIRECT light computed live in UE: added here with shadows (sun patches through the
//               windows and blinds, spot pools...).
//   Movable     nothing baked: added here (its bounce stays missing).
// Units: three.js's physical units match UE's (directional: lux; spot/point: candela), and the lightmaps decode to
// the same scale, so intensities are used as set in UE. UE colour temperature is applied when enabled.
import * as THREE from 'three';

// A colour temperature as UE gives it to a light (FLinearColor::MakeFromColorTemperature): the Planckian locus in CIE 1960
// UCS (Krystek's fit), XYZ -> linear BT.709 at LUMINANCE 1, so the temperature tints a light without dimming it (3200 K:
// 1.679, 0.866, 0.325). The viewer used Tanner Helland's sRGB fit scaled to its largest channel (kelvinFit: 1, 0.477,
// 0.198 at 3200 K, luminance 0.568), so every temperature-tinted live light was 0.57x UE's at a golden-hour 3200 K
// (Docs/VEGETATION.md "Plant ambient from the bake"). ?kelvin=fit keeps the old fit (KELVIN.mode) for comparison.
export const KELVIN = { mode: typeof location !== 'undefined' && new URLSearchParams(location.search).get('kelvin') === 'fit' ? 'fit' : 'ue' };
export function kelvinUE(k) {
  const T = Math.min(15000, Math.max(1000, k));
  const u = (0.860117757 + 1.54118254e-4 * T + 1.28641212e-7 * T * T) / (1 + 8.42420235e-4 * T + 7.08145163e-7 * T * T);
  const v = (0.317398726 + 4.22806245e-5 * T + 4.20481691e-8 * T * T) / (1 - 2.89741816e-5 * T + 1.61456053e-7 * T * T);
  const x = 3 * u / (2 * u - 8 * v + 4), y = 2 * v / (2 * u - 8 * v + 4), z = 1 - x - y;
  const X = x / y, Z = z / y;                       // Y = 1
  const c = w => Math.max(0, w);                    // a negative blue under ~1900 K: no negative light
  return new THREE.Color().setRGB(c(3.2404542 * X - 1.5371385 - 0.4985314 * Z), c(-0.9692660 * X + 1.8760108 + 0.0415560 * Z),
    c(0.0556434 * X - 0.2040259 + 1.0572252 * Z), THREE.LinearSRGBColorSpace);
}
export function kelvinToRGB(k, mode = KELVIN.mode) { return mode === 'fit' ? kelvinFit(k) : kelvinUE(k); }
export function kelvinFit(k) {                   // Tanner Helland's fit, scaled to its largest channel (the viewer until 2026-12-12)
  const t = k / 100;
  const r = t <= 66 ? 255 : 329.698727446 * Math.pow(t - 60, -0.1332047592);
  const g = t <= 66 ? 99.4708025861 * Math.log(t) - 161.1195681661 : 288.1221695283 * Math.pow(t - 60, -0.0755148492);
  const b = t >= 66 ? 255 : t <= 19 ? 0 : 138.5177312231 * Math.log(t - 10) - 305.0447927307;
  const c = v => Math.min(Math.max(v, 0), 255) / 255;
  return new THREE.Color().setRGB(c(r), c(g), c(b), THREE.SRGBColorSpace);
}

function candela(l) {
  const u = (l.units || '').toUpperCase();
  if (u.includes('CANDELAS')) return l.intensity;
  if (u.includes('LUMENS')) return l.intensity / (4 * Math.PI);
  return null;                            // unitless / EV: not converted (reported)
}

// bounds: Box3 of the scene (glTF frame), for the sun's shadow camera
// A shadow-casting light costs one texture unit in EVERY lit material's fragment shader (its shadow map), on top of the
// material's own maps (up to ~8: map, normal, roughness, metalness, ao, emissive, lightmap, env). WebGL guarantees 16
// units, so a Twinmotion scene lit by many movable spots (Serre in its exterior / dynamic form: sun + 12 shadowed
// spots) failed to compile ("texture image units count exceeds MAX_TEXTURE_IMAGE_UNITS(16)") and drew nothing.
// The sun keeps its shadow; only the strongest MAX_LOCAL_SHADOWS spot / point lights keep theirs, the rest still light.
export const MAX_LOCAL_SHADOWS = 3;

export function addUnbakedLights(scene, visual, data, bounds, { shadowSize = 4096, maxLocalShadows = MAX_LOCAL_SHADOWS } = {}) {
  const group = new THREE.Group();
  group.name = 'WS_UnbakedLights';
  const report = { added: [], skipped: [] };
  const centre = bounds.getCenter(new THREE.Vector3()), size = bounds.getSize(new THREE.Vector3());
  const radius = size.length() / 2;
  for (const l of data.lights || []) {
    l.mobility = String(l.mobility || '').toLowerCase().replace(/[^a-z].*$/, '');   // tolerate '<...STATIC: 0>' leftovers
    if (l.mobility === 'static' || l.type === 'sky') { report.skipped.push(`${l.name} (${l.type}, ${l.mobility}: baked)`); continue; }
    const color = new THREE.Color(...(l.color || [1, 1, 1]));
    if (l.use_temperature && l.temperature) color.multiply(kelvinToRGB(l.temperature));
    const dir = new THREE.Vector3(...l.direction);
    let light = null;
    if (l.type === 'directional') {
      light = new THREE.DirectionalLight(color, l.intensity);
      light.position.copy(centre).addScaledVector(dir, -radius * 2);
      light.target.position.copy(centre);
      group.add(light.target);
      const cam = light.shadow.camera;
      cam.left = -radius; cam.right = radius; cam.top = radius; cam.bottom = -radius;
      cam.near = 0.1; cam.far = radius * 4;
      light.shadow.mapSize.set(shadowSize, shadowSize);
      light.shadow.bias = -0.0002;
      light.shadow.normalBias = 0.02;
    } else if (l.type === 'spot' || l.type === 'point') {
      const cd = candela(l);
      if (cd === null) { report.skipped.push(`${l.name} (${l.type}: units ${l.units} not converted)`); continue; }
      if (l.type === 'spot') {
        light = new THREE.SpotLight(color, cd, l.range, THREE.MathUtils.degToRad(l.outer_cone),
          l.outer_cone > 0 ? 1 - (l.inner_cone || 0) / l.outer_cone : 0, 2);
        light.position.set(...l.position);
        light.target.position.copy(light.position).add(dir);
        group.add(light.target);
      } else {
        light = new THREE.PointLight(color, cd, l.range, 2);
        light.position.set(...l.position);
      }
      light.shadow.mapSize.set(1024, 1024);
      light.shadow.bias = -0.0005;
    } else {
      report.skipped.push(`${l.name} (${l.type}, ${l.mobility}: not supported yet)`);
      continue;
    }
    light.name = l.name;
    light.castShadow = !!l.cast_shadows;
    group.add(light);
    report.added.push(`${l.name} (${l.type}, ${l.mobility}, ${l.type === 'directional' ? l.intensity + ' lux' : light.intensity.toFixed(2) + ' cd'})`);
  }
  const local = group.children.filter(l => (l.isSpotLight || l.isPointLight) && l.castShadow)
    .sort((a, b) => b.intensity - a.intensity);
  report.shadowsOff = local.slice(Math.max(0, maxLocalShadows)).map(l => { l.castShadow = false; return l.name; });
  if (report.shadowsOff.length) {
    console.warn(`lights: ${report.shadowsOff.length} spot/point lights lit without shadows (only the ${maxLocalShadows} ` +
      `strongest cast: WebGL's 16 texture units per shader; ?localshadows= to change)`, report.shadowsOff);
  }
  if (report.added.length) {
    visual.traverse(o => {
      if (!o.isMesh) return;
      const mats = Array.isArray(o.material) ? o.material : [o.material];
      // glass and other see-through materials would block the sun completely: they don't cast
      o.castShadow = !mats.some(m => m && (m.transparent || m.transmission > 0));
      o.receiveShadow = true;
    });
  }
  visual.add(group);
  return { group, ...report };
}
