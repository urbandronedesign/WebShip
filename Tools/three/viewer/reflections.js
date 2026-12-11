// Local reflection probes from UE's reflection captures (probes.json, Tools/editor/ws_probes.py).
// Each probe: a cube map rendered here from the lightmapped scene at the capture position (HDR, half float), then
// box-projected in the shaders (lightmap.js / lightmap_node.js). Like UE's captures, the probes see the scene
// without reflections (one bounce). Each mesh takes the smallest probe box containing its centre, else the nearest.
import * as THREE from 'three';
import { assignMaterials } from './lightmap.js';
import { refreshIrradiance } from './probes.js';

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
    p.cubeRT = rt;                                   // probes.js probeSH reads it back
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
  refreshIrradiance();                               // the lightmap-less meshes back to their own SH copies
}

// Automatic box probes over the walkable floor (collision.glb "walkable"), at eye height, one per grid cell that has
// floor, each box from just under that floor up to the ceiling above it (a ray up in "solid", capped at maxHeight).
// UE maps often carry one big sphere capture (Serre_GRP01: 68 m radius, 11 m up in the canopy): everything reflected
// that one view. The cell grows until at most maxProbes cells have floor. Returns probes like loadProbes'.
export function autoProbes(walkable, collider, { cell = 10, maxProbes = 12, eye = 1.7, maxHeight = 20, first = 0 } = {}) {
  const g = walkable.geometry, pos = g.attributes.position, idx = g.index;
  const m = walkable.matrixWorld;
  const a = new THREE.Vector3(), b = new THREE.Vector3(), c = new THREE.Vector3();
  const pts = [];                                    // triangle centres with area (world)
  const n = idx ? idx.count / 3 : pos.count / 3;
  for (let t = 0; t < n; t++) {
    const i0 = idx ? idx.getX(3 * t) : 3 * t, i1 = idx ? idx.getX(3 * t + 1) : 3 * t + 1, i2 = idx ? idx.getX(3 * t + 2) : 3 * t + 2;
    a.fromBufferAttribute(pos, i0).applyMatrix4(m); b.fromBufferAttribute(pos, i1).applyMatrix4(m); c.fromBufferAttribute(pos, i2).applyMatrix4(m);
    const area = new THREE.Vector3().subVectors(b, a).cross(new THREE.Vector3().subVectors(c, a)).length() / 2;
    if (area > 1e-4) pts.push({ x: (a.x + b.x + c.x) / 3, y: (a.y + b.y + c.y) / 3, z: (a.z + b.z + c.z) / 3, area });
  }
  if (!pts.length) return [];
  let cells;
  for (let size = cell; ; size *= 1.25) {
    cells = new Map();
    for (const p of pts) {
      const k = `${Math.floor(p.x / size)},${Math.floor(p.z / size)}`;
      if (!cells.has(k)) cells.set(k, { size, ix: Math.floor(p.x / size), iz: Math.floor(p.z / size), area: 0, pts: [] });
      const e = cells.get(k); e.area += p.area; e.pts.push(p);
    }
    // cells with a real piece of floor (not a stair edge): 5 % of the cell
    for (const [k, e] of cells) if (e.area < 0.05 * size * size) cells.delete(k);
    if (cells.size <= maxProbes) break;
  }
  const ray = new THREE.Raycaster(), up = new THREE.Vector3(0, 1, 0), out = [];
  for (const e of cells.values()) {
    const s = e.size, cx = (e.ix + 0.5) * s, cz = (e.iz + 0.5) * s;
    // the floor point nearest the cell centre (a probe over a hole or a wall would see nothing useful)
    let best = e.pts[0], bd = Infinity;
    for (const p of e.pts) { const d = (p.x - cx) ** 2 + (p.z - cz) ** 2; if (d < bd) { bd = d; best = p; } }
    const ys = e.pts.map(p => p.y).sort((u, v) => u - v), floor = ys[Math.floor(ys.length / 2)];
    const position = new THREE.Vector3(best.x, best.y + eye, best.z);
    ray.set(position, up); ray.far = maxHeight; ray.firstHitOnly = true;
    const hit = collider ? ray.intersectObject(collider, false)[0] : null;
    const top = hit ? hit.point.y : position.y + maxHeight - eye;
    const box = new THREE.Box3(new THREE.Vector3(e.ix * s, floor - 0.5, e.iz * s), new THREE.Vector3((e.ix + 1) * s, top, (e.iz + 1) * s));
    out.push({ index: first + out.length, name: `auto_${e.ix}_${e.iz}`, type: 'box', position, box, auto: true });
  }
  return out;
}
