// node --test tests/ : foliage lighting under the shadowed baked sun (viewer/lightmap.js LEAF_GLSL / LEAF_SHADOW_GLSL /
// LEAF_SPEC, Docs/VEGETATION.md): which materials count as foliage, the shader wiring, and what stays untouched.
import test from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from 'three';
import { isFoliage } from '../viewer/wind.js';
import { makeMaterial, setUnlitSun, LM_OPTS } from '../viewer/lightmap.js';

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
  assert.equal(m.envMapIntensity, LM_OPTS.leafSpec);
  assert.match(m.customProgramCacheKey(), /-leaf/);
  const s = compile(m);
  // the transmission term sits in the directional loop only (once), after its RE_Direct
  const dirAt = s.fragmentShader.indexOf('NUM_DIR_LIGHTS > 0 ) && defined( RE_Direct )');
  const at = s.fragmentShader.indexOf('saturate( - dot( geometryNormal, directLight.direction ) )');
  assert.ok(dirAt >= 0 && at > dirAt, 'inside the directional block');
  assert.equal(s.fragmentShader.split('saturate( - dot( geometryNormal, directLight.direction ) )').length, 2);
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
    assert.doesNotMatch(compile(off).fragmentShader, /directLight\.direction \) \) \) \*/);
  } finally { LM_OPTS.leafLight = true; }
});
