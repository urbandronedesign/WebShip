// Writes Docs/ux/XR_DESIGN_SYSTEM.html: the design system of the menu in the headset, one file that opens without a server.
//   node Tools/three/design_doc.mjs [--scene <folder of xr_session.mjs shots>]
// The values and the pictures come from the viewer's own code (panel_layout.js, panel_view.js, xr.js): run it again after a
// change there. --scene takes new pictures of the menu in a room; without it the ones in Docs/ux/xr are kept. Those are
// published with the repository: only from a scene that may be.
import fs from 'node:fs'; import http from 'node:http'; import os from 'node:os'; import path from 'node:path';
import { fileURLToPath } from 'node:url';
import puppeteer from 'puppeteer-core'; import sharp from 'sharp';
import { PANEL, POKE, BESIDE } from './viewer/panel_layout.js';
import { THEME, TYPE, PARTS } from './viewer/panel_view.js';
import { findChrome } from './tests/visual/shots.mjs';

const here = path.dirname(fileURLToPath(import.meta.url)), docs = path.resolve(here, '..', '..', 'Docs', 'ux');
const i = process.argv.indexOf('--scene'), sceneDir = i > 0 ? process.argv[i + 1] : null;
const rooms = path.join(docs, 'xr');
if (sceneDir) {
  fs.mkdirSync(rooms, { recursive: true });
  for (const [from, to] of [['3_palm', 'palm'], ['4_menu', 'menu'], ['touch_iddark', 'touch'], ['8_ray', 'ray']])
    await sharp(path.join(sceneDir, from + '.png')).extract({ left: 0, top: 160, width: 740, height: 555 }).jpeg({ quality: 82 }).toFile(path.join(rooms, to + '.jpg'));
}
const xrSource = fs.readFileSync(path.join(here, 'viewer', 'xr.js'), 'utf8');
const xr = name => { const m = new RegExp(`\\b${name} = ([\\d.]+)`).exec(xrSource); if (!m) throw new Error(`xr.js: ${name} not found`); return Number(m[1]); };

// ---- pictures drawn by the panel's own code
const srv = http.createServer((q, r) => {
  const u = q.url.split('?')[0];
  if (u === '/') { r.writeHead(200, { 'content-type': 'text/html' }); return r.end('<script type="importmap">{"imports":{"three":"/node_modules/three/build/three.module.js"}}</script>'); }
  fs.readFile(path.join(here, path.normalize(u)), (e, b) => { r.writeHead(e ? 404 : 200, { 'content-type': 'text/javascript' }); r.end(e ? '' : b); });
});
await new Promise(r => srv.listen(0, '127.0.0.1', r));
const browser = await puppeteer.launch({ executablePath: findChrome(), headless: 'new', userDataDir: fs.mkdtempSync(path.join(os.tmpdir(), 'ws-doc-')) });
let pic;
try {
  const page = await browser.newPage();
  await page.goto(`http://127.0.0.1:${srv.address().port}/`);
  pic = await page.evaluate(async () => {
    const { layoutPanel, grid } = await import('/viewer/panel_layout.js'), { createPanelView } = await import('/viewer/panel_view.js');
    const v = createPanelView(), out = {}, image = m => m.material.map.image.toDataURL('image/png');
    const tabs = [['options', 'Options'], ['tour', 'Tour'], ['lights', 'Lights'], ['scenes', 'Scenes'], ['glass', 'Glass'], ['photo', 'Photo'], ['sound', 'Sound'], ['credits', 'Credits']].map(([id, label]) => ({ id, label }));
    let n = 0; const cell = (text, o = {}) => ({ text, data: { n: n++ }, ...o });
    const draw = (name, active, page) => { v.draw(layoutPanel({ tabs, active, page })); out[name] = image(v.body); };
    draw('options', 'options', { title: 'Materials', rows: [{ type: 'label', text: 'Floor' }, ...grid([cell('Oak', { selected: true }), cell('Kitchen wood'), cell('Marble')], 2),
      { type: 'label', text: 'Walls' }, ...grid([cell('White', { selected: true }), cell('Linen'), cell('Clay')], 3), { type: 'label', text: 'Sofa' }, ...grid([cell('Wool'), cell('Leather')], 2)] });
    draw('tour', 'tour', { title: 'Tour', rows: grid(['Start', 'Entrance', 'Main hall', 'Mezzanine', 'Red island', 'Workshop', 'Courtyard', 'North wall'].map((t, i) => cell(`${i + 1}. ${t}`, { selected: i === 2 })), 2),
      footer: { type: 'buttons', cells: [cell('‹ Previous'), cell('Next ›')] } });
    const light = (name, w) => ({ type: 'buttons', cells: [cell(name, { toggle: true, selected: w > 0, w: 0.46 }), ...[0, 0.5, 1].map(a => cell(`${a * 100}%`, { selected: a === w, w: 0.18 }))] });
    draw('lights', 'lights', { title: 'Lights', rows: [light('Ceiling', 1), light('Spots', 0.5), light('Desk lamp', 0)], footer: { type: 'buttons', cells: [cell('All on'), cell('All off')] } });
    draw('credits', 'credits', { title: 'Credits', rows: [{ type: 'entry', title: 'Lounge chair', sub: 'Author name, CC BY 4.0' }, { type: 'entry', title: 'Potted plant (x3)', sub: 'Author name, CC BY 4.0' }, { type: 'text', text: '2 models: names, authors and licences as' }, { type: 'text', text: 'published on Sketchfab' }] });
    draw('states', 'scenes', { title: 'Lighting', rows: grid([cell('Day', { disabled: true }), cell('Evening …', { selected: true }), cell('Night', { disabled: true })], 2) });
    v.drawToast(['Menu: turn your left palm toward you', 'then touch the blue button']); out.hint = image(v.toast);
    v.drawToast(['3. Main hall']); out.message = image(v.toast);
    out.launcher = image(v.launcher);
    return out;
  });
} finally { await browser.close(); srv.close(); }

const lum = h => { const c = [1, 3, 5].map(k => parseInt(h.slice(k, k + 2), 16) / 255).map(v => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)); return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]; };
const contrast = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
const D = 0.55, deg = mm => (2 * Math.atan(mm / 2000 / D) * 180 / Math.PI).toFixed(1) + '°';
const angle = c => Math.round(Math.acos(c) * 180 / Math.PI);
const T = THEME, room = n => { const f = path.join(rooms, n + '.jpg'); return fs.existsSync(f) ? 'data:image/jpeg;base64,' + fs.readFileSync(f).toString('base64') : null; };
const rows = l => l.map(r => '<tr>' + r.map(c => `<td>${c}</td>`).join('') + '</tr>').join('');
const table = (head, l) => `<div class="scroll"><table><thead><tr>${head.map(h => `<th>${h}</th>`).join('')}</tr></thead><tbody>${rows(l)}</tbody></table></div>`;
const fig = (src, text, cls = '') => (src ? `<figure class="${cls}"><img src="${src}" alt="${text}"><figcaption>${text}</figcaption></figure>` : '');
const COLORS = [['surface', 'Panel, messages'], ['rail', 'Tab column'], ['button', 'Buttons at rest'], ['disabled', 'Buttons that do not respond'], ['line', 'Outer border'], ['accent', 'What is chosen, and the wrist button. Nothing else'], ['text', 'Main text and icons'], ['dim', 'Labels, tabs at rest, second lines'], ['off', 'Text of a disabled button']];
const USE = { title: 'Page title', button: 'Buttons', toggle: 'Switch names', entry: 'Name in a list', tab: 'Tabs', label: 'Group names', count: 'Sheet counter', text: 'Explanations', sub: 'Second line in a list', message: 'Message, first line', messageSub: 'Message, second line' };

const html = `<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>WebShip XR menu: design system</title>
<!-- made by Tools/three/design_doc.mjs: change that script or the viewer's code, not this file -->
<style>
:root{--ink:#1b2028;--dim:#59626f;--line:#dde1e7;--bg:#fff;--soft:#f4f6f9;--accent:${T.accent}}
@media(prefers-color-scheme:dark){:root{--ink:#eef1f5;--dim:#a5aebb;--line:#303743;--bg:#111419;--soft:#1a1e26}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.6 ${T.font.replace(/"/g, "'")}}
main{max-width:980px;margin:0 auto;padding:56px 24px 96px}h1{font-size:34px;line-height:1.2;margin:0 0 8px}h2{font-size:23px;margin:56px 0 12px;padding-top:20px;border-top:1px solid var(--line)}h3{font-size:17px;margin:28px 0 6px}
p,ul,ol{max-width:70ch}.lead{color:var(--dim);font-size:18px}img{max-width:100%;display:block}figure{margin:0}figcaption{color:var(--dim);font-size:14px;margin-top:8px}
.two{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:24px;margin:20px 0}.room img{border-radius:10px}.small img{width:200px}.mid img{max-width:640px}.round img{width:96px;border-radius:50%}
.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:15px;margin:12px 0}th{text-align:left;color:var(--dim);font-weight:600;font-size:13px}td,th{padding:8px 14px 8px 0;border-bottom:1px solid var(--line);vertical-align:top}
code{font:13.5px ui-monospace,Consolas,monospace;background:var(--soft);padding:1px 5px;border-radius:4px}pre{background:var(--soft);padding:16px;border-radius:8px;overflow-x:auto}pre code{padding:0;background:none}
.sw{display:inline-block;width:44px;height:26px;border-radius:6px;border:1px solid var(--line);vertical-align:middle}
nav{columns:2;margin:28px 0;font-size:15px}nav a{color:inherit;display:block;padding:2px 0}@media(max-width:600px){nav{columns:1}}
</style></head><body><main>
<h1>WebShip XR menu: design system</h1>
<p class="lead">How the menu looks and behaves in the headset, and the rules for adding to it.</p>
<nav>${[['idea', 'Principles'], ['place', 'Where it lives'], ['use', 'Using it'], ['anatomy', 'Panel layout'], ['colour', 'Colour'], ['type', 'Text sizes'], ['parts', 'Components'], ['feedback', 'Feedback and motion'], ['words', 'Wording'], ['add', 'Adding a page'], ['open', 'Still to check in the headset']].map(([a, t]) => `<a href="#${a}">${t}</a>`).join('')}</nav>

<h2 id="idea">Principles</h2>
<ol>
<li><b>The scene comes first.</b> Nothing is fixed to the view. The menu exists only when the visitor asks for it.</li>
<li><b>Everything is on the left hand.</b> Menu, hint, messages, photo link, loading progress: one place to look. The right hand does the pressing.</li>
<li><b>Opening is deliberate.</b> The palm has to face the visitor. Pinching while talking or pointing opens nothing.</li>
<li><b>Touch it like a real thing.</b> A fingertip presses a button. Ray and pinch, or ray and trigger, do the same from further away.</li>
<li><b>Never by colour alone.</b> A chosen option is blue and has a check mark. A refused teleport target is red and a cross. Tabs and the narrow 0 / 50 / 100 % buttons have no room for the mark: there the blue is also much lighter than the buttons around it.</li>
<li><b>One colour means one thing.</b> Blue is what is chosen, or the way in.</li>
</ol>

<h2 id="place">Where it lives</h2>
<div class="two">${fig(room('palm'), 'Left palm toward the face: the wrist button appears.', 'room')}${fig(room('menu'), 'The panel stands beside the hand, on the inner side.', 'room')}</div>
${table(['What', 'Value', 'Why'], [
  ['Position', `${BESIDE.side * 100} cm to the inner side of the left palm, ${BESIDE.up * 100} cm above it`, 'The two hands stay apart, so the headset keeps tracking both'],
  ['Direction', 'Always turned to the face', 'Readable however the wrist is rolled'],
  ['Side', 'Taken from head to hand, not from the gaze', 'Looking around does not swing the panel'],
  ['Hand not tracked', 'The panel stays where it was', 'The right hand often hides the left one while it presses'],
  ['Teleport, turn', 'The panel moves with the visitor', 'It is never left behind'],
  ['Desktop (V key)', '60 cm in front of the camera, 1.4 times larger', 'The same panel, used with the mouse']])}

<h2 id="use">Using it</h2>
<div class="two">${fig(room('touch'), 'Touching a button with the right index finger.', 'room')}${fig(room('ray'), 'The same panel at the left controller, with the right ray.', 'room')}</div>
${table(['To', 'Hands', 'Controllers'], [
  ['Open the menu', 'Left palm to the face, then touch the wrist button. One-handed: pinch the left hand, palm to the face', 'X on the left controller'],
  ['Press a button', 'Touch it with the right index finger; or point the right hand and pinch', 'Point the right controller, press the trigger'],
  ['Close the menu', 'The x, or the left pinch again', 'The x, or X again'],
  ['Teleport', 'Hold a right pinch away from the menu, release to go', 'Right stick forward, release to go']])}
<h3>Limits used by the code</h3>
${table(['Gesture', 'Value'], [
  ['Palm faces the visitor', `within ${angle(xr('PALM_ON'))}°, lost beyond ${angle(xr('PALM_OFF'))}°`],
  ['Touch', `fingertip ${POKE.touch * 1000} mm from the surface. It must come back ${POKE.arm * 1000} mm before the next press`],
  ['Pinch', `thumb and index closer than ${xr('PINCH_ON') * 100} cm, released beyond ${xr('PINCH_OFF') * 100} cm`],
  ['Finger instead of ray', `within ${xr('FINGER_NEAR') * 100} cm of the panel`]])}
<p>A finger that rests on the panel, slides along it or comes through from behind presses nothing. A pinch at the panel never teleports.</p>

<h2 id="anatomy">Panel layout</h2>
${fig(pic.options, 'Tabs on the left. Title, sheet arrows and close at the top. Content below.', 'mid')}
<p>The panel is always ${PANEL.w} x ${PANEL.h} mm, so it never jumps when the page changes. Content that doesn't fit goes to the next sheet; there is no scrolling. Page actions such as Previous and Next stay at the bottom of every sheet.</p>
${table(['Size', 'mm', 'Seen at 55 cm'], [
  ['Panel', `${PANEL.w} x ${PANEL.h}`, `${deg(PANEL.w)} x ${deg(PANEL.h)}`], ['Corner radius', PANEL.r, ''], ['Tab column', PANEL.rail, deg(PANEL.rail)], ['Header', PANEL.header, deg(PANEL.header)],
  ['Button height', PANEL.row, deg(PANEL.row)], ['Gap between buttons', PANEL.gap, deg(PANEL.gap)], ['Round button', PANEL.icon, deg(PANEL.icon)], ['Smallest target (8 tabs)', ((PANEL.h - 16) / 8 - 8).toFixed(1), deg((PANEL.h - 16) / 8 - 8)]])}
<p>Two rules hold for every page and are tested: no target under 22 mm, and 12 mm between content buttons. Both come from Meta's hand interface guidance.</p>

<h2 id="colour">Colour</h2>
${table(['', 'Token', 'Value', 'Used for'], COLORS.map(([k, u]) => [`<span class="sw" style="background:${T[k]}"></span>`, `<code>${k}</code>`, `<code>${T[k]}</code>`, u]))}
<h3>Contrast</h3>
${table(['Text on background', 'Ratio', 'WCAG AA for small text (4.5)'], [['text', 'surface'], ['text', 'button'], ['text', 'accent'], ['dim', 'surface'], ['dim', 'rail'], ['off', 'disabled']].map(([a, b]) => { const c = contrast(T[a], T[b]); return [`<code>${a}</code> on <code>${b}</code>`, c.toFixed(1), c >= 4.5 ? 'passes' : b === 'disabled' ? 'below, allowed for a disabled button' : 'fails']; }))}
<p>The panel is opaque. A transparent one lets the scene through and the text gets hard to read in a bright room.</p>

<h2 id="type">Text sizes</h2>
<p>System font, because the page loads no font. Sizes are in millimetres on the panel. A text that is too long shrinks to its smallest size, then is cut with "…".</p>
${table(['Style', 'Used for', 'Size', 'Smallest', 'Weight', 'Seen at 55 cm'], Object.entries(TYPE).map(([k, t]) => [`<code>${k}</code>`, USE[k] || '', t.size + ' mm', (t.min || t.size) + ' mm', t.weight, deg(t.size)]))}

<h2 id="parts">Components</h2>
<div class="two">
${fig(pic.tour, 'Buttons in two columns, one chosen. Previous and Next stay in reach on every sheet.')}
${fig(pic.lights, 'Switches, each with 0, 50 and 100 %.')}
${fig(pic.states, 'A change in progress: the chosen button shows "…", the others wait.')}
${fig(pic.credits, 'A text list. Nothing in it can be pressed.')}
</div>
${table(['Component', 'Use it for', 'Rules'], [
  ['Tab', 'One page of the menu', 'Icon and one word. Eight at most'],
  ['Button', 'An option or an action', `Three in a row when every name has 9 letters or fewer, else two. Radius ${PARTS.radius} mm`],
  ['Switch', 'On or off', 'The name on the left, the switch on the right'],
  ['Round button', 'Close, previous sheet, next sheet', 'Header only'],
  ['List entry', 'Name and author', 'Two lines, no button'],
  ['Picture', 'The QR code of a photo', 'White border, so a camera can read it'],
  ['Wrist button', 'Opening the menu', `${PARTS.launcher} mm across, shown only while the palm faces the visitor and the menu is closed`],
  ['Message', 'Something that just happened', `${PARTS.message.w} mm wide, two lines at most, gone after 3.5 s. Above the open panel, else beside the hand`]])}
<div class="two">${fig(pic.launcher, 'Wrist button', 'round')}${fig(pic.message, 'Message', 'small')}${fig(pic.hint, 'Hint, until the menu has been opened once on the headset', '')}</div>
<h3>Hands and controllers</h3>
<p>Neutral grey, shaded by their own shape. A baked scene has no live light, so the usual materials would draw them black.</p>

<h2 id="feedback">Feedback and motion</h2>
${table(['Moment', 'What the visitor gets'], [
  ['Finger or ray over a button', `White border (${PARTS.edge} mm), lighter surface, a dot where it meets the panel. Controllers also vibrate lightly`],
  ['Button pressed', 'Short flash and a quiet click. Controllers vibrate. Hands feel nothing, so they need the click'],
  ['Hand moves', 'The panel follows with 0.07 s of smoothing, against tremor'],
  ['Finger near the panel', 'The smoothing goes to 0.25 s, so the button stays under the finger'],
  ['Page changes', 'At once. No sliding, no fading']])}
<p>The click is silent when the visitor has turned the scene's sound off. <code>?uisound=0</code> switches it off for everyone.</p>

<h2 id="words">Wording</h2>
<ul><li>Tabs: one word. Titles: one or two.</li><li>Buttons say what happens: "Take photo", "Turn sound off".</li><li>Say what is there, not how it was made: "Glass tint", not "Material preset".</li><li>No keyboard keys in the headset.</li><li>A message is one short sentence.</li></ul>

<h2 id="add">Adding a page</h2>
<p>A page describes its content. Size, position, sheets, touch, ray and highlight come with it.</p>
<pre><code>variants.setPage('floor', {
  tab: 'Floor', title: 'Floor plan', cols: 2,
  items: () =&gt; [{ id: 'g', label: 'Ground' }, { id: '1', label: 'First' }],
  selected: id =&gt; id === current,
  press: id =&gt; { current = id; return true; },
  status: () =&gt; 'Shows one floor at a time.',
});</code></pre>
<p>Add an icon with the same key to <code>ICONS</code> in <code>panel_view.js</code>: 24 x 24, lines 2 wide, round ends, no fill.</p>
${table(['File in Tools/three/viewer', 'Holds'], [['<code>panel_layout.js</code>', 'Sizes, layout, touch and palm logic, place beside the hand'], ['<code>panel_view.js</code>', 'Colours, text styles, icons, drawing'], ['<code>variants.js</code>', 'The pages and what their buttons do'], ['<code>xr.js</code>', 'Hands and controllers']])}
<p>After a change, check it and rebuild this document from <code>Tools/three</code>:</p>
<pre><code>node --test tests/panel_layout.test.mjs
node tests/visual/xr_session.mjs &lt;Project&gt; --out &lt;folder&gt;
node design_doc.mjs</code></pre>

<h2 id="open">Still to check in the headset</h2>
<p>The design was tested with a stand-in headset on a PC. These need a person wearing one:</p>
<ul><li>Is the distance comfortable, and is the smallest text easy to read?</li><li>Does the palm gesture open the menu when wanted, and only then?</li><li>Do touches land on the intended button, also on the 8-tab panel?</li><li>Do the hands stay tracked while the right one presses?</li><li>Is the click loud enough, and not annoying?</li></ul>
</main></body></html>
`;
const file = path.join(docs, 'XR_DESIGN_SYSTEM.html');
fs.writeFileSync(file, html);
console.log(`${file} ${(html.length / 1e6).toFixed(1)} MB${room('menu') ? '' : ' (no room pictures: give --scene)'}`);
