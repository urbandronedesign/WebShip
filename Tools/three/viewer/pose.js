// Camera pose in the page URL (photo mode share link + the ?pos= ?yaw= ?pitch= start). Pure: no DOM, no three.
// pos = the visitor's FEET in glTF metres (the same point ?pos= always meant: the viewer drops it on the floor and puts
// the eye above it); yaw / pitch in degrees. yaw 0 looks along -Z, positive turns left (three's rotation.y, seen
// from above: counter-clockwise); pitch 0 is level, positive looks up.
export const PITCH_LIMIT = 89;
const NUM = /^[+-]?(\d+\.?\d*|\.\d+)(e[+-]?\d+)?$/i;
const MAX_COORD = 1e5;

const num = s => (typeof s === 'string' && NUM.test(s.trim()) ? Number(s) : NaN);
const round = (v, d) => String(Number(v.toFixed(d)));     // 1.50 -> "1.5", no trailing zeros, "-0" -> "0"

export function wrapDegrees(d) {
  const w = ((d + 180) % 360 + 360) % 360 - 180;           // [-180, 180)
  return w === -180 ? 180 : w;                              // (-180, 180]
}

// -> { pos: 'x,y,z', yaw: '..', pitch: '..' } strings for a query, or null when the pose isn't finite numbers
export function encodePose(p) {
  if (!p || !Array.isArray(p.pos) || p.pos.length !== 3 || !p.pos.every(Number.isFinite) ||
      !Number.isFinite(p.yaw) || !Number.isFinite(p.pitch)) return null;
  const pitch = Math.max(-PITCH_LIMIT, Math.min(PITCH_LIMIT, p.pitch));
  return { pos: p.pos.map(v => round(v, 2)).map(v => (v === '-0' ? '0' : v)).join(','),
           yaw: round(wrapDegrees(p.yaw), 1), pitch: round(pitch, 1) };
}

// URLSearchParams (or anything with get) -> { pos?: [x,y,z], yaw?: deg, pitch?: deg } or null when none of the three
// is usable. Each part is validated alone: a bad ?yaw= doesn't drop a good ?pos=.
export function decodePose(params) {
  const out = {};
  const pos = params && params.get('pos');
  if (typeof pos === 'string') {
    const v = pos.split(',').map(num);
    if (v.length === 3 && v.every(x => Number.isFinite(x) && Math.abs(x) <= MAX_COORD)) out.pos = v;
  }
  const yaw = num(params && params.get('yaw'));
  if (Number.isFinite(yaw)) out.yaw = wrapDegrees(yaw);
  const pitch = num(params && params.get('pitch'));
  if (Number.isFinite(pitch)) out.pitch = Math.max(-PITCH_LIMIT, Math.min(PITCH_LIMIT, pitch));
  return Object.keys(out).length ? out : null;
}

// the share link: the page URL with the pose set, every other parameter (?scene= ?glass= ...) kept; ?dir= (the old
// look direction) is dropped because the yaw / pitch replace it, and the #fragment goes
export function shareUrl(href, pose) {
  const e = encodePose(pose);
  if (!e) return null;
  const u = new URL(href);
  u.hash = '';
  u.searchParams.delete('dir');
  for (const k of ['pos', 'yaw', 'pitch']) u.searchParams.set(k, e[k]);
  return u.toString().replace(/%2C/gi, ',');               // keep the commas readable (and the QR a little shorter)
}
