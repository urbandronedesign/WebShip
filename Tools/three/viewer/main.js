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
import { MeshoptDecoder } from 'three/addons/libs/meshopt_decoder.module.js';
import { createWalker, teleportTarget, HEIGHT, WALK, RUN } from './physics.js';
import { applyEpicLightmaps, makeMaterial } from './lightmap.js';
import { loadProbes, captureProbes, useProbes, probePicker } from './reflections.js';
import { addMirrors } from './mirrors.js';
import { addUnbakedLights } from './lights.js';
import { createGrab } from './grab.js';
import { createVariants } from './variants.js';
import { createXR } from './xr.js';
import { VRButton } from 'three/addons/webxr/VRButton.js';

THREE.Mesh.prototype.raycast = acceleratedRaycast;

const hud = document.getElementById('hud');
const cross = document.getElementById('cross');
const params = new URLSearchParams(location.search);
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
renderer.toneMapping = THREE.ACESFilmicToneMapping;   // UE's filmic tone curve is ACES-like
renderer.toneMappingExposure = 1.0;
document.body.appendChild(renderer.domElement);

const scene = new THREE.Scene();
scene.background = new THREE.Color(0x15171a);
const camera = new THREE.PerspectiveCamera(75, innerWidth / innerHeight, 0.05, 2000);
// the visitor: on the desktop the rig stays at the origin (camera = world); in WebXR it is the floor under the
// visitor and the headset moves the camera inside it (xr.js)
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
let marker = null, visual = null, visualInfo = '', view = 'collision', fx = null, fxOn = true, fxStrength = 1;
let makeMat = null, litEntries = [], probes = [], probesOn = false, mirrors = [], unbaked = null;
let grab = null, variants = null, xr = null, deskHeld = null, pickProbe = () => null;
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
  if (deskHeld) { grab.drop(deskHeld, new THREE.Vector3()); flash(`dropped ${deskHeld.obj.name}`); deskHeld = null; return; }
  const it = grab.byRay(screenRay(), 3);
  if (!it) { flash('nothing to pick up here (F aims at the screen centre, 3 m)'); return; }
  grab.pick(it, deskHolder);
  deskHeld = it;
  flash(`holding ${it.obj.name} (F to drop)`);
}

function setView(v) {
  view = visual ? v : 'collision';
  const lit = view === 'scene';
  if (visual) visual.visible = lit;
  collider.visible = !lit;
  if (lit) walkable.visible = false;
  viewLights.visible = !lit;
  scene.environment = lit && !probesOn ? envMap : null;
  renderer.toneMapping = lit ? THREE.ACESFilmicToneMapping : THREE.NoToneMapping;
  if (fx) fx.pipeline.needsUpdate = true;
}

const keys = {};
addEventListener('keydown', e => {
  keys[e.code] = true;
  if (e.key === '?') { helpEl.open = !helpEl.open; return; }
  if (e.code === 'Backquote') { DEBUG = !DEBUG; document.body.classList.toggle('debug', DEBUG); return; }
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
  if (e.code === 'KeyT' && grab) { if (deskHeld) deskGrab(); grab.resetAll(); flash('objects back in place'); }
});
addEventListener('keyup', e => { keys[e.code] = false; });
renderer.domElement.addEventListener('pointermove', e => {
  if (variants && variants.visible()) variants.hover('mouse', variants.hit(screenRay(e)));
});
renderer.domElement.addEventListener('click', e => {
  if (variants && variants.visible()) {
    const b = variants.hit(screenRay(e));
    if (b) { variants.press(b); return; }
  }
  if (mode === 'walk' && !look.isLocked) look.lock();
});
renderer.domElement.addEventListener('dblclick', e => {
  if (mode !== 'orbit' || !walker) return;
  const ndc = new THREE.Vector2(e.clientX / innerWidth * 2 - 1, -(e.clientY / innerHeight) * 2 + 1);
  const ray = new THREE.Raycaster(); ray.setFromCamera(ndc, camera);
  if (teleport(ray)) setMode('walk');
});
addEventListener('resize', () => {
  camera.aspect = innerWidth / innerHeight; camera.updateProjectionMatrix(); renderer.setSize(innerWidth, innerHeight);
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

function resetToStart() {
  walker.placeOnFloor(startPos);
  setMode('walk');
  camera.lookAt(camera.position.clone().add(startDir));
}

// short messages for the visitor: a toast at the bottom centre (screen readers: role=status), 4 s
let flashText = '', flashUntil = 0, toastTimer = 0;
function flash(t) {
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
  return move;
}

async function main() {
  info = await (await fetch('scene/collision.json')).json();
  const gltf = await new GLTFLoader().loadAsync('scene/collision.glb');
  gltf.scene.updateMatrixWorld(true);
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
  for (const f of params.get('file') ? [params.get('file')] : params.get('raw') ? ['scene.glb'] : ['scene_c.glb', 'scene.glb']) {
    if ((await fetch('scene/' + f, { method: 'HEAD' })).ok) { sceneFile = f; break; }
  }
  if (sceneFile) {
    hud.textContent = 'Loading the lit scene…';
    const ktx2 = new KTX2Loader().setTranscoderPath('https://cdn.jsdelivr.net/npm/three@0.186.1/examples/jsm/libs/basis/')
      .detectSupport(renderer);
    const sl = new GLTFLoader().setKTX2Loader(ktx2).setMeshoptDecoder(MeshoptDecoder);
    const sg = await sl.loadAsync('scene/' + sceneFile, ev => {
      if (ev.total) hud.textContent = `Loading the lit scene… ${Math.round(100 * ev.loaded / ev.total)}%`;
    });
    makeMat = WGPU ? (await import('./lightmap_node.js')).makeNodeMaterial : makeMaterial;
    const r = await applyEpicLightmaps(sg, makeMat);
    litEntries = r.entries;
    sg.scene.traverse(o => { if (o.isMesh) o.raycast = () => {}; });   // walking and teleport use the collision
    visual = sg.scene;
    scene.add(visual);
    const pm = new (WGPU ? WGPU.PMREMGenerator : THREE.PMREMGenerator)(renderer);
    envMap = pm.fromScene(new RoomEnvironment(), 0.04).texture;     // fallback when there are no probes (P)
    visualInfo = `${sceneFile}: ${r.lit} meshes with lightmaps` + (r.skipped ? `, ${r.skipped} without` : '');

    // lights the lightmaps don't hold: Stationary / Movable direct light, e.g. the sun (Tools/editor/ws_lights.py).
    // Before the probe capture, so the probes see the sun patches too.
    const lr = await fetch('scene/lights.json');
    if (lr.ok && params.get('lights') !== '0') {
      const b = info.bounds_gltf;
      unbaked = addUnbakedLights(scene, visual, await lr.json(),
        new THREE.Box3(new THREE.Vector3(...b.min), new THREE.Vector3(...b.max)),
        { shadowSize: Number(params.get('shadow') || 4096) });
      if (unbaked.added.length) {
        renderer.shadowMap.enabled = true;
        if (!WGPU) renderer.shadowMap.type = THREE.PCFSoftShadowMap;
      }
      console.log('unbaked lights', unbaked.added, 'skipped', unbaked.skipped);
    }

    // local reflection probes from UE's reflection captures (Tools/editor/ws_probes.py)
    const pr = await fetch('scene/probes.json');
    if (pr.ok && params.get('probes') !== '0') {
      const probeData = await pr.json();
      probes = loadProbes(probeData);
      if (probes.length) {
        hud.textContent = `Capturing ${probes.length} reflection probes…`;
        captureProbes(renderer, scene, probes, { WGPU, size: Number(params.get('probesize') || 256),
                                                  hidden: [collider, walkable, viewLights] });
        useProbes(litEntries, probes, makeMat, true);
        probesOn = true;
        pickProbe = probePicker(probes);
      }
      // planar mirrors at UE's PlanarReflection actors (after the probe capture: no mirror inside the cube maps)
      if (params.get('mirrors') !== '0') mirrors = await addMirrors(scene, visual, probeData.planar, WGPU);
    }
    if (params.get('exposure')) renderer.toneMappingExposure = Number(params.get('exposure'));

    // interaction, from the project's variants.json (same file as the Unreal APK): grabbable props + variant menu
    const vr = await fetch('scene/variants.json');
    const vdata = vr.ok ? await vr.json() : {};
    const ictx = { scene, visual, collider, entries: litEntries, make: makeMat,
                   probeFor: () => (probesOn ? pickProbe : () => null) };
    grab = createGrab(ictx, vdata.grabbable);
    variants = createVariants(ictx, vdata, { showUnavailable: DEBUG });
    visualInfo += `<br>${grab.items.length} grabbable (F) · variants: ${variants.summary() || 'none'} (V)`;
  }

  // WebXR (Quest Browser...): WebGLRenderer only; the WebGPU post-effects path stays desktop
  if (!WGPU && navigator.xr && collider) {
    xr = createXR({ renderer, scene, rig, camera, collider, grab, menu: variants,
                    onTeleport: p => { marker.position.copy(p); marker.visible = true; } });
    if (params.get('foveation')) renderer.xr.setFoveation(Number(params.get('foveation')));
    if (params.get('xrscale')) renderer.xr.setFramebufferScaleFactor(Number(params.get('xrscale')));
    const vrb = VRButton.createButton(renderer, { optionalFeatures: ['hand-tracking'] });
    document.body.appendChild(vrb);
    setTimeout(() => Object.assign(vrb.style, { top: '10px', bottom: 'auto', left: 'auto', right: '10px' }), 0);
    // VRButton's own texts don't say what to do: rewrite them (it sets them asynchronously)
    const vrTexts = { 'VR NOT SUPPORTED': 'VR: open this page in the Quest Browser',
                      'WEBXR NEEDS HTTPS': 'VR needs an https:// link', 'VR NOT ALLOWED': 'VR was blocked: allow it in the browser', 'WEBXR NOT AVAILABLE': 'VR: open this page in the Quest Browser' };
    new MutationObserver(() => {
      const t = vrTexts[vrb.textContent.trim()];
      if (t) { vrb.textContent = t; vrb.title = 'This browser has no VR headset. On a Meta Quest, open the same link in the Browser app and press ENTER VR.'; }
    }).observe(vrb, { childList: true, characterData: true, subtree: true });
    renderer.xr.addEventListener('sessionstart', () => {
      if (deskHeld) deskGrab();
      look.unlock();
      if (mode === 'orbit') setMode('walk');
      const d = camera.getWorldDirection(new THREE.Vector3());
      xr.enterAt(walker.feet(), Math.atan2(-d.x, -d.z));
      if (variants && variants.visible()) variants.toggle(camera, false);
    });
    renderer.xr.addEventListener('sessionend', () => {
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
  if (post) {
    if (params.get('strength')) fxStrength = Number(params.get('strength'));
    fx = (await import('./post.js')).createPost(postKinds, renderer, scene, camera, { strength: fxStrength });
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
  window.__app = { THREE, scene, rig, camera, renderer, walker, grab, variants, xr, collider };
  window.__ready = true;

  const clock = new THREE.Clock();
  let frames = 0, fpsT = 0, fps = 0;
  renderer.setAnimationLoop(() => {
    const dt = Math.min(clock.getDelta(), 0.1);
    frames++; fpsT += dt; if (fpsT > 0.5) { fps = Math.round(frames / fpsT); frames = 0; fpsT = 0; }
    if (renderer.xr.isPresenting) {
      xr.update(dt);                                    // also steps the dropped objects
      renderer.render(scene, camera);
      if (frames === 0) console.log(`[webship] XR ${fps} fps, ${renderer.info.render.calls} draws`);
      return;
    }
    if (grab) grab.update(dt);
    if (mode === 'walk') {
      for (let i = 0; i < 5; i++) walker.step(dt / 5, inputMove(dt / 5));
      if (walker.feet().y < b.min[1] - 10) { flash('fell out of the model: back to start'); resetToStart(); }
      walker.eye(camera.position);
    } else orbit.update();
    if (fx) fx.render(); else renderer.render(scene, camera);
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
      (visual ? `<br>reflections: ${probesOn ? probes.length + ' local probes' : 'generic environment'} (P)` +
        (mirrors.length ? `, ${mirrors.length} planar mirror${mirrors.length > 1 ? 's' : ''} (M)` : '') +
        (unbaked && unbaked.added.length ? `<br>live lights: ${unbaked.added.join(', ')} ${unbaked.group.visible ? 'on' : 'off'} (L)` : '') : '') +
      (fx ? `<br>${fx.kind.toUpperCase()} ${fxOn ? 'on' : 'off'} (G) · strength ${fxStrength.toFixed(1)} (, .) · buffer only (H)` : '') +
      (performance.now() < flashUntil ? `<br><span class="warn">${flashText}</span>` : '');
  });
}

main().catch(e => {
  hud.style.display = '';
  hud.innerHTML = `<span class="warn">The scene couldn't be loaded: ${e.message}</span><br>Reload the page; if it keeps failing, the export may be incomplete.`;
  console.error(e);
});
