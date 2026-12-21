# Animated props (siege), ropes and wind: what we know (EXPERIMENTAL, off in exports)

Status 2026-12-02: decoded and checked on Nuketown; written into the user's Nuketown by hand; NOT yet seen in game.
Exports leave it out unless asked: `--experimental siege` (not part of `all`). Code: `cwbo3/siege.py`.

## Cold War: how an animation is tied to a model
- Moving props are **siege** models: `<x>_smod` (model) + `<x>_sanim` (animation). Not xanims.
- **The link is data, not names.** `gfx_map` has one 72-byte row per animated placement:
  `quat xyzw f32 | origin xyz f32 | scale f32 | 8 x 0 | sanim ref u64 | static model index u32 | phase f32 (-1 = random) | 8 x 0 | id u32`.
  - The ref's high dword is `0x40000000`; the low dword is `(asset slot - 1) * 16 + K`, one K per zone (solved from the zone's sanim slots).
  - Nuketown: 103 rows, contiguous. 11 are wrong by name (the 10 `curtains_dmg_rt_01` play the `lt_01` sanim; `bottle_hanging_02`'s sanim is named `..._s2_smod`).
  - Placements are matched by position (0.1 units). All 103 agree with the static-index route of the 12-01 research.
  - **Props on one pivot** (Nuketown: 2 houses, 4 + 3 light sets / pumpkin ribbons with the same origin AND rotation): never decided by name.
    The row's static model index names a district placement record (streamkey; 72 bytes:
    `8 x 0 | quat | origin | scale | world bounds min/max | own index u32 | radius`). Its bounds are measured from the placed mesh. Each
    candidate's mesh, placed the same way, is compared with them, and the pick must win by 2x on its own (no elimination).
    - Nuketown: errors of 4-39 units against 136-668 for the next best, all 7 decided.
    - The record's rotation can differ from the row's in the last bit, so the search keys on origin + the record's own index.
    - Not clear-cut -> the prop stays still and is listed.
- **sanim record** (all 48 on Nuketown read clean):
  - +0x50 nodes u32, +0x54 frames u32, +0x58 rate f32 (1.0), +0x70 inline name + `\0`.
  - At name_end+0x51: u32 header `16N, 8N, 8N, 0, ROT, POS, N, F, TOTAL`.
  - At name_end+0x81 (base): rest pose, N x (x, y, z f32, 0).
  - base+ROT: rotations, F x N x (x, y, z, w) half floats, absolute, frame-major.
  - base+POS: position offsets from the rest pose, F x N x (x, y, z, 0) half floats.
  - Blocks are padded to 256 bytes (that is the gap that first looked like 216 stray bytes).
- **Pose:** `v' = q (v - rest) + rest + offset`, weighted over the vertex's nodes. Checked on the tarp, the one asset both games ship:
  - Cold War's rest positions = Black Ops 3's siege node positions, bit for bit.
  - Edges stretch 2-3 % (cloth) this way; every other reading tears the mesh 10-14 %.
- **Model weights:** Greyhound's XMODEL_EXPORT and CAST of a `_smod` have one fake bone and vertex weights naming nodes 0..N-1, the sanim's
  numbering. CAST (`wb`/`wv`/`mi`) = XMODEL_EXPORT, checked on every level of 2 models.

## Black Ops 3: what it wants (Treyarch's t7_fxanim GDTs, mp_combine)
- xmodel `type rigid` + `isSiege 1`. Its XMODEL_BIN ends with a siege section (after the usual data):
  - `0x1fc2` + u32 node count;
  - per node: `0xf099` idx/parent(-1)/name, `0x9383` position, `0xef69` quaternion;
  - `0x5eb3` + u32 vertex count; per vertex `0x8f03` idx (`0xb097` for 32-bit), `0xea46` count, `0xf1ab` node u16 + weight f32.
  - We append it to our own levels (node rotations = identity, positions = the sanim's rest pose). No tool of ours or Greyhound wrote it before.
- `sanim.gdf`: `animationFile` = a `.siege_anim_source` under xanim_export, `boneLayout` = a siege model with the same nodes, `loop 1`.
- `.siege_anim_source` = zip of `index.json` + `data/positions` (F x N x 3 f32) + `data/quaternions` (F x N x 4 f32), ABSOLUTE poses.
  - Ours: positions = rest + offset; rotations as stored.
- Placement: `misc_model` with `siege_anim`, `static_shadow 1`, `spawnflags` +32 (mp_combine: 83 planters this way).
- **A siege model placed without `siege_anim` breaks** (its nodes have nothing to drive them). This was the Nuketown tarp glitch: our still
  copy shared the name of Treyarch's siege tarp. The installer now keeps ours under `<name>_<map>` when the older definition says `isSiege 1`.

## Nuketown, by hand (2026-12-02)
- `_prefabs/cold_war/mp_nuketown_cw/siege/mp_nuketown_cw_siege.map`: the 103 animated placements, 49 siege models (`<smod>_siege`),
  48 animations (the p7 tarp's gets `_mp_nuketown_cw`). Placed in the user's map.
- The same 103 as still models: `siege/mp_nuketown_cw_siege_still.map` (not placed). They were moved out of `mp_nuketown_cw_cold_war.map`.
- `source_data/cold_war/mp_nuketown_cw/mp_nuketown_cw_siege.gdt`; models in `model_export/cold_war/mp_nuketown_cw/siege/`;
  animations in `xanim_export/cold_war/mp_nuketown_cw/`. All recorded for uninstall.

## Not done / unknown
- Not seen in game: the frame rate (Cold War rate 1.0; BO3 plays siege at its own rate) and whether BO3 accepts identity node rotations.
- `phase -1` (random start) is not carried: BO3 has no key for it that we know.
- Scenes (`scriptbundle_scene`: 2 ceiling fans, 2 jump-scare boxes, 11 unnamed) and script-moved models (dust devils, clock, sign) are xanims:
  not done.
- The writer needs the Python package `lz4` (XMODEL_BIN is LZ4-packed). It is said when missing; it is not bundled yet.

## Light-string bulbs are picture cards (found 12-02, not fixed yet)
- On the 10 `lights_halloween_set` models every bulb is ONE flat 4-vertex card (about 5 x 2.5 units, one flat normal, full 0-1 picture):
  a bulb-and-socket picture with an alpha cut-out and a domed normal map. That is true on every detail level, including the most detailed.
  Nuketown: about 5,500 cards on 3 materials (`xmaterial_2ad2c16d42215c6`, `_394bdf0b2a5a455`, `_5531388c1e83ec6`).
- Cold War draws them with techniques used ONLY by bulb materials: `407dd2e355187aa` (the 7 named `mtl_p9_nt6x_light_plastic_*` /
  `light_garland_bulb` and `p8_wz_light_garland_bulb`, plus 3 more) and `6a72e5ab4af73f3` (Nuketown's 3). Most likely a camera-facing card
  shader (not proven: the shader is not decoded).
- Black Ops 3 has no camera-facing material for models, so our cards stay fixed: flat from the side, gone from behind.
- User decision 12-02: NO made-up 3D bulbs (unfaithful). Next time Cold War is loaded, investigate the cards live: does the card turn to the
  camera, around which axis, and what in the material/vertex data drives it. Decide the BO3 route only from that.

## Ropes
- Nuketown has 29 `rope` entities (power lines, 290-2100 units long). Cold War's keys are BO3's own rope keys: `length`, `length_scale`, `width`,
  `ropemodel`, `slice_count`, `wind_force_scale`, `bullet_force_scale`, `explosion_force_scale`, `NO_PHYSICS`, `target`.
- **Missing: the end points.** Every `target` (`pf..._autoNN`) names an entity that is NOT in the captured entity list (prefab-made
  info_nulls; the names repeat across prefab copies). Without the end point a rope cannot be placed. Next: find the rope end points in the zone.
- Treyarch's mp_combine and zm_giant place no ropes.

## Wind in Black Ops 3
- No world wind setting for props: worldspawn `windDirection` / `windSpeed` only steer ripples on wet materials.
- Trees and plants: per material (`treeCanopyEnableSway`, `treeCanopyMinimumSway`, `treeCanopySwayRange`; vertex red picks the wind variant,
  vertex green scales the sway).
- Ropes: `wind_force_scale` per rope.
- Siege animations are pre-baked: wind does not change them (in Cold War either: the sanim is a fixed loop).
