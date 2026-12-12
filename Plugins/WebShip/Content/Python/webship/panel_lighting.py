"""The Lighting card of the panel's Audits & Baking tab, as pure functions (no `unreal`: Tests/test_panel_lighting.py runs
on any Python). panel.py reads the widgets and calls plan(); lighting_presets.apply_lighting() saves the result and runs
the lighting step.

The card is a front for the intake "lighting" keys the lighting step already reads (lighting.settings, sun.resolve,
tm_hdri.lighting_for, hdri.rotation_for). The sun combo is the explicit intake key "sun" ("twinmotion" | "hdri" |
"default"), which sun.resolve honours right after a hand-set sun_rotation: so every sky takes every sun it can physically
have. plan() writes or removes keys, then asks sun.resolve() what the rules make of them and refuses only an impossible
combination (the date's sun with no date and site in the scene; the HDRI's sun with the engine sky; no Twinmotion HDRI).

Choices (the combo texts are the choices, so a label in the panel and a branch here cannot drift apart):

  Sky   Automatic backdrop (<preset>)  no sky chosen (backdrop.wanted): the ground-projected backdrop, a preset matched to
                                the sun, centred on the main building (webship/backdrop.py; the label names the preset
                                the last run chose, from intake "hdri_auto")
        Engine sky              "sky": "engine", no "hdri": the engine's sky sphere (lighting.hdri_applies is False)
        <preset label>          lighting_presets.PRESETS[key]: "preset" + the preset's keys (apply_preset's own)
        Twinmotion HDRI         the .tm's extracted sky: tm_hdri.lighting_for (hdri_source twinmotion, its angle, its
                                exposure unless hand-tuned: twinmotion_auto)
        Custom: <file>          "hdri" = a .hdr the user chose earlier (a path the intake already holds)
        Poly Haven: <name> (2k) the same, for a file the Poly Haven gallery downloaded: "hdri" + "hdri_polyhaven" (its
                                id, name, resolution and whether Poly Haven lists it as a pure sky: backdrop.decide)
        Poly Haven...           the gallery first (webship/polyhaven_gallery.py: pick, download, verify), then as above
        Custom .hdr...          the same, asking for the file first
  Sun   Twinmotion date and site / Aligned to the HDRI sun / Default / Hand-set (keep)   (SUN_SOURCES below)
  Backdrop  Auto (<what it gives>) / Ground-projected / Plain dome: intake "backdrop_mode" auto / on / off
                                (backdrop.decide; "auto" is the key's absence). Three states, not a check box: "auto"
                                follows the image (a ground or not), the other two force it.

A preset that is left takes its own keys with it (sun_intensity, sun_temperature, sky_intensity, twinmotion_lights,
hdri_exposure) but only the ones still equal to the preset's value: a value changed by hand stays.
"""

from __future__ import annotations

import copy
import math
import os

from webship import backdrop as _bd
from webship import sun as _sun
from webship import tm_hdri as _tm

AUTO = "Automatic backdrop"
ENGINE = "Engine sky"
TM = "Twinmotion HDRI"
TM_NONE = "Twinmotion HDRI (none in this scene)"
CUSTOM_NEW = "Custom .hdr..."
CUSTOM_PREFIX = "Custom: "
POLYHAVEN_NEW = "Poly Haven..."
POLYHAVEN_PREFIX = "Poly Haven: "

BACKDROP_AUTO = "Auto"
BACKDROP_ON = "Ground-projected"
BACKDROP_OFF = "Plain dome"
BACKDROP_KEY = {BACKDROP_ON: "on", BACKDROP_OFF: "off"}          # Auto = no "backdrop_mode"

SUN_TM = "Twinmotion date and site"
SUN_HDRI = "Aligned to the HDRI sun"
SUN_DEFAULT = "Default"
SUN_KEEP = "Hand-set (keep)"
SUN_LABELS = (SUN_TM, SUN_HDRI, SUN_DEFAULT, SUN_KEEP)

# the sun.resolve "sun_source" values each choice stands for (sun.resolve decides; this only names what is acceptable)
SUN_SOURCES = {SUN_TM: ("twinmotion",), SUN_HDRI: ("twinmotion_hdri", "preset", "hdri"), SUN_DEFAULT: ("default",),
               SUN_KEEP: ("user",)}
SUN_KEY = {SUN_TM: "twinmotion", SUN_HDRI: "hdri", SUN_DEFAULT: "default"}     # the intake "lighting" "sun" values
USER_SUN_KEYS = ("sun_rotation", "sun_pitch", "sun_yaw")          # what makes sun.resolve say "user"
SKY_OWNED = ("hdri", "preset", "hdri_source", "twinmotion_sky_angle_deg", "hdri_sun_matching", "twinmotion_auto",
             "hdri_auto", "hdri_polyhaven")
PRESET_OWNED = ("sun_intensity", "sun_temperature", "sky_intensity", "twinmotion_lights", "hdri_exposure")
EXPOSURE_RANGE = (-10.0, 10.0)
DEFAULT_HDRI_EV = 2.0            # lighting._apply_hdri's default when "hdri_exposure" is absent


# ------------------------------------------------------------------------------------------------------- reading
def preset_labels(presets: dict) -> dict:
    """display label -> preset key, in the presets' order."""
    return {p["label"]: k for k, p in presets.items()}


def tm_record(inventory: dict | None) -> dict | None:
    rec = (inventory or {}).get("hdri")
    return rec if isinstance(rec, dict) else None


def tm_available(inventory: dict | None, project_dir=None) -> bool:
    """The Twinmotion scene's sky was extracted and may be used (the same test tm_hdri.lighting_for applies)."""
    rec = tm_record(inventory)
    return bool(rec) and _tm.lighting_for(rec, {}, project_dir)[0] is not None


def sky_kind(lighting: dict | None, presets: dict) -> tuple:
    """("auto", the preset the last run chose or None) | ("engine", None) | ("preset", key) | ("twinmotion", None) |
    ("custom", path): what the intake keys say the sky is (the same order as lighting.settings: a chosen sky, then the
    engine sky asked for by name, else the automatic backdrop)."""
    lighting = lighting or {}
    if lighting.get("preset") in presets:
        return "preset", lighting["preset"]
    if lighting.get("hdri_source") == "twinmotion" and lighting.get("hdri"):
        return "twinmotion", None
    if isinstance(lighting.get("hdri"), str) and lighting["hdri"]:
        return "custom", lighting["hdri"]
    if not _bd.wanted(lighting):
        return "engine", None
    return "auto", (lighting.get("hdri_auto") or {}).get("preset")


def auto_label(lighting: dict | None, presets: dict) -> str:
    """"Automatic backdrop (Day, partly cloudy)": the preset the last lighting run matched to the sun, when known."""
    key = ((lighting or {}).get("hdri_auto") or {}).get("preset")
    return f"{AUTO} ({presets[key]['label']})" if key in presets else AUTO


def polyhaven_record(lighting: dict | None, path: str | None = None) -> dict | None:
    """intake "hdri_polyhaven" when it describes `path` (default: the intake's own "hdri"): the gallery's download."""
    rec = (lighting or {}).get("hdri_polyhaven")
    path = path if path is not None else (lighting or {}).get("hdri")
    if not isinstance(rec, dict) or not path or not rec.get("hdri"):
        return None
    norm = lambda p: str(p).replace("\\", "/").lower()               # noqa: E731
    return rec if norm(path).endswith(norm(rec["hdri"])) else None


def custom_label(path: str, record: dict | None = None) -> str:
    """"Custom: studio.hdr", or "Poly Haven: Venice Sunset (2k)" for a file the gallery downloaded."""
    if record:
        res = f" ({record['res']})" if record.get("res") else ""
        return POLYHAVEN_PREFIX + str(record.get("name") or record.get("id") or "HDRI") + res
    return CUSTOM_PREFIX + os.path.basename(str(path).replace("\\", "/"))


def sky_options(presets: dict, tm_ok: bool, custom_path: str | None = None, auto: str = AUTO,
                record: dict | None = None) -> list[str]:
    """The Sky combo's options, in order: the automatic backdrop (the default), engine sky, the presets, the Twinmotion
    sky, a known custom (or Poly Haven) file, the Poly Haven gallery, the picker."""
    out = [auto, ENGINE, *preset_labels(presets), TM if tm_ok else TM_NONE]
    if custom_path:
        out.append(custom_label(custom_path, record))
    out += [POLYHAVEN_NEW, CUSTOM_NEW]
    return out


def backdrop_auto_label(lighting: dict | None, presets: dict) -> str:
    """"Auto (ground-projected)" / "Auto (plain dome)": what Auto gives the sky the intake holds now (backdrop.decide)."""
    lighting = {k: v for k, v in (lighting or {}).items() if k != "backdrop_mode"}
    kind, detail = sky_kind(lighting, presets)
    if kind == "engine":
        return f"{BACKDROP_AUTO} (no HDRI)"
    hdr = presets[detail]["hdri"] if kind == "preset" else (
        ((lighting.get("hdri_auto") or {}).get("hdri") or "puresky") if kind == "auto" else lighting.get("hdri"))
    d = _bd.decide(lighting, hdr, automatic=kind == "auto")
    return f"{BACKDROP_AUTO} ({'ground-projected' if d['on'] else 'plain dome'})"


def backdrop_options(lighting: dict | None, presets: dict) -> list[str]:
    return [backdrop_auto_label(lighting, presets), BACKDROP_ON, BACKDROP_OFF]


def backdrop_choice(lighting: dict | None, presets: dict) -> str:
    m = _bd.mode(lighting)
    return BACKDROP_ON if m == "on" else BACKDROP_OFF if m == "off" else backdrop_auto_label(lighting, presets)


def has_site(inventory: dict | None) -> bool:
    """The scene has a Twinmotion date and coordinates to aim the sun with."""
    return _sun._site(inventory) is not None


def sun_options(keep: bool, site: bool = True) -> list[str]:
    """The Sun combo's options: "Hand-set (keep)" only while the intake holds a hand-set sun, the date's sun only when
    the scene has a date and site."""
    return [s for s in SUN_LABELS if (keep or s != SUN_KEEP) and (site or s != SUN_TM)]


def initial(lighting: dict | None, inventory: dict | None, presets: dict, project_dir=None) -> dict:
    """What the card shows when it opens (and after a run): the combos' selections and the two boxes, from the intake."""
    lighting = lighting or {}
    kind, detail = sky_kind(lighting, presets)
    tm_ok = tm_available(inventory, project_dir)
    custom = detail if kind == "custom" else None
    if kind == "preset":
        sky = presets[detail]["label"]
    elif kind == "twinmotion":
        sky = TM if tm_ok else TM_NONE
    elif kind == "custom":
        sky = custom_label(detail, polyhaven_record(lighting, detail))
    elif kind == "auto":
        sky = auto_label(lighting, presets)
    else:
        sky = ENGINE
    src = _sun.resolve(_bd.sun_lighting(lighting), inventory)["sun_source"]
    sun = {"user": SUN_KEEP, "twinmotion": SUN_TM, "default": SUN_DEFAULT}.get(src, SUN_HDRI)   # preset / hdri: aligned
    auto_ev = (lighting.get("hdri_auto") or {}).get("hdri_exposure", DEFAULT_HDRI_EV)
    ev = lighting.get("exposure_bias", 0.0) if kind == "engine" else lighting.get(
        "hdri_exposure", auto_ev if kind == "auto" else DEFAULT_HDRI_EV)
    rot = lighting.get("hdri_rotation_deg")
    return {"sky": sky, "sun": sun, "tm_ok": tm_ok,
            "sky_options": sky_options(presets, tm_ok, custom, auto_label(lighting, presets),
                                       polyhaven_record(lighting, custom) if custom else None),
            "backdrop": backdrop_choice(lighting, presets), "backdrop_options": backdrop_options(lighting, presets),
            "sun_options": sun_options(src == "user", has_site(inventory)), "custom": custom,
            "exposure": _num(ev), "rotation": "" if rot is None else _num(rot)}


def _num(v) -> str:
    try:
        return f"{float(v):g}"
    except (TypeError, ValueError):
        return ""


def describe(lighting: dict | None, inventory: dict | None, presets: dict) -> str:
    """The Current row: what the last lighting setup used, from the intake (the run writes sun_source and
    hdri_rotation_applied there)."""
    lighting = lighting or {}
    kind, detail = sky_kind(lighting, presets)
    if kind == "preset":
        sky = presets[detail]["label"]
    elif kind == "twinmotion":
        rec = tm_record(inventory) or {}
        sky = f"Twinmotion HDRI {rec.get('name') or os.path.basename(str(lighting.get('hdri', '')))}".strip()
    elif kind == "custom":
        rec = polyhaven_record(lighting, detail)
        sky = (f"Poly Haven {rec.get('name') or rec.get('id')}" if rec else
               "custom " + os.path.basename(detail.replace("\\", "/")))
    elif kind == "auto":
        sky = auto_label(lighting, presets).replace(AUTO, "automatic backdrop")
    else:
        sky = ENGINE
    key = "exposure_bias" if kind == "engine" else "hdri_exposure"
    auto_ev = (lighting.get("hdri_auto") or {}).get("hdri_exposure", DEFAULT_HDRI_EV)
    ev = lighting.get(key, 0.0 if kind == "engine" else auto_ev if kind == "auto" else DEFAULT_HDRI_EV)
    text = (f"Sky {sky} (hdri_source {kind}) · sun {lighting.get('sun_source') or 'not set up yet'}"
            f" · exposure {float(ev):+.1f} EV")
    turned = lighting.get("hdri_rotation_applied")
    if kind != "engine" and isinstance(turned, (int, float)):
        text += f" · sky turned {turned:.1f} deg"
    b = lighting.get("backdrop")
    applied = lighting.get("backdrop_applied", kind == "auto")         # the last run's output (lighting.setup)
    if kind != "engine" and applied and isinstance(b, dict) and b.get("radius"):
        text += (f" · ground-projected from {float(b.get('projection_height', 0)):.2f} m above "
                 f"{float(b.get('ground_z', 0)):.2f} m, {float(b['radius']):.0f} m radius")
    return text


# ------------------------------------------------------------------------------------------------------- writing
def _parse(text: str, what: str, lo: float | None = None, hi: float | None = None) -> float:
    try:
        v = float(str(text).strip().replace(",", "."))
    except ValueError:
        raise ValueError(f"{what} must be a number") from None
    if not math.isfinite(v) or (lo is not None and not lo <= v <= hi):
        raise ValueError(f"{what} must be a number" + ("" if lo is None else f" from {lo:g} to {hi:g}"))
    return v


def _leave_preset(new: dict, presets: dict) -> None:
    """Take a preset's own keys away when its sky is left, the ones still at the preset's value (a hand edit stays)."""
    p = presets.get(new.get("preset"))
    if not p:
        return
    for k in PRESET_OWNED:
        if k in new and k in p and new[k] == p[k]:
            new.pop(k)


def plan(lighting: dict | None, inventory: dict | None, presets: dict, sky: str, sun: str, exposure: str,
         exposure_shown: str, rotation: str, custom_path: str | None = None, project_dir=None,
         backdrop: str | None = None, polyhaven: dict | None = None) -> tuple:
    """(the new intake "lighting" dict, "") or (None, why not). Pure: the intake itself is not touched.

    exposure_shown is the text the box showed when it was filled: a box still showing it is "not edited", so a new sky
    brings its own exposure (a preset's, the Twinmotion sky's) instead of the previous sky's number. rotation blank =
    automatic (no "hdri_rotation_deg"). backdrop: the Backdrop combo's text (None: a panel built before the combo,
    "backdrop_mode" left as it is). polyhaven: the gallery's record of the file in custom_path (polyhaven.intake_record),
    written as "hdri_polyhaven" with it."""
    new = copy.deepcopy(lighting or {})
    before = sky_kind(new, presets)
    labels = preset_labels(presets)
    try:
        ev = None if not str(exposure).strip() or str(exposure).strip() == str(exposure_shown).strip() \
            else _parse(exposure, "Exposure", *EXPOSURE_RANGE)
        rot = None if not str(rotation).strip() else _parse(rotation, "Sky rotation")
    except ValueError as e:
        return None, str(e)

    # ---- the sky ("sky": "engine" is the engine sky asked for by name; any other choice takes it away)
    if sky.startswith(AUTO):
        kind = ("auto", None)
        new.pop("sky", None)
        if before[0] != "auto":
            _leave_preset(new, presets)
            for k in SKY_OWNED:
                new.pop(k, None)
            if ev is None:
                new.pop("hdri_exposure", None)       # the previous sky's exposure does not carry over
    elif sky == ENGINE:
        kind = ("engine", None)
        _leave_preset(new, presets)
        for k in SKY_OWNED:
            new.pop(k, None)
        new["sky"] = "engine"
    elif sky in labels:
        kind = ("preset", labels[sky])
        if before != kind:                       # the same preset again keeps its hand-tuned numbers
            _leave_preset(new, presets)
            for k in SKY_OWNED:                  # apply_preset's own reset, plus the sky the preset replaces
                new.pop(k, None)
            new.update({k: v for k, v in presets[kind[1]].items() if k != "label"})
            new["preset"] = kind[1]
    elif sky in (TM, TM_NONE):
        rec = tm_record(inventory)
        if sky == TM_NONE or not tm_available(inventory, project_dir):
            return None, "This scene has no extracted Twinmotion HDRI: choose another sky."
        kind = ("twinmotion", None)
        if before[0] != "twinmotion":
            _leave_preset(new, presets)
            for k in SKY_OWNED:
                new.pop(k, None)
        keys, _why = _tm.lighting_for(rec, new, project_dir)      # honours twinmotion_auto (a hand-tuned value stays)
        new.update(keys)
    elif sky in (CUSTOM_NEW, POLYHAVEN_NEW) or sky.startswith(CUSTOM_PREFIX) or sky.startswith(POLYHAVEN_PREFIX):
        path = custom_path or (before[1] if before[0] == "custom" and sky not in (CUSTOM_NEW, POLYHAVEN_NEW) else None)
        if not path:
            return None, ("Choose an HDRI in the Poly Haven gallery first." if sky == POLYHAVEN_NEW
                          else "Choose the .hdr file first.")
        kind = ("custom", path)
        if before != kind:
            _leave_preset(new, presets)
            for k in SKY_OWNED:
                new.pop(k, None)
            new["hdri"] = path
            if ev is None:
                new.pop("hdri_exposure", None)       # the previous sky's exposure does not carry over
        if polyhaven:
            new["hdri_polyhaven"] = {**polyhaven, "hdri": path}
        elif custom_path and sky == CUSTOM_NEW:      # a file picked by hand: not the gallery's, whatever was there
            new.pop("hdri_polyhaven", None)
    else:
        return None, f"Unknown sky {sky!r}."
    if kind[0] != "engine":
        new.pop("sky", None)

    # ---- the backdrop (backdrop.decide reads it; Auto is the key's absence)
    if backdrop is not None:
        if backdrop.startswith(BACKDROP_AUTO):
            new.pop("backdrop_mode", None)
        elif backdrop in BACKDROP_KEY:
            new["backdrop_mode"] = BACKDROP_KEY[backdrop]
        else:
            return None, f"Unknown backdrop {backdrop!r}."

    # ---- exposure and rotation
    new_key = "exposure_bias" if kind[0] == "engine" else "hdri_exposure"
    if ev is not None:
        new[new_key] = ev
    if kind[0] != "engine":
        if rot is None:
            new.pop("hdri_rotation_deg", None)
        else:
            new["hdri_rotation_deg"] = rot

    # ---- the sun: remove what would outrank the choice, set what the rules read, then ask the rules
    if sun not in SUN_LABELS:
        return None, f"Unknown sun {sun!r}."
    if sun != SUN_KEEP:
        for k in USER_SUN_KEYS:
            new.pop(k, None)
        new["sun"] = SUN_KEY[sun]                                # sun.resolve honours it before the sky's own rules
        if kind[0] == "twinmotion":
            new["hdri_sun_matching"] = sun == SUN_HDRI           # Twinmotion's own switch, kept coherent with the choice
    got = _sun.resolve(_bd.sun_lighting(new), inventory)["sun_source"]
    ok = SUN_SOURCES[sun]
    if sun != SUN_KEEP and got not in ok:
        return None, _refusal(sun, sky, got, kind[0])
    return new, ""


def _refusal(sun: str, sky: str, got: str, kind: str) -> str:
    head = f"\"{sun}\" can't go with \"{sky}\"."
    if sun == SUN_TM:
        return head + " The scene has no Twinmotion date and site."
    if sun == SUN_HDRI and kind == "engine":
        return head + " The engine sky has no HDRI sun."
    return head + f" The lighting rules would use the {got} sun."


# ------------------------------------------------------------------------------------------------------- file picker
def _ofn_class():
    import ctypes
    from ctypes import wintypes as wt

    class OPENFILENAMEW(ctypes.Structure):
        _fields_ = [("lStructSize", wt.DWORD), ("hwndOwner", wt.HWND), ("hInstance", wt.HINSTANCE),
                    ("lpstrFilter", ctypes.c_void_p), ("lpstrCustomFilter", ctypes.c_void_p),
                    ("nMaxCustFilter", wt.DWORD), ("nFilterIndex", wt.DWORD), ("lpstrFile", ctypes.c_void_p),
                    ("nMaxFile", wt.DWORD), ("lpstrFileTitle", ctypes.c_void_p), ("nMaxFileTitle", wt.DWORD),
                    ("lpstrInitialDir", ctypes.c_void_p), ("lpstrTitle", ctypes.c_void_p), ("Flags", wt.DWORD),
                    ("nFileOffset", wt.WORD), ("nFileExtension", wt.WORD), ("lpstrDefExt", ctypes.c_void_p),
                    ("lCustData", wt.LPARAM), ("lpfnHook", ctypes.c_void_p), ("lpTemplateName", ctypes.c_void_p),
                    ("pvReserved", ctypes.c_void_p), ("dwReserved", wt.DWORD), ("FlagsEx", wt.DWORD)]
    return OPENFILENAMEW


def pick_file(title: str = "Choose an HDRI", start_dir: str | None = None) -> str | None:
    """The Windows "Open" dialog for a .hdr (the engine has no Python file dialog; tkinter is not in its Python).
    Returns the path or None (cancelled, or not Windows). Modal: the editor waits, as it does for any dialog."""
    if os.name != "nt":
        return None
    import ctypes
    Ofn = _ofn_class()
    filt = ctypes.create_unicode_buffer("Radiance HDR (*.hdr)\0*.hdr\0All files (*.*)\0*.*\0\0", 64)
    # the dialog may only be given a buffer large enough for the path: 32 K characters is the system limit
    out = ctypes.create_unicode_buffer(32768)
    ttl = ctypes.create_unicode_buffer(title)
    init = ctypes.create_unicode_buffer(start_dir or "")
    o = Ofn()
    o.lStructSize = ctypes.sizeof(Ofn)
    o.hwndOwner = ctypes.windll.user32.GetForegroundWindow()
    o.lpstrFilter, o.nFilterIndex = ctypes.addressof(filt), 1
    o.lpstrFile, o.nMaxFile = ctypes.addressof(out), len(out)
    o.lpstrTitle = ctypes.addressof(ttl)
    o.lpstrInitialDir = ctypes.addressof(init) if start_dir else None
    o.Flags = 0x1000 | 0x800 | 0x8 | 0x80000          # file and path must exist, keep the cwd, Explorer style
    if not ctypes.windll.comdlg32.GetOpenFileNameW(ctypes.byref(o)):
        return None
    return os.path.normpath(out.value)
