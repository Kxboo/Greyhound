"""Greyhound's packaged CW brush-to-Radiant pipeline. No BO3 installation needed."""

# Support direct execution and the isolated packaged Python runtime.
import sys as _tool_sys
from pathlib import Path as _ToolPath
TOOLS_ROOT = next(p for p in _ToolPath(__file__).resolve().parents if (p / "tool_bootstrap.py").is_file())
_tool_sys.path.insert(0, str(TOOLS_ROOT))
import tool_bootstrap as _tool_bootstrap
_tool_bootstrap.activate(__file__)
REPO_ROOT = TOOLS_ROOT.parent
import argparse, contextlib, hashlib, io, json, os, re, sys, traceback, shutil
from collections import Counter
from pathlib import Path

HERE=TOOLS_ROOT
from cw_export_progress import write_progress
from cw_export_layout_impl import map_name, publish

def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--game',choices=('cw','bo4'),default='cw')
    p.add_argument('--profile',choices=('custom','bo3_editable'),default='custom')
    p.add_argument('--bo3-root',type=Path,help='BO3 installation to inspect read-only for staged material generation')
    p.add_argument('--no-bo3-materials',action='store_true',help='Skip staged BO3 materials for the editable profile')
    p.add_argument('--capture',required=True,type=Path)
    p.add_argument('--output',required=True,type=Path)
    p.add_argument('--map-path',default='')
    # Greyhound resolves the stem itself so the export folder and the .map files
    # share one name; see CWRadiantExport::MapStem. Standalone runs fall back to
    # map_name() below.
    p.add_argument('--map-name',default='')
    p.add_argument('--auto-types',action='store_true')
    p.add_argument('--trigger-capture',type=Path)
    p.add_argument('--collmaps-root',type=Path,help='Root containing game/map/model.map local collision exports')
    p.add_argument('--float-triangles',action='store_true',
        help='Also write the captured float-triangle collision branch as OBJ reference geometry')
    p.add_argument('--model-triangles',action='store_true',
        help='BO4: also decode model triangle collision surfaces beside the convex brushes')
    p.add_argument('--surfaces',type=Path,
        help='CW: verified brush-render-surface-v1 JSONL; otherwise use verified_render_surfaces.jsonl in the capture when present')
    a=p.parse_args();a.capture=a.capture.resolve();a.output=a.output.resolve()
    progress=a.capture/'radiant_progress.json'
    def status(stage,percent=0,**extra):
        data=dict(stage=stage,percent=percent,**extra)
        if not write_progress(progress,data):
            # Do not convert a transient progress-file lock into export failure.
            # The final export_report.json remains the completion authority.
            return False
        return True
    failure_stage = 'brush_export'
    output_owned = False
    try:
        if (a.output/'metadata/export_report.json').exists():raise ValueError('Output already exists; use a new capture')
        if a.profile == 'bo3_editable' and a.game != 'bo4':
            raise ValueError('The editable BO3 profile requires --game bo4')
        manifest=json.loads((HERE/'manifest.json').read_text())
        for name,digest in manifest['files'].items():
            target=(HERE/name).resolve()
            if not target.is_relative_to(HERE) or sha(target)!=digest:raise ValueError('Packaged converter failed integrity check: '+name)
        if a.game == 'bo4' and a.surfaces:raise ValueError('--surfaces currently requires --game cw')
        # Only this run's output may receive failure reports or progress writes.
        # A rejected rerun must leave the previous handoff and capture intact.
        output_owned = True
        if a.game == 'bo4':
            from bo4_brush_export import run as bo4_run
            editable = a.profile == 'bo3_editable'
            result = bo4_run(a.capture,a.output,json.loads((TOOLS_ROOT / 'black_ops_3/reference/bo3_reference.json').read_text()),status,
                editable or a.auto_types, editable or a.trigger_capture is not None, False if editable else a.model_triangles,
                profile='bo3_editable' if editable else 'raw')
            if result == 0 and a.profile == 'bo3_editable':
                failure_stage = 'editable_publication'
                status('BO4: sorting rigid placements and retaining spline controls',95)
                from publish_bo4_editable_workflow import publish as publish_editable
                if not (a.capture/'additional_placements/additional_placement_capture.json').is_file():
                    raise ValueError('Editable profile is missing additional placement capture; recapture with this build')
                publish_editable(a.capture,a.output)
                failure_stage = 'bo3_materials'
                status('BO4: staging BO3 materials and conflict review',97)
                from publish_bo4_editable_workflow import stage_bo3_materials
                materials = stage_bo3_materials(a.output,bo3_root=a.bo3_root,enabled=not a.no_bo3_materials)
                failure_stage = 'saved_verification'
                from verify_saved_export import verify as verify_published
                if verify_published(a.output/'metadata/export_report.json')['status'] != 'passed':
                    raise ValueError('Final editable handoff integrity verification failed')
                status('Editable map saved; BO3 materials: '+materials['status']+'; open START_HERE.txt',100,status='exported_with_review',output=str(a.output))
            return result
        status('Checking verified capture')
        owners=json.loads((a.capture/'collision_world_instances.json').read_text())
        key=int(owners['map_hash'],16)
        from cw_collision_names import hash63
        resolved=a.map_path.replace('\\','/')
        name=a.map_name or map_name(key,resolved)
        if not re.fullmatch('[A-Za-z0-9_-]+',name):name='cw_map_'+format(key,'016x')
        work=a.capture/'radiant_work';work.mkdir(exist_ok=False)
        reference=json.loads((TOOLS_ROOT / 'black_ops_3/reference/bo3_reference.json').read_text())
        tool_gdt=work/'tool_materials.gdt'
        tool_gdt.write_text('{\n'+''.join('"'+m['name']+'" ( "material.gdf" ) { "noDraw" "'+m['properties'].get('noDraw','0')+'" }\n'
            for m in reference['materials'])+'}\n')
        log=(a.capture/'radiant_conversion.log').open('w',encoding='utf-8')
        class ProgressLog(io.TextIOBase):
            pending=''
            def write(self,text):
                log.write(text);log.flush();self.pending+=text
                while '\n' in self.pending:
                    line,self.pending=self.pending.split('\n',1)
                    match=re.match(r'(Hulls|Placements): (\d+)/(\d+)',line)
                    if match:status(line,100*int(match[2])//max(1,int(match[3])))
                return len(text)
            def flush(self):
                if not log.closed:log.flush()
        stream=ProgressLog()
        def run(module,args,stage):
            status(stage);sys.argv=[module,*map(str,args)]
            with contextlib.redirect_stdout(stream):__import__(module).main()
        normalized=work/'normalized';geometry=work/'geometry';staged=work/'final'
        run('prepare_cw_native_brush_capture',[a.capture,'--map',name,'--verified-map-hash',format(key,'x'),'--output',normalized],'Checking brush ownership and placements')
        run('export_cw_radiant_brushes',[normalized,'--output',geometry,'--gdt',tool_gdt,'--max-faces','12','--cleanup-world-tolerance','0.01','--halfspace-partitions','--canonical-planes','--recombine-max-faces','32'],'Building and reconstructing brush hulls')
        assignments=None
        if a.auto_types:
            status('Selecting BO3 brush and tool types from captured properties')
            from assign_cw_bo3_types import apply
            assignments=apply(normalized,a.capture,reference,geometry)
        else:
            # The stock catalogue and captured comparison data travel with
            # every export, including runs that keep legacy material choices.
            from assign_cw_bo3_types import build_assignments
            assignments=build_assignments(normalized,a.capture,reference)
        run('separate_cw_tool_surface_projections',[geometry,'--output',staged,'--gdt',tool_gdt],'Writing Radiant tool surfaces')
        (staged/'material_assignments.json').write_text(json.dumps(assignments,indent=2),encoding='utf-8')
        volumes=None
        if a.trigger_capture:
            status('Writing separate trigger and volume prefabs')
            from export_cw_bo3_trigger_entities import export as export_entities
            with contextlib.redirect_stdout(stream):volumes=export_entities(a.trigger_capture,name,staged,reference,expected_hash=key)
        status('Verifying complete brush coverage')
        capture=json.loads((normalized/'capture.json').read_text());m=json.loads((staged/'collision_metadata.json').read_text())
        expected={(i['collision_world'],i['instance_index'],i['model_index'],bi) for i in capture['instances'] for bi in range(capture['models'][i['model_index']]['brush_count'])}
        actual={}
        for row in m['rows']:
            k=(row['collision_world'],row['instance_index'],row['collision_asset_index'],row['brush_index'])
            actual.setdefault(k,[]).append(row['partition_piece'])
        if set(actual)!=expected or any(sorted(ids)!=list(range(len(ids))) for ids in actual.values()):raise ValueError('Brush coverage verification failed')
        if len(m['partition_certificates'])!=capture['summary']['unique_brushes']:raise ValueError('Missing hull certificates')
        if not expected:raise ValueError('No supported placed brushes; no prefab exported')
        target=staged/(name+'_brush_collision.map')
        if sha(target)!=m['map_sha256']:raise ValueError('Map integrity check failed')
        from split_cw_brush_roles import split as split_brush_roles
        status('Separating collision clips from other brush roles')
        brush_prefabs=split_brush_roles(staged,reference)
        report=dict(schema='greyhound-cw-radiant-v11',status='exported',map=name,map_hash=owners['map_hash'],name_resolved=not name.startswith('cw_map_'),
            map_file=target.name,summary=m['summary'],bounded_cleanup=m['bounded_cleanup'],all_placed_brushes_present=True,
            source_capture=str(a.capture),converter_manifest_sha256=sha(HERE/'manifest.json'),map_sha256=sha(target),
            scope='Supported brush hulls only; other collision mesh layouts and render models are not included.',
            compiler_validated=False,compile_note='Prefab export only. No BO3 map host, compilation, lighting or linking was performed.')
        report['automatic_materials']=dict(assignments['summary'],enabled=a.auto_types)
        report['trigger_entities']=volumes['summary'] if volumes else {'enabled':False}
        report['bo3_reference_sha256']=sha(TOOLS_ROOT / 'black_ops_3/reference/bo3_reference.json')
        report['scope']='Brush collision and optional supported trigger/volume entities. Render models, unsupported layouts and gameplay scripts are separate.'
        report['primary_map_file']=target.name
        report['prefabs']=brush_prefabs
        report['summary']['collision_clip_brushes']=brush_prefabs['brushes_clips']['brushes']
        report['summary']['other_brushes']=brush_prefabs['other_brushes']['brushes']
        report['summary']['nonblocking_reference_brushes']=brush_prefabs['reference_brushes']['brushes']
        report['role_split']=json.loads((staged/'collision_metadata.json').read_text())['role_split']
        report['all_placed_brushes_present_across_prefabs']=True
        if volumes is not None:
            report['prefabs'].update(volumes['map_files'])
        report['prefab_layout']='separate_world_space_prefabs'
        if (a.capture/'model_collision_owners.json').exists():
            status('Writing individual model-local collision maps')
            from export_cw_model_collmaps import export as export_collmaps
            collmaps_root=a.collmaps_root or a.output.parents[2]/'collmaps'
            report['model_collmaps']=export_collmaps(normalized,a.capture,geometry,assignments,
                collmaps_root/'black_ops_cw'/name,reference)
        # The float-triangle branch is a second collision representation, not a
        # brush one. It ships as OBJ beside the prefabs so it can never be
        # mistaken for Radiant geometry or compiled as such.
        if a.float_triangles:
            status('Writing captured float collision triangles')
            from export_cross_map_cw_geometry import write_float_mesh_obj
            surfaces=staged/'collision_surfaces';surfaces.mkdir(parents=True,exist_ok=True)
            models=json.loads((a.capture/'clip_map_models.json').read_text())['models']
            document=write_float_mesh_obj(a.capture,models,surfaces)
            # Relative to its sidecar; publishing moves this directory.
            document['obj']='float-collision-triangles.obj'
            (surfaces/'float-collision-index.json').write_text(json.dumps(document,indent=2))
            report['float_collision_triangles']={k:v for k,v in document.items() if k!='models'}
            report['float_collision_triangles'].update(folder='metadata/collision_surfaces',
                obj='metadata/collision_surfaces/float-collision-triangles.obj',
                format='obj_reference_geometry_not_radiant_brushes',
                coordinates='source_capture_coordinates_no_placement_applied',
                compiled=False)
        status('Verifying stock materials and embedding reference data')
        from stock_material_metadata import write_stock_metadata
        embedded=write_stock_metadata(staged,reference,assignments)
        report['prefabs'].update(json.loads((staged/'collision_metadata.json').read_text()).get('prefabs',{}))
        for prefab in report['prefabs'].values():
            prefab['sha256']=sha(staged/prefab['file'])
        report['map_sha256']=sha(target)
        report['embedded_data']={name:dict(entry,file='metadata/'+entry['file']) for name,entry in embedded.items()}
        report['stock_materials_only']=True
        status('Checking final brush faces and writing ordered corner metadata')
        from cw_brush_reconstruction import write_face_audit
        face_audit,face_files=write_face_audit(geometry,staged)
        report['reconstruction']=m['reconstruction']
        report['face_audit']={key:face_audit[key] for key in ('counts','maximum','all_final_map_brushes_checked','polygon_status','render_associations')}
        report['embedded_data'].update(face_files)
        # Render patches carry captured material/UV attributes, so they are
        # published after the collision-only stock substitution and face audit.
        # Never rewrite an unavailable visible material into invisible clip.
        from export_cw_render_surfaces import export as export_render
        supplied=a.surfaces or (a.capture/'verified_render_surfaces.jsonl' if (a.capture/'verified_render_surfaces.jsonl').is_file() else None)
        status('Publishing verified render surfaces and texture-transfer status')
        transfer,render_prefabs,render_files=export_render(normalized,staged,supplied)
        report['texture_transfer']=transfer
        report['prefabs'].update(render_prefabs);report['embedded_data'].update(render_files)
        report['collision_stock_materials_only']=True
        report['stock_materials_only']=not render_prefabs
        report['stock_material_audit_scope']='Collision, tool, trigger and volume prefabs; render surface materials are preserved separately in render_transfer.json.'
        (staged/'export_report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
        shutil.copy2(HERE/'manifest.json',staged/'converter_manifest.json')
        log.close();a.output.parent.mkdir(parents=True,exist_ok=True);publish(staged,a.output)
        status('Export complete: '+str(len(report['prefabs']))+' separate prefab(s) in '+str(a.output),100,status='exported',output=str(a.output),map_file=report['primary_map_file'],prefabs=report['prefabs'])
        return 0
    except Exception as error:
        if not output_owned:
            print('Brush export preflight failed: '+str(error),file=sys.stderr)
            return 1
        if a.profile == 'bo3_editable':
            report_path = a.output/'metadata/export_report.json'
            if report_path.is_file():
                report = json.loads(report_path.read_text(encoding='utf-8-sig'))
                if failure_stage == 'bo3_materials':
                    report['bo3_materials'] = dict(report.get('bo3_materials',{}),status='failed',error=str(error))
                else:
                    report['editable_workflow'] = dict(status='failed',profile=a.profile,error=str(error),stage=failure_stage)
                report_path.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
        (a.capture/'radiant_error.log').write_text(traceback.format_exc(),encoding='utf-8')
        status(('BO3 material staging failed: ' if failure_stage == 'bo3_materials' else 'Brush export failed: ')+str(error),0,status='failed',failure_stage=failure_stage)
        return 1

if __name__=='__main__':sys.exit(main())
