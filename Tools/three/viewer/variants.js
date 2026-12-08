// Variant menu (variants.json "groups", the same file the Unreal APK's AWebShipVariantMenu reads).
// Each group swaps every material slot whose material is one of its targets; option material null = original.
// Materials are matched by name in the glTF: UE asset "/Game/.../M_Floor.M_Floor" → glTF material "M_Floor"; the
// exporter names a material instance baked for one mesh "<MI>_<Mesh>" (MI_Sofa → MI_Sofa_SM_Sofa), so a prefix
// match is accepted. An option whose material isn't in the scene file is shown greyed out (not exported).
// The lightmap of each slot is kept: only the surface changes (like UE swapping a material on a static mesh).
// The panel is built in 3D (works the same on the desktop and in the headset) from canvas-texture buttons.
import * as THREE from 'three';

// GAP / ROW - BTN_H >= 12 mm between buttons (Meta hands UI: minimum spacing between adjacent targets)
const W = 0.56, ROW = 0.062, BTN_H = 0.048, GAP = 0.012, PAD = 0.02, TITLE_H = 0.034;
const PX = 1400;                                      // canvas pixels per metre

function baseName(path) { return path ? String(path).split('/').pop().split('.').pop() : null; }

function findMaterial(all, name) {
  if (!name) return null;
  return all.find(m => m.name === name) || all.find(m => m.name.startsWith(name + '_SM_')) ||
         all.find(m => m.name.startsWith(name + '_')) || null;
}

function label(text, w, h, { selected = false, hover = false, disabled = false, title = false } = {}) {
  const cv = document.createElement('canvas');
  cv.width = Math.round(w * PX); cv.height = Math.round(h * PX);
  const g = cv.getContext('2d');
  const r = Math.min(cv.height / 3, 18);
  g.clearRect(0, 0, cv.width, cv.height);
  if (!title) {
    g.fillStyle = selected ? '#3d8bfd' : hover ? '#4a4f58' : '#2b2f36';
    g.beginPath(); g.roundRect(2, 2, cv.width - 4, cv.height - 4, r); g.fill();
    if (hover && !selected) { g.strokeStyle = '#9fc3ff'; g.lineWidth = 3; g.stroke(); }
  }
  g.fillStyle = disabled ? '#777' : title ? '#cfd6e0' : '#fff';
  g.font = `${title ? 600 : 500} ${Math.round(cv.height * (title ? 0.6 : 0.42))}px system-ui, sans-serif`;
  g.textAlign = title ? 'left' : 'center'; g.textBaseline = 'middle';
  g.fillText(text, title ? 6 : cv.width / 2, cv.height / 2 + 1, cv.width - 12);
  const t = new THREE.CanvasTexture(cv);
  t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = 4;
  return t;
}

// ctx: { scene, entries, make, probeFor: () => (mesh => probe|null) }
// opts.showUnavailable: also list options whose material isn't in the export ("n/a") and groups with no mesh in the
// scene (author / debug view). Visitors only see what works.
export function createVariants(ctx, data, opts = {}) {
  const groups = (data && data.groups) || [];
  const all = [...new Set(ctx.entries.map(e => e.src))];
  for (const e of ctx.entries) if (!e.orig) e.orig = e.src;

  const model = groups.map(g => {
    const targets = (g.targets || []).map(baseName);
    const slots = ctx.entries.filter(e => targets.some(t => e.orig.name === t || e.orig.name.startsWith(t + '_SM_')));
    let options = (g.options || []).map(o => ({ name: o.name, material: o.material ? findMaterial(all, baseName(o.material)) : null,
                                                original: !o.material }));
    if (!opts.showUnavailable) options = options.filter(o => o.original || o.material);
    return { name: g.name, slots, options, selected: 0 };
  }).filter(g => opts.showUnavailable || (g.slots.length && g.options.length > 1));

  function select(gi, oi) {
    const g = model[gi], o = g && g.options[oi];
    if (!o || (!o.original && !o.material)) return false;
    const probeFor = ctx.probeFor();
    for (const e of g.slots) {
      e.src = o.original ? e.orig : o.material;
      const mat = ctx.make(e.src, e.tex, e.lm, e.lmIndex, probeFor(e.mesh));
      if (Array.isArray(e.mesh.material)) e.mesh.material[e.slot] = mat; else e.mesh.material = mat;
    }
    g.selected = oi;
    redraw();
    return true;
  }

  // ---- 3D panel
  const panel = new THREE.Group();
  panel.name = 'WS_VariantMenu';
  panel.visible = false;
  const buttons = [];
  let y = -PAD;
  const rows = model.reduce((n, g) => n + 1 + Math.ceil(g.options.length / 4), 0);
  const H = PAD * 2 + model.length * TITLE_H + (rows - model.length) * ROW;
  const bg = new THREE.Mesh(new THREE.PlaneGeometry(W, H),
    new THREE.MeshBasicMaterial({ color: 0x15171a, transparent: true, opacity: 0.88, toneMapped: false }));
  bg.position.y = -H / 2;
  bg.renderOrder = 10;
  panel.add(bg);
  model.forEach((g, gi) => {
    const tt = new THREE.Mesh(new THREE.PlaneGeometry(W - 2 * PAD, TITLE_H),
      new THREE.MeshBasicMaterial({ map: label(g.name + (g.slots.length ? '' : ' (not in scene)'), W - 2 * PAD, TITLE_H, { title: true }),
                                    transparent: true, toneMapped: false }));
    tt.position.set(0, y - TITLE_H / 2, 0.001); tt.renderOrder = 11;
    panel.add(tt);
    y -= TITLE_H;
    const per = Math.min(4, g.options.length);
    const bw = (W - 2 * PAD - (per - 1) * GAP) / per;
    g.options.forEach((o, oi) => {
      const col = oi % 4;
      if (col === 0 && oi > 0) y -= ROW;
      const m = new THREE.Mesh(new THREE.PlaneGeometry(bw, BTN_H),
        new THREE.MeshBasicMaterial({ transparent: true, toneMapped: false }));
      m.position.set(-W / 2 + PAD + bw / 2 + col * (bw + GAP), y - ROW / 2, 0.002);
      m.renderOrder = 12;
      m.userData = { gi, oi, w: bw };
      panel.add(m);
      buttons.push(m);
    });
    y -= ROW;
  });
  const hovered = new Map();                           // pointer id → button
  function redraw() {
    const hov = new Set(hovered.values());
    for (const b of buttons) {
      const { gi, oi, w } = b.userData, g = model[gi], o = g.options[oi];
      const state = `${g.selected === oi}|${hov.has(b)}`;
      if (b.userData.state === state) continue;
      b.userData.state = state;
      if (b.material.map) b.material.map.dispose();
      const disabled = !o.original && !o.material;
      b.material.map = label(o.name + (disabled ? ' (n/a)' : ''), w, BTN_H,
        { selected: g.selected === oi, hover: hov.has(b), disabled });
      b.material.needsUpdate = true;
    }
  }
  redraw();
  ctx.scene.add(panel);

  const tmp = new THREE.Vector3(), q = new THREE.Quaternion(), box = new THREE.Box3();
  return {
    model, select, panel,
    visible: () => panel.visible,
    // in front of the viewer, a little below the eyes, facing them
    toggle(camera, open = !panel.visible) {
      panel.visible = open;
      if (!open) { hovered.clear(); redraw(); return; }
      const head = camera.getWorldPosition(new THREE.Vector3());
      const fwd = new THREE.Vector3(0, 0, -1).applyQuaternion(camera.getWorldQuaternion(q));
      fwd.y = 0; fwd.normalize();
      panel.position.copy(head).addScaledVector(fwd, 0.6);
      panel.position.y = head.y + H / 2 - 0.12;
      panel.lookAt(head.x, panel.position.y, head.z);
      panel.updateMatrixWorld(true);
    },
    hit(raycaster) {
      if (!panel.visible || !raycaster) return null;
      const h = raycaster.intersectObjects(buttons, false)[0];
      return h ? h.object : null;
    },
    hover(id, button) {
      if ((hovered.get(id) || null) === (button || null)) return;
      if (button) hovered.set(id, button); else hovered.delete(id);
      redraw();
    },
    press(button) {
      if (!button) return false;
      return select(button.userData.gi, button.userData.oi);
    },
    // the button nearest to a point (hand), within dist; null if none
    near(point, dist) {
      if (!panel.visible) return null;
      let best = null, bestD = dist;
      for (const b of buttons) {
        const d = box.setFromObject(b).distanceToPoint(point);
        if (d <= bestD) { best = b; bestD = d; }
      }
      return best;
    },
    // a pinch close to a button presses the NEAREST one (not the first in the list)
    touch(point, dist) {
      const b = this.near(point, dist);
      return b ? this.press(b) : false;
    },
    summary: () => model.map(g => `${g.name}: ${g.slots.length} slots, ` +
      `${g.options.filter(o => o.original || o.material).length}/${g.options.length} options`).join('; '),
  };
}
