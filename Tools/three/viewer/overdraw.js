// Foliage overdraw view + numbers (Docs/VEGETATION.md plan item 8), WebGL path, desktop debug only (not in VR).
//
// ?overdraw=1 renders every fragment as +1 in a count target (grass in red, the other foliage and the impostors in blue,
// everything else in green), then shows the
// foliage count as a heat map (black 0, blue 1, cyan 2, green 3, yellow 4-5, red 6-9, white 10+) over the rest in grey.
// Two modes, because a tiled GPU's cost sits between them:
//   'test' (?overdraw=1): the real alpha test, depth test and depth write, in three's own draw order (opaque front to back).
//          Counts the fragments that are drawn and kept: a LOWER bound of the shading work (a discarded fragment ran its
//          shader too, and is not counted).
//   'all'  (?overdraw=all): foliage without its alpha test and without depth write (every blade quad's fragment in front of
//          the solid scene counts), the rest as in 'test'. An UPPER bound: what the GPU shades when a discard shader gets
//          no early depth rejection between its own layers (Adreno / Mali turn their early-Z / LRZ write off for a
//          discarding draw; Qualcomm's and Arm's guides). The truth on the Quest is between the two, nearer 'all' for grass.
// The count target is RGBA8, one unit per layer (saturates at 255), one sample per pixel (no MSAA): per pixel, not per
// sample. createOverdraw().measure() renders once and returns the numbers; the view draws every frame instead of the scene.
// drawSplit() counts the draw calls and triangles of one render by class (grass, plant = other foliage, impostor, other).
import * as THREE from 'three';
import { isFoliage } from './wind.js';
import { isGrassMaterialName } from './grass_thin.js';

export const overdrawMode = p => (p === 'all' ? 'all' : p === '1' || p === 'test' ? 'test' : null);

// a material's class for the counts and the split
export function materialClass(m) {
  if (!m) return 'other';
  if (m.userData && m.userData.wsImpostor) return 'impostor';
  if (!isFoliage(m)) return 'other';
  return isGrassMaterialName(m.name) ? 'grass' : 'plant';
}

// ---- pure statistics over the read-back counts (r = grass layers, b = other foliage layers, g = the rest, per pixel; RGBA bytes)
export function overdrawStats(px, n) {
  const hist = new Uint32Array(256), histAll = new Uint32Array(256);
  let fol = 0, oth = 0, folPx = 0, grass = 0;
  for (let i = 0; i < n; i++) {
    const g = px[4 * i + 1], f = Math.min(255, px[4 * i] + px[4 * i + 2]);
    grass += px[4 * i];
    fol += f; oth += g; hist[f]++; histAll[Math.min(255, f + g)]++;
    if (f) folPx++;
  }
  const pct = (h, total, p, skip0 = false) => {
    const target = p * (total - (skip0 ? h[0] : 0));
    let acc = 0;
    for (let v = skip0 ? 1 : 0; v < 256; v++) { acc += h[v]; if (acc >= target) return v; }
    return 255;
  };
  const r2 = x => +x.toFixed(2);
  return {
    pixels: n,
    foliagePixels: folPx, foliageCover: r2(folPx / n),
    meanAll: r2((fol + oth) / n),                         // every layer per pixel (the whole frame)
    meanFoliage: r2(fol / n),                             // foliage layers per pixel of the frame
    meanFoliageCovered: r2(folPx ? fol / folPx : 0),      // foliage layers per pixel that has foliage
    p95Foliage: pct(hist, n, 0.95, true),                 // over the pixels that have foliage
    p95All: pct(histAll, n, 0.95),
    maxFoliage: (() => { for (let v = 255; v > 0; v--) if (hist[v]) return v; return 0; })(),
    foliageShare: r2(fol + oth ? fol / (fol + oth) : 0),  // foliage fragments over all fragments
    grassShare: r2(fol ? grass / fol : 0),                // the grass's part of the foliage fragments
    grassFragments: grass,
    fragments: fol + oth, foliageFragments: fol,
  };
}
// the heat colour of a foliage count (the view's legend; tests)
export const HEAT = [[0, [0, 0, 0]], [1, [0, 0, 1]], [2, [0, 1, 1]], [3, [0, 1, 0]], [4, [1, 1, 0]], [6, [1, 0, 0]], [10, [1, 1, 1]]];
export function heat(n) {
  let c = HEAT[0][1];
  for (const [v, col] of HEAT) if (n >= v) c = col;
  return c;
}

// ---- draw calls / triangles by class for one render (wraps renderer.renderBufferDirect for that render only)
export function drawSplit(renderer, scene, camera) {
  const out = {};
  const add = (k, tris) => { const o = out[k] || (out[k] = { calls: 0, triangles: 0 }); o.calls++; o.triangles += tris; };
  const orig = renderer.renderBufferDirect;
  renderer.renderBufferDirect = function (cam, sc, geometry, material, object, group) {
    const idx = geometry.index, pos = geometry.attributes.position;
    let count = group ? group.count : idx ? idx.count : pos ? pos.count : 0;
    if (geometry.drawRange && Number.isFinite(geometry.drawRange.count)) count = Math.min(count, geometry.drawRange.count);
    const inst = object.isInstancedMesh ? object.count : geometry.isInstancedBufferGeometry ? geometry.instanceCount : 1;
    add(materialClass(material), (material.wireframe || object.isPoints || object.isLine ? 0 : count / 3) * (Number.isFinite(inst) ? inst : 1));
    return orig.apply(this, arguments);
  };
  try { renderer.render(scene, camera); } finally { renderer.renderBufferDirect = orig; }
  for (const o of Object.values(out)) o.triangles = Math.round(o.triangles);
  return out;
}

// ---- the count pass
const HEAT_FRAG = /* glsl */`
uniform sampler2D tCount;
varying vec2 vUv;
vec3 heat( float n ) {
	vec3 c = vec3( 0.0 );
	${HEAT.slice(1).map(([v, [r, g, b]]) => `if ( n >= ${v.toFixed(1)} ) c = vec3( ${r.toFixed(1)}, ${g.toFixed(1)}, ${b.toFixed(1)} );`).join('\n\t')}
	return c;
}
void main() {
	vec4 t = texture2D( tCount, vUv ) * 255.0;
	float f = floor( t.r + 0.5 ) + floor( t.b + 0.5 ), o = floor( t.g + 0.5 );
	gl_FragColor = vec4( f > 0.0 ? heat( f ) : vec3( min( o, 4.0 ) * 0.08 ), 1.0 );
}`;

// renderer, scene, camera; mode 'test' | 'all'. -> { render(), measure() -> stats, dispose() }
export function createOverdraw(renderer, scene, camera, { mode = 'test' } = {}) {
  const saved = new Map();
  const size = new THREE.Vector2();
  const rt = new THREE.WebGLRenderTarget(1, 1, { type: THREE.UnsignedByteType, depthBuffer: true, samples: 0 });
  rt.texture.colorSpace = THREE.NoColorSpace;
  const quad = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), new THREE.ShaderMaterial({
    uniforms: { tCount: { value: rt.texture } }, depthTest: false, depthWrite: false,
    vertexShader: 'varying vec2 vUv;\nvoid main() { vUv = uv; gl_Position = vec4( position.xy, 0.0, 1.0 ); }', fragmentShader: HEAT_FRAG }));
  const quadScene = new THREE.Scene(); quadScene.add(quad);
  const quadCam = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
  const wrap = m => {
    if (!m || saved.has(m) || m.isShaderMaterial || m.isRawShaderMaterial) return;
    const cls = materialClass(m), fol = cls !== 'other';
    const out = cls === 'grass' ? 'vec4( 1.0 / 255.0, 0.0, 0.0, 1.0 )' : fol ? 'vec4( 0.0, 0.0, 1.0 / 255.0, 1.0 )' : 'vec4( 0.0, 1.0 / 255.0, 0.0, 1.0 )';
    saved.set(m, { obc: m.onBeforeCompile, key: m.customProgramCacheKey, blending: m.blending, depthWrite: m.depthWrite, alphaTest: m.alphaTest,
      a2c: Object.getOwnPropertyDescriptor(m, 'alphaToCoverage'), toneMapped: m.toneMapped });
    const prev = m.onBeforeCompile, prevKey = m.customProgramCacheKey;
    m.onBeforeCompile = function (s, r) {
      if (prev) prev.call(this, s, r);
      s.fragmentShader = s.fragmentShader.replace(/}\s*$/, `\tgl_FragColor = ${out};\n}`);
    };
    m.customProgramCacheKey = function () { return (prevKey ? prevKey.call(this) : '') + '-od' + cls + mode; };
    Object.defineProperty(m, 'alphaToCoverage', { get: () => false, set() {}, configurable: true, enumerable: true });
    m.blending = THREE.AdditiveBlending;
    m.toneMapped = false;
    if (mode === 'all' && fol) { m.alphaTest = 0; m.depthWrite = false; }
    m.needsUpdate = true;
  };
  const hidden = [];
  function count() {
    scene.traverse(o => {
      if (o.isMesh) [].concat(o.material).forEach(wrap);
      else if ((o.isPoints || o.isSprite || o.isLine) && o.visible) { o.visible = false; hidden.push(o); }
    });
    renderer.getDrawingBufferSize(size);
    if (rt.width !== size.x || rt.height !== size.y) rt.setSize(size.x, size.y);
    const bg = scene.background, fog = scene.fog, prevT = renderer.getRenderTarget(), cc = renderer.getClearColor(new THREE.Color()), ca = renderer.getClearAlpha();
    scene.background = null; scene.fog = null;
    renderer.setRenderTarget(rt); renderer.setClearColor(0x000000, 0); renderer.clear();
    try { renderer.render(scene, camera); } finally {
      renderer.setRenderTarget(prevT); renderer.setClearColor(cc, ca); scene.background = bg; scene.fog = fog;
    }
  }
  return {
    mode, target: rt,
    render() { count(); renderer.render(quadScene, quadCam); },
    measure() {
      count();
      const px = new Uint8Array(rt.width * rt.height * 4);
      renderer.readRenderTargetPixels(rt, 0, 0, rt.width, rt.height, px);
      return { mode, ...overdrawStats(px, rt.width * rt.height) };
    },
    dispose() {
      for (const [m, s] of saved) {
        m.onBeforeCompile = s.obc; m.customProgramCacheKey = s.key; m.blending = s.blending; m.depthWrite = s.depthWrite; m.alphaTest = s.alphaTest; m.toneMapped = s.toneMapped;
        delete m.alphaToCoverage;
        if (s.a2c) Object.defineProperty(m, 'alphaToCoverage', s.a2c); else m.alphaToCoverage = false;
        m.needsUpdate = true;
      }
      saved.clear();
      for (const o of hidden) o.visible = true;
      hidden.length = 0;
      rt.dispose(); quad.geometry.dispose(); quad.material.dispose();
    },
  };
}
