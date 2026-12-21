"""Publish exact connected Radiant grids; return every unpaired source ID.

Work on one native source surface at a time. This bounds temporary attribute
copies and never joins distinct owners, materials or source surfaces.
"""
from collections import Counter
from pathlib import Path
import hashlib

import numpy as np

from bo4_connected_surfaces import build_connected_surfaces, render_connected_patch
from bo4_connected_verifier import verify_connected_section


def publish_connected_surfaces(resolver, root, name, owner, selected, translation,
                               entity_index=None, progress=None):
    root = Path(root)
    selected = np.asarray(sorted(selected), dtype=np.int64)
    prefabs = {}
    covered = []
    fallback = []
    reasons = Counter()
    summary = dict(source_triangles=len(selected), connected_triangles=0,
                   connected_patches=0, multi_cell_patches=0, fallback_triangles=0)
    # Native surface boundaries are also material/attribute seam boundaries.
    for surface_id in np.unique(resolver.surface_ids[selected]):
        source_ids = selected[resolver.surface_ids[selected] == surface_id]
        material_ids = np.unique(resolver.material_ids[source_ids])
        if len(material_ids) != 1:
            raise ValueError('Native source surface has multiple material identities')
        material = resolver.materials[int(material_ids[0])]
        # Reverse native winding exactly once, then compact without welding.
        outward = resolver.triangles[source_ids][:, [0, 2, 1]]
        vertices, inverse = np.unique(outward, return_inverse=True)
        result = build_connected_surfaces(
            resolver.positions[vertices] + translation, resolver.uv[vertices],
            inverse.reshape(-1, 3), colors=resolver.colors[vertices],
            triangle_groups=[(int(owner), int(material_ids[0]), int(surface_id))] * len(source_ids))
        audit = result.audit()
        summary['connected_triangles'] += audit['patch_triangles']
        summary['connected_patches'] += audit['patches']
        summary['multi_cell_patches'] += audit['multi_cell_patches']
        for item in result.fallback:
            fallback.append(int(source_ids[item.triangle_id]))
            reasons[item.reason] += 1
        chunks = []
        current = []
        count = 0
        for patch in result.patches:
            if current and count + len(patch.triangle_ids) > 1024:
                chunks.append(current)
                current = []
                count = 0
            current.append(patch)
            count += len(patch.triangle_ids)
        if current:
            chunks.append(current)
        for section, patches in enumerate(chunks):
            relative = (f'prefabs/editable/{name}_render_model_{owner:04d}'
                        f'_surface_{int(surface_id):05d}_connected_{section:04d}.map')
            target = root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                raise ValueError('Connected render prefab already exists')
            temporary = target.with_suffix('.map.tmp')
            published = [int(source_ids[i]) for patch in patches for i in patch.triangle_ids]
            try:
                with temporary.open('x', encoding='utf-8', newline='\n') as stream:
                    stream.write('iwmap 4\n"000_Global" flags active\n// entity 0\n{\n"classname" "worldspawn"\n')
                    for patch in patches:
                        ids = ','.join(str(int(source_ids[i])) for i in patch.triangle_ids)
                        stream.write(f'// connected source surface {int(surface_id)}, triangles {ids}\n')
                        stream.write(render_connected_patch(result, patch, material['material'], material['texture_size']))
                    stream.write('}\n')
                verification = verify_connected_section(
                    temporary, result, patches, material['material'], material['texture_size'])
                temporary.rename(target)
                prefabs[relative] = dict(
                    file=relative, sha256=hashlib.sha256(target.read_bytes()).hexdigest(),
                    bytes=target.stat().st_size, patches=len(patches), source_triangles=len(published),
                    source_triangle_ids=published, geometry_kind='explicit_uv_patch',
                    patch_layout='connected_source_grid', model_index=int(owner), entity_index=entity_index,
                    surface_index=int(surface_id), coordinates='world', collision='nonColliding',
                    verification=verification)
            except Exception:
                temporary.unlink(missing_ok=True)
                raise
            covered.extend(published)
            if progress:
                progress(len(covered), len(selected))
    summary['fallback_triangles'] = len(fallback)
    summary['fallback_reasons'] = dict(sorted(reasons.items()))
    if (len(set(covered)) != len(covered) or len(set(fallback)) != len(fallback)
            or set(covered).intersection(fallback) or set(covered).union(fallback) != set(map(int, selected))):
        raise ValueError('Connected publication lost or duplicated source triangles')
    return dict(prefabs=prefabs, covered=covered, fallback=sorted(fallback), summary=summary)
