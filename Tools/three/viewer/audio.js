// Ambient sounds (fountain, forest, crowd...): the Twinmotion sound anchors of <Project>/WebShip/effects.json, encoded by
// the export's `audio` step (Tools/three/audio_export.mjs) into scene/audio/ with a scene/audio/audio.json that lists them.
// One THREE.PositionalAudio per anchor, one decoded AudioBuffer per file (several anchors share a file), looping, on an
// AudioListener carried by the camera (in WebXR the camera is the headset, so the sound follows the head).
//
// Never blocks the first frame: main.js calls createAudio() after the scene is visible and does not await the loading.
// Autoplay policy: an AudioContext starts suspended until the page has had a user gesture. unlock() is called on the first
// pointer / key / touch, on the VR session start and on the controllers' select: whichever comes first resumes it. No file
// or no AudioContext (the native app's host may not have Web Audio) = no sound, never an error. ?audio=0 turns it all off.
//
// Pure parts (parseAudio, distanceModel, pickSupport, outputName) have no imports and are tested headless (tests/audio.test.mjs);
// the Web Audio part takes THREE as a parameter so this file also loads in node.

export const DEFAULT_RADIUS_M = 15;
export const MAX_RADIUS_M = 500;
export const STORE_KEY = 'webship.sound';           // localStorage: 'off' = the visitor muted it

const finite3 = p => Array.isArray(p) && p.length === 3 && p.every(v => typeof v === 'number' && Number.isFinite(v));

// a file name inside scene/audio/: relative, no folder climbing, no drive or URL
export const safeFile = f => typeof f === 'string' && f.trim() !== '' && !/^([a-z]+:|[\\/])/i.test(f.trim())
  && !f.split(/[\\/]/).includes('..');

// effects.json or audio.json -> the emitters that have a sound: { name, position, file, volume 0..1 (1), radius_m (15), loop (true) }.
// An old effects.json ({name, position, asset} only), a null / missing file, a bad position: dropped, never an error.
export function parseAudio(json) {
  const list = json && Array.isArray(json.audio) ? json.audio : [];
  const out = [];
  for (const a of list) {
    if (!a || typeof a !== 'object' || !finite3(a.position) || !safeFile(a.file)) continue;
    const vol = Number(a.volume), rad = Number(a.radius_m);
    out.push({
      name: typeof a.name === 'string' ? a.name : '',
      position: a.position.slice(),
      file: a.file.trim().replace(/\\/g, '/'),
      volume: Number.isFinite(vol) && a.volume !== null && a.volume !== '' ? Math.min(1, Math.max(0, vol)) : 1,
      radius_m: Number.isFinite(rad) && rad > 0 ? Math.min(MAX_RADIUS_M, Math.max(0.5, rad)) : DEFAULT_RADIUS_M,
      loop: a.loop !== false,
    });
  }
  return out;
}

// radius_m -> the Web Audio panner model. LINEAR: full volume within a quarter of the radius, falling evenly to silence at
// the radius (the inverse model never reaches zero, so a fountain would stay faintly audible across the whole site and every
// emitter would keep running its panner for nothing). rolloff 1 = exactly silent at maxDistance.
export function distanceModel(radius = DEFAULT_RADIUS_M) {
  const r = Number.isFinite(radius) && radius > 0 ? radius : DEFAULT_RADIUS_M;
  return { model: 'linear', refDistance: r / 4, maxDistance: r, rolloff: 1 };
}

// the gain the linear model gives at distance d (for tests and for skipping what is far away)
export function gainAt(d, radius = DEFAULT_RADIUS_M) {
  const { refDistance: ref, maxDistance: max } = distanceModel(radius);
  const c = Math.min(Math.max(d, ref), max);
  return 1 - (c - ref) / (max - ref);
}

// the file to load of an audio.json entry: the encoded Ogg Opus when the browser plays it, else the entry's own `alt`
// (a WAV the export keeps beside it when ffmpeg was missing is already `file`; `alt` only exists for a mixed set).
export function pickSupport(entry, canOgg) {
  if (!/\.(ogg|opus)$/i.test(entry.file)) return entry.file;     // a WAV (no ffmpeg at export): every browser plays it
  return canOgg ? entry.file : (entry.alt || null);
}

// the visitor's saved choice
export function readMuted(store) {
  try { return !!store && store.getItem(STORE_KEY) === 'off'; } catch { return false; }
}
export function writeMuted(store, muted) {
  try { if (store) store.setItem(STORE_KEY, muted ? 'off' : 'on'); } catch { /* private mode: not remembered */ }
}

// -> null (no sound) or { count, files, muted, isMuted(), setMuted(b), toggle(), unlock(), state(), update(), dispose(), ready (promise) }
export async function createAudio({ THREE, camera, scene, param = null, fetchJson = null, base = 'scene/audio/',
                                    win = globalThis.window, store = globalThis.localStorage, onChange = null, log = console }) {
  if (param === '0' || param === 'off') return null;
  const Ctx = win && (win.AudioContext || win.webkitAudioContext);
  if (!Ctx) { log.log('[webship] no Web Audio here: sounds off'); return null; }
  let json = null;
  try {
    if (fetchJson) json = await fetchJson(base + 'audio.json');
    else { const r = await fetch(base + 'audio.json'); if (r.ok) json = await r.json(); }
  } catch (err) { log.warn('[webship] audio.json unreadable', err); }
  const sounds = parseAudio(json);
  if (!sounds.length) return null;                                  // no sounds in this scene: no listener, no menu entry

  const listener = new THREE.AudioListener();
  camera.add(listener);                                             // the XR camera is the head: the listener follows it
  const ctx = listener.context;
  let muted = readMuted(store), unlocked = ctx.state === 'running',   // already running = the browser let it (no gesture to wait for)
       hidden = false, disposed = false;
  const buffers = new Map(), emitters = [];
  const canOgg = (() => { try { return !!new win.Audio().canPlayType('audio/ogg; codecs=opus'); } catch { return true; } })();

  // the context really runs only when the page is visible, the visitor has not muted it and a gesture has happened
  const apply = () => {
    const want = unlocked && !muted && !hidden;
    if (want && ctx.state !== 'running') ctx.resume().catch(() => {});
    else if (!want && ctx.state === 'running') ctx.suspend().catch(() => {});
    listener.setMasterVolume(muted ? 0 : 1);
    if (onChange) onChange();
  };
  const unlock = () => { if (unlocked) return; unlocked = true; apply(); };
  const gestures = ['pointerdown', 'keydown', 'touchend', 'click'];
  const onGesture = () => { unlock(); for (const g of gestures) win.removeEventListener(g, onGesture, true); };
  if (win.addEventListener) for (const g of gestures) win.addEventListener(g, onGesture, true);
  const onVis = () => { hidden = win.document ? win.document.hidden : false; apply(); };
  if (win.document) win.document.addEventListener('visibilitychange', onVis);
  onVis();
  if (ctx.addEventListener) ctx.addEventListener('statechange', () => { if (onChange) onChange(); });

  // decode the files one after the other, the nearest emitter's first, then start every emitter that uses them
  const load = async () => {
    const eye = camera.getWorldPosition(new THREE.Vector3());
    const order = sounds.map(s => ({ s, d: eye.distanceTo(new THREE.Vector3(...s.position)) })).sort((a, b) => a.d - b.d);
    const loader = new THREE.AudioLoader();
    for (const { s } of order) {
      if (disposed) return;
      const file = pickSupport(s, canOgg);
      if (!file) continue;
      try {
        if (!buffers.has(file)) buffers.set(file, await new Promise((ok, no) => loader.load(base + file, ok, undefined, no)));
      } catch (err) { log.warn(`[webship] sound ${file} could not be loaded`, err); buffers.set(file, null); }
      const buf = buffers.get(file);
      if (!buf || disposed) continue;
      const a = new THREE.PositionalAudio(listener), m = distanceModel(s.radius_m);
      a.setBuffer(buf); a.setLoop(s.loop); a.setVolume(s.volume);
      a.setDistanceModel(m.model); a.setRefDistance(m.refDistance); a.setMaxDistance(m.maxDistance); a.setRolloffFactor(m.rolloff);
      a.name = 'WS_Sound_' + s.name;
      a.position.set(...s.position);
      scene.add(a);
      a.play();                                                     // on a suspended context it starts when the context resumes
      emitters.push(a);
    }
    if (emitters.length) log.log(`[webship] sounds: ${emitters.length} emitters, ${buffers.size} files`);
  };
  const ready = load().catch(err => log.warn('[webship] sounds failed', err));

  return {
    count: sounds.length, files: new Set(sounds.map(s => s.file)).size, ready,
    isMuted: () => muted,
    state: () => ctx.state,
    setMuted(b) { muted = !!b; writeMuted(store, muted); if (!muted) unlocked = true; apply(); },    // the click that unmutes is a gesture
    toggle() { this.setMuted(!muted); return !muted; },
    unlock,
    dispose() {
      disposed = true;
      for (const a of emitters) { try { if (a.isPlaying) a.stop(); } catch { /* already stopped */ } scene.remove(a); }
      camera.remove(listener);
      if (win.document) win.document.removeEventListener('visibilitychange', onVis);
      for (const g of gestures) win.removeEventListener && win.removeEventListener(g, onGesture, true);
    },
  };
}
