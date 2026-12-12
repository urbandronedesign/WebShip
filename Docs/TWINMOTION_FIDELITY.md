# Twinmotion fidelity: what the Datasmith route loses, and how WebShip gets it back

Status: **survey and first rung done 2026-12-11** (uncommitted when written). The survey is `Tools/tm_survey.py`,
run by `tm-step.ps1 -Step survey`. `tm_intake.py` records the `.tm` inventory in `intake.json`
(`"twinmotion"."inventory"`). `check.py` lists one `tm-lost-<feature>` info issue per lost feature. Of the ranked
plan, item 9 (the HDRI sky) is built (2026-12-11, uncommitted when written); the rest is not.

The goal (owner, 2026-12-11) is to get the Unreal build and the web page as close to Twinmotion as possible, using the
method that worked for particles. Datasmith carried no particle system, but the `.tm` named the library item behind
each anchor. So WebShip classifies the item from the `.tm`, then places an equivalent on both sides: a Niagara system
in Unreal, a three.js system on the page (`effects.py`, `catalog.json`). This page applies that method to everything
else Twinmotion authors.

The data is one real pair, Serre_GRP01 (exported by Twinmotion 2025.2, Datasmith SDK 5.7.4). The export's
`<Application>` says `2026.2.0`: the export is written by the newer exporter plugin, while the `.tm` file is version 70,
`TM_2025_2`. A second scene would confirm the class ids; until then, read every "measured" as "measured on Serre".

## The .tm format (measured)

A `.tm` is SQLite. On Serre it holds 430 MB in these tables:

- `ProjectInfo`: 1 row.
- `ObjectBlobs`: 5952 objects.
- `DataBlobs`: 265 rows, 388 MB of mesh and texture payloads, plus the embedded HDRI.
- `Content`: 147 cooked `.uasset` files of imported meshes.
- `ObjectToObjectDependencies`: 9606 rows.
- `ObjectToDataDependencies`: 612 rows.

`tmfile.py` decodes the object blobs without a schema.

### Blob layout

Each blob is laid out as follows:

1. **Magic**: `TMBL` (an object), `TMDA` (data) or `TMPR` (project info).
2. **Header**: one length byte, then a protobuf message `{1: file_version 70, 2: base_object_version 15, 3: compressed}`.
3. **Varint**: the length of the rest.
4. **Body, uncompressed**: the bytes that follow.
5. **Body, compressed** (31 objects, plus `ProjectInfo.data` and the thumbnails): a varint size, then chunks of 256 KiB
   or less. Each chunk is `u32 compressed size, u32 size`, then **Oodle Kraken** data (it starts `8C 06`).
   - WebShip calls `OodleLZ_Decompress` from the `oo2core_9_win64.dll` that the Twinmotion and UE installs already
     ship. It is loaded at run time and never copied.
   - If no DLL is found, those 31 objects are counted as undecoded.
6. **Body content**: `00` + varint + a protobuf message (5945 objects). Otherwise it is a UE binary archive (7 objects
   starting `F8 0D 59 00`: five painted-grass instance arrays of about 313 KB, which the export already carries as
   HISMs, plus two more). Those are counted, not decoded.

### Object message

The message has the shape `{1: {<class id>: {1000: base, <parents>..., <class id>: own fields}}}`.

- The **outer class id is the type**. For example, a plant is `1078` and nests `1077`, `1071`, `1127`, `1001` and
  `1000`.
- **Base `1000`** holds `1` the library asset path (`/Game/...`), `2` the object's own guid and `4` the display name.
- **Node `1001`** holds `2` the transform and `6` visible. Every object with `6 = 0` is missing from the `.udatasmith`
  (measured: 1 mesh, 1 group, 1 plant, 4 grass, 68 alternative tree growth meshes and the background). Every object
  with `6 = 1` is present.

Datasmith's `Twinmotion.ResourceID.<guid>` tag and actor `name` are the object guid: 1935 export guids match, and 7 do
not (5 are the cameras, which are images, below).

### Media settings are self-describing

Each image (class `1062`) lists property tracks (`1114`).

- A track holds `1` the target object, `2` the property **name** (`mCloudsCoverage`, `mVignetteIntensity`...) and `3`
  an id. Its value object (`1112`, reached through `1137` field `2`) holds one typed value.
- The value type is set by the oneof field number: `3` bool, `4` enum, `10` int, `12` float, `14` string, `15` colour,
  `16` vector, `18` transform, `19` date in FDateTime ticks, `20` (longitude, latitude, altitude), `2`/`22` reference.

Evidence: `mCloudsCoverage` on `Environment Resource` (guid `1905199d...`).

- Its value object ends with `12 05 65 52 34 c4 3e`: field 2, five bytes, field 12 fixed32 `0x3EC43452`, which is
  0.3832.
- Those five bytes are all printable, so a naive decoder reads them as text. `tmfile._msg()` re-parses them.

The 7 images × 217 tracks give the full environment, camera, ocean, background and style settings **by name**. The
scene's own `Environment Resource` (`1027`) holds the same values under bare field numbers. Only two of those are
mapped, by value equality with the tracks: `4` is `mCoordinates` and `5` is `mDate` (636046074006032109 ticks =
2016-07-20 10:30).

### Class ids seen on Serre

| Class | Kind | Count | In the export |
| --- | --- | --- | --- |
| 1071 | object (mesh instance) | 794 | 793 (1 hidden) |
| 1013 | group | 97 | 96 (Actor) |
| 1078 / 1069 / 1076 / 1079 | plant / tree / tree growth mesh / grass scatter | 79 / 34 / 102 / 6 | 78 / 34 / 34 / 2 (+4 HISM) |
| 1003 | posed person (`Characters/ReadyPosed`) | 36 | 36 static meshes |
| **1070** | **animated person** (`Characters/Humans/.../SK_*`) | **4** | **empty Actors, layer `Character`** |
| 1092 / 1008 | particle / sound | 2 / 4 | empty Actors (the particle precedent) |
| 1033 / 1032 | spot light (IES) / area light | 12 / 2 | 14 Light elements |
| 1117 | water volume | 1 | 1 static mesh |
| 1027 / 1028 | environment / HDRI | 1 / 2 | nothing |
| 1010 / 1171 / 1012 / 1150 / 1084 / 1009 | camera settings / render style / clay / viewport / ocean / background | 1 each | nothing |
| 1062 | image (media) | 7 | 5 cameras (Image6 and Image7 are missing) |
| 1054, 1097, 1011 | unnamed media (videos or panoramas?), object lists, viewpoints | 7, 7, 17 | nothing (not decoded) |
| 1114 / 1112 / 1110 | property track / value / pose track | 1519 / 1526 / 7 | nothing |
| 1037, 1048, 1144, 1145, 1036, 1151, 1034 | materials: standard, foliage, car paint, glass, emissive, fabric, library | 448, 549, 68, 26, 2, 1, 59 | 826 MaterialInstances |
| 1152, 1141, 1015-1020, 1098, 1806 | textures, import settings (they hold the author's folders: counted only), export settings, project settings, system variants | | nothing |

## The .udatasmith (measured)

`fidelity.survey_udatasmith` counts every element, attribute, metadata key, tag, layer and material parameter, with
three examples each. On Serre:

- **Element counts**: 944 `ActorMesh`, 142 `Actor`, 5 `ActorHierarchicalInstancedStaticMesh` (3387 instances each),
  679 `StaticMesh`, 826 `MaterialInstance` carrying 40,960 `KeyValueProperty` (218 parameter names across 10
  `M_TM*` masters), 689 `Texture`, 14 `Light`, 5 `Camera`, and 225 `MetaData` blocks.
- **Absent elements**: no DecalActor, no PostProcessVolume, no LevelSequence, no variant set.
- **Empty elements**: `<Geolocation/>`, and the cameras' `<Post>`.
- **Lights**: SpotLight and AreaLight, all `Lumens`, colour temperature on (4500 K), `IESbrightness scale=-1`.
  - 10 of the 14 lights reference `/Game/Library/Lights/_common/IES_xx`. **That asset is not in the export**
    (`Content/Twinmotion/Lights` holds only the projector light and the light-haze Niagara system), so the profile is
    lost.
- **Metadata**: 116 actors carry Sketchfab provenance: `name_`, `author_`, `license-slug_` (`cc_by`) and
  `license-timestamp_tm-meta-<hex>`. 186 carry `Tag0` (the source mesh name).
- **Tags**: every element carries `Twinmotion.ResourceID.<guid>`.
- **Layers**: `TXT_Layer_Default`, `Furniture`, `Vegetation`, `ProviderSketchfab`, `ProviderMegascans`, `Character`,
  `TXT_Layer_Lights`, `Cameras`.
- **Material toggles** (counts of materials with the toggle on): wind 244, weather 789, puddles 545, auto seasons 244,
  dusk-to-dawn emissive 5, triplanar 7, random UVs 2. One `M_TMWater` with `WaveSize` 1000 and `CausticSize` 50.

## Public documentation (cross-check)

**What the Twinmotion to UE workflow says is carried**, from
<https://dev.epicgames.com/documentation/en-us/twinmotion/overview-of-the-twinmotion-to-unreal-engine-workflow>:

- horizon and starting ground;
- vegetation, with wind on leaves and grass, and seasons that "may not fully translate";
- posed humans as static meshes;
- vehicles as static meshes;
- omni, spot, neon, area and IES 01-30 lights: name, position, shape, IES, intensity and colour;
- car paint, emissive, fabric, foliage, glass, standard, SSS and water materials;
- decals as Decal Actors;
- water objects;
- metadata, plus GUID tags;
- media-dock images as Cine Camera Actors: position, focal length, name and aspect.

**What the same page says is NOT carried**:

- light shadow casting, haze and light effects;
- camera exposure and effects;
- particles and sounds;
- groups and animated humans, and character and bicycle paths;
- boats and construction machines, and the animation of animated vehicles;
- video materials and two-sided materials.

The page says nothing about weather, sun, time, location, HDRI, phasing, notes or layers.

**Release notes**:

- 2025.1: <https://dev.epicgames.com/documentation/en-us/twinmotion/twinmotion-2025-1-release-notes>. Area and Spacing
  tools are supported in the export. Known issue TM-17745: base materials are missing a material function.
- 2025.2: <https://dev.epicgames.com/documentation/en-us/twinmotion/twinmotion-2025-2-release-notes>. Light up axis,
  glass opacity and mirrored normals are fixed; camera roll is not exported; video materials are not exported.
- 2026.1: <https://dev.epicgames.com/documentation/en-us/twinmotion/twinmotion-2026-1-release-notes>. Terrain moves to
  UE's landscape system.

**Export SDK**: <https://dev.epicgames.com/documentation/en-us/unreal-engine/datasmith-export-sdk-guidelines>. Cameras,
lights, metadata, mesh actors and empty actors; environment settings are left to the user.

**UE metadata API**: <https://dev.epicgames.com/documentation/en-us/unreal-engine/python-api/class/DatasmithContentLibrary>
and <https://dev.epicgames.com/documentation/en-us/unreal-engine/using-datasmith-metadata-in-unreal-engine>.

- After import, the metadata sits on actors as `DatasmithUserData` (`metadata: Map[Name, str]`).
- `unreal.DatasmithContentLibrary` offers:
  - `get_datasmith_user_data(obj)`;
  - `get_datasmith_user_data_value_for_key(obj, key, partial_match_key=False)`;
  - `get_datasmith_user_data_values_for_key`;
  - `get_all_objects_and_values_for_key(key, class)`;
  - `get_all_datasmith_user_data(class)`.
- "Datasmith currently only handles metadata on geometry", so lights and cameras carry none.
- `DatasmithSceneElement` has no metadata methods in Python, so WebShip reads metadata from the XML, which needs no
  editor.

**Direct `.tm` import**: no UE 5.4+ importer for `.tm` files was found. Only an old Marketplace plugin existed, tied to
old `.tm` versions (forum threads). The Datasmith file is the only route.

**What the documentation leaves open, and the data settles (measured)**:

- weather, sun, time, location, HDRI and camera looks are all lost, but all present in the `.tm`;
- hidden objects are dropped;
- IES profiles are referenced but not shipped.

## Capability matrix

Where:

- **XML**: the `.udatasmith`.
- **UE md**: the Datasmith metadata on the imported actors.
- **.tm**: the project file.
- **none**: nowhere.

Effort: **S** is under a day, **M** is 1-3 days, **L** is more. Value is for an archviz walkthrough. Confidence:
**measured** (on Serre), **documented** (cited above) or **guess**.

| Twinmotion feature | Where | WebShip today | Lost in Unreal | Lost on the web | Recovery (particle pattern: classify from the .tm, a library item on each side) | Effort | Value | Confidence |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Geometry, instances, painted grass | XML (`ActorMesh`, HISM) | `intake.py` import, `prep.py` | no | no | n/a | | | measured |
| Groups / hierarchy, layers | XML (`Actor` tree, `layer`) | kept by Datasmith | no | flattened in glTF (guess) | n/a | | low | measured (XML), guess (web) |
| Hidden objects | .tm (node field 6) | not exported (correct) | they stay hidden | they stay hidden | report only (`tm-lost-hidden`) | S | low | measured |
| **Animated people** (City humans) | .tm (`1070`, `SK_*` path); XML: empty Actor on layer `Character` | nothing (`effects.find_anchors` skips "other") | **invisible** | **invisible** | Catalog `Templates/People/catalog.json`: `SK_<Name>City` maps to a WebShip person. UE: a skeletal mesh with an idle or walk loop. Web: a skinned glTF with an AnimationMixer clip. Placed at the anchor. | M-L | high | measured |
| Posed people | XML static meshes (`ReadyPosed`) | kept | no | no | n/a | | | measured |
| Trees, plants (growth chosen) | XML meshes; .tm size, height, growth variants | kept static | wind | generic sway (`wind.js`) | n/a | | | measured |
| **Vegetation wind** | XML `WindToggle` (244); .tm `mWindEnabled`, `mWindSpeedFactor`, `mWindDirection` | web: `wind.js`, one default amplitude; UE: `M_WS_Foliage` static | **sway** | strength and direction | Write the .tm wind into `wind.js` params (amplitude from speed, direction). UE: a WPO SimpleGrassWind in `M_WS_Foliage`. | S (web) / M (UE) | medium | measured |
| Seasons, growth | XML `Foliage_Season*`, `ForceAutoSeasons`; .tm `mSeasonForVegetation`, `mGrowth` | season maps dropped (`materials.py`) | season colour (guess) | season colour (guess) | Bake the season tint into `TintColor` at the materials step (summer = none) | M | low | measured (params), guess (look) |
| **Weather**: clouds, fog, rain/snow | .tm only (`mCloudsCoverage`, `mFogEnabled`, `mFogDensity`, `mWeather`, `mPrecipitationToggle`) | nothing; viewer has `?fx=rain\|snow`, but nothing writes it | **all** | all | Weather in `effects.json` `"weather"` (the viewer's rain and snow already exist) plus fog. UE: ExponentialHeightFog from `mFogDensity`, Niagara rain and snow from `catalog.json`. Web: `THREE.FogExp2` and `?fx`. Clouds: pick the HDRI preset by cover. | S (fog, rain flag) / M (clouds) | high (exteriors) | measured (values), guess (unit mapping) |
| Wet / puddle materials | XML `WeatherToggle` 789, `PuddlesToggle` 545 | dropped | wet look when raining (guess) | same (guess) | Only when `mWeather` > 0: roughness down, darken (a master switch) | M | low | measured (params), guess (look) |
| **Sun, time of day, location** | .tm (`mDate`, `mCoordinates`; scene env fields 4/5); XML `<Geolocation/>` empty | lighting presets (`lighting_presets.py`) ignore it | **sun direction and colour** | same | Solar azimuth and elevation from date + latitude/longitude (NOAA formula, pure Python) feed the sun rotation in the lighting step, which `lights.json` carries to the viewer. `mSunTemperature` gives the sun colour. The closest preset gives the sky. | S | high | measured (values), documented (formula) |
| HDRI sky / backdrop image | .tm (`1028` + its `TMDA` data blob, about 3 MB; the `mHDRIMode` / `mSkyDomeHDRI` / `mBackdrop*` tracks) | **extracted** (`tm_hdri.py`) and used by the lighting step when it is the sky | backdrop ground projection only | same | Plan item 9 (built) | L | high (when used; unused on Serre) | measured (payload decoded, BC6H cube), guess (`mHDRIMode` values, angle sense) |
| **Camera look**: exposure, white balance, vignette, bloom, DOF, LUT | .tm (image tracks); XML `<Post>` empty | `tour.py` keeps positions only; viewer auto-exposure | **look** | look | Per image: `mManualExposureBias` and `mWhiteTemperature` drive a UE PostProcessVolume and the viewer's exposure. Vignette and bloom go to the UE volume and a viewer post pass. A LUT is a name only. | S (exposure, WB) / M (bloom, vignette) | medium | measured |
| **Images not exported** | .tm (`1062` + pose tracks) vs XML cameras | `tour.py` uses CameraActors | Image6, Image7 | same | Add the missing images as tour stops from their .tm pose (position cm, quaternion) | S | medium | measured |
| Videos, panoramas, presentations | .tm (`1054`, `1011`, `1097`) | nothing | all | all | Decode first: a diff of two saves | L | low | guess |
| **IES profiles** | XML `IESTexture` path to a library asset the export lacks | `lights_export` writes the texture name | **beam shape** | beam shape | Library `Templates/IES/IES_01..30.ies`, matched by number. UE: import as TextureLightProfile. Web: three's IES spot light. | M | medium-high (interiors) | measured |
| Light shadows, haze | none (documented) | `lighting.py` sets mobility | shadows, haze | haze | Haze: Niagara `NS_LightHaze` is in the export; reuse it | M | low | documented |
| Area lights | XML `Shape` Rect | kept | no | `lights.json` rect | n/a | | | measured |
| Particles | XML empty Actor + .tm asset | `effects.py` (done) | Niagara library not authored | `particles.js` | done | | | measured |
| Sounds | XML empty Actor + .tm `/Sounds/` | listed in `effects.json` `"audio"` | not played | not played | Positional audio. UE: an AmbientSound from a WebShip cue library. Web: THREE.PositionalAudio. Cloud cues are not in the pak, so it needs royalty-free stand-ins by name. | M | medium | measured |
| **Water** (pool, ocean) | XML `M_TMWater` (`WaveSize`, `CausticSize`, `WaterColor`); .tm water volume, ocean | tinted glass (`materials.py`) | waves, caustics | same | `M_WS_Water`: two scrolling normal maps from `WaveSize`, depth tint. Viewer: an animated normal water material. Ocean only when `mIsEnabled`. | M | medium | measured |
| Material animation (blink, motion, UV scroll, dusk-to-dawn) | XML (`EmBlink*`, `EmMotion*`, `UVSpeed`, `PS_DayNightCycleToggle`) | dropped | animation, night lights (guess) | same (guess) | Emissive pulse parameters in `M_WS_Emissive`; dusk lights tied to the lighting scenario | S-M | low | measured (params), guess (look) |
| Triplanar / random UVs | XML `UseTriPlanarUVs` 7, `RandomizeUVs` 2 | dropped (plain UVs) | stretched textures (guess) | same (guess) | Triplanar variant of `M_WS_Opaque` (UE world-aligned texture), or baked UVs | M | low-medium | measured (params), guess (look) |
| Car paint flakes, pearl | XML (`M_TMCarPaint` 68 params) | clear coat (`materials_features.py`) | flakes, pearl (guess) | same (guess) | n/a (the clear coat is enough on the web) | | low | measured (params), guess (look) |
| **Sketchfab licence metadata** | XML `MetaData` (`author_`, `license-slug_` `cc_by`, 116 actors) | not read | not shown | **no attribution** (CC-BY requires it) | Credits list in the viewer menu and a `credits.json`, read from the XML (no editor) | S | medium (legal) | measured |
| Geolocation | .tm `mCoordinates`; XML empty | not read | north, location | same | Record in `intake.json`; it feeds the sun row | S | low | measured |
| Vehicles + paths | .tm library `Vehicles/*` (none on Serre) | static mesh | animation | animation | The animated-people pattern with a vehicle catalog | M | low-medium | documented (static), guess (.tm) |
| Phasing, section cuts, notes, measurements | none found on Serre | n/a | n/a | n/a | Find them first in a scene that uses them | ? | low | guess |
| Clay render, render styles, ocean, background | .tm (all disabled on Serre) | horizon step makes its own | if enabled | if enabled | Report only | | low | measured |

## Ranked plan (top 8, quick wins first, plus item 9 at the owner's request)

The model ladder follows the WebShip habit: **haiku** for mechanical edits and catalog data, **sonnet** for scoped
code with tests, **opus** for format decoding, cross-cutting design and visual judgement. Every step is gated by its
pure test plus `tm_survey` on Serre showing the matching `tm-lost-*` gone or reduced. Visual steps also need an owner
look in the editor and in the browser.

### 1. Sun from time and location (S, sonnet)

- **Change**: `lighting_presets.py` and `lighting.py` read `intake "twinmotion"."inventory"."scene_environment"`.
  A pure `sun.py` (NOAA solar position) gives azimuth and elevation, which set the WebShip sun rotation. Colour comes
  from `mSunTemperature`.
- **Gate**: a unit test against published solar tables for a fixed date and place. On Serre the input is the site's
  own coordinates and date as decoded from the `.tm` (not repeated here). `lights.json` carries it to
  the viewer unchanged.
- **Files**: `webship/sun.py` (new), `lighting.py`, `Tests/test_sun.py`.
- **Status: built 2026-12-11 (uncommitted), gate passed** (`Tests/test_sun.py` against published solar values for
  Greenwich and Sydney at the solstices, a Meeus declination, 0.5 degree tolerance; `Tests/test_lighting_presets.py` on
  recorded intake facts, including the rotation read back as `lights.json` does). Not yet judged by the owner in the
  editor or the viewer. What it does and what it assumes:
  - `lighting.settings()` asks `sun.resolve()`; precedence is intake `"lighting"."sun_rotation"` (user), the old
    `sun_pitch` / `sun_yaw` keys (user, not re-aimed), a chosen `"preset"` (the preset's HDRI sun), the `.tm` site
    (`scene_environment` date + coordinates), else the default. The rule used is written to `"lighting"."sun_source"`.
  - `lighting._aim_sun()` rotates WS_Sun last (after `hdri.apply` pointed every sun at its HDRI's); a sun below the
    horizon is switched off. `lights_export` reads the actor, so `lights.json` carries the rotation with no change; the
    viewer turns the sky until its sun pixel meets the sun (and the editor's sky turns too, below).
  - **Zone**: the `.tm` date is a zone-less FDateTime and the file has no time-zone property, so it is read as the
    site's wall-clock time. The zone comes from a small table in `sun.py` (`ZONES`: bounding boxes for Western / Central
    / Eastern Europe, UK and Ireland, Portugal, Turkey, the Gulf, the four US zones, China, Japan and Korea, Australia,
    New Zealand), each with its standard offset and its daylight-saving rule (EU, US, southern), decided on the DATE: a
    French site in July is UTC+2. Outside the table it falls back to `round(longitude / 15)`, no DST. The boxes are
    coarse, so a border town can land an hour off (about 15 degrees of azimuth); `"utc_offset_hours"` overrides, and the
    report names the zone and offset used.
  - **North**: not in the file (Geolocation is empty): +X is north, `"north_yaw"` overrides.
  - **Colour**: `mSunTemperature` is used when `mSunUseTemperature` is true and the value is in 1000-40000 K; when the
    images disagree the most common value is the scene's.
  - **Intensity (measured)**: on the Serre `.tm`, `mSunIntensity` is 100000.0 on every image: Twinmotion's stock sun in
    lux. It is mapped by its ratio to that default onto WebShip's sun (`3.14 lux x ratio`, clamped to 0-3x); Serre's is
    ratio 1, so unchanged. A hand-set `"sun_intensity"` wins.
  - **The sky turns with the sun.** `hdri.apply` turns the dome (the `M_WS_HDRISky` material's `Rotation` parameter, in
    degrees) and the sky light, so the HDRI's sun azimuth meets WS_Sun's. The number is `sun.hdri_rotation(sun yaw, the
    HDRI's sidecar azimuth)`; `"hdri_rotation_deg"` in intake `"lighting"` sets it by hand, and item 9's Twinmotion sky
    angle comes between the two (`hdri.rotation_for`, see item 9). The sky light gets **minus** that number (item 9:
    UE's copy shader turns the other way; it first got the same number). The applied turn is written to
    `"hdri_rotation_applied"` (output only). Elevation cannot be turned: the report logs the gap between the HDRI's sun
    and the real one. `lights.json` `"sky"."rotation_deg"` carries the turn for reference; the viewer still aligns the sky
    by `sun_uv` and the sun's direction, which gives the same answer. The sky light's sign is now taken from the engine's
    shader (item 9); a rendered check is still owed: confirm the visible sun sits under the sun's shadows.

### 2. Missing images as tour stops (S, sonnet)

- **Change**: `tour.py` adds every `.tm` image whose name has no CameraActor, from its pose track. It is UE-frame cm,
  so it converts through `to_gltf`, and stays subject to `scene_verdict`.
- **Gate**: Serre's `tour.json` lists Image6 and Image7.
- **Files**: `tour.py`, `Tests/test_tour.py`.
- **Status (2026-12-11): done; verified on Serre's files.** `tour.tm_cameras` + `build_stops(..., tm_images)`;
  stops carry `"source": "tm"` (cameras `"camera"`). `tmfile.inventory_summary` now keeps each image's pose
  (position + rotation), so intake.json holds it; `tour._tm_media` falls back to reading the `.tm` for a project imported
  before. The synthetic gate (7 images, 5 cameras, two extra stops with converted positions) is `Tests/test_tour.py`.
  Verified on Serre (read-only): Image1..5's `.tm` poses equal their CameraActor transforms to six decimals (0 cm, 0
  degrees), so the quaternion is UE's own (x, y, z, w). Image6 and Image7 are never-placed default cameras (quaternion
  (0.5, 0.5, -0.5, 0.5), straight down, z = 0, nothing within 30 m): `scene_verdict` lists them under `skipped`, like
  Image1..5. Serre's tour stays the Start stop; the mechanism waits for a scene whose images sit in the building.

### 3. Exposure and white balance per image (S, sonnet)

- **Change**: `tour.json` stops carry `exposure_bias` and `white_temperature` from the image tracks, and the viewer
  applies them on a stop. UE gets a PostProcessVolume with Twinmotion's manual exposure bias, scaled to WebShip's EV
  range.
- **Gate**: unit tests, plus an owner check.
- **Files**: `tour.py`, `lighting.py`.
- **Status: built 2026-12-11 (uncommitted), unit-gated; owner check outstanding.** `webship/look.py` (pure,
  `Tests/test_look.py`) reads the per-image values of `inventory.exposure` (`mAutoExposureToggle`,
  `mAutoExposureBias` / `mManualExposureBias` by mode, `mWhiteTemperature`; `{"by_media": {...}}` when the images differ)
  and `tour.py` writes `exposure_bias` and `white_temperature` on the stops whose camera is named after an image.
  - **EV mapping** (`look.exposure_ev`, the one function): WebShip's exposure is calibrated to its own sun and sky
    (`exposure_bias` 0, presets 1.0 to 3.0), not to Twinmotion's physical sun, so Twinmotion's absolute bias is not
    copied. An image's EV is `(its bias - the median bias of the scene's images) * 1.0`, clamped to 3 stops: images that
    agree change nothing. The 1.0 stop per Twinmotion unit is an assumption (Twinmotion is built on Unreal); change
    `EV_PER_TM_STEP` if the owner check says otherwise.
  - **UE**: the WebShip post-process volume takes the first image's EV on top of its own exposure (`look_ev`) and its
    white balance (`white_temp`, skipped with a note when the build lacks the property). Both overridable in intake
    `"lighting"`.
  - **Viewer** (`tour.js`, `main.js scaleExposure`): on arrival the exposure moves by the difference from the previous
    stop, through the scenario switch's path (`?exposure=` pins it, VR defers it to the session's end); the white
    balance is a multiply tint over the canvas on the desktop only.
- The viewer change is a separate commit. Items 4, 5 and 8 touch the viewer too (and item 7 adds a people
  module), each in its own commit.

### 4. Credits from the Sketchfab metadata (S, sonnet)

- **Change**: a `credits.json` (name, author, licence) from the XML `MetaData` keys, plus a viewer menu page. It
  closes the CC-BY attribution gap.
- **Gate**: Serre's 116 entries.
- **Files**: `fidelity.py` (read), `three.py` (write), the viewer menu.
- **Status (2026-12-11): done; verified on Serre's files.** `webship/credits.py` (pure; own reader, one entry
  per author + name, so 116 blocks give fewer entries when a model is placed several times), `tm_intake` writes
  `WebShip/credits.json`, `export-all.ps1` and `three.py` carry it, the viewer has a Credits page (`credits.js`). Tests:
  `Tests/test_credits.py`, `tests/credits.test.mjs`. Verified on Serre (read-only): every key carries the `_tm-meta-<hex>`
  tail (`name_`, `author_`, `license-slug_`, `license-timestamp_`, 116 each), all 116 blocks are `cc_by`, 20 authors,
  21 credits after the author + name dedupe (counts sum to 116), no model URL in the metadata.

### 5. Weather: fog, rain and snow, wind strength (S to M, sonnet)

- **Change**: an `effects.json` `"weather"` block (`fog_density`, `precipitation`, `wind` amplitude and direction).
  - Viewer: FogExp2, the existing rain and snow systems, and `wind.js` params.
  - UE: ExponentialHeightFog plus the `catalog.json` rain and snow Niagara entries.
- **Gate**: Serre gets fog (density 0.0028) and wind; rain only when `mWeather` > 0.
- **Files**: `effects.py`, `catalog.json`, `Tests/test_effects.py`.

### 6. IES profile library (M, sonnet; profiles chosen by opus)

- **Change**: `Templates/IES/` with 30 CC0 or public-domain `.ies` profiles named after Twinmotion's `IES_01..30`.
  - The import step creates `TextureLightProfile`s and re-points the lights.
  - `lights.json` carries the `.ies`, and three's IES spot light uses it.
- **Gate**: Serre's 10 IES lights resolve; `tm-lost-ies` is 0.
- **Files**: `lighting.py`, `lights_export.py`, `Templates/IES/`.
- The profile shapes are a judgement call. They are not the Twinmotion originals, which ship in its pak.
- **Sourcing is its own effort** (count it on top of the M): 30 profiles whose licence allows redistribution in this
  repository and in every published web build (CC0 / public domain, or a manufacturer licence that says so in
  writing), each with its source and licence recorded next to it in `Templates/IES/SOURCES.md`. Extracting
  Twinmotion's own profiles from its pak is not assumed to be allowed: its content licence was not checked.

### 7. Animated people (M to L, opus for the design, sonnet for the code)

- **Change**: `Templates/People/catalog.json` maps `SK_<Name>City` to a WebShip person with a loop.
  - `effects.find_anchors` gains kind `person`.
  - UE: a SkeletalMeshActor with an animation.
  - Web: a skinned glTF plus an AnimationMixer, LOD'd and capped on Quest.
- **Gate**: Serre's 4 people visible on both sides, and a headset fps check.
- **Files**: `tmfile.classify` (kind `person`), `effects.py`, the people library.
- The animation choice fields (`1070.2`, `1070.4`) are not decoded. Decoding them needs a diff of two saves.

### 8. Water material (M, sonnet)

- **Change**: an `M_WS_Water` master (scrolling normals from `WaveSize`, `WaterColor` tint, depth fade off on
  mobile) and a viewer water shader.
- **Gate**: Serre's pool.
- **Files**: `materials.py`, `materials_features.py`.

### 9. Backdrop HDRI translation (L, opus) — owner's request, 2026-12-11. **Built** (uncommitted when written)

When the Twinmotion scene uses an HDRI or a backdrop image as its sky, WebShip uses that image instead of a preset.

**The settings (measured: the exact property names in Serre's image tracks, all on `Environment Resource`).**
- Mode and images: `mHDRIMode` (enum; 0 on Serre), `mSkyDomeHDRI`, `mBackdropHDRI` (references to a `1028` HDRI
  object; both empty on Serre, so the two imported HDRIs are not in use).
- Sky dome: `mSkyDomeAngle` (rotation), `mSkyDomeIntensity`, `mSecondarySkyDomeIntensity`,
  `mSkyLightSkydomeIntensityFactor`.
- Backdrop (ground-projected image): `mBackdropAngle`, `mBackdropIntensity`, `mSecondaryBackdropIntensity`,
  `mBackdropSize`, `mBackdropOrigin` (vector), `mBackdropHeightOffset`, `mBackdropProjectionOffset`,
  `mBackdropProjectionTilt`, `mBackdropLightingDistanceFactor`, `mBackdropWeatherToggle`,
  `mSkyLightBackdropIntensityFactor`.
- Sun matched to the image: `mHDRISunMatchingEnabled`, `mSunHDRIIntensityFactor`, `mSunHDRIColor`,
  `mSunHDRITemperature`, `mSunHDRIUseTemperature`, `mSunHDRISourceAngle`, `mSunHDRIRoughness`.
- No blur property was seen in the 217 tracks.
- Serre's values: every intensity 1.0, both angles 0, backdrop size 8000, projection offset 300, height offset -10.

**The payload (decoded, measured on Serre's `spiaggia_di_mondello_2k`, data blob `1F71009D...`).**
- The `1028` object's own block is `{2: {1: {2: {1: "Embedded:<sha1>"}}}}`, the `DataBlobs.hash` of its image. Serre
  has two `1028` objects with the same name and the same blob (imported twice).
- `TMDA` header, compressed flag 1, Oodle Kraken: 3,014,236 bytes stored decompress (`tmfile.blob_body`) to
  3,145,902 bytes, `00` + varint + a protobuf message. Not an `.hdr`, `.exr` or `.png` container: Twinmotion keeps
  only the GPU texture it built from the import.
- The message is `{1: {803: {...}}}`:
  - `1`: `{902: {1: 1024, 2: 1024, 3: 55, 4: 1, 5: 3145728, 6: <varint 3145728>, 7: <1,572,864 bytes>}}`. **A cube
    map in BC6H**: six faces of **512 x 512**, BC6H unsigned (16 bytes per 4 x 4 block, so 1 byte per texel:
    6 x 512 x 512 = 1,572,864, exactly the stored size), faces in UE's order +X, -X, +Y, -Y, +Z, -Z, blocks
    row-major within a face, one mip.
  - `7`: the same record with the sun's core removed: 61 bytes differ, all in face 3 (-Y) around texel (444, 105),
    where record 1 holds BC6H's maximum (65504) and record 7 holds 1. It is the sky to show behind a sun-matched
    directional light. WebShip extracts record 1 (the image as imported).
  - `2`: two fixed32 ints, 2048 x 1024: the source image's size.
  - `3`: a unit vector (0.534, -0.729, 0.428), doubles: the sun direction in UE world axes (Z up).
  - `4`: (0.975, 1.0, 0.910, 1.9e-5): the sun colour and a 4th value (a solid angle?). `5`: 3.8476 (also the
    environment's field 104). `6`: 0.572. `8`: (0.759, 0.914, 1.075, 1): an average colour (see the mean-colour
    check below: not reproduced exactly).
- Open: `1`/`2` say 1024, which is what UE's `ComputeLongLatCubemapExtents` gives a 2048-wide source, yet the faces
  are stored at 512. `5`/`6` (3,145,728) is twice the stored bytes; what it counts is not known. The decoder takes
  the face size from the stored bytes, so neither matters to it.

**The evidence for BC6H.**
- `PixelFormat.h` (UE 5.9): `PF_BC6H = 55`. UE stores it as `DXGI_FORMAT_BC6H_UF16`.
- The byte sizes rule out the other candidates: BC1 / BC7 / BC6H at 1024 x 1024 are 0.5-1 MiB, RGBA16F and R11G11B10
  are 8 and 4 MiB; 6 x 512 x 512 BC6H is exactly 1,572,864.
- The mode field of all 98,304 16-byte blocks: no reserved mode (`10011`, `10111`, `11011`, `11111`) occurs. Random
  or entropy-coded data (an Oodle Texture or Kraken layer) would hit one 1 time in 8. The 13 modes found, in the spec's numbering:
  1 (11,262 blocks), 2 (328), 3 (29,589), 4 (11,035), 5 (646), 6 (9,828), 7 (3,110), 8 (1,188), 9 (250), 10 (5),
  11 (2,988), 12 (12,249), 13 (15,826); 14 does not occur. The byte entropy (7.95 bits) is that of BC6H, whose
  index bits look random.
- Modes 12-14 also have synthetic blocks (`Tests/test_tm_hdri.py`, a one-subset packer), checked against Pillow the
  same way (8-bit, at most 1 off); mode 14 never occurs in Serre's sky, so that is its only independent check.
- An independent decoder agrees: Pillow 13's BC6H decoder (from a scratch install, not a WebShip dependency) and
  `tm_hdri.decode_bc6h` agree on 175,446 sampled texels to 1/255 at most (Pillow outputs 8 bits), and on all 16
  texels of one block of each of the 13 modes.
- Decoded as six 512 x 512 faces, the image is a coherent sky: +Z is the zenith (blue), -Z the sand, the four sides
  show the beach, the sea horizon, pines and the mountain; the 2:1 equirectangular rebuilt from it is the Poly Haven
  `spiaggia_di_mondello` view, seamless, with a straight horizon.
- **Sun check**: the brightest texel (on -Y, the only face where the records differ) lies **0.1 degree** from the
  stored direction through UE's face mapping. On the rebuilt `.hdr`, `Tools/hdri_sun.py` (independent code) finds
  the sun at u 0.6008, v 0.3589 (elevation 25.4, sun yaw 126.3); the stored direction gives u 0.6007, v 0.3594
  (elevation 25.3, yaw 126.2): **0.2 degree** apart.
- **Mean-colour check (not exact)**: the stored `8` is (0.759, 0.914, 1.075). The closest of the averages tried is
  the plain mean of the upper half of the rebuilt equirectangular: (0.784, 0.917, 1.103) at 1024 x 512, (0.719,
  0.846, 1.052) at 2048 x 1024, so within 2-8 % per channel. About 70 % of that mean is the sun, which BC6H clips
  at 65504 and the resampling spreads, so the number moves with the resolution. Full-sphere, solid-angle or
  cosine-weighted means, and every mean of record 7, are much further off (0.25-0.95). How Twinmotion computes `8`
  is not known; the sun direction, the picture and Pillow are the proof of the layout.

**Built.**
- `webship/tm_hdri.py` (pure Python, no numpy: the engine Python has none). A BC6H decoder (all 14 modes, the
  D3D11 tables written out as the spec lists them), UE's own cube <-> long-lat mapping
  (`TextureCompressorModule.cpp`: `u = (1 + atan2(X, -Y) / pi) / 2`, `v = acos(Z) / pi`, the face table of
  `TransformSideToWorldSpace`), a bilinear rebuild of the equirectangular at the source size, and a Radiance `.hdr`
  writer (RLE scanlines). About 6 s for Serre's sky. The output size is the payload's 2 : 1 source size when sane
  (positive, at most 16 M pixels), else 4 x 2 face widths; any failure (a malformed setting, a locked file) becomes the
  record's reason, never a failed step.
- `tmfile.inventory` adds `hdri_objects` (guid, name, `Embedded:` reference), and a reference value now carries the
  referenced guid next to its name (two HDRIs can share a name).
- `tm_hdri.record`, called by `tm_intake.py` and by `tm_survey.py --project` (both rewrite the inventory summary),
  writes intake `"twinmotion"."inventory"."hdri"`: `{mode, kind, name, angle_deg, intensity, extracted, reason,
  images}` (+ `backdrop` settings and a `note` for a backdrop). When the image is the sky it writes
  `<project>/WebShip/hdri/<name>.hdr` and `<name>.json` (the `Tools/hdri_sun.py` keys `u`, `v`, `elevation`,
  `azimuth`, `sun_yaw`, `sun_pitch`, `size`, from the stored sun direction, plus the measured brightest texel, the
  sun colour, the average colour and the settings).
- Intake `"lighting"` gets `{"hdri": <that .hdr>, "hdri_exposure", "twinmotion_sky_angle_deg", "hdri_sun_matching",
  "hdri_source": "twinmotion"}`, unless the user chose a sky: a `"preset"`, or an `"hdri"` WebShip did not write. A
  re-run replaces its own sky, and removes it when the scene stops using its HDRI. Applying a preset (or a lighting
  scenario's preset sky) drops these keys. The angle has its own key so that `"hdri_rotation_deg"` stays the user's
  override.
  - `"hdri"` is stored relative to the project folder (`WebShip/hdri/<name>.hdr`), so a moved project keeps its sky:
    `hdri.resolve_hdr` reads a relative `"hdri"` as the project's own file when it exists there, else as a preset's
    file name in `Templates/HDRI`.
  - `"hdri_exposure"` and `"hdri_sun_matching"` can be tuned by hand: a re-run writes them only while absent or still
    equal to what WebShip wrote last time (remembered in `"twinmotion_auto"`), so a hand-tuned exposure survives.
- **Dynamic exteriors** get the Twinmotion sky too (`lighting.hdri_applies`): the dome, the sky light cubemap, the sun
  aim and the exposure need no bake; only the Lightmass Portals are bake-only (off on that path). It runs before
  `_make_dynamic`, so a sky light it adds is made Movable. Since the panel's Lighting card any configured HDRI (a preset's, a custom file) is applied there too; no `hdri` key is still the engine sky.
- **The sun**: with Twinmotion's sun matching on (`mHDRISunMatchingEnabled`, on in Serre), `sun.resolve` returns
  `"sun_source": "twinmotion_hdri"` and does not aim the sun at the `.tm` date: `hdri.apply` aims it at the image's
  stored sun, turned with the sky, as Twinmotion shows it. With matching off, the date's sun (items 1) aims it.
- **Exposure mapping**: `hdri_exposure = 1.5 + log2(intensity)` (clamped to -4..8 EV). 1.5 is the "day" preset's
  starting point, tuned on Serre; Twinmotion's sky intensity multiplies the sky's radiance, and +1 EV doubles what
  the camera sees. A starting point, like the presets' values.
- **Rotation, one mechanism** (shared with item 1). `hdri.rotation_for` decides the turn, in this order: a hand-set
  `"hdri_rotation_deg"`; the Twinmotion sky's angle, while the extracted Twinmotion HDRI is the sky
  (`lighting.sky_turn_args` passes it only then), as `turn = -angle`; the sun-alignment turn
  (`sun.hdri_rotation`, from the HDRI's sidecar, which the extraction writes with the same keys as a preset's);
  else 0. Positive = the sky's sun moves to a larger UE yaw.
  - The dome: the `Rotation` parameter = turn, lookup at the view direction turned by -turn,
    `(x c + y s, -x s + y c, z)`. The HDRI-aimed suns: `sun_yaw + turn`.
  - The sky light: `source_cubemap_angle = -turn`. UE's `CopyCubemapToCubeFaceColorPS`
    (`ReflectionEnvironmentShaders.usf`) samples the source at `(x cos a - y sin a, x sin a + y cos a, z)`, which moves
    the sky to a SMALLER yaw. Before the merge the sky light got `+turn` and so turned against the dome and the sun.
  - The Twinmotion angle's sense and unit are **assumed**: degrees, in the sky light's sense (hence `-angle`). This
    stays unmeasured until a scene authored with a non-zero angle exists.
  - A sun aimed by hand (`"sun_rotation"`, `sun_source` `user`) outranks the Twinmotion angle: the sky follows that sun
    (the sun-alignment turn), so the visible sun disc and the light agree.
  - The merged graph was built and compiled headless (`-AllowCommandletRendering`) with no compile failure and
    `Rotation` read back. `build_dome_material` also fails on a logged compile failure, or when `Rotation` does not
    read back, and every ComponentMask channel is set explicitly (a new mask starts as R + G: that broke the compile
    once).
- **Viewer**: one rule. With a sun, the sky is turned to it (`sun_uv`, item 1's path; the sun carries the turn).
  Without one, the background is turned by `90 deg - sky.rotation_deg` (three's long-lat lookup is UE's turned a
  quarter, and a larger UE yaw is a smaller three yaw); with both, the console logs it when they differ by more than
  2 degrees.
- **Backdrop**: the Twinmotion image is used as a sky dome; its ground projection (`mBackdropSize`, `mBackdropOrigin`,
  `mBackdropHeightOffset`, `mBackdropProjectionOffset`, `mBackdropProjectionTilt`) is recorded but **not
  reproduced**, in Unreal or on the web.
- **The automatic backdrop (2026-12-12, owner's decisions)**: a scene with NO HDRI (none extracted, none chosen, not
  `"sky": "engine"`) gets a ground-projected backdrop by itself, `webship/backdrop.py` (pure, `Tests/test_backdrop.py`)
  + `hdri.apply(backdrop=...)`. Precedence: the owner's choice > the Twinmotion HDRI > the automatic backdrop > the engine
  sky. Intake `"lighting"` records `"hdri_source": "auto"`, `"hdri_auto"` and `"backdrop": {center, radius, ground_z,
  projection_height, why, auto}`; each of the four values can be overridden there.
  - **Not UE's HDRIBackdrop actor.** The plugin is there (`Engine/Plugins/Runtime/HDRIBackdrop`, not Experimental; an
    Editor module + a Blueprint, prebuilt, so a Blueprint-only project could enable it as WebShip enables
    NiagaraToolsets), but the Blueprint brings its own sky light component (a second sky light, which the pipeline's
    `_actors(world, SkyLight)` would not even find), and `lights_export`, `light_layers`, `hdri.remove` and the
    Lightmass rules all key on the `WS_HDRISky` StaticMeshActor and its material's `HDRI` / `Intensity` / `Rotation`.
    So the same dome actor gets an equivalent material, `M_WS_HDRIBackdrop`, and the one `WS_SkyLight` keeps the cube.
  - **The projection** (camera-relative, so no large-world-coordinate math): the dome is a sphere centred on the main
    building at the ground plane `GroundZ`; a view ray that reaches that plane before the sphere samples the cube at
    `G - P` (G its ground point, P = `ProjectionCenter`, the projection height above the ground), else at `W - P` (the
    sphere point). The two meet at the plane's rim: no seam, and no dome edge to see from inside. The bundled skies are
    Poly Haven "puresky" images whose lower half is a blurred mirror of the sky: under P's horizon the colour is
    desaturated (`GroundDesaturation` 0.8) and warmed (`GroundTint`), faded in over about a degree.
  - **Heights**: the ground is the building's base (10th percentile of its meshes' bottoms) or a viewpoint floor just
    above it; the projection height is the weighted median of where people stand (the player start twice, each tour
    camera as a visitor standing on the floor under it: the camera's own height is the photographer's), clamped to
    1.5 m .. the building's top + 1.65 m. Seen from height h, the dome's horizon sits (projection height - h) / radius
    off eye level: hundredths of a degree for a 1 km dome, so it stays level from every floor; the height sets the
    ground's scale (from the projection centre the image is the photograph as taken).
  - **Measured** (scratch copies, 2026-12-12, headless lighting step + SceneCapture renders): SUITE_1 (interior
    apartment, no player start in the map): the apartment (448 meshes, 8.3 x 9.8 x 2.8 m), ground 0, 1.7 m, 1 km
    radius (Twinmotion's flat 4 km `Starting_Ground` no longer sizes it); Engine sky by name removes it (sky sphere
    back, the sky light captures the scene) and the next automatic run puts it back; a hand-set `projection_height` 3.0
    is kept. Desert (a landscape, no building, 11 cameras): centred on the 12 viewpoints, ground 0.00 m, 1.65 m, 3.46 km
    (the background mountains, 3 km out, stay inside). Serre (preset removed in the copy; four test cameras added on its
    upper slabs): the greenhouse, not its 80 m rock plinth (26.1 m high above its base), ground 80.07 m, the five
    Twinmotion cameras 75 m below left out (no floor), projection height 11.06 m (the start twice at 1.65 m, one camera
    at 11.06, three at 15.62: the weighted median), 1.29 km. Horizon at eye level from 1.65, 11 and 15.6 m, no dome
    edge; a second run changes nothing. The first Serre renders showed the mirrored clouds of the "puresky" lower half
    as streaks radiating from the projection centre: the ground now reads the cube 6 mips down (smooth).
  - **Web**: the viewer gets the same image as `sky.hdr` (`lights_export._sky_dome` reads the dome's material, which
    keeps the `HDRI` / `Intensity` / `Rotation` parameters) and shows it as an infinite background with the untinted
    lower half. **Follow-up (not done)**: three's `GroundedSkybox` (examples/jsm/objects) with `lights.json` carrying the
    projection height, radius and ground tint would match Unreal.

**Not verified (no scene uses its HDRI).**
- What `mHDRIMode`'s values mean: 1 = sky dome, 2 = backdrop is a guess; another value falls back to whichever
  image reference is set.
- The sense and unit of `mSkyDomeAngle` / `mBackdropAngle`: read as degrees with the sky light's sense. Twinmotion is
  a UE application, but nothing measured confirms it.
- Rendering: dome and sky light rotate by the same formula, but no rendered frame compared them.
- **Gate still open**: make a Twinmotion scene that uses an HDRI as its sky (and one with an angle), export it, and
  check that the lighting step uses it, turned as in Twinmotion.

**Proof run (Serre, from a scratch copy of the `.tm`).** `record` gives `{mode 0, reason "not used as the sky
(mHDRIMode 0)", extracted null}` and leaves the lighting alone. Forced, `extract` writes a 2048 x 1024 `.hdr`
(4.8 MB) in 6 s; sun check 0.1 degree.

**Files**: `webship/tm_hdri.py` (new), `webship/tmfile.py`, `webship/hdri.py`, `webship/lighting.py`,
`webship/lighting_presets.py`, `webship/sun.py` (the `twinmotion_hdri` source), `webship/fidelity.py` (wording), `Tools/tm_intake.py`,
`Tools/tm_survey.py`, `Tools/three/viewer/main.js`, `Tests/test_tm_hdri.py` (synthetic `.tm`: a BC6H mode-11
encoder, an 8 x 4 gradient round trip, one real block per mode, a six-face cube with a sun, the intake rules).

**Later**:

- vegetation wind in UE (WPO);
- season tint;
- triplanar;
- emissive animation;
- sounds (positional audio);
- videos and panoramas (decode `1054`/`1011` from a two-save diff).

## Files (first rung)

| | Files |
| --- | --- |
| New | `webship/fidelity.py` (the XML survey, `lost_issues`), `Tools/tm_survey.py` (CLI, `--project`), `Tests/test_tm_survey.py`, this page |
| Changed | `webship/tmfile.py` (blob decoding, Oodle, `inventory`, `inventory_summary`), `webship/check.py` (`tm_path` / `tm_inventory`, `tm-lost-*`), `Tools/tm_intake.py` (`twinmotion.inventory`, `check.tm_lost`), `Tools/tm-step.ps1` (`survey` runs `tm_survey.py` first), `Docs/USER_GUIDE.md` (survey row) |

## Not decoded (open)

- **The scene environment's own fields**, beyond 4 (coordinates) and 5 (date). The values match the media tracks, so
  the named track values are used.
- **The animated people's animation choice**: `1070` fields 2 and 4 (2 and 65362 on Derek).
- **Unnamed media**: `1054` (7 objects, resolution 1920 × 1080), `1097` (object lists), `1011` (viewpoints:
  position + yaw) and `1118`-`1120`, `1128`, `1162`, `1802`, `1808`.
- **Binary archives**: the `F8 0D 59 00` bodies (grass instances, already in the export as HISMs) and most `TMDA` data
  payloads (meshes, textures). The HDRI payload is decoded (plan item 9: a BC6H cube map); its records' fields
  `5`/`6`, and payload fields `4`-`6` and `8`, are only partly understood.
- **Per-instance particle sliders**: still unread (the particle note says the same).
- **Scenes Serre lacks**: phasing, section cuts, notes, measurements, vehicles and paths are not present on Serre, so
  their classes are unknown.
