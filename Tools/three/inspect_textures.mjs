// node Tools/three/inspect_textures.mjs <file.glb> : texture bytes by slot, and the biggest textures (KTX2 sizes)
import { NodeIO } from '@gltf-transform/core';
import { ALL_EXTENSIONS } from '@gltf-transform/extensions';
import { listTextureSlots } from '@gltf-transform/functions';
import { MeshoptDecoder } from 'meshoptimizer';
import { EpicLightmapTextures } from './epic_lightmaps.mjs';

await MeshoptDecoder.ready;
const io = new NodeIO().registerExtensions([EpicLightmapTextures, ...ALL_EXTENSIONS])
  .registerDependencies({ 'meshopt.decoder': MeshoptDecoder });
const doc = await io.read(process.argv[2]);
const agg = {}, all = [];
for (const t of doc.getRoot().listTextures()) {
  const slot = listTextureSlots(t).join('+') || '(none)';
  const img = t.getImage();
  let dims = '';
  if (t.getMimeType() === 'image/ktx2') {
    const dv = new DataView(img.buffer, img.byteOffset);
    dims = `${dv.getUint32(20, true)}x${dv.getUint32(24, true)} ktx2 scheme ${dv.getUint32(44, true)}`;
  } else dims = t.getMimeType();
  const a = agg[slot] = agg[slot] || { n: 0, mb: 0 }; a.n++; a.mb += img.byteLength / 1e6;
  all.push([img.byteLength / 1e6, slot, t.getName(), dims]);
}
for (const [k, v] of Object.entries(agg).sort((a, b) => b[1].mb - a[1].mb)) console.log(k.padEnd(28), String(v.n).padStart(3), v.mb.toFixed(1).padStart(6), 'MB');
all.sort((a, b) => b[0] - a[0]);
console.log(all.slice(0, 10).map(b => `${b[0].toFixed(1)} MB  ${b[1]}  ${b[2]}  ${b[3]}`).join('\n'));
