// The Blender look (Docs/PLAN_BLENDER_BAKE.md 6d, L1; Docs/THREE_VIEWER.md "Blender look"): a Blender scene is shown
// the way Blender displays it, not through ACES. The export (Tools/three/look_export.py) writes scene/look.json and
// scene/look_lut.png: Blender's own display chain (view transform + look + curves + gamma + display) baked by Blender
// on an N^3 lattice through a log2 SHAPER (Tools/blender/webship_export/look.py, the same constants).
//
// It is three's CustomToneMapping: the material shaders' own tone-mapping call (tonemapping_pars_fragment) becomes
//   scene linear x toneMappingExposure -> shaper (log2, 0..1) -> one fetch of a 3D texture (trilinear) -> the display
//   value Blender writes (sRGB-encoded) -> decoded to linear, since three's output step encodes it again.
// No extra pass, no render target: it works in WebXR (multiview on the Quest) like ACES does, at the cost of one 3D
// texture fetch + a log2 per pixel and 1.1 MB of RGBA8 texture (65^3).
// toneMappingExposure = look.json exposure_scale (Blender's 2^exposure / the export's per_watt: the Cycles lightmaps
// are in Unreal's units, x per_watt, C3), so Cycles' own values reach the LUT; [ ] still adjust it.
// The LUT reaches every program as a uniform: three clones a built-in material's ShaderLib uniforms per material, so the
// texture is put into every ShaderLib entry with a clone() that returns itself (one texture, one upload); a
// ShaderMaterial that includes <tonemapping_fragment> spreads LOOK_UNIFORMS into its own uniforms (particles.js).
// The WebGPU path (?post=, post.js) has no CustomToneMapping: lookNode() is the same chain in TSL on its output.

export const SHAPER = { lo: -15, hi: 9 };
export const LOOK_UNIFORMS = { wsLookLut: { value: null } };   // shared, never cloned: ShaderMaterials spread it

// ?look=aces|blender (default: blender when the export has a look). -> 'blender' | 'aces'
export function lookMode(param, hasLook) {
  if (param === 'aces') return 'aces';
  return hasLook ? 'blender' : 'aces';
}

// the shaper (look.py shaper_encode / shaper_decode)
export function shaperEncode(x, sh = SHAPER) {
  const v = Math.max(x, 2 ** sh.lo);
  return Math.min(1, Math.max(0, (Math.log2(v) - sh.lo) / (sh.hi - sh.lo)));
}
export function shaperDecode(t, sh = SHAPER) { return 2 ** (sh.lo + t * (sh.hi - sh.lo)); }

// the PNG strip's pixels (RGBA bytes, width n*n, height n: x = r + n b, y = g, top row g = 0) -> the 3D texture's
// data (RGBA8, x = r fastest, then g, then b)
export function lutData(rgba, n) {
  if (rgba.length < n * n * n * 4) throw new Error(`look LUT: ${rgba.length} bytes, expected ${n * n * n * 4}`);
  const out = new Uint8Array(n * n * n * 4);
  for (let b = 0; b < n; b++) {
    for (let g = 0; g < n; g++) {
      for (let r = 0; r < n; r++) {
        const s = (g * n * n + r + n * b) * 4, d = (r + n * (g + n * b)) * 4;
        out[d] = rgba[s]; out[d + 1] = rgba[s + 1]; out[d + 2] = rgba[s + 2]; out[d + 3] = 255;
      }
    }
  }
  return out;
}

const srgbDecode = c => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);

// the LUT on the CPU (photo mode, the tests): scene linear (already x exposure) -> display-encoded 0..1, trilinear in
// shaper space as the GPU's 3D texture filtering does
export function lookupCPU(data, n, r, g, b, sh = SHAPER, out = [0, 0, 0]) {
  const t = [r, g, b].map(c => shaperEncode(c, sh) * (n - 1));
  const i = t.map(x => Math.min(Math.floor(x), n - 2)), f = t.map((x, k) => x - i[k]);
  out[0] = out[1] = out[2] = 0;
  for (let dr = 0; dr < 2; dr++) for (let dg = 0; dg < 2; dg++) for (let db = 0; db < 2; db++) {
    const w = (dr ? f[0] : 1 - f[0]) * (dg ? f[1] : 1 - f[1]) * (db ? f[2] : 1 - f[2]);
    if (!w) continue;
    const p = ((i[0] + dr) + n * ((i[1] + dg) + n * (i[2] + db))) * 4;
    out[0] += w * data[p] / 255; out[1] += w * data[p + 1] / 255; out[2] += w * data[p + 2] / 255;
  }
  return out;
}

// the grey axis of the LUT, display-LINEAR (the value CustomToneMapping returns): n values, for the inverse
export function lookDiagonal(data, n) {
  const d = new Float32Array(n);
  for (let i = 0; i < n; i++) d[i] = srgbDecode(data[(i + n * (i + n * i)) * 4 + 1] / 255);
  return d;
}
// display-linear -> scene linear (before exposure) along the grey axis, per channel (ssr.js history): exact for a
// per-channel transform (Standard), the neutral axis's inverse for the others; past the top node it clips like ACES
export function lookInverse(diag, y, sh = SHAPER) {
  const n = diag.length;
  if (y <= diag[0]) return shaperDecode(0, sh);
  for (let i = 0; i < n - 1; i++) {
    if (y <= diag[i + 1] && diag[i + 1] > diag[i]) return shaperDecode((i + (y - diag[i]) / (diag[i + 1] - diag[i])) / (n - 1), sh);
  }
  let top = n - 1;
  while (top > 0 && diag[top - 1] >= diag[n - 1]) top--;                 // the first node at white (Standard: 1.0)
  return shaperDecode(top / (n - 1), sh);
}

const f = x => (Number.isInteger(x) ? x.toFixed(1) : String(x));
// the GLSL that replaces three's empty CustomToneMapping (tonemapping_pars_fragment comes before colorspace_pars in
// three's prefix, so the sRGB decode is written here)
export function lookChunk(n, sh = SHAPER) {
  return /* glsl */`uniform highp sampler3D wsLookLut;
vec3 CustomToneMapping( vec3 color ) {
	color *= toneMappingExposure;
	vec3 t = clamp( ( log2( max( color, vec3( ${2 ** sh.lo} ) ) ) - ${f(sh.lo)} ) / ${f(sh.hi - sh.lo)}, 0.0, 1.0 );
	vec3 d = texture( wsLookLut, t * ${f((n - 1) / n)} + ${f(0.5 / n)} ).rgb;
	return mix( pow( d * 0.9478672986 + vec3( 0.0521327014 ), vec3( 2.4 ) ), d * 0.0773993808, vec3( lessThanEqual( d, vec3( 0.04045 ) ) ) );
}`;
}
const EMPTY = 'vec3 CustomToneMapping( vec3 color ) { return color; }';

// fetch scene/look.json + the LUT; null when the export has none (Twinmotion, Unreal, an export from before L1)
export async function loadLook(THREE, base = 'scene/') {
  let json;
  try {
    const r = await fetch(base + 'look.json');
    if (!r.ok) return null;
    json = await r.json();
  } catch { return null; }
  const n = json.lut && json.lut.size;
  if (!n || json.lut.encoding !== 'srgb8') { console.warn('[webship] look.json without a usable LUT: ACES', json.lut); return null; }
  const blob = await (await fetch(base + json.lut.file)).blob();
  // no colour conversion, no premultiplication: the bytes are the LUT's
  const bmp = await createImageBitmap(blob, { colorSpaceConversion: 'none', premultiplyAlpha: 'none' });
  const cv = typeof OffscreenCanvas === 'function' ? new OffscreenCanvas(bmp.width, bmp.height) : Object.assign(document.createElement('canvas'), { width: bmp.width, height: bmp.height });
  const g = cv.getContext('2d', { willReadFrequently: true });
  g.drawImage(bmp, 0, 0);
  if (bmp.width !== n * n || bmp.height !== n) throw new Error(`look LUT ${bmp.width}x${bmp.height}, expected ${n * n}x${n}`);
  const data = lutData(g.getImageData(0, 0, bmp.width, bmp.height).data, n);
  return { json, n, data, shaper: json.lut.shaper || SHAPER, diag: lookDiagonal(data, n), texture: makeLutTexture(THREE, data, n) };
}

export function makeLutTexture(THREE, data, n) {
  const t = new THREE.Data3DTexture(data, n, n, n);
  t.format = THREE.RGBAFormat;
  t.type = THREE.UnsignedByteType;
  t.minFilter = t.magFilter = THREE.LinearFilter;
  t.wrapS = t.wrapT = t.wrapR = THREE.ClampToEdgeWrapping;
  t.generateMipmaps = false;
  t.unpackAlignment = 1;
  t.colorSpace = THREE.NoColorSpace;
  t.needsUpdate = true;
  t.clone = () => t;                                   // ShaderLib uniforms are cloned per material: keep ONE texture
  return t;
}

// CustomToneMapping = the look, for every program compiled from now on. Returns the tone mapping constant to use.
export function installLook(THREE, look) {
  const chunk = THREE.ShaderChunk.tonemapping_pars_fragment;
  if (!chunk.includes(EMPTY)) throw new Error('three.js tonemapping_pars_fragment changed: CustomToneMapping not found');
  THREE.ShaderChunk.tonemapping_pars_fragment = chunk.replace(EMPTY, lookChunk(look.n, look.shaper));
  LOOK_UNIFORMS.wsLookLut.value = look.texture;
  for (const k of Object.keys(THREE.ShaderLib)) {
    const s = THREE.ShaderLib[k];
    if (s && s.uniforms) s.uniforms.wsLookLut = { value: look.texture };
  }
  return THREE.CustomToneMapping;
}

// the WebGPU path (post.js): the same chain in TSL on the pipeline's output. tsl = the 'three/tsl' module, exposure a
// node (toneMappingExposure); returns a function colour node -> display-linear colour node
export function lookNode(tsl, look, exposure) {
  const { texture3D, vec3, log2, max, clamp, float, sRGBTransferEOTF } = tsl;
  const n = look.n, sh = look.shaper;
  return color => {
    const c = max(color.mul(exposure), vec3(2 ** sh.lo));
    const t = clamp(log2(c).sub(float(sh.lo)).div(float(sh.hi - sh.lo)), 0, 1);
    return sRGBTransferEOTF(texture3D(look.texture, t.mul((n - 1) / n).add(0.5 / n)).rgb);
  };
}
