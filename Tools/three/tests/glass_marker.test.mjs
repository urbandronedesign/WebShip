// node --test tests/ : the export's glass marker (extras.webship_glass v1, Docs/UE_TO_WEBXR.md section 9) in the viewer
// (viewer/transparency.js glassMarker / glassRule / markerGlass / markerAlpha, lightmap.js makeMaterial, glass.js) and
// through compress.mjs (glTF-Transform dedup + write / read). The precedence rule: a material WITH the marker is drawn
// from the marker alone (no heuristic, no double application of doubleSided); WITHOUT it, exactly as before.
import test from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from 'three';
import { Document, NodeIO } from '@gltf-transform/core';
import { ALL_EXTENSIONS, KHRMaterialsIOR } from '@gltf-transform/extensions';
import { dedup } from '@gltf-transform/functions';
import { GLASS_OPTS, glassMarker, glassRule, markerGlass, markerAlpha, paneAlpha, isClearGlassMaterial, markFlatGlass,
  GLASS_FRESNEL_GLSL, GLASS_MARKER_GLSL } from '../viewer/transparency.js';
import { isGlass } from '../viewer/glass.js';

const near = (a, b, e = 1e-6) => assert.ok(Math.abs(a - b) < e, `${a} vs ${b}`);
// what Serre's export carries (the greenhouse film, a wine glass side, the pool water)
const FILM = { v: 1, thin: true, double_sided: true, ior: 1.5, tint: [1, 1, 1], opacity: 0.42, fresnel: 1, roughness: 0, specular: 1 };
const SIDE = { v: 1, thin: true, double_sided: false, ior: 1.5, tint: [0.0974, 0.3698, 0], opacity: 0.05, fresnel: 1, roughness: 1, specular: 1 };
const WATER = { v: 1, thin: true, double_sided: false, ior: 1.5, tint: [0.0883, 0.1412, 0.3177], opacity: 0.3, fresnel: 1, roughness: 1, specular: 0.5 };
// a glTF material as GLTFLoader makes it: KHR_materials_ior -> physical, doubleSided -> side, extras -> userData
const loaded = (name, marker, o = {}) => {
  const m = new THREE.MeshPhysicalMaterial({ name, transparent: true, depthWrite: false, color: 0x000000, metalness: 0,
    opacity: marker ? marker.opacity : 0.25, roughness: 0, side: marker && marker.double_sided ? THREE.DoubleSide : THREE.FrontSide, ...o });
  if (marker) m.userData.webship_glass = marker;
  return m;
};
const compile = m => {
  const sh = { uniforms: {}, vertexShader: THREE.ShaderLib.physical.vertexShader, fragmentShader: THREE.ShaderLib.physical.fragmentShader };
  m.onBeforeCompile(sh); return sh;
};

test('marker: read and cleaned; absent, unversioned or not an object -> null; bad values fall back', () => {
  assert.equal(glassMarker(null), null);
  assert.equal(glassMarker(loaded('x', null)), null);
  const m = loaded('x', null); m.userData.webship_glass = { opacity: 0.3 }; assert.equal(glassMarker(m), null, 'no version');
  m.userData.webship_glass = 'yes'; assert.equal(glassMarker(m), null);
  const k = glassMarker(loaded('plastic_serre6', FILM));
  assert.deepEqual(k, { v: 1, ior: 1.5, tint: [1, 1, 1], doubleSided: true, opacity: 0.42, fresnel: 1, specular: 1, response: null });
  const bad = loaded('b', { v: 2, opacity: 'x', fresnel: 7, ior: 0.5, tint: [1, 2], specular: -1 }, { opacity: 0.2, side: THREE.DoubleSide });
  assert.deepEqual(glassMarker(bad), { v: 2, ior: 1.5, tint: [1, 1, 1], doubleSided: true, opacity: 0.2, fresnel: 1, specular: 0, response: null },
    'a later version is read by its v1 keys; bad ones: the material\'s own or the defaults (clamped)');
});

test('precedence: the marker decides alone; without it the heuristics, unchanged; ?glassmarker=0 and ?glass=old ignore it', () => {
  // pool water: roughness 1, not named glass -> the heuristics refuse it; the marker says glass
  const water = loaded('WaterPoolMaterial', WATER, { roughness: 1 });
  assert.equal(isClearGlassMaterial(water), false);
  assert.equal(glassRule(water), 'marker');
  // an opaque-looking or textured marker material is still the marker's (no opacity / texture / roughness threshold)
  assert.equal(glassRule(loaded('g', { ...FILM, opacity: 0.9 }, { opacity: 0.9, map: new THREE.Texture() })), 'marker');
  // absent: exactly isClearGlassMaterial
  for (const o of [{}, { roughness: 0.5 }, { roughness: 0.5, name: 'MI_GlassSide' }, { opacity: 0.8 }]) {
    const m = loaded(o.name || 'x', null, o);
    assert.equal(glassRule(m), isClearGlassMaterial(m) ? 'heuristic' : null);
  }
  assert.equal(glassRule(water, { marker: false }), null, '?glassmarker=0: the heuristics (water is not their glass)');
  assert.equal(glassRule(loaded('plastic_serre6', FILM), { marker: false }), 'heuristic');
  assert.equal(glassRule(loaded('plastic_serre6', FILM), { old: true }), 'heuristic', '?glass=old: the viewer as before');
});

test('marker alpha: UE\'s lerp(opacity, 1, Fresnel x fresnel), no thin-pane floor added on top', () => {
  near(markerAlpha(0.05, 1), 0.05, 1e-12);
  assert.ok(paneAlpha(0.05, 1) > 0.07, 'the heuristic floor (2F / (1 + F)) is what the marker path does NOT add');
  near(markerAlpha(0.42, 0), 1);
  near(markerAlpha(0.42, -1), 0.42, 1e-12);
  near(markerAlpha(0.3, 0.5, 0), 0.3, 1e-12);
  near(markerAlpha(0.2, 0.5, 0.5), 0.2 + 0.8 * 0.5 * 0.5 ** 5);
  assert.match(GLASS_MARKER_GLSL, /mix\( gl_FragColor\.a, 1\.0, uWsGlassFresnel \* pow\( 1\.0 - wsNdv, 5\.0 \) \)/);
  assert.match(GLASS_MARKER_GLSL, /gl_FragColor\.rgb \*= gl_FragColor\.a;/, 'UE\'s blend: the light weighed by the alpha');
  // F0 = UE's 0.08 x Specular at the marker's ior
  near(markerGlass(glassMarker(loaded('f', FILM))).specularScale, 2);
  near(markerGlass(glassMarker(loaded('w', WATER))).f0, 0.04);
  near(markerGlass(glassMarker(loaded('w', WATER))).specularScale, 1);
});

test('wiring: a marked pane takes the marker\'s values, one draw when double-sided, its own Fresnel only', async () => {
  const { makeMaterial } = await import('../viewer/lightmap.js');
  const film = makeMaterial(loaded('plastic_serre6', FILM), null, null, -1, null);
  assert.equal(film.side, THREE.DoubleSide); assert.equal(film.forceSinglePass, true, 'one sheet: two-sided in one draw, never two');
  near(film.opacity, 0.42, 1e-9); assert.notEqual(film.opacity, 0.08, 'no 0.08 cap');
  assert.equal(film.metalness, 0); assert.deepEqual(film.color.toArray(), [0, 0, 0]);
  near(film.specularColor.r, 2); assert.equal(film.ior, 1.5);
  assert.ok('WS_GLASS_MARKER' in film.defines); assert.ok(!('WS_GLASS_FRESNEL' in film.defines), 'the heuristic Fresnel never on top');
  assert.match(film.customProgramCacheKey(), /-gm/); assert.doesNotMatch(film.customProgramCacheKey(), /-gf/);
  const sh = compile(film);
  assert.ok(sh.fragmentShader.includes(GLASS_MARKER_GLSL)); assert.ok(!sh.fragmentShader.includes('wsF'));
  assert.equal(sh.uniforms.uWsGlassFresnel.value, 1);
  // a one-sided marked material (a slab, a glass with its own back faces) stays one-sided
  const side = makeMaterial(loaded('MI_GlassSide', SIDE, { roughness: 0.498 }), null, null, -1, null);
  assert.equal(side.side, THREE.FrontSide);
  near(side.roughness, 0.498, 1e-9, 'roughnessFactor, not the marker\'s pre-map scalar 1.0');
  near(side.opacity, 0.05, 1e-9);
  // fresnel 0: the flat opacity
  const flat = makeMaterial(loaded('flat', { ...FILM, fresnel: 0 }), null, null, -1, null);
  assert.equal(compile(flat).uniforms.uWsGlassFresnel.value, 0);
  // the pool water is drawn as the marker's glass: black, 0.3, roughness 1 (no SSR: the shader skips it above 0.6)
  const water = makeMaterial(loaded('WaterPoolMaterial', WATER, { roughness: 1 }), null, null, -1, null);
  assert.ok(water.userData.wsGlass && water.userData.wsGlassMarker); near(water.opacity, 0.3, 1e-9); assert.equal(water.roughness, 1);
  assert.equal(water.side, THREE.FrontSide); near(water.specularColor.r, 1);
});

test('no marker: the heuristic look exactly as before (0.08 cap, double-sided, two passes unless flat, the thin-pane Fresnel)', async () => {
  const { makeMaterial } = await import('../viewer/lightmap.js');
  const m = makeMaterial(loaded('plastic_serre6_old', null, { opacity: 0.42, metalness: 1, color: 0xffffff }), null, null, -1, null);
  assert.equal(m.opacity, 0.08); assert.equal(m.side, THREE.DoubleSide); assert.equal(m.forceSinglePass, false);
  assert.ok('WS_GLASS_FRESNEL' in m.defines); assert.ok(!('WS_GLASS_MARKER' in m.defines)); assert.ok(!m.userData.wsGlassMarker);
  assert.ok(compile(m).fragmentShader.includes(GLASS_FRESNEL_GLSL));
  near(m.specularColor.r, 1);
  // ?glassmarker=0: a marked material drawn by the heuristics, as the viewer before the marker
  GLASS_OPTS.marker = false;
  try {
    const h = makeMaterial(loaded('plastic_serre6_h', FILM), null, null, -1, null);
    assert.equal(h.opacity, 0.08); assert.ok('WS_GLASS_FRESNEL' in h.defines); assert.ok(!h.userData.wsGlassMarker);
  } finally { GLASS_OPTS.marker = true; }
});

test('flat-pane pass: marked glass is not the flatness test\'s, and a mesh hook never overrides its single pass', () => {
  const film = loaded('film', FILM), heur = loaded('glass', null);
  const bent = new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1), film);           // a bent single sheet (Serre's roof)
  assert.deepEqual(markFlatGlass([{ mesh: bent, src: film }]), { flat: 0, other: 0 });
  assert.equal(bent.onBeforeRender, THREE.Object3D.prototype.onBeforeRender, 'no hook on a marked-only mesh');
  // a mesh with a heuristic slot AND a marked slot: the hook leaves the marked material alone
  const both = new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1), [heur, film]);
  assert.deepEqual(markFlatGlass([{ mesh: both, src: heur }, { mesh: both, src: film }]), { flat: 0, other: 1 });
  const drawnM = new THREE.MeshStandardMaterial(); drawnM.userData.wsGlass = true; drawnM.userData.wsGlassMarker = { fresnel: 1 }; drawnM.forceSinglePass = true;
  const drawnH = new THREE.MeshStandardMaterial(); drawnH.userData.wsGlass = true;
  both.onBeforeRender(null, null, null, both.geometry, drawnM, null); assert.equal(drawnM.forceSinglePass, true);
  both.onBeforeRender(null, null, null, both.geometry, drawnH, null); assert.equal(drawnH.forceSinglePass, false);
});

test('Glass tab: a marked material counts as glass even before the viewer made it', () => {
  assert.ok(isGlass(loaded('w', WATER)));
  assert.ok(!isGlass(loaded('x', null)));
});

test('compress: the marker and KHR_materials_ior survive dedup and the write; materials differing only in the marker stay apart', async () => {
  const doc = new Document();
  const ior = doc.createExtension(KHRMaterialsIOR);
  const mk = (name, marker) => {
    const m = doc.createMaterial(name).setAlphaMode('BLEND').setBaseColorFactor([0, 0, 0, 0.42]).setMetallicFactor(0).setRoughnessFactor(0)
      .setDoubleSided(true).setExtension('KHR_materials_ior', ior.createIOR().setIOR(1.5));
    if (marker) m.setExtras({ webship_glass: marker });
    return m;
  };
  const a = mk('plastic_serre6', FILM), a2 = mk('plastic_serre6', FILM), b = mk('plastic_serre6', { ...FILM, opacity: 0.05 }), c = mk('plastic_serre6', null);
  const buf = doc.createBuffer(), sc = doc.createScene();
  for (const m of [a, a2, b, c]) {
    const prim = doc.createPrimitive().setMaterial(m).setAttribute('POSITION',
      doc.createAccessor().setBuffer(buf).setType('VEC3').setArray(new Float32Array([0, 0, 0, 1, 0, 0, 0, 0, 1])));
    sc.addChild(doc.createNode().setMesh(doc.createMesh().addPrimitive(prim)));
  }
  await doc.transform(dedup());
  const mats = doc.getRoot().listMaterials();
  assert.equal(mats.length, 3, 'the two identical copies merged; another opacity in the marker and no marker kept apart');
  const io = new NodeIO().registerExtensions(ALL_EXTENSIONS);
  const { json } = await io.writeJSON(doc);
  const out = json.materials.map(m => [m.extras && m.extras.webship_glass ? m.extras.webship_glass.opacity : null, m.extensions.KHR_materials_ior.ior, m.doubleSided]);
  assert.deepEqual(out.map(String).sort(), [[0.05, 1.5, true], [0.42, 1.5, true], [null, 1.5, true]].map(String).sort());
  assert.deepEqual(json.materials.find(m => m.extras && m.extras.webship_glass && m.extras.webship_glass.opacity === 0.42).extras.webship_glass, FILM);
});
