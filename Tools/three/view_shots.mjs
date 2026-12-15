// Viewer shots for the region scores (score_regions.mjs; Docs/PLAN_BLENDER_BAKE.md L5(a)). One local server (serve.py on
// its own port), one headless Chrome; per variant one page load, then a shot per view (a reference camera: eye, dir,
// vertical fov, aspect in the glTF frame), optionally GPU timer-query medians over N frames. The 6e / L2 harnesses'
// recipe: ?debug=0&wind=0&fx=0&adapt=0, the HUD and buttons hidden, the walker pinned to the view's eye.
//   node view_shots.mjs <project dir> <views.json | regions.json> <out dir> --variants "tag=params;tag=params"
//        [--port 8975] [--views renderCam,a,b] [--frames 0] [--settle 6000] [--size 1280x720] [--python <exe>]
//        [--serve <another checkout's serve.py>: its viewer, for a before / after]
// <views>: a JSON list of views ({"name": "start"} alone = the viewer's start view), or a regions file (score_regions.mjs) with "views" (+ "extra_views", shot too).
// Writes <out>/<tag>__<view>.png and <out>/<tag>.json: url, load seconds (navigation to window.__ready), the
// viewer's probe / tier / look console lines, GPU { gpuMedian, gpuP95, cpuMedian, calls } (per view, --frames > 0),
// the bytes the page downloaded (resource timing, encoded size), errors. Prints SERVER_PID / BROWSER_PID: stop only those.
import fs from 'node:fs';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const [project, viewsFile, out, ...rest] = process.argv.slice(2);
if (!project || !viewsFile || !out) {
  console.error('usage: node view_shots.mjs <project dir> <views.json|regions.json> <out dir> --variants "tag=params;..." [--port 8975] [--views a,b] [--frames 0]');
  process.exit(2);
}
const require = createRequire(path.join(HERE, 'package.json'));
const puppeteer = require('puppeteer-core');
const opt = { serve: path.join(HERE, 'serve.py'), port: '8975', variants: 'base=', views: '', frames: '0', settle: '6000', size: '1280x720', python: 'python',
              chrome: 'C:/Program Files/Google/Chrome/Application/chrome.exe' };
for (let i = 0; i < rest.length; i += 2) opt[rest[i].replace(/^--/, '')] = rest[i + 1];
const raw = JSON.parse(fs.readFileSync(viewsFile, 'utf8'));
let views = Array.isArray(raw) ? raw : [...(raw.views || []), ...(raw.extra_views || [])];
if (opt.views) { const want = opt.views.split(','); views = views.filter(v => want.includes(v.name)); }
const [W, H] = opt.size.split('x').map(Number);
fs.mkdirSync(out, { recursive: true });
const variants = opt.variants.split(';').filter(Boolean).map(s => { const i = s.indexOf('='); return [s.slice(0, i), s.slice(i + 1)]; });
const srv = spawn(opt.python, ['-u', opt.serve, '--project', path.resolve(project), '--port', String(opt.port)], { stdio: 'pipe' });
console.log('SERVER_PID', srv.pid);
srv.stderr.on('data', () => {}); srv.stdout.on('data', () => {});
const sleep = ms => new Promise(r => setTimeout(r, ms));
await sleep(2500);
const browser = await puppeteer.launch({ executablePath: opt.chrome, headless: 'new',
  args: ['--use-angle=d3d11', '--enable-gpu', '--ignore-gpu-blocklist', `--window-size=${W},${H}`, '--disable-gpu-vsync', '--disable-frame-rate-limit'] });
console.log('BROWSER_PID', browser.process() && browser.process().pid);

// GPU: a timer query around each render() call, summed per animation frame, median over n frames (WebGL only)
async function gpuTime(page, n) {
  return page.evaluate(async n => {
    const { renderer } = window.__app;
    if (!renderer.getContext || renderer.isWebGPURenderer) return { error: 'WebGPU: no timer query here' };
    const gl = renderer.getContext(), ext = gl.getExtension('EXT_disjoint_timer_query_webgl2');
    if (!ext) return { error: 'no EXT_disjoint_timer_query_webgl2' };
    let frame = 0; const pend = [], perFrame = new Map(), cpu = new Map();
    const tick = () => { frame++; if (frame <= n + 5) requestAnimationFrame(tick); };
    requestAnimationFrame(tick);
    const orig = renderer.render.bind(renderer);
    renderer.render = (s, c) => {
      const q = gl.createQuery(); gl.beginQuery(ext.TIME_ELAPSED_EXT, q);
      const t = performance.now(); orig(s, c); cpu.set(frame, (cpu.get(frame) || 0) + performance.now() - t);
      gl.endQuery(ext.TIME_ELAPSED_EXT); pend.push([frame, q]);
    };
    const poll = () => {
      for (let i = pend.length - 1; i >= 0; i--) {
        const [f, q] = pend[i];
        if (!gl.getQueryParameter(q, gl.QUERY_RESULT_AVAILABLE)) continue;
        if (!gl.getParameter(ext.GPU_DISJOINT_EXT)) perFrame.set(f, (perFrame.get(f) || 0) + gl.getQueryParameter(q, gl.QUERY_RESULT) / 1e6);
        gl.deleteQuery(q); pend.splice(i, 1);
      }
    };
    while (frame < n + 5) { poll(); await new Promise(r => setTimeout(r, 16)); }
    for (let k = 0; k < 50 && pend.length; k++) { poll(); await new Promise(r => setTimeout(r, 16)); }
    renderer.render = orig;
    const q = (a, p) => { const s = [...a].sort((x, y) => x - y); return s.length ? +s[Math.floor(s.length * p)].toFixed(3) : null; };
    const g = [...perFrame.entries()].filter(([f]) => f > 5).map(([, ms]) => ms), c = [...cpu.entries()].filter(([f]) => f > 5).map(([, ms]) => ms);
    return { frames: g.length, gpuMedian: q(g, 0.5), gpuP95: q(g, 0.95), cpuMedian: q(c, 0.5), calls: renderer.info.render.calls };
  }, n);
}

try {
  for (const [tag, params] of variants) {
    const page = await browser.newPage();
    await page.setViewport({ width: W, height: H });
    await page.evaluateOnNewDocument(() => performance.setResourceTimingBufferSize(100000));   // every download counted
    const errors = [], logs = [];
    page.on('console', m => {
      const t = m.text();
      if (m.type() === 'error') errors.push(t);
      else if (/\[webship\] (probe|probes|Blender probes|tier|screen-space|Blender look|scenario|planar|lightmap set)/.test(t)) logs.push(t);
    });
    page.on('pageerror', e => errors.push(String(e)));
    const url = `http://127.0.0.1:${opt.port}/?debug=0&wind=0&fx=0&adapt=0` + (params ? '&' + params : '');
    const t0 = Date.now();
    await page.goto(url, { waitUntil: 'load', timeout: 180000 });
    await page.waitForFunction('window.__ready === true', { timeout: 600000 });
    const loadS = (Date.now() - t0) / 1000;
    const bytes = await page.evaluate(() => performance.getEntriesByType('resource').reduce((s, e) => s + (e.encodedBodySize || e.transferSize || 0), 0));
    // the lightmap files the page fetched (both sets in one export: each tier must fetch only its own, lightmap_quest.mjs)
    const lightmapFiles = await page.evaluate(() => performance.getEntriesByType('resource')
      .filter(e => /lightmap|\.ktx2$/i.test(e.name)).map(e => ({ file: decodeURIComponent(e.name.split('/').slice(-2).join('/')), MB: +((e.encodedBodySize || e.transferSize || 0) / 1048576).toFixed(3) })));
    await sleep(Number(opt.settle));
    await page.addStyleTag({ content: 'body > button { visibility: hidden !important } #hud, .toast, #toast, #perf, #help, #cross, #qrbox { display: none !important }' });
    const probeList = await page.evaluate(() => (window.__app.probes ? window.__app.probes() : []).map(p => ({
      name: p.name, source: p.source || (p.auto ? 'auto' : 'ue'), baked: !!p.bakedTex, k: p.wsPnK ?? null,
      position: p.position.toArray().map(v => +v.toFixed(2)), min: p.box.min.toArray().map(v => +v.toFixed(2)), max: p.box.max.toArray().map(v => +v.toFixed(2)) })));
    const gpu = {};
    for (const v of views) {
      if (v.eye) await page.evaluate(v => {          // a view without an eye: the viewer's own start view
        const { THREE, camera, walker } = window.__app;
        const eye = new THREE.Vector3(...v.eye);
        walker.eye = p => p.copy(eye);                 // the render loop copies the walker's eye into the camera
        camera.position.copy(eye);
        camera.fov = v.vfov; camera.aspect = v.aspect || 16 / 9; camera.updateProjectionMatrix();
        camera.lookAt(eye.clone().add(new THREE.Vector3(...v.dir)));
      }, v);
      await sleep(4000);                               // SSR's history, the LOD lists
      await page.screenshot({ path: path.join(out, `${tag}__${v.name}.png`) });
      if (Number(opt.frames) > 0) gpu[v.name] = await gpuTime(page, Number(opt.frames));
    }
    const info = { tag, params, url, loadS, downloadMB: +(bytes / 1048576).toFixed(2), gpu, logs, errors: errors.slice(0, 10), probes: probeList, lightmapFiles };
    fs.writeFileSync(path.join(out, `${tag}.json`), JSON.stringify(info, null, 1));
    console.log('SHOTS', tag, `load ${loadS} s, ${info.downloadMB} MB`, JSON.stringify(gpu), '| logs', logs.join(' | ').slice(0, 600), '| errors', errors.slice(0, 3).join(' | ').slice(0, 400));
    await page.close();
  }
} finally {
  await browser.close();
  srv.kill();
}
