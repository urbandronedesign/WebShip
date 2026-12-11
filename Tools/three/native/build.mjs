// Native Quest app from a WebShip three.js export, with webxr-to-native (https://github.com/Srile/webxr-to-native):
// the same viewer as the web page, run by V8 + WebGL 2 over GLES + WebXR over OpenXR, without a browser.
//
//   node Tools/three/native/build.mjs --project <UE project dir> [--name "Serre"] [--package com.webship.serre]
//                                     [--rate 72|90] [--out <dir>]
//
// Writes <project>/WebShip/three/native/ (outside the repo, like the rest of the export):
//   dist/index.html    the viewer's page without the CDN import map (the host draws no HTML: only the ids main.js
//                      looks up matter)
//   dist/main.js ...   the viewer bundled with three.js and three-mesh-bvh from node_modules (no CDN in an APK),
//                      flagged native (globalThis.WS_NATIVE: VR at launch through offerSession, quit at session end)
//   dist/basis/        the KTX2 transcoder (worker + wasm), served from the APK
//   dist/scene/        the export: collision, probes, lights, sky, variants and the split scene_c/ folder
//   host.json          webxr-to-native's app description (autoEnter, local-floor)
// Then, in the Linux build container (Docs/THREE_NATIVE.md): node tools/pack.mjs <that host.json> --out <apk>
import * as esbuild from 'esbuild';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const VIEWER = path.join(HERE, '..', 'viewer');
const NODE_MODULES = path.join(HERE, '..', 'node_modules');
// what the viewer fetches from /scene/ (main.js, variants.js); never the uncompressed scene.glb
const SCENE_FILES = ['collision.glb', 'collision.json', 'probes.json', 'lights.json', 'sky.hdr', 'variants.json'];
const SCENE_DIRS = ['scene_c'];

const args = process.argv.slice(2);
const opt = (k, d) => { const i = args.indexOf('--' + k); return i >= 0 ? args[i + 1] : d; };
const project = opt('project');
if (!project) { console.error('usage: build.mjs --project <UE project dir> [--name N] [--package id] [--rate 72|90] [--out dir]'); process.exit(2); }
const src = path.join(project, 'WebShip', 'three');
if (!fs.existsSync(path.join(src, 'collision.glb'))) { console.error(`no export in ${src} (collision.glb missing): export first`); process.exit(2); }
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

// 3. the KTX2 transcoder
for (const f of ['basis_transcoder.js', 'basis_transcoder.wasm']) {
  fs.copyFileSync(path.join(NODE_MODULES, 'three', 'examples', 'jsm', 'libs', 'basis', f), path.join(dist, 'basis', f));
}

// 4. the scene
fs.mkdirSync(path.join(dist, 'scene'));
for (const f of SCENE_FILES) if (fs.existsSync(path.join(src, f))) fs.copyFileSync(path.join(src, f), path.join(dist, 'scene', f));
for (const d of SCENE_DIRS) if (fs.existsSync(path.join(src, d))) fs.cpSync(path.join(src, d), path.join(dist, 'scene', d), { recursive: true });
if (!fs.existsSync(path.join(dist, 'scene', 'scene_c', 'scene.gltf')) && fs.existsSync(path.join(src, 'scene_c.glb'))) {
  fs.copyFileSync(path.join(src, 'scene_c.glb'), path.join(dist, 'scene', 'scene_c.glb'));
}

// 5. host.json (paths relative to it)
const host = {
  app: { name, package: pkg, version: '1.0.0' },
  web: { dist: 'dist', origin: 'https://app.local', exclude: ['*.map'] },
  network: { allow: [] },
  xr: { autoEnter: true, preferredRate: Number(opt('rate', 72)), baseSpace: 'local-floor' },
};
fs.writeFileSync(path.join(out, 'host.json'), JSON.stringify(host, null, 2) + '\n');

let bytes = 0, files = 0;
(function walk(d) { for (const e of fs.readdirSync(d, { withFileTypes: true })) { const p = path.join(d, e.name); if (e.isDirectory()) walk(p); else { bytes += fs.statSync(p).size; files++; } } })(dist);
console.log(`native app folder: ${out}\n  ${name} (${pkg}), ${files} files, ${(bytes / 2 ** 20).toFixed(1)} MB`);
