// lights.js addUnbakedLights: the shadow budget (WebGL's 16 texture units per shader). Serre in its dynamic form (sun
// + 12 shadowed spots) failed to compile every lit material; only the strongest MAX_LOCAL_SHADOWS spots keep shadows.
import test from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from 'three';
import { addUnbakedLights, MAX_LOCAL_SHADOWS } from '../viewer/lights.js';

function data(nSpots) {
  const lights = [{ name: 'Sun', type: 'directional', mobility: 'movable', intensity: 5, direction: [0, -1, 0], cast_shadows: true }];
  for (let i = 0; i < nSpots; i++) {
    lights.push({ name: `Spot${i}`, type: 'spot', mobility: 'movable', intensity: 100 * (i + 1), units: 'candelas',
      position: [i, 3, 0], direction: [0, -1, 0], outer_cone: 40, inner_cone: 20, range: 10, cast_shadows: true });
  }
  return { lights };
}
const bounds = new THREE.Box3(new THREE.Vector3(-10, 0, -10), new THREE.Vector3(10, 5, 10));

test('only the strongest spots keep shadows; the sun always does', () => {
  const r = addUnbakedLights(new THREE.Scene(), new THREE.Group(), data(6), bounds);
  const lights = r.group.children.filter(o => o.isLight);
  assert.equal(lights.length, 7, 'every light is still added');
  const shadowed = lights.filter(l => l.castShadow).map(l => l.name).sort();
  assert.deepEqual(shadowed, ['Spot3', 'Spot4', 'Spot5', 'Sun'].sort());
  assert.equal(r.shadowsOff.length, 6 - MAX_LOCAL_SHADOWS);
});

test('the cap is an option (?localshadows=)', () => {
  const r = addUnbakedLights(new THREE.Scene(), new THREE.Group(), data(4), bounds, { maxLocalShadows: 0 });
  assert.deepEqual(r.group.children.filter(o => o.isLight && o.castShadow).map(l => l.name), ['Sun']);
  const r2 = addUnbakedLights(new THREE.Scene(), new THREE.Group(), data(2), bounds);
  assert.equal(r2.shadowsOff.length, 0, 'under the cap nothing changes');
});
