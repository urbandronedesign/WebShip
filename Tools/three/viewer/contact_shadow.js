// Contact shadow for grabbed objects (Phase 2, C4). A grabbed prop floats and has left its baked lightmap (grab.js unbake),
// so it casts nothing on the floor. This draws a soft blob under it: a flat plane with a radial gradient, laid on the
// collision mesh below the object (a ray down from the bounds centre, as grab.js lands objects), sized to the object's
// footprint, darker the closer the object is to the surface (gone above FADE_M), faded out after a drop.
// Multiply blend (dst * src), no depth write, renderOrder after the opaque scene; the gradient is in the shader, so there
// is no texture to load. Desktop and VR alike: it follows grab.items' `held` flag, whoever set it.
import * as THREE from 'three';

export const MAX_OPACITY = 0.55;
export const FADE_M = 1.0;               // beyond this height above the surface there is no shadow
export const FADE_OUT_S = 0.3;

// 0..MAX_OPACITY: darkest when the object rests on the surface, smoothly gone at FADE_M
export function contactOpacity(heightM, { max = MAX_OPACITY, fadeM = FADE_M } = {}) {
  if (!(heightM < fadeM) || !(fadeM > 0)) return 0;
  const t = 1 - Math.max(heightM, 0) / fadeM;
  return max * t * t * (3 - 2 * t);
}

// the plane's size (x, z in metres): the footprint plus a margin, spreading as the object rises (a farther caster = a
// softer, wider shadow); a floor under 5 cm keeps a thin object from a speck
export function contactScale(footX, footZ, heightM, fadeM = FADE_M) {
  const spread = 1.3 + 0.6 * Math.min(Math.max(heightM, 0) / fadeM, 1);
  return { x: Math.max(footX * spread, 0.05), z: Math.max(footZ * spread, 0.05) };
}

// the fade level (0..1) one step on: up quickly while held, down over FADE_OUT_S after a drop
export function fadeStep(level, held, dt, outS = FADE_OUT_S) {
  return held ? Math.min(1, level + dt * 8) : Math.max(0, level - dt / outS);
}

const FRAG = `
varying vec2 vUv;
uniform float uOpacity;
void main() {
  float d = length( vUv - 0.5 ) * 2.0;
  float g = 1.0 - smoothstep( 0.0, 1.0, d );
  gl_FragColor = vec4( vec3( 1.0 - uOpacity * g * g ), 1.0 );
}`;
const VERT = 'varying vec2 vUv;\nvoid main() { vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4( position, 1.0 ); }';

// ctx: { scene, collider, grab (grab.js) }
export function createContactShadows(ctx) {
  const geo = new THREE.PlaneGeometry(1, 1).rotateX(-Math.PI / 2);   // lies flat, facing +Y
  const live = new Map();                                              // grab item -> { mesh, level }
  const ray = new THREE.Raycaster(); ray.firstHitOnly = true;
  const c = new THREE.Vector3(), size = new THREE.Vector3(), DOWN = new THREE.Vector3(0, -1, 0);
  const UP = new THREE.Vector3(0, 1, 0), nrm = new THREE.Vector3();

  function make() {
    const mat = new THREE.ShaderMaterial({
      uniforms: { uOpacity: { value: 0 } }, vertexShader: VERT, fragmentShader: FRAG,
      transparent: true, depthWrite: false, depthTest: true, toneMapped: false, fog: false,
      blending: THREE.CustomBlending, blendEquation: THREE.AddEquation, blendSrc: THREE.DstColorFactor, blendDst: THREE.ZeroFactor,
      polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2,
    });
    const mesh = new THREE.Mesh(geo, mat);
    mesh.renderOrder = 10; mesh.frustumCulled = false; mesh.visible = false; mesh.raycast = () => {};
    mesh.name = 'WS_ContactShadow';
    ctx.scene.add(mesh);
    return mesh;
  }
  function drop(item, s) { ctx.scene.remove(s.mesh); s.mesh.material.dispose(); live.delete(item); }

  function update(dt) {
    for (const it of ctx.grab.items) {
      let s = live.get(it);
      if (!s) { if (!it.held) continue; s = { mesh: make(), level: 0 }; live.set(it, s); }
      s.level = fadeStep(s.level, it.held, dt);
      if (s.level <= 0 && !it.held) { drop(it, s); continue; }
      it.box.getCenter(c); it.box.getSize(size);
      ray.set(c, DOWN); ray.far = 50;
      const hit = ctx.collider ? ray.intersectObject(ctx.collider, false)[0] : null;
      const h = hit ? it.box.min.y - hit.point.y : Infinity;
      const op = hit ? contactOpacity(h) * s.level : 0;
      s.mesh.visible = op > 0.002;
      if (!s.mesh.visible) continue;
      const sc = contactScale(size.x, size.z, h);
      nrm.copy(hit.face ? hit.face.normal : UP).transformDirection(hit.object.matrixWorld);
      if (nrm.y < 0.3) nrm.copy(UP);                                  // a wall below the centre: lie flat anyway
      s.mesh.quaternion.setFromUnitVectors(UP, nrm);
      s.mesh.position.set(c.x, hit.point.y + 0.003, c.z);             // under the object's centre, just off the surface
      s.mesh.scale.set(sc.x, 1, sc.z);
      s.mesh.material.uniforms.uOpacity.value = op;
    }
  }
  return { update, active: () => live.size };
}
