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
export const GLASS_OPTS = { old: false, marker: true };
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
  };
}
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
