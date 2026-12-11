# Twinmotion fidelity: what the Datasmith route loses, and how WebShip gets it back

Status: **survey and first rung done 2026-12-11** (uncommitted when written). The survey is `Tools/tm_survey.py`,
run by `tm-step.ps1 -Step survey`. `tm_intake.py` records the `.tm` inventory in `intake.json`
(`"twinmotion"."inventory"`). `check.py` lists one `tm-lost-<feature>` info issue per lost feature. Nothing below
the ranked plan is built yet.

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
| HDRI sky / backdrop image | .tm (`1028` + its `TMDA` data blob, about 3 MB; the `mHDRIMode` / `mSkyDomeHDRI` / `mBackdrop*` tracks) | own HDRI presets (`hdri.py`) | the authored sky | same | Plan item 9: extract the embedded image and feed it to `hdri.py` and `lights.json` | L | high (when used; unused on Serre) | measured (presence, payload layout), guess (pixel format) |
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
    degrees) and the sky light (`source_cubemap_angle`) by the same number, so the HDRI's sun azimuth meets WS_Sun's. The
    number is `sun.hdri_rotation(sun yaw, the HDRI's sidecar azimuth)`; `"hdri_rotation_deg"` in intake `"lighting"` sets
    it by hand (and is the key plan item 9's extracted HDRIs use). The applied turn is written to
    `"hdri_rotation_applied"` (output only). Elevation cannot be turned: the report logs the gap between the HDRI's sun
    and the real one. `lights.json` `"sky"."rotation_deg"` carries the turn for reference; the viewer still aligns the sky
    by `sun_uv` and the sun's direction, which gives the same answer. The sign of the cubemap angle in the editor is
    unchecked: confirm the visible sun sits under the sun's shadows.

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

### 9. Backdrop HDRI translation (L, opus) — owner's request, 2026-12-11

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

**The payload (measured on Serre's `spiaggia_di_mondello_2k`, data blob `1F71009D...`, 3,014,236 bytes stored).**
- `TMDA` header, compressed flag 1, Oodle Kraken: it decompresses (`tmfile.blob_body`) to 3,145,902 bytes, `00` +
  varint + a protobuf message. It is **not** an `.hdr`, `.exr` or `.png` container: no `#?RADIANCE`, EXR or PNG
  magic anywhere in it.
- The message is `{1: {803: {...}}}`:
  - `1` and `7`: two texture records `{902: {1: 1024, 2: 1024, 3: 55, 4: 1, 5: 3145728, 6: <varint 3145728>, 7:
    <1,572,864 bytes>}}`: 1024 × 1024, pixel format 55, one mip. In UE 5.x's `EPixelFormat` ordering 55 is
    `PF_BC6H` (guess until decoded).
    - Open: the declared size (3,145,728 bytes = 3 bytes per pixel) and the stored bytes (1,572,864) disagree with
      plain BC6H (1 byte per pixel = 1,048,576). Either a second compression layer (Oodle Texture, whose
      `oo2tex` DLLs ship with Twinmotion) or another layout. A square 1024² texture for a 2:1 source also suggests a
      remapped projection (octahedral or a cube unfold), not the equirectangular original.
  - `2`: two fixed32 ints, 2048 × 1024: the source image's size (a 2k equirectangular).
  - `3`: a unit vector (0.534, -0.729, 0.428): the sun direction found in the image (what `mHDRISunMatchingEnabled`
    uses).
  - `4`: a colour (sun colour, guess); `5`: 3.8476 (the same value as the environment's field 104); `6`: 0.572;
    `8`: an average colour (0.76, 0.91, 1.07, 1).
- So the original 2048 × 1024 file is not stored, only a GPU-ready derivative. The plan reconstructs an
  equirectangular image from it.

**Change.**
- `tmfile.hdri_payload(tm, name)`: find the `1028` object, follow its `Embedded:<sha1>` reference to `DataBlobs`,
  decode the texture record (BC6H decode in pure Python or via an optional decoder, after settling the layout
  question above), remap to equirectangular 2:1 if the stored projection is not, write
  `<Project>/WebShip/hdri/<name>.hdr`.
- Lighting: when the tracks say the sky uses an HDRI (`mHDRIMode` / a non-empty `mSkyDomeHDRI` or
  `mBackdropHDRI`), set intake `"lighting": {"hdri": <that file>, "hdri_exposure": <from mSkyDomeIntensity and
  the exposure tracks>}`. The rotation (`mSkyDomeAngle` or `mBackdropAngle`) goes into the dome and the sky-light
  rotation in `hdri.py`. The sun comes from field `3` (or from `Tools/hdri_sun.py` on the extracted file, as today).
  `lights.json` carries the sky to the viewer exactly as for a preset.
- The backdrop's ground projection (`mBackdropSize`, `mBackdropOrigin`, `mBackdropHeightOffset`, ...) maps to UE's
  HDRI Backdrop parameters; the viewer has no ground projection today (open).

**Gate.**
- Serre's embedded image extracts to a readable 2k equirectangular `.hdr` named `spiaggia_di_mondello_2k`, whose
  brightest region agrees with field `3`'s sun direction.
- On a scene that uses its HDRI as the sky (none of the three exports does: make one in Twinmotion), the lighting
  step uses it instead of the preset, rotated as in Twinmotion.

**Files**: `tmfile.py` (payload), `hdri.py`, `lighting.py`, `lights_export.py`, a pure test with a synthetic payload.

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
  payloads (meshes, textures). The HDRI payload's container is decoded (plan item 9); its pixel data is not.
- **Per-instance particle sliders**: still unread (the particle note says the same).
- **Scenes Serre lacks**: phasing, section cuts, notes, measurements, vehicles and paths are not present on Serre, so
  their classes are unknown.
