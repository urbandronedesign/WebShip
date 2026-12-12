// Canopy normals (Docs/VEGETATION.md plan item 4), WebGL path. A tree or a bush is hundreds of flat leaf cards at random
// angles: lit by their own card normals, the sun side and the shade side of the plant get the same mix of facing and
// averted cards, so the plant reads as a flat speckled cut-out instead of a volume. The usual foliage fix (SpeedTree,
// UE's "spherical normals" on foliage) is to bend every card's normal toward the direction from the plant's canopy centre
// to the vertex, so the plant shades like the ellipsoid it roughly is.
//
// - The canopy: per plant, the bounds of its LEAF primitives (cut-out or two-sided foliage materials; bark is left out, a
//   trunk's own normals are right), in the mesh's local frame. A multi-primitive glTF mesh (a Group of Meshes with
//   identity local matrices) takes the union of its leaf primitives' bounds, so a tree with two leaf materials gets one
//   canopy. Local frame = per instance for an InstancedMesh: the instance matrix moves the ellipsoid with the plant.
// - The ellipsoid normal at a vertex p: (p - c) / h^2 (the gradient of the ellipsoid's equation through p), c the bounds'
//   centre, h its half extents (each at least CANOPY.minAxis x the largest, so a flat bush does not point straight up
//   everywhere). Computed once per geometry at load into a normalized Int8 vec3 attribute (wsCanopyN, 3 bytes a vertex),
//   then turned to view space per vertex like three's own normal (instance matrix, normalMatrix) and, for grass, mixed
//   toward world up (CANOPY.up). Nothing per pixel beyond the blend below.
// - The blend, in the fragment shader, after three's normal map: the bent base = normalize(mix(card, canopy, w)) with card
//   the face-flipped vertex normal (three's nonPerturbedNormal); the normal map's detail is then carried over by the
//   rotation that takes the card to the bent base (Rodrigues, the shortest arc), so the leaf texture keeps its relief at
//   full strength and in every direction (adding the map's offset instead flattened the relief along the bend).
// - Only where the canopy faces the viewer (CANOPY.view, canopyViewFade): measured first without it, looking up into a tree
//   or toward the sun through one turned its far side's leaves (whose backs the viewer sees) into sun-facing fronts, and
//   the palm view's non-palm foliage went from v 0.52 / s 0.31 to v 0.68 / s 0.22: pale, washed. The far shell keeps the
//   card normals, so the back-lit glow of item 3 stays.
// - What sees it: the SH ambient (probes + plant_ambient.js bands 1-2: the point of it), the fill, and the sun's diffuse in
//   three's directional loop (RE_Direct, so its small direct specular too: three computes both from one normal).
//   What keeps the card normal (wsCardN): the light THROUGH the leaf (foliage.js, item 3: transmission is a property of one
//   thin leaf and its angle to the sun; with the canopy normal every leaf of the shade side would glow and undo the volume;
//   the shadow map already says which of them the sun reaches) and the probe reflection (its direction, its specular
//   occlusion's N.V and three's energy terms): a glint is per leaf, and an ellipsoid normal at the silhouette turns grazing,
//   so its Fresnel would put a bright sky rim around every tree (the veil item 2 removed).
// Per class (foliage.js leafClass): trees, bushes, palms ('leaf') CANOPY.weight.leaf, grass CANOPY.weight.grass, impostor
// cards none (a card stands for a whole plant already), and wood none: on Serre every foliage material is MASK + two-sided,
// bark included (Twinmotion's M_TMStdFoliage), so the material flags cannot tell a trunk from a leaf; the name does
// (canopyClass: Bark / Trunk / Branch / Stem / Root). A trunk keeps its own normals and stays out of the canopy's bounds. ?canopy=0 off (the exact item 2 shader), ?canopy=<k> sets the weight
// of every class, ?canopy=<leaf>,<grass> each.
// Not covered: the WebGPU path (?post=, lightmap_node.js); merged meshes (merge_static.mjs: many plants, one bounds).
import { leafClass } from './foliage.js';

// weight: the share of the canopy normal per class; up: for that class, the canopy direction mixed this much toward world
// up (a grass clump's ellipsoid is wide and low); minAxis: the smallest half extent, as a fraction of the largest
// view: the weight fades out where the canopy normal turns away from the viewer, smoothstep(view[0], view[1], canopy . V)
export const CANOPY = { weight: { leaf: 0.6, grass: 0.0, impostor: 0 }, up: { leaf: 0, grass: 0.5, impostor: 0 }, minAxis: 0.25, view: [-0.1, 0.4] };
export const CANOPY_OPTS = { on: true, weight: null };    // weight: null = CANOPY.weight, else { leaf, grass } from the URL
// ?canopy: '0' off, '<k>' every class (impostor cards excluded), '<leaf>,<grass>' each, unset / unreadable = the defaults
export function canopyOptions(param) {
  if (param === '0') return { on: false, weight: null };
  const n = String(param ?? '').split(',').map(s => (s.trim() === '' ? NaN : Number(s)));
  const ok = x => Number.isFinite(x) && x >= 0 && x <= 1;
  if (n.length === 1 && ok(n[0])) return { on: n[0] > 0, weight: { leaf: n[0], grass: n[0] } };
  if (n.length === 2 && ok(n[0]) && ok(n[1])) return { on: n[0] > 0 || n[1] > 0, weight: { leaf: n[0], grass: n[1] } };
  return { on: true, weight: null };
}
// the weight and the up mix of a material (by name, as foliage.js leafClass); 0 = no canopy normal
export function canopyWeight(name, opts = CANOPY_OPTS) {
  if (!opts.on) return 0;
  const k = canopyClass(name);
  if (k === 'impostor' || k === 'wood') return 0;
  const w = opts.weight ? opts.weight[k] : CANOPY.weight[k];
  return Number.isFinite(w) ? Math.min(1, Math.max(0, w)) : 0;
}
export const canopyUp = name => CANOPY.up[leafClass(name)] || 0;
export const WOOD_RE = /Bark|Trunk|Branch|Stem|Root/i;   // not "Wood": MI_BoxwoodLeaves
export const canopyClass = name => (WOOD_RE.test(String(name || '')) ? 'wood' : leafClass(name));

// a leaf card's material (the canopy is made of these; bark and other opaque one-sided parts are not)
export const isLeafCard = (m, THREE) => !!m && !m.lightMap && (m.alphaTest > 0 || m.side === THREE.DoubleSide) && canopyClass(m.name) !== 'wood';

// the ellipsoid normal at p (local), around the bounds { min, max } (arrays or {x, y, z}); unit length, or [0, 0, 0] at
// the centre itself
export function ellipsoidNormal(p, min, max, minAxis = CANOPY.minAxis) {
  const a = v => (Array.isArray(v) ? v : [v.x, v.y, v.z]);
  const P = a(p), lo = a(min), hi = a(max);
  const h = [0, 1, 2].map(i => (hi[i] - lo[i]) / 2);
  const hm = Math.max(...h, 1e-6);
  const n = [0, 1, 2].map(i => { const hh = Math.max(h[i], minAxis * hm); return (P[i] - (lo[i] + hi[i]) / 2) / (hh * hh); });
  const l = Math.hypot(...n);
  return l > 1e-12 ? n.map(x => x / l) : [0, 0, 0];
}

// the per-vertex canopy normal of one geometry around `box` (a THREE.Box3 in the geometry's frame; default its own bounds).
// Once per geometry (a shared geometry is shared by plants with the same canopy). Returns true when it was added.
export const CANOPY_ATTR = 'wsCanopyN';
export function addCanopyNormals(geometry, THREE, box = null) {
  if (!geometry || geometry.getAttribute(CANOPY_ATTR)) return false;
  const pos = geometry.getAttribute('position');
  if (!pos) return false;
  if (!box) { if (!geometry.boundingBox) geometry.computeBoundingBox(); box = geometry.boundingBox; }
  const d = new Int8Array(pos.count * 3);
  // ellipsoidNormal inlined (no arrays per vertex: 750 k leaf vertices on Serre)
  const c = [0, 1, 2].map(k => (box.min.getComponent(k) + box.max.getComponent(k)) / 2);
  const h = [0, 1, 2].map(k => (box.max.getComponent(k) - box.min.getComponent(k)) / 2);
  const hm = Math.max(...h, 1e-6);
  const [ix, iy, iz] = h.map(x => 1 / Math.max(x, CANOPY.minAxis * hm) ** 2);
  for (let i = 0; i < pos.count; i++) {
    const x = (pos.getX(i) - c[0]) * ix, y = (pos.getY(i) - c[1]) * iy, z = (pos.getZ(i) - c[2]) * iz;
    const l = Math.hypot(x, y, z);
    if (!(l > 1e-12)) continue;
    d[3 * i] = Math.round(127 * x / l); d[3 * i + 1] = Math.round(127 * y / l); d[3 * i + 2] = Math.round(127 * z / l);
  }
  geometry.setAttribute(CANOPY_ATTR, new THREE.BufferAttribute(d, 3, true));
  return true;
}

// main.js: every plant's leaf primitives, grouped per glTF mesh (a Group of primitive Meshes at identity, or one Mesh),
// each group's canopy = the union of its leaf primitives' local bounds. skip(mesh): merged meshes and the like.
// Returns the number of geometries that got the attribute.
export function addCanopyToScene(root, THREE, { isPlant, skip = () => false } = {}) {
  const groups = new Map();
  root.traverse(o => {
    if (!o.isMesh || skip(o)) return;
    if (![].concat(o.material).some(m => m && isPlant(m) && isLeafCard(m, THREE))) return;
    const p = o.parent;
    const sib = p && p.isGroup && o.matrix.equals(IDENT(THREE)) ? p : o;
    if (!groups.has(sib)) groups.set(sib, []);
    groups.get(sib).push(o);
  });
  let n = 0;
  for (const meshes of groups.values()) {
    const box = new THREE.Box3();
    for (const m of meshes) { if (!m.geometry.boundingBox) m.geometry.computeBoundingBox(); box.union(m.geometry.boundingBox); }
    for (const m of meshes) n += addCanopyNormals(m.geometry, THREE, box) ? 1 : 0;
  }
  return n;
}
let ident = null;
const IDENT = THREE => (ident = ident || new THREE.Matrix4());

// the same as the GLSL below (tests): card = the face-flipped vertex normal, mapped = after the normal map, canopy = the
// view-space canopy direction (already mixed toward up), w = the weight. Unit vectors in, a unit vector out.
export function canopyBlend(card, mapped, canopy, w, view = null) {
  const norm = v => { const l = Math.hypot(...v); return l > 1e-6 ? v.map(x => x / l) : null; };
  const c = norm(canopy);
  if (c && view) w *= canopyViewFade(c[0] * view[0] + c[1] * view[1] + c[2] * view[2]);
  if (!c || !(w > 0)) return norm(mapped);
  const bent = norm(card.map((x, i) => x + (c[i] - x) * w)) || card;
  return rotateArc(card, bent, mapped);
}
// the weight's fade with the canopy normal's angle to the viewer (cv = canopy . V): 1 where the plant's outer shell faces
// the viewer, 0 where its far side does (seen from under or inside a canopy, or through it toward the sun: those leaves
// show their back faces, lit by what goes through them, which the card normal + foliage.js item 3 already do right)
export function canopyViewFade(cv, [a, b] = CANOPY.view) {
  const t = Math.min(1, Math.max(0, (cv - a) / (b - a)));
  return t * t * (3 - 2 * t);
}
// v rotated by the shortest arc that takes the unit vector a to the unit vector b (Rodrigues with k = a x b unnormalised:
// v cos + k x v + k (k . v) / (1 + cos)); a and b opposite: b
export function rotateArc(a, b, v) {
  const c = a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
  if (c < -0.9999) return b.slice();
  const k = [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
  const kv = k[0] * v[0] + k[1] * v[1] + k[2] * v[2];
  const x = [k[1] * v[2] - k[2] * v[1], k[2] * v[0] - k[0] * v[2], k[0] * v[1] - k[1] * v[0]];
  const r = v.map((q, i) => q * c + x[i] + k[i] * kv / (1 + c));
  const l = Math.hypot(...r);
  return r.map(q => q / l);
}

export const CANOPY_VERT_DECL = /* glsl */`
attribute vec3 wsCanopyN;
uniform vec2 uWsCanopy;
varying vec3 vWsCanopyN;`;
// after worldpos_vertex: the local canopy normal turned like three's own normal (defaultnormal_vertex), then toward world
// up by uWsCanopy.y. A geometry without the attribute reads (0, 0, 0): vWsCanopyN stays 0 and the fragment skips the blend
export const CANOPY_VERT_MAIN = /* glsl */`
{
	vec3 wsC = wsCanopyN;
	if ( dot( wsC, wsC ) > 0.25 ) {
	#ifdef USE_INSTANCING
		mat3 wsIM = mat3( instanceMatrix );
		wsC /= vec3( dot( wsIM[ 0 ], wsIM[ 0 ] ), dot( wsIM[ 1 ], wsIM[ 1 ] ), dot( wsIM[ 2 ], wsIM[ 2 ] ) );
		wsC = wsIM * wsC;
	#endif
		wsC = normalize( normalMatrix * wsC );
		vec3 wsUp = normalize( ( viewMatrix * vec4( 0.0, 1.0, 0.0, 0.0 ) ).xyz );
		vWsCanopyN = normalize( mix( wsC, wsUp, uWsCanopy.y ) + vec3( 0.0, 1e-4, 0.0 ) );
	} else vWsCanopyN = vec3( 0.0 );
}`;
export const CANOPY_FRAG_DECL = '\nuniform vec2 uWsCanopy;\nvarying vec3 vWsCanopyN;';
// right after three's `vec3 geometryNormal = normal;` (lights_fragment_begin): wsCardN keeps the card (with its normal
// map) for the light through the leaf and the reflection; geometryNormal becomes the mapped normal turned by the arc
// card -> bent (the map's detail on the bent base)
export const CANOPY_BEGIN_GLSL = /* glsl */`
vec3 wsCardN = geometryNormal;
{
	vec3 wsCN = normalize( vWsCanopyN + vec3( 0.0, 0.0, 1e-6 ) );
	float wsCW = dot( vWsCanopyN, vWsCanopyN ) > 0.25 ? uWsCanopy.x * smoothstep( WS_CANOPY_V0, WS_CANOPY_V1, dot( wsCN, normalize( vViewPosition ) ) ) : 0.0;
	vec3 wsBent = mix( nonPerturbedNormal, wsCN, wsCW );
	wsBent = dot( wsBent, wsBent ) > 1e-6 ? normalize( wsBent ) : nonPerturbedNormal;
	float wsC = dot( nonPerturbedNormal, wsBent );
	vec3 wsK = cross( nonPerturbedNormal, wsBent );
	geometryNormal = wsC > - 0.9999 ? normalize( normal * wsC + cross( wsK, normal ) + wsK * ( dot( wsK, normal ) / ( 1.0 + wsC ) ) ) : wsBent;
}
`;
// the reflection's normal back to the card in a lights chunk (lightmap.js: fill / irr / irrPlant + SPEC_OCC_GLSL) and in
// three's lights_fragment_end; throws when three's text moved, so a silent no-op cannot ship
export function canopyReflection(chunk, what) {
  const pairs = [
    ['getIBLRadiance( geometryViewDir, geometryNormal,', 'getIBLRadiance( geometryViewDir, wsCardN,'],
    ['saturate( dot( geometryNormal, geometryViewDir ) )', 'saturate( dot( wsCardN, geometryViewDir ) )'],
    ['RE_IndirectSpecular( radiance, iblIrradiance, clearcoatRadiance, geometryPosition, geometryNormal,',
     'RE_IndirectSpecular( radiance, iblIrradiance, clearcoatRadiance, geometryPosition, wsCardN,'],
  ];
  let out = chunk, hit = 0;
  for (const [a, b] of pairs) if (out.includes(a)) { out = out.split(a).join(b); hit++; }
  if (!hit) throw new Error(`canopy.js: no reflection normal found in ${what} (three changed?)`);
  return out;
}
