"""webship/sun.py: the NOAA solar position against published values, the zone / north conventions, and the sun settings
resolved from intake facts (no Unreal). Run with the engine Python:

    python Tests/test_sun.py

Published references (places and dates only, nothing from a project):
  - Greenwich (51.4769 N, 0.0 E), 2020-06-21: solar noon is 12:01:50 UTC (equation of time -1.8 min), and at noon the sun is due
    south at 90 - 51.4769 + 23.437 = 61.96 degrees.
  - Sydney (33.8688 S, 151.2093 E), 2020-12-21 (southern summer solstice): solar noon is 01:53 UTC (151.2093 deg = 10h 4.8m
    ahead of UTC, equation of time +1.9 min), the sun is due NORTH at 90 - |-33.8688 + 23.437| = 79.57 degrees.
  - Meeus, Astronomical Algorithms, example 25.a (1992-10-13 00:00 TD): declination -7.78507 degrees.
  - The March equinox 2020 (03:50 UTC): declination ~0.
Tolerance 0.5 degree, as the plan asks (the series itself is good to 0.01).
"""

import datetime
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Plugins" / "WebShip" / "Content" / "Python"))

from webship import sun  # noqa: E402

TOL = 0.5
GREENWICH = (51.4769, 0.0)
SYDNEY = (-33.8688, 151.2093)


def dt(*a):
    return datetime.datetime(*a)


def close(a, b, tol=TOL):
    return abs(a - b) <= tol


def test_greenwich_solstice_noon():
    az, el = sun.solar_position(dt(2020, 6, 21, 12, 1, 50), *GREENWICH)
    assert close(el, 61.96), el
    assert close(az, 180.0), az


def test_sydney_solstice_noon_is_due_north():
    az, el = sun.solar_position(dt(2020, 12, 21, 1, 53, 0), *SYDNEY)
    assert close(el, 79.57), el
    assert close(az, 0.0) or close(az, 360.0), az


def test_meeus_declination():
    decl, eqt = sun._sun_terms(dt(1992, 10, 13, 0, 0, 0))
    assert abs(decl - (-7.78507)) < 0.05, decl
    assert 13.0 < eqt < 14.5, eqt            # Meeus' equation of time that day is about +13.7 minutes
    decl_eq, _ = sun._sun_terms(dt(2020, 3, 20, 3, 50, 0))
    assert abs(decl_eq) < 0.1, decl_eq


def test_morning_is_east_afternoon_is_west_night_is_negative():
    az_m, el_m = sun.solar_position(dt(2020, 6, 21, 6, 0, 0), *GREENWICH)
    az_a, el_a = sun.solar_position(dt(2020, 6, 21, 18, 0, 0), *GREENWICH)
    assert 45 < az_m < 90 and 270 < az_a < 315, (az_m, az_a)        # NE-E in the morning, W-NW in the evening (summer)
    assert el_m > 0 and el_a > 0
    assert sun.solar_position(dt(2020, 6, 21, 0, 0, 0), *GREENWICH)[1] < 0     # midnight
    # an aware datetime is converted, not misread
    aware = datetime.datetime(2020, 6, 21, 13, 1, 50, tzinfo=datetime.timezone(datetime.timedelta(hours=1)))
    assert close(sun.solar_position(aware, *GREENWICH)[1], 61.96)


def test_poles_do_not_divide_by_zero():
    for lat in (90.0, -90.0):
        az, el = sun.solar_position(dt(2020, 6, 21, 12, 0, 0), lat, 0.0)
        assert 0 <= az <= 360 and -90 <= el <= 90


def test_local_time_to_utc():
    # the zone is the nominal one of the longitude unless told: Sydney 151.2 E -> +10 (the legal zone, standard time)
    assert sun.nominal_utc_offset(151.2093) == 10.0 and sun.nominal_utc_offset(-0.0005) == 0.0
    assert sun.nominal_utc_offset(-74.0) == -5.0
    assert sun.local_to_utc(dt(2020, 12, 21, 12, 0), 151.2093) == dt(2020, 12, 21, 2, 0)
    assert sun.local_to_utc(dt(2020, 12, 21, 12, 0), 151.2093, 11) == dt(2020, 12, 21, 1, 0)      # a project's own offset
    # so a Sydney local noon (+10, no daylight saving) lands 7 minutes off solar noon: the sun is still ~79 degrees north
    az, el = sun.solar_position(sun.local_to_utc(dt(2020, 12, 21, 12, 0), 151.2093), *SYDNEY)
    assert el > 78 and (az < 30 or az > 330), (az, el)


def forward(pitch, yaw):
    """An Unreal rotator's forward vector (X forward, Y right, Z up)."""
    p, y = math.radians(pitch), math.radians(yaw)
    return (math.cos(p) * math.cos(y), math.cos(p) * math.sin(y), math.sin(p))


def test_sun_rotation_points_the_light_away_from_the_sun():
    for az, el, north in ((0, 30, 0), (90, 45, 0), (180, 61.96, 0), (270, 10, 0), (200, 20, 35)):
        pitch, yaw = sun.sun_rotation(az, el, north)
        f = forward(pitch, yaw)
        h = math.radians(az - north)                      # the sun's heading in the world frame (+X = north - north_yaw)
        to_sun = (math.cos(math.radians(el)) * math.cos(h), math.cos(math.radians(el)) * math.sin(h), math.sin(math.radians(el)))
        assert all(abs(a + b) < 1e-9 for a, b in zip(f, to_sun)), (az, el, f, to_sun)
        assert -180 < yaw <= 180 and pitch == -el
    # the defaults in lighting.DEFAULTS (pitch -40, yaw 135) are a sun in the north-west at 40 degrees
    pitch, yaw = sun.sun_rotation(315.0, 40.0)
    assert abs(pitch + 40) < 1e-9 and abs(yaw - 135) < 1e-9


def inv(date="2016-07-20T10:30:00", lat=51.4769, lon=0.0, **sunkeys):
    return {"scene_environment": {"mDate": date, "mCoordinates": {"longitude": lon, "latitude": lat, "altitude": 0.0}},
            "sun": sunkeys}


def test_resolve_uses_the_twinmotion_site_when_nothing_is_chosen():
    # Greenwich 2020-06-21 13:02 local = 12:02 UTC (UK summer time, +1): the noon sun
    r = sun.resolve({"bake": "final"}, inv("2020-06-21T13:02:00"))
    assert r["sun_source"] == "twinmotion" and r["aim_sun"] is True and r["sun_off"] is False
    assert close(r["sun_elevation"], 61.96) and close(r["sun_azimuth"], 180.0)
    assert abs(r["sun_pitch"] + r["sun_elevation"]) < 1e-3 and close(r["sun_yaw"], 0.0, 0.6)     # light travels due north
    assert r["sun_utc_offset_hours"] == 1.0 and r["sun_zone"] == "UK and Ireland"
    assert "sun_temperature" not in r                     # the .tm said nothing about colour
    # the user's utc offset and north are honoured
    r2 = sun.resolve({"utc_offset_hours": 0, "north_yaw": 90.0}, inv("2020-06-21T12:02:00"))
    assert close(r2["sun_azimuth"], 180.0) and close(r2["sun_yaw"], 0.0 - 90.0, 0.6), r2
    assert r2["sun_utc_offset_hours"] == 0 and r2["sun_zone"] == "intake utc_offset_hours"


def test_resolve_user_choices_win():
    i = inv("2020-06-21T13:02:00")
    r = sun.resolve({"sun_rotation": [-25.0, 90.0], "preset": "clear"}, i)
    assert r == {"sun_source": "user", "aim_sun": True, "sun_pitch": -25.0, "sun_yaw": 90.0}
    assert sun.resolve({"sun_rotation": {"pitch": -10, "yaw": 5}}, i)["sun_yaw"] == 5.0
    r = sun.resolve({"preset": "golden_hour"}, i)
    assert r == {"sun_source": "preset", "aim_sun": False}                    # the preset keeps its HDRI sun
    r = sun.resolve({"sun_pitch": -50.0}, i)                                   # the old hand-edited keys: recorded, not re-aimed
    assert r == {"sun_source": "user", "aim_sun": False}
    assert sun.resolve({"sun_rotation": "north"}, i)["sun_source"] == "twinmotion"      # malformed: ignored, not an error


def test_resolve_needs_a_whole_site():
    assert sun.resolve({}, None)["sun_source"] == "default"
    assert sun.resolve({}, {})["sun_source"] == "default"
    assert sun.resolve({}, {"scene_environment": {"mDate": "2016-07-20T10:30:00"}})["sun_source"] == "default"
    bad = inv(lat=123.0)
    assert sun.resolve({}, bad)["sun_source"] == "default"                     # not a latitude
    assert sun.resolve({}, inv(date="not a date"))["sun_source"] == "default"
    # images that disagree on the date are not the scene's site
    only_images = {"sun": {"mDate": {"by_media": {"Image1": "2016-07-20T10:30:00"}}}}
    assert sun.resolve({}, only_images)["sun_source"] == "default"


def test_resolve_night_switches_the_sun_off():
    r = sun.resolve({}, inv("2020-06-21T01:30:00"))
    assert r["sun_source"] == "twinmotion" and r["sun_off"] is True and r["sun_elevation"] < 0


def test_resolve_sun_colour_only_when_the_tm_sets_one_in_kelvin():
    base = "2020-06-21T13:02:00"
    assert sun.resolve({}, inv(base, mSunUseTemperature=True, mSunTemperature=5200.0))["sun_temperature"] == 5200.0
    # the images disagree (Serre-like: five at 5600, two at 4125): the most common value is the scene's
    many = {"by_media": {"Image1": 5600.0, "Image2": 5600.0, "Image3": 4125.7}}
    assert sun.resolve({}, inv(base, mSunUseTemperature=True, mSunTemperature=many))["sun_temperature"] == 5600.0
    assert "sun_temperature" not in sun.resolve({}, inv(base, mSunUseTemperature=False, mSunTemperature=5200.0))
    assert "sun_temperature" not in sun.resolve({}, inv(base, mSunUseTemperature=True, mSunTemperature=3.0))      # not Kelvin
    assert "sun_temperature" not in sun.resolve({}, inv(base, mSunUseTemperature=True, mSunTemperature={"by_media": {}}))
    assert "sun_temperature" not in sun.resolve({"sun_temperature": 3200.0}, inv(base, mSunUseTemperature=True, mSunTemperature=5200.0))


def test_sun_intensity_is_the_ratio_to_twinmotions_default_lux():
    base = "2020-06-21T13:02:00"
    assert sun.TM_DEFAULT_SUN_LUX == 100000.0
    r = sun.resolve({}, inv(base, mSunIntensity=100000.0))                   # Serre's measured value: the stock sun
    assert r["sun_intensity"] == sun.WEBSHIP_SUN_LUX and r["sun_intensity_ratio"] == 1.0
    assert sun.resolve({}, inv(base, mSunIntensity=50000.0))["sun_intensity"] == round(sun.WEBSHIP_SUN_LUX / 2, 3)
    assert sun.resolve({}, inv(base, mSunIntensity=1e9))["sun_intensity"] == round(sun.WEBSHIP_SUN_LUX * 3, 3)   # clamped
    assert sun.resolve({}, inv(base, mSunIntensity=0.0))["sun_intensity"] == 0.0
    assert "sun_intensity" not in sun.resolve({"sun_intensity": 6.0}, inv(base, mSunIntensity=100000.0))      # the user's
    assert "sun_intensity" not in sun.resolve({}, inv(base))                                                    # none recorded
    # the constant WebShip's own sun is scaled from is lighting.DEFAULTS' (lighting.py imports unreal: read with ast)
    import ast
    tree = ast.parse((ROOT / "Plugins" / "WebShip" / "Content" / "Python" / "webship" / "lighting.py").read_text(encoding="utf-8"))
    d = next(ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "DEFAULTS")
    assert d["sun_intensity"] == sun.WEBSHIP_SUN_LUX


def test_site_utc_offset_follows_the_zone_and_the_date():
    off = lambda y, mo, d, h, lat, lon: sun.site_utc_offset(dt(y, mo, d, h), lat, lon)
    assert off(2020, 7, 15, 12, 45.76, 4.84) == (2.0, "Western and Central Europe")      # a French site in summer
    assert off(2020, 1, 15, 12, 45.76, 4.84)[0] == 1.0                                    # and in winter
    assert off(2020, 1, 15, 12, 51.5, -0.12) == (0.0, "UK and Ireland")                   # London in winter
    assert off(2020, 7, 15, 12, 51.5, -0.12)[0] == 1.0
    assert off(2020, 7, 15, 12, 40.71, -74.0) == (-4.0, "US Eastern")                     # New York in July
    assert off(2020, 1, 15, 12, 40.71, -74.0)[0] == -5.0
    assert off(2020, 1, 15, 12, -33.87, 151.21) == (11.0, "New South Wales, Victoria, Tasmania")   # Sydney in January
    assert off(2020, 7, 15, 12, -33.87, 151.21)[0] == 10.0
    assert off(2020, 1, 15, 12, -34.93, 138.6)[0] == 10.5 and off(2020, 7, 15, 12, -34.93, 138.6)[0] == 9.5   # Adelaide
    assert off(2020, 7, 15, 12, 37.98, 23.73)[0] == 3.0 and off(2020, 1, 15, 12, 37.98, 23.73)[0] == 2.0       # Athens
    assert off(2020, 7, 15, 12, 41.0, 28.98) == (3.0, "Turkey")                           # Istanbul: no DST
    assert off(2020, 7, 15, 12, 41.15, -8.61)[0] == 1.0                                   # Porto
    assert off(2020, 7, 15, 12, 41.38, 2.17)[0] == 2.0                                    # Barcelona (CET)
    assert off(2020, 7, 15, 12, 41.9, 12.5)[0] == 2.0 and off(2020, 7, 15, 12, 52.5, 13.4)[0] == 2.0   # Rome, Berlin
    assert off(2020, 7, 15, 12, 60.17, 24.94)[0] == 3.0                                   # Helsinki (EET)
    assert off(2020, 7, 15, 12, 41.88, -87.63)[0] == -5.0 and off(2020, 1, 15, 12, 41.88, -87.63)[0] == -6.0   # Chicago
    assert off(2020, 7, 15, 12, 39.74, -104.99)[0] == -6.0                                # Denver
    assert off(2020, 7, 15, 12, 33.45, -112.07)[0] == -7.0 and off(2020, 1, 15, 12, 33.45, -112.07)[0] == -7.0   # Phoenix
    assert off(2020, 7, 15, 12, 34.05, -118.24)[0] == -7.0                                # Los Angeles
    assert off(2020, 7, 15, 12, 31.23, 121.47)[0] == 8.0                                  # Shanghai: no DST
    assert off(2020, 7, 15, 12, 35.68, 139.69)[0] == 9.0                                  # Tokyo
    assert off(2020, 7, 15, 12, 37.57, 126.98)[0] == 9.0                                  # Seoul
    assert off(2020, 7, 15, 12, 25.2, 55.27)[0] == 4.0                                    # Dubai
    assert off(2020, 7, 15, 12, 25.29, 51.53)[0] == 3.0                                   # Doha
    assert off(2020, 7, 15, 12, -31.95, 115.86)[0] == 8.0                                 # Perth
    assert off(2020, 1, 15, 12, -27.47, 153.03)[0] == 10.0                                # Brisbane: no DST
    assert off(2020, 1, 15, 12, -36.85, 174.76)[0] == 13.0                                # Auckland in January
    assert off(2020, 7, 15, 12, 64.15, -21.94)[0] == 0.0                                  # Reykjavik
    # outside the table: the nominal zone of the longitude, no DST
    assert sun.site_utc_offset(dt(2020, 7, 15, 12), -22.9, -43.2) == (-3.0, "nominal")    # Rio
    assert sun.site_utc_offset(dt(2020, 7, 15, 12), 19.43, -99.13) == (-7.0, "nominal")   # Mexico City: not the US rule


def test_dst_transitions_follow_the_rules():
    # EU 2020: 29 March 01:00 UTC -> 25 October 01:00 UTC
    cet = lambda *a: sun.dst_active(dt(*a), 1.0, "eu")
    assert not cet(2020, 3, 29, 0, 59) and cet(2020, 3, 29, 1, 0) and cet(2020, 10, 25, 0, 59) and not cet(2020, 10, 25, 1, 0)
    # US 2020: 8 March 02:00 local standard -> 1 November 02:00 local daylight (06:00 UTC for Eastern)
    et = lambda *a: sun.dst_active(dt(*a), -5.0, "us")
    assert not et(2020, 3, 8, 6, 59) and et(2020, 3, 8, 7, 0) and et(2020, 11, 1, 5, 59) and not et(2020, 11, 1, 6, 0)
    # Australia (east) 2020: ends 5 April 03:00 daylight (16:00 UTC the day before), starts 4 October 02:00 standard (16:00 UTC)
    au = lambda *a: sun.dst_active(dt(*a), 10.0, "au")
    assert au(2020, 4, 4, 15, 59) and not au(2020, 4, 4, 16, 0) and not au(2020, 10, 3, 15, 59) and au(2020, 10, 3, 16, 0)
    assert au(2020, 1, 1, 0, 0) and au(2020, 12, 31, 23, 0) and not au(2020, 7, 1, 0, 0)
    assert sun._sunday(2020, 3, -1) == datetime.date(2020, 3, 29) and sun._sunday(2020, 11, 1) == datetime.date(2020, 11, 1)
    assert sun._sunday(2021, 3, 2) == datetime.date(2021, 3, 14) and sun._sunday(2020, 10, -1) == datetime.date(2020, 10, 25)


def test_a_french_summer_sun_is_not_the_utc0_sun():
    # the reason for the table: Lyon at 14:00 on 15 July wall-clock is 12:00 UTC (+2), a sun just past south; read as +0
    # (round(lon / 15)) it was 14:00 UTC and the sun 50 degrees further round to the west
    site = {"scene_environment": {"mDate": "2020-07-15T14:00:00",
                                  "mCoordinates": {"longitude": 4.84, "latitude": 45.76, "altitude": 0.0}}, "sun": {}}
    r = sun.resolve({}, site)
    az0, _ = sun.solar_position(dt(2020, 7, 15, 14, 0), 45.76, 4.84)
    assert r["sun_utc_offset_hours"] == 2.0 and 180 <= r["sun_azimuth"] < 195 and az0 > 230, (r["sun_azimuth"], az0)
    assert az0 - r["sun_azimuth"] > 25


def test_hdri_rotation_puts_the_hdri_sun_under_the_light():
    # the HDRI's sun is towards UE yaw 90 (sidecar "azimuth"); the light comes from yaw 0 -> travels towards yaw 180
    assert sun.hdri_rotation(180.0, 90.0) == -90.0              # towards-sun yaw is 360 = 0: turn from 90 to 0 = -90
    assert abs(sun.hdri_rotation(-39.3, 50.7) - 90.0) < 1e-9     # light yaw -39.3: sun towards 140.7, the HDRI's at 50.7
    for light_yaw, az in ((135.0, 315.0), (0.0, 180.0), (-170.0, 10.0), (10.0, 190.0)):
        assert abs(sun.hdri_rotation(light_yaw, az)) < 1e-9, (light_yaw, az)      # already aligned: no turn
    r = sun.hdri_rotation(30.0, 100.0)
    assert -180 < r <= 180 and abs(((100.0 + r) - (30.0 + 180.0)) % 360) < 1e-9


def test_the_sun_key_is_the_explicit_choice_right_after_a_hand_set_rotation():
    site = {"scene_environment": {"mDate": "2020-07-15T14:00:00",
                                  "mCoordinates": {"longitude": 4.84, "latitude": 45.76, "altitude": 0.0}}, "sun": {}}
    r = lambda lighting, inv=site: sun.resolve(lighting, inv)["sun_source"]
    # absent: today's precedence (a preset outranks the site, the Twinmotion sky's matching outranks it too)
    assert r({"preset": "day"}) == "preset" and r({}) == "twinmotion"
    assert r({"hdri_source": "twinmotion", "hdri": "x.hdr"}) == "twinmotion_hdri"
    # the date's sun, whatever the sky: the preset, the Twinmotion sky with matching on, a hand-edited pitch / yaw
    assert r({"preset": "day", "sun": "twinmotion"}) == "twinmotion"
    out = sun.resolve({"preset": "day", "sun": "twinmotion"}, site)
    assert out["aim_sun"] is True and "sun_pitch" in out          # so the sky turns to it (lighting.sky_aim)
    assert r({"hdri_source": "twinmotion", "hdri": "x.hdr", "sun": "twinmotion"}) == "twinmotion"
    assert r({"sun_yaw": 10.0, "sun": "twinmotion"}) == "twinmotion"
    # default, even with a site
    assert r({"sun": "default"}) == "default" and r({"preset": "day", "sun": "default"}) == "default"
    assert sun.resolve({"sun": "default"}, site)["aim_sun"] is False
    # the HDRI's sun: preset / twinmotion_hdri as before, "hdri" for a custom file, even with a site
    assert r({"preset": "day", "sun": "hdri"}) == "preset"
    assert r({"hdri_source": "twinmotion", "hdri": "x.hdr", "hdri_sun_matching": False, "sun": "hdri"}) == "twinmotion_hdri"
    assert r({"hdri": "C:/sky.hdr", "sun": "hdri"}) == "hdri" and r({"hdri": "C:/sky.hdr"}) == "twinmotion"
    # a hand-set sun_rotation still outranks every choice
    for choice in ("twinmotion", "hdri", "default"):
        assert r({"sun_rotation": [-30, 90], "sun": choice, "hdri": "x.hdr"}) == "user"
    # a choice that cannot be honoured is ignored: no site, no HDRI
    assert r({"sun": "twinmotion"}, None) == "default" and r({"sun": "twinmotion", "preset": "day"}, None) == "preset"
    assert r({"sun": "hdri"}, site) == "twinmotion" and r({"sun": "hdri"}, None) == "default"
    assert r({"sun": "bogus", "preset": "day"}) == "preset"


if __name__ == "__main__":
    n = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            n += 1
            print("ok", name)
    print(f"{n} passed")
