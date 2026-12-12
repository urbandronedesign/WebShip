"""The Bake lighting card's "GPU Lightmass settings": the most important UGPULightmassSettings, as a front for the
owner's intake "lighting" "gpu" pins (gpu_bake.resolve's last layer). Pure Python (no ``unreal``): the panel (panel.py)
reads widget texts and hands them here; Tests/test_panel_gpu.py runs it with the engine's python.exe alone.

What a field shows: the EFFECTIVE value for the quality chosen in the card (gpu_bake.resolve: BASE, the quality table,
the profile's "bake" "gpu", then the owner's pins), so the box never lies about what the next bake uses. A pinned field
says so in its note ("Pinned for Production." / "Pinned (all qualities).").

The pin rules (Docs/USER_GUIDE.md, "GPU Lightmass settings"):
- A field left at what it showed changes nothing (an existing pin stays a pin).
- A field set to what the quality gives WITHOUT any owner pin is NOT pinned (any pin of it is removed): writing the
  quality's own value would freeze it, and switching quality would then silently keep the old quality's samples.
- Any other value pins. The four sample counts (the keys gpu_bake.QUALITY varies: GI, stationary shadows, irradiance
  cache quality, volumetric quality multiplier) pin PER QUALITY ("quality": {"<Q>": {...}}), so Preview stays a
  preview after the owner raised Production's GI samples. Everything else (on/off, denoiser, cache spacing, corner
  rejection, cell size, compression) pins FLAT, for every quality: those are choices about the scene (interior or
  exterior, leaks, the web export), not about how long to sample. A flat pin also drops any per-quality pin of the same
  key (a hand-written one would otherwise beat it at that quality).
- Ranges are the engine's ClampMin / ClampMax (GPULightmassSettings.h, 5.9). A bad entry anywhere = one message naming
  every bad field, and NOTHING is written (no half-saved card).
- Reset to quality removes the owner's pins of these fields, flat and per quality, for every quality. Other intake keys,
  other "gpu" keys (a hand-pinned tile pool, say) and the rest of "lighting" are kept.

Not exposed: the mode (Full Bake is what WebShip's runner needs), progress bars, the tile pool and the tile passes per
tick (machine bounds the size preflight owns: gpu_bake.REDUCED), the debug view, the trial samples of ray guiding.
"""

from __future__ import annotations

from webship import gpu_bake

ON_OFF = ("On", "Off")
# Intel Open Image Denoise / the simple firefly remover (EGPULightmassDenoiser) after the bake (EGPULightmassDenoising
# Options OnCompletion), or no denoising (DenoisingOptions None; the Denoiser key is then irrelevant and not written).
DENOISERS = ("Intel OIDN", "Firefly removal only", "None")
_DENOISE_VALUES = {
    "Intel OIDN": {"denoising_options": "ON_COMPLETION", "denoiser": "INTEL_OIDN"},
    "Firefly removal only": {"denoising_options": "ON_COMPLETION", "denoiser": "SIMPLE_FIREFLY_REMOVER"},
    "None": {"denoising_options": "NONE"},
}
COMPRESS = ("Auto", "On", "Off")       # Auto = None: the world's Lightmass value, which the bake mode sets (gpu_bake.BASE)


class Field:
    """One row. name: the widget infix (Gpu<name>, Gpu<name>Note); kind: "int" | "float" | "choice"; keys: the intake
    keys it writes (the denoiser writes two); lo / hi: the engine's clamp; blank: an empty box means None."""

    def __init__(self, name, label, kind, keys, hint, lo=None, hi=None, options=(), blank=False, placeholder=""):
        self.name, self.label, self.kind, self.keys, self.hint = name, label, kind, tuple(keys), hint
        self.lo, self.hi, self.options, self.blank, self.placeholder = lo, hi, tuple(options), blank, placeholder
        # per quality exactly when the quality table varies it: the one source is gpu_bake.QUALITY
        self.per_quality = any(k in gpu_bake.QUALITY["High"] for k in self.keys)

    # ---- the value as the bake config holds it <-> the value of the field (a number, None, or an option label)
    def value_of(self, cfg: dict):
        k = self.keys[0]
        if self.name == "Denoiser":
            if cfg.get("denoising_options") == "NONE":
                return "None"
            return "Firefly removal only" if cfg.get("denoiser") == "SIMPLE_FIREFLY_REMOVER" else "Intel OIDN"
        if self.name == "Compress":
            v = cfg.get(k)
            return "Auto" if v is None else ("On" if v else "Off")
        if self.options == ON_OFF:
            return "On" if cfg.get(k) else "Off"
        return cfg.get(k)

    def values(self, v) -> dict:
        """The intake keys a field value writes."""
        k = self.keys[0]
        if self.name == "Denoiser":
            return dict(_DENOISE_VALUES[v])
        if self.name == "Compress":
            return {k: None if v == "Auto" else v == "On"}
        if self.options == ON_OFF:
            return {k: v == "On"}
        return {k: v}

    def text(self, v) -> str:
        if v is None:
            return ""
        if self.kind == "float":
            return f"{float(v):g}"
        if self.kind == "int":
            return str(int(v))
        return str(v)

    def parse(self, text: str):
        """The field's text -> its value; ValueError with a one-line reason."""
        t = (text or "").strip()
        if self.kind == "choice":
            if t not in self.options:
                raise ValueError(f"{self.label}: {t!r} is not one of {', '.join(self.options)}")
            return t
        if not t:
            if self.blank:
                return None
            raise ValueError(f"{self.label}: empty (a number from {self.lo:g} to {self.hi:g})")
        try:
            v = float(t.replace(",", "."))
        except ValueError:
            raise ValueError(f"{self.label}: {t!r} is not a number ({self.lo:g} to {self.hi:g})") from None
        if self.kind == "int":
            if v != int(v):
                raise ValueError(f"{self.label}: {t!r} is not a whole number ({self.lo:g} to {self.hi:g})")
            v = int(v)
        if not self.lo <= v <= self.hi:
            raise ValueError(f"{self.label}: {t} is outside {self.lo:g} to {self.hi:g} (the engine's range)")
        return v

    def same(self, a, b) -> bool:
        if self.kind == "float" and a is not None and b is not None:
            return abs(float(a) - float(b)) < 1e-6
        return a == b


# The rows, in the card's order (what each trades is its hint: the note under the row). Ranges: GPULightmassSettings.h.
# Two settings beyond the owner's list, each for interiors, WebShip's main case: Aggressive leak prevention (light
# leaking under walls and ceilings is the commonest GPU Lightmass interior defect, and the engine's own fix for it) and
# Corner rejection (the other leak / blotch lever of the irradiance cache, already a WebShip default, now visible).
FIELDS = (
    Field("GiSamples", "GI samples", "int", ("gi_samples",),
          "Paths per texel: more = less noise in the bounce light; bake time grows with it.", 32, 65536),
    Field("ShadowSamples", "Shadow samples", "int", ("stationary_light_shadow_samples",),
          "Stationary lights' shadow maps: more = smoother soft shadow edges.", 32, 65536),
    Field("IrrCache", "Irradiance cache", "choice", ("use_irradiance_caching",),
          "On for interiors (brighter, faster bounce light, slight bias); off for exteriors.", options=ON_OFF),
    Field("IrrQuality", "Cache quality", "int", ("irradiance_cache_quality",),
          "Samples per cache cell: more = fewer blotches in dim corners.", 4, 65536),
    Field("IrrSpacing", "Cache cell size", "int", ("irradiance_cache_spacing",),
          "Smaller = finer bounce detail and fewer leaks, slower (Epic: 32).", 4, 1024),
    Field("IrrCorner", "Corner rejection", "float", ("irradiance_cache_corner_rejection",),
          "Higher = fewer leaks and blotches in corners, more noise (0 to 8).", 0.0, 8.0),
    Field("LeakPrevent", "Leak prevention", "choice", ("use_irradiance_cache_backface_detection",),
          "Aggressive: stops light leaking under walls; more fireflies, wants cache quality 256+.", options=ON_OFF),
    Field("RayGuiding", "Ray guiding", "choice", ("use_first_bounce_ray_guiding",),
          "First-bounce guiding: interiors lit through windows converge faster; costs trial samples.", options=ON_OFF),
    Field("Denoiser", "Denoiser", "choice", ("denoising_options", "denoiser"),
          "OIDN: clean, can smear fine detail; firefly removal keeps detail and grain; None: raw.", options=DENOISERS),
    Field("VlmQuality", "Volumetric quality", "int", ("volumetric_lightmap_quality_multiplier",),
          "Samples for the volumetric lightmap (lighting on moving objects and foliage).", 1, 256),
    Field("VlmCell", "Volumetric cell (cm)", "int", ("volumetric_lightmap_detail_cell_size",),
          "Blank = the world's setting. Halving it can take 8x the memory and time.", 1, 20000, blank=True,
          placeholder="world's"),
    Field("Compress", "Compress lightmaps", "choice", ("compress_lightmaps",),
          "Auto = the bake mode's choice. Off: no block artefacts, 4x the size on disk.", options=COMPRESS),
)
BY_NAME = {f.name: f for f in FIELDS}
KEYS = tuple(k for f in FIELDS for k in f.keys)


def _without(own: dict | None, field: Field, quality: str | None, all_qualities: bool) -> dict:
    """A copy of own without this field's keys: flat, and per quality (this one, or all of them)."""
    out = {k: v for k, v in (own or {}).items() if k not in field.keys}
    if isinstance(out.get("quality"), dict):
        qs = {}
        for q, sub in out["quality"].items():
            sub = dict(sub or {})
            if all_qualities or q == quality:
                for k in field.keys:
                    sub.pop(k, None)
            if sub:
                qs[q] = sub
        if qs:
            out["quality"] = qs
        else:
            out.pop("quality")
    return out


def pinned(field: Field, quality: str, own: dict | None) -> str | None:
    """"quality" (pinned for this quality), "flat" (for every quality) or None. A per-quality pin wins (resolve applies
    the owner's per-quality table after its flat keys)."""
    own = own or {}
    if any(k in ((own.get("quality") or {}).get(quality) or {}) for k in field.keys):
        return "quality"
    if any(k in own for k in field.keys):
        return "flat"
    return None


def rows(quality: str, profile_gpu: dict | None, own_gpu: dict | None) -> list[dict]:
    """What the card shows for `quality`: one {name, label, kind, options, text, value, pinned, note, placeholder} per
    FIELDS row. Raises what resolve raises (an unknown key in the intake): the panel says it instead of guessing."""
    eff = gpu_bake.resolve(quality, profile_gpu, own_gpu)
    out = []
    for f in FIELDS:
        v = f.value_of(eff)
        pin = pinned(f, quality, own_gpu)
        lead = {"quality": f"Pinned for {quality}. ", "flat": "Pinned (all qualities). "}.get(pin, "")
        out.append({"name": f.name, "label": f.label, "kind": f.kind, "options": list(f.options), "text": f.text(v),
                    "value": v, "pinned": pin, "note": lead + f.hint, "placeholder": f.placeholder})
    return out


def edits(texts: dict, quality: str, profile_gpu: dict | None, own_gpu: dict | None) -> dict:
    """The card's texts ({field name: text}; a name not given = unchanged) -> the new owner "gpu" dict, by the pin rules
    above. Raises ValueError with ONE message naming every bad field; nothing is half-applied."""
    fields = [(BY_NAME[n], t) for n, t in texts.items() if n in BY_NAME]
    parsed, bad = {}, []
    for f, t in fields:
        try:
            parsed[f.name] = f.parse(t)
        except ValueError as e:
            bad.append(str(e))
    if bad:
        raise ValueError("GPU Lightmass settings not saved: " + "; ".join(bad))
    own = _without(own_gpu, Field("_", "", "int", (), ""), None, False)    # a cleaned copy (empty sub-tables gone)
    eff = gpu_bake.resolve(quality, profile_gpu, own)
    for f, _t in fields:
        v = parsed[f.name]
        if f.same(v, f.value_of(eff)):
            continue                                            # untouched: keep whatever pin state it had
        base = f.value_of(gpu_bake.resolve(quality, profile_gpu, _without(own, f, None, True)))
        if f.same(v, base):
            own = _without(own, f, quality, not f.per_quality)  # the quality's own value: not a pin
            if f.per_quality:                                   # a flat pin of a sample count would still win here
                own = {k: x for k, x in own.items() if k not in f.keys}
            continue
        if f.per_quality:
            own = _without(own, f, quality, False)
            own.setdefault("quality", {}).setdefault(quality, {}).update(f.values(v))
        else:
            own = _without(own, f, quality, True)
            own.update(f.values(v))
    gpu_bake.resolve(quality, profile_gpu, own)                  # never hand back a dict the bake would refuse
    return own


def reset(own_gpu: dict | None) -> dict:
    """Reset to quality: the owner's pins of every FIELDS key removed (flat and every quality); other keys kept."""
    own = dict(own_gpu or {})
    for f in FIELDS:
        own = _without(own, f, None, True)
    return own


def store(lighting: dict | None, own_gpu: dict | None) -> dict:
    """intake "lighting" with "gpu" set to own_gpu, or without it when empty (absent = no pins, as tm-intake writes it).
    The other "lighting" keys are kept as they are."""
    out = dict(lighting or {})
    if own_gpu:
        out["gpu"] = own_gpu
    else:
        out.pop("gpu", None)
    return out
