// node --test tests/ : texture_policy.mjs classifyTextures on a small in-memory scene.
// Two floor-like quads, A inside the play box and B outside it (glTF x / z in metres; the box is intake "zones".play,
// UE centimetres [X, Y] -> glTF (X, Y) / 100 in x / z), plus a third mesh C (outside, material "WS_Counter_Marble").
// Textures: shared (colour on A and B), a (colour of A), b (colour of B), nA / nB (normals), lm (a lightmap on node A),
// c (colour of C).
import test from 'node:test';
import assert from 'node:assert/strict';
import { Document } from '@gltf-transform/core';
import { EpicLightmapTextures, EpicLightmap } from '../epic_lightmaps.mjs';
import { classifyTextures, mipFilter, ktx2Info } from '../texture_policy.mjs';

const ZONES = { play: { min: [0, 0], max: [1000, 1000] } };          // 10 x 10 m, x / z of glTF in [0, 10]
// a PNG header with real IHDR dimensions (Texture.getSize() reads them): n x n pixels, n is the name length * 1000 unless given
const png = (n, px = n * 1000) => { const b = new Uint8Array(33), v = new DataView(b.buffer);
  b.set([137, 80, 78, 71, 13, 10, 26, 10], 0); v.setUint32(8, 13); b.set([73, 72, 68, 82], 12); v.setUint32(16, px); v.setUint32(20, px); return b; };

function scene() {
  const doc = new Document();
  const buf = doc.createBuffer();
  const tex = n => doc.createTexture(n).setMimeType('image/png').setImage(png(n.length, 64));
  const T = Object.fromEntries(['shared', 'a', 'b', 'nA', 'nB', 'c', 'lm'].map(n => [n, tex(n)]));
  const quad = (name, x, z, mat) => {
    const pos = doc.createAccessor().setType('VEC3').setBuffer(buf)
      .setArray(new Float32Array([x, 0, z, x + 1, 0, z, x + 1, 0, z + 1, x, 0, z + 1]));
    const prim = doc.createPrimitive().setAttribute('POSITION', pos).setMaterial(mat);
    return doc.createNode(name).setMesh(doc.createMesh(name).addPrimitive(prim));
  };
  const matA = doc.createMaterial('WS_Floor_A').setBaseColorTexture(T.shared).setNormalTexture(T.nA).setOcclusionTexture(T.a);
  const matB = doc.createMaterial('WS_Wall_B').setBaseColorTexture(T.shared).setNormalTexture(T.nB).setEmissiveTexture(T.b);
  const matC = doc.createMaterial('WS_Counter_Marble').setBaseColorTexture(T.c);
  const A = quad('A', 2, 2, matA), B = quad('B', 50, 50, matB), C = quad('C', 60, 60, matC);
  doc.createExtension(EpicLightmapTextures);
  const lm = new EpicLightmap(doc.getGraph(), 'lm').setTexture(T.lm);
  A.setExtension('EPIC_lightmap_textures', lm);
  doc.createScene().addChild(A).addChild(B).addChild(C);
  return { doc, T };
}
const byName = (doc, m) => Object.fromEntries([...m].map(([t, p]) => [t.getName(), p]));

test('near / far assignment, shared texture is near, lightmap is neither', () => {
  const { doc } = scene();
  const p = byName(doc, classifyTextures(doc, ZONES, {}));
  assert.equal(p.a.cls, 'colour_near');   assert.equal(p.a.mode, 'uastc');
  assert.equal(p.b.cls, 'colour_far');    assert.equal(p.b.mode, 'etc1s');
  assert.equal(p.shared.cls, 'colour_near');          // used by A (near) and B (far): near wins
  assert.equal(p.nA.cls, 'normal_near');  assert.equal(p.nB.cls, 'normal_far');
  assert.equal(p.lm.cls, 'lightmap');     assert.equal(p.lm.rdo, false); assert.equal(p.lm.cap, null);
  assert.equal(p.c.cls, 'colour_far');
});

test('uastc_near off keeps the colour maps ETC1S', () => {
  const { doc } = scene();
  const p = byName(doc, classifyTextures(doc, ZONES, { uastc_near: false }));
  assert.equal(p.a.mode, 'etc1s'); assert.equal(p.shared.mode, 'etc1s');
  assert.equal(p.nA.mode, 'uastc');                   // normals are UASTC either way
});

test('uastc_materials pins a material by glob, far or not, and gives it the near caps', () => {
  const { doc } = scene();
  doc.createMaterial('unused');
  const p = byName(doc, classifyTextures(doc, ZONES, { uastc_materials: ['ws_counter_*'], normal_cap: 256, normal_cap_near: 2048 }));
  assert.equal(p.c.cls, 'colour_pinned'); assert.equal(p.c.mode, 'uastc');
  assert.equal(p.b.cls, 'colour_far');                // not matched
});

test('normal caps per class', () => {
  const { doc } = scene();
  const p = byName(doc, classifyTextures(doc, ZONES, { normal_cap: 512, normal_cap_near: 1024 }));
  assert.equal(p.nA.cap, 1024); assert.equal(p.nB.cap, 512);
  const d = byName(doc, classifyTextures(doc, ZONES, {}));
  assert.equal(d.nA.cap, 1024); assert.equal(d.nB.cap, 1024);       // defaults
  const same = byName(doc, classifyTextures(doc, ZONES, { normal_cap: 512 }));
  assert.equal(same.nA.cap, 512);                    // normal_cap_near unset = normal_cap: no upsizing
});

test('no zones: everything far; --color uastc makes far colour UASTC', () => {
  const { doc } = scene();
  const p = byName(doc, classifyTextures(doc, null, {}, { colorFar: 'uastc' }));
  assert.equal(p.a.cls, 'colour_far'); assert.equal(p.a.mode, 'uastc');
  assert.equal(p.nA.cls, 'normal_far');
});

test('a mesh that straddles the box edge is near', () => {
  const { doc } = scene();
  const far = doc.getRoot().listNodes().find(n => n.getName() === 'B');
  far.setTranslation([-50.5, 0, -50.5]);               // B's quad now spans x/z [-0.5, 0.5]: overlaps the corner
  assert.equal(byName(doc, classifyTextures(doc, ZONES, {})).b.cls, 'colour_near');
});

test('mip_filter names, and ktx2Info reads the header', () => {
  assert.equal(mipFilter(), 'lanczos4'); assert.equal(mipFilter('Lanczos'), 'lanczos4'); assert.equal(mipFilter('mitchell'), 'mitchell');
  assert.throws(() => mipFilter('nope'));
  const h = new Uint8Array(200), dv = new DataView(h.buffer);
  dv.setUint32(20, 1024, true); dv.setUint32(24, 512, true); dv.setUint32(40, 11, true); dv.setUint32(44, 2, true);
  dv.setUint32(48, 100, true); h[100 + 12] = 166;
  assert.deepEqual(ktx2Info(h), { width: 1024, height: 512, levels: 11, scheme: 'zstd', codec: 'UASTC' });
});

test('the play zone is shrunk by play_margin_m; no margin: as is', () => {
  const { doc } = scene();
  // A's quad sits at x/z [2, 3]: inside the 10 m box, outside it once shrunk by 5 m (box [5, 5])
  assert.equal(byName(doc, classifyTextures(doc, { ...ZONES, play_margin_m: 5 }, {})).a.cls, 'colour_far');
  assert.equal(byName(doc, classifyTextures(doc, { ...ZONES, play_margin_m: 1 }, {})).a.cls, 'colour_near');
  assert.equal(byName(doc, classifyTextures(doc, ZONES, {})).a.cls, 'colour_near');
});

test('near_colour_mb: textures of the fewest near meshes, then the smallest, fall back to ETC1S', () => {
  const doc = new Document(), buf = doc.createBuffer(), sc = doc.createScene();
  const mk = (name, n, px, meshes) => {
    const tex = doc.createTexture(name).setMimeType('image/png').setImage(png(1, px));
    const mat = doc.createMaterial(name).setBaseColorTexture(tex);
    for (let i = 0; i < meshes; i++) {
      const pos = doc.createAccessor().setType('VEC3').setBuffer(buf).setArray(new Float32Array([1, 0, 1, 2, 0, 1, 2, 0, 2]));
      sc.addChild(doc.createNode(`${name}${i}`).setMesh(doc.createMesh(name + i).addPrimitive(doc.createPrimitive().setAttribute('POSITION', pos).setMaterial(mat))));
    }
  };
  mk('many', 0, 1000, 5); mk('few_big', 0, 1000, 1); mk('few_small', 0, 500, 1);      // ~1.0 MB, 1.0 MB, 0.25 MB
  const run = cfg => byName(doc, classifyTextures(doc, ZONES, cfg, { cap: 1024 }));
  let p = run({ near_colour_mb: 1.3 });                // the 5-mesh texture fits (1.0), few_big (+1.0) does not, few_small does (+0.25)
  assert.equal(p.many.mode, 'uastc'); assert.equal(p.few_big.mode, 'etc1s'); assert.equal(p.few_small.mode, 'uastc');
  assert.match(p.few_big.reason, /near_colour_mb/);
  p = run({ near_colour_mb: 1.0 });
  assert.deepEqual([p.many.mode, p.few_big.mode, p.few_small.mode], ['uastc', 'etc1s', 'etc1s']);
  p = run({ near_colour_mb: 120 });
  assert.deepEqual([p.many.mode, p.few_big.mode, p.few_small.mode], ['uastc', 'uastc', 'uastc']);
  p = run({ near_colour_mb: 0, uastc_materials: ['many'] });   // pinned are kept whatever the budget
  assert.equal(p.many.mode, 'uastc'); assert.equal(p.few_big.mode, 'etc1s');
});

test('near_colour_mb: a merged mesh (extras.wsSources) counts as the nodes it replaced', () => {
  const doc = new Document(), buf = doc.createBuffer(), sc = doc.createScene();
  const mk = (name, meshes, sources) => {
    const tex = doc.createTexture(name).setMimeType('image/png').setImage(png(1, 1000));
    const mat = doc.createMaterial(name).setBaseColorTexture(tex);
    for (let i = 0; i < meshes; i++) {
      const pos = doc.createAccessor().setType('VEC3').setBuffer(buf).setArray(new Float32Array([1, 0, 1, 2, 0, 1, 2, 0, 2]));
      const mesh = doc.createMesh(name + i).addPrimitive(doc.createPrimitive().setAttribute('POSITION', pos).setMaterial(mat));
      if (sources) mesh.setExtras({ wsSources: sources });
      sc.addChild(doc.createNode(`${name}${i}`).setMesh(mesh));
    }
  };
  mk('merged', 1, 5); mk('two', 2, 0);                 // ~1.0 MB each; room for one
  let p = byName(doc, classifyTextures(doc, ZONES, { near_colour_mb: 1.3 }, { cap: 1024 }));
  assert.equal(p.merged.mode, 'uastc'); assert.equal(p.two.mode, 'etc1s');   // 5 sources beat 2 meshes
  doc.getRoot().listMeshes()[0].setExtras({});          // unweighted: 1 mesh loses to 2
  p = byName(doc, classifyTextures(doc, ZONES, { near_colour_mb: 1.3 }, { cap: 1024 }));
  assert.equal(p.merged.mode, 'etc1s'); assert.equal(p.two.mode, 'uastc');
});

test('alpha cut-out colour (PNG base colour of a MASK material) is UASTC near or far, outside near_colour_mb', () => {
  const doc = new Document(), buf = doc.createBuffer(), sc = doc.createScene();
  const mk = (name, x, mime, alphaMode) => {
    // a JPEG: SOI, a 16-byte APP0, a baseline SOF0 of 1000 x 1000 (what Texture.getSize walks)
    const jpg = new Uint8Array([0xFF, 0xD8, 0xFF, 0xE0, 0, 16, ...new Array(14).fill(0),
      0xFF, 0xC0, 0, 17, 8, 0x03, 0xE8, 0x03, 0xE8, 3, 1, 0x22, 0, 2, 0x11, 1, 3, 0x11, 1, 0xFF, 0xD9]);
    const tex = doc.createTexture(name).setMimeType(mime).setImage(mime === 'image/jpeg' ? jpg : png(1, 1000));
    const mat = doc.createMaterial(name).setBaseColorTexture(tex).setAlphaMode(alphaMode);
    const pos = doc.createAccessor().setType('VEC3').setBuffer(buf).setArray(new Float32Array([x, 0, x, x + 1, 0, x, x + 1, 0, x + 1]));
    sc.addChild(doc.createNode(name).setMesh(doc.createMesh(name).addPrimitive(doc.createPrimitive().setAttribute('POSITION', pos).setMaterial(mat))));
  };
  mk('leafFar', 50, 'image/png', 'MASK');               // a palm card outside the play zone
  mk('leafNear', 2, 'image/png', 'MASK');
  mk('jpegMask', 60, 'image/jpeg', 'MASK');             // no alpha in the file: the exporter found a constant mask
  mk('blend', 70, 'image/png', 'BLEND');                // smooth alpha: ETC1S is fine
  mk('nearOpaque', 3, 'image/png', 'OPAQUE');
  let m = classifyTextures(doc, ZONES, { near_colour_mb: 0 }, { cap: 1024 });
  let p = byName(doc, m);
  assert.equal(p.leafFar.mode, 'uastc'); assert.equal(p.leafFar.cls, 'colour_far'); assert.equal(p.leafFar.alpha, true);
  assert.equal(p.leafNear.mode, 'uastc'); assert.equal(p.leafNear.cls, 'colour_near');
  assert.equal(p.jpegMask.mode, 'etc1s'); assert.equal(p.blend.mode, 'etc1s');
  assert.equal(p.nearOpaque.mode, 'etc1s');             // budget 0: demoted, the cut-outs are not
  assert.equal(m.alphaCount, 2); assert.ok(Math.abs(m.alphaUastcMB - 2.0) < 0.01);
  assert.equal(m.nearUastcMB, 0);                        // the cut-outs do not eat the near budget
  p = byName(doc, classifyTextures(doc, ZONES, { alpha_uastc: false }, { cap: 1024 }));
  assert.equal(p.leafFar.mode, 'etc1s'); assert.equal(p.leafNear.mode, 'uastc');   // off: back to near / far rules
});
