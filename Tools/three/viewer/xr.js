// WebXR for the viewer (Quest Browser, any WebXR headset): the three.js port of Plugins/WebShipXR
// (AWebShipXRGameMode + UWebShipHandInteraction), same thresholds as the Unreal APK.
//   Controllers: right stick forward = aim a teleport arc, release = teleport; stick left/right = snap turn 45°
//                (or smooth turn, opts.turn); left stick = walk where you look, with collision, stairs and gravity
//                (the desktop's capsule walker), left stick click = run; a comfort vignette closes in while moving;
//                grip = grab within 10 cm; right trigger = press a menu button; left X = menu on/off.
//   Hands:       pinch (thumb-index < 1.5 cm, release > 3.0 cm) within 5 cm of a grabbable = grab; right pinch
//                elsewhere = aim teleport (shoulder-to-knuckle ray), release = teleport.
//   Menu:        on the left hand (variants.js updateVR). Turn the left palm to the face: a round button appears at the
//                wrist; touch it with the right index finger, or pinch the left hand. Buttons: touch them with the
//                right index finger, or point the right ray + pinch / trigger. A pinch at the panel never teleports.
// Teleport targets go through physics.js teleportTarget (walkable triangle + room to stand), so ceilings, lamp
// shades and furniture tops are refused. setAimLabel(fn) can name the place the arc lands in over the ring
// (the Rooms list did, until its removal on 2026-12-22; no caller today).
// The player is `rig` (local-floor reference space: rig.position = the floor under the visitor).
import * as THREE from 'three';
import { XRControllerModelFactory } from 'three/addons/webxr/XRControllerModelFactory.js';
import { XRHandModelFactory } from 'three/addons/webxr/XRHandModelFactory.js';
import { teleportTarget, createWalker, WALK, RUN } from './physics.js';
import { withProfiles } from './native.js';
import { createPoke, createGate, besideHand } from './panel_layout.js';
import { shadeWithoutLights } from './panel_view.js';

const PINCH_ON = 0.015, PINCH_OFF = 0.030;          // m, as UWebShipHandInteraction
const GRAB_HAND = 0.05, GRAB_GRIP = 0.10;          // m from the object's bounds
const SNAP_DEG = 45, ARC_SPEED = 7, ARC_G = 9.81, ARC_STEP = 0.03, ARC_MAX_T = 2.0;
const FINGER_NEAR = 0.10;                           // m: a finger this close to the panel uses touch, not the ray
const PALM_ON = 0.55, PALM_OFF = 0.35;              // cos of the angle palm -> face: the wrist button shows / hides
const STICK_DEAD = 0.15;                            // stick deflection ignored (drift)
const SMOOTH_TURN_DPS = 120;                        // smooth turn at full deflection, degrees per second
const XR_WALK = WALK, XR_RUN = Math.min(RUN, 3.0);  // m/s at full deflection; running in VR kept under 3 m/s
const STEPS = 5;                                    // walker substeps per frame, as the desktop loop

// short controller vibration (Gamepad hapticActuators; no-op for hands or browsers without it)
function pulse(s, intensity = 0.3, ms = 25) {
  const a = s.source && s.source.gamepad && s.source.gamepad.hapticActuators && s.source.gamepad.hapticActuators[0];
  if (a && a.pulse) a.pulse(intensity, ms).catch(() => {});
}

// ctx: { renderer, scene, rig, camera, collider, grab (grab.js), menu (variants.js), onTeleport?(point),
//        floorY? (lowest floor: falling 10 m under it calls onFall), onFall?() }
// opts: { move: 'both' | 'teleport' (no stick walking), turn: 'snap' | 'smooth', snapDeg, vignette (0..1, 0 = off),
//         tick: false = no click sound on a press (hands have no vibration), muted?() -> bool,
//         native: null | { profiles, hands, controllerProfiles } (the native app: main.js, native.js) }
export function createXR(ctx, opts = {}) {
  const { renderer, scene, rig, camera, collider } = ctx;
  const stickWalk = opts.move !== 'teleport';
  const smoothTurn = opts.turn === 'smooth';
  const snapDeg = opts.snapDeg || SNAP_DEG;
  const vignetteMax = opts.vignette == null ? 0.85 : opts.vignette;
  renderer.xr.enabled = true;
  renderer.xr.setReferenceSpaceType('local-floor');

  const ctrlModels = new XRControllerModelFactory(null, m => shadeWithoutLights(m));
  const handModels = new XRHandModelFactory(null, m => shadeWithoutLights(m, { color: 0xdfe5ee }));
  // native app (main.js, native.js): the models from the app's own files, and the Quest Browser's profiles where the
  // host reports other controllers (the model three draws is picked from the profile list)
  const nat = opts.native || null;
  if (nat) { ctrlModels.setPath(nat.profiles); handModels.setPath(nat.hands); }
  const sides = {};                                  // 'left' | 'right' → state
  const slots = [0, 1].map(i => {
    const s = {
      index: i, handedness: null, source: null,
      ray: renderer.xr.getController(i), grip: renderer.xr.getControllerGrip(i), hand: renderer.xr.getHand(i),
      pinching: false, wasStickFwd: false, stickTurned: false, buttons: [],
      holder: new THREE.Object3D(), held: null, aiming: false,
    };
    // around the factory's own listener (registered by createControllerModel): three hands every listener, and the
    // ray, grip and hand in turn, the same event object, so the factory alone reads the source with the browser's
    // profiles and the real one is put back for the hand after it
    let real = null;
    if (nat && nat.controllerProfiles) s.grip.addEventListener('connected', e => { real = e.data; if (e.data && !e.data.hand) e.data = withProfiles(e.data, nat.controllerProfiles); });
    s.grip.add(ctrlModels.createControllerModel(s.grip));
    if (nat && nat.controllerProfiles) s.grip.addEventListener('connected', e => { if (real) e.data = real; real = null; });
    s.hand.add(handModels.createHandModel(s.hand, 'mesh'));
    rig.add(s.ray, s.grip, s.hand);
    scene.add(s.holder);
    // a short laser for the menu
    const laser = new THREE.Line(new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(), new THREE.Vector3(0, 0, -1)]),
      new THREE.LineBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.6 }));
    laser.scale.z = 2; laser.visible = false;
    s.ray.add(laser); s.laser = laser;
    s.ray.addEventListener('connected', e => {
      s.source = e.data; s.handedness = e.data.handedness; sides[s.handedness] = s;
    });
    s.ray.addEventListener('disconnected', () => {
      if (s.held) release(s);
      s.pinching = s.aiming = s.wasStickFwd = false; s.buttons = [];
      if (sides[s.handedness] === s) delete sides[s.handedness];
      s.source = null; s.handedness = null;
    });
    return s;
  });

  // teleport arc + target ring
  const arcGeom = new THREE.BufferGeometry().setAttribute('position', new THREE.BufferAttribute(new Float32Array(3 * 80), 3));
  const arcMat = new THREE.LineBasicMaterial({ color: 0x33dd55 });
  const arc = new THREE.Line(arcGeom, arcMat);
  arc.frustumCulled = false; arc.visible = false;
  const ring = new THREE.Mesh(new THREE.RingGeometry(0.18, 0.25, 40).rotateX(-Math.PI / 2),
    new THREE.MeshBasicMaterial({ color: 0x33dd55, side: THREE.DoubleSide, toneMapped: false }));
  ring.visible = false;
  // refused target: a red cross where the arc lands (shape, not only colour)
  const cross = new THREE.Group();
  const barMat = new THREE.MeshBasicMaterial({ color: 0xdd4433, side: THREE.DoubleSide, toneMapped: false });
  for (const a of [Math.PI / 4, -Math.PI / 4]) {
    const bar = new THREE.Mesh(new THREE.PlaneGeometry(0.4, 0.06).rotateX(-Math.PI / 2), barMat);
    bar.rotation.y = a; cross.add(bar);
  }
  cross.visible = false;
  scene.add(arc, ring, cross);
  let aimTarget = null, aimWasOk = false;
  // a name for the place the arc lands in (setAimLabel: point -> text | null; no caller since the Rooms list went), a label over the ring that faces
  // the visitor; redrawn only when the text changes. Seen over everything (depthTest off): a wall must not hide it.
  let aimLabelFn = null, aimText = '';
  const labelCanvas = document.createElement('canvas');
  labelCanvas.width = 512; labelCanvas.height = 96;
  const labelTex = new THREE.CanvasTexture(labelCanvas);
  labelTex.colorSpace = THREE.SRGBColorSpace;
  const aimLabel = new THREE.Sprite(new THREE.SpriteMaterial({ map: labelTex, depthTest: false, depthWrite: false, toneMapped: false, transparent: true }));
  aimLabel.renderOrder = 1e8; aimLabel.visible = false;
  scene.add(aimLabel);
  function showAimLabel(point) {
    const text = aimLabelFn && point ? aimLabelFn(point) || '' : '';
    aimLabel.visible = !!text;
    if (!text) return;
    if (text !== aimText) {
      aimText = text;
      const g = labelCanvas.getContext('2d');
      g.clearRect(0, 0, 512, 96);
      g.font = '600 52px system-ui, sans-serif';
      const w = Math.min(500, g.measureText(text).width + 40);
      g.fillStyle = 'rgba(20,22,26,0.85)';
      g.beginPath(); g.roundRect((512 - w) / 2, 8, w, 80, 24); g.fill();
      g.fillStyle = '#fff'; g.textAlign = 'center'; g.textBaseline = 'middle';
      g.fillText(text, 256, 50, 480);
      labelTex.needsUpdate = true;
    }
    // a constant size in the view: about 1/14 of the distance wide (readable at 5 m), at least 0.35 m
    const d = Math.max(1, headWorld(v3).distanceTo(point));
    const w = Math.max(0.35, d / 14 * 5.3);
    aimLabel.scale.set(w, w * 96 / 512, 1);
    aimLabel.position.copy(point).y += 0.35 + w * 0.12;
  }

  // smooth walking: the desktop's capsule walker (physics.js) follows the head; only its displacement moves the
  // rig, so the visitor slides along walls, climbs stairs and steps down / falls, and room-scale movement is free
  const walker = createWalker(collider);
  let walkerSynced = false, running = false, stepped = false;
  const move = new THREE.Vector3();

  // comfort vignette: a dark ring around the view while the stick moves or turns the visitor (the standard cure for
  // smooth-locomotion sickness). A camera child, so it follows the head; drawn last, over everything.
  // The fade is by angle from the gaze: clear within mix(70°, 30°, amount), black 20° further out (Quest eyes see
  // about ±50° horizontally, ±60° in the corners). The quad spans ±75° at 0.3 m.
  const VIG_D = 0.3, VIG_HALF = VIG_D * Math.tan(THREE.MathUtils.degToRad(75));
  const vigMat = new THREE.ShaderMaterial({
    transparent: true, depthTest: false, depthWrite: false, toneMapped: false,
    uniforms: { uAmount: { value: 0 } },
    vertexShader: 'varying vec2 vP; void main() { vP = position.xy; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }',
    fragmentShader: `uniform float uAmount; varying vec2 vP;
      void main() {
        float ang = degrees(atan(length(vP), ${VIG_D.toFixed(2)}));
        float clear = mix(70.0, 30.0, uAmount);
        gl_FragColor = vec4(0.0, 0.0, 0.0, smoothstep(clear, clear + 20.0, ang) * min(1.0, uAmount * 2.0));
      }`,
  });
  const vignette = new THREE.Mesh(new THREE.PlaneGeometry(2 * VIG_HALF, 2 * VIG_HALF), vigMat);
  vignette.position.z = -VIG_D; vignette.renderOrder = 1e9; vignette.frustumCulled = false; vignette.visible = false;
  camera.add(vignette);
  if (!camera.parent) scene.add(camera);        // a camera child is only drawn when the camera is in the scene
  let vigAmount = 0;
  // tour.js: a jump blinks. A black quad in the same place (setFade 0..1, driven by the tour's clock) and the
  // vignette follows it (update below), so a tour teleport closes in like the stick's movement does
  const fadeQuad = new THREE.Mesh(new THREE.PlaneGeometry(2 * VIG_HALF, 2 * VIG_HALF),
    new THREE.MeshBasicMaterial({ color: 0x000000, transparent: true, opacity: 0, depthTest: false, depthWrite: false, toneMapped: false }));
  fadeQuad.position.z = -VIG_D; fadeQuad.renderOrder = 1e9 + 1; fadeQuad.frustumCulled = false; fadeQuad.visible = false;
  camera.add(fadeQuad);
  let fade = 0;
  function setFade(a) { fade = a; fadeQuad.material.opacity = a; fadeQuad.visible = a > 0.001; }

  const ray = new THREE.Raycaster();
  const v1 = new THREE.Vector3(), v2 = new THREE.Vector3(), v3 = new THREE.Vector3(), q1 = new THREE.Quaternion();

  function headWorld(out = new THREE.Vector3()) { return camera.getWorldPosition(out); }

  // parabola from origin along dir; returns the first collider hit (with teleportTarget's verdict)
  function traceArc(origin, dir) {
    const pos = arcGeom.attributes.position;
    const p = origin.clone(), vel = dir.clone().normalize().multiplyScalar(ARC_SPEED);
    let n = 0, result = { point: null, reason: 'too far' };
    pos.setXYZ(n++, p.x, p.y, p.z);
    for (let t = 0; t < ARC_MAX_T && n < 80; t += ARC_STEP) {
      const next = v1.copy(p).addScaledVector(vel, ARC_STEP);
      vel.y -= ARC_G * ARC_STEP;
      const seg = v2.subVectors(next, p), len = seg.length();
      ray.set(p, seg.normalize()); ray.far = len;
      ray.firstHitOnly = true;
      const hit = ray.intersectObject(collider, false)[0];
      if (hit) {
        pos.setXYZ(n++, hit.point.x, hit.point.y, hit.point.z);
        ray.far = len + 0.01;
        result = { ...teleportTarget(ray, collider), hit: hit.point.clone() };
        break;
      }
      p.copy(next);
      pos.setXYZ(n++, p.x, p.y, p.z);
    }
    arcGeom.setDrawRange(0, n);
    pos.needsUpdate = true;
    return result;
  }

  function showAim(origin, dir, s) {
    const t = traceArc(origin, dir);
    aimTarget = t.point;
    const ok = !!t.point;
    arcMat.color.set(ok ? 0x33dd55 : 0xdd4433);
    arc.visible = true;
    ring.visible = ok;
    if (ok) ring.position.copy(t.point).y += 0.01;
    cross.visible = !ok && !!t.hit;
    if (cross.visible) cross.position.copy(t.hit).y += 0.01;
    if (s && ok && !aimWasOk) pulse(s, 0.15, 15);      // a light tick when the target becomes valid
    aimWasOk = ok;
    showAimLabel(ok ? t.point : null);
  }
  function hideAim() { arc.visible = false; ring.visible = false; cross.visible = false; aimWasOk = false; aimLabel.visible = false; }

  function teleportTo(point) {
    // keep the head over the target: the head's horizontal offset in the rig moves with it
    const head = headWorld(v1);
    rig.position.x += point.x - head.x;
    rig.position.z += point.z - head.z;
    rig.position.y = point.y;
    walkerSynced = false;
    if (ctx.onTeleport) ctx.onTeleport(point);
  }

  function snapTurn(sign) { turnBy(THREE.MathUtils.degToRad(snapDeg) * -sign); }
  // rotate the rig about the head (not the rig origin), so the visitor turns on the spot
  function turnBy(a) {
    const head = headWorld(v1);
    q1.setFromAxisAngle(THREE.Object3D.DEFAULT_UP, a);
    rig.position.sub(head).applyQuaternion(q1).add(head);
    rig.quaternion.premultiply(q1);
  }

  // place the rig where the desktop walker stands (feet, facing the camera's yaw)
  function enterAt(feet, yaw) {
    rig.position.copy(feet);
    rig.rotation.set(0, yaw, 0);
    walkerSynced = false;
  }

  // left stick → walk in the head's yaw (stick up = forward). Steps the walker while the stick moves or the visitor
  // is in the air; standing still nothing pushes the rig, so leaning into a wall or a table doesn't shove the room.
  function locomote(dt, sx, sy) {
    const mag = Math.min(1, Math.hypot(sx, sy));
    const moving = mag > STICK_DEAD;
    if (!moving && walkerSynced && walker.onGround) return 0;
    const head = headWorld(v1);
    rig.updateMatrixWorld(true);
    if (!walkerSynced) { walker.placeOnFloor(v2.set(head.x, rig.position.y, head.z)); walkerSynced = true; }
    walker.player.position.x = head.x; walker.player.position.z = head.z;
    move.set(0, 0, 0);
    if (moving) {
      const fwd = camera.getWorldDirection(v2); fwd.y = 0;
      if (fwd.lengthSq() > 1e-6) {
        fwd.normalize();
        const k = ((mag - STICK_DEAD) / (1 - STICK_DEAD)) / mag;       // rescale past the dead zone
        const speed = running ? XR_RUN : XR_WALK;
        move.copy(fwd).multiplyScalar(-sy * k).add(v3.set(-fwd.z, 0, fwd.x).multiplyScalar(sx * k))
            .multiplyScalar(speed * dt / STEPS);
      }
    }
    for (let i = 0; i < STEPS; i++) walker.step(dt / STEPS, move);
    stepped = true;
    const feet = walker.feet();
    rig.position.x += walker.player.position.x - head.x;
    rig.position.z += walker.player.position.z - head.z;
    rig.position.y = feet.y;
    if (ctx.floorY != null && feet.y < ctx.floorY - 10) { walkerSynced = false; if (ctx.onFall) ctx.onFall(); }
    return moving ? (running ? 1 : 0.7) * mag : 0;
  }

  // ---- grab helpers
  function tryGrab(s, point, reach) {
    if (!ctx.grab) return false;
    const g = ctx.grab.nearest(point, reach);
    if (!g) return false;
    s.held = g;
    ctx.grab.pick(g, s.holder);
    pulse(s, 0.5, 40);
    return true;
  }
  function release(s) {
    if (ctx.grab && s.held) { ctx.grab.drop(s.held, s.holderVelocity || new THREE.Vector3()); pulse(s, 0.2, 20); }
    s.held = null;
  }
  // holder follows the grip (controller) or the pinch point (hand); its velocity is kept for the throw
  function updateHolder(s, pos, quat, dt) {
    const prev = v3.copy(s.holder.position);
    s.holder.position.copy(pos);
    s.holder.quaternion.copy(quat);
    s.holder.updateMatrixWorld(true);
    s.holderVelocity = (s.holderVelocity || new THREE.Vector3()).subVectors(pos, prev).divideScalar(Math.max(dt, 1e-3));
  }

  // ---- menu, on the left hand
  function menuFromRay(obj) {                          // { region | null, x, y, distance } | null: the ray misses the panel
    if (!ctx.menu || !ctx.menu.visible()) return null;
    obj.updateMatrixWorld(true);
    ray.set(obj.getWorldPosition(v1), v2.set(0, 0, -1).applyQuaternion(obj.getWorldQuaternion(q1)));
    return ctx.menu.rayAt(ray);
  }
  // hands feel no vibration: a short, quiet click says that the press was taken
  let audio = null;
  function click() {
    if (opts.tick === false || (opts.muted && opts.muted())) return;
    try {
      audio = audio || new AudioContext();
      const o = audio.createOscillator(), g = audio.createGain(), t = audio.currentTime;
      o.frequency.setValueAtTime(1500, t); o.frequency.exponentialRampToValueAtTime(700, t + 0.03);
      g.gain.setValueAtTime(0.05, t); g.gain.exponentialRampToValueAtTime(0.0005, t + 0.045);
      o.connect(g).connect(audio.destination); o.start(t); o.stop(t + 0.05);
    } catch { /* no sound */ }
  }
  function menuPress(s, region) {
    if (!region || !ctx.menu.press(region)) return false;
    pulse(s, 0.4, 30); click();
    return true;
  }
  const poke = createPoke(), launcherPoke = createPoke(), palmGate = createGate(PALM_ON, PALM_OFF);
  const palmPos = new THREE.Vector3(), palmDir = new THREE.Vector3(), wristButton = new THREE.Vector3(), headPos = new THREE.Vector3();
  let palmUp = false, pokedAt = 0;

  // where the left hand is, every frame, before the hands are read: the panel must be in place when a finger tests it
  function updateMenuPlace(dt) {
    if (!ctx.menu) return;
    const s = sides.left, isHand = !!(s && s.source && s.source.hand);
    let hand = null, face = null;
    headWorld(headPos);
    if (isHand) {
      const wrist = s.hand.joints.wrist;
      if (jointPos(s.hand, 'middle-finger-metacarpal', palmPos) && wrist && wrist.visible !== false) {
        hand = palmPos;
        palmDir.set(0, -1, 0).applyQuaternion(wrist.getWorldQuaternion(q1));       // a wrist's -Y leaves the palm
        face = palmDir.dot(v1.subVectors(headPos, palmPos).normalize());
        wrist.getWorldPosition(wristButton).addScaledVector(palmDir, 0.045);
      }
    } else if (s && s.source && s.grip.visible) hand = s.grip.getWorldPosition(palmPos);
    palmUp = palmGate(face);
    const f = camera.getWorldDirection(v2);
    ctx.menu.updateVR(dt, { hand, head: headPos, yaw: Math.atan2(-f.x, -f.z), isHand, palm: palmUp ? wristButton : null, steady: fingerAtPanel });
  }
  let fingerAtPanel = false;

  // the right index finger and the menu. -> true when the hand is busy with it: its pinch then neither grabs nor teleports
  function fingerOnMenu(s) {
    fingerAtPanel = false;
    const l = ctx.menu.launcher;
    if (l.visible) {
      l.updateMatrixWorld(true);
      const p = l.worldToLocal(v1.copy(tip)), on = Math.hypot(p.x, p.y) < 0.028;
      if (launcherPoke.step(p.z, on)) { pokedAt = performance.now(); ctx.menu.toggle(camera, true); poke.step(null); click(); }
      return on && Math.abs(p.z) < 0.05;
    }
    launcherPoke.step(null);
    const p = ctx.menu.fingerAt(tip);
    if (!p || !p.over || p.z > FINGER_NEAR || p.z < -0.06) { poke.step(null); return false; }
    fingerAtPanel = p.z < 0.05;
    ctx.menu.hover(s.index, p.region);
    ctx.menu.cursor(p.x, p.y);
    const r = poke.step(p.z, p.region);
    if (r) { pokedAt = performance.now(); menuPress(s, r); }
    return true;
  }

  function jointPos(hand, name, out) {
    const j = hand.joints[name];
    return j && j.visible !== false ? j.getWorldPosition(out) : null;
  }

  const pinchPoint = new THREE.Vector3(), tip = new THREE.Vector3(), thumb = new THREE.Vector3();

  function update(dt) {
    if (!renderer.xr.isPresenting) return;
    let anyAim = false, motion = 0;
    stepped = false;
    updateMenuPlace(dt);
    const menuOpen = !!ctx.menu && ctx.menu.visible();
    if (menuOpen) ctx.menu.cursor(null);
    if (!sides.right) fingerAtPanel = false;
    for (const s of slots) {
      if (!s.source) continue;
      const right = s.handedness === 'right';
      if (s.source.hand) {
        // ---------------- hand
        s.laser.visible = false;
        if (!jointPos(s.hand, 'index-finger-tip', tip) || !jointPos(s.hand, 'thumb-tip', thumb)) {
          // tracking lost: the pinch ends (Meta: a pinch never survives tracking loss). Drop what's held, and
          // cancel an aim instead of teleporting to a stale target when the hand comes back.
          if (s.pinching) { if (s.held) release(s); s.aiming = false; s.pinching = false; }
          if (ctx.menu && right) { ctx.menu.hover(s.index, null); poke.step(null); launcherPoke.step(null); fingerAtPanel = false; }
          continue;
        }
        const d = tip.distanceTo(thumb);
        pinchPoint.addVectors(tip, thumb).multiplyScalar(0.5);
        // the right hand at the menu: touch when close, else its ray (not while it aims or carries something)
        let atMenu = false, onRay = null;
        if (right && ctx.menu && !s.held && !s.aiming) {
          atMenu = fingerOnMenu(s);
          if (!atMenu && menuOpen) {
            onRay = menuFromRay(handRayObject(s));
            ctx.menu.hover(s.index, onRay && onRay.region);
            if (onRay) ctx.menu.cursor(onRay.x, onRay.y);
          }
        }
        const wrist = s.hand.joints['wrist'];
        if (wrist) updateHolder(s, pinchPoint, wrist.getWorldQuaternion(q1), dt);
        const was = s.pinching;
        s.pinching = was ? d < PINCH_OFF : d < PINCH_ON;
        if (s.pinching && !was) {
          // the menu first (what the hand is at), then grab, then teleport (right). A left pinch only counts for the
          // menu with the palm to the face: a pinch while gesturing must not open it.
          if (atMenu) {                                 // pinching a button works as touching it, once
            const p = ctx.menu.fingerAt(pinchPoint, 12);
            if (p && p.z < 0.04 && performance.now() - pokedAt > 400) menuPress(s, p.region);
          } else if (onRay) menuPress(s, onRay.region);
          else if (!right && palmUp && ctx.menu) { ctx.menu.toggle(camera); click(); }
          else if (tryGrab(s, pinchPoint, GRAB_HAND)) { /* grabbing */ }
          else if (right) s.aiming = true;
        }
        if (!s.pinching && was) {
          if (s.held) release(s);
          if (s.aiming && aimTarget) teleportTo(aimTarget);
          s.aiming = false;
        }
        if (s.aiming) {
          const r = handRayObject(s);
          showAim(r.getWorldPosition(v1), v2.set(0, 0, -1).applyQuaternion(r.getWorldQuaternion(q1)), s);
          anyAim = true;
        }
      } else {
        // ---------------- controller
        const gp = s.source.gamepad;
        if (!gp) continue;
        const btn = i => !!(gp.buttons[i] && gp.buttons[i].pressed);
        const prev = s.buttons;
        s.buttons = gp.buttons.map(b => b.pressed);
        const down = i => btn(i) && !prev[i], up = i => !btn(i) && prev[i];
        s.grip.updateMatrixWorld(true);
        updateHolder(s, s.grip.getWorldPosition(v1), s.grip.getWorldQuaternion(q1), dt);
        // grip: grab / release
        if (down(1)) tryGrab(s, s.holder.position, GRAB_GRIP);
        if (up(1) && s.held) release(s);
        // menu laser + trigger
        // (the right one: the left controller carries the panel)
        s.laser.visible = right && menuOpen;
        if (right && ctx.menu) {
          const at = menuFromRay(s.ray), hit = at && at.region;
          s.laser.scale.z = at ? at.distance : 2;
          if (at) ctx.menu.cursor(at.x, at.y);
          if (ctx.menu.hover(s.index, hit)) pulse(s, 0.1, 10);   // tick when the ray enters a button
          if (down(0)) menuPress(s, hit);
        }
        // X on the left (button 4) toggles the menu, like the APK
        if (!right && down(4) && ctx.menu) ctx.menu.toggle(camera);
        // left stick: walk; left stick click (button 3) = run on / off
        if (!right && stickWalk) {
          if (down(3)) { running = !running; pulse(s, running ? 0.4 : 0.15, 30); }
          motion = Math.max(motion, locomote(dt, gp.axes[2] || 0, gp.axes[3] || 0));
          if (Math.hypot(gp.axes[2] || 0, gp.axes[3] || 0) < STICK_DEAD) running = false;
        }
        // right stick: forward = aim, release = teleport; left/right = snap turn
        if (right) {
          const x = gp.axes[2] || 0, y = gp.axes[3] || 0;
          const fwd = y < -0.6 && Math.abs(x) < 0.6;
          if (fwd) {
            s.ray.updateMatrixWorld(true);
            showAim(s.ray.getWorldPosition(v1), v2.set(0, 0, -1).applyQuaternion(s.ray.getWorldQuaternion(q1)), s);
            anyAim = true;
          } else if (s.wasStickFwd && aimTarget) { teleportTo(aimTarget); pulse(s, 0.3, 25); }
          s.wasStickFwd = fwd;
          if (smoothTurn) {
            if (!fwd && Math.abs(x) > STICK_DEAD) {
              const k = Math.sign(x) * (Math.abs(x) - STICK_DEAD) / (1 - STICK_DEAD);
              turnBy(-THREE.MathUtils.degToRad(SMOOTH_TURN_DPS) * k * dt);
              motion = Math.max(motion, Math.abs(k));
            }
          } else {
            if (Math.abs(x) > 0.7 && !s.stickTurned) { snapTurn(Math.sign(x)); s.stickTurned = true; pulse(s, 0.1, 10); }
            if (Math.abs(x) < 0.3) s.stickTurned = false;
          }
        }
      }
    }
    if (!anyAim) { hideAim(); aimTarget = null; }
    // no stick walking this frame (hands, or the stick at rest): still settle a visitor left in the air
    if (stickWalk && !stepped && !(walkerSynced && walker.onGround)) locomote(dt, 0, 0);
    // vignette eases in fast, out slower
    const target = Math.max(motion, fade) * vignetteMax;
    vigAmount += (target - vigAmount) * Math.min(1, dt * (target > vigAmount ? 12 : 4));
    vigMat.uniforms.uAmount.value = vigAmount;
    vignette.visible = vigAmount > 0.01;
    if (ctx.grab) ctx.grab.update(dt);
  }

  // hand pointing ray: from an estimated shoulder through the index knuckle (as the APK)
  const handRays = new Map();
  function handRayObject(s) {
    let o = handRays.get(s);
    if (!o) { o = new THREE.Object3D(); handRays.set(s, o); scene.add(o); }
    const knuckle = jointPos(s.hand, 'index-finger-metacarpal', v3) || jointPos(s.hand, 'wrist', v3);
    if (!knuckle) return o;
    const head = headWorld(new THREE.Vector3());
    const camRight = new THREE.Vector3(1, 0, 0).applyQuaternion(camera.getWorldQuaternion(new THREE.Quaternion()));
    camRight.y = 0; camRight.normalize();
    const shoulder = head.add(new THREE.Vector3(0, -0.2, 0)).addScaledVector(camRight, s.handedness === 'right' ? 0.18 : -0.18);
    o.position.copy(knuckle);
    o.lookAt(shoulder);              // a non-camera object's +Z faces the target, so -Z points away from the shoulder
    o.updateMatrixWorld(true);
    return o;
  }

  // the photo shows the scene, not the visitor's hands or the menu
  function hidden(fn) {
    const all = [...slots.flatMap(s => [s.ray, s.grip, s.hand]), ctx.menu && ctx.menu.panel, ctx.menu && ctx.menu.launcher].filter(Boolean);
    const was = all.map(o => o.visible);
    all.forEach(o => { o.visible = false; });
    try { return fn(); } finally { all.forEach((o, i) => { o.visible = was[i]; }); }
  }
  // loading.js: the progress panel sits where the menu will. -> false while the left hand is not tracked
  function placeAtLeftHand(object) {
    const s = sides.left;
    const p = s && s.source && (s.source.hand ? jointPos(s.hand, 'middle-finger-metacarpal', palmPos) : s.grip.visible && s.grip.getWorldPosition(palmPos));
    if (!p) return false;
    headWorld(headPos);
    object.position.set(...besideHand(headPos.toArray(), p.toArray()));
    object.lookAt(headPos);
    return true;
  }

  return { update, enterAt, hidden, placeAtLeftHand, teleportTo, setFade, snapTurn, turnBy, locomote, walker, vignette, slots,
           setAimLabel: fn => { aimLabelFn = fn; }, opts: { stickWalk, smoothTurn, snapDeg, vignetteMax } };
}
