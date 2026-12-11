// node --test tests/ : A4 - specular occlusion (the JS twin of the GLSL / TSL expression), the autoprobes' cell and
// placement (reflections.js autoCell / insideSolid / autoProbes), the probe size tiers, the shader wiring.
import test from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from 'three';
import { specOcclusion, aoFromIrradiance, specOccReference, setSpecOcclusion, specOccUniforms, SPEC_OCC, SPEC_OCC_GLSL } from '../viewer/lightmap_decode.js';
import { autoCell, insideSolid, autoProbes, probeSizeFor } from '../viewer/reflections.js';

const near = (a, b, e = 1e-6) => assert.ok(Math.abs(a - b) < e, `${a} vs ${b}`);

test('specOcclusion: ao 1 = no occlusion, ao 0 = fully occluded, ao 0.5 between (rough 0.1 / 0.9)', () => {
  for (const r of [0.1, 0.9]) near(specOcclusion(1, 0.7, r), 1);
  for (const r of [0.1, 0.9]) near(specOcclusion(0, 0.7, r), 0);
  // rough 0.9: the exponent is ~2^-15.4 ~ 0, pow ~ 1, so so ~ ao
  near(specOcclusion(0.5, 0.7, 0.9), 0.5, 1e-3);
  // rough 0.1: exp = 2^-2.6 = 0.165: pow(0.5 + 0.7, 0.165) - 1 + 0.5 = 0.5305
  near(specOcclusion(0.5, 0.7, 0.1), Math.pow(1.2, 2 ** -2.6) - 0.5, 1e-9);
  assert.ok(specOcclusion(0.5, 0.7, 0.1) > specOcclusion(0.5, 0.7, 0.9) - 1e-3, 'glossy keeps a bit more at grazing-free views');
  // a grazing view of a smooth surface keeps less
  assert.ok(specOcclusion(0.5, 0.05, 0.1) < specOcclusion(0.5, 0.9, 0.1));
});

test('specOcclusion: strength k scales, 0 disables; ao from irradiance relative to the exposure level', () => {
  near(specOcclusion(0, 0.5, 0.5, 0), 1);
  near(specOcclusion(0, 0.5, 0.5, 0.5), 0.5);
  near(specOcclusion(0, 0.5, 0.5, 3), 0);
  near(aoFromIrradiance(5, 10), 0.5); near(aoFromIrradiance(50, 10), 1); near(aoFromIrradiance(-1, 10), 0);
  near(specOccReference(1), 0.36 * Math.PI); near(specOccReference(4), 0.09 * Math.PI);
});

test('setSpecOcclusion: off until the reference is known, then k, listeners notified', () => {
  assert.deepEqual(specOccUniforms(), { k: 0, ref: 1 });
  let seen = null;
  SPEC_OCC.listeners.add(u => { seen = u; });
  setSpecOcclusion({ strength: 0.5, exposure: 2 });
  near(specOccUniforms().k, 0.5); near(specOccUniforms().ref, 0.18 * Math.PI);
  assert.deepEqual(seen, specOccUniforms());
  setSpecOcclusion({ strength: 0 });
  near(specOccUniforms().k, 0);
  setSpecOcclusion({ strength: 1 });
});

test('the GLSL patch: lightmapped, fill and SH materials multiply the probe radiance, the stock add is gone', async () => {
  const { makeMaterial } = await import('../viewer/lightmap.js');
  const src = new THREE.MeshStandardMaterial();
  const tex = new THREE.Texture(), lm = { texture: { index: 0 }, coordinateScaleBias: [1, 1, 0, 0], lightmapScale: [1, 1, 1, 1], lightmapAdd: [0, 0, 0, 0] };
  const probe = { index: 0, envMap: new THREE.Texture(), box: new THREE.Box3(new THREE.Vector3(), new THREE.Vector3(1, 1, 1)), position: new THREE.Vector3() };
  const compile = m => {
    const sh = { uniforms: {}, vertexShader: THREE.ShaderLib.physical.vertexShader, fragmentShader: THREE.ShaderLib.physical.fragmentShader };
    m.onBeforeCompile(sh); return sh;
  };
  const sh9 = new THREE.SphericalHarmonics3().coefficients;
  for (const m of [makeMaterial(src, tex, lm, 0, probe), makeMaterial(src, null, null, -1, probe, { id: 'a', sh: sh9 })]) {
    const s = compile(m);
    assert.match(s.fragmentShader, /radiance \+= iblRadiance \* saturate\( 1\.0 - uWsSoK/);
    assert.doesNotMatch(s.fragmentShader, /radiance \+= iblRadiance;/);
    assert.match(s.fragmentShader, /uniform float uWsSoRef;/);
    assert.ok('uWsSoRef' in s.uniforms && 'uWsSoK' in s.uniforms);
    // the diffuse indirect is gathered before the occlusion reads it
    assert.ok(s.fragmentShader.indexOf('irradiance +=') < s.fragmentShader.indexOf('soAo'));
  }
  assert.match(SPEC_OCC_GLSL, /exp2\( -16\.0 \* material\.roughness - 1\.0 \)/);
});

test('autoCell: the longest side / 6, clamped to 2..6 m', () => {
  const box = (x, z) => new THREE.Box3(new THREE.Vector3(0, 0, 0), new THREE.Vector3(x, 3, z));
  near(autoCell(box(18, 6)), 3); near(autoCell(box(6, 18)), 3);
  near(autoCell(box(4, 3)), 2); near(autoCell(box(60, 20)), 6); near(autoCell(box(12, 12)), 2);
});

test('probeSizeFor: 256 desktop, 128 VR, ?probesize= wins', () => {
  assert.equal(probeSizeFor({}), 256); assert.equal(probeSizeFor({ vr: true }), 128);
  assert.equal(probeSizeFor({ param: '512', vr: true }), 512); assert.equal(probeSizeFor({ param: 'x', vr: true }), 128);
});

// a 12 x 12 m floor at y = 0, a 3 m ceiling slab above, a solid 2 x 3 x 2 m pillar in the middle of cell (1, 1)
function room({ pillar = true } = {}) {
  const floor = new THREE.Mesh(new THREE.PlaneGeometry(12, 12, 24, 24).rotateX(-Math.PI / 2).translate(6, 0, 6), new THREE.MeshBasicMaterial());
  const parts = [new THREE.BoxGeometry(12, 0.5, 12).translate(6, 3.25, 6)];
  if (pillar) parts.push(new THREE.BoxGeometry(2, 3, 2).translate(9, 1.5, 9));
  const solid = new THREE.Mesh(mergeGeoms(parts), new THREE.MeshBasicMaterial());      // front-sided, like the viewer's
  floor.updateMatrixWorld(true); solid.updateMatrixWorld(true);
  return { floor, solid };
}
function mergeGeoms(list) {
  const pos = [], idx = []; let base = 0;
  for (const g of list) {
    const p = g.attributes.position; for (let i = 0; i < p.count; i++) pos.push(p.getX(i), p.getY(i), p.getZ(i));
    for (let i = 0; i < g.index.count; i++) idx.push(g.index.getX(i) + base);
    base += p.count;
  }
  const out = new THREE.BufferGeometry();
  out.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3)); out.setIndex(idx); out.computeVertexNormals();
  return out;
}

test('insideSolid: inside a pillar yes, in the open room no, the material side restored', () => {
  const { solid } = room();
  assert.equal(insideSolid(solid, new THREE.Vector3(9, 1.2, 9)), true);
  assert.equal(insideSolid(solid, new THREE.Vector3(3, 1.2, 3)), false);
  assert.equal(insideSolid(solid, new THREE.Vector3(7.5, 1.2, 9)), false, 'just outside the pillar');
  assert.equal(insideSolid(null, new THREE.Vector3()), false);
  assert.equal(solid.material.side, THREE.FrontSide);
});

test('autoProbes: cell from the room, centres at 1.2 m, a probe inside the pillar slides to a free cell, box floor..ceiling', () => {
  const { floor, solid } = room();
  const probes = autoProbes(floor, solid, { maxProbes: 64 });
  // 12 m / 6 = 2 m cells: 6 x 6 = 36 cells, the pillar (8..10, 8..10) sits in cell (4, 4) = centre (9, 9)
  assert.equal(probes.length, 35, 'the cell whose centre is in the pillar has no probe of its own (its neighbours are taken)');
  for (const p of probes) {
    near(p.position.y, 1.2, 1e-6);
    near(p.box.min.y, 0, 1e-6); near(p.box.max.y, 3, 1e-6);       // floor top .. ceiling underside (3.0)
    near(p.box.max.x - p.box.min.x, 2); near(p.box.max.z - p.box.min.z, 2);
    assert.equal(insideSolid(solid, p.position), false, p.name);
    assert.ok(p.box.containsPoint(p.position), p.name);
  }
  assert.ok(!probes.some(p => p.name === 'auto_4_4'));
  // a probe-less map: everything free -> 36
  const open = room({ pillar: false });
  assert.equal(autoProbes(open.floor, open.solid, { maxProbes: 64 }).length, 36);
  // ?probecell= wins over the derivation
  assert.equal(autoProbes(open.floor, open.solid, { cell: 6, maxProbes: 64 }).length, 4);
  // maxProbes: the cell grows until it fits
  assert.ok(autoProbes(open.floor, open.solid, { maxProbes: 12 }).length <= 12);
});

test('lightmap_node.js: the probe material builds its specular occlusion node graph', async () => {
  const { makeNodeMaterial } = await import('../viewer/lightmap_node.js');
  const sh = new THREE.SphericalHarmonics3().coefficients;
  const probe = { index: 0, cubeTexture: new THREE.CubeTexture(), box: new THREE.Box3(new THREE.Vector3(), new THREE.Vector3(1, 1, 1)), position: new THREE.Vector3() };
  const m = makeNodeMaterial(new THREE.MeshStandardMaterial(), null, null, -1, probe, { id: 'n', sh });
  const env = m.setupEnvironment({});
  assert.ok(env && env.envNode && env.envNode !== m.envNode && !env.envNode.isTextureNode, 'the probe radiance is multiplied');
  assert.ok(m.setupLightMap({}));
});
