// Probe irradiance for the meshes without a lightmap (foliage, small props, grabbed objects once unbaked): UE lights
// them from its volumetric lightmap, which the glTF export doesn't carry. Here: each reflection probe's HDR cube
// (reflections.js captureProbes) -> SH9 (three's LightProbeGenerator), blended between the probes around a point,
// replacing the single sun / sky fill measured at the start point (lightmap.js FILL) as their ambient light.
// Each such mesh gets its own material copy (lightmap.js / lightmap_node.js `irr`: uniform wsSh[9]) evaluated at its
// bounds centre, re-evaluated when it has moved more than 20 cm (grab.js). The Static sun's direct light and shadow
// map stay as they are.
import * as THREE from 'three';
import { instanceAmbient, mixingWeight, ambientColour, heightWeight, crownAdjust, PLANT_AMB_OPTS, floorHits, readFloorIrradiance, openRatio } from './plant_ambient.js';

// SH of every captured probe: one read-back of the 6 faces each. From the small irradiance cube (p.irrRT, 32 px,
// reflections.js captureProbes: ~1 ms, then released) when there is one, else from the reflection cube p.cubeRT
// (about 50 ms of CPU per 256 px probe). An SH9 has nothing above ~band 2, so the 32 px cube loses almost nothing.
export async function probeSH(renderer, probes) {
  const { LightProbeGenerator } = await import('three/addons/lights/LightProbeGenerator.js');
  for (const p of probes) {
    const rt = p.irrRT || p.cubeRT;
    if (rt) p.sh = (await LightProbeGenerator.fromCubeRenderTarget(renderer, rt)).sh;
    if (p.irrRT) { p.irrRT.dispose(); p.irrRT = null; }
    setProbeShUniform(p);
  }
}

// The probe's own SH as a material uniform (lightmap.js / lightmap_node.js probe normalisation, lightmap_decode.js
// PROBE_NORM): one Vector3[9] per probe, made once and updated in place (probeSH, calibrateProbeNorm; a lighting
// scenario's re-capture included), so every material reflecting this probe sees the new values without being re-made.
// It holds the SH x the probe's calibration p.wsPnK (below), and stays ZERO until a calibration exists: the shader then
// leaves the probe's radiance as it is (no normalisation on an uncalibrated probe).
export function probeShUniform(p) {
  if (!p.wsShU) { p.wsShU = Array.from({ length: 9 }, () => new THREE.Vector3()); setProbeShUniform(p); }
  return p.wsShU;
}
function setProbeShUniform(p) {
  if (!p.wsShU) return;
  const k = p.sh && p.wsPnK > 0 ? p.wsPnK : 0;
  p.wsShU.forEach((v, j) => (k ? v.copy(p.sh.coefficients[j]).multiplyScalar(k) : v.set(0, 0, 0)));
}

// Probe normalisation's calibration (6e item 4). The lightmap's irradiance holds the DIRECT light of every baked lamp and
// of the sun on the surface; a probe's capture sees lit surfaces but not the lamps themselves (no emissive mesh) nor the
// sun's disc, so its SH irradiance is systematically lower: the raw ratio lightmap / probe SH came out 10-20 on the
// Classroom's open floor (lamps + sun, nothing in the capture), which made every reflection 4x brighter (the clamp).
// Call of Duty compares two bakes of the same light; here the bias is measured instead, as plant_ambient.js does for the
// plants (its `open` ratio): per probe, the lightmap's irradiance on the first lightmapped surface straight below a 3 x 3
// grid around the probe (a third of its box apart: the open floor or a desk top of its room), over the probe's SH at that
// surface's normal; the median of those (at least 3 readings, else the median of every probe's; held within 4x of that) is
// p.wsPnK, by which the SH uniform is multiplied. The normalised ratio is then 1 where a surface sees what the open room's floor sees, below 1
// under a desk or in a corner, above it in a sun streak. One GPU read-back at load (plant_ambient.js readFloorIrradiance,
// WebGL; the WebGPU path passes lightmap_node.js readFloorIrradianceNode). Without a read-back the probes stay uncalibrated
// and the normalisation is a no-op.
// Returns { k: [per probe], open: the median, ms } or null.
// A probe drawn from its Cycles panorama (Blender probes, L5(c)) is in the lightmap's own units and saw the lamps and the
// sun: BAKED_NORM.k (default 1: no calibration) is its factor instead of the measured one; ?bprobek=cal measures it like
// the others, ?bprobek=<k> sets it.
export const BAKED_NORM = { k: 0 };
export async function calibrateProbeNorm({ renderer, entries, probes, read = readFloorIrradiance }) {
  const t0 = performance.now();
  const list = probes.filter(p => p.sh), origins = [], owner = [];
  const size = new THREE.Vector3();
  for (const p of list) {
    p.box.getSize(size);
    for (const dx of [-1, 0, 1]) for (const dz of [-1, 0, 1]) {
      origins.push(new THREE.Vector3(p.position.x + dx * size.x / 3, p.position.y, p.position.z + dz * size.z / 3));
      owner.push(p);
    }
  }
  if (!origins.length) return null;
  const hits = floorHits(origins, entries, { far: Math.max(3, ...list.map(p => p.position.y - p.box.min.y + 0.5)) });
  const E = read ? await read(renderer, hits) : null;
  if (!E) return null;
  const e = new THREE.Vector3(), L = c => 0.2126 * c.x + 0.7152 * c.y + 0.0722 * c.z;
  const ratio = hits.map((h, i) => {
    if (!h || !Number.isFinite(E[3 * i])) return NaN;
    const ref = L(owner[i].sh.getIrradianceAt(h.normal, e));
    const fl = 0.2126 * E[3 * i] + 0.7152 * E[3 * i + 1] + 0.0722 * E[3 * i + 2];
    return ref > 1e-6 && fl > 0 ? fl / ref : NaN;
  });
  const open = openRatio(ratio);
  const k = list.map(p => {
    const own = ratio.filter((r, i) => owner[i] === p && Number.isFinite(r) && r > 0);
    // held within 4x of the median: a probe whose readings all landed in the dark (under a deck) or in a sun patch would
    // otherwise brighten / darken its whole box (Serre: two probes at 0.02-0.03 against a median of 0.46)
    p.wsPnK = own.length >= 3 && open ? Math.min(Math.max(openRatio(own), open / 4), open * 4) : open || 0;
    if (p.bakedInUse && BAKED_NORM.k > 0) p.wsPnK = BAKED_NORM.k;
    setProbeShUniform(p);
    return +p.wsPnK.toFixed(3);
  });
  return { k, open: open && +open.toFixed(3), hits: hits.filter(Boolean).length, of: hits.length, ms: +(performance.now() - t0).toFixed(1) };
}

// irradianceAt(point, out?) -> SphericalHarmonics3. Weights: per probe a tent over one box size around its position
// on each axis (the autoprobes' box = one grid cell, so on the regular grid this is exactly trilinear), divided by the
// box's floor area (a small UE box inside a big UE sphere wins where both reach, as probePicker's smallest box).
// The point is first clamped to the box of the probe positions (outside the grid: the edge value). With a collider,
// probes hidden from the point by the collision mesh drop out (no light through a wall from the next room), unless
// that hides them all (a centre inside a collision solid). No weight at all (a hole in the grid): the nearest box.
export function createIrradianceField(probes, { collider = null } = {}) {
  const list = probes.filter(p => p.sh);
  const lo = new THREE.Vector3(Infinity, Infinity, Infinity), hi = new THREE.Vector3(-Infinity, -Infinity, -Infinity);
  const size = list.map(p => {
    lo.min(p.position); hi.max(p.position);
    return p.box.getSize(new THREE.Vector3()).max(new THREE.Vector3(1e-3, 1e-3, 1e-3));
  });
  const q = new THREE.Vector3(), d = new THREE.Vector3();
  const w = new Float64Array(list.length), seen = new Float64Array(list.length);
  const ray = new THREE.Raycaster();
  ray.firstHitOnly = true;
  const visible = (from, p) => {
    d.subVectors(p.position, from);
    const l = d.length();
    if (l < 1e-3) return true;
    ray.set(from, d.divideScalar(l)); ray.far = l;
    return ray.intersectObject(collider, false).length === 0;
  };

  function irradianceAt(point, out = new THREE.SphericalHarmonics3()) {
    out.zero();
    if (!list.length) return out;
    q.copy(point).clamp(lo, hi);
    let sum = 0;
    for (let i = 0; i < list.length; i++) {
      const p = list[i].position, s = size[i];
      const t = Math.max(0, 1 - Math.abs(q.x - p.x) / s.x) * Math.max(0, 1 - Math.abs(q.y - p.y) / s.y) *
                Math.max(0, 1 - Math.abs(q.z - p.z) / s.z);
      w[i] = t / (s.x * s.z);
      sum += w[i];
    }
    if (collider && sum > 0) {
      let vis = 0;
      for (let i = 0; i < list.length; i++) { seen[i] = w[i] > 0 && visible(point, list[i]) ? w[i] : 0; vis += seen[i]; }
      if (vis > 0) { w.set(seen); sum = vis; }
    }
    if (!(sum > 0)) {
      let best = 0, bd = Infinity;
      for (let i = 0; i < list.length; i++) {
        const di = list[i].box.distanceToPoint(point) + 1e-3 * list[i].position.distanceTo(point);
        if (di < bd) { bd = di; best = i; }
      }
      w.fill(0); w[best] = 1; sum = 1;
    }
    for (let i = 0; i < list.length; i++) {
      if (!w[i]) continue;
      const c = list[i].sh.coefficients, k = w[i] / sum;
      for (let j = 0; j < 9; j++) out.coefficients[j].addScaledVector(c[j], k);
    }
    return out;
  }
  return { probes: list, irradianceAt };
}

// Per-mesh SH materials. The lightmap-less materials lightmap.js / lightmap_node.js make are shared and marked
// userData.wsMake; each mesh here swaps them for its own copy with `irr` = { id, sh } (sh = the uniform's Vector3[9],
// updated in place). Through the meshes' onBeforeRender (both renderers call it): materials assigned later (grab.js
// unbaking a picked object, variants.js, the P key) are swapped on their first frame, and a mesh that has moved more
// than moveMin is re-evaluated. Only the meshes of `entries` are watched (every standard-material slot of the scene).
// plantVis (plant_ambient.js computePlantVisibility, Docs/VEGETATION.md item 2): Map(mesh -> Float32Array, a visibility
// per instance); plantC0: the band 0 per instance that pass already read (else evaluated here), carrying .chroma (the
// floor's colour per instance, NaN without one) and .height (the plant's, m) from the same pass; plantOpen: the open room's
// floor / probe ratio. Those meshes also get a per-plant vec4 (rgb = ambient scale: the instance's own band 0 over the mesh's,
// x visibility; a = UE's capture mixing weight): `irr.amb` (a uniform's Vector4) for a plain mesh, `irr.ambInst` + the
// instanced attribute wsPlantAmb for an InstancedMesh (its geometry is re-wrapped first: attributes shared, not copied).
let active = null;
export function attachIrradiance(entries, field, make, { moveMin = 0.2, plantVis = null, plantC0 = null, plantOpen = 1 } = {}) {
  const state = new Map(), box = new THREE.Box3(), c = new THREE.Vector3(), m = new THREE.Matrix4();
  const acc = new THREE.SphericalHarmonics3(), one = new THREE.SphericalHarmonics3(), tc = new THREE.Vector3(), fc = new THREE.Vector3();
  // the per-plant vec4s (after the mesh's SH): one field evaluation per instance
  const plantAmb = (mesh, st) => {
    const vis = st.vis, c0m = st.sh.coefficients[0], pc0 = st.probe && st.probe.sh ? st.probe.sh.coefficients[0] : null;
    // UE mixes with the BAKED irradiance (lightmap / volumetric lightmap) over the capture's average: the plant's baked level
    // is its visibility x the open room's floor / probe ratio (plantOpen, plant_ambient.js), so the weight carries both.
    // The diffuse SH takes the bake's level too with bakeDiffuse (the default; ?plantamb=item2: the probes' level)
    const kM = plantOpen, kD = PLANT_AMB_OPTS.bakeDiffuse ? plantOpen : 1;
    // per plant: its colour from the floor under it (plant_ambient.js ambientColour: the band 0's luminance kept, its chroma
    // the floor's, so the whole SH is scaled per channel and bands 1-2 keep their shape relative to band 0) and, when asked,
    // the crown's height blend (crownAdjust). A grabbed plant keeps its floor colour as it keeps its visibility
    const fl = (i, v) => {
      const w = st.height ? heightWeight(st.height[i], PLANT_AMB_OPTS.height || undefined) : 0;
      const a = crownAdjust(v, PLANT_AMB_OPTS.chroma || 0, w);
      const c = st.chroma && Number.isFinite(st.chroma[3 * i]) ? [st.chroma[3 * i], st.chroma[3 * i + 1], st.chroma[3 * i + 2]] : null;
      return { v: a.vis, c, mix: a.mix };
    };
    if (!mesh.isInstancedMesh) {
      // pf: the band 0 the pass read on the floor under it (as an instance's), else its own (at its bounds centre)
      // (Serre: a tree's crown SH at its bounds centre read 0.2-0.3 where the floor's was 1.2-1.5, the collider hiding most
      // probes from inside the canopy; measured: the start view's trees UE / viewer 1.39 -> 1.11)
      const c0f = PLANT_AMB_OPTS.plainFloor && st.c0 && Number.isFinite(st.c0[0]) ? fc.fromArray(st.c0) : c0m;
      st.c0 = null;
      const f = fl(0, vis[0]), t = ambientColour(c0f, f.c, f.mix);
      st.irr.amb.set(...instanceAmbient(tc.set(t[0], t[1], t[2]), c0m, f.v * kD), mixingWeight(c0f, pc0, f.v * kM));
      return;
    }
    const a = st.attr.array;
    if (!mesh.geometry.boundingBox) mesh.geometry.computeBoundingBox();
    const c0s = st.c0;                                  // the first time: the band 0 the visibility pass read (plantC0)
    st.c0 = null;
    for (let i = 0; i < st.attr.count; i++) {
      if (c0s && Number.isFinite(c0s[3 * i])) one.coefficients[0].fromArray(c0s, 3 * i);
      else {
        mesh.getMatrixAt(i, m);
        m.premultiply(mesh.matrixWorld);
        mesh.geometry.boundingBox.getCenter(c).applyMatrix4(m);
        field.irradianceAt(c, one);
      }
      const f = fl(i, vis[i] ?? 1), t = ambientColour(one.coefficients[0], f.c, f.mix);
      tc.set(t[0], t[1], t[2]);
      a.set([...instanceAmbient(tc, c0m, f.v * kD), mixingWeight(one.coefficients[0], pc0, f.v * kM)], 4 * i);
    }
    st.attr.needsUpdate = true;
  };
  // an InstancedMesh (compress.mjs copies) may spread over the whole map: the mean of its instances' SH (up to 64)
  const evaluate = (mesh, sh) => {
    evalSH(mesh, sh);
    const st = state.get(mesh);
    if (st && st.vis) plantAmb(mesh, st);
  };
  const evalSH = (mesh, sh) => {
    mesh.updateWorldMatrix(true, false);
    if (mesh.isInstancedMesh && mesh.count > 1) {
      acc.zero();
      const step = Math.ceil(mesh.count / 64);
      let n = 0;
      for (let i = 0; i < mesh.count; i += step, n++) {
        mesh.getMatrixAt(i, m);
        m.premultiply(mesh.matrixWorld);
        if (!mesh.geometry.boundingBox) mesh.geometry.computeBoundingBox();
        mesh.geometry.boundingBox.getCenter(c).applyMatrix4(m);
        field.irradianceAt(c, one);
        for (let j = 0; j < 9; j++) acc.coefficients[j].add(one.coefficients[j]);
      }
      for (let j = 0; j < 9; j++) sh.coefficients[j].copy(acc.coefficients[j]).multiplyScalar(1 / n);
    } else field.irradianceAt(box.setFromObject(mesh).getCenter(c), sh);
  };
  const update = mesh => {
    let st = state.get(mesh);
    const e = mesh.matrixWorld.elements;
    if (st && (e[12] - st.x) ** 2 + (e[13] - st.y) ** 2 + (e[14] - st.z) ** 2 > moveMin * moveMin) {
      evaluate(mesh, st.sh);
      [st.x, st.y, st.z] = [e[12], e[13], e[14]];
    }
    const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
    for (let k = 0; k < mats.length; k++) {
      const a = mats[k] && mats[k].userData.wsMake;
      if (!a) continue;
      if (!st) {
        mesh.updateWorldMatrix(true, false);
        st = { sh: new THREE.SphericalHarmonics3(), x: e[12], y: e[13], z: e[14], probe: a.probe || null };
        st.irr = { id: mesh.uuid, sh: st.sh.coefficients };
        const vis = plantVis && plantVis.get(mesh);
        if (vis) {
          st.vis = vis;
          st.c0 = (plantC0 && plantC0.get(mesh)) || null;
          st.chroma = (plantC0 && plantC0.chroma && plantC0.chroma.get(mesh)) || null;   // kept: the bake does not change
          st.height = (plantC0 && plantC0.height && plantC0.height.get(mesh)) || null;
          if (mesh.isInstancedMesh) {
            mesh.geometry = shareGeometry(mesh.geometry);
            st.attr = new THREE.InstancedBufferAttribute(new Float32Array(4 * mesh.instanceMatrix.count).fill(1), 4);
            mesh.geometry.setAttribute(PLANT_AMB_ATTR, st.attr);
            st.irr.ambInst = true;
          } else st.irr.amb = new THREE.Vector4(1, 1, 1, 1);
        }
        state.set(mesh, st);
        evaluate(mesh, st.sh);
      }
      const mat = make(a.src, null, null, a.lmIndex, a.probe, st.irr);
      if (Array.isArray(mesh.material)) mesh.material[k] = mat; else mesh.material = mat;
    }
  };
  const meshes = [...new Set(entries.map(e => e.mesh))];
  for (const mesh of meshes) {
    const prev = Object.prototype.hasOwnProperty.call(mesh, 'onBeforeRender') ? mesh.onBeforeRender : null;
    mesh.onBeforeRender = function (...args) { update(mesh); if (prev) prev.apply(this, args); };
    update(mesh);
  }
  // every watched mesh evaluated again: the probes' SH changed (a lighting scenario re-captured them, light_layers.js)
  active = { refresh: () => meshes.forEach(update), reevaluate: () => state.forEach((st, mesh) => evaluate(mesh, st.sh)),
             clear: () => state.forEach(st => st.sh.zero()), meshes: state };
  return active;
}
// the per-plant vec4 attribute (lightmap.js WS_PLANT_AMB_INST)
export const PLANT_AMB_ATTR = 'wsPlantAmb';
// a new BufferGeometry holding the same attributes / index (no copy): an instanced attribute added to it reaches this
// mesh only, even when the glTF geometry is shared
function shareGeometry(g) {
  const n = new THREE.BufferGeometry();
  n.setIndex(g.index);
  for (const [k, v] of Object.entries(g.attributes)) n.setAttribute(k, v);
  for (const [k, v] of Object.entries(g.morphAttributes)) n.morphAttributes[k] = v;
  n.morphTargetsRelative = g.morphTargetsRelative;
  g.groups.forEach(x => n.addGroup(x.start, x.count, x.materialIndex));
  n.drawRange = { ...g.drawRange };
  if (g.boundingBox) n.boundingBox = g.boundingBox.clone();
  if (g.boundingSphere) n.boundingSphere = g.boundingSphere.clone();
  n.name = g.name; n.userData = g.userData;
  return n;
}
// after a bulk re-assignment (reflections.js useProbes): swap now rather than one frame later
export function refreshIrradiance() { if (active) active.refresh(); }
// after the probes were re-captured and probeSH ran again (the field reads each probe's p.sh when asked)
export function reevaluateIrradiance() { if (active) active.reevaluate(); }
// before a re-capture (lighting scenarios): no mesh keeps the old probes' light, so the new probes don't see it
export function clearIrradiance() { if (active) active.clear(); }
