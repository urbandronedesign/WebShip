// Impostors + clustered instancing for the foliage (Docs/VEGETATION.md plan item 7, viewer half), WebGL path.
//
// Two independent parts, each with its own URL switch:
//
// 1. Clusters (?clusters=0 off). three culls an InstancedMesh as ONE bounding sphere: Serre's grass (508 clumps over
//    48 x 56 m per species) is never culled, wherever the visitor looks. Each foliage InstancedMesh with more than
//    CLUSTER.minInstances instances spread over more than CLUSTER.minExtentM metres is drawn instead as spatial clusters
//    (instance_clusters.js, k-d split), one InstancedMesh each, so every cluster has its own sphere. The source mesh stays
//    in the scene, hidden: everything else that knows it (lightmap.js entries, probes.js per-mesh SH and its onBeforeRender
//    material swap, plant_ambient.js's per-instance wsPlantAmb, variants) keeps working on it. A cluster draws with the
//    source's material (a getter: a later swap reaches it), forwards the source's onBeforeRender, and copies the source's
//    per-instance attributes BY INDEX from the source itself whenever it writes its instance list, so a re-evaluated
//    attribute (a lighting scenario: wsPlantAmb.version moves) is re-copied, and whatever per-instance data the viewer
//    adds later follows without this file knowing about it (instanceColor too). With ?imp=0 the cluster lists never
//    change: the same instances, the same material, the same attributes as the source (verified on screen: VEGETATION.md).
//
// 2. Impostors (?imp=0 off, ?imp=<k> scales every switch distance). The atlases of scene_c/impostors.json (the export
//    half, impostor_bake.mjs; conventions in impostor_math.js). Past a species' switch distance a placement is drawn as ONE
//    camera-facing quad sampling the hemi-octahedral atlas instead of its mesh:
//    - the quad faces the HEAD position (uWsImpEye: the camera on the desktop, the XR camera's centre between the eyes in
//      WebXR, set once per render from scene.onBeforeRender), so both eyes of a stereo pair see the SAME quad and the same
//      frames (a per-eye billboard would turn and blend differently in each eye: a stereo mismatch);
//    - frames: Brucks's three-frame blend (impostor_math.js frameWeights, computed per instance in the vertex shader),
//      every frame's cell coordinates projected from the quad's plane (the "virtual plane" mapping); colour, normal and
//      depth blended by weight x coverage. ?impblend=1: the nearest frame only (one fetch per atlas instead of three);
//    - alpha test at the contract's alpha_cutoff (0.5), alpha-to-coverage with MSAA exactly as foliage.js does for the
//      meshes (the same Golus ramp, through the template material's own alphatest chunk);
//    - LIT LIKE THE PLANT: the impostor material is a copy of the plant's own leaf material (its program pieces, its
//      uniforms by reference: the per-mesh SH, the probe and its box, the sun and its shadow map, the item 3 light through
//      the leaf with the plant's transmittance, item 2's per-plant ambient + capture mixing as a per-instance wsPlantAmb,
//      item 5's colour jitter from the same pivot hash), with three changes: the colour comes from the albedo atlas, the
//      normal from the normal atlas (plant space, turned to view space per pixel), and the depth atlas rebuilds each pixel's
//      position in the plant, which feeds item 5's base darkening (its height in the plant), item 4's canopy normal
//      (the same ellipsoid around the same leaf bounds) and the SHADOW lookup (the sun's shadow map read at the rebuilt
//      point, not on the quad's plane through the plant's middle, which lies inside the plant's own shadow);
//    - no parallax: the frames are sampled where the quad's plane projects, the depth only lights the pixel.
//    Switch: a dithered cross-fade over a band of width IMPOSTOR.band x the switch distance (at least bandMinM) centred
//    on it, from the distance between the head and the plant's pivot: the mesh keeps a pixel where the screen-space hash
//    (interleaved gradient noise of gl_FragCoord) is at or above the fade fraction f, the impostor where it is below, so
//    at any f the two cover complementary pixels (no hole, no double) and the switch has no state (hysteresis-free).
//    Beyond the band a mesh instance is not drawn: per instance its vertices are moved outside the clip volume in the
//    vertex shader (correctness, always), and when the shadow map is frozen the cluster instance lists are rebuilt
//    without them (cost; on a camera move of more than IMPOSTOR.moveStepM, so a list is never more than IMPOSTOR.marginM
//    behind the shader's exact test). The shadow map is the plants' full meshes: it is drawn before the lists are cut
//    (lod.js shadowState) and whenever it is redrawn (a lighting scenario: hold()), and impostors cast no shadow.
//    Stale files: a species whose meshes' names in scene.gltf are not the contract's (or whose nodes do not place them)
//    is skipped, as the contract says.
// 3. Grass thinning by distance (?grassthin, grass_thin.js, VEGETATION.md item 8): the grass units (clusters of a grass /
//    clover InstancedMesh without impostors) get the thinning vertex patch, and in the 'cut' mode their lists are rebuilt
//    without the clumps the shader surely shrinks away (on the same 0.5 m head moves as the impostor lists).
// Not covered: the WebGPU path (?post=, lightmap_node.js), ?irr=0 (the impostors copy the plant's per-mesh SH material: no
// impostors without it; clusters still work), merged plant meshes (no species), wind on the impostor (the quad sways as
// one card from the template's wind code, the frames do not).
import * as THREE from 'three';
import { clusterInstancedMesh } from './instance_clusters.js';
import { isLeafCard, CANOPY, canopyWeight } from './canopy.js';
import { leafClass, A2C, useA2C } from './foliage.js';
import { isFoliage } from './wind.js';
import { WS_POS_VERT } from './lightmap_decode.js';
import { isGrassMaterialName, thinHash, thinList, thinUntouched, thinUniformValues, patchThin, THIN_LIST } from './grass_thin.js';

// ---- settings
// minInstances / minExtentM: an InstancedMesh is clustered above both; maxInstances / maxExtentM: instance_clusters.js
export const CLUSTER = { minInstances: 16, minExtentM: 12, maxInstances: 64, maxExtentM: 12 };
// band: cross-fade width as a fraction of the switch distance (at least bandMinM metres); grow: the quad's size over the
// frame's (2 half), so a neighbouring frame's content projected onto the quad's plane still fits; marginM: how far a list
// may lag the shader's exact test; moveStepM: the head movement that rebuilds the lists (half the margin);
// classes: which species classes get impostors by default (foliage.js leafClass of the species' materials: 'grass' if any
// is grass, else 'leaf'); ?impgrass=0|1 overrides the grass default.
export const IMPOSTOR = { band: 0.2, bandMinM: 0.5, grow: 1.15, marginM: 1.0, moveStepM: 0.5, classes: { grass: false, leaf: true } };

// ?imp: '0' off; a positive number scales every switch distance; anything else on at 1
export function impostorOptions(param, { grass = null, blend = null } = {}) {
  if (param === '0') return { on: false, k: 1, grass: false, blend: 3 };
  const n = Number(param);
  const k = param !== null && param !== undefined && param !== '' && Number.isFinite(n) && n > 0 ? n : 1;
  const g = grass === '0' ? false : grass === '1' ? true : IMPOSTOR.classes.grass;
  return { on: true, k, grass: g, blend: blend === '1' ? 1 : 3 };
}
// ?clusters: '0' off
export const clustersOptions = param => ({ on: param !== '0' });

// the cross-fade band of a switch distance s: { near, far, width }
export function fadeBand(s, { band = IMPOSTOR.band, bandMinM = IMPOSTOR.bandMinM } = {}) {
  const width = Math.max(bandMinM, band * s);
  return { near: Math.max(0, s - width / 2), far: s + width / 2, width };
}
// the impostor's share at distance d (0: mesh only, 1: impostor only); the same as the GLSL
export function fadeFraction(d, s, opts) {
  const b = fadeBand(s, opts);
  return Math.min(1, Math.max(0, (d - b.near) / b.width));
}
// interleaved gradient noise (Jimenez 2014) at a pixel centre, the screen-door threshold both sides share; the GLSL below
export function ign(x, y) {
  const f = v => v - Math.floor(v);
  return f(52.9829189 * f(x * 0.06711056 + y * 0.00583715));
}
// which side draws a pixel at fade fraction f: the mesh where ign >= f, the impostor where ign < f (complementary)
export const meshKeeps = (t, f) => !(f > 0 && t < f) && f < 1;
export const impostorKeeps = (t, f) => t < f;

// the class of a species (its materials' names): grass if any is grass (foliage.js leafClass) or a ground cover (clover: a
// low clump of small leaves, which as an impostor turns into the same dark blots as the grass), else leaf
export const speciesClass = s => ((s.materials || []).some(n => leafClass(n) === 'grass' || /Clover/i.test(n)) ? 'grass' : 'leaf');

// Stale-file rule of the contract: every k, json.meshes[mesh_indices[k]].name === meshes[k], and every node of the species
// places one of those meshes. -> { ok: [species], skipped: [{ id, why }] }
export function checkSpecies(manifest, json) {
  const ok = [], skipped = [];
  if (!manifest || manifest.version !== 1 || manifest.layout !== 'hemi-octahedral' || !Array.isArray(manifest.species)) {
    return { ok, skipped: [{ id: '*', why: 'not an impostors.json version 1 hemi-octahedral contract' }] };
  }
  const meshes = (json && json.meshes) || [], nodes = (json && json.nodes) || [];
  for (const s of manifest.species) {
    const idx = s.mesh_indices || [], names = s.meshes || [];
    let why = null;
    if (!idx.length || idx.length !== names.length) why = 'no meshes';
    else for (let k = 0; k < idx.length && !why; k++) {
      const m = meshes[idx[k]];
      if (!m || m.name !== names[k]) why = `mesh ${idx[k]} is ${m ? JSON.stringify(m.name) : 'missing'}, not ${JSON.stringify(names[k])}`;
    }
    if (!why) for (const n of s.nodes || []) {
      if (!nodes[n] || !idx.includes(nodes[n].mesh)) { why = `node ${n} does not place the species`; break; }
    }
    if (!why && !(s.switch_m > 0 && s.half > 0 && s.grid > 1 && Array.isArray(s.geometry_to_plant) && s.geometry_to_plant.length === 16)) why = 'incomplete entry';
    if (why) skipped.push({ id: s.id, why }); else ok.push(s);
  }
  return { ok, skipped };
}

// the instances a list keeps at head distances `dist` (one per member): the mesh those nearer than far + margin, the
// impostor those beyond near - margin (both conservative: the shader's exact test does the rest)
export function splitLists(dist, near, far, margin = IMPOSTOR.marginM) {
  const mesh = [], imp = [];
  for (let i = 0; i < dist.length; i++) {
    if (dist[i] < far + margin) mesh.push(i);
    if (dist[i] > near - margin) imp.push(i);
  }
  return { mesh, imp };
}
// a whole cluster at head distance d of its centre, radius r: 'near' (meshes only), 'far' (impostors only) or 'split'
export function clusterSide(d, r, near, far, margin = IMPOSTOR.marginM) {
  if (d + r < near - margin) return 'near';
  if (d - r > far + margin) return 'far';
  return 'split';
}
// should an InstancedMesh of `count` instances whose pivots span `extentM` metres be clustered
export const shouldCluster = (count, extentM) => count > CLUSTER.minInstances && extentM > CLUSTER.minExtentM;

// ---- GLSL
const DITHER_GLSL = /* glsl */`
float wsImpDither() { return fract( 52.9829189 * fract( dot( gl_FragCoord.xy, vec2( 0.06711056, 0.00583715 ) ) ) ); }`;
// the meshes of a species with impostors: uWsImpFade = (near, 1 / width, on, 0). f from the pivot (instance x model)
export const MESH_FADE_VERT_DECL = '\nuniform vec3 uWsImpEye;\nuniform vec4 uWsImpFade;\nvarying float vWsImpF;';
export const MESH_FADE_VERT_MAIN = /* glsl */`
	{
		mat4 wsFM = modelMatrix;
	#ifdef USE_INSTANCING
		wsFM = wsFM * instanceMatrix;
	#endif
		vWsImpF = uWsImpFade.z > 0.5 ? clamp( ( distance( wsFM[ 3 ].xyz, uWsImpEye ) - uWsImpFade.x ) * uWsImpFade.y, 0.0, 1.0 ) : 0.0;
		if ( vWsImpF >= 1.0 ) gl_Position = vec4( 0.0, 0.0, 2.0, 1.0 );
	}`;
export const MESH_FADE_FRAG_DECL = '\nvarying float vWsImpF;' + DITHER_GLSL;
export const MESH_FADE_FRAG_MAIN = '\n\tif ( vWsImpF > 0.0 && wsImpDither() < vWsImpF ) discard;';

// The impostor: hemi-octahedral helpers (impostor_math.js), the per-instance frame choice and the quad, in plant space
// (instanceMatrix = the placement's instance x inverse(geometry_to_plant): plant -> the mesh's frame)
export const IMP_VERT_DECL = /* glsl */`
uniform vec3 uWsImpEye;
uniform vec4 uWsImpFade;
uniform vec4 uWsImpFrame;
uniform vec4 uWsImpGrid;
uniform mat4 uWsImpGeoInv;
varying vec4 vWsImpA;
varying vec4 vWsImpB;
varying vec4 vWsImpC;
varying vec3 vWsImpX;
varying vec3 vWsImpY;
varying vec3 vWsImpZ;
varying vec3 vWsImpT;
varying float vWsImpF;
vec2 wsHemiOctEncode( vec3 d ) {
	float s = abs( d.x ) + max( d.y, 0.0 ) + abs( d.z );
	vec2 p = d.xz / ( s > 0.0 ? s : 1.0 );
	return vec2( ( p.x + p.y ) * 0.5 + 0.5, ( p.x - p.y ) * 0.5 + 0.5 );
}
vec3 wsHemiOctDecode( vec2 uv ) {
	vec2 o = uv * 2.0 - 1.0;
	vec3 d = vec3( ( o.x + o.y ) * 0.5, 0.0, ( o.x - o.y ) * 0.5 );
	d.y = max( 0.0, 1.0 - abs( d.x ) - abs( d.z ) );
	return normalize( d );
}
void wsFrameBasis( vec3 d, out vec3 r, out vec3 u ) {
	vec3 up = abs( d.y ) > 0.999 ? vec3( 0.0, 0.0, - 1.0 ) : vec3( 0.0, 1.0, 0.0 );
	r = normalize( cross( up, d ) );
	u = cross( d, r );
}
// frame ij (grid point), the quad point's offset from the centre (plant space), the weight -> ( s, t, cell, w )
vec4 wsImpFrameUv( vec2 ij, vec3 q, float w ) {
	vec3 d = wsHemiOctDecode( ij / ( uWsImpGrid.x - 1.0 ) ), r, u;
	wsFrameBasis( d, r, u );
	float h2 = 2.0 * uWsImpFrame.w;
	return vec4( dot( q, r ) / h2 + 0.5, 0.5 - dot( q, u ) / h2, ij.x + ij.y * uWsImpGrid.x, w );
}`;
// replaces three's beginnormal_vertex (begin_vertex: transformed = wsImpP)
export const IMP_VERT_BEGIN = /* glsl */`
	mat4 wsImpPW = modelMatrix * instanceMatrix;
	vec3 wsImpE = ( inverse( wsImpPW ) * vec4( uWsImpEye, 1.0 ) ).xyz - uWsImpFrame.xyz;
	vec3 wsImpD = dot( wsImpE, wsImpE ) > 1e-12 ? normalize( wsImpE ) : vec3( 0.0, 1.0, 0.0 );
	vec3 wsImpR, wsImpU;
	wsFrameBasis( wsImpD, wsImpR, wsImpU );
	vec3 wsImpQ = ( position.x * wsImpR + position.y * wsImpU ) * ( uWsImpFrame.w * uWsImpGrid.z );
	vec3 wsImpP = uWsImpFrame.xyz + wsImpQ;
	{
		float k = uWsImpGrid.x - 1.0;
		vec2 g = wsHemiOctEncode( wsImpD ) * k;
		vec2 b = clamp( floor( g ), 0.0, k - 1.0 );
		vec2 f = clamp( g - b, 0.0, 1.0 );
		vec2 mid = f.x > f.y ? b + vec2( 1.0, 0.0 ) : b + vec2( 0.0, 1.0 );
		vWsImpA = wsImpFrameUv( b, wsImpQ, min( 1.0 - f.x, 1.0 - f.y ) );
		vWsImpB = wsImpFrameUv( mid, wsImpQ, abs( f.x - f.y ) );
		vWsImpC = wsImpFrameUv( b + 1.0, wsImpQ, min( f.x, f.y ) );
	#ifdef WS_IMP_NEAREST
		vec4 wsN0 = vWsImpA.w >= vWsImpB.w && vWsImpA.w >= vWsImpC.w ? vWsImpA : vWsImpB.w >= vWsImpC.w ? vWsImpB : vWsImpC;
		vWsImpA = vec4( wsN0.xyz, 1.0 ); vWsImpB = vec4( 0.0 ); vWsImpC = vec4( 0.0 );
	#endif
	}
	vWsImpX = wsImpPW[ 0 ].xyz; vWsImpY = wsImpPW[ 1 ].xyz; vWsImpZ = wsImpPW[ 2 ].xyz; vWsImpT = wsImpPW[ 3 ].xyz;
	vWsImpF = uWsImpFade.z > 0.5 ? clamp( ( distance( wsImpPW[ 3 ].xyz, uWsImpEye ) - uWsImpFade.x ) * uWsImpFade.y, 0.0, 1.0 ) : 1.0;
	vec3 objectNormal = wsImpD;
	#ifdef USE_TANGENT
	vec3 objectTangent = wsImpR;
	#endif`;
// after the last vertex include: outside the band's near side the quad is not drawn
export const IMP_VERT_END = '\n\tif ( vWsImpF <= 0.0 ) gl_Position = vec4( 0.0, 0.0, 2.0, 1.0 );';

export const IMP_FRAG_DECL = /* glsl */`
uniform sampler2D uWsImpNormal;
uniform vec4 uWsImpFrame;
uniform vec4 uWsImpGrid;
uniform mat4 uWsImpGeoInv;
uniform vec2 uWsImpAoY;
uniform vec3 uWsImpCanC;
uniform vec3 uWsImpCanH;
uniform mat3 uWsImpGCof;
varying vec4 vWsImpA;
varying vec4 vWsImpB;
varying vec4 vWsImpC;
varying vec3 vWsImpX;
varying vec3 vWsImpY;
varying vec3 vWsImpZ;
varying vec3 vWsImpT;
varying float vWsImpF;
#if defined( USE_SHADOWMAP ) && NUM_DIR_LIGHT_SHADOWS > 0
uniform mat4 directionalShadowMatrix[ NUM_DIR_LIGHT_SHADOWS ];
#endif
vec3 wsHemiOctDecode( vec2 uv ) {
	vec2 o = uv * 2.0 - 1.0;
	vec3 d = vec3( ( o.x + o.y ) * 0.5, 0.0, ( o.x - o.y ) * 0.5 );
	d.y = max( 0.0, 1.0 - abs( d.x ) - abs( d.z ) );
	return normalize( d );
}
void wsFrameBasis( vec3 d, out vec3 r, out vec3 u ) {
	vec3 up = abs( d.y ) > 0.999 ? vec3( 0.0, 0.0, - 1.0 ) : vec3( 0.0, 1.0, 0.0 );
	r = normalize( cross( up, d ) );
	u = cross( d, r );
}
// one frame: coverage-weighted colour, plant-space normal and point (impostor_math.js framePoint) accumulated
void wsImpSample( vec4 f, inout vec4 alb, inout vec3 n, inout vec3 p, inout float wa ) {
	if ( f.w <= 0.0 ) return;
	float cell = floor( f.z + 0.5 ), N = uWsImpGrid.x;
	vec2 ij = vec2( mod( cell, N ), floor( cell / N ) );
	vec2 st = clamp( f.xy, 0.0, 1.0 );
	vec2 uv = ( ij + st ) * uWsImpGrid.y;
	vec4 a = texture2D( map, uv );
	vec4 nd = texture2D( uWsImpNormal, uv );
	float w = f.w * a.a;
	alb += vec4( a.rgb * w, w );
	n += ( nd.rgb * 2.0 - 1.0 ) * w;
	vec3 d = wsHemiOctDecode( ij / ( N - 1.0 ) ), r, u;
	wsFrameBasis( d, r, u );
	float h2 = 2.0 * uWsImpFrame.w;
	p += ( uWsImpFrame.xyz + ( st.x - 0.5 ) * h2 * r + ( 0.5 - st.y ) * h2 * u + ( 0.5 - nd.a ) * h2 * d ) * w;
	wa += f.w;
}` + DITHER_GLSL;
// at the top of main: the cross-fade's screen door (the mesh keeps the other pixels)
export const IMP_FRAG_FADE = '\n\tif ( wsImpDither() >= vWsImpF ) discard;';
// replaces three's map_fragment: the atlas colour + coverage, and the pixel's plant-space normal and point
export const IMP_FRAG_MAP = /* glsl */`
	vec4 wsImpAlb = vec4( 0.0 ); vec3 wsImpNp = vec3( 0.0 ); vec3 wsImpPp = vec3( 0.0 ); float wsImpWa = 0.0;
	wsImpSample( vWsImpA, wsImpAlb, wsImpNp, wsImpPp, wsImpWa );
	wsImpSample( vWsImpB, wsImpAlb, wsImpNp, wsImpPp, wsImpWa );
	wsImpSample( vWsImpC, wsImpAlb, wsImpNp, wsImpPp, wsImpWa );
	float wsImpCov = wsImpAlb.a;
	diffuseColor.rgb *= wsImpCov > 1e-5 ? wsImpAlb.rgb / wsImpCov : vec3( 0.0 );
	diffuseColor.a *= wsImpWa > 0.0 ? wsImpCov / wsImpWa : 0.0;
	wsImpNp = dot( wsImpNp, wsImpNp ) > 1e-10 ? normalize( wsImpNp ) : vec3( 0.0, 1.0, 0.0 );
	wsImpPp = wsImpCov > 1e-5 ? wsImpPp / wsImpCov : uWsImpFrame.xyz;
	mat3 wsImpM = mat3( vWsImpX, vWsImpY, vWsImpZ );
	// normals: the cofactor of the plant -> world matrix (its inverse transpose up to scale; any instance scale)
	mat3 wsImpCof = mat3( cross( vWsImpY, vWsImpZ ), cross( vWsImpZ, vWsImpX ), cross( vWsImpX, vWsImpY ) );
	vec3 wsImpPw = wsImpM * wsImpPp + vWsImpT;
	vec3 wsImpNw = normalize( wsImpCof * wsImpNp );
	vec3 wsImpGeo = ( uWsImpGeoInv * vec4( wsImpPp, 1.0 ) ).xyz;
	// item 5's base darkening at the pixel's own height in the plant (the meshes: a vertex attribute)
	float wsImpDepth = clamp( 1.0 - ( wsImpGeo.y - uWsImpAoY.x ) * uWsImpAoY.y, 0.0, 1.0 );
	// item 4's canopy: the ellipsoid normal around the plant's leaf bounds (canopy.js), geometry -> world -> view
	vec3 wsImpCanopyN = vec3( 0.0 );
	if ( uWsImpCanH.x > 0.0 ) {
		vec3 c = ( wsImpGeo - uWsImpCanC ) * uWsImpCanH;
		if ( dot( c, c ) > 1e-12 ) wsImpCanopyN = normalize( ( viewMatrix * vec4( normalize( wsImpCof * ( uWsImpGCof * c ) ), 0.0 ) ).xyz );
	}`;
// after normal_fragment_maps: the atlas normal in view space (three's `normal`; the card the canopy bends)
export const IMP_FRAG_NORMAL = /* glsl */`
	normal = normalize( ( viewMatrix * vec4( wsImpNw, 0.0 ) ).xyz );
	nonPerturbedNormal = normal;`;

// the shader patch on a template's compiled text (after the template's own onBeforeCompile). Throws when three's text
// moved, so a silent no-op cannot ship. o: { nearest }
export function patchImpostorShader(shader, { nearest = false } = {}) {
  const need = (s, what, where) => { if (!s.includes(what)) throw new Error(`impostors.js: ${where} has no ${what} (three or lightmap.js changed?)`); };
  let v = shader.vertexShader, f = shader.fragmentShader;
  for (const x of ['#include <common>', '#include <beginnormal_vertex>', '#include <begin_vertex>', '#include <fog_vertex>']) need(v, x, 'the vertex shader');
  v = v.replace('#include <common>', '#include <common>' + (nearest ? '\n#define WS_IMP_NEAREST' : '') + IMP_VERT_DECL)
    .replace('#include <beginnormal_vertex>', IMP_VERT_BEGIN)
    .replace('#include <begin_vertex>', 'vec3 transformed = wsImpP;')
    .replace('#include <fog_vertex>', '#include <fog_vertex>' + IMP_VERT_END);
  // lightmap.js's world position for the box-projected probe (WS_POS_VERT): the card's point through its placement
  // (wsImpPW = model x instance, as the card itself is drawn). It used to be modelMatrix x uWsImpGeoInv x the point,
  // which left out the instance: every card reflected as if it stood at the mesh's origin.
  if (v.includes(WS_POS_VERT)) v = v.replace(WS_POS_VERT, '\nvWsPos = ( wsImpPW * vec4( transformed, 1.0 ) ).xyz;');
  for (const x of ['#include <map_pars_fragment>', '#include <clipping_planes_fragment>', '#include <map_fragment>', '#include <normal_fragment_maps>']) need(f, x, 'the fragment shader');
  // after map_pars_fragment: the atlas sampler is three's `map`
  f = f.replace('#include <map_pars_fragment>', '#include <map_pars_fragment>' + IMP_FRAG_DECL)
    .replace('#include <clipping_planes_fragment>', '#include <clipping_planes_fragment>' + IMP_FRAG_FADE)
    .replace('#include <map_fragment>', IMP_FRAG_MAP)
    .replace('#include <normal_fragment_maps>', IMP_FRAG_NORMAL);
  // the sun's shadow at the rebuilt point, offset along the normal turned toward the sun (lightmap.js LEAF_SHADOW_GLSL)
  if (f.includes('#include <lights_fragment_begin>')) f = f.replace('#include <lights_fragment_begin>', THREE.ShaderChunk.lights_fragment_begin);
  const sc = 'vDirectionalShadowCoord[ i ]';
  if (f.includes(sc)) {
    f = f.split(sc).join('( directionalShadowMatrix[ i ] * vec4( wsImpPw + wsImpNw * ( dot( wsImpNw, uWsSunDir ) < 0.0 ? - 1.0 : 1.0 ) * directionalLightShadows[ i ].shadowNormalBias, 1.0 ) )');
  }
  // item 5 at the pixel's height; item 4 from the rebuilt point (the meshes: per-vertex attributes the quad has not got)
  if (f.includes('vWsLeafVar.w')) {
    f = f.replace('varying vec4 vWsLeafVar;', 'varying vec4 vWsLeafVar;\nuniform vec4 uWsLeafVar;')
      .split('*= vWsLeafVar.w;').join('*= 1.0 - uWsLeafVar.z * pow( wsImpDepth, uWsLeafVar.w );');
  }
  if (f.includes('vWsCanopyN')) {
    const head = f.indexOf('vec3 wsCardN = geometryNormal;');
    if (head > 0) f = f.slice(0, head) + f.slice(head).split('vWsCanopyN').join('wsImpCanopyN');
  }
  shader.vertexShader = v; shader.fragmentShader = f;
  return shader;
}

// the mesh side: chained onto a plant material (in place; its uniform per material = per mesh, probes.js irr copies)
export function patchMeshFade(material, uniforms) {
  if (!material || material.userData.wsImpFade) return false;
  const prev = material.onBeforeCompile, prevKey = material.customProgramCacheKey;
  material.onBeforeCompile = function (shader, renderer) {
    if (prev) prev.call(this, shader, renderer);
    Object.assign(shader.uniforms, uniforms);
    shader.vertexShader = shader.vertexShader.replace('#include <common>', '#include <common>' + MESH_FADE_VERT_DECL)
      .replace('#include <fog_vertex>', '#include <fog_vertex>' + MESH_FADE_VERT_MAIN);
    shader.fragmentShader = shader.fragmentShader.replace('#include <common>', '#include <common>' + MESH_FADE_FRAG_DECL)
      .replace('#include <clipping_planes_fragment>', '#include <clipping_planes_fragment>' + MESH_FADE_FRAG_MAIN);
  };
  material.customProgramCacheKey = function () { return (prevKey ? prevKey.call(this) : '') + '-impfade'; };
  material.userData.wsImpFade = uniforms;
  material.userData.wsImpBase = { onBeforeCompile: prev, key: prevKey };   // what an impostor made from it builds on
  material.needsUpdate = true;
  return true;
}

// the impostor material from the plant's own (lit) leaf material: its program pieces and uniforms, the atlas as the colour,
// the contract's cutoff. spec: { albedo, normal (textures), frame (Vector4), grid (Vector4), geoInv (Matrix4), aoY (Vector2),
// canC, canH (Vector3), gCof (Matrix3) }, eye / fade: the shared uniform objects
export function makeImpostorMaterial(template, spec, { eye, fade, cutoff = 0.5, nearest = false } = {}) {
  const ud = template.userData; template.userData = {};
  // the template's program without the mesh side of the fade (patchMeshFade chained it on)
  const base = ud.wsImpBase ? ud.wsImpBase.onBeforeCompile : template.onBeforeCompile;
  const baseKey = ud.wsImpBase ? ud.wsImpBase.key : template.customProgramCacheKey;
  const m = template.clone();
  template.userData = ud;
  m.userData = { wsImpostor: true, template };
  m.name = template.name;
  m.defines = { ...(template.defines || {}) };
  m.map = spec.albedo;
  for (const k of ['normalMap', 'roughnessMap', 'metalnessMap', 'aoMap', 'emissiveMap', 'alphaMap', 'bumpMap', 'displacementMap', 'lightMap', 'specularIntensityMap', 'specularColorMap']) if (k in m) m[k] = null;
  // the leaf maps' packed values, as factors (VEGETATION.md table: metallic B = 0, roughness G about 0.5-0.6)
  if (template.metalnessMap) m.metalness = 0;
  if (template.roughnessMap) m.roughness = Math.min(1, template.roughness * 0.55);
  m.alphaTest = cutoff;
  m.transparent = false;
  if (A2C.on && template.alphaTest > 0) useA2C(m);
  const u = { uWsImpEye: eye, uWsImpFade: fade, uWsImpNormal: { value: spec.normal }, uWsImpFrame: { value: spec.frame }, uWsImpGrid: { value: spec.grid },
    uWsImpGeoInv: { value: spec.geoInv }, uWsImpAoY: { value: spec.aoY }, uWsImpCanC: { value: spec.canC }, uWsImpCanH: { value: spec.canH }, uWsImpGCof: { value: spec.gCof } };
  m.onBeforeCompile = function (shader, renderer) {
    if (base) base.call(template, shader, renderer);
    Object.assign(shader.uniforms, u);
    patchImpostorShader(shader, { nearest });
  };
  m.customProgramCacheKey = () => (baseKey ? baseKey.call(template) : '') + (nearest ? '-imp1' : '-imp3');
  return m;
}

// the quad: corners (+-1, +-1) in the frame's right / up, counter-clockwise seen from the head; the bounding sphere is the
// plant's (plant space) so three culls the instances right
export function impostorGeometry(center, half, grow = IMPOSTOR.grow) {
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute([-1, -1, 0, 1, -1, 0, 1, 1, 0, -1, 1, 0], 3));
  g.setAttribute('normal', new THREE.Float32BufferAttribute([0, 0, 1, 0, 0, 1, 0, 0, 1, 0, 0, 1], 3));
  g.setAttribute('uv', new THREE.Float32BufferAttribute([0, 0, 1, 0, 1, 1, 0, 1], 2));
  g.setIndex([0, 1, 2, 0, 2, 3]);
  const c = new THREE.Vector3().fromArray(center), r = half * grow * Math.SQRT2;
  g.boundingSphere = new THREE.Sphere(c, r);
  g.boundingBox = new THREE.Box3(c.clone().subScalar(r), c.clone().addScalar(r));
  return g;
}


// ---- the viewer side
function nodeObjects(parser) {
  const out = new Map();
  for (const [obj, a] of parser.associations) if (obj && obj.isObject3D && a && a.nodes !== undefined) out.set(a.nodes, obj);
  return out;
}
const isNodeObject = (o, parser) => ((parser.associations.get(o) || {}).nodes !== undefined);
function primsOf(obj, parser) {
  if (obj.isMesh) return [obj];
  return obj.children.filter(c => c.isMesh && !isNodeObject(c, parser));
}
const matsOf = o => [].concat(o.material).filter(Boolean);
const triCount = g => (g.index ? g.index.count : g.getAttribute('position').count) / 3;
const tplMaterial = p => matsOf(p).find(x => isLeafCard(x, THREE)) || null;
// the primitive whose leaf-card material has the most triangles: the impostor's lighting template
function templatePrim(prims) {
  let best = null, bt = -1;
  for (const p of prims) {
    if (!tplMaterial(p)) continue;
    const t = triCount(p.geometry);
    if (t > bt) { bt = t; best = p; }
  }
  return best;
}
// a geometry sharing the source's attributes / index (no copy), with its own instanced attributes for n instances
function clusterGeometry(src, n) {
  const g = new THREE.BufferGeometry();
  g.setIndex(src.index);
  for (const [k, a] of Object.entries(src.attributes)) {
    if (a.isInstancedBufferAttribute) {
      g.setAttribute(k, new THREE.InstancedBufferAttribute(new a.array.constructor(n * a.itemSize), a.itemSize, a.normalized, a.meshPerAttribute)
        .setUsage(THREE.DynamicDrawUsage));
    } else g.setAttribute(k, a);
  }
  for (const [k, v] of Object.entries(src.morphAttributes)) g.morphAttributes[k] = v;
  src.groups.forEach(x => g.addGroup(x.start, x.count, x.materialIndex));
  if (src.boundingBox) g.boundingBox = src.boundingBox.clone();
  if (src.boundingSphere) g.boundingSphere = src.boundingSphere.clone();
  g.name = src.name; g.userData = src.userData;
  return g;
}
// copy the per-instance rows `rows` (source instance indices) of the source attribute `a` into `b`
function copyRows(a, b, rows) {
  const n = a.itemSize, A = a.array, B = b.array;
  for (let k = 0; k < rows.length; k++) { const s = rows[k] * n; for (let c = 0; c < n; c++) B[k * n + c] = A[s + c]; }
  b.clearUpdateRanges(); b.addUpdateRange(0, rows.length * n); b.needsUpdate = true;
}
// a cluster mesh draws the source instances `rows`: matrices, every instanced attribute, instanceColor
function writeInstances(cm, src, rows) {
  copyRows(src.instanceMatrix, cm.instanceMatrix, rows);
  for (const [k, b] of Object.entries(cm.geometry.attributes)) if (b.isInstancedBufferAttribute && src.geometry.attributes[k]) copyRows(src.geometry.attributes[k], b, rows);
  if (src.instanceColor) {
    if (!cm.instanceColor) cm.instanceColor = new THREE.InstancedBufferAttribute(new Float32Array(cm.instanceMatrix.count * 3), 3);
    copyRows(src.instanceColor, cm.instanceColor, rows);
  }
  cm.count = rows.length;
}
// the source's per-instance data versions (a re-evaluation bumps them: the clusters re-copy). The attribute list is looked up
// again only when the geometry's attribute set changed (probes.js re-wraps a geometry to add wsPlantAmb)
function srcVersion(src) {
  const g = src.geometry;
  if (!g.userData || g.__wsInst === undefined || g.__wsInstN !== Object.keys(g.attributes).length) {
    g.__wsInst = Object.values(g.attributes).filter(a => a.isInstancedBufferAttribute); g.__wsInstN = Object.keys(g.attributes).length;
  }
  let v = src.instanceMatrix.version + (src.instanceColor ? src.instanceColor.version : 0);
  for (const a of g.__wsInst) v += a.version;
  return v;
}

// Installs both parts on the loaded scene (after the probes' irradiance: the plants' materials are their own then).
//   scene, visual (the glTF scene root), parser (GLTFLoader's), entries (lightmap.js: the lit material slots), ktx2 (the
//   KTX2Loader), sideUrl ('scene/scene_c/'), opts: { imp: impostorOptions(), clusters: clustersOptions(), irr,
//   thin: grass_thin.js grassThinOptions() or null }.
// The clusters are made at once; the impostors once impostors.json and the atlases are in (`ready`, a promise); until then
// the plants draw as before. -> { update(eye, shadowState), hold(on), ready, stats, units, species, eye, summary() }
export function installVegetation({ scene, visual, parser, entries, ktx2, sideUrl, opts, fetchJson = u => fetch(u).then(r => (r.ok ? r.json() : null)) }) {
  const t0 = performance.now();
  const eye = { value: new THREE.Vector3() };
  const stats = { clusteredMeshes: 0, clusters: 0, species: 0, skipped: [], impostorMeshes: 0, placements: 0, msClusters: 0, msImpostors: 0, msLists: 0, rebuilds: 0,
    grassUnits: 0, grassInstances: 0, grassListed: 0 };
  // grass thinning (grass_thin.js): one set of uniforms for every grass material; the eye is the impostors' (the head)
  const thin = opts.thin && opts.thin.on ? opts.thin : null;
  const thinU = thin ? (v => ({ uWsThinEye: eye, uWsThinA: { value: v.a }, uWsThinB: { value: v.b } }))(thinUniformValues(thin, THREE)) : null;
  let thinReady = false;
  const units = [], bySrc = new Map(), species = [], impSrcs = [];
  // the plants: meshes whose slots are foliage without a lightmap
  const slots = new Map();
  for (const e of entries) {
    if (!slots.has(e.mesh)) slots.set(e.mesh, { fol: false, lit: false });
    const s = slots.get(e.mesh);
    if (e.tex) s.lit = true; else if (isFoliage(e.src)) s.fol = true;
  }
  const isPlantMesh = m => { const s = slots.get(m); return !!s && s.fol && !s.lit; };
  const W = new THREE.Vector3();
  const pivot = (mesh, i, out) => { const a = mesh.instanceMatrix.array; W.set(a[i * 16 + 12], a[i * 16 + 13], a[i * 16 + 14]).applyMatrix4(mesh.matrixWorld); return W.toArray(out); };
  const extentOf = mesh => {
    const p = [0, 0, 0]; let x0 = Infinity, x1 = -Infinity, z0 = Infinity, z1 = -Infinity;
    for (let i = 0; i < mesh.count; i++) { pivot(mesh, i, p); x0 = Math.min(x0, p[0]); x1 = Math.max(x1, p[0]); z0 = Math.min(z0, p[2]); z1 = Math.max(z1, p[2]); }
    return Math.max(x1 - x0, z1 - z0);
  };
  const all = n => Array.from({ length: n }, (_, i) => i);

  // ---- 1. clusters: every primitive set (a node's InstancedMesh primitives) that qualifies, or carries an impostor species
  function makeClusters(impMeshes) {
    const t = performance.now();
    visual.updateMatrixWorld(true);
    const sets = new Map();
    visual.traverse(o => {
      if (!o.isInstancedMesh || !isPlantMesh(o) || !o.visible || !o.parent) return;
      const key = isNodeObject(o, parser) ? o : o.parent;
      if (!sets.has(key)) sets.set(key, []);
      sets.get(key).push(o);
    });
    for (const prims0 of sets.values()) {
      // one node's primitives share the instances; anything else stands alone
      const prims = prims0.filter(p => p.count === prims0[0].count);
      const rest = prims0.filter(p => !prims.includes(p));
      for (const set of [prims, ...rest.map(p => [p])]) {
        if (!set.length) continue;
        const lead = set[0];
        const split = opts.clusters.on && shouldCluster(lead.count, extentOf(lead));
        const grass = set.some(p => matsOf(p).some(m => isGrassMaterialName(m.name)));
        if (!split && !set.some(p => impMeshes.has(p)) && !(thin && grass)) continue;
        if (!lead.geometry.boundingBox) lead.geometry.computeBoundingBox();
        const groups = split ? clusterInstancedMesh(lead, { maxInstances: CLUSTER.maxInstances, maxExtentM: CLUSTER.maxExtentM }).map(c => c.indices)
          : [Uint32Array.from(all(lead.count))];
        const list = [];
        groups.forEach((idx, k) => {
          const unit = { prims: [], idx, pivots: new Float32Array(idx.length * 3), center: new THREE.Vector3(), radius: 0, sp: null, plain: false,
            impSrc: null, iSel: [], state: null, grass, hash: null, listed: idx.length };
          for (const src of set) {
            const cm = new THREE.InstancedMesh(clusterGeometry(src.geometry, idx.length), null, idx.length);
            Object.defineProperty(cm, 'material', { get: () => src.material, set() {}, configurable: true });
            cm.name = `${src.name}_cl${k}`;
            cm.matrixAutoUpdate = false; cm.matrix.copy(src.matrix);
            cm.castShadow = src.castShadow; cm.receiveShadow = src.receiveShadow; cm.renderOrder = src.renderOrder;
            cm.layers.mask = src.layers.mask; cm.frustumCulled = src.frustumCulled;
            cm.raycast = () => {};
            cm.onBeforeRender = function (...a) { if (src.onBeforeRender) src.onBeforeRender.apply(src, a); };   // probes.js material swap
            cm.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
            cm.userData.wsCluster = { src, k };
            writeInstances(cm, src, idx);
            src.parent.add(cm);
            cm.updateMatrixWorld(true);
            cm.computeBoundingSphere();               // every member: kept while the list shrinks
            unit.prims.push({ src, cm, ver: srcVersion(src) });
          }
          for (let i = 0; i < idx.length; i++) pivot(lead, idx[i], unit.pivots.subarray(3 * i, 3 * i + 3));
          if (grass) {
            unit.hash = new Float32Array(idx.length);
            for (let i = 0; i < idx.length; i++) unit.hash[i] = thinHash(unit.pivots.subarray(3 * i, 3 * i + 3));
          }
          const s = unit.prims[0].cm.boundingSphere.clone().applyMatrix4(unit.prims[0].cm.matrixWorld);
          unit.center.copy(s.center); unit.radius = s.radius;
          unit.state = 'full';
          list.push(unit); units.push(unit);
        });
        for (const src of set) { src.visible = false; bySrc.set(src, list); }
        if (groups.length > 1) { stats.clusteredMeshes += set.length; stats.clusters += groups.length * set.length; }
      }
    }
    stats.msClusters = +(performance.now() - t).toFixed(1);
  }

  // ---- 2. impostors
  const ready = (async () => {
    let manifest = null;
    if (opts.imp.on && opts.irr) {
      try { manifest = await fetchJson(sideUrl + 'impostors.json'); } catch { manifest = null; }
    }
    const t = performance.now();
    const nodes = nodeObjects(parser), chosen = [];
    if (manifest) {
      const { ok, skipped } = checkSpecies(manifest, parser.json);
      stats.skipped.push(...skipped);
      for (const s of ok) {
        const cls = speciesClass(s);
        if (cls === 'grass' ? !opts.imp.grass : !IMPOSTOR.classes.leaf) { stats.skipped.push({ id: s.id, why: `class ${cls} off` }); continue; }
        const nd = [];
        let why = null;
        for (const n of s.nodes) {
          const obj = nodes.get(n);
          if (!obj) { why = `node ${n} not loaded`; break; }
          const prims = primsOf(obj, parser);
          if (!prims.length || prims.some(q => !isPlantMesh(q))) { why = `node ${n}: not a plant without a lightmap`; break; }
          if (prims.some(q => q.userData && q.userData.wsCullDistance)) { why = `node ${n}: a distance-culled prop`; break; }
          if (prims.some(q => q.isInstancedMesh) !== prims.every(q => q.isInstancedMesh)) { why = `node ${n}: mixed primitives`; break; }
          const tp = templatePrim(prims);
          if (!tp) { why = `node ${n}: no leaf material`; break; }
          nd.push({ obj, prims, tp });
        }
        if (why) { stats.skipped.push({ id: s.id, why }); continue; }
        chosen.push({ s, nodes: nd, cls });
      }
    }
    makeClusters(new Set(chosen.flatMap(c => c.nodes.flatMap(n => n.prims.filter(q => q.isInstancedMesh)))));
    if (!chosen.length) return;
    const load = url => ktx2.loadAsync(sideUrl + url).then(x => {
      x.flipY = false;
      x.minFilter = x.mipmaps && x.mipmaps.length > 1 ? THREE.LinearMipmapLinearFilter : THREE.LinearFilter;
      x.magFilter = THREE.LinearFilter; x.needsUpdate = true;
      return x;
    });
    const t1 = performance.now();
    const tex = await Promise.all(chosen.map(c => Promise.all([load(c.s.albedo), load(c.s.normal)])
      .catch(err => { stats.skipped.push({ id: c.s.id, why: 'atlas: ' + err.message }); return null; })));
    stats.msAtlases = +(performance.now() - t1).toFixed(0);
    const cutoff = manifest.alpha_cutoff > 0 ? manifest.alpha_cutoff : 0.5;
    const nearest = opts.imp.blend === 1;
    chosen.forEach((c, ci) => {
      if (!tex[ci]) return;
      const [albedo, normal] = tex[ci];
      normal.colorSpace = THREE.NoColorSpace;
      const s = c.s, S = s.switch_m * opts.imp.k, band = fadeBand(S);
      const Ginv = new THREE.Matrix4().fromArray(s.geometry_to_plant).invert();
      const gCof = new THREE.Matrix3().setFromMatrix4(Ginv).transpose();     // G's inverse transpose: geometry -> plant normals
      // item 5 / item 4 of the template primitive (geometry space): its height range, the plant's leaf bounds
      const tp0 = c.nodes[0].tp, tpg = tp0.geometry;
      if (!tpg.boundingBox) tpg.computeBoundingBox();
      const lo = tpg.boundingBox.min.y, h = tpg.boundingBox.max.y - lo;
      const canBox = new THREE.Box3();
      for (const q of c.nodes[0].prims) if (tplMaterial(q)) { if (!q.geometry.boundingBox) q.geometry.computeBoundingBox(); canBox.union(q.geometry.boundingBox); }
      const cw = canopyWeight(tplMaterial(tp0).name) > 0 && !canBox.isEmpty();
      const ch = [0, 1, 2].map(k => (canBox.max.getComponent(k) - canBox.min.getComponent(k)) / 2), chm = Math.max(...ch, 1e-6);
      const spec = { albedo, normal, frame: new THREE.Vector4(...s.center, s.half), grid: new THREE.Vector4(s.grid, 1 / s.grid, IMPOSTOR.grow, 0),
        geoInv: Ginv, aoY: new THREE.Vector2(lo, h > 1e-6 ? 1 / h : 0), gCof,
        canC: cw ? canBox.getCenter(new THREE.Vector3()) : new THREE.Vector3(),
        canH: cw ? new THREE.Vector3(...ch.map(x => 1 / Math.max(x, CANOPY.minAxis * chm) ** 2)) : new THREE.Vector3() };
      const fade = { value: new THREE.Vector4(band.near, 1 / band.width, 0, 0) };          // z: on (update)
      const sp = { id: s.id, cls: c.cls, S, band, spec, fade, meshFade: { uWsImpEye: eye, uWsImpFade: fade }, cutoff, nearest,
        geo: impostorGeometry(s.center, s.half), placements: 0 };
      species.push(sp);
      for (const nd of c.nodes) {
        if (nd.tp.isInstancedMesh) {
          // one impostor InstancedMesh per source (all its instances; its list = the union of its clusters' lists): rows =
          // instance x inverse(G), the source's per-instance attributes (wsPlantAmb...) copied by index
          const src = nd.tp, n = src.count, list = bySrc.get(src) || [];
          if (!list.length) continue;
          const g = new THREE.BufferGeometry();
          for (const k of ['position', 'normal', 'uv']) g.setAttribute(k, sp.geo.getAttribute(k));
          g.setIndex(sp.geo.index); g.boundingSphere = sp.geo.boundingSphere; g.boundingBox = sp.geo.boundingBox;
          for (const [k, a] of Object.entries(src.geometry.attributes)) {
            if (a.isInstancedBufferAttribute) g.setAttribute(k, new THREE.InstancedBufferAttribute(new a.array.constructor(n * a.itemSize), a.itemSize, a.normalized).setUsage(THREE.DynamicDrawUsage));
          }
          const tpl = tplMaterial(src);
          const im = new THREE.InstancedMesh(g, makeImpostorMaterial(tpl, spec, { eye, fade, cutoff, nearest }), n);
          im.name = `${s.id}_impostors`;
          im.matrixAutoUpdate = false; im.matrix.copy(src.matrix);
          im.castShadow = false; im.receiveShadow = src.receiveShadow; im.raycast = () => {};
          im.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
          const full = new Float32Array(n * 16), M = new THREE.Matrix4();
          for (let i = 0; i < n; i++) M.fromArray(src.instanceMatrix.array, i * 16).multiply(Ginv).toArray(full, i * 16);
          im.instanceMatrix.array.set(full);
          src.parent.add(im);
          im.updateMatrixWorld(true);
          im.computeBoundingSphere();
          im.count = 0; im.visible = false;
          const r = { mesh: im, full, src, units: list, tpl, sp, dirty: true };
          impSrcs.push(r);
          for (const u of list) { u.sp = sp; u.impSrc = r; u.state = null; }
          sp.placements += n;
          stats.impostorMeshes++;
        } else {
          // a plain placement: one unit, one impostor instance with its own template (its own SH, its own plant ambient)
          const box = new THREE.Box3();
          for (const q of nd.prims) box.expandByObject(q);
          const sphere = box.getBoundingSphere(new THREE.Sphere());
          const tpl = tplMaterial(nd.tp);
          const im = new THREE.InstancedMesh(sp.geo, makeImpostorMaterial(tpl, spec, { eye, fade, cutoff, nearest }), 1);
          im.name = `${s.id}_impostor_${nd.obj.name}`;
          im.matrixAutoUpdate = false;
          im.matrix.copy(visual.matrixWorld).invert().multiply(nd.obj.matrixWorld);
          im.setMatrixAt(0, Ginv);
          im.castShadow = false; im.receiveShadow = nd.tp.receiveShadow; im.raycast = () => {};
          visual.add(im);
          im.updateMatrixWorld(true);
          im.computeBoundingSphere();
          im.visible = false;
          const unit = { prims: nd.prims.map(q => ({ src: q, cm: null })), idx: null, pivots: Float32Array.from(new THREE.Vector3().setFromMatrixPosition(nd.obj.matrixWorld).toArray()),
            center: sphere.center, radius: sphere.radius, sp, plain: true, imp: { mesh: im, tp: nd.tp, tpl }, iSel: [], state: null };
          units.push(unit); sp.placements++;
          stats.impostorMeshes++;
        }
      }
      stats.species++; stats.placements += sp.placements;
    });
    patchAll();
    stats.msImpostors = +(performance.now() - t).toFixed(1);
  })();

  // the meshes' side of the fade on every material of every species' primitive (again on a material swap), and a new
  // impostor material when its template was swapped (the P key, a variant)
  function patchAll() {
    if (thinReady) for (const u of units) if (isThin(u)) for (const p of u.prims) for (const m of matsOf(p.src)) patchThin(m, thinU);
    for (const u of units) {
      if (!u.sp) continue;
      for (const p of u.prims) for (const m of matsOf(p.src)) patchMeshFade(m, u.sp.meshFade);
      if (u.plain) {
        const tpl = tplMaterial(u.imp.tp);
        if (tpl && tpl !== u.imp.tpl) { u.imp.tpl = tpl; u.imp.mesh.material = makeImpostorMaterial(tpl, u.sp.spec, { eye, fade: u.sp.fade, cutoff: u.sp.cutoff, nearest: u.sp.nearest }); }
      }
    }
    for (const r of impSrcs) {
      const tpl = tplMaterial(r.src);
      if (tpl && tpl !== r.tpl) { r.tpl = tpl; r.mesh.material = makeImpostorMaterial(tpl, r.sp.spec, { eye, fade: r.sp.fade, cutoff: r.sp.cutoff, nearest: r.sp.nearest }); }
    }
  }
  // a grass unit thinned by distance: grass, no impostor species (?impgrass=1 leaves those alone), thinning on
  const isThin = u => !!(thin && thinReady && u.grass && !u.sp && u.hash);
  // an impostor source's list: the union of its units' selections (source instance indices)
  function flush() {
    for (const r of impSrcs) {
      if (!r.dirty) continue;
      r.dirty = false;
      const rows = [];
      for (const u of r.units) for (const k of u.iSel) rows.push(u.idx[k]);
      const im = r.mesh, D = im.instanceMatrix.array, F = r.full;
      for (let k = 0; k < rows.length; k++) for (let e = 0; e < 16; e++) D[k * 16 + e] = F[rows[k] * 16 + e];
      im.instanceMatrix.clearUpdateRanges(); im.instanceMatrix.addUpdateRange(0, rows.length * 16); im.instanceMatrix.needsUpdate = true;
      for (const [k, b] of Object.entries(im.geometry.attributes)) if (b.isInstancedBufferAttribute && r.src.geometry.attributes[k]) copyRows(r.src.geometry.attributes[k], b, rows);
      im.count = rows.length; im.visible = rows.length > 0;
    }
  }
  // a unit's meshes draw the members mSel and its impostors iSel (indices into the unit's members)
  function setUnit(u, mSel, iSel) {
    for (const p of u.prims) {
      if (p.cm) { if (mSel.length) writeInstances(p.cm, p.src, mSel.length === u.idx.length ? u.idx : mSel.map(k => u.idx[k])); p.cm.visible = mSel.length > 0; }
      else p.src.visible = mSel.length > 0;
    }
    if (u.plain) u.imp.mesh.visible = iSel.length > 0;
    else if (u.impSrc) { u.iSel = iSel; u.impSrc.dirty = true; }
    stats.rebuilds++;
  }
  // the head moved: per unit with impostors, which side of the band each member is on
  function lists(e) {
    const t = performance.now();
    let d = new Float32Array(256);
    for (const u of units) {
      if (!u.sp) {
        if (!isThin(u)) continue;
        // grass: the members the shader can still draw from here (conservative by THIN_LIST.marginM)
        const n = u.idx.length;
        let keep = null;
        if (!thinUntouched(e.distanceTo(u.center), u.radius, thin.curve, thin.k)) {
          if (d.length < n) d = new Float32Array(n);
          for (let i = 0; i < n; i++) d[i] = Math.hypot(u.pivots[3 * i] - e.x, u.pivots[3 * i + 1] - e.y, u.pivots[3 * i + 2] - e.z);
          keep = thinList(d.subarray(0, n), u.hash, thin.curve, thin.k, THIN_LIST.marginM);
        }
        const key = keep && keep.length < n ? `t${keep.join(',')}` : 'full';
        if (key === u.state) continue;
        u.state = key;
        setUnit(u, keep && keep.length < n ? keep : all(n), []);
        u.listed = keep && keep.length < n ? keep.length : n;
        continue;
      }
      const { near, far } = u.sp.band, n = u.plain ? 1 : u.idx.length;
      const side = clusterSide(e.distanceTo(u.center), u.radius, near, far);
      let key = side, ml = null, il = null;
      if (side === 'split') {
        if (d.length < n) d = new Float32Array(n);
        for (let i = 0; i < n; i++) d[i] = Math.hypot(u.pivots[3 * i] - e.x, u.pivots[3 * i + 1] - e.y, u.pivots[3 * i + 2] - e.z);
        ({ mesh: ml, imp: il } = splitLists(d.subarray(0, n), near, far));
        key = `s${ml.join(',')}|${il.join(',')}`;
      }
      if (key === u.state) continue;
      u.state = key;
      setUnit(u, side === 'near' ? all(n) : side === 'far' ? [] : ml, side === 'near' ? [] : side === 'far' ? all(n) : il);
    }
    flush();
    stats.msLists = +(performance.now() - t).toFixed(2);
  }
  function syncVersions() {
    for (const u of units) for (const p of u.prims) {
      if (!p.cm) continue;
      const v = srcVersion(p.src);
      if (v !== p.ver) { p.ver = v; u.state = null; if (u.impSrc) u.impSrc.dirty = true; }
    }
  }
  // modes: 'hold' (every mesh instance, no impostor, no fade), 'shader' (every mesh instance and every impostor, the shaders
  // switch: while the shadow map is pending or live), 'cut' (the lists too: the frozen shadow map is safe from them)
  let mode = null, holding = false, last = null, frames = 0;
  function setAll(m) {
    for (const u of units) {
      if (!u.sp) { if (u.state !== 'full') { setUnit(u, all(u.idx.length), []); u.state = 'full'; u.listed = u.idx.length; } continue; }
      if (u.state === m) continue;
      const n = u.plain ? 1 : u.idx.length;
      setUnit(u, all(n), m === 'shader' ? all(n) : []);
      u.state = m;
    }
    flush();
  }
  function update(eyePos, shadow) {
    eye.value.copy(eyePos);
    frames++;
    const m = holding || (!species.length && !thinReady) ? 'hold' : shadow === 'frozen' || shadow === 'free' ? 'cut' : 'shader';
    for (const sp of species) sp.fade.value.z = m === 'hold' ? 0 : 1;
    if (m !== mode) { mode = m; last = null; for (const u of units) if (u.sp) u.state = null; }
    if (frames % 30 === 1 && (species.length || thinReady)) patchAll();
    syncVersions();
    if (thinReady && frames % 30 === 1) grassStats();
    if (m !== 'cut') { setAll(m); return; }
    if (last && last.distanceTo(eyePos) < IMPOSTOR.moveStepM && !units.some(u => u.state === null)) { flush(); return; }
    last = (last || new THREE.Vector3()).copy(eyePos);
    lists(eyePos);
  }
  // a redraw of the frozen shadow map or a probe re-capture is coming (main.js applyScenarioLights): every mesh instance,
  // no impostor, no fade, at once, until hold(false)
  function hold(on) {
    holding = !!on;
    if (!holding) return;
    for (const sp of species) sp.fade.value.z = 0;
    mode = 'hold'; last = null;
    for (const u of units) if (u.sp) u.state = null;
    setAll('hold');
  }
  // the head of THIS render: three calls scene.onBeforeRender after its XR camera update, with the XR camera (its pose is
  // the centre between the eyes) in WebXR: both eyes get one quad and one frame blend
  const prevBR = scene.onBeforeRender;
  scene.onBeforeRender = function (renderer, sc, camera, ...rest) {
    if (camera && !holding) eye.value.setFromMatrixPosition(camera.matrixWorld);
    if (prevBR) return prevBR.call(this, renderer, sc, camera, ...rest);
  };
  function grassStats() {
    let n = 0, l = 0, k = 0;
    for (const u of units) if (isThin(u)) { k++; n += u.idx.length; l += u.listed; }
    stats.grassUnits = k; stats.grassInstances = n; stats.grassListed = l;
  }
  // the grass patch once the species are known (a grass species with impostors is not thinned)
  ready.then(() => { if (thin) { thinReady = true; for (const u of units) if (u.sp === null) u.state = null; patchAll(); grassStats(); } }).catch(() => {});
  return { update, hold, ready, stats, units, species, eye, thin,
    summary: () => `${stats.clusters} clusters of ${stats.clusteredMeshes} instanced meshes; impostors: ${stats.species} species, ${stats.placements} placements` +
      (thin ? `; grass thinned (x${thin.k}): ${stats.grassListed} of ${stats.grassInstances} clumps listed` : '') };
}
