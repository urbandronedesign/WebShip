// node --test tests/ : canopy normals (viewer/canopy.js, wired in viewer/lightmap.js; Docs/VEGETATION.md plan item 4): the
// ellipsoid normal and the blend, the weight per class and the URL switch, the shader wiring (what sees the bent normal and
// what keeps the card), ?canopy=0 = the exact item 2 shader, and untouched non-foliage / lightmapped materials.
import test from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from 'three';
import { makeMaterial, setUnlitSun } from '../viewer/lightmap.js';
import { CANOPY, CANOPY_OPTS, canopyOptions, canopyWeight, canopyUp, ellipsoidNormal, addCanopyNormals, addCanopyToScene, canopyBlend, canopyViewFade,
  isLeafCard } from '../viewer/canopy.js';
import { isFoliage } from '../viewer/wind.js';

const compile = m => {
  const sh = { uniforms: {}, vertexShader: THREE.ShaderLib.physical.vertexShader, fragmentShader: THREE.ShaderLib.physical.fragmentShader };
  m.onBeforeCompile(sh); return sh;
};
const leafSrc = (name = 'MI_Leaf01', wind = { amplitude_m: 0.03, speed: 1 }) => {
  const m = new THREE.MeshStandardMaterial({ side: THREE.DoubleSide, alphaTest: 0.33 });
  m.name = name; if (wind !== null) m.userData.wsWind = wind; return m;
};
const probe = { index: 0, envMap: new THREE.Texture(), box: new THREE.Box3(new THREE.Vector3(), new THREE.Vector3(1, 1, 1)), position: new THREE.Vector3() };
const sh9 = () => new THREE.SphericalHarmonics3().coefficients;
setUnlitSun([{ type: 'directional', mobility: 'static', intensity: 6, color: [1, 1, 1], direction: [-0.58, -0.11, 0.81] }], { shadowed: true });
const close = (a, b, e = 1e-9) => a.every((x, i) => Math.abs(x - b[i]) < e);
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
let uid = 0;
const withOpts = (o, fn) => { const keep = { ...CANOPY_OPTS }; Object.assign(CANOPY_OPTS, o); try { return fn(); } finally { Object.assign(CANOPY_OPTS, keep); } };

test('ellipsoid normal: outward from the canopy centre, the gradient of the ellipsoid, flat axes clamped', () => {
  const lo = [-1, 0, -1], hi = [1, 2, 1];                                 // a 2 m ball centred at y 1
  assert.ok(close(ellipsoidNormal([0, 2, 0], lo, hi), [0, 1, 0]));        // the top points up
  assert.ok(close(ellipsoidNormal([1, 1, 0], lo, hi), [1, 0, 0]));        // the side points out
  assert.ok(close(ellipsoidNormal([0, 0, 0], lo, hi), [0, -1, 0]));       // the underside down
  assert.deepEqual(ellipsoidNormal([0, 1, 0], lo, hi), [0, 0, 0]);        // the centre: none
  // a wide, low bush (4 x 1 x 4): on its rim halfway up the normal leans up more than a sphere's, as the ellipsoid does
  const n = ellipsoidNormal([1.5, 0.75, 0], [-2, 0, -2], [2, 1, 2]);
  assert.ok(n[1] > n[0], `leans up ${n}`);
  // a flat card cluster (no height): the clamp keeps the sides pointing out instead of every normal straight up
  const f = ellipsoidNormal([1.9, 0.0, 0], [-2, 0, -2], [2, 0, 2]);
  assert.ok(f[0] > 0.99, `${f}`);
  assert.ok(Math.abs(Math.hypot(...n) - 1) < 1e-12);
});

test('the blend: w 0 = the mapped normal as is, w 1 = the canopy + the map\'s detail, the detail kept on top', () => {
  const card = [0, 0, 1], mapped = [0.2, 0, Math.sqrt(1 - 0.04)], can = [1, 0, 0];
  assert.ok(close(canopyBlend(card, mapped, can, 0), mapped));
  // no normal map (mapped = card): the bent normal is the normalised mix
  const half = canopyBlend(card, card, can, 0.5);
  assert.ok(close(half, [Math.SQRT1_2, 0, Math.SQRT1_2], 1e-12));
  // with the map: the mapped normal turned by the arc card -> bent; at w 1 the card (z) turns onto the canopy (x), so the
  // map's +x tilt becomes a -z tilt of the canopy normal
  const full = canopyBlend(card, mapped, can, 1);
  assert.ok(close(full, [mapped[2], 0, -0.2], 1e-12), `${full}`);
  // the detail survives: two map texels that differ give bent normals that still differ by about as much
  const m2 = [-0.2, 0, Math.sqrt(1 - 0.04)];
  const a = canopyBlend(card, mapped, can, 0.6), b = canopyBlend(card, m2, can, 0.6);
  assert.ok(Math.abs(Math.acos(dot(a, b)) - Math.acos(dot(mapped, m2))) < 1e-9, 'the relief is kept exactly');
  // the relief across the bend too (a tilt in y)
  const m3 = [0, 0.2, Math.sqrt(1 - 0.04)];
  assert.ok(Math.abs(Math.acos(dot(canopyBlend(card, m3, can, 0.6), canopyBlend(card, card, can, 0.6))) - Math.acos(m3[2])) < 1e-9);
  // a canopy opposite to the card at w 0.5 (the far side of a tree seen through it): no NaN, the card kept
  const opp = canopyBlend(card, card, [0, 0, -1], 0.5);
  assert.ok(opp.every(Number.isFinite));
  // the view fade: a canopy normal facing the viewer bends fully, one facing away (the far shell, seen through or from
  // under the canopy) leaves the card as it is, in between a smooth ramp
  const V = [0, 0, 1];
  assert.ok(close(canopyBlend(card, card, [1, 0, 1], 0.6, V), canopyBlend(card, card, [1, 0, 1], 0.6)), 'facing: full');
  assert.ok(close(canopyBlend(card, mapped, [0.3, 0, -1], 0.6, V), mapped), 'away: the card');
  assert.equal(canopyViewFade(CANOPY.view[0]), 0); assert.equal(canopyViewFade(CANOPY.view[1]), 1);
  assert.ok(canopyViewFade(0.15) > 0 && canopyViewFade(0.15) < 1);
  // an absent canopy (a geometry without the attribute): the mapped normal
  assert.ok(close(canopyBlend(card, mapped, [0, 0, 0], 0.6), mapped));
});

test('the weight per class and ?canopy', () => {
  assert.ok(CANOPY.weight.leaf >= 0.5 && CANOPY.weight.leaf <= 0.7, 'trees / bushes / palms high');
  assert.ok(CANOPY.weight.grass < CANOPY.weight.leaf, 'grass low or none');
  assert.equal(canopyWeight('MI_TropicalPalm01_14'), CANOPY.weight.leaf);
  assert.equal(canopyWeight('MI_BoxwoodLeaves01'), CANOPY.weight.leaf);
  assert.equal(canopyWeight('MI_TallGrass01'), CANOPY.weight.grass);
  assert.equal(canopyWeight('MI_Imp_Palm'), 0, 'an impostor card is a whole plant already');
  for (const w of ['MI_Bark01_8', 'MI_BushBaseBark01', 'MI_Branch01_2', 'MI_PalmTrunk']) assert.equal(canopyWeight(w, canopyOptions('1')), 0, w);
  assert.equal(canopyUp('MI_TallGrass01'), CANOPY.up.grass); assert.equal(canopyUp('MI_Leaf01'), CANOPY.up.leaf);
  assert.deepEqual(canopyOptions('0'), { on: false, weight: null });
  assert.deepEqual(canopyOptions(null), { on: true, weight: null });
  assert.deepEqual(canopyOptions('x'), { on: true, weight: null });
  assert.deepEqual(canopyOptions('0.4'), { on: true, weight: { leaf: 0.4, grass: 0.4 } });
  assert.deepEqual(canopyOptions('0.7,0.2'), { on: true, weight: { leaf: 0.7, grass: 0.2 } });
  assert.deepEqual(canopyOptions('2'), { on: true, weight: null }, 'out of range: the defaults');
  assert.equal(canopyWeight('MI_TallGrass01', canopyOptions('0.7,0.2')), 0.2);
  assert.equal(canopyWeight('MI_Imp_Palm', canopyOptions('1')), 0);
  assert.equal(canopyWeight('MI_Leaf01', canopyOptions('0')), 0);
});

test('the attribute: per geometry, around the union of a plant\'s leaf primitives, bark left out, merged meshes skipped', () => {
  const g = new THREE.BufferGeometry().setAttribute('position', new THREE.Float32BufferAttribute([0, 4, 0, 1, 3, 0, -1, 2, 0], 3));
  assert.ok(addCanopyNormals(g, THREE)); assert.ok(!addCanopyNormals(g, THREE), 'once');
  const a = g.getAttribute('wsCanopyN');
  assert.ok(a.array instanceof Int8Array && a.itemSize === 3 && a.normalized);
  assert.deepEqual([...a.array.slice(0, 3)], [0, 127, 0]);
  // a two-primitive tree: leaves high, fruit low, bark (opaque, one-sided) in the middle: one canopy for both leaf parts
  const geo = ys => new THREE.BufferGeometry().setAttribute('position', new THREE.Float32BufferAttribute(ys.flatMap(y => [0, y, 0]), 3));
  const tree = new THREE.Group();
  const leaves = new THREE.Mesh(geo([3, 4]), leafSrc('MI_Leaves'));
  const fruit = new THREE.Mesh(geo([2, 2.5]), leafSrc('MI_Fruit'));
  // bark: MASK + two-sided like the leaves on Serre (Twinmotion foliage), told apart by its name
  const bark = new THREE.Mesh(geo([0, 4]), Object.assign(leafSrc('MI_Bark01_8'), { userData: { wsWind: true } }));
  tree.add(leaves, fruit, bark);
  const merged = new THREE.Mesh(geo([0, 1]), leafSrc('MI_Merged')); merged.userData.wsSources = [1, 2];
  const root = new THREE.Group(); root.add(tree, merged);
  const n = addCanopyToScene(root, THREE, { isPlant: isFoliage, skip: o => !!o.userData.wsSources });
  assert.equal(n, 2);
  assert.ok(!bark.geometry.getAttribute('wsCanopyN') && !merged.geometry.getAttribute('wsCanopyN'));
  // union 2 .. 4 (centre 3): the fruit at 2 points down, the leaves' top at 4 up; the fruit at 2.5 too (below the centre)
  assert.deepEqual([...fruit.geometry.getAttribute('wsCanopyN').array.slice(0, 3)], [0, -127, 0]);
  assert.deepEqual([...leaves.geometry.getAttribute('wsCanopyN').array.slice(3, 6)], [0, 127, 0]);
  assert.ok(isLeafCard(leafSrc(), THREE)); assert.ok(!isLeafCard(bark.material, THREE));
});

test('wiring: foliage leaf cards get WS_CANOPY; the SH, the fill and the sun see the bent normal; the leaf light and the reflection the card', () => {
  const m = makeMaterial(leafSrc('MI_CanopyLeaf'), null, null, -1, probe, { id: 'c' + uid++, sh: sh9() });
  assert.equal(m.defines.WS_CANOPY, '');
  assert.match(m.customProgramCacheKey(), /-cn/);
  const s = compile(m), v = s.vertexShader, f = s.fragmentShader;
  assert.ok(s.uniforms.uWsCanopy.value.isVector2);
  assert.equal(s.uniforms.uWsCanopy.value.x, CANOPY.weight.leaf);
  assert.match(v, /attribute vec3 wsCanopyN;/);
  assert.equal(m.defines.WS_CANOPY_V0, String(CANOPY.view[0])); assert.equal(m.defines.WS_CANOPY_V1, String(CANOPY.view[1]));
  assert.match(f, /smoothstep\( WS_CANOPY_V0, WS_CANOPY_V1, dot\( wsCN, normalize\( vViewPosition \) \) \)/);
  assert.ok(v.indexOf('vWsCanopyN = normalize( mix( wsC, wsUp') > v.indexOf('#include <worldpos_vertex>'), 'in the vertex shader');
  // the bend right after three declares geometryNormal, before the directional loop and the SH
  const decl = f.indexOf('vec3 geometryNormal = normal;'), bend = f.indexOf('geometryNormal = wsC > - 0.9999');
  const dir = f.indexOf('NUM_DIR_LIGHTS > 0 ) && defined( RE_Direct )');
  assert.ok(decl > 0 && bend > decl && dir > bend);
  assert.ok(f.indexOf('shGetIrradianceAt( wsN, wsSh )') > bend, 'the SH (the plant ambient\'s bands 1-2) with the bent normal');
  // the light through the leaf: the card
  assert.match(f, /float wsNL = dot\( wsCardN, directLight\.direction \);/);
  assert.doesNotMatch(f, /float wsNL = dot\( geometryNormal/);
  // the reflection: direction, specular occlusion's N.V and three's energy terms with the card
  assert.match(f, /getIBLRadiance\( geometryViewDir, wsCardN,/);
  assert.match(f, /saturate\( dot\( wsCardN, geometryViewDir \) \)/);
  assert.match(f, /RE_IndirectSpecular\( radiance, iblIrradiance, clearcoatRadiance, geometryPosition, wsCardN,/);
  assert.doesNotMatch(f, /getIBLRadiance\( geometryViewDir, geometryNormal,/);
  // the plant ambient (item 2) still in: its SH x rgb and the mixing on the reflection
  const pa = makeMaterial(leafSrc('MI_CanopyPA'), null, null, -1, probe, { id: 'c' + uid++, sh: sh9(), amb: new THREE.Vector4(1, 1, 1, 0.5) });
  const fp = compile(pa).fragmentShader;
  assert.match(pa.customProgramCacheKey(), /-pa-cn|-pa.*-cn/);
  assert.match(fp, /shGetIrradianceAt\( wsN, wsSh \), vec3\( 0\.0 \) \) \* vWsPlantAmb\.rgb/);
  assert.match(fp, /iblRadiance \*= mix\( 1\.0, vWsPlantAmb\.a/);
  assert.match(fp, /getIBLRadiance\( geometryViewDir, wsCardN,/);
  // grass: its own weight (0 by default: no canopy) and up mix
  const gr = withOpts({ on: true, weight: { leaf: 0.6, grass: 0.3 } }, () => makeMaterial(leafSrc('MI_TallGrass01'), null, null, -1, probe, { id: 'c' + uid++, sh: sh9() }));
  assert.deepEqual(compile(gr).uniforms.uWsCanopy.value.toArray(), [0.3, CANOPY.up.grass]);
  if (!(CANOPY.weight.grass > 0)) assert.ok(!('WS_CANOPY' in makeMaterial(leafSrc('MI_TallGrass02'), null, null, -1, probe, { id: 'c' + uid++, sh: sh9() }).defines));
});

test('?canopy=0 compiles the exact shader of before; non-foliage, bark, lightmapped, merged and impostor materials are untouched', () => {
  const same = (a, b) => { const x = compile(a), y = compile(b); assert.equal(x.vertexShader, y.vertexShader); assert.equal(x.fragmentShader, y.fragmentShader); };
  const off = withOpts({ on: false, weight: null }, () => makeMaterial(leafSrc('MI_Off0'), null, null, -1, probe, { id: 'c' + uid++, sh: sh9() }));
  assert.doesNotMatch(off.customProgramCacheKey(), /-cn/);
  const fo = compile(off).fragmentShader;
  assert.doesNotMatch(fo, /wsCardN|vWsCanopyN/);
  // the same material class as an impostor card (weight 0) gets the same text as ?canopy=0: the old path, verbatim
  const imp = makeMaterial(leafSrc('MI_Imp_X'), null, null, -1, probe, { id: 'c' + uid++, sh: sh9() });
  assert.ok(!('WS_CANOPY' in imp.defines));
  const offImp = withOpts({ on: false, weight: null }, () => makeMaterial(leafSrc('MI_Imp_Y'), null, null, -1, probe, { id: 'c' + uid++, sh: sh9() }));
  same(imp, offImp);
  assert.ok(fo.includes('#if ( NUM_DIR_LIGHTS > 0 ) && defined( RE_Direct ) && !defined( WS_NO_DIRECT )'));
  assert.match(fo, /float wsNL = dot\( geometryNormal, directLight\.direction \);/);
  // a prop, a bark (opaque, one-sided, foliage-tagged), a lightmapped leaf, a merged mesh's copy: no canopy
  const prop = new THREE.MeshStandardMaterial({ side: THREE.DoubleSide }); prop.name = 'MI_Sign';
  const bark = leafSrc('MI_Bark01_8');
  const lm = { texture: { index: 0 }, coordinateScaleBias: [1, 1, 0, 0], lightmapScale: [1, 1, 1, 1], lightmapAdd: [0, 0, 0, 0] };
  for (const m of [makeMaterial(prop, null, null, -1, probe, { id: 'c' + uid++, sh: sh9() }), makeMaterial(bark, null, null, -1, probe, { id: 'c' + uid++, sh: sh9() }),
    makeMaterial(leafSrc('MI_LitLeaf'), new THREE.Texture(), lm, 0, probe), makeMaterial(leafSrc('MI_Merged', false), null, null, -1, probe, { id: 'c' + uid++, sh: sh9() })]) {
    assert.ok(!('WS_CANOPY' in m.defines), m.name);
    assert.doesNotMatch(m.customProgramCacheKey(), /-cn/);
    const s = compile(m);
    assert.doesNotMatch(s.fragmentShader + s.vertexShader, /wsCardN|wsCanopyN/);
  }
});
