// Native Quest app from a WebShip three.js export, with webxr-to-native (https://github.com/Srile/webxr-to-native):
// the same viewer as the web page, run by V8 + WebGL 2 over GLES + WebXR over OpenXR, without a browser.
//
//   node Tools/three/native/build.mjs --project <UE project dir> [--name "Serre"] [--package com.webship.serre]
//                                     [--rate 72|90] [--query "tour=auto"] [--out <dir>]
//
// Writes <project>/WebShip/three/native/ (outside the repo, like the rest of the export):
//   dist/index.html    the viewer's page without the CDN import map (the host draws no HTML: only the ids main.js
//                      looks up matter)
//   dist/main.js ...   the viewer bundled with three.js and three-mesh-bvh from node_modules (no CDN in an APK),
//                      flagged native (globalThis.WS_NATIVE: viewer/native.js says what that changes, and why)
//   dist/basis/        the KTX2 transcoder (worker + wasm), served from the APK
//   dist/profiles/     the WebXR input profiles (controller + hand models) the web page takes from a CDN
//   dist/scene/        the export, by Tools/three/publish_files.json: the SAME list the site (webship/three.py
//                      make_site) and the preview (serve.py) use, fallbacks included (the project's variants.json)
//   dist/site.json     the loading screen's title + thumb, as make_site writes it
//   host.json          webxr-to-native's app description (autoEnter, local-floor, canvas text, the page's query)
// Then, in the Linux build container (Docs/THREE_NATIVE.md): node tools/pack.mjs <that host.json> --out <apk>
import * as esbuild from 'esbuild';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { copyScene, siteInfo } from '../publish_files.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const VIEWER = path.join(HERE, '..', 'viewer');
const NODE_MODULES = path.join(HERE, '..', 'node_modules');
const { PROFILES_CDN, BUNDLED_PROFILES } = await import(pathToFileURL(path.join(VIEWER, 'native.js')).href);

// host.json, pure (tests/native.test.mjs). What is set and why:
//   xr.autoEnter      grants the viewer's offerSession at launch: the app is VR only (the page shows ENTER VR instead)
//   xr.preferredRate  72: what the Quest Browser runs a WebXR page at unless the page asks (?hz=, quality.js)
//   xr.baseSpace      local-floor, the reference space the viewer asks for (xr.js)
//   NOT xr.foveation  it would override the page's own (quality.js: 0.5 at the start, then adaptive), as the browser lets it
//   web.canvasText    the menu, loading panel, tour and HUD labels are canvas fillText; without it the host draws none
//   web.query         the page's ?params (location.search): an APK has no address bar, so the defaults are the bare
//                     page's (the same as the site's link) unless --query asks for others, e.g. "tour=auto"
//   network.allow []  nothing leaves the headset: three, the transcoder and the input profiles are in dist/
export function hostJson({ name, pkg, rate = 72, query = '' }) {
  const q = String(query || '').replace(/^\?/, '');
  return {
    app: { name, package: pkg, version: '1.0.0' },
    web: { dist: 'dist', origin: 'https://app.local', exclude: ['*.map'], canvasText: true, ...(q ? { query: '?' + q } : {}) },
    network: { allow: [] },
    xr: { autoEnter: true, preferredRate: Number(rate), baseSpace: 'local-floor' },
  };
}

// The input profiles three's XRControllerModelFactory / XRHandModelFactory fetch from the CDN, downloaded once from the
// SAME pinned URL (identical bytes) into a cache outside the repo, then copied into dist/profiles/ with a profilesList
// that names only what is there (an unlisted profile falls back to generic-trigger, as three does with no match).
async function inputProfiles(dest) {
  const cache = path.join(process.env.LOCALAPPDATA || path.join(os.homedir(), '.cache'), 'WebShip', 'xr-profiles-1.0');
  const get = async (rel, json) => {
    const f = path.join(cache, ...rel.split('/'));
    if (!fs.existsSync(f)) {
      const r = await fetch(`${PROFILES_CDN}/${rel}`);
      if (!r.ok) throw new Error(`${PROFILES_CDN}/${rel}: HTTP ${r.status}`);
      fs.mkdirSync(path.dirname(f), { recursive: true });
      fs.writeFileSync(f, Buffer.from(await r.arrayBuffer()));
    }
    const out = path.join(dest, ...rel.split('/'));
    fs.mkdirSync(path.dirname(out), { recursive: true });
    fs.copyFileSync(f, out);
    return json ? JSON.parse(fs.readFileSync(f, 'utf8')) : null;
  };
  try {
    const list = await get('profilesList.json', true);
    const kept = {};
    for (const id of BUNDLED_PROFILES) {
      const entry = list[id];
      if (!entry) continue;
      const profile = await get(entry.path, true);
      const dir = entry.path.replace(/[^/]*$/, '');
      for (const l of Object.values(profile.layouts || {})) if (l.assetPath) await get(dir + l.assetPath, false);
      kept[id] = entry;
    }
    for (const side of ['left', 'right']) await get(`generic-hand/${side}.glb`, false);
    fs.writeFileSync(path.join(dest, 'profilesList.json'), JSON.stringify(kept));
    return Object.keys(kept).length;
  } catch (e) {
    // offline and nothing cached: the app still runs, with no controller / hand model (the web page would have them)
    console.warn(`WARNING input profiles not bundled (${e.message}): controllers and hands will be invisible in the app`);
    return 0;
  }
}

async function main(argv) {
  const opt = (k, d) => { const i = argv.indexOf('--' + k); return i >= 0 ? argv[i + 1] : d; };
  const project = opt('project');
  if (!project) { console.error('usage: build.mjs --project <UE project dir> [--name N] [--package id] [--rate 72|90] [--query "a=1&b=2"] [--out dir]'); return 2; }
  const src = path.join(project, 'WebShip', 'three');
  if (!fs.existsSync(path.join(src, 'collision.glb'))) { console.error(`no export in ${src} (collision.glb missing): export first`); return 2; }
  const projName = path.basename(path.resolve(project));
  const name = opt('name', projName.replace(/[_-]+/g, ' '));
  const slug = projName.toLowerCase().replace(/[^a-z0-9]+/g, '');
  const pkg = opt('package', `com.webship.${slug}`);
  const out = path.resolve(opt('out', path.join(src, 'native')));
  const dist = path.join(out, 'dist');

  fs.rmSync(dist, { recursive: true, force: true });
  fs.mkdirSync(path.join(dist, 'basis'), { recursive: true });

  // 1. the viewer, bundled (dynamic imports, e.g. the WebGPU path, become chunks that are never loaded in VR)
  await esbuild.build({
    entryPoints: [path.join(VIEWER, 'main.js')],
    bundle: true, format: 'esm', splitting: true, target: 'es2022', minify: true, legalComments: 'none',
    outdir: dist, nodePaths: [NODE_MODULES], logLevel: 'warning',
    banner: { js: 'globalThis.WS_NATIVE = true;' },
  });

  // 2. the page: the viewer's own index.html without the import map
  let html = fs.readFileSync(path.join(VIEWER, 'index.html'), 'utf8');
  html = html.replace(/<script type="importmap">[\s\S]*?<\/script>\s*/, '');
  if (!html.includes('src="main.js"')) throw new Error('index.html: no <script type="module" src="main.js">');
  fs.writeFileSync(path.join(dist, 'index.html'), html);

  // 3. the KTX2 transcoder, the input profiles
  for (const f of ['basis_transcoder.js', 'basis_transcoder.wasm']) {
    fs.copyFileSync(path.join(NODE_MODULES, 'three', 'examples', 'jsm', 'libs', 'basis', f), path.join(dist, 'basis', f));
  }
  const nProfiles = await inputProfiles(path.join(dist, 'profiles'));

  // 4. the scene (publish_files.json) + site.json
  const copied = copyScene(src, path.join(dist, 'scene'));
  fs.writeFileSync(path.join(dist, 'site.json'), JSON.stringify(siteInfo(project, copied.includes('thumb.jpg')), null, 2) + '\n');

  // 5. host.json (paths relative to it)
  fs.writeFileSync(path.join(out, 'host.json'), JSON.stringify(hostJson({ name, pkg, rate: opt('rate', 72), query: opt('query', '') }), null, 2) + '\n');

  let bytes = 0, files = 0;
  (function walk(d) { for (const e of fs.readdirSync(d, { withFileTypes: true })) { const p = path.join(d, e.name); if (e.isDirectory()) walk(p); else { bytes += fs.statSync(p).size; files++; } } })(dist);
  console.log(`native app folder: ${out}\n  ${name} (${pkg}), ${files} files, ${(bytes / 2 ** 20).toFixed(1)} MB\n` +
              `  scene: ${copied.join(', ')}\n  input profiles: ${nProfiles}`);
  return 0;
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main(process.argv.slice(2)).then(c => process.exit(c), e => { console.error(e); process.exit(1); });
}
