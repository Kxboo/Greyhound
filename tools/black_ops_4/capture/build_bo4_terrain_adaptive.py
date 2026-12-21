"""Deterministic, stitched per-source-cell terrain refinement; no material baking.

Outputs inch-space NPZ meshes. Planning covers a whole sector before emitting
chunks, so adjacent chunks independently use identical shared-edge coordinates.
Measured tolerance is explicitly finite-stencil/sample evidence, not a supremum
certificate for layered displacement or native GPU tessellator parity.
"""
from pathlib import Path
import argparse, json, struct, sys, time, hashlib
import numpy as np
sys.dont_write_bytecode=True
CAPTURE=(Path(__file__).resolve().parent if (Path(__file__).resolve().parent/'bo4_terrain_gbuffer.py').is_file()
         else Path.cwd())          # (2026-12-06) no folder of the author's PC: run it from the capture folder
sys.path.insert(0,str(CAPTURE))
from bo4_terrain_gbuffer import TerrainScene
from build_bo4_terrain_cast import load_grid, height_normal

class BaseSurfaceScene:
    """Height-only scene avoids material-array allocation for render-time displacement."""
    base_surface=True
    def __init__(self,package,sector):
        self.package=Path(package);self.sector=json.loads((self.package/f'capture/sectors/sector_{sector}/sector.json').read_text());s=self.sector
        if s.get('local_to_world'):raise NotImplementedError('Rotated sector requires native UV transform')
        self.n=s['grid_samples'];self.ups=s['units_per_sample'];self.origin=np.asarray(s['world_xy_origin'],float);self.tiles=s['tiles_across'];self.tile_size=(self.n-1)*self.ups/self.tiles
        h=s['height'];self.heights=np.fromfile(self.package/h['file'],'<u2').reshape(h['height'],h['width']).astype(float)/65535
        self.height_bias=s['world_height_bias'];self.height_range=h['scale']*65535;self.cb2=np.zeros((34,4));self.cb2[30]=[h['width'],h['height'],self.n/h['width'],0]
        self.records=[];self.masks=np.zeros((self.tiles,self.tiles),np.uint16)
    surface_height=TerrainScene.surface_height
    def displaced_height(self,x,y):return self.surface_height(x,y)

def save(path,data):
    path=Path(path);tmp=path.with_suffix(path.suffix+'.tmp')
    tmp.write_text(json.dumps(data,indent=2)+'\n');tmp.replace(path)

def triangle_interpolate(h,u,v):
    n=h.shape[-1]-1
    ci=np.minimum(np.floor(u*n).astype(int),n-1);cj=np.minimum(np.floor(v*n).astype(int),n-1)
    fu=u*n-ci;fv=v*n-cj;k=np.arange(len(h))[:,None]
    a,b,c,d=h[k,cj,ci],h[k,cj,ci+1],h[k,cj+1,ci+1],h[k,cj+1,ci]
    return np.where(fv<=fu,(1-fu)*a+(fu-fv)*b+fv*c,(1-fv)*a+fu*c+(fv-fu)*d)

def plan_sector(scene,folder,tolerance=.1,max_depth=4,batch_cells=32):
    sid=scene.sector['sector'];plan=folder/f'sector_{sid}_plan.npz';reportpath=folder/f'sector_{sid}_plan.json'
    fingerprint=hashlib.sha256(json.dumps(scene.sector,sort_keys=True).encode()).hexdigest()
    settings=dict(tolerance_inches=tolerance,max_depth=max_depth,batch_cells=batch_cells,source_sector_json_sha256=fingerprint,base_surface=bool(getattr(scene,'base_surface',False)))
    if plan.exists():
        report=json.loads(reportpath.read_text());assert report['settings']==settings
        with np.load(plan) as z:return z['depth'].copy(),z['solid'].copy(),report
    base,rawsolid=load_grid(scene.package,scene.sector);solid=rawsolid[:-1,:-1]
    cross=abs(base[:-1,:-1]+base[1:,1:]-base[:-1,1:]-base[1:,:-1])/4
    depth=np.minimum(np.ceil(np.log2(np.maximum(1,np.sqrt(cross/tolerance)))),max_depth).astype(np.uint8)
    depth[~solid]=0;residual=cross/(4.**depth)
    active_bits=0
    for k,rec in enumerate(scene.records):
        flags=struct.unpack_from('<I',rec,52)[0];amount=struct.unpack_from('<e',rec,54)[0]
        if flags&2 and amount!=0:active_bits|=1<<k
    # Mask coordinates follow the same node/tile indexing used by TerrainScene.
    jj,ii=np.indices(solid.shape);maskj=np.minimum((jj*scene.ups/scene.tile_size).astype(int),scene.tiles-1);maski=np.minimum((ii*scene.ups/scene.tile_size).astype(int),scene.tiles-1)
    active=solid & ((scene.masks[maskj,maski].astype(np.uint64)&active_bits)!=0)
    remaining=active.copy();evaluated=0;start=time.time()
    for level in range(max_depth+1):
        js,is_=np.nonzero(remaining & (depth==level));n=2**level
        axis=np.arange(2*n+1)/(2*n);u,v=np.meshgrid(axis,axis);u,v=u.ravel(),v.ravel()
        for begin in range(0,len(is_),batch_cells):
            ci,cj=is_[begin:begin+batch_cells],js[begin:begin+batch_cells]
            x=scene.origin[0]+(ci[:,None]+u)*scene.ups;y=scene.origin[1]+(cj[:,None]+v)*scene.ups
            truth=scene.displaced_height(x,y).astype(float).reshape(-1,2*n+1,2*n+1)
            coarse=truth[:,::2,::2]
            err=abs(truth.reshape(len(ci),-1)-triangle_interpolate(coarse,u,v)).max(axis=1)
            analytic=cross[cj,ci]/(n*n);err=np.maximum(err,analytic)
            residual[cj,ci]=err;evaluated+=len(ci)
            fail=err>tolerance
            remaining[cj[~fail],ci[~fail]]=False
            if level<max_depth:depth[cj[fail],ci[fail]]=level+1
            if begin%2048==0:print(f'sector {sid} level {level} cells {begin}/{len(is_)} elapsed {time.time()-start:.1f}s',flush=True)
    base_bound=cross/(4.**depth);unresolved=solid & (residual>tolerance)
    np.savez_compressed(plan,depth=depth,solid=solid,residual_inches=residual,base_bound_inches=base_bound)
    worst=np.argwhere(unresolved);order=np.argsort(residual[unresolved])[::-1][:100];worst=worst[order]
    report=dict(sector=sid,settings=settings,solid_cells=int(solid.sum()),displacement_candidate_cells=int(active.sum()),evaluated_cell_levels=evaluated,
        depth_counts={str(k):int(((depth==k)&solid).sum()) for k in range(max_depth+1)},
        regular_triangle_estimate=int((2*4**depth.astype(np.int64))[solid].sum()),
        unresolved_cells=int(unresolved.sum()),maximum_stencil_or_base_bound_inches=float(residual[solid].max()),
        worst_cells=[dict(grid_cell=[int(i),int(j)],residual_inches=float(residual[j,i]),depth=int(depth[j,i])) for j,i in worst],
        validation_scope=('Bilinear base-height only, with exact per-cell analytic triangle-error bound everywhere. Layered domain displacement intentionally retained for material/render time.' if settings['base_surface'] else 'Exact bilinear base bound at every solid original cell; domain shader on every midpoint/edge-midpoint at each tested regular subdivision in nonzero displacement-mask cells. Displacement maximum between these points is unproven.'),
        native_GPU_vertex_parity=False,continuous_global_tolerance_certified=False)
    save(reportpath,report);return depth,solid,report

def topology(depth,solid,grid,max_depth):
    """Integer sector-grid coordinates; shared original-cell edges use finer neighbor n."""
    i0,j0,i1,j1=map(int,grid);fine=2**(max_depth+1)
    keys=[];lookup={};faces=[];ranges={}
    def vertex(x,y):
        key=(int(x),int(y))
        if key not in lookup:lookup[key]=len(keys);keys.append(key)
        return lookup[key]
    def neighbor_n(i,j,n):
        return max(n,2**int(depth[j,i])) if 0<=j<solid.shape[0] and 0<=i<solid.shape[1] and solid[j,i] else n
    for j in range(j0,j1):
        for i in range(i0,i1):
            if not solid[j,i]:continue
            start=len(faces);n=2**int(depth[j,i]);step=fine//n;x0,y0=i*fine,j*fine
            bottom,right,top,left=(neighbor_n(i,j-1,n),neighbor_n(i+1,j,n),neighbor_n(i,j+1,n),neighbor_n(i-1,j,n))
            for sy in range(n):
                for sx in range(n):
                    ax,ay=x0+sx*step,y0+sy*step;bx,by=ax+step,ay+step
                    bs=fine//bottom if sy==0 else step;rs=fine//right if sx==n-1 else step;ts=fine//top if sy==n-1 else step;ls=fine//left if sx==0 else step
                    polygon=[vertex(x,ay) for x in range(ax,bx,bs)]+[vertex(bx,y) for y in range(ay,by,rs)]+[vertex(x,by) for x in range(bx,ax,-ts)]+[vertex(ax,y) for y in range(by,ay,-ls)]
                    if len(polygon)==4:faces.extend(((polygon[0],polygon[1],polygon[2]),(polygon[0],polygon[2],polygon[3])))
                    else:
                        center=vertex(ax+step//2,ay+step//2)
                        faces.extend((center,a,b) for a,b in zip(polygon,polygon[1:]+polygon[:1]))
            ranges[(i,j)]=(start,len(faces))
    return np.asarray(keys,np.int64),np.asarray(faces,np.int32),ranges,fine

def verify_topology(keys,faces,solid,grid,fine):
    assert len(faces)>0 and faces.min()>=0 and faces.max()<len(keys)
    tri=keys[faces];cross=(tri[:,1,0]-tri[:,0,0])*(tri[:,2,1]-tri[:,0,1])-(tri[:,1,1]-tri[:,0,1])*(tri[:,2,0]-tri[:,0,0]);assert np.all(cross>0)
    i0,j0,i1,j1=map(int,grid);expected=int(solid[j0:j1,i0:i1].sum())*2*fine*fine
    assert int(cross.sum())==expected,'Source solid-cell XY area changed'
    return dict(positive_winding=True,exact_integer_XY_area_preserved=True,source_cutouts_preserved=True)

def sample_mesh_error(scene,positions,faces,ranges,grid,count=512):
    cells=np.array(list(ranges));rng=np.random.default_rng(0x4d414e+scene.sector['sector']*10000+int(grid[0])*31+int(grid[1]));chosen=cells[rng.integers(0,len(cells),count)]
    uv=rng.uniform(.00001,.99999,(count,2));xy=scene.origin+(chosen+uv)*scene.ups
    truth=scene.displaced_height(xy[:,0],xy[:,1]).astype(float);errors=[]
    for k,(cell,p) in enumerate(zip(chosen,xy)):
        start,end=ranges[tuple(cell)];tri=positions[faces[start:end]];a=tri[:,0,:2];b=tri[:,1,:2];c=tri[:,2,:2];d=b-a;e=c-a;q=p-a
        det=d[:,0]*e[:,1]-d[:,1]*e[:,0];w1=(q[:,0]*e[:,1]-q[:,1]*e[:,0])/det;w2=(d[:,0]*q[:,1]-d[:,1]*q[:,0])/det
        hits=np.flatnonzero((w1>=-1e-8)&(w2>=-1e-8)&(w1+w2<=1+1e-8));assert len(hits),'Stitched mesh leaves uncovered solid point'
        hit=hits[0];meshz=(1-w1[hit]-w2[hit])*tri[hit,0,2]+w1[hit]*tri[hit,1,2]+w2[hit]*tri[hit,2,2];errors.append(abs(float(meshz)-truth[k]))
    return dict(independent_random_solid_points=count,maximum_error_inches=float(max(errors)),p99_error_inches=float(np.quantile(errors,.99)),continuous_global_tolerance_certified=False)

def emit_job(scene,depth,solid,job,folder,max_depth,tolerance):
    dest=folder/(job['name']+'.npz');rp=folder/(job['name']+'.json')
    if dest.exists():return json.loads(rp.read_text())
    keys,faces,ranges,fine=topology(depth,solid,job['grid'],max_depth);check=verify_topology(keys,faces,solid,job['grid'],fine)
    xy=scene.origin+keys.astype(float)*(scene.ups/fine);z=scene.displaced_height(xy[:,0],xy[:,1]).astype(float);positions=np.c_[xy,z]
    normals=height_normal(scene,xy[:,0],xy[:,1]).astype(np.float32);u0,v0,u1,v1=job['box'];uv=np.c_[(xy[:,0]-u0)/(u1-u0),(v1-xy[:,1])/(v1-v0)].astype(np.float32)
    assert np.isfinite(positions).all() and np.isfinite(normals).all()
    validation=sample_mesh_error(scene,positions,faces,ranges,job['grid']);np.savez_compressed(dest,positions_inches=positions,normals=normals,uv=uv,faces=faces,integer_grid_keys=keys,grid_key_denominator=fine,source_grid=job['grid'])
    r=dict(name=job['name'],sector=job['sector'],file=str(dest),vertices=len(positions),triangles=len(faces),source_grid=job['grid'],source_box=job['box'],base_surface=bool(getattr(scene,'base_surface',False)),topology=check,validation=validation,tolerance_inches=tolerance,measured_random_points_passed=validation['maximum_error_inches']<=tolerance,normals_scope='Original pixel shader height-array geometric normal, not displaced surface derivative',unit='inches',boundary_scope='Sector-wide dyadic cell-depth plan and integer global lattice; neighbors across chunk boundaries use identical subdivision points and shader world coordinates. Hole edges remain source cutout boundaries.',native_GPU_vertex_parity=False)
    save(rp,r);return r

def self_test():
    depth=np.array([[0,2],[1,0]],np.uint8);solid=np.ones((2,2),bool)
    keys,faces,ranges,fine=topology(depth,solid,[0,0,2,2],2);verify_topology(keys,faces,solid,[0,0,2,2],fine)
    # Every internal segment appears twice; unmatched segments are true outer boundaries.
    edges=np.sort(np.concatenate((faces[:,[0,1]],faces[:,[1,2]],faces[:,[2,0]])),axis=1);e,c=np.unique(edges,axis=0,return_counts=True);assert c.max()==2
    boundary=keys[e[c==1]];assert np.all(((boundary[:,:,0]==0).all(1)|(boundary[:,:,0]==2*fine).all(1)|(boundary[:,:,1]==0).all(1)|(boundary[:,:,1]==2*fine).all(1)))
    left,_,_,f=topology(depth,solid,[0,0,1,2],2);right,_,_,_=topology(depth,solid,[1,0,2,2],2)
    assert set(map(tuple,left[left[:,0]==f]))==set(map(tuple,right[right[:,0]==f]))
    solid[1,1]=False;k,f,r,den=topology(depth,solid,[0,0,2,2],2);verify_topology(k,f,solid,[0,0,2,2],den)
    # Exact saddle-height bilinear error for regular diagonal triangles.
    h=np.array([[[0.,0.],[0.,4.]]]);value=triangle_interpolate(h,np.array([.5]),np.array([.5]));assert abs(value.item()-1.)==1.
    # Exercise planning, source-domain sampling, stitching, NPZ emission and
    # independent post-stitch interpolation without allocating game textures.
    import tempfile
    class FakeScene:
        sector={'sector':0};package=Path('.');origin=np.array([0.,0.]);ups=1.;tile_size=2.;tiles=1;n=3
        masks=np.ones((1,1),np.uint16);cb2=np.zeros((34,4));cb2[30]=[3,3,1,0]
        record=bytearray(112);struct.pack_into('<I',record,52,2);struct.pack_into('<e',record,54,1.);records=[bytes(record)]
        def surface_height(self,x,y):return np.asarray(x)*np.asarray(y)
        def displaced_height(self,x,y):return self.surface_height(x,y)+.15*np.sin(np.pi*x)*np.sin(np.pi*y)
    global load_grid
    oldload=load_grid;xx,yy=np.meshgrid(np.arange(3),np.arange(3));load_grid=lambda package,sector:(xx*yy,np.ones((3,3),bool))
    try:
        with tempfile.TemporaryDirectory(prefix='adaptive_test_',dir=Path(__file__).parent) as temporary:
            folder=Path(temporary);scene=FakeScene();depth,solid,report=plan_sector(scene,folder,.1,4,2);assert report['unresolved_cells']==0
            a=emit_job(scene,depth,solid,dict(name='left',sector=0,grid=[0,0,1,2],box=[0,0,1,2]),folder,4,.1)
            b=emit_job(scene,depth,solid,dict(name='right',sector=0,grid=[1,0,2,2],box=[1,0,2,2]),folder,4,.1)
            assert a['validation']['maximum_error_inches']<=.1 and b['validation']['maximum_error_inches']<=.1
            with np.load(folder/'left.npz') as la,np.load(folder/'right.npz') as rb:
                av=la['positions_inches'];bv=rb['positions_inches'];assert set(map(tuple,av[av[:,0]==1]))==set(map(tuple,bv[bv[:,0]==1]))
    finally:load_grid=oldload
    print('PASS: stitched internal edges, cross-chunk boundary keys, positive winding, exact cutout area, bilinear bound')

def main():
    p=argparse.ArgumentParser();p.add_argument('--package',type=Path);p.add_argument('--bake-plan',type=Path);p.add_argument('--output',type=Path);p.add_argument('--sector',type=int,action='append');p.add_argument('--tolerance',type=float,default=.1);p.add_argument('--max-depth',type=int,default=4);p.add_argument('--batch-cells',type=int,default=32);p.add_argument('--job',action='append');p.add_argument('--plan-only',action='store_true');p.add_argument('--base-surface','--base-only',action='store_true');p.add_argument('--triangle-budget',type=int,default=0);p.add_argument('--self-test',action='store_true');a=p.parse_args()
    if a.self_test:return self_test()
    assert a.package and a.bake_plan and a.output and 0<=a.max_depth<=8 and a.tolerance>0
    a.output.mkdir(parents=True,exist_ok=True);jobs=[j for j in json.loads(a.bake_plan.read_text())['jobs'] if j['nonempty']];selected=set(a.sector or sorted({j['sector'] for j in jobs}));results=[];plans=[]
    for sid in sorted(selected):
        scene=BaseSurfaceScene(a.package,sid) if a.base_surface else TerrainScene(a.package,sid);depth,solid,report=plan_sector(scene,a.output,a.tolerance,a.max_depth,a.batch_cells);plans.append(report)
        if a.plan_only:
            save(a.output/'planning_manifest.json',dict(plans=plans,source_package=str(a.package),continuous_global_tolerance_certified=False));continue
        if a.triangle_budget and report['regular_triangle_estimate']>a.triangle_budget:
            raise RuntimeError(f'Sector {sid} regular triangle estimate exceeds requested budget; plan saved, no geometry dropped or emitted')
        for job in jobs:
            if job['sector']!=sid or a.job and job['name'] not in a.job:continue
            r=emit_job(scene,depth,solid,job,a.output,a.max_depth,a.tolerance);results.append(r);print(json.dumps(dict(name=r['name'],vertices=r['vertices'],triangles=r['triangles'],validation=r['validation'])),flush=True)
            save(a.output/'manifest.json',dict(settings=dict(tolerance=a.tolerance,max_depth=a.max_depth),source_package=str(a.package),source_bake_plan=str(a.bake_plan),plans=plans,jobs=results,complete=False))
    save(a.output/'manifest.json',dict(settings=dict(tolerance=a.tolerance,max_depth=a.max_depth),source_package=str(a.package),source_bake_plan=str(a.bake_plan),plans=plans,jobs=results,complete=True,vertices=sum(r['vertices'] for r in results),triangles=sum(r['triangles'] for r in results),continuous_global_tolerance_certified=False,native_GPU_vertex_parity=False))

if __name__=='__main__':main()
