// Loading experience: a progress aggregator (bytes per step), the loading overlay (title, thumbnail, bar, step name),
// a VR progress panel, and a client-side QR code ("Open on the Quest"). Pure parts first (tested headless in
// tests/loading.test.mjs); the DOM / three parts only run inside createLoading().
//
// What three's GLTFLoader can do: it parses one glTF as a whole. The scene appears only when the .gltf, every .bin
// and every texture it names have loaded and decoded, and loadAsync's progress event covers the .gltf file alone
// (a few hundred KB), never the .bin / .ktx2 files it pulls in. So no partial scene, and no byte progress from the
// loader. Byte progress here comes from counting the bytes of every response while the loading runs (trackFetch),
// against the totals of scene_c/manifest.json (compress.mjs).

// ---------------------------------------------------------------------------------------------- progress

export const STEPS = [
  { name: 'collision', label: 'Collision' },
  { name: 'scene', label: 'Scene' },
  { name: 'textures', label: 'Textures' },
  { name: 'probes', label: 'Reflection probes', weight: 3e6 },
  { name: 'lights', label: 'Lights', weight: 1e6 },
  { name: 'effects', label: 'Effects', weight: 1e6 },
];

// Which step a URL belongs to (null: not part of the scene: ignored).
export function stepForUrl(url) {
  const u = String(url).split('?')[0];
  if (/\/collision\.(glb|json)$/.test(u)) return 'collision';
  if (/\.ktx2$/.test(u) || /\/tex\/[^/]+\.(png|jpe?g|webp)$/.test(u)) return 'textures';
  if (/\/scene(_c)?\.(gltf|glb)$/.test(u) || /\/scene_c\/[^/]+\.bin$/.test(u) || /\/scene_\d+\.bin$/.test(u)) return 'scene';
  if (/\/probes\.json$/.test(u)) return 'probes';
  if (/\/(lights\.json|sky\.hdr)$/.test(u)) return 'lights';
  if (/\/effects\.json$/.test(u)) return 'effects';
  return null;
}

// A key that is the same for the manifest entry and the fetched URL: the path below scene/.
// "a/b/../c" -> "a/c": the desktop tier's scene.gltf names the files it shares with scene_c/ as ../scene_c/..., and three's loader
// hands the URL on as it concatenated it
export const collapseDots = p => { let q = String(p), r; while ((r = q.replace(/[^/]+\/\.\.\//, '')) !== q) q = r; return q; };
export const fileKey = url => collapseDots(String(url).split('?')[0].replace(/^(.*\/)?scene\//, '').replace(/^\.\//, ''));

// Bytes per step. A step's total is the sum of what is expected (manifest, Content-Length) and it grows when more
// arrives than was expected; a step without bytes (probe capture, lights) counts as `weight` virtual bytes, done or not.
export function createProgress(defs = STEPS) {
  const steps = new Map(defs.map(d => [d.name, { ...d, weight: d.weight || 0, loaded: 0, files: new Map(), done: false }]));
  let current = null, listeners = [];
  const get = n => steps.get(n) || null;
  const total = s => Math.max([...s.files.values()].reduce((a, b) => a + b, 0), s.loaded);
  const api = {
    // expect `bytes` for a file of a step; the first value for a key wins (the manifest comes before Content-Length)
    expect(name, key, bytes) {
      const s = get(name);
      if (!s || !(bytes > 0) || s.files.has(key)) return;
      s.files.set(key, bytes); emit();
    },
    begin(name) { if (get(name)) { current = name; emit(); } },
    received(name, bytes) {
      const s = get(name);
      if (!s) return;
      s.loaded += bytes; if (!s.done) current = name; emit();
    },
    finish(name) { const s = get(name); if (s) { s.done = true; emit(); } },
    finishAll() { for (const s of steps.values()) s.done = true; emit(); },
    onChange(fn) { listeners.push(fn); },
    snapshot() {
      let loaded = 0, all = 0, realLoaded = 0, realTotal = 0;
      const list = [];
      for (const s of steps.values()) {
        const t = total(s), real = t > 0;
        const eff = real ? t : s.weight;                       // virtual bytes for a step with none
        const got = s.done ? eff : real ? Math.min(s.loaded, t) : 0;
        all += eff; loaded += got;
        if (real) { realTotal += t; realLoaded += s.done ? t : Math.min(s.loaded, t); }
        list.push({ name: s.name, label: s.label, loaded: s.loaded, total: t, done: s.done });
      }
      const cur = get(current);
      return { percent: all > 0 ? Math.min(100, Math.round(100 * loaded / all)) : 0, loaded: realLoaded, total: realTotal,
               step: current, label: cur ? cur.label : '', steps: list };
    },
  };
  function emit() { const s = api.snapshot(); for (const f of listeners) f(s); }
  return api;
}

// manifest of compress.mjs (scene_c/manifest.json, or scene_c_hd/manifest.json: `dir`) -> expected bytes per file. The HD
// tier's entries for files it shares with scene_c/ read '../scene_c/scene_0.bin': the same key the fetch gets.
export function applyManifest(progress, m, dir = 'scene_c') {
  if (!m) return;
  if (m.gltf) progress.expect('scene', collapseDots(`${dir}/${m.gltf.file}`), m.gltf.bytes);
  for (const p of m.parts || []) progress.expect('scene', collapseDots(`${dir}/${p.file}`), p.bytes);
  for (const t of m.textures || []) progress.expect('textures', collapseDots(`${dir}/${t.file}`), t.bytes);
}

export const fmtMB = b => (b / 1048576).toFixed(b >= 10 * 1048576 ? 0 : 1);

// ---------------------------------------------------------------------------------------------- near-first order
// Used by compress.mjs: items {id, min:[x,y,z], max:[x,y,z]} (world bounds, glTF metres) sorted by the distance from
// `start` to their box (0 inside), nearest first; ties keep the input order.
export function nearFirst(items, start) {
  const d = it => {
    let s = 0;
    for (let k = 0; k < 3; k++) { const v = start[k], e = Math.max(it.min[k] - v, 0, v - it.max[k]); s += e * e; }
    return Math.sqrt(s);
  };
  return items.map((it, i) => ({ it, i, d: d(it) })).sort((a, b) => a.d - b.d || a.i - b.i)
    .map(({ it, d }) => ({ ...it, nearest_m: +d.toFixed(2) }));
}

// ---------------------------------------------------------------------------------------------- fetch byte counter
// Wraps window.fetch while the scene loads: every response of a known step is passed through a counting stream.
// Returns the function that restores the original.
export function trackFetch(progress, win = globalThis) {
  const orig = win.fetch;
  if (typeof orig !== 'function' || typeof TransformStream === 'undefined') return () => {};
  win.fetch = async function (input, init) {
    const res = await orig.call(this, input, init);
    const url = typeof input === 'string' ? input : input && input.url ? input.url : String(input);
    const step = stepForUrl(url);
    if (!step || !res.body || !res.ok || ((init && init.method) || input.method || 'GET') !== 'GET') return res;
    progress.begin(step);
    const len = Number(res.headers.get('content-length'));
    if (len > 0 && !res.headers.get('content-encoding')) progress.expect(step, fileKey(url), len);   // encoded size != counted size
    const counter = new TransformStream({ transform(chunk, ctl) { progress.received(step, chunk.byteLength); ctl.enqueue(chunk); } });
    return new Response(res.body.pipeThrough(counter), { status: res.status, statusText: res.statusText, headers: res.headers });
  };
  return () => { win.fetch = orig; };
}

// ---------------------------------------------------------------------------------------------- QR code
// QR Code encoder, byte mode, error correction level M, versions 1-10 (up to 213 bytes). Written for this viewer
// after the algorithm of ISO/IEC 18004 (data bits, Reed-Solomon over GF(256)/0x11D, block interleaving, function
// patterns, 8 masks, penalty scoring); checked against segno's output in tests/loading.test.mjs.
const ECC_PER_BLOCK = [0, 10, 16, 26, 18, 24, 16, 18, 22, 22, 26];       // level M, per version
const NUM_BLOCKS = [0, 1, 1, 1, 2, 2, 4, 4, 4, 5, 5];

const rawModules = ver => {
  let r = (16 * ver + 128) * ver + 64;
  if (ver >= 2) { const n = Math.floor(ver / 7) + 2; r -= (25 * n - 10) * n - 55; if (ver >= 7) r -= 36; }
  return r;
};
const gfMul = (a, b) => { let z = 0; for (let i = 7; i >= 0; i--) { z = (z << 1) ^ ((z >>> 7) * 0x11D); z ^= ((b >>> i) & 1) * a; } return z; };
export function rsDivisor(deg) {
  const r = new Array(deg).fill(0); r[deg - 1] = 1;
  let root = 1;
  for (let i = 0; i < deg; i++) {
    for (let j = 0; j < deg; j++) { r[j] = gfMul(r[j], root); if (j + 1 < deg) r[j] ^= r[j + 1]; }
    root = gfMul(root, 2);
  }
  return r;
}
export function rsRemainder(data, div) {
  const r = new Array(div.length).fill(0);
  for (const b of data) { const f = b ^ r.shift(); r.push(0); div.forEach((c, i) => { r[i] ^= gfMul(c, f); }); }
  return r;
}

function dataCodewords(ver) { return Math.floor(rawModules(ver) / 8) - ECC_PER_BLOCK[ver] * NUM_BLOCKS[ver]; }

// the data codewords (mode, count, bytes, terminator, padding) for `bytes` at `ver`
export function qrData(bytes, ver) {
  const bits = [], put = (v, n) => { for (let i = n - 1; i >= 0; i--) bits.push((v >>> i) & 1); };
  put(4, 4); put(bytes.length, ver >= 10 ? 16 : 8);
  for (const b of bytes) put(b, 8);
  const cap = dataCodewords(ver) * 8;
  put(0, Math.min(4, cap - bits.length));
  put(0, (8 - bits.length % 8) % 8);
  const out = [];
  for (let i = 0; i < bits.length; i += 8) out.push(parseInt(bits.slice(i, i + 8).join(''), 2));
  for (let pad = 0xEC; out.length < dataCodewords(ver); pad ^= 0xEC ^ 0x11) out.push(pad);
  return out;
}

// data codewords -> data + error correction, interleaved
export function qrInterleave(data, ver) {
  const nb = NUM_BLOCKS[ver], eccLen = ECC_PER_BLOCK[ver], raw = Math.floor(rawModules(ver) / 8);
  const shortBlocks = nb - raw % nb, shortLen = Math.floor(raw / nb), div = rsDivisor(eccLen);
  const blocks = [];
  for (let i = 0, k = 0; i < nb; i++) {
    const d = data.slice(k, k + shortLen - eccLen + (i < shortBlocks ? 0 : 1)); k += d.length;
    const ecc = rsRemainder(d, div);
    if (i < shortBlocks) d.push(0);                      // aligns the short blocks with the long ones; skipped below
    blocks.push(d.concat(ecc));
  }
  const out = [];
  for (let i = 0; i < blocks[0].length; i++) blocks.forEach((b, j) => { if (i !== shortLen - eccLen || j >= shortBlocks) out.push(b[i]); });
  return out;
}

const MASKS = [(x, y) => (x + y) % 2 === 0, (x, y) => y % 2 === 0, (x, y) => x % 3 === 0, (x, y) => (x + y) % 3 === 0,
  (x, y) => (Math.floor(x / 3) + Math.floor(y / 2)) % 2 === 0, (x, y) => x * y % 2 + x * y % 3 === 0,
  (x, y) => (x * y % 2 + x * y % 3) % 2 === 0, (x, y) => ((x + y) % 2 + x * y % 3) % 2 === 0];

function penalty(m, size) {
  let p = 0, dark = 0;
  const line = get => {                                   // runs and finder-like patterns along one row / column
    let run = 1;
    for (let i = 0; i < size; i++) {
      const v = get(i);
      if (v) dark++;
      if (i > 0 && v === get(i - 1)) { run++; if (run === 5) p += 3; else if (run > 5) p++; } else run = 1;
    }
    // 1:1:3:1:1 (dark light dark dark dark light dark) with four light modules before and / or after it (the border
    // counts as light): 40 for each side that has them
    const at = i => (i < 0 || i >= size ? false : get(i));
    for (let i = 0; i + 7 <= size; i++) {
      if (!(at(i) && !at(i + 1) && at(i + 2) && at(i + 3) && at(i + 4) && !at(i + 5) && at(i + 6))) continue;
      if (!at(i - 1) && !at(i - 2) && !at(i - 3) && !at(i - 4)) p += 40;
      if (!at(i + 7) && !at(i + 8) && !at(i + 9) && !at(i + 10)) p += 40;
    }
  };
  for (let y = 0; y < size; y++) line(i => m[y][i]);
  for (let x = 0; x < size; x++) line(i => m[i][x]);
  for (let y = 0; y < size - 1; y++) for (let x = 0; x < size - 1; x++)
    if (m[y][x] === m[y][x + 1] && m[y][x] === m[y + 1][x] && m[y][x] === m[y + 1][x + 1]) p += 3;
  const tot = size * size, k = Math.ceil(Math.abs(dark * 20 - tot * 10) / tot) - 1;
  return p + Math.max(k, 0) * 10;
}

// text -> { version, mask, size, modules: boolean[size][size] (true = dark) }; `mask` forces a mask (tests)
export function qrEncode(text, opts = {}) {
  const bytes = [...new TextEncoder().encode(String(text))];
  let ver = 1;
  while (ver <= 10 && 4 + (ver >= 10 ? 16 : 8) + 8 * bytes.length > dataCodewords(ver) * 8) ver++;
  if (ver > 10) throw new Error(`QR: ${bytes.length} bytes do not fit version 10-M (213)`);
  const size = ver * 4 + 17;
  const mod = Array.from({ length: size }, () => new Array(size).fill(false));
  const fn = Array.from({ length: size }, () => new Array(size).fill(false));
  const set = (x, y, v) => { mod[y][x] = v; fn[y][x] = true; };
  const bit = (v, i) => ((v >>> i) & 1) !== 0;

  for (let i = 0; i < size; i++) { set(6, i, i % 2 === 0); set(i, 6, i % 2 === 0); }
  for (const [cx, cy] of [[3, 3], [size - 4, 3], [3, size - 4]])
    for (let dy = -4; dy <= 4; dy++) for (let dx = -4; dx <= 4; dx++) {
      const x = cx + dx, y = cy + dy, d = Math.max(Math.abs(dx), Math.abs(dy));
      if (x >= 0 && x < size && y >= 0 && y < size) set(x, y, d !== 2 && d !== 4);
    }
  if (ver >= 2) {
    const n = Math.floor(ver / 7) + 2, step = Math.ceil((ver * 4 + 4) / (n * 2 - 2)) * 2, pos = [6];
    for (let p = size - 7; pos.length < n; p -= step) pos.splice(1, 0, p);
    for (let i = 0; i < n; i++) for (let j = 0; j < n; j++) {
      if ((i === 0 && j === 0) || (i === 0 && j === n - 1) || (i === n - 1 && j === 0)) continue;
      for (let dy = -2; dy <= 2; dy++) for (let dx = -2; dx <= 2; dx++) set(pos[i] + dx, pos[j] + dy, Math.max(Math.abs(dx), Math.abs(dy)) !== 1);
    }
  }
  const drawFormat = mask => {
    const d = mask;                                       // level M = 0b00
    let r = d; for (let i = 0; i < 10; i++) r = (r << 1) ^ ((r >>> 9) * 0x537);
    const bits = ((d << 10) | r) ^ 0x5412;
    for (let i = 0; i <= 5; i++) set(8, i, bit(bits, i));
    set(8, 7, bit(bits, 6)); set(8, 8, bit(bits, 7)); set(7, 8, bit(bits, 8));
    for (let i = 9; i < 15; i++) set(14 - i, 8, bit(bits, i));
    for (let i = 0; i < 8; i++) set(size - 1 - i, 8, bit(bits, i));
    for (let i = 8; i < 15; i++) set(8, size - 15 + i, bit(bits, i));
    set(8, size - 8, true);
  };
  drawFormat(0);
  if (ver >= 7) {
    let r = ver; for (let i = 0; i < 12; i++) r = (r << 1) ^ ((r >>> 11) * 0x1F25);
    const bits = (ver << 12) | r;
    for (let i = 0; i < 18; i++) { const a = size - 11 + i % 3, b = Math.floor(i / 3); set(a, b, bit(bits, i)); set(b, a, bit(bits, i)); }
  }

  const cw = qrInterleave(qrData(bytes, ver), ver);
  for (let i = 0, right = size - 1; right >= 1; right -= 2) {
    if (right === 6) right = 5;
    for (let vert = 0; vert < size; vert++) for (let j = 0; j < 2; j++) {
      const x = right - j, y = ((right + 1) & 2) === 0 ? size - 1 - vert : vert;
      if (!fn[y][x] && i < cw.length * 8) { mod[y][x] = bit(cw[i >>> 3], 7 - (i & 7)); i++; }
    }
  }
  const apply = mask => { for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) if (!fn[y][x] && MASKS[mask](x, y)) mod[y][x] = !mod[y][x]; };
  let mask = opts.mask, best = Infinity;
  if (mask === undefined) {
    for (let k = 0; k < 8; k++) {
      apply(k); drawFormat(k);
      const p = penalty(mod, size);
      if (p < best) { best = p; mask = k; }
      apply(k);                                           // xor again: undone
    }
  }
  apply(mask); drawFormat(mask);
  return { version: ver, mask, size, modules: mod };
}

// draw a QR code on a canvas (4-module quiet zone, black on white)
export function drawQr(canvas, text, px = 6) {
  const q = qrEncode(text), n = q.size + 8;
  canvas.width = canvas.height = n * px;
  const c = canvas.getContext('2d');
  c.fillStyle = '#fff'; c.fillRect(0, 0, n * px, n * px);
  c.fillStyle = '#000';
  for (let y = 0; y < q.size; y++) for (let x = 0; x < q.size; x++) if (q.modules[y][x]) c.fillRect((x + 4) * px, (y + 4) * px, px, px);
  return q;
}

// ---------------------------------------------------------------------------------------------- overlay + panels
export const FADE_MS = 600;

// Reads site.json (make_site: {title, thumb}) from the page's folder; nothing when absent.
async function siteInfo() {
  try { const r = await fetch('site.json'); if (r.ok) return await r.json(); } catch { /* optional */ }
  return {};
}

// The overlay's markup is in index.html (so it shows before any script downloads); this fills and drives it.
// opts: { doc, quest (Quest browser?), cores }
export function createLoading(opts = {}) {
  const doc = opts.doc || document;
  const progress = createProgress();
  const restoreFetch = trackFetch(progress);
  const el = doc.getElementById('loading');
  const ua = (typeof navigator !== 'undefined' && navigator.userAgent) || '';
  const quest = opts.quest ?? /OculusBrowser|Quest/i.test(ua);
  const cores = opts.cores ?? ((typeof navigator !== 'undefined' && navigator.hardwareConcurrency) || 4);
  let isReady = false, gltfFallback = 0, vr = null, vrPlace = null;
  doc.body.classList.add('loading');
  if (!el) return { progress, workerLimit: () => 4, begin() {}, finish() {}, ready() { restoreFetch(); }, fail() { restoreFetch(); },
                    loadManifest: async () => {}, gltfProgress() {}, setTitle() {}, vrPanel() {} };
  const q = s => el.querySelector(s);
  const bar = q('.bar > i'), status = q('.status'), step = q('.step'), titleEl = q('h1'), img = q('img');

  const render = s => {
    if (bar) bar.style.width = s.percent + '%';
    if (step) step.textContent = isReady ? 'Ready' : s.label ? s.label + '…' : 'Loading…';
    if (status) status.textContent = s.total ? `${fmtMB(s.loaded)} / ${fmtMB(s.total)} MB · ${s.percent}%` : `${s.percent}%`;
    if (vr) vr.draw(s, isReady);
  };
  let queued = false;
  progress.onChange(() => { if (!queued) { queued = true; requestAnimationFrame(() => { queued = false; render(progress.snapshot()); }); } });

  siteInfo().then(info => {
    if (info.title) { titleEl.textContent = info.title; doc.title = info.title; }
    if (info.thumb && img) { img.onerror = () => { img.hidden = true; }; img.onload = () => { img.hidden = false; }; img.src = info.thumb; }
  });
  render(progress.snapshot());

  // "Open on the Quest": the page URL as a QR code (desktop only)
  const qrBtn = doc.getElementById('qrbtn'), qrBox = doc.getElementById('qrbox');
  if (qrBtn && qrBox && !quest && !(typeof matchMedia === 'function' && matchMedia('(pointer: coarse)').matches)) {
    qrBtn.hidden = false;
    qrBtn.onclick = () => {
      if (!qrBox.hidden) { qrBox.hidden = true; return; }
      const url = location.href.split('#')[0];
      try {
        const c = qrBox.querySelector('canvas'); drawQr(c, url, 5);
        qrBox.querySelector('span').textContent = url;
      } catch (e) { qrBox.querySelector('span').textContent = 'Link too long for a QR code: ' + e.message; }
      qrBox.hidden = false;
    };
  }

  function done(fail) {
    restoreFetch();
    if (vr) { vr.dispose(); vr = null; }
    if (fail) { el.remove(); doc.body.classList.remove('loading'); return; }
    el.style.transition = `opacity ${FADE_MS}ms ease`;
    el.classList.add('fade');                              // opacity 0 (index.html); the start view is already set
    setTimeout(() => { el.remove(); }, FADE_MS + 50);
    doc.body.classList.remove('loading');
    const help = doc.getElementById('help');
    if (help) help.open = false;                            // collapsed after the fade-in; ? or a click opens it
  }
  return {
    progress,
    // KTX2 transcoder workers: one per core, at most 4 on the Quest, 8 elsewhere
    workerLimit: () => Math.max(1, Math.min(cores, quest ? 4 : 8)),
    begin: n => progress.begin(n),
    finish: n => progress.finish(n),
    setTitle(t) { if (t && !titleEl.textContent) titleEl.textContent = t; },
    // scene_c/manifest.json (compress.mjs): the totals up front; absent for an older export
    async loadManifest(sceneFile) {
      const m = /^(scene_c(?:_hd)?)\//.exec(sceneFile);
      if (!m) return;
      try { const r = await fetch(`scene/${m[1]}/manifest.json`); if (r.ok) applyManifest(progress, await r.json(), m[1]); } catch { /* optional */ }
    },
    // fallback when no byte was counted for the scene: the glTF loader's own progress event (the .gltf file only)
    gltfProgress(ev) {
      if (!ev || !ev.total || progress.snapshot().steps.find(s => s.name === 'scene').loaded > gltfFallback) return;   // fetch bytes win
      progress.expect('scene', 'gltf-event', ev.total); progress.received('scene', ev.loaded - gltfFallback); gltfFallback = ev.loaded;
    },
    ready() { isReady = true; progress.finishAll(); done(false); },
    fail() { done(true); },
    // where the VR panel goes (xr.js placeAtLeftHand): (object) -> true when placed; else 1.5 m ahead
    setVrPlace(f) { vrPlace = f; },
    // VR: a panel at the left hand with the same progress (1.5 m ahead while that hand is not tracked), while a session runs before the load ends
    vrPanel(renderer, camera, scene, THREE) {
      renderer.xr.addEventListener('sessionstart', () => {
        if (isReady || vr) return;
        vr = createVrPanel(THREE, camera, scene); vr.draw(progress.snapshot(), false);
        renderer.setAnimationLoop(() => { vr.follow(vrPlace); renderer.render(scene, camera); });   // main.js replaces this loop at the end
      });
    },
  };
}

// CanvasTexture plane at the left hand (place, a third of the size) or 1.5 m in front of the head; moved each frame (called
// from the temporary loop)
export function createVrPanel(THREE, camera, scene) {
  const cv = document.createElement('canvas'); cv.width = 768; cv.height = 256;
  const tex = new THREE.CanvasTexture(cv);
  const mesh = new THREE.Mesh(new THREE.PlaneGeometry(0.9, 0.3),
    new THREE.MeshBasicMaterial({ map: tex, transparent: true, depthTest: false, toneMapped: false }));
  mesh.renderOrder = 999; scene.add(mesh);
  const p = new THREE.Vector3(), d = new THREE.Vector3();
  return {
    draw(s, ready) {
      const c = cv.getContext('2d');
      c.clearRect(0, 0, 768, 256); c.fillStyle = '#15181e'; c.beginPath(); c.roundRect(0, 0, 768, 256, 40); c.fill();
      c.fillStyle = '#fff'; c.font = '600 44px system-ui, sans-serif'; c.textBaseline = 'top';
      c.fillText(ready ? 'Ready' : (s.label || 'Loading') + '…', 36, 34);
      c.fillStyle = '#272d38'; c.beginPath(); c.roundRect(36, 120, 696, 22, 11); c.fill();
      c.fillStyle = '#2563eb'; c.beginPath(); c.roundRect(36, 120, Math.max(22, 696 * s.percent / 100), 22, 11); c.fill();
      c.fillStyle = '#aab3c0'; c.font = '32px system-ui, sans-serif';
      c.fillText(s.total ? `${fmtMB(s.loaded)} / ${fmtMB(s.total)} MB · ${s.percent}%` : `${s.percent}%`, 36, 164);
      tex.needsUpdate = true;
    },
    follow(place) {
      if (place && place(mesh)) { mesh.scale.setScalar(0.36); return; }
      mesh.scale.setScalar(1);
      camera.getWorldPosition(p); camera.getWorldDirection(d);
      mesh.position.copy(p).addScaledVector(d, 1.5); mesh.lookAt(p);
    },
    dispose() { scene.remove(mesh); mesh.geometry.dispose(); mesh.material.dispose(); tex.dispose(); },
  };
}
