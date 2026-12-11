// Distance culling of small props (compress.mjs -> cull_small.mjs writes extras.wsCullDistance, metres; GLTFLoader puts
// it in the object's userData). Each such object is wrapped in a THREE.LOD with two levels: the object itself from 0, and
// an empty one from that distance on, so past it nothing is drawn (the renderer skips a hidden subtree before it frustum-
// tests it). The glTF carries ONE LOD per mesh (the exporter's), so there are no lower-detail levels to switch to yet.
// THREE.LOD updates itself: WebGLRenderer / WebGPURenderer call update(camera) while collecting the scene, with the camera
// of render(scene, camera). In WebXR that is the XR camera three builds from the headset pose (its matrixWorld is the head
// in world space, rig included), so a headset culls from where the head is, not from the rig's origin.
// The distance is measured from the LOD's origin = the node's pivot, which for a prop under 0.35 m is within a few
// centimetres of it. 10 % hysteresis: an object that has just vanished comes back at 90 % of its distance.
import * as THREE from 'three';

const HYSTERESIS = 0.1;

// the cull distance an object carries, or 0
export const cullDistanceOf = o => {
  const d = o && o.userData && o.userData.wsCullDistance;
  return typeof d === 'number' && d > 0 && isFinite(d) ? d : 0;
};

// Is it safe to cull now? The Static sun's shadow map (main.js addBakedSun) is rendered once and then frozen; an object
// hidden BEFORE that render would be missing from the map for good, so culling waits until it has run. With live
// shadow lights (shadowMap.autoUpdate on) the shadow map is redrawn every frame: a culled caster would lose its shadow,
// so there is no culling at all.
// -> 'free' (no shadows), 'pending' (the frozen map is not rendered yet), 'frozen' (go), 'live' (never)
export function shadowState(sm) {
  if (!sm || !sm.enabled) return 'free';
  if (sm.autoUpdate) return 'live';
  return sm.needsUpdate ? 'pending' : 'frozen';
}

// Wraps every object under `root` that carries wsCullDistance. exclude(o) -> true keeps an object as it is (the viewer
// passes the grabbables: a grab re-parents the object). -> { lods: [THREE.LOD], total, culled() }
export function installLod(root, { exclude = null } = {}) {
  const found = [];
  root.traverse(o => {
    if (o === root || !o.parent || o.parent.isLOD || o.isInstancedMesh || o.isSkinnedMesh) return;
    if (!cullDistanceOf(o) || (exclude && exclude(o))) return;
    found.push(o);
  });
  const lods = [];
  for (const o of found) {
    const lod = new THREE.LOD();
    lod.name = 'ws_lod_' + o.name;
    // the LOD takes the object's place (its local transform); the object sits in it at the identity
    lod.position.copy(o.position); lod.quaternion.copy(o.quaternion); lod.scale.copy(o.scale);
    lod.layers.mask = o.layers.mask;
    const parent = o.parent, d = cullDistanceOf(o);
    o.position.set(0, 0, 0); o.quaternion.identity(); o.scale.set(1, 1, 1);
    parent.remove(o); parent.add(lod);
    lod.addLevel(o, 0);
    lod.addLevel(new THREE.Object3D(), d, HYSTERESIS);
    lod.updateMatrixWorld(true);
    lods.push(lod);
  }
  // hold(true): every prop drawn and the LODs stop updating, for whatever renders the scene from elsewhere or redraws the
  // frozen shadow map (a light scenario switch: main.js applyScenarioLights); hold(false): back to the camera
  const hold = on => {
    for (const l of lods) {
      l.autoUpdate = !on;
      if (on) { l.levels.forEach((lv, i) => { lv.object.visible = i === 0; }); l._currentLevel = 0; }
    }
  };
  return { lods, total: lods.length, hold, culled: () => lods.reduce((n, l) => n + (l.getCurrentLevel() > 0), 0) };
}
