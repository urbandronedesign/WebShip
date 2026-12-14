// Occluded plant ambient (Docs/VEGETATION.md plan item 2, cause 4 + cause 1), WebGL path. The plants have no lightmap: their
// ambient is the probes' SH (probes.js), measured 1.2 m above the floor in open cells, so the inside of a bush or the grass
// under a tree got the open room's light and, through the probe reflection, the open room's sky (the cyan veil). Three
// parts, one value set per plant (nothing per pixel beyond a multiply):
//
// 1. Probe SH per INSTANCE: an InstancedMesh spread over the greenhouse used to get one SH (the mean of its instances).
//    Each instance now gets its own band 0 (the mean irradiance) from the probe grid (at load: on the floor under it, read by
//    the pass below; re-evaluated: at its bounds centre; one layer of probes, so both read the same cell); the mesh's SH
//    keeps the shape (bands 1-2). Per instance: rgb = SH_instance.c0 / SH_mesh.c0 (clamped), an instanced vec4 attribute.
// 2. Times a sky / light visibility per plant, read from the BAKED floor under it: the roof's and the canopy's shadows are
//    already in the floor's lightmap. A ray straight down from the plant's bounds (centre, just above its lowest point)
//    finds the first lightmapped surface; one GPU pass decodes that lightmap texel for every plant at once (a Points draw
//    into a float target, read back once at load). visibility = (floor irradiance / the probes' irradiance on the same
//    surface) / the same ratio measured under the probes themselves (they sit in open cells, so that is the "open room"
//    value), clamped to [visMin, 1] and smoothed over neighbours (PLANT_AMB.smooth).
// 3. UE's capture mixing (ReflectionEnvironmentShared.ush ComputeMixingWeight, r.ReflectionMethod 2): on rough surfaces the
//    probe reflection is scaled by the BAKED indirect irradiance at the pixel (lightmap / volumetric lightmap) over the
//    capture's average brightness, faded in by roughness 0.1 -> 0.3. Here, band 0 of both: the plant's baked level is its
//    probe band 0 x visibility x the open room's floor / probe ratio (`open`: the bake is darker than the runtime probes,
//    0.5 on Serre), so w = lum(SH_instance.c0) x visibility x open / lum(SH_probe.c0), capped at 1. That is what lets the
//    reflection follow the plant's occlusion and replaces the leafspec 0.25 stopgap. Without `open` (the probes' level as
//    the "baked" one) the weight came out ~1 on open plants: measured more veil than the stopgap (VEGETATION.md).
// 4. (item 9 follow-up, VEGETATION.md "Plant ambient from the bake") the floor texel's COLOUR too: each plant's band 0 takes
//    the floor's chroma at its own luminance (ambientColour), at the bake's level (x the open ratio), a plain mesh's band 0
//    from the floor point like an instance's, and a plant sunk below the floor asks again from its bounds' centre.
// ?plantamb=item2 gives back item 2 as first shipped; ?plantamb=0 the look before it (per-mesh SH, no visibility, the probe
// reflection at leafspec 0.25).
// Not covered: the WebGPU path (?post=, lightmap_node.js) keeps the per-mesh SH and the full reflection.
import * as THREE from 'three';
import { MeshBVH } from 'three-mesh-bvh';
import { LOG_BLACK_POINT, DIRECTIONALITY_OFF, hasDirectional, coef1, LM_OPTS } from './lightmap_decode.js';

// visMin: no plant darker than this fraction of the open room's ambient (a plant under a dense canopy still gets bounce
// light the floor decode cannot see); smooth: neighbours within this radius (m) averaged (texel noise, sun specks);
// rayUp / rayFar: the ray starts this far above the plant's lowest point and looks this far down; ratio: the per-instance
// band-0 ratio's clamp; mixCap: the mixing weight never brightens the reflection; mixBegin / mixEnd: UE's
// r.ReflectionEnvironmentBeginMixingRoughness / EndMixingRoughness (0.1 / 0.3).
export const PLANT_AMB = { chromaCap: 0.25, sunAt: 0, visMin: 0.3, smooth: 0.5, rayUp: 0.3, rayFar: 12, ratio: [0.25, 4], mixCap: 1, mixBegin: 0.1, mixEnd: 0.3 };
// The plant ambient's options (?plantamb, plantAmbOptions). Default since the item 9 follow-up (VEGETATION.md "Plant ambient
// from the bake"): each plant's ambient takes its COLOUR from the baked floor under it (chroma 1: the floor's rgb over its
// luminance; the probes' SH keeps the level and the shape), its level at the bake's (bakeDiffuse: the open room's floor /
// probe ratio), a plain mesh's band 0 from the floor point like an instance's (plainFloor) and a plant that finds no floor
// under its base (sunk into a planter) asks again from its bounds' centre (retryCentre). height: [h0, h1, max] blends a
// tall plant's crown toward the open room (heightWeight; measured, not the default)
export const PLANT_AMB_OPTS = { on: true, bakeDiffuse: true, chroma: 1, plainFloor: true, retryCentre: true, height: null, chromaCap: PLANT_AMB.chromaCap, sunAt: PLANT_AMB.sunAt };
const PLANT_AMB_MODES = {
  floor: { on: true, bakeDiffuse: true, chroma: 1, plainFloor: true, retryCentre: true, height: null, chromaCap: PLANT_AMB.chromaCap, sunAt: PLANT_AMB.sunAt },
  item2: { on: true, bakeDiffuse: false, chroma: 0, plainFloor: false, retryCentre: false, height: null, chromaCap: PLANT_AMB.chromaCap, sunAt: PLANT_AMB.sunAt },   // as item 2 shipped
  bake: { on: true, bakeDiffuse: true, chroma: 0, plainFloor: false, retryCentre: false, height: null, chromaCap: PLANT_AMB.chromaCap, sunAt: PLANT_AMB.sunAt },    // item 2's ?plantamb=bake
  0: { on: false, bakeDiffuse: false, chroma: 0, plainFloor: false, retryCentre: false, height: null, chromaCap: PLANT_AMB.chromaCap, sunAt: PLANT_AMB.sunAt },     // the look before item 2
};
// ?plantamb=<mode>[,<tweak>...]: mode floor (the default; also '1' or none) | item2 | bake | 0; tweaks after it, comma
// separated: c<k> the floor colour's mix (0 = the probes' colour), lbake / lprobe the level, pf / nopf the plain meshes' band 0,
// retry / noretry, cap<k> the floor colour's hold around the shade's (0 = none), sun<k> the sun-lit fallback (off),
// h<h0>-<h1>-<max> the crown's height blend (metres, weight). Unknown tokens are ignored
export function plantAmbOptions(param) {
  const t = String(param ?? '').split(',').map(x => x.trim()).filter(Boolean);
  const o = { ...(PLANT_AMB_MODES[t[0]] || PLANT_AMB_MODES.floor) };
  for (const x of t.slice(PLANT_AMB_MODES[t[0]] || t[0] === '1' ? 1 : 0)) {
    if (x === 'lbake') o.bakeDiffuse = true; else if (x === 'lprobe') o.bakeDiffuse = false;
    else if (x === 'pf') o.plainFloor = true; else if (x === 'nopf') o.plainFloor = false;
    else if (x === 'retry') o.retryCentre = true; else if (x === 'noretry') o.retryCentre = false;
    else if (/^c\d*\.?\d+$/.test(x)) o.chroma = Math.min(1, Number(x.slice(1)));
    else if (/^cap\d*\.?\d+$/.test(x)) o.chromaCap = Number(x.slice(3));
    else if (/^sun\d*\.?\d+$/.test(x)) o.sunAt = Number(x.slice(3));
    else if (/^h[\d.]+-[\d.]+-[\d.]+$/.test(x)) o.height = x.slice(1).split('-').map(Number);
  }
  return o;
}
// the probe reflection's strength on foliage: ?leafspec=<k> wins; else 1 with the mixing, the old 0.25 stopgap without it
export const LEAF_SPEC_OLD = 0.25;
export function leafSpecFor({ override = LM_OPTS.leafSpec, plantAmb = PLANT_AMB_OPTS.on } = {}) {
  return override !== null && override !== undefined && Number.isFinite(override) && override >= 0 ? override : plantAmb ? 1 : LEAF_SPEC_OLD;
}

const lum = c => 0.2126 * c.x + 0.7152 * c.y + 0.0722 * c.z;
const sat = x => Math.min(1, Math.max(0, x));

// the visibility of one plant: floor = luminance of the decoded floor irradiance, ref = the probes' irradiance on the same
// surface, open = the same ratio in the open room. Missing data: 1 (the plant keeps the open room's light)
export function visibility(floor, ref, open, { min = PLANT_AMB.visMin } = {}) {
  if (!(ref > 0) || !(open > 0) || !Number.isFinite(floor)) return 1;
  return Math.min(1, Math.max(min, floor / ref / open));
}
// the open room's ratio: the median of the ratios measured under the probes (null when none)
export function openRatio(ratios) {
  const r = ratios.filter(x => Number.isFinite(x) && x > 0).sort((a, b) => a - b);
  if (!r.length) return null;
  const m = r.length >> 1;
  return r.length % 2 ? r[m] : (r[m - 1] + r[m]) / 2;
}
const median = a => { const s = a.filter(Number.isFinite).sort((x, y) => x - y); return s.length ? s[s.length >> 1] : NaN; };
// neighbours within radius r (xz plane, a tent weight 1 - d / r) averaged; pts = [x, y, z] arrays. A grid hash: O(n)
export function smoothVisibility(pts, vis, r = PLANT_AMB.smooth) {
  const out = Float32Array.from(vis);
  if (!(r > 0) || pts.length < 2) return out;
  const key = (i, k) => `${i},${k}`, cell = new Map();
  pts.forEach((p, n) => { const k = key(Math.floor(p[0] / r), Math.floor(p[2] / r)); if (!cell.has(k)) cell.set(k, []); cell.get(k).push(n); });
  pts.forEach((p, n) => {
    const ci = Math.floor(p[0] / r), ck = Math.floor(p[2] / r);
    let s = 0, w = 0;
    for (let i = ci - 1; i <= ci + 1; i++) for (let k = ck - 1; k <= ck + 1; k++) {
      for (const m of cell.get(key(i, k)) || []) {
        const d = Math.hypot(pts[m][0] - p[0], pts[m][2] - p[2]);
        if (d >= r) continue;
        s += (1 - d / r) * vis[m]; w += 1 - d / r;
      }
    }
    if (w > 0) out[n] = s / w;
  });
  return out;
}
// one instance's ambient scale (rgb): its own band 0 over the mesh's (the SH the material holds), clamped, x visibility
export function instanceAmbient(c0, c0Mesh, vis, [lo, hi] = PLANT_AMB.ratio) {
  const r = (a, b) => (b > 1e-6 ? Math.min(hi, Math.max(lo, a / b)) : 1);
  return [r(c0.x, c0Mesh.x) * vis, r(c0.y, c0Mesh.y) * vis, r(c0.z, c0Mesh.z) * vis];
}
// the floor's chroma: its decoded irradiance (rgb) over its luminance; null without a usable reading
export function floorChroma(r, g, b) {
  const l = 0.2126 * r + 0.7152 * g + 0.0722 * b;
  return Number.isFinite(l) && l > 1e-6 && r >= 0 && g >= 0 && b >= 0 ? [r / l, g / l, b / l] : null;
}
// the shaded floor's colour: per channel the median g/r and b/r of the given chromas, back at luminance 1 (null: none)
export function shadeRef(list) {
  const c = list.filter(Boolean);
  if (!c.length) return null;
  const med = a => { const s = a.slice().sort((x, y) => x - y), m = s.length >> 1; return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2; };
  const g = med(c.map(x => x[1] / x[0])), b = med(c.map(x => x[2] / x[0])), l = 0.2126 + 0.7152 * g + 0.0722 * b;
  return [1 / l, g / l, b / l];
}
// a floor chroma held near the shade's: its g/r and b/r each within x(1 +- cap) of ref's, back at luminance 1. cap <= 0 or
// no ref: as it is
export function shadeChroma(c, ref, cap = PLANT_AMB.chromaCap) {
  if (!c || !ref || !(cap > 0)) return c;
  const lim = (v, r) => Math.min(r * (1 + cap), Math.max(r * (1 - cap), v));
  const g = lim(c[1] / c[0], ref[1] / ref[0]), b = lim(c[2] / c[0], ref[2] / ref[0]), l = 0.2126 + 0.7152 * g + 0.0722 * b;
  return [1 / l, g / l, b / l];
}
// a plant's band 0 with its colour taken from the floor: the same luminance as c0 (the level is decided elsewhere), the
// chroma mixed from the probes' (mix 0) to the floor's (mix 1). No floor chroma: c0 unchanged
export function ambientColour(c0, chroma, mix = 1) {
  const l = lum(c0);
  if (!chroma || !(mix > 0) || !(l > 1e-9)) return [c0.x, c0.y, c0.z];
  const k = Math.min(1, mix);
  return [0, 1, 2].map(i => l * ((1 - k) * [c0.x, c0.y, c0.z][i] / l + k * chroma[i]));
}
// a tall plant's crown sees more than its base reads on the floor under it (its own canopy's shade): weight 0 below h0
// metres of plant height, up to max at h1 and above (smoothstep)
export function heightWeight(h, [h0, h1, max] = [Infinity, Infinity, 0]) {
  if (!Number.isFinite(h) || !(max > 0)) return 0;
  const t = sat((h - h0) / Math.max(1e-6, h1 - h0));
  return max * t * t * (3 - 2 * t);
}
// ... applied: the visibility toward 1 (the open room) and the floor chroma's mix toward the probes' by that weight
export function crownAdjust(vis, mix, w) {
  return { vis: vis + (1 - vis) * w, mix: mix * (1 - w) };
}
// UE ComputeMixingWeight's ratio: local irradiance / PI over the capture's average radiance. Band 0 of both: E = 0.886 c0
// for the plant and L = 0.282 c0 for the capture, so (E / PI) / L = c0 / c0 exactly. Capped (never above the capture)
export function mixingWeight(c0, c0Probe, vis, cap = PLANT_AMB.mixCap) {
  const p = c0Probe ? lum(c0Probe) : 0;
  if (!(p > 1e-6)) return Math.min(cap, vis);
  return Math.min(cap, Math.max(0, lum(c0) * vis / p));
}
// UE's roughness fade of the mixing (the GLSL below): 0 under mixBegin (sharp reflections stay the capture's), 1 above mixEnd
export function mixingAlpha(roughness) {
  const t = sat((roughness - PLANT_AMB.mixBegin) / (PLANT_AMB.mixEnd - PLANT_AMB.mixBegin));
  return t * t * (3 - 2 * t);
}
// the reflection's factor at a pixel: lerp(1, w, alpha(roughness))
export const mixedReflection = (w, roughness) => 1 + (w - 1) * mixingAlpha(roughness);

// ---- GLSL (lightmap.js makeMaterial, the foliage slots of a mesh probes.js gave a plant ambient)
// vertex: the per-plant vec4 (rgb = the ambient scale, a = the mixing weight) from the instance attribute or the uniform
export const PLANT_AMB_VERT_DECL = /* glsl */`
#ifdef WS_PLANT_AMB_INST
attribute vec4 wsPlantAmb;
#else
uniform vec4 uWsPlantAmb;
#endif
varying vec4 vWsPlantAmb;`;
export const PLANT_AMB_VERT_MAIN = /* glsl */`
#ifdef WS_PLANT_AMB_INST
vWsPlantAmb = wsPlantAmb;
#else
vWsPlantAmb = uWsPlantAmb;
#endif`;
export const PLANT_AMB_FRAG_DECL = '\nvarying vec4 vWsPlantAmb;';
// lightmap.js IRR_GLSL: the SH ambient x rgb, then (before the specular occlusion adds it) the probe radiance x the mixing
export const PLANT_AMB_MIX_GLSL = /* glsl */`
	#if defined( USE_ENVMAP ) && defined( RE_IndirectSpecular )
	{
		float wsMixT = saturate( ( material.roughness - ${PLANT_AMB.mixBegin.toFixed(2)} ) / ${(PLANT_AMB.mixEnd - PLANT_AMB.mixBegin).toFixed(2)} );
		iblRadiance *= mix( 1.0, vWsPlantAmb.a, wsMixT * wsMixT * ( 3.0 - 2.0 * wsMixT ) );
	}
	#endif
`;

// ---- where the plants stand (browser + tests)
// One query per plant: an InstancedMesh's instances, else the mesh. Origin: the bounds' centre in x / z, rayUp above its
// lowest point (a plant in a pot starts above the soil, grass above the floor it sits on).
export function plantQueries(meshes, { rayUp = PLANT_AMB.rayUp } = {}) {
  const out = [], m = new THREE.Matrix4(), b = new THREE.Box3(), c = new THREE.Vector3();
  for (const mesh of meshes) {
    mesh.updateWorldMatrix(true, false);
    if (!mesh.geometry.boundingBox) mesh.geometry.computeBoundingBox();
    const n = mesh.isInstancedMesh ? mesh.count : 1;
    for (let i = 0; i < n; i++) {
      if (mesh.isInstancedMesh) { mesh.getMatrixAt(i, m); m.premultiply(mesh.matrixWorld); b.copy(mesh.geometry.boundingBox).applyMatrix4(m); }
      else b.copy(mesh.geometry.boundingBox).applyMatrix4(mesh.matrixWorld);
      b.getCenter(c);
      out.push({ mesh, index: mesh.isInstancedMesh ? i : -1, origin: new THREE.Vector3(c.x, b.min.y + rayUp, c.z), centre: c.clone(), height: b.max.y - b.min.y });
    }
  }
  return out;
}

// The lightmapped surfaces a ray from above can land on: every lightmapped mesh of `entries` (lightmap.js: e.tex set), per
// instance for instanced copies. Each target: world bounds, matrix, the lightmap texture and its entry.
function lightmapTargets(entries) {
  const seen = new Set(), out = [], m = new THREE.Matrix4();
  for (const e of entries) {
    if (!e.tex || !e.lm || seen.has(e.mesh)) continue;
    seen.add(e.mesh);
    const mesh = e.mesh, g = mesh.geometry;
    if (!g || !g.getAttribute('position')) continue;
    mesh.updateWorldMatrix(true, false);
    if (!g.boundingBox) g.computeBoundingBox();
    const n = mesh.isInstancedMesh ? mesh.count : 1;
    for (let i = 0; i < n; i++) {
      const M = mesh.isInstancedMesh ? (mesh.getMatrixAt(i, m), m.clone().premultiply(mesh.matrixWorld)) : mesh.matrixWorld.clone();
      out.push({ mesh, entry: e, index: mesh.isInstancedMesh ? i : -1, M, inv: M.clone().invert(), box: g.boundingBox.clone().applyMatrix4(M) });
    }
  }
  return out;
}

// the entry's lightmap values at a hit: { sb, sc, ad, sc1, ad1 } (sc1 / ad1 null: the constant directionality)
const v4 = (a, i) => [a.getX(i), a.getY(i), a.getZ(i), a.itemSize > 3 ? a.getW(i) : 0];
function entryAt(t, vertex) {
  const lm = t.entry.lm, g = t.mesh.geometry;
  if (lm.instanced) {
    const at = name => { const a = g.getAttribute(name); return a ? v4(a, a.isInstancedBufferAttribute ? t.index : vertex) : null; };
    const sc1 = lm.attrDirectional ? at('wsLmScale1') : null, ad1 = lm.attrDirectional ? at('wsLmAdd1') : null;
    // Cycles lightmaps (C4): always directional, their colour is encoded for it (lightmap_decode.js lmDirMode)
    const on = LM_OPTS.directional || LM_OPTS.cycles;
    return { sb: at('wsLmSB'), sc: at('wsLmScale'), ad: at('wsLmAdd'), sc1: on ? sc1 : null, ad1: on ? ad1 : null };
  }
  const dir = (LM_OPTS.directional || LM_OPTS.cycles) && hasDirectional(lm) ? coef1(lm) : null;
  return { sb: lm.coordinateScaleBias, sc: lm.lightmapScale, ad: lm.lightmapAdd, sc1: dir && dir.scale, ad1: dir && dir.add };
}

// For each origin: the first lightmapped surface straight below within `far`. Returns per origin null or
// { point (world), normal (world, facing up the ray), tex, uv (the lightmap texture coordinate of coefficient 0, top half),
// sc, ad, sc1, ad1 }. A BVH per candidate geometry (indirect: the geometry's index is left as it is), dropped after.
export function floorHits(origins, entries, { far = PLANT_AMB.rayFar } = {}) {
  const targets = lightmapTargets(entries), bvh = new Map(), ray = new THREE.Ray(), down = new THREE.Vector3(0, -1, 0);
  const lr = new THREE.Ray(), p = new THREE.Vector3(), a = new THREE.Vector3(), b = new THREE.Vector3(), c = new THREE.Vector3();
  const ua = new THREE.Vector2(), ub = new THREE.Vector2(), uc = new THREE.Vector2(), uv = new THREE.Vector2(), nm = new THREE.Matrix3();
  const out = origins.map(o => {
    let best = null, bestD = Infinity;
    for (const t of targets) {
      const B = t.box;
      if (o.x < B.min.x || o.x > B.max.x || o.z < B.min.z || o.z > B.max.z || B.min.y > o.y || B.max.y < o.y - far) continue;
      const g = t.mesh.geometry;
      if (!bvh.has(g)) bvh.set(g, new MeshBVH(g, { indirect: true }));
      ray.set(o, down);
      lr.copy(ray).applyMatrix4(t.inv);
      const hit = bvh.get(g).raycastFirst(lr, THREE.DoubleSide);
      if (!hit) continue;
      p.copy(hit.point).applyMatrix4(t.M);
      const d = o.y - p.y;
      if (d < 0 || d > far || d >= bestD) continue;
      bestD = d; best = { t, hit, point: p.clone() };
    }
    if (!best) return null;
    const { t, hit } = best, g = t.mesh.geometry, pos = g.getAttribute('position');
    const ch = t.entry.tex.channel || 0, uvAttr = g.getAttribute(ch ? `uv${ch}` : 'uv');
    if (!uvAttr) return null;
    const { a: ia, b: ib, c: ic } = hit.face;
    a.fromBufferAttribute(pos, ia); b.fromBufferAttribute(pos, ib); c.fromBufferAttribute(pos, ic);
    ua.fromBufferAttribute(uvAttr, ia); ub.fromBufferAttribute(uvAttr, ib); uc.fromBufferAttribute(uvAttr, ic);
    THREE.Triangle.getInterpolation(hit.point, a, b, c, ua, ub, uc, uv);
    const n = new THREE.Triangle(a, b, c).getNormal(new THREE.Vector3()).applyMatrix3(nm.getNormalMatrix(t.M)).normalize();
    if (n.y < 0) n.negate();                          // the face the ray came from
    const e = entryAt(t, ia);
    if (!e.sb || !e.sc || !e.ad) return null;
    return { point: best.point, normal: n, tex: t.entry.tex, uv: [(uv.x * e.sb[0] + e.sb[2]), (uv.y * e.sb[1] + e.sb[3]) * 0.5], ...e,
      // X1: the atlas' sun mask (lightmap.js wsSunMask) at the same point: the whole mask, uv * sb.xy + sb.zw
      sunMask: t.entry.lm.wsSunMask || null };
  });
  bvh.clear();
  return out;
}

// GPU: the decoded irradiance (three's units, lightmap_decode.js decodeTexel) of every hit, in one Points draw per
// lightmap texture into a float target, read back once. Returns Float32Array(n * 3), NaN for a null hit; null when the
// renderer cannot read floats back (no EXT_color_buffer_float).
// X1 (lightmap_decode.js SUN_MASK): a masked atlas lacks the sun, which these readings must hold as they did before X1
// (probes.js calibrateProbeNorm divides by them, and probe normalisation's ratio on a masked material counts the sun:
// lightmap.js). FLOOR_SUN = { e: Color (three's units), dir: Vector3 toward the sun } once main.js knows the bake's sun;
// a hit on a masked atlas then adds e x V x max(0, n . dir).
export const FLOOR_SUN = { e: null, dir: null };
const READ_VS = /* glsl */`
attribute vec2 aUv; attribute vec4 aSc; attribute vec4 aAd; attribute vec4 aSc1; attribute vec4 aAd1; attribute vec4 aN;
out vec2 vUv; out vec4 vSc; out vec4 vAd; out vec4 vSc1; out vec4 vAd1; out vec4 vN;
void main() { vUv = aUv; vSc = aSc; vAd = aAd; vSc1 = aSc1; vAd1 = aAd1; vN = aN; gl_Position = vec4( position.xy, 0.0, 1.0 ); gl_PointSize = 1.0; }`;
const READ_FS = /* glsl */`
precision highp float;
uniform sampler2D lightMap;
#ifdef WS_SUN_MASK
uniform sampler2D sunMask; uniform vec3 uSunE; uniform vec3 uSunDir;
#endif
in vec2 vUv; in vec4 vSc; in vec4 vAd; in vec4 vSc1; in vec4 vAd1; in vec4 vN;
out vec4 wsOut;
void main() {
	vec4 l0 = textureLod( lightMap, vUv, 0.0 );
	vec4 l1 = textureLod( lightMap, vUv + vec2( 0.0, 0.5 ), 0.0 );
	float logL = ( l0.w + l1.w * ( 1.0 / 255.0 ) - ( 0.5 / 255.0 ) ) * vSc.w + vAd.w;
	vec3 uvw = l0.rgb * l0.rgb * vSc.rgb + vAd.rgb;
	float L = max( exp2( logL ) - ${LOG_BLACK_POINT}, 0.0 );
	float d = vN.w > 0.5 ? max( 0.0, dot( l1 * vSc1 + vAd1, vec4( vN.zyx, 1.0 ) ) ) : ${DIRECTIONALITY_OFF};
	wsOut = vec4( L * d * uvw * 3.141592653589793, 1.0 );
#ifdef WS_SUN_MASK
	// vUv is coefficient 0's (the top half): the mask is the whole atlas
	wsOut.rgb += uSunE * textureLod( sunMask, vec2( vUv.x, vUv.y * 2.0 ), 0.0 ).r * max( dot( vN.xyz, uSunDir ), 0.0 );
#endif
}`;
export function readFloorIrradiance(renderer, hits, { width = 256 } = {}) {
  const n = hits.length, out = new Float32Array(n * 3).fill(NaN);
  if (!n) return out;
  if (!renderer.extensions || !renderer.extensions.has('EXT_color_buffer_float')) return null;
  const W = Math.min(width, n), H = Math.ceil(n / W);
  const rt = new THREE.WebGLRenderTarget(W, H, { type: THREE.FloatType, format: THREE.RGBAFormat, depthBuffer: false,
    minFilter: THREE.NearestFilter, magFilter: THREE.NearestFilter, generateMipmaps: false });
  const scene = new THREE.Scene(), cam = new THREE.Camera(), made = [];
  const byTex = new Map();
  const sun = FLOOR_SUN.e && FLOOR_SUN.dir;
  hits.forEach((h, i) => { if (h) { const k = h.tex.uuid + '/' + (sun && h.sunMask ? h.sunMask.uuid : '-'); if (!byTex.has(k)) byTex.set(k, []); byTex.get(k).push(i); } });
  for (const [, idx] of byTex) {
    const tex = hits[idx[0]].tex, mask = sun ? hits[idx[0]].sunMask : null;
    const k = idx.length, f = (s) => new Float32Array(k * s);
    const pos = f(3), uv = f(2), sc = f(4), ad = f(4), sc1 = f(4), ad1 = f(4), nn = f(4);
    idx.forEach((i, j) => {
      const h = hits[i];
      pos[3 * j] = ((i % W) + 0.5) / W * 2 - 1; pos[3 * j + 1] = (Math.floor(i / W) + 0.5) / H * 2 - 1;
      uv.set(h.uv, 2 * j); sc.set(h.sc, 4 * j); ad.set(h.ad, 4 * j);
      if (h.sc1 && h.ad1) { sc1.set(h.sc1, 4 * j); ad1.set(h.ad1, 4 * j); }
      nn.set([h.normal.x, h.normal.y, h.normal.z, h.sc1 && h.ad1 ? 1 : 0], 4 * j);
    });
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.BufferAttribute(pos, 3)); g.setAttribute('aUv', new THREE.BufferAttribute(uv, 2));
    g.setAttribute('aSc', new THREE.BufferAttribute(sc, 4)); g.setAttribute('aAd', new THREE.BufferAttribute(ad, 4));
    g.setAttribute('aSc1', new THREE.BufferAttribute(sc1, 4)); g.setAttribute('aAd1', new THREE.BufferAttribute(ad1, 4));
    g.setAttribute('aN', new THREE.BufferAttribute(nn, 4));
    const mat = new THREE.ShaderMaterial({ glslVersion: THREE.GLSL3, uniforms: { lightMap: { value: tex },
      ...(mask ? { sunMask: { value: mask }, uSunE: { value: FLOOR_SUN.e }, uSunDir: { value: FLOOR_SUN.dir } } : {}) },
      defines: mask ? { WS_SUN_MASK: '' } : {}, vertexShader: READ_VS,
      fragmentShader: READ_FS, depthTest: false, depthWrite: false, toneMapped: false });
    const pts = new THREE.Points(g, mat);
    pts.frustumCulled = false;
    scene.add(pts); made.push(g, mat);
  }
  const prev = renderer.getRenderTarget(), prevXr = renderer.xr.enabled, cc = renderer.getClearColor(new THREE.Color()), ca = renderer.getClearAlpha();
  const buf = new Float32Array(W * H * 4);
  try {
    renderer.xr.enabled = false;
    renderer.setRenderTarget(rt);
    renderer.setClearColor(0x000000, 0); renderer.clear(true, false, false);
    renderer.render(scene, cam);
    renderer.readRenderTargetPixels(rt, 0, 0, W, H, buf);
  } finally {
    renderer.setRenderTarget(prev); renderer.setClearColor(cc, ca); renderer.xr.enabled = prevXr;
    rt.dispose(); made.forEach(x => x.dispose());
  }
  hits.forEach((h, i) => { if (h && buf[4 * i + 3] > 0) out.set([buf[4 * i], buf[4 * i + 1], buf[4 * i + 2]], 3 * i); });
  return out;
}

// The whole load-time pass: per plant (instance or mesh of `meshes`) a visibility in [visMin, 1]. field = probes.js
// createIrradianceField, probes = the captured probes (their positions calibrate the open room). Returns
// { vis: Map(mesh -> Float32Array, one per instance), c0: Map(mesh -> Float32Array, 3 per instance: the probes' band 0 on the
// floor under it, NaN without a floor), open (the open room's floor / probe ratio), stats } or null when the floor cannot be
// read back.
// read: the floor decode (tests replace the GPU pass with a JS one)
export function computePlantVisibility({ renderer, entries, meshes, field, probes, read = readFloorIrradiance }) {
  const t0 = performance.now();
  const q = plantQueries(meshes);
  const cal = probes.filter(p => p.sh).map(p => p.position.clone());
  const hits = floorHits([...cal, ...q.map(x => x.origin)], entries, { far: PLANT_AMB.rayFar });
  // a plant whose bounds reach below the floor (a palm's trunk sunk into a planter bed: 4 of Serre's 22 palms) found nothing
  // under its base: again from its bounds' centre
  const miss = q.map((x, k) => k).filter(k => !hits[cal.length + k]);
  if (miss.length && PLANT_AMB_OPTS.retryCentre) floorHits(miss.map(k => q[k].centre), entries, { far: PLANT_AMB.rayFar }).forEach((h, j) => { hits[cal.length + miss[j]] = h; });
  const t1 = performance.now();
  const E = read(renderer, hits);
  if (!E) return null;
  const t2 = performance.now();
  const sh = new THREE.SphericalHarmonics3(), e = new THREE.Vector3(), up = new THREE.Vector3();
  // the probes' SH on the floor under each plant: its band 0 is kept as the plant's own (probes.js, first evaluation:
  // the grid is one layer of probes, so the floor and the plant's centre read the same cell; saves a second pass)
  const c0 = new Float32Array(hits.length * 3).fill(NaN);
  const ratio = hits.map((h, i) => {
    if (!h) return NaN;
    field.irradianceAt(up.copy(h.normal).multiplyScalar(0.05).add(h.point), sh);
    sh.coefficients[0].toArray(c0, 3 * i);
    if (!Number.isFinite(E[3 * i])) return NaN;
    const ref = lum(sh.getIrradianceAt(h.normal, e));
    const fl = 0.2126 * E[3 * i] + 0.7152 * E[3 * i + 1] + 0.0722 * E[3 * i + 2];
    return ref > 1e-6 ? fl / ref : NaN;
  });
  const t3 = performance.now();
  const open = openRatio(ratio.slice(0, cal.length));
  const raw = q.map((x, k) => (Number.isFinite(ratio[cal.length + k]) ? visibility(ratio[cal.length + k], 1, open) : 1));
  const pts = q.map(x => x.origin.toArray());
  const vis = smoothVisibility(pts, raw);
  // the floor's chroma per plant, smoothed as the visibility (per channel, the plants without a floor reading left out)
  // The floor texel holds the bake's DIRECT sun where the floor is sun-lit, and the plant gets that sun live already: its
  // colour there (3200 K: b/r ~0.2) counted twice turned a plant over a sun patch rusty. The colour is meant as the shade's
  // (the bounce): each reading is held within chromaCap (25 %) of the shaded floor's colour in g/r and b/r (shadeRef: the
  // median over the readings below the open room's level; Serre g/r 0.85, b/r 0.76). Measured (VEGETATION.md): that alone
  // brought the rusty plant back to UE's hue. sunAt > 0 (?plantamb=...,sun<k>, off): readings above k x the open level
  // take the shade's colour outright; on Serre 995 of 2756 plants read above 1.5x and it changed nothing measurable more
  const chr0 = q.map((x, k) => { const i = cal.length + k; return floorChroma(E[3 * i], E[3 * i + 1], E[3 * i + 2]); });
  const rel = q.map((x, k) => (open > 0 ? ratio[cal.length + k] / open : NaN));
  const ref = shadeRef(chr0.filter((c, k) => c && rel[k] < 1));
  const chr = chr0.map((c, k) => (!c || !ref ? c : PLANT_AMB_OPTS.sunAt > 0 && rel[k] > PLANT_AMB_OPTS.sunAt ? ref.slice()
    : shadeChroma(c, ref, PLANT_AMB_OPTS.chromaCap)));
  const has = chr.map(Boolean), withC = q.map((x, k) => k).filter(k => has[k]);
  const sm = [0, 1, 2].map(ch => smoothVisibility(withC.map(k => pts[k]), withC.map(k => chr[k][ch])));
  const chroma = new Float32Array(3 * q.length).fill(NaN);
  withC.forEach((k, j) => { const l = 0.2126 * sm[0][j] + 0.7152 * sm[1][j] + 0.0722 * sm[2][j]; for (let ch = 0; ch < 3; ch++) chroma[3 * k + ch] = sm[ch][j] / l; });
  const out = new Map(), outC0 = new Map(), outChroma = new Map(), outH = new Map();
  q.forEach((x, k) => {
    const n = x.mesh.isInstancedMesh ? x.mesh.count : 1, j = Math.max(0, x.index), i = cal.length + k;
    if (!out.has(x.mesh)) { out.set(x.mesh, new Float32Array(n).fill(1)); outC0.set(x.mesh, new Float32Array(3 * n).fill(NaN));
      outChroma.set(x.mesh, new Float32Array(3 * n).fill(NaN)); outH.set(x.mesh, new Float32Array(n)); }
    out.get(x.mesh)[j] = vis[k];
    outC0.get(x.mesh).set(c0.subarray(3 * i, 3 * i + 3), 3 * j);
    outChroma.get(x.mesh).set(chroma.subarray(3 * k, 3 * k + 3), 3 * j);
    outH.get(x.mesh)[j] = x.height;
  });
  const sorted = Array.from(vis).sort((a, b) => a - b), pc = f => sorted.length ? +sorted[Math.min(sorted.length - 1, Math.floor(f * sorted.length))].toFixed(3) : null;
  const stats = { plants: q.length, hit: q.filter((x, k) => hits[cal.length + k]).length, calibration: cal.length,
    calHit: hits.slice(0, cal.length).filter(Boolean).length, open: open && +open.toFixed(3),
    cal: ratio.slice(0, cal.length).map(r => (Number.isFinite(r) ? +r.toFixed(2) : null)), p10: pc(0.1), p50: pc(0.5), p90: pc(0.9),
    atMin: sorted.filter(v => v <= PLANT_AMB.visMin + 1e-6).length,
    chroma: withC.length, shadeRef: ref && ref.map(x => +x.toFixed(3)), sunlit: PLANT_AMB_OPTS.sunAt > 0 ? rel.filter(r => r > PLANT_AMB_OPTS.sunAt).length : 0, gr: +median(withC.map(k => chroma[3 * k + 1] / chroma[3 * k])).toFixed(3), br: +median(withC.map(k => chroma[3 * k + 2] / chroma[3 * k])).toFixed(3),
    msRays: +(t1 - t0).toFixed(1), msRead: +(t2 - t1).toFixed(1), msRef: +(t3 - t2).toFixed(1), ms: +(performance.now() - t0).toFixed(1) };
  // the floor's chroma and the plant's height ride on the c0 map (main.js hands that map to attachIrradiance as it is)
  outC0.chroma = outChroma; outC0.height = outH;
  return { vis: out, c0: outC0, chroma: outChroma, height: outH, open: open || 1, stats };
}
