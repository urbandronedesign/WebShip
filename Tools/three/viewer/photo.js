// Photo mode: one still of the current view at a chosen resolution, saved as <scene>_<yyyymmdd-hhmmss>.png, plus a share
// link (the page URL with the camera pose: ?pos= ?yaw= ?pitch=, pose.js) shown as a QR code (loading.js drawQr).
//
// How the still is made (WebGLRenderer): the scene is rendered into an offscreen half-float render target (4x MSAA when
// the browser can) with the SAME scene, camera pose, FOV and exposure; the pixels are read back and tone mapped on the
// CPU with three's ACES filmic curve (or the Blender look's LUT, look.js) x the live exposure + the sRGB transfer (a render target skips three's own tone
// mapping, so this is what the screen does). The live canvas is never resized and the live frame is not disturbed:
// the target and the renderer's own state (render target, xr, tone mapping) are put back.
// In a headset the still is a mono image from the head pose (the eye cameras are bypassed), 2048 x 2048.
// With ?post= (WebGPURenderer, desktop only) photo mode is off: it needs the standard renderer (the toast says so).
import { drawQr } from './loading.js';
import { shareUrl } from './pose.js';
import { lookupCPU } from './look.js';

export const DESKTOP_SIZE = [3840, 2160];
export const VR_SIZE = [2048, 2048];
export const VR_FOV = 80;
const pad = n => String(n).padStart(2, '0');

// <scene>_<yyyymmdd-hhmmss>.png, local time; the scene name is made file-safe
export function photoFilename(sceneName, date = new Date()) {
  const slug = String(sceneName || '').trim().replace(/[^A-Za-z0-9_-]+/g, '_').replace(/^_+|_+$/g, '').slice(0, 48) || 'scene';
  const d = `${date.getFullYear()}${pad(date.getMonth() + 1)}${pad(date.getDate())}`;
  const t = `${pad(date.getHours())}${pad(date.getMinutes())}${pad(date.getSeconds())}`;
  return `${slug}_${d}-${t}.png`;
}

// "3840x2160" (x, X or *) -> [w, h]; null when it isn't two sizes in 16..16384
export function parseSize(text) {
  const m = /^\s*(\d{2,5})\s*[xX*]\s*(\d{2,5})\s*$/.exec(String(text || ''));
  if (!m) return null;
  const w = Number(m[1]), h = Number(m[2]);
  return w >= 16 && h >= 16 && w <= 16384 && h <= 16384 ? [w, h] : null;
}

// the size to render at: the requested one scaled down (aspect kept) to what the GPU's textures and 2^25 pixels allow
export function fitSize([w, h], maxTexture = 8192, maxPixels = 3840 * 2160 * 1.0) {
  let k = Math.min(1, maxTexture / w, maxTexture / h, Math.sqrt(maxPixels / (w * h)));
  if (!(k > 0)) k = 1;
  return [Math.max(16, Math.floor(w * k)), Math.max(16, Math.floor(h * k))];
}

// three's ACESFilmicToneMapping (x exposure) on one linear pixel, then the sRGB transfer; 0..255 bytes. tone: 'aces' |
// 'none' | 'look' (the Blender look, look.js: the LUT's own display values; look = the loaded look)
const srgb = c => (c <= 0.0031308 ? c * 12.92 : 1.055 * Math.pow(c, 1 / 2.4) - 0.055);
const fit = v => (v * (v + 0.0245786) - 0.000090537) / (v * (0.983729 * v + 0.432951) + 0.238081);
export function toneMapPixel(r, g, b, exposure = 1, tone = 'aces', out = [0, 0, 0], look = null) {
  if (tone === 'look' && look) {
    lookupCPU(look.data, look.n, r * exposure, g * exposure, b * exposure, look.shaper, out);
    out[0] = Math.round(255 * out[0]); out[1] = Math.round(255 * out[1]); out[2] = Math.round(255 * out[2]);
    return out;
  }
  if (tone === 'aces') {
    const k = exposure / 0.6;
    r *= k; g *= k; b *= k;
    const ar = 0.59719 * r + 0.35458 * g + 0.04823 * b;
    const ag = 0.076 * r + 0.90834 * g + 0.01566 * b;
    const ab = 0.0284 * r + 0.13383 * g + 0.83777 * b;
    const fr = fit(ar), fg = fit(ag), fb = fit(ab);
    r = 1.60475 * fr - 0.53108 * fg - 0.07367 * fb;
    g = -0.10208 * fr + 1.10813 * fg - 0.00605 * fb;
    b = -0.00327 * fr - 0.07276 * fg + 1.07602 * fb;
  }
  const to8 = c => Math.round(255 * srgb(c > 1 ? 1 : c > 0 ? c : 0));
  out[0] = to8(r); out[1] = to8(g); out[2] = to8(b);
  return out;
}

// ctx: { THREE, renderer, scene, camera, flash, sceneName: () => string, pose: () => { pos, yaw, pitch }, size?: [w, h],
//        webgpu?: bool, onChange?(), around?: (fn, vr) => any (ssr.js: the desktop still marches its reflections) }
export function createPhoto(ctx) {
  const { THREE, renderer, scene, camera } = ctx;
  const state = { busy: false, status: '', name: '', link: '', pending: false };
  let box = null;
  const qr = document.createElement('canvas');            // also the VR panel's picture

  const note = t => { state.status = t; if (ctx.onChange) ctx.onChange(); };

  // desktop: a small box with the QR code + the link, bottom right (like #qrbox); VR panels read `qr` instead
  function showBox(name, link) {
    if (!box) {
      box = document.createElement('div');
      box.id = 'photobox';
      box.style.cssText = 'position:fixed;right:10px;bottom:48px;z-index:60;background:#fff;color:#111;padding:10px;border-radius:8px;' +
        'font:12px system-ui,sans-serif;max-width:260px;box-shadow:0 2px 12px #0008';
      box.innerHTML = '<b style="display:block;margin-bottom:4px"></b><canvas style="display:block;width:240px;height:240px;image-rendering:pixelated"></canvas>' +
        '<span style="display:block;font-size:11px;word-break:break-all;margin-top:4px"></span>' +
        '<button style="margin-top:6px">Close</button>';
      box.querySelector('button').onclick = () => { box.hidden = true; };
      document.body.appendChild(box);
    }
    box.hidden = false;
    box.querySelector('b').textContent = `Saved ${name}`;
    const c = box.querySelector('canvas');
    c.width = qr.width; c.height = qr.height;
    c.getContext('2d').drawImage(qr, 0, 0);
    box.querySelector('span').textContent = link;
  }

  function linkAndQr() {
    const link = shareUrl(location.href, ctx.pose());
    state.link = link || '';
    try { drawQr(qr, link, 5); state.qr = true; } catch (e) { state.qr = false; state.status = 'Link too long for a QR code'; }
    return link;
  }

  const LUT = new Float32Array(65536);                    // half float bits -> number
  let lutReady = false;
  function half() {
    if (!lutReady) { for (let i = 0; i < 65536; i++) LUT[i] = THREE.DataUtils.fromHalfFloat(i); lutReady = true; }
    return LUT;
  }

  // render + read back + tone map -> canvas
  function capture(w, h, vr) {
    const tone = renderer.toneMapping === THREE.ACESFilmicToneMapping ? 'aces'
      : renderer.toneMapping === THREE.CustomToneMapping && ctx.look ? 'look' : 'none';
    const exposure = renderer.toneMappingExposure;
    const cam = new THREE.PerspectiveCamera(vr ? VR_FOV : camera.fov, w / h, camera.near, camera.far);
    camera.updateWorldMatrix(true, false);
    camera.matrixWorld.decompose(cam.position, cam.quaternion, cam.scale);
    cam.scale.set(1, 1, 1);
    cam.updateMatrixWorld(true);
    const ext = renderer.extensions;
    const msaa = ext && ext.has && ext.has('EXT_color_buffer_float') ? 4 : 0;
    const rt = new THREE.WebGLRenderTarget(w, h, { type: THREE.HalfFloatType, samples: msaa, depthBuffer: true });
    const prevRT = renderer.getRenderTarget(), prevXr = renderer.xr.enabled;
    const px = new Uint16Array(w * h * 4);
    try {
      renderer.xr.enabled = false;                         // the XR eye cameras would replace `cam`
      renderer.setRenderTarget(rt);
      renderer.clear();
      if (ctx.around) ctx.around(() => renderer.render(scene, cam), vr); else renderer.render(scene, cam);
      renderer.readRenderTargetPixels(rt, 0, 0, w, h, px);   // synchronous: the live frame's state is back before anything awaits
    } finally {
      renderer.setRenderTarget(prevRT);
      renderer.xr.enabled = prevXr;
      rt.dispose();
    }
    const cv = document.createElement('canvas');
    cv.width = w; cv.height = h;
    const g = cv.getContext('2d'), img = g.createImageData(w, h), L = half(), o = [0, 0, 0];
    for (let y = 0; y < h; y++) {
      let s = (h - 1 - y) * w * 4, d = y * w * 4;          // GL rows run bottom-up
      for (let x = 0; x < w; x++, s += 4, d += 4) {
        toneMapPixel(L[px[s]], L[px[s + 1]], L[px[s + 2]], exposure, tone, o, ctx.look);
        img.data[d] = o[0]; img.data[d + 1] = o[1]; img.data[d + 2] = o[2]; img.data[d + 3] = 255;
      }
    }
    g.putImageData(img, 0, 0);
    return cv;
  }

  async function run() {
    const vr = renderer.xr.isPresenting;
    const asked = vr ? VR_SIZE : (ctx.size || DESKTOP_SIZE);
    const maxTex = renderer.capabilities && renderer.capabilities.maxTextureSize || 8192;
    const [w, h] = fitSize(asked, maxTex);
    const name = photoFilename(ctx.sceneName());
    const link = linkAndQr();                               // the pose of THIS frame
    note('Taking the photo…');
    const cv = capture(w, h, vr);
    const blob = await new Promise((res, rej) => cv.toBlob(b => (b ? res(b) : rej(new Error('PNG encoding failed'))), 'image/png'));
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob); a.download = name;
    document.body.appendChild(a); a.click(); a.remove();    // a headset browser may refuse the download: the link below still works
    setTimeout(() => URL.revokeObjectURL(a.href), 60000);
    state.name = name;
    note(vr ? `Saved ${name} (${w}x${h})` : `Saved ${name}`);
    if (!vr) {
      if (link) showBox(name, link);
      if (link && navigator.clipboard) navigator.clipboard.writeText(link).catch(() => {});
    }
    ctx.flash(vr ? 'Photo saved' : `Photo saved: ${name} (${w}x${h}), link copied`);
  }

  return {
    state, qr, name: photoFilename,
    // ask for a still; it is made at the top of the next frame (pump), where the XR frame / render state is clean
    request() {
      if (ctx.webgpu) { ctx.flash('Photo mode needs the standard renderer: reload without ?post='); return false; }
      if (state.busy) return false;
      state.pending = true; return true;
    },
    async pump() {
      if (!state.pending || state.busy) return;
      state.pending = false; state.busy = true;
      try { await run(); } catch (e) { console.warn('[webship] photo failed', e); note('Photo failed: ' + e.message); ctx.flash('Photo failed: ' + e.message); }
      finally { state.busy = false; if (ctx.onChange) ctx.onChange(); }
    },
    hasQr: () => !!state.qr && !!state.link,
    onChange(cb) { ctx.onChange = cb; },
  };
}
