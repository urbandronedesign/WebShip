// node --test tests/ : Docs/PLAN_BLENDER_BAKE.md L5 in the viewer: Blender's probes (reflections.js loadBlenderProbes,
// useBaked, downsampleEquirect, autoProbes' `covered`), the parallax box in the materials, the SSR roughness range on
// surfaces whose probe is a Cycles panorama (ssr.js), and the region scorer (score_regions.mjs).
import test from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from 'three';
import { loadProbes, loadBlenderProbes, useBaked, downsampleEquirect, autoProbes } from '../viewer/reflections.js';
import { ssrDefines, SSR_ROUGH, SSR_ROUGH_BAKED, ssrRoughParam, roughFade } from '../viewer/ssr.js';
import { readRegions, scoreImage, lumaPlanes, table, median, rectIndices } from '../score_regions.mjs';

const BP = {
  version: 1, source: 'blender', placement: { placement: 'auto' },
  probes: [
    { name: 'auto_room0_0', source: 'auto', type: 'box', position: [1, 1.5, 2], min: [0, 0, 0], max: [4, 3, 4],
      parallax: { min: [-2, 0, -1], max: [8, 3, 6] },
      baked: { hdr: 'probes_blender/00_a.hdr', hdr_quest: 'probes_blender/00_a_q.hdr' } },
    { name: 'authored', source: 'authored', type: 'box', position: [10, 1.5, 2], min: [8, 0, 0], max: [12, 3, 4],
      parallax: { min: [8, 0, 0], max: [12, 3, 4] } },
  ],
};

test('loadBlenderProbes: influence box, parallax box, the tier\'s panorama, indices after `first`', () => {
  const d = loadBlenderProbes(BP, { first: 0 });
  assert.equal(d.length, 2);
  assert.deepEqual(d[0].box.max.toArray(), [4, 3, 4]);
  assert.deepEqual(d[0].parallax.min.toArray(), [-2, 0, -1]);
  assert.equal(d[0].source, 'blender');
  assert.equal(d[0].baked.url, 'probes_blender/00_a.hdr');
  assert.equal(d[1].baked, undefined, 'no panorama: captured live');
  const q = loadBlenderProbes(BP, { quest: true, first: 3 });
  assert.equal(q[0].baked.url, 'probes_blender/00_a_q.hdr');
  assert.equal(q[0].index, 3);
  assert.equal(loadBlenderProbes(BP, { mode: 'place' })[0].baked, undefined, '?bprobes=place: placement only');
  // UE's probes.json without a parallax: the influence box is the parallax box (unchanged behaviour)
  const ue = loadProbes({ probes: [{ name: 's', type: 'sphere', position: [0, 0, 0], radius: 2 }] });
  assert.equal(ue[0].parallax, ue[0].box);
});

test('useBaked: the panorama for the lighting it was baked under, live capture for any other scenario', () => {
  const p = { bakedTex: {}, bakedScenario: null };
  assert.equal(useBaked(p, null), true);
  assert.equal(useBaked(p, 'night'), false);
  assert.equal(useBaked({ bakedTex: {}, bakedScenario: 'night' }, 'night'), true);
  assert.equal(useBaked({}, null), false);
});

test('downsampleEquirect: box filter of a half-float panorama, mean preserved', () => {
  const W = 8, H = 4, data = new Uint16Array(W * H * 4);
  for (let i = 0; i < W * H; i++) {
    data[4 * i] = THREE.DataUtils.toHalfFloat(i % 2 ? 4 : 0);
    data[4 * i + 1] = THREE.DataUtils.toHalfFloat(1);
    data[4 * i + 2] = THREE.DataUtils.toHalfFloat(2);
    data[4 * i + 3] = THREE.DataUtils.toHalfFloat(1);
  }
  const tex = new THREE.DataTexture(data, W, H, THREE.RGBAFormat, THREE.HalfFloatType);
  tex.flipY = true;
  const d = downsampleEquirect(tex, 4, 2);
  assert.equal(d.image.width, 4);
  assert.equal(d.type, THREE.HalfFloatType);
  assert.equal(d.flipY, true);
  for (let i = 0; i < 8; i++) {
    assert.ok(Math.abs(THREE.DataUtils.fromHalfFloat(d.image.data[4 * i]) - 2) < 1e-3);
    assert.ok(Math.abs(THREE.DataUtils.fromHalfFloat(d.image.data[4 * i + 2]) - 2) < 1e-3);
  }
});

test('autoProbes: no grid probe where a Blender probe\'s influence box already reaches', () => {
  // a 12 x 12 m floor: 2 m cells at most 36 probes
  const g = new THREE.PlaneGeometry(12, 12, 12, 12).rotateX(-Math.PI / 2).translate(6, 0, 6);
  const walkable = new THREE.Mesh(g);
  walkable.updateMatrixWorld();
  const all = autoProbes(walkable, null, { cell: 2, maxProbes: 100 });
  const covered = [new THREE.Box3(new THREE.Vector3(0, -1, 0), new THREE.Vector3(6, 4, 12))];
  const some = autoProbes(walkable, null, { cell: 2, maxProbes: 100, covered });
  assert.equal(all.length, 36);
  assert.equal(some.length, 18);
  assert.ok(some.every(p => p.position.x > 6));
});

test('ssr: surfaces reflecting a Cycles panorama march only near-mirrors', () => {
  const d = ssrDefines(false), b = ssrDefines(false, SSR_ROUGH_BAKED);
  assert.equal(Number(d.WS_SSR_R0), SSR_ROUGH[0]);
  assert.equal(Number(d.WS_SSR_R1), SSR_ROUGH[1]);
  assert.equal(Number(b.WS_SSR_R1), SSR_ROUGH_BAKED[1]);
  assert.ok(SSR_ROUGH_BAKED[1] < SSR_ROUGH[1]);
  assert.equal(roughFade(0.3, SSR_ROUGH_BAKED), 0);
  assert.equal(roughFade(0.3), 1);
  assert.deepEqual(ssrRoughParam('0.3,0.6'), [0.3, 0.6]);
  assert.deepEqual(ssrRoughParam(null), SSR_ROUGH_BAKED);
  assert.deepEqual(ssrRoughParam('0.5,0.2'), SSR_ROUGH_BAKED, 'r1 must be above r0');
});

test('makeMaterial: the box projection uses the parallax box; SSR\'s baked range on a panorama probe', async () => {
  const { makeMaterial } = await import('../viewer/lightmap.js');
  const { SSR_OPTS } = await import('../viewer/ssr.js');
  const compile = m => {
    const sh = { uniforms: {}, vertexShader: THREE.ShaderLib.physical.vertexShader, fragmentShader: THREE.ShaderLib.physical.fragmentShader };
    m.onBeforeCompile(sh); return sh;
  };
  const [p] = loadBlenderProbes(BP);
  p.envMap = new THREE.Texture();
  const tex = new THREE.Texture(), lm = { texture: { index: 0 }, coordinateScaleBias: [1, 1, 0, 0], lightmapScale: [1, 1, 1, 1], lightmapAdd: [0, 0, 0, 0] };
  const s = compile(makeMaterial(new THREE.MeshStandardMaterial(), tex, lm, 0, p));
  assert.deepEqual(s.uniforms.uProbeMin.value.toArray(), [-2, 0, -1]);
  assert.deepEqual(s.uniforms.uProbeMax.value.toArray(), [8, 3, 6]);
  const was = SSR_OPTS.on;
  SSR_OPTS.on = true;
  try {
    p.bakedInUse = true;
    const mb = makeMaterial(new THREE.MeshStandardMaterial(), tex, lm, 1, p);
    assert.equal(Number(mb.defines.WS_SSR_R1), SSR_ROUGH_BAKED[1]);
    p.bakedInUse = false;
    const ml = makeMaterial(new THREE.MeshStandardMaterial(), tex, lm, 2, p);
    assert.equal(Number(ml.defines.WS_SSR_R1), SSR_ROUGH[1]);
  } finally { SSR_OPTS.on = was; }
});

// ---- the region scorer
function img(w, h, f) {
  const d = new Uint8Array(w * h * 3);
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) { const v = f(x, y); d.set([v, v, v], 3 * (y * w + x)); }
  return lumaPlanes(d, w, h, 3);
}
test('score_regions: identical = SSIM 1 / 0 stops; half the light = -1 stop; regions and crops', () => {
  const W = 64, H = 48;
  const spec = readRegions({ size: [W, H], regions: { left: [[0, 0, 32, 48]], two: [[0, 0, 8, 8], [40, 40, 64, 48]] }, crops: { c: [16, 16, 48, 40] } });
  const pat = (x, y) => 60 + ((x * 7 + y * 13) % 120);
  const ref = img(W, H, pat);
  const same = scoreImage(ref, img(W, H, pat), spec);
  assert.equal(same.ssim, 1); assert.equal(same.stops, 0);
  assert.equal(same.regions.left.ssim, 1); assert.equal(same.crops.c.ssim, 1);
  // half the display-linear light: sRGB-encoded value v -> enc(dec(v) / 2)
  const dec = v => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
  const enc = x => (x <= 0.0031308 ? 12.92 * x : 1.055 * x ** (1 / 2.4) - 0.055);
  const half = scoreImage(ref, img(W, H, (x, y) => Math.round(255 * enc(dec(pat(x, y) / 255) / 2))), spec);
  assert.ok(Math.abs(half.stops + 1) < 0.03, `stops ${half.stops}`);
  assert.ok(Math.abs(half.regions.two.stops + 1) < 0.05);
  assert.ok(half.ssim < 1);
  const t = table({ shots: { a: same, b: half }, ratios: {} });
  assert.match(t, /\| a \| 0 \/ 1 \|/);
  assert.throws(() => readRegions({ regions: { bad: [[5, 5, 1, 1]] } }));
  assert.equal(median([3, 1, 2]), 2);
  assert.equal(rectIndices([[0, 0, 2, 2]], 4, 4).length, 4);
});

test('autoProbes: a cell holding only a strip of floor along a wall gets its probe over that floor, not at the cell centre', () => {
  // a 1 m strip of floor at x 0..1 in a 4 m cell: the centre (x 2) is past the wall, out of the building (Vol3's bedroom
  // mirror reflected such a probe's capture of the sky backdrop: a blue-grey panel)
  const g = new THREE.PlaneGeometry(1, 4, 2, 8).rotateX(-Math.PI / 2).translate(0.5, 0, 2);
  const walkable = new THREE.Mesh(g);
  walkable.updateMatrixWorld();
  const [p] = autoProbes(walkable, null, { cell: 4, maxProbes: 10 });
  assert.ok(p, 'one probe');
  assert.ok(p.position.x >= 0 && p.position.x <= 1, `over the strip: x ${p.position.x}`);
  assert.ok(Math.abs(p.position.y - 1.2) < 1e-6);
  // a cell with floor under its centre keeps the centre (the kitchen's and living room's probes: moving them to a
  // triangle centre turned their metals' reflections 1.4 to 2.8 stops darker)
  const full = new THREE.Mesh(new THREE.PlaneGeometry(4, 4, 1, 1).rotateX(-Math.PI / 2).translate(2, 0, 2));
  full.updateMatrixWorld();
  const [q] = autoProbes(full, null, { cell: 4, maxProbes: 10 });
  assert.ok(Math.abs(q.position.x - 2) < 1e-6 && Math.abs(q.position.z - 2) < 1e-6, `at the centre: ${q.position.toArray()}`);
});
