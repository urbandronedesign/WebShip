// Real-time lights for what the lightmaps don't hold (lights.json, Tools/editor/ws_lights.py):
//   Static      fully baked (direct + bounce): skipped.
//   Stationary  bounce baked, DIRECT light computed live in UE: added here with shadows (sun patches through the
//               windows and blinds, spot pools...).
//   Movable     nothing baked: added here (its bounce stays missing).
// Units: three.js's physical units match UE's (directional: lux; spot/point: candela), and the lightmaps decode to
// the same scale, so intensities are used as set in UE. UE colour temperature is applied when enabled.
import * as THREE from 'three';

export function kelvinToRGB(k) {                 // Tanner Helland's fit, enough for a light tint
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
export function addUnbakedLights(scene, visual, data, bounds, { shadowSize = 4096 } = {}) {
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
