// Rooms, headless (rooms_plan.mjs, the export's pure half; viewer/rooms.js pure parts): segmentation on synthetic floors
// (walls, doorways with and without a head, an L, a closet, a bed, an open plan), the standing point, names from object
// names, the owner's overrides, the grid the viewer reads. The ray sampling (rooms_export.mjs) is checked on real exports.
import test from 'node:test';
import assert from 'node:assert/strict';
import { segmentRooms, classifyRooms, numberNames, orderRooms, applyOverrides, encodeGrid, roomAtPoint, longestView,
         splitByUse, tokens } from '../rooms_plan.mjs';
import { parseRooms, decodeGrid, roomIndexAt, roomFromParam } from '../viewer/rooms.js';

const CELL = 0.1;
// a floor plan: kind(x, z) in metres -> 'floor' | 'wall' | 'door' (a doorway with a head at 2.05 m) | 'open' (a doorway
// with no head) | 'bed' (a 0.5 m top over a floor) | null (nothing). Walls are solid to the ceiling: their foot is a node
// (as the floor runs under a wall in a real export) that nothing sees past.
function plan(wM, hM, kind) {
  const w = Math.round(wM / CELL), h = Math.round(hM / CELL);
  const kinds = [], cols = [];
  for (let j = 0; j < h; j++) for (let i = 0; i < w; i++) {
    const k = kind((i + 0.5) * CELL, (j + 0.5) * CELL);
    kinds.push(k);
    cols.push(k === 'floor' || k === 'open' ? [{ y: 0, head: 2.7 }]
      : k === 'door' ? [{ y: 0, head: 2.05 }]
      : k === 'wall' ? [{ y: 0, head: 0 }]
      : k === 'bed' ? [{ y: 0, head: 0.3 }, { y: 0.5, head: 2.2 }]
      : []);
  }
  const kindAt = n => kinds[n.j * w + n.i];
  // sight: a wall blocks; between a door cell and a non-door cell the door head blocks the high ray only; a bed's top
  // sees its own top, the floor under it sees the floor around (the bed is low)
  const sight = (a, b) => {
    const ka = kindAt(a), kb = kindAt(b);
    if (ka === 'wall' || kb === 'wall') return false;
    if ((ka === 'door') !== (kb === 'door')) return 'head';
    return true;
  };
  return { floor: { w, h, cell: CELL, origin: [0, 0], cols }, sight };
}
const rect = (x0, z0, x1, z1) => (x, z) => x >= x0 && x < x1 && z >= z0 && z < z1;
const T = 0.15;                                                     // wall thickness

// two 3 x 3 m rooms side by side, a wall between with a 0.9 m opening; `gap` decides the opening's kind
function twoRooms(gap, width = 0.9) {
  return plan(6.3 + 2 * T, 3 + 2 * T, (x, z) => {
    const inner = rect(T, T, 6.3 + T, 3 + T)(x, z);
    if (!inner) return 'wall';
    if (rect(3 + T, T, 3.3 + T, 3 + T)(x, z)) return rect(3 + T, 1.5 - width / 2 + T, 3.3 + T, 1.5 + width / 2 + T)(x, z) ? gap : 'wall';
    return 'floor';
  });
}

test('segmentation: two rooms joined by a doorway (no door head) are two rooms', () => {
  const { floor, sight } = twoRooms('open');
  const seg = segmentRooms(floor, sight);
  assert.equal(seg.rooms.length, 2);
  for (const R of seg.rooms) assert.ok(R.area > 8 && R.area < 10.5, `area ${R.area}`);
  assert.ok(Math.abs(seg.rooms[0].area - seg.rooms[1].area) < 1.0);
});

test('segmentation: a wide doorway (1.4 m) under a door head still splits; without the head it is one room', () => {
  const headed = twoRooms('door', 1.4);
  assert.equal(segmentRooms(headed.floor, headed.sight).rooms.length, 2);
  const open = twoRooms('open', 1.4);
  assert.equal(segmentRooms(open.floor, open.sight).rooms.length, 1);    // 1.4 m > 2 x core: an opening, not a door
});

test('segmentation: an L-shaped room is one room', () => {
  const { floor, sight } = plan(6 + 2 * T, 6 + 2 * T, (x, z) => {
    const inL = rect(T, T, 6 + T, 2.5 + T)(x, z) || rect(T, T, 2.5 + T, 6 + T)(x, z);
    return inL ? 'floor' : 'wall';
  });
  const seg = segmentRooms(floor, sight);
  assert.equal(seg.rooms.length, 1);
  assert.ok(Math.abs(seg.rooms[0].area - (6 * 2.5 + 3.5 * 2.5)) < 0.5, `area ${seg.rooms[0].area}`);
});

test('segmentation: a closet (1 x 1.2 m) behind a door is dropped', () => {
  const { floor, sight } = plan(4 + 3 * T + 1, 4 + 2 * T, (x, z) => {
    if (rect(T, T, 4 + T, 4 + T)(x, z)) return 'floor';
    if (rect(4 + 2 * T, T, 5 + 2 * T, 1.2 + T)(x, z)) return 'floor';
    if (rect(4 + T, 0.3 + T, 4 + 2 * T, 1.0 + T)(x, z)) return 'door';
    return 'wall';
  });
  const seg = segmentRooms(floor, sight);
  assert.equal(seg.rooms.length, 1);
  assert.ok(seg.rooms[0].area > 15);
  assert.ok(seg.dropped.some(d => d.area > 1 && d.area < 2), JSON.stringify(seg.dropped));
});

test('segmentation: a bed is no room, the floor around and under it stays one room', () => {
  const { floor, sight } = plan(4 + 2 * T, 4 + 2 * T, (x, z) => {
    if (!rect(T, T, 4 + T, 4 + T)(x, z)) return 'wall';
    return rect(1, 1, 3, 2.6)(x, z) ? 'bed' : 'floor';
  });
  const seg = segmentRooms(floor, sight);
  assert.equal(seg.rooms.length, 1);
  assert.ok(seg.dropped.some(d => d.why === 'furniture top'), JSON.stringify(seg.dropped));
  assert.ok(seg.rooms[0].area > 15.5, `area ${seg.rooms[0].area}: the floor under the bed counts`);
});

test('standing point: on standable floor, as far from everything as it can be, and only where canStand agrees', () => {
  const { floor, sight } = plan(4 + 2 * T, 4 + 2 * T, (x, z) => (rect(T, T, 4 + T, 4 + T)(x, z) ? 'floor' : 'wall'));
  const seg = segmentRooms(floor, sight);
  const s = seg.rooms[0].stand;
  assert.ok(Math.hypot(s.x - (2 + T), s.z - (2 + T)) < 0.3, `centre ${s.x}, ${s.z}`);
  // the teleport refuses the middle 2 m: the point moves out of it, still on the floor
  const refuse = (x, y, z) => (Math.abs(x - 2 - T) < 1 && Math.abs(z - 2 - T) < 1 ? null : { x, y, z });
  const seg2 = segmentRooms(floor, sight, { canStand: refuse });
  const s2 = seg2.rooms[0].stand;
  assert.ok(s2 && refuse(s2.x, s2.y, s2.z), 'accepted by canStand');
  assert.ok(s2.x > T && s2.x < 4 + T && s2.z > T && s2.z < 4 + T, 'inside the room');
  // nowhere to stand at all: no room
  assert.equal(segmentRooms(floor, sight, { canStand: () => null }).rooms.length, 0);
});

test('tokens: words of node, mesh and material names, camelCase joined too', () => {
  const t = tokens('SM_Kitchen_Decor_11_Black_1', 'blackBoard_0', 'MI_M_Oven_0_TwoSided');
  for (const w of ['kitchen', 'decor', 'black', 'board', 'blackboard', 'oven', 'two', 'sided']) assert.ok(t.has(w), w);
  assert.ok(!t.has('11') && !t.has('m'));
});

// rooms for naming: { open, area, width } + objects placed in them by index
const ob = (name, room, size = 1.5, extra = {}) => ({ name, room, min: [0, 0, 0], max: [size, 0.8, size], ...extra });
const names = (rooms, objects, stops = []) => {
  const cls = classifyRooms(rooms, objects, o => o.room, stops);
  return numberNames(rooms.map((R, i) => ({ ...R, ...cls[i] })));
};

test('names: from what stands in the room', () => {
  const rooms = Array.from({ length: 8 }, () => ({ open: false, area: 12, width: 3 }));
  const r = names(rooms, [
    ob('SM_Kitchen', 0, 3, { materials: ['MI_M_Oven', 'MI_M_Hob', 'MI_M_Sink'] }),
    ob('SM_Bed_1', 1, 2),
    ob('SM_Sofa_1', 2, 2.2), ob('SM_TV_2', 2, 1.2),
    ob('Toilet', 3, 0.7), ob('Shower_tray', 3, 0.9),
    ob('desk_oak', 4, 1.4),
    ob('SM_Table', 5, 1.8), ob('SM_Chair_1', 5, 0.5), ob('SM_Chair_2', 5, 0.5),
    ob('SM_Kitchen_Decor_9', 6, 0.3), ob('SM_Armchair', 6, 0.9), ob('SM_Sofa', 6, 2),   // a pot called kitchen decor: still a living room
  ]);
  assert.deepEqual(r.map(x => x.name), ['Kitchen', 'Bedroom', 'Living room', 'Bathroom', 'Office', 'Dining room', 'Living room 2', 'Room']
    .map((n, i) => (i === 2 ? 'Living room 1' : n)).map((n, i) => (i === 7 ? 'Room 1' : n)));
});

test('names: two of a kind are numbered (largest first), open plans share a name, outdoors by plants', () => {
  const r = names([{ open: false, area: 10, width: 3 }, { open: false, area: 14, width: 3 }, { open: false, area: 40, width: 5 },
                   { open: true, area: 30, width: 4 }, { open: true, area: 300, width: 9 }, { open: true, area: 500, width: 9 }],
    [ob('Bed', 0, 2), ob('Bed', 1, 2), ob('Oven', 2, 0.8), ob('Fridge', 2, 0.9), ob('Sofa', 2, 2.2), ob('tree_oak', 5, 4), ob('hedge', 5, 3)]);
  assert.deepEqual(r.map(x => x.name), ['Bedroom 2', 'Bedroom 1', 'Kitchen & living room', 'Terrace 1', 'Outside', 'Garden']
    .map((n, i) => (i === 3 ? 'Terrace' : n)));
  assert.deepEqual(r.map(x => x.id), ['bedroom-2', 'bedroom-1', 'kitchen-and-living-room', 'terrace', 'outside', 'garden']);
});

test('names: a roof over it and a third of the horizon seen from it is a balcony (small) or a covered terrace', () => {
  const r = names([{ open: false, area: 4, width: 1.1, exposed: 0.36 }, { open: false, area: 80, width: 8, exposed: 0.6 },
                   { open: false, area: 20, width: 3, exposed: 0.1 }], [ob('Bed', 2, 2)]);
  assert.deepEqual(r.map(x => x.name), ['Balcony', 'Terrace', 'Bedroom']);
});

test('names: eight desks and a blackboard are a classroom; a tour stop called "Kitchen view" names its room', () => {
  const desks = Array.from({ length: 8 }, (_, i) => ob(`desk_${i}`, 0, 1.2));
  const r = names([{ open: false, area: 50, width: 6 }, { open: false, area: 9, width: 3 }],
    [...desks, ob('blackBoard_0', 0, 2.2)], [{ name: 'Kitchen view', room: 1 }]);
  assert.deepEqual(r.map(x => x.name), ['Classroom', 'Kitchen']);
});

test('order: living spaces first, outdoors last; owner order wins', () => {
  const rooms = [{ name: 'Garden', kind: 'garden' }, { name: 'Bedroom 2', kind: 'bedroom' }, { name: 'Kitchen', kind: 'kitchen' },
                 { name: 'Bedroom 10', kind: 'bedroom' }, { name: 'Living room', kind: 'living' }];
  assert.deepEqual(orderRooms(rooms).map(r => r.name), ['Living room', 'Kitchen', 'Bedroom 2', 'Bedroom 10', 'Garden']);
  assert.equal(orderRooms([...rooms, { name: 'Bar', kind: 'room', order: 0 }])[0].name, 'Bar');
});

test('overrides: rename by id or by a point, hide, move the standing point, add a named spot', () => {
  const rooms = [{ id: 'bedroom-1', name: 'Bedroom 1', area: 12, stand: [0, 0, 0], direction: [0, 0, -1] },
                 { id: 'hallway', name: 'Hallway', area: 4, stand: [5, 0, 0], direction: [1, 0, 0] },
                 { id: 'room-1', name: 'Room 1', area: 9, stand: [9, 0, 0], direction: [1, 0, 0] }];
  const roomAt = p => (p[0] < 3 ? 0 : p[0] < 7 ? 1 : p[0] < 11 ? 2 : -1);
  const { rooms: out, log } = applyOverrides(rooms, { rooms: [
    { id: 'bedroom-1', name: 'Master bedroom' },
    { at: [5.5, 1.6, 0.2], name: 'Balcony', stand: [5.2, 0, 0.1], direction: [0, 0, 2] },
    { id: 'room-1', hide: true },
    { at: [20, 1.6, 0], name: 'Reading corner' },
    { id: 'nope', name: 'x' },
  ] }, roomAt);
  assert.deepEqual(out.map(r => r.name), ['Master bedroom', 'Balcony', 'Reading corner']);
  assert.deepEqual(out[1].stand, [5.2, 0, 0.1]);
  assert.deepEqual(out[1].direction, [0, 0, 1]);
  assert.ok(out[2].manual && out[2].id === 'reading-corner');
  assert.equal(log.length, 6);
  assert.ok(log.some(l => /nope/.test(l)));
});

test('grid: the export encodes, the viewer decodes and finds the room under a point', () => {
  const { floor, sight } = twoRooms('open');
  const seg = segmentRooms(floor, sight);
  const g = JSON.parse(JSON.stringify(encodeGrid(seg)));
  const grid = decodeGrid(g);
  const rooms = seg.rooms.map(R => ({ floorY: [R.yMin, R.yMax] }));
  for (let r = 0; r < seg.rooms.length; r++) {
    const s = seg.rooms[r].stand;
    assert.equal(roomIndexAt(grid, rooms, [s.x, s.y, s.z]), r);
    assert.equal(roomAtPoint(seg, [s.x, s.y + 1.6, s.z]), r);
  }
  assert.equal(roomIndexAt(grid, rooms, [0.05, 0, 0.05]), -1);           // a wall
  assert.equal(roomIndexAt(grid, rooms, [1.5, 3.5, 1.5]), -1);           // over the room, too high
  assert.equal(roomIndexAt(grid, rooms, [-5, 0, 0]), -1);                // outside the grid
  assert.equal(decodeGrid({ ...g, layers: [g.layers[0].slice(0, -2)] }), null);   // truncated: none
});

test('viewer: rooms.json parsed, bad entries dropped, directions level; ?room= by id or number', () => {
  const r = parseRooms({ rooms: [
    { id: 'kitchen', name: 'Kitchen', stand: [1, 0, 2], direction: [0, 0.5, -2], area_m2: 12, floor_y: [0, 0.02] },
    { id: 'x', name: 'No stand' }, { name: '', stand: [0, 0, 0] }, null,
    { id: 'bath', name: 'Bathroom', stand: [3, 0, 2] },
  ] });
  assert.deepEqual(r.map(x => x.id), ['kitchen', 'bath']);
  assert.deepEqual(r[0].direction, [0, 0, -1]);
  assert.deepEqual(r[1].direction, [0, 0, -1]);                          // none: a default
  assert.equal(r[0].area, 12);
  assert.deepEqual(parseRooms(null), []);
  assert.equal(roomFromParam('bath', r), 1);
  assert.equal(roomFromParam('1', r), 0);
  assert.equal(roomFromParam('3', r), -1);
  assert.equal(roomFromParam(null, r), -1);
});

test('longestView: the widest long view wins over a slit', () => {
  const free = Array.from({ length: 72 }, () => 2);
  free[10] = 14;                                                          // a doorway's slit
  for (let i = 40; i < 50; i++) free[i] = 8;                              // the room's long side
  const i = longestView(free);
  assert.ok(i >= 42 && i <= 47, `index ${i}`);
});

test('open plan: a kitchen and a sofa 6 m apart in one room become two rooms', () => {
  const { floor, sight } = plan(9 + 2 * T, 4 + 2 * T, (x, z) => (rect(T, T, 9 + T, 4 + T)(x, z) ? 'floor' : 'wall'));
  const seg = segmentRooms(floor, sight);
  assert.equal(seg.rooms.length, 1);
  const objects = [ob('Oven', 0, 0.8, { min: [0.5, 0, 0.5], max: [1.3, 0.9, 1.1] }), ob('Fridge', 0, 0.8, { min: [1.5, 0, 0.5], max: [2.2, 1.9, 1.1] }),
                   ob('Sofa', 0, 2.2, { min: [7, 0, 1.5], max: [8.8, 0.8, 2.5] })];
  const cls = classifyRooms(seg.rooms, objects, () => 0);
  assert.equal(cls[0].label, 'Kitchen & living room');
  splitByUse(seg, cls.map(c => c.uses));
  assert.equal(seg.rooms.length, 2);
  const roomOf = o => roomAtPoint(seg, [(o.min[0] + o.max[0]) / 2, 0.3, (o.min[2] + o.max[2]) / 2], 1);
  const cls2 = classifyRooms(seg.rooms, objects, roomOf);
  assert.deepEqual(cls2.map(c => c.label).sort(), ['Kitchen', 'Living room']);
  // the same uses 2 m apart stay one room
  const near = [objects[0], ob('Sofa', 0, 2.2, { min: [2.5, 0, 1.5], max: [4.3, 0.8, 2.5] })];
  const seg2 = segmentRooms(floor, sight);
  splitByUse(seg2, classifyRooms(seg2.rooms, near, () => 0).map(c => c.uses));
  assert.equal(seg2.rooms.length, 1);
});
