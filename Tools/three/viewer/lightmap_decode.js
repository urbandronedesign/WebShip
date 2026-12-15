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
// set: which lightmap set the scene draws: 'quest' takes each entry's webshipQuest (the Quest tier's own atlases, cycles_lightmaps.mjs)
// when the export has one, anything else the main set (main.js: the device tier, ?lmset= forces)
export const LM_OPTS = { directional: true, leafLight: true, leafSpec: null, dirMode: null, cycles: false, sun: null, sunMasks: 0, set: 'desktop' };

// the entry the scene draws for a lightmap set: the main entry, or for 'quest' its webshipQuest flattened into one (the
// Quest atlas, its scale / add, its tile's scale-bias, its sun mask); null-safe, no three.js (node tests)
export function entryForSet(lm, set) {
  const q = lm && lm.webshipQuest;
  if (set !== 'quest' || !q || !q.texture) return lm;
  const out = { ...lm, texture: q.texture, lightmapScale: q.lightmapScale, lightmapAdd: q.lightmapAdd,
                coordinateScaleBias: q.coordinateScaleBias, quest: true };
  delete out.webshipQuest; delete out.lightmapScale1; delete out.lightmapAdd1; delete out.webshipSunMask;
  if (q.lightmapScale1 && q.lightmapAdd1) Object.assign(out, { lightmapScale1: q.lightmapScale1, lightmapAdd1: q.lightmapAdd1 });
  if (q.webshipSunMask) out.webshipSunMask = q.webshipSunMask;
  return out;
}
// the glTF texture indices a set needs (main.js: anisotropy on every OTHER texture; the tests: nothing of the other set)
export function setTextureIndices(lightmaps, set) {
  const out = new Set();
  for (const l of lightmaps || []) {
    const e = entryForSet(l, set);
    out.add(e.texture.index);
    if (e.webshipSunMask) out.add(e.webshipSunMask.index);
  }
  return out;
}

// ---- the directional term's reconstruction, and SH specular (Docs/PLAN_BLENDER_BAKE.md C4, 6e item 6) ---------------
// Coefficient 1 holds a luminance L1 over its L0 (MonoSH). The decode above is UE's: linear, at the SHADING normal
// (dir = SH.w + SH.xyz . n.zyx = SH.w (1 + d . n), d = SH.zyx / SH.w in glTF's frame). LM_OPTS.dirMode picks:
//   'n'   linear at the shading normal (UE; every Lightmass scene, and the default)
//   'geo' linear at the GEOMETRIC normal (three's nonPerturbedNormal): the baked value with no normal-map response,
//         what the Cycles lightmaps gave before C4 (?lmdir=0, the A/B baseline)
//   'nl'  Geomerics / Hazel's non-linear L1 (Enlighten; Bakery's shEvaluateDiffuseL1Geomerics), R0 = 1, R1 = d / 2:
//         f(q) = a + (1 - a)(p + 1) q^p, q = (1 + dhat . n) / 2, p = 1 + 2 r, a = (1 - r) / (1 + r), r = |R1| (<= 1)
//         -- no negative lobe -- scaled by the linear value at the geometric normal over f there, so an unperturbed
//         surface reads exactly the baked value and only the normal map's response changes shape (?lmdir=nl)
// LM_OPTS.cycles: the scene's lightmaps are WebShip's Cycles bake (asset.extras.webship_cycles, lightmap.js sets it);
// null mode = 'n' everywhere (measured: THREE_VIEWER.md section 8, "Directional Cycles lightmaps").
export const DIR_MODES = ['n', 'geo', 'nl'];
// (?dirlm=0 on a Cycles scene: its colour was encoded for the directional decode, so the constant 0.6 would misread
// its level; it means 'geo' there)
export const lmDirMode = (o = LM_OPTS) => (o.cycles && !o.directional ? 'geo' : DIR_MODES.includes(o.dirMode) ? o.dirMode : 'n');
export function lmDirParam(param) {
  if (param === null || param === undefined || param === '') return null;
  if (param === '0' || param === 'geo') return 'geo';
  if (param === 'nl') return 'nl';
  return 'n';
}
// JS twins (tests): sh = coefficient 1 decoded (4 values), n / n0 = shading / geometric world normal (glTF, unit)
export function dirLinear(sh, n) { return Math.max(0, sh[0] * n[2] + sh[1] * n[1] + sh[2] * n[0] + sh[3]); }
export function dirNonLinear(sh, n, n0) {
  const w = Math.max(sh[3], 1e-6), d = [sh[2] / w, sh[1] / w, sh[0] / w];
  const m = Math.hypot(...d), r = Math.min(0.5 * m, 0.999);
  const p = 1 + 2 * r, a = (1 - r) / (1 + r);
  const dh = m > 1e-6 ? d.map(v => v / m) : [0, 0, 1];
  const f = v => { const q = Math.min(Math.max(0.5 + 0.5 * (dh[0] * v[0] + dh[1] * v[1] + dh[2] * v[2]), 0), 1); return a + (1 - a) * (p + 1) * q ** p; };
  return dirLinear(sh, n0) * f(n) / Math.max(f(n0), 1e-4);
}
// GLSL of the three modes, inside DECODE_GLSL's WS_DIR_LM branch (lmSH, lmN = the shading normal in world space)
const DIR_GLSL = /* glsl */`
			#if defined( WS_LM_GEO )
				float lmDir = max( 0.0, dot( lmSH, vec4( inverseTransformDirection( nonPerturbedNormal, viewMatrix ).zyx, 1.0 ) ) );
			#elif defined( WS_LM_NL )
				float lmDir;
				{
					vec3 nlN0 = inverseTransformDirection( nonPerturbedNormal, viewMatrix );
					vec3 nlD = lmSH.zyx / max( lmSH.w, 1e-6 );
					float nlM = length( nlD ), nlR = min( 0.5 * nlM, 0.999 );
					float nlP = 1.0 + 2.0 * nlR, nlA = ( 1.0 - nlR ) / ( 1.0 + nlR );
					vec3 nlH = nlM > 1e-6 ? nlD / nlM : vec3( 0.0, 0.0, 1.0 );
					float nlF = nlA + ( 1.0 - nlA ) * ( nlP + 1.0 ) * pow( saturate( 0.5 + 0.5 * dot( nlH, lmN ) ), nlP );
					float nlF0 = nlA + ( 1.0 - nlA ) * ( nlP + 1.0 ) * pow( saturate( 0.5 + 0.5 * dot( nlH, nlN0 ) ), nlP );
					lmDir = max( 0.0, dot( lmSH, vec4( nlN0.zyx, 1.0 ) ) ) * nlF / max( nlF0, 1e-4 );
				}
			#else
				float lmDir = max( 0.0, dot( lmSH, vec4( lmN.zyx, 1.0 ) ) );
			#endif
			#ifdef WS_SH_SPEC
				vec3 wsShD = lmSH.zyx / max( lmSH.w, 1e-6 );
				float wsShM = length( wsShD );
				vec3 wsShL = normalize( nonPerturbedNormal + ( viewMatrix * vec4( wsShD, 0.0 ) ).xyz );
				float wsShShare = wsShM / ( 1.0 + wsShM );
			#endif
`;

// SH specular (C4, 6e item 6; Bakery's BAKERY_LMSPEC, Frostbite / CoD "SH specular"): the L1 direction treated as ONE
// directional light, the directional part of the baked irradiance E(n) = A (1 + d . n). The Cycles bake stores d TANGENT
// to the surface (light_bake.py DIR_UN_RANGE: the normal part is dropped so filtering cannot move the level), so the
// light's direction is n0 + d (n0 = the geometric normal: the light above the surface, leaning by the measured
// gradient), its irradiance at normal incidence A |d| (three's units: lmL x UVW x PI x SH.w x |d|), lit through three's
// own BRDF_GGX. Rough surfaces
// only: the weight w = k x smoothstep(rough0, rough1, roughness), so near-mirrors keep the probe (its parallax-corrected
// content: windows, lamps) and a rough, normal-mapped desk or floor gets a highlight that follows its bumps (the probe's
// prefiltered cube at that roughness is a blur). Energy: the probe's radiance already holds that light, so it is
// lowered by w x share x |d| / (1 + |d|) (the directional part's share of the brightest irradiance A (1 + |d|)): the two
// together keep the total; share 0 adds on top. Lightmass scenes: off (coefficient 1 there is UE's; LM_OPTS.cycles).
// The roughness that gates is the material's OWN (factor x map; Fidelity pass), not the one specular AA widened: a
// polished chrome tube (the Classroom's chair legs, authored 0.13) reads 0.5-1 after Tokuyoshi-Kaplanyan on its thin,
// curved, screen-filling-normal-variance geometry, and was taken for a rough surface. There the light n0 + d (a light
// above every texel: right on a flat wall or floor, wrong across a tube) lit the whole viewer-facing side of the tube at
// a metal's F0: the chair metal's median +0.44 stop over the render (the probe alone: +0.06). The lobe itself keeps the
// widened roughness (that is what AA is for). ?shspecaa=1 gates on the widened one, as C4 did (A/B).
// ?shspec=0 off; ?shspec=k[,rough0,rough1[,share]].
// Defaults measured on the Classroom (THREE_VIEWER.md section 8, "Cycles lightmaps: MonoSH"): rough 0.4 -> 0.7, k 1, share 1.
export const SH_SPEC = { on: true, k: 1, rough: [0.4, 0.7], share: 1, aa: false };
export function shSpecOptions(param) {
  const o = { on: true, k: 1, rough: [0.4, 0.7], share: 1, aa: false };
  if (param === '0' || param === 'off') return { ...o, on: false };
  const v = String(param ?? '').split(',').filter(x => x !== '').map(Number);
  if (v.length >= 1 && v[0] >= 0) o.k = v[0];
  if (v.length >= 3 && v[1] >= 0 && v[2] > v[1]) o.rough = [v[1], v[2]];
  if (v.length >= 4 && v[3] >= 0) o.share = v[3];
  if (!(o.k > 0)) o.on = false;
  return o;
}
export const shSpecVec = (o = SH_SPEC) => [o.k, o.rough[0], o.rough[1], o.share];
// JS twin of the weight (tests): authored = the material's own roughness, widened = after specular AA (material.roughness)
export function shSpecWeight(authored, widened = authored, o = SH_SPEC) {
  const r = o.aa ? widened : authored;
  const t = Math.min(Math.max((r - o.rough[0]) / (o.rough[1] - o.rough[0]), 0), 1);
  return o.k * t * t * (3 - 2 * t);
}
// GLSL, before SPEC_OCC_GLSL in the lightmapped chunk (lightmap.js; WS_SH_SPEC only with WS_DIR_LM). uWsShSpec = shSpecVec.
// roughnessFactor = three's roughnessmap_fragment (the material's factor x its map's green): the gate; material.roughness
// (+ specular AA or three's geometric term) shapes BRDF_GGX's lobe. WS_SH_SPEC_AA (?shspecaa=1): the gate on the widened one.
export const SH_SPEC_GLSL = /* glsl */`
#ifdef WS_SH_SPEC
	{
		#ifdef WS_SH_SPEC_AA
			float shW = uWsShSpec.x * smoothstep( uWsShSpec.y, uWsShSpec.z, material.roughness );
		#else
			float shW = uWsShSpec.x * smoothstep( uWsShSpec.y, uWsShSpec.z, roughnessFactor );
		#endif
		if ( shW > 0.0 ) {
			vec3 shI = lmL * lmUVW * PI * lightMapIntensity * lmSH.w * wsShM;
			float shNL = saturate( dot( geometryNormal, wsShL ) );
			reflectedLight.directSpecular += shW * shI * shNL * BRDF_GGX( wsShL, geometryViewDir, geometryNormal, material );
			#if defined( USE_ENVMAP ) && defined( RE_IndirectSpecular )
				iblRadiance *= saturate( 1.0 - min( shW, 1.0 ) * uWsShSpec.w * wsShShare );
			#endif
		}
	}
#endif
`;
// JS twin of the probe's factor (tests): rough = the authored roughness (widened: after specular AA), m = |d|
export function shSpecProbeFactor(rough, m, o = SH_SPEC, widened = rough) {
  const w = shSpecWeight(rough, widened, o);
  return w > 0 ? Math.min(Math.max(1 - Math.min(w, 1) * o.share * m / (1 + m), 0), 1) : 1;
}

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
${DIR_GLSL}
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


// ---- probe normalisation by the lightmap's irradiance (Docs/PLAN_BLENDER_BAKE.md 6e item 4) --------------------------
// Call of Duty's recipe (Black Ops II, Infinite Warfare: Lazarov / Drobot): a probe's cube is one point of view per
// room, at one level of light; the lightmap knows the level at every texel. The probe's specular radiance is scaled by
//   ratio = lum( the lightmap's irradiance at the shading normal ) / lum( the probe's OWN SH irradiance at that normal )
// clamped to [lo, hi], so a desk in a dark corner reflects a dimmer room and a floor in a sun streak a brighter one,
// and two neighbouring probes captured at different levels meet at the same level (no seam). The probe's SH is the
// one probes.js probeSH already computes for the meshes without a lightmap (p.sh, three's LightProbeGenerator, the same
// irradiance units as the decoded lightmap), times the probe's calibration (probes.js calibrateProbeNorm: the lightmap
// holds the baked lamps' and the sun's direct light, the capture does not see the lamps, so the raw ratio is biased: 10-20
// on the Classroom's floor), passed to the material as uniform wsProbeSh[9] (no sampler; zero = uncalibrated = no-op).
// hi 1 (it only darkens), not CoD's 4: the lightmap's direct sun is in the ratio too, and a sun streak on a floor does not
// make the room it reflects any brighter. Measured: at 4 / 2 the Classroom's sunlit floor reflected the streaks and the
// regions under the desks overshot; on Serre_GRP01 the sunlit gravel and the trunks went 0.12-0.18 stop further from UE.
// At 1 Serre's shaded floor moves 0.19 stop toward UE and nothing sunlit moves. ?probenorm=0.25,2 brightens too.
// Mirror-like surfaces get less of it: their reflection is the box-projected CONTENT of the probe (a window, a lamp),
// whose level matters less than its parallax; the exponent on the clamped ratio ramps from `glossy` at roughness
// rough[0] to 1 at rough[1].
// Specular occlusion with it (SPEC_OCC_GLSL's `soAo`): Lagarde's ao came from the lightmap's level over the exposure's
// middle grey, i.e. the SAME quantity normalisation now applies, so keeping both darkened a dim corner twice (ao x ratio,
// 0.1 x 0.1) and darkened every reflection in a uniformly dim room the probe had already captured dim. With
// normalisation on, ao is what the normalisation has NOT applied: ratio / factor (the part cut by the clamp, or by the
// glossy exponent), so a rough surface ends at exactly the ratio and a glossy one at ratio^w x Lagarde's cone term on
// the rest. Meshes without a lightmap are lit by the probes' SH already (ratio 1): no-op, not compiled in.
// ?probenorm=0 off (materials compile to the text they had before); ?probenorm=lo,hi[,glossy] tunes.
export const PROBE_NORM = { on: true, lo: 0.25, hi: 1, glossy: 0.3, rough: [0.05, 0.35] };
export function probeNormOptions(param) {
  const o = { on: true, lo: 0.25, hi: 1, glossy: 0.3, rough: [0.05, 0.35] };
  if (param === '0' || param === 'off') return { ...o, on: false };
  const v = String(param || '').split(',').map(Number);
  if (v.length >= 2 && v.slice(0, 2).every(x => x > 0) && v[0] <= v[1]) { o.lo = v[0]; o.hi = v[1]; }
  if (v.length >= 3 && v[2] >= 0 && v[2] <= 1) o.glossy = v[2];
  return o;
}
const sat01 = x => Math.min(Math.max(x, 0), 1);
const smooth = (a, b, x) => { const t = sat01((x - a) / (b - a)); return t * t * (3 - 2 * t); };
// JS twin of PROBE_NORM_GLSL: lmLum / probeLum = the two irradiances' luminance at the shading normal ->
// { f: the probe radiance's factor, ao: the occlusion left for Lagarde's term }; probeLum 0 (SH not read yet): no-op
export function probeNorm(lmLum, probeLum, rough, o = PROBE_NORM) {
  if (!(probeLum > 1e-6)) return { f: 1, ao: null };
  const raw = Math.max(lmLum, 0) / probeLum;
  const w = o.glossy + (1 - o.glossy) * smooth(o.rough[0], o.rough[1], rough);
  const f = Math.pow(Math.min(Math.max(raw, o.lo), o.hi), w);
  return { f, ao: sat01(raw / f) };
}
// shared uniform values: (glossy, lo, hi), (rough0, rough1)
export const probeNormVec = (o = PROBE_NORM) => [[o.glossy, o.lo, o.hi], [o.rough[0], o.rough[1]]];
// GLSL, inside SPEC_OCC_GLSL right after soAo (a lightmapped material with a probe, patchProbeNorm). geometryNormal = the
// shading normal (view space); wsProbeSh = the material's probe's SH; uWsPn = (glossy, lo, hi), uWsPnR = (rough0, rough1)
export const PROBE_NORM_GLSL = /* glsl */`
		{
			float pnPr = dot( shGetIrradianceAt( inverseTransformDirection( geometryNormal, viewMatrix ), wsProbeSh ), vec3( 0.2126, 0.7152, 0.0722 ) );
			if ( pnPr > 1e-6 ) {
				float pnRaw = max( dot( irradiance, vec3( 0.2126, 0.7152, 0.0722 ) ), 0.0 ) / pnPr;
				float pnW = mix( uWsPn.x, 1.0, smoothstep( uWsPnR.x, uWsPnR.y, material.roughness ) );
				float pnF = pow( clamp( pnRaw, uWsPn.y, uWsPn.z ), pnW );
				iblRadiance *= pnF;
				soAo = saturate( pnRaw / pnF );
			}
		}
`;
// the line of SPEC_OCC_GLSL that PROBE_NORM_GLSL follows (lightmap.js inserts it there, for those materials only)
export const SO_AO_LINE = 'float soAo = saturate( dot( irradiance, vec3( 0.2126, 0.7152, 0.0722 ) ) / uWsSoRef );';
export function patchProbeNorm(fragmentShader) {
  if (fragmentShader.split(SO_AO_LINE).length !== 2) throw new Error('lightmap_decode.js: the specular-occlusion ao line changed: update PROBE_NORM');
  return fragmentShader.replace(SO_AO_LINE, SO_AO_LINE + PROBE_NORM_GLSL);
}

// ---- geometric specular anti-aliasing (6e item 7) ------------------------------------------------------------------
// A glossy surface whose normal changes faster than a pixel (a chrome tube, a bevel, a normal map's bumps seen from afar)
// samples a different highlight in each pixel and each frame: shimmer, and the WebXR path has no TAA to hide it.
// Tokuyoshi & Kaplanyan (2019, "Improved Geometric Specular Antialiasing"), as Filament ships it (specularAntiAliasing):
// the screen-space variance of the SHADING normal (after the normal map) widens the GGX lobe:
//   variance = sigma2 * ( |dN/dx|^2 + |dN/dy|^2 );  alpha'^2 = saturate( alpha^2 + min( 2 variance, kappa ) )
// with alpha = roughness^2 (three's roughness is perceptual). It replaces three's own geometric term (the largest
// derivative of the NON-perturbed normal added to the perceptual roughness), which saw the mesh's curvature but never a
// normal map; three's 0.0525 floor stays. ?specaa=0 off (three's term, the text as before); ?specaa=<sigma2>[,<kappa>].
export const SPEC_AA = { on: true, sigma2: 0.5, kappa: 0.3 };   // Filament ships 0.15 / 0.2: too weak here (measured, THREE_VIEWER.md)
export function specAAOptions(param) {
  if (param === '0' || param === 'off') return { on: false, sigma2: 0.5, kappa: 0.3 };
  const v = String(param || '').split(',').map(Number);
  return { on: true, sigma2: v[0] > 0 ? v[0] : 0.5, kappa: v.length > 1 && v[1] > 0 ? v[1] : 0.3 };
}
// JS twin: perceptual roughness (after three's 0.0525 floor), the shading normal's per-pixel differences dx / dy (vec3)
export function specAARoughness(rough, dx, dy, o = SPEC_AA) {
  const variance = o.sigma2 * (dx[0] ** 2 + dx[1] ** 2 + dx[2] ** 2 + dy[0] ** 2 + dy[1] ** 2 + dy[2] ** 2);
  const a = rough * rough;
  return Math.min(Math.pow(sat01(a * a + Math.min(2 * variance, o.kappa)), 0.25), 1);
}
// three's line in lights_physical_fragment (r186) and what replaces it (uWsSpecAA = (sigma2, kappa))
export const SPEC_AA_THREE = 'material.roughness += geometryRoughness;';
export const SPEC_AA_GLSL = /* glsl */`
	{
		vec3 saaDx = dFdx( normal ), saaDy = dFdy( normal );
		float saaVar = uWsSpecAA.x * ( dot( saaDx, saaDx ) + dot( saaDy, saaDy ) );
		float saaA = material.roughness * material.roughness;
		material.roughness = sqrt( sqrt( saturate( saaA * saaA + min( 2.0 * saaVar, uWsSpecAA.y ) ) ) );
	}
`;
// lights_physical_fragment with SPEC_AA_GLSL in place of three's geometric term (lightmap.js, only when on)
export function specAAChunk(physical) {
  if (physical.split(SPEC_AA_THREE).length !== 2) throw new Error('three.js lights_physical_fragment changed: update SPEC_AA');
  return physical.replace(SPEC_AA_THREE, SPEC_AA_GLSL);
}

// ---- X1: the exterior sun as a shadowmask (Docs/PLAN_BLENDER_BAKE.md "X1 sun") ---------------------------------------
// A Cycles bake of an exterior can take its sun OUT of the lightmap (light_bake.py job sun_mask): the colour atlas then
// holds the sky, the bounces and every other lamp (the MonoSH direction and SH specular with them), and a second texture
// per atlas, the sun's VISIBILITY V (0..1: the fraction of the sun's disc a texel sees, leaf cut-outs and soft penumbrae
// included, baked by Cycles at sun_mask scale x the lightmap's density, same UVs: the lightmap entry's own
// coordinateScaleBias, uv' = uv * sb.xy + sb.zw over the whole mask). The viewer adds the sun back LIVE through three's
// own directional loop (RE_Direct: the shading normal, normal maps, GGX specular), its light times V:
//   E_sun = uWsSunK x (the scene's sun light: colour x intensity) x V x max(0, n . s)
// uWsSunK = the bake's sun irradiance over the light's (cycles_lightmaps.mjs asset.extras.webship_cycles.sun.irradiance;
// 1 when lights.json says the same, which the intake makes it). Near the visitor (?sunnear=<radius m>[,<map px>]) the
// sun's real-time shadow map (main.js: the baked-sun light's ortho box re-centred on the viewer) takes over from the mask:
//   V' = mix( V, shadow map, w ),  w = 1 - smoothstep( radius x (1 - fade), radius, |p - camera| )
// so plant shadows and leaf dapples are as sharp as the map near the viewer and the baked mask carries the distance.
// ?sunmask=0: the live sun with V = 1 (debug: no shadow at all); ?sunmask=flat: the old path, the sun's light not added
// (the atlas lacks it: debug only).
export const SUN_MASK = { on: true, flat: false, near: 0, mapSize: 2048, fade: 0.3, spec: 1 };
export function sunMaskOptions(maskParam, nearParam, specParam = null) {
  const o = { on: true, flat: false, near: 0, mapSize: 2048, fade: 0.3, spec: 1 };
  if (specParam !== null && specParam !== undefined && specParam !== '' && Number(specParam) >= 0) o.spec = Number(specParam);
  if (maskParam === 'flat') { o.on = false; o.flat = true; }
  else if (maskParam === '0' || maskParam === 'off') o.on = false;
  const v = String(nearParam ?? '').split(',').filter(x => x !== '').map(Number);
  if (v.length && v[0] > 0) o.near = v[0];
  if (v.length > 1 && v[1] >= 256) o.mapSize = 2 ** Math.round(Math.log2(Math.min(v[1], 8192)));
  if (v.length > 2 && v[2] > 0 && v[2] <= 1) o.fade = v[2];
  return o;
}
// JS twins (tests): the near weight at a distance from the camera, and the visibility the shader ends with
export function sunNearWeight(dist, o = SUN_MASK) {
  if (!(o.near > 0)) return 0;
  const a = o.near * (1 - o.fade), b = o.near;
  const t = Math.min(Math.max((dist - a) / Math.max(b - a, 1e-6), 0), 1);
  return 1 - t * t * (3 - 2 * t);
}
export function sunVisibility(mask, shadow, dist, o = SUN_MASK) {
  const v = o.on ? mask : 1;
  const w = sunNearWeight(dist, o);
  return v + (shadow - v) * w;
}
// the ortho box of the near shadow map: centred on the viewer, re-centred when the viewer has moved a quarter radius;
// half-width 1.3 radius covers every point within `radius` of the viewer from anywhere within that quarter.
// Returns { recentre: bool, half } for the viewer at `pos` (Vector3-like) given the box centre now (or null).
export function sunNearBox(pos, centre, o = SUN_MASK) {
  const half = o.near * 1.3;
  if (!centre) return { recentre: true, half };
  const dx = pos.x - centre.x, dy = pos.y - centre.y, dz = pos.z - centre.z;
  return { recentre: Math.sqrt(dx * dx + dy * dy + dz * dz) > 0.25 * o.near, half };
}
// GLSL, at the head of lights_fragment_begin for a masked material (lightmap.js WS_SUN_MASK): the mask at this
// fragment, the near weight, and the masked sun's irradiance (for specular occlusion's ao, SO_AO_SUN). uWsSunDir = the
// direction toward the sun (lightmap.js FILL), uWsSunE = the bake's sun irradiance (three's units), uWsSunNear = (radius,
// inner radius, on, 0). Instanced copies read uLmScaleBias from their varying (same name).
export const SUN_MASK_GLSL = /* glsl */`
	#ifdef WS_SUN_MASK
		#ifdef WS_SUN_MASK_ON
			float wsSunVis = texture2D( wsSunMask, vLightMapUv * uLmScaleBias.xy + uLmScaleBias.zw ).r;
		#else
			float wsSunVis = 1.0;
		#endif
		float wsSunNear = uWsSunNear.z > 0.0 ? 1.0 - smoothstep( uWsSunNear.y, uWsSunNear.x, distance( vWsPos, cameraPosition ) ) : 0.0;
		vec3 wsSunIrr = uWsSunE * wsSunVis * max( dot( inverseTransformDirection( normal, viewMatrix ), uWsSunDir ), 0.0 );
		float wsSunR = 0.0;   // the directional loop's own roughness, put back after the sun (unrolled: declared once here)
		vec3 wsSunS = vec3( 0.0 );   // the specular before the sun: its GGX x uWsSunNear.w (?sunspec=)
		vec3 wsSunD = vec3( 0.0 );   // the diffuse before the sun: its share x (1 - the specular layer's albedo at N.V)
	#endif
`;
// three's shadow line in the directional loop (r186) and what a masked material does instead: the mask, the shadow map
// over it near the viewer, times uWsSunK (the bake's sun over the light's)
export const SUN_SHADOW_THREE = 'directLight.color *= ( directLight.visible && receiveShadow ) ? getShadow( directionalShadowMap[ i ], directionalLightShadow.shadowMapSize, directionalLightShadow.shadowIntensity, directionalLightShadow.shadowBias, directionalLightShadow.shadowRadius, vDirectionalShadowCoord[ i ] ) : 1.0;';
const SUN_INFO_THREE = 'getDirectionalLightInfo( directionalLight, directLight );';
// lights_fragment_begin (as lightmap.js patches it) -> the masked material's: the prefix, then in the directional loop
// either the shadow line replaced (a shadow map is compiled: USE_SHADOWMAP) or the mask alone (none)
export function sunMaskBegin(begin) {
  if (begin.split(SUN_SHADOW_THREE).length !== 2 || begin.split(SUN_INFO_THREE).length !== 2) {
    throw new Error('three.js lights_fragment_begin changed: update lightmap_decode.js SUN_MASK');
  }
  const masked = '\n\t\t#ifdef WS_SUN_MASK\n\t\tdirectLight.color *= uWsSunK * mix( wsSunVis, ( directLight.visible && receiveShadow ) ? ' +
    SUN_SHADOW_THREE.slice(SUN_SHADOW_THREE.indexOf('getShadow'), SUN_SHADOW_THREE.lastIndexOf(':')).trim() +
    ' : 1.0, wsSunNear );\n\t\t#else\n\t\t' + SUN_SHADOW_THREE + '\n\t\t#endif\n';
  const noMap = '\n\t\t#if defined( WS_SUN_MASK ) && !( defined( USE_SHADOWMAP ) && ( UNROLLED_LOOP_INDEX < NUM_DIR_LIGHT_SHADOWS ) )\n' +
    '\t\tdirectLight.color *= uWsSunK * wsSunVis;\n\t\t#endif\n';
  const out = begin.replace(SUN_SHADOW_THREE, masked).replace(SUN_INFO_THREE, SUN_INFO_THREE + noMap);
  // the sun's GGX lobe at the material's OWN roughness (roughnessFactor: factor x map), not the one specular AA widened:
  // a thin polished frame (the Pavilion's glazing mullions) widened to 0.5-1 caught the sun's 0.5-degree disc over its
  // whole viewer-facing side, bright lines Cycles does not have (glass regions +0.07 to +0.20 stop; the Fidelity pass met
  // the same on the Classroom's chrome under SH specular). Only the directional loop's first RE_Direct, i.e. the sun
  const [head, tail] = [out.slice(0, out.indexOf(SUN_INFO_THREE)), out.slice(out.indexOf(SUN_INFO_THREE))];
  if (!tail.includes(SUN_RE_DIRECT)) throw new Error('three.js lights_fragment_begin changed: update lightmap_decode.js SUN_MASK (RE_Direct)');
  return SUN_MASK_GLSL + head + tail.replace(SUN_RE_DIRECT, SUN_RE_DIRECT_OWN);
}
// The sun's diffuse also takes the view-dependent energy split three's INDIRECT diffuse has (RE_IndirectSpecular_Physical:
// diffuse x (1 - single - multiple scattering of the dielectric specular at N.V), Cycles' Principled does the same for
// any light): as part of the lightmap the sun had it; through RE_Direct alone ((1 - F) at V.H) a glossy floor seen at a
// grazing angle read 0.09 stop over its pre-X1 level (the Pavilion pool view's travertine, grass and hills)
const SUN_RE_DIRECT = 'RE_Direct( directLight, geometryPosition, geometryNormal, geometryViewDir, geometryClearcoatNormal, material, reflectedLight );';
const SUN_RE_DIRECT_OWN = '\n\t\t#ifdef WS_SUN_MASK\n\t\twsSunR = material.roughness;\n\t\twsSunS = reflectedLight.directSpecular;\n\t\twsSunD = reflectedLight.directDiffuse;\n\t\tmaterial.roughness = clamp( roughnessFactor, 0.0525, 1.0 );\n\t\t' +
  SUN_RE_DIRECT + '\n\t\tmaterial.roughness = wsSunR;\n\t\treflectedLight.directSpecular = wsSunS + uWsSunNear.w * ( reflectedLight.directSpecular - wsSunS );\n\t\t{\n\t\t\tvec3 wsSs = vec3( 0.0 ), wsMs = vec3( 0.0 );\n\t\t\tcomputeMultiscattering( material.dfg, material.specularColor, material.specularF90, wsSs, wsMs );\n\t\t\treflectedLight.directDiffuse = wsSunD + ( reflectedLight.directDiffuse - wsSunD ) * ( 1.0 - ( wsSs + wsMs ) );\n\t\t}\n\t\t#else\n\t\t' + SUN_RE_DIRECT + '\n\t\t#endif\n';
// specular occlusion's ao on a masked material without probe normalisation: the sun moved out of the lightmap is still
// light on the surface (the ao the lightmap gave before X1); with normalisation the ratio stays the lightmap's (indirect
// on both sides: probes.js calibrates on the same lightmap)
export const SO_AO_SUN = 'float soAo = saturate( dot( irradiance + wsSunIrr, vec3( 0.2126, 0.7152, 0.0722 ) ) / uWsSoRef );';
// ... and probe normalisation's ratio on a masked material: the lightmap's irradiance + the masked sun, as the lightmap
// held it before X1 (plant_ambient.js FLOOR_SUN gives the calibration's floor readings the same sun). Measured: with the
// ratio on the sun-less lightmap the calibration dropped and every reflection in shade brightened (the Pavilion's glass
// regions, which look at its glossy interior, +0.1 to +0.2 stop)
export const PN_RAW_LINE = 'float pnRaw = max( dot( irradiance, vec3( 0.2126, 0.7152, 0.0722 ) ), 0.0 ) / pnPr;';
export const PN_RAW_SUN = 'float pnRaw = max( dot( irradiance + wsSunIrr, vec3( 0.2126, 0.7152, 0.0722 ) ), 0.0 ) / pnPr;';

// The shaded point in world space (vWsPos: lightmap.js BOX_PROJECT, SSR's ray origin), written after three's
// worldpos_vertex. An InstancedMesh's copies are placed by instanceMatrix (compress.mjs instancing: desks, chairs; grass;
// impostor cards), which three applies between `transformed` and modelMatrix: without it every copy read its reflection
// as if it stood at the mesh's own origin (the Classroom's instanced desk tops 0.11 stop darker than the same scene
// served un-instanced, ?raw=1; Docs/PLAN_BLENDER_BAKE.md "Fidelity pass"). lightmap.js writes it,
// impostors.js rewrites it.
export const WS_POS_VERT = `
#ifdef USE_INSTANCING
vWsPos = ( modelMatrix * instanceMatrix * vec4( transformed, 1.0 ) ).xyz;
#else
vWsPos = ( modelMatrix * vec4( transformed, 1.0 ) ).xyz;
#endif`;
