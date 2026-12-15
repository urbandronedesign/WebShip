// UE Lightmass lightmaps in three.js (WebGLRenderer): decodes glTF extension EPIC_lightmap_textures (UE glTF
// exporter, bExportLightmaps). Per node: { lightmap: i } -> root lightmaps[i] = { texture {index, texCoord},
// lightmapScale, lightmapAdd, coordinateScaleBias }. The texture is UE's HQ lightmap: top half coefficient 0, bottom
// half coefficient 1. Decode = GetLightMapColorHQ (Engine/Shaders/Private/LightmapCommon.ush, lightmap_decode.js):
// with the directional term (coefficient 1 dotted with the shading normal) when the entry carries coefficient 1's
// scale / add (lightmapScale1 / lightmapAdd1), else UE's own constant Directionality 0.6 (?dirlm=0 forces it).
// UE: diffuse = albedo * lightmap; three: diffuse = irradiance * albedo / PI, hence * PI.
// Meshes without a lightmap: the sun / sky fill below, or per mesh the probes' irradiance (probes.js, uniform wsSh[9]).
// Reflections: an optional local probe per material (reflections.js): its PMREM cube as envMap, box-projected
// (parallax-corrected) in the probe's box; the environment's diffuse part is dropped (the lightmap has it).
import * as THREE from 'three';
import { kelvinToRGB } from './lights.js';
import { applyWind, noWindFor, isFoliage } from './wind.js';
import { A2C, useA2C, A2C_ALPHATEST_GLSL, LEAF_THROUGH_GLSL, LEAF_SHADE, leafTransmittance, glslFloat, LEAF_VAR_OPTS, leafVarUniform, LEAF_VAR_VERT_DECL, LEAF_VAR_VERT_MAIN, LEAF_VAR_FRAG_DECL,
  LEAF_VAR_FRAG_COLOR, LEAF_VAR_FRAG_AO } from './foliage.js';
import { DECODE_GLSL as DECODE, LIGHTMAP_COLOR_SPACE, SPEC_OCC_GLSL, SPEC_OCC, specOccUniforms, setSpecOcclusion, hasDirectional, coef1, LM_OPTS,
  WS_LAYER_INST_GLSL, layerDeclGLSL, layerGLSL, PROBE_NORM, probeNormVec, patchProbeNorm, SPEC_AA, specAAChunk,
  lmDirMode, SH_SPEC, SH_SPEC_GLSL, shSpecVec, WS_POS_VERT, SUN_MASK, sunMaskBegin, SO_AO_LINE, SO_AO_SUN, PN_RAW_LINE, PN_RAW_SUN, entryForSet, setTextureIndices } from './lightmap_decode.js';
import { probeShUniform } from './probes.js';
import { layerRoom } from './light_layers_plan.js';
import { BICUBIC, BICUBIC_GLSL, bicubicChunk } from './lightmap_bicubic.js';
import { PLANT_AMB_VERT_DECL, PLANT_AMB_VERT_MAIN, PLANT_AMB_FRAG_DECL, PLANT_AMB_MIX_GLSL, leafSpecFor } from './plant_ambient.js';
import { CANOPY, CANOPY_OPTS, canopyWeight, canopyUp, CANOPY_VERT_DECL, CANOPY_VERT_MAIN, CANOPY_FRAG_DECL, CANOPY_BEGIN_GLSL, canopyReflection } from './canopy.js';
import { SSR_OPTS, SSR_U, ssrDefines, ssrWanted, patchSsr } from './ssr.js';
import { VEG, isVegMaterial, vegUniforms, vegHasAttr, VEG_VERT_DECL, VEG_VERT_MAIN, VEG_FRAG_DECL, VEG_GLSL } from './vegetation.js';
import { GLASS_OPTS, glassRule, glassMarker, markerGlass, GLASS_FRESNEL_GLSL, GLASS_MARKER_GLSL, markFlatGlass, responseUniforms, GLASS_CYCLES_DECL, GLASS_CYCLES_GLSL, markGlassAreas } from './transparency.js';
export { LM_OPTS, setSpecOcclusion, WS_POS_VERT, SUN_MASK };

// box projection: intersect the reflection ray from the shaded point with the probe box, look up the direction
// from the capture point to that hit (world space)
const BOX_PROJECT = /* glsl */`
			reflectVec = transformDirectionByInverseViewMatrix( reflectVec, viewMatrix );
			#ifdef WS_BOX_PROBE
				vec3 bpDir = normalize( reflectVec );
				vec3 bpMax = ( uProbeMax - vWsPos ) / bpDir;
				vec3 bpMin = ( uProbeMin - vWsPos ) / bpDir;
				vec3 bpFar = max( bpMax, bpMin );
				float bpT = min( min( bpFar.x, bpFar.y ), bpFar.z );
				reflectVec = vWsPos + bpDir * bpT - uProbePos;
			#endif
`;

function patchedChunks() {
  let maps = THREE.ShaderChunk.lights_fragment_maps;
  const sample = /vec4 lightMapTexel = texture2D\( lightMap, vLightMapUv \);\s*vec3 lightMapIrradiance = lightMapTexel\.rgb \* lightMapIntensity;/;
  if (!sample.test(maps)) throw new Error('three.js lights_fragment_maps changed: update lightmap.js');
  maps = maps.replace(sample, '__WS_DECODE__');     // per material: the base decode (+ the lighting layers, light_layers.js)
  maps = maps.replace('iblIrradiance += getIBLIrradiance( geometryNormal );', '');   // lightmap = the indirect light
  // specular occlusion (lightmap_decode.js): the probe radiance is added AFTER the diffuse indirect is known
  const RAD = 'radiance += iblRadiance;';
  if (maps.split(RAD).length !== 2) throw new Error('three.js lights_fragment_maps changed: update lightmap.js');
  maps = maps.replace(RAD, '') + SH_SPEC_GLSL + SPEC_OCC_GLSL;   // SH specular (C4): compiled only under WS_SH_SPEC
  const mapsT = maps;
  maps = mapsT.replace('__WS_DECODE__', DECODE);
  let env = THREE.ShaderChunk.envmap_physical_pars_fragment;
  const line = 'reflectVec = transformDirectionByInverseViewMatrix( reflectVec, viewMatrix );';
  if (env.split(line).length !== 2) throw new Error('three.js envmap_physical_pars_fragment changed: update lightmap.js');
  env = env.replace(line, BOX_PROJECT);             // getIBLRadiance (the anisotropic variant isn't used here)
  const noIbl = THREE.ShaderChunk.lights_fragment_maps.replace('iblIrradiance += getIBLIrradiance( geometryNormal );', '').replace(RAD, '');
  const fill = noIbl + FILL_GLSL + SPEC_OCC_GLSL, irr = noIbl + IRR_GLSL + SPEC_OCC_GLSL;
  // a plant with its own ambient (plant_ambient.js, VEGETATION.md item 2): the SH x the plant's rgb, the probe x its mixing
  const irrPlant = noIbl + IRR_GLSL.replace('max( shGetIrradianceAt( wsN, wsSh ), vec3( 0.0 ) )',
    'max( shGetIrradianceAt( wsN, wsSh ), vec3( 0.0 ) ) * vWsPlantAmb.rgb') + PLANT_AMB_MIX_GLSL + SPEC_OCC_GLSL;
  if (!irrPlant.includes('vWsPlantAmb.rgb')) throw new Error('lightmap.js IRR_GLSL changed: update the plant ambient');
  // lightmapped materials with WS_NO_DIRECT: no directional light (the baked sun is in the lightmap)
  const dirLine = '#if ( NUM_DIR_LIGHTS > 0 ) && defined( RE_Direct )';
  let begin = THREE.ShaderChunk.lights_fragment_begin;
  if (begin.split(dirLine).length !== 2) throw new Error('three.js lights_fragment_begin changed: update lightmap.js');
  begin = begin.replace(dirLine, dirLine + ' && !defined( WS_NO_DIRECT )');
  // foliage (WS_TRANSLUCENT): the directional lights' light through the leaf, after the loop's own RE_Direct (only the
  // first RE_Direct after dirLine: the directional loop). directLight.color already carries the shadow.
  const [head, tail] = begin.split(dirLine);
  const re = 'RE_Direct( directLight, geometryPosition, geometryNormal, geometryViewDir, geometryClearcoatNormal, material, reflectedLight );';
  if (!tail.includes(re)) throw new Error('three.js lights_fragment_begin changed: update lightmap.js');
  begin = head + dirLine + tail.replace(re, re + LEAF_GLSL);
  // ... and its shadow lookup offset toward the sun on both faces (see LEAF_SHADOW_GLSL)
  let shadowVert = THREE.ShaderChunk.shadowmap_vertex;
  const nLine = 'vec3 shadowWorldNormal = transformNormalByInverseViewMatrix( transformedNormal, viewMatrix );';
  if (shadowVert.split(nLine).length !== 2) throw new Error('three.js shadowmap_vertex changed: update lightmap.js');
  shadowVert = shadowVert.replace(nLine, nLine + LEAF_SHADOW_GLSL);
  // canopy normals (canopy.js, VEGETATION.md item 4): geometryNormal bent toward the plant's canopy right where three
  // declares it; the light through the leaf and the reflection keep the card (wsCardN). Separate chunks, so a material
  // without the canopy (?canopy=0, every non-plant) compiles the exact text it did before.
  const gLine = 'vec3 geometryNormal = normal;';
  if (begin.split(gLine).length !== 2) throw new Error('three.js lights_fragment_begin changed: update lightmap.js (canopy)');
  const leafCard = LEAF_GLSL.split('geometryNormal').join('wsCardN');
  const beginCanopy = (head + dirLine + tail.replace(re, re + leafCard)).replace(gLine, gLine + CANOPY_BEGIN_GLSL);
  // a Blender scene's plants (vegetation.js, Docs/PLAN_BLENDER_BAKE.md X2): the irradiance volume is their whole diffuse light
  const veg = noIbl + VEG_GLSL + SPEC_OCC_GLSL;
  const canopy = { fill: canopyReflection(fill, 'fill'), irr: canopyReflection(irr, 'irr'), irrPlant: canopyReflection(irrPlant, 'irrPlant'),
    begin: beginCanopy, end: canopyReflection(THREE.ShaderChunk.lights_fragment_end, 'lights_fragment_end') };
  // X1 (lightmap_decode.js SUN_MASK): a masked Cycles material takes the scene's sun live, times its baked visibility
  const beginSun = sunMaskBegin(begin);
  return { maps, mapsT, env, fill, irr, irrPlant, veg, begin, beginSun, shadowVert, canopy, physical: specAAChunk(THREE.ShaderChunk.lights_physical_fragment) };
}
let CHUNKS = null;

// specular occlusion's shared uniforms (main.js setSpecOcclusion: the reference follows the exposure, k = ?specocc)
const SO_UNIFORMS = { uWsSoRef: { value: specOccUniforms().ref }, uWsSoK: { value: specOccUniforms().k } };
SPEC_OCC.listeners.add(({ k, ref }) => { SO_UNIFORMS.uWsSoRef.value = ref; SO_UNIFORMS.uWsSoK.value = k; });
// probe normalisation (lightmap_decode.js PROBE_NORM) and specular AA (SPEC_AA): shared uniforms, set from PROBE_NORM /
// SPEC_AA when a material is made (main.js sets both before the scene loads; a later change of the objects reaches the
// next material made, and setProbeNormUniforms / setSpecAAUniforms push it to every one already made)
const PN_UNIFORMS = { uWsPn: { value: new THREE.Vector3() }, uWsPnR: { value: new THREE.Vector2() } };
export function setProbeNormUniforms() { const [a, b] = probeNormVec(PROBE_NORM); PN_UNIFORMS.uWsPn.value.set(...a); PN_UNIFORMS.uWsPnR.value.set(...b); }
const SAA_UNIFORMS = { uWsSpecAA: { value: new THREE.Vector2() } };
// X1 (SUN_MASK): shared by every masked material. uWsSunK = the bake's sun irradiance over the scene light's (main.js
// setSunMaskUniforms, 1 until then), uWsSunE = the bake's sun irradiance (three's units: specular occlusion's ao),
// uWsSunNear = (radius, inner radius, on, the sun's specular scale ?sunspec=) of the near shadow map
export const SUN_U = { uWsSunK: { value: new THREE.Color(1, 1, 1) }, uWsSunE: { value: new THREE.Color(0, 0, 0) },
  uWsSunNear: { value: new THREE.Vector4(0, 0, 0, 1) } };
export function setSunMaskUniforms({ k, e } = {}) {
  if (k) SUN_U.uWsSunK.value.copy(k);
  if (e) SUN_U.uWsSunE.value.copy(e);
  SUN_U.uWsSunNear.value.set(SUN_MASK.near, SUN_MASK.near * (1 - SUN_MASK.fade), SUN_MASK.near > 0 ? 1 : 0, SUN_MASK.spec);
}
// SH specular (lightmap_decode.js SH_SPEC, C4): one shared uniform (k, rough0, rough1, share)
const SHS_UNIFORMS = { uWsShSpec: { value: new THREE.Vector4(...shSpecVec()) } };
export function setShSpecUniforms() { SHS_UNIFORMS.uWsShSpec.value.set(...shSpecVec(SH_SPEC)); }
export function setSpecAAUniforms() { SAA_UNIFORMS.uWsSpecAA.value.set(SPEC_AA.sigma2, SPEC_AA.kappa); }
setProbeNormUniforms(); setSpecAAUniforms();

const materialCache = new Map();
let glassHook = null;                       // glass.js: called with every glass material made (variant / scenario switches rebuild them)
export function setGlassHook(fn) { glassHook = fn; }

// Meshes WITHOUT a lightmap (foliage, small props: UE lights them from its volumetric lightmap, which isn't
// exported): the baked (Static) sun, unshadowed, plus a sky/ground fill measured at eye level once the scene is
// up (setUnlitFill) replace the probe's diffuse, which alone left them ~100x darker than the lightmapped floor.
// Shared uniform objects: setUnlitFill updates every material already compiled.
export const FILL = {
  on: false,
  uWsSunDir: { value: new THREE.Vector3(0, 1, 0) },   // towards the sun, world
  uWsSun: { value: new THREE.Color(0, 0, 0) },        // irradiance (lux, the lightmaps' scale)
  uWsSky: { value: new THREE.Color(0, 0, 0) },        // irradiance on an up-facing surface
  uWsGround: { value: new THREE.Color(0, 0, 0) },     // ... on a down-facing one
};
// lights.json: the Static directional light (its direct light is in the lightmaps, nowhere else).
// shadowed: the caller adds that sun as a real shadow-casting light for the meshes without a lightmap (main.js
// addBakedSun); the fill then holds only the sky / ground, and lightmapped materials skip directional lights
// (WS_NO_DIRECT: their sun is baked). Unshadowed, the fill's sun lit every leaf: under a 6-degree golden-hour sun
// the plants glowed while the baked floor next to them lay in shade (Serre_GRP01, 2026-12-10).
// Returns null, or { toSun (Vector3), color (Color, with the colour temperature), intensity }.
export function setUnlitSun(lights, { shadowed = false } = {}) {
  const sun = (lights || []).find(l => l.type === 'directional' &&
    String(l.mobility || '').toLowerCase().includes('static'));
  if (!sun || !(sun.intensity > 0)) return null;
  const color = new THREE.Color().setRGB(...(sun.color || [1, 1, 1]));
  // the colour temperature too (golden hour: 3200 K), as lights.js does for live lights
  if (sun.use_temperature && sun.temperature) color.multiply(kelvinToRGB(sun.temperature));
  FILL.uWsSunDir.value.set(...sun.direction).negate().normalize();
  if (!shadowed) FILL.uWsSun.value.copy(color).multiplyScalar(sun.intensity);
  FILL.shadowedSun = shadowed;
  FILL.on = true;
  return { toSun: FILL.uWsSunDir.value.clone(), color, intensity: sun.intensity };
}
export function setUnlitFill(sky, ground) { FILL.uWsSky.value.copy(sky); FILL.uWsGround.value.copy(ground); }
const FILL_GLSL = /* glsl */`
	{
		vec3 wsN = inverseTransformDirection( geometryNormal, viewMatrix );
		float nd = dot( wsN, uWsSunDir );
		irradiance += uWsSun * ( max( nd, 0.0 ) + WS_WRAP * max( -nd, 0.0 ) )
			+ mix( uWsGround, uWsSky, wsN.y * 0.5 + 0.5 );
	}
`;
// the same with the probes' irradiance at this mesh (probes.js) for the sky / ground fill: geometryNormal is the
// shading normal here (three sets it after normal_fragment_maps), so normal maps see the probes' gradient. Clamped:
// a bright sun lobe in the SH rings negative on the far side.
const IRR_GLSL = /* glsl */`
	{
		vec3 wsN = inverseTransformDirection( geometryNormal, viewMatrix );
		float nd = dot( wsN, uWsSunDir );
		irradiance += uWsSun * ( max( nd, 0.0 ) + WS_WRAP * max( -nd, 0.0 ) )
			+ max( shGetIrradianceAt( wsN, wsSh ), vec3( 0.0 ) );
	}
`;

// Foliage under the shadowed baked sun (FILL.shadowedSun: a real DirectionalLight with a shadow map, main.js
// addBakedSun). Two things UE's two-sided foliage does that three's plain lit material does not:
// - LEAF_GLSL: light through the leaf. A card turned away from the sun got nothing from it (only the probes' SH,
//   mostly sky: grey-blue); UE's foliage transmits the sun, tinted by the leaf (TWOSIDED_FOLIAGE: SubsurfaceColor,
//   here the albedo), which is what makes back-lit fronds glow warm under a low sun. First a constant 0.35 x saturate(-N.L);
//   now UE's own shape (foliage.js LEAF_THROUGH_GLSL, VEGETATION.md item 3): a wrapped back-face term times a scatter
//   lobe toward the sun times a transmittance per material class, with the same shadow as the lit side.
// - LEAF_SHADOW_GLSL: three offsets the shadow lookup along the VERTEX normal (shadowNormalBias, 3 cm here), which a
//   double-sided card never flips. On every card whose front faces away from the sun that pushed the lookup 3 cm behind
//   the leaf itself, so the leaf shadowed itself, lit side included: no sun at all, wherever it stood. Turned toward
//   the sun, the offset lands in front of the leaf on both faces.
//   Measured together (Serre_GRP01, a view toward the low sun): the non-palm foliage went from hue 108 / saturation
//   0.09 (grey-green) to hue 58 / 0.18 (warm), Docs/VEGETATION.md.
const LEAF_GLSL = LEAF_THROUGH_GLSL;
// LEAF_SPEC (plant_ambient.js leafSpecFor; ?leafspec=<k> overrides): with the plant ambient (item 2, default) the probe
// reflection stays at 1 on foliage and UE's capture mixing scales it per plant; with ?plantamb=0 it is the 0.25 stopgap below.
// The stopgap's story: a STOPGAP for the missing canopy occlusion of the probe reflection.
// A leaf (roughness 0.5-0.6, F0 0.04) reflects the probe, and a greenhouse probe is mostly sky: about 3x the light the
// leaf's own diffuse gets, so the sky's reflection outweighed the leaf's colour (Serre_GRP01 palms: saturation 0.61 in
// the texture, 0.20 on screen, 0.57 with no probe reflection; a white / cyan veil). UE scales its captures by the
// pixel's volumetric lightmap over the capture's average brightness (ReflectionEnvironmentShared.ush
// ComputeMixingWeight, rough surfaces), and the volumetric lightmap is dark inside a canopy. The probes' SH here is
// interpolated from the same probes, so that ratio would be ~1: nothing to scale by until the plants get an occluded
// irradiance (Docs/VEGETATION.md, plan item 2, now done). 0.25 measured: palm view foliage saturation 0.23 -> 0.40 (UE 0.67).
const LEAF_SHADOW_GLSL = /* glsl */`
	#ifdef WS_TRANSLUCENT
		shadowWorldNormal *= dot( shadowWorldNormal, uWsSunDir ) < 0.0 ? - 1.0 : 1.0;
	#endif
`;

// Clear glass: UE's translucent glass exports as a white BLEND material at 10-25 % opacity with ior 1 (no
// reflection at all), which three draws as a milky veil over the view. Drawn instead as UE's glass looks: the scene
// behind it barely dimmed, plus a Fresnel reflection of the probe / sky (ior 1.5) that isn't faded by the opacity:
// black diffuse, premultiplied-style blending (src ONE: the reflection as is; dst 1 - alpha: a light dimming).
// Which materials (transparency.js isClearGlassMaterial): metalness is ignored (a see-through metal doesn't exist, and
// Twinmotion's greenhouse film, plastic_serre6 in Serre_GRP01, comes through Datasmith as metallic 1 = a 42 % chrome
// mirror of the whole interior). The dimming follows the pane's Fresnel (transparency.js GLASS_FRESNEL_GLSL; ?glass=old:
// the constant 0.08 alone).
// With the export's marker (transparency.js glassMarker, Docs/UE_TO_WEBXR.md section 9) the same look takes every value
// from the marker instead: its opacity (no 0.08 cap: Serre's film is 0.42, as UE now draws it), its sidedness (a
// double-sided pane drawn once, a one-sided slab one-sided), F0 = 0.08 x its specular at its ior, its own Fresnel
// opacity and UE's blend (GLASS_MARKER_GLSL: the light weighed by the alpha; not GLASS_FRESNEL_GLSL), the glTF
// roughnessFactor as loaded. Its tint is not drawn: UE's
// realtime glass is black (GlassDiffuse 0) and the tint only reaches the bake; it is kept for the Glass tab (glass.js).
const GLASS_ALPHA = 0.08;
// would makeClearGlass give this material three's transmission (the Cycles glass' linear composite)? Pure on the marker
export function needsPhysical(src) {
  if (!src || src.isMeshPhysicalMaterial || !glassRule(src)) return false;
  const k = glassRule(src) === 'marker' ? glassMarker(src) : null;
  const big = !((src.userData && src.userData.wsGlassM2) < GLASS_OPTS.minM2);
  return !!(k && k.response && GLASS_OPTS.cycles && GLASS_OPTS.linear && big);
}
function toPhysical(src) {
  const p = new THREE.MeshPhysicalMaterial();
  THREE.MeshStandardMaterial.prototype.copy.call(p, src);    // the standard fields; the physical ones at their defaults
  p.userData = JSON.parse(JSON.stringify(src.userData || {}));
  return p;
}

function makeClearGlass(c, src) {
  const k = glassRule(src) === 'marker' ? glassMarker(src) : null;
  c.color.setRGB(0, 0, 0);
  c.metalness = 0;
  c.metalnessMap = null;
  if (k) {
    const g = markerGlass(k);
    c.opacity = g.opacity;
    if ('ior' in c) c.ior = g.ior;
    if (c.specularColor) { c.specularIntensity = 1; c.specularColor.setScalar(g.specularScale); }
    c.side = g.side === 'double' ? THREE.DoubleSide : THREE.FrontSide;
    c.forceSinglePass = g.singlePass;          // one sheet of triangles: two-sided in ONE draw (the contract)
    c.userData.wsGlassMarker = { fresnel: g.fresnel, tint: k.tint };
    // Cycles glass (transparency.js glassResponse): a white mirror weighed by R in the shader, the view behind kept by
    // T. Both faces: Cycles' light crosses a slab pane twice (the Pavilion's panes are 3 cm boxes), so a one-sided
    // marker pane is drawn back faces then front (two passes); a sheet (the pool's surface) stays one pass
    // only composited in linear light (desktop): blended in display space (the Quest tier) the response read +1.2 to +1.9
    // stops on the Pavilion's glass and +1.3 on its pool, worse than the UE look, which that tier keeps (?glasslinear=1
    // takes the transmission pass there too; ?glasscycles=blend forces the blend, for measuring)
    const big = !((src.userData && src.userData.wsGlassM2) < GLASS_OPTS.minM2);   // unknown surface: big
    if (k.response && GLASS_OPTS.cycles && ((GLASS_OPTS.linear && big) || GLASS_OPTS.blend)) {
      c.color.setRGB(1, 1, 1);
      c.metalness = 1;
      c.side = THREE.DoubleSide;
      // the reflection on the geometric normal: the Pavilion panes' baked normal maps (a 2 % noise bump in Blender, on
      // the grazing gloss only) turned a mirror into sheets of glints (glass +2.4 stops); UE's look hid them under its
      // 0.04 x alpha reflection
      c.normalMap = null;
      c.userData.wsGlassCycles = responseUniforms(k.response);
      // desktop: composited in scene-linear light. Blended, the pane adds R x its reflection to the view behind AFTER
      // both went through the tone curve and the sRGB encode (three tone-maps in every material's shader): a concave
      // curve, so the sum read up to a stop over Cycles' on the Pavilion pool. three's transmission pass gives the opaque
      // scene behind in linear light (one more opaque render per frame); the pane then writes R x reflection + T x behind
      // itself, alpha 1. The Quest tier keeps the UE look (no extra pass; see above)
      // a sheet (the pool's surface) gives way to what floats on it: the Pavilion's lotus leaves sit 4 mm over the water
      // and drew under it at a distance (depth precision), faded by the water's reflection
      if (k.doubleSided) { c.polygonOffset = true; c.polygonOffsetFactor = 2; c.polygonOffsetUnits = 2; }
      if (GLASS_OPTS.linear && big) {
        c.transmission = 1;
        c.thickness = 0;                       // alpha 1 under the premultiplied blend below: the pane's own value
        c.userData.wsGlassLinear = true;
      }
    }
  } else {
    c.opacity = Math.min(c.opacity, GLASS_ALPHA);
    if ('ior' in c) c.ior = 1.5;
  }
  c.blending = THREE.CustomBlending;
  c.blendSrc = THREE.OneFactor;
  c.blendDst = THREE.OneMinusSrcAlphaFactor;
  c.blendSrcAlpha = THREE.OneFactor;
  c.blendDstAlpha = THREE.OneMinusSrcAlphaFactor;
  c.depthWrite = false;
  // a pane is glass from both sides (transparency.js): Serre_GRP01's greenhouse film is one quad per pane and half the
  // walls face out, so from inside they were not drawn at all. Back faces first, then front (three); a flat mesh is drawn
  // in one pass (transparency.js markFlatGlass, at the load)
  if (!GLASS_OPTS.old && !k) c.side = THREE.DoubleSide;
  c.userData.wsGlass = true;
}

// lm.instanced: an InstancedMesh of lightmapped copies (compress.mjs): each copy's lightmap entry comes from the
// instance attributes wsLmSB / wsLmScale / wsLmAdd, passed to the fragment as varyings with the uniforms' names
const LM_INST_VERT_DECL = '\nattribute vec4 wsLmSB;\nattribute vec4 wsLmScale;\nattribute vec4 wsLmAdd;' +
  '\nvarying vec4 uLmScaleBias;\nvarying vec4 uLmScale;\nvarying vec4 uLmAdd;';
const LM_INST_VERT_MAIN = '\nuLmScaleBias = wsLmSB;\nuLmScale = wsLmScale;\nuLmAdd = wsLmAdd;';
const LM_DECL = '\nuniform vec4 uLmScaleBias;\nuniform vec4 uLmScale;\nuniform vec4 uLmAdd;\nuniform vec4 uLmScale1;\nuniform vec4 uLmAdd1;';
const LM_INST_FRAG_DECL = '\nvarying vec4 uLmScaleBias;\nvarying vec4 uLmScale;\nvarying vec4 uLmAdd;';
// ... and per vertex (merge_static.mjs: merged meshes), with the directional term when the source entries had it
const LM_INST_DIR_VERT_DECL = '\nattribute vec4 wsLmScale1;\nattribute vec4 wsLmAdd1;\nvarying vec4 uLmScale1;\nvarying vec4 uLmAdd1;';
const LM_INST_DIR_VERT_MAIN = '\nuLmScale1 = wsLmScale1;\nuLmAdd1 = wsLmAdd1;';
const LM_INST_DIR_FRAG_DECL = '\nvarying vec4 uLmScale1;\nvarying vec4 uLmAdd1;';

// The lightmap entry as attributes: per instance (compress.mjs instancing, kept as named) or per vertex (merged meshes,
// merge_static.mjs: GLTFLoader lower-cases a primitive's custom attribute names, _LM_SB -> _lm_sb). has(name) -> bool.
// Returns null, or { renames: [[glTF name, shader name]...], directional } (shader names wsLmSB / wsLmScale / wsLmAdd /
// wsLmScale1 / wsLmAdd1).
const LM_ATTRS = [['_LM_SB', 'wsLmSB'], ['_LM_SCALE', 'wsLmScale'], ['_LM_ADD', 'wsLmAdd'], ['_LM_SCALE1', 'wsLmScale1'], ['_LM_ADD1', 'wsLmAdd1']];
// the Quest set's per-instance / per-vertex entries (compress.mjs, merge_static.mjs: _LMQ_*), the same shader names
const LMQ_ATTRS = LM_ATTRS.map(([from, to]) => [from.replace('_LM_', '_LMQ_'), to]);
export function lmEntryAttributes(has, set = 'desktop') {
  const list = set === 'quest' && LMQ_ATTRS.some(([from]) => has(from) || has(from.toLowerCase())) ? LMQ_ATTRS : LM_ATTRS;
  const renames = list.map(([from, to]) => [[from, from.toLowerCase(), to].find(has), to]).filter(([from]) => from);
  const got = new Set(renames.map(([, to]) => to));
  if (!['wsLmSB', 'wsLmScale', 'wsLmAdd'].every(n => got.has(n))) return null;
  return { renames: renames.filter(([from, to]) => from !== to), directional: got.has('wsLmScale1') && got.has('wsLmAdd1') };
}

// a lightmapped (and optionally probe-reflected) copy of a glTF material; tex/lm may be null (probe only).
// irr (probes.js, lightmap-less only): { id, sh: Vector3[9] } = this mesh's own copy, lit by the probes' SH.
export function makeMaterial(src, tex, lm, lmIndex, probe, irr = null, mesh = null) {
  // a plant of a Blender scene with the vegetation volume (vegetation.js): no lightmap (its vegetation constant), no
  // probe SH, no fill; the volume and, when its geometry has it, the vertex sky occlusion (one more program)
  const veg = isVegMaterial(src);
  const vegAo = veg && VEG.aoK > 0 && !!mesh && vegHasAttr(mesh.geometry);
  if (veg) { tex = null; lm = null; irr = null; }
  const key = `${src.uuid}/${lmIndex}/${probe ? probe.index : -1}` + (irr ? `/${irr.id}` : '') + (veg ? (vegAo ? '/vegao' : '/veg') : '');
  if (materialCache.has(key)) return materialCache.get(key);
  CHUNKS = CHUNKS || patchedChunks();
  // a Cycles glass composited in linear light needs three's transmission (MeshPhysicalMaterial): a glTF material with no
  // KHR_materials_* extension loads as MeshStandardMaterial, where `transmission` does nothing and the shader's view
  // behind (transmissionSamplerMap) read black (Vol3's pendant bells: their whole silhouette black on the desktop)
  const c = needsPhysical(src) ? toPhysical(src) : src.clone();
  const u = { ...SO_UNIFORMS };
  if (glassRule(src)) makeClearGlass(c, src);
  // the pane's Fresnel dims what is behind it (transparency.js): every clear-look glass, not with real transmission;
  // the marker's glass by its own Fresnel opacity (a uniform: one program for every marked pane), never both
  const glassC = !!c.userData.wsGlassCycles && (!(c.transmission > 0) || !!c.userData.wsGlassLinear);
  const glassL = glassC && !!c.userData.wsGlassLinear;
  const glassM = !glassC && !!c.userData.wsGlassMarker && !(c.transmission > 0);
  const glassF = !glassC && !glassM && !GLASS_OPTS.old && !!c.userData.wsGlass && !(c.transmission > 0);
  if (glassF) c.defines = Object.assign({}, c.defines, { WS_GLASS_FRESNEL: '' });
  if (glassM) { c.defines = Object.assign({}, c.defines, { WS_GLASS_MARKER: '' }); u.uWsGlassFresnel = { value: c.userData.wsGlassMarker.fresnel }; }
  if (glassC) {
    const g = c.userData.wsGlassCycles;
    c.defines = Object.assign({}, c.defines, { WS_GLASS_CYCLES: '' }, glassL ? { WS_GLASS_LINEAR: '' } : {});
    u.uWsGlassC0 = { value: new THREE.Vector4(...g.c0) };
    u.uWsGlassC1 = { value: new THREE.Vector4(...g.c1) };
  }
  // screen-space reflections (ssr.js, desktop): where the specular-occlusion chunk adds the probe, not on foliage
  const ssr = ssrWanted({ on: SSR_OPTS.on, foliage: isFoliage(src) || veg }) && !!(tex || FILL.on || irr);
  // a probe drawn from its Cycles panorama: SSR on the near-mirrors only (ssr.js SSR_ROUGH_BAKED)
  const ssrBaked = ssr && !!(probe && probe.bakedInUse);
  if (ssr) { Object.assign(u, SSR_U); c.defines = Object.assign({}, c.defines, ssrBaked ? ssrDefines(SSR_OPTS.half, SSR_OPTS.roughBaked) : ssrDefines(SSR_OPTS.half)); }
  // lighting layers (light_layers.js): lm.wsLayers = { slots: [{ tex, sb, s, a, s1, a1, w }], data } ; data = the
  // per-instance entries of instanced copies (then the base's too: the attributes below are the real map's bake)
  const lay = tex && lm.wsLayers ? lm.wsLayers : null;
  const layInst = !!(lay && lay.data);
  // lm.instanced: the entry comes from attributes, per instance (instanced copies) or per vertex (merged meshes)
  const inst = !!(tex && lm.instanced && !layInst);
  // instanced copies carry coefficient 0's scale / add per instance only: they keep the constant; merged meshes carry
  // coefficient 1's too when their sources had it (lm.attrDirectional)
  const dir = !!(tex && !layInst && (LM_OPTS.directional || LM_OPTS.cycles) && (inst ? lm.attrDirectional : hasDirectional(lm)));
  const instDir = inst && dir;
  // as many layers as the material has texture units left (light_layers_plan.js layerRoom; brightest first)
  const nLay = lay ? Math.min(lay.slots.length, layerRoom(c, { instanced: layInst })) : 0;
  const slots = lay ? lay.slots.slice(0, nLay) : [];
  const dirLay = !layInst && LM_OPTS.directional && slots.length > 0 && slots.every(l => l.s1 && l.a1);
  if (lay && nLay < lay.slots.length) console.warn(`[webship] light layers: ${src.name} binds ${nLay} of ${lay.slots.length} (texture units)`);
  // lighting scenarios (light_layers.js setScenario): lay.base holds the base's texture and values, shared by every
  // material made from this entry, so another base swaps in without re-making or recompiling one
  const lb = lay && lay.base;
  if (tex) {
    if (lb) Object.defineProperty(c, 'lightMap', { get: () => lb.tex.value, set() {}, configurable: true, enumerable: true });
    else c.lightMap = tex;
    c.lightMapIntensity = 1;
  }
  if (tex && !inst && !layInst) {
    Object.assign(u, lb && lb.sb ? { uLmScaleBias: lb.sb, uLmScale: lb.s, uLmAdd: lb.a } : {
      uLmScaleBias: { value: new THREE.Vector4(...lm.coordinateScaleBias) },
      uLmScale: { value: new THREE.Vector4(...lm.lightmapScale) },
      uLmAdd: { value: new THREE.Vector4(...lm.lightmapAdd) },
    });
  }
  slots.forEach((l, i) => {
    u[`wsLayerMap${i}`] = { value: l.tex };
    u[`wsLayerW${i}`] = l.w;                     // shared: light_layers.js setWeight updates every material at once
    if (layInst) return;
    u[`wsLayerSB${i}`] = { value: new THREE.Vector4(...l.sb) };
    u[`wsLayerS${i}`] = { value: new THREE.Vector4(...l.s) };
    u[`wsLayerA${i}`] = { value: new THREE.Vector4(...l.a) };
    if (dirLay) {
      const { scale, add } = coef1({ lightmapScale1: l.s1, lightmapAdd1: l.a1 });
      u[`wsLayerDS${i}`] = { value: new THREE.Vector4(...scale) };
      u[`wsLayerDA${i}`] = { value: new THREE.Vector4(...add) };
    }
  });
  if (layInst) u.wsLayerData = { value: lay.data };
  const mapsChunk = !lay ? CHUNKS.maps : CHUNKS.mapsT.replace('__WS_DECODE__', (layInst ? WS_LAYER_INST_GLSL : '') + DECODE +
    slots.map((l, i) => layerGLSL(i, { inst: layInst, dir: dirLay })).join(''));
  // bicubic lightmap sampling (lightmap_bicubic.js, ?bicubic=0 off): the decode's bilinear pairs rewritten
  const bicubic = !!(tex && BICUBIC.on);
  const mapsLm = bicubic ? bicubicChunk(mapsChunk) : mapsChunk;
  if (dir && !inst) {
    const { scale, add } = coef1(lm);
    Object.assign(u, lb && lb.s1 ? { uLmScale1: lb.s1, uLmAdd1: lb.a1 }
      : { uLmScale1: { value: new THREE.Vector4(...scale) }, uLmAdd1: { value: new THREE.Vector4(...add) } });
    c.defines = Object.assign({}, c.defines, { WS_DIR_LM: '' });
  }
  if (instDir) c.defines = Object.assign({}, c.defines, { WS_DIR_LM: '' });
  // C4: how the directional term is reconstructed (lightmap_decode.js LM_OPTS.dirMode: 'n' = UE's, the text as before),
  // and SH specular on Cycles lightmaps (not under lighting layers: their decode adds its layers' light after the base's)
  const dirMode = dir ? lmDirMode() : 'n';
  if (dirMode === 'geo') c.defines = Object.assign({}, c.defines, { WS_LM_GEO: '' });
  if (dirMode === 'nl') c.defines = Object.assign({}, c.defines, { WS_LM_NL: '' });
  const shSpec = !!(dir && !lay && LM_OPTS.cycles && SH_SPEC.on);
  const shAA = shSpec && SH_SPEC.aa;   // ?shspecaa=1: the gate on the AA-widened roughness (lightmap_decode.js SH_SPEC)
  if (shSpec) { c.defines = Object.assign({}, c.defines, { WS_SH_SPEC: '' }, shAA ? { WS_SH_SPEC_AA: '' } : {}); Object.assign(u, SHS_UNIFORMS); }
  if (probe) {
    c.envMap = probe.envMap;
    c.envMapIntensity = 1;
    Object.assign(u, {
      // the parallax box (Blender probes: the room; else the influence box itself)
      uProbeMin: { value: (probe.parallax || probe.box).min.clone() }, uProbeMax: { value: (probe.parallax || probe.box).max.clone() },
      uProbePos: { value: probe.position.clone() },
    });
    c.defines = Object.assign({}, c.defines, { WS_BOX_PROBE: '' });
  }
  // probe normalisation (lightmap_decode.js PROBE_NORM, 6e item 4): a lightmapped material with a probe; the probe's SH
  // (probes.js probeShUniform: zero until probeSH has read it, and the shader then leaves the probe as it is)
  const pn = !!(tex && probe && PROBE_NORM.on);
  if (pn) Object.assign(u, PN_UNIFORMS, { wsProbeSh: { value: probeShUniform(probe) } });
  // geometric specular anti-aliasing (lightmap_decode.js SPEC_AA, 6e item 7): every lit material made here
  const saa = SPEC_AA.on;
  if (saa) Object.assign(u, SAA_UNIFORMS);
  // X1: a Cycles lightmap whose atlas has the sun's visibility (lm.wsSunMask, applyEpicLightmaps): the sun is not in the
  // lightmap, three's directional loop adds it times the mask (lightmap_decode.js SUN_MASK). Not under lighting layers
  // (their bakes keep their sun), not on Cycles glass (no live sun there, see noDirect)
  const sunM = !!(tex && lm && lm.wsSunMask && !lay && !SUN_MASK.flat);
  if (sunM) {
    Object.assign(u, SUN_U, { uWsSunDir: FILL.uWsSunDir });
    if (SUN_MASK.on) u.wsSunMask = { value: lm.wsSunMask };
    c.defines = Object.assign({}, c.defines, { WS_SUN_MASK: '' }, SUN_MASK.on ? { WS_SUN_MASK_ON: '' } : {});
  }
  irr = tex ? null : irr;
  const fill = !veg && !tex && (FILL.on || !!irr);
  if (fill) {
    const { on, shadowedSun, ...uniforms } = FILL;
    Object.assign(u, uniforms);
    if (irr) u.wsSh = { value: irr.sh };
    // leaves: some sun through the back of the card (UE's two-sided foliage); props: none (the source's side: clear glass
    // is made double-sided above, transparency.js)
    c.defines = Object.assign({}, c.defines, { WS_WRAP: c.alphaTest > 0 || src.side === THREE.DoubleSide ? '0.35' : '0.0' });
  }
  // foliage under the shadowed baked sun: light through the leaf + the shadow lookup on the sun's side (LEAF_GLSL)
  const leaf = fill && FILL.shadowedSun && LM_OPTS.leafLight && isFoliage(src) && c.defines.WS_WRAP !== '0.0';
  if (leaf) {
    Object.assign(c.defines, { WS_TRANSLUCENT: '', WS_LEAF_W: glslFloat(LEAF_SHADE.wrap), WS_LEAF_G: glslFloat(LEAF_SHADE.lobe),
      WS_LEAF_N: glslFloat(LEAF_SHADE.lobePow) });
    u.uWsLeafT = { value: leafTransmittance(src.name) };   // a uniform: the material classes share one program
  }
  // foliage cut-outs with MSAA: alpha-to-coverage for the colour pass, the alpha test kept for the shadow map (foliage.js)
  const a2c = A2C.on && (isFoliage(src) || veg) && c.alphaTest > 0;
  if (a2c) useA2C(c);
  // foliage without a lightmap: per-plant tint + the indirect light darkened toward the plant's base (foliage.js, item 5).
  // Not a merged mesh's copy (wsWind false): many plants share its origin and bounds
  const leafVar = fill && LEAF_VAR_OPTS.on && isFoliage(src) && !(src.userData && src.userData.wsWind === false);
  if (leafVar) u.uWsLeafVar = { value: leafVarUniform(LEAF_VAR_OPTS.k, THREE) };
  // foliage without a lightmap: the probe reflection at LEAF_SPEC (envMapIntensity: a uniform, no new program)
  if (fill && probe && isFoliage(src)) c.envMapIntensity = leafSpecFor();
  // the plant's own ambient + capture mixing (plant_ambient.js, probes.js plantVis): foliage slots only, so a plant mesh's
  // non-foliage slot (none today: bark is tagged too) and every non-plant stay as they were
  const plantAmb = !!(irr && (irr.amb || irr.ambInst) && isFoliage(src));
  if (plantAmb) {
    c.defines = Object.assign({}, c.defines, { WS_PLANT_AMB: '' }, irr.ambInst ? { WS_PLANT_AMB_INST: '' } : {});
    if (!irr.ambInst) u.uWsPlantAmb = { value: irr.amb };
  }
  // canopy normals (canopy.js, item 4): leaf cards of a plant without a lightmap, per class (grass weaker, impostor cards
  // none); not a merged mesh's copy (one bounds for many plants). The weight is a uniform: the classes share one program
  const cw = fill && CANOPY_OPTS.on && isFoliage(src) && c.defines.WS_WRAP !== '0.0' && !(src.userData && src.userData.wsWind === false)
    ? canopyWeight(src.name) : 0;
  const canopy = cw > 0;
  if (canopy) {
    c.defines = Object.assign({}, c.defines, { WS_CANOPY: '', WS_CANOPY_V0: glslFloat(CANOPY.view[0]), WS_CANOPY_V1: glslFloat(CANOPY.view[1]) });
    u.uWsCanopy = { value: new THREE.Vector2(cw, canopyUp(src.name)) };
  }
  // Cycles glass (a white mirror weighed by R) takes no live sun either: three's sun on a roughness-0 mirror is a sheet of
  // glints (widened by specular AA over the panes' normal maps) that read the Pavilion's glazing white; Cycles' sun lamp
  // only shows where a pane mirrors its disc exactly, and its panoramas hold the sky the panes mirror
  const noDirect = (!!(tex && FILL.shadowedSun) && !sunM) || veg || glassC;   // the live sun is for the unlit meshes; this one has it baked (X1: not when masked)
  if (noDirect) c.defines = Object.assign({}, c.defines, { WS_NO_DIRECT: '' });
  // the shared lightmap-less copy: probes.js swaps it per mesh for one with irr once the probes' SH exist
  if (!tex && !irr && !veg) c.userData.wsMake = { src, lmIndex, probe };
  if (veg) {
    Object.assign(u, vegUniforms(src));
    c.defines = Object.assign({}, c.defines, { WS_VEG: '' }, vegAo ? { WS_VEG_AO: '' } : {});
    c.userData.wsVeg = true;
  }
  c.onBeforeCompile = shader => {
    Object.assign(shader.uniforms, u);
    shader.vertexShader = shader.vertexShader
      .replace('#include <common>', '#include <common>\nvarying vec3 vWsPos;' + (leaf ? '\nuniform vec3 uWsSunDir;' : '') + (inst ? LM_INST_VERT_DECL : '') + (instDir ? LM_INST_DIR_VERT_DECL : '') +
        (layInst ? '\nvarying float vWsInst;' : '') + (leafVar ? LEAF_VAR_VERT_DECL : '') + (plantAmb ? PLANT_AMB_VERT_DECL : '') + (canopy ? CANOPY_VERT_DECL : '') + (vegAo ? VEG_VERT_DECL : ''))
      .replace('#include <worldpos_vertex>', '#include <worldpos_vertex>' + WS_POS_VERT +
        (inst ? LM_INST_VERT_MAIN : '') + (instDir ? LM_INST_DIR_VERT_MAIN : '') + (layInst ? '\nvWsInst = float( gl_InstanceID );' : '') +
        (leafVar ? LEAF_VAR_VERT_MAIN : '') + (plantAmb ? PLANT_AMB_VERT_MAIN : '') + (canopy ? CANOPY_VERT_MAIN : '') + (vegAo ? VEG_VERT_MAIN : ''))
      .replace('#include <shadowmap_vertex>', leaf ? CHUNKS.shadowVert : '#include <shadowmap_vertex>');
    shader.fragmentShader = shader.fragmentShader
      .replace('#include <common>', '#include <common>\nvarying vec3 vWsPos;\nuniform vec3 uWsSunDir;\nuniform vec3 uWsSun;\nuniform vec3 uWsSky;\nuniform vec3 uWsGround;' + (glassM ? '\nuniform float uWsGlassFresnel;' : '') + (glassC ? GLASS_CYCLES_DECL : '') + (inst ? LM_INST_FRAG_DECL + (instDir ? LM_INST_DIR_FRAG_DECL : '') : layInst ? '' : LM_DECL) +
        (lay ? layerDeclGLSL(nLay, { inst: layInst, dir: dirLay }) : '') + '\nuniform vec3 uProbeMin;\nuniform vec3 uProbeMax;\nuniform vec3 uProbePos;\nuniform float uWsSoRef;\nuniform float uWsSoK;' + (irr ? '\nuniform vec3 wsSh[ 9 ];' : '') +
        (leafVar ? LEAF_VAR_FRAG_DECL : '') + (leaf ? '\nuniform float uWsLeafT;' : '') + (plantAmb ? PLANT_AMB_FRAG_DECL : '') + (canopy ? CANOPY_FRAG_DECL : '') +
        (bicubic ? BICUBIC_GLSL : '') + (veg ? VEG_FRAG_DECL : ''))
      .replace('#include <map_fragment>', '#include <map_fragment>' + (leafVar ? LEAF_VAR_FRAG_COLOR : ''))
      .replace('#include <aomap_fragment>', '#include <aomap_fragment>' + (leafVar ? LEAF_VAR_FRAG_AO : ''))
      .replace('#include <envmap_physical_pars_fragment>', CHUNKS.env)
      // without a lightmap: the fill above (the probe's diffuse is then dropped: the fill holds the ambient), or,
      // when the bake had no Static sun, the environment's diffuse part as the only ambient light
      .replace('#include <lights_fragment_maps>', veg ? CHUNKS.veg : tex ? mapsLm : canopy ? CHUNKS.canopy[irr ? (plantAmb ? 'irrPlant' : 'irr') : 'fill']
        : irr ? (plantAmb ? CHUNKS.irrPlant : CHUNKS.irr) : fill ? CHUNKS.fill : '#include <lights_fragment_maps>')
      .replace('#include <lights_fragment_begin>', canopy ? CHUNKS.canopy.begin : sunM && !glassC ? CHUNKS.beginSun : noDirect || leaf ? CHUNKS.begin : '#include <lights_fragment_begin>')
      .replace('#include <lights_fragment_end>', canopy ? CHUNKS.canopy.end : '#include <lights_fragment_end>')
      .replace('#include <alphatest_fragment>', a2c ? A2C_ALPHATEST_GLSL : '#include <alphatest_fragment>')
      .replace('#include <transmission_fragment>', glassL ? '' : '#include <transmission_fragment>')
      .replace('#include <opaque_fragment>', '#include <opaque_fragment>' + (glassF ? GLASS_FRESNEL_GLSL : glassM ? GLASS_MARKER_GLSL : glassC ? GLASS_CYCLES_GLSL : ''));
    if (shSpec) shader.fragmentShader = shader.fragmentShader.replace('#include <common>', '#include <common>\nuniform vec4 uWsShSpec;');
    if (sunM && !glassC) {
      shader.fragmentShader = shader.fragmentShader.replace('#include <common>', '#include <common>\nuniform vec3 uWsSunK;\nuniform vec3 uWsSunE;\nuniform vec4 uWsSunNear;' +
        (SUN_MASK.on ? '\nuniform sampler2D wsSunMask;' : ''));
      // specular occlusion's ao with the sun (with probe normalisation the ratio takes it instead: PN_RAW_SUN below)
      if (!pn && shader.fragmentShader.includes(SO_AO_LINE)) shader.fragmentShader = shader.fragmentShader.replace(SO_AO_LINE, SO_AO_SUN);
    }
    if (pn) shader.fragmentShader = patchProbeNorm(shader.fragmentShader.replace('#include <common>', '#include <common>\nuniform vec3 wsProbeSh[ 9 ];\nuniform vec3 uWsPn;\nuniform vec2 uWsPnR;'));
    if (pn && sunM && !glassC) shader.fragmentShader = shader.fragmentShader.replace(PN_RAW_LINE, PN_RAW_SUN);
    if (saa) shader.fragmentShader = shader.fragmentShader.replace('#include <common>', '#include <common>\nuniform vec2 uWsSpecAA;')
      .replace('#include <lights_physical_fragment>', CHUNKS.physical);
    if (ssr) shader.fragmentShader = patchSsr(shader.fragmentShader);
    if (LM_OPTS.term) shader.fragmentShader = termDebug(shader.fragmentShader, LM_OPTS.term);
  };
  c.customProgramCacheKey = () => 'ws-lightmap' + (LM_OPTS.term ? `-T${LM_OPTS.term}` : '') + (tex ? (inst ? '-lmi' : '-lm') : '') + (dir ? '-dir' : '') +
    (lay ? `-L${nLay}${layInst ? 'i' : ''}${dirLay ? 'd' : ''}` : '') + (probe ? '-box' : '') + (fill ? (irr ? '-irr' : '-fill') + c.defines.WS_WRAP : '') + (noDirect ? '-nd' : '') +
    (leaf ? '-leaf' : '') + (a2c ? '-a2c' : '') + (leafVar ? '-lv' : '') + (plantAmb ? (irr.ambInst ? '-pai' : '-pa') : '') + (canopy ? '-cn' : '') +
    (glassF ? '-gf' : '') + (glassM ? '-gm' : '') + (glassC ? (glassL ? '-gcl' : '-gc') : '') + (pn ? '-pn' : '') + (saa ? '-saa' : '') + (dirMode !== 'n' ? `-d${dirMode}` : '') + (shSpec ? (shAA ? '-shsaa' : '-shs') : '') + (bicubic ? '-bc' : '') + (sunM && !glassC ? (SUN_MASK.on ? '-sun' : '-sun1') : '') + (ssr ? (SSR_OPTS.half ? '-ssrh' : '-ssr') + (ssrBaked ? 'b' : '') : '') + (veg ? (vegAo ? '-vegao' : '-veg') : '');
  applyWind(c, src);   // foliage sway (wind.js): chains the onBeforeCompile and the cache key above
  if (glassHook && (c.userData.wsGlass || c.transmission > 0)) glassHook(c);   // glass.js: the chosen tint survives a rebuild
  materialCache.set(key, c);
  return c;
}

// ?wsterm= (debug, main.js): one term of the shading alone, to see what a surface's light is made of: d = the diffuse
// (lightmap / fill / SH x albedo, transmission included), s = the specular (probes, SSR, lights), e = the emissive; on Cycles
// glass r = its reflection (the white mirror x R) and t = what it lets through (the scene behind x T)
export function termDebug(fs, term) {
  const OUT = 'vec3 outgoingLight = totalDiffuse + totalSpecular + totalEmissiveRadiance;';
  const pick = { d: 'totalDiffuse', s: 'totalSpecular', e: 'totalEmissiveRadiance' }[term];
  if (pick && fs.includes(OUT)) fs = fs.replace(OUT, `vec3 outgoingLight = ${pick};`);
  if (term === 'r') fs = fs.replace('gl_FragColor = vec4( gl_FragColor.rgb * wsR + wsBehind * wsT, 1.0 );', 'gl_FragColor = vec4( gl_FragColor.rgb * wsR, 1.0 );');
  if (term === 't') fs = fs.replace('gl_FragColor = vec4( gl_FragColor.rgb * wsR + wsBehind * wsT, 1.0 );', 'gl_FragColor = vec4( wsBehind * wsT, 1.0 );');
  return fs;
}

// returns { lit, skipped, entries }: entries = every standard-material slot, so reflections.js can reassign
// materials once its probes are captured (assignMaterials)
export async function applyEpicLightmaps(gltf, make = makeMaterial) {
  const parser = gltf.parser, json = parser.json;
  const ext = (json.extensions && json.extensions.EPIC_lightmap_textures) || { lightmaps: [] };
  const nodeObject = new Map();
  for (const [obj, assoc] of parser.associations) {
    if (obj && obj.isObject3D && assoc && assoc.nodes !== undefined) nodeObject.set(assoc.nodes, obj);
  }
  const textures = new Map();
  const getTexture = async (idx, channel) => {
    // keyed by channel too: UE packs meshes whose lightmap UVs are in different channels into one atlas, and a
    // copy made for UV2 would sample a UV1-only mesh with a missing attribute (a black trunk in Serre_GRP01)
    if (!textures.has(`${idx}/${channel}`)) {
      textures.set(`${idx}/${channel}`, parser.getDependency('texture', idx).then(t => {
        t = t.clone();                       // shared textures stay untouched (color space, channel)
        t.colorSpace = LIGHTMAP_COLOR_SPACE;     // the export's RGB is sRGB-encoded, its alpha not (lightmap_decode.js)
        t.channel = channel;
        t.needsUpdate = true;
        return t;
      }));
    }
    return textures.get(`${idx}/${channel}`);
  };

  // X1: the sun's visibility per atlas (cycles_lightmaps.mjs: lightmap entry webshipSunMask = { index, texCoord }),
  // linear data, same UV channel as its lightmap
  const masks = new Map();
  const getMask = async (idx, channel) => {
    if (!masks.has(`${idx}/${channel}`)) {
      masks.set(`${idx}/${channel}`, parser.getDependency('texture', idx).then(t => {
        t = t.clone();
        t.colorSpace = THREE.NoColorSpace;
        t.channel = channel;
        t.needsUpdate = true;
        return t;
      }));
    }
    return masks.get(`${idx}/${channel}`);
  };
  const entries = [];
  const lmOfMesh = new Map();
  const setEntries = new Map();
  let questEntries = 0;
  for (let n = 0; n < json.nodes.length; n++) {
    const e = json.nodes[n].extensions && json.nodes[n].extensions.EPIC_lightmap_textures;
    const obj = nodeObject.get(n);
    if (!e || !obj) continue;
    if (!ext.lightmaps[e.lightmap]) continue;
    // the set this device draws (LM_OPTS.set: the Quest tier's own atlases when the export has them); only its textures
    // are ever requested, so the other set is never downloaded
    if (!setEntries.has(e.lightmap)) setEntries.set(e.lightmap, entryForSet(ext.lightmaps[e.lightmap], LM_OPTS.set));
    const lm = setEntries.get(e.lightmap);
    const tex = await getTexture(lm.texture.index, lm.texture.texCoord || 0);
    if (lm.webshipSunMask && !lm.wsSunMask && !SUN_MASK.flat) {
      lm.wsSunMask = await getMask(lm.webshipSunMask.index, lm.webshipSunMask.texCoord ?? (lm.texture.texCoord || 0));
    }
    // the node's own primitives: the node object itself, or its mesh children that aren't other nodes
    const meshes = obj.isMesh ? [obj] : obj.children.filter(c => c.isMesh && !(parser.associations.get(c) || {}).nodes);
    for (const mesh of meshes) {
      const g = mesh.geometry;
      // compress.mjs: one lightmap entry per instance (InstancedMesh) or per vertex (a merged mesh); GLSL-friendly
      // names for the shader. One path for both: a vertex attribute and an instanced one are declared alike.
      const per = lmEntryAttributes(n => !!g.getAttribute(n), lm.quest ? 'quest' : 'desktop');
      if (per) for (const [from, to] of per.renames) {
        g.setAttribute(to, g.getAttribute(from));
        g.deleteAttribute(from);
      }
      // the other set's per-instance / per-vertex entries are dropped (vertex attribute slots, memory)
      for (const name of Object.keys(g.attributes)) if (/^_lmq?_/i.test(name)) g.deleteAttribute(name);
      const q = lm.quest ? 'q' : '';
      if (lm.quest) questEntries++;
      if (per) {
        lmOfMesh.set(mesh, { tex, lm: { ...lm, instanced: true, attrDirectional: per.directional },
                             lmIndex: `${e.lightmap}${q}i${per.directional ? 'd' : ''}` });
      } else lmOfMesh.set(mesh, { tex, lm, lmIndex: q ? `${e.lightmap}q` : e.lightmap });
    }
  }
  // C4: Cycles lightmaps (WebShip's bake, cycles_lightmaps.mjs marks the scene) carry a MonoSH direction made for the
  // decode's reconstruction modes and SH specular; Lightmass scenes keep UE's decode untouched
  LM_OPTS.cycles = !!(json.asset && json.asset.extras && json.asset.extras.webship_cycles);
  // X1: the bake's sun (cycles_lightmaps.mjs): { to_sun (glTF frame), irradiance [r, g, b] three's units, mask_scale }
  LM_OPTS.sun = (LM_OPTS.cycles && json.asset.extras.webship_cycles.sun) || null;
  LM_OPTS.sunMasks = (ext.lightmaps || []).filter(l => entryForSet(l, LM_OPTS.set).webshipSunMask).length;
  const hasQuest = (ext.lightmaps || []).some(l => l.webshipQuest);
  if (hasQuest) console.log(`[webship] lightmap set: ${LM_OPTS.set === 'quest' ? `Quest (${questEntries} meshes on its own atlases)` : 'desktop'} ` +
    `of the export's two; textures ${[...setTextureIndices(ext.lightmaps, LM_OPTS.set)].join(', ')}`);
  const withDir = (ext.lightmaps || []).filter(hasDirectional).length;
  console.log(`[webship] directional lightmaps: ${withDir} of ${(ext.lightmaps || []).length} entries carry coefficient 1's ` +
              `scale / add` + (LM_OPTS.directional ? (withDir ? '' : ' (constant 0.6 for the rest)') : ', off (?dirlm=0)') +
              (LM_OPTS.cycles ? `; Cycles bake: reconstruction ${lmDirMode()}, SH specular ${SH_SPEC.on ? shSpecVec(SH_SPEC).join(',') + (SH_SPEC.aa ? ' (gate: AA roughness)' : '') : 'off'}` : ''));
  let lit = 0, skipped = 0;
  gltf.scene.traverse(mesh => {
    if (!mesh.isMesh) return;
    const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
    const l = lmOfMesh.get(mesh);
    mats.forEach((m, slot) => {
      if (!m || !m.isMeshStandardMaterial) { if (l) skipped++; return; }
      entries.push({ mesh, slot, src: noWindFor(m, mesh), tex: l ? l.tex : null, lm: l ? l.lm : null, lmIndex: l ? l.lmIndex : -1 });
      if (l) lit++; else skipped++;
    });
  });
  // glass meshes that are all flat: their double-sided clear look in one pass (transparency.js)
  markGlassAreas(entries);   // Cycles glass: the linear composite only for glass with surface (transparency.js GLASS_LINEAR_MIN_M2)
  if (!GLASS_OPTS.old) { const g = markFlatGlass(entries); if (g.flat + g.other) console.log(`[webship] glass: ${g.flat + g.other} meshes double-sided, ${g.flat} flat (one pass)`); }
  assignMaterials(entries, () => null, make);
  return { lit, skipped, entries };
}

export function assignMaterials(entries, probeFor, make) {
  for (const e of entries) {
    const mat = make(e.src, e.tex, e.lm, e.lmIndex, probeFor(e.mesh), null, e.mesh);
    if (Array.isArray(e.mesh.material)) e.mesh.material[e.slot] = mat; else e.mesh.material = mat;
  }
}
