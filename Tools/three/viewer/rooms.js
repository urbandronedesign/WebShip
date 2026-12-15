// Rooms: go to a room by its name. <Project>/WebShip/three/rooms.json (rooms_export.mjs, step "rooms" of export-all.ps1:
// the rooms found in collision.glb, named after what stands in them, the owner's <Project>/WebShip/rooms.json applied).
// No file (or ?rooms=0) = no Rooms list anywhere.
//   Desktop: R opens / closes the Rooms list (click = go; the list also has "Back to start", R's old job), the same list
//            in the help overlay; ?room=<id | n> opens at that room (no fade).
//   VR:      a "Rooms" tab in the menu, the FIRST tab (variants.js setPage first): one button per room, trigger or pinch.
//            The menu opens with X on the left controller or a left-hand pinch: said once, the first time VR starts
//            (menuHint). While aiming the teleport arc, the room it lands in is named over the ring (xr.setAimLabel).
// A jump is the tour's (tour.js jumperFor): fade, feet on the floor, level horizon, head over the target in VR.
import * as THREE from 'three';
import { jumperFor } from './tour.js';
import { EYE } from './physics.js';

const MAX_MENU = 20;                                   // room buttons in the VR menu (two columns)
const HINT_KEY = 'webship.menuHint', HINT_MS = 9000;

// ---- pure parts (tests/rooms.test.mjs)

// rooms.json -> clean rooms (bad entries dropped, directions horizontal + normalised; file order kept: the export orders)
export function parseRooms(json) {
  const list = json && Array.isArray(json.rooms) ? json.rooms : [];
  const ok = v => Array.isArray(v) && v.length === 3 && v.every(Number.isFinite);
  const out = [];
  for (const r of list) {
    if (!r || !ok(r.stand) || !r.name) continue;
    let d = ok(r.direction) ? [r.direction[0], 0, r.direction[2]] : [0, 0, -1];
    const n = Math.hypot(d[0], d[2]);
    d = n > 1e-6 ? [d[0] / n, 0, d[2] / n] : [0, 0, -1];
    out.push({ id: String(r.id || out.length + 1), name: String(r.name), stand: r.stand.slice(), direction: d,
               area: Number.isFinite(r.area_m2) ? r.area_m2 : null, open: !!r.open,
               floorY: Array.isArray(r.floor_y) && r.floor_y.length === 2 && r.floor_y.every(Number.isFinite) ? r.floor_y.slice() : null });
  }
  return out;
}

// rooms.json "grid" -> { w, h, cell, origin, layers: [Uint16Array(w * h)] } (room index + 1 per cell, 0 = none), or null
export function decodeGrid(g) {
  if (!g || !(g.w > 0) || !(g.h > 0) || !(g.cell > 0) || !Array.isArray(g.origin) || !Array.isArray(g.layers)) return null;
  const size = g.w * g.h;
  const layers = [];
  for (const rle of g.layers) {
    const a = new Uint16Array(size);
    let p = 0;
    for (let i = 0; i + 1 < rle.length && p < size; i += 2) { a.fill(rle[i], p, Math.min(size, p + rle[i + 1])); p += rle[i + 1]; }
    if (p !== size) return null;                       // a truncated grid: better none than a wrong one
    layers.push(a);
  }
  return { w: g.w, h: g.h, cell: g.cell, origin: g.origin.slice(), layers };
}

// the room under a point (feet or a teleport target, glTF metres): its cell's rooms, the one whose floor is nearest under
// the point (within 1.2 m). -> index into rooms | -1
export function roomIndexAt(grid, rooms, p) {
  if (!grid || !p) return -1;
  const i = Math.floor((p[0] - grid.origin[0]) / grid.cell), j = Math.floor((p[2] - grid.origin[1]) / grid.cell);
  if (i < 0 || j < 0 || i >= grid.w || j >= grid.h) return -1;
  let best = -1, bd = Infinity;
  for (const L of grid.layers) {
    const r = L[j * grid.w + i] - 1;
    if (r < 0 || !rooms[r]) continue;
    const f = rooms[r].floorY;
    const d = f ? (p[1] < f[0] ? f[0] - p[1] : p[1] > f[1] ? p[1] - f[1] : 0) : 0;
    if (d <= 1.2 && d < bd) { bd = d; best = r; }
  }
  return best;
}

// ?room=<id | n (1-based)> -> index | -1
export function roomFromParam(v, rooms) {
  if (v == null || v === '') return -1;
  const byId = rooms.findIndex(r => r.id === v);
  if (byId >= 0) return byId;
  return /^\d+$/.test(v) && +v >= 1 && +v <= rooms.length ? +v - 1 : -1;
}

// ---- the viewer

// The first time VR starts on this browser: where the menu is (left X, left pinch), floating in front for a few seconds.
function menuHint(ctx) {
  const { renderer, camera } = ctx;
  let shown = false;
  try { shown = localStorage.getItem(HINT_KEY) === '1'; } catch { /* private mode: show it every session */ }
  if (shown || !renderer.xr) return;
  renderer.xr.addEventListener('sessionstart', function once() {
    renderer.xr.removeEventListener('sessionstart', once);
    if (!ctx.menu) return;
    try { localStorage.setItem(HINT_KEY, '1'); } catch { /* ignore */ }
    const cv = document.createElement('canvas');
    cv.width = 1024; cv.height = 200;
    const g = cv.getContext('2d');
    g.fillStyle = 'rgba(20,22,26,0.9)';
    g.beginPath(); g.roundRect(4, 4, 1016, 192, 36); g.fill();
    g.fillStyle = '#fff'; g.textAlign = 'center'; g.textBaseline = 'middle';
    g.font = '600 54px system-ui, sans-serif';
    g.fillText('Menu: rooms, tour, options', 512, 66, 980);
    g.font = '400 42px system-ui, sans-serif';
    g.fillText('Press X on the left controller, or pinch with your left hand', 512, 140, 980);
    const tex = new THREE.CanvasTexture(cv);
    tex.colorSpace = THREE.SRGBColorSpace;
    const m = new THREE.Mesh(new THREE.PlaneGeometry(0.62, 0.121),
      new THREE.MeshBasicMaterial({ map: tex, transparent: true, depthTest: false, depthWrite: false, toneMapped: false }));
    m.position.set(0, -0.12, -0.8); m.renderOrder = 1e8;
    camera.add(m);                                     // follows the head
    setTimeout(() => { camera.remove(m); m.geometry.dispose(); m.material.dispose(); tex.dispose(); }, HINT_MS);
  });
}

// ctx: { renderer, camera, collider, walker: () => walker, xr: () => xr|null, menu (variants.js)|null, walk?(), flash?(text),
//        home?() (back to start), unlock?() (release the mouse: the list needs it), data? (rooms.json parsed; else fetched) }
export async function createRooms(ctx, params = new URLSearchParams()) {
  menuHint(ctx);
  if (params.get('rooms') === '0') return null;
  let json = ctx.data;
  if (json === undefined) {
    try { const r = await fetch('scene/rooms.json'); json = r.ok ? await r.json() : null; } catch { json = null; }
  }
  const rooms = parseRooms(json);
  if (!rooms.length) return null;
  const grid = decodeGrid(json.grid);
  const jumper = jumperFor(ctx);
  // a room as a tour-like stop: the eye over its standing point (the jump finds the floor under it again)
  const stopOf = r => ({ name: r.name, position: [r.stand[0], r.stand[1] + EYE, r.stand[2]], direction: r.direction });
  let current = -1;
  const changed = [];
  const notify = () => { for (const f of changed) f(); mark(); };

  function goTo(i) {
    if (!rooms[i]) return false;
    jumper.go(stopOf(rooms[i]), 'room', () => {
      current = i;
      if (ctx.flash) ctx.flash(rooms[i].name);
      notify();
    });
    return true;
  }
  // any other jump (a tour stop): no room is "the one you went to" any more
  jumper.onArrive(by => {
    if (by !== 'room') { current = -1; notify(); }
    if (ctx.menu && ctx.menu.follow) ctx.menu.follow();
  });

  // ---- desktop: the Rooms panel (R) and the help overlay's list (index.html #rooms, #roomList)
  const panel = document.getElementById('rooms'), helpList = document.getElementById('roomList');
  const items = [];
  const button = (text, onClick, kbd) => {
    const b = document.createElement('button');
    b.type = 'button';
    if (kbd) { const k = document.createElement('kbd'); k.textContent = kbd; b.append(k, ' '); }
    b.append(text);
    b.addEventListener('click', onClick);
    return b;
  };
  const fill = (box, closeAfter) => {
    rooms.forEach((r, i) => {
      const b = button(r.name, () => { goTo(i); if (closeAfter) show(false); });
      if (r.area) b.title = `${r.area} m²`;
      box.append(b, ' ');
      items.push([b, i]);
    });
  };
  function show(on) {
    if (!panel) return;
    panel.hidden = !on;
    if (on) {
      if (ctx.unlock) ctx.unlock();
      const b = panel.querySelector('.list button.on') || panel.querySelector('.list button');
      if (b) b.focus({ preventScroll: true });
    }
  }
  if (panel) {
    const box = panel.querySelector('.list');
    fill(box, true);
    if (ctx.home) box.append(button('Back to start', () => { ctx.home(); current = -1; notify(); show(false); }));
    panel.querySelector('.close')?.addEventListener('click', () => show(false));
  }
  if (helpList) { fill(helpList.querySelector('span'), false); helpList.hidden = false; }
  function mark() { for (const [b, i] of items) b.classList.toggle('on', i === current); }

  // ---- VR: the menu's Rooms tab, first
  if (ctx.menu && ctx.menu.setPage) {
    ctx.menu.setPage('rooms', {
      tab: 'Rooms', title: 'Rooms: go to', cols: 2, max: Math.min(MAX_MENU, rooms.length), first: true,
      items: () => rooms.slice(0, MAX_MENU).map((r, i) => ({ id: i, label: r.name })),
      selected: id => id === current,
      press: id => goTo(id),
      onChange: cb => changed.push(cb),
    });
  }
  // ---- VR: the name of the room the teleport arc lands in
  const nameAt = p => { const i = roomIndexAt(grid, rooms, [p.x, p.y, p.z]); return i >= 0 ? rooms[i].name : null; };
  const hookAim = () => { const x = ctx.xr && ctx.xr(); if (x && x.setAimLabel) x.setAimLabel(nameAt); };
  hookAim();
  if (ctx.renderer.xr) ctx.renderer.xr.addEventListener('sessionstart', hookAim);

  const api = {
    rooms, grid,
    get current() { return current; },
    goTo,
    nameAt,
    listOpen: () => !!panel && !panel.hidden,
    show,
    // main.js's keydown: R opens / closes the list, Escape closes it. true when the key was ours
    key(e) {
      if (e.ctrlKey || e.metaKey || e.altKey) return false;
      if (e.code === 'KeyR') { if (!e.repeat) show(!api.listOpen()); return true; }
      if (e.code === 'Escape' && api.listOpen()) { show(false); return true; }
      return false;
    },
  };
  // ?room=<id | n>: open there, no fade
  const at = roomFromParam(params.get('room'), rooms);
  if (at >= 0) { jumper.at(stopOf(rooms[at]), 'room'); current = at; notify(); }
  return api;
}
