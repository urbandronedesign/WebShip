// node --test tests/ : glass and blended materials (viewer/transparency.js): which materials get the clear look, the pane's
// Fresnel alpha, the transparent sort (far to near by world distance, robust behind the camera), the flat-pane single pass,
// and the material wiring with and without ?glass=old.
import test from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from 'three';
import { GLASS_OPTS, isClearGlassMaterial, paneAlpha, compareTransparent, transparentSortFor, allParallel, markFlatGlass,
  GLASS_FRESNEL_GLSL } from '../viewer/transparency.js';

const near = (a, b, e = 1e-6) => assert.ok(Math.abs(a - b) < e, `${a} vs ${b}`);

test('clear glass rule: see-through, untextured, smooth; or named glass up to roughness 0.6 (not with ?glass=old)', () => {
  const m = o => ({ transparent: true, opacity: 0.2, roughness: 0, map: null, name: 'x', ...o });
  assert.ok(isClearGlassMaterial(m({})));
  assert.ok(!isClearGlassMaterial(m({ transparent: false })));
  assert.ok(!isClearGlassMaterial(m({ opacity: 0.8 })));
  assert.ok(!isClearGlassMaterial(m({ map: {} })));
  assert.ok(!isClearGlassMaterial(m({ roughness: 0.5 })), 'a rough unnamed blend: not glass');
  assert.ok(isClearGlassMaterial(m({ roughness: 0.5, name: 'MI_GlassSide', opacity: 0 })), 'Serre\'s wine glass sides');
  assert.ok(!isClearGlassMaterial(m({ roughness: 0.5, name: 'MI_GlassSide', opacity: 0 }), { old: true }), '?glass=old: the old rule');
  assert.ok(!isClearGlassMaterial(m({ roughness: 0.7, name: 'Window' })));
  assert.ok(isClearGlassMaterial(m({ roughness: 0.4, name: 'verre_fenetre' })));
  assert.ok(!isClearGlassMaterial(null));
});

test('pane alpha: the old 0.08 head-on (two faces of ior 1.5), 1 at grazing, never below the opacity', () => {
  near(paneAlpha(0, 1), 2 * 0.04 / 1.04);
  assert.ok(Math.abs(paneAlpha(0.08, 1) - 0.08) < 1e-9, 'head-on the old constant wins (0.077 < 0.08)');
  near(paneAlpha(0, 0), 1);
  assert.ok(paneAlpha(0, 0.2) > paneAlpha(0, 0.5));
  near(paneAlpha(0.6, 0.9), 0.6);
  assert.ok(paneAlpha(0, 0.1, 0.5) < paneAlpha(0, 0.1, 0), 'rough glass: a weaker grazing Fresnel');
  assert.match(GLASS_FRESNEL_GLSL, /gl_FragColor\.a = max\( gl_FragColor\.a, 2\.0 \* wsF \/ \( 1\.0 \+ wsF \) \)/);
});

test('sort: groups and renderOrder first, then far to near, then id (stable)', () => {
  const it = (id, o = {}) => ({ id, groupOrder: 0, renderOrder: 0, ...o });
  assert.ok(compareTransparent(it(1), it(2), 10, 5) < 0, 'the farther first');
  assert.ok(compareTransparent(it(1), it(2), 5, 10) > 0);
  assert.ok(compareTransparent(it(1), it(2), 5, 5) < 0, 'ties keep the id order');
  assert.ok(compareTransparent(it(1, { renderOrder: 10 }), it(2), 1, 100) > 0, 'renderOrder wins');
  assert.ok(compareTransparent(it(1, { groupOrder: -1 }), it(2), 1, 100) < 0, 'groupOrder wins');
});

test('sort on a three scene: a big pane whose centre is behind the camera sorts by its distance (three\'s NDC z did not)', () => {
  const cam = new THREE.PerspectiveCamera(75, 16 / 9, 0.05, 2000);
  cam.position.set(0, 1.6, 0); cam.lookAt(0, 1.6, -10); cam.updateMatrixWorld(true);
  const pane = (z, w, name) => { const m = new THREE.Mesh(new THREE.PlaneGeometry(w, 3), new THREE.MeshBasicMaterial({ transparent: true })); m.position.set(1, 1.5, z); m.rotation.y = Math.PI / 2; m.name = name; m.updateMatrixWorld(true); return m; };
  // a long wall pane beside the visitor, centre 3 m behind, reaching 9 m ahead; a small pane 6 m ahead
  const wall = pane(3, 24, 'wall'), small = pane(-6, 1, 'small');
  const items = [wall, small].map((o, i) => ({ id: i, object: o, geometry: o.geometry, groupOrder: 0, renderOrder: 0 }));
  const sorted = [...items].sort(transparentSortFor(cam, THREE)).map(i => i.object.name);
  assert.deepEqual(sorted, ['small', 'wall'], 'distance: the small pane 6 m away first, the wall (centre 3.2 m away) after');
  // three's key: the bounding-sphere centre in NDC z; behind the camera w < 0 flips it
  const pv = new THREE.Matrix4().multiplyMatrices(cam.projectionMatrix, cam.matrixWorldInverse);
  const z = o => new THREE.Vector3().setFromMatrixPosition(o.matrixWorld).applyMatrix4(pv).z;
  assert.ok(z(wall) > 1, `three's NDC z of the wall's centre is past the far plane (${z(wall).toFixed(2)}): drawn first, under the small pane`);
});

test('flat panes: parallel normals (either way) are flat, a bent mesh is not; markFlatGlass flags per mesh', () => {
  assert.ok(allParallel([0, 0, 1, 0, 0, 1, 0, 0, -1]));
  assert.ok(allParallel([0, 0, 127, 0, 0, 127, 0, 0, 127]), 'quantized normals');
  assert.ok(!allParallel([0, 0, 1, 0, 1, 0]));
  assert.ok(!allParallel([]));
  const glass = new THREE.MeshStandardMaterial({ transparent: true, opacity: 0.2, roughness: 0, name: 'glass' });
  const flat = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), glass);
  const box = new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1), glass);
  const wall = new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1), new THREE.MeshStandardMaterial());
  const r = markFlatGlass([{ mesh: flat, src: glass }, { mesh: box, src: glass }, { mesh: wall, src: wall.material }, { mesh: flat, src: glass }]);
  assert.deepEqual(r, { flat: 1, other: 1 });
  const drawn = new THREE.MeshStandardMaterial(); drawn.userData.wsGlass = true;
  flat.onBeforeRender(null, null, null, flat.geometry, drawn, null); assert.equal(drawn.forceSinglePass, true);
  box.onBeforeRender(null, null, null, box.geometry, drawn, null); assert.equal(drawn.forceSinglePass, false, 'shared material, per mesh');
});

test('wiring: clear glass is double-sided with the Fresnel alpha; ?glass=old is single-sided with the constant', async () => {
  const { makeMaterial } = await import('../viewer/lightmap.js');
  const compile = m => {
    const sh = { uniforms: {}, vertexShader: THREE.ShaderLib.physical.vertexShader, fragmentShader: THREE.ShaderLib.physical.fragmentShader };
    m.onBeforeCompile(sh); return sh;
  };
  const src = n => new THREE.MeshStandardMaterial({ transparent: true, opacity: 0.25, roughness: 0, name: n });
  const now = makeMaterial(src('g_now'), null, null, -1, null);
  assert.equal(now.side, THREE.DoubleSide); assert.equal(now.opacity, 0.08); assert.equal(now.depthWrite, false);
  assert.ok('WS_GLASS_FRESNEL' in now.defines); assert.match(now.customProgramCacheKey(), /-gf/);
  assert.ok(compile(now).fragmentShader.includes(GLASS_FRESNEL_GLSL));
  GLASS_OPTS.old = true;
  try {
    const old = makeMaterial(src('g_old'), null, null, -1, null);
    assert.equal(old.side, THREE.FrontSide); assert.equal(old.opacity, 0.08);
    assert.ok(!('WS_GLASS_FRESNEL' in (old.defines || {}))); assert.doesNotMatch(old.customProgramCacheKey(), /-gf/);
    assert.ok(!compile(old).fragmentShader.includes('wsF'));
  } finally { GLASS_OPTS.old = false; }
  const wall = makeMaterial(new THREE.MeshStandardMaterial({ name: 'wall_gf' }), null, null, -1, null);
  assert.ok(!('WS_GLASS_FRESNEL' in (wall.defines || {})), 'not glass: untouched');
});
