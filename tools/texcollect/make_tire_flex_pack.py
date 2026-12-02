"""Local wheel-draw census for visual tire flex. Exports numbers, never assets.

Scans the effective archive, including installed custom vehicles. Exact index
signatures shared with a non-wheel draw are excluded. Rims are protected by a
radial rubber mask; the steering wheel never qualifies as a road wheel.
"""
from pathlib import Path
import argparse,collections,hashlib,json,math,re,struct,sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from psarc import Psarc
from make_headlight_pack import resources,u16,u32,span,signature,atomic_write
CLASSES=('bike','atv','buggy','rallycar','racetruck','mudplugger','bigrig','monster')
WHEEL=re.compile(r'\|WHEEL_(?!(?:SPARE|STEER)(?:\||$))[A-Z][A-Z0-9]*(?:\||$)',re.I)
MAX_REFS=65535
RUBBER=re.compile(r'tyre|tire|rubber',re.I)
RIGID=re.compile(r'rim|wheel|steel|chrome|metal',re.I)

def resource_dependencies(data):
    directory=u32(data,16+u32(data,8));count=u32(data,directory+24)
    cursor=directory+52+u32(data,directory+36)+u32(data,directory+40);result={}
    if count>200000:raise ValueError('Resource count')
    for _ in range(count):
        uid=span(data,cursor+2,6);cursor+=16;n=u16(data,cursor);cursor+=2
        result[uid]=[span(data,cursor+8*i,8) for i in range(n)];cursor+=8*n
        for width in (4,4):n=u16(data,cursor);cursor+=2+n*width;span(data,cursor,0)
    return result

def wheel_shape(points):
    if not points or any(not math.isfinite(v) or abs(v)>20 for p in points for v in p):raise ValueError('Invalid wheel positions')
    radius=max(math.hypot(p[1],p[2]) for p in points)
    lo=min(p[0] for p in points);hi=max(p[0] for p in points)
    if not .09<=radius<=3 or not .01<=hi-lo<=4*radius:raise ValueError('Unsupported native wheel geometry')
    return ((lo+hi)*.5,0.,0.,radius,(hi-lo)*.5)

def draw_groups(sections,dependencies=None):
    vb={};ib={}
    materials={uid:names for kind,uid,names,body in sections if kind==7}
    for kind,uid,names,body in sections:
        if kind==3:vb[uid]=body
        if kind==4 and u32(body,4)==2:
            count=u32(body,8);ib[uid]=struct.unpack('>%dH'%count,span(body,12,2*count))
    for kind,uid,names,body in sections:
        if kind!=8:continue
        wheel=any(WHEEL.search(n) for n in names)
        groups=u16(body,8);base=14 if groups else 10
        labels=[materials.get(key[2:],[]) for key in (dependencies or {}).get(uid,[]) if key[:2]==b'\0\7']
        node=next((WHEEL.search(n).group(0).strip('|') for n in names if WHEEL.search(n)),None)
        for g in range(max(1,groups)):
            at=base+44*g;span(body,at,44)
            if body[at:at+6]!=bytes.fromhex('005004000003') or body[at+13:at+15]!=b'\0\4':continue
            vertex=vb.get(body[at+6:at+12]);index=ib.get(body[at+15:at+21])
            if vertex is None or index is None:continue
            start,count=u32(body,at+31),u32(body,at+35)
            if start>len(index) or count>len(index)-start:raise ValueError('Wheel index extent')
            refs=[x for x in index[start:start+count] if x!=65535]
            if not 3<=len(refs)<=MAX_REFS:continue
            key=signature(refs);points=[]
            if wheel:
                stride,nverts=u32(vertex,4),u32(vertex,8)
                # The native vehicle converter retains these original packed
                # declarations: position is a BE half3 at byte zero. Runtime
                # independently requires RSX half3 and exact positions/radius.
                if stride not in (26,30) or len(vertex)<12+stride*nverts:continue
                for vi in set(refs):
                    if vi>=nverts:raise ValueError('Wheel vertex extent')
                    points.append(struct.unpack('>3e',span(vertex,12+vi*stride,6)))
            names=labels[g] if g<len(labels) else []
            material=' '.join(names)
            kind='rubber' if RUBBER.search(material) else 'rigid' if RIGID.search(material) else 'unknown'
            yield wheel,node,key,points,kind

def package_draws(data):return draw_groups(resources(data),resource_dependencies(data))

def collect(archive):
    positive={};negative=set();stats=collections.Counter();classes=collections.Counter();model_keys={}
    for member,index in archive.members():
        match=re.fullmatch(r'/packed_vehicles/('+'|'.join(CLASSES)+r')\d{2}\.rpk',member,re.I)
        if not match:continue
        category=match[1].lower();parts=list(package_draws(archive.read(index)))
        nodes=collections.defaultdict(list)
        rigid=collections.defaultdict(float);rubber=set()
        for wheel,node,key,points,kind in parts:
            if wheel:nodes[node].extend(points)
            else:negative.add(key)
            if wheel and kind=='rigid':rigid[node]=max(rigid[node],max(math.hypot(p[1],p[2]) for p in points))
            if wheel and kind=='rubber':rubber.add(node)
        shapes={}
        for node,points in nodes.items():
            try:shapes[node]=wheel_shape(points)
            except ValueError:stats['unsupported_wheels']+=1
        valid=set()
        for wheel,node,key,points,kind in parts:
            if not wheel or node not in shapes:continue
            shape=shapes[node];radius=shape[3]
            if kind=='rigid':continue
            if max(math.hypot(p[1],p[2]) for p in points)<radius*.88:continue
            inner=max(.65,min(.95,rigid[node]/radius+.025)) if node in rubber else .95
            row=(CLASSES.index(category),*shape,inner)
            # A signature can name several mirrored/LOD instances. Their
            # measured radius/width must agree; the draw provides axle-centre
            # offset independently below, so x may change sign across sides.
            row=(row[0],abs(row[1]),*row[2:])
            if key in positive and any(abs(x-y)>max(.005,.025*radius) for x,y in zip(positive[key][:-1],row[:-1])):
                negative.add(key);stats['conflicting_shapes']+=1
            else:
                if key in positive:row=(*row[:-1],max(row[-1],positive[key][-1]))
                positive[key]=row;valid.add(key)
        stats['packages']+=1
        model_keys[member]=(category,valid)
    safe={key:value for key,value in positive.items() if key not in negative}
    models=[name for name,(category,keys) in model_keys.items() if keys&safe.keys()]
    for name in models:classes[model_keys[name][0]]+=1
    unsupported=[name for name in model_keys if name not in models]
    stats.update(signatures=len(safe),ambiguous_excluded=len(set(positive)&negative),covered_models=len(models))
    if not safe or len(safe)>8192:raise ValueError('No bounded tire catalog')
    return safe,dict(stats,classes=dict(classes),models=models,unsupported_models=unsupported)

def table(keys):
    # x-centre sign is read from the actual draw's vertices; numerical geometry
    # descriptors only, no mesh positions, indices, textures or shader bytes.
    return ('TIRES 2\n'+''.join(('%d %016x %d '+('%.9g '*6).rstrip()+'\n')%(count,key,*row) for (count,key),row in sorted(keys.items()))).encode('ascii')

def build(archive,out):
    keys,details=collect(archive);out=Path(out);out.mkdir(parents=True,exist_ok=True)
    data=table(keys);atomic_write(out/'tires.tsv',data)
    details.update(schema=2,sha256=hashlib.sha256(data).hexdigest(),game_meshes_exported=False)
    atomic_write(out/'tires.json',(json.dumps(details,indent=2)+'\n').encode())
    return details

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--psarc',required=True);p.add_argument('--out',required=True);args=p.parse_args()
    archive=Psarc(args.psarc)
    try:details=build(archive,args.out)
    finally:archive.f.close()
    print('Tire flex:',details['signatures'],'exact draws;',details['classes'])
if __name__=='__main__':main()
