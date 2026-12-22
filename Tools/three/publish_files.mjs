// publish_files.json for the Node side: the native app's folder (native/build.mjs), the screenshot gate
// (tests/visual/shots.mjs) and the parity check (native/parity.mjs) read the SAME list the site's packager reads in
// Python (webship/three.py make_site) and the preview server reads (serve.py). What the viewer fetches is decided in
// one file; a package that copies its own list drifts the first time the viewer learns to read a new file (the native
// build of af3de67 lacked tour, effects, credits, glass presets, site.json and the project's variants.json).
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

export const MANIFEST = path.join(path.dirname(fileURLToPath(import.meta.url)), 'publish_files.json');

export function loadPublishFiles(file = MANIFEST) { return JSON.parse(fs.readFileSync(file, 'utf8')); }

// the file to serve / copy for scene/<name>: WebShip/three/<name>, else its fallback (relative to WebShip/three/), else null
export function sceneSource(threeDir, name, pf = loadPublishFiles()) {
  const own = path.join(threeDir, name);
  if (fs.existsSync(own) && fs.statSync(own).isFile()) return own;
  const f = pf.scene.files.find(x => x.name === name);
  if (f && f.fallback) { const p = path.resolve(threeDir, f.fallback); if (fs.existsSync(p) && fs.statSync(p).isFile()) return p; }
  return null;
}

// optional scene files (absent = the viewer carries on): a 404 on them is not a problem in a log or a gate.
// -> a RegExp matching their URL path (site.json at the page's root, impostors.json inside scene_c/ too)
export function optionalRegex(pf = loadPublishFiles()) {
  const names = pf.scene.files.filter(f => !f.required).map(f => f.name)
    .concat(pf.page.files.map(f => f.name), ['impostors.json', 'layers.json', 'audio.json']);
  return new RegExp(`/(${names.map(n => n.replace(/[.]/g, '\\.')).join('|')})$`);
}

// copy the export into <dest>/ (the package's scene/ folder) as make_site does: the files (own or fallback) and the
// folders that hold their marker file (scene_c/scene.gltf); never the uncompressed glb. -> the names copied
export function copyScene(threeDir, dest, pf = loadPublishFiles()) {
  fs.mkdirSync(dest, { recursive: true });
  const copied = [];
  for (const f of pf.scene.files) {
    const s = sceneSource(threeDir, f.name, pf);
    if (!s) { if (f.required) throw new Error(`${f.name} missing in ${threeDir}: export first`); continue; }
    fs.copyFileSync(s, path.join(dest, f.name)); copied.push(f.name);
  }
  for (const d of pf.scene.dirs) {
    // the folder itself too: a marker beside it (probes_blender's ../probes_blender.json) exists without the folder when
    // blenderprobes placed the probes but baked none ("not baked"), and path.join folds "<dir>/.." away unchecked
    if (!fs.existsSync(path.join(threeDir, d.name))) continue;
    if (!fs.existsSync(path.join(threeDir, d.name, d.marker || 'scene.gltf'))) continue;
    fs.cpSync(path.join(threeDir, d.name), path.join(dest, d.name), { recursive: true }); copied.push(d.name + '/');
  }
  return copied;
}

// site.json as make_site writes it: the title (intake.json "name", else the project folder's name) and the thumb when
// one was copied. Same keys, same values, so the loading screen reads the same in the site and the app.
export function siteInfo(projectDir, hasThumb) {
  let title = null;
  try { title = JSON.parse(fs.readFileSync(path.join(projectDir, 'WebShip', 'intake.json'), 'utf8')).name || null; } catch { /* none */ }
  const info = { title: title || path.basename(path.resolve(projectDir)) };
  if (hasThumb) info.thumb = 'scene/thumb.jpg';
  return info;
}
