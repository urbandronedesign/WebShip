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
export const GLASS_OPTS = { old: false };
export const GLASS_NAME = /glass|glas\b|verre|vitre|window/i;

// pure: does a (glTF) material get the clear-glass look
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
    if (!e || !e.src || !e.mesh || done.has(e.mesh) || !isClearGlassMaterial(e.src, { old: GLASS_OPTS.old })) continue;
    done.add(e.mesh);
    const a = e.mesh.geometry && e.mesh.geometry.getAttribute('normal');
    const isFlat = !!a && allParallel(normalsOf(a));
    if (isFlat) flat++; else other++;
    const prev = e.mesh.onBeforeRender;
    e.mesh.onBeforeRender = function (renderer, scene, camera, geometry, material, group) {
      if (material && material.userData && material.userData.wsGlass) material.forceSinglePass = isFlat;
      return prev.call(this, renderer, scene, camera, geometry, material, group);
    };
  }
  return { flat, other };
}
