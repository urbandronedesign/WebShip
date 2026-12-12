// Grass density by distance + the foliage budget per device tier (Docs/VEGETATION.md plan item 8), WebGL path.
//
// On a tiled mobile GPU (the Quest's Adreno) the alpha-tested foliage layers are the cost: a discard shader loses the
// early depth rejection between its own layers, so every rasterized blade fragment of a far, grazing grass field is
// shaded, most of them only to be thrown away. The far grass is also where a clump covers the fewest pixels, so it is
// where instances buy the least. Engines thin it with distance (UE's grass cull distances, Ghost of Tsushima's density
// LOD) and scale up the clumps that stay so the field keeps its coverage. Here:
//   - a per-instance threshold h in [0, 1) from a hash of the plant's pivot (world centimetres, pcg3d's third word:
//     foliage.js uses the first two for the colour jitter), so the same clumps go at the same distance on every frame,
//     reload and re-export (the instance index would not: compress.mjs may reorder instances): nothing flickers;
//   - a distance curve T(d): 1 + fade up to `near`, smoothstep down to `minT` at `far` (both x k, ?grassthin=<k>), and an
//     optional hard cap (`capM`: everything shrinks out over the last 10 % before it);
//   - a clump is not removed at once: its scale fades f = clamp((T - h) / fade, 0, 1) as T passes its h, so it shrinks
//     away over a few metres instead of popping (the shrink is in the vertex shader, from the head distance: no state);
//   - coverage compensation: the clumps that stay are scaled by 1 / sqrt(A), A = E_h[f^2] the expected area left (closed
//     form, thinArea), capped at `maxScale`: the expected covered area stays what it was until the cap.
// The vertex shader is exact and runs every frame (a few ALU per vertex). The COST saving comes from the cluster lists
// (impostors.js, item 7's clusters): when the head has moved 0.5 m (and only once the frozen shadow map is drawn, which
// keeps every clump's shadow) each grass cluster's instance list is rebuilt without the members whose h is at or over
// T(d - margin): conservative, so the shader decides the rest and no clump the shader keeps is ever missing from a list.
// The shadow pass draws with three's depth material, without this patch: shadows keep the full field (correct: the field
// still covers the floor the same).
// Not covered: the WebGPU path (?post=), grass impostors (?impgrass=1: a species with impostors is not thinned), merged
// grass meshes (one pivot for many plants: no per-clump hash).
import { pcg3d, leafClass } from './foliage.js';
import { chooseTier } from './quality.js';

// The per-tier foliage budget. grass: the density curve (metres), null = no thinning on that tier by default.
// Quest: measured on Serre (VEGETATION.md item 8); hd (a desktop GPU): nothing thinned unless ?grassthin= asks.
export const FOLIAGE_BUDGET = {
  quest: { grass: { near: 6, far: 18, minT: 0.55, fade: 0.15, maxScale: 1.5, capM: 0 }, impGrass: false },
  hd: { grass: null, impGrass: false },
};
export const THIN_LIST = { marginM: 1.0 };

// The device's tier for the foliage budget: the tier this device would load if the export had both (quality.js chooseTier
// with hasHd), so a Quest, a phone or a software renderer get the Quest budget even on an export with one tier, and a
// desktop GPU does not. ?tier=quest|hd forces it (as it forces the scene tier).
export function foliageTier({ ua = '', gpu = '', query = null, native = false, coarse = false } = {}) {
  return chooseTier({ ua, gpu, query, hasHd: true, native, coarse }).tier;
}

// ?grassthin: '0' off; a positive number = on, every distance x k (on any tier: the Quest curve); unset = the tier's
// default. -> { on, k, curve }
export function grassThinOptions(param, { tier = 'hd' } = {}) {
  const curve = { ...(FOLIAGE_BUDGET.quest.grass) };
  const tierCurve = (FOLIAGE_BUDGET[tier] || FOLIAGE_BUDGET.hd).grass;
  if (param === '0') return { on: false, k: 1, curve: tierCurve ? { ...tierCurve } : curve };
  const n = Number(param);
  if (param !== null && param !== undefined && param !== '' && Number.isFinite(n) && n > 0) return { on: true, k: n, curve: tierCurve ? { ...tierCurve } : curve };
  return tierCurve ? { on: true, k: 1, curve: { ...tierCurve } } : { on: false, k: 1, curve };
}

// is this primitive set grass (the thinned class): a grass material (foliage.js leafClass) or a ground cover (clover), as
// impostors.js speciesClass decides
export const isGrassMaterialName = n => leafClass(n) === 'grass' || /Clover/i.test(String(n || ''));

// ---- the pure curve (the GLSL below is the same arithmetic; tests/quest_budget.test.mjs)
const sat = x => Math.min(1, Math.max(0, x));
export const smoothstep = (a, b, x) => { const t = sat((x - a) / (b - a)); return t * t * (3 - 2 * t); };
// the per-instance threshold: pcg3d of the pivot in centimetres (float32 like the GPU), third word, in [0, 1)
export function thinHash([px, py, pz]) {
  const f = Math.fround;
  const q = v => Math.floor(f(f(f(v) * 100) + 0.5)) | 0;
  return pcg3d(q(px) >>> 0, q(py) >>> 0, q(pz) >>> 0)[2] / 4294967296;
}
// T at head distance d (curve in metres, k scales them)
export function thinThreshold(d, c, k = 1) {
  const w = c.fade;
  let T = 1 + w + (c.minT - (1 + w)) * smoothstep(c.near * k, c.far * k, d);
  if (c.capM > 0) T *= 1 - smoothstep(0.9 * c.capM * k, c.capM * k, d);
  return T;
}
// the expected area kept, E over h ~ U[0, 1) of clamp((T - h) / w, 0, 1)^2 (each clump's area goes as its scale squared)
export function thinArea(T, w) {
  if (!(w > 0)) return sat(T);
  const a = sat(T - w), b = sat(T);
  return a + (w / 3) * (((T - a) / w) ** 3 - ((T - b) / w) ** 3);
}
// one instance's scale at head distance d (0 = not drawn), and the compensation part alone
export function thinScale(d, h, c, k = 1) {
  const T = thinThreshold(d, c, k);
  const f = sat((T - h) / Math.max(c.fade, 1e-4));
  return f * thinComp(T, c);
}
export const thinComp = (T, c) => Math.min(c.maxScale, 1 / Math.sqrt(Math.max(thinArea(T, c.fade), 1e-4)));
// the covered area relative to the unthinned field at d: A x comp^2 (1 until the scale cap)
export const thinCoverage = (d, c, k = 1) => { const T = thinThreshold(d, c, k); return thinArea(T, c.fade) * thinComp(T, c) ** 2; };
// the members a cluster list keeps (indices), conservative by `margin` metres: h < T(d - margin)
export function thinList(dist, hash, c, k = 1, margin = THIN_LIST.marginM) {
  const keep = [];
  for (let i = 0; i < dist.length; i++) if (hash[i] < thinThreshold(Math.max(0, dist[i] - margin), c, k)) keep.push(i);
  return keep;
}
// a whole cluster (centre distance d, radius r) is surely unthinned when its nearest member is inside `near` - margin
export const thinUntouched = (d, r, c, k = 1, margin = THIN_LIST.marginM) => d + r + margin < c.near * k;

// ---- GLSL
// uWsThinA = (near, far, minT, fade) (metres x k), uWsThinB = (maxScale, cap start, cap end (0: no cap), on)
export const THIN_VERT_DECL = /* glsl */`
uniform vec3 uWsThinEye;
uniform vec4 uWsThinA;
uniform vec4 uWsThinB;
float wsThinS = 1.0;
uvec3 wsThinPcg( uvec3 v ) {
	v = v * 1664525u + 1013904223u;
	v.x += v.y * v.z; v.y += v.z * v.x; v.z += v.x * v.y;
	v ^= v >> 16u;
	v.x += v.y * v.z; v.y += v.z * v.x; v.z += v.x * v.y;
	return v;
}
float wsThinArea( float T, float w ) {
	float a = clamp( T - w, 0.0, 1.0 ), b = clamp( T, 0.0, 1.0 );
	float ea = ( T - a ) / w, eb = ( T - b ) / w;
	return a + ( w / 3.0 ) * ( ea * ea * ea - eb * eb * eb );
}`;
// after begin_vertex: the clump's scale about its pivot (geometry origin), before every later step (wind included)
export const THIN_VERT_MAIN = /* glsl */`
	if ( uWsThinB.w > 0.5 ) {
		mat4 wsTM = modelMatrix;
	#ifdef USE_INSTANCING
		wsTM = wsTM * instanceMatrix;
	#endif
		vec3 wsTP = wsTM[ 3 ].xyz;
		float wsTD = distance( wsTP, uWsThinEye );
		float wsTw = max( uWsThinA.w, 1e-4 );
		float wsTT = 1.0 + wsTw + ( uWsThinA.z - ( 1.0 + wsTw ) ) * smoothstep( uWsThinA.x, uWsThinA.y, wsTD );
		if ( uWsThinB.z > 0.0 ) wsTT *= 1.0 - smoothstep( uWsThinB.y, uWsThinB.z, wsTD );
		float wsTH = float( wsThinPcg( uvec3( ivec3( floor( wsTP * 100.0 + 0.5 ) ) ) ).z ) / 4294967296.0;
		wsThinS = clamp( ( wsTT - wsTH ) / wsTw, 0.0, 1.0 ) * min( uWsThinB.x, inversesqrt( max( wsThinArea( wsTT, wsTw ), 1e-4 ) ) );
		transformed *= wsThinS;
	}`;
// after the last vertex include (wind.js rewrites gl_Position after project_vertex): a shrunk-away clump is not drawn
export const THIN_VERT_END = '\n\tif ( wsThinS <= 0.0 ) gl_Position = vec4( 0.0, 0.0, 2.0, 1.0 );';

export function thinUniformValues(o, THREE) {
  const c = o.curve, k = o.k;
  return {
    a: new THREE.Vector4(c.near * k, c.far * k, c.minT, c.fade),
    b: new THREE.Vector4(c.maxScale, c.capM > 0 ? 0.9 * c.capM * k : 0, c.capM > 0 ? c.capM * k : 0, o.on ? 1 : 0),
  };
}
export function patchThinVertex(v) {
  for (const x of ['#include <common>', '#include <begin_vertex>', '#include <fog_vertex>']) {
    if (!v.includes(x)) throw new Error(`grass_thin.js: the vertex shader has no ${x} (three or lightmap.js changed?)`);
  }
  return v.replace('#include <common>', '#include <common>' + THIN_VERT_DECL)
    .replace('#include <begin_vertex>', '#include <begin_vertex>' + THIN_VERT_MAIN)
    .replace('#include <fog_vertex>', '#include <fog_vertex>' + THIN_VERT_END);
}
// chained onto a grass material (in place). A WeakSet, not userData: three's Material.copy copies userData into a clone
// (probes.js per-mesh copies) but not onBeforeCompile, so a userData flag would mark a clone that has no patch.
const patched = new WeakSet();
export const isThinPatched = m => patched.has(m);
export function patchThin(material, uniforms) {
  if (!material || patched.has(material)) return false;
  const prev = material.onBeforeCompile, prevKey = material.customProgramCacheKey;
  material.onBeforeCompile = function (shader, renderer) {
    if (prev) prev.call(this, shader, renderer);
    Object.assign(shader.uniforms, uniforms);
    shader.vertexShader = patchThinVertex(shader.vertexShader);
  };
  material.customProgramCacheKey = function () { return (prevKey ? prevKey.call(this) : '') + '-thin'; };
  patched.add(material);
  material.needsUpdate = true;
  return true;
}
