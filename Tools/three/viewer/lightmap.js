// UE Lightmass lightmaps in three.js (WebGLRenderer): decodes glTF extension EPIC_lightmap_textures (UE glTF
// exporter, bExportLightmaps). Per node: { lightmap: i } -> root lightmaps[i] = { texture {index, texCoord},
// lightmapScale, lightmapAdd, coordinateScaleBias }. The texture is UE's HQ lightmap: top half coefficient 0, bottom
// half coefficient 1. Decode = GetLightMapColorHQ (Engine/Shaders/Private/LightmapCommon.ush) without the directional
// term (Directionality 0.6, as UE does when it's off; the exporter only writes coefficient 0's scale/add).
// UE: diffuse = albedo * lightmap; three: diffuse = irradiance * albedo / PI, hence * PI.
// Reflections: an optional local probe per material (reflections.js): its PMREM cube as envMap, box-projected
// (parallax-corrected) in the probe's box; the environment's diffuse part is dropped (the lightmap has it).
import * as THREE from 'three';

const DECODE = /* glsl */`
		vec2 lmUv0 = ( vLightMapUv * uLmScaleBias.xy + uLmScaleBias.zw ) * vec2( 1.0, 0.5 );
		vec4 lm0 = texture2D( lightMap, lmUv0 );
		vec4 lm1 = texture2D( lightMap, lmUv0 + vec2( 0.0, 0.5 ) );
		float lmLogL = lm0.w + lm1.w * ( 1.0 / 255.0 ) - ( 0.5 / 255.0 );
		lmLogL = lmLogL * uLmScale.w + uLmAdd.w;
		vec3 lmUVW = lm0.rgb * lm0.rgb * uLmScale.rgb + uLmAdd.rgb;
		float lmL = max( exp2( lmLogL ) - 0.01858136, 0.0 );
		vec3 lightMapIrradiance = lmL * 0.6 * lmUVW * PI * lightMapIntensity;
`;

// box projection: intersect the reflection ray from the shaded point with the probe box, look up the direction
// from the capture point to that hit (world space)
const BOX_PROJECT = /* glsl */`
			reflectVec = transformDirectionByInverseViewMatrix( reflectVec, viewMatrix );
			#ifdef WS_BOX_PROBE
				vec3 bpDir = normalize( reflectVec );
				vec3 bpMax = ( uProbeMax - vWsPos ) / bpDir;
				vec3 bpMin = ( uProbeMin - vWsPos ) / bpDir;
				vec3 bpFar = max( bpMax, bpMin );
				float bpT = min( min( bpFar.x, bpFar.y ), bpFar.z );
				reflectVec = vWsPos + bpDir * bpT - uProbePos;
			#endif
`;

function patchedChunks() {
  let maps = THREE.ShaderChunk.lights_fragment_maps;
  const sample = /vec4 lightMapTexel = texture2D\( lightMap, vLightMapUv \);\s*vec3 lightMapIrradiance = lightMapTexel\.rgb \* lightMapIntensity;/;
  if (!sample.test(maps)) throw new Error('three.js lights_fragment_maps changed: update lightmap.js');
  maps = maps.replace(sample, DECODE);
  maps = maps.replace('iblIrradiance += getIBLIrradiance( geometryNormal );', '');   // lightmap = the indirect light
  let env = THREE.ShaderChunk.envmap_physical_pars_fragment;
  const line = 'reflectVec = transformDirectionByInverseViewMatrix( reflectVec, viewMatrix );';
  if (env.split(line).length !== 2) throw new Error('three.js envmap_physical_pars_fragment changed: update lightmap.js');
  env = env.replace(line, BOX_PROJECT);             // getIBLRadiance (the anisotropic variant isn't used here)
  return { maps, env };
}
let CHUNKS = null;

const materialCache = new Map();

// a lightmapped (and optionally probe-reflected) copy of a glTF material; tex/lm may be null (probe only)
export function makeMaterial(src, tex, lm, lmIndex, probe) {
  const key = `${src.uuid}/${lmIndex}/${probe ? probe.index : -1}`;
  if (materialCache.has(key)) return materialCache.get(key);
  CHUNKS = CHUNKS || patchedChunks();
  const c = src.clone();
  const u = {};
  if (tex) {
    c.lightMap = tex;
    c.lightMapIntensity = 1;
    Object.assign(u, {
      uLmScaleBias: { value: new THREE.Vector4(...lm.coordinateScaleBias) },
      uLmScale: { value: new THREE.Vector4(...lm.lightmapScale) },
      uLmAdd: { value: new THREE.Vector4(...lm.lightmapAdd) },
    });
  }
  if (probe) {
    c.envMap = probe.envMap;
    c.envMapIntensity = 1;
    Object.assign(u, {
      uProbeMin: { value: probe.box.min.clone() }, uProbeMax: { value: probe.box.max.clone() },
      uProbePos: { value: probe.position.clone() },
    });
    c.defines = Object.assign({}, c.defines, { WS_BOX_PROBE: '' });
  }
  c.onBeforeCompile = shader => {
    Object.assign(shader.uniforms, u);
    shader.vertexShader = shader.vertexShader
      .replace('#include <common>', '#include <common>\nvarying vec3 vWsPos;')
      .replace('#include <worldpos_vertex>', '#include <worldpos_vertex>\nvWsPos = ( modelMatrix * vec4( transformed, 1.0 ) ).xyz;');
    shader.fragmentShader = shader.fragmentShader
      .replace('#include <common>', '#include <common>\nvarying vec3 vWsPos;\nuniform vec4 uLmScaleBias;\nuniform vec4 uLmScale;\nuniform vec4 uLmAdd;\nuniform vec3 uProbeMin;\nuniform vec3 uProbeMax;\nuniform vec3 uProbePos;')
      .replace('#include <envmap_physical_pars_fragment>', CHUNKS.env)
      // without a lightmap the environment's diffuse part is the only ambient light: keep it
      .replace('#include <lights_fragment_maps>', tex ? CHUNKS.maps : '#include <lights_fragment_maps>');
  };
  c.customProgramCacheKey = () => 'ws-lightmap' + (tex ? '-lm' : '') + (probe ? '-box' : '');
  materialCache.set(key, c);
  return c;
}

// returns { lit, skipped, entries }: entries = every standard-material slot, so reflections.js can reassign
// materials once its probes are captured (assignMaterials)
export async function applyEpicLightmaps(gltf, make = makeMaterial) {
  const parser = gltf.parser, json = parser.json;
  const ext = (json.extensions && json.extensions.EPIC_lightmap_textures) || { lightmaps: [] };
  const nodeObject = new Map();
  for (const [obj, assoc] of parser.associations) {
    if (obj && obj.isObject3D && assoc && assoc.nodes !== undefined) nodeObject.set(assoc.nodes, obj);
  }
  const textures = new Map();
  const getTexture = async (idx, channel) => {
    if (!textures.has(idx)) {
      textures.set(idx, parser.getDependency('texture', idx).then(t => {
        t = t.clone();                       // shared textures stay untouched (color space, channel)
        t.colorSpace = THREE.NoColorSpace;
        t.channel = channel;
        t.needsUpdate = true;
        return t;
      }));
    }
    return textures.get(idx);
  };

  const entries = [];
  const lmOfMesh = new Map();
  for (let n = 0; n < json.nodes.length; n++) {
    const e = json.nodes[n].extensions && json.nodes[n].extensions.EPIC_lightmap_textures;
    const obj = nodeObject.get(n);
    if (!e || !obj) continue;
    const lm = ext.lightmaps[e.lightmap];
    if (!lm) continue;
    const tex = await getTexture(lm.texture.index, lm.texture.texCoord || 0);
    // the node's own primitives: the node object itself, or its mesh children that aren't other nodes
    const meshes = obj.isMesh ? [obj] : obj.children.filter(c => c.isMesh && !(parser.associations.get(c) || {}).nodes);
    for (const mesh of meshes) lmOfMesh.set(mesh, { tex, lm, lmIndex: e.lightmap });
  }
  let lit = 0, skipped = 0;
  gltf.scene.traverse(mesh => {
    if (!mesh.isMesh) return;
    const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
    const l = lmOfMesh.get(mesh);
    mats.forEach((m, slot) => {
      if (!m || !m.isMeshStandardMaterial) { if (l) skipped++; return; }
      entries.push({ mesh, slot, src: m, tex: l ? l.tex : null, lm: l ? l.lm : null, lmIndex: l ? l.lmIndex : -1 });
      if (l) lit++; else skipped++;
    });
  });
  assignMaterials(entries, () => null, make);
  return { lit, skipped, entries };
}

export function assignMaterials(entries, probeFor, make) {
  for (const e of entries) {
    const mat = make(e.src, e.tex, e.lm, e.lmIndex, probeFor(e.mesh));
    if (Array.isArray(e.mesh.material)) e.mesh.material[e.slot] = mat; else e.mesh.material = mat;
  }
}
