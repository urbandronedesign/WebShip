// node --test tests/ : EPIC_lightmap_textures keeps WebShip's coefficient-1 fields (lightmapScale1 / lightmapAdd1,
// written by webship/gltf_scene.py add_directional_lightmaps) through a glTF-Transform read -> write, as compress.mjs
// does, and never invents them for an entry that has none.
import test from 'node:test';
import assert from 'node:assert/strict';
import { Document, NodeIO } from '@gltf-transform/core';
import { ALL_EXTENSIONS } from '@gltf-transform/extensions';
import { EpicLightmapTextures, EpicLightmap, EPIC_LIGHTMAP_TEXTURES } from '../epic_lightmaps.mjs';

// 1x1 transparent PNG: the extension needs a texture, its content doesn't matter here
const PNG = Uint8Array.from(Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==', 'base64'));
const S1 = [0.5, 0.25, 0.125, 0], A1 = [-0.25, 0.1, 0.05, 0.282095];

async function build() {
  const doc = new Document();
  const buf = doc.createBuffer();
  doc.createExtension(EpicLightmapTextures);
  const tex = doc.createTexture('HQ_Lightmap0_1').setImage(PNG).setMimeType('image/png');
  const scene = doc.createScene();
  for (const [name, coef1] of [['WithCoef1', true], ['Without', false]]) {
    const prim = doc.createPrimitive()
      .setAttribute('POSITION', doc.createAccessor().setType('VEC3').setBuffer(buf)
        .setArray(new Float32Array([0, 0, 0, 1, 0, 0, 1, 1, 0])))
      .setAttribute('TEXCOORD_1', doc.createAccessor().setType('VEC2').setBuffer(buf)
        .setArray(new Float32Array([0, 0, 1, 0, 1, 1])));
    const lm = new EpicLightmap(doc.getGraph(), name).setTexture(tex);
    lm.getTextureInfo().setTexCoord(1);
    lm.set('lightmapScale', [1, 1, 1, 16]).set('lightmapAdd', [0, 0, 0, -8]).set('coordinateScaleBias', [0.5, 0.5, 0, 0]);
    if (coef1) lm.set('lightmapScale1', S1).set('lightmapAdd1', A1);
    scene.addChild(doc.createNode(name).setMesh(doc.createMesh(name).addPrimitive(prim)).setExtension(EPIC_LIGHTMAP_TEXTURES, lm));
  }
  return doc;
}

const entries = async (io, glb) => {
  const json = (await io.binaryToJSON(glb)).json;
  const lms = json.extensions[EPIC_LIGHTMAP_TEXTURES].lightmaps;
  return Object.fromEntries(json.nodes.map(n => [n.name, lms[n.extensions[EPIC_LIGHTMAP_TEXTURES].lightmap]]));
};

test('lightmapScale1 / lightmapAdd1 survive read -> write; absent stays absent', async () => {
  const io = new NodeIO().registerExtensions([EpicLightmapTextures, ...ALL_EXTENSIONS]);
  const first = await io.writeBinary(await build());
  const again = await io.writeBinary(await io.readBinary(first));   // the round trip compress.mjs makes
  for (const glb of [first, again]) {
    const e = await entries(io, glb);
    assert.deepEqual(e.WithCoef1.lightmapScale1, S1);
    assert.deepEqual(e.WithCoef1.lightmapAdd1, A1);
    assert.deepEqual(e.WithCoef1.lightmapScale, [1, 1, 1, 16]);
    assert.ok(!('lightmapScale1' in e.Without) && !('lightmapAdd1' in e.Without), 'invented coefficient 1');
  }
});
