// Screen-space reflections on the desktop WebGL path (?ssr=0|1, ?ssrq=half|full). Docs/THREE_VIEWER.md, section 8.
//
// Forward, not deferred: the march runs INSIDE each reflective material's fragment shader, where the probe reflection
// already is (lightmap.js: the specular-occlusion chunk adds `iblRadiance` to three's `radiance`). There the shader knows
// its own shading normal, roughness, F0 / metalness and Fresnel: three's RE_IndirectSpecular then applies the BRDF to
// whatever ends up in `radiance`. So the reflection REPLACES the probe's radiance where the ray hits (mixed by the hit's
// confidence) and the probe stays the base where it misses; a lightmapped material's baked diffuse is untouched and
// nothing is counted twice. No G-buffer, no MRT: the only extra input is the previous frame.
//
// The previous frame: the scene is drawn into an offscreen MSAA half-float target with a depth texture, then one
// full-screen pass copies it into a HISTORY texture (rgb = the lit colour in linear HDR, a = the linear view depth in
// metres; full or half resolution, with mipmaps for the rough blur) and a second one copies it to the canvas.
// The offscreen target holds what the canvas would: every material tone maps and sRGB-encodes as it does for the canvas
// (the target is flagged as three's XR target, the one kind of render target three tone maps into), so the MSAA resolve
// averages display values exactly as the canvas's did. Resolved in linear HDR instead, a palm frond against the bright
// sky lost its anti-aliasing (the sky's HDR samples win every edge pixel). The history pass undoes the sRGB curve, the
// ACES fit and the exposure (acesInverse below) to get the linear light back; past the curve's white (about 6 stops over
// middle grey) it is clipped, which only dims the reflection of a light source.
// The march is done in the HISTORY camera's screen space: the ray starts at the fragment's world position and is
// projected with the history's own view / projection, so a moving camera needs no motion vectors (a static scene
// reprojects exactly; moving objects lag one frame).
//
// No TAA exists on this path, so nothing is jittered: a fixed march (even screen-space steps + a bisection), the rough
// blur from the history's mip chain along the reflection cone. Off by default on the Quest (stereo: twice the cost, and
// the probes are the reflections there); in any WebXR session the uniform is 0 (the march is skipped).
import * as THREE from 'three';

// ---- switches (pure; tests/ssr.test.mjs)
// param = ?ssr, q = ?ssrq, tier = the device's tier (grass_thin.js foliageTier: a headset / phone / software renderer =
// quest, a desktop GPU = hd), webgpu = the ?post= path (its own SSR in post.js). -> { on, half, why }
export function ssrOptions(param, q, { tier = 'hd', webgpu = false } = {}) {
  const half = q === 'half';
  if (webgpu) return { on: false, half, why: 'WebGPU path (?post=): its own SSR' };
  if (param === '0') return { on: false, half, why: '?ssr=0' };
  if (param === '1') return { on: true, half, why: '?ssr=1' };
  if (tier === 'quest') return { on: false, half, why: 'Quest tier: the probes only' };
  return { on: true, half, why: 'desktop tier' };
}

// ---- the march's numbers (one place: the GLSL defines below are built from them). The ray (at most `len` metres, cut
// at the history camera's near plane and at the screen's edge) is walked in the history's SCREEN space, `steps` even
// steps from the fragment to its end (depth interpolated perspective-correctly, as 1 / w), then refined by bisection.
// A view-space march with growing steps left stair-step streaks on a glass wall seen at grazing incidence (each row of
// rays reached the floor at the same coarse step).
// The step count follows the ray's length on screen (one step per `stride` pixels, at least `minSteps`, at most `steps`),
// and the first step starts at a per-pixel fraction of a step (interleaved gradient noise of the pixel: stable, no
// temporal noise): with even steps from 0, neighbouring rays sampled the scene at the same depths, so a whole band of
// them found the same blade or edge (the blocky bands and rectangular smears of the 2026-12-12 glass-wall shot).
export const SSR_MARCH = {
  full: { steps: 64, minSteps: 12, stride: 6, refine: 6, len: 30 },
  half: { steps: 32, minSteps: 8, stride: 6, refine: 5, len: 30 },
};
// the step count of a ray `lengthPx` long on screen (the GLSL is the same arithmetic)
export function marchSteps(lengthPx, m = SSR_MARCH.full) {
  return Math.max(m.minSteps, Math.min(m.steps, Math.ceil(lengthPx / m.stride)));
}
// interleaved gradient noise (Jimenez 2014) of a pixel centre: (0, 1), stable per pixel
export const ign = (x, y) => { const fr = v => v - Math.floor(v); return fr(52.9829189 * fr(0.06711056 * x + 0.00583715 * y)); };
// confidence of what the bisection found, from how far the ray's depth still is from the scene's front at the hit
// (relative to the thickness): a hit the bisection could not pin down (a ray grazing past a blade) fades out
export const SSR_PRECISION = [0.25, 1];
export const precisionFade = (gap, thick) => 1 - smoothstep(SSR_PRECISION[0], SSR_PRECISION[1], Math.abs(gap) / thick);
// a depth edge or a blade at the hit: the second difference of 1 / depth (linear on screen for a plane: 0 on any flat
// surface, however slanted) relative to 1 / depth, the larger of x and y. A hit next to a silhouette or in a grass field
// fades instead of ending hard against the probe.
export const SSR_EDGE_DEPTH = [0.03, 0.25];
export function planarity(dl, d0, dr, dd, du) {
  const i0 = 1 / d0, cx = Math.abs(1 / dl + 1 / dr - 2 * i0), cy = Math.abs(1 / dd + 1 / du - 2 * i0);
  return Math.max(cx, cy) / i0;
}
export const edgeDepthFade = c => 1 - smoothstep(SSR_EDGE_DEPTH[0], SSR_EDGE_DEPTH[1], c);
// a hit only a few pixels from where the ray left the surface: the history cannot tell the surface's own neighbour (a
// frame bar beside a pane, a curved roof) from what it reflects, which drew thin hard arcs along Serre's roof bars
export const SSR_NEAR_PX = [2, 10];
export const nearFade = px => smoothstep(SSR_NEAR_PX[0], SSR_NEAR_PX[1], px);
export const SSR_ROUGH = [0.3, 0.6];        // full below 0.3, faded out at 0.6 (above: the probe alone, the march skipped)
export const SSR_EDGE = 0.08;               // fade over the last 8 % of the screen
export const SSR_FACING = [0.15, 0.6];      // rays toward the camera (view z > 0): what they hit is behind the history's view
export const SSR_GRAZE_LOD_BIAS = 1.5;      // the foreshortening mip: log2(1 / N.V) - this (0 above N.V = 0.35)

const sat = x => Math.min(1, Math.max(0, x));
export const smoothstep = (a, b, x) => { const t = sat((x - a) / (b - a)); return t * t * (3 - 2 * t); };
// JS twins of the GLSL weights (the same arithmetic)
export const roughFade = (r, range = SSR_ROUGH) => 1 - smoothstep(range[0], range[1], r);
// On a surface whose probe is a Cycles panorama (L5) the probe is already the path-traced room, lamps and glossy
// bounces included, while the screen SSR reads is the viewer's own frame (lightmaps, no chrome in what it reflects): on
// the Classroom SSR pulled the desk tops 0.14 stop under the panorama and further from Cycles (SSIM 0.803 -> 0.782). There
// SSR keeps the near-mirrors only, where the panorama's parallax error shows: full below 0.1, gone at 0.25 (measured,
// PLAN_BLENDER_BAKE L5). ?ssrbaked=<r0>,<r1> overrides; ?ssrbaked=0.3,0.6 = as any other surface.
export const SSR_ROUGH_BAKED = [0.1, 0.25];
export function ssrRoughParam(v, def = SSR_ROUGH_BAKED) {
  const a = String(v ?? '').split(',').map(Number);
  return a.length === 2 && a.every(Number.isFinite) && a[0] >= 0 && a[1] > a[0] ? a : def;
}
export const edgeFade = (u, v) => smoothstep(0, SSR_EDGE, Math.min(u, v, 1 - u, 1 - v));
export const facingFade = dz => 1 - smoothstep(SSR_FACING[0], SSR_FACING[1], dz);
export const distanceFade = (t, len) => 1 - smoothstep(0.6 * len, len, t);
// a surface is assumed this deep behind its front (metres): a thin pole does not smear a streak behind it
export const thickness = sceneDepth => 0.04 + 0.01 * sceneDepth;
// the hit test of one step: the ray's depth went from z0 to z1 (metres along the view), the scene's front is at sz:
// the ray crossed behind it within the thickness
export function crosses(z0, z1, sz) {
  const lo = Math.min(z0, z1), hi = Math.max(z0, z1);
  return hi >= sz && lo <= sz + thickness(sz);
}
// confidence of a hit (0 = the probe, 1 = the reflection), the product of the fades
export function hitConfidence({ hit, u, v, t, len, dz, rough }) {
  if (!hit) return 0;
  return edgeFade(u, v) * distanceFade(t, len) * facingFade(dz) * roughFade(rough);
}
// the blend that replaces the probe: what goes into three's `radiance` (the probe already specular-occluded)
export const blendRadiance = (probe, ssr, conf) => probe.map((p, i) => p + (ssr[i] - p) * conf);
// the mip level of the history along the reflection cone (a GGX lobe of width ~ roughness^2): cone diameter in pixels
export function coneLod(rough, t, rayDepth, projY, heightPx, maxLod, ndv = 1) {
  const px = rough * rough * 2 * t / Math.max(rayDepth, 1e-3) * projY * 0.5 * heightPx;
  return Math.min(maxLod, Math.max(0, Math.log2(1 + px), Math.log2(1 / Math.max(ndv, 0.04)) - SSR_GRAZE_LOD_BIAS));
}
// the segment's end parameter (0..1) where the screen-space ray p0 + s (p1 - p0) leaves [0, w] x [0, h]
export function screenClip([x0, y0], [x1, y1], w, h) {
  const ex = (d, p, size) => (d > 0 ? (size - p) / d : d < 0 ? -p / d : Infinity);
  return Math.max(0, Math.min(1, ex(x1 - x0, x0, w), ex(y1 - y0, y0, h)));
}
// three's perspective depth (0..1) -> view distance along -z, as packing.glsl's perspectiveDepthToViewZ (negated)
export const linearDepth = (d, near, far) => (near * far) / ((far - near) * d - far) * -1;

const f = x => { const s = String(x); return s.includes('.') || s.includes('e') ? s : s + '.0'; };
// rough = the roughness range of the fade ([full below, gone at]): SSR_ROUGH, or SSR_ROUGH_BAKED on a surface whose probe
// is a Cycles panorama (lightmap.js; Docs/PLAN_BLENDER_BAKE.md L5(d))
export function ssrDefines(half, rough = SSR_ROUGH) {
  const m = half ? SSR_MARCH.half : SSR_MARCH.full;
  return { WS_SSR: '', WS_SSR_STEPS: String(m.steps), WS_SSR_MIN_STEPS: String(m.minSteps), WS_SSR_STRIDE: f(m.stride),
    WS_SSR_REFINE: String(m.refine), WS_SSR_LEN: f(m.len), WS_SSR_R0: f(rough[0]), WS_SSR_R1: f(rough[1]) };
}

// the shared uniforms (every SSR material binds these objects: the pipeline updates them once per frame)
export const SSR_U = {
  uWsSsrOn: { value: 0 },
  uWsSsrHist: { value: null },
  uWsSsrView: { value: new THREE.Matrix4() },
  uWsSsrProj: { value: new THREE.Matrix4() },
  uWsSsrSize: { value: new THREE.Vector2(1, 1) },
  uWsSsrMaxLod: { value: 0 },
};
export const SSR_OPTS = { on: false, half: false, roughBaked: SSR_ROUGH_BAKED };
SSR_U.uWsSsrHist.value = new THREE.DataTexture(new Uint16Array([0, 0, 0, 0x7bff]), 1, 1, THREE.RGBAFormat, THREE.HalfFloatType);
SSR_U.uWsSsrHist.value.needsUpdate = true;

// which lit materials march: those that reflect a probe and can be smooth. Foliage never (alpha-tested cards, the most
// fragments of a plant scene, roughness >= 0.37 and leafy: the probe is enough).
export const ssrWanted = ({ on, foliage }) => !!on && !foliage;

// declarations (after three's <common>): the trace returns rgb = the reflected radiance, a = the confidence
export const SSR_PARS_GLSL = /* glsl */`
uniform float uWsSsrOn;
uniform sampler2D uWsSsrHist;
uniform mat4 uWsSsrView;
uniform mat4 uWsSsrProj;
uniform vec2 uWsSsrSize;
uniform float uWsSsrMaxLod;
vec4 wsSsrTrace( vec3 wsP, vec3 wsR, float rough, float ndv ) {
	vec3 o = ( uWsSsrView * vec4( wsP, 1.0 ) ).xyz;
	vec3 d = normalize( mat3( uWsSsrView ) * wsR );
	float facing = 1.0 - smoothstep( ${SSR_FACING[0]}, ${SSR_FACING[1]}, d.z );
	if ( facing <= 0.0 || - o.z < 0.05 ) return vec4( 0.0 );
	o += d * ( 0.02 + 0.002 * ( - o.z ) );          // off the surface: no self hit
	float len = WS_SSR_LEN;
	if ( o.z + d.z * len > - 0.05 ) len = ( - 0.05 - o.z ) / d.z;   // cut at the history camera's near plane
	vec4 h0 = uWsSsrProj * vec4( o, 1.0 ), h1 = uWsSsrProj * vec4( o + d * len, 1.0 );
	float k0 = 1.0 / h0.w, k1 = 1.0 / h1.w;
	vec2 p0 = ( h0.xy * k0 * 0.5 + 0.5 ) * uWsSsrSize, p1 = ( h1.xy * k1 * 0.5 + 0.5 ) * uWsSsrSize;
	float z0 = o.z * k0, z1 = ( o.z + d.z * len ) * k1;            // view z / w: linear in screen space
	// cut at the screen's edge
	vec2 dp = p1 - p0;
	float ex = dp.x > 0.0 ? ( uWsSsrSize.x - p0.x ) / dp.x : dp.x < 0.0 ? - p0.x / dp.x : 1e9;
	float ey = dp.y > 0.0 ? ( uWsSsrSize.y - p0.y ) / dp.y : dp.y < 0.0 ? - p0.y / dp.y : 1e9;
	float sEnd = clamp( min( ex, ey ), 0.0, 1.0 );
	if ( sEnd <= 0.0 ) return vec4( 0.0 );
	float n = clamp( ceil( sEnd * length( dp ) / WS_SSR_STRIDE ), float( WS_SSR_MIN_STEPS ), float( WS_SSR_STEPS ) );
	float jit = fract( 52.9829189 * fract( dot( gl_FragCoord.xy, vec2( 0.06711056, 0.00583715 ) ) ) );
	float sPrev = 0.0, zPrev = - o.z, sHit = - 1.0;
	for ( int i = 1; i <= WS_SSR_STEPS; i ++ ) {
		if ( float( i ) > n ) break;
		float s = sEnd * ( float( i ) - 1.0 + max( jit, 0.05 ) ) / n;
		vec2 p = mix( p0, p1, s );
		float rz = - mix( z0, z1, s ) / mix( k0, k1, s );            // the ray's depth there (metres)
		float sd = texelFetch( uWsSsrHist, ivec2( clamp( p, vec2( 0.0 ), uWsSsrSize - 1.0 ) ), 0 ).a;
		if ( max( zPrev, rz ) >= sd && min( zPrev, rz ) <= sd + 0.04 + 0.01 * sd ) { sHit = s; break; }
		sPrev = s; zPrev = rz;
	}
	if ( sHit < 0.0 ) return vec4( 0.0 );
	// bisection between the last step in front and the hit
	float lo = sPrev, hi = sHit;
	for ( int i = 0; i < WS_SSR_REFINE; i ++ ) {
		float mid = 0.5 * ( lo + hi );
		vec2 p = mix( p0, p1, mid );
		float rz = - mix( z0, z1, mid ) / mix( k0, k1, mid );
		float sd = texelFetch( uWsSsrHist, ivec2( clamp( p, vec2( 0.0 ), uWsSsrSize - 1.0 ) ), 0 ).a;
		if ( rz >= sd ) hi = mid; else lo = mid;
	}
	vec2 uv = mix( p0, p1, hi ) / uWsSsrSize;
	float rzh = - mix( z0, z1, hi ) / mix( k0, k1, hi );
	float t = ( rzh + o.z ) / max( - d.z, 1e-4 );                    // metres along the ray (view z grows by -d.z per metre)
	t = abs( d.z ) > 1e-3 ? t : len * hi;
	// how sure the hit is: the depth gap the bisection left, and a depth edge / blade around it (the second difference of
	// 1 / depth: 0 on any plane), so a hit ends softly against the probe instead of at one pixel
	vec2 ph = clamp( mix( p0, p1, hi ), vec2( 2.0 ), uWsSsrSize - 3.0 );
	float d0 = texelFetch( uWsSsrHist, ivec2( ph ), 0 ).a;
	float thick = 0.04 + 0.01 * d0;
	float prec = 1.0 - smoothstep( ${f(SSR_PRECISION[0])}, ${f(SSR_PRECISION[1])}, abs( rzh - d0 ) / thick );
	float i0 = 1.0 / d0;
	float cx = abs( 1.0 / texelFetch( uWsSsrHist, ivec2( ph ) - ivec2( 2, 0 ), 0 ).a + 1.0 / texelFetch( uWsSsrHist, ivec2( ph ) + ivec2( 2, 0 ), 0 ).a - 2.0 * i0 );
	float cy = abs( 1.0 / texelFetch( uWsSsrHist, ivec2( ph ) - ivec2( 0, 2 ), 0 ).a + 1.0 / texelFetch( uWsSsrHist, ivec2( ph ) + ivec2( 0, 2 ), 0 ).a - 2.0 * i0 );
	float flat_ = 1.0 - smoothstep( ${f(SSR_EDGE_DEPTH[0])}, ${f(SSR_EDGE_DEPTH[1])}, max( cx, cy ) / i0 );
	vec2 e = min( uv, 1.0 - uv );
	float nearPx = smoothstep( ${f(SSR_NEAR_PX[0])}, ${f(SSR_NEAR_PX[1])}, hi * length( dp ) );
	float conf = prec * flat_ * nearPx * facing * smoothstep( 0.0, ${SSR_EDGE}, min( e.x, e.y ) ) * ( 1.0 - smoothstep( 0.6 * WS_SSR_LEN, WS_SSR_LEN, t ) )
		* ( 1.0 - smoothstep( WS_SSR_R0, WS_SSR_R1, rough ) );
	float px = rough * rough * 2.0 * t / max( rzh, 1e-3 ) * uWsSsrProj[ 1 ][ 1 ] * 0.5 * uWsSsrSize.y;
	// + the reflector's own foreshortening: at grazing one pixel of the surface spans a long strip of it, whose rays fan
	// out over many history pixels; one sample of them aliased into streaks along a glass wall (blurred instead)
	float lod = min( uWsSsrMaxLod, max( log2( 1.0 + px ), log2( 1.0 / max( ndv, 0.04 ) ) - ${SSR_GRAZE_LOD_BIAS} ) );
	return vec4( textureLod( uWsSsrHist, uv, lod ).rgb, conf );
}
`;
// the probe line of lightmap_decode.js SPEC_OCC_GLSL, and what replaces it in an SSR material
export const SPEC_OCC_LINE = 'radiance += iblRadiance * saturate( 1.0 - uWsSoK * ( 1.0 - soVal ) );';
export const SSR_APPLY_GLSL = /* glsl */`
		vec3 wsProbeSpec = iblRadiance * saturate( 1.0 - uWsSoK * ( 1.0 - soVal ) );
		if ( uWsSsrOn > 0.5 && material.roughness < WS_SSR_R1 ) {
			vec3 wsRv = normalize( mix( reflect( - geometryViewDir, geometryNormal ), geometryNormal, pow4( material.roughness ) ) );
			vec4 wsS = wsSsrTrace( vWsPos, inverseTransformDirection( wsRv, viewMatrix ), material.roughness, saturate( dot( geometryNormal, geometryViewDir ) ) );
			wsProbeSpec = mix( wsProbeSpec, wsS.rgb, wsS.a );
		}
		radiance += wsProbeSpec;
`;
// the material patch: (fragment shader text after lightmap.js' substitutions) -> with the march. Throws when the probe
// line is not there exactly once (three or lightmap_decode.js changed).
export function patchSsr(fragmentShader) {
  if (fragmentShader.split(SPEC_OCC_LINE).length !== 2) throw new Error('ssr.js: the specular-occlusion line changed: update ssr.js');
  return fragmentShader.replace('#include <common>', '#include <common>\n' + SSR_PARS_GLSL).replace(SPEC_OCC_LINE, SSR_APPLY_GLSL);
}

// ---- the pipeline (browser)
const QUAD_VERT = /* glsl */`
varying vec2 vUv;
void main() { vUv = uv; gl_Position = vec4( position.xy, 0.0, 1.0 ); }
`;
// three's ACESFilmicToneMapping (tonemapping_pars_fragment), inverted: display value (linear, before the sRGB curve)
// -> scene linear. Per channel the RRT + ODT fit is a ratio of two quadratics, so its inverse is the positive root of
// (1 - 0.983729 y) v^2 + (0.0245786 - 0.432951 y) v - (0.000090537 + 0.238081 y) = 0. JS twin for the tests.
export const ACES_IN = [[0.59719, 0.07600, 0.02840], [0.35458, 0.90834, 0.13383], [0.04823, 0.01566, 0.83777]];   // columns (GLSL order)
export const ACES_OUT = [[1.60475, -0.10208, -0.00327], [-0.53108, 1.10813, -0.07276], [-0.07367, -0.00605, 1.07602]];
export const ACES_Y_MAX = 0.999;
const mulCols = (m, v) => [0, 1, 2].map(r => m[0][r] * v[0] + m[1][r] * v[1] + m[2][r] * v[2]);
const fit = v => (v * (v + 0.0245786) - 0.000090537) / (v * (0.983729 * v + 0.4329510) + 0.238081);
const fitInv = y => {
  y = Math.min(ACES_Y_MAX, Math.max(0, y));
  const a = 1 - 0.983729 * y, b = 0.0245786 - 0.432951 * y, c = -(0.000090537 + 0.238081 * y);
  return (-b + Math.sqrt(b * b - 4 * a * c)) / (2 * a);
};
function inv3(m) {   // columns in, columns out
  const [a, b, c] = m, det = a[0] * (b[1] * c[2] - c[1] * b[2]) - b[0] * (a[1] * c[2] - c[1] * a[2]) + c[0] * (a[1] * b[2] - b[1] * a[2]);
  const r = [[b[1] * c[2] - c[1] * b[2], c[1] * a[2] - a[1] * c[2], a[1] * b[2] - b[1] * a[2]],
    [c[0] * b[2] - b[0] * c[2], a[0] * c[2] - c[0] * a[2], b[0] * a[2] - a[0] * b[2]],
    [b[0] * c[1] - c[0] * b[1], c[0] * a[1] - a[0] * c[1], a[0] * b[1] - b[0] * a[1]]];
  return r.map(col => col.map(x => x / det));
}
export function acesForward(rgb, exposure) {
  const v = mulCols(ACES_IN, rgb.map(x => x * exposure / 0.6)).map(fit);
  return mulCols(ACES_OUT, v).map(x => Math.min(1, Math.max(0, x)));
}
export function acesInverse(rgb, exposure) {
  const v = mulCols(inv3(ACES_OUT), rgb).map(fitInv);
  return mulCols(inv3(ACES_IN), v).map(x => Math.max(0, x) * 0.6 / exposure);
}
const glMat = m => `mat3( ${m.map(c => `vec3( ${c.map(x => x.toFixed(8)).join(', ')} )`).join(', ')} )`;
// the Blender look's inverse (look.js lookInverse): per channel along the LUT's grey axis (display-linear nodes, the
// value CustomToneMapping returns) back to the shaper, then to scene linear / exposure. Exact for Standard (a
// per-channel curve); for Filmic / AgX the neutral axis's inverse, like the ACES one above. '' without a look.
function lookInverseGlsl(look) {
  if (!look) return 'vec3 wsLookInverse( vec3 y ) { return y / uExposure; }';
  const n = look.n, sh = look.shaper, d = Array.from(look.diag);
  let top = n - 1;
  while (top > 0 && d[top - 1] >= d[n - 1]) top--;
  return /* glsl */`const float WS_LOOK_DIAG[ ${n} ] = float[ ${n} ]( ${d.map(x => x.toFixed(7)).join(', ')} );
float wsLookInv1( float y ) {
	float k = ${top}.0;
	if ( y <= WS_LOOK_DIAG[ 0 ] ) k = 0.0;
	else for ( int i = 0; i < ${n - 1}; i ++ ) {
		float a = WS_LOOK_DIAG[ i ], b = WS_LOOK_DIAG[ i + 1 ];
		if ( y <= b && b > a ) { k = float( i ) + ( y - a ) / ( b - a ); break; }
	}
	return exp2( ${sh.lo.toFixed(1)} + k / ${(n - 1).toFixed(1)} * ${(sh.hi - sh.lo).toFixed(1)} );
}
vec3 wsLookInverse( vec3 y ) { return vec3( wsLookInv1( y.r ), wsLookInv1( y.g ), wsLookInv1( y.b ) ) / uExposure; }`;
}
// history: the lit colour back in linear HDR + the linear depth (metres along -z; the sky = far). uTone: 1 = the canvas
// look is ACES (the lit view), 2 = the Blender look (look.js), 0 = none (the collision view)
const histFrag = look => /* glsl */`
#include <packing>
uniform sampler2D tColor;
uniform sampler2D tDepth;
uniform float uNear;
uniform float uFar;
uniform float uExposure;
uniform float uTone;
varying vec2 vUv;
vec3 wsAcesInverse( vec3 y ) {
	vec3 c = ${glMat(inv3(ACES_OUT))} * y;
	c = clamp( c, 0.0, ${ACES_Y_MAX} );
	vec3 a = 1.0 - 0.983729 * c, b = 0.0245786 - 0.432951 * c, k = - ( 0.000090537 + 0.238081 * c );
	vec3 v = ( - b + sqrt( b * b - 4.0 * a * k ) ) / ( 2.0 * a );
	return max( ${glMat(inv3(ACES_IN))} * v, 0.0 ) * 0.6 / uExposure;
}
${lookInverseGlsl(look)}
void main() {
	float d = texture2D( tDepth, vUv ).x;
	float z = - perspectiveDepthToViewZ( d, uNear, uFar );
	vec3 disp = sRGBTransferEOTF( vec4( texture2D( tColor, vUv ).rgb, 1.0 ) ).rgb;
	vec3 lin = uTone > 1.5 ? wsLookInverse( disp ) : uTone > 0.5 ? wsAcesInverse( disp ) : disp;
	gl_FragColor = vec4( lin, min( z, 60000.0 ) );
}
`;
// to the canvas: a copy (the target already holds the canvas's values: tone mapped, sRGB)
const OUT_FRAG = /* glsl */`
uniform sampler2D tColor;
varying vec2 vUv;
void main() { gl_FragColor = texture2D( tColor, vUv ); }
`;

// renderer, scene, camera: the live ones. half: the history at half resolution (the march reads 4x fewer texels).
// look: look.js's loaded look (a Blender scene), so the history undoes the Blender look instead of ACES.
// Returns { render(), withOn(fn), dispose(), stats }
export function createSSR({ renderer, scene, camera, half = false, look = null }) {
  const quadCam = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
  const quad = new THREE.Mesh(new THREE.PlaneGeometry(2, 2));
  quad.frustumCulled = false;
  const quadScene = new THREE.Scene();
  quadScene.add(quad);
  const histMat = new THREE.ShaderMaterial({ vertexShader: QUAD_VERT, fragmentShader: histFrag(look), depthTest: false, depthWrite: false, toneMapped: false,
    uniforms: { tColor: { value: null }, tDepth: { value: null }, uNear: { value: 0.05 }, uFar: { value: 2000 }, uExposure: { value: 1 }, uTone: { value: 1 } } });
  const outMat = new THREE.ShaderMaterial({ vertexShader: QUAD_VERT, fragmentShader: OUT_FRAG, depthTest: false, depthWrite: false, toneMapped: false,
    uniforms: { tColor: { value: null } } });
  const samples = Math.min(4, renderer.capabilities.maxSamples || 4);
  let sceneRT = null, histRT = null, valid = false;
  const size = new THREE.Vector2();
  const stats = { w: 0, h: 0, hw: 0, hh: 0, samples, half };

  function ensure() {
    renderer.getDrawingBufferSize(size);
    const w = Math.max(1, size.x), h = Math.max(1, size.y);
    if (sceneRT && sceneRT.width === w && sceneRT.height === h) return;
    if (sceneRT) { sceneRT.dispose(); sceneRT.depthTexture.dispose(); histRT.dispose(); }
    sceneRT = new THREE.WebGLRenderTarget(w, h, { type: THREE.HalfFloatType, samples, depthBuffer: true,
      depthTexture: new THREE.DepthTexture(w, h, THREE.UnsignedIntType) });
    sceneRT.texture.name = 'ws-ssr-scene';
    // three tone maps + encodes into the canvas and into its XR targets only (WebGLPrograms, WebGLRenderer's clear
    // colour, r186): this target takes the canvas's path. Internal format stays RGBA16F (half float has no sRGB form).
    sceneRT.isXRRenderTarget = true;
    sceneRT.texture.colorSpace = THREE.SRGBColorSpace;
    const hw = half ? Math.max(1, Math.ceil(w / 2)) : w, hh = half ? Math.max(1, Math.ceil(h / 2)) : h;
    histRT = new THREE.WebGLRenderTarget(hw, hh, { type: THREE.HalfFloatType, depthBuffer: false, generateMipmaps: true,
      minFilter: THREE.LinearMipmapLinearFilter, magFilter: THREE.LinearFilter });
    histRT.texture.name = 'ws-ssr-history';
    Object.assign(stats, { w, h, hw, hh });
    SSR_U.uWsSsrSize.value.set(hw, hh);
    SSR_U.uWsSsrMaxLod.value = Math.max(0, Math.min(6, Math.floor(Math.log2(Math.max(hw, hh))) - 2));
    valid = false;                                          // the history was of another size
  }

  function blit(mat, target) {
    quad.material = mat;
    renderer.setRenderTarget(target);
    renderer.render(quadScene, quadCam);
  }

  // one frame: the scene (marching against the last frame's history), the new history, the canvas
  function render() {
    ensure();
    const prevAutoClear = renderer.autoClear;
    SSR_U.uWsSsrHist.value = histRT.texture;
    SSR_U.uWsSsrOn.value = valid ? 1 : 0;
    renderer.setRenderTarget(sceneRT);
    renderer.render(scene, camera);
    const ri = renderer.info.render, seen = { calls: ri.calls, triangles: ri.triangles, points: ri.points, lines: ri.lines };
    SSR_U.uWsSsrOn.value = 0;                               // every other render (probes, exposure, mirrors' own) sees none
    histMat.uniforms.tColor.value = sceneRT.texture;
    histMat.uniforms.tDepth.value = sceneRT.depthTexture;
    histMat.uniforms.uNear.value = camera.near;
    histMat.uniforms.uFar.value = camera.far;
    histMat.uniforms.uExposure.value = renderer.toneMappingExposure;
    histMat.uniforms.uTone.value = renderer.toneMapping === THREE.ACESFilmicToneMapping ? 1
      : renderer.toneMapping === THREE.CustomToneMapping && look ? 2 : 0;
    renderer.autoClear = false;
    blit(histMat, histRT);
    // the history's camera: the one this frame was drawn with
    SSR_U.uWsSsrView.value.copy(camera.matrixWorldInverse);
    SSR_U.uWsSsrProj.value.copy(camera.projectionMatrix);
    valid = true;
    outMat.uniforms.tColor.value = sceneRT.texture;
    blit(outMat, null);
    renderer.autoClear = prevAutoClear;
    Object.assign(renderer.info.render, seen);              // the HUD / shots count the scene's draws, not the two quads
  }
  // a render made outside the loop with the live pose (photo mode): the march on, against the last history
  function withOn(fn) {
    if (!valid) return fn();
    SSR_U.uWsSsrHist.value = histRT.texture;
    SSR_U.uWsSsrOn.value = 1;
    try { return fn(); } finally { SSR_U.uWsSsrOn.value = 0; }
  }
  function invalidate() { valid = false; }
  function dispose() {
    if (sceneRT) { sceneRT.dispose(); sceneRT.depthTexture.dispose(); histRT.dispose(); }
    histMat.dispose(); outMat.dispose(); quad.geometry.dispose();
  }
  return { render, withOn, invalidate, dispose, stats };
}
