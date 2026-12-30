// Phones and tablets, on the plain page (no VR): a walking stick at the bottom left, drag anywhere else to look, tap the
// floor to go there, and buttons for what the keyboard does on a computer. main.js gives it the actions.
//   The controls show at once on a device whose main pointer is a finger, and at the first touch on any other (a laptop
//   with a touch screen); a mouse click there puts them away. A browser without pointer lock (iPad with a mouse, iPhone)
//   gets drag to look from its mouse too: a click could never capture it.
// The first part is pure: tests/touch.test.mjs. The whole thing in a browser: tests/visual/touch_session.mjs.

export const STICK = { radius: 46, dead: 0.12, max: 1.5 };   // px the knob travels; share that does nothing; x WALK at full push
export const TAP = { move: 12, ms: 400 };                    // px and time: under both a touch is a tap, else a drag
const PITCH_MAX = 85 * Math.PI / 180;

// px from the stick's centre (y down) -> { x: right, y: forward } in units of the walking speed, 0 to STICK.max long
export function stickVector(dx, dy, o = STICK) {
  const l = Math.hypot(dx, dy), k = Math.min(1, l / o.radius);
  if (k <= o.dead) return { x: 0, y: 0 };
  const s = o.max * (k - o.dead) / (1 - o.dead) / l;
  return { x: dx * s, y: dy ? -dy * s : 0 };
}

// a drag of dx, dy px -> the new { yaw, pitch }: the picture follows the finger, a little ahead of it (GAIN), or a phone held
// upright would need four swipes to turn round. fov: vertical, degrees; h: the view's height in px
export const GAIN = 1.4;
export function dragLook(yaw, pitch, dx, dy, fov, h) {
  const k = GAIN * 2 * Math.tan(fov * Math.PI / 360) / Math.max(1, h);
  return { yaw: yaw + dx * k, pitch: Math.max(-PITCH_MAX, Math.min(PITCH_MAX, pitch + dy * k)) };
}

// The vertical field of view: `base` on a wide view; more on a phone held upright, where 75 degrees of height leave 39 of
// width and a room can't be read. At most 95: beyond that the edges stretch.
export function viewFov(aspect, base = 75, minWidth = 60, max = 95) {
  const need = 2 * Math.atan(Math.tan(minWidth * Math.PI / 360) / Math.max(0.1, aspect)) * 180 / Math.PI;
  return Math.max(base, Math.min(max, need));
}

// The menu panel (w x h metres at scale 1) straight ahead at `dist`: the scale that fits it in the view, no more than
// `maxPx` screen pixels per panel millimetre (a tablet needs no menu over the whole screen)
export function panelScale({ fov, aspect, heightPx, w = 0.36, h = 0.27, dist, maxPx = 1.8 }) {
  const H = 2 * dist * Math.tan(fov * Math.PI / 360), W = H * aspect;
  return Math.min(0.94 * W / w, 0.86 * H / h, maxPx * 1000 * H / heightPx);
}

// el: the canvas. on: { ready(), look(dx, dy), tap(event), menu(), start(), putDown() }. coarse: the main pointer is a finger
export function createTouch({ el, on, coarse = false, canLock = true, doc = document }) {
  const vec = { x: 0, y: 0 };
  const ui = doc.createElement('div');
  ui.id = 'touch';
  ui.innerHTML = '<div class="stick" role="img" aria-label="Walk: drag this circle"><i></i></div>' +
    '<div class="btns"><button type="button" data-a="putDown" hidden>Put down</button>' +
    '<button type="button" data-a="start">Start point</button><button type="button" data-a="menu" hidden>Menu</button></div>';
  doc.body.appendChild(ui);
  const stick = ui.querySelector('.stick'), knob = stick.querySelector('i');
  const button = a => ui.querySelector(`[data-a="${a}"]`);
  for (const b of ui.querySelectorAll('button')) b.addEventListener('click', () => { if (on.ready()) on[b.dataset.a](); });

  let active = false, stickId = null, drag = null, fingerLast = false;
  function show(v) { active = v; doc.body.classList.toggle('touch', v); if (!v) release(); }
  const byDrag = e => e.pointerType !== 'mouse' || !canLock;

  // ---- walking
  function push(e) {
    const r = stick.getBoundingClientRect(), dx = e.clientX - r.left - r.width / 2, dy = e.clientY - r.top - r.height / 2;
    Object.assign(vec, stickVector(dx, dy));
    const k = Math.min(1, STICK.radius / (Math.hypot(dx, dy) || 1));
    knob.style.transform = `translate(${dx * k}px, ${dy * k}px)`;
  }
  function letGo() { stickId = null; vec.x = vec.y = 0; knob.style.transform = ''; }
  stick.addEventListener('pointerdown', e => {
    if (stickId !== null) return;
    e.preventDefault();
    stickId = e.pointerId; try { stick.setPointerCapture(e.pointerId); } catch { /* the finger is already gone */ }
    push(e);
  });
  stick.addEventListener('pointermove', e => { if (e.pointerId === stickId) push(e); });
  for (const t of ['pointerup', 'pointercancel', 'lostpointercapture']) stick.addEventListener(t, e => { if (e.pointerId === stickId) letGo(); });

  // ---- looking and tapping, one finger at a time
  el.addEventListener('pointerdown', e => {
    fingerLast = byDrag(e);
    if (!fingerLast) { if (active && !coarse) show(false); return; }
    if (!active) show(true);
    if (drag) return;
    drag = { id: e.pointerId, x: e.clientX, y: e.clientY, x0: e.clientX, y0: e.clientY, t: e.timeStamp, moved: false };
    try { el.setPointerCapture(e.pointerId); } catch { /* the finger is already gone */ }
  });
  el.addEventListener('pointermove', e => {
    if (!drag || e.pointerId !== drag.id) return;
    if (!drag.moved && Math.hypot(e.clientX - drag.x0, e.clientY - drag.y0) < TAP.move) return;
    if (!drag.moved) { drag.moved = true; drag.x = e.clientX; drag.y = e.clientY; return; }   // no jump when the drag starts
    if (on.ready()) on.look(e.clientX - drag.x, e.clientY - drag.y);
    drag.x = e.clientX; drag.y = e.clientY;
  });
  el.addEventListener('pointerup', e => {
    if (!drag || e.pointerId !== drag.id) return;
    const tap = !drag.moved && e.timeStamp - drag.t < TAP.ms;
    drag = null;
    if (tap && on.ready()) on.tap(e);
  });
  for (const t of ['pointercancel', 'lostpointercapture']) el.addEventListener(t, e => { if (drag && e.pointerId === drag.id) drag = null; });
  // a call, another app, the screen turned: no walking on by itself
  function release() { letGo(); drag = null; }
  addEventListener('blur', release);
  addEventListener('resize', release);
  doc.addEventListener('visibilitychange', release);
  el.addEventListener('contextmenu', e => { if (fingerLast) e.preventDefault(); });

  show(coarse);
  return {
    get active() { return active; },
    // the last press on the canvas was handled here: its click event must not ask for the mouse
    get handled() { return fingerLast; },
    vec,
    setMenu(has, open) { button('menu').hidden = !has; doc.body.classList.toggle('menu-open', open); if (open) letGo(); },
    setHolding(v) { button('putDown').hidden = !v; },
  };
}
