// Guided tour: the stops of <Project>/WebShip/three/tour.json (Tools/editor/ws_tour.py: the map's cameras + the
// PlayerStart, glTF metres, eye position + forward vector). No file = no tour: createTour resolves null.
//   Desktop: keys 1-9 jump, N / P next / previous (visitor mode: in ?debug=1 the digits and P keep their developer
//            meaning, N still works), a list in the help overlay (click = go), ?tour=auto plays the stops in a loop
//            (?dwell=<s>, default 8) until any key, click or wheel.
//   VR:      a "Tour" page in the variant menu (variants.js setTour): the stops as buttons + Previous / Next.
// A jump fades to black in 350 ms, places the visitor, fades back in. Placement: feet on the floor under the stop's
// eye (physics.js teleportTarget: walkable + room to stand), else eye height - EYE; facing the stop's direction.
// On the desktop the camera takes the whole direction (pitch too); in VR the rig only ever turns about the vertical
// axis (xr.turnBy) so the horizon stays level, then xr.teleportTo keeps the head over the target.
import * as THREE from 'three';
import { teleportTarget, EYE } from './physics.js';

export const FADE_MS = 350, DEFAULT_DWELL_S = 8, FLOOR_REACH = 4;

// ---- pure parts (tests/tour.test.mjs)

// tour.json -> clean stops, in "order" (then file order); bad entries dropped, directions normalised
export function parseStops(json) {
  const list = json && Array.isArray(json.stops) ? json.stops : [];
  const ok = v => Array.isArray(v) && v.length === 3 && v.every(Number.isFinite);
  return list
    .map((s, i) => ({ s, i }))
    .filter(({ s }) => s && ok(s.position) && ok(s.direction))
    .sort((a, b) => (Number.isFinite(a.s.order) ? a.s.order : a.i) - (Number.isFinite(b.s.order) ? b.s.order : b.i) || a.i - b.i)
    .map(({ s, i }) => {
      const n = Math.hypot(...s.direction) || 1;
      return { name: String(s.name || `Stop ${i + 1}`), position: s.position.slice(),
               direction: s.direction.map(c => c / n), fov: Number.isFinite(s.fov) ? s.fov : 90 };
    });
}

// rig.rotation.y that makes the -Z forward axis look along d (horizontal part), as xr.enterAt's yaw; null when d is vertical
export function yawFromDirection(d) {
  if (Math.hypot(d[0], d[2]) < 1e-4) return null;
  return Math.atan2(-d[0], -d[2]);
}
// shortest signed turn from one yaw to another, (-PI, PI]
export function turnBetween(from, to) {
  let a = (to - from) % (2 * Math.PI);
  if (a > Math.PI) a -= 2 * Math.PI;
  if (a <= -Math.PI) a += 2 * Math.PI;
  return a;
}

// fade out -> (arrive: place the visitor) -> fade in. tick(now) -> { alpha 0..1 (black), arrive: index | null, idle }
// A new start() while fading keeps the alpha it is at (no flash) and only changes the target.
export function createFader(ms = FADE_MS) {
  let phase = 'idle', t0 = 0, target = -1;
  const alpha = now => phase === 'out' ? Math.min(1, (now - t0) / ms) : phase === 'in' ? Math.max(0, 1 - (now - t0) / ms) : 0;
  return {
    busy: () => phase !== 'idle',
    start(index, now) {
      const a = alpha(now);
      target = index; phase = 'out'; t0 = now - a * ms;
    },
    tick(now) {
      let arrive = null;
      if (phase === 'out' && now - t0 >= ms) { arrive = target; phase = 'in'; t0 = now; }
      else if (phase === 'in' && now - t0 >= ms) phase = 'idle';
      return { alpha: alpha(now), arrive, idle: phase === 'idle' };
    },
  };
}

// who is next while the tour plays: after the visitor has been at a stop for dwellMs, the next stop (wrapping);
// the dwell starts when a jump has ARRIVED, never while it is still fading. stop() on any user input.
export function createAutoplay({ count, dwellMs }) {
  let active = false, nextAt = Infinity, cur = -1;
  return {
    get active() { return active; },
    start(now, current = -1) { active = count > 1; cur = current; nextAt = now + dwellMs; },
    stop() { active = false; nextAt = Infinity; },
    arrived(now, index) { cur = index; if (active) nextAt = now + dwellMs; },
    tick(now, busy) {
      if (!active || busy || now < nextAt) return -1;
      nextAt = Infinity;                               // until the jump arrives
      return (cur + 1) % count;
    },
  };
}

// key -> action, no side effects: { go: index } | { next } | { prev } | null. `digits`: the 1-9 / P keys are the
// tour's (visitor mode); in debug mode they keep the developer meaning.
export function keyAction(code, count, digits) {
  const m = /^(?:Digit|Numpad)([1-9])$/.exec(code);
  if (m && digits && +m[1] <= count) return { go: +m[1] - 1 };
  if (code === 'KeyN') return { next: true };
  if (code === 'KeyP' && digits) return { prev: true };
  return null;
}

// ---- the viewer

// ctx: { renderer, camera, rig, collider, walker: () => walker, xr: () => xr|null, menu (variants.js)|null,
//        walk?() (leave orbit mode), flash?(text), data? (tour.json parsed; else fetched) }
export async function createTour(ctx, params = new URLSearchParams()) {
  const mode = params.get('tour');
  if (mode === '0' || mode === 'off') return null;
  let json = ctx.data;
  if (json === undefined) {
    try { const r = await fetch('scene/tour.json'); json = r.ok ? await r.json() : null; } catch { json = null; }
  }
  const stops = parseStops(json);
  if (stops.length < 2) return null;                   // one stop (the start alone) is no tour

  const { renderer, camera } = ctx;
  const fader = createFader(FADE_MS);
  const auto = createAutoplay({ count: stops.length, dwellMs: (Number(params.get('dwell')) || DEFAULT_DWELL_S) * 1000 });
  const arrivals = [];
  // the visitor starts on the PlayerStart: stop 0 when the export named it "Start" (tour.py START_NAME); else on no stop
  let index = stops[0].name === 'Start' ? 0 : -1;

  // fade: a black div on the desktop, the camera-attached quad + comfort vignette in VR (xr.setFade)
  const veil = document.createElement('div');
  veil.style.cssText = 'position:fixed;inset:0;background:#000;opacity:0;pointer-events:none;z-index:4';
  document.body.appendChild(veil);
  const setFade = a => { veil.style.opacity = String(a); const x = ctx.xr && ctx.xr(); if (x && x.setFade) x.setFade(a); };

  const rayDown = new THREE.Raycaster();
  function feetFor(stop) {
    const eye = new THREE.Vector3(...stop.position);
    rayDown.set(eye, new THREE.Vector3(0, -1, 0));
    rayDown.far = FLOOR_REACH;
    const t = teleportTarget(rayDown, ctx.collider);
    return t.point ? t.point.clone() : eye.setY(eye.y - EYE);   // no floor to stand on: the eye keeps its height
  }
  function headYaw() {
    const d = camera.getWorldDirection(new THREE.Vector3());
    return Math.hypot(d.x, d.z) < 1e-3 ? null : Math.atan2(-d.x, -d.z);
  }
  function place(stop) {
    const feet = feetFor(stop), yaw = yawFromDirection(stop.direction);
    const xr = ctx.xr && ctx.xr();
    if (renderer.xr.isPresenting && xr) {
      const hy = headYaw();
      if (yaw != null && hy != null) xr.turnBy(turnBetween(hy, yaw));   // about the head, vertical axis only
      xr.teleportTo(feet);
    } else {
      const walker = ctx.walker();
      if (!walker) return;
      if (ctx.walk) ctx.walk();
      walker.placeOnFloor(feet); walker.eye(camera.position);
      camera.lookAt(camera.position.clone().add(new THREE.Vector3(...stop.direction)));
    }
  }
  function arrive(i, instant) {
    place(stops[i]);
    index = i;
    auto.arrived(performance.now(), i);
    if (!instant && ctx.flash) ctx.flash(`${i + 1}. ${stops[i].name}`);
    mark();
    for (const f of arrivals) f(i);
  }

  function goTo(i) {
    if (!(i >= 0 && i < stops.length)) return false;
    fader.start(i, performance.now());
    return true;
  }
  const next = () => goTo((index + 1) % stops.length);
  const prev = () => goTo(index <= 0 ? stops.length - 1 : index - 1);

  // the fader's clock: an interval, not requestAnimationFrame, which stops while a headset session runs
  function tick() {
    const now = performance.now();
    const f = fader.tick(now);
    setFade(f.alpha);
    if (f.arrive != null) arrive(f.arrive);
    const n = auto.tick(now, fader.busy());
    if (n >= 0) goTo(n);
  }
  const timer = setInterval(tick, 16);

  // ---- the help overlay's list (index.html #tourStops)
  const listEl = document.getElementById('tourStops');
  const items = [];
  if (listEl) {
    const box = listEl.querySelector('span');
    stops.forEach((s, i) => {
      const b = document.createElement('button');
      b.type = 'button';
      if (i < 9) { const k = document.createElement('kbd'); k.textContent = String(i + 1); b.append(k, ' '); }
      b.append(s.name);
      b.addEventListener('click', () => { auto.stop(); goTo(i); });
      box.append(b, ' ');
      items.push(b);
    });
    listEl.hidden = false;
  }
  function mark() { items.forEach((b, i) => b.classList.toggle('on', i === index)); }

  // any user input ends the autoplay (capture: before the viewer's own handlers)
  const stopAuto = () => auto.stop();
  for (const t of ['keydown', 'pointerdown', 'wheel', 'touchstart']) addEventListener(t, stopAuto, { capture: true, passive: true });
  renderer.xr.addEventListener('sessionstart', stopAuto);

  const api = {
    stops,
    get index() { return index; },
    get autoplay() { return auto.active; },
    goTo: i => { auto.stop(); return goTo(i); },       // a person pressing: the tour stops playing by itself
    next: () => { auto.stop(); next(); },
    prev: () => { auto.stop(); prev(); },
    play() { auto.start(performance.now(), index); },
    stop: stopAuto,
    onArrive: f => arrivals.push(f),
    // main.js's keydown: true when the key was the tour's. e.repeat is swallowed (a held N would queue jumps)
    key(e, debug) {
      if (e.ctrlKey || e.metaKey || e.altKey) return false;
      const a = keyAction(e.code, stops.length, !debug);
      if (!a) return false;
      if (e.repeat) return true;
      if ('go' in a) api.goTo(a.go); else if (a.next) api.next(); else api.prev();
      return true;
    },
    dispose() { clearInterval(timer); veil.remove(); },
  };
  if (ctx.menu && ctx.menu.setTour) ctx.menu.setTour(api);

  // ?tour=auto plays from the start; ?tour=<n> opens at stop n (1-based), no fade
  if (mode === 'auto') api.play();
  else if (/^\d+$/.test(mode || '') && +mode >= 1 && +mode <= stops.length) arrive(+mode - 1, true);
  mark();
  return api;
}
