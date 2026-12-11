"""Where the sun is, from a date, a place and a clock: the pure half of "the sun follows the Twinmotion date and site".

No Unreal import, so Tests/test_sun.py runs on any Python. lighting.py asks resolve() for the sun settings and aims WS_Sun
with them (lighting._aim_sun); lights_export.py then carries the rotation to the viewer without knowing about any of this
(it reads the actor).

solar_position(): the NOAA solar calculator (Meeus' low-accuracy series, good to about 0.01 degree for the years that
matter here). Azimuth is clockwise from north, elevation is geometric (no refraction: a light's direction, not a
photograph's horizon).

THE TIME ZONE. A .tm date is an FDateTime: ticks with no zone (tmfile._ticks reads it as a naive local time), and the
file has no time-zone property at all (the SUN_KEYS in tmfile are the whole set: mDate, mCoordinates, mSunIntensity,
mSunTemperature, ...). What Twinmotion's date control shows is the wall clock of the site, so we read the date as local
time and need the site's zone. Python has no coordinates -> zone lookup (no tz database ships with the engine Python), so
ZONES is a small table of bounding boxes for the regions archviz sites are usually in, each with its standard offset and its
daylight-saving rule (EU, US, southern-hemisphere, none). The DST is decided on the DATE: a French site in July is UTC+2, not
the round(longitude / 15) = UTC+0 that the first version assumed (30 degrees of azimuth). Outside the table the nominal
round(longitude / 15) hours, no DST, is the fallback. The boxes are coarse: a border town can land in the neighbour's zone
(western Romania, the Polish-Lithuanian corner, Ciudad Juarez, Broken Hill), which is an hour, about 15 degrees of azimuth.
intake "lighting" "utc_offset_hours" overrides the table for a project that knows better; the report names the zone and offset.

NORTH. The scene's north is not in the file either (Datasmith's Geolocation is empty, Docs/TWINMOTION_FIDELITY.md), so
+X of the Unreal world is taken as north and +Y as east (a left-handed world: yaw turns clockwise seen from above, the
same sense as a compass). intake "lighting" "north_yaw" (degrees, default 0) is the compass heading of +X, for a model
that was built turned.
"""

from __future__ import annotations

import datetime
import math

TM_DEFAULT_SUN_LUX = 100000.0     # Twinmotion's stock sun (Serre's .tm reads exactly this): mSunIntensity is in lux
WEBSHIP_SUN_LUX = 3.14            # lighting.DEFAULTS sun_intensity, the WebShip sun this ratio scales (Tests/test_sun.py holds them equal)
SUN_RATIO_RANGE = (0.0, 3.0)      # a Twinmotion sun outside 0-3x its default is clamped, not trusted
SUN_OFF_BELOW_DEG = 0.0           # the sun is below the horizon: WS_Sun is switched off (a night), not aimed at the ground
TEMPERATURE_RANGE_K = (1000.0, 40000.0)    # a sun colour temperature outside this is not a Kelvin value (units unmeasured)


def _julian_day(when_utc: datetime.datetime) -> float:
    """Julian day of a UTC datetime (Meeus ch. 7, Gregorian)."""
    y, m = when_utc.year, when_utc.month
    d = when_utc.day + (when_utc.hour + (when_utc.minute + (when_utc.second + when_utc.microsecond / 1e6) / 60.0) / 60.0) / 24.0
    if m <= 2:
        y -= 1
        m += 12
    a = y // 100
    b = 2 - a + a // 4
    return math.floor(365.25 * (y + 4716)) + math.floor(30.6001 * (m + 1)) + d + b - 1524.5


def _sun_terms(when_utc: datetime.datetime) -> tuple[float, float]:
    """(declination in degrees, equation of time in minutes) at a UTC instant: the NOAA spreadsheet's columns."""
    t = (_julian_day(when_utc) - 2451545.0) / 36525.0
    l0 = (280.46646 + t * (36000.76983 + t * 0.0003032)) % 360.0                 # geometric mean longitude
    m = math.radians(357.52911 + t * (35999.05029 - 0.0001537 * t))               # mean anomaly
    e = 0.016708634 - t * (0.000042037 + 0.0000001267 * t)                        # orbit eccentricity
    c = (math.sin(m) * (1.914602 - t * (0.004817 + 0.000014 * t)) + math.sin(2 * m) * (0.019993 - 0.000101 * t)
         + math.sin(3 * m) * 0.000289)                                            # equation of the centre
    omega = math.radians(125.04 - 1934.136 * t)
    lam = math.radians(l0 + c - 0.00569 - 0.00478 * math.sin(omega))              # apparent longitude
    eps0 = 23.0 + (26.0 + (21.448 - t * (46.815 + t * (0.00059 - t * 0.001813))) / 60.0) / 60.0
    eps = math.radians(eps0 + 0.00256 * math.cos(omega))                          # corrected obliquity
    decl = math.degrees(math.asin(math.sin(eps) * math.sin(lam)))
    y = math.tan(eps / 2.0) ** 2
    l0r = math.radians(l0)
    eqt = 4.0 * math.degrees(y * math.sin(2 * l0r) - 2 * e * math.sin(m) + 4 * e * y * math.sin(m) * math.cos(2 * l0r)
                             - 0.5 * y * y * math.sin(4 * l0r) - 1.25 * e * e * math.sin(2 * m))
    return decl, eqt


def solar_position(when_utc: datetime.datetime, latitude: float, longitude: float) -> tuple[float, float]:
    """(azimuth, elevation) in degrees of the sun at a UTC instant for a place: azimuth clockwise from north (0..360),
    elevation above the horizon (negative = night). latitude north-positive, longitude east-positive. A naive datetime is
    taken as UTC."""
    if when_utc.tzinfo is not None:
        when_utc = when_utc.astimezone(datetime.timezone.utc).replace(tzinfo=None)
    decl, eqt = _sun_terms(when_utc)
    minutes = when_utc.hour * 60.0 + when_utc.minute + when_utc.second / 60.0 + when_utc.microsecond / 6e7
    tst = (minutes + eqt + 4.0 * longitude) % 1440.0                              # true solar time
    ha = math.radians(tst / 4.0 - 180.0)                                          # hour angle: 0 at solar noon
    lat, dec = math.radians(latitude), math.radians(decl)
    cos_zen = max(-1.0, min(1.0, math.sin(lat) * math.sin(dec) + math.cos(lat) * math.cos(dec) * math.cos(ha)))
    zen = math.acos(cos_zen)
    elevation = 90.0 - math.degrees(zen)
    denom = math.cos(lat) * math.sin(zen)
    if abs(denom) < 1e-9:                         # a pole or the zenith: every direction is south of you (or north)
        return (180.0 if latitude >= 0 else 0.0), elevation
    cos_az = max(-1.0, min(1.0, (math.sin(lat) * cos_zen - math.sin(dec)) / denom))
    az = math.degrees(math.acos(cos_az))
    azimuth = (az + 180.0) % 360.0 if ha > 0 else (540.0 - az) % 360.0
    return azimuth, elevation


# ---- the zone table: (name, lat_min, lat_max, lon_min, lon_max, standard offset in hours, DST rule). The FIRST box that
# contains the site wins, so a small exception (Iceland, Arizona, Qatar) sits above the big region around it.
# Rules: "eu" last Sunday of March 01:00 UTC -> last Sunday of October 01:00 UTC; "us" second Sunday of March 02:00 local
# standard -> first Sunday of November 02:00 local daylight; "au" (southern, Australia) first Sunday of October 02:00 local
# standard -> first Sunday of April 03:00 local daylight; "nz" last Sunday of September 02:00 -> first Sunday of April 03:00;
# None = no daylight saving.
ZONES = (
    ("Iceland", 63.0, 66.8, -24.7, -13.3, 0.0, None),
    ("Canary Islands", 27.4, 29.6, -18.3, -13.2, 0.0, "eu"),
    ("Portugal", 36.8, 42.1, -9.6, -6.2, 0.0, "eu"),
    ("UK and Ireland", 49.9, 61.0, -10.7, 1.8, 0.0, "eu"),
    ("Turkey", 36.0, 42.2, 26.7, 44.9, 3.0, None),     # before Greece: the Aegean coast is Turkish east of 26.7
    # eastern Europe (EET): Greece and Cyprus, the Balkans and Romania, Ukraine, Finland and the Baltics
    ("Greece and Cyprus (west)", 34.5, 39.6, 20.0, 36.0, 2.0, "eu"),
    ("Greece and Cyprus", 39.6, 41.8, 22.2, 36.0, 2.0, "eu"),
    ("Bulgaria, Romania, Moldova", 41.8, 48.3, 22.9, 40.0, 2.0, "eu"),
    ("Ukraine", 48.3, 52.4, 24.2, 40.0, 2.0, "eu"),
    ("Finland and the Baltics", 54.3, 63.5, 20.6, 31.6, 2.0, "eu"),
    ("Northern Finland", 63.5, 69.0, 24.3, 31.6, 2.0, "eu"),
    # western and central Europe (CET): everything else between Spain and Poland, Norway to Italy
    ("Western and Central Europe", 34.5, 71.5, -9.7, 31.0, 1.0, "eu"),
    ("Qatar and Bahrain", 24.4, 26.4, 50.3, 51.7, 3.0, None),
    ("Arabia (Saudi Arabia, Kuwait)", 16.3, 30.2, 34.5, 50.2, 3.0, None),
    ("UAE and Oman", 16.6, 26.5, 51.6, 59.9, 4.0, None),
    # North America: the four US zones by longitude band (US rule), Arizona without summer time. Mexico (no US rule since
    # 2022) is kept out by a latitude floor that is lower east of -99.
    ("Arizona", 31.3, 37.0, -114.8, -109.0, -7.0, None),
    ("US Eastern", 24.5, 52.0, -85.0, -66.5, -5.0, "us"),
    ("US Central", 25.9, 52.0, -102.0, -85.0, -6.0, "us"),
    ("US Mountain", 31.0, 52.0, -114.8, -102.0, -7.0, "us"),
    ("US Pacific", 31.0, 52.0, -125.0, -114.8, -8.0, "us"),
    ("Korea and Japan", 24.0, 42.5, 124.5, 146.0, 9.0, None),
    ("Hokkaido", 41.3, 45.6, 139.3, 145.9, 9.0, None),
    ("China, Hong Kong, Taiwan, Mongolia", 18.0, 53.6, 79.5, 124.5, 8.0, None),
    ("Western Australia", -35.2, -14.0, 112.5, 129.0, 8.0, None),
    ("Northern Territory", -26.0, -10.5, 129.0, 138.0, 9.5, None),
    ("South Australia", -38.1, -26.0, 129.0, 141.0, 9.5, "au"),
    ("Queensland", -28.15, -10.0, 138.0, 154.0, 10.0, None),
    ("New South Wales, Victoria, Tasmania", -44.0, -28.15, 141.0, 154.0, 10.0, "au"),
    ("New Zealand", -47.5, -34.0, 166.0, 179.0, 12.0, "nz"),
)


def _sunday(year: int, month: int, nth: int) -> datetime.date:
    """The nth Sunday of a month (1 = first, -1 = last)."""
    if nth > 0:
        d = datetime.date(year, month, 1)
        d += datetime.timedelta(days=(6 - d.weekday()) % 7 + 7 * (nth - 1))
        return d
    nxt = datetime.date(year + (month == 12), month % 12 + 1, 1)
    d = nxt - datetime.timedelta(days=1)
    return d - datetime.timedelta(days=(d.weekday() + 1) % 7)


def _at(d: datetime.date, hour: float, std: float, local_std: bool) -> datetime.datetime:
    """A transition instant as naive UTC: `hour` is UTC when local_std is False, else local standard time."""
    return datetime.datetime(d.year, d.month, d.day) + datetime.timedelta(hours=hour - (std if local_std else 0.0))


def dst_active(utc: datetime.datetime, std: float, rule: str | None) -> bool:
    """Is daylight saving in force at a UTC instant for a zone with this standard offset and rule."""
    if rule is None:
        return False
    y = utc.year
    if rule == "eu":
        return _at(_sunday(y, 3, -1), 1, std, False) <= utc < _at(_sunday(y, 10, -1), 1, std, False)
    if rule == "us":
        # ends at 02:00 local DAYLIGHT = 01:00 local standard
        return _at(_sunday(y, 3, 2), 2, std, True) <= utc < _at(_sunday(y, 11, 1), 1, std, True)
    # southern hemisphere: DST spans the new year; starts in spring (October / late September), ends at 03:00 local daylight
    # = 02:00 local standard on the first Sunday of April
    start = _at(_sunday(y, 9, -1) if rule == "nz" else _sunday(y, 10, 1), 2, std, True)
    end = _at(_sunday(y, 4, 1), 2, std, True)
    return utc < end or utc >= start


def zone_for(latitude: float, longitude: float) -> tuple[str, float, str | None] | None:
    """(name, standard offset, rule) of the first ZONES box holding the place, or None outside the table."""
    for name, la0, la1, lo0, lo1, std, rule in ZONES:
        if la0 <= latitude <= la1 and lo0 <= longitude <= lo1:
            return name, std, rule
    return None


def site_utc_offset(local: datetime.datetime, latitude: float, longitude: float) -> tuple[float, str]:
    """(hours east of UTC, zone name) of a site at a wall-clock time: the table's zone with its daylight-saving rule decided on
    the date, else the nominal round(longitude / 15) with no daylight saving (name "nominal")."""
    z = zone_for(latitude, longitude)
    if not z:
        return nominal_utc_offset(longitude), "nominal"
    name, std, rule = z
    local = local.replace(tzinfo=None)
    # the local time is ambiguous around a transition: try daylight first, keep it when it is consistent with the rule
    if rule and dst_active(local - datetime.timedelta(hours=std + 1.0), std, rule):
        return std + 1.0, name
    return std, name


def nominal_utc_offset(longitude: float) -> float:
    """Hours east of UTC of the zone a longitude nominally sits in: round(longitude / 15): the fallback outside ZONES."""
    return float(round(longitude / 15.0))


def local_to_utc(local: datetime.datetime, longitude: float, utc_offset_hours: float | None = None) -> datetime.datetime:
    """The site's wall-clock time (a .tm date) -> naive UTC. utc_offset_hours None = the nominal zone of the longitude."""
    off = nominal_utc_offset(longitude) if utc_offset_hours is None else float(utc_offset_hours)
    return local.replace(tzinfo=None) - datetime.timedelta(hours=off)


def sun_rotation(azimuth: float, elevation: float, north_yaw: float = 0.0) -> tuple[float, float]:
    """(pitch, yaw) of an Unreal DirectionalLight whose light comes FROM the sun at (azimuth, elevation).

    The light travels away from the sun, so its forward vector is the negated sun direction. With +X = north, +Y = east,
    +Z = up the sun is (cos e cos a, cos e sin a, sin e); a rotator's forward is (cos p cos y, cos p sin y, sin p), so
    pitch = -elevation and yaw = azimuth + 180 (+ north_yaw, the compass heading of +X). Yaw is returned in (-180, 180]."""
    yaw = (azimuth - north_yaw + 180.0) % 360.0
    if yaw > 180.0:
        yaw -= 360.0
    return -elevation, yaw


def _num(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _scene_value(v):
    """One number for a property the images may disagree on: the shared value, or the value most images have (the first
    image's, in file order, on a tie). Only for colour and intensity, where the scene has no value of its own; the date and
    place of the scene come from scene_environment."""
    if isinstance(v, dict) and "by_media" in v:
        vals = [x for x in (v["by_media"] or {}).values() if _num(x) is not None]
        return max(vals, key=vals.count) if vals else None
    return v


def hdri_rotation(sun_yaw: float, hdri_azimuth: float) -> float:
    """Degrees to turn an HDRI about the vertical so its sun (at UE yaw `hdri_azimuth` towards the sun: Tools/hdri_sun.py's
    "azimuth") sits where WS_Sun's light comes from (the light's yaw is the direction it TRAVELS: towards the sun is +180).
    Wrapped to (-180, 180]. The elevation cannot change by turning: the caller reports the gap."""
    d = (sun_yaw + 180.0 - hdri_azimuth) % 360.0
    return d - 360.0 if d > 180.0 else d


def _site(inventory: dict | None) -> tuple[datetime.datetime, float, float] | None:
    """(local date, latitude, longitude) of intake twinmotion.inventory.scene_environment, or None when the scene's own
    date or coordinates are missing (an image-by-image {"by_media": ...} value is not a site: the scene's values only)."""
    env = (inventory or {}).get("scene_environment") or {}
    date, coords = env.get("mDate"), env.get("mCoordinates")
    if not isinstance(date, str) or not isinstance(coords, dict):
        return None
    lat, lon = _num(coords.get("latitude")), _num(coords.get("longitude"))
    if lat is None or lon is None or not (-90.0 <= lat <= 90.0) or not (-180.0 <= lon <= 180.0):
        return None
    try:
        when = datetime.datetime.fromisoformat(date)
    except ValueError:
        return None
    return when, lat, lon


def _explicit_rotation(lighting: dict) -> tuple[float, float] | None:
    r = lighting.get("sun_rotation")
    if isinstance(r, dict):
        r = (r.get("pitch"), r.get("yaw"))
    if isinstance(r, (list, tuple)) and len(r) == 2 and all(_num(v) is not None for v in r):
        return float(r[0]), float(r[1])
    return None


def resolve(lighting: dict | None, inventory: dict | None) -> dict:
    """Which sun the lighting step uses, and its numbers. lighting = intake "lighting" (what the user set), inventory =
    intake twinmotion.inventory. Pure. Always returns "sun_source". An intake "sun" key ("twinmotion" | "hdri" | "default",
    the panel's Sun combo) is the explicit choice and comes right after a hand-set sun_rotation, before the rules below
    (absent: the rules below, as before); "twinmotion" needs the scene's date and site, "hdri" an HDRI, else it is ignored:

      "user"        intake lighting "sun_rotation" ([pitch, yaw] or {"pitch", "yaw"}) wins over everything; with
                    "sun_pitch" / "sun_yaw" alone (the old hand-edited keys) it only records the source: those already
                    drove the first sun WebShip adds.
      "hdri"        "sun": "hdri" with a custom "hdri" (no preset, not the Twinmotion sky): WS_Sun stays aimed at that image's
                    sun, which hdri.apply does (it needs the <hdr>.json sidecar: hdri.ensure_sidecar writes it).
      "twinmotion_hdri"  the sky is the Twinmotion scene's own HDRI (webship/tm_hdri.py: "hdri_source": "twinmotion")
                    with Twinmotion's sun matching on ("hdri_sun_matching", default on): the sun stays aimed at that
                    image's sun, as Twinmotion shows it (hdri.apply turns it with the sky), not at the date's.
      "preset"      a lighting preset was chosen ("preset" key): the sun stays aimed at the preset's HDRI sun.
      "twinmotion"  the .tm's date + coordinates: also returns sun_pitch, sun_yaw, sun_azimuth, sun_elevation,
                    sun_utc_offset_hours, and sun_off (below the horizon); sun_temperature when the .tm sets one
                    (mSunUseTemperature on, a value in Kelvin range) and the user did not set "sun_temperature".
      "default"     nothing to go on: DEFAULTS' sun_pitch / sun_yaw.

    "aim_sun" says whether lighting._aim_sun should rotate WS_Sun (user, twinmotion); for the other sources sun_intensity stays the
    preset's or the default. For "twinmotion" the sun's intensity: Serre's .tm reads mSunIntensity 100000.0, Twinmotion's stock sun in lux, so it is taken as
    lux and mapped by its RATIO to that default onto WebShip's own sun (3.14 lux at ratio 1), clamped to 0-3x, unless the user
    set "sun_intensity". The colour and intensity of a value the images disagree on is the most common one (_scene_value)."""
    lighting = lighting or {}
    rot = _explicit_rotation(lighting)
    if rot:
        return {"sun_source": "user", "aim_sun": True, "sun_pitch": rot[0], "sun_yaw": rot[1]}
    # the explicit choice (the panel's Sun combo): outranks everything below, the hand-set pitch / yaw too. A choice
    # that cannot be honoured (no HDRI to align to) falls through to the rules below, as if it were absent.
    want = lighting.get("sun")
    if want == "default":
        return {"sun_source": "default", "aim_sun": False}
    if want == "hdri":
        if lighting.get("hdri_source") == "twinmotion" and lighting.get("hdri"):
            return {"sun_source": "twinmotion_hdri", "aim_sun": False}
        if lighting.get("preset"):
            return {"sun_source": "preset", "aim_sun": False}
        if lighting.get("hdri"):
            return {"sun_source": "hdri", "aim_sun": False}
    forced = want == "twinmotion" and _site(inventory) is not None      # the site's sun, whatever the sky
    if not forced:
        if lighting.get("sun_pitch") is not None or lighting.get("sun_yaw") is not None:
            return {"sun_source": "user", "aim_sun": False}
        if lighting.get("hdri_source") == "twinmotion" and lighting.get("hdri_sun_matching", True) is not False:
            return {"sun_source": "twinmotion_hdri", "aim_sun": False}
        if lighting.get("preset"):
            return {"sun_source": "preset", "aim_sun": False}
    site = _site(inventory)
    if not site:
        return {"sun_source": "default", "aim_sun": False}
    local, lat, lon = site
    off = _num(lighting.get("utc_offset_hours"))
    if off is None:
        off, zone = site_utc_offset(local, lat, lon)
    else:
        zone = "intake utc_offset_hours"
    az, el = solar_position(local_to_utc(local, lon, off), lat, lon)
    pitch, yaw = sun_rotation(az, el, _num(lighting.get("north_yaw")) or 0.0)
    out = {"sun_source": "twinmotion", "aim_sun": True, "sun_pitch": round(pitch, 3), "sun_yaw": round(yaw, 3),
           "sun_azimuth": round(az, 3), "sun_elevation": round(el, 3), "sun_utc_offset_hours": off, "sun_zone": zone,
           "sun_off": el <= SUN_OFF_BELOW_DEG}
    tsun = (inventory or {}).get("sun") or {}
    k = _num(_scene_value(tsun.get("mSunTemperature")))
    if ("sun_temperature" not in lighting and _scene_value(tsun.get("mSunUseTemperature")) is True and k is not None
            and TEMPERATURE_RANGE_K[0] <= k <= TEMPERATURE_RANGE_K[1]):
        out["sun_temperature"] = k
    lux = _num(_scene_value(tsun.get("mSunIntensity")))
    if "sun_intensity" not in lighting and lux is not None and lux >= 0:
        ratio = max(SUN_RATIO_RANGE[0], min(SUN_RATIO_RANGE[1], lux / TM_DEFAULT_SUN_LUX))
        out["sun_intensity"] = round(WEBSHIP_SUN_LUX * ratio, 3)
        out["sun_intensity_ratio"] = round(ratio, 4)
    return out
