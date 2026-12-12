// Hemi-octahedral impostor math (Docs/VEGETATION.md plan item 7), shared by the bake (impostor_bake.mjs and the page it
// drives, impostor_capture.js) and the viewer, so the two sides cannot disagree on where a view direction lands in the
// atlas. No imports: plain arrays, testable under node (tests/impostor_bake.test.mjs).
//
// The model (Ryan Brucks, "Octahedral Impostors", 2018; hemi-octahedral variant): an N x N grid of orthographic views of
// one plant, the view directions spread over the upper hemisphere of the PLANT's frame (+Y up) by the hemi-octahedral
// map. The square's border is the horizon (the views a visitor on the floor sees most), its centre the view from
// straight above. Frames are taken AT the grid points uv = (i, j) / (N - 1), so the outer ring of cells looks exactly
// along the horizon, not half a cell above it.
//
// Conventions (the impostors.json contract, Docs/VEGETATION.md "Plan item 7, export half"):
// - Plant space: metres, +Y up, origin = the prototype placement's pivot, axes = the world axes of that placement.
//   `dir` is always a unit vector FROM the plant's centre TOWARD the camera, in plant space.
// - Atlas image: column i = 0..N-1 left to right, row j = 0..N-1 top to bottom; cell (i, j) holds frame (i, j). Pixel
//   row 0 is the top of the image (KTX2 / three with flipY false: texture v = image y / height).
// - Inside a frame: the orthographic camera looks along -dir at the centre C; its right / up axes are frameBasis(dir).
//   The cell spans [-half, +half] metres along right (left to right) and up (bottom to top of the cell image).
// - Depth (the normal atlas's alpha): depth01 = 0.5 - dot(P - C, dir) / (2 half): 0 = nearest the camera, 1 = farthest.

// unit direction (upper hemisphere; y < 0 is folded onto the horizon) -> [u, v] in [0, 1]^2
export function hemiOctEncode(x, y, z) {
  const yy = Math.max(0, y);
  const s = Math.abs(x) + yy + Math.abs(z) || 1;
  const px = x / s, pz = z / s;
  return [(px + pz) * 0.5 + 0.5, (px - pz) * 0.5 + 0.5];
}

// [u, v] in [0, 1]^2 -> unit direction with y >= 0
export function hemiOctDecode(u, v) {
  const ox = u * 2 - 1, oy = v * 2 - 1;
  const x = (ox + oy) * 0.5, z = (ox - oy) * 0.5;
  const y = Math.max(0, 1 - Math.abs(x) - Math.abs(z));
  const l = Math.hypot(x, y, z) || 1;
  return [x / l, y / l, z / l];
}

// the view direction of frame (i, j) of an N x N grid
export function frameDir(i, j, n) {
  const k = n > 1 ? n - 1 : 1;
  return hemiOctDecode(i / k, j / k);
}

// the frame's camera axes for a view direction (toward the camera): right = normalize(cross(upRef, dir)), up =
// cross(dir, right), upRef = +Y, or -Z for a view within ~2.6 degrees of straight up (three's Object3D.lookAt with
// camera.up = upRef builds exactly these axes)
export function upRefFor(dir) { return Math.abs(dir[1]) > 0.999 ? [0, 0, -1] : [0, 1, 0]; }
export function frameBasis(dir) {
  const r0 = upRefFor(dir);
  let rx = r0[1] * dir[2] - r0[2] * dir[1], ry = r0[2] * dir[0] - r0[0] * dir[2], rz = r0[0] * dir[1] - r0[1] * dir[0];
  const l = Math.hypot(rx, ry, rz) || 1; rx /= l; ry /= l; rz /= l;
  const ux = dir[1] * rz - dir[2] * ry, uy = dir[2] * rx - dir[0] * rz, uz = dir[0] * ry - dir[1] * rx;
  return { right: [rx, ry, rz], up: [ux, uy, uz], upRef: r0 };
}

// the cell's rectangle in the atlas image (pixels, row 0 at the top)
export function cellRect(i, j, cellPx) { return { x: i * cellPx, y: j * cellPx, w: cellPx, h: cellPx }; }

// the nearest frame to a view direction
export function nearestFrame(dir, n) {
  const [u, v] = hemiOctEncode(dir[0], dir[1], dir[2]);
  const k = n - 1;
  return { i: Math.min(k, Math.max(0, Math.round(u * k))), j: Math.min(k, Math.max(0, Math.round(v * k))) };
}

// the three frames to blend for a view direction and their weights (Brucks's triangle blend: the grid cell's two
// corners on the diagonal plus the corner of the triangle the point is in); the weights sum to 1
export function frameWeights(dir, n) {
  const [u, v] = hemiOctEncode(dir[0], dir[1], dir[2]);
  const k = n - 1;
  const gx = u * k, gy = v * k;
  const bx = Math.min(k - 1, Math.max(0, Math.floor(gx))), by = Math.min(k - 1, Math.max(0, Math.floor(gy)));
  const fx = Math.min(1, Math.max(0, gx - bx)), fy = Math.min(1, Math.max(0, gy - by));
  const mid = fx > fy ? { i: bx + 1, j: by } : { i: bx, j: by + 1 };
  return [
    { i: bx, j: by, w: Math.min(1 - fx, 1 - fy) },
    { ...mid, w: Math.abs(fx - fy) },
    { i: bx + 1, j: by + 1, w: Math.min(fx, fy) },
  ];
}

// The suggested switch distance (metres) from the mesh to its impostor for a plant whose frame spans 2 half metres
// over cellPx pixels: the distance at which one atlas texel covers texelPx screen pixels on a reference screen
// (screenPx pixels over a vertical field of view fovDeg). Closer than that, the impostor is visibly blurrier than the mesh.
export const SWITCH_RULE = { texelPx: 1.5, screenPx: 1080, fovDeg: 60 };
export function switchDistance(half, cellPx, rule = SWITCH_RULE) {
  const t = Math.tan((rule.fovDeg * Math.PI / 180) / 2);
  // a frame of 2 half metres at distance d covers 2 half / (2 d t) x screenPx pixels; per texel: that / cellPx
  return (2 * half * rule.screenPx) / (2 * t * cellPx * rule.texelPx);
}

// depth01 of a plant-space point in a frame (see the conventions above), and back
export function depth01(p, c, dir, half) {
  return 0.5 - ((p[0] - c[0]) * dir[0] + (p[1] - c[1]) * dir[1] + (p[2] - c[2]) * dir[2]) / (2 * half);
}
// a cell pixel (s, t in [0, 1], t = 0 at the TOP of the cell) + its depth01 -> the plant-space point
export function framePoint(s, t, d01, c, dir, half) {
  const { right, up } = frameBasis(dir);
  const a = (s - 0.5) * 2 * half, b = (0.5 - t) * 2 * half, e = (0.5 - d01) * 2 * half;
  return [0, 1, 2].map(k => c[k] + a * right[k] + b * up[k] + e * dir[k]);
}
