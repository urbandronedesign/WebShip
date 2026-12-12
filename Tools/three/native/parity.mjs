// Parity check: the native app's folder (native/build.mjs -> <Project>/WebShip/three/native/dist) against the web page
// as the Quest Browser gets it, rendered by the same desktop Chrome, view by view.
//
//   node native/parity.mjs <Project> [--out <dir>] [--threshold 0.98] [--stops N] [--port 8973] [--keep]
//                          [--web-ua quest|desktop|<string>]   (desktop: a negative control, the check must FAIL)
//
//   (a) web:    the viewer as published (/ = viewer/, /scene/ = the export by publish_files.json, site.json as make_site
//               writes it, three from the CDN through the import map) with the Quest 3 Browser's user agent
//   (b) native: dist/ as packed into the APK (bundled three, WS_NATIVE, basis/ and profiles/ from the folder) with
//               webxr-to-native's user agent; navigator.xr.offerSession never answers (the host grants it on the headset;
//               here no session starts, so both sides draw the desktop view)
// For each view (the start, then each tour.json stop, 1280x720, ?debug=0&wind=0&fx=0 as tests/visual/shots.mjs) it
// compares the pictures (SSIM + PSNR, tests/visual/ssim.mjs), the draw calls / triangles, the exposure, and the
// viewer's DECISIONS: every "[webship] ..." console line that says what it chose (tier, foliage budget, SSR, light
// layers, probes...), timings and byte counts blanked. Writes web_*.png, native_*.png, diff_*.png, parity.json and
// parity.md into --out (default <Project>/WebShip/three/native/parity/<date>); exit 1 when a view is under the threshold,
// a decision differs or a side logged an error.
// What this cannot see: the Quest's GLES driver, the XR session (layers, multiview, foveation, frame rate, input):
// a desktop Chrome draws both. It checks that the CODE and the FILES are the same; the headset checks the rest.
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import sharp from 'sharp';
import { loadPublishFiles, sceneSource, siteInfo, optionalRegex } from '../publish_files.mjs';
import { findChrome, QUEST_UA } from '../tests/visual/shots.mjs';
import { toGrey, ssim, psnr, diffPixels } from '../tests/visual/ssim.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const VIEWER = path.join(HERE, '..', 'viewer');
const W = 1280, H = 720;
// webxr-to-native's navigator.userAgent (host/js/natives.cpp; tests/native.test.mjs HOST_UA)
export const HOST_UA = 'Mozilla/5.0 (X11; Linux x86_64; Quest 3) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 VR Safari/537.36 OculusBrowser/40.0 webxr-host/0.1';
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.mjs': 'text/javascript', '.json': 'application/json',
  '.wasm': 'application/wasm', '.glb': 'model/gltf-binary', '.gltf': 'model/gltf+json', '.bin': 'application/octet-stream',
  '.ktx2': 'image/ktx2', '.hdr': 'application/octet-stream', '.png': 'image/png', '.jpg': 'image/jpeg', '.webp': 'image/webp' };

// A decision line, comparable between the two sides: the numbers that are timings, sizes or counters of work done
// blanked, the choices kept. null: not a decision (progress, timings only).
export function decisionLine(text) {
  const t = String(text);
  if (!/^\[webship\]/.test(t)) return null;
  if (/\bperf\b|loaded in|frame rate|XR session refused/.test(t)) return null;
  return t.replace(/\d+(\.\d+)?\s*(ms|s|MB|KB|kB|bytes)\b/g, '#$2').replace(/\(\d+(\.\d+)? ?ms[^)]*\)/g, '(#ms)')
    .replace(/"ms\w*":\s*-?[\d.e+-]+/g, m => m.replace(/:.*/, ':#')).trim();   // JSON timings ("msRays": 127.1)
}

export function parseArgs(argv) {
  const o = { project: null, out: null, threshold: 0.98, stops: Infinity, port: 8973, keep: false, webUa: QUEST_UA };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--out') o.out = argv[++i];
    else if (a === '--threshold') o.threshold = Number(argv[++i]);
    else if (a === '--stops') o.stops = Number(argv[++i]);
    else if (a === '--port') o.port = Number(argv[++i]);
    else if (a === '--keep') o.keep = true;
    else if (a === '--web-ua') { const u = argv[++i]; o.webUa = u === 'quest' ? QUEST_UA : u === 'desktop' ? null : u; }
    else if (!a.startsWith('--') && !o.project) o.project = a;
    else throw new Error(`unknown argument ${a}`);
  }
  return o;
}

// one static server; route(urlPath) -> file path or null (404). HEAD answered like GET without the body.
function serve(port, route) {
  const srv = http.createServer((req, res) => {
    const p = decodeURIComponent(req.url.split('?')[0]);
    let f = null;
    try { f = route(p); } catch { f = null; }
    if (!f || !fs.existsSync(f) || !fs.statSync(f).isFile()) { res.writeHead(404); res.end(); return; }
    res.writeHead(200, { 'Content-Type': TYPES[path.extname(f).toLowerCase()] || 'application/octet-stream',
      'Content-Length': fs.statSync(f).size, 'Cache-Control': 'no-store' });
    if (req.method === 'HEAD') { res.end(); return; }
    fs.createReadStream(f).pipe(res);
  });
  return new Promise((resolve, reject) => { srv.on('error', reject); srv.listen(port, '127.0.0.1', () => resolve(srv)); });
}
const safe = (root, rel) => {
  const parts = rel.split('/').filter(Boolean);
  if (parts.some(x => x === '..' || x === '.' || x.includes(':'))) return null;
  return path.join(root, ...parts);
};

const slug = (i, name) => `${String(i).padStart(2, '0')}_${String(name).replace(/[^\w.-]+/g, '_').slice(0, 40)}`;
const stamp = () => { const d = new Date(), p = n => String(n).padStart(2, '0'); return `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}-${p(d.getHours())}${p(d.getMinutes())}`; };
const vec = v => v.map(c => +Number(c).toFixed(4)).join(',');
const sleep = ms => new Promise(r => setTimeout(r, ms));

async function loadImg(file) {
  const { data, info } = await sharp(file).removeAlpha().raw().toBuffer({ resolveWithObject: true });
  return { rgb: data, width: info.width, height: info.height, channels: info.channels,
           grey: { width: info.width, height: info.height, data: toGrey(data, info.width, info.height, info.channels) } };
}

export async function main(argv) {
  const o = parseArgs(argv);
  if (!o.project) throw new Error('usage: parity.mjs <Project> [--out <dir>] [--threshold 0.98] [--stops N] [--port 8973]');
  const project = path.resolve(o.project), three = path.join(project, 'WebShip', 'three');
  const dist = path.join(three, 'native', 'dist');
  if (!fs.existsSync(path.join(dist, 'main.js'))) throw new Error(`no native app folder in ${dist}: run native/build.mjs --project ${project} first`);
  const chrome = findChrome();
  if (!chrome) throw new Error('no Chrome found (set CHROME_PATH)');
  let puppeteer;
  try { puppeteer = (await import('puppeteer-core')).default; } catch { puppeteer = (await import('node:module')).createRequire(import.meta.url)('puppeteer-core'); }
  const out = path.resolve(o.out || path.join(three, 'native', 'parity', stamp()));
  fs.mkdirSync(out, { recursive: true });
  const pf = loadPublishFiles(), OPTIONAL = optionalRegex(pf);
  const sceneDirs = pf.scene.dirs.map(d => d.name);

  // (a) the published layout, from the export (not from dist/: the file lists are part of what is compared)
  const site = JSON.stringify(siteInfo(project, !!sceneSource(three, 'thumb.jpg', pf)), null, 2) + '\n';
  const siteFile = path.join(out, '.site.json'); fs.writeFileSync(siteFile, site);
  const webRoute = p => {
    if (p === '/') return path.join(VIEWER, 'index.html');
    if (p === '/site.json') return siteFile;
    const m = /^\/scene\/(.+)$/.exec(p);
    if (m) {
      const rel = m[1];
      if (!rel.includes('/')) return pf.scene.files.some(f => f.name === rel) ? sceneSource(three, rel, pf) : null;
      return sceneDirs.includes(rel.split('/')[0]) ? safe(three, rel) : null;
    }
    return /^\/[\w.-]+$/.test(p) ? path.join(VIEWER, p.slice(1)) : null;   // the viewer's own files, flat
  };
  // (b) dist/ as the APK holds it
  const nativeRoute = p => safe(dist, p === '/' ? 'index.html' : p);
  const servers = [await serve(o.port, webRoute), await serve(o.port + 1, nativeRoute)];
  const sides = [
    { id: 'web', base: `http://127.0.0.1:${o.port}/`, ua: o.webUa },
    { id: 'native', base: `http://127.0.0.1:${o.port + 1}/`, ua: HOST_UA, native: true },
  ];

  let stops = [];
  const tj = path.join(three, 'tour.json');
  if (fs.existsSync(tj)) {
    const { parseStops } = await import(new URL('../viewer/tour.js', import.meta.url).href);
    try { stops = parseStops(JSON.parse(fs.readFileSync(tj, 'utf8'))); } catch (e) { console.warn(`tour.json unreadable (${e.message})`); }
  }
  const views = [{ name: 'start', query: '' }, ...stops.slice(0, o.stops).map(s => ({ name: s.name, query: `&pos=${vec(s.position)}&dir=${vec(s.direction)}` }))];

  let browser;
  const results = [];
  try {
    browser = await puppeteer.launch({ executablePath: chrome, headless: 'new', userDataDir: fs.mkdtempSync(path.join(os.tmpdir(), 'ws-parity-')),
      args: ['--use-angle=d3d11', '--ignore-gpu-blocklist', '--enable-gpu-rasterization', `--window-size=${W},${H}`, '--no-sandbox'] });
    const shoot = async (side, v, i, exposure) => {
      const page = await browser.newPage(), errors = [], decisions = [], missing = [];
      await page.setViewport({ width: W, height: H, deviceScaleFactor: 1 });
      if (side.ua) await page.setUserAgent(side.ua);
      if (side.native) {
        // the host grants offerSession on the headset (host.json xr.autoEnter); a desktop has no session to give
        await page.evaluateOnNewDocument(() => {
          const xr = navigator.xr || {};
          xr.offerSession = () => new Promise(() => {});
          if (!navigator.xr) Object.defineProperty(navigator, 'xr', { value: xr });
        });
      }
      page.on('console', m => {
        const t = m.text();
        if (m.type() === 'error' && !/status of 404/.test(t)) errors.push(t);
        const d = decisionLine(t); if (d) decisions.push(d);
      });
      page.on('response', r => {
        const u = new URL(r.url());
        if (r.status() >= 400 && !/favicon\.ico$/.test(u.pathname) && !OPTIONAL.test(u.pathname)) errors.push(`HTTP ${r.status()} ${u.pathname}`);
        if (r.status() === 404) missing.push(u.pathname);
      });
      page.on('pageerror', e => errors.push('PAGEERROR ' + e.message));
      page.on('requestfailed', r => { if (!/jsdelivr/.test(r.url()) || side.native) errors.push('REQFAIL ' + r.url()); });
      let url = `${side.base}?debug=0&wind=0&fx=0${v.query}`;
      if (exposure != null) url += `&exposure=${exposure}`;
      const t0 = Date.now();
      await page.goto(url, { waitUntil: 'load', timeout: 120000 });
      try {
        await page.waitForFunction(() => window.__app && window.__app.scene && window.__app.scene.children.length > 2, { timeout: 240000 });
        await sleep(10000);                              // probes, exposure, impostors, as shots.mjs
      } catch (e) { errors.push('TIMEOUT waiting for the scene: ' + e.message); }
      const info = await page.evaluate(() => {
        const r = window.__app && window.__app.renderer;
        return { calls: r ? r.info.render.calls : null, tris: r ? r.info.render.triangles : null, exposure: r ? r.toneMappingExposure : null };
      }).catch(() => ({}));
      await page.addStyleTag({ content: 'body > button { visibility: hidden !important }' });   // the web page's VR button
      const file = `${side.id}_${slug(i, v.name)}.png`;
      await page.screenshot({ path: path.join(out, file) });
      await page.close();
      return { file, seconds: +((Date.now() - t0) / 1000).toFixed(1), ...info, errors, decisions, missing: [...new Set(missing)].sort() };
    };

    let exposure = null;
    for (let i = 0; i < views.length; i++) {
      const v = views[i];
      const web = await shoot(sides[0], v, i, exposure);
      const nat = await shoot(sides[1], v, i, exposure);
      if (exposure == null && web.exposure != null) exposure = +web.exposure.toFixed(4);   // as shots.mjs: measured once, then pinned
      const A = await loadImg(path.join(out, web.file)), B = await loadImg(path.join(out, nat.file));
      const s = ssim(A.grey, B.grey), p = psnr(A.grey, B.grey);
      const diff = path.join(out, `diff_${slug(i, v.name)}.png`);
      await sharp(Buffer.from(diffPixels(A.rgb, B.rgb, A.channels)), { raw: { width: A.width, height: A.height, channels: A.channels } }).png().toFile(diff);
      const onlyWeb = web.decisions.filter(d => !nat.decisions.includes(d)), onlyNative = nat.decisions.filter(d => !web.decisions.includes(d));
      const missDiff = web.missing.join() !== nat.missing.join();
      const pass = s >= o.threshold && !onlyWeb.length && !onlyNative.length && !web.errors.length && !nat.errors.length && !missDiff;
      const r = { view: slug(i, v.name), ssim: +s.toFixed(4), psnr: Number.isFinite(p) ? +p.toFixed(1) : null, pass,
        web: { calls: web.calls, tris: web.tris, exposure: web.exposure, seconds: web.seconds, errors: web.errors, missing: web.missing },
        native: { calls: nat.calls, tris: nat.tris, exposure: nat.exposure, seconds: nat.seconds, errors: nat.errors, missing: nat.missing },
        decisions: web.decisions.length, onlyWeb, onlyNative, decisionLog: web.decisions };
      results.push(r);
      console.log(`${r.view}: SSIM ${r.ssim} PSNR ${r.psnr} dB, calls ${web.calls}/${nat.calls}, tris ${web.tris}/${nat.tris}, ` +
        `exposure ${web.exposure?.toFixed(3)}/${nat.exposure?.toFixed(3)}, ${r.decisions} decisions` +
        `${onlyWeb.length + onlyNative.length ? `, ${onlyWeb.length + onlyNative.length} differ` : ' identical'}` +
        `${web.errors.length + nat.errors.length ? `, errors ${web.errors.length}/${nat.errors.length}` : ''} -> ${pass ? 'PASS' : 'FAIL'}`);
      for (const d of onlyWeb) console.log(`   web only:    ${d}`);
      for (const d of onlyNative) console.log(`   native only: ${d}`);
      for (const e of [...web.errors.map(x => 'web: ' + x), ...nat.errors.map(x => 'native: ' + x)].slice(0, 10)) console.log(`   ${e}`);
    }
  } finally {
    if (browser) await browser.close().catch(() => {});
    for (const s of servers) s.close();
  }
  const L = ['# Native parity', '', `Project: \`${path.basename(project)}\` · threshold SSIM >= ${o.threshold} · ${new Date().toISOString()}`, '',
    '| View | SSIM | PSNR dB | Draw calls web / native | Triangles web / native | Exposure web / native | Decisions | Result |', '|---|---|---|---|---|---|---|---|'];
  for (const r of results) L.push(`| ${r.view} | ${r.ssim} | ${r.psnr} | ${r.web.calls} / ${r.native.calls} | ${r.web.tris} / ${r.native.tris} | ` +
    `${r.web.exposure?.toFixed(3)} / ${r.native.exposure?.toFixed(3)} | ${r.decisions}${r.onlyWeb.length + r.onlyNative.length ? `, ${r.onlyWeb.length + r.onlyNative.length} differ` : ', same'} | ${r.pass ? 'PASS' : 'FAIL'} |`);
  const bad = results.filter(r => !r.pass).length;
  L.push('', `**${bad ? 'FAIL' : 'PASS'}**: ${results.length - bad} of ${results.length} view(s).`);
  fs.writeFileSync(path.join(out, 'parity.md'), L.join('\n') + '\n');
  fs.writeFileSync(path.join(out, 'parity.json'), JSON.stringify(results, null, 1));
  if (!o.keep) fs.rmSync(path.join(out, '.site.json'), { force: true });
  console.log(`WEBSHIP_PARITY ${bad ? 'FAIL' : 'PASS'} ${results.length} view(s) in ${out}`);
  return bad ? 1 : 0;
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main(process.argv.slice(2)).then(c => process.exit(c), e => { console.error('WEBSHIP_PARITY FAIL ' + e.message); process.exit(2); });
}
