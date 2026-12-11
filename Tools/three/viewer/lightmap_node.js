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
  Fn, attribute, normalWorld, uniformArray, getShIrradianceAt, normalView, positionViewDirection, roughness, saturate, pow, float,
  ivec2, int, varying, instanceIndex } from 'three/tsl';
import { LOG_BLACK_POINT, DIRECTIONALITY_OFF, hasDirectional, coef1, LM_OPTS, SPEC_OCC, specOccUniforms } from './lightmap_decode.js';
import { layerRoom } from './light_layers_plan.js';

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
    // lighting layers (light_layers.js, the same data as lightmap.js): lm.wsLayers = { slots, data }; data = the
    // per-instance entries of instanced copies, base included (row = the instance, 3 texels per layer: sb, scale, add)
    const lay = lmTexture && lm.wsLayers ? lm.wsLayers : null;
    if (lay) {
      const layInst = !!lay.data;
      // 2 units per layer until measured on a WebGPU adapter (a sampled texture + its sampler; review of D7)
      const slots = lay.slots.slice(0, Math.floor(layerRoom(this, { instanced: layInst }) / 2));
      if (slots.length < lay.slots.length) console.warn(`[webship] light layers: ${source.name} binds ${slots.length} of ${lay.slots.length} (texture units)`);
      // the data texture: ONE texture node, one load per column, each built once and shared by the decode (three
      // shares a texture's binding by its uuid anyway; this keeps the graph explicit)
      const row = layInst ? int(varying(float(instanceIndex)).add(0.5)) : null;
      const dataTex = layInst ? texture(lay.data) : null, cols = new Map();
      const fetch = col => {
        if (!cols.has(col)) cols.set(col, dataTex.load(ivec2(int(col), row)).toVar());
        return cols.get(col);
      };
      const vec = v => uniform(new Vector4(...v));
      this.lmLayers = slots.map((l, i) => {
        if (!l.w.node) l.w.node = uniform(l.w.value);       // shared: light_layers.js setWeight updates it
        const dir = !layInst && LM_OPTS.directional && l.s1 && l.a1 ? coef1({ lightmapScale1: l.s1, lightmapAdd1: l.a1 }) : null;
        return { tex: l.tex, w: l.w.node, sb: layInst ? fetch(3 + 3 * i) : vec(l.sb), sc: layInst ? fetch(4 + 3 * i) : vec(l.s),
                 ad: layInst ? fetch(5 + 3 * i) : vec(l.a), s1: dir ? vec(dir.scale) : null, a1: dir ? vec(dir.add) : null };
      });
      if (layInst) lm = { ...lm, instanced: false, wsLayerFetch: fetch };
    }
    if (lmTexture) {
      this.lmChannel = lm.texture.texCoord || 0;
      // lighting scenarios (light_layers.js setScenario): the base's texture node and values come from lay.base, whose
      // Vector4s are changed in place and whose texture nodes get the new atlas (texNodes)
      const lb = lay && lay.base;
      if (lb) {
        const node = this.lmTexNode = texture(lb.tex.value);
        (lb.texNodes = lb.texNodes || new Set()).add(node);
        this.addEventListener('dispose', () => lb.texNodes.delete(node));   // a disposed material's node: not kept
      }
      const own = (v, h) => uniform(h ? h.value : new Vector4(...v));
      // instanced lightmapped copies / merged meshes (compress.mjs): the entry is per instance / per vertex (lightmap.js
      // renames the attributes)
      const f = lm.wsLayerFetch;                        // layered instanced copies: the base from the data texture too
      this.lmScaleBias = f ? f(0) : lm.instanced ? attribute('wsLmSB', 'vec4') : own(lm.coordinateScaleBias, lb && lb.sb);
      this.lmScale = f ? f(1) : lm.instanced ? attribute('wsLmScale', 'vec4') : own(lm.lightmapScale, lb && lb.s);
      this.lmAdd = f ? f(2) : lm.instanced ? attribute('wsLmAdd', 'vec4') : own(lm.lightmapAdd, lb && lb.a);
      if (!f && !lm.instanced && LM_OPTS.directional && hasDirectional(lm)) {
        const { scale, add } = coef1(lm);
        this.lmScale1 = own(scale, lb && lb.s1);
        this.lmAdd1 = own(add, lb && lb.a1);
      }
      // merged meshes (merge_static.mjs): coefficient 1's scale / add per vertex when the sources had it
      if (lm.instanced && lm.attrDirectional && LM_OPTS.directional) {
        this.lmScale1 = attribute('wsLmScale1', 'vec4');
        this.lmAdd1 = attribute('wsLmAdd1', 'vec4');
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

  // one HQ lightmap decode (the base, or a lighting layer with its own scale / add / scale-bias)
  decodeHQ(tex, sb, sc, ad, s1, a1) {
    // one texture node per atlas, sampled twice (coefficient 0, then 1) through one UV node (a node given: the base's,
    // swapped by a lighting scenario)
    const t = tex && tex.isNode ? tex : texture(tex);
    const uv0 = uv(this.lmChannel).mul(sb.xy).add(sb.zw).mul(vec2(1, 0.5)).toVar();
    const lm0 = t.sample(uv0);
    const lm1 = t.sample(uv0.add(vec2(0, 0.5)));
    const logL = lm0.a.add(lm1.a.mul(1 / 255)).sub(0.5 / 255).mul(sc.w).add(ad.w);
    const uvw = lm0.rgb.mul(lm0.rgb).mul(sc.xyz).add(ad.xyz);
    const L = max(exp2(logL).sub(LOG_BLACK_POINT), 0);
    // UE: max(0, dot(SH, float4(WorldNormal.yzx, 1))); UE (X, Y, Z) = glTF (x, z, y)
    const dir = s1 ? max(dot(lm1.mul(s1).add(a1), vec4(normalWorld.zyx, 1)), 0) : DIRECTIONALITY_OFF;
    return uvw.mul(L).mul(dir).mul(Math.PI);
  }

  decodeLightMap() {
    let irr = this.decodeHQ(this.lmTexNode || this.lmTexture, this.lmScaleBias, this.lmScale, this.lmAdd, this.lmScale1, this.lmAdd1);
    // the lighting layers, each decoded on its own, times its switch (light_layers.js)
    for (const l of this.lmLayers || []) irr = irr.add(this.decodeHQ(l.tex, l.sb, l.sc, l.ad, l.s1, l.a1).mul(l.w));
    return irr;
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
