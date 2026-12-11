// Particle effects, headless (viewer/particles.js pure parts): the type library against the catalog, effects.json
// parsing (a real export as a fixture), the budget by distance, the LOD state machine, the jet trajectory, the yaw,
// and the systems built without WebGL (no atlas off-DOM). What they look like is checked in the viewer.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import * as THREE from 'three';
import {
  TYPES, SUBS, MOTIONS, maxFor, parseEffects, weatherFromParam, applyYaw, forwardOf, jetPoint, jetLanding, arcVelocity,
  distributeBudget, createLod, lodCount, flicker, ambientFromSH, spriteRect, SPRITES, buildEffect, createParticles, G,
} from '../viewer/particles.js';

const catalog = JSON.parse(readFileSync(new URL('../../../Plugins/WebShip/Templates/Particles/catalog.json', import.meta.url), 'utf-8'));

// a real effects.json (Serre_GRP01, two Twinmotion waterfalls), the "audio" list stripped
const SERRE = `{
  "frame": "gltf-metres",
  "effects": [
    { "type": "waterfall", "name": "Waterfall", "position": [130.1779, 84.1106, 260.3542], "rotation_yaw": -58.593,
      "scale": 1.0, "params": { "size_m": 2.5, "rate": 900, "speed": 4.0, "colour": [0.85, 0.92, 1.0], "light": null,
      "sprite": "water_stream_a" }, "niagara_present": false },
    { "type": "waterfall", "name": "Waterfall", "position": [132.2756, 84.1441, 260.2359], "rotation_yaw": -58.593,
      "scale": 1.0, "params": { "size_m": 2.5, "rate": 900, "speed": 4.0, "colour": [0.85, 0.92, 1.0], "light": null,
      "sprite": "water_stream_a" }, "niagara_present": false }
  ]
}`;

test('type library: every catalog type has an entry, defaults and Quest max equal to its plain entry', () => {
  const types = new Set(catalog.entries.map(e => e.type));
  assert.deepEqual([...types].sort(), Object.keys(TYPES).sort());
  for (const type of types) {
    const e = catalog.entries.find(x => x.type === type && !x.match.card);
    assert.deepEqual(TYPES[type].defaults, e.defaults, type);
    assert.equal(TYPES[type].quest, e.quest.max_particles, type);
    assert.equal(maxFor(type, true), e.quest.max_particles);
    assert.equal(maxFor(type, false), 2 * e.quest.max_particles);
    assert.ok(MOTIONS.includes(TYPES[type].motion), type);
    assert.ok(SPRITES.includes(TYPES[type].sprite), type);
    assert.equal(!!TYPES[type].sceneWide, !!e.match.scene_wide, type);
  }
  for (const s of Object.values(SUBS)) assert.ok(MOTIONS.includes(s.motion) && SPRITES.includes(s.sprite));
  assert.equal(maxFor('nope', true), 0);
});

test('parseEffects: the Serre export, plus bad entries dropped and defaults filled', () => {
  const s = parseEffects(JSON.parse(SERRE));
  assert.equal(s.length, 2);
  assert.deepEqual(s[0], { type: 'waterfall', name: 'Waterfall', position: [130.1779, 84.1106, 260.3542], yaw: -58.593,
                           scale: 1, params: { size_m: 2.5, rate: 900, speed: 4.0, colour: [0.85, 0.92, 1.0], light: null,
                                               sprite: 'water_stream_a' } });
  const t = parseEffects({ effects: [
    { type: 'fire', position: [0, 1, 0] },                                       // no params: the defaults
    { type: 'fire', position: [0, 1, 0], params: { size_m: 0.22, light: null } }, // the file's own win, null light kept
    { type: 'lava', position: [0, 0, 0] },                                        // unknown type
    { type: 'smoke', position: [0, NaN, 0] },                                     // bad position
    { type: 'smoke', position: [1, 2, 3], scale: -1, rotation_yaw: 'x', params: { size_m: 0, colour: [1] } },
    null,
  ] });
  assert.equal(t.length, 3);
  assert.deepEqual(t[0].params, TYPES.fire.defaults);
  assert.equal(t[1].params.size_m, 0.22);
  assert.equal(t[1].params.light, null);
  assert.equal(t[1].params.speed, TYPES.fire.defaults.speed);
  assert.equal(t[2].scale, 1);
  assert.equal(t[2].yaw, 0);
  assert.equal(t[2].params.size_m, TYPES.smoke.defaults.size_m);
  assert.deepEqual(t[2].params.colour, TYPES.smoke.defaults.colour);
  assert.deepEqual(parseEffects(null), []);
  assert.deepEqual(parseEffects({ effects: 'x' }), []);
  assert.deepEqual(weatherFromParam('rain,snow,fire,0').map(e => e.type), ['rain', 'snow']);
  assert.deepEqual(weatherFromParam(null), []);
});

test('yaw: right-handed about +Y, the same rotation as the mesh rotation.y', () => {
  for (const deg of [0, 30, 90, -58.593, 180, 271]) {
    const e = new THREE.Euler(0, deg * Math.PI / 180, 0);
    for (const v of [[1, 0, 0], [0, 0, 1], [0.3, 2, -0.7]]) {
      const a = applyYaw(v, deg), b = new THREE.Vector3(...v).applyEuler(e);
      assert.ok(Math.abs(a[0] - b.x) < 1e-12 && Math.abs(a[1] - b.y) < 1e-12 && Math.abs(a[2] - b.z) < 1e-12, `${deg} ${v}`);
    }
  }
  // +90: forward (+X) turns to -Z; effects.py negates UE's yaw, so a UE yaw of +90 (forward to UE +Y = glTF +Z) is -90 here
  assert.deepEqual(forwardOf(90).map(c => Math.round(c * 1e9) / 1e9), [0, 0, -1]);
  assert.deepEqual(forwardOf(-90).map(c => Math.round(c * 1e9) / 1e9), [0, 0, 1]);
});

test('water jet: the trajectory lands size_m below the nozzle, at the landing time', () => {
  for (const [speed, pitch, drop] of [[6, 50, 1.2], [5, 75, 1.5], [3, 0, 2], [4, -20, 0.5]]) {
    const vel = arcVelocity(speed, pitch);
    assert.ok(Math.abs(Math.hypot(...vel) - speed) < 1e-9);
    const o = [1, 2, 3], { t, point } = jetLanding(o, vel, drop);
    assert.ok(t > 0);
    assert.ok(Math.abs(point[1] - (o[1] - drop)) < 1e-9, `${speed} ${pitch} ${drop}: y ${point[1]}`);
    assert.deepEqual(point, jetPoint(o, vel, t));
    assert.ok(Math.abs(point[0] - (o[0] + vel[0] * t)) < 1e-9 && point[2] === o[2]);      // straight ahead (+X)
  }
  // a drop of 0 with an upward launch: back at the nozzle height after 2 vy / g
  const v = arcVelocity(5, 90);
  assert.ok(Math.abs(jetLanding([0, 0, 0], v, 0).t - 2 * 5 / G) < 1e-9);
  // fountain arcs: evenly around +Y, all the same pitch
  const arcs = [0, 1, 2, 3, 4, 5].map(k => arcVelocity(5, 75, k, 6));
  for (const a of arcs) assert.ok(Math.abs(a[1] - 5 * Math.sin(75 * Math.PI / 180)) < 1e-9);
  const sum = arcs.reduce((s, a) => [s[0] + a[0], s[1] + a[2]], [0, 0]);
  assert.ok(Math.hypot(...sum) < 1e-9);
});

test('distributeBudget: the sum stays under the cap, farther gets less, near gets its max when there is room', () => {
  const max = 240;
  const items = [0, 5, 15, 30, 60, 120].map(distance => ({ max, distance }));
  const roomy = distributeBudget(items, 1e6);
  assert.equal(roomy[0], max);
  assert.equal(roomy[1], max);                       // within 10 m: everything
  for (let i = 1; i < roomy.length; i++) assert.ok(roomy[i] <= roomy[i - 1]);
  assert.ok(roomy[5] < roomy[2]);
  for (const cap of [100, 333, 500, 1000]) {
    const n = distributeBudget(items, cap);
    assert.ok(n.reduce((a, b) => a + b, 0) <= cap, `cap ${cap}`);
    for (let i = 1; i < n.length; i++) assert.ok(n[i] <= n[i - 1], `cap ${cap}: ${n}`);
    assert.ok(n.every(c => Number.isInteger(c) && c >= 0));
  }
  // the real defaults: 4000 on Quest across 40 fires near and far
  const fires = Array.from({ length: 40 }, (_, i) => ({ max: maxFor('fire', true), distance: i * 3 }));
  assert.ok(distributeBudget(fires, 4000).reduce((a, b) => a + b, 0) <= 4000);
  assert.deepEqual(distributeBudget([], 10), []);
});

test('LOD: full / half / sleep at 40 and 80 m, with a 2 m hysteresis; scene-wide never sleeps', () => {
  const lod = createLod();
  const seq = [[10, 'full'], [41, 'full'], [42.5, 'half'], [39, 'half'], [37, 'full'], [79, 'half'], [81, 'half'],
               [83, 'sleep'], [79, 'sleep'], [77, 'half'], [200, 'sleep'], [5, 'full']];
  for (const [d, want] of seq) assert.equal(lod.step(d), want, `at ${d} m`);
  assert.equal(createLod().step(60), 'half');                   // the first step takes the plain state
  assert.equal(createLod().step(100), 'sleep');
  const wide = createLod({ sceneWide: true });
  assert.equal(wide.step(500), 'full');
  assert.deepEqual([lodCount(101, 'full'), lodCount(101, 'half'), lodCount(101, 'sleep')], [101, 51, 0]);
});

test('flicker, the ambient from SH, the sprite rects', () => {
  for (let t = 0; t < 2; t += 0.013) {
    const f = flicker(t, 0.35, 1.3);
    assert.ok(f >= 0.65 - 1e-9 && f <= 1 + 1e-9);
  }
  assert.equal(flicker(0.4, 0), 1);
  // a uniform environment of radiance L: E(up) = PI L, so the ambient is 0.8 L
  const sh = new THREE.SphericalHarmonics3();
  sh.coefficients[0].set(1, 0.5, 0.25).multiplyScalar(1 / 0.282095);    // L = (1, 0.5, 0.25) everywhere
  const a = ambientFromSH(sh);
  assert.ok(Math.abs(a.x - 0.8) < 1e-5 && Math.abs(a.y - 0.4) < 1e-5 && Math.abs(a.z - 0.2) < 1e-5, `${a.toArray()}`);
  const rects = SPRITES.map(spriteRect);
  for (const [x, y, w, h] of rects) assert.ok(x >= 0 && y >= 0 && x + w <= 1 && y + h <= 1 && w > 0 && h > 0);
  assert.ok(rects[0][1] > 0.5 && rects[4][1] < 0.5);               // first row = the canvas top = uv v high (flipY)
});

test('buildEffect off-DOM: counts, yaw on the mesh, splash at the landing point, no atlas', () => {
  const [wf] = parseEffects(JSON.parse(SERRE));
  const sys = buildEffect(wf, 800);
  assert.equal(sys.length, 2);                                       // the falling band + the mist
  assert.equal(sys.reduce((a, s) => a + s.n, 0), 800);
  assert.equal(sys[0].mesh.geometry.instanceCount, 640);
  assert.ok(Math.abs(sys[0].mesh.rotation.y - wf.yaw * Math.PI / 180) < 1e-12);
  assert.deepEqual(sys[0].mesh.position.toArray(), wf.position);
  assert.ok(!('USE_ATLAS' in sys[0].mesh.material.defines));
  assert.ok('MOTION_FALL' in sys[0].mesh.material.defines);
  // every lifetime is the landing time size_m below the lip
  const life = sys[0].mesh.geometry.getAttribute('aTime'), vel = sys[0].mesh.geometry.getAttribute('aVel');
  for (let i = 0; i < 20; i++) {
    const v = [vel.getX(i), vel.getY(i), vel.getZ(i)];
    assert.ok(Math.abs(jetPoint([0, 0, 0], v, life.getY(i))[1] + 2.5) < 1e-4);
  }
  // a water jet: the splash sits where the arc lands, in world space once the mesh's yaw is applied
  const [jet] = parseEffects({ effects: [{ type: 'water_jet', position: [10, 5, -3], rotation_yaw: 30 }] });
  const js = buildEffect(jet, 500);
  assert.equal(js.length, 2);
  const o = js[1].mesh.geometry.getAttribute('aOrigin');
  const local = [o.getX(0), o.getY(0), o.getZ(0)];
  assert.ok(Math.abs(local[1] + jet.params.size_m) < 1e-4);         // the ground = emitter height - size_m
  assert.ok(local[0] > 2);                                           // thrown forward (+X local)
  js[1].mesh.updateMatrixWorld(true);
  const world = new THREE.Vector3(...local).applyMatrix4(js[1].mesh.matrixWorld);
  const want = applyYaw(local, 30).map((c, i) => c + jet.position[i]);
  assert.ok(world.distanceTo(new THREE.Vector3(...want)) < 1e-4);
  // every type builds
  for (const type of Object.keys(TYPES)) {
    const [e] = parseEffects({ effects: [{ type, position: [0, 0, 0] }] });
    const s = buildEffect(e, maxFor(type, true));
    assert.equal(s.reduce((a, x) => a + x.n, 0), maxFor(type, true), type);
    assert.equal(s[0].mesh.frustumCulled, !TYPES[type].sceneWide, type);
  }
});

test('createParticles: ?fx=0, no renderer or WebGPU, a missing file -> null', async () => {
  assert.equal(await createParticles({ fx: '0' }), null);
  assert.equal(await createParticles({ renderer: { isWebGPURenderer: true } }), null);
  const saved = globalThis.fetch;
  globalThis.fetch = async () => ({ ok: false });
  try {
    const camera = new THREE.PerspectiveCamera();
    assert.equal(await createParticles({ scene: new THREE.Scene(), renderer: {}, camera }), null);
    // the Serre file: 2 waterfalls on a Quest, the budget split by distance (camera 2 m and 60 m from them)
    globalThis.fetch = async () => ({ ok: true, json: async () => JSON.parse(SERRE) });
    camera.position.set(131, 84, 262);
    const scene = new THREE.Scene();
    const p = await createParticles({ scene, renderer: { toneMappingExposure: 2 }, camera, isVR: true });
    assert.equal(p.systems.length, 4);
    assert.equal(p.lights.length, 0);
    assert.equal(p.byType.waterfall, 800);                              // 2 m away: the whole Quest max (400) each
    p.update(1 / 72);
    assert.ok(p.systems.every(s => s.mesh.visible && s.mesh.material.uniforms.uTime.value > 0));
    camera.position.set(131, 84, 200);                                   // 60 m: half the count
    p.update(1 / 72);
    assert.equal(p.systems[0].mesh.geometry.instanceCount, Math.ceil(p.systems[0].n / 2));
    camera.position.set(131, 84, 100);                                   // 160 m: asleep
    p.update(1 / 72);
    assert.ok(p.systems.every(s => !s.mesh.visible));
    p.dispose();
    assert.equal(scene.children.length, 0);
    // fires on a desktop: at most 8 lights, flickering; ?fx=snow adds the weather
    globalThis.fetch = async () => ({ ok: true, json: async () => ({ effects: Array.from({ length: 10 }, (_, i) => ({ type: 'fire', position: [i, 0, 0] })) }) });
    camera.position.set(0, 1.6, 0);
    const q = await createParticles({ scene, renderer: { toneMappingExposure: 1 }, camera, fx: 'snow' });
    assert.equal(q.lights.length, 8);
    assert.ok(q.byType.snow > 0 && q.byType.fire > 0);
    q.update(0.05);
    assert.ok(q.lights.every(L => L.light.intensity > 0 && L.light.intensity <= 40));
    assert.ok(Math.max(...q.lights.map(L => L.light.position.x)) <= 7);     // the 8 nearest of 10
    q.dispose();
  } finally { globalThis.fetch = saved; }
});
