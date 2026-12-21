# Black Ops 4 Radiant export

Load a BO4 map, choose **Load Game**, then **Map export → Export editable map for BO3**.
Choose an output destination once. The job uses the `bo3_editable` profile without
changing saved expert settings. Individual exports remain under **Advanced**;
Cold War keeps its existing actions and settings.

For automation, `Greyhound.exe assets export-map --export-root D:\exports --json`
runs the same BO4 job and completion checks without opening the UI. Optional
`--bo4-name-database` and `--name-db-folder` select the source name database.
It exports the loaded map and rejects asset selectors and unrelated options.

Each BO4 run reserves a fresh map-named directory under the configured export
root. Repeated exports get a unique suffix. Existing exports are not replaced.

| Folder | Contents |
| --- | --- |
| `prefabs/editable` | Source-material patches in bounded spatial sections |
| `prefabs/brushes` | Non-clip tool geometry and available source render surfaces |
| `prefabs/clips` | World and inline collision using named BO3 stock tools |
| `prefabs/model clips` | Model-attached collision hulls |
| `prefabs/review` | Remaining tool-category substitutions and provisional volumes |
| `prefabs/placements` | Rigid models, split spatially without merging instances |
| `prefabs/masters` | Separate visuals, collision, optional brush tools and model-placement masters |
| `placements` | Separate static, additional instanced, deferred spline and review rows, plus unique-model counts |
| `placements/source` | Unchanged captured placement JSON and source report |
| `_mat_info` | Recovered source material records |
| `_images` | Recovered material images, grouped by material |
| `metadata` | Assignments, omissions, verification and final export report |
| `diagnostics` | Captured source bytes and conversion evidence |

Open `START_HERE.txt` after export. It gives the prefab installation path and
the master files. Copy the **contents** of `prefabs` to the indicated BO3
`map_source/_prefabs/black_ops_4/<map>` folder before using a master. Insert each
master at zero origin and rotation, with scale one. Use a master or its children;
inserting both duplicates the same geometry. Opening one section at a time can
reduce editor memory use. Splitting files does not reduce compiled engine counts.

World geometry remains editable patches and collision remains editable brushes.
The exporter neither merges meshes nor converts world surfaces into xmodels.
Spline source rows remain separate from rigid placements because their identity
transforms do not describe the bent mesh. Model meshes and BO3 asset registration
remain separate steps. Dedicated terrain data uses the TerrainGfx export.
Additional instanced foliage retains its captured rest pose; runtime wind is not
baked. Dynamic authored definitions remain review JSON, including null-model
records. Runtime activation and dynamic poses are not inferred.

`metadata/editable_workflow.json` lists coverage, exact source accounting,
placement counts, masters and deferred work. `placements/unique_models.json`
lists model identities from most instances to least. Source rows are retained
even when their names or transforms need review.

## How material assignment works

BO4 collision side and axial indices address collision filters, which contain
contents and surface flags. They do **not** identify the rendered material.
The exporter translates their named collision categories into BO3 stock tool
materials. Where one stock material cannot express the category combination,
coincident hulls can provide a verified union of stock tool categories.

The editable profile also writes separately labelled baseline solids for proven
contents bit `0x1`, using `caulk_shadow`. Captured `detail` and `depthPrime`
modifiers are accepted only when their full declarations match the measured
render-only flags; other unknown, water, glass and collision combinations are
not promoted to baseline solids. This preserves baseline solidity; original
visuals and surface responses remain separate. Other unproven combinations stay
in the omission report.

Remaining category differences go into review prefabs. The report at
`metadata/material_mapping_report.json` lists each affected source and the
added or omitted categories. Detailed assignments also preserve differences in
surface response. Matching category names is not proof of identical gameplay
after compilation. BO4 always performs this assignment; the optional automatic
type checkbox applies to Cold War.

Visible materials come from the original GfxWorld surface material reference.
Available source triangles are written as separate patches with explicit UVs,
alongside their material records and decoded images. These are static render
surfaces; they do not reconstruct the original editor brush topology or shaders.
Their material identity is not inferred from nearby collision.

There is no generic concrete, grey or clip replacement for a missing original
visual material. Unresolved material names, missing dependencies, unsupported
ownership and visual brush faces without sufficient evidence are reported.
When the original name is unknown but its captured identity and dependencies
are available, a hash-named asset preserves that original material and its
images. Its metadata explicitly records that the name was unresolved.
Excluded source data remains in diagnostics. Material records and images are
porting inputs; they are not a finished BO3 asset database or shader conversion.
World material metadata uses the same native named-constant decoder as model
and direct material export, including raw linear color tints and full source
identity. Anonymous shader-derived scales remain explicitly undecoded. Editor UV
dimensions use the first present binding family in this order: colorMap, decalMap,
emissiveMap, glossMap. That family must have exactly one binding; ambiguous or
nonidentity bindings never fall through to a lower priority. Both native glossMap
hashes count as the same family. Image files, dimensions and identities are checked.
This retains glass and emissive-only surfaces without inventing a diffuse texture.
The source semantic stays unchanged, and BO3 material registration must match the
recorded `texture_size`; this does not reconstruct a BO3 water or glass shader.
`metadata/material_review.txt` and `.json` summarize source assignments, omissions,
editor references, decoded tint evidence and water/glass/emissive candidates.
Candidate labels retain their evidence, including weaker filename-only matches.
Source dependency completeness is separate from target shader conversion.

## Verification and limits

The converter intersects captured native side planes with axial bounds and
certifies the source partitions. Normal exports, including `bo3_editable`, then
apply the approved compiler repairs: remove near-duplicate/sliver faces, and
enclose model-physics hulls with more than 32 pieces in one convex brush. A sliver
is removed only when its measured growth is at most 0.25 units. Each output row
records the changes; `compile_safety` summarizes them. The original capture is
retained, so these adjusted output planes are not described as unchanged source
geometry. Emitted planes and stock tool assignments are verified before success.
Each brush has at most 64 planes. At the Python API level, `optimize=False` keeps
the source planes; the standalone model-physics tool's `--merge-dense-pieces 0`
disables its dense-hull repair. These are developer opt-outs, not extra primary UI options.
World surfaces use at most 1,024 triangles per editable section; placement files
use at most 512 rigid instances. Neither operation lowers the source instance count.
Published files and material dependencies are hashed in
`metadata/export_report.json`; **Verify saved export** detects missing or changed
files. The native job requires both converter success and a final verification
report, so a failed conversion cannot appear as a completed export.
Static JSON is cross-checked against retained model, reference and transform
bytes, including record bijection, quaternion, scale and spline identity.
The final handoff is reopened for saved-file integrity verification before the
profile reports completion.

The report distinguishes omitted primitives, placements and review geometry.
Triangle collision metadata, when requested, remains a separate representation.
Scripts and game logic are not ported. Open the chosen prefabs at origin zero,
rotation zero and scale one. BO3 Radiant opening, compilation and gameplay checks
remain necessary before treating the result as a playable port.
