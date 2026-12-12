// Ground-projected sky (lights.json "sky" "backdrop", webship/lights_export.py + backdrop.py viewer_backdrop): the UE dome
// WS_HDRISky with M_WS_HDRIBackdrop projects the HDRI's lower half onto the ground plane from a projection centre P at the
// visitors' eye height, so the photographed ground lies under the building instead of floating at infinity. three.js has
// the same idea in GroundedSkybox (a sphere of `radius` around P whose lower part is flattened onto the plane `height`
// below P). Pure helpers here (tested headless); main.js builds the mesh (makeBackdrop) and keeps it in step with the
// background's turn and intensity (syncBackdrop).
//
// Which skies: a PHOTO ground (photo_ground: a Poly Haven photograph, a custom file) by default. A sky-only image's ground
// is synthetic in UE (desaturated, warmed and blurred in the dome's material); projected raw here it would put the mirrored
// sky on the floor, so it stays the plain background unless ?backdrop=1. ?backdrop=0: never (to compare).

export const BACKDROP_RES = { desktop: 128, headset: 64 };   // GroundedSkybox resolution: 2 x res x res quads
export const FAR_FRACTION = 0.9;                            // the sphere must stay inside the camera's far plane

const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);

// lights.json "sky" -> null (plain background) | { position: [x, y, z], height, radius, clamped, photo, why }.
// param: the ?backdrop= value (null, '0', '1'); far: the camera's far plane (m). The radius is clamped under the far plane
// (the UE dome is 1-5 km, the viewer's far plane 2 km): the ground plane and P are the same, so the projection near the
// building is unchanged; only the rim where ground meets sky comes closer.
export function backdropParams(sky, { param = null, far = 2000 } = {}) {
  if (param === '0') return null;
  const b = sky && sky.backdrop;
  if (!b || typeof b !== 'object') return null;
  const c = Array.isArray(b.projection_center) ? b.projection_center.map(num) : [];
  const height = num(b.height), radius = num(b.radius);
  if (c.length !== 3 || c.some(v => v === null) || !(height > 0) || !(radius > 0)) return null;
  const photo = b.photo_ground === true;
  if (!photo && param !== '1') return null;
  const max = FAR_FRACTION * far;
  const r = Math.min(radius, max);
  // GroundedSkybox flattens everything below -1.5 x height: a sphere smaller than that has no sky left
  if (r <= 1.5 * height) return null;
  return { position: c, height, radius: r, clamped: r < radius, photo,
           why: `ground-projected from ${height.toFixed(2)} m, radius ${r.toFixed(0)} m` +
                (r < radius ? ` (UE ${radius.toFixed(0)} m, clamped under the far plane)` : '') +
                (photo ? '' : ' (sky-only image, forced by ?backdrop=1)') };
}

// the mesh: GroundedSkybox (injected: tests run without three's addons) at P, drawn FIRST and without depth so every real
// mesh draws over it, like a background (it is one); never culled (the camera is inside it).
export function makeBackdrop(GroundedSkybox, tex, p, res = BACKDROP_RES.desktop) {
  const m = new GroundedSkybox(tex, p.height, p.radius, res);
  m.name = 'WS_Backdrop';
  m.position.set(p.position[0], p.position[1], p.position[2]);
  m.renderOrder = -1e6;
  m.frustumCulled = false;
  m.material.depthTest = false;
  m.material.depthWrite = false;
  m.raycast = () => {};
  return m;
}

// the background's turn (scene.backgroundRotation.y: three turns the background by +yaw, the mesh by rotation.y, the same
// sense) and its intensity (scene.backgroundIntensity: orientSky and the sky key set it; a MeshBasicMaterial has none, so
// its colour carries it)
export function syncBackdrop(mesh, scene) {
  if (!mesh) return;
  mesh.rotation.set(0, scene.backgroundRotation.y, 0);
  mesh.material.color.setScalar(scene.backgroundIntensity ?? 1);
}
