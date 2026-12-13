// Bicubic (cubic B-spline) lightmap sampling (Docs/PLAN_BLENDER_BAKE.md 6e item 2, L2): a bilinear lightmap shows its
// texel grid as diamond / staircase shapes on small, texel-starved props; a cubic B-spline over the same texels is smooth
// (C2) at the cost of 4 bilinear taps instead of 1 (the standard fast filter: Sigg & Hadwiger, GPU Gems 2 ch. 20; what
// Unity 6 URP offers for lightmaps). The B-spline's weights are all positive, so a sample is a convex mix of texels,
// as bilinear's: the HQ format's split LogL (lm0.a + lm1.a / 255) and the sqrt UVW mix exactly as bilinear mixes them.
//
// Taps are CLAMPED TO THE TILE (decided over raising the UV margins to 3 texels): a tap centre never leaves
// [bias - 0.5 texel, bias + scale + 0.5 texel] = the texel centres of the tile's padded square (one padding texel a side,
// Lightmass' bPadMappings and the Cycles bake's PAD), so nothing is read from the next placement's tile, at no layout
// cost. Inside a tile the footprint can reach 2 texels past a chart's edge, but the B-spline weight there is at most
// 1/48 (at 1.5 texels: (2 - 1.5)^3 / 6), and the bake fills each chart's gutter from the chart itself (light_bake.py
// chart_crops / dilate), so the 2-texel margins C1 lays out are enough.
// A constant tile (Cycles tiny props: scale 0, bias = the tile's centre, a texel corner) clamps every tap onto that
// corner's 2 x 2 texels of one value: exact.
//
// ?bicubic=0 turns it off (main.js -> BICUBIC.on), before any material is made. Self-contained on purpose: the decode
// chunks (lightmap_decode.js) are rewritten here, not edited, and lightmap_node.js calls bicubicSampleNode.
export const BICUBIC = { on: true };

// IN LINEAR LIGHT: each of the 4 bilinear taps is DECODED (L x UVW, lightmap_decode.js's own expression) and the taps
// are weighted afterwards; coefficient 1 (the SH direction, already linear) is weighted as sampled. Weighting the encoded
// texels instead (sqrt UVW, LogL) is a blur in the log domain: measured on the Classroom, sun streaks and contact
// shadows came out darker, the whole frame -0.05 stop and the alphabet strip -0.19 stop against bilinear. Within one
// bilinear tap the hardware still mixes encoded texels, exactly as the bilinear path does.
//
// GLSL, declared once per fragment shader that decodes a lightmap (lightmap.js): t = the atlas (both halves),
// uv = coefficient 0's coordinate (already x (1, 0.5)), sb = the entry's coordinateScaleBias, sc / ad = its
// lightmapScale / lightmapAdd. c = the filtered L x UVW (lightmap_decode.js multiplies by the directionality, PI and
// the intensity), c1 = coefficient 1's filtered sample.
export const BICUBIC_GLSL = /* glsl */`
vec3 wsLmTap( sampler2D t, vec2 c, vec2 gx, vec2 gy, vec4 sc, vec4 ad, out vec4 b ) {
	vec4 a = textureGrad( t, c, gx, gy );
	b = textureGrad( t, c + vec2( 0.0, 0.5 ), gx, gy );
	float L = max( exp2( ( a.w + b.w * ( 1.0 / 255.0 ) - ( 0.5 / 255.0 ) ) * sc.w + ad.w ) - 0.01858136, 0.0 );
	return L * ( a.rgb * a.rgb * sc.rgb + ad.rgb );
}
void wsLmBicubic( sampler2D t, vec2 uv, vec4 sb, vec4 sc, vec4 ad, out vec3 c, out vec4 c1 ) {
	vec2 ts = vec2( textureSize( t, 0 ) );
	vec2 px = 1.0 / ts;
	vec2 lo = sb.zw * vec2( 1.0, 0.5 ) - 0.5 * px;
	vec2 hi = ( sb.zw + sb.xy ) * vec2( 1.0, 0.5 ) + 0.5 * px;
	vec2 p = uv * ts - 0.5;
	vec2 i = floor( p );
	vec2 f = p - i;
	vec2 f2 = f * f, f3 = f2 * f;
	vec2 w0 = ( 1.0 - 3.0 * f + 3.0 * f2 - f3 ) / 6.0;
	vec2 w1 = ( 4.0 - 6.0 * f2 + 3.0 * f3 ) / 6.0;
	vec2 w2 = ( 1.0 + 3.0 * f + 3.0 * f2 - 3.0 * f3 ) / 6.0;
	vec2 w3 = f3 / 6.0;
	vec2 g0 = w0 + w1, g1 = w2 + w3;
	vec2 h0 = clamp( ( i - 0.5 + w1 / g0 ) * px, lo, hi );
	vec2 h1 = clamp( ( i + 1.5 + w3 / g1 ) * px, lo, hi );
	// the taps' own derivatives jump by a texel where floor( p ) steps (a 2 x 2 pixel quad straddling a texel border):
	// the mip of the UV itself is the one to use
	vec2 gx = dFdx( uv ), gy = dFdy( uv );
	vec4 b00, b10, b01, b11;
	vec3 t00 = wsLmTap( t, h0, gx, gy, sc, ad, b00 ), t10 = wsLmTap( t, vec2( h1.x, h0.y ), gx, gy, sc, ad, b10 );
	vec3 t01 = wsLmTap( t, vec2( h0.x, h1.y ), gx, gy, sc, ad, b01 ), t11 = wsLmTap( t, h1, gx, gy, sc, ad, b11 );
	c = g0.y * ( g0.x * t00 + g1.x * t10 ) + g1.y * ( g0.x * t01 + g1.x * t11 );
	c1 = g0.y * ( g0.x * b00 + g1.x * b10 ) + g1.y * ( g0.x * b01 + g1.x * b11 );
}
`;

// The decode chunk rewritten for wsLmBicubic. For every sample pair
//   vec2 <uv> = ( vLightMapUv * <sb>.xy + <sb>.zw ) * vec2( 1.0, 0.5 );
//   vec4 <a> = texture2D( <map>, <uv> ); vec4 <b> = texture2D( <map>, <uv> + vec2( 0.0, 0.5 ) );
// whose UVW reads `<a>.rgb * <a>.rgb * <sc>.rgb + <ad>.rgb`: the pair becomes
//   vec4 <a> = vec4( 0.0 ), <b>; vec3 <a>C; wsLmBicubic( <map>, <uv>, <sb>, <sc>, <ad>, <a>C, <b> );
// the UVW expression becomes <a>C (already L x UVW) and the L read from <a>.w, `max( exp2( <logL> ) - 0.01858136, 0.0 )`,
// becomes 1.0 (the LogL arithmetic left behind is dead code the compiler drops). Base decode and each lighting layer.
// Throws when the base decode's pair is not found (lightmap_decode.js changed: update this).
const UV_RE = /vec2 (\w+) = \( vLightMapUv \* (\w+)\.xy \+ \2\.zw \) \* vec2\( 1\.0, 0\.5 \);/g;
const esc = x => x.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
const cache = new Map();
export function bicubicChunk(glsl) {
  if (cache.has(glsl)) return cache.get(glsl);
  const sbOf = new Map();
  for (const m of glsl.matchAll(UV_RE)) sbOf.set(m[1], m[2]);
  let out = glsl, n = 0;
  const pairs = [...glsl.matchAll(/vec4 (\w+) = texture2D\( (\w+), (\w+) \);(\s*)vec4 (\w+) = texture2D\( \2, \3 \+ vec2\( 0\.0, 0\.5 \) \);/g)];
  for (const [all, a, map, uv, ws, b] of pairs) {
    if (!sbOf.has(uv)) continue;
    const uvw = new RegExp(`${esc(a)}\\.rgb \\* ${esc(a)}\\.rgb \\* (\\w+)\\.rgb \\+ (\\w+)\\.rgb`);
    const mu = glsl.match(uvw);
    if (!mu) continue;
    const [uvwExpr, sc, ad] = mu;
    const logl = (glsl.match(new RegExp(`float (\\w+) = \\(? ?${esc(a)}\\.w `)) || [])[1];
    if (!logl) continue;
    out = out.replace(all, `vec4 ${a} = vec4( 0.0 ), ${b};${ws}vec3 ${a}C; wsLmBicubic( ${map}, ${uv}, ${sbOf.get(uv)}, ${sc}, ${ad}, ${a}C, ${b} );`)
      .split(uvwExpr).join(`${a}C`)
      .split(`max( exp2( ${logl} ) - 0.01858136, 0.0 )`).join('1.0');
    n++;
  }
  if (!n || !out.includes('wsLmBicubic( lightMap,') || /texture2D\( lightMap/.test(out))
    throw new Error('lightmap decode changed: update lightmap_bicubic.js bicubicChunk');
  cache.set(glsl, out);
  return out;
}

// ---- JS twin (tests): the same filter on a CPU image. img(x, y) -> [r, g, b, a] for integer texel coordinates
// (clamped to the image like CLAMP_TO_EDGE); size = [W, H] of the whole texture; uv / sb as the shader's.
export function bilinear(img, size, u, v) {
  const [W, H] = size, x = u * W - 0.5, y = v * H - 0.5, x0 = Math.floor(x), y0 = Math.floor(y), fx = x - x0, fy = y - y0;
  const at = (i, j) => img(Math.min(W - 1, Math.max(0, i)), Math.min(H - 1, Math.max(0, j)));
  const a = at(x0, y0), b = at(x0 + 1, y0), c = at(x0, y0 + 1), d = at(x0 + 1, y0 + 1);
  return a.map((_, k) => (a[k] * (1 - fx) + b[k] * fx) * (1 - fy) + (c[k] * (1 - fx) + d[k] * fx) * fy);
}
export function bicubicSample(img, size, uv, sb) {
  const [W, H] = size, px = [1 / W, 1 / H];
  const lo = [sb[2] - 0.5 * px[0], sb[3] * 0.5 - 0.5 * px[1]];
  const hi = [sb[2] + sb[0] + 0.5 * px[0], (sb[3] + sb[1]) * 0.5 + 0.5 * px[1]];
  const ax = [0, 1].map(k => {
    const p = uv[k] * size[k] - 0.5, i = Math.floor(p), f = p - i, f2 = f * f, f3 = f2 * f;
    const w0 = (1 - 3 * f + 3 * f2 - f3) / 6, w1 = (4 - 6 * f2 + 3 * f3) / 6, w2 = (1 + 3 * f + 3 * f2 - 3 * f3) / 6, w3 = f3 / 6;
    const g0 = w0 + w1, g1 = w2 + w3, cl = x => Math.min(hi[k], Math.max(lo[k], x));
    return { g0, g1, h0: cl((i - 0.5 + w1 / g0) * px[k]), h1: cl((i + 1.5 + w3 / g1) * px[k]) };
  });
  const tap = dv => {
    const s = (hx, hy) => bilinear(img, size, hx, hy + dv);
    const t00 = s(ax[0].h0, ax[1].h0), t10 = s(ax[0].h1, ax[1].h0), t01 = s(ax[0].h0, ax[1].h1), t11 = s(ax[0].h1, ax[1].h1);
    return t00.map((_, k) => ax[1].g0 * (ax[0].g0 * t00[k] + ax[0].g1 * t10[k]) + ax[1].g1 * (ax[0].g0 * t01[k] + ax[0].g1 * t11[k]));
  };
  return [tap(0), tap(0.5)];
}
// the shader's linear-light filter: each bilinear tap decoded (L x UVW, sc / ad = lightmapScale / Add) then weighted;
// returns [c (rgb), c1 (coefficient 1)]
export function bicubicDecode(img, size, uv, sb, sc, ad) {
  const dec = (a, b) => {
    const L = Math.max(2 ** ((a[3] + b[3] / 255 - 0.5 / 255) * sc[3] + ad[3]) - 0.01858136, 0);
    return [0, 1, 2].map(k => L * (a[k] * a[k] * sc[k] + ad[k]));
  };
  const [W, H] = size, px = [1 / W, 1 / H];
  const lo = [sb[2] - 0.5 * px[0], sb[3] * 0.5 - 0.5 * px[1]];
  const hi = [sb[2] + sb[0] + 0.5 * px[0], (sb[3] + sb[1]) * 0.5 + 0.5 * px[1]];
  const ax = [0, 1].map(k => {
    const p = uv[k] * size[k] - 0.5, i = Math.floor(p), f = p - i, f2 = f * f, f3 = f2 * f;
    const w0 = (1 - 3 * f + 3 * f2 - f3) / 6, w1 = (4 - 6 * f2 + 3 * f3) / 6, w2 = (1 + 3 * f + 3 * f2 - 3 * f3) / 6, w3 = f3 / 6;
    const g0 = w0 + w1, g1 = w2 + w3, cl = x => Math.min(hi[k], Math.max(lo[k], x));
    return { g: [g0, g1], h: [cl((i - 0.5 + w1 / g0) * px[k]), cl((i + 1.5 + w3 / g1) * px[k])] };
  });
  const c = [0, 0, 0], c1 = [0, 0, 0, 0];
  for (const j of [0, 1]) for (const i of [0, 1]) {
    const w = ax[0].g[i] * ax[1].g[j];
    const a = bilinear(img, size, ax[0].h[i], ax[1].h[j]), b = bilinear(img, size, ax[0].h[i], ax[1].h[j] + 0.5);
    dec(a, b).forEach((v, k) => { c[k] += w * v; });
    b.forEach((v, k) => { c1[k] += w * v; });
  }
  return [c, c1];
}
