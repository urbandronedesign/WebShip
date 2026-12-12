"""UE reference views for the three.js viewer: the same camera rendered by Unreal, read-only (Tools/editor/tm_refshots.py).

Why: every colour comparison of the web vegetation against Unreal used ONE editor screenshot (no UE view matched the
viewer's measurement views), so grass tone and the palm hue gap could not be judged (Docs/VEGETATION.md, plan item 9).

Per view, a SceneCapture2D spawned in the loaded map (never saved) at the viewer camera's eye and direction, the same
horizontal FOV (three's camera is 75 degrees VERTICAL at 16:9 = 107.5 degrees horizontal), 1280x720, the static
lighting as built:
  hdr.f32       scene colour, linear, RGBA float32 little-endian, top row first (the viewer's lin.f32 layout), in UE's
                absolute units: the capture removes its pre-exposure, so it does not depend on any exposure setting
                (checked: two manual exposures 4 stops apart read back the same values)
  00_start.png  hdr.f32 through the viewer's own tone map (three's ACESFilmicToneMapping x exposure / 0.6, sRGB): the
                same transform as a viewer shot at ?exposure=<e>, so a difference against the viewer is light, not tone
  ue_final.png  UE's own look: its filmic tone curve (SCS_FINAL_TONE_CURVE_HDR, sRGB-encoded here), manual exposure
                matched to <e> (ue_bias_for)
  ue_map.png    UE's own look at the map's own exposure (its post-process volumes: Serre = manual, bias +1.5)
  basecolor.f32 the materials' base colour (GBuffer, linear), same layout: light = hdr / basecolor per pixel
  depth.f32     scene depth (planar, cm), R of RGBA float32: aligns the viewer's ID masks (same camera = same pixels)
  view.json     the camera in both frames, the exposure, timings

Frames: glTF (metres, Y up, right-handed) -> UE (cm, Z up, left-handed): (X, Y, Z)_ue = 100 (x, z, y)_gltf, as
collision_export.to_gltf inverts.

Known limit (Serre, UE 5.9, measured): the commandlet captures carry no reflection term. Turning the ReflectionEnvironment,
ScreenSpaceReflections or Specular show flags off changes no pixel, so the reflection captures either are not loaded in a
commandlet or add nothing here (all lights static: no direct specular). Compare against the viewer without its probe
reflection too (envMapIntensity 0) before reading a difference as light. Ambient occlusion IS applied (SSAO, ~8 % on
the floor); WEBSHIP_REFSHOTS_FLAGS_OFF=AmbientOcclusion takes it out for a diagnosis.

Diagnosis, opt-in (Tools/editor/tm_refshots.py environment): show flags on / off, normal.f32 (the shading normal, world,
UE frame), and dump_textures (a texture as the GPU samples it: how the export's lightmap texels were found to be
sRGB-encoded, Docs/VEGETATION.md "Floor brightness: viewer vs UE").

The pure parts (frames, tone map, PNG, meter) run without Unreal: Tests/test_refshots.py.
"""

from __future__ import annotations

import json
import math
import os
import struct
import time
import zlib

EYE_M = 1.65               # viewer physics.js EYE: the eye above the floor (the start view without a views file)
VIEWER_VFOV = 75.0         # viewer main.js PerspectiveCamera(75, ...)
W, H = 1280, 720
# UE manual exposure: scene colour x 2^bias / LuminanceMax, LuminanceMax = 1 / lens attenuation (r.EyeAdaptation.
# LensAttenuation 0.78), physical camera off. three's ACES multiplies by exposure / 0.6 before its fit, UE's filmic curve
# takes the exposed colour as is; the bias that gives the SAME scale on the way in is log2(e x 1.2821 / 0.6). The two
# curves still differ (UE's filmic toe / shoulder vs the Hill fit), so ue_final is "UE's look at the same exposure",
# not a pixel match: 00_start.png is the comparison image.
LENS_ATTENUATION = 0.78


# ------------------------------------------------------------------------------------------------ pure helpers

def gltf_to_ue_point(p) -> tuple:
    return (p[0] * 100.0, p[2] * 100.0, p[1] * 100.0)


def gltf_to_ue_dir(d) -> tuple:
    x, y, z = d[0], d[2], d[1]
    n = math.sqrt(x * x + y * y + z * z) or 1.0
    return (x / n, y / n, z / n)


def dir_to_pitch_yaw(d) -> tuple:
    """UE direction -> (pitch, yaw) degrees, roll 0 (three's lookAt with world up keeps the horizon level too)."""
    return (math.degrees(math.asin(max(-1.0, min(1.0, d[2])))), math.degrees(math.atan2(d[1], d[0])))


def horizontal_fov(vfov_deg: float, aspect: float) -> float:
    return math.degrees(2.0 * math.atan(math.tan(math.radians(vfov_deg) / 2.0) * aspect))


def ue_bias_for(exposure: float) -> float:
    """UE manual exposure bias whose scale on the scene colour equals three's exposure / 0.6 (see LENS_ATTENUATION)."""
    return math.log2(exposure / 0.6 / LENS_ATTENUATION)


def _fit(v: float) -> float:
    return (v * (v + 0.0245786) - 0.000090537) / (v * (0.983729 * v + 0.432951) + 0.238081)


def _srgb8(c: float) -> int:
    c = 0.0 if c < 0.0 else 1.0 if c > 1.0 else c
    return int(round(255.0 * (c * 12.92 if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055)))


def three_aces(r: float, g: float, b: float, exposure: float) -> tuple:
    """three's ACESFilmicToneMapping (r16x: x exposure / 0.6, the RRT + ODT fit) then the sRGB transfer; 0..255."""
    k = exposure / 0.6
    r, g, b = r * k, g * k, b * k
    ar = 0.59719 * r + 0.35458 * g + 0.04823 * b
    ag = 0.07600 * r + 0.90834 * g + 0.01566 * b
    ab = 0.02840 * r + 0.13383 * g + 0.83777 * b
    fr, fg, fb = _fit(ar), _fit(ag), _fit(ab)
    return (_srgb8(1.60475 * fr - 0.53108 * fg - 0.07367 * fb),
            _srgb8(-0.10208 * fr + 1.10813 * fg - 0.00605 * fb),
            _srgb8(-0.00327 * fr - 0.07276 * fg + 1.07602 * fb))


def meter(luminances) -> float | None:
    """The viewer's auto exposure (main.js measureExposure): 0.18 / the geometric mean of the luminances, the darkest
    and brightest 10 % left out, clamped to 0.25..64."""
    logs = sorted(math.log(v) for v in luminances if v > 1e-6 and math.isfinite(v))
    if len(logs) < 100:
        return None
    part = logs[int(len(logs) * 0.1):int(len(logs) * 0.9)]
    return min(max(0.18 / math.exp(sum(part) / len(part)), 0.25), 64.0)


def png_rgb(path: str, width: int, height: int, rgb: bytes) -> None:
    """8-bit RGB PNG, rows top first (no dependency: the engine Python has no imaging library)."""
    raw = b"".join(b"\x00" + rgb[y * width * 3:(y + 1) * width * 3] for y in range(height))

    def chunk(kind, data):
        c = kind + data
        return struct.pack(">I", len(data)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def tone_png(path: str, floats, exposure: float, width: int = W, height: int = H) -> None:
    """RGBA float list (row-major, top first) -> the viewer's tone map -> PNG."""
    out = bytearray(width * height * 3)
    for i in range(width * height):
        r, g, b = three_aces(floats[4 * i], floats[4 * i + 1], floats[4 * i + 2], exposure)
        out[3 * i], out[3 * i + 1], out[3 * i + 2] = r, g, b
    png_rgb(path, width, height, bytes(out))


def default_views(project_dir: str) -> list:
    """No views file: the start view as the viewer places it (collision.json start: floor + EYE_M, its forward)."""
    with open(os.path.join(project_dir, "WebShip", "three", "collision.json"), encoding="utf-8") as f:
        s = json.load(f)["start"]
    eye = list(s["floor_gltf"])
    eye[1] += EYE_M
    return [{"name": "start", "eye": eye, "dir": s["forward_gltf"], "vfov": VIEWER_VFOV, "aspect": W / H}]


def load_views(path: str | None, project_dir: str) -> list:
    """views file: a JSON list of {name, eye [x,y,z] glTF m, dir [x,y,z] glTF, vfov (deg, vertical), aspect}, or a
    folder whose <view>/cam.json each hold one (what the viewer dump writes: eye, dir, vfov, aspect)."""
    if not path:
        return default_views(project_dir)
    if os.path.isdir(path):
        out = []
        for name in sorted(os.listdir(path)):
            cam = os.path.join(path, name, "cam.json")
            if os.path.isfile(cam):
                with open(cam, encoding="utf-8") as f:
                    c = json.load(f)
                out.append({"name": name, "eye": c["eye"], "dir": c["dir"], "vfov": c.get("vfov", VIEWER_VFOV),
                            "aspect": c.get("aspect", W / H)})
        return out
    with open(path, encoding="utf-8") as f:
        return json.load(f)


# ------------------------------------------------------------------------------------------------ Unreal

def _show_flags(unreal, names_off, names_on=()):
    out = []
    for n, on in [(n, False) for n in names_off] + [(n, True) for n in names_on]:
        s = unreal.EngineShowFlagsSetting()
        s.set_editor_property("show_flag_name", n)
        s.set_editor_property("enabled", on)
        out.append(s)
    return out


def _pp(unreal, comp, bias: float | None):
    """bias None: the map's own exposure (its post-process volumes, eye adaptation); else manual at that bias."""
    s = comp.get_editor_property("post_process_settings")
    manual = bias is not None
    for prop, value in (("override_auto_exposure_method", manual),
                        ("auto_exposure_method", unreal.AutoExposureMethod.AEM_MANUAL),
                        ("override_auto_exposure_bias", manual), ("auto_exposure_bias", bias or 0.0),
                        ("override_auto_exposure_apply_physical_camera_exposure", manual),
                        ("auto_exposure_apply_physical_camera_exposure", False)):
        try:
            s.set_editor_property(prop, value)
        except Exception:  # noqa: BLE001 - property names move between engine versions
            pass
    comp.set_editor_property("post_process_settings", s)
    comp.set_editor_property("post_process_blend_weight", 1.0)


def _floats(px) -> list:
    out = [0.0] * (len(px) * 4)
    for i, p in enumerate(px):
        out[4 * i], out[4 * i + 1], out[4 * i + 2], out[4 * i + 3] = p.r, p.g, p.b, p.a
    return out


def _write_f32(path: str, floats) -> None:
    with open(path, "wb") as f:
        f.write(struct.pack(f"<{len(floats)}f", *floats))


def run(world, views: list, out_dir: str, exposure: float | None, settle: int = 8, flags_off=(), log=print,
        flags_on=(), extra_normal=False) -> dict:
    """Render every view; returns {views: [...], exposure}. Spawns one SceneCapture2D, destroys it; saves nothing."""
    import unreal
    eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    rl = unreal.RenderingLibrary
    # every mip resident (a commandlet's streaming has no view to stream for: the captures would read low mips)
    for cmd in ("r.TextureStreaming 0", "r.Streaming.FullyLoadUsedTextures 1"):
        unreal.SystemLibrary.execute_console_command(world, cmd)
    lib = getattr(unreal, "AutomationLibrary", None)
    if lib is not None and hasattr(lib, "finish_loading_before_screenshot"):
        lib.finish_loading_before_screenshot()

    cap = eas.spawn_actor_from_class(unreal.SceneCapture2D, unreal.Vector(0, 0, 0))
    result = {"views": [], "exposure": exposure}
    try:
        comp = cap.get_component_by_class(unreal.SceneCaptureComponent2D)
        comp.set_editor_property("capture_every_frame", False)
        comp.set_editor_property("capture_on_movement", False)
        # one still, no history: temporal AA / motion blur would leave a jittered, unconverged frame
        comp.set_editor_property("show_flag_settings", _show_flags(unreal, ["TemporalAA", "MotionBlur", *flags_off], flags_on))
        rt_h = rl.create_render_target2d(world, W, H, unreal.TextureRenderTargetFormat.RTF_RGBA16F)

        def shoot(source, rt, bias):
            comp.set_editor_property("capture_source", source)
            comp.set_editor_property("texture_target", rt)
            _pp(unreal, comp, bias)
            comp.capture_scene()
            return rl.read_render_target_raw(world, rt, False)

        def toned(path, bias, settle):
            """UE's tone curve, linear (SCS_FINAL_TONE_CURVE_HDR into a float target), sRGB-encoded here: an 8-bit final
            colour target read back noise through read_render_target_raw, and bytes darker at +3.9 than at the map's +1.5
            through read_render_target, so the encoding is done once, explicitly. The view state persists over `settle`
            captures for a map with eye adaptation (Serre's manual exposure reads the same from the first capture)."""
            comp.set_editor_property("capture_source", unreal.SceneCaptureSource.SCS_FINAL_TONE_CURVE_HDR)
            comp.set_editor_property("texture_target", rt_h)
            _pp(unreal, comp, bias)
            comp.set_editor_property("always_persist_rendering_state", True)
            trail = []
            for _ in range(settle):
                comp.capture_scene()
                px = rl.read_render_target_raw(world, rt_h, False)
                trail.append(round(sum(px[i].g for i in range(0, len(px), 101)) / len(range(0, len(px), 101)), 4))
            comp.set_editor_property("always_persist_rendering_state", False)
            out = bytearray(W * H * 3)
            for i, p in enumerate(px):
                out[3 * i], out[3 * i + 1], out[3 * i + 2] = _srgb8(p.r), _srgb8(p.g), _srgb8(p.b)
            png_rgb(path, W, H, bytes(out))
            return trail

        for v in views:
            t0 = time.time()
            loc = gltf_to_ue_point(v["eye"])
            d = gltf_to_ue_dir(v["dir"])
            pitch, yaw = dir_to_pitch_yaw(d)
            hfov = horizontal_fov(v.get("vfov", VIEWER_VFOV), v.get("aspect", W / H))
            cap.set_actor_location_and_rotation(unreal.Vector(*loc), unreal.Rotator(roll=0.0, pitch=pitch, yaw=yaw), False, True)
            comp.set_editor_property("fov_angle", hfov)
            folder = os.path.join(out_dir, v["name"])
            os.makedirs(folder, exist_ok=True)
            hdr = _floats(shoot(unreal.SceneCaptureSource.SCS_SCENE_COLOR_HDR, rt_h, 0.0))
            # the capture's pre-exposure: the same scene at +4 stops must read back the same (absolute units)
            probe = None
            if v is views[0]:
                hi = _floats(shoot(unreal.SceneCaptureSource.SCS_SCENE_COLOR_HDR, rt_h, 4.0))
                a = sum(hdr[i] for i in range(0, len(hdr), 4)) or 1e-9
                probe = sum(hi[i] for i in range(0, len(hi), 4)) / a
            _write_f32(os.path.join(folder, "hdr.f32"), hdr)
            # the material's base colour (no light): scene colour / base colour separates light from texture
            _write_f32(os.path.join(folder, "basecolor.f32"), _floats(shoot(unreal.SceneCaptureSource.SCS_BASE_COLOR, rt_h, 0.0)))
            dep = _floats(shoot(unreal.SceneCaptureSource.SCS_SCENE_DEPTH, rt_h, 0.0))
            _write_f32(os.path.join(folder, "depth.f32"), dep[0::4])
            if extra_normal:   # opt-in: the shading normal (normal maps applied), world, UE frame, RGBA float
                _write_f32(os.path.join(folder, "normal.f32"), _floats(shoot(unreal.SceneCaptureSource.SCS_NORMAL, rt_h, 0.0)))
            e = exposure
            if e is None:
                e = meter([0.2126 * hdr[i] + 0.7152 * hdr[i + 1] + 0.0722 * hdr[i + 2] for i in range(0, len(hdr), 4)])
                result["exposure"] = exposure = e
            tone_png(os.path.join(folder, "00_start.png"), hdr, e)
            bias = ue_bias_for(e)
            t_final = toned(os.path.join(folder, "ue_final.png"), bias, settle)
            # the map's own exposure (its post-process volumes); an eye adaptation, if the map uses one, settles too
            t_map = toned(os.path.join(folder, "ue_map.png"), None, settle)
            log(f"{v['name']}: tone curve mean green per capture, exposure {bias:+.2f}: {t_final}; the map's: {t_map}")
            info = {"name": v["name"], "eye_gltf": v["eye"], "dir_gltf": v["dir"], "ue_cm": loc, "ue_dir": d,
                    "pitch": pitch, "yaw": yaw, "hfov": hfov, "vfov": v.get("vfov", VIEWER_VFOV), "exposure": e,
                    "ue_bias": bias, "preexposure_probe": probe, "seconds": round(time.time() - t0, 1)}
            with open(os.path.join(folder, "view.json"), "w", encoding="utf-8") as f:
                json.dump(info, f, indent=1)
            result["views"].append(info)
            log(f"{v['name']}: hfov {hfov:.2f}, exposure {e:.4f} (UE bias {bias:+.2f}), {info['seconds']} s"
                + (f", +4 stops / 0 stops read back x{probe:.3f}" if probe is not None else ""))
    finally:
        eas.destroy_actor(cap)
    return result


def dump_textures(world, paths, out_dir: str, log=print) -> list:
    """Diagnosis, opt-in (WEBSHIP_REFSHOTS_DUMP_TEX): each texture as the GPU samples it (its platform data, after
    compression), drawn 1:1 into a float render target through a Canvas and written as tex_<name>.f32 (RGBA float32,
    top row first) + tex_<name>.json (size). For comparing a lightmap atlas UE renders with the one the export wrote."""
    import unreal
    rl = unreal.RenderingLibrary
    done = []
    # a short name (HQ_Lightmap0_1, the glTF image's name) is looked up through the lightmapped components
    known = {}
    lib = getattr(unreal, "WebShipLightmapLibrary", None)
    if lib is not None and any("." not in p for p in paths):
        for actor in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor):
            for comp in actor.get_components_by_class(unreal.StaticMeshComponent):
                c = lib.get_lightmap_coefficients(comp, 0)
                if c is not None and c.texture_name:
                    known.setdefault(c.texture_name.rsplit(".", 1)[-1].rsplit(":", 1)[-1], c.texture_name)
    for p in paths:
        p = known.get(p, p)
        tex = unreal.load_object(None, p)
        if tex is None:
            log(f"dump_textures: {p} not found")
            continue
        w, h = tex.blueprint_get_size_x(), tex.blueprint_get_size_y()
        rt = rl.create_render_target2d(world, w, h, unreal.TextureRenderTargetFormat.RTF_RGBA32F)
        canvas, size, ctx = rl.begin_draw_canvas_to_render_target(world, rt)
        canvas.draw_texture(tex, unreal.Vector2D(0, 0), unreal.Vector2D(w, h), unreal.Vector2D(0, 0), unreal.Vector2D(1, 1),
                            unreal.LinearColor(1, 1, 1, 1), unreal.BlendMode.BLEND_OPAQUE)
        rl.end_draw_canvas_to_render_target(world, ctx)
        name = p.rsplit(".", 1)[-1].rsplit(":", 1)[-1]
        _write_f32(os.path.join(out_dir, f"tex_{name}.f32"), _floats(rl.read_render_target_raw(world, rt, False)))
        with open(os.path.join(out_dir, f"tex_{name}.json"), "w", encoding="utf-8") as f:
            json.dump({"path": p, "w": w, "h": h, "srgb": bool(tex.get_editor_property("srgb")),
                       "compression": str(tex.get_editor_property("compression_settings"))}, f)
        log(f"dump_textures: {p} {w}x{h} srgb {tex.get_editor_property('srgb')}")
        done.append(p)
    return done
