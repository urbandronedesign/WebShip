// WebShip collision viewer: walks a capsule over <Project>/WebShip/three/collision.glb (made by
// Tools/editor/ws_collision.py) so the collision can be checked before a splat or a glTF scene goes on top.
// Frame: glTF, metres, Y up (UE (X, Z, Y) / 100). Served by Tools/three/serve.py (/scene/* = the project's files).
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { PointerLockControls } from 'three/addons/controls/PointerLockControls.js';
import { MeshBVH, acceleratedRaycast } from 'three-mesh-bvh';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';
import { KTX2Loader } from 'three/addons/loaders/KTX2Loader.js';
import { HDRLoader } from 'three/addons/loaders/HDRLoader.js';
import { GroundedSkybox } from 'three/addons/objects/GroundedSkybox.js';
import { MeshoptDecoder } from 'three/addons/libs/meshopt_decoder.module.js';
import { createWalker, teleportTarget, HEIGHT, WALK, RUN } from './physics.js';
import { applyEpicLightmaps, makeMaterial, setUnlitSun, setUnlitFill, setSpecOcclusion, setGlassHook, LM_OPTS, FILL, setProbeNormUniforms, setSpecAAUniforms, setShSpecUniforms, setSunMaskUniforms } from './lightmap.js';
import { PROBE_NORM, probeNormOptions, SPEC_AA, specAAOptions, SH_SPEC, shSpecOptions, lmDirParam, SUN_MASK, sunMaskOptions, sunNearBox } from './lightmap_decode.js';
import { BICUBIC } from './lightmap_bicubic.js';
import { loadProbes, loadBlenderProbes, loadBakedProbes, captureProbes, recaptureProbes, useProbes, probePicker, autoProbes, probeSizeFor } from './reflections.js';
import { probeSH, createIrradianceField, attachIrradiance, reevaluateIrradiance, clearIrradiance, calibrateProbeNorm, BAKED_NORM } from './probes.js';
import { addMirrors } from './mirrors.js';
import { addUnbakedLights, kelvinToRGB } from './lights.js';
import { createGrab } from './grab.js';
import { createContactShadows } from './contact_shadow.js';
import { configureWind, updateWind, windOptions, windMaterialCount, isFoliage, isMergedMesh } from './wind.js';
import { createVariants } from './variants.js';
import { takeLibrary } from './material_library.js';
import { loadLightLayers, initialScenario, scenarioSuns } from './light_layers.js';
import { bakeCollider } from './collision_load.js';
import { shadowReserve, scenarioLights, lightsOn, exposureFactor, scenarioStart, refreshProbes } from './light_layers_plan.js';
import { installLod, shadowState } from './lod.js';
import { createXR } from './xr.js';
import { A2C, a2cWanted, guardShadowPass, LEAF_VAR_OPTS, leafVarOptions, addLeafDepth } from './foliage.js';
import { PLANT_AMB_OPTS, plantAmbOptions, computePlantVisibility, FLOOR_SUN } from './plant_ambient.js';
import { CANOPY_OPTS, canopyOptions, addCanopyToScene } from './canopy.js';
import { installVegetation, impostorOptions, clustersOptions } from './impostors.js';
import { foliageTier, grassThinOptions } from './grass_thin.js';
import { createOverdraw, overdrawMode, drawSplit } from './overdraw.js';
import { createTour } from './tour.js';
import { menuHint } from './menu_hint.js';
import { createTouch, dragLook, viewFov } from './touch.js';
import { loadCredits, creditsPage } from './credits.js';
import { backdropParams, makeBackdrop, syncBackdrop, BACKDROP_RES } from './backdrop.js';
import { createQuality, chooseTier } from './quality.js';
import { createLoading } from './loading.js';
import { createParticles } from './particles.js';
import { createAudio } from './audio.js';
import { applyMaterialFeatures } from './material_features.js';
import { createGlass, presetsOrDefault, presetFromParam } from './glass.js';
import { createPhoto, VR_SIZE } from './photo.js';
import { loadLook, installLook, lookMode } from './look.js';
import { SSR_OPTS, ssrOptions, ssrRoughParam, createSSR } from './ssr.js';
import { GLASS_OPTS, transparentSortFor } from './transparency.js';
import { decodePose } from './pose.js';
import { VEG, vegOptions, loadVegetation, prepareVegetation } from './vegetation.js';
import { NATIVE_PATHS, PAGE_FEATURES, XR_OPTIONAL_FEATURES, nativeUa, nativeControllerProfiles } from './native.js';
import { VRButton } from 'three/addons/webxr/VRButton.js';

THREE.Mesh.prototype.raycast = acceleratedRaycast;

// native app build (Tools/three/native: webxr-to-native, no browser): set by the bundle's banner. Everything is
// bundled (no CDN), and there's no HTML drawn, so VR starts at launch through offerSession instead of the button.
// native.js: everything else the app must do differently to look like the Quest Browser (and why).
const NATIVE = !!globalThis.WS_NATIVE;
const BASIS_PATH = NATIVE ? NATIVE_PATHS.basis : 'https://cdn.jsdelivr.net/npm/three@0.186.1/examples/jsm/libs/basis/';

const hud = document.getElementById('hud');
const loading = createLoading();      // overlay + byte progress (loading.js)
const cross = document.getElementById('cross');
const params = new URLSearchParams(location.search);
// foliage wind sway (wind.js): ?wind=0 off, ?wind=<metres> amplitude; configured before any material is made (lightmap.js)
configureWind({ ...windOptions(params.get('wind'), navigator.userAgent), ...(NATIVE ? { quest: true } : {}) });
// visitor mode by default (no debug HUD, short help); ?debug=1 or the ` key shows the developer info
let DEBUG = params.has('debug') && params.get('debug') !== '0';
document.body.classList.toggle('debug', DEBUG);
const helpEl = document.getElementById('help'), toastEl = document.getElementById('toast');
if (innerWidth < 700) helpEl.open = false;
// ?post=gtao|ssgi: WebGPURenderer + screen-space effects (post.js); default: WebGLRenderer (also the WebXR path)
const postKinds = new Set((params.get('post') || '').split(',').filter(k => ['gtao', 'ssgi', 'ssr'].includes(k)));
const post = postKinds.size ? postKinds : null;
let WGPU = null, renderer;
if (post) {
  WGPU = await import('three/webgpu');
  renderer = new WGPU.WebGPURenderer({ antialias: false });   // TRAA does the anti-aliasing
  await renderer.init();
  renderer.setPixelRatio(1);                                  // the effects cost per pixel
  window.__backend = renderer.backend.isWebGPUBackend ? 'WebGPU' : 'WebGL2 (WebGPURenderer fallback)';
} else {
  // multiviewStereo: one pass for both eyes in WebXR (OCULUS_multiview on Quest); antialias = MSAA in the XR layer
  renderer = new THREE.WebGLRenderer({ antialias: true, multiviewStereo: true });
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
}
renderer.setSize(innerWidth, innerHeight);
renderer.localClippingEnabled = true;
// the GPU's name (WEBGL_debug_renderer_info; '' under WebGPU) and the user agent every device test below reads: the
// browser's own, or in the native app the host's with the headset it really is (native.js nativeUa: Quest 2 vs 3)
let GPU = '';
if (!WGPU) try { const gl = renderer.getContext(), x = gl.getExtension('WEBGL_debug_renderer_info'); GPU = x ? gl.getParameter(x.UNMASKED_RENDERER_WEBGL) : ''; } catch { /* optional */ }
const UA = NATIVE ? nativeUa(navigator.userAgent, GPU) : navigator.userAgent;
// screen-space reflections (ssr.js): ?ssr=0|1 (default: on for the desktop tier, off for the Quest tier = a headset,
// phone or software renderer, ?tier= forces it), ?ssrq=half|full; decided before any material is made (lightmap.js).
// ?glass=old: the glass as before (transparency.js). Both WebGL only (?post= has its own SSR).
// ?glassmarker=0: ignore the export's glass marker (extras.webship_glass) and draw its glass by the heuristics (a
// before / after on one export; ?glass=old ignores it too)
GLASS_OPTS.old = params.get('glass') === 'old';
GLASS_OPTS.marker = params.get('glassmarker') !== '0';
// ?glasscycles=0: a Blender scene's glass by the marker's UE look instead of Cycles' response (transparency.js glassResponse)
GLASS_OPTS.cycles = params.get('glasscycles') !== '0';
GLASS_OPTS.blend = params.get('glasscycles') === 'blend';
if (Number(params.get('glassm2')) >= 0 && params.get('glassm2') !== null) GLASS_OPTS.minM2 = Number(params.get('glassm2'));
// ?glasslinearres=<0.25..1>: the transmission pass's resolution (three's transmissionResolutionScale), for its cost
if (!WGPU && Number(params.get('glasslinearres')) > 0) renderer.transmissionResolutionScale = Math.min(1, Math.max(0.25, Number(params.get('glasslinearres'))));
// the DEVICE's tier (a headset, phone or software renderer = quest; ?tier= forces it): SSR below, the reflection probes'
// cube size and which of a Blender probe's panoramas is loaded (L5)
const DEVICE_TIER = foliageTier({ ua: UA, gpu: GPU, query: params.get('tier'), native: NATIVE,
  coarse: typeof matchMedia === 'function' && matchMedia('(pointer: coarse)').matches });
if (!WGPU) {
  const tier0 = DEVICE_TIER;
  // Cycles glass composited in scene-linear light (transparency.js GLASS_CYCLES_GLSL, WS_GLASS_LINEAR:
  // three's transmission pass, one more opaque render) on both tiers: the owner kept it on Quest (2026-12-15) for Vol3's
  // pendants (-1.0 / -1.6 stops blended, +0.3 / -0.3 linear) at its cost (draw calls x2, Pavilion Quest tier 1.6 -> 3.2 ms
  // on the RTX); ?glasslinear=0 gives the blended UE look back, ?glasslinearres=0.5 halves the pass
  GLASS_OPTS.linear = params.get('glasslinear') ? params.get('glasslinear') !== '0' : true;
  const o = ssrOptions(params.get('ssr'), params.get('ssrq'), { tier: tier0 });
  Object.assign(SSR_OPTS, { on: o.on, half: o.half, roughBaked: ssrRoughParam(params.get('ssrbaked')) });
  console.log(`[webship] screen-space reflections ${o.on ? `on (${o.half ? 'half' : 'full'})` : 'off'}: ${o.why}`);
}
// the tone curve of the lit view (LIT_TM): ACES (UE's filmic tone curve is ACES-like) for Twinmotion / Unreal scenes; a
// Blender scene's export carries look.json + look_lut.png (look.js, Docs/PLAN_BLENDER_BAKE.md L1): Blender's own display
// chain as three's CustomToneMapping, at Blender's fixed exposure (look.json exposure_scale = 2^exposure / per_watt).
// ?look=aces keeps ACES on a Blender scene. The WebGPU path (?post=) applies the look in post.js (NoToneMapping here).
let LOOK = null;
if (lookMode(params.get('look'), true) === 'blender') {
  try { LOOK = await loadLook(THREE); } catch (err) { console.warn('[webship] Blender look not loaded: ACES', err); LOOK = null; }
}
const LIT_TM = !LOOK ? THREE.ACESFilmicToneMapping : WGPU ? THREE.NoToneMapping : installLook(THREE, LOOK);
if (LOOK) console.log(`[webship] Blender look: ${LOOK.json.view_transform} / ${LOOK.json.look}, exposure ${LOOK.json.exposure} stops, x${LOOK.json.exposure_scale.toFixed(4)} (1/per_watt ${LOOK.json.per_watt}), LUT ${LOOK.n}^3` +
  (LOOK.json.not_reproduced && LOOK.json.not_reproduced.length ? `; not reproduced: ${LOOK.json.not_reproduced.map(x => x.what).join(', ')}` : ''));
renderer.toneMapping = LIT_TM;
renderer.toneMappingExposure = LOOK ? LOOK.json.exposure_scale : 1.0;
document.body.appendChild(renderer.domElement);

const scene = new THREE.Scene();
scene.background = new THREE.Color(0x15171a);
const camera = new THREE.PerspectiveCamera(viewFov(innerWidth / innerHeight), innerWidth / innerHeight, 0.05, 2000);
// blended draws far to near by world distance (transparency.js); ?glass=old keeps three's NDC-z order
if (!WGPU && !GLASS_OPTS.old) renderer.setTransparentSort(transparentSortFor(camera, THREE));
// the visitor: on the desktop the rig stays at the origin (camera = world); in WebXR it is the floor under the
// visitor and the headset moves the camera inside it (xr.js)
// adaptive quality + perf HUD (quality.js): ?hz= ?adapt=0 ?xrscale= ?foveation=; VR HUD sprite rides the camera
const quality = createQuality(renderer, { THREE, camera, ua: UA, hud: () => DEBUG, hudEl: document.getElementById('perf'),
  hz: Number(params.get('hz')) || 0, adapt: params.get('adapt') !== '0', webgpu: !!WGPU,
  xrscale: params.get('xrscale'), foveation: params.has('foveation') ? Number(params.get('foveation')) : undefined });
const rig = new THREE.Group();
rig.name = 'WS_Rig';
rig.add(camera);
scene.add(rig);
// lights for the collision view only: the lit scene gets its light from the lightmaps
const viewLights = new THREE.Group();
viewLights.add(new THREE.HemisphereLight(0xffffff, 0x404050, 1.2));
const sun = new THREE.DirectionalLight(0xffffff, 1.6);
sun.position.set(0.5, 1, 0.3);
viewLights.add(sun);
viewLights.add(new THREE.AmbientLight(0xffffff, 0.25));
scene.add(viewLights);
let envMap = null;                   // reflections only (lightmap.js drops its diffuse part)
let skyTex = null;                   // the project's HDRI (lights.json "sky"): background of the lit view
let backdrop = null;                 // backdrop.js: the ground-projected sky (lights.json sky.backdrop), else null
const darkBackground = scene.background;

const orbit = new OrbitControls(camera, renderer.domElement);
orbit.enableDamping = true;
orbit.enabled = false;
const look = new PointerLockControls(camera, renderer.domElement);

const clip = new THREE.Plane(new THREE.Vector3(0, -1, 0), 1e6);   // keeps y < constant (4: hide ceilings)
const solidMat = new THREE.MeshLambertMaterial({ color: 0xd8d4cc, flatShading: true, side: THREE.DoubleSide,
  clippingPlanes: [clip] });
const normalMat = new THREE.MeshNormalMaterial({ flatShading: true, side: THREE.DoubleSide, clippingPlanes: [clip] });
const wireMat = new THREE.MeshBasicMaterial({ color: 0x8899aa, wireframe: true, clippingPlanes: [clip] });
const walkMat = new THREE.MeshBasicMaterial({ color: 0x33dd55, transparent: true, opacity: 0.55, side: THREE.DoubleSide,
  polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2, clippingPlanes: [clip] });

let mode = 'walk', collider = null, walkable = null, info = null, walker = null, startPos = null, startDir = null;
let lod = null, lodRelease = false;               // lod.js: distance culling of small props (null until installed)
let marker = null, visual = null, visualInfo = '', view = 'collision', fx = null, fxOn = true, fxStrength = 1;
let makeMat = null, litEntries = [], probes = [], probesOn = false, mirrors = [], unbaked = null;
let contact = null;                                    // contact_shadow.js: blob under a grabbed prop (?contactshadow=0 off)
let grab = null, variants = null, xr = null, deskHeld = null, pickProbe = () => null;
let sound = null, soundPage = null;                // audio.js: ambient sounds (X mutes), its menu page
let glass = null, photo = null;                   // glass.js tint presets, photo.js (K: a still + share link)
let ssr = null;                                   // ssr.js: the screen-space reflections pipeline (desktop WebGL)
let tour = null;                                  // tour.js: the camera stops of tour.json (no file = null)
let veg = null;                                   // impostors.js: foliage clusters + impostors (null: none / WebGPU)
let vegSide = null, vegKtx2 = null, vegParser = null;   // what the install needs from the scene load
let overdraw = null, overdrawText = '';               // overdraw.js: ?overdraw=1|all, the foliage overdraw view (desktop)
let start = scenarioStart(null), lightLayers = null;   // the load-time ?scene= switch (light_layers_plan.js)
// lighting scenarios (applyScenarioLights): the scene's own lights.json, the baked sun light, the PMREM generator
let mainLights = null, bakedSun = null, pm = null, irrOn = false, probesCaptured = false;
// the lighting scenario the probes are (to be) captured for: null = the real bake (reflections.js useBaked)
let probeScenario = null;
let pendingExposure = 1;             // a switch in VR: its exposure factor, applied when the session ends
const skyCache = new Map();          // scenario id (null = the real bake) -> { tex, env }: decoded once, kept
const deskHolder = new THREE.Object3D();          // desktop: a held object keeps its offset to the camera
camera.add(deskHolder);

// ray from the screen centre (pointer locked) or the mouse
const mouse = new THREE.Vector2();
function screenRay(e) {
  const r = new THREE.Raycaster();
  if (look.isLocked || !e) r.setFromCamera(new THREE.Vector2(0, 0), camera);
  else r.setFromCamera(mouse.set(e.clientX / innerWidth * 2 - 1, -(e.clientY / innerHeight) * 2 + 1), camera);
  return r;
}
function deskGrab() {
  if (!grab) return;
  if (deskHeld) { grab.drop(deskHeld, new THREE.Vector3()); flash(`dropped ${deskHeld.obj.name}`); deskHeld = null; if (touch) touch.setHolding(false); return; }
  const it = grab.byRay(screenRay(), 3);
  if (!it) { flash('nothing to pick up here (F aims at the screen centre, 3 m)'); return; }
  take(it);
}
function take(it) {
  grab.pick(it, deskHolder);
  deskHeld = it;
  if (touch) touch.setHolding(true);
  flash(`holding ${it.obj.name}${touch && touch.active ? '' : ' (F to drop)'}`);
}

function setView(v) {
  view = visual ? v : 'collision';
  const lit = view === 'scene';
  if (visual) visual.visible = lit;
  collider.visible = !lit;
  if (lit) walkable.visible = false;
  viewLights.visible = !lit;
  scene.environment = lit && !probesOn ? envMap : null;
  // a ground-projected sky covers the whole view: the plain clear colour behind it, not a second full-screen sky pass
  scene.background = lit && skyTex && !backdrop ? skyTex : darkBackground;
  if (backdrop) backdrop.visible = lit;
  renderer.toneMapping = lit ? LIT_TM : THREE.NoToneMapping;
  if (fx && fx.lookOn) fx.lookOn.value = lit && LOOK ? 1 : 0;
  if (fx) fx.pipeline.needsUpdate = true;
}

const keys = {};
addEventListener('keydown', e => {
  keys[e.code] = true;
  if (e.key === '?') { helpEl.open = !helpEl.open; return; }
  if (e.code === 'Backquote') { DEBUG = !DEBUG; document.body.classList.toggle('debug', DEBUG); return; }
  if (tour && tour.key(e, DEBUG)) return;          // 1-9 jump, N / P next / previous (digits and P stay developer keys in ?debug=1)
  if (!walker) return;
  if (e.code === 'Tab') { e.preventDefault(); setMode(mode === 'walk' ? 'orbit' : 'walk'); }
  if (e.code === 'Space' && mode === 'walk') walker.jump();
  if (e.code === 'KeyR') resetToStart();
  if (e.code === 'KeyE' && mode === 'walk') {
    const ray = new THREE.Raycaster(); ray.setFromCamera(new THREE.Vector2(0, 0), camera); teleport(ray);
  }
  if (e.code === 'Digit1') collider.material = solidMat;
  if (e.code === 'Digit2') collider.material = collider.material === wireMat ? solidMat : wireMat;
  if (e.code === 'Digit3') walkable.visible = !walkable.visible;
  if (e.code === 'Digit5') collider.material = collider.material === normalMat ? solidMat : normalMat;
  if (e.code === 'KeyM' && mirrors.length) for (const m of mirrors) { m.obj.visible = !m.obj.visible; m.hidden.visible = !m.obj.visible; }
  if (e.code === 'KeyL' && unbaked && unbaked.added.length) unbaked.group.visible = !unbaked.group.visible;
  if (e.code === 'KeyP' && probes.length) { probesOn = !probesOn; useProbes(litEntries, probes, makeMat, probesOn); setView(view); }
  if (e.code === 'Digit6') setView(view === 'scene' ? 'collision' : 'scene');
  if (e.code === 'BracketRight') renderer.toneMappingExposure *= 1.25;
  if (e.code === 'BracketLeft') renderer.toneMappingExposure /= 1.25;
  if (fx && e.code === 'KeyG') { fxOn = !fxOn; fx.strength.value = fxOn ? fxStrength : 0; }
  if (fx && e.code === 'KeyH') { const d = fx.toggleDebug(); flash(d ? d.toUpperCase() + ' buffer only' : 'full image'); }
  if (fx && e.code === 'Period') { fxStrength = Math.min(fxStrength + 0.1, 2); fx.strength.value = fxOn ? fxStrength : 0; }
  if (fx && e.code === 'Comma') { fxStrength = Math.max(fxStrength - 0.1, 0); fx.strength.value = fxOn ? fxStrength : 0; }
  if (e.code === 'Digit4') clip.constant = clip.constant > 1e5 ? walker.feet().y + 2.2 : 1e6;
  if (e.code === 'KeyV' && variants) { variants.toggle(camera); if (variants.visible() && look.isLocked) look.unlock(); }
  if (e.code === 'KeyF') deskGrab();
  if (e.code === 'KeyX' && sound) { const on = sound.toggle(); flash(on ? 'sound on' : 'sound off'); }
  if (e.code === 'KeyK' && photo) photo.request();   // photo mode: PNG + share link
  if (e.code === 'KeyT' && grab) { if (deskHeld) deskGrab(); grab.resetAll(); flash('objects back in place'); }
});
addEventListener('keyup', e => { keys[e.code] = false; });
renderer.domElement.addEventListener('pointermove', e => {
  if (variants && variants.visible()) variants.hover('mouse', variants.hit(screenRay(e)));
});
renderer.domElement.addEventListener('click', e => {
  if (touch && touch.handled) return;              // a finger: touchTap below
  if (variants && variants.visible()) {
    const b = variants.hit(screenRay(e));
    if (b) { variants.press(b); return; }
  }
  if (mode === 'walk' && !look.isLocked) look.lock();
});
renderer.domElement.addEventListener('dblclick', e => {
  if (mode !== 'orbit' || !walker || (touch && touch.handled)) return;
  const ndc = new THREE.Vector2(e.clientX / innerWidth * 2 - 1, -(e.clientY / innerHeight) * 2 + 1);
  const ray = new THREE.Raycaster(); ray.setFromCamera(ndc, camera);
  if (teleport(ray)) setMode('walk');
});
addEventListener('resize', () => {
  camera.aspect = innerWidth / innerHeight; camera.fov = viewFov(camera.aspect); camera.updateProjectionMatrix(); renderer.setSize(innerWidth, innerHeight);
});

// ---- phones and tablets (touch.js): stick = walk, drag = look, tap = menu button, object or floor
const COARSE = typeof matchMedia === 'function' && matchMedia('(pointer: coarse)').matches;
const lookEuler = new THREE.Euler(0, 0, 0, 'YXZ');
function touchTap(e) {
  if (variants && variants.visible()) {
    const at = variants.rayAt(screenRay(e));
    if (!at) variants.toggle(camera, false);           // beside the menu: closed
    else if (at.region) variants.press(at.region);
    return;
  }
  const ray = screenRay(e);
  if (grab && !deskHeld) {
    const it = grab.byRay(ray, 3), p = new THREE.Vector3();
    ray.firstHitOnly = true;
    const wall = it && ray.intersectObject(collider, false)[0];
    // not through a wall; the object may be part of the collision itself, hence its own size
    if (it && ray.ray.intersectBox(it.box, p) && (!wall || p.distanceTo(ray.ray.origin) < wall.distance + 0.05)) { take(it); return; }
  }
  const t = teleportTarget(ray, collider);
  if (t.point) { teleport(ray); return; }
  flash(/^not walkable|^nothing hit/.test(t.reason) ? 'Tap the floor to go there' : `Can't go there: ${t.reason}`);
}
const touch = NATIVE ? null : createTouch({
  el: renderer.domElement, canLock: 'requestPointerLock' in renderer.domElement,
  coarse: COARSE && !/OculusBrowser|Quest/i.test(UA),   // a headset's page has ENTER VR; a touch still brings the controls up
  on: {
    ready: () => !!walker && !!window.__ready && mode === 'walk' && !renderer.xr?.isPresenting,
    look(dx, dy) {
      lookEuler.setFromQuaternion(camera.quaternion);
      const n = dragLook(lookEuler.y, lookEuler.x, dx, dy, camera.fov, innerHeight);
      camera.quaternion.setFromEuler(lookEuler.set(n.pitch, n.yaw, 0));
    },
    tap: touchTap,
    menu: () => variants && variants.toggle(camera),
    start: () => resetToStart(),
    putDown: () => deskHeld && deskGrab(),
  },
});

function setMode(m) {
  mode = m;
  if (m === 'orbit') {
    look.unlock();
    orbit.enabled = true;
    orbit.target.copy(walker.feet());
    camera.position.copy(walker.feet()).add(new THREE.Vector3(4, 7, 4));
  } else {
    orbit.enabled = false;
    walker.eye(camera.position);
  }
  cross.style.display = m === 'walk' ? 'block' : 'none';
}

function teleport(ray) {
  const t = teleportTarget(ray, collider);
  if (!t.point) { flash(`Can't go there: ${t.reason}`); return false; }
  walker.placeOnFloor(t.point);
  marker.position.copy(t.point); marker.visible = true;
  return true;
}

// a phone's photo: the shape of its screen, and a size its memory can take (the desktop's 4K needs about 300 MB)
function touchPhotoSize() { const k = 1920 / Math.max(innerWidth, innerHeight); return [Math.round(innerWidth * k), Math.round(innerHeight * k)]; }

function resetToStart() {
  walker.placeOnFloor(startPos);
  setMode('walk');
  camera.lookAt(camera.position.clone().add(startDir));
}

// the visitor's pose for the share link (pose.js): feet + yaw / pitch in degrees; in a headset the head over the rig's floor
const poseDir = new THREE.Vector3();
function currentPose() {
  const d = camera.getWorldDirection(poseDir);
  let f = walker.feet();
  if (renderer.xr.isPresenting) { const h = camera.getWorldPosition(new THREE.Vector3()); f = new THREE.Vector3(h.x, rig.position.y, h.z); }
  return { pos: [f.x, f.y, f.z], yaw: Math.atan2(-d.x, -d.z) * 180 / Math.PI, pitch: Math.asin(Math.max(-1, Math.min(1, d.y))) * 180 / Math.PI };
}

// short messages for the visitor: a toast at the bottom centre (screen readers: role=status), 4 s
let flashText = '', flashUntil = 0, toastTimer = 0;
function flash(t) {
  if (renderer.xr && renderer.xr.isPresenting && variants) variants.toast(t);   // no page in the headset: on the left hand
  flashText = t; flashUntil = performance.now() + 4000;
  toastEl.textContent = t; toastEl.style.display = 'block';
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { toastEl.style.display = 'none'; }, 4000);
}

const fwd = new THREE.Vector3(), side = new THREE.Vector3(), move = new THREE.Vector3();
function inputMove(dt) {
  camera.getWorldDirection(fwd); fwd.y = 0; fwd.normalize();
  side.crossVectors(fwd, camera.up).normalize();
  const speed = (keys.ShiftLeft || keys.ShiftRight ? RUN : WALK) * dt;
  move.set(0, 0, 0);
  if (keys.KeyW) move.addScaledVector(fwd, speed);
  if (keys.KeyS) move.addScaledVector(fwd, -speed);
  if (keys.KeyD) move.addScaledVector(side, speed);
  if (keys.KeyA) move.addScaledVector(side, -speed);
  if (touch) move.addScaledVector(fwd, touch.vec.y * WALK * dt).addScaledVector(side, touch.vec.x * WALK * dt);
  return move;
}

// log-average scene luminance of a small linear (not tone-mapped: render targets skip it) render of the current
// view, a few yaw angles around it so one dark wall doesn't decide; exposure puts that average at middle grey.
// The sky doesn't count (no background, glass hidden: those pixels stay black and are skipped): measured with it, a
// shaded interior under a sunset sky got an exposure that burned the sky out (Serre_GRP01 golden hour, 2026-12-10).
function measureExposure() {
  const rt = new THREE.WebGLRenderTarget(96, 54, { type: THREE.FloatType });
  const px = new Float32Array(96 * 54 * 4);
  const q = camera.quaternion.clone();
  const logs = [];
  let sum = 0, n = 0;
  const bg = scene.background, glass = [], bdWas = backdrop && backdrop.visible;
  scene.background = null;
  if (backdrop) backdrop.visible = false;              // the sky doesn't count, projected or not
  visual.traverse(o => {
    if (o.isMesh) for (const m of [].concat(o.material)) if (m && m.userData.wsGlass && m.visible) { m.visible = false; glass.push(m); }
  });
  try {
    for (const yaw of [0, Math.PI / 2, Math.PI, -Math.PI / 2]) {
      camera.quaternion.copy(q).premultiply(new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 1, 0), yaw));
      camera.updateMatrixWorld(true);
      renderer.setRenderTarget(rt);
      renderer.render(scene, camera);
      renderer.readRenderTargetPixels(rt, 0, 0, 96, 54, px);
      for (let i = 0; i < px.length; i += 4) {
        const l = 0.2126 * px[i] + 0.7152 * px[i + 1] + 0.0722 * px[i + 2];
        if (l > 1e-6 && Number.isFinite(l)) logs.push(Math.log(l));
      }
    }
  } catch (err) { console.warn('auto exposure failed', err); return null; }
  finally {
    renderer.setRenderTarget(null); camera.quaternion.copy(q); camera.updateMatrixWorld(true); rt.dispose();
    scene.background = bg;
    if (backdrop) backdrop.visible = bdWas;
    glass.forEach(m => { m.visible = true; });
  }
  if (logs.length < 100) return null;
  // like UE's histogram eye adaptation: the darkest and brightest 10 % (sky, deep shadow) don't count
  logs.sort((a, b) => a - b);
  for (let i = Math.floor(logs.length * 0.1); i < Math.floor(logs.length * 0.9); i++) { sum += logs[i]; n++; }
  const avg = Math.exp(sum / n);
  return Math.min(Math.max(0.18 / avg, 0.25), 64);
}

// sky/ground fill for the meshes without a lightmap: the light arriving at eye height over the start point (a cube
// render of the lit scene -> spherical harmonics), up and down (lightmap.js setUnlitFill)
// lights.json "sky" (webship/lights_export.py): the HDRI the UE dome shows, as an equirect background. UE samples
// its cubemap with no rotation and its sun was aimed at the HDRI's sun pixel (hdri.py), so turning the background
// about Y until that pixel sits towards the baked sun reproduces the dome. three's lookup: u = atan(z, x)/2pi + .5,
// v (from the bottom) = asin(y)/pi + .5; backgroundRotation turns the sky by +yaw (the lookup uses its inverse).
async function loadSky(data, root = 'scene/') {
  const tex = await new HDRLoader().loadAsync(root + data.sky.hdri);   // root: a lighting scenario's folder
  tex.mapping = THREE.EquirectangularReflectionMapping;
  return orientSky(tex, data);
}
// the background / environment turned to the data's sun and at its sky intensity (again for a cached sky)
function orientSky(tex, data) {
  const sky = data.sky;
  const sun = (data.lights || []).find(l => l.type === 'directional');
  let uv = sky.sun_uv;                                   // [u, v from the top]
  if (!uv) {                                             // no hdri_sun.py metadata: the brightest pixel
    const { width: w, height: h, data: px } = tex.image;
    const val = tex.type === THREE.HalfFloatType ? i => THREE.DataUtils.fromHalfFloat(px[i]) : i => px[i];
    let best = -1, bi = 0;
    for (let i = 0; i < w * h; i++) { const l = val(4 * i) + val(4 * i + 1) + val(4 * i + 2); if (l > best) { best = l; bi = i; } }
    uv = [(bi % w + 0.5) / w, 1 - (Math.floor(bi / w) + 0.5) / h];   // HDR rows run top to bottom, data is flipped
  }
  // ONE rule: with a sun, the sky is turned to it (above); only without one, the dome's own turn (lights.json
  // sky.rotation_deg = hdri.py's "Rotation": positive moves the sky's sun to a larger UE yaw). UE's lookup
  // u = atan2(X, -Y)/2pi + .5 is three's u = atan2(z, x)/2pi + .5 turned a quarter, and a larger UE yaw is a smaller
  // three background yaw, so the turn is 90 deg - rotation. hdri.py turns the HDRI-aimed sun with the sky, so with a
  // sun both agree; the warning below shows when they don't (a sun aimed elsewhere: a date, a hand rotation).
  const domeYaw = THREE.MathUtils.degToRad(90 - (sky.rotation_deg || 0));
  // a sky with no sun pixel of its own (a Blender world painted sun-free, the Blender sun a lamp: keep_blender_sun) but
  // with the dome's turn: the turn, not the brightest pixel (a cloud or the horizon glow would turn the sky anywhere)
  if (sun && !sky.sun_uv && sky.rotation_deg !== undefined) {
    scene.backgroundRotation.set(0, domeYaw, 0);
    scene.environmentRotation.set(0, domeYaw, 0);
  } else if (sun) {
    const phiSky = (uv[0] - 0.5) * 2 * Math.PI;
    const toSun = new THREE.Vector3(...sun.direction).negate();
    const yaw = phiSky - Math.atan2(toSun.z, toSun.x);
    scene.backgroundRotation.set(0, yaw, 0);
    scene.environmentRotation.set(0, yaw, 0);
    const off = THREE.MathUtils.radToDeg(Math.atan2(Math.sin(yaw - domeYaw), Math.cos(yaw - domeYaw)));
    if (sky.rotation_deg !== undefined && Math.abs(off) > 2) {
      console.log(`[webship] the sun is ${off.toFixed(1)} deg off the dome's own turn: sky turned to the sun`);
    }
  } else if (sky.rotation_deg !== undefined) {
    scene.backgroundRotation.set(0, domeYaw, 0);
    scene.environmentRotation.set(0, domeYaw, 0);
  }
  scene.backgroundIntensity = sky.intensity || 1;
  syncBackdrop(backdrop, scene);
  console.log(`[webship] sky ${sky.source || sky.hdri}, yaw ${THREE.MathUtils.radToDeg(scene.backgroundRotation.y).toFixed(1)} deg`);
  return tex;
}

// lights.json sky.backdrop (backdrop.js): the sky ground-projected around the building, as the UE dome shows it, built
// again for each sky (a lighting scenario brings its own lights.json); none = the plain background. ?backdrop=0 never,
// ?backdrop=1 also a sky-only image (its UE ground is synthetic). On a headset half the mesh resolution (one draw either way).
// The caller's setView (load: the first one; a scenario: its own) puts the background behind it.
function setBackdrop(data, tex) {
  if (backdrop) { scene.remove(backdrop); backdrop.geometry.dispose(); backdrop.material.dispose(); backdrop = null; }
  const p = backdropParams(data.sky, { param: params.get('backdrop'), far: camera.far });
  if (p) {
    const headset = NATIVE || /OculusBrowser|Quest/i.test(UA);
    backdrop = makeBackdrop(GroundedSkybox, tex, p, headset ? BACKDROP_RES.headset : BACKDROP_RES.desktop);
    scene.add(backdrop);
    syncBackdrop(backdrop, scene);
    console.log(`[webship] sky ${p.why}`);
  }
}

// The sky exposed on its own, like an HDR photo: the interior's exposure (often 3-6 for a baked interior) burns a
// sunset sky out to white (Serre_GRP01 golden hour). The background only (not the lighting, not the probes) is
// dimmed until the median of the upper half of the HDRI lands at SKY_KEY after exposure; never brightened.
const SKY_KEY = 0.6;
function skyKey() {
  const { width: w, height: h, data: px } = skyTex.image;
  const val = skyTex.type === THREE.HalfFloatType ? i => THREE.DataUtils.fromHalfFloat(px[i]) : i => px[i];
  // rows run top to bottom in the file, but the loader may flip: take the rows whose luminance is the sky's (the
  // brighter half of the image)
  const half = [[0, h / 2], [h / 2, h]].map(([a, b]) => {
    const l = [];
    for (let y = Math.floor(a); y < b; y += 4) for (let x = 0; x < w; x += 8) {
      const i = 4 * (y * w + x);
      l.push(0.2126 * val(i) + 0.7152 * val(i + 1) + 0.0722 * val(i + 2));
    }
    return l.sort((p, q) => p - q);
  });
  const up = half[0][half[0].length >> 1] > half[1][half[1].length >> 1] ? half[0] : half[1];
  // no `ls.push(...up)`: a 4K HDRI samples 262 k values, past the call-stack limit of a spread argument list
  // ("Maximum call stack size exceeded": BlendClassroom's suburban_garden_4k, 2026-12-13, the scene never loaded)
  const ls = up;
  const median = ls[ls.length >> 1] * (scene.backgroundIntensity || 1);
  const k = Math.min(1, SKY_KEY / Math.max(median * renderer.toneMappingExposure, 1e-6));
  scene.backgroundIntensity *= k;
  syncBackdrop(backdrop, scene);
  console.log(`[webship] sky key: median ${median.toFixed(3)}, background x${k.toFixed(2)}`);
}

// The baked sun as a real light for the meshes without a lightmap (lightmap.js setUnlitSun shadowed): with a shadow
// map, so a plant in the shade of a wall, a roof or a tree gets no sun, like the baked floor beside it. Everything
// opaque casts (cut-out leaves included); glass doesn't. Only the unlit meshes receive; lightmapped materials skip
// directional lights (WS_NO_DIRECT). The scene is static: the shadow map is rendered once (autoUpdate off), so it
// costs one texture lookup per pixel of those meshes, also on Quest. ?shadow=<px> sets its size (default 4096).
function sceneSphere() {
  const b = info.bounds_gltf;
  const box = new THREE.Box3(new THREE.Vector3(...b.min), new THREE.Vector3(...b.max));
  return { centre: box.getCenter(new THREE.Vector3()), radius: box.getSize(new THREE.Vector3()).length() / 2 };
}
// X1: the masked Cycles materials (lightmap.js WS_SUN_MASK) take the baked sun light's colour x intensity through three's
// directional loop, times uWsSunK = the bake's own sun irradiance (cycles_lightmaps.mjs extras.webship_cycles.sun) over
// it: the light is the intake's conversion of the same Blender sun, so k is ~1 and says so in the log. With ?sunnear the
// light's shadow map leaves the whole scene for an ortho box around the viewer (updateSunNear) and the masked meshes
// receive it (the near weight blends it over the mask).
let sunNear = null;
function setupSunMask(unlitSun) {
  if (!LM_OPTS.sunMasks || !LM_OPTS.sun || SUN_MASK.flat) return;
  const irr = new THREE.Color().setRGB(...LM_OPTS.sun.irradiance);
  if (!bakedSun) {                                     // ?sunshadow=0 (or no Static sun): a light anyway, no shadow map
    const toSun = unlitSun ? unlitSun.toSun : new THREE.Vector3(...LM_OPTS.sun.to_sun).normalize();
    bakedSun = new THREE.DirectionalLight(0xffffff, 1);
    bakedSun.name = 'WS_BakedSun_masked';
    const { centre, radius } = sceneSphere();
    bakedSun.position.copy(centre).addScaledVector(toSun, radius * 2);
    bakedSun.target.position.copy(centre);
    scene.add(bakedSun, bakedSun.target);
    if (!unlitSun) FILL.uWsSunDir.value.copy(toSun);
  }
  const lc = bakedSun.color.clone().multiplyScalar(bakedSun.intensity);
  const k = new THREE.Color(irr.r / Math.max(lc.r, 1e-6), irr.g / Math.max(lc.g, 1e-6), irr.b / Math.max(lc.b, 1e-6));
  setSunMaskUniforms({ k, e: irr });
  // the floor readings of probe normalisation's calibration count the sun as the lightmap did before X1
  FLOOR_SUN.e = irr.clone(); FLOOR_SUN.dir = FILL.uWsSunDir.value.clone();
  const bakeDir = new THREE.Vector3(...LM_OPTS.sun.to_sun).normalize();
  const off = THREE.MathUtils.radToDeg(bakeDir.angleTo(FILL.uWsSunDir.value));
  console.log(`[webship] sun mask (X1): ${LM_OPTS.sunMasks} lightmap entries, masks x${LM_OPTS.sun.mask_scale}, the sun live ` +
    `${SUN_MASK.on ? 'x its baked visibility' : 'UNMASKED (?sunmask=0)'}; bake / light irradiance k ${[k.r, k.g, k.b].map(v => v.toFixed(3)).join(' ')}, ` +
    `directions ${off.toFixed(2)} deg apart` + (SUN_MASK.near > 0 ? `; near shadow map ${SUN_MASK.mapSize} px over ${(2.6 * SUN_MASK.near).toFixed(0)} m, blend ${(SUN_MASK.near * (1 - SUN_MASK.fade)).toFixed(1)}-${SUN_MASK.near} m` : ''));
  if (!(SUN_MASK.near > 0)) return;
  // the near shadow map: the masked meshes receive it; casters as addBakedSun chose them (cut-outs by their alpha test)
  let recv = 0;
  visual.traverse(o => {
    if (!o.isMesh) return;
    if ([].concat(o.material).some(m => m && m.defines && 'WS_SUN_MASK' in m.defines)) { o.receiveShadow = true; recv++; }
    // casters as Cycles has them: a refracting glass (Cycles' Glass BSDF: response model fresnel, uWsGlassC0.x 0, the
    // pool's water) blocks the sun (Cycles traces no caustics: the pool bed is in its shade in the render and in the
    // mask), a transparent-mix pane lets it through; the rest as addBakedSun chose
    const mats = [].concat(o.material);
    if (mats.some(m => m && m.userData.wsGlassCycles && m.userData.wsGlassCycles.c0[0] === 0)) o.castShadow = true;
    else if (!bakedSun.castShadow) o.castShadow = !mats.some(m => m && (m.userData.wsGlass || (m.transparent && !m.alphaTest) || m.transmission > 0));
  });
  bakedSun.castShadow = true;
  bakedSun.shadow.mapSize.set(SUN_MASK.mapSize, SUN_MASK.mapSize);
  bakedSun.shadow.bias = -0.0002;
  bakedSun.shadow.normalBias = 0.02;
  if (bakedSun.shadow.map) { bakedSun.shadow.map.dispose(); bakedSun.shadow.map = null; }
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFShadowMap;
  renderer.shadowMap.autoUpdate = false;
  sunNear = { centre: null, toSun: bakedSun.position.clone().sub(bakedSun.target.position).normalize(), receivers: recv, updates: 0 };
  console.log(`[webship] sun mask near shadow map: ${recv} masked meshes receive it`);
}
// the near box follows the viewer (sunNearBox: re-centred after a quarter radius); the map is rendered again only then
const sunNearPos = new THREE.Vector3();
function updateSunNear(cam) {
  if (!sunNear || !bakedSun) return;
  cam.getWorldPosition(sunNearPos);
  const { recentre, half } = sunNearBox(sunNearPos, sunNear.centre);
  if (!recentre) return;
  sunNear.centre = sunNearPos.clone();
  const { radius } = sceneSphere();
  const sc = bakedSun.shadow.camera;
  bakedSun.target.position.copy(sunNear.centre);
  bakedSun.position.copy(sunNear.centre).addScaledVector(sunNear.toSun, radius * 2);
  bakedSun.target.updateMatrixWorld();
  sc.left = -half; sc.right = half; sc.top = half; sc.bottom = -half;
  sc.near = 0.1; sc.far = radius * 4;
  sc.updateProjectionMatrix();
  renderer.shadowMap.needsUpdate = true;
  sunNear.updates++;
}

function addBakedSun(sun) {
  const { centre, radius } = sceneSphere();
  const light = new THREE.DirectionalLight(sun.color, sun.intensity);
  light.name = 'WS_BakedSun_unlit';
  light.position.copy(centre).addScaledVector(sun.toSun, radius * 2);
  light.target.position.copy(centre);
  const cam = light.shadow.camera;
  cam.left = -radius; cam.right = radius; cam.top = radius; cam.bottom = -radius;
  cam.near = 0.1; cam.far = radius * 4;
  const size = Number(params.get('shadow') || 4096);
  light.shadow.mapSize.set(size, size);
  light.shadow.bias = -0.0005;
  light.shadow.normalBias = 0.03;
  light.castShadow = true;
  scene.add(light, light.target);
  let casters = 0, receivers = 0;
  visual.traverse(o => {
    if (!o.isMesh || !o.visible) return;
    const mats = [].concat(o.material);
    o.castShadow = !mats.some(m => m && (m.userData.wsGlass || (m.transparent && !m.alphaTest) || m.transmission > 0));
    o.receiveShadow = !mats.some(m => m && m.lightMap);
    casters += o.castShadow; receivers += o.receiveShadow;
  });
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFShadowMap;
  renderer.shadowMap.autoUpdate = false;     // static scene: once
  renderer.shadowMap.needsUpdate = true;
  console.log(`[webship] baked sun for unlit meshes: ${sun.intensity} lux, shadow ${size}px over ${(2 * radius).toFixed(0)} m, ` +
              `${casters} casters, ${receivers} receivers`);
  return light;
}

// specular occlusion's strength (lightmap_decode.js SPEC_OCC): ?specocc=<k>, else 1, but 0 on a Cycles-lightmapped scene
// whose reflections come from Cycles panoramas (Blender probes in use): a panorama already holds the room's own
// occlusion and probe normalisation scales it by the lightmap, so Lagarde's term darkened the reflections a second
// time. Measured on Vol3 against Cycles (Docs/PLAN_BLENDER_BAKE.md "Vol3 with the owner's render settings", 4): dark
// wood walls -0.6..-1.4 -> -0.0..-0.9 stop, the kitchen's oven -2.5 -> +0.6
function specOccStrength() {
  if (params.get('specocc') !== null) return Number(params.get('specocc'));
  return LM_OPTS.cycles && probes.some(p => p.bakedInUse) ? 0 : 1;
}

// a scenario switched in VR: its exposure factor once back on the desktop
if (renderer.xr) renderer.xr.addEventListener('sessionend', () => {
  if (pendingExposure === 1) return;
  renderer.toneMappingExposure *= pendingExposure;
  console.log(`[webship] exposure x${pendingExposure.toFixed(2)} (scenario switched in VR) -> ${renderer.toneMappingExposure.toFixed(2)}`);
  pendingExposure = 1;
  setSpecOcclusion({ strength: specOccStrength(),
                     exposure: renderer.toneMappingExposure });
});

// a tour stop's look (tour.js): its exposure change, the way a scenario switch changes it: ?exposure= pins, VR waits
function scaleExposure(k) {
  if (params.get('exposure') || !(k > 0) || k === 1) return;
  if (renderer.xr.isPresenting) { pendingExposure *= k; return; }
  renderer.toneMappingExposure *= k;
  console.log(`[webship] exposure x${k.toFixed(2)} (tour stop) -> ${renderer.toneMappingExposure.toFixed(2)}`);
  setSpecOcclusion({ strength: specOccStrength(),
                     exposure: renderer.toneMappingExposure });
}

// the reflection probes' first capture (at load, or at the load-time ?scene= switch), then their irradiance on the
// meshes without a lightmap. Planar mirrors are shown as their plain surface meanwhile (no mirror inside a cube map).
async function captureAllProbes() {
  hud.textContent = `Capturing ${probes.length} reflection probes…`;
  const tCap = performance.now();
  withoutMirrors(() => captureProbes(renderer, scene, probes, { WGPU,
    size: probeSizeFor({ param: params.get('probesize'), vr: NATIVE || /OculusBrowser|Quest/i.test(UA) || DEVICE_TIER === 'quest' }),
    hidden: [collider, walkable, viewLights], scenario: probeScenario }));
  probesCaptured = true;
  console.log(`[webship] probes: ${probes.length} drawn (${probes.filter(p => p.bakedInUse).length} from Cycles panoramas) in ${(performance.now() - tCap).toFixed(0)} ms`);
  useProbes(litEntries, probes, makeMat, true);
  probesOn = true;
  pickProbe = probePicker(probes);
  // the meshes without a lightmap: the probes' SH at each mesh for the sun / sky fill (probes.js); ?irr=0: the fill
  if (params.get('irr') !== '0') {
    await probeSH(renderer, probes);
    await probeNormCalibrate();
    const field = createIrradianceField(probes, { collider });
    // the plants' visibility from the baked floor under them (plant_ambient.js, VEGETATION.md item 2): once, at load
    let plantVis = null, plantC0 = null, plantOpen = 1;
    if (PLANT_AMB_OPTS.on && !WGPU) {
      const t0 = performance.now();
      const plants = [...new Set(litEntries.filter(e => !e.tex && isFoliage(e.src)).map(e => e.mesh))];
      try {
        const r = computePlantVisibility({ renderer, entries: litEntries, meshes: plants, field, probes });
        if (r) { plantVis = r.vis; plantC0 = r.c0; plantOpen = r.open; console.log('[webship] plant ambient: visibility', JSON.stringify(r.stats)); }
        else console.warn('[webship] plant ambient: no float read-back, off');
      } catch (err) { console.warn('[webship] plant ambient failed, off', err); }
      PLANT_AMB_OPTS.ms = performance.now() - t0;
    }
    const t1 = performance.now();
    const irr = attachIrradiance(litEntries, field, makeMat, { plantVis, plantC0, plantOpen });
    irrOn = true;
    console.log(`[webship] probe irradiance: ${probes.length} probes, ${irr.meshes.size} meshes, ${(performance.now() - t1).toFixed(0)} ms` +
      (plantVis ? ` (plant ambient: ${plantVis.size} plant meshes, visibility pass ${PLANT_AMB_OPTS.ms.toFixed(0)} ms)` : ''));
  }
}
// probe normalisation's per-probe calibration (probes.js calibrateProbeNorm): after every probeSH (a floor read-back: WebGL
// plant_ambient.js readFloorIrradiance, WebGPU lightmap_node.js readFloorIrradianceNode)
async function probeNormCalibrate() {
  if (!PROBE_NORM.on) return;
  try {
    const read = WGPU ? (await import('./lightmap_node.js')).readFloorIrradianceNode : undefined;
    const r = await calibrateProbeNorm({ renderer, entries: litEntries, probes, ...(read ? { read } : {}) });
    console.log(r ? `[webship] probe normalisation: calibration (lightmap / probe SH on the open floor) median ${r.open}, per probe ${r.k.join(' ')} (${r.hits}/${r.of} readings, ${r.ms} ms)`
      : '[webship] probe normalisation: no calibration (no float read-back or no floor): off');
  } catch (err) { console.warn('[webship] probe normalisation calibration failed: off', err); }
}
function withoutMirrors(fn) {
  const was = mirrors.map(m => [m.obj.visible, m.hidden.visible]);
  mirrors.forEach(m => { m.obj.visible = false; m.hidden.visible = true; });
  try { return fn(); } finally { mirrors.forEach((m, i) => { [m.obj.visible, m.hidden.visible] = was[i]; }); }
}

// Lighting scenarios (light_layers.js setScenario, the menu's Scenes page): after the base swap, what the load did
// from lights.json, again from the scenario's (scen null = the scene's own, the real bake): the sky (background +
// fallback environment, cached per scenario), the baked sun of the unlit meshes and the live directional lights, then
// the reflection probes and their irradiance re-captured (they hold the old light; costs what the capture at load
// cost), the unlit fill measured again and the exposure scaled by 2^(EV to - EV from) (?exposure= pins it). The lamp
// layers keep their weights.
async function applyScenarioLights(scen, root, to, from) {
  // the baked sun's shadow map and the probes are redrawn below: every small prop drawn until the next frame has rendered
  // them (main loop: lodRelease), or they would be missing from both
  if (lod) { lod.hold(true); lodRelease = false; }
  if (veg) veg.hold(true);                             // impostors.js: every plant as its mesh, every instance (no lists, no fade)
  const data = scen ? scenarioLights(mainLights, scen) : mainLights;
  root = scen ? root : 'scene/';
  if (!data) { if (lod) lodRelease = true; if (veg) veg.hold(false); return; }
  const t0 = performance.now();
  let skyNew = false;
  if (data.sky && skyTex && params.get('sky') !== '0') {
    try {
      // one decoded sky + environment per scenario, kept: switching back neither reloads nor re-filters it
      let c = skyCache.get(to.id);
      if (c) orientSky(c.tex, data);
      else { const tex = await loadSky(data, root); c = { tex, env: pm.fromEquirectangular(tex).texture }; skyCache.set(to.id, c); }
      skyTex = c.tex; envMap = c.env; skyNew = true;
      setBackdrop(data, c.tex);                          // the scenario's own projection, or none
      setView(view);                                     // background + environment of the lit view
    } catch (err) { console.warn('scenario sky.hdr not loaded', err); }
  }
  // the baked (Static) sun for the meshes without a lightmap, as at load (none in the scenario: off)
  if (!WGPU && params.get('fill') !== '0') {
    const shadowed = !!bakedSun || FILL.shadowedSun === true;
    const sun = setUnlitSun(data.lights, { shadowed });
    if (!sun) FILL.uWsSun.value.setRGB(0, 0, 0);
    if (bakedSun) {
      const { centre, radius } = sceneSphere();
      if (sun) { bakedSun.color.copy(sun.color); bakedSun.position.copy(centre).addScaledVector(sun.toSun, radius * 2); }
      bakedSun.intensity = sun ? sun.intensity : 0;
    }
  }
  // the live (Stationary / Movable) directional lights: aimed, tinted and dimmed like the scenario's (lights.js)
  if (unbaked && unbaked.group) {
    const { centre, radius } = sceneSphere();
    unbaked.group.traverse(o => {
      const l = o.isDirectionalLight && data.lights.find(x => x.type === 'directional' && x.name === o.name);
      if (!l) return;
      o.color.setRGB(...(l.color || [1, 1, 1]));
      if (l.use_temperature && l.temperature) o.color.multiply(kelvinToRGB(l.temperature));
      o.intensity = l.intensity;
      o.position.copy(centre).addScaledVector(new THREE.Vector3(...l.direction), -radius * 2);
    });
  }
  renderer.shadowMap.needsUpdate = true;               // the baked sun's map is rendered once (autoUpdate off)
  const tProbes = performance.now();
  probeScenario = scen ? scen.id : null;
  if (probes.length && !probesCaptured) await captureAllProbes();   // the load-time ?scene= switch: the first capture
  else if (probes.some(p => p.cubeRT)) {
    await refreshProbes({
      clearIrradiance: () => { if (irrOn) clearIrradiance(); },     // the unlit meshes lose the old probes' light first
      recapture: () => {
        useProbes(litEntries, probes, makeMat, false); // as at load: no probe sees its own old reflection
        withoutMirrors(() => recaptureProbes(renderer, scene, probes, { WGPU, hidden: [collider, walkable, viewLights], scenario: probeScenario }));
        useProbes(litEntries, probes, makeMat, probesOn);
      },
      probeSH: async () => { if (irrOn) { await probeSH(renderer, probes); await probeNormCalibrate(); } },
      reevaluate: () => { if (irrOn) reevaluateIrradiance(); },
    });
  }
  const msProbes = performance.now() - tProbes;
  if (!WGPU && FILL.on) await measureFill();
  // not measured again (that would bring a night to middle grey): scaled by the two bakes' exposure bias, as UE's
  // manual exposure differs between the presets; ?exposure= pins it; in VR it waits for the session's end
  if (!params.get('exposure')) {
    const k = exposureFactor(from && from.exposure, to && to.exposure);
    if (renderer.xr.isPresenting) pendingExposure *= k;
    else {
      renderer.toneMappingExposure *= k;
      console.log(`[webship] exposure x${k.toFixed(2)} -> ${renderer.toneMappingExposure.toFixed(2)}`);
    }
  }
  setSpecOcclusion({ strength: specOccStrength(),
                     exposure: renderer.toneMappingExposure });
  if (skyNew && params.get('skykey') !== '0') skyKey();   // loadSky reset the background intensity
  console.log(`[webship] scenario lights: ${(performance.now() - t0).toFixed(0)} ms, of which ${probes.length} probes ` +
              `re-captured in ${msProbes.toFixed(0)} ms`);
  if (lod) lodRelease = true;
  if (veg) veg.hold(false);                            // its lists wait for the redrawn shadow map by themselves (lod.js shadowState)
}

async function measureFill() {
  const { LightProbeGenerator } = await import('three/addons/lights/LightProbeGenerator.js');
  const s = info.start, b = info.bounds_gltf;
  const p = s && s.walkable_under_start ? new THREE.Vector3(...s.floor_gltf)
    : new THREE.Vector3((b.min[0] + b.max[0]) / 2, (b.min[1] + b.max[1]) / 2, (b.min[2] + b.max[2]) / 2);
  p.y += 1.6;
  const rt = new THREE.WebGLCubeRenderTarget(64, { type: THREE.HalfFloatType });
  const cam = new THREE.CubeCamera(0.05, 500, rt);
  cam.position.copy(p);
  const hide = [collider, walkable, viewLights].filter(Boolean), was = hide.map(o => o.visible);
  hide.forEach(o => { o.visible = false; });
  scene.add(cam); cam.update(renderer, scene); scene.remove(cam);
  hide.forEach((o, i) => { o.visible = was[i]; });
  const sh = (await LightProbeGenerator.fromCubeRenderTarget(renderer, rt)).sh;
  rt.dispose();
  const up = sh.getIrradianceAt(new THREE.Vector3(0, 1, 0), new THREE.Vector3());
  const down = sh.getIrradianceAt(new THREE.Vector3(0, -1, 0), new THREE.Vector3());
  const col = v => new THREE.Color(Math.max(v.x, 0), Math.max(v.y, 0), Math.max(v.z, 0));
  setUnlitFill(col(up), col(down));
  console.log('[webship] unlit fill sky', up.toArray().map(v => v.toFixed(3)), 'ground', down.toArray().map(v => v.toFixed(3)));
}

async function main() {
  loading.begin('collision');
  info = await (await fetch('scene/collision.json')).json();
  loading.setTitle(String(info.map || '').split('/').pop());
  loading.vrPanel(renderer, camera, scene, THREE);   // progress panel in VR if a session starts before the load ends
  // packed by compress.mjs (collision_pack.mjs: 16-bit positions + meshopt); bakeCollider turns it back into float
  // world positions at identity transforms, the layout every collision user below expects (a raw export passes through)
  const gltf = await new GLTFLoader().setMeshoptDecoder(MeshoptDecoder).loadAsync('scene/collision.glb');
  loading.finish('collision');
  bakeCollider(gltf.scene);
  gltf.scene.traverse(o => {
    if (!o.isMesh) return;
    if (o.name === 'solid') collider = o;
    if (o.name === 'walkable') walkable = o;
  });
  if (!collider || !walkable) throw new Error('collision.glb needs the meshes "solid" and "walkable"');
  collider.material = solidMat;
  collider.geometry.boundsTree = new MeshBVH(collider.geometry);
  walkable.material = walkMat;
  walkable.visible = false;                 // 3 shows the walkable floor in green
  scene.add(gltf.scene);
  walker = createWalker(collider);

  // lit scene (Tools/editor/ws_gltf.py), GPU-compressed by Tools/three/compress.mjs when available (?raw=1: original)
  let sceneFile = null;
  for (const f of params.get('file') ? [params.get('file')] : params.get('raw') ? ['scene.glb'] : ['scene_c/scene.gltf', 'scene_c.glb', 'scene.glb']) {
    if ((await fetch('scene/' + f, { method: 'HEAD' })).ok) { sceneFile = f; break; }
  }
  // quality tiers (compress.mjs tiers): scene_c/ holds the Quest tier and, when the export has one, says so in its manifest
  // (`tiers.hd.dir`); a desktop GPU loads scene_c_hd/ instead (?tier=quest|hd overrides). Everything beside the scene (layers,
  // scenarios, probes, lights, collision) stays in scene_c/ / scene/: `sideUrl` below, not the gltf's own folder.
  if (sceneFile === 'scene_c/scene.gltf' && !params.get('file')) {
    let hd = null;
    try { const r = await fetch('scene/scene_c/manifest.json'); if (r.ok) hd = ((await r.json()).tiers || {}).hd || null; if (hd && !/^[\w-]+$/.test(hd.dir || '')) hd = null; } catch { /* optional */ }
    const t = chooseTier({ ua: UA, gpu: GPU, query: params.get('tier'), hasHd: !!(hd && hd.dir), native: NATIVE,
      coarse: typeof matchMedia === 'function' && matchMedia('(pointer: coarse)').matches });
    console.log(`[webship] tier ${t.tier}: ${t.why}`);
    if (t.tier === 'hd') { sceneFile = `${hd.dir}/scene.gltf`; }
  }
  if (sceneFile) {
    const sideUrl = /^scene_c(_hd)?\//.test(sceneFile) ? 'scene/scene_c/' : 'scene/' + sceneFile.replace(/[^/]*$/, '');
    hud.textContent = 'Loading the lit scene…';
    await loading.loadManifest(sceneFile);               // scene_c/manifest.json: the byte totals up front
    loading.begin('scene');
    const ktx2 = new KTX2Loader().setTranscoderPath(BASIS_PATH).setWorkerLimit(loading.workerLimit())
      .detectSupport(renderer);
    const sl = new GLTFLoader().setKTX2Loader(ktx2).setMeshoptDecoder(MeshoptDecoder);
    const sg = await sl.loadAsync('scene/' + sceneFile, ev => {
      if (ev.total) hud.textContent = `Loading the lit scene… ${Math.round(100 * ev.loaded / ev.total)}%`;
      loading.gltfProgress(ev);
    });
    loading.finish('scene'); loading.finish('textures');
    // sharp textures at grazing angles: anisotropic filtering on the colour and normal maps (the lightmaps are smooth; skip);
    // the KTX2 files carry their mip chain (compress.mjs), so the minification filter is the mipmapped one
    // WebGPURenderer (?post=) has no .capabilities: its own getMaxAnisotropy()
    const maxAniso = renderer.capabilities ? renderer.capabilities.getMaxAnisotropy() : renderer.getMaxAnisotropy ? renderer.getMaxAnisotropy() : 1;
    // the lightmap set this device draws (lightmap_decode.js LM_OPTS.set): the Quest tier's own atlases when the export
    // carries them (cycles_lightmaps.mjs webshipQuest), else the main set; ?lmset=quest|desktop forces
    LM_OPTS.term = ['d', 's', 'e', 'r', 't'].includes(params.get('wsterm')) ? params.get('wsterm') : null;   // debug: lightmap.js termDebug
    LM_OPTS.set = ['quest', 'desktop'].includes(params.get('lmset')) ? params.get('lmset') : (DEVICE_TIER === 'quest' ? 'quest' : 'desktop');
    // the materials' own textures only: parser.getDependencies('texture') would load (download) every texture of the
    // glTF, the other tier's lightmap set included
    try {
      const seen = new Set();
      sg.scene.traverse(o => {
        if (!o.isMesh) return;
        for (const m of Array.isArray(o.material) ? o.material : [o.material]) {
          if (!m) continue;
          for (const k of ['map', 'normalMap', 'roughnessMap', 'metalnessMap', 'emissiveMap', 'aoMap', 'alphaMap', 'specularIntensityMap', 'specularColorMap', 'sheenColorMap', 'clearcoatMap', 'transmissionMap']) {
            const t = m[k];
            if (!t || seen.has(t) || !t.isCompressedTexture) continue;
            seen.add(t);
            t.anisotropy = maxAniso;
            if (t.mipmaps && t.mipmaps.length > 1) { t.minFilter = THREE.LinearMipmapLinearFilter; t.needsUpdate = true; }
          }
        }
      });
    } catch (err) { console.warn('texture filtering not set', err); }
    // probe normalisation by the lightmap (?probenorm=0 off, =lo,hi[,glossy]) and geometric specular AA (?specaa=0 off,
    // =sigma2[,kappa]): lightmap_decode.js PROBE_NORM / SPEC_AA, PLAN_BLENDER_BAKE 6e items 4 + 7; set before any material
    Object.assign(PROBE_NORM, probeNormOptions(params.get('probenorm')));
    Object.assign(SPEC_AA, specAAOptions(params.get('specaa')));
    // C4 (Cycles lightmaps only): the directional term's reconstruction (?lmdir=0 at the geometric normal, =nl
    // non-linear, =1 linear at the shading normal) and SH specular (?shspec=0 off, =k[,rough0,rough1[,share]]; ?shspecaa=1
    // gates it on the specular-AA-widened roughness instead of the material's own, as C4 did)
    LM_OPTS.dirMode = lmDirParam(params.get('lmdir'));
    // X1 (lightmap_decode.js SUN_MASK): a Cycles exterior whose sun was baked as a visibility mask gets it live;
    // ?sunmask=0 unmasked (debug), ?sunnear=<radius m>[,<map px>[,<fade>]] the real-time shadow map near the viewer
    Object.assign(SUN_MASK, sunMaskOptions(params.get('sunmask'), params.get('sunnear'), params.get('sunspec')));
    Object.assign(SH_SPEC, shSpecOptions(params.get('shspec')), { aa: params.get('shspecaa') === '1' });
    console.log(`[webship] probe normalisation ${PROBE_NORM.on ? `on (ratio ${PROBE_NORM.lo}-${PROBE_NORM.hi}, glossy x${PROBE_NORM.glossy})` : 'off'}; ` +
      `specular AA ${SPEC_AA.on ? `on (sigma2 ${SPEC_AA.sigma2}, kappa ${SPEC_AA.kappa})` : 'off'}`);
    if (WGPU) { const n = await import('./lightmap_node.js'); n.setProbeNormNodeUniforms(); n.setSpecAANodeUniforms(); n.setShSpecNodeUniforms(); makeMat = n.makeNodeMaterial; }
    else { setProbeNormUniforms(); setSpecAAUniforms(); setShSpecUniforms(); makeMat = makeMaterial; }
    // the baked sun for the meshes without a lightmap (lightmap.js FILL): set before their materials are made
    loading.begin('lights');
    const lr = await fetch('scene/lights.json');
    mainLights = lr.ok ? lightsOn(await lr.json()) : null;   // a light off in the bake (affects_world false): 0
    // ?scene=<id>: a lighting scenario from the start (light_layers.js). The load is the real bake's, exposure measured
    // on it like every load; one switch at the end of the load (probes captured once, for the scenario; exposure x
    // 2^(EV scenario - EV real))
    const scen = await initialScenario(sideUrl, params.get('scene'));
    const lightData = mainLights;
    // shadowed (default): the baked sun as a real light with a static shadow map, for the unlit meshes only; not when
    // the map has an unbaked (Stationary / Movable) directional light, which must light the lightmapped meshes too
    const liveSun = lightData && (lightData.lights || []).some(l => l.type === 'directional' &&
      !String(l.mobility || '').toLowerCase().includes('static'));
    const unlitSun = !WGPU && params.get('fill') !== '0' && lightData &&
      setUnlitSun(lightData.lights, { shadowed: !liveSun && params.get('sunshadow') !== '0' });
    // a scenario with a Static sun while the real bake has none (a night real bake): the unlit meshes' fill and the
    // shadowed baked-sun light are set up now, at 0, because their materials fix both when they compile; the switch
    // then aims and lights it. (WebGPU, ?post=: no fill path, scenario suns don't reach the unlit meshes.)
    const scenarioSun = !WGPU && params.get('fill') !== '0' && !unlitSun &&
      await scenarioSuns(sideUrl);
    const sunShadowed = !liveSun && params.get('sunshadow') !== '0';
    if (scenarioSun) { FILL.on = true; FILL.shadowedSun = sunShadowed; }
    LM_OPTS.directional = params.get('dirlm') !== '0';   // ?dirlm=0: UE's constant Directionality 0.6 (A/B)
    BICUBIC.on = params.get('bicubic') !== '0';           // ?bicubic=0: bilinear lightmaps (lightmap_bicubic.js, A/B)
    LM_OPTS.leafLight = params.get('leaflight') !== '0';   // ?leaflight=0: no sun through leaves, three's shadow offset
    if (params.get('leafspec') !== null && Number(params.get('leafspec')) >= 0) LM_OPTS.leafSpec = Number(params.get('leafspec'));   // ?leafspec=<k>: the probe reflection on foliage x k, overriding the default
    // ?plantamb=0: the plants' ambient as before item 2 (per-mesh SH, no floor visibility, probe reflection at 0.25); the
    // WebGPU path (?post=, lightmap_node.js) does not have it
    Object.assign(PLANT_AMB_OPTS, plantAmbOptions(WGPU ? '0' : params.get('plantamb')));
    // ?a2c=0: foliage cut-outs alpha-tested only. On with MSAA (the canvas's antialias, which three's WebXR layer copies)
    A2C.on = a2cWanted({ param: params.get('a2c'), webgpu: !!WGPU, antialias: !WGPU && (renderer.getContext().getContextAttributes() || {}).antialias });
    if (A2C.on) guardShadowPass(renderer);
    Object.assign(LEAF_VAR_OPTS, leafVarOptions(params.get('leafvar')));   // ?leafvar=0 off, ?leafvar=<k> scales the amplitudes
    // ?canopy=0: the leaf cards' own normals (no canopy normal); ?canopy=<k> every class's weight, ?canopy=<leaf>,<grass>
    Object.assign(CANOPY_OPTS, canopyOptions(WGPU ? '0' : params.get('canopy')));
    // a Blender scene's plants lit by the Cycles-baked irradiance volume (vegetation.js, Docs/PLAN_BLENDER_BAKE.md X2):
    // vegetation.json + vegetation/volume.bin beside the scene; ?veg=0 off, ?vegao=<k>[,n] the vertex occlusion's strength (,n: over its material's mean),
    // ?vegtrans=<k> x the leaves' translucency. WebGL only (the WebGPU path keeps the bake's per-plant constants)
    const vo = vegOptions(WGPU ? '0' : params.get('veg'), params.get('vegao'), params.get('vegtrans'));
    VEG.aoK = vo.aoK; VEG.aoNorm = vo.aoNorm; VEG.transK = vo.transK;
    if (vo.on) {
      try {
        if (await loadVegetation('scene/')) {
          const pv = prepareVegetation(sg.scene);
          console.log(`[webship] vegetation: ${pv.meshes} plant meshes, ${pv.withAo} with vertex occlusion`);
        }
      } catch (err) { console.warn('[webship] vegetation volume not loaded', err); }
    }
    // the variant options' material library (material_library.js): the swatches leave the scene before anything sees them
    const matLibrary = takeLibrary(sg.scene);
    const r = await applyEpicLightmaps(sg, makeMat);
    vegSide = sideUrl; vegKtx2 = ktx2; vegParser = sg.parser;
    litEntries = r.entries;
    // the plants' height fraction for the inner-canopy darkening (foliage.js): one attribute per foliage geometry
    if (LEAF_VAR_OPTS.on && !WGPU) {                    // the WebGPU path (lightmap_node.js) does not read it
      let n = 0;
      sg.scene.traverse(o => {
        if (o.isMesh && !isMergedMesh(o) && [].concat(o.material).some(m => m && isFoliage(m) && !m.lightMap)) n += addLeafDepth(o.geometry, THREE) ? 1 : 0;
      });
      console.log(`[webship] foliage variation: ${n} plant geometries`);
    }
    // the canopy normals (canopy.js): one Int8 vec3 attribute per leaf geometry, around its plant's leaf bounds
    if (CANOPY_OPTS.on && !WGPU) {
      const t0 = performance.now();
      const n = addCanopyToScene(sg.scene, THREE, { isPlant: isFoliage, skip: isMergedMesh });
      console.log(`[webship] canopy normals: ${n} leaf geometries, ${(performance.now() - t0).toFixed(0)} ms`);
    }
    applyMaterialFeatures(sg.scene, { params, headset: NATIVE || /OculusBrowser|Quest/i.test(UA) });   // clearcoat / sheen floors; transmission -> clear glass on a headset
    // light switches through baked lighting layers (light_layers.js; scene_c/layers.json, absent = none; ?lights=Name:0.5)
    // the layers' lightmaps load on the first switch when the switches start as the bake had its lamps (light_layers.js;
    // ?lights=baked asks for that); at start otherwise, and for ?scene= or ?layers=eager (A/B). probeFor: materials
    // remade after the probe capture keep their probe
    const layers = await loadLightLayers({ url: sideUrl, gltf: sg, entries: litEntries, make: makeMat, ktx2, quest: NATIVE || /OculusBrowser|Quest/i.test(UA), param: params.get('lights'), maxTextures: WGPU ? 16 : renderer.capabilities.maxTextures, maxTextureSize: WGPU ? 8192 : renderer.capabilities.maxTextureSize, reserve: shadowReserve(lightData, { bakedSun: params.get('sunshadow') !== '0' }) + (scenarioSun && sunShadowed ? 1 : 0) + (SSR_OPTS.on ? 1 : 0),
      probeFor: () => (probesOn ? pickProbe : () => null), eager: !!scen || params.get('layers') === 'eager', bakeLights: mainLights });
    start = scenarioStart(layers && scen ? scen.id : null);
    sg.scene.traverse(o => { if (o.isMesh) o.raycast = () => {}; });   // walking and teleport use the collision
    visual = sg.scene;
    scene.add(visual);
    pm = new (WGPU ? WGPU.PMREMGenerator : THREE.PMREMGenerator)(renderer);
    envMap = pm.fromScene(new RoomEnvironment(), 0.04).texture;     // fallback when there are no probes (P)
    // the real sky (before the probe capture, so the probes and the glass reflect it too)
    if (lightData && lightData.sky && params.get('sky') !== '0') {
      try {
        skyTex = await loadSky(lightData);
        envMap = pm.fromEquirectangular(skyTex).texture;              // the fallback environment is the sky too
        if (layers) skyCache.set(null, { tex: skyTex, env: envMap });
        visual.traverse(o => { if (/^WS_HDRISky/.test(o.name)) o.visible = false; });   // the flat-colour dome
        scene.background = skyTex;
        setBackdrop(lightData, skyTex);                // the ground-projected sky when lights.json has one
      } catch (err) { console.warn('sky.hdr not loaded', err); }
    }
    visualInfo = `${sceneFile}: ${r.lit} meshes with lightmaps` + (r.skipped ? `, ${r.skipped} without` : '');

    // lights the lightmaps don't hold: Stationary / Movable direct light, e.g. the sun (Tools/editor/ws_lights.py).
    // Before the probe capture, so the probes see the sun patches too.
    if (lightData && params.get('lights') !== '0') {
      const b = info.bounds_gltf;
      unbaked = addUnbakedLights(scene, visual, lightData,
        new THREE.Box3(new THREE.Vector3(...b.min), new THREE.Vector3(...b.max)),
        { shadowSize: Number(params.get('shadow') || 4096),
          ...(params.has('localshadows') ? { maxLocalShadows: Number(params.get('localshadows')) } : {}) });
      if (unbaked.added.length) {
        renderer.shadowMap.enabled = true;
        if (!WGPU) renderer.shadowMap.type = THREE.PCFShadowMap;
      }
      console.log('unbaked lights', unbaked.added, 'skipped', unbaked.skipped);
      if (layers) layers.attachLights(unbaked);
    }
    if (unlitSun && !liveSun && params.get('sunshadow') !== '0') bakedSun = addBakedSun(unlitSun);
    else if (scenarioSun && sunShadowed) bakedSun = addBakedSun({ color: new THREE.Color(1, 1, 1), intensity: 0, toSun: new THREE.Vector3(0, 1, 0) });
    if (!WGPU) setupSunMask(unlitSun);
    loading.finish('lights');

    // local reflection probes from UE's reflection captures (Tools/editor/ws_probes.py) and, for a Blender scene, the
    // add-on's (probes_blender.json, Docs/PLAN_BLENDER_BAKE.md L5: the artist's light probes or one per room, each with
    // its Cycles panorama). ?bprobes=0 ignores the Blender file, ?bprobes=place keeps its placement and captures here
    loading.begin('probes');
    const pr = await fetch('scene/probes.json');
    const bmode = params.get('bprobes') ?? '1';
    if (params.get('bprobek') === 'cal') BAKED_NORM.k = 0;           // measured like a live capture
    else if (Number(params.get('bprobek')) > 0) BAKED_NORM.k = Number(params.get('bprobek'));
    const bp = bmode !== '0' && params.get('probes') !== '0'
      ? await fetch('scene/probes_blender.json').then(r => (r.ok ? r.json() : null)).catch(() => null) : null;
    if ((pr.ok || bp) && params.get('probes') !== '0') {
      const probeData = pr.ok ? await pr.json() : { probes: [], planar: [] };
      // Blender's first: probePicker takes the smallest box holding a mesh, so a room's tile wins over UE's big sphere
      const bl = bp ? loadBlenderProbes(bp, { mode: bmode === 'place' ? 'place' : 'baked', quest: DEVICE_TIER === 'quest' }) : [];
      if (bl.some(p => p.baked)) {
        const r = await loadBakedProbes(bl, 'scene/', HDRLoader);
        console.log(`[webship] Blender probes: ${bl.length} (${bp.placement && bp.placement.placement}), ${r.loaded} Cycles panoramas (${DEVICE_TIER} tier) in ${r.ms.toFixed(0)} ms`);
      } else if (bl.length) console.log(`[webship] Blender probes: ${bl.length} (${bp.placement && bp.placement.placement}), captured here`);
      probes = [...bl, ...loadProbes(probeData, { first: bl.length })];
      // plus automatic box probes over the walkable floor (reflections.js autoProbes): ?autoprobes=<max> (default
      // 24, 0 = off), ?probecell=<m> (default: the floor's longest side / 6, 2-6 m: reflections.js autoCell); only
      // where Blender's probes do not reach (their influence boxes)
      const autoMax = Number(params.get('autoprobes') ?? 24);
      if (autoMax > 0) {
        const auto = autoProbes(walkable, collider, { maxProbes: autoMax, cell: Number(params.get('probecell')) || null,
                                                      first: probes.length, covered: bl.map(p => p.box) });
        probes.push(...auto);
        console.log(`[webship] probes: ${bl.length} from Blender + ${probes.length - auto.length - bl.length} from UE + ${auto.length} automatic`);
      }
      // ?scene=<id>: the probes wait for the switch to the scenario at the end of the load (captured once, for it)
      if (probes.length && !start.deferProbes) await captureAllProbes();
      // planar mirrors at UE's PlanarReflection actors (after the probe capture: no mirror inside the cube maps)
      // plus a Blender scene's own mirrors (probes_blender.json "planar": flat, smooth, metallic surfaces the add-on
      // found, Docs/PLAN_BLENDER_BAKE.md "Vol3 with the owner's render settings"): on both tiers, the owner's choice for Quest
      // (2026-12-15): one more scene render only while the mirror is seen (mirrorSeen; Vol3's bedroom at the Quest tier on
      // the RTX: GPU 0.32 -> 1.33 ms, CPU 0.4 -> 2.5 ms). ?bmirrors=0 leaves them to the probes. Vol3's bedroom mirror:
      // -0.16 stop against Cycles (the probe's reflection: -1.9 desktop / -2.0 Quest)
      const bOn = params.get('bmirrors') ? params.get('bmirrors') !== '0' : true;
      const bPlanar = bOn && bp && bp.planar ? bp.planar : [];
      if (params.get('mirrors') !== '0') mirrors = await addMirrors(scene, visual, [...(probeData.planar || []), ...bPlanar], WGPU, { res: Number(params.get('mirrorres')) || null, collider });
      if (mirrors.length) console.log(`[webship] planar mirrors: ${mirrors.map(m => `${m.name} on ${m.hidden.name} (${m.material}, ${m.width} x ${m.height} m)`).join('; ')}`);
    }
    if (unlitSun || scenarioSun) await measureFill();
    loading.finish('probes');
    if (params.get('exposure')) renderer.toneMappingExposure = Number(params.get('exposure'));

    // interaction, from the project's variants.json (same file as the Unreal APK): grabbable props + variant menu
    const vr = await fetch('scene/variants.json');
    const vdata = vr.ok ? await vr.json() : {};
    const ictx = { scene, visual, collider, entries: litEntries, make: makeMat, library: matLibrary,
                   probeFor: () => (probesOn ? pickProbe : () => null) };
    grab = createGrab(ictx, vdata.grabbable);
    if (params.get('contactshadow') !== '0') contact = createContactShadows({ scene, collider, grab });
    variants = createVariants(ictx, vdata, { showUnavailable: DEBUG });
    if (layers) { variants.setLights(layers); visualInfo += `<br>light switches: ${layers.summary} (V, Lights)`; }
    if (layers && layers.scenarios.length > 1) { layers.setEnvironment(applyScenarioLights); variants.setScenes(layers); }
    lightLayers = layers;
    visualInfo += `<br>${grab.items.length} grabbable (F) · variants: ${variants.summary() || 'none'} (V)`;
    // glass tint presets (glass.js): ?glass=<preset>, the Glass page of the menu; a project's own scene/glass_presets.json wins
    const gp = presetsOrDefault(await fetch('scene/glass_presets.json').then(r => (r.ok ? r.json() : null)).catch(() => null));
    glass = createGlass({ root: visual, presets: gp, initial: presetFromParam(params.get('glass'), gp), setHook: setGlassHook });
    if (glass.count() || DEBUG) {
      variants.setPage('glass', { tab: 'Glass', title: 'Glass tint', cols: 2, items: () => gp.map(p => ({ id: p.id, label: p.label })),
        selected: id => (glass.current() || 'clear') === id, press: id => glass.set(id), onChange: cb => glass.onChange(cb) });
      visualInfo += `<br>glass: ${glass.count()} materials, tint presets in the menu`;
    }
  }

  // WebXR (Quest Browser...): WebGLRenderer only; the WebGPU post-effects path stays desktop
  if (!WGPU && navigator.xr && collider) {
    // comfort options: ?move=teleport (no stick walking), ?turn=smooth, ?snap=<deg>, ?vignette=<0..1> (0 = off)
    xr = createXR({ renderer, scene, rig, camera, collider, grab, menu: variants,
                    onTeleport: p => { marker.position.copy(p); marker.visible = true; },
                    floorY: info.bounds_gltf.min[1],
                    onFall: () => { flash('fell out of the model: back to start'); xr.teleportTo(startPos); } },
                  { move: params.get('move') || 'both', turn: params.get('turn') || 'snap',
                    snapDeg: Number(params.get('snap')) || undefined,
                    vignette: params.get('vignette') != null ? Number(params.get('vignette')) : undefined,
                    tick: params.get('uisound') !== '0', muted: () => !!sound && sound.isMuted(),
                    // the app: controller + hand models from its own files (no CDN), Touch Plus on a Quest 3 (native.js)
                    native: NATIVE ? { profiles: NATIVE_PATHS.profiles, hands: NATIVE_PATHS.hands,
                                       controllerProfiles: nativeControllerProfiles(GPU) } : null });
    loading.setVrPlace(xr.placeAtLeftHand);
    if (params.get('foveation')) renderer.xr.setFoveation(Number(params.get('foveation')));
    if (params.get('xrscale')) renderer.xr.setFramebufferScaleFactor(Number(params.get('xrscale')));
    const vrb = NATIVE ? null : VRButton.createButton(renderer, { optionalFeatures: PAGE_FEATURES });
    if (vrb) {
    document.body.appendChild(vrb);
    setTimeout(() => Object.assign(vrb.style, { top: '10px', bottom: 'auto', left: 'auto', right: '10px' }), 0);
    // VRButton's own texts don't say what to do: rewrite them (it sets them asynchronously)
    const vrTexts = { 'VR NOT SUPPORTED': 'VR: open this page in the Quest Browser',
                      'WEBXR NEEDS HTTPS': 'VR needs an https:// link', 'VR NOT ALLOWED': 'VR was blocked: allow it in the browser', 'WEBXR NOT AVAILABLE': 'VR: open this page in the Quest Browser' };
    new MutationObserver(() => {
      const t = vrTexts[vrb.textContent.trim()];
      if (t) { vrb.textContent = t; vrb.classList.add('novr'); vrb.title = 'This browser has no VR headset. On a Meta Quest, open the same link in the Browser app and press ENTER VR.'; }
    }).observe(vrb, { childList: true, characterData: true, subtree: true });
    }
    renderer.xr.addEventListener('sessionstart', () => {
      if (deskHeld) deskGrab();
      look.unlock();
      if (mode === 'orbit') setMode('walk');
      const d = camera.getWorldDirection(new THREE.Vector3());
      xr.enterAt(walker.feet(), Math.atan2(-d.x, -d.z));
      if (variants) variants.enterVR(rig);
    });
    renderer.xr.addEventListener('sessionend', () => {
      if (variants) variants.leaveVR();
      // back on the desktop where the headset was
      const head = camera.getWorldPosition(new THREE.Vector3()), floorY = rig.position.y;
      const d = camera.getWorldDirection(new THREE.Vector3());
      rig.position.set(0, 0, 0); rig.rotation.set(0, 0, 0); rig.updateMatrixWorld(true);
      walker.placeOnFloor(new THREE.Vector3(head.x, floorY, head.z));
      walker.eye(camera.position);
      d.y = 0;
      if (d.lengthSq() > 1e-6) camera.lookAt(camera.position.clone().add(d.normalize()));
    });
  }
  loading.begin('effects');
  if (post) {
    if (params.get('strength')) fxStrength = Number(params.get('strength'));
    fx = (await import('./post.js')).createPost(postKinds, renderer, scene, camera, { strength: fxStrength, look: LOOK });
  }
  setView(params.get('view') || (visual ? 'scene' : 'collision'));

  marker = new THREE.Mesh(new THREE.RingGeometry(0.15, 0.25, 32).rotateX(-Math.PI / 2),
                          new THREE.MeshBasicMaterial({ color: 0xffdd33, side: THREE.DoubleSide }));
  marker.visible = false; scene.add(marker);

  const b = info.bounds_gltf, s = info.start;
  if (s && s.walkable_under_start) {
    startPos = new THREE.Vector3(...s.floor_gltf);
    startDir = new THREE.Vector3(...s.forward_gltf).normalize();
  } else {
    // no start point: the middle of the model, dropped from just under its top
    startPos = new THREE.Vector3((b.min[0] + b.max[0]) / 2, b.max[1] - HEIGHT - 0.1, (b.min[2] + b.max[2]) / 2);
    startDir = new THREE.Vector3(0, 0, -1);
    flash('no start point with floor under it: starting in the middle of the model (use orbit + double-click)');
  }
  resetToStart();
  if (params.get('pos')) {
    walker.placeOnFloor(new THREE.Vector3(...params.get('pos').split(',').map(Number)));
    walker.eye(camera.position);
  }
  if (params.get('dir')) camera.lookAt(camera.position.clone().add(new THREE.Vector3(...params.get('dir').split(',').map(Number))));
  const startPose = decodePose(params);                // ?yaw= ?pitch= (degrees; pose.js): the share link of photo mode
  if (startPose && (startPose.yaw !== undefined || startPose.pitch !== undefined)) {
    camera.rotation.set((startPose.pitch || 0) * Math.PI / 180, (startPose.yaw || 0) * Math.PI / 180, 0, 'YXZ');
  }
  if (SSR_OPTS.on && visual) ssr = createSSR({ renderer, scene, camera, half: SSR_OPTS.half, look: LOOK });
  if (ssr && renderer.xr) renderer.xr.addEventListener('sessionend', () => ssr.invalidate());   // the history is the desktop view's
  photo = createPhoto({ get size() { return touch && touch.active ? touchPhotoSize() : null; }, THREE, renderer, scene, camera, flash, webgpu: !!WGPU, look: LOOK, around: (fn, vr) => (vr && xr ? xr.hidden(fn) : ssr && !vr ? ssr.withOn(fn) : fn()), sceneName: () => String(info.map || '').split('/').pop().replace(/\.[^.]*$/, ''), pose: currentPose });
  if (variants) variants.setPage('photo', { tab: 'Photo', title: 'Photo', cols: 1,
    items: () => [{ id: 'shot', label: 'Take photo' }], press: () => photo.request(), status: () => photo.state.status || (renderer.xr.isPresenting ? `Saves what you see (${VR_SIZE[0]} x ${VR_SIZE[1]}) and shows a link to this view as a QR code.` : 'Saves what you see as a PNG and shows a link to this view as a QR code (key K).'),
    picture: { canvas: photo.qr, size: 104, has: () => photo.hasQr() }, onChange: cb => photo.onChange(cb) });
  // Sketchfab attribution (credits.js): a Credits page, only when scene/credits.json exists and lists a model
  if (variants) {
    const credits = await loadCredits();
    if (credits.length) variants.setPage('credits', creditsPage(credits));
  }
  // auto exposure, once, from the start view: UE's eye adaptation brightens a dim (sun + sky only) interior bake,
  // a fixed exposure 1.0 here leaves it near black. ?exposure= wins; [ ] still adjust it. With the Blender look the
  // exposure is Blender's own (fixed, as the Cycles render): auto exposure only on request, ?autoexp=1 (or ?autoexposure=1)
  const autoAsked = params.get('autoexp') === '1' || params.get('autoexposure') === '1';
  const autoOff = params.get('autoexp') === '0' || params.get('autoexposure') === '0';
  if (visual && !WGPU && !params.get('exposure') && !autoOff && (!LOOK || autoAsked)) {
    const e = measureExposure();
    if (e) { renderer.toneMappingExposure = e; console.log(`[webship] auto exposure ${e.toFixed(2)}`); }
  }
  // specular occlusion (lightmap_decode.js): the probe reflection fades where the diffuse indirect is dim, relative to
  // the level that exposes to middle grey; ?specocc=0 off, =<k> scales (default 1)
  setSpecOcclusion({ strength: specOccStrength(),
                     exposure: renderer.toneMappingExposure });
  if (skyTex && params.get('skykey') !== '0') skyKey();
  // ?scene=: now (exposure measured on the real bake above) the one switch to the scenario
  await start.finish({ switchTo: id => lightLayers.setScenario(id) }).catch(async e => {
    console.warn('[webship] ?scene= switch failed: the real bake stays', e);
    if (probes.length && !probesCaptured) await captureAllProbes();
  });
  // foliage clusters + impostors (impostors.js, VEGETATION.md item 7): after the probes' irradiance (the plants' own
  // materials are the impostors' templates). ?clusters=0 one InstancedMesh per plant mesh as exported, ?imp=0 no impostors,
  // ?imp=<k> every switch distance x k, ?impgrass=0|1 the grass species, ?impblend=1 the nearest frame only. WebGL only.
  // The foliage budget follows the DEVICE's tier (grass_thin.js foliageTier: a headset, phone or software renderer = quest,
  // a desktop GPU = hd; ?tier= forces it), not the scene tier loaded (an export without an HD tier loads scene_c/ everywhere).
  // ?grassthin=0 off, ?grassthin=<k> on at any tier with every distance x k (VEGETATION.md item 8).
  const fTier = foliageTier({ ua: UA, gpu: GPU, query: params.get('tier'), native: NATIVE,
    coarse: typeof matchMedia === 'function' && matchMedia('(pointer: coarse)').matches });
  const thinOpts = grassThinOptions(params.get('grassthin'), { tier: fTier });
  if (visual && !WGPU && vegParser && (params.get('imp') !== '0' || params.get('clusters') !== '0' || thinOpts.on)) {
    try {
      veg = installVegetation({ scene, visual, parser: vegParser, entries: litEntries, ktx2: vegKtx2, sideUrl: vegSide,
        opts: { imp: impostorOptions(params.get('imp'), { grass: params.get('impgrass'), blend: params.get('impblend') }),
                clusters: clustersOptions(params.get('clusters')), irr: irrOn, thin: thinOpts } });
      console.log(`[webship] foliage budget: tier ${fTier}, grass thinning ${thinOpts.on ? `on (x${thinOpts.k}, ${thinOpts.curve.near}-${thinOpts.curve.far} m)` : 'off'}`);
      veg.ready.then(() => console.log(`[webship] vegetation: ${veg.summary()} (clusters ${veg.stats.msClusters} ms, impostors ${veg.stats.msImpostors} ms` +
        (veg.stats.skipped.length ? `; skipped ${veg.stats.skipped.map(x => x.id + ': ' + x.why).join('; ')}` : '') + ')'))
        .catch(e => console.warn('[webship] impostors failed', e));
    } catch (err) { console.warn('[webship] vegetation clusters failed, off', err); veg = null; }
  }
  if (NATIVE && xr) {
    // the app is VR only: offer the session at launch (the host grants it, xr.autoEnter), and quit when it ends
    // (the VRButton's features + the page's, native.js: 'layers' = the projection layer + multiview, as in the browser)
    const init = { optionalFeatures: XR_OPTIONAL_FEATURES };
    const go = s => { s.addEventListener('end', () => window.close()); return renderer.xr.setSession(s); };
    (navigator.xr.offerSession ? navigator.xr.offerSession('immersive-vr', init) : navigator.xr.requestSession('immersive-vr', init))
      .then(go).catch(e => console.error('[webship] XR session refused', e));
  }
  tour = await createTour({ renderer, camera, rig, collider, menu: variants, walker: () => walker, xr: () => xr, flash,
                            walk: () => { if (mode !== 'walk') setMode('walk'); }, scaleExposure }, params);   // ?tour=auto|0|<n>, ?dwell=<s>
  const particles = await createParticles({ scene, renderer, camera, fx: params.get('fx'),   // ?fx=0 off, ?fx=rain|snow weather
    isVR: NATIVE || /OculusBrowser|Quest/i.test(UA),
    irradianceAt: probes.some(p => p.sh) ? createIrradianceField(probes, { collider }).irradianceAt : null });
  // ?overdraw=1 (alpha-tested, kept fragments) | all (every foliage fragment): the foliage overdraw view (overdraw.js), desktop
  if (visual && !WGPU && overdrawMode(params.get('overdraw'))) overdraw = createOverdraw(renderer, scene, camera, { mode: overdrawMode(params.get('overdraw')) });
  window.__app = { THREE, scene, rig, camera, renderer, walker, grab, variants, xr, collider, lightLayers, veg, ssr,
    probes: () => probes,                              // the reflection probes (view_shots.mjs lists them)
    foliage: { tier: fTier, thin: thinOpts, overdraw: mode => createOverdraw(renderer, scene, camera, { mode }), drawSplit: () => drawSplit(renderer, scene, camera) } };
  // the Rooms list (rooms.js, rooms.json) was removed on 2026-12-22: the automatic segmentation was not stable (3 to 6
  // rooms on one flat for a 10 % change of grid, 1 to 32 on one gallery across machines). R is back to start again.
  menuHint({ renderer, menu: variants });      // the first VR session: how to open the menu
  window.__ready = true;
  if (touch) {
    if (variants) { touch.setMenu(true, false); variants.onToggle(open => touch.setMenu(true, open)); }
    if (touch.active) flash('Circle: walk. Drag: look around. Tap the floor: go there.');
  }
  loading.ready();                                     // fade from black into the start view, help collapsed

  // ambient sounds (audio.js, scene/audio/audio.json): after the scene is visible, never awaited (decoding takes its time).
  // The AudioContext starts when the page gets a gesture (click, key, ENTER VR, a controller's select); ?audio=0 off; X or
  // the menu's Sound page mutes (remembered). No sounds in the scene = no entry anywhere.
  createAudio({ THREE, camera, scene, param: params.get('audio'), fetchJson: async u => { const r = await fetch(u); return r.ok ? r.json() : null; },
                onChange: () => soundPage && soundPage.refresh() })
    .then(a => {
      sound = a;
      if (!a) return;
      if (renderer.xr) renderer.xr.addEventListener('sessionstart', () => {
        a.unlock();                                                 // the session start is itself a gesture
        const ses = renderer.xr.getSession && renderer.xr.getSession();
        if (ses) for (const ev of ['selectstart', 'squeezestart']) ses.addEventListener(ev, a.unlock, { once: true });
      });
      if (variants) soundPage = variants.setPage('sound', { tab: 'Sound', title: 'Sound', cols: 1,
        items: () => [{ id: 'mute', label: a.isMuted() ? 'Turn sound on' : 'Turn sound off' }],
        press: () => { a.toggle(); return true; },
        status: () => (a.isMuted() ? 'Sound is off.' : a.state() === 'running' ? `Playing ${a.count} ambient ${a.count === 1 ? 'sound' : 'sounds'}.` : 'Starts at your first click.'),
        onChange: () => {} });
    }).catch(err => console.warn('[webship] sound setup failed', err));

  // distance culling of small props (lod.js): once the frozen Static sun shadow map has been rendered, never with live
  // shadow lights; ?cull=0 off. Grabbables stay out (a grab re-parents them; compress already leaves them alone).
  let lodWait = !!visual && params.get('cull') !== '0';
  const tryLod = () => {
    const st = shadowState(renderer.shadowMap);
    if (st === 'pending') return;
    lodWait = false;
    if (st === 'live') { console.log('[webship] distance culling off: live shadow lights redraw their shadow map every frame'); return; }
    const held = new Set(grab ? grab.items.map(i => i.obj) : []);
    lod = installLod(visual, { exclude: o => { for (let p = o; p; p = p.parent) if (held.has(p)) return true; return false; } });
    if (lod.total) console.log(`[webship] distance culling: ${lod.total} small props`);
  };

  const clock = new THREE.Clock();
  const vegEye = new THREE.Vector3();
  let frames = 0, fpsT = 0, fps = 0;
  renderer.setAnimationLoop(() => {
    const dt = Math.min(clock.getDelta(), 0.1);
    if (lodWait) tryLod();
    if (lodRelease && shadowState(renderer.shadowMap) !== 'pending') { lod.hold(false); lodRelease = false; }
    quality.tick();
    updateWind(performance.now() / 1000);              // foliage sway: one shared time uniform (wind.js)
    if (photo) photo.pump();                           // a requested photo is made here, at the top of the frame
    if (particles) particles.update(dt);               // uniforms only: time, camera, fire-light flicker
    frames++; fpsT += dt; if (fpsT > 0.5) { fps = Math.round(frames / fpsT); frames = 0; fpsT = 0; }
    if (renderer.xr.isPresenting) {
      xr.update(dt);                                    // also steps the dropped objects
      if (contact) contact.update(dt);
      if (veg) veg.update(renderer.xr.getCamera().getWorldPosition(vegEye), shadowState(renderer.shadowMap));   // the head
      if (sunNear) updateSunNear(renderer.xr.getCamera());
      renderer.render(scene, camera);
      if (frames === 0) console.log(`[webship] XR ${fps} fps, ${renderer.info.render.calls} draws`);
      return;
    }
    if (grab) grab.update(dt);
    if (contact) contact.update(dt);
    if (mode === 'walk') {
      for (let i = 0; i < 5; i++) walker.step(dt / 5, inputMove(dt / 5));
      if (walker.feet().y < b.min[1] - 10) { flash('fell out of the model: back to start'); resetToStart(); }
      walker.eye(camera.position);
    } else orbit.update();
    if (touch && touch.active && variants && variants.visible()) variants.dock(camera, innerHeight);
    if (veg) veg.update(camera.getWorldPosition(vegEye), shadowState(renderer.shadowMap));
    if (sunNear) updateSunNear(camera);
    if (overdraw) {
      overdraw.render();
      if (DEBUG && frames === 0) { const s = overdraw.measure(); overdrawText = `overdraw (${s.mode}): foliage ${s.meanFoliageCovered} layers / covered px, p95 ${s.p95Foliage}, ${Math.round(100 * s.foliageShare)} % of fragments`; }
    } else if (fx) fx.render(); else if (ssr) ssr.render(); else renderer.render(scene, camera);
    hud.style.display = DEBUG ? '' : 'none';           // visitors: no developer HUD (messages go to the toast)
    if (!DEBUG) return;
    const f = walker.feet();
    hud.innerHTML =
      `<b>${info.map}</b><br>` +
      `solid ${info.solid_triangles.toLocaleString()} / walkable ${info.walkable_triangles.toLocaleString()} triangles, ` +
      `${(info.bytes / 1e6).toFixed(1)} MB<br>` +
      `mode ${mode}${mode === 'walk' ? (walker.onGround ? ', on the ground' : ', <span class="warn">in the air</span>') : ''} · ${fps} fps<br>` +
      `feet ${f.x.toFixed(2)}, ${f.y.toFixed(2)}, ${f.z.toFixed(2)} m` +
      (clip.constant < 1e5 ? '<br>ceilings hidden (4)' : '') +
      (visual ? `<br>${view === 'scene' ? visualInfo : 'collision view'} (6) · exposure ${renderer.toneMappingExposure.toFixed(2)} ([ ])` : '') +
      (windMaterialCount() ? `<br>wind sway: ${windMaterialCount()} foliage materials (?wind=0 off)` : '') +
      (lod && lod.total ? `<br>distance culling: ${lod.culled()} of ${lod.total} small props hidden` : '') +
      (veg ? `<br>vegetation: ${veg.summary()} (?clusters=0, ?imp=0, ?grassthin=0)` : '') +
      (overdraw ? `<br>${overdrawText}` : '') +
      (visual ? `<br>reflections: ${probesOn ? probes.length + ' local probes' : 'generic environment'} (P)` +
        (mirrors.length ? `, ${mirrors.length} planar mirror${mirrors.length > 1 ? 's' : ''} (M)` : '') +
        (unbaked && unbaked.added.length ? `<br>live lights: ${unbaked.added.join(', ')} ${unbaked.group.visible ? 'on' : 'off'} (L)` : '') : '') +
      (ssr ? `<br>screen-space reflections: ${ssr.stats.half ? 'half' : 'full'} (${ssr.stats.hw}x${ssr.stats.hh} history, ${ssr.stats.samples}x MSAA) (?ssr=0)` : '') +
      (fx ? `<br>${fx.kind.toUpperCase()} ${fxOn ? 'on' : 'off'} (G) · strength ${fxStrength.toFixed(1)} (, .) · buffer only (H)` : '') +
      (performance.now() < flashUntil ? `<br><span class="warn">${flashText}</span>` : '');
  });
}

main().catch(e => {
  loading.fail();                                      // overlay off so the message below shows
  hud.style.display = '';
  hud.innerHTML = `<span class="warn">The scene couldn't be loaded: ${e.message}</span><br>Reload the page; if it keeps failing, the export may be incomplete.`;
  console.error(e);
});
