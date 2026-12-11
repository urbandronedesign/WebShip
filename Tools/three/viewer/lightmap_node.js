// UE Lightmass lightmaps + local reflection probes for three.js's WebGPURenderer (node materials; GTAO / SSGI / SSR).
// Same decode as lightmap.js (GetLightMapColorHQ, lightmap_decode.js: directional where the export has coefficient 1's
// scale / add, else Directionality 0.6; x PI), in TSL:
//  - setupLightMap() returns the decoded irradiance (IrradianceNode -> indirect diffuse, so screen-space AO and
//    SSGI's AO multiply it like any ambient term); without a lightmap, with irr (probes.js), the probes' SH at this
//    mesh instead of the probe cube's diffuse;
//  - envNode = the probe's cube (PMREM'd by pmremTexture), box-projected; with a lightmap the environment is used
//    for reflections only (its diffuse part would add to the lightmap).
// Use: applyEpicLightmaps(gltf, makeNodeMaterial) (lightmap.js), then assignMaterials(..., makeNodeMaterial).
import { MeshStandardNodeMaterial, EnvironmentNode, IrradianceNode, Vector4 } from 'three/webgpu';
import { texture, uv, uniform, vec2, vec3, vec4, exp2, max, min, dot, normalize, pmremTexture, reflectVector, positionWorld,
  Fn, attribute, normalWorld, uniformArray, getShIrradianceAt, normalView, positionViewDirection, roughness, saturate, pow, float } from 'three/tsl';
import { LOG_BLACK_POINT, DIRECTIONALITY_OFF, hasDirectional, coef1, LM_OPTS, SPEC_OCC, specOccUniforms } from './lightmap_decode.js';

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

// specular occlusion (lightmap_decode.js SPEC_OCC_GLSL, the same expression): shared uniforms, kept current by
// setSpecOcclusion; `irradiance` = the diffuse indirect node of the material
const soRef = uniform(specOccUniforms().ref), soK = uniform(specOccUniforms().k);
SPEC_OCC.listeners.add(({ k, ref }) => { soRef.value = ref; soK.value = k; });
const specOcc = irradiance => {
  const ao = saturate(dot(irradiance, vec3(0.2126, 0.7152, 0.0722)).div(soRef));
  const ndv = saturate(dot(normalView, positionViewDirection));
  const so = saturate(pow(ao.add(ndv), exp2(roughness.mul(-16).sub(1))).sub(1).add(ao));
  return saturate(float(1).sub(soK.mul(float(1).sub(so))));
};

// direction from the capture point to where the reflection ray leaves the probe box (world space)
const boxProject = Fn(([dir, boxMin, boxMax, capturePos]) => {
  const d = normalize(dir).toVar();
  const tFar = max(boxMax.sub(positionWorld).div(d), boxMin.sub(positionWorld).div(d)).toVar();
  const t = min(tFar.x, min(tFar.y, tFar.z));
  return positionWorld.add(d.mul(t)).sub(capturePos);
});

export class LightmappedMaterial extends MeshStandardNodeMaterial {
  static get type() { return 'LightmappedMaterial'; }

  constructor(source, lmTexture, lm, probe, irr = null) {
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
      if (!lm.instanced && LM_OPTS.directional && hasDirectional(lm)) {
        const { scale, add } = coef1(lm);
        this.lmScale1 = uniform(new Vector4(...scale));
        this.lmAdd1 = uniform(new Vector4(...add));
      }
    }
    // normalWorld in the fragment stage = the shading normal (normal map applied)
    if (!lmTexture && irr) this.irrSh = uniformArray(irr.sh);
    if (probe) {
      const dir = boxProject(reflectVector, uniform(probe.box.min.clone()), uniform(probe.box.max.clone()),
                             uniform(probe.position.clone()));
      this.envNode = pmremTexture(probe.cubeTexture, dir);
      this.envMapIntensity = 1;
    }
  }

  // the diffuse indirect irradiance node (once per material: setupLightMap and the specular occlusion share it)
  indirectIrradiance() {
    if (this._irr !== undefined) return this._irr;
    this._irr = this.lmTexture ? this.decodeLightMap()
      : this.irrSh ? max(getShIrradianceAt(normalWorld, this.irrSh), vec3(0)) : null;
    return this._irr;
  }

  setupLightMap() {
    const irr = this.indirectIrradiance();
    return irr ? new IrradianceNode(irr) : null;
  }

  decodeLightMap() {
    const sb = this.lmScaleBias, sc = this.lmScale, ad = this.lmAdd;
    const uv0 = uv(this.lmChannel).mul(sb.xy).add(sb.zw).mul(vec2(1, 0.5));
    const lm0 = texture(this.lmTexture, uv0);
    const lm1 = texture(this.lmTexture, uv0.add(vec2(0, 0.5)));
    const logL = lm0.a.add(lm1.a.mul(1 / 255)).sub(0.5 / 255).mul(sc.w).add(ad.w);
    const uvw = lm0.rgb.mul(lm0.rgb).mul(sc.xyz).add(ad.xyz);
    const L = max(exp2(logL).sub(LOG_BLACK_POINT), 0);
    // UE: max(0, dot(SH, float4(WorldNormal.yzx, 1))); UE (X, Y, Z) = glTF (x, z, y)
    const dir = this.lmScale1 ? max(dot(lm1.mul(this.lmScale1).add(this.lmAdd1), vec4(normalWorld.zyx, 1)), 0)
      : DIRECTIONALITY_OFF;
    return uvw.mul(L).mul(dir).mul(Math.PI);
  }

  setupEnvironment(builder) {
    const env = super.setupEnvironment(builder);
    if (!env || !(this.lmTexture || this.irrSh)) return env;  // no lightmap, no SH: the environment is the ambient too
    // the probe radiance x specular occlusion (a texture node stays one when there is no probe: left as is)
    const irr = this.indirectIrradiance();
    return new SpecularOnlyEnvironmentNode(this.envNode && irr ? env.envNode.mul(specOcc(irr)) : env.envNode);
  }
}

const cache = new Map();
// irr: as lightmap.js makeMaterial (probes.js swaps the shared lightmap-less copy, wsMake, per mesh)
export function makeNodeMaterial(src, tex, lm, lmIndex, probe, irr = null) {
  irr = tex ? null : irr;
  const key = `${src.uuid}/${lmIndex}/${probe ? probe.index : -1}` + (irr ? `/${irr.id}` : '');
  if (!cache.has(key)) {
    const m = new LightmappedMaterial(src, tex, lm, probe, irr);
    if (!tex && !irr) m.userData = Object.assign({}, m.userData, { wsMake: { src, lmIndex, probe } });
    cache.set(key, m);
  }
  return cache.get(key);
}
