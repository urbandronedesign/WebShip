// Foliage look in the WebGL path (Docs/VEGETATION.md plan items 6b, 5 and 3), wired into lightmap.js makeMaterial for the
// foliage materials (wind.js isFoliage) that have no lightmap. Three independent parts, each with its own URL switch:
//
// 6b. Alpha-to-coverage (?a2c=0 off): with MSAA, a cut-out leaf edge covers 1-4 samples instead of the alpha test's
//     all-or-nothing, so leaf and grass edges stop crawling and thin blades keep a partial presence at range. Needs a
//     multisampled target: the canvas (antialias: true) on the desktop, and three's WebXR layer, which takes the same
//     context attribute (4 samples). Without MSAA it is off (A2C on one sample is a hard, driver-defined dither).
//     The shadow map keeps the alpha test at the material's own cutoff: three's shadow pass replaces an A2C material's
//     cutoff by a fixed 0.5 (WebGLShadowMap getDepthMaterial), which would shrink every leaf's shadow; the material
//     reports alphaToCoverage false while the shadow map renders (guardShadowPass).
// 5.  Per-plant colour variation + inner-canopy darkening (?leafvar=0 off, ?leafvar=<k> scales the amplitudes): 16,932
//     instances of a few dozen plant meshes read as clones. A small hue rotation and value jitter from a hash of the plant's
//     pivot (the instance's / node's world origin, quantised to centimetres: deterministic, the same plant keeps its tint
//     across reloads and re-exports, which the instance index would not: compress.mjs may reorder instances), plus a
//     darkening of the INDIRECT light toward the plant's base (height fraction within the mesh's bounds, a vertex
//     attribute): cheap AO for the inside of a bush, where the probes' open-room ambient is too bright (cause 4). The
//     direct sun is left alone: its shadow map already darkens the inner canopy.
// 3.  The light through the leaf (?leaflight=0 off): UE's two-sided foliage (ShadingModels.ush, TwoSidedBxDF) instead of
//     the constant 0.35: a wrapped back-face term saturate((-N.L + w) / (1 + w)^2) times a scatter lobe toward the sun,
//     1 + G pow(saturate(V . -L), n), times a transmittance per material class (thin grass blades pass more light than a
//     palm frond, an impostor card stands for a whole plant). Inside three's directional loop, with its shadow (lightmap.js
//     LEAF_GLSL). Looking toward a low sun through the fronds is what makes them glow in the UE reference.
// Not covered: the WebGPU path (?post=, lightmap_node.js).

// ---- 6b. alpha-to-coverage
export const A2C = { on: false, inShadow: false };

// three's own A2C test, smoothstep( cutoff, cutoff + fwidth( a ), a ), puts the coverage edge ABOVE the cutoff: a texel
// at the cutoff gets 0 coverage and a far leaf whose alpha ramps over one pixel keeps a fraction of its samples. Measured
// on Serre: the far grass under the deck vanished. Ben Golus's sharpened alpha ("Anti-aliased Alpha Test", 2017) centres
// the ramp on the cutoff instead, so the edge stays where the alpha test put it and only gets anti-aliased.
export const A2C_ALPHATEST_GLSL = /* glsl */`
#ifdef USE_ALPHATEST
	#ifdef ALPHA_TO_COVERAGE
	diffuseColor.a = clamp( ( diffuseColor.a - alphaTest ) / max( fwidth( diffuseColor.a ), 0.0001 ) + 0.5, 0.0, 1.0 );
	if ( diffuseColor.a == 0.0 ) discard;
	#else
	if ( diffuseColor.a < alphaTest ) discard;
	#endif
#endif
`;

// main.js: on when the renderer draws into a multisampled target (the canvas; WebXR follows the same attribute)
export function a2cWanted({ param, antialias, webgpu }) { return !webgpu && param !== '0' && !!antialias; }

// the material's alphaToCoverage as a live value: true for the colour pass, false while the shadow map renders
export function useA2C(material) {
  Object.defineProperty(material, 'alphaToCoverage', { get: () => !A2C.inShadow, set() {}, configurable: true, enumerable: true });
}

// wraps renderer.shadowMap.render once (WebGLRenderer calls it at the start of every render(); with autoUpdate off it
// returns early, which costs nothing)
export function guardShadowPass(renderer) {
  const sm = renderer && renderer.shadowMap;
  if (!sm || sm.__wsA2C) return;
  const render = sm.render.bind(sm);
  sm.render = function (...args) {
    A2C.inShadow = true;
    try { return render(...args); } finally { A2C.inShadow = false; }
  };
  sm.__wsA2C = true;
}

// ---- 5. per-plant variation + inner-canopy darkening
// hue: radians of hue rotation at the extremes (+-5.7 degrees); value: +-8 % brightness; ao: indirect light kept at the
// plant's base = 1 - ao (0.35: 65 %; 0.45 measured 5-6 % off the start view's foliage value), fading as depth^aoPow toward the top. Symmetric jitters leave a
// region's mean colour where it was; the AO lowers it a little in shade only (measured: Docs/VEGETATION.md).
export const LEAF_VAR = { hue: 0.10, value: 0.08, ao: 0.35, aoPow: 2 };

// the viewer's setting (main.js from ?leafvar, before the materials are made)
export const LEAF_VAR_OPTS = { on: true, k: 1 };
// ?leafvar: '0' = off, a number = amplitude scale (1 = LEAF_VAR), unset = on at 1
export function leafVarOptions(param) {
  if (param === '0') return { on: false, k: 0 };
  const k = param !== null && param !== undefined && param !== '' && isFinite(Number(param)) && Number(param) > 0 ? Number(param) : 1;
  return { on: true, k };
}

// pcg3d (Jarzynski & Olano 2020) on the pivot in centimetres: the same arithmetic as the GLSL below, in uint32
export function pcg3d(x, y, z) {
  x = (Math.imul(x, 1664525) + 1013904223) >>> 0; y = (Math.imul(y, 1664525) + 1013904223) >>> 0; z = (Math.imul(z, 1664525) + 1013904223) >>> 0;
  x = (x + Math.imul(y, z)) >>> 0; y = (y + Math.imul(z, x)) >>> 0; z = (z + Math.imul(x, y)) >>> 0;
  x = (x ^ (x >>> 16)) >>> 0; y = (y ^ (y >>> 16)) >>> 0; z = (z ^ (z >>> 16)) >>> 0;
  x = (x + Math.imul(y, z)) >>> 0; y = (y + Math.imul(z, x)) >>> 0; z = (z + Math.imul(x, y)) >>> 0;
  return [x, y, z];
}
// a plant's jitter from its pivot (world metres): { hue (radians), value (multiplier) }, both bounded by LEAF_VAR x k
export function leafJitter([px, py, pz], k = 1) {
  const q = v => Math.floor(v * 100 + 0.5) | 0;                // centimetres, as int32 (GLSL: int(floor(p * 100.0 + 0.5)))
  const [a, b] = pcg3d(q(px) >>> 0, q(py) >>> 0, q(pz) >>> 0);
  const s = u => u / 4294967295 * 2 - 1;                       // [-1, 1]
  return { hue: LEAF_VAR.hue * k * s(a), value: 1 + LEAF_VAR.value * k * s(b) };
}
// the darkening of the indirect light at a height fraction t (0 = the plant's base, 1 = its top)
export function leafAo(t, k = 1) {
  const d = Math.min(1, Math.max(0, 1 - t));
  return 1 - Math.min(0.95, LEAF_VAR.ao * k) * d ** LEAF_VAR.aoPow;
}

// the per-vertex depth below the top of the mesh's bounds (1 at the base, 0 at the top; local Y, glTF up), normalized
// Uint8: absent = 0 = no darkening, so a mesh this never saw (a merged mesh, a grabbed copy) is simply not darkened.
// Merged meshes are skipped (wind.js isMergedMesh: many plants share one bounds, the fraction means nothing).
export const LEAF_DEPTH_ATTR = 'wsLeafDepth';
export function addLeafDepth(geometry, THREE) {
  if (!geometry || geometry.getAttribute(LEAF_DEPTH_ATTR)) return false;
  const pos = geometry.getAttribute('position');
  if (!pos) return false;
  if (!geometry.boundingBox) geometry.computeBoundingBox();
  const lo = geometry.boundingBox.min.y, h = geometry.boundingBox.max.y - lo;
  const d = new Uint8Array(pos.count);
  if (h > 1e-6) for (let i = 0; i < pos.count; i++) d[i] = Math.round(255 * Math.min(1, Math.max(0, 1 - (pos.getY(i) - lo) / h)));
  geometry.setAttribute(LEAF_DEPTH_ATTR, new THREE.BufferAttribute(d, 1, true));
  return true;
}

export const LEAF_VAR_VERT_DECL = /* glsl */`
attribute float wsLeafDepth;
uniform vec4 uWsLeafVar;
varying vec4 vWsLeafVar;
uvec3 wsPcg3d( uvec3 v ) {
	v = v * 1664525u + 1013904223u;
	v.x += v.y * v.z; v.y += v.z * v.x; v.z += v.x * v.y;
	v ^= v >> 16u;
	v.x += v.y * v.z; v.y += v.z * v.x; v.z += v.x * v.y;
	return v;
}`;
// after worldpos_vertex: the pivot = the plant's origin in world space (instance x model), as wind.js uses it
export const LEAF_VAR_VERT_MAIN = /* glsl */`
{
	mat4 wsLM = modelMatrix;
#ifdef USE_INSTANCING
	wsLM = wsLM * instanceMatrix;
#endif
	uvec3 wsH = wsPcg3d( uvec3( ivec3( floor( wsLM[ 3 ].xyz * 100.0 + 0.5 ) ) ) );
	vec2 wsJ = vec2( wsH.xy ) / 4294967295.0 * 2.0 - 1.0;
	float wsHue = uWsLeafVar.x * wsJ.x;
	float wsD = clamp( wsLeafDepth, 0.0, 1.0 );
	vWsLeafVar = vec4( cos( wsHue ), sin( wsHue ), 1.0 + uWsLeafVar.y * wsJ.y, 1.0 - uWsLeafVar.z * pow( wsD, uWsLeafVar.w ) );
}`;
export const LEAF_VAR_FRAG_DECL = '\nvarying vec4 vWsLeafVar;';
// after map_fragment: the hue rotation about the grey axis (Rodrigues), then the value
export const LEAF_VAR_FRAG_COLOR = /* glsl */`
	{
		const vec3 wsK = vec3( 0.57735 );
		vec3 c = diffuseColor.rgb;
		c = c * vWsLeafVar.x + cross( wsK, c ) * vWsLeafVar.y + wsK * dot( wsK, c ) * ( 1.0 - vWsLeafVar.x );
		diffuseColor.rgb = max( c, vec3( 0.0 ) ) * vWsLeafVar.z;
	}`;
// after aomap_fragment: the indirect light only
export const LEAF_VAR_FRAG_AO = /* glsl */`
	reflectedLight.indirectDiffuse *= vWsLeafVar.w;
	reflectedLight.indirectSpecular *= vWsLeafVar.w;`;
// uniform value: (hue, value, ao, aoPow) x k
export function leafVarUniform(k, THREE) {
  return new THREE.Vector4(LEAF_VAR.hue * k, LEAF_VAR.value * k, Math.min(0.95, LEAF_VAR.ao * k), LEAF_VAR.aoPow);
}

// ---- 3. light through the leaf
// w: UE's wrap (0.5); lobe: peak gain of the scatter lobe over the diffuse transmission, lobePow: its exponent (a lobe
// about 30 degrees wide around the sun); transmittance per class: grass blades are thin, an impostor card is a whole
// plant seen as one card, everything else a leaf. 0.5 x the wrap's back-face peak (1.5 / 2.25) = 0.33: the old constant
// 0.35 away from the sun, so only the view toward the sun changes much.
export const LEAF_SHADE = { wrap: 0.5, lobe: 3.0, lobePow: 6.0, transmittance: { grass: 0.6, leaf: 0.5, impostor: 0.3 } };
export function leafClass(name) {
  const n = String(name || '');
  if (/^MI_Imp_/.test(n)) return 'impostor';
  if (/Grass|Weed|Reed|Sedge/i.test(n)) return 'grass';
  return 'leaf';
}
export const leafTransmittance = name => LEAF_SHADE.transmittance[leafClass(name)];
// the same as the GLSL (tests): the transmitted fraction of the sun's irradiance, before albedo / PI; nl = N.L (N toward
// the viewer), vl = V.L (V toward the viewer, L toward the sun)
export function leafThrough(nl, vl, t) {
  const sat = x => Math.min(1, Math.max(0, x));
  const w = LEAF_SHADE.wrap;
  return t * sat((-nl + w) / ((1 + w) * (1 + w))) * (1 + LEAF_SHADE.lobe * sat(-vl) ** LEAF_SHADE.lobePow);
}
// in three's directional loop after its RE_Direct (lightmap.js): directLight.color carries the shadow; uWsLeafT is the
// material's transmittance, WS_LEAF_W / _G / _N the constants above
export const LEAF_THROUGH_GLSL = /* glsl */`
		#ifdef WS_TRANSLUCENT
		{
			float wsNL = dot( geometryNormal, directLight.direction );
			float wsVL = dot( geometryViewDir, directLight.direction );
			float wsWrap = saturate( ( - wsNL + WS_LEAF_W ) / ( ( 1.0 + WS_LEAF_W ) * ( 1.0 + WS_LEAF_W ) ) );
			float wsLobe = 1.0 + WS_LEAF_G * pow( saturate( - wsVL ), WS_LEAF_N );
			reflectedLight.directDiffuse += directLight.color * ( uWsLeafT * wsWrap * wsLobe ) * BRDF_Lambert( material.diffuseColor );
		}
		#endif
`;
export const glslFloat = v => (Number.isInteger(v) ? v.toFixed(1) : String(v));
