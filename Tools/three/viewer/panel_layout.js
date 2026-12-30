// The menu panel's layout and hand logic. Pure (no DOM, no three): tests/panel_layout.test.mjs.
// Units are millimetres on the panel, origin top left. panel_view.js draws it, variants.js fills it, xr.js moves it.
//   +--------+---------------------------+
//   | rail   | title      < 1/2 >     x  |   rail: one entry per page (icon + name); none with a single page
//   |        | content rows              |   rows that don't fit go to the next sheet (< 1/2 >)
//   |        | footer (always visible)   |
//   +--------+---------------------------+
// Sizes follow Meta's hand UI guidance: targets of 22 mm or more, 12 mm between neighbouring content buttons.
export const PANEL = { w: 360, h: 270, r: 16, pad: 14, header: 46, rail: 90, row: 32, gap: 12, icon: 28 };
const HEIGHT = { label: 20, entry: 30, text: 15 };
const TEXT_MM = 4.6;                                  // mean width of a character of the small text

export function wrap(text, width) {
  const max = Math.max(8, Math.floor(width / TEXT_MM)), out = [];
  let line = '';
  for (const word of String(text || '').split(/\s+/).filter(Boolean)) {
    if (line && line.length + 1 + word.length > max) { out.push(line); line = word; } else line = line ? line + ' ' + word : word;
  }
  if (line) out.push(line);
  return out;
}

// a row's height with the gap under it
function rowHeight(r) {
  if (r.type === 'buttons') return PANEL.row + PANEL.gap;
  if (r.type === 'picture') return r.size + PANEL.gap;
  return HEIGHT[r.type];
}

// rows -> sheets of rows, each at most `height` tall. A label never ends a sheet: it goes with the row it names, and is
// repeated ("label" of the group) at the top of the next sheet when its group is cut.
export function paginate(rows, height) {
  const sheets = [];
  let cur = [], used = 0, label = null;
  const room = h => used + h - PANEL.gap <= height;   // the last row's gap may hang over
  rows.forEach((r, i) => {
    if (r.type === 'label') label = r;
    const next = r.type === 'label' ? rows[i + 1] : null;
    const need = rowHeight(r) + (next ? rowHeight(next) : 0);
    if (cur.length && !room(need)) {
      sheets.push(cur); cur = []; used = 0;
      if (label && r !== label) { cur.push(label); used += rowHeight(label); }
    }
    cur.push(r); used += rowHeight(r);
  });
  if (cur.length || !sheets.length) sheets.push(cur);
  return sheets;
}

// tabs: [{ id, label }]; page: { title, rows, footer? (a buttons row) }
// a row: { type: 'label' | 'text', text } | { type: 'entry', title, sub } | { type: 'picture', size, canvas }
//      | { type: 'buttons', cells: [{ text, data, selected?, disabled?, toggle?, w? (share of the width) }], cols? }
// -> { regions (what can be pressed: { key, kind, x, y, w, h, ... }), texts, pictures, sheet, sheets }
export function layoutPanel({ tabs = [], active = null, page, sheet = 0 }) {
  const P = PANEL, regions = [], texts = [], pictures = [];
  const add = (kind, x, y, w, h, o) => regions.push({ kind, x, y, w, h, key: kind + ':' + JSON.stringify(o.data), ...o });
  const rail = tabs.length > 1;
  const x0 = rail ? P.rail + P.pad : P.pad + 2, width = P.w - P.pad - x0;
  if (rail) {
    const pitch = Math.min(40, (P.h - 16) / tabs.length);
    tabs.forEach((t, i) => add('tab', 8, 8 + i * pitch, P.rail - 12, pitch - 8, { text: t.label, icon: t.id, selected: t.id === active, data: { tab: t.id } }));
  }
  const top = P.header, bottom = P.h - P.pad, footer = page.footer ? P.row + P.gap : 0;
  const sheets = paginate(page.rows, bottom - top - footer), n = sheets.length, at = Math.min(Math.max(0, sheet), n - 1);
  const iy = (P.header - P.icon) / 2 + 1;
  let right = P.w - P.pad - P.icon;
  add('icon', right, iy, P.icon, P.icon, { icon: 'close', data: { close: true } });
  if (n > 1) {
    right -= P.gap + P.icon;
    add('icon', right, iy, P.icon, P.icon, { icon: 'next', disabled: at === n - 1, data: { sheet: at + 1 } });
    right -= 34;
    texts.push({ kind: 'count', x: right, y: iy, w: 34, h: P.icon, text: `${at + 1} / ${n}` });
    right -= P.icon;
    add('icon', right, iy, P.icon, P.icon, { icon: 'prev', disabled: at === 0, data: { sheet: at - 1 } });
  }
  texts.push({ kind: 'title', x: x0, y: 0, w: right - x0 - 6, h: P.header, text: page.title });
  const buttons = (r, y) => {
    const cols = Math.max(r.cols || 0, r.cells.length), inner = width - (cols - 1) * P.gap;
    let x = x0;
    for (const c of r.cells) {
      const w = c.w ? c.w * inner : inner / cols;
      add('button', x, y, w, P.row, { text: c.text, selected: !!c.selected, disabled: !!c.disabled, toggle: !!c.toggle, data: c.data });
      x += w + P.gap;
    }
  };
  let y = top;
  for (const r of sheets[at]) {
    if (r.type === 'buttons') buttons(r, y);
    else if (r.type === 'picture') pictures.push({ x: x0 + (width - r.size) / 2, y, w: r.size, h: r.size, canvas: r.canvas });
    else texts.push({ kind: r.type, x: x0, y, w: width, h: HEIGHT[r.type], text: r.text, title: r.title, sub: r.sub });
    y += rowHeight(r);
  }
  if (page.footer) buttons(page.footer, bottom - P.row);
  return { regions, texts, pictures, sheet: at, sheets: n, width };
}

// cells -> rows of `cols`
export function grid(cells, cols) {
  const out = [];
  for (let i = 0; i < cells.length; i += cols) out.push({ type: 'buttons', cols, cells: cells.slice(i, i + cols) });
  return out;
}

export function regionAt(regions, x, y) {
  return regions.find(r => !r.disabled && x >= r.x && x <= r.x + r.w && y >= r.y && y <= r.y + r.h) || null;
}
// the nearest region within `dist` of a point on the panel (a finger is less exact than a ray)
export function nearestRegion(regions, x, y, dist) {
  let best = null, bd = dist;
  for (const r of regions) {
    if (r.disabled) continue;
    const d = Math.hypot(Math.max(r.x - x, 0, x - r.x - r.w), Math.max(r.y - y, 0, y - r.y - r.h));
    if (d <= bd) { bd = d; best = r; }
  }
  return best;
}

// A finger pressing a surface. step(z, hit): z = metres in front of it (negative: behind), hit = what is under the finger.
// Returns hit on the frame the finger goes through it from the front. One press per approach: the finger must come back
// ARM in front first, so resting on the panel, sliding along it or reaching through from behind presses nothing.
export const POKE = { arm: 0.018, touch: 0.006, behind: -0.06 };
export function createPoke(o = POKE) {
  let armed = false;
  return {
    step(z, hit) {
      if (z == null || z < o.behind) { armed = false; return null; }
      if (z > o.arm) { armed = true; return null; }
      if (z > o.touch || !armed) return null;
      armed = false;
      return hit || null;
    },
    get armed() { return armed; },
  };
}

// on above `on`, off below `off`: the palm button must not flicker at the limit
export function createGate(on, off) {
  let state = false;
  return v => { state = v == null ? false : state ? v > off : v > on; return state; };
}

// Where the panel goes: beside the left hand, on the visitor's inner side, a little above it. From the direction head ->
// hand (not the gaze): looking around doesn't swing the panel. head, hand: [x, y, z] in metres; yaw: the head's, for a
// hand straight under the head. -> the panel's centre
export const BESIDE = { side: 0.26, up: 0.045 };
export function besideHand(head, hand, yaw = 0) {
  let fx = hand[0] - head[0], fz = hand[2] - head[2];
  const l = Math.hypot(fx, fz);
  if (l < 0.12) { fx = -Math.sin(yaw); fz = -Math.cos(yaw); } else { fx /= l; fz /= l; }
  return [hand[0] - fz * BESIDE.side, hand[1] + BESIDE.up, hand[2] + fx * BESIDE.side];
}
