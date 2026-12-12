// Adaptive quality + perf HUD (Quest first). Meta's workflow: know the target frame period, measure, change ONE
// thing, and scale the framebuffer only as a last resort (developers.meta.com/horizon/documentation/web/webxr-perf-*).
//
// What can move while a WebXR session runs (three r186 WebXRManager + the WebXR specs):
//   LIVE   : XRProjectionLayer.fixedFoveation (renderer.xr.setFoveation, 0..1)      -> the VR knob here
//            session.updateTargetFrameRate(hz)                                       -> only on ?hz=
//   START  : framebufferScaleFactor (renderer.xr.setFramebufferScaleFactor warns "Cannot change framebuffer scale
//            while presenting"; the layer's texture size is fixed when createProjectionLayer runs)
//            -> picked once from the device heuristic below, before ENTER VR
//   DESKTOP: renderer.setPixelRatio, any time                                        -> the desktop knob
// So VR adapts through foveation only; a resolution change needs a new session (not done: it would drop VR).

// ---- pure logic (no DOM, no renderer: tests/quality.test.mjs) ------------------------------------------------
export function median(a) {
  if (!a.length) return 0;
  const s = [...a].sort((x, y) => x - y), m = s.length >> 1;
  return s.length & 1 ? s[m] : (s[m - 1] + s[m]) / 2;
}
export function percentile(a, p) {
  if (!a.length) return 0;
  const s = [...a].sort((x, y) => x - y);
  return s[Math.min(s.length - 1, Math.ceil(p * s.length) - 1)];
}
// framebuffer scale at session start from the user agent: Quest 3 / Pro 1.0, Quest 2 0.85, any other headset 0.9
export function xrScaleFor(ua = '') {
  if (/Quest (3|Pro)/i.test(ua)) return 1.0;
  if (/Quest 2/i.test(ua)) return 0.85;
  return 0.9;
}

// Which scene tier to load (compress.mjs tiers: scene_c/ = Quest caps, scene_c_hd/ = desktop caps). The HD tier is for a desktop
// GPU: not a headset (Quest UA, or the native WS_NATIVE wrapper), not a phone / tablet (UA, or a coarse primary pointer), not a
// software renderer (SwiftShader, llvmpipe: a headless CI browser, a VM). `query` is ?tier=quest|hd; hd without an exported HD
// tier falls back to quest. -> { tier: 'quest' | 'hd', why } (why is logged once by the viewer)
export function chooseTier({ ua = '', gpu = '', query = null, hasHd = false, native = false, coarse = false } = {}) {
  const q = query === 'quest' || query === 'hd' ? query : null;
  if (!hasHd) return { tier: 'quest', why: q === 'hd' ? '?tier=hd, but this export has no HD tier' : 'this export has no HD tier' };
  if (q) return { tier: q, why: `?tier=${q}` };
  if (native || /OculusBrowser|Quest|\bVR\b/i.test(ua)) return { tier: 'quest', why: 'a headset' };
  if (/Android|iPhone|iPad|iPod|Mobile/i.test(ua) || coarse) return { tier: 'quest', why: 'a mobile device' };
  if (/SwiftShader|llvmpipe|software|basic render/i.test(gpu)) return { tier: 'quest', why: `a software renderer (${gpu})` };
  return { tier: 'hd', why: 'a desktop GPU' };
}

// One knob `value` moving between `lo` and `hi`; `step` > 0 means "cheaper" (VR foveation up) or `step` < 0
// (desktop pixel ratio down): `dir` = +1/-1 applied to value when the frame is too slow.
//   lower (cheaper) : median > period * 1.1 for `lowerAfter` ms
//   raise (dearer)  : median < period * raiseBelow for `raiseAfter` ms, where raiseAfter doubles (x2, max x8)
//                     each time a raise is followed by a lowering within 10 s (no oscillation; never relaxes within a session)
// raiseBelow defaults to 0.7 (clearly idle). A vsynced display never delivers frames faster than its period, so the
// viewer passes ~1.03 ("meeting the target") and relies on the back-off to stop probing a scene that really is heavy.
export function createController(o = {}) {
  const c = {
    targetHz: 60, value: 0.5, lo: 0.3, hi: 1.0, step: 0.1, dir: +1,   // dir +1: lowering quality INCREASES value
    lowerAfter: 1000, raiseAfter: 3000, over: 1.1, raiseBelow: 0.7, windowMs: 1000, evalMs: 250, ...o,
  };
  const frames = [];                       // {t, dt} within the window
  let overSince = null, underSince = null, lastChange = -1e9, lastRaise = -1e9, backoff = 1, changes = 0;
  const clamp = v => Math.min(c.hi, Math.max(c.lo, +v.toFixed(4)));
  c.value = clamp(c.value);
  let lastEval = -1e9;
  const api = {
    get value() { return c.value; },
    get targetHz() { return c.targetHz; },
    get changes() { return changes; },
    get backoff() { return backoff; },
    setTarget(hz) { if (hz > 0) { c.targetHz = hz; overSince = underSince = null; } },
    reset(t = -1e9) { frames.length = 0; overSince = underSince = null; lastChange = t; },
    stats() {
      const d = frames.map(f => f.dt), med = median(d);
      return { median: med, p95: percentile(d, 0.95), fps: med ? 1000 / med : 0, n: d.length };
    },
    // push a frame at time t (ms); returns the new value when it changed, else null
    frame(t, dt) {
      if (!(dt > 0) || dt > 1000) return null;               // tab switch / session pause: not a render cost
      frames.push({ t, dt });
      while (frames.length && frames[0].t < t - c.windowMs) frames.shift();
      if (t - lastEval < c.evalMs || frames.length < 5) return null;
      lastEval = t;
      const period = 1000 / c.targetHz, med = median(frames.map(f => f.dt));
      overSince = med > period * c.over ? (overSince ?? t) : null;
      underSince = med < period * c.raiseBelow ? (underSince ?? t) : null;
      const settled = t - lastChange >= c.windowMs;           // let the last change show in the window first
      if (overSince !== null && t - overSince >= c.lowerAfter && settled) {
        if (t - lastRaise < 10000 && lastRaise > lastChange - 1) backoff = Math.min(8, backoff * 2);
        return move(t, c.dir);
      }
      if (underSince !== null && t - underSince >= c.raiseAfter * backoff && settled) {
        lastRaise = t;
        return move(t, -c.dir);
      }
      return null;
    },
  };
  function move(t, d) {
    const v = clamp(c.value + d * c.step);
    overSince = underSince = null; frames.length = 0; lastChange = t;
    if (v === c.value) return null;                           // already at the clamp
    c.value = v; changes++;
    return v;
  }
  return api;
}

// ---- wiring ---------------------------------------------------------------------------------------------------
// opts: ua (the user agent the device tests read), targetHz (desktop target, 60), hz (VR: ask the system for this rate), minScale/maxScale (desktop pixel
// ratio), foveation (VR start value 0.5; a number from ?foveation= pins it: no adaptation), xrscale (number or
// null), adapt (false = measure only), hud: () => boolean, hudEl (desktop <div>), log (console line each minute).
export function createQuality(renderer, opts = {}) {
  const xrm = opts.webgpu ? null : renderer.xr, THREE = opts.THREE;   // WebGPURenderer: no VR path here, no pixel ratio
  const dprMax = Math.min(globalThis.devicePixelRatio || 1, 2);
  const o = { targetHz: 60, hz: 0, minScale: 0.75, maxScale: dprMax, foveation: 0.5, adapt: true,
              hud: () => false, hudEl: null, ...opts };
  const pinnedFov = opts.foveation != null;                    // explicit ?foveation=: respect it
  const ua = o.ua ?? (globalThis.navigator?.userAgent || '');   // main.js passes its UA (the native app's: native.js nativeUa)
  const xrscale = o.xrscale != null && o.xrscale !== '' ? Number(o.xrscale) : xrScaleFor(ua);
  if (xrm) {                                                   // before the session: framebuffer scale + foveation
    xrm.setFramebufferScaleFactor(xrscale);
    xrm.setFoveation(pinnedFov ? Number(o.foveation) : 0.5);
  }
  const desk = createController({ targetHz: o.targetHz, value: Math.min(renderer.getPixelRatio(), o.maxScale),
    lo: o.minScale, hi: o.maxScale, step: 0.125, dir: -1, raiseBelow: 1.03 });
  const vr = createController({ targetHz: 72, value: pinnedFov ? Number(o.foveation) : 0.5,
    lo: 0.3, hi: 1.0, step: 0.1, dir: +1, raiseBelow: 1.03 });
  let last = 0, hudT = 0, logT = 0, session = null, texts = '', sprite = null, cvs = null, tex = null;

  function onStart() {
    session = xrm.getSession();
    const sup = session.supportedFrameRates ? Array.from(session.supportedFrameRates) : [];
    const want = Number(o.hz);
    if (want && sup.includes(want) && session.updateTargetFrameRate)
      session.updateTargetFrameRate(want).catch(e => console.warn('[webship] frame rate', e));
    // the real display rate is the target: the browser's choice (session.frameRate) unless ?hz= got honoured
    vr.setTarget(want && sup.includes(want) ? want : session.frameRate || 72);
    session.addEventListener('frameratechange', () => vr.setTarget(session.frameRate || vr.targetHz));
    vr.reset(performance.now()); last = 0;
    console.log(`[webship] XR scale ${xrscale} foveation ${xrm.getFoveation()} rate ${session.frameRate || '?'} of [${sup}]`);
  }
  function onEnd() { session = null; desk.reset(performance.now()); last = 0; if (sprite) sprite.visible = false; }
  if (xrm) { xrm.addEventListener('sessionstart', onStart); xrm.addEventListener('sessionend', onEnd); }

  function makeSprite(camera) {
    cvs = document.createElement('canvas'); cvs.width = 512; cvs.height = 160;
    tex = new THREE.CanvasTexture(cvs);
    sprite = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, depthTest: false, depthWrite: false,
                                                          transparent: true, toneMapped: false, fog: false }));
    sprite.scale.set(0.4, 0.125, 1); sprite.position.set(0, -0.3, -0.8); sprite.renderOrder = 999;
    camera.add(sprite);
  }
  function lines(vrOn) {
    const c = vrOn ? vr : desk, s = c.stats(), r = renderer.info, m = r.memory;
    return [`${s.median.toFixed(1)} ms med / ${s.p95.toFixed(1)} p95 · ${s.fps.toFixed(0)} fps (target ${c.targetHz})`,
      vrOn ? `eye scale ${xrscale} · foveation ${vr.value.toFixed(2)}${pinnedFov || !o.adapt ? ' (fixed)' : ''} · ${session?.frameRate || '?'} Hz`
           : `pixel ratio ${renderer.getPixelRatio().toFixed(2)}${o.adapt ? '' : ' (fixed)'}`,
      `${r.render.calls} draws · ${(r.render.triangles / 1e3).toFixed(0)}k tris · ${m.textures} tex · ${m.geometries} geo`];
  }
  function drawSprite(t) {
    const g = cvs.getContext('2d'); g.clearRect(0, 0, 512, 160);
    g.fillStyle = 'rgba(0,0,0,.6)'; g.fillRect(0, 0, 512, 160);
    g.fillStyle = '#9fe39f'; g.font = '19px monospace';
    t.forEach((l, i) => g.fillText(l, 10, 36 + i * 40)); tex.needsUpdate = true;
  }

  return {
    xrscale,
    // call once per frame from the render loop (anywhere in it: only reads the clock)
    tick(now = performance.now()) {
      const vrOn = !!xrm?.isPresenting, c = vrOn ? vr : desk;
      if (last) {
        const v = c.frame(now, now - last);
        if (v !== null && o.adapt) {
          if (vrOn) { if (!pinnedFov) xrm.setFoveation(v); }
          else if (!opts.webgpu) renderer.setPixelRatio(v);
        }
      }
      last = now;
      const show = o.hud();
      if (sprite) sprite.visible = show && vrOn;
      if (show && now - hudT > 250) {
        hudT = now; texts = lines(vrOn);
        if (vrOn && o.camera) { if (!sprite) makeSprite(o.camera); sprite.visible = true; drawSprite(texts); }
        else if (o.hudEl) o.hudEl.innerHTML = texts.map((l, i) => i ? l : `<b>${l}</b>`).join('<br>');
      }
      if (show && o.log !== false && now - logT > 60000) {
        logT = now; console.log(`[webship] perf ${lines(vrOn).join(' | ')}`);
      }
    },
  };
}
