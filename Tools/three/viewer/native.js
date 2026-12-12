// The native Quest app (Tools/three/native/build.mjs: webxr-to-native, V8 + WebGL 2 over GLES + WebXR over OpenXR, no
// browser) must show and do exactly what the web page shows in the Quest Browser. Its host is built to look like that
// browser (its user agent says "OculusBrowser ... Quest 3", matchMedia's pointer is fine, workers, createImageBitmap,
// KTX2 in workers, projection layers, multiview and fixed foveation are all there), so the viewer's own device tests
// already take the Quest Browser's paths. What is left is here: the few places where the host CANNOT answer as the
// browser would, each with the shim that keeps the same image. Pure (no DOM): tests/native.test.mjs.
// Docs/THREE_NATIVE.md "What is the same" lists them with the reasons.

// files the app carries instead of a CDN (native/build.mjs writes them; host.json network.allow is empty)
export const NATIVE_PATHS = {
  basis: 'basis/',                        // the KTX2 transcoder (worker + wasm), three's own copy from node_modules
  profiles: 'profiles',                   // WebXR input profiles (controller models): XRControllerModelFactory.setPath
  hands: 'profiles/generic-hand/',        // the hand mesh: XRHandModelFactory.setPath (trailing slash: it appends <side>.glb)
};
// the same pinned registry the web page's three (r186) fetches its controller and hand models from
export const PROFILES_CDN = 'https://cdn.jsdelivr.net/npm/@webxr-input-profiles/assets@1.0/dist/profiles';
// the profiles the app carries: Quest controllers (Touch Plus = Quest 3/3S, Touch Pro, Touch v3 = Quest 2, older) and
// the generic fallbacks three falls back to (generic-trigger is XRControllerModelFactory's DEFAULT_PROFILE)
export const BUNDLED_PROFILES = ['meta-quest-touch-plus', 'meta-quest-touch-pro', 'oculus-touch-v3', 'oculus-touch-v2',
  'oculus-touch', 'generic-trigger-squeeze-thumbstick', 'generic-trigger'];

// The session's optional features: three's VRButton asks for local-floor, bounded-floor and layers by itself and the
// web page adds hand-tracking (main.js); the app offers the session itself with the SAME set. 'layers' matters beyond
// the name: without it three falls back to an XRWebGLLayer, which webxr-to-native renders side by side (two passes,
// no multiview) where the Quest Browser renders one multiview pass into a projection layer.
export const VRBUTTON_FEATURES = ['local-floor', 'bounded-floor', 'layers'];
export const PAGE_FEATURES = ['hand-tracking'];
export const XR_OPTIONAL_FEATURES = [...VRBUTTON_FEATURES, ...PAGE_FEATURES];

// Which Quest the app runs on, from the GPU (WEBGL_debug_renderer_info gives the driver's GL_RENDERER in the host):
// XR2 Gen 2 = Adreno 740 (Quest 3, 3S), XR2 / XR2+ = Adreno 650 (Quest 2, Quest Pro). null: not a known Quest GPU
// (a desktop render of the app folder, a future headset): nothing is changed.
export function questFromGpu(gpu = '') {
  const m = /Adreno[^0-9]*(\d{3})/i.exec(gpu || '');
  if (!m) return null;
  return m[1][0] === '7' ? 'quest3' : m[1][0] === '6' ? 'quest2' : null;
}

// The user agent the viewer's device tests should see. The host's says "Quest 3" on every headset, where the Quest
// Browser names the real one; the one decision that tells them apart is the framebuffer scale (quality.js xrScaleFor:
// Quest 3 / Pro 1.0, Quest 2 0.85). On an Adreno 6xx the app would draw a Quest 2 at the Quest 3's resolution (slower,
// and not the browser's image): there it reads "Quest 2". A Quest Pro (also Adreno 650) cannot be told from a Quest 2
// this way and gets the Quest 2's 0.85 (the browser gives it 1.0): the one known difference, listed in THREE_NATIVE.md.
export function nativeUa(ua = '', gpu = '') {
  return questFromGpu(gpu) === 'quest2' ? ua.replace(/Quest 3S?\b/, 'Quest 2') : ua;
}

// The controllers' input profiles. The host reports Touch v3 (the Quest 2's controllers) on every headset; the Quest
// Browser on a Quest 3 / 3S reports Touch Plus, whose model three then draws. -> the profile list to show the model of,
// or null to keep the host's.
export function nativeControllerProfiles(gpu = '') {
  return questFromGpu(gpu) === 'quest3' ? ['meta-quest-touch-plus', 'generic-trigger-squeeze-thumbstick'] : null;
}

// An XRInputSource seen with other profiles (for XRControllerModelFactory only: it reads profiles and handedness once,
// then gamepad every frame; the getters keep reading the live source).
export function withProfiles(src, profiles) {
  return {
    get handedness() { return src.handedness; }, get targetRayMode() { return src.targetRayMode; },
    get gamepad() { return src.gamepad; }, get hand() { return src.hand; },
    get targetRaySpace() { return src.targetRaySpace; }, get gripSpace() { return src.gripSpace; },
    profiles: profiles.slice(),
  };
}
