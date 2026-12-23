// Visual regression gate, step 1: screenshots of an exported map in headless Chrome.
//   node tests/visual/shots.mjs <Project> [--out <dir>] [--port 8962] [--stops N] [--params "post=ssr&fill=0"] [--ua quest|<string>]
//        [--ready-min 15]  (each view waits for the viewer's window.__ready up to that long; env WEBSHIP_SHOTS_READY_MIN)
// Serves the export with serve.py (the engine Python, started and killed here), loads the viewer once per view
// (the start view, then each stop of <Project>/WebShip/three/tour.json), 1280x720, and writes <view>.png + shots.json
// (seconds, draw calls, triangles, exposure, console errors per view). The first view lets the viewer measure its
// auto exposure; every later view gets it as ?exposure= so the shots are comparable. Compare two runs with compare.mjs.
// Needs puppeteer-core + Chrome (CHROME_PATH, else the usual Windows / Linux / macOS locations).
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import http from 'node:http';
import { fileURLToPath } from 'node:url';
import { optionalRegex } from '../../publish_files.mjs';
import { toGrey, blackShare, blackWarning } from './ssim.mjs';

const here = path.dirname(fileURLToPath(import.meta.url));
const SERVE = path.resolve(here, '..', '..', 'serve.py');
const W = 1280, H = 720;
const OPTIONAL = optionalRegex();
// --ua quest: the Quest 3 Browser's user agent, so the viewer takes its headset paths (wind cap, probe size, light layers,
// clear glass, the Quest foliage budget...): a desktop PROXY of the Quest path, rendered by this machine's GPU
export const QUEST_UA = 'Mozilla/5.0 (X11; Linux x86_64; Quest 3) AppleWebKit/537.36 (KHTML, like Gecko) OculusBrowser/37.0.0.0 SamsungBrowser/4.0 Chrome/132.0.0.0 VR Safari/537.36';

export function parseArgs(argv) {
  const o = { project: null, out: null, port: 8962, stops: Infinity, params: '', ua: null,
              readyMin: Number(process.env.WEBSHIP_SHOTS_READY_MIN) || 15 };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--out') o.out = argv[++i];
    else if (a === '--ready-min') o.readyMin = Number(argv[++i]);
    else if (a === '--port') o.port = Number(argv[++i]);
    else if (a === '--stops') o.stops = Number(argv[++i]);
    else if (a === '--params') o.params = argv[++i].replace(/^[?&]/, '');
    else if (a === '--ua') { const u = argv[++i]; o.ua = u === 'quest' ? QUEST_UA : u; }
    else if (!a.startsWith('--') && !o.project) o.project = a;
    else throw new Error(`unknown argument ${a}`);
  }
  return o;
}

export function findChrome() {
  const c = [process.env.CHROME_PATH, 'C:/Program Files/Google/Chrome/Application/chrome.exe',
    'C:/Program Files (x86)/Google/Chrome/Application/chrome.exe', '/usr/bin/google-chrome', '/usr/bin/chromium',
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'];
  return c.find(p => p && fs.existsSync(p)) || null;
}

// The engine's Python: Python3/Win64 up to 5.9 CL 60351404, Python3/<version>/Win64 since the 5.9 hotfix
// (CL 61469031, Python 3.13), as Get-EnginePython in Tools/install/machine.ps1 finds it. null when neither exists.
export function enginePython(engineDir = 'C:/Program Files/Epic Games/UE_5.9/Engine') {
  const base = path.join(engineDir, 'Binaries', 'ThirdParty', 'Python3');
  const flat = path.join(base, 'Win64', 'python.exe');
  if (fs.existsSync(flat)) return flat;
  let dirs = [];
  try { dirs = fs.readdirSync(base).filter(n => /^\d+(\.\d+)+$/.test(n)); } catch { return null; }
  const num = n => n.split('.').map(Number);
  dirs.sort((a, b) => { const x = num(a), y = num(b); for (let i = 0; i < Math.max(x.length, y.length); i++) { const d = (y[i] || 0) - (x[i] || 0); if (d) return d; } return 0; });
  for (const d of dirs) { const p = path.join(base, d, 'Win64', 'python.exe'); if (fs.existsSync(p)) return p; }
  return null;
}

function findPython() {
  const e = process.env.WEBSHIP_PYTHON;
  return e || enginePython() || (process.platform === 'win32' ? 'python' : 'python3');
}

// puppeteer-core from node_modules, else (CJS require honours NODE_PATH) from a shared copy
async function loadPuppeteer() {
  try { return (await import('puppeteer-core')).default; }
  catch { return (await import('node:module')).createRequire(import.meta.url)('puppeteer-core'); }
}
// near-black share of a saved shot; null without sharp (the check is then skipped, never a failure)
export async function shotBlack(file) {
  try {
    const sharp = (await import('sharp')).default;
    const { data, info } = await sharp(file).raw().toBuffer({ resolveWithObject: true });
    return +blackShare(toGrey(data, info.width, info.height, info.channels)).toFixed(3);
  } catch (e) { console.log(`black check skipped: ${e.message}`); return null; }
}
const sleep = ms => new Promise(r => setTimeout(r, ms));
const up = (port) => new Promise(res => {
  const r = http.get({ host: '127.0.0.1', port, path: '/', timeout: 1000 }, x => { x.resume(); res(true); });
  r.on('error', () => res(false)); r.on('timeout', () => { r.destroy(); res(false); });
});
async function waitPort(port, ms = 20000) {
  for (const t0 = Date.now(); Date.now() - t0 < ms;) { if (await up(port)) return; await sleep(200); }
  throw new Error(`serve.py did not open port ${port}`);
}

// view name safe for a file name: "03_Kitchen"
const slug = (i, name) => `${String(i).padStart(2, '0')}_${String(name).replace(/[^\w.-]+/g, '_').slice(0, 40)}`;
const stamp = () => { const d = new Date(), p = n => String(n).padStart(2, '0'); return `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}-${p(d.getHours())}${p(d.getMinutes())}`; };
const vec = v => v.map(c => +Number(c).toFixed(4)).join(',');

export async function main(argv) {
  const o = parseArgs(argv);
  if (!o.project) throw new Error('usage: shots.mjs <Project> [--out <dir>] [--port 8962] [--stops N] [--params "..."]');
  const three = path.join(path.resolve(o.project), 'WebShip', 'three');
  if (!fs.existsSync(path.join(three, 'collision.glb'))) throw new Error(`nothing exported in ${three}`);
  const chrome = findChrome();
  if (!chrome) throw new Error('no Chrome found (set CHROME_PATH)');
  const puppeteer = await loadPuppeteer();
  const out = path.resolve(o.out || path.join(three, 'shots', stamp()));
  fs.mkdirSync(out, { recursive: true });

  let stops = [];
  const tj = path.join(three, 'tour.json');
  if (fs.existsSync(tj)) {
    const { parseStops } = await import(new URL('../../viewer/tour.js', import.meta.url).href).catch(() => ({}));
    try {
      const j = JSON.parse(fs.readFileSync(tj, 'utf8'));
      stops = parseStops ? parseStops(j) : (j.stops || []).filter(s => s.position && s.direction);
    } catch (e) { console.warn(`tour.json unreadable (${e.message}): the start view only`); }
  }
  const views = [{ name: 'start', query: '' }, ...stops.slice(0, o.stops).map((s, i) => ({
    name: s.name, query: `&pos=${vec(s.position)}&dir=${vec(s.direction)}` })) ];

  const srv = spawn(findPython(), ['-u', SERVE, '--project', path.resolve(o.project), '--port', String(o.port)], { stdio: 'ignore' });
  let browser;
  try {
    await waitPort(o.port);
    // protocolTimeout ABOVE the ready wait: waitForFunction is ONE CDP call (Runtime.callFunctionOn) that stays open until
    // the predicate holds, and puppeteer's default protocol timeout (180 s) ended it first on a slow load: "Runtime
    // .callFunctionOn timed out. Increase the 'protocolTimeout'..." (G4 galerie, RTX 4080 SUPER, 2026-12-22)
    const readyMs = o.readyMin * 60000;
    browser = await puppeteer.launch({ protocolTimeout: readyMs + 120000, executablePath: chrome, headless: 'new', userDataDir: fs.mkdtempSync(path.join(os.tmpdir(), 'ws-shots-')),
      args: ['--use-angle=d3d11', '--ignore-gpu-blocklist', '--enable-gpu-rasterization', `--window-size=${W},${H}`, '--no-sandbox'] });
    const results = []; let exposure = null;
    // one view; the caller retries once when a request failed at the socket level (Windows ERR_NO_BUFFER_SPACE under the
    // viewer's many parallel texture fetches is a flake of the local server, not a regression)
    const shoot = async (v, i) => {
      const file = slug(i, v.name) + '.png', t0 = Date.now(), errors = [];
      const page = await browser.newPage();
      await page.setViewport({ width: W, height: H, deviceScaleFactor: 1 });
      if (o.ua) await page.setUserAgent(o.ua);
      // a 404 console line carries no URL: take it from the response instead, and let the optional files (favicon, site.json,
      // glass_presets.json: the loading screen's and the glass tints' project overrides, credits.json: the Sketchfab attribution page,
      // effects.json, tour.json, impostors.json: the opt-in plant cards ...: publish_files.json's optional ones) be absent without
      // failing the view
      page.on('console', m => { if (m.type() === 'error' && !/status of 404/.test(m.text())) errors.push(m.text()); });
      page.on('response', r => { if (r.status() >= 400 && !/favicon\.ico$/.test(r.url()) && !OPTIONAL.test(new URL(r.url()).pathname)) errors.push(`HTTP ${r.status()} ${r.url()}`); });
      page.on('pageerror', e => errors.push('PAGEERROR ' + e.message));
      // only while the view is being made: page.close() aborts whatever the viewer still loads (net::ERR_ABORTED), which
      // is not a failure of the export. The reason goes with the URL.
      let shooting = true;
      page.on('requestfailed', r => { if (shooting) errors.push(`REQFAIL ${r.url()} (${(r.failure() || {}).errorText || '?'})`); });
      // wind=0, fx=0: the foliage sway and the particles move with time, so two shots of the same export differed on
      // every palm frond (SSIM 0.96 on Serre, 0.99 without them); --params can turn them back on for a look
      let url = `http://127.0.0.1:${o.port}/?debug=0&wind=0&fx=0${v.query}`;
      if (exposure != null) url += `&exposure=${exposure}`;
      if (o.params) url += '&' + o.params;
      await page.goto(url, { waitUntil: 'load', timeout: 120000 });
      // the viewer's own end of loading (main.js window.__ready: scene, lightmaps, probes, tour, rooms), then the network
      // quiet, then the settle. It used to wait for "more than 2 children in the scene" + a fixed 10 s: a 159 MB export
      // (142 files) was still downloading at 16 s, page.close() aborted it and every view failed with REQFAIL on files
      // that were on disk, probes.json included, which the viewer asks for only once the scene is in (G4 galerie,
      // 2026-12-22). The PNGs of such a run were shots of a half-loaded viewer.
      const t1 = Date.now();
      try {
        // an uncaught error stops the viewer before __ready: end the wait there instead of after --ready-min
        const crashed = new Promise((_, rej) => page.once('pageerror', e => rej(new Error('the viewer threw: ' + e.message))));
        crashed.catch(() => {});
        await Promise.race([page.waitForFunction('window.__ready === true', { timeout: readyMs, polling: 500 }), crashed]);
        await page.waitForNetworkIdle({ idleTime: 1000, timeout: 120000 }).catch(() => {});
        await sleep(10000);                              // probes, exposure, particles (the smoke script's wait)
      } catch (e) {
        errors.push(`TIMEOUT the viewer was not ready after ${((Date.now() - t1) / 60000).toFixed(1)} min ` +
                    `(--ready-min ${o.readyMin}, env WEBSHIP_SHOTS_READY_MIN): ${e.message}`);
      }
      const info = await page.evaluate(() => {
        const r = window.__app && window.__app.renderer;
        return { calls: r ? r.info.render.calls : null, tris: r ? r.info.render.triangles : null, exposure: r ? r.toneMappingExposure : null };
      }).catch(() => ({ calls: null, tris: null, exposure: null }));
      if (exposure == null && info.exposure != null) exposure = +info.exposure.toFixed(4);   // measured on the first view, fixed after
      // the VR button is page chrome whose position races its own setTimeout (it moved between two runs of one export)
      await page.addStyleTag({ content: 'body > button { visibility: hidden !important }' });
      await page.screenshot({ path: path.join(out, file) });
      shooting = false;
      await page.close();
      const black = await shotBlack(path.join(out, file));
      const r = { view: file.replace(/\.png$/, ''), seconds: +((Date.now() - t0) / 1000).toFixed(1), calls: info.calls, tris: info.tris,
        exposure: info.exposure != null ? +info.exposure.toFixed(4) : null, black, errors: errors.slice(0, 20) };
      return r;
    };
    for (let i = 0; i < views.length; i++) {
      let r = await shoot(views[i], i);
      if (r.errors.some(e => /^REQFAIL|ERR_NO_BUFFER_SPACE/.test(e))) { console.log(`${r.view}: request failure, retrying once`); r = await shoot(views[i], i); }
      results.push(r);
      console.log(`${r.view}: ${r.seconds} s, ${r.calls} calls, ${r.tris} tris, exposure ${r.exposure}, ${r.errors.length} error(s)`);
    }
    fs.writeFileSync(path.join(out, 'shots.json'), JSON.stringify(results, null, 1));
    if (!o.out) fs.writeFileSync(path.join(three, 'shots', 'latest'), path.basename(out));
    // a warning, not a failure: a night scene may be dark on purpose. export-all.ps1 reports it, the panel shows it
    const dark = results.map(r => blackWarning(r.view, r.black)).filter(Boolean);
    if (dark.length) console.log(`WEBSHIP_SHOTS_WARN ${dark[0]}${dark.length > 1 ? ` (${dark.length} views)` : ''}`);
    console.log(`WEBSHIP_SHOTS ${results.some(r => r.errors.length) ? 'FAIL' : 'PASS'} ${results.length} view(s) in ${out}`);
    return results.some(r => r.errors.length) ? 1 : 0;
  } finally {
    if (browser) await browser.close().catch(() => {});
    srv.kill();
  }
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main(process.argv.slice(2)).then(c => process.exit(c), e => { console.error('WEBSHIP_SHOTS FAIL ' + e.message); process.exit(2); });
}
