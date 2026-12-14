// node --test tests/ : the Classroom fidelity pass (Docs/PLAN_BLENDER_BAKE.md "Fidelity pass").
// 1. Instanced copies' world position. compress.mjs turns 4+ copies of a lightmapped mesh into one InstancedMesh (the
//    desks, the chairs); three places each copy with instanceMatrix between `transformed` and modelMatrix. vWsPos (the
//    box-projected probe's and SSR's shaded point) left it out, so every copy reflected as if it stood at the mesh's
//    origin: the desk tops read 0.11 stop darker compressed than raw. WS_POS_VERT applies it.
// 2. SH specular's gate reads the material's own roughness, not the one specular AA widened: the polished chair tubes
//    (authored 0.13) were widened to 0.5-1 on their thin curved geometry and took SH specular as a rough surface.
import test from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from 'three';
import { WS_POS_VERT, SH_SPEC, SH_SPEC_GLSL, shSpecOptions, shSpecWeight, shSpecProbeFactor, LM_OPTS } from '../viewer/lightmap_decode.js';
import { makeMaterial } from '../viewer/lightmap.js';

const compile = m => {
  const sh = { uniforms: {}, vertexShader: THREE.ShaderLib.physical.vertexShader, fragmentShader: THREE.ShaderLib.physical.fragmentShader };
  m.onBeforeCompile(sh); return sh;
};
// a Cycles lightmap entry with coefficient 1 (C4's layout: scale1 w 0, add1 w SH_DC)
const lm = { coordinateScaleBias: [0.5, 0.5, 0, 0], lightmapScale: [1, 1, 1, 8], lightmapAdd: [0, 0, 0, -4],
  lightmapScale1: [0.5, 0.6, 0.7, 0], lightmapAdd1: [-0.2, -0.25, -0.3, 0.282095] };
const probe = { index: 0, envMap: new THREE.Texture(), box: new THREE.Box3(new THREE.Vector3(-1, 0, -1), new THREE.Vector3(1, 3, 1)),
  position: new THREE.Vector3(0, 1.5, 0) };

test('vWsPos: an instanced copy is placed by its instanceMatrix, a plain mesh as before', () => {
  // the line three would run for each: USE_INSTANCING is three's define for an InstancedMesh
  const inst = WS_POS_VERT.split('#else')[0], plain = WS_POS_VERT.split('#else')[1];
  assert.match(inst, /#ifdef USE_INSTANCING\s+vWsPos = \( modelMatrix \* instanceMatrix \* vec4\( transformed, 1\.0 \) \)\.xyz;/);
  assert.match(plain, /vWsPos = \( modelMatrix \* vec4\( transformed, 1\.0 \) \)\.xyz;\s+#endif/);
  // the lightmapped materials write it right after three's worldpos_vertex: the per-instance lightmap entry (attributes)
  // and the per-node one (uniforms) alike
  const tex = new THREE.Texture();
  for (const entry of [lm, { ...lm, instanced: true, attrDirectional: true }]) {
    const src = new THREE.MeshStandardMaterial({ name: `fid-${entry.instanced ? 'i' : 'n'}`, roughness: 0.6 });
    const v = compile(makeMaterial(src, tex, entry, entry.instanced ? '0i' : 0, probe)).vertexShader;
    assert.ok(v.includes('#include <worldpos_vertex>' + WS_POS_VERT), entry.instanced ? 'instanced' : 'plain');
    assert.equal(v.split('vWsPos =').length, 3, 'one line per branch, nothing else writes it');
  }
  // the same arithmetic on the CPU: a desk copy 3 m along x, its top's centre, against three's own placement
  const mesh = new THREE.InstancedMesh(new THREE.PlaneGeometry(), new THREE.MeshBasicMaterial(), 2);
  mesh.setMatrixAt(1, new THREE.Matrix4().makeTranslation(3, 0.75, 0));
  mesh.position.set(0, 0, -2); mesh.updateMatrixWorld(true);
  const m = new THREE.Matrix4(); mesh.getMatrixAt(1, m);
  const p = new THREE.Vector3(0, 0, 0);
  const fixed = p.clone().applyMatrix4(m).applyMatrix4(mesh.matrixWorld), old = p.clone().applyMatrix4(mesh.matrixWorld);
  assert.deepEqual(fixed.toArray(), [3, 0.75, -2]);
  assert.ok(fixed.distanceTo(old) > 3, 'the old line put the copy at the mesh origin');
});

test('SH specular: gated on the authored roughness, the AA-widened one only with ?shspecaa=1', () => {
  const def = shSpecOptions(null);
  assert.equal(def.aa, false);
  assert.equal(SH_SPEC.aa, false);
  // polished chrome (authored 0.13, widened to 0.8 by specular AA on a thin tube): no SH light, the probe untouched
  assert.equal(shSpecWeight(0.13, 0.8, def), 0);
  assert.equal(shSpecProbeFactor(0.13, 1, def, 0.8), 1);
  // C4's gate would have taken it for a rough surface
  const aa = { ...def, aa: true };
  assert.ok(shSpecWeight(0.13, 0.8, aa) > 0.8);
  assert.ok(shSpecProbeFactor(0.13, 1, aa, 0.8) < 0.6);
  // a rough wall (authored 0.9) is unchanged by the gate's source
  assert.equal(shSpecWeight(0.9, 0.95, def), 1);
  assert.equal(shSpecWeight(0.9, 0.95, aa), 1);
  // the GLSL: roughnessFactor (three's roughnessmap_fragment: factor x map) by default, material.roughness under WS_SH_SPEC_AA
  const [aaBranch, own] = SH_SPEC_GLSL.split('#else');
  assert.match(aaBranch, /#ifdef WS_SH_SPEC_AA[\s\S]*smoothstep\( uWsShSpec\.y, uWsShSpec\.z, material\.roughness \)/);
  assert.match(own, /smoothstep\( uWsShSpec\.y, uWsShSpec\.z, roughnessFactor \)/);
  // three declares roughnessFactor before the lights: the SH specular chunk can read it
  const f = THREE.ShaderLib.physical.fragmentShader;
  assert.ok(f.indexOf('#include <roughnessmap_fragment>') < f.indexOf('#include <lights_fragment_maps>'));
  assert.match(THREE.ShaderChunk.roughnessmap_fragment, /float roughnessFactor = roughness;/);
});

test('SH specular wiring: a Cycles material compiles the gate it was asked for, in its own program', () => {
  const was = [LM_OPTS.cycles, SH_SPEC.aa];
  LM_OPTS.cycles = true;
  try {
    const tex = new THREE.Texture(), mk = (aa, name) => {
      SH_SPEC.aa = aa;
      return makeMaterial(new THREE.MeshStandardMaterial({ name, roughness: 0.6 }), tex, lm, 0, probe);
    };
    const own = mk(false, 'fid-own'), widened = mk(true, 'fid-aa');
    assert.ok('WS_SH_SPEC' in own.defines && !('WS_SH_SPEC_AA' in own.defines));
    assert.ok('WS_SH_SPEC_AA' in widened.defines);
    assert.match(own.customProgramCacheKey(), /-shs(?!aa)/);
    assert.match(widened.customProgramCacheKey(), /-shsaa/);
    assert.ok(compile(own).fragmentShader.includes('uniform vec4 uWsShSpec;'));
  } finally { [LM_OPTS.cycles, SH_SPEC.aa] = was; }
});
