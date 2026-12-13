// Screen-space effects over the lightmapped scene (WebGPURenderer only; main.js loads this for ?post=...).
// ?post= takes a comma list: gtao, ssgi, ssr (e.g. ?post=gtao,ssr).
//  gtao  ground-truth AO (half resolution, temporal) from a normal/velocity pre-pass, fed into the scene's ambient
//        term (builtinAOContext): darkens the lightmap light in creases. Lightmass already baked AO: this adds
//        contact detail at the cost of some double darkening (strength blends it).
//  ssgi  screen-space GI + AO (SSGINode): color * AO + albedo * GI. The lightmap already holds the bounce light, so
//        this is a second, on-screen-only bounce; SSGI's AO is halved for the same reason.
//  ssr   screen-space reflections (SSRNode) added on top: sharp reflections of what's on screen (floor, glossy
//        furniture). The probes' reflections stay underneath (they fill what SSR can't see), so SSR is added at
//        0.6 by default to limit doubling.
// TRAA (temporal AA) resolves the per-frame noise of GTAO / SSGI and anti-aliases everything (renderer AA is off).
// options.look (look.js, a Blender scene): the Blender look on the output (exposure x the LUT; the renderer's own tone
// mapping is then NoToneMapping, as this path has no CustomToneMapping); lookOn = 0 in the collision view.
import { RenderPipeline, UnsignedByteType } from 'three/webgpu';
import * as TSL from 'three/tsl';
import { lookNode } from './look.js';
import { pass, mrt, output, normalView, diffuseColor, velocity, metalness, roughness, vec2, vec3, vec4, float,
  uniform, mix, screenUV, packNormalToRGB, unpackRGBToNormal, sample, builtinAOContext } from 'three/tsl';
import { ao } from 'three/addons/tsl/display/GTAONode.js';
import { ssgi } from 'three/addons/tsl/display/SSGINode.js';
import { ssr } from 'three/addons/tsl/display/SSRNode.js';
import { traa } from 'three/addons/tsl/display/TRAANode.js';

export const EFFECTS = ['gtao', 'ssgi', 'ssr'];

export function createPost(kinds, renderer, scene, camera, options = {}) {
  const pipeline = new RenderPipeline(renderer);
  const strength = uniform(options.strength ?? 1);
  const nodes = {}, debug = {};

  const scenePass = pass(scene, camera);
  const targets = { output, velocity };
  if (kinds.has('ssgi') || kinds.has('ssr')) targets.normal = packNormalToRGB(normalView);
  if (kinds.has('ssgi')) targets.diffuseColor = diffuseColor;
  if (kinds.has('ssr')) targets.metalrough = vec2(metalness, roughness);
  scenePass.setMRT(mrt(targets));
  for (const name of ['normal', 'diffuseColor', 'metalrough']) {
    if (targets[name]) scenePass.getTexture(name).type = UnsignedByteType;    // bandwidth
  }
  let depth = scenePass.getTextureNode('depth');
  let vel = scenePass.getTextureNode('velocity');
  const unpack = tex => sample(uv => unpackRGBToNormal(tex.sample(uv)));

  if (kinds.has('gtao')) {
    // AO must exist before the scene's lighting: its own pre-pass
    const prePass = pass(scene, camera);
    prePass.transparent = false;
    prePass.setMRT(mrt({ output: packNormalToRGB(normalView), velocity }));
    prePass.getTexture('output').type = UnsignedByteType;
    const preDepth = prePass.getTextureNode('depth');
    const n = nodes.gtao = ao(preDepth, unpack(prePass.getTextureNode()), camera);
    n.resolutionScale = 0.5;
    n.radius.value = options.radius ?? 0.5;            // metres
    n.samples.value = 16;
    n.useTemporalFiltering = true;
    const aoValue = n.getTextureNode().sample(screenUV).r;
    scenePass.contextNode = builtinAOContext(mix(float(1), aoValue, strength));
    debug.gtao = vec4(vec3(aoValue), 1);
  }

  const color = scenePass.getTextureNode('output');
  let result = color.rgb;
  if (kinds.has('ssgi')) {
    const n = nodes.ssgi = ssgi(color, depth, unpack(scenePass.getTextureNode('normal')), camera);
    n.sliceCount.value = 2;
    n.stepCount.value = 8;
    n.radius.value = 3;                                // metres
    n.giIntensity.value = 4;
    n.aoIntensity.value = 0.5;                         // Lightmass already baked AO: full SSGI AO darkened the room
    const gi = n.getGINode();
    result = result.mul(mix(float(1), n.getAONode(), strength))
      .add(scenePass.getTextureNode('diffuseColor').rgb.mul(gi.rgb).mul(strength));
    debug.ssgi = vec4(gi.rgb.mul(strength), 1);
  }
  if (kinds.has('ssr')) {
    const mr = scenePass.getTextureNode('metalrough');
    const n = nodes.ssr = ssr(color, depth, unpack(scenePass.getTextureNode('normal')),
                              { metalnessNode: mr.r, roughnessNode: mr.g, camera,
                                reflectNonMetals: true });   // archviz: glossy wood, lacquer, stone
    n.maxDistance.value = 8;                           // metres: across a room
    n.thickness.value = 0.05;
    n.quality.value = 0.5;
    n.resolutionScale = 0.5;
    n.intensity.value = options.ssr ?? 0.6;
    result = result.add(n.rgb.mul(strength));
    debug.ssr = vec4(n.rgb.mul(strength), 1);
  }

  const t = traa(vec4(result, color.a), depth, vel, camera);
  t.useSubpixelCorrection = false;
  const lookOn = uniform(options.look ? 1 : 0);
  const effectOut = options.look
    ? vec4(mix(t.rgb, lookNode(TSL, options.look, TSL.toneMappingExposure)(t.rgb), lookOn), t.a)
    : t;
  pipeline.outputNode = effectOut;
  const debugKinds = Object.keys(debug);
  let debugIndex = -1;
  return {
    kind: [...kinds].join('+'), nodes, strength, pipeline, lookOn,
    render: () => pipeline.render(),
    toggleDebug() {                                   // cycles: each effect's buffer alone, then the result
      debugIndex = debugIndex + 1 < debugKinds.length ? debugIndex + 1 : -1;
      pipeline.outputNode = debugIndex < 0 ? effectOut : debug[debugKinds[debugIndex]];
      pipeline.needsUpdate = true;
      return debugIndex < 0 ? null : debugKinds[debugIndex];
    },
  };
}
