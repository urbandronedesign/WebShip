// Local reflection probes from UE's reflection captures (probes.json, Tools/editor/ws_probes.py).
// Each probe: a cube map rendered here from the lightmapped scene at the capture position (HDR, half float), then
// box-projected in the shaders (lightmap.js / lightmap_node.js). Like UE's captures, the probes see the scene
// without reflections (one bounce). Each mesh takes the smallest probe box containing its centre, else the nearest.
import * as THREE from 'three';
import { assignMaterials } from './lightmap.js';

export function loadProbes(data) {
  return (data.probes || []).map((p, index) => {
    const position = new THREE.Vector3(...p.position);
    const box = p.type === 'box'
      ? new THREE.Box3(new THREE.Vector3(...p.min), new THREE.Vector3(...p.max))
      : new THREE.Box3().setFromCenterAndSize(position, new THREE.Vector3().setScalar(2 * p.radius));
    return { index, name: p.name, type: p.type, position, box };
  });
}

// renders every probe; `hidden` = objects to hide while capturing (collision view, helpers)
export function captureProbes(renderer, scene, probes, { WGPU = null, size = 256, hidden = [] } = {}) {
  const wasVisible = hidden.map(o => o.visible);
  hidden.forEach(o => { o.visible = false; });
  const env = scene.environment;
  scene.environment = null;
  const pmrem = WGPU ? null : new THREE.PMREMGenerator(renderer);
  for (const p of probes) {
    const rt = WGPU
      ? new WGPU.CubeRenderTarget(size, { type: THREE.HalfFloatType })
      : new THREE.WebGLCubeRenderTarget(size, { type: THREE.HalfFloatType });
    const cam = new THREE.CubeCamera(0.02, 100, rt);
    cam.position.copy(p.position);
    cam.update(renderer, scene);
    p.cubeTexture = rt.texture;                      // WebGPU: pmremTexture() filters it in the material
    if (pmrem) p.envMap = pmrem.fromCubemap(rt.texture).texture;
  }
  if (pmrem) pmrem.dispose();
  scene.environment = env;
  hidden.forEach((o, i) => { o.visible = wasVisible[i]; });
}

export function probePicker(probes) {
  const box = new THREE.Box3(), c = new THREE.Vector3();
  const choice = new Map();
  return mesh => {
    if (!probes.length) return null;
    if (choice.has(mesh)) return choice.get(mesh);
    box.setFromObject(mesh).getCenter(c);
    let best = null, bestVol = Infinity;
    for (const p of probes) {
      if (!p.box.containsPoint(c)) continue;
      const s = p.box.getSize(new THREE.Vector3()), vol = s.x * s.y * s.z;
      if (vol < bestVol) { best = p; bestVol = vol; }
    }
    if (!best) {
      let d = Infinity;
      for (const p of probes) { const di = p.box.distanceToPoint(c); if (di < d) { d = di; best = p; } }
    }
    choice.set(mesh, best);
    return best;
  };
}

export function useProbes(entries, probes, make, on) {
  const pick = probePicker(probes);
  assignMaterials(entries, on ? pick : () => null, make);
}
