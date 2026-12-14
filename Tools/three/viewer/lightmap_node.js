// UE Lightmass lightmaps + local reflection probes for three.js's WebGPURenderer (node materials; GTAO / SSGI / SSR).
// Same decode as lightmap.js (GetLightMapColorHQ, lightmap_decode.js: directional where the export has coefficient 1's
// scale / add, else Directionality 0.6; x PI), in TSL:
//  - setupLightMap() returns the decoded irradiance (IrradianceNode -> indirect diffuse, so screen-space AO and
//    SSGI's AO multiply it like any ambient term); without a lightmap, with irr (probes.js), the probes' SH at this
//    mesh instead of the probe cube's diffuse;
//  - envNode = the probe's cube (PMREM'd by pmremTexture), box-projected; with a lightmap the environment is used
//    for reflections only (its diffuse part would add to the lightmap).
// Use: applyEpicLightmaps(gltf, makeNodeMaterial) (lightmap.js), then assignMaterials(..., makeNodeMaterial).
import { MeshStandardNodeMaterial, EnvironmentNode, IrradianceNode, Vector4, Vector3, Vector2 } from 'three/webgpu';
import { texture, uv, uniform, vec2, vec3, vec4, exp2, max, min, dot, normalize, pmremTexture, reflectVector, positionWorld,
  Fn, attribute, normalWorld, uniformArray, getShIrradianceAt, normalView, positionViewDirection, roughness, saturate, pow, float,
  ivec2, int, varying, instanceIndex, clamp, smoothstep, mix, select, materialRoughness, sqrt, normalWorldGeometry, length,
  cameraViewMatrix, BRDF_GGX, EnvironmentBRDF, specularColor, specularF90 } from 'three/tsl';
import { LOG_BLACK_POINT, DIRECTIONALITY_OFF, hasDirectional, coef1, LM_OPTS, SPEC_OCC, specOccUniforms, PROBE_NORM, probeNormVec,
  SPEC_AA, lmDirMode, SH_SPEC, shSpecVec, SH_DC, SUN_MASK } from './lightmap_decode.js';
import { probeShUniform } from './probes.js';
import { layerRoom } from './light_layers_plan.js';
import { BICUBIC } from './lightmap_bicubic.js';
import { bicubicSampleNode } from './lightmap_bicubic_node.js';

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
const LUM = vec3(0.2126, 0.7152, 0.0722);
const specOcc = (irradiance, aoIn = null) => {
  const ao = aoIn || saturate(dot(irradiance, LUM).div(soRef));
  const ndv = saturate(dot(normalView, positionViewDirection));
  const so = saturate(pow(ao.add(ndv), exp2(roughness.mul(-16).sub(1))).sub(1).add(ao));
  return saturate(float(1).sub(soK.mul(float(1).sub(so))));
};

// probe normalisation (lightmap_decode.js PROBE_NORM / PROBE_NORM_GLSL, the same expression): -> { f, ao } nodes; f = the
// probe radiance's factor, ao = the occlusion left for specOcc. The probe's SH zero (not read yet): f 1, ao as before.
const pnA = uniform(new Vector3(...probeNormVec()[0])), pnR = uniform(new Vector2(...probeNormVec()[1]));
export function setProbeNormNodeUniforms() { const [a, b] = probeNormVec(PROBE_NORM); pnA.value.set(...a); pnR.value.set(...b); }
const probeNorm = (irradiance, sh) => {
  const pr = dot(getShIrradianceAt(normalWorld, sh), LUM).toVar();
  const ok = pr.greaterThan(1e-6);
  const raw = max(dot(irradiance, LUM), 0).div(max(pr, 1e-6)).toVar();
  const w = mix(pnA.x, float(1), smoothstep(pnR.x, pnR.y, roughness));
  const f = select(ok, pow(clamp(raw, pnA.y, pnA.z), w), float(1)).toVar();
  const ao = select(ok, saturate(raw.div(f)), saturate(dot(irradiance, LUM).div(soRef)));
  return { f, ao };
};

// geometric specular AA (lightmap_decode.js SPEC_AA / SPEC_AA_GLSL): Tokuyoshi-Kaplanyan from the shading normal's
// screen-space variance, in place of three's getRoughness geometric term (0.0525 floor kept)
const saaU = uniform(new Vector2(SPEC_AA.sigma2, SPEC_AA.kappa));
export function setSpecAANodeUniforms() { saaU.value.set(SPEC_AA.sigma2, SPEC_AA.kappa); }
const specAA = r => {
  const dx = normalView.dFdx(), dy = normalView.dFdy();
  const variance = saaU.x.mul(dot(dx, dx).add(dot(dy, dy)));
  const a = r.mul(r);
  return sqrt(sqrt(saturate(a.mul(a).add(min(variance.mul(2), saaU.y))))).min(1);
};

// C4: the directional term's reconstruction (lightmap_decode.js LM_OPTS.dirMode / DIR_GLSL, the same expressions):
// sh = coefficient 1 decoded (vec4), UE's dot with the normal's (z, y, x)
const dirLinearNode = (sh, n) => max(dot(sh, vec4(n.zyx, 1)), 0);
const dirNode = sh => {
  const mode = lmDirMode();
  if (mode === 'geo') return dirLinearNode(sh, normalWorldGeometry);
  if (mode !== 'nl') return dirLinearNode(sh, normalWorld);
  const d = sh.xyz.zyx.div(max(sh.w, 1e-6)).toVar();
  const m = length(d).toVar(), r = min(m.mul(0.5), 0.999).toVar();
  const p = r.mul(2).add(1).toVar(), a = float(1).sub(r).div(r.add(1)).toVar();
  const h = select(m.greaterThan(1e-6), d.div(max(m, 1e-6)), vec3(0, 0, 1)).toVar();
  const f = n => a.add(float(1).sub(a).mul(p.add(1)).mul(pow(saturate(dot(h, n).mul(0.5).add(0.5)), p)));
  return dirLinearNode(sh, normalWorldGeometry).mul(f(normalWorld)).div(max(f(normalWorldGeometry), 1e-4));
};
// SH specular (lightmap_decode.js SH_SPEC / SH_SPEC_GLSL): one shared uniform (k, rough0, rough1, share)
const shsU = uniform(new Vector4(...shSpecVec()));
export function setShSpecNodeUniforms() { shsU.value.set(...shSpecVec(SH_SPEC)); }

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
      if (!f && !lm.instanced && (LM_OPTS.directional || LM_OPTS.cycles) && hasDirectional(lm)) {
        const { scale, add } = coef1(lm);
        this.lmScale1 = own(scale, lb && lb.s1);
        this.lmAdd1 = own(add, lb && lb.a1);
      }
      // merged meshes (merge_static.mjs): coefficient 1's scale / add per vertex when the sources had it
      // C4: not on Cycles lightmaps. WebGPU allows 8 vertex buffers, and a merged / instanced normal-mapped mesh already
      // uses 8 without the two (position, normal, tangent, uv, lightmap uv, _LM_SB / _LM_SCALE / _LM_ADD: "Vertex
      // buffer count (10) exceeds the maximum"). Their direction is tangent to the surface (light_bake.py
      // DIR_UN_RANGE), so the constant SH_DC is their exact level at the geometric normal (no normal-map response)
      if (lm.instanced && lm.attrDirectional && LM_OPTS.cycles) this.lmDirConst = SH_DC;
      else if (lm.instanced && lm.attrDirectional && LM_OPTS.directional) {
        this.lmScale1 = attribute('wsLmScale1', 'vec4');
        this.lmAdd1 = attribute('wsLmAdd1', 'vec4');
      }
    }
    // X1 (lightmap_decode.js SUN_MASK): the sun the bake took out of this atlas, back as diffuse irradiance x its mask
    // (the WebGPU path has no live baked sun: no sun specular here, the WebGL path has it)
    if (lmTexture && lm.wsSunMask && !lay && LM_OPTS.sun && !SUN_MASK.flat) this.sunMask = lm.wsSunMask;
    // SH specular (C4): Cycles lightmaps with a direction, no lighting layers (lightmap.js's rule)
    this.shSpecOn = !!(lmTexture && this.lmScale1 && !lay && LM_OPTS.cycles && SH_SPEC.on);
    // normalWorld in the fragment stage = the shading normal (normal map applied)
    if (!lmTexture && irr) this.irrSh = uniformArray(irr.sh);
    // probe normalisation: lightmapped + a probe (the probe's SH, a uniform array updated in place by probes.js)
    if (probe && lmTexture && PROBE_NORM.on) this.probeSh = uniformArray(probeShUniform(probe));
    if (probe) {
      const pb = probe.parallax || probe.box;            // the parallax box (Blender probes: the room)
      const dir = boxProject(reflectVector, uniform(pb.min.clone()), uniform(pb.max.clone()),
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

  // the roughness: three's (0.0525 floor + its geometric term), or with specular AA the floor + Tokuyoshi-Kaplanyan
  setupVariants(builder) {
    super.setupVariants(builder);
    if (SPEC_AA.on) roughness.assign(specAA((this.roughnessNode ? float(this.roughnessNode) : materialRoughness).max(0.0525)));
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
    // UE: max(0, dot(SH, float4(WorldNormal.yzx, 1))); UE (X, Y, Z) = glTF (x, z, y); C4's modes (dirNode)
    const dirOf = sh => (sh ? dirNode(sh) : this.lmDirConst || DIRECTIONALITY_OFF);
    // bicubic B-spline in linear light (lightmap_bicubic.js, ?bicubic=0 off): 4 decoded bilinear taps, clamped to the tile
    let c, lm1;
    if (BICUBIC.on) {
      const b = bicubicSampleNode(t, uv0, sb, sc, ad);
      c = b.c; lm1 = b.c1;
    } else {
      const lm0 = t.sample(uv0);
      lm1 = t.sample(uv0.add(vec2(0, 0.5)));
      const logL = lm0.a.add(lm1.a.mul(1 / 255)).sub(0.5 / 255).mul(sc.w).add(ad.w);
      c = lm0.rgb.mul(lm0.rgb).mul(sc.xyz).add(ad.xyz).mul(max(exp2(logL).sub(LOG_BLACK_POINT), 0));
    }
    const sh = s1 ? lm1.mul(s1).add(a1).toVar() : null;
    // SH specular (base decode only): the L1 direction as a light, A |d| at normal incidence (lightmap_decode.js SH_SPEC)
    if (sh && !this._shSpec && this.shSpecOn) {
      const d = sh.xyz.zyx.div(max(sh.w, 1e-6)).toVar(), m = length(d).toVar();
      this._shSpec = { I: c.mul(sh.w).mul(m).mul(Math.PI), dir: normalize(normalWorldGeometry.add(d)), share: m.div(m.add(1)) };
    }
    return c.mul(dirOf(sh)).mul(Math.PI);
  }

  decodeLightMap() {
    let irr = this.decodeHQ(this.lmTexNode || this.lmTexture, this.lmScaleBias, this.lmScale, this.lmAdd, this.lmScale1, this.lmAdd1);
    // the lighting layers, each decoded on its own, times its switch (light_layers.js)
    for (const l of this.lmLayers || []) irr = irr.add(this.decodeHQ(l.tex, l.sb, l.sc, l.ad, l.s1, l.a1).mul(l.w));
    if (this.sunMask) {
      const s = LM_OPTS.sun, v = SUN_MASK.on ? texture(this.sunMask).sample(uv(this.lmChannel).mul(this.lmScaleBias.xy).add(this.lmScaleBias.zw)).r : float(1);
      irr = irr.add(vec3(...s.irradiance).mul(v).mul(max(dot(normalWorld, vec3(...s.to_sun).normalize()), 0)));
    }
    return irr;
  }

  setupEnvironment(builder) {
    const env = super.setupEnvironment(builder);
    if (!env || !(this.lmTexture || this.irrSh)) return env;  // no lightmap, no SH: the environment is the ambient too
    // the probe radiance x specular occlusion (a texture node stays one when there is no probe: left as is)
    const irr = this.indirectIrradiance();
    if (!(this.envNode && irr)) return new SpecularOnlyEnvironmentNode(env.envNode);
    const pn = this.probeSh ? probeNorm(irr, this.probeSh) : null;
    let rad = pn ? env.envNode.mul(pn.f).mul(specOcc(irr, pn.ao)) : env.envNode.mul(specOcc(irr));
    // SH specular: the probe lowered by the light's share, the light added as the radiance that three's split-sum
    // (EnvironmentBRDF) turns into I x N.L x BRDF_GGX (the same light as SH_SPEC_GLSL's, approximately)
    const sh = this._shSpec;
    if (sh) {
      // the authored roughness gates (SH_SPEC_GLSL: roughnessFactor), the widened one (specular AA) shapes the lobe
      const rAuthored = this.roughnessNode ? float(this.roughnessNode) : materialRoughness;
      const w = shsU.x.mul(smoothstep(shsU.y, shsU.z, SH_SPEC.aa ? roughness : rAuthored)).toVar();
      const lv = cameraViewMatrix.mul(vec4(sh.dir, 0)).xyz.normalize();
      const nl = saturate(dot(normalView, lv));
      const ggx = BRDF_GGX({ lightDirection: lv, f0: specularColor, f90: specularF90, roughness });
      const fss = EnvironmentBRDF({ dotNV: saturate(dot(normalView, positionViewDirection)), specularColor, specularF90, roughness });
      rad = rad.mul(saturate(float(1).sub(min(w, 1).mul(shsU.w).mul(sh.share))))
        .add(sh.I.mul(nl).mul(ggx).div(max(fss, vec3(1e-3))).mul(w));
    }
    return new SpecularOnlyEnvironmentNode(rad);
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

// The floor read-back of probe normalisation's calibration (probes.js calibrateProbeNorm) on the WebGPU path: the same
// decode as plant_ambient.js readFloorIrradiance (one point per hit into a float target, read back once), in TSL. Each
// point writes its index + 1 into alpha, so the read-back needs no assumption on the framebuffer's row order.
// Returns Float32Array(n * 3) (NaN for a null hit).
export async function readFloorIrradianceNode(renderer, hits, { width = 256 } = {}) {
  const T = await import('three/webgpu');
  const n = hits.length, out = new Float32Array(n * 3).fill(NaN);
  if (!n) return out;
  const W = Math.min(width, n), H = Math.ceil(n / W);
  const rt = new T.RenderTarget(W, H, { type: T.FloatType, depthBuffer: false, minFilter: T.NearestFilter, magFilter: T.NearestFilter, generateMipmaps: false });
  const scene = new T.Scene(), cam = new T.OrthographicCamera(-1, 1, 1, -1, 0, 1), made = [];   // WebGPU needs a projection (vertexNode ignores it)
  const byTex = new Map();
  hits.forEach((h, i) => { if (h) { if (!byTex.has(h.tex)) byTex.set(h.tex, []); byTex.get(h.tex).push(i); } });
  for (const [tex, idx] of byTex) {
    const k = idx.length, f = s => new Float32Array(k * s);
    const pos = f(3), uvs = f(2), sc = f(4), ad = f(4), sc1 = f(4), ad1 = f(4), nn = f(4);
    idx.forEach((i, j) => {
      const h = hits[i];
      pos.set([((i % W) + 0.5) / W * 2 - 1, (Math.floor(i / W) + 0.5) / H * 2 - 1, i + 1], 3 * j);
      uvs.set(h.uv, 2 * j); sc.set(h.sc, 4 * j); ad.set(h.ad, 4 * j);
      if (h.sc1 && h.ad1) { sc1.set(h.sc1, 4 * j); ad1.set(h.ad1, 4 * j); }
      nn.set([h.normal.x, h.normal.y, h.normal.z, h.sc1 && h.ad1 ? 1 : 0], 4 * j);
    });
    const g = new T.BufferGeometry();
    g.setAttribute('position', new T.BufferAttribute(pos, 3)); g.setAttribute('aUv', new T.BufferAttribute(uvs, 2));
    g.setAttribute('aSc', new T.BufferAttribute(sc, 4)); g.setAttribute('aAd', new T.BufferAttribute(ad, 4));
    g.setAttribute('aSc1', new T.BufferAttribute(sc1, 4)); g.setAttribute('aAd1', new T.BufferAttribute(ad1, 4));
    g.setAttribute('aN', new T.BufferAttribute(nn, 4));
    const p = attribute('position', 'vec3'), a = n => attribute(n, 'vec4');
    const uv0 = attribute('aUv', 'vec2');
    const l0 = texture(tex, uv0).level(0), l1 = texture(tex, uv0.add(vec2(0, 0.5))).level(0);
    const logL = l0.a.add(l1.a.mul(1 / 255)).sub(0.5 / 255).mul(a('aSc').w).add(a('aAd').w);
    const L = max(exp2(logL).sub(LOG_BLACK_POINT), 0);
    const nv = a('aN');
    const d = select(nv.w.greaterThan(0.5), max(dot(l1.mul(a('aSc1')).add(a('aAd1')), vec4(nv.zyx, 1)), 0), float(DIRECTIONALITY_OFF));
    const irr = l0.rgb.mul(l0.rgb).mul(a('aSc').xyz).add(a('aAd').xyz).mul(L).mul(d).mul(Math.PI);
    const mat = new T.MeshBasicNodeMaterial({ depthTest: false, depthWrite: false });
    mat.vertexNode = vec4(p.xy, 0, 1);
    mat.outputNode = vec4(irr, varying(p.z));
    mat.toneMapped = false;
    const pts = new T.Points(g, mat);
    pts.frustumCulled = false;
    scene.add(pts); made.push(g, mat);
  }
  const prev = renderer.getRenderTarget(), cc = renderer.getClearColor(new T.Color()), ca = renderer.getClearAlpha();
  try {
    renderer.setRenderTarget(rt);
    renderer.setClearColor(0x000000, 0); renderer.clear(true, false, false);
    renderer.render(scene, cam);
    const buf = await renderer.readRenderTargetPixelsAsync(rt, 0, 0, W, H);
    for (let px = 0; px < W * H; px++) {
      const i = Math.round(buf[4 * px + 3]) - 1;
      if (i >= 0 && i < n && hits[i]) out.set([buf[4 * px], buf[4 * px + 1], buf[4 * px + 2]], 3 * i);
    }
  } finally {
    renderer.setRenderTarget(prev); renderer.setClearColor(cc, ca);
    rt.dispose(); made.forEach(x => x.dispose());
  }
  return out;
}
