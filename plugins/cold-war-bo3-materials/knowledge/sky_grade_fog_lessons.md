# Colour grade, fog and bloom: what we know (EXPERIMENTAL, off in exports)

Status 2026-12-01: decoded far enough to try on Nuketown by hand, but NOT verified in game. Exports leave all of it out unless asked for:
`--experimental grade` (it is not part of `all`). Nuketown has it applied by hand: see "Nuketown, by hand" below.

Detailed reports (kept with the project notes, not shipped): `lut_fog_research.md`, `fog_lut_report.md`, `grade_bloom_report.md`.
Code: `cwbo3/grade.py` (LUT, fog), `cwbo3/lvi.py` (BO3 .lvi read/write), `cwbo3/sky.py` (`want_grade`), the installer's sky block in `package.py`.

## Black Ops 3 side (verified on the BO3 install)

### lutmaterial (worldspawn, GRADING)
- An ENUM in `bin\t7.def.json`: the stock `luts_t7_*` LUTs, any LUT pack's names, and `__customlut01__`..`__customlut16__`.
- Any other name shows as `luts_t7_default` in Radiant.
- A LUT material is `materialType create_lut2dv`, category `Filters`.
  - The picture goes in `colorMap14`, with `texTile14 no tile` and `filterColor14 linear (mip linear)`.
  - Treyarch's source: `texture_assets\luts.gdt` (`luts_t7_default`, `luts_t7_zm_factory`).
- The picture is 1024x1024, 32x32x32 LUT tiles, one LUT per row of 32 tiles. The rows are what the grade volume's `lut_index` picks (inferred).
- A LUT pack (the user's: `source_data\_midgetblaster\radiant_luts.gdt`) defines all 16 custom slots. Their pictures are `texture_assets\_midgetblaster\luts\_custom_\customNN.tif` (identical placeholders): a map's LUT goes INTO a slot's picture.
- Never define a second `__customlutNN__`: gdtdb reports a duplicate.

### vbloom / vcolor (worldspawn, GRADING)
- ENUMS in `t7.def.json`, limited to the 24 stock grades plus `none`.
- Each names `share\raw\grades\<name>.lvi`. Stock BO3 has NO `none.lvi`, so `none` fails to link: `could not open 'grades/none.lvi'`.
  - 2026-12-01: we wrote `none.lvi` = identity colour + zero bloom weights, so `none` now means "no grade".
- `.lvi` format (`cwbo3/lvi.py`, the walk reproduces all 26 stock files):
  - "LV20" header, size, saved path at 0x11D, then `<TAG>\0` + u32 length chunks.
  - **COLORGPU** (60 floats, verified from Radiant's `tonemap_lut` shader reflection): `vLumaM`, `vRangeM/A`, shadow/mid/highlight 3x4 matrices, `vMixR/G/B`. Applied AFTER the LUT. Identity = `lvi.IDENTITY_COLOR`.
  - **BLOOMGPU** (72 floats):
    - Verified: `vRGB1..5` / `vLUM1..5` level weights (0 = no bloom), five levels rows, `vMx`.
    - Inferred: the levels-row order and the `.w` values.
- To use a non-stock grade, either add its name to the two enum lists in `t7.def.json` (a BO3 tool file: Steam's "verify" reverts it), or use a `pbg_box` (grade volume): its `bloom_lvi` / `color_lvi` take any file in `share\raw\grades`.

### Fog
- NOT in the ssi. It is its own `fog` asset (`source_data\fog.gdt`, `deffiles\fog.awi`: 44 fields, e.g. `basedist`, `baseheight`, `halfdist`, `halfheight`, `fogopacity`, `fogcolor`, `fogintensity` <= 8192, `sunfog*`).
- Treyarch (mp_combine, zm_giant) keeps worldspawn `fsi "default"` and places fog with `volume_worldfog` brushes (material `fog`) in the light prefab.
  - Per lighting state: `fsi_1..4`, `LIGHTSTATE_n`, `BANK_n`, `ENABLE_SUN_FOG 1`, `AUTO_PRIORITY 1`, `fogtime`.
  - `spawnflags`: zm_giant 14851 for states 1 and 2; mp_combine 6663.
- mp_combine fog `mp_sector_atmospheric`: basedist 500, halfdist 7500, halfheight 2048, opacity 0.75, intensity 1024, sunfog intensity 1200.
- `volume_litfog` is volumetric fog; `volume_worldfogmodifier` also exists.

## Cold War side

- **LUT (decoded):** the worldspawn names it (Nuketown `lutmaterial lut_mp_nuketown6`). The picture `i_lut_mp_nuketown6` is in the map's own zone: 1024x1024, 10 bits per channel, the SAME 32^3-per-row layout as BO3. Its identity row matches BO3's `lut_curve.tif` within 1/255.
  - Nuketown uses rows 1-3; row 4 is identity.
  - NOT decoded: which row each lighting state shows (row 1 is used).
  - Copying it slot for slot works.
- **Fog (read, UNVERIFIED):** the same constants as BO3's shaders, from the zone's `lighting` asset per lighting-state block, at +0x790..+0x7B4.
  - Mapping used: p790 basedist, p794 baseheight, p798 halfdist, p79c halfheight, p7a4-p79c sky offset, p7a8 opacity, colour x brightness = colour and intensity.
  - Nuketown state 1's intensity is 11,402: CLAMPED to 8,192.
  - Sun fog intensity came out as 1 (Treyarch uses 1,200): suspect.
- **Bloom / colour grade (NOT found):** the lighting blocks (+0x6E8..+0x77C, +0x7B8..+0x823 undecoded), `klf` (a packed node graph, one per lighting state by GUID, probably the SDR trim) and `postfxbundle` hold no bloom-like set. `fxgrade` / `sdr_trim` do not exist as assets.
  - Cold War's colour grade IS its LUT, so the right vcolor is identity (`none` with our `none.lvi`).
- Cold War's tone curve differs from BO3's fixed filmic curve: no grade file can change that.

## Nuketown, by hand (2026-12-01)
- `__customlut16__` = Cold War's LUT, in the pack's `custom16.tif`. The placeholder was backed up beside it.
- Fog: `_prefabs/cold_war/mp_nuketown_cw/lights/mp_nuketown_cw_fog.map`, a `volume_worldfog` with `fsi_1` / `fsi_2` = `cw_mp_nuketown_cw_fog_state1/2` (in `mp_nuketown_cw_cw_sky.gdt`). Worldspawn `fsi "default"`.
- vbloom / vcolor `none` (with `share\raw\grades\none.lvi`). `cw_mp_nuketown_cw.lvi` exists (identity colour + mp_havoc bloom) but is not used.

## To do before turning it on in exports
1. Compare in game against Cold War: the LUT row per lighting state, and the fog numbers (sun fog, intensity units).
2. The installer: put the LUT into a free LUT-pack slot (or ship our own slot names), write the fog `volume_worldfog` instead of worldspawn `fsi`, and ship `none.lvi`.
3. Decode Cold War's bloom (klf graph) before writing any vbloom.
