# UX audit, phase C: walkthroughs (2026-11-13, partial)

Plan: [../PLAN_UX_AUDIT.md](../PLAN_UX_AUDIT.md). Findings: [PHASE_B_FINDINGS.md](PHASE_B_FINDINGS.md).

## Headset session (three.js viewer, Vol3, Quest Browser, 20:28–20:29)

Setup: `export-all.ps1 -ServeOnly -Quest` over Wi-Fi adb (`adb reverse tcp:8960`). The log was
`adb logcat -s VrApi chromium` → [phaseC_quest_logcat.txt](phaseC_quest_logcat.txt).

**User verdict:** "let's say everything is OK". The user couldn't answer the 8-point checklist (teleport cross,
haptics, snap turn, grab, menu distance, hand hover, nearest button, accidental menu, tracking-loss drop). Recorded
as **not observed in detail**: F26, F27, F28, F31, F33, F34, F35 stay "fixed, not confirmed on the headset".

**Measured (82 s in VR):**

| | three.js (Quest Browser) | Unreal APK (Vol3, same day) |
| --- | --- | --- |
| Refresh | **90 Hz** (browser default) | 72 Hz |
| Frames shown | **62 fps** (61–63): 28 frames/s missed (Stale ≈ 32/s) → judder | 72 / 72 |
| App GPU time | **14.0 ms** (12.9–15.3); the 90 Hz budget is 11.1 ms | 10.1 ms |
| Foveation | **off** (Fov=0) | (APK default) |

**New finding F38 (severity 3, reach E, effort S–M, confidence high):** on the Quest, the three.js viewer misses its
frame rate by a third. It runs at 90 Hz with no foveation and with the desktop features on (planar mirror = one more
scene render per eye, probes, live light). Judder in VR is a comfort problem, not only a performance one.

Candidate fixes for a Quest tier (PLAN_THREE_APP P5), to measure one at a time with this same log:

1. request **72 Hz** (`XRSession.updateTargetFrameRate(72)`), like the APK;
2. **fixed foveation** on by default (`renderer.xr.setFoveation(1)`);
3. **planar mirror off** in VR (or half resolution);
4. `xrscale` 0.8–0.9 if still short.

## Still to do in phase C

- Headset checklist with answers (the 8 points above), when the user has time.
- J2 timed by hand (open project → preview on the Quest), and J7 (recover from a failed export).
- A phone check of a published page (F20).
