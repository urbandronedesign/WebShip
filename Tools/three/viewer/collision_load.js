// collision.glb as the physics and probe code use it: float positions in world space, identity node transforms.
// compress.mjs packs the file (collision_pack.mjs: 16-bit positions in one quantization volume carried by the nodes'
// translation + scale, meshopt-compressed buffers); a raw export (float, nodes at the origin) passes through unchanged.
// Why bake instead of keeping the node transform: physics.js, reflections.js and the teleport code all go through
// matrixWorld, but a BVH over normalized 16-bit positions denormalizes every vertex it reads on every shapecast, and
// one float copy at load is cheaper than that per frame. "solid" and "walkable" share one position buffer in the file;
// they share the baked one too (one copy per distinct attribute + transform).
import * as THREE from 'three';

export function bakeCollider(root) {
  root.updateMatrixWorld(true);
  const done = new Map();
  const meshes = [];
  root.traverse(o => { if (o.isMesh) meshes.push(o); });
  for (const o of meshes) {
    const src = o.geometry.attributes.position, m = o.matrixWorld;
    const plain = !src.normalized && src.array instanceof Float32Array && m.equals(new THREE.Matrix4());
    if (!plain) {
      const k = m.elements.join(',');
      if (!done.has(src)) done.set(src, new Map());
      const per = done.get(src);
      if (!per.has(k)) {
        const out = new Float32Array(src.count * 3), v = new THREE.Vector3();
        for (let i = 0; i < src.count; i++) { v.fromBufferAttribute(src, i).applyMatrix4(m); out[3 * i] = v.x; out[3 * i + 1] = v.y; out[3 * i + 2] = v.z; }
        per.set(k, new THREE.BufferAttribute(out, 3));
      }
      o.geometry.setAttribute('position', per.get(k));
      o.geometry.computeBoundingBox(); o.geometry.computeBoundingSphere();
    }
    // world space now: the mesh and its parents at identity (the exporter's own layout)
    for (let p = o; p && p !== root; p = p.parent) { p.position.set(0, 0, 0); p.quaternion.identity(); p.scale.set(1, 1, 1); }
  }
  root.updateMatrixWorld(true);
  return root;
}
