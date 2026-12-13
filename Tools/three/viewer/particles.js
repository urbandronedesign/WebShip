// Particle effects (Phase 2, F1-2): the Twinmotion effect anchors of <Project>/WebShip/effects.json
// (Plugins/WebShip/Content/Python/webship/effects.py, glTF metres) drawn without Unreal. One system per entry (plus
// a splash / mist system for the water types), each ONE InstancedBufferGeometry quad batch + a ShaderMaterial that
// simulates on the GPU from time alone: per instance only a seed, a birth phase, a lifetime, an origin and a launch
// velocity, written once at load. Each frame the CPU sets uniforms (time, camera, light flicker) and, per system, a
// LOD state; never a particle. No file = no effects (createParticles resolves null); ?fx=0 disables; ?fx=rain|snow
// adds the scene-wide weather (Twinmotion keeps it in the scene settings, not as an actor: nothing exports it yet).
// Frame: local +X = the anchor's forward (UE's actor X); rotation_yaw turns it about +Y, right-handed (effects.py
// negates UE's left-handed yaw), applied as the mesh's rotation.y so gravity stays world -Y.
// Lit (alpha) particles take the probe irradiance SH at the emitter (probes.js irradianceAt, evaluated once); the
// emissive ones (fire, candle) are additive and light the room through a small pool of flickering PointLights.
// WebGLRenderer only (GLSL ShaderMaterial): the WebGPU post-effects path gets no particles.
import * as THREE from 'three';
import { LOOK_UNIFORMS } from './look.js';

export const DEG = Math.PI / 180, G = 9.81;
export const LOD_NEAR = 40, LOD_FAR = 80, LOD_MARGIN = 2;      // m: half the count beyond NEAR, asleep beyond FAR
export const CAP_VR = 4000, CAP_DESKTOP = 12000;
export const LIGHTS_VR = 4, LIGHTS_DESKTOP = 8;
export const AMBIENT_K = 0.8;               // the smoke's ambient = E(up) * 0.8 / PI (see ambientFromSH)
const FULL_WITHIN = 10;                     // m: an effect closer than this gets its whole count
const MIN_COUNT = 8;                        // below this a system is not worth a draw call
const EMIT = 1.2;                           // emissive sprites, before tone mapping, at exposure 1
const FALLBACK_AMBIENT = 0.5;               // no probe SH (?irr=0, ?probes=0): a neutral grey at exposure 1
const TIME_WRAP = 1e4;                      // s: uTime stays a precise float (wraps every 2.8 h: one pop)

// ---- the type library. defaults = catalog.json's plain (non-card) entry of the type (tests/particles.test.mjs keeps
// them equal); quest = its "quest"."max_particles" (desktop: twice that). motion = the vertex shader branch.
export const TYPES = {
  fire:      { motion: 'flame',   blend: 'add',   sprite: 'fire',   life: [0.45, 0.8], quest: 120, scale: [0.45, 0.12], opacity: 0.55, emissive: true,
               defaults: { size_m: 0.4, rate: 60, speed: 1.2, colour: [1.0, 0.45, 0.1], light: { colour: [1.0, 0.55, 0.2], intensity_cd: 40, flicker: 0.35 }, sprite: 'fire_a' } },
  candle:    { motion: 'flame',   blend: 'add',   sprite: 'fire',   life: [0.25, 0.4], quest: 20, scale: [0.5, 0.2], opacity: 0.7, emissive: true,
               defaults: { size_m: 0.05, rate: 8, speed: 0.3, colour: [1.0, 0.7, 0.3], light: { colour: [1.0, 0.65, 0.3], intensity_cd: 6, flicker: 0.2 }, sprite: 'candle_a' } },
  smoke:     { motion: 'plume',   blend: 'alpha', sprite: 'wisp',   life: [4, 7], quest: 80, scale: [0.15, 0.6], opacity: 0.35, lit: true,
               defaults: { size_m: 2.0, rate: 25, speed: 0.8, colour: [0.45, 0.45, 0.47], light: null, sprite: 'smoke_a' } },
  steam:     { motion: 'plume',   blend: 'alpha', sprite: 'wisp',   life: [1.5, 3], quest: 60, scale: [0.1, 0.45], opacity: 0.25, lit: true,
               defaults: { size_m: 1.0, rate: 30, speed: 0.6, colour: [0.92, 0.94, 0.96], light: null, sprite: 'steam_a' } },
  water_jet: { motion: 'jet',     blend: 'alpha', sprite: 'drop',   quest: 250, scale: [0.03, 0.04], opacity: 0.6, lit: true, arcs: 1, pitch: 50, sub: 'splash',
               defaults: { size_m: 1.2, rate: 500, speed: 6.0, colour: [0.9, 0.95, 1.0], light: null, sprite: 'water_drop_a' } },
  fountain:  { motion: 'jet',     blend: 'alpha', sprite: 'drop',   quest: 300, scale: [0.03, 0.04], opacity: 0.6, lit: true, arcs: 6, pitch: 75, sub: 'splash',
               defaults: { size_m: 1.5, rate: 600, speed: 5.0, colour: [0.9, 0.95, 1.0], light: null, sprite: 'water_drop_a' } },
  waterfall: { motion: 'fall',    blend: 'alpha', sprite: 'drop',   quest: 400, scale: [0.05, 0.07], opacity: 0.5, lit: true, sub: 'mist',
               defaults: { size_m: 2.5, rate: 900, speed: 4.0, colour: [0.85, 0.92, 1.0], light: null, sprite: 'water_stream_a' } },
  fog:       { motion: 'drift',   blend: 'alpha', sprite: 'wisp',   life: [10, 16], quest: 24, scale: [0.35, 0.5], opacity: 0.06, lit: true,
               defaults: { size_m: 6.0, rate: 4, speed: 0.15, colour: [0.85, 0.88, 0.92], light: null, sprite: 'fog_a' } },
  dust:      { motion: 'mote',    blend: 'alpha', sprite: 'soft',   life: [6, 10], quest: 60, scale: [0.004, 0.004], opacity: 0.5, lit: true,
               defaults: { size_m: 4.0, rate: 15, speed: 0.05, colour: [0.9, 0.85, 0.75], light: null, sprite: 'dust_a' } },
  leaves:    { motion: 'flutter', blend: 'alpha', sprite: 'leaf',   quest: 40, scale: [0.012, 0.012], opacity: 1, lit: true, warm: true,
               defaults: { size_m: 6.0, rate: 6, speed: 0.8, colour: [0.55, 0.4, 0.15], light: null, sprite: 'leaf_a' } },
  rain:      { motion: 'rain',    blend: 'add',   sprite: 'streak', quest: 500, scale: [0.0006, 0.0006], opacity: 0.35, lit: true, sceneWide: true,
               defaults: { size_m: 20.0, rate: 1500, speed: 9.0, colour: [0.8, 0.85, 0.95], light: null, sprite: 'rain_streak' } },
  snow:      { motion: 'snow',    blend: 'alpha', sprite: 'flake',  quest: 300, scale: [0.0015, 0.0015], opacity: 0.9, lit: true, sceneWide: true,
               defaults: { size_m: 20.0, rate: 400, speed: 1.0, colour: [1.0, 1.0, 1.0], light: null, sprite: 'snow_flake' } },
  confetti:  { motion: 'flutter', blend: 'alpha', sprite: 'card',   quest: 100, scale: [0.01, 0.01], opacity: 1, lit: true, confetti: true,
               defaults: { size_m: 3.0, rate: 80, speed: 3.0, colour: [1.0, 0.8, 0.3], light: null, sprite: 'confetti_a' } },
};
// the second burst system of the water types (a share of the effect's count)
export const SUBS = {
  splash: { motion: 'splash', blend: 'alpha', sprite: 'drop', life: [0.35, 0.6], scale: [0.025, 0.02], opacity: 0.5, lit: true, share: 0.25 },
  mist:   { motion: 'plume',  blend: 'alpha', sprite: 'wisp', life: [2, 3.5], scale: [0.25, 0.6], opacity: 0.08, lit: true, share: 0.2 },
};
export const MOTIONS = ['flame', 'plume', 'jet', 'fall', 'drift', 'mote', 'flutter', 'rain', 'snow', 'splash'];

// ---- pure parts (tests/particles.test.mjs)

export const maxFor = (type, isVR) => TYPES[type] ? TYPES[type].quest * (isVR ? 1 : 2) : 0;

const vec3ok = v => Array.isArray(v) && v.length === 3 && v.every(Number.isFinite);

// effects.json -> clean effects: known types, finite positions; params = the type's defaults under the file's own
// (a card fire keeps its smaller size); a null "light" in the file stays null (no light)
export function parseEffects(json) {
  const list = json && Array.isArray(json.effects) ? json.effects : [];
  const out = [];
  for (const e of list) {
    const t = e && TYPES[e.type];
    if (!t || !vec3ok(e.position)) continue;
    const params = { ...t.defaults, ...(e.params && typeof e.params === 'object' ? e.params : {}) };
    if (!(params.size_m > 0)) params.size_m = t.defaults.size_m;
    if (!(params.speed > 0)) params.speed = t.defaults.speed;
    if (!vec3ok(params.colour)) params.colour = t.defaults.colour;
    out.push({ type: e.type, name: String(e.name || e.type), position: e.position.slice(),
               yaw: Number.isFinite(e.rotation_yaw) ? e.rotation_yaw : 0,
               scale: e.scale > 0 ? e.scale : 1, params });
  }
  return out;
}

// ?fx= -> the scene-wide weather effects it asks for ('rain', 'snow', 'rain,snow'); '0' is handled by the caller
export function weatherFromParam(fx) {
  return String(fx || '').split(',').map(s => s.trim()).filter(s => TYPES[s] && TYPES[s].sceneWide)
    .map(type => ({ type, name: type, position: [0, 0, 0], yaw: 0, scale: 1, params: { ...TYPES[type].defaults } }));
}

// rotation by `deg` about +Y, right-handed (three's Euler(0, deg, 0)): +X goes to (cos, 0, -sin)
export function applyYaw(v, deg) {
  const c = Math.cos(deg * DEG), s = Math.sin(deg * DEG);
  return [c * v[0] + s * v[2], v[1], -s * v[0] + c * v[2]];
}
export const forwardOf = deg => applyYaw([1, 0, 0], deg);

// ballistic point at time t from `origin` with launch velocity `vel` (m, m/s), gravity g down +Y
export const jetPoint = (origin, vel, t, g = G) =>
  [origin[0] + vel[0] * t, origin[1] + vel[1] * t - 0.5 * g * t * t, origin[2] + vel[2] * t];
// when and where the jet reaches `drop` metres below its origin (the ground plane = emitter height - size_m)
export function jetLanding(origin, vel, drop, g = G) {
  const t = (vel[1] + Math.sqrt(vel[1] * vel[1] + 2 * g * Math.max(0, drop))) / g;
  return { t, point: jetPoint(origin, vel, t, g) };
}
// launch velocity (local frame: forward +X) of arc k of n: n = 1 straight ahead, else evenly around +Y
export function arcVelocity(speed, pitchDeg, k = 0, n = 1) {
  const a = n > 1 ? (k / n) * 2 * Math.PI : 0, p = pitchDeg * DEG;
  return applyYaw([speed * Math.cos(p), speed * Math.sin(p), 0], a / DEG);
}

// the global cap shared by distance to the camera at load: an effect within FULL_WITHIN m wants its whole max,
// farther 1 / (d / FULL_WITHIN) of it (scene-wide: distance 0); over the cap everybody is scaled down, so the sum
// never passes the cap and a farther effect never gets more than a nearer one of the same type.
// items: [{ max, distance }] -> counts (same order)
export function distributeBudget(items, cap) {
  const want = items.map(it => {
    const w = 1 / Math.max(1, (it.distance || 0) / FULL_WITHIN);
    return Math.min(it.max, Math.max(Math.min(MIN_COUNT, it.max), Math.round(it.max * w)));
  });
  const total = want.reduce((a, b) => a + b, 0);
  if (total <= cap) return want;
  const k = cap / total;
  return want.map(n => Math.floor(n * k));
}

// LOD with a hysteresis band (no flicker at the boundary): 'full' / 'half' / 'sleep'; scene-wide is always 'full'
export function createLod({ near = LOD_NEAR, far = LOD_FAR, margin = LOD_MARGIN, sceneWide = false } = {}) {
  let state = null;
  const plain = d => (d > far ? 'sleep' : d > near ? 'half' : 'full');
  return {
    get state() { return state; },
    step(d) {
      if (sceneWide) return (state = 'full');
      if (state === null) return (state = plain(d));
      const farther = plain(d - margin), nearer = plain(d + margin);   // still true a margin nearer / farther
      const rank = { full: 0, half: 1, sleep: 2 };
      if (rank[farther] > rank[state]) state = farther;          // past this state's far edge by the margin
      else if (rank[nearer] < rank[state]) state = nearer;       // inside its near edge by the margin
      return state;
    },
  };
}
export const lodCount = (n, state) => (state === 'sleep' ? 0 : state === 'half' ? Math.ceil(n / 2) : n);

// fire light flicker in [1 - amount, 1]: three incommensurate sines around 8-12 Hz, per light phase
export function flicker(t, amount, phase = 0) {
  const n = Math.sin(2 * Math.PI * 8.3 * t + phase) * 0.5 + Math.sin(2 * Math.PI * 10.7 * t + 1.7 * phase) * 0.3 +
            Math.sin(2 * Math.PI * 12.1 * t + 2.9 * phase) * 0.2;            // -1..1
  return 1 - amount * (0.5 + 0.5 * n);
}

// SH irradiance -> the ambient colour of a lit particle: E at an up normal, as a Lambert surface turns it into
// radiance (E / PI, the scene materials' BRDF_Lambert), times AMBIENT_K. Negative lobes clamped.
export function ambientFromSH(sh, out = new THREE.Vector3()) {
  const c = new THREE.Vector3();
  sh.getIrradianceAt(new THREE.Vector3(0, 1, 0), c);
  return out.set(Math.max(0, c.x), Math.max(0, c.y), Math.max(0, c.z)).multiplyScalar(AMBIENT_K / Math.PI);
}

// deterministic random (mulberry32): the same file gives the same particles
export function rng(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6D2B79F5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// ---- sprites: one 512 x 256 canvas atlas, 4 x 2 cells of 128 px, drawn once (no binary assets). Off-DOM (node
// tests) there is no atlas: the shader draws a soft disc instead.
export const SPRITES = ['soft', 'wisp', 'streak', 'flake', 'leaf', 'card', 'fire', 'drop'];
const CELL = 128, COLS = 4, ROWS = 2, INSET = 2;
// uv rect of a cell (CanvasTexture flipY: v = 0 is the canvas bottom), inset 2 px against mip bleeding
export function spriteRect(name) {
  const i = Math.max(0, SPRITES.indexOf(name)), col = i % COLS, row = Math.floor(i / COLS);
  const W = CELL * COLS, H = CELL * ROWS;
  return [(col * CELL + INSET) / W, 1 - ((row + 1) * CELL - INSET) / H, (CELL - 2 * INSET) / W, (CELL - 2 * INSET) / H];
}

function makeAtlas() {
  if (typeof document === 'undefined') return null;
  const cv = document.createElement('canvas');
  cv.width = CELL * COLS; cv.height = CELL * ROWS;
  const g = cv.getContext('2d'), r = rng(7), h = CELL / 2;
  const radial = (x, y, r0, r1, stops) => {
    const gr = g.createRadialGradient(x, y, r0, x, y, r1);
    for (const [o, c] of stops) gr.addColorStop(o, c);
    return gr;
  };
  SPRITES.forEach((name, i) => {
    g.save();
    g.translate((i % COLS) * CELL + h, Math.floor(i / COLS) * CELL + h);       // cell centre
    if (name === 'soft' || name === 'drop') {
      const k = name === 'drop' ? 0.35 : 0;                                       // a droplet has a harder core
      g.fillStyle = radial(0, 0, 0, h - 4, [[0, 'rgba(255,255,255,1)'], [k || 0.01, 'rgba(255,255,255,1)'], [1, 'rgba(255,255,255,0)']]);
      g.fillRect(-h, -h, CELL, CELL);
    } else if (name === 'wisp') {
      // overlapping blobs inside a disc: a puff with an uneven edge and density, for smoke / steam / fog / mist
      for (let b = 0; b < 26; b++) {
        const a = r() * 2 * Math.PI, d = Math.sqrt(r()) * h * 0.45, s = h * (0.25 + r() * 0.3);
        const x = Math.cos(a) * d, y = Math.sin(a) * d;
        g.fillStyle = radial(x, y, 0, s, [[0, 'rgba(255,255,255,0.22)'], [1, 'rgba(255,255,255,0)']]);
        g.fillRect(x - s, y - s, 2 * s, 2 * s);
      }
      g.globalCompositeOperation = 'destination-in';                          // fade the puff out at the cell edge
      g.fillStyle = radial(0, 0, h * 0.3, h - 2, [[0, 'rgba(0,0,0,1)'], [1, 'rgba(0,0,0,0)']]);
      g.fillRect(-h, -h, CELL, CELL);
    } else if (name === 'streak') {
      const lg = g.createLinearGradient(0, -h, 0, h);
      lg.addColorStop(0, 'rgba(255,255,255,0)'); lg.addColorStop(0.6, 'rgba(255,255,255,0.8)'); lg.addColorStop(1, 'rgba(255,255,255,0)');
      g.fillStyle = lg;
      g.beginPath(); g.ellipse(0, 0, 6, h - 3, 0, 0, 2 * Math.PI); g.fill();
    } else if (name === 'flake') {
      g.strokeStyle = 'rgba(255,255,255,0.9)'; g.lineWidth = 6; g.lineCap = 'round';
      for (let k = 0; k < 6; k++) {
        g.rotate(Math.PI / 3);
        g.beginPath(); g.moveTo(0, 0); g.lineTo(0, -h * 0.8);
        g.moveTo(0, -h * 0.45); g.lineTo(-h * 0.2, -h * 0.62); g.moveTo(0, -h * 0.45); g.lineTo(h * 0.2, -h * 0.62);
        g.stroke();
      }
      g.fillStyle = radial(0, 0, 0, h * 0.4, [[0, 'rgba(255,255,255,1)'], [1, 'rgba(255,255,255,0)']]);
      g.fillRect(-h, -h, CELL, CELL);
    } else if (name === 'leaf') {
      // white-ish (the type colour tints it), a darker midrib so a leaf reads as one when it turns
      g.fillStyle = 'rgb(235,235,235)';
      g.beginPath(); g.moveTo(0, -h + 6);
      g.bezierCurveTo(h * 0.75, -h * 0.4, h * 0.6, h * 0.5, 0, h - 6);
      g.bezierCurveTo(-h * 0.6, h * 0.5, -h * 0.75, -h * 0.4, 0, -h + 6); g.fill();
      g.strokeStyle = 'rgb(150,150,150)'; g.lineWidth = 3;
      g.beginPath(); g.moveTo(0, -h + 10); g.lineTo(0, h - 4); g.stroke();
    } else if (name === 'card') {
      g.fillStyle = '#fff'; g.fillRect(-h * 0.7, -h * 0.42, h * 1.4, h * 0.84);
    } else if (name === 'fire') {
      // a soft teardrop, brighter low: stretched vertically, the core below the centre
      g.scale(0.75, 1);
      g.fillStyle = radial(0, h * 0.25, 0, h - 4, [[0, 'rgba(255,255,255,1)'], [0.3, 'rgba(255,255,255,0.7)'], [1, 'rgba(255,255,255,0)']]);
      g.fillRect(-h / 0.75, -h, CELL / 0.75, CELL);
    }
    g.restore();
  });
  const tex = new THREE.CanvasTexture(cv);
  tex.colorSpace = THREE.SRGBColorSpace;      // canvas pixels are sRGB-encoded (the leaf rib's grey); alpha stays linear
  tex.generateMipmaps = true;
  tex.minFilter = THREE.LinearMipmapLinearFilter;
  tex.anisotropy = 1;
  return tex;
}

// ---- shaders. One program per motion (#define MOTION_x); everything per particle is a function of the instance's
// randoms and its age. The per-cycle randoms (re-rolled at each rebirth) keep a looping system from repeating.
const VERT = /* glsl */`
uniform float uTime, uSize, uSpeed, uOpacity;
uniform vec2 uScale;                  // sprite size at birth / death, in units of uSize (metres for the absolute ones)
uniform vec3 uColour, uCam;
attribute vec4 aSeed;
attribute vec2 aTime;                 // birth phase 0..1, lifetime s
attribute vec3 aOrigin, aVel;         // local start offset, launch velocity (jet / fall)
varying vec2 vUv;
varying float vAlpha;
varying vec3 vTint;
float h1(float n) { return fract(sin(n) * 43758.5453123); }
vec3 h3(float n) { return vec3(h1(n), h1(n + 1.731), h1(n + 3.117)); }
vec2 disc(vec2 r) { float a = r.x * 6.2831853; return sqrt(r.y) * vec2(cos(a), sin(a)); }
// curl of a scalar stream function in the horizontal plane: a divergence-free swirl (no sink, no source)
vec2 curl(vec3 p, float t) {
  float dz = cos(p.z * 1.7 + t * 0.7) * 1.7 * sin(p.x * 1.3 - t * 0.5) + cos(p.z * 0.9 - p.y * 0.8 + t * 0.4) * 0.9;
  float dx = cos(p.x * 1.3 - t * 0.5) * 1.3 * sin(p.z * 1.7 + t * 0.7) + cos(p.x * 1.1 + p.y * 0.6 - t * 0.6) * 1.1;
  return vec2(dz, -dx) * 0.3;
}
vec3 hue(float h) { return clamp(abs(fract(h + vec3(0.0, 2.0 / 3.0, 1.0 / 3.0)) * 6.0 - 3.0) - 1.0, 0.0, 1.0); }
void main() {
  float life = aTime.y;
  float t = uTime + aTime.x * life;
  float cyc = floor(t / life);
  float age = t - cyc * life, u = age / life;
  vec3 r = h3(dot(aSeed, vec4(12.9898, 78.233, 37.719, 4.581)) + cyc * 17.13);
  vec3 p = aOrigin, vel = vec3(0.0);
  float size = mix(uScale.x, uScale.y, u) * uSize, alpha = uOpacity, rot = 0.0, tumble = 1.0;
  vec3 tint = uColour;
  bool streak = false;
#if defined(MOTION_FLAME)
  // rises to about its size, narrowing to a tip; orange -> dark red
  vec2 d = disc(r.xy) * uSize * 0.22;
  p += vec3(d.x, 0.0, d.y) * (1.0 - 0.75 * u);
  p.y += uSize * (0.8 * u + 0.4 * u * u) * (0.8 + 0.4 * r.z);
  p.xz += curl(p * 8.0 / max(uSize, 0.01), uTime * uSpeed * 3.0) * uSize * 0.15 * u;
  size *= 0.8 + 0.4 * aSeed.w;
  alpha *= smoothstep(0.0, 0.12, u) * (1.0 - u);
  tint = mix(uColour, uColour * vec3(0.35, 0.08, 0.03), smoothstep(0.2, 1.0, u));
  rot = (aSeed.x - 0.5) * 0.6;
#elif defined(MOTION_PLUME)
  // rises at uSpeed, spreads and grows, swirled by the curl field
  vec2 d = disc(r.xy) * uSize * 0.1;
  p += vec3(d.x, 0.0, d.y);
  p.y += uSpeed * age * (0.7 + 0.3 * r.z);
  p.xz += normalize(d + 1e-4) * uSize * 0.25 * sqrt(u);
  p.xz += curl(p * 0.8, uTime * 0.3) * uSize * 0.3 * u;
  size *= 0.8 + 0.4 * aSeed.w;
  alpha *= smoothstep(0.0, 0.15, u) * pow(1.0 - u, 1.5);
  rot = aSeed.x * 6.2831853 + age * (aSeed.y - 0.5) * 0.6;
#elif defined(MOTION_JET) || defined(MOTION_FALL)
  // ballistic from the nozzle (jet) or the lip's line (fall); the lifetime is the landing time (set on the CPU)
  vel = aVel + vec3(0.0, -9.81 * age, 0.0);
  p += aVel * age + vec3(0.0, -4.905 * age * age, 0.0);
  streak = true;
  alpha *= smoothstep(0.0, 0.05, u) * (1.0 - smoothstep(0.85, 1.0, u));
#elif defined(MOTION_SPLASH)
  // a burst of droplets thrown up around the landing point
  vec2 d = disc(r.xy);
  vel = vec3(d.x * 0.9, 1.2 + 1.3 * r.z, d.y * 0.9) * sqrt(uSpeed * 0.2);
  p += vel * age + vec3(0.0, -4.905 * age * age, 0.0);
  vel.y -= 9.81 * age;
  streak = true;
  alpha *= 1.0 - u;
#elif defined(MOTION_DRIFT)
  // large slow cards just above the floor, fading in and out
  vec2 d = disc(r.xy) * uSize * 0.5;
  float a = aSeed.z * 6.2831853;
  p += vec3(d.x, r.z * 0.4, d.y) + vec3(cos(a), 0.0, sin(a)) * uSpeed * age;
  alpha *= sin(3.14159265 * u);
  rot = aSeed.x * 6.2831853 + age * (aSeed.y - 0.5) * 0.1;
#elif defined(MOTION_MOTE)
  // tiny motes hanging in a box, drifting with the curl field
  p += (r - vec3(0.5, 0.0, 0.5)) * vec3(uSize, uSize * 0.5, uSize);
  p.xz += curl(p * 0.5, uTime * 0.2) * uSpeed * 4.0 * age;
  p.y += sin(age * 0.7 + aSeed.x * 6.28) * 0.1;
  size = uScale.x * uSize * (0.5 + aSeed.w);
  alpha *= sin(3.14159265 * u);
#elif defined(MOTION_FLUTTER)
  vec2 d = disc(r.xy);
  #if defined(CONFETTI)
  // thrown up at uSpeed, then fluttering down at 0.8 m/s, spreading out
  float up = uSpeed * (0.7 + 0.3 * r.z), ta = up / 6.0, apex = up * ta * 0.5;
  p.y += age < ta ? up * age - 3.0 * age * age : apex - 0.8 * (age - ta);
  p.xz += d * uSize * 0.3 * sqrt(u);
  tint = hue(aSeed.z + cyc * 0.37) * 0.85 + 0.15;
  #else
  // from uSize / 2 above the anchor down to it, swaying
  p.y += uSize * 0.5 - uSpeed * (0.8 + 0.4 * aSeed.w) * age;
  p.xz += d * uSize * 0.5;
  tint = mix(uColour, uColour * vec3(1.5, 0.9, 0.5), aSeed.z);
  #endif
  p.x += sin(age * 1.9 + aSeed.x * 6.28) * 0.3;
  p.z += cos(age * 1.3 + aSeed.y * 6.28) * 0.3;
  rot = aSeed.x * 6.2831853 + age * (aSeed.y - 0.5) * 6.0;
  tumble = cos(age * (2.0 + 4.0 * aSeed.w) + aSeed.z * 6.28);   // the card turning edge-on
  alpha *= smoothstep(0.0, 0.05, u) * (1.0 - smoothstep(0.9, 1.0, u));
#elif defined(MOTION_RAIN) || defined(MOTION_SNOW)
  // scene-wide: world-anchored positions wrapped into a uSize box column around the camera (moving with the camera
  // would drag the rain along); falling continuously, no cycles. The mesh sits at the world origin.
  float D = uSize, H = 12.0;
  #if defined(MOTION_RAIN)
  float fall = uSpeed;
  #else
  float fall = uSpeed * (0.7 + 0.6 * aSeed.w);
  #endif
  vec3 w = vec3(aSeed.x * D, aSeed.z * H - fall * uTime, aSeed.y * D);
  #if defined(MOTION_SNOW)
  w.x += sin(uTime * 0.8 + aSeed.w * 6.28) * 0.4;
  w.z += cos(uTime * 0.6 + aSeed.x * 6.28) * 0.4;
  #endif
  vec3 lo = uCam - vec3(D * 0.5, 4.0, D * 0.5);
  p = lo + mod(w - lo, vec3(D, H, D));
  float rad = length(p.xz - uCam.xz);
  alpha *= 1.0 - smoothstep(D * 0.35, D * 0.5, rad);              // no visible wrap at the column's edge
  #if defined(MOTION_RAIN)
  vel = vec3(0.0, -fall, 0.0);
  streak = true;
  #else
  size *= 0.6 + 0.8 * aSeed.w;
  rot = aSeed.x * 6.2831853 + uTime * (aSeed.y - 0.5);
  #endif
#endif
  vec4 mv = modelViewMatrix * vec4(p, 1.0);
  vec2 c = position.xy;
  if (streak) {
    // stretched along the screen-space velocity: 30 ms of motion blur
    vec2 sv = (modelViewMatrix * vec4(vel, 0.0)).xy;
    float l = length(sv);
    vec2 dir = l > 1e-4 ? sv / l : vec2(0.0, 1.0);
    mv.xy += vec2(dir.y, -dir.x) * c.x * size + dir * c.y * (size + l * 0.03);
  } else {
    float cs = cos(rot), sn = sin(rot);
    c.x *= tumble;
    mv.xy += mat2(cs, sn, -sn, cs) * c * size;
  }
  gl_Position = projectionMatrix * mv;
  vUv = uv;
  vAlpha = alpha;
  vTint = tint;
}`;

const FRAG = /* glsl */`
uniform vec4 uRect;
uniform vec3 uLight;                  // the ambient colour (lit) or the emission scale (emissive)
#ifdef USE_ATLAS
uniform sampler2D uMap;
#endif
varying vec2 vUv;
varying float vAlpha;
varying vec3 vTint;
void main() {
#ifdef USE_ATLAS
  vec4 s = texture2D(uMap, uRect.xy + vUv * uRect.zw);
#else
  vec4 s = vec4(1.0, 1.0, 1.0, 1.0 - smoothstep(0.0, 0.5, length(vUv - 0.5)));
#endif
  float a = s.a * vAlpha;
  if (a < 0.002) discard;
  gl_FragColor = vec4(vTint * s.rgb * uLight, a);
  #include <tonemapping_fragment>
  #include <colorspace_fragment>
}`;

// ---- building

const QUAD = (() => {
  const g = new THREE.PlaneGeometry(1, 1);       // corners at +-0.5, uv 0..1
  return { position: g.attributes.position.array, uv: g.attributes.uv.array, index: g.index.array };
})();

// one system: n instances of `def` (TYPES entry or SUBS entry) for effect `e`; `inst(i, rand, seed4)` fills origin /
// vel / life where the motion needs it. Instances are ordered so that ANY prefix is spread evenly over the cycle (golden
// ratio birth phases): the 'half' LOD just draws the first half.
function buildSystem(e, def, n, atlas, inst, seed) {
  const geo = new THREE.InstancedBufferGeometry();
  geo.setIndex(Array.from(QUAD.index));
  geo.setAttribute('position', new THREE.Float32BufferAttribute(QUAD.position, 3));
  geo.setAttribute('uv', new THREE.Float32BufferAttribute(QUAD.uv, 2));
  const rand = rng(seed);
  const aSeed = new Float32Array(n * 4), aTime = new Float32Array(n * 2);
  const aOrigin = new Float32Array(n * 3), aVel = new Float32Array(n * 3);
  const life = def.life || [1, 1];
  let maxLife = 0;
  for (let i = 0; i < n; i++) {
    for (let k = 0; k < 4; k++) aSeed[i * 4 + k] = rand();
    aTime[i * 2] = (i * 0.6180339887) % 1;
    aTime[i * 2 + 1] = life[0] + (life[1] - life[0]) * rand();
    if (inst) {
      const o = inst(i, rand, aSeed.subarray(i * 4, i * 4 + 4));
      if (o.origin) aOrigin.set(o.origin, i * 3);
      if (o.vel) aVel.set(o.vel, i * 3);
      if (o.life) aTime[i * 2 + 1] = o.life;
    }
    maxLife = Math.max(maxLife, aTime[i * 2 + 1]);
  }
  geo.setAttribute('aSeed', new THREE.InstancedBufferAttribute(aSeed, 4));
  geo.setAttribute('aTime', new THREE.InstancedBufferAttribute(aTime, 2));
  geo.setAttribute('aOrigin', new THREE.InstancedBufferAttribute(aOrigin, 3));
  geo.setAttribute('aVel', new THREE.InstancedBufferAttribute(aVel, 3));
  geo.instanceCount = n;

  const size = e.params.size_m * e.scale, speed = e.params.speed;
  const defines = { ['MOTION_' + def.motion.toUpperCase()]: '' };
  if (def.confetti) defines.CONFETTI = '';
  if (atlas) defines.USE_ATLAS = '';
  const mat = new THREE.ShaderMaterial({
    vertexShader: VERT, fragmentShader: FRAG, defines,
    uniforms: {
      uTime: { value: 0 }, uSize: { value: size }, uSpeed: { value: speed }, uOpacity: { value: def.opacity },
      uScale: { value: new THREE.Vector2(...def.scale) },
      uColour: { value: new THREE.Vector3(...e.params.colour) }, uCam: { value: new THREE.Vector3() },
      uRect: { value: new THREE.Vector4(...spriteRect(def.sprite)) }, uLight: { value: new THREE.Vector3(1, 1, 1) },
      uMap: { value: atlas },
      ...LOOK_UNIFORMS,                         // the Blender look's LUT (look.js): <tonemapping_fragment> reads it
    },
    transparent: true, depthWrite: false, depthTest: true,
    blending: def.blend === 'add' ? THREE.AdditiveBlending : THREE.NormalBlending,
  });
  const mesh = new THREE.Mesh(geo, mat);
  mesh.name = `fx_${e.type}_${def.motion}`;
  mesh.raycast = () => {};                      // never a teleport / grab target
  if (def.sceneWide) mesh.frustumCulled = false;
  else {
    // the shader moves the vertices: a generous sphere around everything this system can reach
    const reach = size * 2 + speed * maxLife + (def.motion === 'jet' || def.motion === 'fall' ? size : 0);
    geo.boundingSphere = new THREE.Sphere(new THREE.Vector3(), reach + 1);
    mesh.position.set(...e.position);
    mesh.rotation.y = e.yaw * DEG;
  }
  mesh.renderOrder = 10;
  return { mesh, n, def, lod: createLod({ sceneWide: !!def.sceneWide }) };
}

// every system of one effect with `n` particles in all: the main one and its splash / mist
export function buildEffect(e, n, atlas = null, seed = 1) {
  const t = TYPES[e.type], size = e.params.size_m * e.scale, speed = e.params.speed;
  const sub = t.sub && SUBS[t.sub];
  const nSub = sub ? Math.floor(n * sub.share) : 0, nMain = n - nSub;
  const out = [];
  if (t.motion === 'jet') {
    // arcs fixed per instance (jitter included) so the lifetime can be the exact landing time at drop = size
    const landings = [];
    out.push(buildSystem(e, t, nMain, atlas, (i, rand) => {
      const k = i % t.arcs;
      const v = arcVelocity(speed * (0.95 + 0.1 * rand()), t.pitch + (rand() - 0.5) * 6, k, t.arcs);
      const sp = applyYaw(v, (rand() - 0.5) * 4);
      const land = jetLanding([0, 0, 0], sp, size);
      if (i < t.arcs) landings[k] = land.point;
      return { vel: sp, life: land.t };
    }, seed));
    if (nSub >= MIN_COUNT / 2) out.push(buildSystem(e, sub, nSub, atlas, i => ({ origin: landings[i % t.arcs] }), seed + 101));
  } else if (t.motion === 'fall') {
    // the lip: a line of size_m along local Z, the water leaving it forward (+X) and falling size_m
    let mid = 0;
    out.push(buildSystem(e, t, nMain, atlas, (i, rand) => {
      const vel = [speed * 0.25 * (0.8 + 0.4 * rand()), (rand() - 0.5) * 0.2, (rand() - 0.5) * 0.1];
      const land = jetLanding([0, 0, 0], vel, size);
      mid += land.point[0] / nMain;
      return { origin: [0, 0, (rand() - 0.5) * size], vel, life: land.t };
    }, seed));
    if (nSub >= MIN_COUNT / 2) {
      out.push(buildSystem(e, sub, nSub, atlas, (i, rand) => ({ origin: [mid, -size, (rand() - 0.5) * size] }), seed + 101));
      out[out.length - 1].mesh.material.uniforms.uSpeed.value = 0.25;        // mist creeps up slowly
      out[out.length - 1].mesh.material.uniforms.uSize.value = Math.max(1, size * 0.8);
    }
  } else {
    const life = t.motion === 'flutter' && !t.confetti
      ? (i, rand, sd) => ({ life: (size * 0.5) / (speed * (0.8 + 0.4 * sd[3])) })  // the fall from size / 2 (shader: aSeed.w)
      : t.confetti ? () => {
        const up = speed, ta = up / 6;
        return { life: ta + (up * ta * 0.5) / 0.8 };                              // up, then down to the anchor
      } : null;
    out.push(buildSystem(e, t, n, atlas, life, seed));
  }
  return out;
}

// ---- the viewer entry point

// { scene, renderer, camera, irradianceAt (probes.js field, or null), isVR, budget, fx (the ?fx= value) }
// -> null (no effects) or { systems, update(dt), dispose(), summary }
export async function createParticles({ scene, renderer, camera, irradianceAt = null, isVR = false, budget, fx = null } = {}) {
  if (fx === '0') return null;
  if (!renderer || renderer.isWebGPURenderer) { console.log('[webship] particles: WebGLRenderer only (none with ?post=)'); return null; }
  let effects = [];
  try {
    const r = await fetch('scene/effects.json');
    if (r.ok) effects = parseEffects(await r.json());
  } catch (err) { console.warn('[webship] effects.json unreadable', err); }
  effects.push(...weatherFromParam(fx));
  if (!effects.length) return null;

  const cap = Number.isFinite(budget) && budget > 0 ? budget : isVR ? CAP_VR : CAP_DESKTOP;
  const camPos = camera.getWorldPosition(new THREE.Vector3());
  const dist = e => (TYPES[e.type].sceneWide ? 0 : camPos.distanceTo(new THREE.Vector3(...e.position)));
  const counts = distributeBudget(effects.map(e => ({ max: maxFor(e.type, isVR), distance: dist(e) })), cap);
  const atlas = makeAtlas();

  const systems = [], sh = new THREE.SphericalHarmonics3(), amb = new THREE.Vector3();
  const ambientAt = p => {
    if (!irradianceAt) return null;
    irradianceAt(p, sh);
    ambientFromSH(sh, amb);
    return amb.lengthSq() > 0 ? amb.clone() : null;     // an empty field (no probe SH): the fallback grey
  };
  effects.forEach((e, k) => {
    if (counts[k] < MIN_COUNT / 2) return;
    const t = TYPES[e.type];
    const ambient = t.sceneWide ? null : ambientAt(new THREE.Vector3(...e.position));
    for (const s of buildEffect(e, counts[k], atlas, 1 + k * 7919)) {
      s.effect = e; s.ambient = ambient; s.emissive = !!s.def.emissive;
      scene.add(s.mesh);
      systems.push(s);
    }
  });

  // fire lights: a fixed pool (the light count never changes, so no material recompiles), moved to the fires
  // nearest the camera twice a second
  const fires = effects.filter(e => TYPES[e.type].emissive && e.params.light);
  const lights = [];
  for (let i = 0; i < Math.min(fires.length, isVR ? LIGHTS_VR : LIGHTS_DESKTOP); i++) {
    const l = new THREE.PointLight(0xffffff, 0, 3, 2);
    l.name = 'fx_fire_light';
    l.castShadow = false;
    scene.add(l);
    lights.push({ light: l, fire: null, phase: i * 2.39 });
  }
  const place = () => {
    const near = fires.map(f => ({ f, d: camPos.distanceTo(new THREE.Vector3(...f.position)) })).sort((a, b) => a.d - b.d);
    lights.forEach((L, i) => {
      const f = near[i].f;
      if (L.fire === f) return;
      L.fire = f;
      const lp = f.params.light, size = f.params.size_m * f.scale;
      L.light.color.setRGB(...(vec3ok(lp.colour) ? lp.colour : f.params.colour));
      L.light.distance = lp.range > 0 ? lp.range : 3;
      L.base = lp.intensity_cd > 0 ? lp.intensity_cd : 10;
      L.amount = Number.isFinite(lp.flicker) ? lp.flicker : 0.3;
      L.light.position.set(f.position[0], f.position[1] + size * 0.4, f.position[2]);
    });
  };
  place();

  const byType = {};
  for (const s of systems) byType[s.effect.type] = (byType[s.effect.type] || 0) + s.n;
  const total = systems.reduce((a, s) => a + s.n, 0);
  const summary = `${effects.length} effects, ${systems.length} systems, ${total} particles (cap ${cap}), ${lights.length} fire lights`;
  console.log(`[webship] particles: ${summary}`, byType);

  let time = 0, lastPlace = 0, lastAmb = -1;
  const p = new THREE.Vector3();
  return {
    systems, lights, summary, byType,
    update(dt) {
      time = (time + dt) % TIME_WRAP;
      camera.getWorldPosition(camPos);
      const expo = renderer.toneMappingExposure || 1;
      // the scene-wide weather is lit where the visitor is: re-read the probes once a second
      let wideAmb = null;
      if (time - lastAmb > 1 || time < lastAmb) { lastAmb = time; wideAmb = ambientAt(camPos) || false; }
      for (const s of systems) {
        const u = s.mesh.material.uniforms;
        u.uTime.value = time;
        if (s.def.sceneWide) {
          u.uCam.value.copy(camPos);
          if (wideAmb !== null) s.ambient = wideAmb || null;
        }
        // lit: the probe ambient (already in scene units, as the meshes see it); emissive: a fixed screen brightness
        if (s.emissive) u.uLight.value.setScalar(EMIT / expo);
        else if (s.ambient) u.uLight.value.copy(s.ambient);
        else u.uLight.value.setScalar(FALLBACK_AMBIENT / expo);
        const state = s.lod.step(s.def.sceneWide ? 0 : s.mesh.getWorldPosition(p).distanceTo(camPos));
        s.mesh.visible = state !== 'sleep';
        s.mesh.geometry.instanceCount = Math.max(1, lodCount(s.n, state));
      }
      if (time - lastPlace > 0.5 || time < lastPlace) { lastPlace = time; place(); }
      for (const L of lights) L.light.intensity = L.base * flicker(time, L.amount, L.phase);
    },
    dispose() {
      for (const s of systems) { scene.remove(s.mesh); s.mesh.geometry.dispose(); s.mesh.material.dispose(); }
      for (const L of lights) { scene.remove(L.light); L.light.dispose(); }
      if (atlas) atlas.dispose();
      systems.length = 0; lights.length = 0;
    },
  };
}
