// The browser half of impostor_bake.mjs (Docs/VEGETATION.md plan item 7): runs in headless Chrome, loads ONE mesh at a
// time out of scene_c/scene.gltf with three's own GLTFLoader (KTX2 + meshopt, as the viewer does), and renders its
// hemi-octahedral frames (viewer/impostor_math.js) into two atlases:
//   albedo: the material's base colour x its colour map, UNLIT, sRGB, alpha = 1 where a fragment survives the material's
//           own alpha test (the cut-out), 0 elsewhere. Rendered at ss x the cell size; the node side box-filters it down,
//           which turns the edges into partial alpha (anti-aliased silhouettes) and weights the colour by coverage.
//   normal: the plant-space geometric normal (flipped toward the camera on a back face: double-sided leaves) as
//           n * 0.5 + 0.5, and depth01 in the alpha (impostor_math.js conventions). Linear, no colour transform.
// Unlit on purpose: the viewer relights the impostor with the plant's own probe / sun light, like the mesh it stands for.
// No scene is built: the glTF's scene list is emptied before parsing, so only the meshes asked for are decoded.
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { KTX2Loader } from 'three/addons/loaders/KTX2Loader.js';
import { MeshoptDecoder } from 'three/addons/libs/meshopt_decoder.module.js';
import { frameDir, frameBasis } from './viewer/impostor_math.js';

const canvas = document.createElement('canvas');
document.body.appendChild(canvas);
const renderer = new THREE.WebGLRenderer({ canvas, alpha: true, premultipliedAlpha: false, antialias: false, preserveDrawingBuffer: true });
renderer.setPixelRatio(1);
renderer.outputColorSpace = THREE.SRGBColorSpace;
renderer.toneMapping = THREE.NoToneMapping;
renderer.setClearColor(0x000000, 0);
const ktx2 = new KTX2Loader().setTranscoderPath('/three/examples/jsm/libs/basis/').detectSupport(renderer);

let parser = null;
async function open(gltfUrl) {
  const json = await (await fetch(gltfUrl)).json();
  json.scenes = [{ nodes: [] }]; json.scene = 0;           // decode nothing up front: meshes are asked for one by one
  const loader = new GLTFLoader().setKTX2Loader(ktx2).setMeshoptDecoder(MeshoptDecoder);
  const base = gltfUrl.slice(0, gltfUrl.lastIndexOf('/') + 1);
  const gltf = await new Promise((res, rej) => loader.parse(JSON.stringify(json), base, res, rej));
  parser = gltf.parser;
}

const NORMAL_VS = /* glsl */`
uniform mat3 uNormalW;
uniform mat3 uvTransform;
varying vec3 vN; varying vec3 vP; varying vec2 vUv;
void main() {
  vec4 wp = modelMatrix * vec4(position, 1.0);
  vP = wp.xyz; vN = uNormalW * normal; vUv = (uvTransform * vec3(uv, 1.0)).xy;
  gl_Position = projectionMatrix * viewMatrix * wp;
}`;
const NORMAL_FS = /* glsl */`
uniform sampler2D uMap; uniform float uHasMap; uniform float uAlphaTest; uniform float uOpacity;
uniform vec3 uC; uniform vec3 uDir; uniform float uHalf;
varying vec3 vN; varying vec3 vP; varying vec2 vUv;
void main() {
  float a = uOpacity * (uHasMap > 0.5 ? texture2D(uMap, vUv).a : 1.0);
  if (a < uAlphaTest) discard;
  vec3 n = normalize(vN) * (gl_FrontFacing ? 1.0 : -1.0);
  float d = 0.5 - dot(vP - uC, uDir) / (2.0 * uHalf);
  gl_FragColor = vec4(n * 0.5 + 0.5, clamp(d, 0.0, 1.0));
}`;

// the cut-out a material is tested at: its own alphaTest; a blended material (no test) at 0.5, an opaque one not at all
const cutoffOf = m => (m.alphaTest > 0 ? m.alphaTest : m.transparent ? 0.5 : 0);

function albedoMaterial(m) {
  const b = new THREE.MeshBasicMaterial({ color: m.color ? m.color.clone() : 0xffffff, map: m.map || null, alphaTest: cutoffOf(m),
    opacity: m.opacity ?? 1, side: THREE.DoubleSide, transparent: false });
  // every surviving fragment is fully covering: coverage comes from the supersampling, not from the texture's alpha
  b.onBeforeCompile = s => { s.fragmentShader = s.fragmentShader.replace('#include <alphatest_fragment>', '#include <alphatest_fragment>\n\tdiffuseColor.a = 1.0;'); };
  return b;
}
function normalMaterial(m, mesh, frame) {
  const map = m.map || null;
  if (map) map.updateMatrix();
  return new THREE.ShaderMaterial({
    vertexShader: NORMAL_VS, fragmentShader: NORMAL_FS, side: THREE.DoubleSide, blending: THREE.NoBlending,
    uniforms: {
      uNormalW: { value: new THREE.Matrix3().getNormalMatrix(mesh.matrixWorld) },
      uvTransform: { value: map ? map.matrix.clone() : new THREE.Matrix3() },
      uMap: { value: map }, uHasMap: { value: map ? 1 : 0 }, uAlphaTest: { value: cutoffOf(m) }, uOpacity: { value: m.opacity ?? 1 },
      uC: frame.c, uDir: frame.dir, uHalf: frame.half,
    },
  });
}

// spec: { meshIndex, matrix (16, geometry -> plant space, column-major), center [3], half, grid, cellPx, ss }
// -> { albedo: base64 RGBA rows top-down, normal: same, size, ms, triangles }
async function bake(spec) {
  const t0 = performance.now();
  const obj = await parser.getDependency('mesh', spec.meshIndex);
  const scene = new THREE.Scene();
  const holder = new THREE.Group();
  holder.matrixAutoUpdate = false;
  holder.matrix.fromArray(spec.matrix);
  holder.add(obj);
  scene.add(holder);
  scene.updateMatrixWorld(true);
  const meshes = [];
  obj.traverse(o => { if (o.isMesh) meshes.push(o); });
  const src = meshes.map(o => o.material);
  const frame = { c: { value: new THREE.Vector3().fromArray(spec.center) }, dir: { value: new THREE.Vector3() }, half: { value: spec.half } };
  const albedo = meshes.map(o => albedoMaterial(o.material));
  const normal = meshes.map((o, k) => normalMaterial(src[k], o, frame));
  const n = spec.grid, cs = spec.cellPx * spec.ss, W = n * cs;
  renderer.setSize(W, W, false);
  const cam = new THREE.OrthographicCamera(-spec.half, spec.half, spec.half, -spec.half, 0.001, spec.half * 4);
  const C = new THREE.Vector3().fromArray(spec.center);
  const read = () => {
    const gl = renderer.getContext(), px = new Uint8Array(W * W * 4), out = new Uint8Array(W * W * 4);
    gl.readPixels(0, 0, W, W, gl.RGBA, gl.UNSIGNED_BYTE, px);
    for (let y = 0; y < W; y++) out.set(px.subarray((W - 1 - y) * W * 4, (W - y) * W * 4), y * W * 4);   // GL rows bottom-up
    return out;
  };
  const pass = (mats) => {
    meshes.forEach((o, k) => { o.material = mats[k]; });
    renderer.setScissorTest(false);
    renderer.setViewport(0, 0, W, W);
    renderer.clear(true, true, true);
    renderer.setScissorTest(true);
    let tris = 0;
    for (let j = 0; j < n; j++) for (let i = 0; i < n; i++) {
      const d = frameDir(i, j, n), { upRef } = frameBasis(d);
      const dv = new THREE.Vector3().fromArray(d);
      frame.dir.value.copy(dv);
      cam.up.fromArray(upRef);
      cam.position.copy(C).addScaledVector(dv, spec.half * 2);
      cam.lookAt(C);
      cam.updateMatrixWorld(true);
      const y = W - (j + 1) * cs;                                  // GL viewport origin: bottom-left
      renderer.setViewport(i * cs, y, cs, cs);
      renderer.setScissor(i * cs, y, cs, cs);
      renderer.render(scene, cam);
      tris += renderer.info.render.triangles;
    }
    return { px: read(), tris };
  };
  const a = pass(albedo);
  const nm = pass(normal);
  meshes.forEach((o, k) => { o.material = src[k]; });
  holder.remove(obj);
  for (const m of [...albedo, ...normal]) m.dispose();
  const b64 = u8 => { let s = ''; for (let i = 0; i < u8.length; i += 0x8000) s += String.fromCharCode.apply(null, u8.subarray(i, i + 0x8000)); return btoa(s); };
  return { albedo: b64(a.px), normal: b64(nm.px), size: W, ms: Math.round(performance.now() - t0), triangles: Math.round(a.tris / (n * n)) };
}

window.__impostor = { open, bake, ready: true };
