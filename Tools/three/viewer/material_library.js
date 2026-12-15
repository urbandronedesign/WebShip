// The variant options' material library. UE's glTF exporter writes only the materials meshes wear, so an option material
// worn by nothing in the map (variants.json, an Unreal project's or a Blender scene's Variants section) would be missing
// and the menu would grey it out "(n/a)". The export puts each such material on a swatch node named WS_MatLib_<n>
// (webship/gltf_scene.py material_library: a 1 cm engine plane at the origin, no shadow, no collision). takeLibrary()
// runs right after the scene file loads, before the lightmaps, the probes, the merge-aware passes and the LOD cull see
// anything: it takes each swatch's material(s) and removes the node, so a swatch is never drawn, never in a probe capture,
// never in a shadow map, and is not in collision.glb (exported from the map, where it never was). variants.js then
// resolves an option by name among the scene's materials and these. compress.mjs keeps the swatches out of the
// instancing, the merge and the cull (merge_static.mjs isLibraryNode). Pure on a three.js scene graph (tests/variants_library.test.mjs).
export const LIBRARY_PREFIX = 'WS_MatLib_';

export const isLibraryObject = o => !!o && String(o.name || '').startsWith(LIBRARY_PREFIX);

// root: the loaded glTF scene. Removes every library node (and what is under it) and returns their materials, each once,
// in scene order. A material the scene also wears elsewhere is returned too (harmless: the scene's copy wins a name lookup).
export function takeLibrary(root) {
  const nodes = [], materials = [];
  if (!root) return materials;
  root.traverse(o => { if (o !== root && isLibraryObject(o) && !nodes.some(n => isAncestor(n, o))) nodes.push(o); });
  for (const n of nodes) {
    n.traverse(o => {
      if (!o.isMesh) return;
      for (const m of [].concat(o.material)) if (m && !materials.includes(m)) materials.push(m);
    });
    if (n.parent) n.parent.remove(n);
  }
  return materials;
}

function isAncestor(a, o) {
  for (let p = o.parent; p; p = p.parent) if (p === a) return true;
  return false;
}
