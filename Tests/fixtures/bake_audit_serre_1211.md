# Bake audit: /Game/Maps/Serre_GRP01

2026-12-11 14:48

0 components to keep out of the bake (0.0 M lightmap texels); 8.4 M texels stay baked. 13 s.

Findings: 0 fail, 43 warn, 55 info.

## Broken lightmap UVs: 28 (Force volumetric lightmap (fallback), information)

| Actor | Mesh | Rule | Why | Lightmap texels | Action |
| --- | --- | --- | --- | --- | --- |
| Kids_Game_S25 | Kids_Game_S25 | uv-overlap (warn) | lightmap UVs overlap 66%; regenerating the lightmap UVs left them collapsed or overlapping (PatchBuilder 64 patches then PatchBuilder 32 patches then xatlas, packed for 64): their charts cannot fit a lightmap at 64: lit by the volumetric lightmap | 4,096 | Force volumetric lightmap (fallback) |
| Cabinet_028 | Cabinet_028 | uv-islands-tiny (warn) | 48% of the surface in 221 of 227 UV islands under 2 x 2 texels at 32: they bleed or bake black (its lightmap size is the density rule's) (x 2 components) | 1,024 | information |
| DishCabinet01Washer | DishCabinet01Washer | uv-islands-tiny (warn) | 85% of the surface in 207 of 209 UV islands under 2 x 2 texels at 32: they bleed or bake black (its lightmap size is the density rule's) | 1,024 | information |
| Book03 | Book03 | uv-overlap (warn) | lightmap UVs overlap 100%; regenerating the lightmap UVs left them collapsed or overlapping (PatchBuilder 16 patches then PatchBuilder 8 patches then xatlas, packed for 32): their charts cannot fit a lightmap at 32: lit by the volumetric lightmap | 1,024 | Force volumetric lightmap (fallback) |

## Lightmap UV layout: 65 (information)

| Actor | Mesh | Rule | Why | Lightmap texels | Action |
| --- | --- | --- | --- | --- | --- |
| Triangle_Net_01 | Triangle_Net_01 | uv-utilisation (info) | lightmap UVs use 11% of the map | 4,096 | information |
| Triangle_Net_01 | Triangle_Net_01 | uv-stretch (info) | uneven lightmap texel density (P90 / P10 8.0) | 4,096 | information |
| Kitchen_Trolley_MHP | Kitchen_Trolley_MHP | uv-utilisation (info) | lightmap UVs use 5% of the map | 1,024 | information |

## Fix in the source

Nothing.

