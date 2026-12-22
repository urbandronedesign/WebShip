// The VR menu hint: the first time a VR session starts on this device, a label under the view says how to open the menu
// (X on the left controller or a left-hand pinch), for 9 s, once (localStorage). It lived in rooms.js until the Rooms
// list was removed (2026-12-22); the menu (variants.js) and the hint stay.
import * as THREE from 'three';

const HINT_KEY = 'webship.menuHint', HINT_MS = 9000;

// ctx: { renderer, camera, menu (variants.js) | null }
export function menuHint(ctx) {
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
    g.fillText('Menu: tour, options', 512, 66, 980);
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
