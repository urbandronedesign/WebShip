"""A Twinmotion image's camera look (exposure, white balance) as numbers WebShip can use. Pure: no Unreal import.

Source: intake twinmotion.inventory "exposure" (tmfile.EXPOSURE_KEYS, decoded from the image property tracks). Each value is
either one number (every image agrees) or {"by_media": {image name: number}}. The keys used:

  mAutoExposureToggle     bool: auto exposure on. mAutoExposureBias is then the image's compensation,
  mManualExposureBias     otherwise this is its manual exposure value
  mWhiteTemperature       Kelvin; Twinmotion's neutral is 6500 (the same convention as Unreal's white balance, which it is built on)

THE EXPOSURE MAPPING (exposure_ev, the one function; Tests/test_look.py). WebShip's own exposure is calibrated, not absolute:
lighting.DEFAULTS exposure_bias 0 and the presets' hdri_exposure 1.0-3.0 are tuned for WebShip's sun (3.14 lux) and sky, not
for Twinmotion's physically scaled sun, so Twinmotion's absolute bias (the survey shows values like -6.5) would black the scene
out if copied. What carries over is the DIFFERENCE between images: the author raised one image and lowered another. So an
image's WebShip EV is its bias minus the scene's reference bias (the median over its images), times EV_PER_TM_STEP, clamped:
a scene whose images agree changes nothing, and the preset's calibrated exposure stays the baseline. EV_PER_TM_STEP is 1.0
(Twinmotion's bias slider is in photographic stops, like Unreal's, which it is built on; assumed, not measured: change the
constant if an owner check says otherwise). The viewer applies it as 2^EV on its own measured exposure on arrival at a stop;
the Unreal post-process volume takes the first image's value (what a visitor sees on arrival).
"""

from __future__ import annotations

import re
import statistics

EV_PER_TM_STEP = 1.0
EV_LIMIT = 3.0                          # no look moves an image further than +-3 stops from the baseline
WHITE_NEUTRAL_K = 6500.0
WHITE_RANGE_K = (1500.0, 15000.0)       # outside this a value is not a plausible white balance in Kelvin


def _num(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _fold(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s).lower())


def _for_image(value, name: str):
    """One property's value for one image: the shared number, or that image's entry of a by_media dict (matched by the
    name exactly, then folded: 'Image 1' = 'image1'). None when the images disagree and this one has no entry."""
    if isinstance(value, dict) and "by_media" in value:
        per = value["by_media"] or {}
        if name in per:
            return per[name]
        folded = {_fold(k): v for k, v in per.items()}
        return folded.get(_fold(name))
    return value


def image_look(exposure: dict | None, name: str) -> dict:
    """What the .tm says for one image: {"exposure_mode": "auto" | "manual" | None, "tm_bias": float | None,
    "white_temperature": float | None (Kelvin, in range)}. Missing facts are None, never guessed."""
    exposure = exposure or {}
    toggle = _for_image(exposure.get("mAutoExposureToggle"), name)
    mode = None if toggle is None else ("auto" if toggle else "manual")
    auto, manual = _num(_for_image(exposure.get("mAutoExposureBias"), name)), _num(_for_image(exposure.get("mManualExposureBias"), name))
    bias = auto if mode == "auto" else manual if mode == "manual" else (manual if manual is not None else auto)
    k = _num(_for_image(exposure.get("mWhiteTemperature"), name))
    if k is not None and not (WHITE_RANGE_K[0] <= k <= WHITE_RANGE_K[1]):
        k = None
    return {"exposure_mode": mode, "tm_bias": bias, "white_temperature": k}


def exposure_ev(tm_bias: float, reference: float) -> float:
    """Twinmotion's exposure bias of an image -> WebShip EV relative to the preset's baseline (see the module note):
    (bias - reference) * EV_PER_TM_STEP, clamped to +-EV_LIMIT, rounded to a thousandth."""
    ev = (float(tm_bias) - float(reference)) * EV_PER_TM_STEP
    return round(max(-EV_LIMIT, min(EV_LIMIT, ev)), 3)


def _image_names(inventory: dict) -> list[str]:
    """The image names of the inventory (summary or full): its "media" list, images only, in tour order."""
    names = [m["name"] for m in (inventory.get("media") or []) if m.get("kind", "image") == "image" and m.get("name")]

    def key(n):
        m = re.search(r"(\d+)\s*$", n)
        return (0 if m else 1, int(m.group(1)) if m else 0, n.lower())
    return sorted(names, key=key)


def looks(inventory: dict | None) -> dict:
    """{image name: {"exposure_bias": EV, "white_temperature": K}} for every image with at least one of them (keys absent
    when the .tm has no value). Pure; the reference is the median over the images that have a bias."""
    inventory = inventory or {}
    exposure = inventory.get("exposure") or {}
    names = _image_names(inventory)
    raw = {n: image_look(exposure, n) for n in names}
    biases = [r["tm_bias"] for r in raw.values() if r["tm_bias"] is not None]
    ref = statistics.median(biases) if biases else 0.0
    out = {}
    for n, r in raw.items():
        item = {}
        if r["tm_bias"] is not None:
            item["exposure_bias"] = exposure_ev(r["tm_bias"], ref)
        if r["white_temperature"] is not None:
            item["white_temperature"] = round(r["white_temperature"])
        if item:
            out[n] = item
    return out


def for_camera(all_looks: dict, label: str) -> dict:
    """The look of the image a camera label names (exact, then folded), or {}."""
    if label in all_looks:
        return dict(all_looks[label])
    folded = {_fold(k): v for k, v in all_looks.items()}
    return dict(folded.get(_fold(label), {}))


def volume_look(inventory: dict | None) -> dict:
    """What the WebShip post-process volume takes: the FIRST image's look (the view a visitor arrives on), as
    {"look_ev": EV, "white_temp": K}; a key is absent when the .tm gives no value."""
    all_looks = looks(inventory)
    names = _image_names(inventory or {})
    first = next((all_looks[n] for n in names if n in all_looks), {})
    out = {}
    if "exposure_bias" in first:
        out["look_ev"] = first["exposure_bias"]
    if "white_temperature" in first:
        out["white_temp"] = float(first["white_temperature"])
    return out
