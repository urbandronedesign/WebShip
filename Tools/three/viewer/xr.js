// WebXR for the viewer (Quest Browser, any WebXR headset): the three.js port of Plugins/WebShipXR
// (AWebShipXRGameMode + UWebShipHandInteraction), same thresholds as the Unreal APK.
//   Controllers: right stick forward = aim a teleport arc, release = teleport; stick left/right = snap turn 45°;
//                grip = grab within 10 cm; trigger = press a menu button; X / A... (left X) = menu on/off.
//   Hands:       pinch (thumb-index < 1.5 cm, release > 3.0 cm) within 5 cm of a grabbable = grab;
//                pinch on a menu button = press; right pinch elsewhere = aim teleport (shoulder-to-knuckle ray),
//                release = teleport; left pinch elsewhere = menu on/off.
// Teleport targets go through physics.js teleportTarget (walkable triangle + room to stand), so ceilings, lamp
// shades and furniture tops are refused.
// The player is `rig` (local-floor reference space: rig.position = the floor under the visitor).
import * as THREE from 'three';
import { XRControllerModelFactory } from 'three/addons/webxr/XRControllerModelFactory.js';
import { XRHandModelFactory } from 'three/addons/webxr/XRHandModelFactory.js';
import { teleportTarget } from './physics.js';

const PINCH_ON = 0.015, PINCH_OFF = 0.030;          // m, as UWebShipHandInteraction
const GRAB_HAND = 0.05, GRAB_GRIP = 0.10;          // m from the object's bounds
const SNAP_DEG = 45, ARC_SPEED = 7, ARC_G = 9.81, ARC_STEP = 0.03, ARC_MAX_T = 2.0;
const BUTTON_TOUCH = 0.03;                          // m: a pinch this close to a menu button presses it (nearest wins)
const BUTTON_HOVER = 0.06;                          // m: a hand this close to a button highlights it

// short controller vibration (Gamepad hapticActuators; no-op for hands or browsers without it)
function pulse(s, intensity = 0.3, ms = 25) {
  const a = s.source && s.source.gamepad && s.source.gamepad.hapticActuators && s.source.gamepad.hapticActuators[0];
  if (a && a.pulse) a.pulse(intensity, ms).catch(() => {});
}

// ctx: { renderer, scene, rig, camera, collider, grab (grab.js), menu (variants.js), onTeleport?(point) }
export function createXR(ctx) {
  const { renderer, scene, rig, camera, collider } = ctx;
  renderer.xr.enabled = true;
  renderer.xr.setReferenceSpaceType('local-floor');

  const ctrlModels = new XRControllerModelFactory();
  const handModels = new XRHandModelFactory();
  const sides = {};                                  // 'left' | 'right' → state
  const slots = [0, 1].map(i => {
    const s = {
      index: i, handedness: null, source: null,
      ray: renderer.xr.getController(i), grip: renderer.xr.getControllerGrip(i), hand: renderer.xr.getHand(i),
      pinching: false, wasStickFwd: false, stickTurned: false, buttons: [],
      holder: new THREE.Object3D(), held: null, aiming: false,
    };
    s.grip.add(ctrlModels.createControllerModel(s.grip));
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
  }
  function hideAim() { arc.visible = false; ring.visible = false; cross.visible = false; aimWasOk = false; }

  function teleportTo(point) {
    // keep the head over the target: the head's horizontal offset in the rig moves with it
    const head = headWorld(v1);
    rig.position.x += point.x - head.x;
    rig.position.z += point.z - head.z;
    rig.position.y = point.y;
    if (ctx.onTeleport) ctx.onTeleport(point);
  }

  function snapTurn(sign) {
    const head = headWorld(v1);
    const a = THREE.MathUtils.degToRad(SNAP_DEG) * -sign;
    q1.setFromAxisAngle(THREE.Object3D.DEFAULT_UP, a);
    rig.position.sub(head).applyQuaternion(q1).add(head);
    rig.quaternion.premultiply(q1);
  }

  // place the rig where the desktop walker stands (feet, facing the camera's yaw)
  function enterAt(feet, yaw) {
    rig.position.copy(feet);
    rig.rotation.set(0, yaw, 0);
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

  // ---- menu helpers
  function menuHitFromRay(obj) {
    if (!ctx.menu || !ctx.menu.visible()) return null;
    obj.updateMatrixWorld(true);
    ray.set(obj.getWorldPosition(v1), v2.set(0, 0, -1).applyQuaternion(obj.getWorldQuaternion(q1)));
    ray.far = 5;
    return ctx.menu.hit(ray);
  }

  function jointPos(hand, name, out) {
    const j = hand.joints[name];
    return j && j.visible !== false ? j.getWorldPosition(out) : null;
  }

  const pinchPoint = new THREE.Vector3(), tip = new THREE.Vector3(), thumb = new THREE.Vector3();

  function update(dt) {
    if (!renderer.xr.isPresenting) return;
    const menuOpen = ctx.menu && ctx.menu.visible();
    let anyAim = false;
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
          if (ctx.menu) ctx.menu.hover(s.index, null);
          continue;
        }
        const d = tip.distanceTo(thumb);
        pinchPoint.addVectors(tip, thumb).multiplyScalar(0.5);
        if (ctx.menu) ctx.menu.hover(s.index, menuOpen && !s.held ? ctx.menu.near(pinchPoint, BUTTON_HOVER) : null);
        const wrist = s.hand.joints['wrist'];
        if (wrist) updateHolder(s, pinchPoint, wrist.getWorldQuaternion(q1), dt);
        const was = s.pinching;
        s.pinching = was ? d < PINCH_OFF : d < PINCH_ON;
        if (s.pinching && !was) {
          // priority as in the APK: grab, menu button, then teleport (right) / menu toggle (left)
          if (tryGrab(s, pinchPoint, GRAB_HAND)) { /* grabbing */ }
          else if (menuOpen && ctx.menu.touch(pinchPoint, BUTTON_TOUCH)) { /* pressed */ }
          else if (menuOpen && right && ctx.menu.press(menuHitFromRay(handRayObject(s)))) { /* pressed by ray */ }
          else if (right) s.aiming = true;
          else ctx.menu && ctx.menu.toggle(camera);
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
        const hit = menuOpen ? menuHitFromRay(s.ray) : null;
        s.laser.visible = !!menuOpen;
        if (ctx.menu) {
          if (hit && hit !== s.hoverHit) pulse(s, 0.1, 10);   // tick when the ray enters a button
          s.hoverHit = hit;
          ctx.menu.hover(s.index, hit);
        }
        if (down(0) && hit && ctx.menu.press(hit)) pulse(s, 0.4, 30);
        // X on the left (button 4) toggles the menu, like the APK
        if (!right && down(4) && ctx.menu) ctx.menu.toggle(camera);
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
          if (Math.abs(x) > 0.7 && !s.stickTurned) { snapTurn(Math.sign(x)); s.stickTurned = true; pulse(s, 0.1, 10); }
          if (Math.abs(x) < 0.3) s.stickTurned = false;
        }
      }
    }
    if (!anyAim) { hideAim(); aimTarget = null; }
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

  return { update, enterAt, teleportTo, snapTurn, slots };
}
