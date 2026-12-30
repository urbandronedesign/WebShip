// Draws the menu panel (panel_layout.js) in 3D: one canvas texture for the panel, redrawn only when its content changes;
// what follows a pointer (highlight, cursor) is separate small meshes, so hovering uploads no texture. Also the round
// button at the wrist and the message above the hand. Same panel in the headset and on the desktop (V).
import * as THREE from 'three';
import { PANEL } from './panel_layout.js';

const PX = 3.6;                                       // canvas pixels per mm
const MM = 0.001;
export const THEME = {
  surface: '#15181e', rail: '#1c2028', line: '#2c323d', button: '#272d38', disabled: '#1d2129', accent: '#2563eb',
  text: '#f5f7fa', dim: '#aab3c0', off: '#6d7685', font: 'system-ui, "Segoe UI", Roboto, sans-serif',
};
// text styles: size and smallest size in mm (a long text shrinks to min, then is cut with "…"), weight, colour
export const TYPE = {
  title: { size: 14, min: 10, weight: 600, color: THEME.text },
  button: { size: 11, min: 8.5, weight: 500, color: THEME.text },
  toggle: { size: 10.5, min: 8, weight: 500, color: THEME.text },
  entry: { size: 10.5, min: 9, weight: 600, color: THEME.text },
  tab: { size: 10, min: 8, weight: 500, color: THEME.dim },
  label: { size: 10, weight: 600, color: THEME.dim },
  count: { size: 9.5, weight: 500, color: THEME.dim },
  text: { size: 9, weight: 500, color: THEME.dim },
  sub: { size: 8.5, weight: 500, color: THEME.dim },
  message: { size: 11, min: 8, weight: 600, color: THEME.text },
  messageSub: { size: 9.5, min: 8, weight: 500, color: THEME.dim },
};
// sizes in mm of what lives outside the panel, and of the pointer marks
export const PARTS = { launcher: 40, message: { w: 236, h: 28, h2: 44 }, radius: 9, tabRadius: 8, edge: 1.5, cursor: 7 };
// 24 x 24 line icons
const ICONS = {
  options: 'M4 7h10M18 7h2M4 17h2M10 17h10M16 5v4M8 15v4',
  tour: 'M12 21s-6-5.6-6-11a6 6 0 0 1 12 0c0 5.4-6 11-6 11zM12 12a2 2 0 1 0 0-4 2 2 0 0 0 0 4z',
  lights: 'M9 18h6M10 21h4M8.500 14.500A6 6 0 1 1 15.500 14.500c-.7.6-.9 1.200-.9 2h-5.200c0-.8-.2-1.400-.9-2z',
  scenes: 'M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM12 2v2M12 20v2M2 12h2M20 12h2M5 5l1.400 1.400M17.600 17.600L19 19M5 19l1.400-1.400M17.600 6.400L19 5',
  glass: 'M12 3s6.500 6.600 6.500 11a6.500 6.500 0 0 1-13 0C5.500 9.600 12 3 12 3z',
  photo: 'M4 8h3l2-3h6l2 3h3v11H4zM12 16.500a3.500 3.500 0 1 0 0-7 3.500 3.500 0 0 0 0 7z',
  sound: 'M4 9.500v5h3.500L12 18.500v-13L7.500 9.500zM15.500 9a4.200 4.200 0 0 1 0 6M18 6.500a7.800 7.800 0 0 1 0 11',
  credits: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 11v5M12 7.900v.2',
  close: 'M6 6l12 12M18 6L6 18', prev: 'M14.500 6l-6 6 6 6', next: 'M9.500 6l6 6-6 6', check: 'M5 12.500l4.500 4.500L19 7.500',
  menu: 'M5 7h14M5 12h14M5 17h14',
};

function canvas(w, h) {
  const cv = document.createElement('canvas');
  cv.width = Math.round(w * PX); cv.height = Math.round(h * PX);
  const g = cv.getContext('2d');
  g.scale(PX, PX);
  const tex = new THREE.CanvasTexture(cv);
  tex.colorSpace = THREE.SRGBColorSpace; tex.anisotropy = 8;
  return { cv, g, tex };
}
function box(g, x, y, w, h, r, fill) { g.fillStyle = fill; g.beginPath(); g.roundRect(x, y, w, h, r); g.fill(); }
function icon(g, name, x, y, size, color) {
  if (!ICONS[name]) return;
  if (typeof Path2D === 'undefined') {                // the native host may have none: a character where a button needs its sign
    const c = { close: '×', prev: '‹', next: '›', menu: '≡', check: '✓' }[name];
    if (c) write(g, c, x, y + size / 2, size, { size, color, align: 'center' });
    return;
  }
  g.save(); g.translate(x, y); g.scale(size / 24, size / 24);
  g.strokeStyle = color; g.lineWidth = 2; g.lineCap = g.lineJoin = 'round';
  g.stroke(new Path2D(ICONS[name])); g.restore();
}
// text on one line: the size goes down to `min`, then the end is cut with "…"
function write(g, text, x, y, width, { size, min = size, weight = 500, color = THEME.text, align = 'left' }) {
  let s = size, t = String(text == null ? '' : text);
  const font = () => { g.font = `${weight} ${s}px ${THEME.font}`; };
  font();
  while (s > min && g.measureText(t).width > width) { s -= 0.5; font(); }
  if (g.measureText(t).width > width) {
    while (t.length > 1 && g.measureText(t + '…').width > width) t = t.slice(0, -1);
    t = t.trimEnd() + '…';
  }
  g.fillStyle = color; g.textAlign = align; g.textBaseline = 'middle';
  g.fillText(t, align === 'center' ? x + width / 2 : x, y);
}

function drawPanel(g, L) {
  const P = PANEL, T = THEME;
  g.clearRect(0, 0, P.w, P.h);
  box(g, 0, 0, P.w, P.h, P.r, T.surface);
  if (L.regions.some(r => r.kind === 'tab')) {
    g.fillStyle = T.rail; g.beginPath(); g.roundRect(0, 0, P.rail, P.h, [P.r, 0, 0, P.r]); g.fill();
  }
  g.strokeStyle = T.line; g.lineWidth = 1; g.beginPath(); g.roundRect(0.5, 0.5, P.w - 1, P.h - 1, P.r); g.stroke();
  for (const t of L.texts) {
    const m = t.y + t.h / 2;
    if (t.kind === 'title') write(g, t.text, t.x, m + 1, t.w, TYPE.title);
    else if (t.kind === 'count') write(g, t.text, t.x, m, t.w, { ...TYPE.count, align: 'center' });
    else if (t.kind === 'label') write(g, t.text, t.x, t.y + 8, t.w, TYPE.label);
    else if (t.kind === 'entry') {
      write(g, t.title, t.x, t.y + 8, t.w, TYPE.entry);
      write(g, t.sub, t.x, t.y + 20, t.w, TYPE.sub);
    } else write(g, t.text, t.x, t.y + 7, t.w, TYPE.text);
  }
  for (const r of L.regions) {
    const m = r.y + r.h / 2, ink = r.disabled ? T.off : T.text;
    if (r.kind === 'icon') {
      box(g, r.x, r.y, r.w, r.h, r.h / 2, r.disabled ? T.disabled : T.button);
      icon(g, r.icon, r.x + 6, r.y + 6, r.w - 12, ink);
    } else if (r.kind === 'tab') {
      if (r.selected) box(g, r.x, r.y, r.w, r.h, PARTS.tabRadius, T.accent);
      const s = Math.min(15, r.h - 6);
      icon(g, r.icon, r.x + 6, m - s / 2, s, r.selected ? T.text : T.dim);
      write(g, r.text, r.x + 25, m + 0.5, r.w - 29, { ...TYPE.tab, ...(r.selected && { weight: 600, color: T.text }) });
    } else if (r.toggle) {
      box(g, r.x, r.y, r.w, r.h, PARTS.radius, T.button);
      write(g, r.text, r.x + 9, m + 0.5, r.w - 42, { ...TYPE.toggle, color: ink });
      box(g, r.x + r.w - 29, m - 6.5, 22, 13, 6.5, r.selected ? T.accent : '#4a5261');
      g.fillStyle = '#fff'; g.beginPath(); g.arc(r.x + r.w - (r.selected ? 13.5 : 22.5), m, 4.6, 0, 7); g.fill();
    } else {
      box(g, r.x, r.y, r.w, r.h, PARTS.radius, r.selected ? T.accent : r.disabled ? T.disabled : T.button);
      // chosen = blue AND a check mark (not by colour alone); no room for the mark on a narrow button
      const mark = r.selected && r.w > 60;
      if (mark) icon(g, 'check', r.x + 7, m - 6, 12, '#fff');
      write(g, r.text, r.x + (mark ? 22 : 8), m + 0.5, r.w - (mark ? 30 : 16), { ...TYPE.button, weight: r.selected ? 600 : 500, color: ink, align: mark ? 'left' : 'center' });
    }
  }
  for (const p of L.pictures) {
    box(g, p.x - 4, p.y - 4, p.w + 8, p.h + 8, 6, '#fff');
    g.imageSmoothingEnabled = false; g.drawImage(p.canvas, p.x, p.y, p.w, p.h); g.imageSmoothingEnabled = true;
  }
}

function roundedShape(w, h, r) {
  const s = new THREE.Shape(), x = -w / 2, y = -h / 2;
  s.moveTo(x + r, y); s.lineTo(x + w - r, y); s.absarc(x + w - r, y + r, r, -Math.PI / 2, 0);
  s.lineTo(x + w, y + h - r); s.absarc(x + w - r, y + h - r, r, 0, Math.PI / 2);
  s.lineTo(x + r, y + h); s.absarc(x + r, y + h - r, r, Math.PI / 2, Math.PI);
  s.lineTo(x, y + r); s.absarc(x + r, y + r, r, Math.PI, Math.PI * 1.5);
  return s;
}
const flat = o => new THREE.MeshBasicMaterial({ transparent: true, toneMapped: false, fog: false, ...o });

export function createPanelView() {
  const P = PANEL, root = new THREE.Group();
  root.name = 'WS_Menu';
  const c = canvas(P.w, P.h);
  const body = new THREE.Mesh(new THREE.PlaneGeometry(P.w * MM, P.h * MM), flat({ map: c.tex, alphaTest: 0.5 }));
  body.renderOrder = 10; body.visible = false;
  root.add(body);
  const plane = new THREE.Plane(), v = new THREE.Vector3(), n = new THREE.Vector3(), q = new THREE.Quaternion();

  // ---- highlight, one per pointer: a light veil with a border over the button
  const shapes = new Map(), marks = new Map();
  function shape(w, h, r) {
    const k = `${w.toFixed(1)}x${h.toFixed(1)}`;
    if (!shapes.has(k)) {
      const outer = roundedShape((w + 2 * PARTS.edge) * MM, (h + 2 * PARTS.edge) * MM, (r + PARTS.edge) * MM);
      outer.holes.push(roundedShape(w * MM, h * MM, r * MM));
      shapes.set(k, { veil: new THREE.ShapeGeometry(roundedShape(w * MM, h * MM, r * MM), 8), edge: new THREE.ShapeGeometry(outer, 8) });
    }
    return shapes.get(k);
  }
  function mark(id, r) {
    let m = marks.get(id);
    if (!r) { if (m) m.group.visible = false; return; }
    if (!m) {
      m = { group: new THREE.Group(), veil: new THREE.Mesh(undefined, flat({ color: 0xffffff, opacity: 0.12, depthWrite: false })),
            edge: new THREE.Mesh(undefined, flat({ color: 0xffffff, depthWrite: false })), until: 0 };
      m.veil.renderOrder = 11; m.edge.renderOrder = 12;
      m.group.add(m.veil, m.edge); body.add(m.group); marks.set(id, m);
    }
    const s = shape(r.w, r.h, r.kind === 'icon' ? r.h / 2 - 0.1 : PARTS.radius);
    m.veil.geometry = s.veil; m.edge.geometry = s.edge;
    m.group.position.set((r.x + r.w / 2 - P.w / 2) * MM, (P.h / 2 - r.y - r.h / 2) * MM, 0.0015);
    m.group.visible = true;
  }
  let flashUntil = 0;
  // ---- cursor: where the ray or the finger meets the panel
  const cursor = new THREE.Mesh(new THREE.CircleGeometry(PARTS.cursor / 2 * MM, 20), flat({ color: 0xffffff, depthWrite: false }));
  cursor.renderOrder = 13; cursor.visible = false; body.add(cursor);

  // ---- the round button at the wrist
  const lc = canvas(PARTS.launcher, PARTS.launcher), launcher = new THREE.Mesh(new THREE.CircleGeometry(PARTS.launcher / 2 * MM, 40), flat({ map: lc.tex }));
  box(lc.g, 0, 0, 40, 40, 0, THEME.accent); icon(lc.g, 'menu', 9, 9, 22, '#fff');
  launcher.name = 'WS_MenuButton'; launcher.renderOrder = 10; launcher.visible = false;

  // ---- message (toast): text on one or two lines
  const TW = PARTS.message.w, TH = PARTS.message.h2, tc = canvas(TW, TH), toast = new THREE.Mesh(new THREE.PlaneGeometry(TW * MM, TH * MM), flat({ map: tc.tex }));
  toast.renderOrder = 10; toast.visible = false;
  root.add(toast);

  // a world point -> { x, y (mm on the panel), z (metres in front of it) }
  function toPanel(p) {
    body.updateWorldMatrix(true, false);
    const s = body.getWorldScale(v).x;
    body.worldToLocal(v.copy(p));
    return { x: v.x / MM + P.w / 2, y: P.h / 2 - v.y / MM, z: v.z * s };
  }
  return {
    root, body, launcher, toast, toPanel,
    draw(L) { drawPanel(c.g, L); c.tex.needsUpdate = true; },
    mark, cursor(x, y) { cursor.visible = x != null; if (x != null) cursor.position.set((x - P.w / 2) * MM, (P.h / 2 - y) * MM, 0.002); },
    flash(ms = 130) { flashUntil = performance.now() + ms; },
    tick() { const o = performance.now() < flashUntil ? 0.45 : 0.12; for (const m of marks.values()) m.veil.material.opacity = o; },
    // the panel point a ray meets from the front: { x, y, distance } or null outside the panel
    rayHit(ray) {
      body.updateWorldMatrix(true, false);
      n.set(0, 0, 1).applyQuaternion(body.getWorldQuaternion(q));
      if (ray.direction.dot(n) >= 0) return null;
      plane.setFromNormalAndCoplanarPoint(n, body.getWorldPosition(v));
      const at = ray.intersectPlane(plane, new THREE.Vector3());
      if (!at) return null;
      const distance = at.distanceTo(ray.origin), p = toPanel(at);
      return p.x >= 0 && p.x <= P.w && p.y >= 0 && p.y <= P.h ? { x: p.x, y: p.y, distance } : null;
    },
    drawToast(lines) {
      const g = tc.g, h = lines.length > 1 ? TH : PARTS.message.h, y = (TH - h) / 2;
      g.clearRect(0, 0, TW, TH);
      box(g, 0.5, y + 0.5, TW - 1, h - 1, 12, THEME.surface);
      g.strokeStyle = THEME.line; g.lineWidth = 1; g.beginPath(); g.roundRect(0.5, y + 0.5, TW - 1, h - 1, 12); g.stroke();
      lines.slice(0, 2).forEach((l, i) => write(g, l, 12, lines.length > 1 ? 14.5 + i * 15.5 : TH / 2 + 0.5, TW - 24,
        { ...(i ? TYPE.messageSub : TYPE.message), align: 'center' }));
      tc.tex.needsUpdate = true;
    },
  };
}

// Hands and controllers: a baked scene has no live light, so three's lit materials draw them black. A matcap shades them
// by their own shape, the same in every scene.
let matcap = null;
export function shadeWithoutLights(object, { color = 0xffffff } = {}) {
  if (!matcap) {
    const cv = document.createElement('canvas'); cv.width = cv.height = 128;
    const g = cv.getContext('2d'), r = g.createRadialGradient(50, 38, 4, 64, 64, 66);
    r.addColorStop(0, '#ffffff'); r.addColorStop(0.45, '#c9ced6'); r.addColorStop(0.85, '#767e8b'); r.addColorStop(1, '#4b525e');
    g.fillStyle = r; g.fillRect(0, 0, 128, 128);
    matcap = new THREE.CanvasTexture(cv); matcap.colorSpace = THREE.SRGBColorSpace;
  }
  object.traverse(o => {
    if (!o.isMesh || !o.material) return;
    const swap = m => (m.isMeshBasicMaterial ? m : new THREE.MeshMatcapMaterial({ matcap, map: m.map || null, color: m.map ? 0xffffff : color, toneMapped: false, fog: false }));
    o.material = Array.isArray(o.material) ? o.material.map(swap) : swap(o.material);
  });
}
