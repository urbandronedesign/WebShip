// The TSL twin of lightmap_bicubic.js's wsLmBicubic (WebGPURenderer path, lightmap_node.js decodeHQ): 4 bilinear taps
// of a cubic B-spline per coefficient, the taps clamped to the tile. A separate module so the WebGL path never loads
// three/tsl. t = the atlas's texture node, uv0 = coefficient 0's coordinate (x (1, 0.5)), sb = coordinateScaleBias,
// sc / ad = lightmapScale / Add. Returns { c: the filtered L x UVW (linear light), c1: coefficient 1 filtered }.
import { vec2, float, floor, clamp, textureSize, int, dFdx, dFdy, exp2, max, vec3 } from 'three/tsl';

export function bicubicSampleNode(t, uv0, sb, sc, ad) {
  const ts = vec2(textureSize(t, int(0))).toVar();
  const px = vec2(1).div(ts).toVar();
  const lo = sb.zw.mul(vec2(1, 0.5)).sub(px.mul(0.5)).toVar();
  const hi = sb.zw.add(sb.xy).mul(vec2(1, 0.5)).add(px.mul(0.5)).toVar();
  const p = uv0.mul(ts).sub(0.5).toVar();
  const i = floor(p).toVar();
  const f = p.sub(i).toVar();
  const f2 = f.mul(f).toVar(), f3 = f2.mul(f).toVar();
  const w0 = float(1).sub(f.mul(3)).add(f2.mul(3)).sub(f3).div(6);
  const w1 = float(4).sub(f2.mul(6)).add(f3.mul(3)).div(6).toVar();
  const w2 = float(1).add(f.mul(3)).add(f2.mul(3)).sub(f3.mul(3)).div(6);
  const w3 = f3.div(6).toVar();
  const g0 = w0.add(w1).toVar(), g1 = w2.add(w3).toVar();
  const h0 = clamp(i.sub(0.5).add(w1.div(g0)).mul(px), lo, hi).toVar();
  const h1 = clamp(i.add(1.5).add(w3.div(g1)).mul(px), lo, hi).toVar();
  // the UV's own derivatives (the taps' jump a texel where floor(p) steps: a coarser mip on texel borders)
  const gx = dFdx(uv0).toVar(), gy = dFdy(uv0).toVar();
  const tap = c => {
    const a = t.sample(c).grad(gx, gy), b = t.sample(c.add(vec2(0, 0.5))).grad(gx, gy);
    const L = max(exp2(a.a.add(b.a.mul(1 / 255)).sub(0.5 / 255).mul(sc.w).add(ad.w)).sub(0.01858136), 0);
    return { c: a.rgb.mul(a.rgb).mul(sc.xyz).add(ad.xyz).mul(L), b };
  };
  const q = [tap(h0), tap(vec2(h1.x, h0.y)), tap(vec2(h0.x, h1.y)), tap(h1)];
  const mix4 = k => q[0][k].mul(g0.x).add(q[1][k].mul(g1.x)).mul(g0.y).add(q[2][k].mul(g0.x).add(q[3][k].mul(g1.x)).mul(g1.y));
  return { c: vec3(mix4('c')), c1: mix4('b') };
}
