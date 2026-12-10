// UE Lightmass lightmaps + local reflection probes for three.js's WebGPURenderer (node materials; GTAO / SSGI / SSR).
// Same decode as lightmap.js (GetLightMapColorHQ, Directionality 0.6, x PI), in TSL:
//  - setupLightMap() returns the decoded irradiance (IrradianceNode -> indirect diffuse, so screen-space AO and
//    SSGI's AO multiply it like any ambient term);
//  - envNode = the probe's cube (PMREM'd by pmremTexture), box-projected; with a lightmap the environment is used
//    for reflections only (its diffuse part would add to the lightmap).
// Use: applyEpicLightmaps(gltf, makeNodeMaterial) (lightmap.js), then assignMaterials(..., makeNodeMaterial).
import { MeshStandardNodeMaterial, EnvironmentNode, IrradianceNode, Vector4 } from 'three/webgpu';
import { texture, uv, uniform, vec2, vec3, exp2, max, min, normalize, pmremTexture, reflectVector, positionWorld, Fn,
  attribute } from 'three/tsl';

class SpecularOnlyEnvironmentNode extends EnvironmentNode {
  setup(builder) {
    const ctx = builder.context;
    const saved = ctx.iblIrradiance;
    ctx.iblIrradiance = vec3(0).toVar();     // the env's irradiance goes to a dead variable
    const r = super.setup(builder);
    ctx.iblIrradiance = saved;
    return r;
  }
}

// direction from the capture point to where the reflection ray leaves the probe box (world space)
const boxProject = Fn(([dir, boxMin, boxMax, capturePos]) => {
  const d = normalize(dir).toVar();
  const tFar = max(boxMax.sub(positionWorld).div(d), boxMin.sub(positionWorld).div(d)).toVar();
  const t = min(tFar.x, min(tFar.y, tFar.z));
  return positionWorld.add(d.mul(t)).sub(capturePos);
});

export class LightmappedMaterial extends MeshStandardNodeMaterial {
  static get type() { return 'LightmappedMaterial'; }

  constructor(source, lmTexture, lm, probe) {
    super();
    for (const key in source) {              // the renderer's own conversion does the same (NodeLibrary.fromMaterial)
      if (key === 'uuid' || key === 'id' || key === 'type' || key === 'version') continue;
      try { this[key] = source[key]; } catch (e) { /* read-only */ }
    }
    this.lmTexture = lmTexture;
    if (lmTexture) {
      this.lmChannel = lm.texture.texCoord || 0;
      // instanced lightmapped copies (compress.mjs): the entry is per instance (lightmap.js renames the attributes)
      this.lmScaleBias = lm.instanced ? attribute('wsLmSB', 'vec4') : uniform(new Vector4(...lm.coordinateScaleBias));
      this.lmScale = lm.instanced ? attribute('wsLmScale', 'vec4') : uniform(new Vector4(...lm.lightmapScale));
      this.lmAdd = lm.instanced ? attribute('wsLmAdd', 'vec4') : uniform(new Vector4(...lm.lightmapAdd));
    }
    if (probe) {
      const dir = boxProject(reflectVector, uniform(probe.box.min.clone()), uniform(probe.box.max.clone()),
                             uniform(probe.position.clone()));
      this.envNode = pmremTexture(probe.cubeTexture, dir);
      this.envMapIntensity = 1;
    }
  }

  setupLightMap() {
    if (!this.lmTexture) return null;
    const sb = this.lmScaleBias, sc = this.lmScale, ad = this.lmAdd;
    const uv0 = uv(this.lmChannel).mul(sb.xy).add(sb.zw).mul(vec2(1, 0.5));
    const lm0 = texture(this.lmTexture, uv0);
    const lm1 = texture(this.lmTexture, uv0.add(vec2(0, 0.5)));
    const logL = lm0.a.add(lm1.a.mul(1 / 255)).sub(0.5 / 255).mul(sc.w).add(ad.w);
    const uvw = lm0.rgb.mul(lm0.rgb).mul(sc.xyz).add(ad.xyz);
    const L = max(exp2(logL).sub(0.01858136), 0);
    return new IrradianceNode(uvw.mul(L).mul(0.6 * Math.PI));
  }

  setupEnvironment(builder) {
    const env = super.setupEnvironment(builder);
    if (!env || !this.lmTexture) return env;  // no lightmap: the environment is the ambient light too
    return new SpecularOnlyEnvironmentNode(env.envNode);
  }
}

const cache = new Map();
export function makeNodeMaterial(src, tex, lm, lmIndex, probe) {
  const key = `${src.uuid}/${lmIndex}/${probe ? probe.index : -1}`;
  if (!cache.has(key)) cache.set(key, new LightmappedMaterial(src, tex, lm, probe));
  return cache.get(key);
}
