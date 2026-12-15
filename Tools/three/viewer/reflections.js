// Local reflection probes from UE's reflection captures (probes.json, Tools/editor/ws_probes.py).
// Each probe: a cube map rendered here from the lightmapped scene at the capture position (HDR, half float), then
// box-projected in the shaders (lightmap.js / lightmap_node.js). Like UE's captures, the probes see the scene
// without reflections (one bounce). Each mesh takes the smallest probe box containing its centre, else the nearest.
import * as THREE from 'three';
import { assignMaterials } from './lightmap.js';
import { refreshIrradiance } from './probes.js';

export function loadProbes(data, { first = 0 } = {}) {
  return (data.probes || []).map((p, i) => {
    const position = new THREE.Vector3(...p.position);
    const box = p.type === 'box'
      ? new THREE.Box3(new THREE.Vector3(...p.min), new THREE.Vector3(...p.max))
      : new THREE.Box3().setFromCenterAndSize(position, new THREE.Vector3().setScalar(2 * p.radius));
    // parallax: the box the reflection ray is projected on (lightmap.js WS_BOX_PROBE); absent = the influence box
    const parallax = p.parallax ? new THREE.Box3(new THREE.Vector3(...p.parallax.min), new THREE.Vector3(...p.parallax.max)) : box;
    return { index: first + i, name: p.name, type: p.type, position, box, parallax };
  });
}

// Blender's probes (Docs/PLAN_BLENDER_BAKE.md L5; probes_blender.json, written by the web export's step blenderprobes:
// Tools/blender/webship_export/probes.py): the scene's own light probe objects or the add-on's rooms, each with an
// influence box (min / max: probePicker's) and a parallax box (the room: the box projection's), and, when Cycles baked
// it, an equirectangular RGBE panorama per tier (baked.hdr, baked.hdr_quest). mode 'place' keeps the placement and drops
// the panoramas (the probes are then captured here like any other).
export function loadBlenderProbes(data, { first = 0, mode = 'baked', quest = false } = {}) {
  return loadProbes(data, { first }).map((p, i) => {
    const src = data.probes[i], b = src.baked;
    p.source = 'blender';
    if (b && mode !== 'place') p.baked = { url: quest && b.hdr_quest ? b.hdr_quest : b.hdr, scenario: null };
    return p;
  });
}

// the baked panoramas into textures (before captureProbes): per probe p.bakedTex (the HDR as HDRLoader decodes it: half
// float, linear, flipY) and p.bakedIrrTex (box-filtered to 128 x 64: the 32 px irradiance cube drawn from the full
// panorama would alias its bright lamp texels in and out of the SH). A probe whose file fails keeps no texture and is
// captured live. root: where the paths are relative to ('scene/').
export async function loadBakedProbes(probes, root, HDRLoader) {
  const loader = new HDRLoader();
  const t0 = performance.now();
  let n = 0;
  await Promise.all(probes.filter(p => p.baked).map(async p => {
    try {
      const tex = await loader.loadAsync(root + p.baked.url);
      p.bakedTex = tex;
      p.bakedIrrTex = downsampleEquirect(tex, 128, 64);
      p.bakedScenario = p.baked.scenario;
      n++;
    } catch (err) { console.warn(`[webship] Blender probes: ${p.baked.url} not loaded, captured live instead`, err); }
  }));
  return { loaded: n, ms: performance.now() - t0 };
}

// an equirect DataTexture (half or float RGBA) box-filtered to w x h, half float (Quest: no float filtering needed)
export function downsampleEquirect(tex, w, h) {
  const { data, width: W, height: H } = tex.image;
  const half = tex.type === THREE.HalfFloatType, get = half ? v => THREE.DataUtils.fromHalfFloat(v) : v => v;
  const out = new Uint16Array(w * h * 4), fx = W / w, fy = H / h;
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
    let r = 0, g = 0, b = 0, c = 0;
    for (let yy = Math.floor(y * fy); yy < Math.floor((y + 1) * fy); yy++) for (let xx = Math.floor(x * fx); xx < Math.floor((x + 1) * fx); xx++) {
      const o = 4 * (yy * W + xx); r += get(data[o]); g += get(data[o + 1]); b += get(data[o + 2]); c++;
    }
    const o = 4 * (y * w + x);
    out[o] = THREE.DataUtils.toHalfFloat(r / c); out[o + 1] = THREE.DataUtils.toHalfFloat(g / c);
    out[o + 2] = THREE.DataUtils.toHalfFloat(b / c); out[o + 3] = THREE.DataUtils.toHalfFloat(1);
  }
  const t = new THREE.DataTexture(out, w, h, THREE.RGBAFormat, THREE.HalfFloatType);
  t.flipY = tex.flipY; t.mapping = THREE.EquirectangularReflectionMapping;
  t.minFilter = t.magFilter = THREE.LinearFilter; t.colorSpace = tex.colorSpace;
  t.needsUpdate = true;
  return t;
}

// cube size of a probe: ?probesize= wins; else 256 px on a desktop, 128 px in a headset (Quest Browser: the capture's
// six scene renders per probe and the fill of the PMREM both cost more there, and its reflections are seen small)
export function probeSizeFor({ param = null, vr = false } = {}) {
  const n = Number(param);
  return Number.isFinite(n) && n >= 16 ? Math.round(n) : vr ? 128 : 256;
}

// renders every probe; `hidden` = objects to hide while capturing (collision view, helpers). irrSize (0 = off): a
// second, tiny cube (32 px) per probe for probes.js' SH9 irradiance, which only needs the low frequencies: reading
// back and projecting 6 x 256^2 texels cost ~50 ms of CPU per probe at load; at 32 px it is ~1 ms
export function captureProbes(renderer, scene, probes, { WGPU = null, size = 256, irrSize = 32, hidden = [], scenario = null } = {}) {
  const wasVisible = hidden.map(o => o.visible);
  hidden.forEach(o => { o.visible = false; });
  const env = scene.environment;
  scene.environment = null;
  const pmrem = WGPU ? null : new THREE.PMREMGenerator(renderer);
  for (const p of probes) {
    const rt = WGPU
      ? new WGPU.CubeRenderTarget(size, { type: THREE.HalfFloatType })
      : new THREE.WebGLCubeRenderTarget(size, { type: THREE.HalfFloatType });
    const baked = useBaked(p, scenario);
    p.bakedInUse = baked;                            // probes.js calibrateProbeNorm: its units are the lightmap's
    drawProbe(renderer, scene, p, rt, baked ? p.bakedTex : null);
    p.cubeTexture = rt.texture;                      // WebGPU: pmremTexture() filters it in the material
    p.cubeRT = rt;                                   // probes.js probeSH reads it back (unless irrRT below)
    if (irrSize > 0 && irrSize < size) {
      const ir = WGPU
        ? new WGPU.CubeRenderTarget(irrSize, { type: THREE.HalfFloatType })
        : new THREE.WebGLCubeRenderTarget(irrSize, { type: THREE.HalfFloatType });
      drawProbe(renderer, scene, p, ir, baked ? p.bakedIrrTex : null);
      p.irrRT = ir;
    }
    if (pmrem) { p.envRT = pmrem.fromCubemap(rt.texture); p.envMap = p.envRT.texture; }
  }
  if (pmrem) pmrem.dispose();
  scene.environment = env;
  hidden.forEach((o, i) => { o.visible = wasVisible[i]; });
}

// Lighting scenarios (light_layers.js setScenario): the captured probes rendered again under the new light, into their
// own render targets (the cube, its PMREM), so the materials keep their envMap / cube and nothing is re-made. The
// caller takes the probes off the materials first (useProbes off), as at load: no probe sees itself. Costs what the
// capture at load cost: per probe 6 renders of the scene at the probe size + 6 at irrSize (for probes.js probeSH, which
// the caller runs next) + one PMREM pass. WebGPU: the material's pmremTexture re-filters on needsPMREMUpdate.
export function recaptureProbes(renderer, scene, probes, { WGPU = null, irrSize = 32, hidden = [], scenario = null } = {}) {
  const wasVisible = hidden.map(o => o.visible);
  hidden.forEach(o => { o.visible = false; });
  const env = scene.environment;
  scene.environment = null;
  const pmrem = WGPU ? null : new THREE.PMREMGenerator(renderer);
  for (const p of probes) {
    if (!p.cubeRT) continue;
    const baked = useBaked(p, scenario);
    p.bakedInUse = baked;                            // probes.js calibrateProbeNorm: its units are the lightmap's
    drawProbe(renderer, scene, p, p.cubeRT, baked ? p.bakedTex : null);
    if (irrSize > 0 && irrSize < p.cubeRT.width) {
      if (p.irrRT) p.irrRT.dispose();
      const ir = WGPU
        ? new WGPU.CubeRenderTarget(irrSize, { type: THREE.HalfFloatType })
        : new THREE.WebGLCubeRenderTarget(irrSize, { type: THREE.HalfFloatType });
      drawProbe(renderer, scene, p, ir, baked ? p.bakedIrrTex : null);
      p.irrRT = ir;
    }
    if (pmrem && p.envRT) pmrem.fromCubemap(p.cubeRT.texture, p.envRT);
    else if (WGPU) p.cubeRT.texture.needsPMREMUpdate = true;
  }
  if (pmrem) pmrem.dispose();
  scene.environment = env;
  hidden.forEach((o, i) => { o.visible = wasVisible[i]; });
}

// One probe cube: from its Cycles panorama (Blender probes, L5(c)) or rendered here from the lightmapped scene.
function drawProbe(renderer, scene, p, rt, equirect) {
  if (equirect) { rt.fromEquirectangularTexture(renderer, equirect); return; }
  const cam = new THREE.CubeCamera(0.02, 100, rt);
  cam.position.copy(p.position);
  cam.update(renderer, scene);
}
// a probe's panorama is used for the lighting it was baked under: the real bake (scenario null) unless the export baked
// a set for the scenario; any other lighting scenario captures the probe live (the fallback), and the panorama comes back
// with the real bake
export function useBaked(p, scenario = null) {
  return !!(p.bakedTex && (p.bakedScenario ?? null) === (scenario ?? null));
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

// Cell size of the automatic probes from the room: the walkable floor's longest side / 6, between 2 m (a small flat
// still gets 2-3 probes) and 6 m (a hall is not sparser than a grid of 6 m, where one cube stops describing its
// surroundings). `box` = the floor's world Box3 (x / z used).
export const AUTO_CELL = { min: 2, max: 6, divisions: 6 };
export function autoCell(box) {
  const longest = Math.max(box.max.x - box.min.x, box.max.z - box.min.z);
  return Math.min(Math.max(longest / AUTO_CELL.divisions, AUTO_CELL.min), AUTO_CELL.max);
}

// Is the point inside a collision solid (collider = the collision "solid" mesh, closed or not)? Casts the six axis
// directions; a ray whose first hit is the BACK of a face started inside. Inside when at least 4 of 6 say so (a
// probe in a doorway next to a wall sees a few back faces too; inside a wall every ray does). The material is
// switched to double-sided for the casts (a collider's material is usually front-sided: the back faces would not hit).
const SIX = [[1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1], [0, 0, -1]].map(a => new THREE.Vector3(...a));
export function insideSolid(collider, point, { far = 200, votes = 4 } = {}) {
  if (!collider) return false;
  const mats = [].concat(collider.material), sides = mats.map(m => m.side);
  mats.forEach(m => { m.side = THREE.DoubleSide; });
  const ray = new THREE.Raycaster(), n = new THREE.Vector3();
  ray.far = far; ray.firstHitOnly = true;
  let back = 0;
  try {
    for (const d of SIX) {
      ray.set(point, d);
      const h = ray.intersectObject(collider, false)[0];
      if (h && h.face && n.copy(h.face.normal).transformDirection(collider.matrixWorld).dot(d) > 0) back++;
    }
  } finally { mats.forEach((m, i) => { m.side = sides[i]; }); }
  return back >= votes;
}

// Automatic box probes over the walkable floor (collision.glb "walkable"): one per grid cell that has floor, at
// `eye` (1.2 m) above the floor at the cell centre. The cell: `cell` if given (?probecell=), else autoCell() of the
// floor's bounds; it grows until at most maxProbes cells have floor. A centre inside a collision solid (a wall, a
// pillar) slides to the nearest neighbouring cell centre that has floor and is free, or the probe is dropped. Each
// box = its cell in x / z, in y from the floor to the ceiling, both found by rays from the centre against the
// collider (down: the floor's top, so a reflection of the floor lines up; up: the ceiling, capped at maxHeight).
// UE maps often carry one big sphere capture (Serre_GRP01: 68 m radius, 11 m up in the canopy): everything reflected
// that one view. Returns probes like loadProbes'.
export function autoProbes(walkable, collider, { cell = null, maxProbes = 24, eye = 1.2, maxHeight = 20, first = 0, covered = [] } = {}) {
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
  const bounds = new THREE.Box3().setFromObject(walkable);
  let cells, start = cell > 0 ? cell : autoCell(bounds);
  for (let size = start; ; size *= 1.25) {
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
  const ray = new THREE.Raycaster(), up = new THREE.Vector3(0, 1, 0), down = new THREE.Vector3(0, -1, 0), out = [];
  ray.firstHitOnly = true;
  // the centre of a cell on its own floor: at the cell centre (y: the floor point nearest it) while that centre is
  // indoors, else at that floor point, ITS x / z as well. The cell's own centre can lie past the building's wall (a cell
  // that holds a strip of floor along an outer wall): captured there, out in the void, the probe saw the sky backdrop,
  // and Vol3's bedroom mirror reflected it as a blue-grey panel. Indoors = a ceiling above it (the collider), or, with
  // no collider, floor under it. Moving EVERY probe to its nearest floor point moved the kitchen's and living room's
  // too (their centres over the island and the sofa, not walkable floor): their metals -1.4 to -2.8 stops
  const inRay = new THREE.Raycaster();
  inRay.firstHitOnly = true;
  const indoors = (x, y, z, floorY) => {
    if (collider) { inRay.set(new THREE.Vector3(x, y, z), new THREE.Vector3(0, 1, 0)); inRay.far = maxHeight; return !!inRay.intersectObject(collider, false)[0]; }
    inRay.set(new THREE.Vector3(x, y, z), new THREE.Vector3(0, -1, 0)); inRay.far = eye + 0.5;
    const hit = inRay.intersectObject(walkable, false)[0];
    return !!hit && Math.abs(hit.point.y - floorY) < 0.5;
  };
  const centreOf = e => {
    const s = e.size, cx = (e.ix + 0.5) * s, cz = (e.iz + 0.5) * s;
    let best = e.pts[0], bd = Infinity;
    for (const p of e.pts) { const d = (p.x - cx) ** 2 + (p.z - cz) ** 2; if (d < bd) { bd = d; best = p; } }
    return indoors(cx, best.y + eye, cz, best.y) ? new THREE.Vector3(cx, best.y + eye, cz) : new THREE.Vector3(best.x, best.y + eye, best.z);
  };
  // cells whose probe point another probe source already covers (Blender's probes: their influence boxes) get none: the
  // grid only fills what they leave (Docs/PLAN_BLENDER_BAKE.md L5(b))
  if (covered.length) for (const [k, e] of [...cells]) { const c = centreOf(e); if (covered.some(b => b.containsPoint(c))) cells.delete(k); }
  const centres = new Map([...cells].map(([k, e]) => [k, centreOf(e)]));
  const taken = new Set();
  for (const [k, e] of cells) {
    const s = e.size;
    let key = k, position = centres.get(k);
    if (insideSolid(collider, position)) {
      // the nearest free neighbouring cell centre that no probe took
      let best = null, bd = Infinity;
      for (const [k2, p2] of centres) {
        if (k2 === k || taken.has(k2) || k2 === key) continue;
        const d = p2.distanceToSquared(position);
        if (d < bd && d <= (2 * s) ** 2 && !insideSolid(collider, p2)) { bd = d; best = k2; }
      }
      if (!best) continue;                           // dropped
      key = best; position = centres.get(best);
    }
    if (taken.has(key)) continue;
    taken.add(key);
    const ce = cells.get(key), ys = ce.pts.map(p => p.y).sort((u, v) => u - v);
    let floor = ys[Math.floor(ys.length / 2)], top = position.y + maxHeight - eye;
    if (collider) {
      ray.set(position, down); ray.far = eye + 3;
      const dh = ray.intersectObject(collider, false)[0];
      if (dh) floor = dh.point.y;
      ray.set(position, up); ray.far = maxHeight;
      const uh = ray.intersectObject(collider, false)[0];
      if (uh) top = uh.point.y;
    }
    const box = new THREE.Box3(new THREE.Vector3(ce.ix * s, floor, ce.iz * s), new THREE.Vector3((ce.ix + 1) * s, Math.max(top, floor + 0.5), (ce.iz + 1) * s));
    out.push({ index: first + out.length, name: `auto_${ce.ix}_${ce.iz}`, type: 'box', position, box, auto: true });
  }
  return out;
}
