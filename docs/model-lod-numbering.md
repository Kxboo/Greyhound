# Model LOD numbering

In Model settings, enable **Reverse LODs: 0 = highest (BO4 / CW)** before exporting Black Ops 4 or Cold War models. The option defaults to off and leaves other games unchanged.

Enabled exports assign LOD0 to the highest-detail source mesh, ordered by triangle count and then vertex count. Equal counts retain source order; empty slots sort last. This handles irregular source ordering as well as reversed ordering. Largest-only export selects this highest-detail mesh and names it `_LOD0`; all-LOD export uses the same ranking across every selected format. Cold War spline models use the shared model export path and inherit the labels.

CLI: `--reverse-lod-numbering` enables it; `--no-reverse-lod-numbering` disables it. The setting key is `reverse_lod_numbering`. It takes precedence over `match_game_lod_index` when enabled.

Use a fresh output folder or turn off skipping previously exported models when changing numbering for an existing export. Old files are not inspected to determine their LOD convention.

This renumbers existing model LODs. It does not generate terrain LODs or collision.

## LOD switch distances

Cold War models carry their switch distances in the xmodel header, not in the LOD records (measured 2026-12-03 on all 3,331 xmodels of mp_miami's zone):

| Field | Meaning |
| --- | --- |
| XModel +0x74 + 4 x slot (`BOCWXModel::LodFarDistanceSq`) | Square of the farthest distance, in inches, the slot is drawn at. Slot 0 is the coarsest; unused slots are 0. |
| XModel +0x94 (`BOCWXModel::LodScale`) | The model's LOD scale (2^(n/4); 0.42 on most). It is already multiplied into the squared distances. |
| LOD record +0x38 (`BOCWXModelLod::LodDistance`) | Not a distance: the level's typical triangle area in square inches, within a few % of its decoded median triangle area. |

Each squared distance is a per-model constant times the level's mean triangle area, the same density rule BO3's picker applies to its XModel +0x64 thresholds. `XModelLod_t::LodFarDistance` holds the square root; `LodDistance` keeps the +0x38 value as before.

Every Cold War model export writes `<model>.lods.json` beside its level files (schema `greyhound-lods-v1`). It has one row per slot: `slot`, `file_lod` (the `_LOD<n>` number this run gives that slot's file), `far_distance`, `triangle_size`, `faces`, `verts`. Set `GREYHOUND_LOD_DISTANCES_ONLY=1` to write only this file, with no geometry, materials or pictures, for models exported earlier. These are data, not GDT values: BO3's linker ignores `highLodDist` .. `lod7Dist` and derives every level's threshold from its own triangles by the same rule (BO3 threshold x 134,362 = Cold War's squared far distance). The cold-war-bo3-materials plugin uses them to find models BO3 cuts earlier than Cold War, where the coarsest level written is finer than Cold War's; see its `knowledge/lod_distance_lessons.md`.
