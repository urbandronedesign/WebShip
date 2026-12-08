# Plan: complete UI / UX audit of WebShip

Status (2026-11-13):

| Phase | State |
| --- | --- |
| A, inventory | Done: [ux/PHASE_A.md](ux/PHASE_A.md) |
| B, heuristics | Done: 38 findings, [ux/PHASE_B_FINDINGS.md](ux/PHASE_B_FINDINGS.md). The 19 quick wins are fixed (the user approved changes during the audit). |
| C, walkthroughs | Partial: [ux/PHASE_C.md](ux/PHASE_C.md). F38 is measured on the Quest. |
| Rest of C, D, E | **Planned for the week of 2026-11-16:** [ux/TEST_SESSION_NEXT_WEEK.md](ux/TEST_SESSION_NEXT_WEEK.md) |

Originally: **proposed 2026-11-13.** Asked by the user after the first iteration of the three.js menu and the
grab / variant buttons: "plan a complete UI UX audit of the plugin, the most up-to-date best practice".

## 1. Goal

A teammate who has never used WebShip should be able to do the main jobs from the editor, without Claude and without
reading JSON or PowerShell output:

1. show a scene in a browser and on the Quest;
2. set up grab and variants;
3. build and install the APK;
4. publish the web build;
5. import a Twinmotion / SketchUp scene.

The audit measures how far WebShip is from that and produces a ranked backlog. It doesn't redesign anything until
you approve the findings.

## 2. What gets audited (every surface a person touches)

| # | Surface | Where |
| --- | --- | --- |
| S1 | **WebShip menu** (6 sections, ~22 entries, labels, tooltips, order) | `webship/menu.py` |
| S2 | **WebShip panel** (cards, states, grayed buttons + reasons, status line, Guide page) | `panel.py`, `panel_build.py` |
| S3 | **Dialogs** (confirmations, results, errors) | `EditorDialog` calls in `menu.py` |
| S4 | **Console windows** (builds, exports, servers): progress, end state, failure advice | `webship.ps1`, `export-all.ps1`, `tm-*.ps1` |
| S5 | **Twinmotion / SketchUp intake**: one action in Twinmotion, then scripted steps | `tm_intake.py`, `tm-step.ps1`, USER_GUIDE ch. 6 |
| S6 | **Config files people edit**: `variants.json`, `intake.json` | |
| S7 | **Docs**: USER_GUIDE, in-panel guide, PUBLISH, THREE_VIEWER | `Docs/` |
| S8 | **three.js viewer, desktop**: HUD, help line, keys, mouse, menu, loading | `Tools/three/viewer` |
| S9 | **three.js viewer, WebXR on Quest**: menu panel, pinch / ray, teleport arc, grab feedback, comfort | `xr.js`, `variants.js`, `grab.js` |
| S10 | **Quest APK**: WebShipXR menu, hands, teleport | `Plugins/WebShipXR` |
| S11 | **Setup / first run**: doctor, install-into-project, ANDROID_QUEST_SETUP | |

## 3. Method: what "up to date" means here (sources checked 2026-11-13)

Four lenses: one expert pass and three measured passes. Each finding gets evidence (screenshot, log or
quote), a **severity 0–4** (Nielsen scale), an **effort S/M/L** and a **confidence**, the format current audit tools
use.

1. **Heuristic evaluation (expert pass).** The base is Nielsen's 10 heuristics, with checklists for each domain:
   - **Editor tools (Unreal 5.9):**
     - Follow the editor's own conventions instead of custom ones: toast notifications with progress for long
       tasks, Message Log with clickable assets for errors, `ScopedSlowTask` for blocking work, Undo for every
       change (prefer undo over confirmation dialogs), and Details-view style property editing instead of JSON.
     - Editor Utility Widgets are still flagged **Beta** by Epic. Keep logic in Python and the widget thin (already
       the design).
   - **Developer-tool trust (2026 practice):**
     - progressive disclosure: simple default view, power options in a config file or CLI;
     - status that is always visible;
     - every failure says what to do next;
     - the same action available from UI and CLI ("UI on top, CLI underneath", which WebShip already does).
   - **Messages:** NN/g error-message guidelines (human language, precise, constructive, no blame, near the
     problem). Long tasks: a determinate progress indicator with an expected end, and the user can keep working.
   - **VR (Meta Horizon guidelines):**
     - hit targets ≥ 48 dp ≈ **22 mm**, ≥ **12 mm** between targets;
     - panels at **1–1.5 m**, elbows near the hips (arms up = fatigue);
     - pinch to select, and the pinch releases on tracking loss;
     - ray as a fallback;
     - hover / press feedback on every target;
     - comfortable locomotion (teleport + snap turn);
     - Quest Browser WebXR performance practice (multiview, fixed foveation, KTX2, measure on the headset).
   - **Accessibility:**
     - **WCAG 2.2 AA** for the web viewer (still the current W3C Recommendation; WCAG 3.0 is a Working Draft):
       keyboard access, focus visible, contrast, target size, no meaning by colour alone, reduced motion;
     - W3C **XR Accessibility User Requirements** for VR: seated use, one-handed use, captions and labels in
       front of the user, alternatives to precise pinches.
2. **Task walkthroughs (cognitive walkthrough), measured.** For the journeys below, record every step, editor →
   console → text editor → browser switches, waits, dead ends and what the screen says at each moment:
   - J1 new PC → Check setup green;
   - J2 open project → three.js preview on the Quest;
   - J3 make an object grabbable and add a floor variant, see it in VR;
   - J4 Quest APK Shipping installed;
   - J5 Twinmotion .tm → walkable scene;
   - J6 publish the site folder;
   - J7 recover from a failed build or export (the failure is staged on purpose).
3. **Consistency and wording inventory (automated).** A script extracts every label, tooltip, dialog text and
   console message into one table. It then checks:
   - one name per concept (e.g. "VR setup" vs "variants.json" vs "variant menu");
   - verbs on buttons;
   - French / English, since the team works in both: decide whether the UI stays English;
   - length;
   - jargon ("cook", "never-cook", "adb reverse").
4. **Observed test with a teammate (the strongest evidence).** One or two people who don't know WebShip do J2, J3 and
   J4 with only the panel and the guide, thinking aloud, while you watch. Heuristics before user testing is the usual
   order: the cheap pass first, then the real test.

## 4. Known hypotheses to verify (seeded from the code, not yet findings)

| Area | Hypothesis | Lens |
| --- | --- | --- |
| S1 | 22 entries in 6 sections: too long, with no "start here" path | heuristics, J2 |
| S2 | Setup rows show status by **colour only** (green / orange / red dots) | WCAG 1.4.1 |
| S2–S4 | Long tasks run in **external PowerShell windows**: context switch, text-only progress, no toast or progress bar in the editor | editor conventions, NN/g |
| S3 | **Modal dialogs** for every result, even successes, and no Undo for variants.json edits | prefer undo, editor conventions |
| S6 | Renaming variant groups / options still means editing JSON | progressive disclosure |
| S5 | The Twinmotion steps are scripts with no panel page | J5 |
| S9 | three.js variant menu at **0.6 m** (Meta: 1–1.5 m), button gap **8 mm** (Meta: ≥ 12 mm), no pressed state in VR | Meta guidelines |
| S8 | Desktop help is a dense key list with no on-screen controls and no touch support | heuristics, WCAG 2.1.1 |
| S7 | One long in-panel guide page with no search and no task index | J1–J7 |
| S10 | APK menu and three.js menu look and behave differently | consistency |

## 5. Phases and deliverables

| Phase | What | Who | Time |
| --- | --- | --- | --- |
| A. Inventory | Script: every UI string + tooltip + dialog + console message → `Docs/ux/inventory.md`. Screenshots: viewer and VR menu (headless Chrome, scripted); editor panel states (you take them, or I script a capture in the open editor if you allow it). | Claude (+ you for editor shots) | ½ day |
| B. Heuristic pass | Each surface S1–S11 against the checklists in section 3 → findings with evidence, severity, effort, confidence. | Claude | 1 day |
| C. Walkthroughs | J1–J7 run step by step. Editor-side journeys need you at the keyboard (or a screen recording); the headset parts are yours. | Claude + you | ½–1 day |
| D. Teammate test | 1–2 people, J2–J4, think-aloud, 30 min each. Optional but recommended. | you + teammate | 1–2 h |
| E. Report | `Docs/UX_AUDIT.md`: summary, findings ranked by severity × reach / effort, **quick wins** (< 1 h each), a proposed information architecture (panel organised by job: Show · Interact · Quest · Web · Import · Setup), and before/after mock-ups for the top 5. | Claude | ½ day |
| F. Decide | You pick what to fix; then a separate implementation plan. | you | |

Total: about 3 days of my work plus your editor/headset time. Nothing in the plugin changes during the audit.

## 6. Out of scope

- Visual branding.
- Fab / marketplace requirements (WebShip is internal).
- Rewriting the Unreal web build's own loading page (Epic's).
- Performance tuning, except where it is felt as UX (VR frame rate, export wait).

## 7. Sources (checked 2026-11-13)

- Epic, [Editor Utility Widgets](https://dev.epicgames.com/documentation/en-us/unreal-engine/editor-utility-widgets-in-unreal-engine) (Beta)
- Meta, [Hands UI best practices](https://developers.meta.com/vr/design/hands-ui-best-practices/),
  [Hands quickstart](https://developers.meta.com/horizon/design/hands-quickstart-guide/),
  [Grab specs](https://developers.meta.com/horizon/design/grab_specs/),
  [Input hierarchy](https://developers.meta.com/vr/design/interactions-input-hierarchy/),
  [Panels](https://developers.meta.com/horizon/design/panels/),
  [Styles and layouts](https://developers.meta.com/horizon/design/styles_layouts/)
- Meta, [WebXR best practices](https://developers.meta.com/horizon/documentation/web/webxr-bp/),
  [WebXR performance](https://developers.meta.com/horizon/documentation/web/webxr-perf-bp/)
- NN/g, [Error-message guidelines](https://www.nngroup.com/articles/error-message-guidelines/);
  [Cloudscape user feedback pattern](https://cloudscape.design/patterns/general/user-feedback/)
- Evil Martians, [6 things developer tools must have in 2026](https://evilmartians.com/chronicles/six-things-developer-tools-must-have-to-earn-trust-and-adoption)
- W3C, [WCAG 3.0 Working Draft](https://www.w3.org/TR/wcag-3.0/) (WCAG 2.2 remains the Recommendation),
  [WAI work in progress (XR Accessibility User Requirements)](https://www.w3.org/WAI/update/)
