"""Minimal CAST reader (nodes, properties, arrays)."""
import struct
import numpy as np
TYPES={b'b':(np.uint8,1),b'h':(np.uint16,1),b'i':(np.uint32,1),b'l':(np.uint64,1),b'f':(np.float32,1),b'd':(np.float64,1),
       b'2v':(np.float32,2),b'3v':(np.float32,3),b'4v':(np.float32,4)}
IDS={b'root':'Root',b'modl':'Model',b'mesh':'Mesh',b'matl':'Material',b'skel':'Skeleton',b'bone':'Bone',b'hair':'Hair',b'blsh':'BlendShape',b'file':'File'}
class Node:
    def __init__(s,ident,hash_,props,children):s.ident,s.hash,s.props,s.children=ident,hash_,props,children
    @property
    def kind(s):return IDS.get(s.ident,s.ident)
    def arr(s,n):
        k,c,r=s.props[n];d,w=TYPES[k];v=np.frombuffer(r,d);return v.reshape(c,w) if w>1 else v
    def str(s,n):
        k,c,r=s.props[n];return r.rstrip(b'\0').decode('utf8','replace')
    def walk(s):
        yield s
        for c in s.children:yield from c.walk()
def read_cast(data):
    magic,ver,count,flags=struct.unpack_from('<4sIII',data)
    assert magic==b'cast'
    def node(off,limit):
        ident,size,h,pc,cc=struct.unpack_from('<4sIQII',data,off);end=off+size;off+=24;props={}
        for _ in range(pc):
            kind,ns,count=struct.unpack_from('<2sHI',data,off);kind=kind.rstrip(b'\0');off+=8
            name=data[off:off+ns].decode();off+=ns
            if kind==b's':stop=data.find(b'\0',off,end)+1
            else:d,w=TYPES[kind];stop=off+count*w*np.dtype(d).itemsize
            props[name]=(kind,count,data[off:stop]);off=stop
        ch=[]
        for _ in range(cc):
            c,off=node(off,end);ch.append(c)
        return Node(ident,h,props,ch),end
    roots=[];off=16
    for _ in range(count):
        n,off=node(off,len(data));roots.append(n)
    return roots
