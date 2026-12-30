// The VR menu hint: until the visitor has opened the menu once on this device (localStorage), each VR session starts with
// a message on the left hand saying how. It goes when the menu opens, or after 20 s.
const HINT_KEY = 'webship.menuHint', HINT_MS = 20000;

export const hintText = ({ isHand }) => (isHand ? 'Menu: turn your left palm toward you\nthen touch the blue button' : 'Menu\nPress X on the left controller');

// ctx: { renderer, menu (variants.js) | null }
export function menuHint({ renderer, menu }) {
  if (!menu || !renderer.xr) return;
  let known = false, showing = false;
  try { known = localStorage.getItem(HINT_KEY) === '1'; } catch { /* private mode: show it every session */ }
  const start = () => { if (!known) { showing = true; menu.toast(hintText, HINT_MS); } };
  renderer.xr.addEventListener('sessionstart', start);
  if (renderer.xr.isPresenting) start();               // the session began while the scene was loading
  menu.onToggle(open => {
    if (!open || !renderer.xr.isPresenting) return;
    if (showing) { showing = false; menu.toast(null); }
    known = true;
    try { localStorage.setItem(HINT_KEY, '1'); } catch { /* ignore */ }
  });
}
