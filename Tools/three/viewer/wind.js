// Foliage wind sway (Phase 2, B4): a vertex-shader displacement for foliage materials, composed onto lightmap.js's
// makeMaterial (it chains the material's onBeforeCompile and extends customProgramCacheKey; nothing is replaced).
// Foliage is recognised by the material: userData.wsWind = {amplitude_m, speed} (written by webship/gltf_scene.py
// tag_foliage for every glTF material whose UE material instance descends from M_WS_Foliage; extras survive
// compress.mjs), or, for exports made before that tag, the impostor card material name (MI_Imp_*, impostors.py).
// The displacement is in world space, after project_vertex, so it needs no inverse model matrix, works for plain
// meshes and EXT_mesh_gpu_instancing alike (instanceMatrix), and leaves normals, the lightmap UVs and vWsPos alone.
// Weight = (height above the object's origin, per instance) over WIND_REF_M, squared: trunks and roots stay put.
// Shadows: the depth material three uses for shadow casting is NOT the foliage material, so a caster never sways; the
// frozen Static sun shadow (the case that matters) is rendered once and stays static, a live shadow light sees the
// resting pose (the sway is a few centimetres, below a shadow-map texel).
import * as THREE from 'three';

export const WIND_DEFAULTS = { amplitude_m: 0.03, speed: 1.0 };
export const WIND_REF_M = 1.0;           // height at which the sway reaches its full amplitude
export const QUEST_MAX_AMPLITUDE_M = 0.02; // Quest: keep the sway, cap it (it is cheap, but a tiny motion is all it needs)

// 0 at the base, 1 from WIND_REF_M up, quadratic between (a stem bends more at its tip)
export function swayWeight(heightM, ref = WIND_REF_M) {
  if (!(heightM > 0) || !(ref > 0)) return 0;
  const t = Math.min(heightM / ref, 1);
  return t * t;
}

// the amplitude actually used: 0 = off, a Quest caps it, a negative / non-number is off
export function windAmplitude(requested, { quest = false } = {}) {
  const a = Number(requested);
  if (!(a > 0) || !isFinite(a)) return 0;
  return quest ? Math.min(a, QUEST_MAX_AMPLITUDE_M) : a;
}

// per-instance phase from the instance's world position (metres, x and z)
export function swayPhase(x, z) { return x * 0.83 + z * 1.17; }

// the horizontal displacement magnitude (metres, signed along the wind axis); the same formula as the shader.
// |result| <= amplitude (the two sines are normalised by 1.5).
export function swayAmount({ height, time, phase, amplitude, speed = 1 }) {
  const w = swayWeight(height);
  if (!(amplitude > 0) || w === 0) return 0;
  const t = time * speed;
  const s = Math.sin(t * 2.1 + phase) + 0.5 * Math.sin(t * 3.7 + phase * 1.9 + 1.3);
  return amplitude * w * s / 1.5;
}

// ?wind=0 off, ?wind=<metres> overrides the amplitude of every foliage material, unset = what the glTF says
export function windOptions(param, ua = '') {
  const off = param === '0';
  const o = param !== null && param !== undefined && param !== '' && !off && isFinite(Number(param)) ? Number(param) : null;
  return { off, override: o, quest: /OculusBrowser|Quest/i.test(ua) };
}

// the settings of one source material, or null when it is not foliage
export function foliageOf(mat) {
  const w = mat && mat.userData && mat.userData.wsWind;
  if (w === false) return null;                                  // noWindFor(): a merged mesh's copy
  if (w && typeof w === 'object') return { amplitude_m: Number(w.amplitude_m ?? WIND_DEFAULTS.amplitude_m), speed: Number(w.speed ?? WIND_DEFAULTS.speed) };
  if (w === true || (mat && /^MI_Imp_/.test(mat.name || ''))) return { ...WIND_DEFAULTS };
  return null;
}

// foliage for the LIGHTING (lightmap.js: leaf translucency), whatever the sway: a merged mesh's wind-free copy
// (wsWind false) is still a plant
export function isFoliage(mat) {
  if (!mat) return false;
  const w = mat.userData && mat.userData.wsWind;
  return w === false || w === true || (!!w && typeof w === 'object') || /^MI_Imp_/.test(mat.name || '');
}

// merge_static.mjs puts extras.wsSources on a merged mesh (GLTFLoader: the mesh's or its group's userData). Such a mesh has
// one origin for many plants (a cell's corner, or the world's), so a height above it means nothing: it must not sway.
export function isMergedMesh(mesh) {
  const has = o => !!(o && o.userData && o.userData.wsSources);
  return has(mesh) || has(mesh && mesh.parent);
}
// the source material to build a mesh's material from: a merged mesh gets a wind-free copy of a foliage material (one per
// source, shared by every merged mesh using it, so later re-makes from entry.src keep it); anything else, the source itself
const noWind = new Map();
export function noWindFor(src, mesh) {
  if (!src || !isMergedMesh(mesh) || !foliageOf(src)) return src;
  if (!noWind.has(src)) { const c = src.clone(); c.userData = { ...c.userData, wsWind: false }; noWind.set(src, c); }
  return noWind.get(src);
}

const state = { off: false, override: null, quest: false, time: { value: 0 }, count: 0 };
export function configureWind(opts) { Object.assign(state, { off: !!opts.off, override: opts.override ?? null, quest: !!opts.quest }); }
export function updateWind(seconds) { state.time.value = seconds; }
export function windMaterialCount() { return state.count; }

const VERT_DECL = 'uniform float uWsWindT;\nuniform float uWsWindAmp;\nuniform float uWsWindSpeed;\nuniform float uWsWindRef;';
const VERT_MAIN = `
{
  mat4 wsWM = modelMatrix;
#ifdef USE_INSTANCING
  wsWM = wsWM * instanceMatrix;
#endif
  vec3 wsWO = wsWM[ 3 ].xyz;
  float wsWH = ( wsWM * vec4( transformed, 1.0 ) ).y - wsWO.y;
  float wsWW = clamp( wsWH / uWsWindRef, 0.0, 1.0 );
  wsWW *= wsWW;
  float wsWP = wsWO.x * 0.83 + wsWO.z * 1.17;
  float wsWt = uWsWindT * uWsWindSpeed;
  float wsWS = sin( wsWt * 2.1 + wsWP ) + 0.5 * sin( wsWt * 3.7 + wsWP * 1.9 + 1.3 );
  vec3 wsWD = vec3( 0.92, 0.0, 0.38 ) * ( wsWS / 1.5 * wsWW * uWsWindAmp );
  mvPosition.xyz += ( viewMatrix * vec4( wsWD, 0.0 ) ).xyz;
  gl_Position = projectionMatrix * mvPosition;
}`;

// called by lightmap.js makeMaterial on the finished clone `c` (src = the glTF material it was made from);
// no-op for non-foliage, ?wind=0 and a zero amplitude. Chains onBeforeCompile and the program cache key.
export function applyWind(c, src) {
  if (state.off) return;
  const f = foliageOf(src);
  if (!f) return;
  const amp = windAmplitude(state.override ?? f.amplitude_m, { quest: state.quest });
  if (amp <= 0) return;
  const u = { uWsWindT: state.time, uWsWindAmp: { value: amp }, uWsWindSpeed: { value: f.speed > 0 ? f.speed : 1 }, uWsWindRef: { value: WIND_REF_M } };
  const prev = c.onBeforeCompile, prevKey = c.customProgramCacheKey;
  c.onBeforeCompile = function (shader, renderer) {
    if (prev) prev.call(this, shader, renderer);
    Object.assign(shader.uniforms, u);
    shader.vertexShader = shader.vertexShader
      .replace('#include <common>', '#include <common>\n' + VERT_DECL)
      .replace('#include <project_vertex>', '#include <project_vertex>' + VERT_MAIN);
  };
  c.customProgramCacheKey = () => (prevKey ? prevKey.call(c) : '') + '-wind';
  state.count++;
}
