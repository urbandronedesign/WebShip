// node --test tests/ : foliage lighting under the shadowed baked sun (viewer/lightmap.js LEAF_GLSL / LEAF_SHADOW_GLSL /
// LEAF_SPEC, viewer/foliage.js, Docs/VEGETATION.md): which materials count as foliage, the shader wiring, and what stays
// untouched; the light-through-the-leaf term (item 3), the per-plant variation (item 5) and alpha-to-coverage (item 6b).
import test from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from 'three';
import { isFoliage } from '../viewer/wind.js';
import { makeMaterial, setUnlitSun, LM_OPTS } from '../viewer/lightmap.js';
import { A2C, a2cWanted, guardShadowPass, LEAF_VAR, LEAF_VAR_OPTS, leafVarOptions, leafJitter, leafAo, addLeafDepth, LEAF_SHADE,
  leafClass, leafThrough } from '../viewer/foliage.js';

const compile = m => {
  const sh = { uniforms: {}, vertexShader: THREE.ShaderLib.physical.vertexShader, fragmentShader: THREE.ShaderLib.physical.fragmentShader };
  m.onBeforeCompile(sh); return sh;
};
const leafSrc = (name = 'MI_Leaf01', wind = { amplitude_m: 0.03, speed: 1 }) => {   // wind null: no tag
  const m = new THREE.MeshStandardMaterial({ side: THREE.DoubleSide, alphaTest: 0.33 });
  m.name = name; if (wind !== null) m.userData.wsWind = wind; return m;
};
const probe = { index: 0, envMap: new THREE.Texture(), box: new THREE.Box3(new THREE.Vector3(), new THREE.Vector3(1, 1, 1)), position: new THREE.Vector3() };
const sh9 = () => new THREE.SphericalHarmonics3().coefficients;
// the Serre_GRP01 sun: Static, 6 lux, 3200 K; shadowed = main.js addBakedSun draws it as a real light
setUnlitSun([{ type: 'directional', mobility: 'static', intensity: 6, color: [1, 1, 1], direction: [-0.58, -0.11, 0.81] }], { shadowed: true });

test('isFoliage: the wind tag (object, true, or a merged copy\'s false) or an impostor card; nothing else', () => {
  assert.ok(isFoliage(leafSrc()));
  assert.ok(isFoliage(leafSrc('x', true)));
  assert.ok(isFoliage(leafSrc('x', false)), 'a merged mesh\'s wind-free copy is still a plant');
  assert.ok(isFoliage(leafSrc('MI_Imp_Palm', null)));
  assert.ok(!isFoliage(leafSrc('MI_Fence', null)));
  assert.ok(!isFoliage(null));
});

test('foliage without a lightmap: light through the leaf in the directional loop, shadow offset to the sun, probe at leafSpec', () => {
  const m = makeMaterial(leafSrc(), null, null, -1, probe, { id: 'leaf1', sh: sh9() });
  assert.equal(m.defines.WS_TRANSLUCENT, '');
  assert.equal(m.envMapIntensity, 1, 'the plant ambient\'s capture mixing replaces the 0.25 stopgap (tests/plant_ambient.test.mjs)');
  assert.match(m.customProgramCacheKey(), /-leaf/);
  const s = compile(m);
  // the transmission term sits in the directional loop only (once), after its RE_Direct
  const dirAt = s.fragmentShader.indexOf('NUM_DIR_LIGHTS > 0 ) && defined( RE_Direct )');
  const term = 'uWsLeafT * wsWrap * wsLobe';
  const at = s.fragmentShader.indexOf(term);
  assert.ok(dirAt >= 0 && at > dirAt, 'inside the directional block');
  assert.equal(s.fragmentShader.split(term).length, 2);
  assert.match(s.fragmentShader, /uniform float uWsLeafT;/);
  assert.equal(s.uniforms.uWsLeafT.value, LEAF_SHADE.transmittance.leaf);
  assert.equal(m.defines.WS_LEAF_W, '0.5'); assert.equal(m.defines.WS_LEAF_N, '6.0');
  assert.ok(s.fragmentShader.lastIndexOf('RE_Direct( directLight', at) > dirAt);
  // the shadow lookup: the world normal turned toward the sun before the directional shadow coordinates
  const v = s.vertexShader;
  assert.match(v, /uniform vec3 uWsSunDir;/);
  const flip = v.indexOf('shadowWorldNormal *= dot( shadowWorldNormal, uWsSunDir )');
  assert.ok(flip > 0 && flip < v.indexOf('vDirectionalShadowCoord[ i ] ='), 'flipped before use');
  assert.ok(s.uniforms.uWsSunDir && s.uniforms.uWsSunDir.value.isVector3);
});

test('not foliage, a lightmapped mesh, or ?leaflight=0: unchanged', () => {
  const prop = new THREE.MeshStandardMaterial({ side: THREE.DoubleSide }); prop.name = 'MI_Sign';
  const p = makeMaterial(prop, null, null, -1, probe, { id: 'p1', sh: sh9() });
  assert.ok(!('WS_TRANSLUCENT' in p.defines)); assert.equal(p.envMapIntensity, 1);
  assert.doesNotMatch(compile(p).vertexShader, /uWsSunDir/);
  const lm = { texture: { index: 0 }, coordinateScaleBias: [1, 1, 0, 0], lightmapScale: [1, 1, 1, 1], lightmapAdd: [0, 0, 0, 0] };
  const lit = makeMaterial(leafSrc('MI_Lit'), new THREE.Texture(), lm, 0, probe);
  assert.ok(!('WS_TRANSLUCENT' in lit.defines)); assert.equal(lit.envMapIntensity, 1);
  LM_OPTS.leafLight = false;
  try {
    const off = makeMaterial(leafSrc('MI_Off'), null, null, -1, probe, { id: 'o1', sh: sh9() });
    assert.ok(!('WS_TRANSLUCENT' in off.defines));
    assert.doesNotMatch(compile(off).fragmentShader, /uniform float uWsLeafT;/);
  } finally { LM_OPTS.leafLight = true; }
});

test('light through the leaf (item 3): UE\'s wrapped back face x a lobe toward the sun x a transmittance per class', () => {
  // N toward the viewer; nl = N.L, vl = V.L. Front-lit (N.L >= wrap): nothing goes through
  assert.equal(leafThrough(0.6, 0, 0.5), 0);
  // back-lit, seen from the side: the wrapped term alone = the old constant 0.35 within 0.02
  const side = leafThrough(-1, 0, LEAF_SHADE.transmittance.leaf);
  assert.ok(Math.abs(side - 0.35) < 0.02, `side ${side}`);
  // looking into the sun through the leaf: 1 + lobe
  assert.ok(Math.abs(leafThrough(-1, -1, 0.5) / side - (1 + LEAF_SHADE.lobe)) < 1e-9);
  // the lobe narrows: 30 degrees off the sun keeps less than half of its peak
  const off30 = leafThrough(-1, -Math.cos(Math.PI / 6), 0.5) - side;
  assert.ok(off30 < 0.5 * (leafThrough(-1, -1, 0.5) - side) && off30 > 0);
  // the grazing terminator gets some light (the wrap), monotone toward the back
  assert.ok(leafThrough(0, 0, 0.5) > 0 && leafThrough(0, 0, 0.5) < leafThrough(-0.5, 0, 0.5));
  assert.equal(leafClass('MI_TallGrass01'), 'grass'); assert.equal(leafClass('MI_Imp_Palm'), 'impostor'); assert.equal(leafClass('MI_TropicalPalm01_14'), 'leaf');
  const g = makeMaterial(leafSrc('MI_TallGrass01'), null, null, -1, probe, { id: 'g1', sh: sh9() });
  assert.equal(compile(g).uniforms.uWsLeafT.value, LEAF_SHADE.transmittance.grass);
});

test('per-plant variation (item 5): deterministic, bounded, centred; darkening toward the base only', () => {
  const a = leafJitter([133.61, 80.07, 248.79]), b = leafJitter([133.61, 80.07, 248.79]);
  assert.deepEqual(a, b);
  assert.notDeepEqual(leafJitter([133.62, 80.07, 248.79]), a, 'a centimetre away: another plant');
  let sh = 0, sv = 0, n = 0;
  for (let x = 0; x < 60; x++) for (let z = 0; z < 60; z++) {
    const j = leafJitter([100 + x * 0.37, 80, 200 + z * 0.41]);
    assert.ok(Math.abs(j.hue) <= LEAF_VAR.hue + 1e-12 && Math.abs(j.value - 1) <= LEAF_VAR.value + 1e-12);
    sh += j.hue; sv += j.value; n++;
  }
  assert.ok(Math.abs(sh / n) < LEAF_VAR.hue * 0.05 && Math.abs(sv / n - 1) < LEAF_VAR.value * 0.05, 'zero mean: the region colour stays');
  assert.ok(leafJitter([1, 2, 3], 0).hue === 0); assert.equal(leafJitter([1, 2, 3], 0).value, 1);   // k 0: none (-0 counts)
  assert.equal(leafAo(1), 1); assert.ok(Math.abs(leafAo(0) - (1 - LEAF_VAR.ao)) < 1e-12); assert.ok(leafAo(0.5) > leafAo(0.2));
  assert.deepEqual(leafVarOptions('0'), { on: false, k: 0 }); assert.deepEqual(leafVarOptions(null), { on: true, k: 1 });
  assert.deepEqual(leafVarOptions('2'), { on: true, k: 2 }); assert.deepEqual(leafVarOptions('x'), { on: true, k: 1 });
  // the attribute: 1 at the base, 0 at the top, once per geometry
  const geo = new THREE.BufferGeometry().setAttribute('position', new THREE.Float32BufferAttribute([0, 2, 0, 0, 4, 0, 0, 3, 0], 3));
  assert.ok(addLeafDepth(geo, THREE)); assert.ok(!addLeafDepth(geo, THREE));
  assert.deepEqual([...geo.getAttribute('wsLeafDepth').array], [255, 0, 128]);
  // wiring: foliage without a lightmap gets it; a merged mesh's copy (wsWind false) and ?leafvar=0 do not
  const m = makeMaterial(leafSrc('MI_Var'), null, null, -1, probe, { id: 'v1', sh: sh9() });
  const s = compile(m);
  assert.match(m.customProgramCacheKey(), /-lv/);
  assert.match(s.vertexShader, /attribute float wsLeafDepth;/);
  assert.ok(s.vertexShader.indexOf('wsPcg3d( uvec3( ivec3') > s.vertexShader.indexOf('#include <worldpos_vertex>'));
  assert.ok(s.fragmentShader.indexOf('vWsLeafVar.z') > s.fragmentShader.indexOf('#include <map_fragment>'));
  assert.ok(s.fragmentShader.indexOf('indirectDiffuse *= vWsLeafVar.w') > s.fragmentShader.indexOf('#include <aomap_fragment>'));
  assert.ok(s.uniforms.uWsLeafVar.value.isVector4);
  const merged = makeMaterial(leafSrc('MI_Merged', false), null, null, -1, probe, { id: 'v2', sh: sh9() });
  assert.doesNotMatch(merged.customProgramCacheKey(), /-lv/);
  LEAF_VAR_OPTS.on = false;
  try { assert.doesNotMatch(makeMaterial(leafSrc('MI_VarOff'), null, null, -1, probe, { id: 'v3', sh: sh9() }).customProgramCacheKey(), /-lv/); }
  finally { LEAF_VAR_OPTS.on = true; }
});

test('alpha-to-coverage (item 6b): foliage cut-outs with MSAA, the shadow pass keeps the alpha test', () => {
  assert.equal(a2cWanted({ param: null, antialias: true, webgpu: false }), true);
  assert.equal(a2cWanted({ param: '0', antialias: true, webgpu: false }), false);
  assert.equal(a2cWanted({ param: null, antialias: false, webgpu: false }), false);
  assert.equal(a2cWanted({ param: null, antialias: true, webgpu: true }), false);
  A2C.on = true;
  try {
    const m = makeMaterial(leafSrc('MI_A2C'), null, null, -1, probe, { id: 'a1', sh: sh9() });
    assert.equal(m.alphaToCoverage, true);
    assert.match(m.customProgramCacheKey(), /-a2c/);
    // the ramp centred on the cutoff (three's own starts at it)
    assert.match(compile(m).fragmentShader, /\( diffuseColor\.a - alphaTest \) \/ max\( fwidth\( diffuseColor\.a \), 0\.0001 \) \+ 0\.5/);
    // during the shadow map: false, so three keeps the material's alphaTest instead of its fixed 0.5
    let seen = null;
    const renderer = { shadowMap: { render() { seen = m.alphaToCoverage; } } };
    guardShadowPass(renderer); guardShadowPass(renderer);              // once
    renderer.shadowMap.render();
    assert.equal(seen, false); assert.equal(m.alphaToCoverage, true);
    const prop = new THREE.MeshStandardMaterial({ alphaTest: 0.5 }); prop.name = 'MI_Fence';
    assert.equal(makeMaterial(prop, null, null, -1, probe, { id: 'a2', sh: sh9() }).alphaToCoverage, false);
  } finally { A2C.on = false; }
});
