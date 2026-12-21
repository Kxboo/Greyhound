# LOD distances: what we know (2026-12-03, corrected 9 pm)

**BO3's linker ignores the `*LodDist` GDT fields.** The 4,980 entries written into Miami at 7:09 pm changed no threshold in the linked
fastfile. All 4,808 models shared between the 7:12 am, 7:30 pm and 8:34 pm builds have identical thresholds (main session's research,
the culling research folder of 2026-12-03, reader `ff_xmodels.py`). The installed entries were left in place: they are harmless. The plugin no longer
writes them.

## How both games pick a level
- **The same rule in both games.** Each level has a threshold derived from its own triangles (bigger triangles = drawn farther). The finest
  level whose threshold still passes is drawn. Beyond the coarsest level's threshold the model is CUT (not drawn).
- **BO3.** BO3 keeps the thresholds in the fastfile's XModel at +0x64 (8 floats, slot 0 = the coarsest; +0x40 = level count).
- **Cold War.** Cold War keeps the squared far distance in its xmodel header at +0x74 + 4 x slot, in inches.
- **They match.** BO3 threshold x 134,362 = Cold War's squared far distance: median ratio 1.000 over 11,381 levels. Example, the Albatross
  neon sign: 12.0 / 7.73 / 5.15 / 3.33 / 2.16 against Cold War's 1270 / 1019 / 832 / 668 / 539 inches.
- **So no field is needed** to make a level switch at Cold War's distance: a level exported faithfully already does.
- **Cold War's per-LOD +0x38 is not a distance.** Greyhound and GrayWolf call it `LodDistance`, but it is the level's typical triangle area.
  For the finest slot it equals BO3's threshold; for coarser slots it is larger.

## The real problem: early cuts
- **Cause.** When the coarsest level written is finer than Cold War's coarsest, BO3 cuts the model at that finer level's distance. Reasons:
  - an impostor slot with no faces;
  - a level left out;
  - fewer levels exported than Cold War has slots;
  - levels dropped for the linker's 8192 picture slots.
- **Size on Miami (main session).** About 868 models (11,390 placements) are cut earlier than in Cold War, 423 of them under a quarter of
  Cold War's distance. 299 models were exported with fewer levels than Cold War has slots.
- **The fix is geometry.** A coarser last level whose triangles are big enough that BO3's derived threshold lands at Cold War's cut. See
  `research\lod_cut_fix_design_20261203.md` in the review notes folder.

## What the plugin does now (models.py: LODBiasPercent + report; the section below is the report part)
- **Size floor flag.** A model whose last level carries Cold War's size floor (that slot's far distance 2.5x the next one or more) is
  flagged `CUT EARLY ... size floor` too. On Miami this found 383 of the 417 measured cases, with 56 false flags.
- Cold War's far distance of every level, Cold War's cut and BO3's cut go into the model report: `cold_war_far`, `cold_war_cut`, `bo3_cut`.
- A model BO3 cuts nearer than 90% of Cold War's distance is flagged `CUT EARLY`. It is said in the log and listed in `lod_cut_early.txt`.
- Models without Cold War LOD data are listed in `lod_not_checked.txt`.
- Levels are matched to Cold War slots by Greyhound's LOD number or by triangle count. Where the zone gives no usable count (0, or
  billions), a level is matched by its place in the detail order.
- `cw_bo3.py patch <package> --cache <cache> --steps lods [--also <installed gdt>]` writes the same report for a finished map. It never
  writes a GDT.

## Where the data comes from
- **Greyhound** writes `<model>.lods.json` beside the level files of every Cold War model export. With `GREYHOUND_LOD_DISTANCES_ONLY=1` it
  writes only that file. Untested live as of 12-03.
- **Offline reader:** `cw_offline_probe/cw_lod_distances.py <zone> <names.json|--all> <out.json>` reads the headers from a prepared zone.
  It needs no game and no geometry: about 40 s for Miami. It is in the Map Kit's `offline_toolkit.zip`. The map export sets `CWBO3_LOD_ZONE`.

## LODBiasPercent: honoured (test 2026-12-03, 9:11 pm link)
- **Result.** `"LODBiasPercent" "4"` on the Albatross sign left its +0x64 thresholds as they were. It set the model's float at XModel
  +0x44 from 1.0 to 0.0625. The picker multiplies the thresholds by +0x44 at run time, so **+0x44 = 2^(-b)**: b 0 → 1.0 (the default),
  4 → 1/16.
- **Direction.** A positive b pulls every switch and the cut nearer; a negative b pushes them farther.
- **The fix for Cold War's LOD scale.** b = -log2(scale / 0.4204): scale 1.0 → -1.25, 2.0 → -2.25, 4.0 → -3.25, 0.5 → -0.25. The
  range is -4..20; scales of 8 and 16 need clamping.
- **The plugin writes it (9:20 pm).** `models.py` writes it at export from `lod_scale` (Greyhound's lods.json or the zone pass).
  `patch --steps lods [--also <installed gdt>]` writes it into finished maps: only that one line per entry, CRLF kept, and never over a
  file that changed during the run. Clamped models are flagged `LOD BIAS CLAMPED` and said.
- **Miami (9:19 pm).** 620 installed entries (600 models + 20 offline) and 754 in the package. 3 are clamped to -4:
  `aac_hotel_service_bell_01` and `p7_barrier_construction_folded` (scale 16, 0.65x Cold War's distance) and
  `p9_usa_power_lines_spl_wires_01` (0.92x). Backup: `backups\miami_lod_bias_20261203_211855` in the review notes folder.
- **Verified in the 9:31 pm link.** All 602 linked biased models read +0x44 = 2^-b exactly (scale 1.0 → 2.3784), and the thresholds are
  unchanged. 10 Treyarch stock models carry their own bias (rope dividers 4.0, napkins 0.25-0.5), so it is Treyarch's own tool.
- `ff_xmodels.py` finds records by +0x44..+0x60 = 1,0,1,1,1,1,1,1, so it misses biased models. Read them by name.
