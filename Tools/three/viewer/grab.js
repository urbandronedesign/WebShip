// Grabbable props (variants.json "grabbable": static mesh / actor name wildcards, as AWebShipXRGameMode).
// glTF node names are UE actor labels, so a pattern also matches a label with a trailing copy number (SM_Cup2).
// Picking an object:
//   - re-parents it to a holder (controller grip, pinch point, or a point in front of the desktop camera);
//   - like UE turning it Movable, it leaves its baked lightmap (wrong once moved) for the probe's light only;
//   - release drops it: simple ballistic fall with the hand's velocity, stopped by the collision mesh ("solid").
import * as THREE from 'three';

const G = 9.81, MAX_THROW = 4;

function wildcard(p) {
  return new RegExp('^' + p.replace(/[.+^${}()|[\]\\]/g, '\\$&').replace(/\*/g, '.*').replace(/\?/g, '.') + '$', 'i');
}

// ctx: { scene, visual, collider, entries (lightmap.js), make, probeFor: () => (mesh => probe|null) }
export function createGrab(ctx, patterns) {
  const res = (patterns || []).map(wildcard);
  const matches = name => !!name && res.some(r => r.test(name) || r.test(name.replace(/\d+$/, '')));
  const loose = new THREE.Group();             // dropped objects live here (identity: world = local)
  loose.name = 'WS_Loose';
  ctx.scene.add(loose);
  const items = [];
  const walk = o => {
    if (o !== ctx.visual && matches(o.name)) {
      let hasMesh = false;
      o.traverse(c => { if (c.isMesh) hasMesh = true; });
      if (hasMesh) {
        o.updateMatrixWorld(true);
        items.push({ obj: o, box: new THREE.Box3().setFromObject(o), held: false, falling: false, lit: true,
                     vel: new THREE.Vector3(), home: { parent: o.parent, matrix: o.matrix.clone() } });
        return;
      }
    }
    for (const c of o.children) walk(c);
  };
  walk(ctx.visual);

  const meshEntries = new Map();
  for (const e of ctx.entries) {
    if (!meshEntries.has(e.mesh)) meshEntries.set(e.mesh, []);
    meshEntries.get(e.mesh).push(e);
  }

  function unbake(item) {
    if (!item.lit) return;
    item.lit = false;
    const probeFor = ctx.probeFor();
    item.obj.traverse(m => {
      for (const e of meshEntries.get(m) || []) {
        e.tex = null; e.lm = null; e.lmIndex = -1;          // later re-assignments (probes, variants) keep it so
        const mat = ctx.make(e.src, null, null, -1, probeFor(m));
        if (Array.isArray(m.material)) m.material[e.slot] = mat; else m.material = mat;
      }
    });
  }

  function refreshBox(item) { item.obj.updateMatrixWorld(true); item.box.setFromObject(item.obj); }

  function nearest(point, reach) {
    let best = null, bd = reach;
    for (const it of items) {
      if (it.held) continue;
      const d = it.box.distanceToPoint(point);
      if (d <= bd) { bd = d; best = it; }
    }
    return best;
  }

  // desktop: the object the ray points at, within maxDist
  function byRay(ray, maxDist = 3) {
    let best = null, bd = maxDist;
    const p = new THREE.Vector3();
    for (const it of items) {
      if (it.held) continue;
      if (ray.ray.intersectBox(it.box, p)) {
        const d = p.distanceTo(ray.ray.origin);
        if (d < bd) { bd = d; best = it; }
      }
    }
    return best;
  }

  function pick(item, holder) {
    unbake(item);
    item.held = true; item.falling = false;
    holder.updateMatrixWorld(true);
    holder.attach(item.obj);
  }

  function drop(item, velocity) {
    item.held = false;
    loose.attach(item.obj);
    item.vel.copy(velocity);
    if (item.vel.length() > MAX_THROW) item.vel.setLength(MAX_THROW);
    item.falling = true;
    refreshBox(item);
  }

  const ray = new THREE.Raycaster(); ray.firstHitOnly = true;
  const c = new THREE.Vector3(), size = new THREE.Vector3(), dh = new THREE.Vector3();
  const DOWN = new THREE.Vector3(0, -1, 0);

  function update(dt) {
    for (const it of items) {
      if (it.held) { refreshBox(it); continue; }
      if (!it.falling) continue;
      refreshBox(it);
      it.box.getCenter(c); it.box.getSize(size);
      it.vel.y -= G * dt;
      // horizontal: stop at walls
      dh.set(it.vel.x * dt, 0, it.vel.z * dt);
      const lh = dh.length();
      if (lh > 1e-6) {
        ray.set(c, dh.clone().normalize()); ray.far = lh + Math.min(size.x, size.z) / 2;
        if (ray.intersectObject(ctx.collider, false)[0]) { it.vel.x = 0; it.vel.z = 0; }
        else it.obj.position.add(dh);
      }
      // vertical: land on the first surface under the object
      const dy = it.vel.y * dt;
      ray.set(c, DOWN); ray.far = (c.y - it.box.min.y) + Math.max(-dy, 0) + 0.002;
      const hit = it.vel.y <= 0 ? ray.intersectObject(ctx.collider, false)[0] : null;
      if (hit) {
        it.obj.position.y += hit.point.y - it.box.min.y + 0.001;
        it.vel.set(0, 0, 0);
        it.falling = false;
      } else it.obj.position.y += dy;
      it.obj.updateMatrixWorld(true);
      if (c.y < -20) reset(it);                 // fell out of the model
    }
  }

  function reset(it) {
    it.home.parent.add(it.obj);
    it.obj.matrix.copy(it.home.matrix);
    it.obj.matrix.decompose(it.obj.position, it.obj.quaternion, it.obj.scale);
    it.falling = false; it.held = false; it.vel.set(0, 0, 0);
    refreshBox(it);
  }
  function resetAll() { for (const it of items) if (!it.held) reset(it); }

  return { items, nearest, byRay, pick, drop, update, resetAll };
}
