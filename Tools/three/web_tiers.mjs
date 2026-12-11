// Quality tiers per device (Phase 2, E2), pure parts + the file sharing of compress.mjs.
//
// Two outputs from one document: scene_c/ (Quest: colour cap texture_cap, ETC1S far, UASTC near within near_colour_mb) and,
// opt-in ("web" tiers: true, or --tiers), scene_c_hd/ for the desktop (colour cap texture_cap_hd, UASTC for near AND far
// colour within near_colour_mb_hd, normal maps normal_cap_hd). The geometry is the same document, so its .bin parts are the
// same bytes: shareFiles() keeps one copy in scene_c/ and points scene_c_hd/scene.gltf at it (../scene_c/scene_0.bin),
// the same goes for every texture the two tiers encode identically (lightmaps always; a colour map smaller than both caps).
// The side files (layers, probes, lights, collision...) stay where they are; the viewer reads them from scene_c/.
//
// Web budgets per profile (Templates/Profiles/<profile>.json "web".budgets, Quest tier): a WARN at the end of compress.mjs,
// never a failure (the GitHub limits keep their exit 3).
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';

export const TIER_DEFAULTS = { texture_cap_hd: 2048, normal_cap_hd: 1024, near_colour_mb_hd: 400 };

// the profile's numbers when its json has none (and for a project without a profile): interior's. Starting points, not laws.
export const BUDGET_DEFAULTS = { download_mb: 250, draw_calls: 900, mpix: 120 };
export const BUDGET_ITEMS = ['download_mb', 'draw_calls', 'mpix'];

const ceil4 = n => Math.ceil(n / 4) * 4;

// Does a texture come out of toktx the same under two policies? Same codec / RDO family / side after the resize.
// Colour classes share one family (one lambda), normals another, the lightmap never resizes. cap: the tier's cap for this
// texture's class (null = none). size: the SOURCE image's [w, h].
const family = p => (p.cls === 'lightmap' ? 'lightmap' : /^normal/.test(p.cls) ? 'normal' : 'colour');
export function encodingKey(p, size, colourCap) {
  const cap = p.cls === 'lightmap' ? Infinity : /^normal/.test(p.cls) ? (p.cap || Infinity) : colourCap;
  const [w, h] = size || [0, 0];
  const k = Math.min(1, cap / Math.max(w, h, 1));              // fitWithin: shrink, never enlarge
  return `${family(p)}|${p.mode}|${p.rdo ? 1 : 0}|${ceil4(Math.round(w * k))}x${ceil4(Math.round(h * k))}`;
}

// ---- budgets
// profile name -> its budgets {download_mb, draw_calls, mpix}; web = intake.json "web" (its "budgets" overrides one item)
export function budgetsFor(profileDir, intake) {
  let b = { ...BUDGET_DEFAULTS }, from = 'defaults (interior)';
  const name = intake && intake.profile;
  if (name && /^[\w-]+$/.test(name)) {
    try {
      const j = JSON.parse(fs.readFileSync(path.join(profileDir, `${name}.json`), 'utf8'));
      const wb = j.web && j.web.budgets;
      if (wb) { b = { ...b, ...wb }; from = `profile ${name}`; }
      else from = `defaults (profile ${name} has no web.budgets)`;
    } catch { from = `defaults (profile ${name} unreadable)`; }
  }
  const own = (intake && intake.web && intake.web.budgets) || {};
  for (const k of BUDGET_ITEMS) if (Number.isFinite(Number(own[k])) && own[k] !== '' && own[k] !== null) { b[k] = Number(own[k]); from += `, intake ${k}`; }
  return { limits: Object.fromEntries(BUDGET_ITEMS.map(k => [k, Number(b[k])])), from };
}
// { item: {limit, value, over} } and the WARN lines
export function checkBudgets(limits, values) {
  const items = {}, warnings = [];
  for (const k of BUDGET_ITEMS) {
    const limit = limits[k], value = values[k];
    items[k] = { limit, value, over: Number.isFinite(limit) && value > limit };
    if (items[k].over) warnings.push(`${k} ${value} > ${limit} (${(100 * (value / limit - 1)).toFixed(0)}% over)`);
  }
  return { items, warnings };
}

// ---- sharing
const sha = f => crypto.createHash('sha1').update(fs.readFileSync(f)).digest('hex');
const SHAREABLE = /^(scene_\d+\.bin|tex\/[^/]+\.(ktx2|png|jpg))$/;
// Every .bin / texture of hdDir that is byte-identical to one of baseDir's is deleted and the HD scene.gltf pointed at
// baseDir's (a relative URI: GitHub Pages and the local server resolve it, and the site holds the bytes once).
// Returns { shared: {hdRel: '../<baseName>/<baseRel>'}, sharedBytes }.
export function shareFiles(baseDir, hdDir) {
  const rel = (d, f) => path.relative(d, f).split(path.sep).join('/');
  const walk = d => fs.readdirSync(d, { withFileTypes: true }).flatMap(e => e.isDirectory() ? walk(path.join(d, e.name)) : [path.join(d, e.name)]);
  const bySize = new Map();                                    // size -> [{rel, hash?}]: hash only when a size collides
  for (const f of walk(baseDir)) { const r = rel(baseDir, f); if (SHAREABLE.test(r)) { const s = fs.statSync(f).size; (bySize.get(s) || bySize.set(s, []).get(s)).push({ rel: r, file: f }); } }
  const shared = {}; let sharedBytes = 0;
  for (const f of walk(hdDir)) {
    const r = rel(hdDir, f), cands = SHAREABLE.test(r) && bySize.get(fs.statSync(f).size);
    if (!cands) continue;
    const h = sha(f), hit = cands.find(c => (c.hash ??= sha(c.file)) === h);
    if (!hit) continue;
    sharedBytes += fs.statSync(f).size;
    shared[r] = `../${path.basename(baseDir)}/${hit.rel}`;
    fs.rmSync(f);
  }
  // an emptied tex/ goes too
  const tex = path.join(hdDir, 'tex');
  if (fs.existsSync(tex) && !fs.readdirSync(tex).length) fs.rmdirSync(tex);
  const g = path.join(hdDir, 'scene.gltf'), j = JSON.parse(fs.readFileSync(g, 'utf8'));
  for (const e of [...(j.buffers || []), ...(j.images || [])]) if (e.uri && shared[decodeURIComponent(e.uri)]) e.uri = shared[decodeURIComponent(e.uri)];
  fs.writeFileSync(g, JSON.stringify(j));
  return { shared, sharedBytes };
}
