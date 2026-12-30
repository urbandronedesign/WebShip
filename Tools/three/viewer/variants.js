// Variant menu (variants.json "groups", the same file the Unreal APK's AWebShipVariantMenu reads).
// Each group swaps every material slot whose material is one of its targets; option material null = original.
// Materials are matched by name in the glTF: UE asset "/Game/.../M_Floor.M_Floor" → glTF material "M_Floor"; the
// exporter names a material instance baked for one mesh "<MI>_<Mesh>" (MI_Sofa → MI_Sofa_SM_Sofa), so a prefix
// match is accepted. An option whose material isn't in the scene file is shown greyed out (not exported).
// The lightmap of each slot is kept: only the surface changes (like UE swapping a material on a static mesh).
// Option materials no mesh wears come from the material library (material_library.js: the export's WS_MatLib_ swatches,
// removed at load), ctx.library. A group's "default" (an option index) is selected when the menu is made.
// The panel itself is panel_view.js (drawing) + panel_layout.js (layout, sizes, finger logic). In the headset it is attached
// to the left hand (enterVR / updateVR, driven by xr.js); on the desktop (V) it stands in front of the camera.
// Pages, one per tab: Options (the groups here), Tour (setTour, tour.js), Lights and Scenes (setLights, setScenes,
// light_layers.js), then those of setPage() (Glass, Photo, Sound, Credits; a page with def.first leads).
import * as THREE from 'three';
import { PANEL, layoutPanel, grid, wrap, regionAt, nearestRegion, besideHand } from './panel_layout.js';
import { panelScale } from './touch.js';
import { createPanelView } from './panel_view.js';

function baseName(path) { return path ? String(path).split('/').pop().split('.').pop() : null; }

function findMaterial(all, name) {
  if (!name) return null;
  return all.find(m => m.name === name) || all.find(m => m.name.startsWith(name + '_SM_')) ||
         all.find(m => m.name.startsWith(name + '_')) || null;
}

// the menu's model (pure, no DOM; tests/variants_library.test.mjs): per group its slots (the entries wearing a target),
// its options resolved among the scene's materials then the library's, the default's index among the options kept
export function variantModel(data, entries, library = [], opts = {}) {
  const groups = (data && data.groups) || [];
  for (const e of entries) if (!e.orig) e.orig = e.src;
  const all = [...new Set([...entries.map(e => e.orig), ...(library || [])])];
  return groups.map(g => {
    const targets = (g.targets || []).map(baseName);
    const slots = entries.filter(e => targets.some(t => e.orig.name === t || e.orig.name.startsWith(t + '_SM_')));
    let options = (g.options || []).map((o, i) => ({ name: o.name, material: o.material ? findMaterial(all, baseName(o.material)) : null,
                                                     original: !o.material, index: i }));
    if (!opts.showUnavailable) options = options.filter(o => o.original || o.material);
    const d = options.findIndex(o => o.index === g.default);
    return { name: g.name, slots, options, selected: 0, initial: d > 0 && (options[d].original || options[d].material) ? d : 0 };
  }).filter(g => opts.showUnavailable || (g.slots.length && g.options.length > 1));
}

// ctx: { scene, entries, make, probeFor: () => (mesh => probe|null), library?: [materials] (material_library.js) }
// opts.showUnavailable: also list options whose material isn't in the export ("n/a") and groups with no mesh in the
// scene (author / debug view). Visitors only see what works.
export function createVariants(ctx, data, opts = {}) {
  const model = variantModel(data, ctx.entries, ctx.library, opts);

  function select(gi, oi) {
    const g = model[gi], o = g && g.options[oi];
    if (!o || (!o.original && !o.material)) return false;
    const probeFor = ctx.probeFor();
    for (const e of g.slots) {
      e.src = o.original ? e.orig : o.material;
      const mat = ctx.make(e.src, e.tex, e.lm, e.lmIndex, probeFor(e.mesh), null, e.mesh);
      if (Array.isArray(e.mesh.material)) e.mesh.material[e.slot] = mat; else e.mesh.material = mat;
    }
    g.selected = oi;
    redraw();
    return true;
  }

  // ---- pages: key -> { tab, page() } (panel_layout.js rows). The built-in ones first, then those of setPage()
  const pageDefs = new Map();
  const ORDER = ['options', 'tour', 'lights', 'scenes'];
  let page = null, sheet = 0, isOpen = false, layout = null, drawn = '', lights = null, scenes = null, tour = null;
  let pendingScene;                                    // the scenario being switched to (undefined: none)
  let inVR = false, toastState = null;
  const hovered = new Map(), listeners = new Set(), rightNow = () => performance.now();
  const view = createPanelView();
  ctx.scene.add(view.root, view.launcher);

  const keys = () => {
    const all = [...pageDefs.keys()], rank = k => (pageDefs.get(k).first ? -1 : ORDER.includes(k) ? ORDER.indexOf(k) : ORDER.length);
    return all.sort((a, b) => rank(a) - rank(b));
  };
  function addPage(key, def) {
    if (pageDefs.has(key)) return false;
    pageDefs.set(key, def);
    if (def.first || !page) page = key;
    if (!isOpen) page = keys()[0];
    redraw();
    return true;
  }

  // the panel's content, drawn again only when it changed
  function redraw() {
    if (!isOpen || !page) return;
    layout = layoutPanel({ tabs: keys().map(k => ({ id: k, label: pageDefs.get(k).tab })), active: page, page: pageDefs.get(page).page(), sheet });
    sheet = layout.sheet;
    const now = JSON.stringify([layout.regions, layout.texts]);
    if (now !== drawn || layout.pictures.length) { drawn = now; view.draw(layout); }
    // a highlighted button may have moved or gone
    for (const [id, r] of hovered) { const same = r && layout.regions.find(x => x.key === r.key && !x.disabled); hovered.set(id, same || null); view.mark(id, same || null); }
  }
  function show(open) {
    isOpen = open && !!page;
    view.body.visible = isOpen;
    if (!isOpen) { for (const id of hovered.keys()) view.mark(id, null); hovered.clear(); view.cursor(null); }
    sheet = 0; redraw();
    for (const f of listeners) f(isOpen);
  }
  function showPage(k) { page = k; sheet = 0; redraw(); }

  // ---- the pages
  if (model.length) addPage('options', { tab: 'Options', page: () => ({ title: 'Materials', rows: model.flatMap((g, gi) => {
    const cells = g.options.map((o, oi) => ({ text: o.name + (o.original || o.material ? '' : ' (n/a)'), selected: g.selected === oi,
                                              disabled: !o.original && !o.material, data: { gi, oi } }));
    // three in a row when the names are short enough for it
    return [{ type: 'label', text: g.name + (g.slots.length ? '' : ' (not in scene)') }, ...grid(cells, cells.length > 2 && cells.every(c => c.text.length <= 9) ? 3 : 2)];
  }) }) });

  // tour.js hands its API over: the stops, Previous / Next always in reach
  function setTour(t) {
    if (tour || !t || !t.stops || t.stops.length < 2) return;
    tour = t;
    addPage('tour', { tab: 'Tour', page: () => ({ title: 'Tour',
      rows: grid(t.stops.map((s, i) => ({ text: `${i + 1}. ${s.name}`, selected: t.index === i, data: { stop: i } })), 2),
      footer: { type: 'buttons', cells: [{ text: '‹ Previous', data: { nav: 'prev' } }, { text: 'Next ›', data: { nav: 'next' } }] } }) });
    t.onArrive(() => { redraw(); if (isOpen && !inVR && lastCamera) place(lastCamera, true); });   // on the desktop the panel comes along
  }

  // light_layers.js: per switch an on / off toggle and 0 / 50 / 100 %; All on / All off always in reach
  function setLights(l) {
    if (lights || !l || !l.slots || !l.slots.length) return;
    lights = l;
    addPage('lights', { tab: 'Lights', page: () => ({ title: 'Lights',
      rows: l.slots.map((s, si) => {
        const w = l.weight(si);
        return { type: 'buttons', cells: [{ text: s.name, toggle: true, selected: w > 0, w: 0.46, data: { si, act: 'toggle' } },
          ...[0, 0.5, 1].map(act => ({ text: `${Math.round(act * 100)}%`, selected: Math.abs(w - act) < 0.01, w: 0.18, data: { si, act } }))] };
      }),
      footer: { type: 'buttons', cells: [{ text: 'All on', data: { allLights: 1 } }, { text: 'All off', data: { allLights: 0 } }] } }) });
    l.onChange(redraw);
  }

  // light_layers.js lighting scenarios, the real bake first. A switch takes a moment (the probes are captured again):
  // its button shows "…" until it is done, the others don't respond meanwhile.
  function setScenes(l) {
    if (scenes || !l || !l.scenarios || l.scenarios.length < 2) return;
    scenes = l;
    addPage('scenes', { tab: 'Scenes', page: () => ({ title: 'Lighting', rows: grid(l.scenarios.map((s, scene) => ({
      text: s.label + (pendingScene === s.id ? ' …' : ''), selected: l.scenario() === s.id,
      disabled: pendingScene !== undefined && pendingScene !== s.id, data: { scene } })), 2) }) });
    l.onChange(redraw);
  }
  function pickScene(i) {
    const s = scenes.scenarios[i];
    if (!s || pendingScene !== undefined || scenes.scenario() === s.id) return false;
    pendingScene = s.id; redraw();
    scenes.setScenario(s.id).catch(e => console.warn('[webship] lighting scenario failed', e))
      .finally(() => { pendingScene = undefined; redraw(); });
    return true;
  }

  // generic page (Glass, Photo, Sound, Credits): def = { tab, title, items?: () => [{ id, label }], cols?, selected?(id),
  // disabled?(id), press?(id) -> bool, entries?: [{ title, sub }] (text), status?: () => text under them,
  // picture?: { canvas, size (mm), has() }, onChange?(cb), first?: true (its tab leads and the menu opens on it) }.
  // Returns { refresh }.
  function setPage(key, def) {
    if (!def || pageDefs.has(key)) return null;
    addPage(key, { tab: def.tab, first: def.first, def, page: () => {
      const cells = (def.items ? def.items() : []).map(it => ({ text: it.label, selected: !!(def.selected && def.selected(it.id)),
        disabled: !!(def.disabled && def.disabled(it.id)), data: { pg: key, id: it.id } }));
      const rows = [...(def.entries || []).map(e => ({ type: 'entry', ...e })), ...grid(cells, def.cols || 2)];
      if (def.status) for (const text of wrap(def.status(), 242)) rows.push({ type: 'text', text });
      if (def.picture && def.picture.has()) rows.push({ type: 'picture', size: def.picture.size, canvas: def.picture.canvas });
      return { title: def.title, rows };
    } });
    if (def.onChange) def.onChange(redraw);
    return { refresh: redraw };
  }

  model.forEach((g, gi) => { if (g.initial && g.slots.length) select(gi, g.initial); });   // variants.json "default"

  // ---- desktop: in front of the viewer, a little below the eyes, facing them
  let lastCamera = null;
  const q = new THREE.Quaternion(), v1 = new THREE.Vector3(), v2 = new THREE.Vector3();
  function place(camera, fresh = false) {
    lastCamera = camera;
    if (fresh) camera.updateWorldMatrix(true, false);    // the rig has just moved (a tour jump): the camera's world matrix is a frame old
    const head = camera.getWorldPosition(new THREE.Vector3());
    const fwd = new THREE.Vector3(0, 0, -1).applyQuaternion(camera.getWorldQuaternion(q));
    fwd.y = 0; fwd.normalize();
    view.root.scale.setScalar(1.4);
    view.root.position.copy(head).addScaledVector(fwd, 0.6); view.root.position.y -= 0.04;
    view.root.lookAt(head.x, view.root.position.y, head.z);
    view.root.updateMatrixWorld(true);
  }

  // phones and tablets: straight ahead and fitted to the screen, every frame. Nearer than the walker's radius (0.3 m), so
  // no wall gets in front of it
  const DOCK = 0.25;
  function dock(camera, heightPx) {
    if (!isOpen || inVR) return;
    camera.updateWorldMatrix(true, false);
    view.root.scale.setScalar(panelScale({ fov: camera.fov, aspect: camera.aspect, heightPx, dist: DOCK, w: PANEL.w / 1000, h: PANEL.h / 1000 }));
    camera.getWorldQuaternion(view.root.quaternion);
    view.root.position.set(0, 0, -DOCK).applyMatrix4(camera.matrixWorld);
    view.root.updateMatrixWorld(true);
  }

  // ---- headset: the panel lives on the left hand
  const goal = new THREE.Object3D(), launch = new THREE.Object3D();
  let placed = false;
  function enterVR(rig) {                              // children of the rig: a teleport or a turn carries them along
    inVR = true; placed = false; show(false);
    rig.add(view.root, view.launcher, goal, launch);
    view.root.scale.setScalar(1);
  }
  function leaveVR() {
    inVR = false; show(false); setToast(null); view.launcher.visible = false;
    ctx.scene.add(view.root, view.launcher);
  }
  // h: { hand: world position of the left palm / controller | null (not tracked: everything stays where it was),
  //      head: world position, yaw, isHand, palm: world point of the wrist button | null (palm not turned to the face),
  //      steady: a finger is at the panel }
  function updateVR(dt, h) {
    if (!inVR) return;
    view.tick();
    if (toastState && toastState.text instanceof Function) setToast(toastState.text, toastState.until, h);
    if (toastState && rightNow() > toastState.until) setToast(null);
    const parent = view.root.parent;
    if (h.hand) {
      goal.position.set(...besideHand(h.head.toArray(), h.hand.toArray(), h.yaw));
      parent.worldToLocal(goal.position); goal.updateMatrixWorld(true); goal.lookAt(h.head);
      // smoothed against the hand's tremor; slower while a finger presses, so the button doesn't run away from it
      const k = placed ? 1 - Math.exp(-dt / (h.steady ? 0.25 : 0.07)) : 1;
      view.root.position.lerp(goal.position, k); view.root.quaternion.slerp(goal.quaternion, k);
      placed = true;
    }
    view.launcher.visible = !!h.palm && !isOpen && placed && !!page;
    if (view.launcher.visible) {
      launch.position.copy(parent.worldToLocal(v2.copy(h.palm))); launch.updateMatrixWorld(true); launch.lookAt(h.head);
      view.launcher.position.copy(launch.position); view.launcher.quaternion.copy(launch.quaternion);
    }
    view.toast.visible = !!toastState && placed;
    // over the open panel; else beside the hand itself
    view.toast.position.set(isOpen ? 0 : -0.06, isOpen ? PANEL.h / 2000 + 0.028 : 0.05, 0.001);
    view.root.updateMatrixWorld(true);
  }
  // a short message on the left hand (VR has no page to show it on). text: a string ('first line\nsecond line'), or a
  // function of { isHand } for one that depends on what the visitor holds
  function setToast(text, until = 0, h = {}) {
    toastState = text ? { text, until } : null;
    if (!text) { view.toast.visible = false; drawnToast = ''; return; }
    const t = text instanceof Function ? text(h) : String(text);
    if (t !== drawnToast) { drawnToast = t; view.drawToast(t.split('\n')); }
  }
  let drawnToast = '';

  function hover(id, r) {
    if ((hovered.get(id) || null) === (r || null)) return false;
    hovered.set(id, r || null); view.mark(id, r || null);
    return !!r;
  }
  function press(r) {
    if (!r || r.disabled) return false;
    view.flash();
    const u = r.data;
    if (u.close) { show(false); return true; }
    if (u.tab) { showPage(u.tab); return true; }
    if (u.sheet != null) { sheet = u.sheet; redraw(); return true; }
    if (u.si != null) { if (u.act === 'toggle') lights.toggle(u.si); else lights.set(u.si, u.act); redraw(); return true; }
    if (u.allLights != null) { lights.all(u.allLights); redraw(); return true; }
    if (u.pg) { const d = pageDefs.get(u.pg).def; const done = !!d.press && d.press(u.id) !== false; redraw(); return done; }
    if (u.scene != null) return pickScene(u.scene);
    if (u.stop != null) { tour.goTo(u.stop); return true; }
    if (u.nav) { if (u.nav === 'prev') tour.prev(); else tour.next(); return true; }
    return select(u.gi, u.oi);
  }

  return {
    model, select, panel: view.root, setTour, setLights, setScenes, setPage, hover, press,
    enterVR, leaveVR, updateVR, dock,
    visible: () => isOpen,
    page: () => page, regions: () => (isOpen ? layout.regions : []),
    onToggle: f => listeners.add(f),
    toast: (text, ms = 3500) => setToast(text, text ? rightNow() + ms : 0),
    // the visitor was moved (a jump): the desktop panel comes along (in VR it is on the hand anyway)
    follow() { if (isOpen && !inVR && lastCamera) place(lastCamera, true); },
    toggle(camera, open = !isOpen) { show(open); if (isOpen && !inVR) place(camera); },
    // what a ray meets: { region | null, x, y, distance }, or null when it misses the panel
    rayAt(raycaster) {
      if (!isOpen || !raycaster) return null;
      const p = view.rayHit(raycaster.ray);
      return p && { ...p, region: regionAt(layout.regions, p.x, p.y) };
    },
    hit(raycaster) { const p = this.rayAt(raycaster); return p && p.region; },
    // a fingertip (world): { region (the nearest within `slack` mm) | null, x, y, z (m in front), over (within the panel + 30 mm) }
    fingerAt(point, slack = 6) {
      if (!isOpen) return null;
      const p = view.toPanel(point);
      return { ...p, region: nearestRegion(layout.regions, p.x, p.y, slack), over: p.x > -30 && p.x < PANEL.w + 30 && p.y > -30 && p.y < PANEL.h + 30 };
    },
    cursor: (x, y) => view.cursor(x, y),
    launcher: view.launcher,
    summary: () => model.map(g => `${g.name}: ${g.slots.length} slots, ` +
      `${g.options.filter(o => o.original || o.material).length}/${g.options.length} options`).join('; '),
  };
}
