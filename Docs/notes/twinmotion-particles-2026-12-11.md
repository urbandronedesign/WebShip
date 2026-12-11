# Twinmotion particles: what the export keeps (spike F1-0, 2026-12-11)

Question: when Twinmotion 2025.2 exports to Datasmith, what is left of a particle effect, and can WebShip rebuild it
(Niagara in Unreal, three.js in the WebXR viewer)? Data: three real exports (Serre_GRP01, SUITE_1, Desert), the
Serre project's `.tm`, and Twinmotion 2025.2's installed content pak (read-only).

## Findings in one page

1. **A particle effect exports as an empty `Actor`**: a label, a transform (scale included), a
   `Twinmotion.ResourceID.<guid>` tag, no mesh, no material, no parameters. Nothing else survives.
2. **The `.tm` CAN name the library item behind a ResourceID.** The tag's GUID is the object GUID in the `.tm`
   (`ObjectBlobs.guid`, same 32 hex digits, stored as a hyphenated lowercase UUID, plain byte order, no swapping). The blob
   (a `TMBL` header then protobuf-like fields) holds the asset path and the display name.
3. **Not every anchor is a particle.** In Serre, `Fountain_A`, `Calm_Forest_A` and `Far_talking_crowd` (x2) are
   **sound emitters** (`/Game/Artifact/LibraryCloud/Sounds/Nature/SW_FountainA_Cue`, `.../SW_CalmForestA_Cue`,
   `.../Sounds/People/SW_FarTalkingCrowd_Cue`). Only `Waterfall` (x2) is a particle system
   (`/Game/Library/Particles/Waterfall01/NS_WaterFall01`). The brief assumed Fountain_A was a particle; it is an audio anchor.
4. **`flame_1` in SUITE_1 is not a Twinmotion effect.** SUITE_1 has no `.tm` (SketchUp-origin scene; its
   `intake.json` has no `.tm` path). The flame is a 34.8 x 0.3 x 22.4 cm static mesh in a group (`Component_306`),
   with a plain translucent material (`M_StdTranslucentNEW`, tint white, alpha 0) and no texture, so it is a SketchUp
   component. The colour of the card carries no information.
5. **Rain and snow are not objects.** They are Twinmotion weather settings: no actor in any of the three exports.
   Where the `.tm` stores them is not established (the project-info blob is compressed or encoded, and a string
   scan of the object blobs finds nothing usable).

## The .tm file

SQLite 3 (`tmfile.py` already reads `ProjectInfo`). Tables: `ProjectInfo`, `ObjectBlobs(guid, part, data)` (5952 objects
in Serre), `DataBlobs`, `ObjectToObjectDependencies`, `ObjectToDataDependencies`, `Content` (cooked `.uasset`
files, uncompressed). Each object blob starts `TMBL`, then fields. Readable without a schema:

- UE asset paths as plain ASCII (`/Game/...`), found with a `/Game/[ -~]+` scan;
- the object's display name: the field with tag byte `0x22` (`"`) and a one-byte length, e.g. `"\x0aFountain A`;
- the object GUID itself (16 raw bytes after tag `0x0a 0x10`), so a blob is self-identifying.

Evidence (Serre): ResourceID `9C48F3D5...F5FE` (`Fountain_A`) -> blob `9c48f3d5-4430-8bd0-1667-13bbeaeff5fe`, 558 bytes,
asset `.../Sounds/Nature/SW_FountainA_Cue_ABFC73F207662765.SW_FountainA_Cue`, name `Fountain A`.
ResourceID `1BE23705...` and `2C24699B...` (`Waterfall`) -> blobs naming `/Game/Library/Particles/Waterfall01/NS_WaterFall01`,
name `Waterfall`. Label rule: display name with spaces replaced by `_` (`Far talking crowd` -> `Far_talking_crowd`).

What the `.tm` does NOT give us (not decoded in this spike): the per-instance parameters (colour, rate, wind, size
sliders). The blob has a transform (doubles) and flags, and the effect's own settings are probably inside the field
blocks after the transform, but they were not mapped; the only variable seen is scale. Decoding them needs a diff of
two saves with one slider changed. Not attempted.

Consequence for `tm_intake.py`: for a project with a `.tm`, resolve each empty-Actor ResourceID to its blob, read the
asset path, and classify by path (`/Game/Library/Particles/<Folder>/` = particle, `.../Sounds/` = audio). That is
**verified** classification and removes the label guesswork. The label catalogue is the fallback (no `.tm`, e.g. SUITE_1).

## What Twinmotion 2025.2's particle library contains

From the installed content pak (`Twinmotion-WindowsCookedEditor.pak`, path index scan; names are exact folder names
under `Library/Particles/`, item display names inside are not all recoverable because the pak index is
prefix-compressed):

| Folder | Contents seen | Catalogue type |
|---|---|---|
| `Fire01`, `Fire02` | NS + sub-emitters Smoke, SparksUp, Distortion | fire |
| `Fire_CandleFlame` | candle flame (mesh + material + textures) | candle |
| `Fire_Ethanol` | ethanol burner flame (front/side/top flame textures) | fire |
| `Fire_IndoorWood` | fireplace fire + embers (3 textures) | fire |
| `Smoke01` | NS plus Red, Green, Blue, Yellow coloured variants | smoke |
| `SmokeStatic` | looping static smoke material | smoke |
| `Steam` | `NS_ChimneySmoke`, `NS_Smoke`, flipbook loops | smoke / steam |
| `WaterJet` | 3 jets (BP_01..03) with Drops and Mist emitters | water_jet |
| `AnimatedWaterJet` | 3 animated jets (BP_01..03) | water_jet |
| `Waterfall01` | `NS_WaterFall01` | waterfall |
| `ShowerWater01` | shower, large droplets | water_jet |
| `DrippingWater01` | drips + splash disc/mesh | water_jet |
| `Fog01`, `Fog02` | NS + emitters | fog |
| `FogCards` | 17 fog cards (6 large, 9 medium, round, square) | fog |
| `GroundFog` | mist, looping ground fog | fog |
| `Confetti` | 16 coloured/themed Blueprints (Aces .. Valentine), Streamer, Smoke plume | none (party effect, not catalogued) |

Not in the pak: rain, snow, falling leaves, dust (no `Library/Particles` folder; weather lives under
`Game/Twinmotion/Weather`, which only has a height-capture helper). The sounds (Fountain A, Calm Forest A, Far talking
crowd) come from the cloud library (`LibraryCloud/Sounds`), downloaded on demand, and are not in the pak. The user's
local cloud-library cache (`Library/*.tml`, JSON) lists only items the user downloaded (materials, props); it has no
particle entries.

Public documentation: Twinmotion 2025.2 Release Notes
(https://dev.epicgames.com/documentation/en-us/twinmotion/twinmotion-2025-2-release-notes) confirm the VFX category
(17 fog cards with colour/scale/wind controls, confetti fixes). The 2026.1 preview notes
(https://dev.epicgames.com/documentation/twinmotion/twinmotion-2026-1-preview-release-notes) say the Library > Objects
> VFX particle systems (fire, fog, smoke, water jet) are completely revamped with new parameters; so 2026.1 projects
will differ from what is listed here. The Twinmotion documentation pages for the Particles library (JavaScript-rendered)
could not be fetched in this spike; the folder list above is from the install, not from that page.

## What parameters survive an export

| Parameter | Survives? | Where |
|---|---|---|
| Position, rotation | yes | `Actor/Transform` (cm, Unreal axes) |
| Size | partly | `Transform` scale; every anchor seen (Waterfall x2, Fountain_A) has scale 1.0, so whether a user resize reaches the scale is not verified |
| Effect kind | label only | label = display name; exact item via the `.tm` |
| Colour, rate, wind, intensity | no | not in the Datasmith; unread in the `.tm` |
| Parent group, layer | yes | `TXT_Layer_Default` for all |
| Card material colour | no value | the flame card in SUITE_1 is translucent white, alpha 0 |

So defaults come from the catalogue (`Plugins/WebShip/Templates/Particles/catalog.json`), keyed on kind, sized by the
anchor scale, with the project's intake able to override per label.

## Doubts

- The brief said Fountain_A is a particle anchor; it is audio. Its catalogue entry is kept (the test requires it) with a
  note: the viewer should play the sound and draw a jet only when a water-jet anchor sits next to it.
- Only two labels are **verified** (`Waterfall`, `Fountain_A`); every other label pattern is derived from folder names and
  the "spaces -> underscores" rule, never seen in an export. The three exports contain no fire, smoke, steam, fog,
  candle or water-jet anchor.
- The anchor labels may collide with user names (two `Waterfall` labels both exist; a user could rename any anchor).
  With a `.tm`, classify by asset path, not by label.
- SUITE_1's `flame_1` is a SketchUp card; the catalogue's `fire_card` entry (35 x 22 cm) matches it but is a guess about
  how often such cards occur.
- Per-instance parameters in the `.tm` were not decoded.
