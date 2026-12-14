// Vegetation lit by a Cycles-baked irradiance volume (Docs/PLAN_BLENDER_BAKE.md X2; Tools/blender/webship_export/
// veg_volume.py writes it, export-all step `vegvolume`). A Blender scene's plants used to get one colour + one direction
// each (the light bake's vegetation "constant") or, for the trees no lightmap layout can hold, the unlit fill (the
// probes' SH + the frozen sun shadow): canopies 1.1-1.2 stops too bright, shrubs up to 1 stop too dark against Cycles.
// Here every plant material reads, per pixel, a grid of probes Cycles baked over the site (a fine cascade over the play
// zone, a coarse one over every plant), so a leaf inside a crown gets the crown's shade and a leaf on its rim the sky:
//   E(n) = rgb x (1 + d . n)  +  sun x V x max(0, n . s)          (veg_place.py: the ambient's mono L1 + the sun, exact
//                                                                   in direction, its visibility V at the grid's size)
// and the back of a leaf the same at -n times the material's translucency (Cycles' Translucent BSDF weight, read off
// the Blender node tree): a leaf lit from behind glows as in the render. Per vertex, the plant's own sky occlusion
// (vegetation.json `vertex`, an attribute the export adds; ?vegao=) darkens the crowns' insides below the grid's size.
//
// The data: vegetation.json (cascades, scale, sun, materials) + vegetation/volume.bin: an RGBA8 3D texture, two slabs
// per cascade along its depth (slab 0 = sqrt(rgb / scale), V; slab 1 = d / 2 + 1 / 2). One sampler, two trilinear
// fetches per pixel (four in the 2-cell band where the fine cascade fades into the coarse one), no pass: WebXR and
// Quest included. Which meshes: those whose material's stem (Unreal's MI_<stem>[__<mesh>]_<n>[_TwoSided] = the Blender
// material) is listed under `materials`; their lightmap (the vegetation constant) and the unlit fill are left aside.
// WebGL path only (the WebGPU path, ?post=, keeps the bake's constants). ?veg=0: off (the A/B baseline).
import * as THREE from 'three';

export const VEG = {
  on: false,
  data: null,              // vegetation.json
  stems: new Map(),        // material stem -> { translucency }
  aoK: 0.8,                // ?vegao=<k>[,n]: the vertex sky occlusion's strength (0 = off; 0.8 measured, PLAN X2) ...
  aoNorm: 0,               // ... ,n: over its material's mean (only its variation: the grid holds the crown's level)
  transK: 1,               // ?vegtrans=<k>: x every material's translucency
  attr: null,              // the vertex attribute's name in the geometry (vegetation.json vertex.attribute), or null
};

// the shared uniforms (one set: every plant material binds the same texture)
const U = {
  uVegTex: { value: null },
  uVegSize: { value: new THREE.Vector3(1, 1, 1) },
  uVegO0: { value: new THREE.Vector3() }, uVegC0: { value: new THREE.Vector3(1, 1, 1) }, uVegN0: { value: new THREE.Vector3(1, 1, 1) },
  uVegO1: { value: new THREE.Vector3() }, uVegC1: { value: new THREE.Vector3(1, 1, 1) }, uVegN1: { value: new THREE.Vector3(1, 1, 1) },
  uVegS: { value: new THREE.Vector2() },
  uVegScale: { value: 1 },
  uVegSun: { value: new THREE.Vector3() },
  uVegSunDir: { value: new THREE.Vector3(0, 1, 0) },
  uVegK: { value: new THREE.Vector4(1, 1, 0, 0) },   // x: vertex occlusion strength, y: translucency scale
};

// Unreal's instance name back to the Blender material's stem (veg_place.py stem_of_gltf_material: kept equal by the tests)
export function materialStem(name) {
  return String(name || '').replace(/^MI_/, '').replace(/_\d+(_TwoSided)?$/, '').split('__')[0];
}
// the material's row: its stem, else the stem without the material bake's variant suffix (_i<pass index>, _v<variant>:
// the jacaranda's four leaf variants are MI_jacaranda_tree_leaves_v0..3)
export function stemRow(name, stems = VEG.stems) {
  const s = materialStem(name);
  return stems.get(s) || stems.get(s.replace(/(_i\d+)?(_v\d+)?$/, '')) || null;
}

// the vertex occlusion's default strength: on the Pavilion garden 1 left the crowns 0.46-0.52 stop under Cycles (the
// grid's probes inside a crown already hold part of what the vertex sees: the two overlap), 0 put them 0.3-0.9 over, 0.8
// within 0.31 stop on every camera (plant pixels; Docs/PLAN_BLENDER_BAKE.md X2)
export const AO_DEFAULT = 0.8;
export function vegOptions(param, aoParam, transParam) {
  const ao = String(aoParam === null || aoParam === undefined ? '' : aoParam).split(',');
  return { on: param !== '0', aoK: ao[0] === '' ? AO_DEFAULT : Math.max(0, Number(ao[0]) || 0), aoNorm: ao[1] === 'n' ? 1 : 0,
           transK: transParam === null || transParam === undefined || transParam === '' ? 1 : Math.max(0, Number(transParam) || 0) };
}

// the cascades as the shader reads them: [fine or the only one, coarse or the same again], slice offsets
export function cascadeUniforms(vol) {
  const cs = vol.cascades || [];
  if (!cs.length) return null;
  const a = cs[0], b = cs[cs.length - 1];
  return { c0: a, c1: b, slices: [a.slice, b.slice], fine: cs.length > 1 };
}

// one probe as the shader decodes it (the tests check it against veg_place.py's encode)
export function decodeProbe(s0, s1, scale) {
  return { rgb: s0.slice(0, 3).map(c => (c / 255) ** 2 * scale), d: s1.slice(0, 3).map(c => c / 255 * 2 - 1), v: s0[3] / 255 };
}

export async function loadVegetation(base, { fetchJson = u => fetch(u).then(r => (r.ok ? r.json() : null)).catch(() => null),
  fetchBin = u => fetch(u).then(r => (r.ok ? r.arrayBuffer() : null)).catch(() => null) } = {}) {
  const data = await fetchJson(base + 'vegetation.json');
  if (!data || !data.volume || !data.volume.file) return null;
  const buf = await fetchBin(base + data.volume.file);
  const [W, H, D] = data.volume.size;
  if (!buf || buf.byteLength !== W * H * D * 4) { console.warn('[webship] vegetation volume: bad or missing', data.volume.file); return null; }
  const cu = cascadeUniforms(data.volume);
  if (!cu) return null;
  const tex = new THREE.Data3DTexture(new Uint8Array(buf), W, H, D);
  tex.format = THREE.RGBAFormat;
  tex.type = THREE.UnsignedByteType;
  tex.minFilter = tex.magFilter = THREE.LinearFilter;
  tex.wrapS = tex.wrapT = tex.wrapR = THREE.ClampToEdgeWrapping;
  tex.unpackAlignment = 1;
  tex.generateMipmaps = false;
  tex.needsUpdate = true;
  U.uVegTex.value = tex;
  U.uVegSize.value.set(W, H, D);
  U.uVegO0.value.fromArray(cu.c0.origin); U.uVegC0.value.fromArray(cu.c0.cell); U.uVegN0.value.fromArray(cu.c0.dims);
  U.uVegO1.value.fromArray(cu.c1.origin); U.uVegC1.value.fromArray(cu.c1.cell); U.uVegN1.value.fromArray(cu.c1.dims);
  // no fine cascade: the fade weight never rises above 0 (dims 0 make every distance negative)
  if (!cu.fine) U.uVegN0.value.set(0, 0, 0);
  U.uVegS.value.set(cu.slices[0], cu.slices[1]);
  U.uVegScale.value = data.volume.scale;
  U.uVegSun.value.fromArray(data.sun && data.sun.rgb || [0, 0, 0]);
  U.uVegSunDir.value.fromArray(data.sun && data.sun.to_sun || [0, 1, 0]).normalize();
  VEG.data = data;
  VEG.stems = new Map(Object.entries(data.materials || {}));
  VEG.attr = data.vertex && data.vertex.attribute || null;
  VEG.on = true;
  setVegK();
  console.log(`[webship] vegetation volume: ${data.stats ? data.stats.probes : '?'} probes in ${data.volume.cascades.length} cascade(s), ` +
    `${(buf.byteLength / 1048576).toFixed(2)} MB, ${VEG.stems.size} plant materials` + (VEG.attr ? `, vertex occlusion ${VEG.attr} x${VEG.aoK}` : ''));
  return data;
}

export function setVegK() { U.uVegK.value.set(VEG.aoK, VEG.transK, VEG.aoNorm, 0); }

export function isVegMaterial(mat) {
  return !!(VEG.on && mat && stemRow(mat.name));
}
export function vegTranslucency(mat) {
  const r = stemRow(mat && mat.name);
  return r && r.translucency > 0 ? r.translucency : 0;
}

// the vertex attribute (sky occlusion of the plant's own geometry, front / back face) when the geometry has it
export function vegHasAttr(geometry) {
  return !!(geometry && geometry.getAttribute('wsVegAo'));
}

// before the materials are made: the plant meshes' vertex occlusion under the shader's name (GLTFLoader lower-cases a
// custom attribute: _WS_VEGAO -> _ws_vegao). -> { meshes, withAo }
export function prepareVegetation(root) {
  let meshes = 0, withAo = 0;
  if (!VEG.on) return { meshes, withAo };
  root.traverse(o => {
    if (!o.isMesh || ![].concat(o.material).some(isVegMaterial)) return;
    meshes++;
    const g = o.geometry, name = VEG.attr && [VEG.attr, VEG.attr.toLowerCase()].find(n => g.getAttribute(n));
    if (name && !g.getAttribute('wsVegAo')) { g.setAttribute('wsVegAo', g.getAttribute(name)); g.deleteAttribute(name); }
    if (g.getAttribute('wsVegAo')) withAo++;
  });
  return { meshes, withAo };
}

export const VEG_VERT_DECL = '\nattribute vec2 wsVegAo;\nvarying vec2 vWsVegAo;';
export const VEG_VERT_MAIN = '\nvWsVegAo = wsVegAo;';
export const VEG_FRAG_DECL = /* glsl */`
uniform highp sampler3D uVegTex;
uniform vec3 uVegSize;
uniform vec3 uVegO0;
uniform vec3 uVegC0;
uniform vec3 uVegN0;
uniform vec3 uVegO1;
uniform vec3 uVegC1;
uniform vec3 uVegN1;
uniform vec2 uVegS;
uniform float uVegScale;
uniform vec3 uVegSun;
uniform vec3 uVegSunDir;
uniform vec4 uVegK;
uniform float uVegT;
uniform vec2 uVegAoM;
#ifdef WS_VEG_AO
varying vec2 vWsVegAo;
#endif
vec3 wsVegUVW( vec3 g, vec3 n, float s, float slab ) {
	g = clamp( g, vec3( 0.0 ), max( n - 1.0, vec3( 0.0 ) ) );
	return vec3( ( g.x + 0.5 ) / uVegSize.x, ( g.z + 0.5 ) / uVegSize.y, ( s + slab * n.y + g.y + 0.5 ) / uVegSize.z );
}
// the fine cascade inside the play zone, the coarse one elsewhere, a 2-cell fade between (textureLod: no implicit
// derivatives in the branches)
void wsVegFetch( vec3 p, out vec4 a, out vec4 b ) {
	vec3 g0 = ( p - uVegO0 ) / uVegC0;
	vec3 e = min( g0, uVegN0 - 1.0 - g0 );
	float w = clamp( min( min( e.x, e.z ), uVegN0.y - 1.0 - g0.y ) * 0.5, 0.0, 1.0 );
	if ( w < 1.0 ) {
		vec3 g1 = ( p - uVegO1 ) / uVegC1;
		a = textureLod( uVegTex, wsVegUVW( g1, uVegN1, uVegS.y, 0.0 ), 0.0 );
		b = textureLod( uVegTex, wsVegUVW( g1, uVegN1, uVegS.y, 1.0 ), 0.0 );
	} else { a = vec4( 0.0 ); b = vec4( 0.0 ); }
	if ( w > 0.0 ) {
		a = mix( a, textureLod( uVegTex, wsVegUVW( g0, uVegN0, uVegS.x, 0.0 ), 0.0 ), w );
		b = mix( b, textureLod( uVegTex, wsVegUVW( g0, uVegN0, uVegS.x, 1.0 ), 0.0 ), w );
	}
}
`;
// replaces three's lights_fragment_maps (the lightmap and the environment's diffuse): the volume is the plant's whole
// diffuse light, sun included (the material skips three's directional lights: WS_NO_DIRECT)
export const VEG_GLSL = /* glsl */`
	{
		vec3 wsN = inverseTransformDirection( geometryNormal, viewMatrix );
		vec4 vA, vB;
		wsVegFetch( vWsPos, vA, vB );
		vec3 vC = vA.rgb * vA.rgb * uVegScale;
		vec3 vD = vB.xyz * 2.0 - 1.0;
		float vDn = dot( vD, wsN );
		float vNs = dot( wsN, uVegSunDir );
		vec2 vAo = vec2( 1.0 );
		#ifdef WS_VEG_AO
			// gl_FrontFacing: the face the camera sees is the attribute's front (x) or back (y) side
			vec2 vAoM = mix( vec2( 1.0 ), max( uVegAoM, vec2( 0.05 ) ), uVegK.z );
			vAo = gl_FrontFacing ? vWsVegAo / vAoM : vWsVegAo.yx / vAoM.yx;
			vAo = mix( vec2( 1.0 ), min( vAo, vec2( 2.0 ) ), uVegK.x );
		#endif
		vec3 vFront = vC * max( 1.0 + vDn, 0.0 ) * vAo.x + uVegSun * vA.a * max( vNs, 0.0 ) * vAo.x;
		vec3 vBack = vC * max( 1.0 - vDn, 0.0 ) * vAo.y + uVegSun * vA.a * max( - vNs, 0.0 ) * vAo.y;
		irradiance += PI * ( vFront + uVegT * uVegK.y * vBack );
	}
`;

// the uniforms one material binds (the shared ones + its translucency)
export function vegUniforms(mat) {
  const r = stemRow(mat && mat.name) || {};
  return { ...U, uVegT: { value: vegTranslucency(mat) }, uVegAoM: { value: new THREE.Vector2(...(r.ao_mean || [1, 1])) } };
}
