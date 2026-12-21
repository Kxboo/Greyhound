r"""Survey of Cold War techsets: what each one writes to the G-buffer (render targets, write masks, blend), from a patched zone.

    python tools/survey_decal_writes.py <cw_offline_probe>/zone_<name>.patched.zone      -> state_techset_<name>.json beside it

Then: python tools/build_rules.py --decal-writes <state_techset_*.json ...>  extends rules/cw_decal_writes.json (the decal type follows what
Cold War writes). Needs the zone's walk (walk/<name>.tsv.refs.bin) and shader list (<name>.shaders.json). Written 2026-11-28 (live research of
mp_sm_vault + core_common: 174 decal techsets); kept here so the table can be extended to other zones.
"""
import sys, numpy as np, struct, collections, json, os, os
Z=sys.argv[1]; W=os.path.join(os.path.dirname(Z),'walk',os.path.basename(Z).replace('.patched.zone','.tsv'))
raw=np.memmap(Z,dtype=np.uint8,mode='r')
refs=np.fromfile(W+'.refs.bin',dtype=np.int64).reshape(-1,4)
o=np.argsort(refs[:,0],kind='stable'); rf=refs[o,0]; rt=refs[o,2]
def tgt(f):
    i=int(np.searchsorted(rf,f,side='right'))-1
    return int(rt[i]) if i>=0 and rf[i]==f else None
def u64(o): return struct.unpack_from('<Q',raw,o)[0]
def u32(o): return struct.unpack_from('<I',raw,o)[0]
sh={s['offset']:s for s in json.load(open(Z.replace('.patched.zone','.shaders.json')))}
def osig(off,size):
    b=bytes(raw[off:off+size]); n=struct.unpack_from('<I',b,28)[0]
    for i in range(n):
        co=struct.unpack_from('<I',b,32+4*i)[0]; fcc=b[co:co+4]
        if fcc in (b'OSG1',b'OSGN'):
            d=co+8; cnt=struct.unpack_from('<I',b,d)[0]; res=[]
            for e in range(cnt):
                if fcc==b'OSG1':
                    eo=d+8+e*32; stream,nameoff,semidx,sysval,comp,reg,mask,rw=struct.unpack_from('<IIIIIIBB',b,eo)
                else:
                    eo=d+8+e*24; nameoff,semidx,sysval,comp,reg,mask,rw=struct.unpack_from('<IIIIIBB',b,eo)
                nm=b[d+nameoff:b.index(b'\0',d+nameoff)].decode()
                res.append('%s%d:%s/%s'%(nm.replace('SV_Target','T'),semidx,''.join('xyzw'[k] for k in range(4) if mask>>k&1),''.join('xyzw'[k] for k in range(4) if rw>>k&1)))
            return res
    return None
pos=np.fromfile(W+'.list.bin',dtype=np.int64)
ents=np.frombuffer(raw[0:0],dtype=np.uint8)
want=set(int(x,16)&((1<<60)-1) for x in sys.argv[2:]) if len(sys.argv)>2 else None
out=[]
seen=set()
for p in pos:
    p=int(p)
    if p<0 or p+0x18+8*17>len(raw): continue
    h=u64(p)
    if h>>63: continue
    hh=h&((1<<60)-1)
    if want is not None and hh not in want: continue
    if hh in seen: continue
    seen.add(hh)
    for k in range(17):
        if not u64(p+0x18+8*k): continue
        P=tgt(p+0x18+8*k)
        if P is None or P+0x80>len(raw): continue
        n=int(raw[P+0x6e])
        if n>4: continue
        L=tgt(P+0x70); T=tgt(P+0x28)
        if T is None or L is None: continue
        SB=tgt(T); PSr=tgt(T+0x18)
        ps=None
        if PSr is not None:
            for d in (8,):
                q=tgt(PSr+d)
                if q in sh: ps=(q,osig(q,sh[q]['size']),sh[q]['textures'])
        if SB is None: continue
        pass
        out.append(dict(ts='%x'%hh,k=k,nrt=int(n),rts=bytes(raw[L:L+8*n]).hex(' ') if n else '',sb=bytes(raw[SB:SB+0x38]).hex(' '),ps=ps))
# (2026-12-06) written BESIDE THE ZONE, as the head says. It was sys.argv[0].replace('survey_state.py', ...): after the file was renamed, the
# replace matched nothing and the survey was written over this script itself.
OUT=os.path.join(os.path.dirname(os.path.abspath(Z)),'state_%s.json'%os.path.basename(Z).split('.')[0])
assert os.path.abspath(OUT)!=os.path.abspath(sys.argv[0])
json.dump(out,open(OUT,'w'),indent=0)
print(len(out),'pass rows from',len(seen),'techsets ->',OUT)
