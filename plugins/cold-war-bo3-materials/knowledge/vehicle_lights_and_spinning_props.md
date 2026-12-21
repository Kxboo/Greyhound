# Vehicle lights, flashing lights and spinning props: what drives them (2026-12-03, mp_miami)

Status: vehicle lights decoded and in the plugin (`cwbo3/destructfx.py`, `cwbo3/destructfx_zone.py`), applied to Miami; NOT seen in game yet.
Ceiling fans: what drives them is NOT decoded (evidence below); nothing is exported for them yet.
Everything here was read offline from Miami's prepared zone (`zone_mp_miami.patched.zone` + its walk) and the Map Kit cache.
Cold War was not running for the last part of the work.

## 1. Police light bars, blinkers, head and tail lights = effects of destructibles
- **Not placed effects, not lights, not the material.** The vehicles are `script_model` entities with a `destructibledef` key
  (e.g. `destructible_veh_t9_civ_van_delivery_police_lit_sirens`). The destructible (zone asset type 4) plays an effect on a tag for
  as long as a piece is whole.
- **Layout.** The record is a header and pieces of 0x258 bytes. Field +0x50 of a piece:
  `{u64 effect (asset ref, type 51 = fx), u32 the piece's bone, u32 the effect's own tag (0 = the piece's bone)}`.
  On Miami all 20 effects that destructibles name sit in that field (5 of 30 destructibles). Every one is a looping light.
- **Tags.** A tag is looked up in the entity model's skeleton first, then in the skeletons of the models its attachment table hangs on it.
  - The siren tags 3142 / 3144 are on the attached light bar (`veh_t9_civ_van_delivery_police_attach_wet_lit` = `xmodel_30b5b8063a5cdaa`,
    `veh_t9_civ_us_sedan_standard_police_attach_wet_lit`).
  - Plain string 3144 = `tag_police_lightbar_glass_right_d1`. The `_d1` part means a damage-state piece: shooting the glass stops the
    effect in Cold War.
- **Same model, different destructible.** All four Soap & Suds vans use `veh_t9_civ_us_van_blu_miami_soapandsuds_wet`.
  - Only the one at -3211 -2167 has `destructible_veh_t9_civ_us_van_blu_miami_flashing_wet`: 4 blinker effects.
  - The other three have `..._soapandsuds_wet`: no effects.
  - So: not the nearby fx (`fx_0918c73f7b5c3339` is a ground effect 124 units away, also at other vehicles), not a script, not the material.
- **What flashes.**
  - Siren effects `fx_23c6c161bf4760b1` (red) and `fx_07a1f000448a353a` (blue): two lens flares. One loops every 16 ms; the other every
    300 ms with alpha 0 -> 1 -> 0 (the pulse).
  - Blinkers (`fx_4475..`, `fx_4483..`, `fx_1c16..`, `fx_1c24..`): loop 1000 ms, live 500 ms. Each is a lens flare, a small light, a
    lit-bulb model and a sprite.
  - `veh_t9_civ_van_delivery_police_wet_lit`: steady head and tail lights (`fx_0da66dffe44c9b24`, `fx_07ec760a2cfd849c`, 200 ms loops).
- **The light-bar glass material does not flash.** `xmaterial_172aa8c77d1185b` (blue) and `_368ffbb30ede006` (red) use techset
  `8af0bbfac86b066`. That techset is shared with 14 ordinary vehicle lamp materials (headlights, bulbs) and has no time constant.
- **Miami vehicles.**

  | Vehicle | Effects |
  | --- | --- |
  | 3 siren vans | 2 each |
  | Police sedan `_wet_lit_inert` | 2 |
  | Flashing Soap & Suds van | 4 |
  | Yellow hatchback `destructible_veh_t9_civ_hatchback_80s_ylw_us_miami_wet` (hazard blinkers) | 4 |
  | Lit police van | 4 |

  20 effects on 7 vehicles, 0 left out. Every asset the 12 effect files name (lens flares, bulb models, sprite materials) is installed.
- **Black Ops 3.** One `fx` entity per effect, in the effect prefab, on the layer `<map> fx vehicle lights`.
  - Keys: `cw_control destructible`, `cw_destructible`, `cw_tag`, `cw_model`.
  - Transform: capture row * tag bind pose (* attachment row).
  - They always play: BO3's static models are not destructible.
- **Code.**
  - Export: `experimental.build` -> `destructfx.build` (cache `source/destructible_fx.json`) -> `fxplace.run` writes them.
  - Finished package: `cw_bo3.py patch --steps vehicle_lights [--also-prefab <installed>_cw_fx.map]`. Repeatable: earlier entities are
    replaced.

## 2. Rotating police lights on the ground (moving lights)
- 6 world lights with the cookie `t9_gobo_emergency_red_blue` and a light controller. The port writes them with `def_rotation 200`
  (or -190) or `def_scroll 1 0`, `animmode loop`. BO3's `def_rotation` is degrees per second (t7.def.json), so they turn in BO3.
- Always on:
  - light 162 at the static police sedan, -3827 -3520;
  - lights 166 / 167, spots at -6316 -570 and -6112 -625.
- **Off in BO3: 3 lights in script exploder groups, each one sitting on a siren vehicle.**

  | Light | Exploder | Where |
  | --- | --- | --- |
  | 157 | `cw_exploder_5e32868524b90f99` | siren van, 1795 -2288 |
  | 165 | `cw_exploder_30369917c77999fe` | the `_inert` sedan, -3902 -709 |
  | 156 (+ light 979) | `cw_exploder_4513b383965d6b02` | -5902 -955 |

  - The zone names these exploders only in the world light table (com_map). `4513..` is also named by the intro camera (xcam).
  - Whether Cold War has them on at load is NOT known from the data: check live. Turning one on in BO3 is one script line each
    (light_groups.txt).
- Other animated lights: 70 lights with Cold War controllers -> scrolling cookies (`cwctl_*`, lights.py).
  - 14 have their own cookie as well: BO3 allows one cookie, so their animation is left out (lights report).

## 2b. The Sundowner neon sun: colour chase (decoded offline 2026-12-03 from Miami's own compiled scripts)
- **Models.**
  - `p9_usa_signage_hotel_neon_sundowner_color_01..04` are 4 server `script_model`s: targetname `neon_rob_sign`, `script_int` 1..4.
  - They are at the spot of the static `..._sun_nosub` (-3020 -1125 144).
  - They are 4 **different concentric neon rings** (radius about 61 / 50 / 42 / 34). No vertex of one is within 0.05 units of another or
    of the sun body. Placing only one would delete 3 rings.
- **Server `mp_miami.gsc`** (zone scriptparsetree 77213). Read through the acts v0x38 opcode table and the T8/T9 script hash
  (`hash::HashT89Scr`):

  ```
  signs = array::sort_by_script_int(getentarray(<name>, "targetname"));
  thread neon_think(signs);
  neon_think(signs) {
      level endon(...);
      while (!isdefined(level.<x>)) wait 1;
      while (true) {
          foreach (sign in signs) {
              sign clientfield::increment("neon_rob", 1);
              wait 0.5;
              sign clientfield::increment("neon_rob", 1);
          }
          wait 1;
      }
  }
  ```

- **Client `mp_miami.csc`** (77212): the callback `neon_rob` flips `self.neon`.
  - Turning on: `self playrenderoverridebundle(<name>)`. Turning off: `self stoprenderoverridebundle(<name>)`.
  - The bundle is asset 77220, hash `0x03e3ba4b599680b8`: constant overrides with values 1.4, 1.2, 0.2 …; its constant names are not
    decoded.
- **What it looks like.**
  - The rings' own material (`mtl_..._neon_sun_0X`) is already a full-bright emissive (pink, orange, yellow; `scaleRGB` 2896). All 4
    rings glow all the time.
  - The bundle boosts ring 1, 2, 3, 4 in turn, 0.5 s each, then a 1 s pause: a 3 s brightness chase, not on/off.
  - So "show one, hide the others" would be wrong.
- **The flicker in BO3 was not the rings.**
  - The sun body's levels came out in the wrong order: BO3 LOD0 = Cold War slot 1 (1,261 triangles: strip tubes + `_strip_0X_cast` glow
    cards).
  - Cold War draws slot 3 up close (1,128 triangles: housing + grommets). Slots 1–3 all end at 675, so slot 1 is never drawn.
  - BO3 therefore drew strips and glow cards exactly on top of the rings' own glow cards: 78 / 66 / 66 / 81 vertices coincide.
  - Fixed in Miami's `mp_miami_models.gdt` (installed + package): `filename` = LOD1.xmodel_bin, `mediumLod` = LOD2.xmodel_bin.
  - On Miami this is the only model whose BO3 LOD0 is a lower Cold War slot (all 2,481 multi-level models checked by triangle count).
- **Not built: the brightness chase.** A BO3 route would be a client script swapping each ring for a brighter copy (SetModel) on the
  timing above. The boost factor is not decoded.

## 3. Ceiling fans: what is known, what is not
- `p9_usa_cabana_tiki_bar_ceiling_fan_01` (8 placements), `p8_nt4_ceiling_fan` (6) and most likely `p9_usa_hotel_sundowner_room_fan_01` (33,
  same skeleton blocks) are **static** placements.
- **Ruled out:**
  - an entity, scene, destructible, dynmodel, fx or siege row;
  - gfx_map: its 187 animation rows are all sanims; no xanim slot is referenced from gfx_map; the districts record names 5 sanims, none
    a fan;
  - the scene bundles near the fans (`p9_fxanim_mp_miami_albatross_counter_bundle`, `..._catamaran_rigging_bundle`);
  - the effect under each tiki fan (`fx_240818e9e4905212`): only the bulb's lens flare;
  - the materials: their techsets are shared with hundreds of still props.
- **Found:**
  - Both fan meshes are **skinned** (surface flag bit 1); the pole beside them is not.
  - Skeleton of 3 bones: root, `tag_origin_gear` (id 3098) and the blade bone (`tag_fan_arm_end_jnt` on the nt4 fan; #2404 on the tiki fan).
  - The skeleton's per-bone bounds put the blades on the blade bone (squared radius 2,722.6) and the hub on `tag_origin_gear` (97.9).
  - `tag_origin_gear` is on ~38 model types. All of them move in Cold War: fans, roof vents, life preservers, umbrellas (`tag_antenna_*`),
    traffic lights, the raft, the Frogfoot jet.
  - So static skinned models are animated by the engine itself. Where its speed and axis come from is NOT decoded.
  - The three fans share one skeleton block with the floats 13.0 and 27.5 (unit unknown).
  - The xmodel +0x68 word is a bone-usage bit mask, not a spin flag.
- **BO3 routes (not built):**
  - (a) siege: a siege animation from Cold War's own skin weights, so only the blades turn (siege.py has every piece);
  - (b) Treyarch's MP `_ambient.csc` `ceiling_fan`: a client `script_model` turned by `RotateYaw`; ZM does not load it, so a script of
    our own is needed.
- **Needed from the live game:** the turn rate, the direction, and whether the hub turns with the blades.
  - Where:
    - the tiki fan at -828.5 1153.75 154;
    - `p8_nt4_ceiling_fan` at -5256 -1460 152;
    - to confirm it spins: the hotel room fan at -2174 -1224 365.
  - Read: about 10 screenshots 0.1 s apart, looking up from below. Measure the degrees per second of one blade and the direction, and
    whether the hub turns.
  - Then compare the rate with 13.0015 / 27.4961, the floats in the shared skeleton block `0x400000000028d069`. A match makes the rate
    readable offline for every map.
- Also needs the live game: whether the 3 exploder police lights (section 2) are on at load (look at 1795 -2288, -3902 -709 and
  -5902 -956, before and after the intro).
