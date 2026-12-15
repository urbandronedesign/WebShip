// Planar mirrors where UE has a PlanarReflection actor (probes.json "planar"): the mirror surface is found among the
// lit scene's primitives (mirror-like material: metalness >= 0.9, roughness <= 0.15; flat along the planar normal;
// near the actor) and replaced by a real-time planar reflection (WebGL: Reflector addon; WebGPU: reflector() node).
// The original primitive is hidden. Costs one extra scene render per mirror per frame (per eye in VR).
import * as THREE from 'three';
import { LOOK_UNIFORMS } from './look.js';

const Z = new THREE.Vector3(0, 0, 1);

function findMirror(visual, planar) {
  const n = new THREE.Vector3(...planar.normal).normalize();
  const p = new THREE.Vector3(...planar.position);
  const box = new THREE.Box3(), size = new THREE.Vector3(), centre = new THREE.Vector3();
  let best = null, bestArea = 0;
  visual.traverse(m => {
    if (!m.isMesh || Array.isArray(m.material)) return;
    const mat = m.material;
    if (!(mat.metalness >= 0.9 && mat.roughness <= 0.15)) return;
    // never glass: Cycles glass is drawn as a white mirror (lightmap.js: metalness 1, roughness 0) and a window pane near
    // the mirror's plane outbid it (Vol3's bedroom: the window got the reflector and showed the garden, -2.3 stop)
    if (mat.transparent || mat.transmission > 0 || (mat.userData && (mat.userData.wsGlass || mat.userData.wsGlassCycles))) return;
    box.setFromObject(m); box.getSize(size); box.getCenter(centre);
    const thick = Math.abs(size.dot(n));
    const area = (size.x * size.y + size.y * size.z + size.x * size.z) - thick * (size.x + size.y + size.z);
    if (thick > 0.05 || area < 0.05) return;                          // flat across the normal, big enough
    const off = centre.clone().sub(p);
    if (Math.abs(off.dot(n)) > 0.5 || off.length() > 3) return;       // at the actor's plane, nearby
    if (area > bestArea) { best = { mesh: m, box: box.clone(), normal: n }; bestArea = area; }
  });
  return best;
}

// the Reflector's colour: an OVERLAY on the reflection (three's blendOverlay: base x 2 x colour below mid-grey, where a
// scene-linear reflection always is), so colour 0.5 leaves it as rendered. A Blender mirror (probes_blender.json "planar",
// source "blender": a metal, Cycles reflects its base colour, F0) takes F0 / 2: Vol3's M_Mirror (white) reflects 1:1,
// where the UE route's fixed 0xd8d8d8 (linear 0.69: x 1.37, +0.46 stop) read +0.49 against Cycles
export function mirrorTint(planar, material) {
  if (planar && planar.source === 'blender' && material && material.color) return material.color.clone().multiplyScalar(0.5);
  return new THREE.Color(0xd8d8d8);
}

// the reflection's resolution: a Blender mirror is as rough as its material (Cycles blurs it by its GGX lobe; Vol3's
// M_Mirror 0.098), and a smaller render target, magnified bilinearly, is the cheap blur: 1024 x 0.025 / roughness,
// down to a power of two, 128..1024. Vol3's bedroom mirror at 256: SSIM 0.61 -> 0.77 against Cycles (-0.16 stop; 128
// blurs past it, -0.33). UE's planar actors keep 1024 (`res`: ?mirrorres= forces every mirror's)
export function mirrorRes(planar, material, res = null) {
  if (res > 0) return res;
  if (!(planar && planar.source === 'blender' && material && material.roughness > 0.025)) return 1024;
  const r = Math.max(128, Math.min(1024, 1024 * 0.025 / material.roughness));
  return 2 ** Math.floor(Math.log2(r));
}

// the five points a mirror is seen by (world): its centre and its corners inset by 10 %
export function mirrorSamples(centre, x, y, w, h) {
  const out = [centre.clone()];
  for (const [sx, sy] of [[-1, -1], [1, -1], [1, 1], [-1, 1]]) out.push(centre.clone().addScaledVector(x, 0.4 * w * sx).addScaledVector(y, 0.4 * h * sy));
  return out;
}
const seenRay = new THREE.Raycaster();
seenRay.firstHitOnly = true;
// does a straight line from the eye reach one of the points (nothing in the collision mesh before it, 5 cm slack: the
// mirror's own wall is in the collision mesh)?
export function mirrorSeen(collider, eye, pts) {
  for (const p of pts) {
    const d = p.clone().sub(eye), len = d.length();
    if (len < 1e-3) return true;
    seenRay.set(eye, d.divideScalar(len)); seenRay.far = len;
    const hit = seenRay.intersectObject(collider, false)[0];
    if (!hit || hit.distance >= len - 0.05) return true;
  }
  return false;
}

export async function addMirrors(scene, visual, planars, WGPU, { res = null, collider = null } = {}) {
  const added = [];
  for (const planar of planars || []) {
    const found = findMirror(visual, planar);
    if (!found) continue;
    const { mesh, box, normal } = found;
    const size = box.getSize(new THREE.Vector3()), centre = box.getCenter(new THREE.Vector3());
    // plane size: the two box extents across the normal
    const q = new THREE.Quaternion().setFromUnitVectors(Z, normal);
    const localX = new THREE.Vector3(1, 0, 0).applyQuaternion(q), localY = new THREE.Vector3(0, 1, 0).applyQuaternion(q);
    const w = Math.abs(size.dot(localX)), h = Math.abs(size.dot(localY));
    const geom = new THREE.PlaneGeometry(w, h);
    // the mirror's front face: the box side the normal points to, 2 mm in front
    const front = centre.clone().addScaledVector(normal, Math.abs(size.dot(normal)) / 2 + 0.002);
    let obj;
    if (WGPU) {
      const { reflector } = await import('three/tsl');
      const r = reflector({ resolutionScale: 1 });
      r.target.position.copy(front); r.target.quaternion.copy(q);
      visual.add(r.target);
      const mat = new WGPU.MeshBasicNodeMaterial({ colorNode: r.mul(0.85) });
      obj = new THREE.Mesh(geom, mat);
    } else {
      const { Reflector } = await import('three/addons/objects/Reflector.js');
      const n = mirrorRes(planar, mesh.material, res);
      obj = new Reflector(geom, { textureWidth: n, textureHeight: n, color: mirrorTint(planar, mesh.material), clipBias: 0.003 });
      // the Reflector's ShaderMaterial tone-maps (<tonemapping_fragment>): under a Blender look that is CustomToneMapping,
      // whose LUT (look.js) only ShaderLib materials carry. Without it the sampler3D stayed on texture unit 0 with
      // tDiffuse, WebGL refused every draw ("two textures of different types use the same sampler location") and the
      // mirror showed what lies behind its hidden surface: Vol3's bedroom mirror was the garden (-2.3 stops)
      Object.assign(obj.material.uniforms, LOOK_UNIFORMS);
      // the reflection is rendered whenever the mirror is in the frustum, walls or not: Vol3's bedroom mirror cost the
      // living room (where it is behind two walls) one more render of the apartment, transmission pass included (CPU
      // 3.1 -> 9.3 ms on the desktop). Skipped while no ray from the eye reaches the mirror (its centre and four inset
      // corners against the collision mesh); the last reflection stays, and the first frame it is seen renders again
      if (collider) {
        const render = obj.onBeforeRender, pts = mirrorSamples(front, localX, localY, w, h);
        obj.onBeforeRender = function (renderer, sc, camera, ...rest) {
          if (!mirrorSeen(collider, camera.getWorldPosition(new THREE.Vector3()), pts)) return;
          return render.call(this, renderer, sc, camera, ...rest);
        };
      }
    }
    obj.position.copy(front); obj.quaternion.copy(q);
    obj.raycast = () => {};
    visual.add(obj);
    mesh.visible = false;
    added.push({ name: planar.name, material: mesh.material.name, width: +w.toFixed(2), height: +h.toFixed(2), obj, hidden: mesh });
  }
  return added;
}
