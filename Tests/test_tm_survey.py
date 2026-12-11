"""Twinmotion fidelity survey (webship/tmfile.py inventory, webship/fidelity.py, check.py tm-lost-*, Tools/tm_survey.py),
no Unreal. Run with the engine Python:

    python Tests/test_tm_survey.py

The .tm is a hand-made SQLite file whose ObjectBlobs are built the way Serre_GRP01's were measured
(Docs/TWINMOTION_FIDELITY.md, "The .tm format"): "TMBL", a one-byte header length, the header message (file version,
base version, compressed flag), a varint length, then 0x00 + varint + the object message {1: {<class>: {1000: base,
1001: node, <class>: own}}}. Media settings are property tracks (1114) whose value objects (1112) hold typed values.
The .udatasmith is a small XML with the elements the survey counts. The real pair is never read here.
"""

import json
import os
import sqlite3
import struct
import sys
import tempfile
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Plugins" / "WebShip" / "Content" / "Python"))
sys.path.insert(0, str(ROOT / "Tools"))

os.environ["WEBSHIP_OODLE_DLL"] = "none"      # the synthetic compressed blob must stay undecoded, on any machine

from webship import check as wcheck, fidelity, tmfile  # noqa: E402
import tm_survey  # noqa: E402

failures = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  {detail}" if detail and not cond else ""))
    if not cond:
        failures.append(name)


# ---------------------------------------------------------------------------------------------- protobuf writer
def vint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def f_var(fn, v):
    return vint(fn << 3) + vint(v)


def f_f32(fn, v):
    return vint(fn << 3 | 5) + struct.pack("<f", v)


def f_i32(fn, v):                 # an int stored as fixed32 (Twinmotion's media resolution)
    return vint(fn << 3 | 5) + struct.pack("<I", v)


def f_f64(fn, v):
    return vint(fn << 3 | 1) + struct.pack("<d", v)


def f_len(fn, b):
    b = b.encode() if isinstance(b, str) else b
    return vint(fn << 3 | 2) + vint(len(b)) + b


def gref(g):                      # a guid field: {1: 16 raw bytes}
    return f_len(1, uuid.UUID(g).bytes if g else b"\x00" * 16)


def obj(cid, guid, name="", asset="", node=None, own=b"", parents=()):
    base = f_len(1, asset) + f_len(2, gref(guid)) + f_len(4, name)
    inner = f_len(1000, base)
    if node is not None:
        inner += f_len(1001, node)
    for pid, pbody in parents:
        inner += f_len(pid, pbody)
    inner += f_len(cid, own)
    return f_len(1, f_len(cid, inner))


def blob(message: bytes, compressed: bool = False, binary: bytes | None = None) -> bytes:
    body = binary if binary is not None else b"\x00" + vint(len(message)) + message
    head = b"\x08\x46\x10\x0f\x18" + (b"\x01" if compressed else b"\x00")
    if compressed:   # a size and one chunk whose data is NOT valid Kraken: never touched without Oodle
        chunk = struct.pack("<II", len(body), len(body)) + body
        rest = vint(len(body)) + chunk
        return b"TMBL" + bytes([len(head)]) + head + vint(len(rest)) + rest
    return b"TMBL" + bytes([len(head)]) + head + vint(len(body)) + body


def g(n):
    return f"{n:08x}-0000-4000-8000-000000000000"


ENV, CAM, OCEAN, HDRI, IMG1, IMG9 = g(1), g(2), g(3), g(4), g(5), g(6)
DEREK, HIDDEN, VISIBLE, OAK, CAR, POSE = g(7), g(8), g(9), g(10), g(11), g(12)
TICKS = 636046074006032109             # 2016-07-20T10:30:00 (Serre's Twinmotion date)
TICKS9 = 636046200181180322            # 2016-07-20T14:00:18
VISIBLE_NODE = f_var(6, 1)
HIDDEN_NODE = f_var(6, 0)


def track_and_value(tid, vid, target, prop, value_msg):
    track = obj(1114, tid, own=f_len(1, gref(target)) + f_len(2, prop) + f_var(3, 7),
                parents=[(1137, f_var(1, 1) + f_len(2, gref(vid)))])
    value = obj(1112, vid, own=f_f32(1, 0.0) + f_len(2, value_msg))
    return [(tid, track), (vid, value)]


rows = []
n = [100]


def nid():
    n[0] += 1
    return g(n[0])


def media(guid, name, date_ticks, coords_alt):
    tracks = []
    props = [
        (ENV, "mCloudsCoverage", f_f32(12, 0.25)),
        (ENV, "mVCloudsEnabled", f_var(3, 1)),
        (ENV, "mFogEnabled", f_var(3, 1)),
        (ENV, "mFogDensity", f_f32(12, 0.5)),
        (ENV, "mWindEnabled", f_var(3, 1)),
        (ENV, "mWindDirection", f_f32(12, 10.0)),
        (ENV, "mWindSpeedFactor", f_f32(12, 1.0)),
        (ENV, "mWeather", f_f32(12, 0.0)),
        (ENV, "mSeasonForVegetation", f_f32(12, 0.0)),
        (ENV, "mDate", f_len(19, f_var(1, date_ticks))),
        (ENV, "mCoordinates", f_len(20, f_f32(1, 2.0) + f_f32(2, 48.0) + f_f32(3, coords_alt))),
        (ENV, "mManualExposureBias", f_f32(12, -6.5)),
        (ENV, "mWhiteTemperature", f_f32(12, 6500.0)),
        (ENV, "mSkyDomeHDRI", f_len(22, gref(None))),
        (CAM, "mVignetteIntensity", f_f32(12, 0.4)),
        # 0.7 as fixed32 is b"\x33\x33\x33\x3f": with its tag 'e' the whole value message is printable (b"e333?"), the
        # case that pb_parse reads as a str and _msg re-parses
        (CAM, "mConvolutionBloomIntensity", f_f32(12, 0.7)),
        (CAM, "mDofEnabled", f_var(3, 0)),
        (CAM, "mLutName", f_len(14, "TXT_None")),
        (OCEAN, "mIsEnabled", f_var(3, 0)),
    ]
    for target, prop, val in props:
        tid, vid = nid(), nid()
        rows.extend(track_and_value(tid, vid, target, prop, val))
        tracks.append(tid)
    # the pose: a 1110 track -> 1112 value {18: {1 quat, 2 position, 3 scale}} (doubles, UE cm)
    pt, pv = nid(), nid()
    pose = f_len(18, f_len(1, f_f64(1, 0) + f_f64(2, 0) + f_f64(3, 0) + f_f64(4, 1))
                 + f_len(2, f_f64(1, 100.0) + f_f64(2, 200.0) + f_f64(3, 170.0))
                 + f_len(3, f_f64(1, 1) + f_f64(2, 1) + f_f64(3, 1)))
    rows.append((pt, obj(1110, pt, parents=[(1137, f_var(1, 3) + f_len(2, gref(pv)))], own=f_var(1, 1))))
    rows.append((pv, obj(1112, pv, own=f_f32(1, 0.0) + f_len(2, pose))))
    tracks.append(pt)
    res = f_len(2, f_i32(1, 1920) + f_i32(2, 1080)) + f_var(4, 3)
    rows.append((guid, obj(1062, guid, name, parents=[(1134, res), (1135, b"".join(f_len(1, gref(t)) for t in tracks))])))


rows += [
    (ENV, obj(1027, ENV, "Environment Resource",
              own=f_len(4, f_f32(1, 2.0) + f_f32(2, 48.0) + f_f32(3, 0.0)) + f_len(5, f_var(1, TICKS)))),
    (CAM, obj(1010, CAM, "Camera", own=f_f32(1, 90.0))),
    (OCEAN, obj(1084, OCEAN, "Ocean resource", node=VISIBLE_NODE, own=f_var(2, 1))),
    (HDRI, obj(1028, HDRI, "studio_2k")),
    (DEREK, obj(1070, DEREK, "Derek", "/Game/Artifact/LibraryCloud/Characters/Humans/DerekCity/SK_DerekCity.SK_DerekCity",
                node=VISIBLE_NODE, own=f_var(2, 2) + f_var(4, 65362))),
    (HIDDEN, obj(1071, HIDDEN, "Old chair", "/Game/Artifact/LibraryCloud/Furnitures/meshes/SM_Chair.SM_Chair", node=HIDDEN_NODE)),
    (VISIBLE, obj(1071, VISIBLE, "Table", "/Game/Artifact/LibraryCloud/Furnitures/meshes/SM_Table.SM_Table", node=VISIBLE_NODE)),
    (OAK, obj(1069, OAK, "Turkey Oak", node=VISIBLE_NODE, own=f_f32(1, 0.7) + f_f32(5, 1172.5))),
    (CAR, obj(1071, CAR, "Sedan", "/Game/Artifact/LibraryCloud/Vehicles/Cars/SM_Sedan.SM_Sedan", node=VISIBLE_NODE)),
]
media(IMG1, "Image1", TICKS, 0.0)
media(IMG9, "Image9", TICKS9, 34.0)        # not a camera in the export: tm-lost-media; a later date: by_media
COMP, BIN = g(900), g(901)


def write_tm(path: Path) -> None:
    con = sqlite3.connect(path)
    con.execute("create table ProjectInfo (id integer primary key, file_version integer, file_version_description text, "
                "source_version text, compat_file_version integer, base_object_version integer, project_guid text, "
                "user_id text, timestamp text, data blob, thumbnail blob)")
    con.execute("insert into ProjectInfo values (0, 70, 'EFileVersion::TM_2025_2_Internal', '1', 70, 15, ?, '', "
                "'2026-01-09T13:27:09.706Z', x'00', NULL)", (str(uuid.uuid4()),))
    con.execute("create table ObjectBlobs (guid text not null, part integer not null, data blob not null, primary key(guid, part))")
    data = [(gid, 0, blob(m)) for gid, m in rows]
    data.append((COMP, 0, blob(b"", compressed=True, binary=b"\x00\x05hello")))
    data.append((BIN, 0, blob(b"", binary=b"\xf8\x0d\x59\x00" + b"\x01" * 40)))      # a UE archive, not protobuf
    con.executemany("insert into ObjectBlobs values (?,?,?)", data)
    con.commit()
    con.close()


UDS = """<?xml version="1.0" encoding="utf-8"?>
<DatasmithUnrealScene>
  <Version>0.24</Version><SDKVersion>5.7.4</SDKVersion><Host>Twinmotion</Host>
  <Application Vendor="Epic Games Inc." ProductName="Twinmotion" ProductVersion="2025.2.0"/>
  <User ID="0123456789abcdef" OS="Windows 11"/>
  <ResourcePath>C:/Private/Exports/MyScene</ResourcePath>
  <Geolocation/>
  <StaticMesh name="M1" label="Table"><file path="s_Assets/m1.udsmesh"/><Size a="1" x="100" y="100" z="80"/><LightmapUV value="-1"/></StaticMesh>
  <MaterialInstance name="F1" label="Leaf" Type="4" Quality="0" PathName="/Game/Twinmotion/Materials/StdFoliage/M_TMStdFoliage.M_TMStdFoliage">
    <KeyValueProperty name="WindToggle" type="Float" val="1.000000"/>
    <KeyValueProperty name="WeatherToggle" type="Float" val="1.000000"/>
  </MaterialInstance>
  <MaterialInstance name="W1" label="Pool" Type="4" Quality="0" PathName="/Game/Twinmotion/Materials/Water/M_TMWater.M_TMWater">
    <KeyValueProperty name="WaveSize" type="Float" val="1000.000000"/>
  </MaterialInstance>
  <MaterialInstance name="E1" label="Neon" Type="4" Quality="0" PathName="/Game/Twinmotion/Materials/StdEmissive/M_TMStdEmissive.M_TMStdEmissive">
    <KeyValueProperty name="EmBlinkEnabled" type="Float" val="1.000000"/>
    <KeyValueProperty name="UVSpeed" type="Color" val="(R=0.100000,G=0.000000,B=0.000000,A=0.000000)"/>
    <KeyValueProperty name="UseTriPlanarUVs" type="Float" val="0.000000"/>
  </MaterialInstance>
  <Actor name="ROOT" label="Scene" layer="TXT_Layer_Default" mobility="Static">
    <Transform tx="0" ty="0" tz="0"/>
    <children visible="true">
      <ActorMesh name="T1" label="Table" layer="Furniture" mobility="Static"><mesh name="M1"/><Transform tx="100" ty="0" tz="0"/>
        <tag value="Twinmotion.ResourceID.00000009000040008000000000000000"/></ActorMesh>
      <Actor name="D1" label="Derek" layer="Character" mobility="Static"><Transform tx="10" ty="0" tz="0"/>
        <tag value="Twinmotion.ResourceID.00000007000040008000000000000000"/></Actor>
      <Light name="L1" type="SpotLight" label="IES_10" layer="TXT_Layer_Lights" mobility="Static"><Transform tx="0" ty="0" tz="300"/>
        <IESTexture name="/Game/Library/Lights/_common/IES_10.IES_10"/><IntensityUnits value="Lumens"/><Intensity value="36.5"/></Light>
      <Light name="L2" type="SpotLight" label="IES_own" layer="TXT_Layer_Lights" mobility="Static"><Transform tx="0" ty="0" tz="300"/>
        <IESTexture name="/Game/Twinmotion/Lights/IES_own.IES_own"/><IntensityUnits value="Lumens"/><Intensity value="36.5"/></Light>
      <Camera name="C1" label="Image1" layer="Cameras" mobility="Movable"><Transform tx="100" ty="200" tz="170"/>
        <FocalLength value="18.0"/><DepthOfField enabled="0"/><Post></Post></Camera>
    </children>
  </Actor>
  <MetaData name="MD1" reference="Actor.T1">
    <KeyValueProperty name="author_tm-meta-9bd3ed8c-75afb0f2" type="String" val="Someone"/>
  </MetaData>
</DatasmithUnrealScene>
"""

with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    tm = tmp / "p.tm"
    write_tm(tm)
    (tmp / "s_Assets").mkdir()
    (tmp / "s_Assets" / "m1.udsmesh").write_bytes(b"\0" * 5000)
    (tmp / "Content" / "Twinmotion" / "Lights").mkdir(parents=True)
    (tmp / "Content" / "Twinmotion" / "Lights" / "IES_own.uasset").write_bytes(b"\0")    # this one WAS exported
    uds = tmp / "s.udatasmith"
    uds.write_text(UDS, encoding="utf-8")

    # --- the .tm inventory
    check("oodle: WEBSHIP_OODLE_DLL=none turns decompression off", tmfile.oodle_dll() is None)
    inv = tmfile.inventory(tm)
    check("inv: every object counted", inv["objects"] == len(rows) + 2, inv["objects"])
    check("inv: compressed blob without Oodle is counted, not an error", inv["compressed_undecoded"] == 1 and not inv["oodle"], inv)
    check("inv: a UE binary archive body is counted as binary", inv["binary"] == 1, inv["binary"])
    check("inv: nothing unparsed", inv["unparsed"] == 0, inv["unparsed"])
    check("inv: classes by outer class id", inv["kinds"].get("people_animated") == 1 and inv["kinds"].get("object") == 3
          and inv["kinds"].get("media_image") == 2 and inv["kinds"].get("environment") == 1, inv["kinds"])
    check("inv: hidden = node field 6 is 0", inv["hidden"] == {"object": 1}, inv["hidden"])
    check("inv: animated person named + library asset",
          [(p["name"], p["asset"].rsplit("/", 1)[-1]) for p in inv["people_animated"]] == [("Derek", "SK_DerekCity.SK_DerekCity")],
          inv["people_animated"])
    check("inv: library categories", inv["library"].get("Characters/Humans") == 1 and inv["library"].get("Vehicles/Cars") == 1, inv["library"])
    check("inv: vehicles from the library path", inv["vehicles"] == {"Vehicles/Cars": 1}, inv["vehicles"])
    check("inv: trees by name", inv["vegetation"]["trees"] == {"Turkey Oak": 1}, inv["vegetation"])
    check("inv: hdri names", inv["hdri"] == ["studio_2k"], inv["hdri"])
    w = inv["weather"]
    check("inv: weather decoded by property name", w.get("mCloudsCoverage") == 0.25 and w.get("mFogEnabled") is True
          and w.get("mWindDirection") == 10.0, w)
    s = inv["sun"]
    check("inv: a value that differs between images is by_media",
          s.get("mDate") == {"by_media": {"Image1": "2016-07-20T10:30:00", "Image9": "2016-07-20T14:00:18"}}, s.get("mDate"))
    check("inv: coordinates", s["mCoordinates"]["by_media"]["Image1"] == {"longitude": 2.0, "latitude": 48.0, "altitude": 0.0}, s)
    check("inv: an empty reference is None", s.get("mSkyDomeHDRI", "missing") is None, s.get("mSkyDomeHDRI", "missing"))
    check("inv: exposure", inv["exposure"].get("mManualExposureBias") == -6.5, inv["exposure"])
    c = inv["camera"]
    check("inv: camera look, the printable value message is re-parsed", c.get("mConvolutionBloomIntensity") == 0.7
          and c.get("mVignetteIntensity") == 0.4 and c.get("mLutName") == "TXT_None" and c.get("mDofEnabled") is False, c)
    check("inv: ocean", inv["ocean"] == {"mIsEnabled": False}, inv["ocean"])
    m1 = next(m for m in inv["media"] if m["name"] == "Image1")
    check("inv: media resolution (fixed32 ints) + pose", m1["resolution"] == [1920, 1080]
          and m1["pose"]["position"] == [100.0, 200.0, 170.0], m1)
    check("inv: scene environment (field 4 coordinates, field 5 date)",
          inv["scene_environment"] == {"mCoordinates": {"longitude": 2.0, "latitude": 48.0, "altitude": 0.0},
                                       "mDate": "2016-07-20T10:30:00"}, inv["scene_environment"])
    summ = tmfile.inventory_summary(inv)
    check("summary: compact, no per-property dump", "settings" not in summ and "library" not in summ
          and summ["people_animated"] == [{"name": "Derek", "asset": "SK_DerekCity"}]
          and [m["name"] for m in summ["media"]] == ["Image1", "Image9"], summ)
    sm1 = next(m for m in summ["media"] if m["name"] == "Image1")
    check("summary: the image pose (position + rotation, no scale) survives for the tour",
          sm1["pose"] == {"position": [100.0, 200.0, 170.0], "rotation": m1["pose"]["rotation"]}
          and all(("pose" in m) == m["has_pose"] for m in summ["media"]), sm1)
    check("summary: JSON-safe", bool(json.dumps(summ)))

    # a truncated blob is unparsed, never a raise
    con = sqlite3.connect(tm)
    con.execute("insert into ObjectBlobs values (?,?,?)", (g(950), 0, b"TMBL\x06\x08\x46\x10\x0f\x18\x00\xff"))
    con.commit()
    con.close()
    check("inv: a truncated blob is counted unparsed", tmfile.inventory(tm)["unparsed"] == 1)

    # --- the .udatasmith survey
    sv = fidelity.survey_udatasmith(uds)
    check("xml: element counts", sv["elements"]["MaterialInstance"]["count"] == 3 and sv["elements"]["Camera"]["count"] == 1, sv["elements"].keys())
    check("xml: attribute examples (max 3)", sv["elements"]["Actor"]["attrs"]["label"]["examples"] == ["Scene", "Derek"],
          sv["elements"]["Actor"]["attrs"]["label"])
    check("xml: metadata keys grouped over the hex suffix", list(sv["metadata_keys"]) == ["author_tm-meta-<hex>"], sv["metadata_keys"])
    check("xml: material feature flags", sv["material_flags"]["wind"] == 1 and sv["material_flags"]["blink"] == 1
          and sv["material_flags"]["uv_scroll"] == 1 and sv["material_flags"]["triplanar"] == 0, sv["material_flags"])
    check("xml: empty tagged actors by layer", sv["empty_anchors_by_layer"] == {"Character": 1}, sv["empty_anchors_by_layer"])
    check("xml: tags grouped", sv["tags"] == {"Twinmotion.ResourceID.<hex>": 2}, sv["tags"])
    check("xml: IES profiles, present in the export or not", sv["ies_profiles"] == {
        "IES_10": {"lights": 1, "in_export": False}, "IES_own": {"lights": 1, "in_export": True}}, sv["ies_profiles"])
    check("xml: geolocation empty", sv["geolocation"] == {"present": True, "values": {}, "children": 0}, sv["geolocation"])
    dumped = json.dumps(sv)
    check("xml: no private path or account id in the survey", "Private" not in dumped and "0123456789abcdef" not in dumped
          and sv["resource_folder"] == "MyScene", sv["resource_folder"])

    # --- lost features
    codes = {i["code"]: i for i in fidelity.lost_issues(sv, inv)}
    want = {"tm-lost-animated-people", "tm-lost-weather", "tm-lost-sun-time", "tm-lost-hdri", "tm-lost-camera-look",
            "tm-lost-media", "tm-lost-vegetation-wind", "tm-lost-ies", "tm-lost-material-animation", "tm-lost-water", "tm-lost-hidden",
            "tm-lost-vehicles"}
    check("lost: one issue per feature in use", set(codes) == want, sorted(set(codes) ^ want))
    check("lost: all info, never auto", all(i["severity"] == "info" and i["auto"] is False for i in codes.values()))
    check("lost: counts", codes["tm-lost-animated-people"]["count"] == 1 and codes["tm-lost-media"]["count"] == 1
          and codes["tm-lost-hidden"]["count"] == 1 and codes["tm-lost-water"]["count"] == 1, {k: v["count"] for k, v in codes.items()})
    check("lost: the image the export lacks is named", "Image9" in codes["tm-lost-media"]["message"], codes["tm-lost-media"]["message"])
    check("lost: weather names its values", "clouds 0.25" in codes["tm-lost-weather"]["message"], codes["tm-lost-weather"]["message"])
    bare = {i["code"]: i for i in fidelity.lost_issues(sv, None)}
    check("lost: without a .tm, the Character-layer anchors are the animated people",
          bare.get("tm-lost-animated-people", {}).get("source") == "udatasmith" and "tm-lost-media" not in bare, sorted(bare))
    check("lost: a non-Twinmotion export without a .tm loses no weather", not any(
        i["code"] in ("tm-lost-weather", "tm-lost-sun-time") for i in fidelity.lost_issues({**sv, "host": "SketchUp"}, None)))

    # --- check.py: the issues join the pre-import check, info only
    facts = wcheck.check(uds, tm_path=tm)
    got = [i for i in facts["issues"] if i["code"].startswith("tm-lost-")]
    check("check: tm-lost issues listed, info level", {i["code"] for i in got} == want and all(i["severity"] == "info" for i in got),
          sorted(i["code"] for i in got))
    check("check: tm_lost counts in facts", facts["tm_lost"]["tm-lost-animated-people"] == 1, facts.get("tm_lost"))
    bad = wcheck.check(uds, tm_path=tmp / "nope.tm")
    check("check: an unreadable .tm is one info line, not a failure", any(i["code"] == "tm-unreadable" for i in bad["issues"])
          and bad["status"] != "fail", bad["status"])
    check("check: markdown lists them", "the look of" in wcheck.to_markdown(facts))

    # --- Tools/tm_survey.py --project: report + intake.json (written with a BOM, as PowerShell 5.1 does)
    proj = tmp / "Proj"
    (proj / "WebShip").mkdir(parents=True)
    intake = {"source": str(uds), "twinmotion": {"path": str(tm), "version": "2025.2"}, "check": {"status": "ok"}}
    (proj / "WebShip" / "intake.json").write_bytes(b"\xef\xbb\xbf" + json.dumps(intake).encode())
    rc = tm_survey.main(["--project", str(proj), "--quiet"])
    out = proj / "WebShip" / "reports" / "tm_survey.json"
    check("cli: --project passes and writes the report", rc == 0 and out.is_file() and out.with_suffix(".md").is_file())
    rep = json.loads(out.read_text(encoding="utf-8"))
    check("cli: report has both halves and the lost list", rep["udatasmith"] and rep["tm"] and len(rep["lost"]) == len(want),
          len(rep.get("lost", [])))
    check("cli: the report holds no temp path", str(tmp) not in out.read_text(encoding="utf-8")
          and str(tmp).replace("\\", "/") not in out.read_text(encoding="utf-8"))
    data = json.loads((proj / "WebShip" / "intake.json").read_text(encoding="utf-8"))
    check("cli: intake twinmotion.inventory + check.tm_lost", data["twinmotion"]["inventory"]["kinds"]["people_animated"] == 1
          and "tm-lost-weather" in data["check"]["tm_lost"] and data["twinmotion"]["path"] == str(tm), data.get("check"))
    # an unreadable .tm: the report and intake.json keep the error class and a fixed reason, never the path; a stale
    # inventory from an earlier run is dropped so it cannot contradict check.tm_lost
    secret = tmp / "Secret#Folder%20x"
    secret.mkdir()
    junk = secret / "broken.tm"
    junk.write_bytes(b"not a database at all" * 10)
    intake2 = {"source": str(uds), "twinmotion": {"path": str(junk), "inventory": {"stale": True}}}
    (proj / "WebShip" / "intake.json").write_text(json.dumps(intake2), encoding="utf-8")
    rc4 = tm_survey.main(["--project", str(proj), "--quiet"])
    rep_txt = out.read_text(encoding="utf-8") + out.with_suffix(".md").read_text(encoding="utf-8")
    data2 = json.loads((proj / "WebShip" / "intake.json").read_text(encoding="utf-8"))
    check("privacy: unreadable .tm -> class + fixed reason, no path in report or intake", rc4 == 0
          and "Secret" not in rep_txt and "broken.tm" not in rep_txt and "Secret" not in json.dumps(data2["check"])
          and json.loads(out.read_text(encoding="utf-8"))["tm_error"] == "ValueError: the .tm could not be read",
          json.loads(out.read_text(encoding="utf-8")).get("tm_error"))
    check("intake: a stale inventory is dropped when the .tm is unreadable", "inventory" not in data2["twinmotion"]
          and data2["check"]["tm_error"].startswith("ValueError"), data2)
    try:
        tmfile.tm_info(junk)
        check("privacy: tm_info message has no path", False)
    except ValueError as e:
        check("privacy: tm_info message has no path", "Secret" not in str(e) and "broken" not in str(e), str(e))
    c2 = wcheck.check(uds, tm_error="ValueError: the .tm could not be read")
    check("check: tm_error from the caller is the tm-unreadable notice", any(
        i["code"] == "tm-unreadable" and "ValueError" in i["message"] for i in c2["issues"]))
    # a .tm under a folder with '#' and '%' in its name opens (file: URI quoted)
    odd = secret / "p.tm"
    odd.write_bytes(tm.read_bytes())
    check("uri: a path with # and % opens", tmfile.inventory(odd, oodle=False)["decoded"] > 0)
    # the step's notices: a missing source is SKIP (exit 0), not FAIL
    (proj / "WebShip" / "intake.json").write_text(json.dumps({"source": str(tmp / "gone.udatasmith")}), encoding="utf-8")
    check("cli: --project with a missing source is a SKIP notice", tm_survey.main(["--project", str(proj), "--quiet"]) == 0)
    bad_xml = tmp / "bad.udatasmith"
    bad_xml.write_text("<DatasmithUnrealScene><unclosed>", encoding="utf-8")
    check("cli: an unparsable .udatasmith is the one FAIL", tm_survey.main([str(bad_xml), "--quiet"]) == 1)
    rc2 = tm_survey.main([str(uds), "--quiet"])
    check("cli: a .udatasmith alone passes (Datasmith half)", rc2 == 0)
    rc3 = tm_survey.main(["--quiet"])
    check("cli: nothing to survey fails", rc3 == 1)

# --- sizes read from the file are never trusted
class FakeOodle:                          # passes the "is there an Oodle" test; decompress only fills the size asked
    fn = True

    def decompress(self, src, size):
        return b"\x00" * size


HEAD1 = b"\x08\x46\x10\x0f\x18\x01"


def comp_blob(size: int, chunks: list) -> bytes:
    rest = vint(size) + b"".join(struct.pack("<II", cs, us) + b"\x01" * min(cs, 64) for cs, us in chunks)
    return b"TMBL" + bytes([len(HEAD1)]) + HEAD1 + vint(len(rest)) + rest


def raises(fn):
    try:
        fn()
    except ValueError:
        return True
    return False


check("guard: truncated varint raises ValueError", raises(lambda: tmfile._varint(b"\xff\xff", 0)))
check("guard: truncated blob length raises", raises(lambda: tmfile.blob_body(b"TMBL\x06\x08\x46\x10\x0f\x18\x00\xff")))
deep = b"\x08\x01"
for _ in range(tmfile.PB_MAX_DEPTH + 20):
    deep = f_len(1, deep)
parsed = tmfile.pb_parse(deep)
lvl, cur = 0, parsed
while isinstance(cur, list) and cur and isinstance(cur[0][2], list):
    cur, lvl = cur[0][2], lvl + 1
check("guard: nesting past the cap is kept as bytes, no recursion error", lvl <= tmfile.PB_MAX_DEPTH
      and isinstance(cur[0][2], bytes), lvl)
check("guard: an oversized chunk size raises", raises(lambda: tmfile.blob_body(
    comp_blob(1 << 20, [(64, tmfile.CHUNK_MAX + 1)]), FakeOodle())))
check("guard: a chunk longer than the data left raises", raises(lambda: tmfile.blob_body(
    comp_blob(100, [(10_000, 100)]), FakeOodle())))
check("guard: a zero-size chunk returns (raises), never spins", raises(lambda: tmfile.blob_body(
    comp_blob(100, [(0, 0)]), FakeOodle())) and raises(lambda: tmfile.blob_body(comp_blob(100, [(64, 0)]), FakeOodle())))
check("guard: a body size over the ceiling raises", raises(lambda: tmfile.blob_body(
    comp_blob(tmfile.BODY_MAX + 1, [(64, 64)]), FakeOodle())))
check("guard: chunks that overshoot the body size raise", raises(lambda: tmfile.blob_body(
    comp_blob(100, [(64, 200)]), FakeOodle())))

# --- Oodle round trip, only where an oo2core DLL is installed (Twinmotion / UE): Kraken-compress a body in chunks the
# way Twinmotion stores a big object, then read it back through blob_body
del os.environ["WEBSHIP_OODLE_DLL"]
dll = tmfile.oodle_dll()
if dll:
    import ctypes
    comp = ctypes.WinDLL(dll).OodleLZ_Compress
    comp.restype = ctypes.c_ssize_t
    comp.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_ssize_t, ctypes.c_char_p, ctypes.c_int, ctypes.c_void_p,
                     ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ssize_t]
    msg = obj(1028, g(77), "hdri_" + "x" * 300) * 1
    body = b"\x00" + vint(len(msg)) + msg
    chunks = b""
    for i in range(0, len(body), 100):                     # 100-byte chunks: the loop is exercised, not just one call
        part = body[i:i + 100]
        buf = ctypes.create_string_buffer(len(part) + 1024)
        n = comp(8, part, len(part), buf, 4, None, None, None, None, 0)       # 8 = Kraken, 4 = Normal
        chunks += struct.pack("<II", n, len(part)) + buf.raw[:n]
    rest = vint(len(body)) + chunks
    head = b"\x08\x46\x10\x0f\x18\x01"
    kind, out = tmfile.blob_body(b"TMBL" + bytes([len(head)]) + head + vint(len(rest)) + rest, tmfile._Oodle(dll))
    check("oodle: chunked Kraken body decodes to the message", kind == "message" and out == msg, (kind, len(out or b"")))
    bad = bytearray(chunks)
    cs0 = struct.unpack_from("<I", bad, 0)[0]
    for k in range(8, 8 + cs0):     # the whole first stream, its block header included: flipping only literal bytes
        bad[k] ^= 0x5A              # inside a stored block is undetectable without a CRC and decodes "fine"
    check("oodle: a corrupt stream is a ValueError (fuzzSafe), not a native crash", raises(lambda: tmfile.blob_body(
        b"TMBL" + bytes([len(head)]) + head + vint(len(vint(len(body)) + bytes(bad))) + vint(len(body)) + bytes(bad),
        tmfile._Oodle(dll))))
else:
    print("SKIP oodle round trip: no oo2core DLL on this machine")

print("\nFAILED: " + ", ".join(failures) if failures else "\nAll passed.")
sys.exit(1 if failures else 0)
