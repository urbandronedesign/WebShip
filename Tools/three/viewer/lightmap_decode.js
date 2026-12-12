// UE's HQ lightmap decode (Engine/Shaders/Private/LightmapCommon.ush, GetLightMapColorHQ), shared by lightmap.js
// (GLSL), lightmap_node.js (TSL) and the tests (the JS twin below). No three.js import: node tests load it as is.
//
// Texture: top half coefficient 0 = (sqrt U, sqrt V, sqrt W, LogL), bottom half coefficient 1 = (SH dir x, y, z,
// LogL residual). Coefficient 1's rgb is the directional part of a luminance SH, already diffuse-convolved and
// normalised by Lightmass (GPULightmass LightmapEncoding.ush FinalizeLightmapSH, LightmapEncoding.cpp
// ConvertToLightSample), stored as SH.yzw with the basis signs folded in, so the engine dots it with
// WorldNormal.yzx; its w is forced to the SH constant term (LightMapScale[1].w = 0, LightMapAdd[1].w = 0.282095,
// LightmapEncoding.cpp "Force SH constant term"). Directionality = max(0, dot(SH, (N.yzx, 1))).
// Frame: UE (X, Y, Z) = glTF (x, z, y) (GLTFCoreUtilities ConvertVector), so UE's N.yzx = glTF n.zyx.
// Coefficient 1's scale / add (rgb) are per lightmap (the min / max of the bake). UE's glTF exporter writes only
// coefficient 0's (GLTFLightMapConverters.cpp: GetScaleArray()[0]), so the directional term needs lightmapScale1 /
// lightmapAdd1 on the lightmap entry; without them the decode is UE's own fallback, Directionality 0.6.
// UE: diffuse = albedo * lightmap; three: diffuse = irradiance * albedo / PI, hence * PI.
//
// The exported texels are NOT UE's bytes: UE's glTF exporter writes the lightmap atlas with its RGB sRGB-ENCODED (both
// halves: coefficient 0's sqrt UVW and coefficient 1's SH) and its alpha (LogL) as UE holds it. Measured on Serre_GRP01
// (Docs/VEGETATION.md, "Floor brightness: viewer vs UE"): the atlas as UE's GPU samples it (refshots
// WEBSHIP_REFSHOTS_DUMP_TEX) = the sRGB EOTF of the exported RGB within 1.2 / 255 on all 4.2 M texels, alpha identical.
// Read as linear, the lit floor came out 1.2-1.5x UE's and redder (UVW too high in r, the directional term too high).
// So lightmaps are uploaded as sRGB textures (LIGHTMAP_COLOR_SPACE: lightmap.js, light_layers.js): the GPU decodes RGB
// before filtering, as UE filters its own linear texels, and leaves alpha alone, at no shader cost; the decode below then
// reads UE's values. A tool reading the exported bytes directly converts them with exportedTexel.

export const LIGHTMAP_COLOR_SPACE = 'srgb';   // THREE.SRGBColorSpace (no three.js import here: node tests load this file)
export const srgbToLinear = v => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
// one exported texel (4 bytes 0..255, as in the PNG / KTX2) -> what UE's shader samples (0..1): rgb decoded, alpha as is
export const exportedTexel = b => [srgbToLinear(b[0] / 255), srgbToLinear(b[1] / 255), srgbToLinear(b[2] / 255), b[3] / 255];

export const LOG_BLACK_POINT = 0.01858136;   // LightmapCommon.ush: const half LogBlackPoint
export const DIRECTIONALITY_OFF = 0.6;       // LightmapCommon.ush, !USE_LM_DIRECTIONALITY
export const SH_DC = 0.282095;               // LightMapAdd[1].w (the SH band-0 basis)

// directional: the real directional term where the export has it (main.js ?dirlm=0: the constant, for A/B)
// leafLight: the baked sun through and onto both sides of foliage (lightmap.js WS_TRANSLUCENT; ?leaflight=0 off);
// leafSpec: an override of the probe reflection's strength on foliage without a lightmap (?leafspec=<k>; null = the default,
// plant_ambient.js leafSpecFor: 1 with the plant ambient's capture mixing, the old 0.25 stopgap under ?plantamb=0)
export const LM_OPTS = { directional: true, leafLight: true, leafSpec: null };

export const hasDirectional = lm => !!(lm && Array.isArray(lm.lightmapScale1) && Array.isArray(lm.lightmapAdd1));

// coefficient 1's scale / add as the engine holds them (w = the forced constant term when the export leaves it out)
export function coef1(lm) {
  const s = lm.lightmapScale1, a = lm.lightmapAdd1;
  return { scale: [s[0], s[1], s[2], s.length > 3 ? s[3] : 0], add: [a[0], a[1], a[2], a.length > 3 ? a[3] : SH_DC] };
}

// GLSL (inside three's lights_fragment_maps: `normal` = the shading normal in view space, after normal_fragment_maps)
export const DECODE_GLSL = /* glsl */`
		vec2 lmUv0 = ( vLightMapUv * uLmScaleBias.xy + uLmScaleBias.zw ) * vec2( 1.0, 0.5 );
		vec4 lm0 = texture2D( lightMap, lmUv0 );
		vec4 lm1 = texture2D( lightMap, lmUv0 + vec2( 0.0, 0.5 ) );
		float lmLogL = lm0.w + lm1.w * ( 1.0 / 255.0 ) - ( 0.5 / 255.0 );
		lmLogL = lmLogL * uLmScale.w + uLmAdd.w;
		vec3 lmUVW = lm0.rgb * lm0.rgb * uLmScale.rgb + uLmAdd.rgb;
		float lmL = max( exp2( lmLogL ) - 0.01858136, 0.0 );
		#ifdef WS_DIR_LM
			vec4 lmSH = lm1 * uLmScale1 + uLmAdd1;
			vec3 lmN = inverseTransformDirection( normal, viewMatrix );
			float lmDir = max( 0.0, dot( lmSH, vec4( lmN.zyx, 1.0 ) ) );
		#else
			float lmDir = 0.6;
		#endif
		vec3 lightMapIrradiance = lmL * lmDir * lmUVW * PI * lightMapIntensity;
`;

// ---- lighting layers (D7, light_layers.js) ---------------------------------------------------------------------------
// The base lightmap (DECODE_GLSL, its texture = the base bake: sun + sky) plus, per bound layer i, the same decode on
// layer i's texture with ITS scale / add / scale-bias (every bake has its own LogL range), times the switch:
//   lightMapIrradiance += wsLayerW<i> * decode_i
// Non-instanced: uniforms wsLayerSB<i> / wsLayerS<i> / wsLayerA<i> (+ wsLayerDS<i> / wsLayerDA<i>, coefficient 1, with dir). Instanced
// copies: every entry per instance from the data texture wsLayerData (3 texels per layer: sb, scale, add; column 0-2 =
// the base, which WS_LAYER_INST_GLSL reads into the names DECODE_GLSL uses), row = the instance (vWsInst).
export const WS_LAYER_INST_GLSL = /* glsl */`
		int wsInst = int( vWsInst + 0.5 );
		vec4 uLmScaleBias = texelFetch( wsLayerData, ivec2( 0, wsInst ), 0 );
		vec4 uLmScale = texelFetch( wsLayerData, ivec2( 1, wsInst ), 0 );
		vec4 uLmAdd = texelFetch( wsLayerData, ivec2( 2, wsInst ), 0 );
`;
export function layerDeclGLSL(n, { inst = false, dir = false } = {}) {
  let s = inst ? '\nuniform highp sampler2D wsLayerData;\nvarying float vWsInst;' : '';
  for (let i = 0; i < n; i++) {
    s += `\nuniform sampler2D wsLayerMap${i};\nuniform float wsLayerW${i};`;
    if (!inst) s += `\nuniform vec4 wsLayerSB${i};\nuniform vec4 wsLayerS${i};\nuniform vec4 wsLayerA${i};`;
    if (!inst && dir) s += `\nuniform vec4 wsLayerDS${i};\nuniform vec4 wsLayerDA${i};`;
  }
  return s;
}
export function layerGLSL(i, { inst = false, dir = false } = {}) {
  const sb = inst ? `texelFetch( wsLayerData, ivec2( ${3 + 3 * i}, wsInst ), 0 )` : `wsLayerSB${i}`;
  const sc = inst ? `texelFetch( wsLayerData, ivec2( ${4 + 3 * i}, wsInst ), 0 )` : `wsLayerS${i}`;
  const ad = inst ? `texelFetch( wsLayerData, ivec2( ${5 + 3 * i}, wsInst ), 0 )` : `wsLayerA${i}`;
  return /* glsl */`
		{
			vec4 lSB = ${sb}, lSc = ${sc}, lAd = ${ad};
			vec2 lUv = ( vLightMapUv * lSB.xy + lSB.zw ) * vec2( 1.0, 0.5 );
			vec4 l0 = texture2D( wsLayerMap${i}, lUv );
			vec4 l1 = texture2D( wsLayerMap${i}, lUv + vec2( 0.0, 0.5 ) );
			float lLogL = ( l0.w + l1.w * ( 1.0 / 255.0 ) - ( 0.5 / 255.0 ) ) * lSc.w + lAd.w;
			float lL = max( exp2( lLogL ) - 0.01858136, 0.0 );
			${dir && !inst ? `vec4 lSH = l1 * wsLayerDS${i} + wsLayerDA${i};
			float lDir = max( 0.0, dot( lSH, vec4( inverseTransformDirection( normal, viewMatrix ).zyx, 1.0 ) ) );` : 'float lDir = 0.6;'}
			lightMapIrradiance += wsLayerW${i} * lL * lDir * ( l0.rgb * l0.rgb * lSc.rgb + lAd.rgb ) * PI * lightMapIntensity;
		}
`;
}

// JS twin of DECODE_GLSL for one texel: lm0 / lm1 = the two samples (0..1) as the GPU returns them from the sRGB texture
// (exportedTexel of the exported bytes), lm = the glTF lightmap entry,
// n = the world normal (glTF frame, unit) or null for the constant. Returns [r, g, b] (three's irradiance).
export function decodeTexel(lm0, lm1, lm, n = null) {
  const sc = lm.lightmapScale, ad = lm.lightmapAdd;
  const logL = (lm0[3] + lm1[3] / 255 - 0.5 / 255) * sc[3] + ad[3];
  const L = Math.max(2 ** logL - LOG_BLACK_POINT, 0);
  let dir = DIRECTIONALITY_OFF;
  if (n && hasDirectional(lm)) {
    const { scale, add } = coef1(lm);
    const sh = [0, 1, 2, 3].map(i => lm1[i] * scale[i] + add[i]);
    dir = Math.max(0, sh[0] * n[2] + sh[1] * n[1] + sh[2] * n[0] + sh[3]);
  }
  return [0, 1, 2].map(i => L * dir * (lm0[i] * lm0[i] * sc[i] + ad[i]) * Math.PI);
}

// ---- specular occlusion (A4) -------------------------------------------------------------------------------------
// A probe's cube was captured in the middle of its room: on a surface in a dark corner its reflection would still show
// the bright room (a glow where the diffuse light is nearly nil). The indirect specular (the box-projected probe
// radiance) is multiplied by Lagarde's / Frostbite's approximation, from the occlusion `ao` of the diffuse indirect:
//   so = saturate( pow( ao + NdotV, exp2( -16 roughness - 1 ) ) - 1 + ao )
// ao = clamp( L / Lref, 0, 1): L = the luminance of the surface's diffuse indirect irradiance (the decoded lightmap
// above, or the probes' SH / sky fill for meshes without a lightmap); Lref = the irradiance that gives middle grey (0.18)
// on a 0.5 albedo at the scene's exposure, 0.18 * PI / 0.5 / exposure (main.js: the auto exposure already measured
// the scene's key). A surface at or above that level is not occluded, one at a tenth of it reflects a tenth.
// The strength k (?specocc=): the factor is 1 - k (1 - so), clamped; 0 = off.
export const SPEC_OCC = { strength: 1, ref: 0, listeners: new Set() };
// effective { k, ref } for the shaders: off (k 0) until the reference is known
export function specOccUniforms() { return { k: SPEC_OCC.ref > 0 ? SPEC_OCC.strength : 0, ref: SPEC_OCC.ref > 0 ? SPEC_OCC.ref : 1 }; }
export function specOccReference(exposure) { return 0.36 * Math.PI / Math.max(exposure, 1e-3); }
export function setSpecOcclusion({ strength, exposure } = {}) {
  if (strength !== undefined) SPEC_OCC.strength = Math.max(0, Number.isFinite(strength) ? strength : 1);
  if (exposure !== undefined) SPEC_OCC.ref = specOccReference(exposure);
  const u = specOccUniforms();
  SPEC_OCC.listeners.forEach(f => f(u));
}

// JS twin of SPEC_OCC_GLSL / lightmap_node.js: ao = occlusion of the diffuse indirect (0..1), ndv = N.V, rough
export function specOcclusion(ao, ndv, rough, k = 1) {
  const sat = x => Math.min(Math.max(x, 0), 1);
  ao = sat(ao); ndv = sat(ndv);
  const so = sat(Math.pow(ao + ndv, 2 ** (-16 * rough - 1)) - 1 + ao);
  return sat(1 - k * (1 - so));
}
export const aoFromIrradiance = (lum, ref) => Math.min(Math.max(lum / ref, 0), 1);

// GLSL, appended to three's lights_fragment_maps (lightmap.js) in place of its `radiance += iblRadiance;`: `irradiance`
// = the diffuse indirect gathered so far (lightmap / fill / SH), geometryNormal / geometryViewDir / material.roughness
// as three's lights_fragment_begin has them. uWsSoRef / uWsSoK: shared uniforms (SPEC_OCC).
export const SPEC_OCC_GLSL = /* glsl */`
#if defined( USE_ENVMAP ) && defined( RE_IndirectSpecular )
	{
		float soAo = saturate( dot( irradiance, vec3( 0.2126, 0.7152, 0.0722 ) ) / uWsSoRef );
		float soNdv = saturate( dot( geometryNormal, geometryViewDir ) );
		float soVal = saturate( pow( soAo + soNdv, exp2( -16.0 * material.roughness - 1.0 ) ) - 1.0 + soAo );
		radiance += iblRadiance * saturate( 1.0 - uWsSoK * ( 1.0 - soVal ) );
	}
#endif
`;

