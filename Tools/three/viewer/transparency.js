// Glass and alpha-blended materials (WebGL path; desktop and Quest alike: all of it is cheap). Docs/THREE_VIEWER.md,
// section 8 "Transparency". ?glass=old puts the viewer's glass as it was before (the constant dimming, the narrower
// glass rule, three's own transparent sort).
//
//  - Which materials get the clear-glass look (lightmap.js makeClearGlass): see-through (blend, opacity < 0.6), no
//    colour texture, and smooth (roughness < 0.3) OR named as glass (glass / glas / verre / vitre / window) up to
//    roughness 0.6. Serre_GRP01's wine glasses (MI_GlassSide: opacity 0, roughness 0.5) were drawn with three's plain
//    blending at alpha 0, i.e. not at all: the glass's sides were missing.
//  - The pane's Fresnel (GLASS_FRESNEL_GLSL): the clear look blends premultiplied (src ONE, dst 1 - alpha), so alpha is
//    how much of the view behind is lost. It was a constant 0.08 at every angle while the reflection on top rose to
//    the full probe at grazing: along a glass wall the pane added a mirror's light and still let 92 % through (more
//    than 100 % in all). Now alpha = max(opacity, the reflectance of a thin pane, two faces: 2F / (1 + F), F Schlick at
//    ior 1.5 with the roughness): 0.077 head-on (= the old 0.08), 1 at grazing, where real glass is a mirror.
//  - The transparent sort (transparentSortFor): three sorts blended draws by the NDC z of each object's bounding-sphere
//    centre. A pane whose centre is behind the camera (a big wall pane beside the visitor) projects with w < 0 and
//    lands in the wrong place of the order; with the Fresnel alpha above the order matters at grazing. Sorted instead by
//    the world distance from the camera to that centre, far to near (renderOrder and groups first, as three does).
//  - Both sides (lightmap.js makeClearGlass): a pane of glass is seen from both sides. Serre_GRP01's greenhouse film is
//    one single-sided quad per pane (118 meshes) and the west and north walls' quads face OUT, so from inside those walls
//    had no glass at all (no reflection, no dimming) while the east and south walls had. Double-sided now; three draws a
//    double-sided blended material back faces first, then front faces (two draws). A mesh whose normals are all parallel
//    (a flat pane, or parallel panes) cannot have both kinds in view, so its material is drawn in one pass
//    (markFlatGlass: forceSinglePass per mesh, the same pixels, one draw instead of two).
//  - Kept from three: depthWrite off on blended glTF materials (GLTFLoader), and double-sided blended materials drawn
//    back faces first then front faces (WebGLRenderer.renderObject, unless forceSinglePass).
//  - THE EXPORT'S GLASS MARKER (Docs/UE_TO_WEBXR.md section 9, "The export contract"): the plugin writes
//    extras.webship_glass v1 on every material of its M_WS_Glass master (GLTFLoader puts extras in userData). When it
//    is there it is the ONLY source for that material (glassMarker / markerGlass below): its double_sided, opacity and
//    fresnel, the glTF roughnessFactor, F0 from its specular; no name or flatness test, no opacity / roughness threshold,
//    no 0.08 cap, no Fresnel alpha beyond the marker's own (GLASS_MARKER_GLSL: UE's lerp(opacity, 1, Fresnel x fresnel)),
//    and a pane exported doubleSided is drawn once (forceSinglePass), never duplicated. Without it (an older export, a
//    glTF from elsewhere) everything above applies unchanged. ?glassmarker=0 (and ?glass=old) ignore the marker.
export const GLASS_OPTS = { old: false, marker: true, cycles: true, linear: false, blend: false, minM2: 2 };
export const GLASS_NAME = /glass|glas\b|verre|vitre|window/i;

const unit = v => (typeof v === 'number' && Number.isFinite(v) ? Math.min(1, Math.max(0, v)) : null);
// pure: the export's glass marker of a (glTF) material, cleaned, or null (none, not an object, no version). Version 1
// keys; a later version only adds keys, so they are read the same. A bad value falls back to the material's own (opacity,
// side) or the contract's default (fresnel 1, ior 1.5, specular 0.5, tint white).
export function glassMarker(m) {
  const k = m && m.userData && m.userData.webship_glass;
  if (!k || typeof k !== 'object' || !(Number(k.v) >= 1)) return null;
  const ior = typeof k.ior === 'number' && k.ior >= 1 && k.ior < 5 ? k.ior : 1.5;
  const tint = Array.isArray(k.tint) && k.tint.length >= 3 && k.tint.slice(0, 3).every(c => unit(c) !== null)
    ? k.tint.slice(0, 3).map(unit) : [1, 1, 1];
  return {
    v: Number(k.v), ior, tint,
    doubleSided: typeof k.double_sided === 'boolean' ? k.double_sided : m.side === 2,   // THREE.DoubleSide = 2
    opacity: unit(k.opacity) ?? unit(m.opacity) ?? 0.05,
    fresnel: unit(k.fresnel) ?? 1,
    specular: unit(k.specular) ?? 0.5,
    response: glassResponse(k.cycles),
  };
}

// ---- Cycles glass (Docs/PLAN_BLENDER_BAKE.md "W + G") ----
// A Blender scene's glass carries, in its marker, how Cycles splits the light (extras.webship_glass.cycles: the
// export's Tools/blender/webship_export/glass_response.py, injected by cycles_lightmaps.mjs). UE's realtime model
// (GLASS_MARKER_GLSL) dims what is behind by a constant opacity + Fresnel^5 and weighs the pane's reflection (F0 0.04)
// by that alpha, so a pane REMOVES light and gives little back: on the Pavilion garden the glazing read -1.1 to -4.4
// stops and the pool (Cycles: a Glass BSDF at IOR 1.1) a uniform sheet. Drawn instead as Cycles does:
//   T(ndv) what is let through, R(ndv) what is mirrored; the material is a white mirror (metalness 1: its outgoing
//   light is the reflection of the probe / SSR at full strength), weighed by R, and the blend keeps T of the view
//   behind (premultiplied: src ONE, dst 1 - alpha with alpha = 1 - T).
//   "fresnel" (a Glass / Refraction BSDF, Principled transmission): R the exact dielectric Fresnel at its IOR (one
//   interface: the pool's surface over its bed), T = (1 - R) x the tint's luminance; not over GLASS_CYCLES_ROUGH
//   (frosted glass: the UE look).
//   "mix" (a Mix Shader of Transparent / Glossy closures by a Layer Weight / Fresnel / constant factor f):
//   T = t0 (1 - f) + t1 f, R = r0 (1 - f) + r1 f.
// A coloured tint is reduced to its luminance (WebGL blending cannot tint the view behind per channel and also add
// the reflection). ?glasscycles=0 draws the marker's UE look instead (a before / after).
const FACTORS = { constant: 0, facing: 1, fresnel: 2, ior: 3 };
export const GLASS_CYCLES_ROUGH = 0.3;
// the linear composite costs a second opaque render of the scene whenever such a material is in view (three's
// transmission pass: the Pavilion's pool view 203 -> 412 draw calls, +3 ms on the RTX): only glass with at least this
// much surface takes it. The Classroom's wall clock (0.1 % of its frame, SSIM 0.0001 either way) tripled its frame
export const GLASS_LINEAR_MIN_M2 = 2;
const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);
// pure: world surface of a triangle list (positions: flat xyz array, index: array or null), with a 4x4 column-major
// world matrix (elements) applied; x instances
export function surfaceM2(positions, index, elements, instances = 1) {
  const e = elements, n = index ? index.length : positions.length / 3, p = [0, 0, 0, 0, 0, 0, 0, 0, 0];
  let a = 0;
  for (let t = 0; t + 2 < n; t += 3) {
    for (let k = 0; k < 3; k++) {
      const i = 3 * (index ? index[t + k] : t + k), x = positions[i], y = positions[i + 1], z = positions[i + 2];
      p[3 * k] = e[0] * x + e[4] * y + e[8] * z + e[12]; p[3 * k + 1] = e[1] * x + e[5] * y + e[9] * z + e[13]; p[3 * k + 2] = e[2] * x + e[6] * y + e[10] * z + e[14];
    }
    const ux = p[3] - p[0], uy = p[4] - p[1], uz = p[5] - p[2], vx = p[6] - p[0], vy = p[7] - p[1], vz = p[8] - p[2];
    a += 0.5 * Math.hypot(uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx);
  }
  return a * instances;
}
// at the load (lightmap.js applyEpicLightmaps): the world surface of every Cycles-glass source material, summed over its
// meshes, as src.userData.wsGlassM2 (lightmap.js makeClearGlass reads it against GLASS_LINEAR_MIN_M2)
export function markGlassAreas(entries) {
  const sum = new Map();
  for (const e of entries) {
    const k = e && e.src && glassMarker(e.src);
    if (!k || !k.response || !e.mesh || !e.mesh.geometry) continue;
    const g = e.mesh.geometry, pos = g.getAttribute('position');
    if (!pos) continue;
    e.mesh.updateWorldMatrix(true, false);
    const flat = pos.array.length === pos.count * 3 && !pos.isInterleavedBufferAttribute ? pos.array
      : Array.from({ length: pos.count * 3 }, (_, i) => pos.getComponent(Math.floor(i / 3), i % 3));
    const a = surfaceM2(flat, g.index ? g.index.array : null, e.mesh.matrixWorld.elements, e.mesh.isInstancedMesh ? e.mesh.count : 1);
    sum.set(e.src, (sum.get(e.src) || 0) + a);
  }
  for (const [src, a] of sum) src.userData.wsGlassM2 = a;
  return sum.size;
}

// pure: the marker's `cycles` entry, cleaned, or null (absent or unreadable: the UE look stays)
export function glassResponse(r) {
  if (!r || typeof r !== 'object') return null;
  const tint = Array.isArray(r.tint) && r.tint.length >= 3 && r.tint.slice(0, 3).every(c => unit(c) !== null) ? r.tint.slice(0, 3).map(unit) : [1, 1, 1];
  if (r.model === 'fresnel') {
    const ior = num(r.ior);
    // a rough or bump-frosted glass scatters what it lets through, which a blend cannot blur: the UE look stays for it
    // (the Classroom's frostedGlass, frosted by an image bump: drawn clear it read 0.007 SSIM worse on the left wall)
    if ((num(r.roughness) ?? 0) > GLASS_CYCLES_ROUGH || r.scatter === true) return null;
    return ior && ior >= 1 && ior < 5 ? { model: 'fresnel', ior, tint } : null;
  }
  if (r.model !== 'mix' || !r.factor || !(r.factor.kind in FACTORS)) return null;
  const pair = a => (Array.isArray(a) && a.length === 2 && a.every(v => num(v) !== null && v >= 0 && v <= 4) ? a.map(Number) : null);
  const t = pair(r.t), rr = pair(r.r);
  const f = r.factor, p = f.kind === 'constant' ? num(f.value) : f.kind === 'ior' ? num(f.ior) : num(f.blend);
  if (!t || !rr || p === null) return null;
  return { model: 'mix', factor: { kind: f.kind, p }, t, r: rr, tint };
}
const LUMA = [0.2126, 0.7152, 0.0722];
const lum = c => c[0] * LUMA[0] + c[1] * LUMA[1] + c[2] * LUMA[2];
// pure: Cycles' fresnel_dielectric_cos (unpolarised, entering from air)
export function fresnelDielectric(cosi, eta) {
  const c = Math.abs(cosi);
  let g = eta * eta - 1 + c * c;
  if (g <= 0) return 1;
  g = Math.sqrt(g);
  const A = (g - c) / (g + c), B = (c * (g + c) - 1) / (c * (g - c) + 1);
  return 0.5 * A * A * (1 + B * B);
}
// pure: Blender's factor at N.V (Layer Weight Facing / Fresnel, a Fresnel node, a constant)
export function factorValue(f, ndv) {
  const x = Math.abs(ndv);
  if (f.kind === 'constant') return f.p;
  if (f.kind === 'facing') {
    let b = f.p, y = x;
    if (b !== 0.5) { b = Math.min(Math.max(b, 0), 1 - 1e-5); b = b < 0.5 ? 2 * b : 0.5 / (1 - b); y = x ** b; }
    return 1 - y;
  }
  if (f.kind === 'fresnel') return fresnelDielectric(x, 1 / Math.max(1 - f.p, 1e-5));
  return fresnelDielectric(x, Math.max(f.p, 1.00001));
}
// pure twin of GLASS_CYCLES_GLSL: [T, R] at N.V
export function responseTR(r, ndv) {
  if (r.model === 'fresnel') { const R = fresnelDielectric(ndv, r.ior); return [(1 - R) * lum(r.tint), R]; }
  const f = factorValue(r.factor, ndv);
  return [r.t[0] * (1 - f) + r.t[1] * f, r.r[0] * (1 - f) + r.r[1] * f];
}
// the two uniforms of one response (one program for every Cycles pane): c0 = (model 0 fresnel / 1 mix, factor kind,
// factor parameter or the IOR, tint luminance), c1 = (t0, t1, r0, r1)
export function responseUniforms(r) {
  if (r.model === 'fresnel') return { c0: [0, 0, r.ior, lum(r.tint)], c1: [0, 0, 0, 0] };
  return { c0: [1, FACTORS[r.factor.kind], r.factor.p, lum(r.tint)], c1: [r.t[0], r.t[1], r.r[0], r.r[1]] };
}
export const GLASS_CYCLES_DECL = /* glsl */`
uniform vec4 uWsGlassC0;
uniform vec4 uWsGlassC1;
float wsFresnelDielectric( float cosi, float eta ) {
	float c = abs( cosi );
	float g = eta * eta - 1.0 + c * c;
	if ( g <= 0.0 ) return 1.0;
	g = sqrt( g );
	float A = ( g - c ) / ( g + c );
	float B = ( c * ( g + c ) - 1.0 ) / ( c * ( g - c ) + 1.0 );
	return 0.5 * A * A * ( 1.0 + B * B );
}
`;
// after three's <opaque_fragment>: gl_FragColor.rgb is the white mirror's outgoing light
export const GLASS_CYCLES_GLSL = /* glsl */`
	{
		float wsNdv = saturate( abs( dot( geometryNormal, geometryViewDir ) ) );
		float wsT, wsR;
		if ( uWsGlassC0.x < 0.5 ) {
			wsR = wsFresnelDielectric( wsNdv, uWsGlassC0.z );
			wsT = ( 1.0 - wsR ) * uWsGlassC0.w;
		} else {
			float k = uWsGlassC0.y, p = uWsGlassC0.z, f;
			if ( k < 0.5 ) f = p;
			else if ( k < 1.5 ) {
				float b = clamp( p, 0.0, 1.0 - 1e-5 );
				b = b < 0.5 ? 2.0 * b : 0.5 / ( 1.0 - b );
				f = 1.0 - ( abs( p - 0.5 ) < 1e-6 ? wsNdv : pow( wsNdv, b ) );
			}
			else if ( k < 2.5 ) f = wsFresnelDielectric( wsNdv, 1.0 / max( 1.0 - p, 1e-5 ) );
			else f = wsFresnelDielectric( wsNdv, max( p, 1.00001 ) );
			wsT = mix( uWsGlassC1.x, uWsGlassC1.y, f );
			wsR = mix( uWsGlassC1.z, uWsGlassC1.w, f );
		}
	#ifdef WS_GLASS_LINEAR
		// the opaque scene behind, scene-linear (three's transmission pass), weighed by T before the tone curve
		vec4 wsClip = projectionMatrix * viewMatrix * vec4( vWsPos, 1.0 );
		vec3 wsBehind = texture2D( transmissionSamplerMap, wsClip.xy / wsClip.w * 0.5 + 0.5 ).rgb;
		gl_FragColor = vec4( gl_FragColor.rgb * wsR + wsBehind * wsT, 1.0 );
	#else
		gl_FragColor.rgb *= wsR;
		gl_FragColor.a = saturate( 1.0 - wsT );
	#endif
	}
`;
// which rule set draws a material as glass: 'marker' (the export says so), 'heuristic' (isClearGlassMaterial) or null.
// One or the other, never both (the precedence rule).
export function glassRule(m, { old = GLASS_OPTS.old, marker = GLASS_OPTS.marker } = {}) {
  if (!m) return null;
  if (!old && marker && glassMarker(m)) return 'marker';
  return isClearGlassMaterial(m, { old }) ? 'heuristic' : null;
}
// pure: what the marker path sets on the material. UE's F0 is 0.08 x Specular (default-lit; Twinmotion glass carries 1.0
// = F0 0.08), three's physical F0 is ((ior - 1) / (ior + 1))^2 x specularColor: the colour scale that gives UE's F0 at the
// marker's ior (2.0 for specular 1 at ior 1.5)
export function markerGlass(k) {
  const f0 = ((k.ior - 1) / (k.ior + 1)) ** 2;
  return { side: k.doubleSided ? 'double' : 'front', singlePass: k.doubleSided, opacity: k.opacity, fresnel: k.fresnel,
    ior: k.ior, f0: 0.08 * k.specular, specularScale: f0 > 0 ? (0.08 * k.specular) / f0 : 1 };
}
// pure twin of GLASS_MARKER_GLSL: UE's realtime opacity of M_WS_Glass, lerp(opacity, 1, Fresnel(exponent 5, base 0) x
// fresnel), both faces (abs N.V)
export function markerAlpha(opacity, ndv, fresnel = 1) {
  const x = 1 - Math.min(1, Math.max(0, Math.abs(ndv)));
  return opacity + (1 - opacity) * fresnel * x ** 5;
}
// ... and UE's blend: a translucent surface's light is scaled by its opacity (out = a x light + (1 - a) x behind), so
// the reflection is weighed by the same alpha (the heuristic look adds it unscaled). Measured on Serre's new-glass
// export against UE's renders of the same marker values: unscaled, the 0.42 film mirrored the dark interior over the
// sky that UE shows through it.
export const GLASS_MARKER_GLSL = /* glsl */`
	{
		float wsNdv = saturate( abs( dot( geometryNormal, geometryViewDir ) ) );
		gl_FragColor.a = mix( gl_FragColor.a, 1.0, uWsGlassFresnel * pow( 1.0 - wsNdv, 5.0 ) );
		gl_FragColor.rgb *= gl_FragColor.a;
	}
`;

// pure: does a (glTF) material get the clear-glass look (the heuristics: a material WITHOUT the export's marker)
export function isClearGlassMaterial(m, { old = false } = {}) {
  if (!m || !m.transparent || !(m.opacity < 0.6) || m.map) return false;
  const r = m.roughness ?? 1;
  if (r < 0.3) return true;
  return !old && r < 0.6 && GLASS_NAME.test(String(m.name || ''));
}

// pure twin of GLASS_FRESNEL_GLSL: the alpha of the clear look at N.V = ndv
export function paneAlpha(opacity, ndv, roughness = 0) {
  const F0 = 0.04, x = 1 - Math.min(1, Math.max(0, Math.abs(ndv)));
  const F = F0 + (Math.max(1 - roughness, F0) - F0) * x ** 5;
  return Math.max(opacity, 2 * F / (1 + F));
}
// after three's <opaque_fragment> (gl_FragColor = outgoing light, opacity): the lights' locals are still in scope
export const GLASS_FRESNEL_GLSL = /* glsl */`
	{
		float wsNdv = saturate( abs( dot( geometryNormal, geometryViewDir ) ) );
		float wsF = 0.04 + ( max( 1.0 - material.roughness, 0.04 ) - 0.04 ) * pow( 1.0 - wsNdv, 5.0 );
		gl_FragColor.a = max( gl_FragColor.a, 2.0 * wsF / ( 1.0 + wsF ) );
	}
`;

// pure: three's render-list items { groupOrder, renderOrder, id } + a distance each (squared, from the camera) ->
// far to near. Ties keep three's id order (stable).
export function compareTransparent(a, b, da, db) {
  if (a.groupOrder !== b.groupOrder) return a.groupOrder - b.groupOrder;
  if (a.renderOrder !== b.renderOrder) return a.renderOrder - b.renderOrder;
  if (da !== db) return db - da;
  return a.id - b.id;
}
// world centre of what three sorts an object by: its own bounding sphere (instanced / batched) else its geometry's
function centreOf(item, out) {
  const o = item.object;
  let s = o.boundingSphere;
  if (s === undefined) { const g = item.geometry || o.geometry; if (g && !g.boundingSphere) g.computeBoundingSphere(); s = g && g.boundingSphere; }
  else if (s === null && o.computeBoundingSphere) { o.computeBoundingSphere(); s = o.boundingSphere; }
  if (!s) return out.setFromMatrixPosition(o.matrixWorld);
  return out.copy(s.center).applyMatrix4(o.matrixWorld);
}
// the comparator for renderer.setTransparentSort; camera: the live camera (in WebXR its world position is the head)
export function transparentSortFor(camera, THREE) {
  const eye = new THREE.Vector3(), ca = new THREE.Vector3(), cb = new THREE.Vector3();
  return (a, b) => {
    eye.setFromMatrixPosition(camera.matrixWorld);
    return compareTransparent(a, b, centreOf(a, ca).distanceToSquared(eye), centreOf(b, cb).distanceToSquared(eye));
  };
}

// pure: are all these normals (a flat array, xyz...) parallel or anti-parallel to the first (within cos tol)
export function allParallel(normals, tol = 0.999) {
  if (!normals || normals.length < 3) return false;
  const x = normals[0], y = normals[1], z = normals[2], l0 = Math.hypot(x, y, z) || 1;
  for (let i = 3; i < normals.length; i += 3) {
    const a = normals[i], b = normals[i + 1], c = normals[i + 2], l = Math.hypot(a, b, c) || 1;
    if (Math.abs((a * x + b * y + c * z) / (l * l0)) < tol) return false;
  }
  return true;
}
const normalsOf = a => (a.array.length === a.count * 3 && !a.isInterleavedBufferAttribute ? a.array
  : Array.from({ length: a.count * 3 }, (_, i) => a.getComponent(Math.floor(i / 3), i % 3)));
// at the load (lightmap.js applyEpicLightmaps): entries = [{ mesh, src }]. Every mesh of a clear-glass source gets a
// flag (all its normals parallel) that its onBeforeRender puts on the material as forceSinglePass just before three
// draws it (WebGLRenderer.renderObject reads it after the object's and the material's onBeforeRender): a material is
// shared by flat panes and by a bent roof mesh (Serre_GRP01's plastic_serre6), so the choice is per mesh. Flat: one draw;
// not flat: three's two passes. Returns { flat, other } mesh counts.
export function markFlatGlass(entries) {
  const done = new Set();
  let flat = 0, other = 0;
  for (const e of entries) {
    // the marker's glass is not the flatness test's: a pane it calls double-sided is one sheet, drawn once whatever its
    // shape (lightmap.js sets forceSinglePass on the material), and a one-sided one has a single pass anyway
    if (!e || !e.src || !e.mesh || done.has(e.mesh) || glassRule(e.src) !== 'heuristic') continue;
    done.add(e.mesh);
    const a = e.mesh.geometry && e.mesh.geometry.getAttribute('normal');
    const isFlat = !!a && allParallel(normalsOf(a));
    if (isFlat) flat++; else other++;
    const prev = e.mesh.onBeforeRender;
    e.mesh.onBeforeRender = function (renderer, scene, camera, geometry, material, group) {
      if (material && material.userData && material.userData.wsGlass && !material.userData.wsGlassMarker) material.forceSinglePass = isFlat;
      return prev.call(this, renderer, scene, camera, geometry, material, group);
    };
  }
  return { flat, other };
}
