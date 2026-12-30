// A VR session without a headset: the real viewer, entered with its own ENTER VR button, on a stand-in WebXR device with
// two tracked hands (or controllers) that this script moves. Checks hand tracking and the menu on the left hand.
//   node tests/visual/xr_session.mjs <Project | packaged site folder> [--out <dir>] [--timeout 170]
// Writes a screenshot per step (both eyes side by side). It proves the logic and the drawing, not comfort, tracking
// quality or frame rate: those need the headset (Docs/ux/TEST_SESSION_NEXT_WEEK.md).
import http from 'node:http'; import fs from 'node:fs'; import path from 'node:path'; import os from 'node:os';
import { fileURLToPath } from 'node:url';
import puppeteer from 'puppeteer-core';
import { QUEST_UA, findChrome } from './shots.mjs';
import { sceneSource } from '../../publish_files.mjs';

const argv = process.argv.slice(2), opt = (n, d) => { const i = argv.indexOf(n); return i < 0 ? d : argv.splice(i, 2)[1]; };
const out = path.resolve(opt('--out', path.join(os.tmpdir(), 'ws-xr-session'))), limit = Number(opt('--timeout', 170));
const target = argv[0];
if (!target) { console.error('usage: xr_session.mjs <Project | site folder> [--out <dir>] [--timeout <s>]'); process.exit(2); }
fs.mkdirSync(out, { recursive: true });
const viewer = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..', 'viewer');
const three = path.join(target, 'WebShip', 'three'), packaged = fs.existsSync(path.join(target, 'index.html'));
if (!packaged && !fs.existsSync(path.join(three, 'collision.glb'))) { console.error(`nothing exported in ${three}`); process.exit(2); }

function fileFor(url) {
  const rel = decodeURIComponent(url.split('?')[0]).replace(/^\/+/, '') || 'index.html';
  if (rel.split('/').includes('..')) return null;
  if (packaged) return path.join(target, rel);
  if (!rel.startsWith('scene/')) return path.join(viewer, rel);
  const [first, ...rest] = rel.slice(6).split('/');
  const src = rest.length ? path.join(three, first) : sceneSource(three, first);
  return src && path.join(src, ...rest);
}
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.json': 'application/json', '.wasm': 'application/wasm' };
const srv = http.createServer((q, r) => {
  const f = fileFor(q.url);
  fs.readFile(f || '', (e, b) => { r.writeHead(e ? 404 : 200, { 'content-type': TYPES[path.extname(f || '')] || 'application/octet-stream' }); r.end(e ? '' : b); });
});
await new Promise(r => srv.listen(0, '127.0.0.1', r));

// ---- in the page, before the viewer: navigator.xr. window.__h moves it. Positions in metres in the play space; the head at 1.6 m
function device() {
  const names = ['wrist', 'thumb-metacarpal', 'thumb-phalanx-proximal', 'thumb-phalanx-distal', 'thumb-tip'];
  for (const f of ['index', 'middle', 'ring', 'pinky']) for (const j of ['metacarpal', 'phalanx-proximal', 'phalanx-intermediate', 'phalanx-distal', 'tip']) names.push(f + '-finger-' + j);
  // pos: the index fingertip of a hand held palm down, fingers ahead; gap: thumb to index; palm: turned to the face (about the wrist)
  const H = window.__h = { left: { pos: [-0.2, 1.2, -0.45], gap: 0.06, tracked: true, palm: false }, right: { pos: [0.25, 1.2, -0.4], gap: 0.06, tracked: true, palm: false }, pitch: 0, requested: null };   // pitch: the head's, radians, negative = down
  const at = (x, y, z) => new Float32Array([1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, x, y, z, 1]);
  const facing = (x, y, z) => new Float32Array([-1, 0, 0, 0, 0, 0, -1, 0, 0, -1, 0, 0, x, y, z, 1]);
  const fx = { index: -0.02, middle: 0, ring: 0.02, pinky: 0.04 };
  const joint = (side, n) => {
    const h = H[side], m = side === 'right' ? 1 : -1, wrist = [0.02 * m, 0, 0.17];
    let o;
    if (n === 'wrist') o = wrist;
    else if (n === 'thumb-tip') o = [0, -h.gap, 0];
    else if (n.startsWith('thumb')) o = [-0.02 * m, -0.02, { 'thumb-metacarpal': 0.13, 'thumb-phalanx-proximal': 0.09, 'thumb-phalanx-distal': 0.04 }[n]];
    else { const [f, j] = n.split('-finger-'); o = [(fx[f] + 0.02) * m, 0, { metacarpal: 0.14, 'phalanx-proximal': 0.08, 'phalanx-intermediate': 0.045, 'phalanx-distal': 0.02, tip: 0 }[j]]; }
    const p = h.pos;
    if (!h.palm) return at(p[0] + o[0], p[1] + o[1], p[2] + o[2]);
    const d = o.map((v, i) => v - wrist[i]);
    return facing(p[0] + wrist[0] - d[0], p[1] + wrist[1] - d[2], p[2] + wrist[2] - d[1]);
  };
  H.source = (side, hand) => ({ handedness: side, targetRayMode: 'tracked-pointer', profiles: hand ? ['generic-hand'] : ['meta-quest-touch-plus', 'generic-trigger-squeeze-thumbstick'],
    targetRaySpace: { side }, gripSpace: hand ? null : { side }, hand: hand ? new Map(names.map(n => [n, { jointName: n, side }])) : null,
    gamepad: hand ? null : { buttons: Array.from({ length: 7 }, () => ({ pressed: false, touched: false, value: 0 })), axes: [0, 0, 0, 0], hapticActuators: [] } });
  const head = x => { const c = Math.cos(H.pitch), s = Math.sin(H.pitch); return new Float32Array([1, 0, 0, 0, 0, c, s, 0, 0, -s, c, 0, x, 1.6, 0, 1]); };
  const eye = i => head(i ? 0.032 : -0.032), P = new Float32Array([1 / 1.1, 0, 0, 0, 0, 1 / 1.1, 0, 0, 0, 0, -1.0002, -1, 0, 0, -0.020002, 0]);
  class Session extends EventTarget {
    constructor(o) { super(); this.enabledFeatures = o.optionalFeatures; this.visibilityState = 'visible'; this.renderState = {}; this.inputSources = []; }
    updateRenderState(s) { Object.assign(this.renderState, s); }
    async requestReferenceSpace() { return new EventTarget(); }
    requestAnimationFrame(cb) {
      return window.requestAnimationFrame(t => { H.frames = (H.frames || 0) + 1; cb(t, { session: this,
        getViewerPose: () => ({ transform: { matrix: head(0) }, views: [0, 1].map(i => ({ eye: i ? 'right' : 'left', i, transform: { matrix: eye(i) }, projectionMatrix: P })) }),
        getPose: s => (H[s.side].tracked ? { transform: { matrix: H[s.side].ray || joint(s.side, 'index-finger-metacarpal') } } : null),
        getJointPose: j => (H[j.side].tracked ? { radius: 0.008, transform: { matrix: joint(j.side, j.jointName) } } : null) }); });
    }
    cancelAnimationFrame(i) { cancelAnimationFrame(i); }
    async end() { this.dispatchEvent(new Event('end')); }
    change(added) { const e = new Event('inputsourceschange'); e.added = added; e.removed = this.inputSources; this.inputSources = added; this.dispatchEvent(e); }
  }
  window.XRWebGLBinding = undefined;
  window.XRWebGLLayer = class { constructor() { this.framebuffer = null; this.framebufferWidth = 1600; this.framebufferHeight = 800; } getViewport(v) { return { x: v.i * 800, y: 0, width: 800, height: 800 }; } };
  WebGL2RenderingContext.prototype.makeXRCompatible = async () => {};
  const xr = new EventTarget();
  xr.isSessionSupported = async () => true;
  xr.requestSession = async (mode, o) => {
    H.requested = { mode, ...o };
    const s = H.session = new Session(o);
    // as the Quest Browser: hands only for a page that asked for them
    if (o.optionalFeatures.includes('hand-tracking')) setTimeout(() => s.change(['left', 'right'].map(x => H.source(x, true))), 200);
    return s;
  };
  Object.defineProperty(navigator, 'xr', { value: xr, configurable: true });
}

let failed = 0;
const ok = (name, pass, detail = '') => { if (!pass) failed++; console.log(`${pass ? 'PASS' : 'FAIL'} ${name}${detail === '' ? '' : '  ' + detail}`); };
const browser = await puppeteer.launch({ executablePath: findChrome(), headless: 'new', protocolTimeout: limit * 1000,
  userDataDir: fs.mkdtempSync(path.join(os.tmpdir(), 'ws-xr-')), args: ['--use-angle=d3d11', '--ignore-gpu-blocklist', '--window-size=1600,900', '--no-sandbox'] });
const watchdog = setTimeout(async () => { console.log(`XR_SESSION FAIL: over ${limit} s`); await browser.close().catch(() => {}); process.exit(1); }, limit * 1000);
try {
  const page = await browser.newPage(), errors = [];
  await page.setViewport({ width: 1600, height: 800 }); await page.setUserAgent(QUEST_UA);
  page.on('pageerror', e => errors.push(e.message));
  await page.evaluateOnNewDocument(device);
  await page.goto(`http://127.0.0.1:${srv.address().port}/`);
  await page.waitForFunction('window.__ready === true && /ENTER/.test(document.getElementById("VRButton")?.textContent)', { timeout: limit * 1000 });
  await page.evaluate(() => document.getElementById('VRButton').click());
  const shot = n => page.screenshot({ path: path.join(out, n + '.png') });
  // moves settle in frames AND time (the panel is smoothed by the clock)
  const settle = (ms = 260) => page.evaluate(ms => new Promise(r => { const f0 = __h.frames, t0 = performance.now(); const f = () => (__h.frames - f0 >= 4 && performance.now() - t0 >= ms ? r() : setTimeout(f, 15)); f(); }), ms);
  const set = async (side, o, ms) => { await page.evaluate((s, o) => Object.assign(__h[s], o), side, o); await settle(ms); };
  const st = () => page.evaluate(() => { const { xr, rig, variants } = __app, r = xr.slots.find(s => s.handedness === 'right') || {};
    return { rig: rig.position.toArray(), aim: r.aiming, held: r.held ? r.held.obj.name : null, menu: variants.visible(), page: variants.page(), button: variants.launcher.visible, panel: variants.panel.position.toArray() }; });
  const same = (a, b, d = 0.02) => a.every((v, i) => Math.abs(v - b[i]) < d);
  // a panel button (its key contains `part`) -> its centre in the play space, `front` metres in front of the panel
  const button = (part, front = 0) => page.evaluate((part, front) => { const { variants, rig, THREE } = __app, r = variants.regions().find(r => r.key.includes(part) && !r.disabled); if (!r) return null;
    const p = new THREE.Vector3((r.x + r.w / 2 - 180) / 1000, (135 - r.y - r.h / 2) / 1000, front); variants.panel.updateWorldMatrix(true, false);
    return rig.worldToLocal(variants.panel.localToWorld(p)).toArray(); }, part, front);
  // the right index finger goes to it, through it and back. The other joints follow: the hand reaches in from the front
  const touch = async part => { for (const [f, ms] of [[0.05, 260], [-0.004, 80]]) { const p = await button(part, f); if (!p) return false; await set('right', { pos: p }, ms); }
    const b = await st(); await shot('touch_' + part.replace(/\W+/g, '')); await set('right', { pos: [0.25, 1.2, -0.25] }); return b; };

  await settle(1200);
  ok('the session asks for hand tracking', await page.evaluate(() => __h.requested.optionalFeatures.includes('hand-tracking')));
  await page.waitForFunction(() => __app.xr.slots.every(s => { let m = 0; s.hand.traverse(o => { if (o.isSkinnedMesh) m++; }); return m; }), { timeout: 20000 }).catch(() => {});
  const look = await page.evaluate(() => __app.xr.slots.map(s => { let mat = ''; s.hand.traverse(o => { if (o.isSkinnedMesh) mat = o.material.type; }); return `${s.handedness} ${mat} ${s.hand.visible}`; }));
  ok('both hands are drawn, shaded without scene lights', look.length === 2 && look.every(t => /MeshMatcapMaterial true/.test(t)), look.join(', '));
  ok('first session: a hint on the left hand', await page.evaluate(() => __app.variants.panel.visible && __app.variants.panel.children.some(c => c.visible && c.geometry.parameters.width < 0.3)));
  await shot('1_hint');

  // ---- teleport
  let a = await st(); await set('right', { gap: 0.008 }); let b = await st(); await shot('2_aim'); await set('right', { gap: 0.06 }); let c = await st();
  const moved = Math.hypot(c.rig[0] - a.rig[0], c.rig[2] - a.rig[2]);
  ok('right pinch aims, release teleports', b.aim && !c.aim && moved > 0.3, `${moved.toFixed(2)} m`);
  await set('right', { gap: 0.008 }); a = await st(); await set('right', { tracked: false }); await set('right', { tracked: true, gap: 0.06 }); b = await st();
  ok('tracking lost while aiming: no teleport', a.aim && !b.aim && same(a.rig, b.rig));

  // ---- the menu on the left hand; the visitor looks down at it
  await page.evaluate(() => { __h.pitch = -0.5; });
  await set('left', { gap: 0.008 }); await set('left', { gap: 0.06 }); a = await st();
  ok('a left pinch while gesturing opens nothing', !a.menu && !a.button);
  await set('left', { palm: true }); a = await st(); await shot('3_palm');
  ok('left palm to the face: the wrist button shows', a.button && !a.menu);
  const wrist = f => page.evaluate(f => { const { variants, rig, THREE } = __app; variants.launcher.updateWorldMatrix(true, false); return rig.worldToLocal(variants.launcher.localToWorld(new THREE.Vector3(0, 0, f))).toArray(); }, f);
  await set('right', { pos: await wrist(0.05) }); await set('right', { pos: await wrist(-0.003) }, 80); b = await st(); await set('right', { pos: [0.25, 1.2, -0.25] }, 500); c = await st(); await shot('4_menu');
  ok('touching it opens the menu, and only that', b.menu && c.menu && same(a.rig, c.rig));
  const p0 = c.panel; await set('left', { pos: [-0.25, 1.32, -0.42] }, 600); a = await st();
  ok('the panel follows the left hand', Math.abs(a.panel[1] - p0[1] - 0.12) < 0.02, `${(a.panel[1] - p0[1]).toFixed(3)} m for 0.12`);
  await set('left', { tracked: false }, 400); b = await st(); await set('left', { tracked: true });
  ok('left hand lost: the panel stays where it was', b.menu && same(a.panel, b.panel, 0.01));
  const pages = await page.evaluate(() => __app.variants.regions().filter(r => r.kind === 'tab').map(r => r.data.tab));
  let good = 0; for (const t of pages) { const s = await touch(`"tab":"${t}"`); if (s && s.page === t) good++; else console.log('  page not opened: ' + t); }
  ok('every page opens with a touch', pages.length > 0 && good === pages.length, pages.join(', '));
  a = await st();
  // ray + pinch, from a hand held low and away from the panel
  const aimAt = async part => { const t = await button(part); await page.evaluate((t) => { // the hand on the line shoulder -> button (xr.js handRayObject), 45 % of the way
      const { THREE, camera, rig } = __app, hd = rig.worldToLocal(camera.getWorldPosition(new THREE.Vector3())), sh = [hd.x + 0.18, hd.y - 0.2, hd.z], k = 0.45, kn = sh.map((v, i) => v + (t[i] - v) * k); __h.right.pos = [kn[0], kn[1], kn[2] - 0.14]; }, t); await settle(300); };
  await aimAt(`"tab":"${pages[0]}"`); await set('right', { gap: 0.008 }); b = await st(); await set('right', { gap: 0.06 }); c = await st();
  ok('ray + pinch presses a button and does not teleport', b.page === pages[0] && !b.aim && same(a.rig, c.rig));
  if (pages.includes('glass')) {
    await touch('"tab":"glass"'); const id = await page.evaluate(() => __app.variants.regions().filter(r => r.data.pg === 'glass').at(-1).data.id);
    await touch(`"id":"${id}"`); ok('a glass tint is chosen by touch', await page.evaluate(id => __app.variants.regions().find(r => r.data.id === id).selected, id), id);
  }
  b = await touch('"close"'); ok('the x closes it', b && !b.menu);
  await set('left', { gap: 0.008 }); await set('left', { gap: 0.06 }); a = await st(); await set('left', { gap: 0.008 }); await set('left', { gap: 0.06 }); b = await st();
  ok('left pinch with the palm to the face: open, then close', a.menu && !b.menu);
  await page.evaluate(() => __app.variants.toast('Message')); await settle(); await shot('5_message');

  // ---- grab
  await page.evaluate(() => { __h.pitch = 0; });
  await set('left', { palm: false });
  const n = await page.evaluate(() => __app.grab.items.length);
  if (n) {
    await page.evaluate(() => { const { THREE, grab, rig, xr } = __app, it = window.__it = grab.items[0], c = it.box.getCenter(new THREE.Vector3()); xr.teleportTo(new THREE.Vector3(c.x, rig.position.y, c.z + 0.5)); });
    await settle(1200);
    const g = await page.evaluate(() => { const { THREE, rig } = __app; rig.updateMatrixWorld(true); return rig.worldToLocal(__it.box.getCenter(new THREE.Vector3())).toArray(); });
    const y = () => page.evaluate(() => new __app.THREE.Box3().setFromObject(__it.obj).getCenter(new __app.THREE.Vector3()).y);
    await set('right', { pos: g }); await set('right', { gap: 0.008 }); a = await st(); const y0 = await y();
    await set('right', { pos: [g[0], g[1] + 0.3, g[2]] }); const y1 = await y(); await shot('6_grab');
    await set('right', { tracked: false }); b = await st(); await set('right', { tracked: true, gap: 0.06 });
    ok('a pinch picks an object up, it follows, lost tracking drops it', !!a.held && Math.abs(y1 - y0 - 0.3) < 0.03 && !b.held, `${a.held}, ${(y1 - y0).toFixed(2)} m for 0.30, hand at ${g.map(v => v.toFixed(2))}`);
  } else console.log('INFO no grabbable object in this scene');

  // ---- controllers taken up, then hands again
  await page.evaluate(() => { __h.left.pos = [-0.2, 1.2, -0.45]; __h.right.pos = [0.25, 1.2, -0.4]; __h.src = ['left', 'right'].map(s => __h.source(s, false)); __h.session.change(__h.src); });
  await page.evaluate(() => { __h.pitch = -0.5; }); await settle(1500);
  const press = async (i, b) => { await page.evaluate((i, b) => { __h.src[i].gamepad.buttons[b].pressed = true; }, i, b); await settle(120); await page.evaluate((i, b) => { __h.src[i].gamepad.buttons[b].pressed = false; }, i, b); await settle(300); };
  await press(0, 4); a = await st(); await shot('7_controllers');
  ok('controllers: X opens the menu at the left controller', a.menu && Math.abs(a.panel[0]) < 0.3 && a.panel[1] > 1);
  const last = pages.at(-1);
  { const t = await button(`"tab":"${last}"`); await page.evaluate(t => { const o = new __app.THREE.Object3D(); o.position.set(0.25, 1.1, -0.1); o.lookAt(2 * 0.25 - t[0], 2 * 1.1 - t[1], 2 * -0.1 - t[2]); o.updateMatrix(); __h.right.ray = new Float32Array(o.matrix.elements); }, t); }
  await settle(); await shot('8_ray'); await press(1, 0); b = await st();
  ok('controllers: right ray + trigger presses a button', b.page === last, b.page); await press(0, 4); ok('controllers: X closes it', !(await st()).menu);
  await page.evaluate(() => { __h.right.ray = null; __h.session.change(['left', 'right'].map(x => __h.source(x, true))); }); await settle(1500);
  ok('hands come back after the controllers', await page.evaluate(() => __app.xr.slots.every(s => { let m = 0; s.hand.traverse(o => { if (o.isSkinnedMesh) m++; }); return m && s.hand.visible; })));

  // ---- back on the desktop
  await page.evaluate(() => __h.session.end()); await new Promise(r => setTimeout(r, 500));
  await page.keyboard.press('KeyV'); await new Promise(r => setTimeout(r, 300)); await shot('9_desktop');
  ok('after VR the menu opens on the desktop', await page.evaluate(() => __app.variants.visible() && __app.variants.panel.parent === __app.scene));
  ok('no page errors', !errors.length, errors.slice(0, 3).join(' | '));
} catch (e) { failed++; console.log('FAIL exception', e.message); } finally { clearTimeout(watchdog); await browser.close().catch(() => {}); srv.close(); }
console.log(failed ? `XR_SESSION FAIL (${failed})` : 'XR_SESSION PASS', out);
process.exit(failed ? 1 : 0);
