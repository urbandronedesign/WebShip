// The plain web page on a phone and a tablet, without one: the real viewer in Chrome with a touch screen, no WebXR, and
// real touch events (several fingers). Checks walking, looking, tapping the floor, the menu; and a PC with a mouse as before.
//   node tests/visual/touch_session.mjs <Project | packaged site folder> [--out <dir>] [--timeout 150]
// Writes screenshots. Not covered: Safari (iPhone, iPad), a real phone's memory, frame rate and heat.
import fs from 'node:fs'; import path from 'node:path'; import os from 'node:os';
import puppeteer from 'puppeteer-core';
import { findChrome } from './shots.mjs';
import { serveExport } from './serve_export.mjs';

const argv = process.argv.slice(2), opt = (n, d) => { const i = argv.indexOf(n); return i < 0 ? d : argv.splice(i, 2)[1]; };
const out = path.resolve(opt('--out', path.join(os.tmpdir(), 'ws-touch-session'))), limit = Number(opt('--timeout', 150)) * 1000;
if (!argv[0]) { console.error('usage: touch_session.mjs <Project | site folder> [--out <dir>] [--timeout <s>]'); process.exit(2); }
fs.mkdirSync(out, { recursive: true });
const srv = await serveExport(argv[0]).catch(e => { console.error(e.message); process.exit(2); });

const ANDROID = 'Mozilla/5.0 (Linux; Android 15; Pixel 9) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Mobile Safari/537.36';
const DEVICES = [
  { name: 'phone_upright', width: 390, height: 844, touch: true }, { name: 'phone_sideways', width: 844, height: 390, touch: true },
  { name: 'tablet', width: 820, height: 1180, touch: true }, { name: 'computer', width: 1280, height: 720, touch: false }];
let failed = 0;
const browsers = new Set();
const watchdog = setTimeout(async () => { console.log(`TOUCH_SESSION FAIL: over ${limit / 1000} s`); for (const b of browsers) await b.close().catch(() => {}); process.exit(1); }, limit);

async function run(d) {
  const lines = [], ok = (name, pass, detail = '') => { if (!pass) failed++; lines.push(`${pass ? 'PASS' : 'FAIL'} ${d.name}: ${name}${detail === '' ? '' : '  ' + detail}`); };
  const browser = await puppeteer.launch({ executablePath: findChrome(), headless: 'new', protocolTimeout: limit,
    userDataDir: fs.mkdtempSync(path.join(os.tmpdir(), 'ws-touch-')), args: ['--use-angle=d3d11', '--ignore-gpu-blocklist', '--no-sandbox'] });
  browsers.add(browser);
  try {
    const page = await browser.newPage(), errors = [], cdp = await page.createCDPSession();
    page.on('pageerror', e => errors.push(e.message));
    await page.setViewport({ width: d.width, height: d.height, deviceScaleFactor: d.touch ? 2 : 1, isMobile: d.touch, hasTouch: d.touch });
    if (d.touch) await page.setUserAgent(ANDROID);
    await page.evaluateOnNewDocument(touch => {
      delete Navigator.prototype.xr;                          // a plain browser
      if (touch) delete Element.prototype.requestPointerLock;   // as on an iPhone
      // Chrome without a window refuses the capture itself: count the requests
      else { const f = Element.prototype.requestPointerLock; Element.prototype.requestPointerLock = function (...a) { window.__locks = (window.__locks || 0) + 1; return f.apply(this, a); }; }
    }, d.touch);
    await page.goto(srv.url);
    await page.waitForFunction('window.__ready === true', { timeout: limit });
    const wait = ms => new Promise(r => setTimeout(r, ms));
    await wait(1200);
    const shot = n => page.screenshot({ path: path.join(out, `${d.name}_${n}.png`) });
    const st = () => page.evaluate(() => { const { camera, walker, variants, THREE } = __app, f = walker.feet(), v = camera.getWorldDirection(new THREE.Vector3());
      return { feet: f.toArray(), yaw: Math.atan2(-v.x, -v.z), pitch: Math.asin(v.y), dir: v.toArray(), fov: camera.fov, menu: variants.visible(), page: variants.page() }; });
    const far = (a, b) => Math.hypot(a.feet[0] - b.feet[0], a.feet[2] - b.feet[2]);
    const shown = q => page.evaluate(q => { const e = document.querySelector(q), r = e && e.getBoundingClientRect(); return !!r && r.width > 0 && r.left >= 0 && r.top >= 0 && r.right <= innerWidth && r.bottom <= innerHeight; }, q);
    const a = await st();

    if (!d.touch) {
      ok('no touch controls, same field of view', !(await shown('#touch .stick')) && a.fov === 75);
      await page.keyboard.down('w'); await wait(700); await page.keyboard.up('w'); let b = await st();
      ok('W walks', far(a, b) > 0.3, `${far(a, b).toFixed(2)} m`);
      await page.mouse.click(d.width / 2, d.height / 2); await wait(300);
      ok('a click asks to capture the mouse', await page.evaluate(() => window.__locks === 1));
      await page.keyboard.press('v'); await wait(300); b = await st();
      ok('V opens the menu', b.menu); await shot('menu');
      ok('no page error', !errors.length, errors.join(' | '));
      return lines;
    }

    // ---- fingers: id -> [x, y]
    const down = new Map(), send = (type, ids) => cdp.send('Input.dispatchTouchEvent', { type, touchPoints: ids.map(id => ({ id, x: down.get(id)[0], y: down.get(id)[1] })) });
    const press = async (id, x, y) => { down.set(id, [x, y]); await send('touchStart', [...down.keys()]); };
    const slide = async (id, x, y, steps = 8) => { const [x0, y0] = down.get(id); for (let i = 1; i <= steps; i++) { down.set(id, [x0 + (x - x0) * i / steps, y0 + (y - y0) * i / steps]); await send('touchMove', [...down.keys()]); await wait(16); } };
    const lift = async id => { down.delete(id); await send('touchEnd', [...down.keys()]); };
    const tap = async (x, y) => { await press(1, x, y); await wait(40); await lift(1); await wait(350); };
    const centre = q => page.evaluate(q => { const r = document.querySelector(q).getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; }, q);
    const W = d.width, H = d.height;

    ok('controls on the screen', await shown('#touch .stick') && await shown('[data-a="menu"]') && await shown('[data-a="start"]') && await shown('#help summary'));
    await shot('1_start');
    const [sx, sy] = await centre('#touch .stick');
    await press(1, W * 0.6, H * 0.45); await slide(1, W * 0.6 - 120, H * 0.45); await lift(1); let b = await st();
    ok('dragging left looks right, and does not walk', b.yaw < a.yaw - 0.1 && far(a, b) < 0.02, `${((b.yaw - a.yaw) * 57.3).toFixed(0)} deg`);
    await press(1, W * 0.6 - 120, H * 0.45); await slide(1, W * 0.6, H * 0.45); await lift(1); b = await st();
    ok('dragging back returns', Math.abs(b.yaw - a.yaw) < 0.12);

    await tap(...await centre('[data-a="start"]')); b = await st();
    await press(1, sx, sy); await slide(1, sx, sy - 60, 4); await wait(600); let c = await st();
    const ahead = ((c.feet[0] - b.feet[0]) * b.dir[0] + (c.feet[2] - b.feet[2]) * b.dir[2]) / Math.hypot(b.dir[0], b.dir[2]);
    ok('the circle pushed up walks forward', ahead > 0.4 && ahead > 0.9 * far(b, c), `${ahead.toFixed(2)} m`);
    await press(2, W * 0.7, H * 0.4); await slide(2, W * 0.7 - 80, H * 0.4); await shot('2_walk_and_look'); let e = await st(); await lift(2);
    ok('a second finger looks while walking', e.yaw < c.yaw - 0.05 && far(c, e) > 0.1, `${far(c, e).toFixed(2)} m`);
    await lift(1); await wait(200); b = await st(); await wait(400); c = await st();
    ok('letting go stops', far(b, c) < 0.02);
    await tap(...await centre('[data-a="start"]')); c = await st();
    ok('Start point goes back', far(a, c) < 0.05 && Math.abs(a.yaw - c.yaw) < 0.02);

    // a point of the screen with floor to stand on, away from the controls and the objects that can be picked up
    const findFloor = () => page.evaluate(async () => { const { THREE, camera, collider, grab } = __app, { teleportTarget } = await import('./physics.js');
      for (let y = 0.9; y > 0.5; y -= 0.05) for (const x of [0.5, 0.6, 0.4, 0.7]) {
        const r = new THREE.Raycaster(); r.setFromCamera(new THREE.Vector2(x * 2 - 1, 1 - y * 2), camera);
        if (document.elementFromPoint(x * innerWidth, y * innerHeight)?.tagName !== 'CANVAS' || (grab && grab.byRay(r, 3))) continue;
        const t = teleportTarget(r, collider).point; if (t && Math.hypot(t.x - camera.position.x, t.z - camera.position.z) > 0.8) return { at: [x * innerWidth, y * innerHeight], p: t.toArray() }; }
      return null; });
    let floor = await findFloor();
    if (!floor) { await press(1, W * 0.6, H * 0.6); await slide(1, W * 0.6, H * 0.25); await lift(1); floor = await findFloor(); }   // look down first
    if (floor) { await tap(...floor.at); b = await st(); ok('a tap on the floor goes there', Math.hypot(b.feet[0] - floor.p[0], b.feet[2] - floor.p[2]) < 0.25, `${far(c, b).toFixed(2)} m`); }
    else ok('a tap on the floor goes there', false, 'no floor in view');

    // ---- an object that can be picked up, when the scene has one: the visitor is put in front of the first one with room for it
    const thing = await page.evaluate(async () => { const { THREE, grab, walker, camera, collider } = __app, { standProblem } = await import('./physics.js');
      const ray = new THREE.Raycaster(), c = new THREE.Vector3(), eye = new THREE.Vector3(); ray.firstHitOnly = true;
      for (const it of grab ? grab.items : []) for (const dist of [0.8, 1.2, 1.6]) for (let i = 0; i < 12; i++) {
        it.box.getCenter(c); const x = c.x + dist * Math.cos(i * Math.PI / 6), z = c.z + dist * Math.sin(i * Math.PI / 6);
        ray.set(new THREE.Vector3(x, c.y + 0.3, z), new THREE.Vector3(0, -1, 0)); const f = ray.intersectObject(collider, false)[0];
        if (!f || c.y - f.point.y > 1.6 || standProblem(f.point, collider)) continue;
        eye.copy(f.point); eye.y += 1.67; ray.set(eye, c.clone().sub(eye).normalize());
        const wall = ray.intersectObject(collider, false)[0], hit = grab.byRay(ray, 3), p = new THREE.Vector3();
        if (hit !== it || !ray.ray.intersectBox(it.box, p) || (wall && wall.distance < p.distanceTo(eye))) continue;
        walker.placeOnFloor(f.point); await new Promise(r => setTimeout(r, 400));   // the visitor settles, then looks at it
        camera.lookAt(c); ray.setFromCamera(new THREE.Vector2(0, 0), camera); if (grab.byRay(ray, 3) !== it) continue;
        return it.obj.name; }
      return null; });
    if (thing) {
      await wait(200); const held = () => page.evaluate(() => __app.grab.items.filter(i => i.held).map(i => i.obj.name).join());
      await tap(W / 2, H / 2); const h1 = await held(); await shot('6_holding'); const btn = await shown('[data-a="putDown"]');
      if (btn) await tap(...await centre('[data-a="putDown"]'));
      ok('a tap picks an object up, Put down lets it go', h1 === thing && btn && !(await held()) && !(await shown('[data-a="putDown"]')), thing);
    }

    // ---- the menu
    await tap(...await centre('[data-a="menu"]')); b = await st(); await shot('3_menu');
    const at = part => page.evaluate(part => { const { variants, camera, THREE } = __app, r = part ? variants.regions().find(r => r.key.includes(part)) : { x: 0, y: 0, w: 0, h: 0 }; if (!r) return null;
      const p = variants.panel.localToWorld(new THREE.Vector3((r.x + r.w / 2 - 180) / 1000, (135 - r.y - r.h / 2) / 1000, 0)).project(camera); return [(p.x + 1) / 2 * innerWidth, (1 - p.y) / 2 * innerHeight]; }, part);
    const corner = await at('');
    ok('Menu opens it, whole on the screen', b.menu && corner[0] >= 0 && corner[1] >= 0 && !(await shown('#touch .stick')), `${Math.round(W - 2 * corner[0])} x ${Math.round(H - 2 * corner[1])} px of ${W} x ${H}`);
    const tabs = await page.evaluate(() => __app.variants.regions().filter(r => r.kind === 'tab').map(r => r.data.tab)); let good = 0;
    for (const t of tabs) { await tap(...await at(`"tab":"${t}"`)); if ((await st()).page === t) good++; }
    ok('every page opens with a tap', good === tabs.length, tabs.join(', '));
    await tap(...await at('"close"')); b = await st(); ok('its cross closes it', !b.menu && await shown('#touch .stick'));
    await tap(...await centre('[data-a="menu"]')); await tap(W / 2, 4); b = await st(); ok('a tap beside it closes it', !b.menu);

    // ---- the screen turned
    await page.setViewport({ width: H, height: W, deviceScaleFactor: 2, isMobile: true, hasTouch: true }); await wait(500);
    ok('turning the screen keeps the controls on it', await shown('#touch .stick') && await shown('[data-a="menu"]') && await page.evaluate(() => __app.renderer.domElement.clientWidth === innerWidth && document.documentElement.scrollWidth <= innerWidth)); await shot('4_turned');
    await page.evaluate(() => { document.getElementById('help').open = true; }); await wait(200); await shot('5_help');
    lines.push(`     ${d.name}: ${thing ? 'picked up ' + thing : 'nothing to pick up in this scene, not checked'}`);
    ok('no page error', !errors.length, errors.join(' | '));
  } catch (e) { ok('the run', false, e.stack); } finally { browsers.delete(browser); await browser.close().catch(() => {}); }
  return lines;
}
const all = await Promise.all(DEVICES.map(run));
clearTimeout(watchdog); srv.close();
for (const l of all.flat()) console.log(l);
console.log(`TOUCH_SESSION ${failed ? `FAIL: ${failed}` : 'PASS'}  screenshots: ${out}`);
process.exit(failed ? 1 : 0);
