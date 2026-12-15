// Variant menu (variants.json "groups", the same file the Unreal APK's AWebShipVariantMenu reads).
// Each group swaps every material slot whose material is one of its targets; option material null = original.
// Materials are matched by name in the glTF: UE asset "/Game/.../M_Floor.M_Floor" → glTF material "M_Floor"; the
// exporter names a material instance baked for one mesh "<MI>_<Mesh>" (MI_Sofa → MI_Sofa_SM_Sofa), so a prefix
// match is accepted. An option whose material isn't in the scene file is shown greyed out (not exported).
// The lightmap of each slot is kept: only the surface changes (like UE swapping a material on a static mesh).
// Option materials no mesh wears come from the material library (material_library.js: the export's WS_MatLib_ swatches,
// removed at load), ctx.library. A group's "default" (an option index) is selected when the menu is made.
// The panel is built in 3D (works the same on the desktop and in the headset) from canvas-texture buttons.
// A second page, "Tour" (the stops of tour.js as buttons + Previous / Next), is added by setTour(), a third, "Lights"
// (light_layers.js: per switch a toggle + 0 / 50 / 100 %, then All on / All off), by setLights(), a fourth, "Scenes"
// (light_layers.js lighting scenarios: one button per scenario, the real bake first), by setScenes(); a tab row above
// each page switches between them when there is more than one. setPage() adds the others (Glass, Photo, Sound, Credits;
// Rooms, rooms.js, first: its tab leads and the menu opens on it).
import * as THREE from 'three';

// GAP / ROW - BTN_H >= 12 mm between buttons (Meta hands UI: minimum spacing between adjacent targets)
const W = 0.56, ROW = 0.062, BTN_H = 0.048, GAP = 0.012, PAD = 0.02, TITLE_H = 0.034;
const PX = 1400;                                      // canvas pixels per metre
const TAB_H = ROW + PAD, SLOTS = 16;                  // tab strip above a page (when there is a tour); tour stop buttons per page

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
  // ---- Tour page: tour.js hands its API over through setTour() (the stops as buttons + Previous / Next). With variant
  // groups too, a tab row above each page switches between them; with none only the tour is shown.
  const tourPanel = new THREE.Group();
  tourPanel.name = 'WS_TourMenu';
  tourPanel.visible = false;
  const tourButtons = [];
  let tour = null, tourH = 0, tourOffset = 0, page = 'options', isOpen = false, lastCamera = null;
  const lightsPanel = new THREE.Group();
  lightsPanel.name = 'WS_LightsMenu';
  lightsPanel.visible = false;
  const lightButtons = [];
  let lights = null, lightsH = 0;
  const scenesPanel = new THREE.Group();
  scenesPanel.name = 'WS_ScenesMenu';
  scenesPanel.visible = false;
  const sceneButtons = [];
  let scenes = null, scenesH = 0, pendingScene;            // pendingScene: the scenario being switched to (undefined: none)
  // pages added by setPage() (Glass, Photo): key -> { def, panel, buttons, H, ... }; their tabs follow the built-in ones
  const custom = new Map();
  const TAB_TEXT = { options: 'Options', tour: 'Tour', lights: 'Lights', scenes: 'Scenes' };
  // a page added with def.first (Rooms, rooms.js) comes before the built-in ones: where a visitor goes first
  const firsts = () => [...custom].filter(([, c]) => c.def.first).map(([k]) => k);
  const pages = () => [...firsts(), model.length && 'options', tour && 'tour', lights && 'lights', scenes && 'scenes',
                       ...[...custom.keys()].filter(k => !custom.get(k).def.first)].filter(Boolean);
  const PAGE = () => ({ options: [panel, buttons, H], tour: [tourPanel, tourButtons, tourH], lights: [lightsPanel, lightButtons, lightsH],
                        scenes: [scenesPanel, sceneButtons, scenesH],
                        ...Object.fromEntries([...custom].map(([k, c]) => [k, [c.panel, c.buttons, c.H]])) });
  const hovered = new Map();                           // pointer id → button

  function addButton(parent, list, x, yTop, w, data) {
    const m = new THREE.Mesh(new THREE.PlaneGeometry(w, BTN_H), new THREE.MeshBasicMaterial({ transparent: true, toneMapped: false }));
    m.position.set(x, yTop - ROW / 2, 0.002);
    m.renderOrder = 12;
    m.userData = { ...data, w };
    parent.add(m); list.push(m);
    return m;
  }
  // two equal buttons side by side: x of column 0 / 1 and their width
  const half = () => { const w = (W - 2 * PAD - GAP) / 2; return { w, x: c => -W / 2 + PAD + w / 2 + c * (w + GAP) }; };
  function addTabs(parent, list, tabs) {
    const strip = new THREE.Mesh(new THREE.PlaneGeometry(W, TAB_H),
      new THREE.MeshBasicMaterial({ color: 0x15171a, transparent: true, opacity: 0.88, toneMapped: false }));
    strip.position.y = TAB_H / 2; strip.renderOrder = 10; strip.userData.tabStrip = true;
    parent.add(strip);
    const w = (W - 2 * PAD - (tabs.length - 1) * GAP) / tabs.length;
    tabs.forEach((tab, c) => addButton(parent, list, -W / 2 + PAD + w / 2 + c * (w + GAP), TAB_H / 2 + ROW / 2, w, { tab }));
  }
  // the tab row of every page, rebuilt when a page arrives (one tab per page; none with a single page)
  function rebuildTabs() {
    const tabs = pages();
    if (!tabs.includes(page)) page = tabs[0] || 'options';
    for (const [p, list] of Object.values(PAGE())) {
      for (const o of [...p.children]) {
        if (!o.userData.tabStrip && !o.userData.tab) continue;
        p.remove(o); o.geometry.dispose(); if (o.material.map) o.material.map.dispose(); o.material.dispose();
      }
      for (let i = list.length - 1; i >= 0; i--) if (list[i].userData.tab) list.splice(i, 1);
      if (tabs.length > 1) addTabs(p, list, tabs);
    }
  }

  function redraw() {
    if (tour && tour.index >= 0) tourOffset = Math.floor(tour.index / SLOTS) * SLOTS;
    const hov = new Set(hovered.values());
    for (const b of buttons.concat(tourButtons, lightButtons, sceneButtons, ...[...custom.values()].map(c => c.buttons))) {
      const u = b.userData;
      let text, selected = false, disabled = false;
      if (u.tab) { text = TAB_TEXT[u.tab] || custom.get(u.tab).def.tab; selected = page === u.tab; }
      else if (u.pg) {
        const d = custom.get(u.pg).def, it = d.items()[u.pi];
        b.visible = !!it;
        if (!it) continue;
        text = it.label; selected = !!d.selected && d.selected(it.id); disabled = !!(d.disabled && d.disabled(it.id));
      }
      else if (u.scene !== undefined) {
        const s = scenes.scenarios[u.scene];
        text = s.label + (pendingScene === s.id ? ' …' : '');
        selected = scenes.scenario() === s.id;
        disabled = pendingScene !== undefined && pendingScene !== s.id;
      }
      else if (u.si != null) {
        const w = lights.weight(u.si);
        if (u.act === 'toggle') { text = lights.slots[u.si].name; selected = w > 0; }
        else { text = `${Math.round(u.act * 100)} %`; selected = Math.abs(w - u.act) < 0.01; }
      } else if (u.allLights != null) text = u.allLights ? 'All on' : 'All off';
      else if (u.slot != null) {
        const i = tourOffset + u.slot, st = tour && tour.stops[i];
        b.visible = !!st;
        if (!st) continue;
        text = `${i + 1}. ${st.name}`; selected = tour.index === i;
      } else if (u.nav) text = u.nav === 'prev' ? '‹ Previous' : 'Next ›';
      else {
        const g = model[u.gi], o = g.options[u.oi];
        disabled = !o.original && !o.material;
        text = o.name + (disabled ? ' (n/a)' : ''); selected = g.selected === u.oi;
      }
      const state = `${text}|${selected}|${hov.has(b)}|${disabled}`;
      if (u.state === state) continue;
      u.state = state;
      if (b.material.map) b.material.map.dispose();
      b.material.map = label(text, u.w, BTN_H, { selected, hover: hov.has(b), disabled });
      b.material.needsUpdate = true;
    }
  }

  function setTour(t) {
    if (tour || !t || !t.stops || t.stops.length < 2) return;
    tour = t;
    const n = Math.min(SLOTS, t.stops.length), rows = Math.ceil(n / 2);
    tourH = PAD * 2 + TITLE_H + (rows + 1) * ROW;
    const bgT = new THREE.Mesh(new THREE.PlaneGeometry(W, tourH),
      new THREE.MeshBasicMaterial({ color: 0x15171a, transparent: true, opacity: 0.88, toneMapped: false }));
    bgT.position.y = -tourH / 2; bgT.renderOrder = 10;
    tourPanel.add(bgT);
    const tt = new THREE.Mesh(new THREE.PlaneGeometry(W - 2 * PAD, TITLE_H),
      new THREE.MeshBasicMaterial({ map: label('Tour: jump to a view', W - 2 * PAD, TITLE_H, { title: true }), transparent: true, toneMapped: false }));
    tt.position.set(0, -PAD - TITLE_H / 2, 0.001); tt.renderOrder = 11;
    tourPanel.add(tt);
    const h = half();
    for (let i = 0; i < n; i++) addButton(tourPanel, tourButtons, h.x(i % 2), -PAD - TITLE_H - Math.floor(i / 2) * ROW, h.w, { slot: i });
    ['prev', 'next'].forEach((nav, c) => addButton(tourPanel, tourButtons, h.x(c), -PAD - TITLE_H - rows * ROW, h.w, { nav }));
    ctx.scene.add(tourPanel);
    rebuildTabs();
    t.onArrive(() => { redraw(); if (isOpen && lastCamera) place(lastCamera, true); });   // the viewer moved: bring the panel along
    redraw();
    sync();
  }

  // ---- Lights page: light_layers.js hands its API over through setLights() (one row per switch: the switch's name as a
  // toggle, then 0 / 50 / 100 %; a last row All on / All off)
  function setLights(l) {
    if (lights || !l || !l.slots || !l.slots.length) return;
    lights = l;
    const n = l.slots.length;
    lightsH = PAD * 2 + TITLE_H + (n + 1) * ROW;
    const bgL = new THREE.Mesh(new THREE.PlaneGeometry(W, lightsH),
      new THREE.MeshBasicMaterial({ color: 0x15171a, transparent: true, opacity: 0.88, toneMapped: false }));
    bgL.position.y = -lightsH / 2; bgL.renderOrder = 10;
    lightsPanel.add(bgL);
    const tt = new THREE.Mesh(new THREE.PlaneGeometry(W - 2 * PAD, TITLE_H),
      new THREE.MeshBasicMaterial({ map: label('Lights', W - 2 * PAD, TITLE_H, { title: true }), transparent: true, toneMapped: false }));
    tt.position.set(0, -PAD - TITLE_H / 2, 0.001); tt.renderOrder = 11;
    lightsPanel.add(tt);
    const inner = W - 2 * PAD - 3 * GAP, nameW = inner * 0.46, stepW = (inner - nameW) / 3;
    for (let si = 0; si < n; si++) {
      const yTop = -PAD - TITLE_H - si * ROW;
      addButton(lightsPanel, lightButtons, -W / 2 + PAD + nameW / 2, yTop, nameW, { si, act: 'toggle' });
      [0, 0.5, 1].forEach((act, c) => addButton(lightsPanel, lightButtons,
        -W / 2 + PAD + nameW + GAP + stepW / 2 + c * (stepW + GAP), yTop, stepW, { si, act }));
    }
    const h = half();
    [1, 0].forEach((allLights, c) => addButton(lightsPanel, lightButtons, h.x(c), -PAD - TITLE_H - n * ROW, h.w, { allLights }));
    ctx.scene.add(lightsPanel);
    rebuildTabs();
    l.onChange(() => redraw());
    redraw();
    sync();
  }

  // ---- Scenes page: light_layers.js lighting scenarios through setScenes() (one button per scenario, two per row; the
  // real bake first). A switch takes a moment (the probes are captured again): its button shows "…" until it is done,
  // the others are greyed and don't respond meanwhile.
  function setScenes(l) {
    if (scenes || !l || !l.scenarios || l.scenarios.length < 2) return;
    scenes = l;
    const n = l.scenarios.length, rows = Math.ceil(n / 2);
    scenesH = PAD * 2 + TITLE_H + rows * ROW;
    const bgS = new THREE.Mesh(new THREE.PlaneGeometry(W, scenesH),
      new THREE.MeshBasicMaterial({ color: 0x15171a, transparent: true, opacity: 0.88, toneMapped: false }));
    bgS.position.y = -scenesH / 2; bgS.renderOrder = 10;
    scenesPanel.add(bgS);
    const tt = new THREE.Mesh(new THREE.PlaneGeometry(W - 2 * PAD, TITLE_H),
      new THREE.MeshBasicMaterial({ map: label('Lighting', W - 2 * PAD, TITLE_H, { title: true }), transparent: true, toneMapped: false }));
    tt.position.set(0, -PAD - TITLE_H / 2, 0.001); tt.renderOrder = 11;
    scenesPanel.add(tt);
    const h = half();
    for (let i = 0; i < n; i++) addButton(scenesPanel, sceneButtons, h.x(i % 2), -PAD - TITLE_H - Math.floor(i / 2) * ROW, h.w, { scene: i });
    ctx.scene.add(scenesPanel);
    rebuildTabs();
    l.onChange(() => redraw());
    redraw();
    sync();
  }
  function pickScene(i) {
    const s = scenes.scenarios[i];
    if (!s || pendingScene !== undefined || scenes.scenario() === s.id) return false;
    pendingScene = s.id; redraw();
    scenes.setScenario(s.id).catch(e => console.warn('[webship] lighting scenario failed', e))
      .finally(() => { pendingScene = undefined; redraw(); });
    return true;
  }

  // ---- generic page (Glass, Photo, Rooms): def = { tab, title, items: () => [{ id, label }], cols?, selected?(id), disabled?(id),
  // press(id) -> bool, status?: () => text under the buttons, picture?: { canvas, size, has() } (a QR code), onChange(cb),
  // first?: true (its tab first, and the page the menu opens on) }.
  // The button count is fixed when the page is added (def.max); items() may return fewer. Returns { refresh }.
  function setPage(key, def) {
    if (custom.has(key) || !def) return null;
    const cols = def.cols || 2, n = def.max || def.items().length, rows = Math.ceil(n / cols);
    const pic = def.picture ? def.picture.size + PAD : 0;
    const c = { def, panel: new THREE.Group(), buttons: [], H: PAD * 2 + TITLE_H + rows * ROW + (def.status ? TITLE_H : 0) + pic };
    c.panel.name = 'WS_Menu_' + key; c.panel.visible = false;
    const bgC = new THREE.Mesh(new THREE.PlaneGeometry(W, c.H),
      new THREE.MeshBasicMaterial({ color: 0x15171a, transparent: true, opacity: 0.88, toneMapped: false }));
    bgC.position.y = -c.H / 2; bgC.renderOrder = 10;
    c.panel.add(bgC);
    const tt = new THREE.Mesh(new THREE.PlaneGeometry(W - 2 * PAD, TITLE_H),
      new THREE.MeshBasicMaterial({ map: label(def.title, W - 2 * PAD, TITLE_H, { title: true }), transparent: true, toneMapped: false }));
    tt.position.set(0, -PAD - TITLE_H / 2, 0.001); tt.renderOrder = 11;
    c.panel.add(tt);
    const bw = (W - 2 * PAD - (cols - 1) * GAP) / cols;
    for (let i = 0; i < n; i++) {
      addButton(c.panel, c.buttons, -W / 2 + PAD + bw / 2 + (i % cols) * (bw + GAP), -PAD - TITLE_H - Math.floor(i / cols) * ROW, bw, { pg: key, pi: i });
    }
    const below = -PAD - TITLE_H - rows * ROW;
    if (def.status) {
      c.statusMesh = new THREE.Mesh(new THREE.PlaneGeometry(W - 2 * PAD, TITLE_H),
        new THREE.MeshBasicMaterial({ transparent: true, toneMapped: false }));
      c.statusMesh.position.set(0, below - TITLE_H / 2, 0.001); c.statusMesh.renderOrder = 11;
      c.panel.add(c.statusMesh);
    }
    if (def.picture) {
      c.picMesh = new THREE.Mesh(new THREE.PlaneGeometry(def.picture.size, def.picture.size),
        new THREE.MeshBasicMaterial({ toneMapped: false }));
      c.picMesh.position.set(0, below - (def.status ? TITLE_H : 0) - PAD / 2 - def.picture.size / 2, 0.002); c.picMesh.renderOrder = 12;
      c.picMesh.visible = false;
      c.panel.add(c.picMesh);
    }
    custom.set(key, c);
    if (def.first) page = key;
    ctx.scene.add(c.panel);
    c.refresh = () => {
      if (c.statusMesh) {
        const t = def.status();
        if (c.statusText !== t) {
          c.statusText = t;
          if (c.statusMesh.material.map) c.statusMesh.material.map.dispose();
          c.statusMesh.material.map = label(t, W - 2 * PAD, TITLE_H, { title: true });
          c.statusMesh.material.needsUpdate = true;
        }
      }
      if (c.picMesh) {
        const has = !!def.picture.has();
        c.picMesh.visible = has;
        if (has) {
          if (!c.picMesh.material.map) { c.picMesh.material.map = new THREE.CanvasTexture(def.picture.canvas); c.picMesh.material.needsUpdate = true; }
          c.picMesh.material.map.needsUpdate = true;
        }
      }
      redraw();
    };
    rebuildTabs();
    if (def.onChange) def.onChange(c.refresh);
    c.refresh();
    sync();
    return { refresh: c.refresh };
  }

  const sync = () => { const P = PAGE(); for (const k in P) P[k][0].visible = isOpen && page === k; };
  const active = () => PAGE()[page][1].filter(b => b.visible);
  function showPage(p) {
    page = p; hovered.clear(); sync(); redraw();
    if (isOpen && lastCamera) place(lastCamera);
  }

  redraw();
  ctx.scene.add(panel);
  model.forEach((g, gi) => { if (g.initial && g.slots.length) select(gi, g.initial); });   // variants.json "default"

  const q = new THREE.Quaternion(), box = new THREE.Box3();
  // in front of the viewer, a little below the eyes, facing them
  function place(camera, fresh = false) {
    lastCamera = camera;
    if (fresh) camera.updateWorldMatrix(true, false);    // the rig has just moved (a tour jump): the camera's world matrix is a frame old
    const head = camera.getWorldPosition(new THREE.Vector3());
    const fwd = new THREE.Vector3(0, 0, -1).applyQuaternion(camera.getWorldQuaternion(q));
    fwd.y = 0; fwd.normalize();
    const [p, , h] = PAGE()[page];
    p.position.copy(head).addScaledVector(fwd, 0.6);
    p.position.y = head.y + h / 2 - 0.12;
    p.lookAt(head.x, p.position.y, head.z);
    p.updateMatrixWorld(true);
  }
  return {
    model, select, panel, setTour, setLights, setScenes, setPage,
    visible: () => isOpen,
    // the visitor was moved (a room jump, rooms.js): an open panel comes along, in front of them again
    follow() { if (isOpen && lastCamera) place(lastCamera, true); },
    toggle(camera, open = !isOpen) {
      isOpen = open; sync();
      if (!open) { hovered.clear(); redraw(); return; }
      place(camera); redraw();
    },
    hit(raycaster) {
      if (!isOpen || !raycaster) return null;
      const h = raycaster.intersectObjects(active(), false)[0];
      return h ? h.object : null;
    },
    hover(id, button) {
      if ((hovered.get(id) || null) === (button || null)) return;
      if (button) hovered.set(id, button); else hovered.delete(id);
      redraw();
    },
    press(button) {
      if (!button) return false;
      const u = button.userData;
      if (u.tab) { showPage(u.tab); return true; }
      if (u.si != null) { if (u.act === 'toggle') lights.toggle(u.si); else lights.set(u.si, u.act); return true; }
      if (u.allLights != null) { lights.all(u.allLights); return true; }
      if (u.pg) { const d = custom.get(u.pg).def, it = d.items()[u.pi]; return !!it && d.press(it.id) !== false; }
      if (u.scene !== undefined) return pickScene(u.scene);
      if (u.slot != null) { const i = tourOffset + u.slot; if (tour && tour.stops[i]) { tour.goTo(i); return true; } return false; }
      if (u.nav) { if (u.nav === 'prev') tour.prev(); else tour.next(); return true; }
      return select(u.gi, u.oi);
    },
    // the button nearest to a point (hand), within dist; null if none
    near(point, dist) {
      if (!isOpen) return null;
      let best = null, bestD = dist;
      for (const b of active()) {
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
