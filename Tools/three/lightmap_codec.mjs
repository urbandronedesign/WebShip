// UE's HQ lightmap texel codec in both directions, for tools that edit a baked atlas (denoise_lightmaps.mjs) rather
// than only read it (lightmap_audit.mjs, the viewer). Decode = viewer/lightmap_decode.js (UE GetLightMapColorHQ,
// LightmapCommon.ush) with the directionality folded to 1:
//   LogL = (lm0.a + lm1.a / 255 - 0.5 / 255) * Scale.w + Add.w      lm0 = coefficient 0 (top half), lm1 = coefficient 1
//   UVW  = lm0.rgb^2 * Scale.rgb + Add.rgb                          (bottom half), all in 0..1
//   L    = max(2^LogL - 0.01858136, 0)                              colour = L * UVW
// The viewer multiplies by a directionality (0.6, or the SH dot from coefficient 1's rgb) that does not depend on L or
// UVW, so a tool may change L * UVW and leave coefficient 1's rgb alone: the directional term stays the bake's.
//
// Encode is the inverse with the SAME per-lightmap Scale / Add (each lightmap entry of EPIC_lightmap_textures has its
// own; an atlas packs many entries). The split of a colour into L and UVW is not a fixed luma: on Serre_GRP01 the
// Rec.709 luma of the decoded UVW spreads 1.00..1.10 (UE's 0.3/0.59/0.11 luma: 1.03..1.16), so no single weighting
// reproduces the bake's L. Each texel therefore carries k = luma709(UVW) from its decode, and encode solves
//   L' = luma709(c') / k,  UVW' = c' / L'
// which is the exact inverse for an unchanged colour (L' = L, UVW' = UVW); an edited colour whose UVW would leave the
// lightmap's own [Add, Add + Scale] range moves L instead (encodeTexel). The quantisation is UE's (LightMap.cpp QuantizeLightSamples): LogL to
// 16 bits split over the two alphas, a0 = round(n * 255), lm1.a = round((n * 255 - a0 + 0.5) * 255), n = the
// normalised LogL; UVW to 8 bits as sqrt.
//
// sRGB: UE's glTF exporter writes the atlas RGB sRGB-encoded (both halves) and alpha (LogL) as is (viewer/lightmap_decode.js,
// Docs/VEGETATION.md "Floor brightness: viewer vs UE"). The shader's lm0.rgb is therefore srgbToLinear(byte / 255), and
// the "sqrt UVW" of the text above is that linear value. decodeTexel decodes the byte through the sRGB EOTF, encodeTexel
// writes round(255 * sRGB OETF(sqrt(t))). An unchanged texel keeps its byte: all 256 codes round-trip through the pair
// (tests/denoise.test.mjs). Alpha, and coefficient 1 (which this codec never touches), are not converted.
export const SRGB_LUT = Float64Array.from({ length: 256 }, (_, i) => { const v = i / 255; return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; });
export const linearToSrgb = l => (l <= 0.0031308 ? l * 12.92 : 1.055 * l ** (1 / 2.4) - 0.055);
export const LOGL_BIAS = 0.5 / 255;
export const LOG_BLACK_POINT = 0.01858136;   // LightmapCommon.ush LogBlackPoint
export const LUMA709 = [0.2126, 0.7152, 0.0722];

const luma = (r, g, b) => LUMA709[0] * r + LUMA709[1] * g + LUMA709[2] * b;
const clamp = (v, lo, hi) => (v < lo ? lo : v > hi ? hi : v);

// one texel: c0 = coefficient 0's four bytes (r, g, b, a) at o0, a1 = coefficient 1's alpha byte. Writes
// out[0..2] = linear colour (L * UVW, UE units, directionality 1), out[3] = k (luma709 of UVW, the split), out[4] = L.
export function decodeTexel(px, o0, a1, entry, out) {
  const sc = entry.lightmapScale, ad = entry.lightmapAdd;
  const logL = (px[o0 + 3] / 255 + a1 / 65025 - LOGL_BIAS) * sc[3] + ad[3];
  const L = Math.max(2 ** logL - LOG_BLACK_POINT, 0);
  let k = 0;
  for (let c = 0; c < 3; c++) {
    const v = SRGB_LUT[px[o0 + c]], uvw = v * v * sc[c] + ad[c];
    out[c] = L * uvw;
    k += LUMA709[c] * uvw;
  }
  out[3] = k; out[4] = L;
  return out;
}

// one texel: rgb = linear colour (negative -> 0), k = the split to keep (decodeTexel's out[3]; <= 0 -> 1). Writes the
// four coefficient-0 bytes at o0 of px and returns coefficient 1's alpha byte (the low bits of LogL). clampOut (if
// given): .uvw = 1 when the hue is outside what the lightmap's UVW range can hold, .logL = 1 when the level is outside
// its LogL range (both clamped: the colour written is then the nearest the entry can hold).
// The split: L = luma709(c) / k, moved (when it must) into the interval where every UVW = c / L stays inside
// [Add, Add + Scale] and LogL inside its range: there the colour is still exact, only the split differs from k. A
// denoised texel is a blend of its neighbours, whose hue can sit just outside its own lightmap's range: keeping k
// rigidly would clamp the hue of a third of Serre_GRP01's texels; moving L clamps almost none.
export function encodeTexel(rgb, k, entry, px, o0, clampOut = null) {
  const sc = entry.lightmapScale, ad = entry.lightmapAdd;
  const v3 = [Math.max(0, rgb[0] || 0), Math.max(0, rgb[1] || 0), Math.max(0, rgb[2] || 0)];
  if (!(k > 0)) k = 1;
  const lo = -LOGL_BIAS, hi = 1 + LOGL_BIAS;
  let L = luma(v3[0], v3[1], v3[2]) / k, tTop = 1;
  if (L > 0) {
    // the levels LogL can hold (sc.w > 0; else no bound from it)
    const lvl = n => Math.max(2 ** (n * sc[3] + ad[3]) - LOG_BLACK_POINT, 0);
    const gLo = sc[3] > 0 ? lvl(lo) : 0, gHi = sc[3] > 0 ? lvl(hi) : Infinity;
    // the levels the hue allows: UVW = c / L inside Add + Scale * [0, top] per channel (top < 1: short of byte 255)
    const interval = top => {
      let hLo = 0, hHi = Infinity;
      for (let c = 0; c < 3; c++) {
        const e = ad[c] + sc[c] * top, u0 = Math.min(ad[c], e), u1 = Math.max(ad[c], e);
        if (u1 > 0) hLo = Math.max(hLo, v3[c] / u1); else if (v3[c] > 0) hHi = -1;
        if (u0 > 0) hHi = Math.min(hHi, v3[c] / u0);
      }
      return [hLo, hHi, Math.max(hLo, gLo), Math.min(hHi, gHi)];
    };
    const full = interval(1);
    if (!(L >= full[2] * (1 - 1e-6) && L <= full[3] * (1 + 1e-6))) {   // a texel AT a bound stays (float32 colours)
      // moved: stop one code short of the top (byte 254, not 255), so that a texel this tool moved does not read as
      // one the bake clipped (lightmap_audit's clip = a raw 255); where no level fits, the hue is clamped, short of
      // the top too, and the level clamps below
      tTop = SRGB_LUT[254] ** 2;   // the value of byte 254 (sRGB: one code is 0.9 %, not 0.4 %, of the range near the top)
      const inner = interval(tTop);
      if (inner[2] <= inner[3]) L = clamp(L, inner[2], inner[3]);
      else if (inner[0] <= inner[1]) L = clamp(L, inner[0], inner[1]);
      else L = clamp(L, inner[2], Math.max(inner[2], inner[3]));
    }
    if (L <= 0) L = 0;
  }
  // UVW: c / L; a black texel has no hue: a grey of luma k (its colour is L * UVW = 0 whatever UVW is)
  for (let c = 0; c < 3; c++) {
    const uvw = L > 1e-12 ? v3[c] / L : k;
    const t = sc[c] !== 0 ? (uvw - ad[c]) / sc[c] : 0;
    if (clampOut && L > 1e-12 && (t < -1e-6 || t > tTop + 1e-6)) clampOut.uvw = 1;
    px[o0 + c] = Math.round(linearToSrgb(Math.sqrt(clamp(t, 0, tTop))) * 255);
  }
  // LogL: L = 2^LogL - black point. n is clamped to what the two alphas can hold: [-0.5, 255.5] / 255 (a0 = 0, a1 = 0
  // .. a0 = 255, a1 = 255). Black (L = 0) takes the bottom of that range: it decodes to 0 whenever the lightmap can
  // hold a 0 at all (2^LogL <= black point), and it is what an unchanged black texel of the bake already stores
  let n = lo;
  if (L > 0) {
    n = sc[3] !== 0 ? (Math.log2(L + LOG_BLACK_POINT) - ad[3]) / sc[3] : 0;
    if (clampOut && (n < lo - 1e-7 || n > hi + 1e-7)) clampOut.logL = 1;
  }
  n = clamp(n, lo, hi);
  const a0 = clamp(Math.round(n * 255), 0, 255);
  px[o0 + 3] = a0;
  return clamp(Math.round((n * 255 - a0 + 0.5) * 255), 0, 255);
}
