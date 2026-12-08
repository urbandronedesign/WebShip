// UX audit phase A: screenshots of every viewer state + VR menu geometry. node ux_shots.mjs <url> <outdir>
import puppeteer from 'puppeteer-core';
import fs from 'node:fs';
const [url, outDir] = process.argv.slice(2);
fs.mkdirSync(outDir, { recursive: true });
const sleep = ms => new Promise(r => setTimeout(r, ms));
const browser = await puppeteer.launch({
  executablePath: 'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: 'new',
  args: ['--use-angle=d3d11', '--enable-gpu', '--ignore-gpu-blocklist', '--window-size=1280,720'],
});
const out = {};
const page = await browser.newPage();
await page.setViewport({ width: 1280, height: 720 });
const errors = [];
page.on('pageerror', e => errors.push(e.message));
const t0 = Date.now();
await page.goto(url, { waitUntil: 'load', timeout: 120000 });
await sleep(1500);
await page.screenshot({ path: outDir + '/v01_loading.png' });
out.loadingText = await page.$eval('#hud', e => e.textContent);
await page.waitForFunction('window.__ready === true', { timeout: 240000 });
out.readySeconds = (Date.now() - t0) / 1000;
await sleep(2500);
await page.screenshot({ path: outDir + '/v02_start.png' });

// styles of the overlay text (contrast check later)
out.css = await page.evaluate(() => ['hud', 'help'].map(id => {
  const s = getComputedStyle(document.getElementById(id));
  return { id, color: s.color, background: s.backgroundColor, fontSize: s.fontSize };
}).concat([(() => { const b = document.getElementById('VRButton'); if (!b) return { id: 'VRButton', missing: true };
  const s = getComputedStyle(b); return { id: 'VRButton', text: b.textContent, color: s.color, background: s.backgroundColor, fontSize: s.fontSize }; })()]));

// F on nothing / F on an object
await page.keyboard.press('KeyF'); await sleep(400);
await page.screenshot({ path: outDir + '/v03_f_nothing.png' });
await page.evaluate(() => {           // look at a grabbable from 1 m
  const { THREE, grab, camera, walker } = window.__app;
  const it = grab.items.find(i => /Vase|Cup|Book/.test(i.obj.name)) || grab.items[0];
  const c = it.box.getCenter(new THREE.Vector3());
  walker.placeOnFloor(new THREE.Vector3(c.x + 1.0, c.y, c.z));
  walker.eye(camera.position); camera.lookAt(c);
  window.__target = it.obj.name;
});
await sleep(600);
await page.keyboard.press('KeyF'); await sleep(400);
await page.screenshot({ path: outDir + '/v04_holding.png' });
out.holding = await page.evaluate(() => ({ target: window.__target, held: window.__app.grab.items.filter(i => i.held).map(i => i.obj.name) }));
await page.keyboard.press('KeyF'); await sleep(1500);
await page.keyboard.press('KeyT'); await sleep(300);

// teleport refused (look at the ceiling + E)
await page.evaluate(() => { const { camera } = window.__app; camera.lookAt(camera.position.x, camera.position.y + 5, camera.position.z + 0.01); });
await page.keyboard.press('KeyE'); await sleep(300);
await page.screenshot({ path: outDir + '/v05_teleport_refused.png' });

// variant menu (desktop V)
await page.keyboard.press('KeyR'); await sleep(600);
await page.keyboard.press('KeyV'); await sleep(800);
await page.screenshot({ path: outDir + '/v06_menu.png' });

// VR menu geometry, as placed in VR: 0.6 m in front of the head
out.menu = await page.evaluate(() => {
  const { THREE, variants, camera } = window.__app;
  variants.toggle(camera, true);
  const p = variants.panel;
  const head = camera.getWorldPosition(new THREE.Vector3());
  const box = new THREE.Box3().setFromObject(p);
  const btns = p.children.filter(c => c.userData && c.userData.w);
  const sizes = btns.map(b => { const bb = new THREE.Box3().setFromObject(b); const s = bb.getSize(new THREE.Vector3()); return { w: Math.hypot(s.x, s.z), h: s.y, c: bb.getCenter(new THREE.Vector3()) }; });
  let minGapH = 1, minGapV = 1;
  for (const a of sizes) for (const b of sizes) if (a !== b) {
    const dy = Math.abs(a.c.y - b.c.y), dxz = Math.hypot(a.c.x - b.c.x, a.c.z - b.c.z);
    if (dy < 0.005) minGapH = Math.min(minGapH, dxz - (a.w + b.w) / 2);
    else if (dxz < 0.005) minGapV = Math.min(minGapV, dy - (a.h + b.h) / 2);
  }
  const center = box.getCenter(new THREE.Vector3());
  return {
    buttons: btns.length,
    distance_m: +Math.hypot(center.x - head.x, center.z - head.z).toFixed(3),
    panel_w_m: +Math.hypot(box.max.x - box.min.x, box.max.z - box.min.z).toFixed(3),
    panel_h_m: +(box.max.y - box.min.y).toFixed(3),
    top_below_eye_m: +(head.y - box.max.y).toFixed(3), bottom_below_eye_m: +(head.y - box.min.y).toFixed(3),
    button_min_w_mm: Math.round(1000 * Math.min(...sizes.map(s => s.w))), button_h_mm: Math.round(1000 * sizes[0].h),
    gap_h_mm: Math.round(1000 * minGapH), gap_v_mm: Math.round(1000 * minGapV),
    button_h_deg: +(2 * Math.atan(sizes[0].h / 2 / 0.6) * 180 / Math.PI).toFixed(2),
  };
});
// VR-like view of the menu: head camera, 97° fov like a Quest 3 eye
await page.evaluate(() => { const { camera } = window.__app; camera.userData.fov0 = camera.fov; camera.fov = 97; camera.updateProjectionMatrix(); });
await page.setViewport({ width: 1000, height: 1000 }); await sleep(800);
await page.screenshot({ path: outDir + '/v07_vr_menu_eye.png' });
await page.evaluate(() => { const { camera, variants } = window.__app; camera.fov = camera.userData.fov0; camera.updateProjectionMatrix(); variants.toggle(camera, false); });

// small screen (phone) and keyboard-only check
await page.setViewport({ width: 390, height: 844, isMobile: true, hasTouch: true }); await sleep(1200);
await page.screenshot({ path: outDir + '/v08_phone.png' });
out.focusable = await page.evaluate(() => [...document.querySelectorAll('button, a, [tabindex], input, select')].map(e => e.id || e.tagName + ':' + e.textContent.trim()));
out.errors = errors;
fs.writeFileSync(outDir + '/viewer_measures.json', JSON.stringify(out, null, 2));
console.log(JSON.stringify(out, null, 1));
await browser.close();
