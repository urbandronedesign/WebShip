// node --test tests/ : planar mirrors (viewer/mirrors.js addMirrors): the reflector found on the mirror's primitive,
// its look LUT (a Blender look tone-maps with a sampler3D that only ShaderLib materials carry) and its tint.
import test from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from 'three';
import { addMirrors, mirrorTint, mirrorRes, mirrorSamples, mirrorSeen } from '../viewer/mirrors.js';
import { LOOK_UNIFORMS } from '../viewer/look.js';
import { mergeGeometries } from 'three/addons/utils/BufferGeometryUtils.js';

// a wall with a 1.3 x 2.7 m mirror slot facing +X (Vol3's bedroom: one primitive of SM_Room_Walls)
function room() {
  const visual = new THREE.Group();
  const mirror = new THREE.Mesh(new THREE.PlaneGeometry(1.3, 2.7), new THREE.MeshStandardMaterial({ metalness: 1, roughness: 0.1, color: 0xffffff }));
  mirror.rotation.y = Math.PI / 2; mirror.position.set(-6.54, 1.35, -1.28);
  const wall = new THREE.Mesh(new THREE.BoxGeometry(0.1, 2.7, 4), new THREE.MeshStandardMaterial({ roughness: 0.8 }));
  wall.position.set(-6.6, 1.35, 0);
  visual.add(mirror, wall); visual.updateMatrixWorld(true);
  return { visual, mirror };
}

test('a Blender mirror: the reflector on its primitive, the primitive hidden, the look LUT shared, the tint F0 / 2', async () => {
  const { visual, mirror } = room();
  const planar = { name: 'SM_Room_Walls', source: 'blender', position: [-6.544, 1.35, -1.283], normal: [1, 0, 0] };
  const added = await addMirrors(new THREE.Scene(), visual, [planar], null);
  assert.equal(added.length, 1);
  const { obj, hidden } = added[0];
  assert.equal(hidden, mirror); assert.equal(mirror.visible, false);
  near(obj.position.x, -6.538, 1e-3);
  // the LUT uniform object itself (shared, so installLook's texture reaches it): without it the sampler3D sat on unit 0
  // with tDiffuse and WebGL dropped every draw of the mirror
  assert.equal(obj.material.uniforms.wsLookLut, LOOK_UNIFORMS.wsLookLut);
  assert.ok(obj.material.fragmentShader.includes('tonemapping_fragment'), 'the reflector still tone-maps (so it needs the LUT)');
  assert.deepEqual(obj.material.uniforms.color.value.toArray(), [0.5, 0.5, 0.5], 'white metal: the reflection 1:1');
  assert.equal(obj.getRenderTarget().width, 256, 'roughness 0.1: the blur of a 256 target');
});

test('tint: a Blender mirror reflects its base colour (overlay colour = F0 / 2); a UE planar keeps 0xd8d8d8', () => {
  const grey = new THREE.MeshStandardMaterial({ color: new THREE.Color(0.8, 0.6, 0.4), metalness: 1 });
  assert.deepEqual(mirrorTint({ source: 'blender' }, grey).toArray().map(v => +v.toFixed(6)), [0.4, 0.3, 0.2]);
  assert.equal(mirrorTint({ name: 'PlanarReflection' }, grey).getHex(), 0xd8d8d8);
  assert.equal(mirrorTint({ source: 'blender' }, null).getHex(), 0xd8d8d8);
});

test('resolution: by the Blender mirror\'s roughness, power of two, 128..1024; UE planars 1024; ?mirrorres= wins', () => {
  const m = r => new THREE.MeshStandardMaterial({ roughness: r, metalness: 1 }), B = { source: 'blender' };
  assert.equal(mirrorRes(B, m(0.098)), 256);
  assert.equal(mirrorRes(B, m(0)), 1024);
  assert.equal(mirrorRes(B, m(0.05)), 512);
  assert.equal(mirrorRes(B, m(0.5)), 128);
  assert.equal(mirrorRes({ name: 'PlanarReflection' }, m(0.098)), 1024);
  assert.equal(mirrorRes(B, m(0.098), 640), 640);
});

test('seen: a mirror behind a wall is not (its reflection skipped); its own wall in the collision mesh does not hide it', () => {
  // the mirror on the wall x = 0 facing +X, 1 x 2 m; the collision mesh: that wall, and a partition at x = 2 (z -1..1)
  const g = mergeGeometries([new THREE.PlaneGeometry(10, 3).rotateY(Math.PI / 2), new THREE.PlaneGeometry(2, 3).rotateY(Math.PI / 2).translate(2, 0, 0)]);
  const collider = new THREE.Mesh(g, new THREE.MeshBasicMaterial({ side: THREE.DoubleSide })); collider.updateMatrixWorld(true);
  const pts = mirrorSamples(new THREE.Vector3(0.002, 0, 0), new THREE.Vector3(0, 0, -1), new THREE.Vector3(0, 1, 0), 1, 2);
  assert.equal(pts.length, 5);
  near(pts[2].z, -0.4, 1e-9); near(pts[2].y, -0.8, 1e-9);
  assert.equal(mirrorSeen(collider, new THREE.Vector3(1, 0, 0), pts), true, 'in front, nothing between');
  assert.equal(mirrorSeen(collider, new THREE.Vector3(4, 0, 0), pts), false, 'behind the partition');
  assert.equal(mirrorSeen(collider, new THREE.Vector3(4, 0, 3), pts), true, 'round the partition');
});

function near(a, b, e) { assert.ok(Math.abs(a - b) < e, `${a} vs ${b}`); }
