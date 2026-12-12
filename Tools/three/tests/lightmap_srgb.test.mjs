// node --test tests/ : the exported lightmap texels are sRGB-encoded in RGB (UE's glTF exporter), linear in alpha; the
// viewer decodes them through an sRGB texture (viewer/lightmap_decode.js LIGHTMAP_COLOR_SPACE). Pinned on numbers
// measured on Serre_GRP01 (Docs/VEGETATION.md, "Floor brightness: viewer vs UE"): the atlas HQ_Lightmap0_1 as exported
// (scene_raw.glb) and as UE's GPU samples it (refshots WEBSHIP_REFSHOTS_DUMP_TEX), and one gravel floor pixel of the
// start view rendered by UE (refshots, SSAO off: light = scene colour / base colour) at the texel the viewer samples.
import test from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from 'three';
import { decodeTexel, exportedTexel, srgbToLinear, LIGHTMAP_COLOR_SPACE } from '../viewer/lightmap_decode.js';

// [exported PNG bytes, UE texel x 255 as sampled]: rgb = the sRGB EOTF, alpha untouched (all 4.2 M texels: max 1.16 / 255)
const PAIRS = [
  [[180, 243, 226, 255], [117, 228, 194, 255]],
  [[173, 244, 233, 33], [106, 231, 207, 33]],
  [[242, 182, 182, 139], [226, 119, 120, 139]],
  [[96, 194, 243, 129], [30, 138, 228, 129]],
  [[159, 191, 93, 127], [88, 133, 28, 127]],
  [[234, 176, 135, 94], [209, 111, 62, 94]],
];

// the gravel floor's entry (EPIC_lightmap_textures + WebShip's coefficient 1), the texel under start-view pixel
// (1168, 568) in both halves, UE's shading normal there (UE frame) and the light UE rendered
const ENTRY = {
  lightmapScale: [1.51905203, 0.666863322, 0.812070012, 6.36612225], lightmapAdd: [0.976434052, 0.381916195, 0.187929928, -5.75000048],
  lightmapScale1: [0.9246834516525269, 0.5035359859466553, 0.9521081447601318, 0], lightmapAdd1: [-0.45364534854888916, 0, -0.48123395442962646, 0.2820949852466583],
};
const PNG0 = [139, 249, 249, 169], PNG1 = [187, 219, 187, 178];
const UE_NORMAL = [0.0049, 0.1359, 0.9902];
const UE_LIGHT = [0.22697, 0.20751, 0.19141];
const gltfN = [UE_NORMAL[0], UE_NORMAL[2], UE_NORMAL[1]];   // UE (X, Y, Z) -> glTF (x, y, z) = (X, Z, Y)

test('the exported RGB is the sRGB encoding of what UE samples; alpha is not encoded', () => {
  assert.equal(LIGHTMAP_COLOR_SPACE, THREE.SRGBColorSpace);
  for (const [png, ue] of PAIRS) {
    const lin = exportedTexel(png).map(v => v * 255);
    for (let c = 0; c < 4; c++) assert.ok(Math.abs(lin[c] - ue[c]) <= 1.2, `${png} -> ${lin.map(v => v.toFixed(1))} vs UE ${ue}`);
  }
  assert.equal(srgbToLinear(0), 0);
  assert.ok(Math.abs(srgbToLinear(1) - 1) < 1e-12);
});

test('decode of the exported texel through sRGB = the light UE renders (the floor 1.2-1.5x too bright before)', () => {
  const got = decodeTexel(exportedTexel(PNG0), exportedTexel(PNG1), ENTRY, gltfN).map(v => v / Math.PI);   // UE units
  UE_LIGHT.forEach((u, c) => assert.ok(Math.abs(got[c] / u - 1) < 0.02, `channel ${c}: ${got[c].toFixed(5)} vs UE ${u}`));
  // the bytes read as linear (the viewer until 2026-12-12): 1.53 / 1.20 / 1.23 x UE at this texel, the red the worst
  const asLinear = decodeTexel(PNG0.map(b => b / 255), PNG1.map(b => b / 255), ENTRY, gltfN).map(v => v / Math.PI);
  const ratio = asLinear.map((v, c) => v / UE_LIGHT[c]);
  assert.ok(ratio[0] > 1.4 && ratio[1] > 1.1 && ratio[2] > 1.1, `as linear: ${ratio.map(v => v.toFixed(3))}`);
});
