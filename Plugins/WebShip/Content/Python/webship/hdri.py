"""HDRI daylight for baked interiors (SUITE_1, 2026-11-13: a lamp-less interior lit by the engine sky sphere was black).

apply(world, hdr_path, exposure_bias):
- imports the equirectangular .hdr as a TextureCube /Game/WebShip/Lighting/HDRI_<name>;
- sky dome WS_HDRISky: engine sphere, 1 km radius, Movable (kept out of Lightmass), unlit two-sided material
  M_WS_HDRISky sampling the cube with the view direction (same mapping as the sky light: they line up);
  removes the engine sky sphere (WS_SkySphere);
- WS_SkyLight: source = that cubemap (stays Static: baked);
- WS_Sun: rotated to the HDRI's sun (`Tools/hdri_sun.py` writes <hdr>.json; UE's long-lat mapping);
- the sky turned about the vertical by one number, `turn` (rotation_for decides it, in this order: intake "lighting"
  "hdri_rotation_deg" set by hand; a Twinmotion sky dome's own angle when the extracted Twinmotion HDRI is the sky,
  webship/tm_hdri.py; the turn that puts the HDRI's sun under WS_Sun's aim, sun.hdri_rotation; else 0). Positive = the
  HDRI's sun moves to a larger UE yaw. The dome (M_WS_HDRISky "Rotation" = turn), the sky light (source_cubemap_angle
  = -turn: UE's copy shader turns the OTHER way, see apply) and the HDRI-aimed suns (yaw + turn) all move together;
- Lightmass Portals (WS_Portal_*) on the openings of the building's outer walls (wall_openings: empty or glazed
  holes in each side of its box);
- manual exposure bias on the WebShip post-process.
- the GROUND-PROJECTED backdrop (apply(backdrop=...), webship/backdrop.py: the automatic sky, or any HDRI that
  backdrop.decide projects: intake "backdrop_mode", an image with a ground; "photo_ground" leaves its ground as
  photographed, PHOTO_GROUND), as first built for the automatic sky (no HDRI in the scene, none chosen): the same dome
  actor WS_HDRISky and the same single sky light, but centred on the main building at the ground, sized to hold the site,
  with M_WS_HDRIBackdrop: the image ground-projected from a projection centre at the visitors' eye height (the ground
  plane the camera ray meets first, else the dome), its below-horizon half desaturated and warmed into a ground.
  remove() takes it off like the dome. _house_box is now the main building (backdrop.main_building), not every mesh.
Every actor change is one undo step; nothing is saved. Then bake (Build > Build Lighting Only, Production).
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import unreal

LIGHTING_DIR = "/Game/WebShip/Lighting"
DOME_LABEL = "WS_HDRISky"
PORTAL_PREFIX = "WS_Portal_"
DOME_RADIUS_M = 1000.0
GLASS_MASTER = "M_WS_Glass"
PORTAL_NEAR_OUTSIDE_CM = 80.0     # glass this close to the building's outer box counts as a window
PORTAL_MIN_AREA_M2 = 0.2
CLUSTER_CM = 30.0


def _log(report: list, s: str) -> None:
    report.append(s)
    unreal.log("WebShip HDRI: " + s)


def _actors(world, cls):
    # never an effect's own light or NiagaraActor (effects.is_fx): not a lamp of the scene, never baked or grouped
    from webship import effects
    return [a for a in unreal.GameplayStatics.get_all_actors_of_class(world, cls) if not effects.is_fx(a)]


def import_cube(hdr_path: Path, report: list, reuse: bool = False):
    """reuse: an existing cube of that name is used as is (the lighting scenarios, light_layers.scenario_state: a
    re-import would touch the asset the real map's sky light is built from)."""
    name = "HDRI_" + hdr_path.stem.replace("-", "_")
    if reuse and unreal.EditorAssetLibrary.does_asset_exist(f"{LIGHTING_DIR}/{name}"):
        cube = unreal.load_asset(f"{LIGHTING_DIR}/{name}")
        if isinstance(cube, unreal.TextureCube):
            _log(report, f"cubemap {cube.get_path_name()} (already imported)")
            return cube
    task = unreal.AssetImportTask()
    for k, v in (("filename", str(hdr_path)), ("destination_path", LIGHTING_DIR), ("destination_name", name),
                 ("automated", True), ("replace_existing", True), ("save", True)):
        task.set_editor_property(k, v)
    unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])
    cube = unreal.load_asset(f"{LIGHTING_DIR}/{name}")
    if not isinstance(cube, unreal.TextureCube):
        raise RuntimeError(f"{hdr_path.name} imported as {type(cube).__name__}, expected a TextureCube")
    _log(report, f"imported {hdr_path.name} as cubemap {cube.get_path_name()}")
    return cube


def hdri_dir() -> Path:
    """The bundled skies: the plugin's Templates/HDRI. WEBSHIP_HDRI_DIR overrides it and is used AS GIVEN (not resolved):
    Tools/template/build_template.py points it at a substituted drive, because Unreal records the absolute source path
    of an imported texture inside the asset (and in its Interchange factory node id), and that asset ships in the public
    template. Resolving would undo the substitution and record the build machine's folders again."""
    import os
    d = os.environ.get("WEBSHIP_HDRI_DIR")
    return Path(d) if d else Path(__file__).resolve().parents[3] / "Templates" / "HDRI"


def default_hdr() -> Path:
    return hdri_dir() / "kloofendal_48d_partly_cloudy_puresky_2k.hdr"


def resolve_hdr(hdr, project_dir: str | None = None):
    """intake "lighting" "hdri" -> a file path: absolute stays; relative is the project folder's when the file is there
    (webship/tm_hdri.py stores WebShip/hdri/<name>.hdr relative, so a moved project keeps its sky), else a preset's
    file name in the plugin's Templates/HDRI. None / True (the default sky) -> None."""
    import os
    if not isinstance(hdr, str) or not hdr:
        return None
    if os.path.isabs(hdr):
        return hdr
    if project_dir is None:
        from webship import intake
        project_dir = intake._project_dir()
    mine = os.path.join(project_dir, hdr)
    return mine if os.path.isfile(mine) else str(hdri_dir() / hdr)


def sidecar(hdr_path: str | Path | None = None) -> dict:
    """The HDRI's sun as Tools/hdri_sun.py wrote it (<hdr>.json: u, v, elevation, azimuth, sun_yaw, sun_pitch)."""
    hdr = Path(hdr_path) if hdr_path else default_hdr()
    return json.loads(hdr.with_suffix(".json").read_text(encoding="utf-8"))


def _hdri_sun_tool() -> Path | None:
    """Tools/hdri_sun.py: in the toolkit machine.json names (webship_root) first, then next to this plugin when it runs
    from the repo (Plugins/WebShip/... -> the repo root). The plugin installed in the engine
    (<Engine>/Plugins/Marketplace/WebShip) has no Tools/ beside it: only the machine.json root finds the script there,
    and without it every sky downloaded from the panel failed with "has no sun file" (BlendClassroom, 2026-12-13)."""
    roots = []
    try:
        from webship import machine
        r = machine.webship_root()
        if r:
            roots.append(Path(r))
    except Exception:  # noqa: BLE001 - no machine.json: the repo layout below
        pass
    here = Path(__file__).resolve()
    if len(here.parents) > 5:
        roots.append(here.parents[5])
    for root in roots:
        tool = root / "Tools" / "hdri_sun.py"
        if tool.is_file():
            return tool
    return None


def ensure_sidecar(hdr_path: str | Path) -> dict:
    """The sidecar of a .hdr, written first when it is missing (Tools/hdri_sun.py's analysis, loaded from the repo:
    the presets and the Twinmotion sky bring theirs; a custom file the user picked does not). Raises RuntimeError saying
    why the sun cannot be found (not a Radiance RGBE file, a folder that cannot be written)."""
    import importlib.util
    hdr = Path(hdr_path)
    side = hdr.with_suffix(".json")
    if not side.is_file():
        tool = _hdri_sun_tool()
        if tool is None:
            raise RuntimeError(f"{hdr.name} has no sun file ({side.name}) and Tools/hdri_sun.py is not here to make one")
        spec = importlib.util.spec_from_file_location("ws_hdri_sun", tool)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        try:
            info = mod.analyze(hdr)
            side.write_text(json.dumps(info, indent=1), encoding="utf-8")
        except (ValueError, IndexError, OSError) as e:
            raise RuntimeError(f"cannot find the sun in {hdr.name} ({e}): it must be an equirectangular Radiance .hdr, "
                               f"and {side.parent} writable") from e
    return sidecar(hdr)


def rotation_for(hdr_path: str | Path | None, rotation_deg: float | None = None, aim: tuple | None = None,
                 twinmotion_angle: float | None = None):
    """(degrees to turn the sky, note) for apply(), the ONE place that decides it: the explicit rotation_deg when given
    (intake "hdri_rotation_deg", by hand), else twinmotion_angle (a Twinmotion sky dome's mSkyDomeAngle / mBackdropAngle,
    passed only while the extracted Twinmotion HDRI is the sky: lighting.sky_turn_args), else the turn that puts the
    HDRI's sun under `aim` = (pitch, yaw) of the sun light (sun.hdri_rotation), else (0.0, ""). The note names the
    elevation gap that turning cannot close. Pure but for reading the sidecar."""
    from webship import sun
    if rotation_deg is not None:
        return float(rotation_deg), f"sky turned {float(rotation_deg):+.1f} deg (hdri_rotation_deg)"
    if twinmotion_angle is not None:
        # ASSUMED (no scene uses its HDRI yet, Docs/TWINMOTION_FIDELITY.md item 9): Twinmotion, a UE application, turns
        # its dome like UE's sky light SourceCubemapAngle, which moves the sky to a SMALLER yaw: so the turn is -angle
        turn = -float(twinmotion_angle)
        return turn, f"sky turned {turn:+.1f} deg (Twinmotion sky angle {float(twinmotion_angle):g})"
    info = sidecar(hdr_path)
    if aim is None:
        return 0.0, ""
    rot = round(sun.hdri_rotation(aim[1], info["azimuth"]), 3)
    gap = (-aim[0]) - info["elevation"]
    return rot, (f"sky turned {rot:+.1f} deg so its sun (azimuth {info['azimuth']:.1f}) meets the sun's "
                 f"({(aim[1] + 180.0) % 360.0:.1f}); elevations differ by {gap:+.1f} deg (the HDRI's {info['elevation']:.1f}, "
                 f"the sun's {-aim[0]:.1f}): turning cannot close that")


def build_dome_material(cube, report: list, name: str = "M_WS_HDRISky", rotation_deg: float = 0.0,
                        ground: dict | None = None, intensity: float = 1.0):
    """name: another asset for a map copy with another sky (the lighting scenarios): the cube is the material's default
    texture, so rebuilding the shared M_WS_HDRISky would change the real map's dome too. rotation_deg: the scalar
    parameter "Rotation", the sky turned about the vertical so its content moves to a larger yaw (the lookup direction is
    turned the other way).
    ground: the GROUND-PROJECTED backdrop (webship/backdrop.py; name M_WS_HDRIBackdrop): {"center_cm": (x, y, z) the
    projection centre, "ground_z_cm"}. Instead of the view direction the cube is sampled at Q - P, P the projection
    centre and Q the point the camera ray meets first: the ground plane z = GroundZ when it crosses it before the dome,
    else the dome itself (WorldPosition). Below P's horizon the image is desaturated and warmed (GroundDesaturation,
    GroundTint): the bundled skies are Poly Haven "puresky" images whose lower half is a blurred mirror of the sky, not a
    ground. Parameters (defaults set here, read back like Rotation): ProjectionCenter, GroundZ, GroundDesaturation,
    GroundTint."""
    mel = unreal.MaterialEditingLibrary
    path = f"{LIGHTING_DIR}/{name}"
    mat = unreal.load_asset(path) if unreal.EditorAssetLibrary.does_asset_exist(path) else None
    if mat is None:
        mat = unreal.AssetToolsHelpers.get_asset_tools().create_asset(name, LIGHTING_DIR, unreal.Material,
                                                                      unreal.MaterialFactoryNew())
    else:
        mel.delete_all_material_expressions(mat)
    mat.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_UNLIT)
    mat.set_editor_property("two_sided", True)
    if ground is None:
        cam = mel.create_material_expression(mat, unreal.MaterialExpressionCameraVectorWS, -900, 0)
        neg = mel.create_material_expression(mat, unreal.MaterialExpressionMultiply, -700, 0)
        neg.set_editor_property("const_b", -1.0)                 # camera vector points to the camera: flip it
        mel.connect_material_expressions(cam, "", neg, "A")
    else:
        neg = _ground_lookup(mel, mat, ground)                     # the lookup vector Q - P (not normalized: a cube needn't)
    # the sky turned by Rotation degrees: sample at the view direction turned by -Rotation about Z. With c = cos, s = sin:
    # x' = x c + y s, y' = -x s + y c, z' = z (period 360: the Sine / Cosine nodes take degrees)
    rot = mel.create_material_expression(mat, unreal.MaterialExpressionScalarParameter, -900, 300)
    rot.set_editor_property("parameter_name", "Rotation")
    rot.set_editor_property("default_value", float(rotation_deg))
    cos_n = mel.create_material_expression(mat, unreal.MaterialExpressionCosine, -700, 300)
    sin_n = mel.create_material_expression(mat, unreal.MaterialExpressionSine, -700, 400)
    for n in (cos_n, sin_n):
        n.set_editor_property("period", 360.0)
        mel.connect_material_expressions(rot, "", n, "")
    comps = []
    for i, ch in enumerate(("R", "G", "B")):
        m = mel.create_material_expression(mat, unreal.MaterialExpressionComponentMask, -650, -200 + 100 * i)
        for c in ("r", "g", "b", "a"):                  # every channel explicitly: a new mask starts as R + G
            m.set_editor_property(c, c == ch.lower())
        mel.connect_material_expressions(neg, "", m, "")
        comps.append(m)

    def combine(a, an, b, bn, sign):
        ma = mel.create_material_expression(mat, unreal.MaterialExpressionMultiply, -550, 0)
        mb = mel.create_material_expression(mat, unreal.MaterialExpressionMultiply, -550, 100)
        mel.connect_material_expressions(a, "", ma, "A")
        mel.connect_material_expressions(an, "", ma, "B")
        mel.connect_material_expressions(b, "", mb, "A")
        mel.connect_material_expressions(bn, "", mb, "B")
        if sign < 0:
            mb2 = mel.create_material_expression(mat, unreal.MaterialExpressionMultiply, -500, 100)
            mb2.set_editor_property("const_b", -1.0)
            mel.connect_material_expressions(mb, "", mb2, "A")
            mb = mb2
        add = mel.create_material_expression(mat, unreal.MaterialExpressionAdd, -450, 50)
        mel.connect_material_expressions(ma, "", add, "A")
        mel.connect_material_expressions(mb, "", add, "B")
        return add
    new_x = combine(comps[0], cos_n, comps[1], sin_n, +1)        # x c + y s
    new_y = combine(comps[1], cos_n, comps[0], sin_n, -1)        # y c - x s
    xy = mel.create_material_expression(mat, unreal.MaterialExpressionAppendVector, -400, 0)
    mel.connect_material_expressions(new_x, "", xy, "A")
    mel.connect_material_expressions(new_y, "", xy, "B")
    xyz = mel.create_material_expression(mat, unreal.MaterialExpressionAppendVector, -350, 0)
    mel.connect_material_expressions(xy, "", xyz, "A")
    mel.connect_material_expressions(comps[2], "", xyz, "B")
    tex = mel.create_material_expression(mat, unreal.MaterialExpressionTextureSampleParameterCube, -500, 0)
    tex.set_editor_property("parameter_name", "HDRI")
    tex.set_editor_property("texture", cube)
    mel.connect_material_expressions(xyz, "", tex, "UVs")
    inten = mel.create_material_expression(mat, unreal.MaterialExpressionScalarParameter, -500, 250)
    inten.set_editor_property("parameter_name", "Intensity")
    inten.set_editor_property("default_value", float(intensity))   # a Blender world's sky: strength x per_watt
    mul = mel.create_material_expression(mat, unreal.MaterialExpressionMultiply, -250, 0)
    rgb_src, rgb_out = tex, "RGB"
    if ground is not None:
        rgb_src, rgb_out = _ground_tint(mel, mat, tex, neg, ground, xyz, cube), ""
    mel.connect_material_expressions(rgb_src, rgb_out, mul, "A")
    mel.connect_material_expressions(inten, "", mul, "B")
    mel.connect_material_property(mul, "", unreal.MaterialProperty.MP_EMISSIVE_COLOR)
    # UE logs a broken graph as a Warning ("Failed to compile Material ... Default Material will be used") and the dome
    # then renders the default grid: scan the log as materials.build_masters does (a ComponentMask left at its default
    # R + G did exactly that, 2026-12-11), and read the parameter back (an unused or broken one reads 0)
    import os
    from webship import materials
    log = materials._log_path()
    start = os.path.getsize(log) if os.path.exists(log) else 0
    mel.recompile_material(mat)
    unreal.EditorAssetLibrary.save_loaded_asset(mat)
    if os.path.exists(log):
        with open(log, encoding="utf-8", errors="replace") as f:
            f.seek(start)
            bad = [l.strip() for l in f.read().splitlines() if "Failed to compile Material" in l and f"/{name}." in l]
        if bad:
            raise RuntimeError(f"{path} failed to compile: {bad[0]}")
    got = mel.get_material_default_scalar_parameter_value(mat, "Rotation")
    if abs(got - float(rotation_deg)) > 1e-3:
        raise RuntimeError(f"{path}: Rotation reads {got}, expected {rotation_deg} (the rotation graph did not build)")
    if ground is not None:
        gz = mel.get_material_default_scalar_parameter_value(mat, "GroundZ")
        pc = mel.get_material_default_vector_parameter_value(mat, "ProjectionCenter")
        want = ground["center_cm"]
        if abs(gz - ground["ground_z_cm"]) > 0.5 or max(abs(pc.r - want[0]), abs(pc.g - want[1]), abs(pc.b - want[2])) > 0.5:
            raise RuntimeError(f"{path}: GroundZ / ProjectionCenter read {gz} / {pc}, expected {ground} (the ground "
                               "projection graph did not build)")
        _log(report, f"backdrop material {path} (unlit, ground-projected cubemap: projection centre "
                     f"{[round(c / 100, 2) for c in want]} m, ground {ground['ground_z_cm'] / 100:.2f} m, "
                     f"Rotation {float(rotation_deg):+.1f} deg)")
        return mat
    _log(report, f"sky dome material {path} (unlit, view-direction cubemap, Rotation {float(rotation_deg):+.1f} deg)")
    return mat


GROUND_DESATURATION = 0.8          # the bundled skies' lower half is a mirror of the sky: mostly grey it reads as ground
GROUND_TINT = (0.85, 0.76, 0.6)    # warm, darker: dry earth / paving under the image's own light
GROUND_BLUR_MIP = 6                # the ground reads the cube this many mips down: the mirrored clouds and the sun's
                                   # glint, projected from a 10 m eye, became streaks radiating from the centre (Serre,
                                   # 2026-12-12); a 1024 cube's mip 6 is 16 texels a face: a smooth ground colour
# an HDRI with a real ground (a Poly Haven photograph, a custom file: backdrop.decide's photo_ground): the same graph with
# the ground left as photographed. Same parameters, so lights_export reads GroundDesaturation 0 as "a photo ground"
PHOTO_GROUND = {"desaturation": 0.0, "tint": (1.0, 1.0, 1.0), "blur_mip": 0}
GROUND_SHARPNESS = 60.0            # below-horizon factor = saturate(-z_normalized x this): full a degree under P's horizon


def _conn(mel, a, out, b, pin):
    """connect_material_expressions, but a pin name it does not know is an error, not a silently missing link."""
    if not mel.connect_material_expressions(a, out, b, pin):
        raise RuntimeError(f"cannot connect {a.get_name()}.{out or 'out'} to {b.get_name()}.{pin or 'in'}")


def _ground_lookup(mel, mat, ground: dict):
    """The ground-projection lookup (build_dome_material, ground=...): returns the node giving Q - P (cm, world axes).
    Camera-relative, so no large-world-coordinate math in the pixel: V = W - C (WorldPosition, camera relative) is the
    view ray to the dome point; the camera stands h_c = C.z - GroundZ above the ground (at least 1 cm: from below the
    ground there is no ground to see); the ray meets the ground before the dome when V.z < -h_c, at t = h_c / -V.z, and
    then Q - C = V t. Q - P = (Q - C) + (C - P). The switch is a saturated step (no If node: its pin names vary)."""
    E = unreal

    def node(cls, x, y, **props):
        n = mel.create_material_expression(mat, cls, x, y)
        for k, v in props.items():
            n.set_editor_property(k, v)
        return n

    def link(a, b, pin="", out=""):
        _conn(mel, a, out, b, pin)

    def mask(src, ch, x, y):
        m = node(E.MaterialExpressionComponentMask, x, y)
        for c in ("r", "g", "b", "a"):                  # every channel explicitly: a new mask starts as R + G
            m.set_editor_property(c, c in ch)
        link(src, m)
        return m

    def binop(cls, a, b, x, y, const_b=None):
        n = node(cls, x, y)
        link(a, n, "A")
        if b is not None:
            link(b, n, "B")
        elif const_b is not None:
            n.set_editor_property("const_b", float(const_b))
        return n

    wp = node(E.MaterialExpressionWorldPosition, -1900, 0)
    wp.set_editor_property("world_position_shader_offset", E.WorldPositionIncludedOffsets.WPT_CAMERA_RELATIVE)
    cam = node(E.MaterialExpressionCameraPositionWS, -1900, 300)
    pc = node(E.MaterialExpressionVectorParameter, -1900, 450, parameter_name="ProjectionCenter",
              default_value=E.LinearColor(*[float(c) for c in ground["center_cm"]], 0.0))
    gz = node(E.MaterialExpressionScalarParameter, -1900, 600, parameter_name="GroundZ",
              default_value=float(ground["ground_z_cm"]))
    pc3 = mask(pc, "rgb", -1750, 450)
    cp = binop(E.MaterialExpressionSubtract, cam, pc3, -1600, 350)                 # C - P
    camz = mask(cam, "b", -1750, 300)
    hc0 = binop(E.MaterialExpressionSubtract, camz, gz, -1600, 250)               # C.z - GroundZ
    hc = binop(E.MaterialExpressionMax, hc0, None, -1500, 250, const_b=1.0)
    vz = mask(wp, "b", -1750, 100)
    negvz = binop(E.MaterialExpressionMultiply, vz, None, -1600, 100, const_b=-1.0)
    den = binop(E.MaterialExpressionMax, negvz, None, -1500, 100, const_b=0.001)
    t = binop(E.MaterialExpressionDivide, hc, den, -1400, 150)                     # h_c / -V.z
    vt = binop(E.MaterialExpressionMultiply, wp, t, -1300, 50)                     # V t: the ground point - C
    # step: 1 when -V.z > h_c (the ray goes down more than the camera's height before the dome: the ground is nearer)
    d = binop(E.MaterialExpressionSubtract, negvz, hc, -1400, 250)
    big = binop(E.MaterialExpressionMultiply, d, None, -1300, 250, const_b=1.0e6)
    step = node(E.MaterialExpressionSaturate, -1200, 250)
    link(big, step)
    q = node(E.MaterialExpressionLinearInterpolate, -1100, 50)                     # Q - C
    link(wp, q, "A")
    link(vt, q, "B")
    link(step, q, "Alpha")
    out = binop(E.MaterialExpressionAdd, q, cp, -1000, 100)                        # Q - P
    return out


def _ground_tint(mel, mat, tex, look, ground: dict, uvs, cube):
    """The sampled colour, below the projection centre's horizon replaced by the same direction read GROUND_BLUR_MIP
    mips down (a smooth ground: the bundled skies have none), desaturated (GroundDesaturation) and multiplied by
    GroundTint, faded in over a degree (look = the Q - P node, uvs = the turned lookup the sharp sample reads)."""
    E = unreal
    blur = mel.create_material_expression(mat, E.MaterialExpressionTextureSampleParameterCube, -500, 650)
    blur.set_editor_property("parameter_name", "HDRI")             # the same parameter: one texture to swap
    blur.set_editor_property("texture", cube)
    blur.set_editor_property("mip_value_mode", E.TextureMipValueMode.TMVM_MIP_LEVEL)
    blur.set_editor_property("const_mip_value", int(ground.get("blur_mip", GROUND_BLUR_MIP)))
    _conn(mel, uvs, "", blur, "UVs")
    nrm = mel.create_material_expression(mat, E.MaterialExpressionNormalize, -900, 600)
    _conn(mel, look, "", nrm, "")
    nz = mel.create_material_expression(mat, E.MaterialExpressionComponentMask, -800, 600)
    for c in ("r", "g", "b", "a"):
        nz.set_editor_property(c, c == "b")
    _conn(mel, nrm, "", nz, "")
    k = mel.create_material_expression(mat, E.MaterialExpressionMultiply, -700, 600)
    k.set_editor_property("const_b", -GROUND_SHARPNESS)
    _conn(mel, nz, "", k, "A")
    below = mel.create_material_expression(mat, E.MaterialExpressionSaturate, -600, 600)
    _conn(mel, k, "", below, "")
    des_p = mel.create_material_expression(mat, E.MaterialExpressionScalarParameter, -600, 450)
    des_p.set_editor_property("parameter_name", "GroundDesaturation")
    des_p.set_editor_property("default_value", float(ground.get("desaturation", GROUND_DESATURATION)))
    des = mel.create_material_expression(mat, E.MaterialExpressionDesaturation, -450, 400)
    _conn(mel, blur, "RGB", des, "Input")
    _conn(mel, des_p, "", des, "Fraction")
    tint_p = mel.create_material_expression(mat, E.MaterialExpressionVectorParameter, -450, 500)
    tint_p.set_editor_property("parameter_name", "GroundTint")
    tint_p.set_editor_property("default_value", E.LinearColor(*ground.get("tint", GROUND_TINT), 1.0))
    tint3 = mel.create_material_expression(mat, E.MaterialExpressionComponentMask, -350, 500)
    for c in ("r", "g", "b", "a"):
        tint3.set_editor_property(c, c in "rgb")
    _conn(mel, tint_p, "", tint3, "")
    tinted = mel.create_material_expression(mat, E.MaterialExpressionMultiply, -300, 450)
    _conn(mel, des, "", tinted, "A")
    _conn(mel, tint3, "", tinted, "B")
    mix = mel.create_material_expression(mat, E.MaterialExpressionLinearInterpolate, -200, 300)
    _conn(mel, tex, "RGB", mix, "A")
    _conn(mel, tinted, "", mix, "B")
    _conn(mel, below, "", mix, "Alpha")
    return mix


def remove(world, report: list, sun: tuple | None = None) -> bool:
    """The engine sky again: undo apply() when the lighting no longer wants an HDRI (panel Lighting card, "Engine sky").
    Deletes the sky dome WS_HDRISky (the dome's material and the cube asset stay on disk, unused), points the sky lights
    back at the scene capture with no cubemap turn, restores the engine sky sphere (WS_SkySphere, linked to WS_Sun) that
    apply() removed, and aims the WS_ suns at `sun` = (pitch, yaw) when given (apply() had aimed them at the HDRI's).
    Exposure is not touched: lighting._post_process sets the intake's before this runs. One undo step. Returns whether
    there was a dome to remove (a map that never had an HDRI is left alone)."""
    domes = [a for a in _actors(world, unreal.Actor) if a.get_actor_label() == DOME_LABEL]
    if not domes:
        return False
    eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    with unreal.ScopedEditorTransaction("WebShip: engine sky (remove HDRI)"):
        for a in domes:
            eas.destroy_actor(a)
        _log(report, f"removed the sky dome {DOME_LABEL}")
        for sky in _actors(world, unreal.SkyLight):
            sc = sky.get_component_by_class(unreal.SkyLightComponent)
            sky.modify()
            sc.set_editor_property("source_type", unreal.SkyLightSourceType.SLS_CAPTURED_SCENE)
            sc.set_editor_property("cubemap", None)
            sc.set_editor_property("source_cubemap_angle", 0.0)
            sc.recapture_sky()
            _log(report, f"{sky.get_actor_label()}: captured scene again (no cubemap)")
        suns = [a for a in _actors(world, unreal.DirectionalLight) if a.get_actor_label().startswith("WS_")]
        if sun is not None:
            for s in suns:
                s.modify()
                s.set_actor_rotation(unreal.Rotator(roll=0.0, pitch=sun[0], yaw=sun[1]), False)
        from webship import lighting
        lighting.restore_sky_sphere(world, suns[0] if suns else None, report)
    return True


def _scene_box(world):
    """Every placed mesh under 500 m, as one box: what the view-direction dome must hold (and what decides "a site")."""
    lo, hi = [1e18, 1e18, 1e18], [-1e18, -1e18, -1e18]
    for a in _actors(world, unreal.StaticMeshActor):
        if a.get_actor_label() == DOME_LABEL:
            continue
        o, e = a.get_actor_bounds(False)
        if max(e.x, e.y, e.z) > 25000 or e.x + e.y + e.z <= 0:
            continue
        for i, (c, x) in enumerate(((o.x, e.x), (o.y, e.y), (o.z, e.z))):
            lo[i], hi[i] = min(lo[i], c - x), max(hi[i], c + x)
    return lo, hi


def _is_plant_actor(actor) -> bool:
    from webship import impostors
    for c in actor.get_components_by_class(unreal.StaticMeshComponent):
        if impostors.FOLIAGE_MASTER in {impostors._root_name(x) for x in c.get_materials() if x}:
            return True
    return False


def scene_facts(world) -> dict:
    """What webship/backdrop.py decides from (cm): "boxes" [(label, centre, half extent)] of the placed meshes (WebShip's
    own WS_ actors, effects and plants left out: a tree is not the building, and a forest would chain buildings
    together), "start" the PlayerStart's location (the same pick as tour._collect), "cameras" [(label, eye)]."""
    boxes = []
    for a in _actors(world, unreal.StaticMeshActor):
        label = a.get_actor_label()
        if label.startswith("WS_") or _is_plant_actor(a):
            continue
        o, e = a.get_actor_bounds(False)
        if e.x + e.y + e.z <= 0:
            continue
        boxes.append((label, (o.x, o.y, o.z), (e.x, e.y, e.z)))
    starts = list(unreal.GameplayStatics.get_all_actors_of_class(world, unreal.PlayerStart))
    start = None
    if starts:
        starts.sort(key=lambda a: (a.get_actor_label() != "WS_PlayerStart", "VR" not in [str(t) for t in a.tags],
                                   a.get_actor_label()))
        p = starts[0].get_actor_location()
        start = (p.x, p.y, p.z)
    cams = []
    for c in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.CameraActor):
        comp = getattr(c, "camera_component", None) or c
        p = comp.get_world_location()
        cams.append((c.get_actor_label(), (p.x, p.y, p.z)))
    return {"boxes": boxes, "start": start, "cameras": cams}


def _house_box(world):
    """The main building's box (backdrop.main_building: the largest filled structure a viewpoint stands in, terrain,
    backdrops, props and plants left out), else every mesh's (_scene_box). It used to be every mesh under 500 m: on an
    exterior that is the terrain's box, not the house's (Lightmass Portals on the wrong walls)."""
    from webship import backdrop, intake
    f = scene_facts(world)
    play = (intake.load_intake().get("zones") or {}).get("play")
    b = backdrop.main_building(f["boxes"], play, ([f["start"]] if f["start"] else []) + [p for _l, p in f["cameras"]])
    return (b["lo"], b["hi"]) if b else _scene_box(world)


def _is_glass(material) -> bool:
    m = material
    while isinstance(m, unreal.MaterialInstance) and m.get_editor_property("parent"):
        m = m.get_editor_property("parent")
    return m is not None and m.get_name() == GLASS_MASTER


WALL_CELL_CM = 10.0
WALL_NEAR_CM = 60.0               # triangles within this of a side of the building's box belong to that wall


def wall_openings(world, report: list) -> list:
    """Windows = holes in the building's outer walls. Each side of the building's box (x-, x+, y-, y+, roof) is
    rasterized (10 cm) from every triangle lying within WALL_NEAR_CM of it, opaque or glass; window glass counts as an
    opening (light goes through). Openings = connected glass/empty regions that don't touch the edge of the face (the
    edge = outside an L-shaped footprint). SUITE_1: its glass-object search found showers and partitions, while the
    real daylight comes through a 4 m unglazed opening; sides of an L-shape's notch are not covered."""
    from webship import start as _start
    q, lists = unreal.GeometryScript_MeshQueries, unreal.GeometryScript_List
    read = unreal.GeometryScriptMeshReadLOD()
    read.set_editor_property("lod_type", unreal.GeometryScriptLODType.RENDER_DATA)
    lo, hi = _house_box(world)
    g_cm = WALL_CELL_CM
    faces = []
    for ax, val, name in ((0, lo[0], "x-"), (0, hi[0], "x+"), (1, lo[1], "y-"), (1, hi[1], "y+"), (2, hi[2], "roof")):
        a1, a2 = [i for i in range(3) if i != ax]
        n1, n2 = int((hi[a1] - lo[a1]) / g_cm) + 1, int((hi[a2] - lo[a2]) / g_cm) + 1
        faces.append({"ax": ax, "val": val, "name": name, "a1": a1, "a2": a2, "n1": n1, "n2": n2,
                      "solid": bytearray(n1 * n2), "glass": bytearray(n1 * n2)})
    for mesh, t in _start._mesh_placements(world):
        dm, outcome = unreal.GeometryScript_AssetUtils.copy_mesh_from_static_mesh(
            mesh, unreal.DynamicMesh(), unreal.GeometryScriptCopyMeshFromAssetOptions(), read)
        if outcome != unreal.GeometryScriptOutcomePins.SUCCESS:
            continue
        glass_ids = {i for i, m in enumerate(mesh.get_editor_property("static_materials"))
                     if _is_glass(m.get_editor_property("material_interface"))}
        ids = lists.convert_index_list_to_array(unreal.GeometryScript_Materials.get_all_triangle_material_i_ds(dm)[1])
        xf = _start._transform_fn(t)
        w = [xf((v.x, v.y, v.z)) for v in lists.convert_vector_list_to_array(q.get_all_vertex_positions(dm, False)[1])]
        for tri, mid in zip(lists.convert_triangle_list_to_array(q.get_all_triangle_indices(dm, False)[1]), ids):
            pa, pb, pc = w[tri.x], w[tri.y], w[tri.z]
            for f in faces:
                ax, val, a1, a2, n1 = f["ax"], f["val"], f["a1"], f["a2"], f["n1"]
                if max(abs(pa[ax] - val), abs(pb[ax] - val), abs(pc[ax] - val)) > WALL_NEAR_CM:
                    continue
                grid = f["glass"] if mid in glass_ids else f["solid"]
                ext = max(max(pa[a1], pb[a1], pc[a1]) - min(pa[a1], pb[a1], pc[a1]),
                          max(pa[a2], pb[a2], pc[a2]) - min(pa[a2], pb[a2], pc[a2]))
                n = max(1, int(ext / (g_cm / 2)) + 1)
                for i in range(n + 1):
                    for j in range(n + 1 - i):
                        u, v = i / n, j / n
                        c1 = int((pa[a1] + (pb[a1] - pa[a1]) * u + (pc[a1] - pa[a1]) * v - lo[a1]) / g_cm)
                        c2 = int((pa[a2] + (pb[a2] - pa[a2]) * u + (pc[a2] - pa[a2]) * v - lo[a2]) / g_cm)
                        if 0 <= c1 < n1 and 0 <= c2 < f["n2"]:
                            grid[c2 * n1 + c1] = 1
    boxes = []
    for f in faces:
        n1, n2, solid = f["n1"], f["n2"], f["solid"]
        seen = bytearray(n1 * n2)
        for start in range(n1 * n2):
            if solid[start] or seen[start]:
                continue
            stack, cells, edge = [start], [], False
            seen[start] = 1
            while stack:
                k = stack.pop()
                cells.append(k)
                k1, k2 = k % n1, k // n1
                if k1 in (0, n1 - 1) or k2 in (0, n2 - 1):
                    edge = True
                for d1, d2 in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    m1, m2 = k1 + d1, k2 + d2
                    if 0 <= m1 < n1 and 0 <= m2 < n2:
                        m = m2 * n1 + m1
                        if not solid[m] and not seen[m]:
                            seen[m] = 1
                            stack.append(m)
            area = len(cells) * g_cm * g_cm / 1e4
            if edge or area < PORTAL_MIN_AREA_M2:
                continue
            c1s, c2s = [k % n1 for k in cells], [k // n1 for k in cells]
            bmin, bmax = [0.0] * 3, [0.0] * 3
            bmin[f["ax"]], bmax[f["ax"]] = f["val"] - WALL_NEAR_CM / 2, f["val"] + WALL_NEAR_CM / 2
            bmin[f["a1"]], bmax[f["a1"]] = lo[f["a1"]] + min(c1s) * g_cm, lo[f["a1"]] + (max(c1s) + 1) * g_cm
            bmin[f["a2"]], bmax[f["a2"]] = lo[f["a2"]] + min(c2s) * g_cm, lo[f["a2"]] + (max(c2s) + 1) * g_cm
            glazed = sum(f["glass"][k] for k in cells) * 100 // len(cells)
            boxes.append((bmin, bmax, round(area, 2)))
            _log(report, f"opening in the {f['name']} wall: {round(area, 2)} m2 ({glazed}% glazed), "
                         f"{[round(x) for x in bmin]} .. {[round(x) for x in bmax]}")
    if not boxes:
        _log(report, "no opening found in the outer walls: daylight can't come in, the interior needs lamps")
    return boxes


def window_boxes(world, report: list) -> list:
    """(Unused: found showers and partitions on SUITE_1; see wall_openings.) Boxes of glass triangles, clustered."""
    q = unreal.GeometryScript_MeshQueries
    lists = unreal.GeometryScript_List
    read = unreal.GeometryScriptMeshReadLOD()
    read.set_editor_property("lod_type", unreal.GeometryScriptLODType.RENDER_DATA)
    from webship.start import _transform_fn
    tris_world = []
    for actor in _actors(world, unreal.Actor):
        for comp in actor.get_components_by_class(unreal.StaticMeshComponent):
            mesh = comp.static_mesh
            if mesh is None or isinstance(comp, unreal.InstancedStaticMeshComponent):
                continue
            glass_slots = {i for i in range(comp.get_num_materials()) if _is_glass(comp.get_material(i))}
            if not glass_slots:
                continue
            dm, outcome = unreal.GeometryScript_AssetUtils.copy_mesh_from_static_mesh(
                mesh, unreal.DynamicMesh(), unreal.GeometryScriptCopyMeshFromAssetOptions(), read)
            if outcome != unreal.GeometryScriptOutcomePins.SUCCESS:
                continue
            ids = lists.convert_index_list_to_array(unreal.GeometryScript_Materials.get_all_triangle_material_i_ds(dm)[1])
            verts = lists.convert_vector_list_to_array(q.get_all_vertex_positions(dm, False)[1])
            tris = lists.convert_triangle_list_to_array(q.get_all_triangle_indices(dm, False)[1])
            xf = _transform_fn(comp.get_world_transform())
            for t, mid in zip(tris, ids):
                if mid in glass_slots:
                    tris_world.append(tuple(xf((verts[i].x, verts[i].y, verts[i].z)) for i in (t.x, t.y, t.z)))
    # cluster: triangles whose centroids fall in touching CLUSTER_CM voxels
    parent = {}

    def find(k):
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k
    vox_tris = {}
    for n, tri in enumerate(tris_world):
        c = tuple(int(math.floor(sum(p[i] for p in tri) / 3 / CLUSTER_CM)) for i in range(3))
        vox_tris.setdefault(c, []).append(n)
        parent.setdefault(c, c)
    for c in list(vox_tris):
        for d in [(dx, dy, dz) for dx in (-1, 0, 1) for dy in (-1, 0, 1) for dz in (-1, 0, 1)]:
            nb = (c[0] + d[0], c[1] + d[1], c[2] + d[2])
            if nb in parent:
                ra, rb = find(c), find(nb)
                if ra != rb:
                    parent[ra] = rb
    clusters = {}
    for c, ns in vox_tris.items():
        clusters.setdefault(find(c), []).extend(ns)
    hlo, hhi = _house_box(world)
    boxes = []
    for ns in clusters.values():
        pts = [p for n in ns for p in tris_world[n]]
        lo = [min(p[i] for p in pts) for i in range(3)]
        hi = [max(p[i] for p in pts) for i in range(3)]
        area = 0.0
        for n in ns:
            a, b, c = tris_world[n]
            u = [b[i] - a[i] for i in range(3)]
            v = [c[i] - a[i] for i in range(3)]
            cr = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
            area += 0.5 * math.sqrt(sum(x * x for x in cr)) / 1e4
        near_out = min(lo[0] - hlo[0], hhi[0] - hi[0], lo[1] - hlo[1], hhi[1] - hi[1]) <= PORTAL_NEAR_OUTSIDE_CM
        if area / 2 >= PORTAL_MIN_AREA_M2 and near_out:          # / 2: panes usually have two faces
            boxes.append((lo, hi, round(area / 2, 2)))
    _log(report, f"glass: {len(tris_world)} triangles, {len(clusters)} groups, {len(boxes)} windows on the outside")
    return boxes


def place_portals(world, boxes, report: list) -> int:
    eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    for a in _actors(world, unreal.LightmassPortal):
        if a.get_actor_label().startswith(PORTAL_PREFIX):
            eas.destroy_actor(a)
    for n, (lo, hi, _area) in enumerate(boxes):
        centre = unreal.Vector(*[(lo[i] + hi[i]) / 2 for i in range(3)])
        half = [max((hi[i] - lo[i]) / 2 + 5.0, 10.0) for i in range(3)]     # 5 cm margin, >= 20 cm thick
        portal = eas.spawn_actor_from_class(unreal.LightmassPortal, centre)
        portal.set_actor_label(f"{PORTAL_PREFIX}{n}")
        comp = portal.get_component_by_class(unreal.LightmassPortalComponent)
        comp.set_relative_scale3d(unreal.Vector(*half))                     # the portal box is +/-1 x scale
    _log(report, f"{len(boxes)} Lightmass Portals ({PORTAL_PREFIX}*), "
                 f"{round(sum(b[2] for b in boxes), 1)} m2 of window")
    return len(boxes)


SITE_M = 150.0                    # a "house" box wider than this is a site (Serre_GRP01: 1.8 km): no portals


def apply(world=None, hdr_path: str | Path | None = None, exposure_bias: float = 2.0,
          portals: bool | None = None, dome_material: str = "M_WS_HDRISky", reuse_cube: bool = False,
          rotation_deg: float | None = None, aim: tuple | None = None, twinmotion_angle: float | None = None,
          backdrop: dict | None = None, keep_suns: bool = False, dome: bool = True,
          dome_intensity: float = 1.0) -> list:
    """backdrop: the ground-projected backdrop (webship/backdrop.py: {"center" [x, y] m, "radius" m, "ground_z" m,
    "projection_height" m, "photo_ground"}, as lighting._backdrop resolved it): the dome is then centred on the building at the ground,
    with that radius, and M_WS_HDRIBackdrop projects the image onto the ground plane from the projection centre. None:
    the view-direction dome (M_WS_HDRISky) over the house box, as before. The actor is WS_HDRISky either way (remove(),
    lights_export, light_layers find it by that label) and the sky light is the same single WS_SkyLight.
    portals: OPT-IN (intake lighting "portals": true; None and False place none). The automatic ones were wrong on
    SUITE_1 (Docs/HANDOFF_ARCHIVE.md: the owner deleted them by hand), and a bad portal costs a bake. When on, a site box
    wider than SITE_M still gets none: wall_openings rasterizes each side of the box at 10 cm, which a 1.8 km site
    can't afford, and a site's daylight doesn't come in through windows anyway.
    rotation_deg / aim: the sky's turn (rotation_for): a number of degrees, or the (pitch, yaw) of the sun the HDRI's sun must
    meet. Both None = unturned. The turn goes to the dome and to the sky light, the same number.
    keep_suns: intake "lighting" "keep_blender_sun" (Docs/PLAN_BLENDER_BAKE.md 6c, "same lights"): a directional light
    WebShip did not make (not WS_*: Blender's own sun) keeps its rotation; only WebShip's suns are aimed at the HDRI's
    (suns_to_aim). Without it every sun was re-aimed, Blender's included, and the Lightmass bake no longer saw the
    artist's sun. With no sun left to aim the HDRI's sun file is not needed (a Blender world sky has none to find).
    dome: False = no visible sky dome (the sky light alone; a Blender world sky the camera does not see the same way)."""
    world = world or unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    hdr = Path(hdr_path) if hdr_path else default_hdr()
    report: list = []
    from webship.usd_intake import suns_to_aim
    all_suns = [a for a in _actors(world, unreal.DirectionalLight)]
    aimed = suns_to_aim([a.get_actor_label() for a in all_suns], keep_suns)
    sun_info = ensure_sidecar(hdr) if (aimed or rotation_deg is None) else None
    turn, note = rotation_for(hdr, rotation_deg, aim, twinmotion_angle)
    cube = import_cube(hdr, report, reuse=reuse_cube)
    ground = None
    if backdrop:
        from webship import backdrop as _bd
        ground = {"center_cm": _bd.projection_center_cm(backdrop), "ground_z_cm": float(backdrop["ground_z"]) * 100.0}
        if backdrop.get("photo_ground"):
            ground.update(PHOTO_GROUND)      # an image with its own ground: projected as it is (backdrop.decide)
        if dome_material == "M_WS_HDRISky":
            dome_material = "M_WS_HDRIBackdrop"
    # no dome: no dome material either (rebuilding the shared M_WS_HDRISky would change another map's dome)
    extra = {"intensity": float(dome_intensity)} if float(dome_intensity) != 1.0 else {}
    mat = build_dome_material(cube, report, dome_material, turn, ground=ground, **extra) if dome else None
    if note:
        _log(report, note)
    eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    hlo, hhi = _scene_box(world)
    centre = unreal.Vector(*[(hlo[i] + hhi[i]) / 2 for i in range(3)])
    half_diag_m = math.sqrt(sum((hhi[i] - hlo[i]) ** 2 for i in range(3))) / 200.0
    dome_m = min(5000.0, max(DOME_RADIUS_M, 1.2 * half_diag_m))     # a site must fit inside the dome
    if backdrop:
        centre = unreal.Vector(float(backdrop["center"][0]) * 100.0, float(backdrop["center"][1]) * 100.0,
                               float(backdrop["ground_z"]) * 100.0)
        dome_m = float(backdrop["radius"])
    site = max(hhi[0] - hlo[0], hhi[1] - hlo[1]) > SITE_M * 100
    with unreal.ScopedEditorTransaction("WebShip: HDRI daylight"):
        for a in _actors(world, unreal.Actor):
            if a.get_actor_label() in ("WS_SkySphere", DOME_LABEL):
                eas.destroy_actor(a)
        if not dome:
            _log(report, "no sky dome: the sky light alone lights the scene; engine sky sphere removed")
        else:
            dome_actor = eas.spawn_actor_from_class(unreal.StaticMeshActor, centre)
            dome_actor.set_actor_label(DOME_LABEL)
            smc = dome_actor.static_mesh_component
            smc.set_mobility(unreal.ComponentMobility.MOVABLE)                 # out of Lightmass
            smc.set_static_mesh(unreal.load_asset("/Engine/BasicShapes/Sphere"))
            smc.set_material(0, mat)
            smc.set_editor_property("cast_shadow", False)
            smc.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
            dome_actor.set_actor_scale3d(unreal.Vector(1, 1, 1) * (dome_m * 100 / 50))
        if dome and backdrop:
            _log(report, f"HDRI backdrop {DOME_LABEL}: ground-projected, centre ({centre.x / 100:.1f}, {centre.y / 100:.1f}) m "
                         f"on the ground at {centre.z / 100:.2f} m, {dome_m:.0f} m radius, projected from "
                         f"{float(backdrop['projection_height']):.2f} m above the ground; Movable, no shadow; engine sky "
                         f"sphere removed")
        elif dome:
            _log(report, f"sky dome {DOME_LABEL}: {dome_m:.0f} m radius, Movable, no shadow; engine sky sphere removed")

        skies = _actors(world, unreal.SkyLight)
        if not skies:
            skies = [eas.spawn_actor_from_class(unreal.SkyLight, centre)]
            skies[0].set_actor_label("WS_SkyLight")
        for sky in skies:
            sc = sky.get_component_by_class(unreal.SkyLightComponent)
            sky.modify()
            sc.set_editor_property("source_type", unreal.SkyLightSourceType.SLS_SPECIFIED_CUBEMAP)
            sc.set_editor_property("cubemap", cube)
            # NEGATED: ReflectionEnvironmentShaders.usf CopyCubemapToCubeFaceColorPS samples the source at
            # (x cos a - y sin a, x sin a + y cos a, z) = R(+a)·dir, which moves the sky to a SMALLER yaw; the dome samples
            # at R(-turn)·dir (a larger yaw, with the sun at yaw + turn). The same number on both turned them apart.
            sc.set_editor_property("source_cubemap_angle", -turn)
            sc.recapture_sky()
            _log(report, f"{sky.get_actor_label()}: specified cubemap {cube.get_name()}, "
                         f"{sc.get_editor_property('mobility')}, intensity {sc.get_editor_property('intensity')}")

        for sun in all_suns:
            if sun.get_actor_label() not in aimed:
                _log(report, f"{sun.get_actor_label()}: kept as the scene set it (keep_blender_sun: not aimed at the HDRI's sun)")
                continue
            sun.modify()
            yaw = sun_info["sun_yaw"] + turn            # the HDRI's sun, turned with its sky
            sun.set_actor_rotation(unreal.Rotator(roll=0.0, pitch=sun_info["sun_pitch"], yaw=yaw), False)
            _log(report, f"{sun.get_actor_label()}: aimed like the HDRI sun (pitch {sun_info['sun_pitch']}, yaw {yaw:.1f})")
        for light_cls in (unreal.PointLight, unreal.SpotLight, unreal.RectLight):
            for a in _actors(world, light_cls):
                c = a.get_component_by_class(unreal.LightComponent)
                _log(report, f"kept {light_cls.__name__} {a.get_actor_label()}: {c.get_editor_property('mobility')}, "
                             f"intensity {c.get_editor_property('intensity')}")

        if not portals:
            _log(report, "portals: off (set lighting.portals true for a single building with windows)")
        elif not site:
            place_portals(world, wall_openings(world, report), report)
        else:
            _log(report, f"no Lightmass Portals: a site ({(hhi[0] - hlo[0]) / 100:.0f} x {(hhi[1] - hlo[1]) / 100:.0f} m), "
                         f"not one building")

        for p in _actors(world, unreal.PostProcessVolume):
            if p.get_actor_label().startswith("WS_"):
                p.modify()
                s = p.get_editor_property("settings")
                s.set_editor_property("override_auto_exposure_method", True)
                s.set_editor_property("auto_exposure_method", unreal.AutoExposureMethod.AEM_MANUAL)
                s.set_editor_property("override_auto_exposure_bias", True)
                s.set_editor_property("auto_exposure_bias", exposure_bias)
                p.set_editor_property("settings", s)
                _log(report, f"{p.get_actor_label()}: manual exposure {exposure_bias:+.1f}")
    return report

