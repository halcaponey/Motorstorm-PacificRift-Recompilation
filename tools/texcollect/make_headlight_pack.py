"""Match front lamps in a local game archive; export draw signatures, never meshes.
Unknown layouts abort before replacing the catalog. Every other vehicle mesh is
included in a negative census so shared/ambiguous signatures cannot emit light.
"""
from pathlib import Path
import argparse,collections,hashlib,json,os,re,struct,sys,tempfile
sys.path.insert(0,str(Path(__file__).resolve().parent))
from psarc import Psarc

MAX_REFS=4096
MAX_SIGNATURES=4096
FRONT=re.compile(r'(?:LIGHT|BULB)_(?:FL|FR|F)(?:_|\||$)',re.I)

def span(data,offset,size):
    if offset<0 or size<0 or offset>len(data) or size>len(data)-offset:raise ValueError('Resource extent')
    return data[offset:offset+size]

def u16(data,offset):return struct.unpack('>H',span(data,offset,2))[0]
def u32(data,offset):return struct.unpack('>I',span(data,offset,4))[0]

def resources(data):
    if span(data,0,8)!=b'EVOSBIG ':raise ValueError('Resource pack magic')
    directory=u32(data,16+u32(data,8))
    if span(data,directory,8)!=b'EVOSBIG ':raise ValueError('Resource directory magic')
    count=u32(data,directory+24);names_size=u32(data,directory+36);paths_size=u32(data,directory+40)
    if count>200000:raise ValueError('Resource count')
    cursor=directory+52;names=span(data,cursor,names_size);cursor+=names_size+paths_size
    result=[]
    for _ in range(count):
        size=u32(data,cursor+8);offset=u32(data,cursor+12);cursor+=16
        depends=u16(data,cursor);cursor+=2+8*depends
        n=u16(data,cursor);cursor+=2;labels=[]
        for i in range(n):
            begin=u32(data,cursor+4*i)
            if begin>=len(names):raise ValueError('Resource name extent')
            end=names.find(b'\0',begin)
            if end<0:raise ValueError('Unterminated resource name')
            labels.append(names[begin:end].decode('latin1'))
        cursor+=4*n;paths=u16(data,cursor);cursor+=2+4*paths;span(data,cursor,0)
        resource=span(data,offset,size)
        if len(resource)<16 or resource[:8]!=b'EVOSBIG ':raise ValueError('Resource section magic')
        result.append((u16(resource,8),resource[10:16],labels,resource[16:]))
    return result

def signature(indices):
    h=1469598103934665603
    for value in [len(indices),*indices]:
        for byte in struct.pack('<I',value):h=((h^byte)*1099511628211)&0xffffffffffffffff
    return len(indices),h

def mesh_signatures(sections, max_refs=MAX_REFS):
    ib={};vb={};seen=set()
    for kind,uid,names,body in sections:
        if uid in seen:raise ValueError('Duplicate resource identity')
        seen.add(uid)
        if kind==4:
            if u32(body,4)!=2:continue
            count=u32(body,8);ib[uid]=struct.unpack('>%dH'%count,span(body,12,2*count))
        elif kind==3:vb[uid]=u32(body,8)
    for kind,uid,names,body in sections:
        if kind!=8:continue
        groups=u16(body,8);base=14 if groups else 10
        front=any(FRONT.search(n) for n in names) and not any(re.search('DEAD|DAMAGED',n,re.I) for n in names)
        for group in range(max(1,groups)):
            i=base+44*group;span(body,i,44)
            if body[i:i+6]!=bytes.fromhex('005004000003') or body[i+13:i+15]!=bytes.fromhex('0004'):
                raise ValueError('Unknown mesh draw layout')
            vertex=body[i+6:i+12];index=body[i+15:i+21]
            if vertex not in vb or index not in ib:raise ValueError('Unknown mesh buffer interface')
            start=u32(body,i+31);count=u32(body,i+35)
            if start>len(ib[index]) or count>len(ib[index])-start:raise ValueError('Mesh index extent')
            indices=[v for v in ib[index][start:start+count] if v!=65535]
            if indices and max(indices)>=vb[vertex]:raise ValueError('Mesh vertex extent')
            if 3<=len(indices)<=max_refs:yield front,signature(indices)

def collect(archive,read_resources=resources):
    positive=collections.Counter();negative=set();models=0
    for member,index in archive.members():
        if not member.lower().startswith('/packed_vehicles/') or not member.lower().endswith('.rpk'):continue
        try:
            for front,key in mesh_signatures(read_resources(archive.read(index))):
                if front:positive[key]+=1
                else:negative.add(key)
        except (ValueError,struct.error) as error:raise ValueError(member+': '+str(error)) from error
        models+=1
    safe=sorted(set(positive)-negative)
    if not models or not safe or len(safe)>MAX_SIGNATURES:raise ValueError('No valid bounded headlight catalog')
    return safe,{'models':models,'front_signatures':len(positive),'safe_signatures':len(safe),'ambiguous_excluded':len(set(positive)&negative)}

def atomic_write(target,data):
    with tempfile.NamedTemporaryFile(prefix=target.name+'.',suffix='.tmp',dir=target.parent,delete=False) as file:
        temporary=Path(file.name);file.write(data)
    try:os.replace(temporary,target)
    finally:
        if temporary.exists():temporary.unlink()

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--psarc',type=Path,required=True);parser.add_argument('--out',type=Path,required=True)
    args=parser.parse_args();archive=Psarc(str(args.psarc))
    try:keys,details=collect(archive)
    finally:archive.f.close()
    table=('HEADLIGHTS 1\n'+''.join('%d %016x\n'%key for key in keys)).encode('ascii')
    details.update({'version':1,'catalog_sha256':hashlib.sha256(table).hexdigest(),'game_meshes_exported':False,
                    'scope':'exact front-lamp index signatures; native title shader/transform interface must also match'})
    args.out.mkdir(parents=True,exist_ok=True)
    atomic_write(args.out/'headlights.tsv',table)
    atomic_write(args.out/'headlights-pack.json',(json.dumps(details,indent=2)+'\n').encode('utf-8'))
    print('Headlights: {safe_signatures} signatures in {models} vehicle packages; {ambiguous_excluded} ambiguous excluded.'.format(**details))
if __name__=='__main__':main()
