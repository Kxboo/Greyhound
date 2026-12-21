"""Restore proven source material identities on an existing BO4 world brush MAP.

Only full, unique, nonoverlapping source coverage qualifies. Geometry, numeric
projection fields and tool faces remain intact. Source UVs are recorded in the
report; this material-assignment pass does not reconstruct Radiant projection.
"""
from __future__ import annotations
import sys
from pathlib import Path
TOOLS_ROOT=next(p for p in Path(__file__).resolve().parents if (p/'tool_bootstrap.py').is_file())
sys.path.insert(0,str(TOOLS_ROOT))
import tool_bootstrap
tool_bootstrap.activate(__file__)

import argparse
from collections import Counter
import hashlib
import json
import re
import shutil
import numpy as np
from bo3_map_planes import read_map_planes
from bo4_brush_visual_materials import load_visuals

FACE=re.compile(r'^(\s*(?:\([^()]*\)\s*){3})(\S+)([^\r\n]*)(\r?\n)?$')
PLACEHOLDER='t7_concrete_poured_bunker_paint_01_grey_lt'

def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def exported_name(material):
    source=material.get('source_name','')
    if source:
        return re.sub(r'[^A-Za-z0-9_-]','_',source.replace('\\','/').rsplit('/',1)[-1])
    name=material['material']
    if material.get('source_hash_alias') and name.startswith('source_material_'):
        return 'xmaterial_'+name.removeprefix('source_material_')
    return name

def replace_material(line,material):
    match=FACE.fullmatch(line)
    if not match or not re.fullmatch(r'[A-Za-z0-9_/-]+',material):
        raise ValueError('Invalid brush face or material asset name')
    return match[1]+material+match[3]+(match[4] or '')

def export(map_file,metadata_file,capture,output,prefab_relative):
    map_file,metadata_file,capture,output=map(Path,(map_file,metadata_file,capture,output))
    if output.exists():raise ValueError('Choose a new output folder')
    raw=map_file.read_bytes();text=raw.decode('utf-8');lines=text.splitlines(keepends=True)
    faces={};current=None
    for i,line in enumerate(lines):
        match=re.fullmatch(r'\s*// brush (\d+)\s*',line)
        if match:
            current=int(match[1])
            if current in faces:raise ValueError('Duplicate MAP brush index')
            faces[current]=[]
        elif FACE.fullmatch(line):
            if current is None:raise ValueError('Face without brush index')
            faces[current].append(i)
    metadata=json.loads(metadata_file.read_text(encoding='utf-8'))
    rows=[r for r in metadata['rows'] if r.get('prefab_file')==prefab_relative]
    if {r['map_brush_index'] for r in rows}!=set(faces):raise ValueError('MAP brush inventory differs from metadata')
    hulls={h['brush_index']:h for h in json.loads((capture/'diagnostics/world/brush_hulls.json').read_text())['hulls']}
    resolver=load_visuals(capture/'diagnostics')
    materials={m['material']:m for m in resolver.materials}
    output.mkdir(parents=True);assignments=[];used={};counts=Counter();reasons=Counter()
    for number,row in enumerate(rows,1):
        index=row['map_brush_index'];line_ids=faces[index]
        if len(line_ids)!=row['face_count']:raise ValueError('MAP face inventory differs from metadata')
        if row['material']!=PLACEHOLDER:continue
        if row['model_index']!=0 or row['partition_pieces']!=1 or any(row['origin_applied_once']):
            raise ValueError('Expected unpartitioned world brushes at source coordinates')
        if any(FACE.fullmatch(lines[i])[2]!=PLACEHOLDER for i in line_ids):raise ValueError('Expected original placeholder face material')
        hull=hulls[row['source_brush_index']];points=np.asarray(hull['points'])
        equations=np.asarray(read_map_planes(''.join(lines[i] for i in line_ids)))
        if (points@equations[:,:3].T-equations[:,3]).max()>.002:raise ValueError('MAP support planes differ from captured hull')
        result=resolver.resolve_brush(row['source_brush_index'],0,points,equations)
        result.update(map_brush_index=index,source_brush_index=row['source_brush_index'])
        counts['checked_brushes']+=1
        for face in result['faces']:
            counts['checked_faces']+=1;position=line_ids[face['face_index']]
            if face.get('material_status')=='proven' or face['status']=='proven':
                material=materials[face['material']];name=exported_name(material)
                lines[position]=replace_material(lines[position],name)
                face['exported_material']=name;face['map_projection_status']='existing_projection_preserved_source_alignment_not_reconstructed'
                if name in used and used[name]['hash']!=material['hash']:
                    raise ValueError('Different source materials have the same basename: '+name)
                used[name]=material;counts['assigned_faces']+=1
                counts['assigned_faces_with_affine_source_uv']+=face['status']=='proven'
            else:reasons[face['reason']]+=1
        assignments.append(result)
        if number%100==0:print(f'{number}/{len(rows)} brushes: {counts["assigned_faces"]} source material assignments',flush=True)
    result=''.join(lines);original_faces=[m for l in text.splitlines(keepends=True) if (m:=FACE.fullmatch(l))]
    final_faces=[m for l in result.splitlines(keepends=True) if (m:=FACE.fullmatch(l))]
    assert len(original_faces)==len(final_faces)
    assert all((a[1],a[3],a[4])==(b[1],b[3],b[4]) for a,b in zip(original_faces,final_faces))
    target=output/map_file.name;target.write_bytes(result.encode('utf-8'))
    dependencies={}
    for name,material in sorted(used.items()):
        info=output/'_mat_info'/f'{name}.txt';info.parent.mkdir(exist_ok=True)
        content=(capture/material['metadata_file']).read_text(encoding='utf-8')
        content=re.sub(r'^Name: .*$',f'Name: {name}',content,count=1,flags=re.M)
        info.write_text(content,encoding='utf-8')
        sidecar=info.with_suffix('.source.json')
        sidecar.write_text(json.dumps(dict(exported_material=name,source=material),indent=2)+'\n',encoding='utf-8')
        for image in material['images']:
            source=capture/image['file'];dest=output/'_images'/name/source.name;dest.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(source,dest)
            if sha(dest)!=image['sha256']:raise ValueError('Copied image differs from verified capture')
            relative=dest.relative_to(output).as_posix()
            if relative in dependencies and dependencies[relative]['sha256']!=image['sha256']:
                raise ValueError('Conflicting material image paths')
            dependencies[relative]=dict(file=relative,sha256=image['sha256'])
    report=dict(schema='greyhound-bo4-world-face-materials-v1',status='partial' if reasons else 'material_assignments_complete',
                source_map=str(map_file),source_map_sha256=hashlib.sha256(raw).hexdigest(),output_map=target.name,output_map_sha256=sha(target),
                source_capture=str(capture),source_render_capture_sha256=sha(capture/'diagnostics/render/render_capture.json'),map_hash=resolver.map_hash,
                counts=dict(counts,unresolved_faces=sum(reasons.values()),materials=len(used),images=len(dependencies),brushes=len(rows)),
                unresolved_reasons=dict(reasons),geometry_and_projection_fields_unchanged=True,
                scope='Confirmed source material identities and exported images. Existing Radiant projection retained; source UV alignment, source shader reproduction and BO3 compilation are not verified. Unresolved faces retain the existing grey placeholder. Existing tool faces remain unchanged.',
                materials=[dict(exported_material=name,source_name=m.get('source_name'),hash=m['hash']) for name,m in sorted(used.items())],dependencies=list(dependencies.values()),brushes=assignments)
    (output/'source_material_assignments.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({k:v for k,v in report.items() if k not in ('brushes','dependencies','materials')},indent=2),flush=True)
    return report

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('map_file','metadata_file','capture','output'):p.add_argument(name,type=Path)
    p.add_argument('--prefab-relative',default='prefabs/brushes/world/zm_towers_world_brushes.map')
    a=p.parse_args();export(a.map_file,a.metadata_file,a.capture,a.output,a.prefab_relative)
