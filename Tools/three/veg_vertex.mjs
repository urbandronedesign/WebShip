// The plants' per-vertex sky occlusion into scene.glb (Docs/PLAN_BLENDER_BAKE.md X2; export-all step `vegvolume`, after
// Blender's veg_volume.py baked it on this scene.glb's own plant meshes). Per primitive a new attribute _WS_VEGAO
// (VEC2, UNSIGNED_BYTE normalized, stride 4: the sky's visibility through the plant's own leaves on the front and the
// back of the face), in the order of the primitive's own vertices, so compress.mjs carries it like any attribute and
// the viewer (vegetation.js, GLTFLoader: _ws_vegao) darkens a crown's inside below the irradiance volume's cell.
//   node veg_vertex.mjs <three dir> <work dir>      (work dir: vertex_ao.json + vertex_ao.bin, Blender's output)
// Idempotent: a primitive that has the attribute already gets its bytes replaced (same count) or a new accessor.
// Refuses when scene.glb is not the one Blender read (a vertex count differs). Prints WEBSHIP_VEGVERTEX PASS|FAIL.
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { parseGlb, rebuildGlb } from './denoise_lightmaps.mjs';

export const ATTR = '_WS_VEGAO';

// the attribute's bytes for `count` vertices from Blender's (front, back) pairs: stride 4 (glTF's vertex alignment)
export function strided(pairs, count) {
  const out = Buffer.alloc(count * 4);
  for (let i = 0; i < count; i++) { out[4 * i] = pairs[2 * i]; out[4 * i + 1] = pairs[2 * i + 1]; }
  return out;
}

// patch json / bin: rows [{mesh, primitive, count, offset}], data (Buffer of pairs). -> { json, bin, added, replaced }
export function inject(json, bin, rows, data) {
  const replace = new Map();
  const tail = [];
  let end = json.buffers[0].byteLength, added = 0, replaced = 0;
  for (const r of rows) {
    const prim = json.meshes[r.mesh] && json.meshes[r.mesh].primitives[r.primitive];
    if (!prim) throw new Error(`mesh ${r.mesh} primitive ${r.primitive} not in scene.glb`);
    const pos = json.accessors[prim.attributes.POSITION];
    if (pos.count !== r.count) throw new Error(`mesh ${r.mesh} primitive ${r.primitive}: ${pos.count} vertices, the bake read ${r.count}`);
    const bytes = strided(data.subarray(r.offset, r.offset + 2 * r.count), r.count);
    const have = prim.attributes[ATTR];
    if (have !== undefined && json.accessors[have].count === r.count) {
      replace.set(json.accessors[have].bufferView, bytes);
      replaced++;
      continue;
    }
    const pad = (16 - (end % 16)) % 16;
    if (pad) { tail.push(Buffer.alloc(pad)); end += pad; }
    json.bufferViews.push({ buffer: 0, byteOffset: end, byteLength: bytes.length, byteStride: 4, target: 34962 });
    json.accessors.push({ bufferView: json.bufferViews.length - 1, componentType: 5121, normalized: true, count: r.count, type: 'VEC2' });
    prim.attributes[ATTR] = json.accessors.length - 1;
    tail.push(bytes);
    end += bytes.length;
    added++;
  }
  let b = Buffer.concat([bin.subarray(0, json.buffers[0].byteLength), ...tail]);
  json.buffers[0].byteLength = b.length;
  return { json, bin: b, replace, added, replaced };
}

if (process.argv[1] && import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href) {
  const [three, work] = process.argv.slice(2);
  try {
    if (!three || !work) throw new Error('usage: node veg_vertex.mjs <three dir> <work dir>');
    const meta = JSON.parse(fs.readFileSync(path.join(work, 'vertex_ao.json'), 'utf8'));
    const data = fs.readFileSync(path.join(work, meta.file || 'vertex_ao.bin'));
    const glb = path.join(three, 'scene.glb');
    const { json, bin } = parseGlb(fs.readFileSync(glb));
    const r = inject(json, bin, meta.rows, data);
    const out = rebuildGlb(r.json, r.bin, r.replace);
    fs.writeFileSync(glb, out);
    const n = meta.rows.reduce((s, x) => s + x.count, 0);
    console.log(`WEBSHIP_VEGVERTEX PASS ${meta.rows.length} primitives, ${n} vertices (${r.added} added, ${r.replaced} replaced), ` +
      `scene.glb ${(out.length / 1048576).toFixed(1)} MB`);
  } catch (e) {
    console.log(`WEBSHIP_VEGVERTEX FAIL ${e.message}`);
    process.exit(1);
  }
}
