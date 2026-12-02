"""Local custom-car ZIPs. No game inputs, scripts or installers are shipped here.

Handling values are applied to private native templates for custom models.
Retail class definitions remain unchanged; custom wheel layouts append named
templates to a private launch copy using the original game parser.
"""
from pathlib import Path,PurePosixPath
from io import BytesIO
import hashlib,json,math,re,shutil,stat,struct,sys,uuid,zipfile,base64
if len(sys.argv)==3 and sys.argv[1]=='--dependencies':sys.path.insert(0,sys.argv[2])
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'vehicle_skins'))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'texcollect'))
import native_livery as native
import skin_codec as skins
from psarc import Psarc
from PIL import Image,ImageOps
sys.path.insert(0,str(Path(__file__).resolve().parent))
import driver_setup
import exhaust_setup
import wheel_layout

LIMIT=512*1024*1024
MODEL=re.compile(r'(bike|atv|buggy|rallycar|racetruck|mudplugger|bigrig|monster)\d{2}')
CLASSES=['bike','atv','buggy','rallycar','racetruck','mudplugger','bigrig','monster']
FIELDS={
 'massKg':(100,20000,'Mass (kg)'), 'engineTorque':(1,5000,'Engine torque'),
 'finalDrive':(.5,10,'Final drive'), 'aerodynamicDrag':(.01,20,'Aerodynamic drag'),
 'maxSteerAngleRadians':(.1,1.4,'Maximum steering angle (rad)'),
 'steerRate':(.1,10,'Steering rate'),'centreOfMassYOffset':(-2,2,'Centre of mass Y offset'),
 'tyreFriction':(.1,4,'Tyre grip'),'wheelRadiusMetres':(.1,2,'Wheel radius (m)'),
 'springFront':(100,500000,'Front suspension spring'), 'springRear':(100,500000,'Rear suspension spring'),
 'shiftTimeSeconds':(.05,2,'Gear change time (s)')}
FIT_FIELDS={
 'frontTrackScale':(.25,2,'Front track scale'),
 'rearTrackScale':(.25,2,'Rear track scale'),
 'suspensionTravelScale':(.2,2,'Suspension travel scale')}
AXLE_FIELDS={'frontWheelRadiusMetres':(.1,2,'Front wheel radius (m)'), 'rearWheelRadiusMetres':(.1,2,'Rear wheel radius (m)'), 'frontWheelMountYOffset':(-2,2,'Front wheel mounting Y offset'), 'rearWheelMountYOffset':(-2,2,'Rear wheel mounting Y offset')}

def sha(data):return hashlib.sha256(data).hexdigest()
def atomic(path,data):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp');temp.write_bytes(data);temp.replace(path)
def json_write(path,value):atomic(path,json.dumps(value,indent=2,ensure_ascii=False).encode())
def checked_stats(value):
    if not isinstance(value,dict) or value.get('schema')!=1 or not isinstance(value.get('values'),dict):raise ValueError('Invalid handling profile fields')
    wheel_layout.checked(value.get('wheelLayout'))
    wheel_layout.checked_fit(value.get('wheelLayout'),value.get('wheelbaseScale',1),value.get('wheelHeightOffsets'))
    keys=set(value['values'])
    if not set(FIELDS)<=keys or keys-set(FIELDS)-set(FIT_FIELDS)-set(AXLE_FIELDS):raise ValueError('Invalid handling profile fields')
    for key,(low,high,label) in {**FIELDS,**FIT_FIELDS,**AXLE_FIELDS}.items():
        if key not in value['values']:continue
        number=value['values'][key]
        if isinstance(number,bool) or not isinstance(number,(int,float)) or not math.isfinite(number) or not low<=number<=high:raise ValueError('Invalid '+label)
    if value.get('wheelLayout')==wheel_layout.TADPOLE and value['values'].get('frontTrackScale',0)!=value['values'].get('rearTrackScale',0):
        raise ValueError('Two-front native layouts require matching track fit scales')
    axle=set(value['values'])&set(AXLE_FIELDS)
    if axle:
        if not {'frontWheelRadiusMetres','rearWheelRadiusMetres'}<=keys or value.get('wheelLayout'):raise ValueError('Axle fit requires paired front/rear radii and four wheels')
    return value

def handling(stats):
    if set(stats['values'])&set(AXLE_FIELDS):return 'native-template-v4-axles'
    if stats.get('wheelLayout'):return 'native-template-v3-trike'
    return 'native-template-v2' if set(stats['values'])&set(FIT_FIELDS) else 'native-template-v1'
def safe_name(name):
    p=PurePosixPath(name)
    if not name or '\\' in name or ':' in name or p.is_absolute() or any(x in ('','..','.') for x in name.split('/')):raise ValueError('Invalid package path')
    return name

def checked_preview(meta,data):
    """Optional inert website artwork; never registered as a native game resource."""
    name=meta.get('preview')
    extras=[n for n in data if n.lower().endswith('.glb')]
    if name is None:
        if extras:raise ValueError('Unreferenced vehicle preview')
        return
    name=safe_name(name)
    if not name.lower().endswith('.glb') or extras!=[name] or name not in data:raise ValueError('Invalid vehicle preview reference')
    blob=data[name]
    # Full-detail geometry and original-resolution embedded images can exceed
    # 32 MiB. Keep a bounded preview within the existing 512 MiB package cap.
    if not 20<=len(blob)<=128*1024*1024:raise ValueError('Invalid vehicle preview size')
    magic,version,size,jsize,kind=struct.unpack_from('<4sIII4s',blob)
    if magic!=b'glTF' or version!=2 or size!=len(blob) or kind!=b'JSON' or jsize>8*1024*1024 or jsize+20>len(blob):raise ValueError('Invalid vehicle preview GLB')
    try:info=json.loads(blob[20:20+jsize])
    except (ValueError,UnicodeError):raise ValueError('Invalid vehicle preview metadata') from None
    if not isinstance(info,dict) or not isinstance(info.get('asset'),dict) or info['asset'].get('version')!='2.0':raise ValueError('Invalid vehicle preview metadata')
    binding=info.get('extras',{}).get('nativeSourceSha256') if isinstance(info.get('extras',{}),dict) else None
    if binding is not None and (not isinstance(binding,str) or not re.fullmatch(r'[0-9a-f]{64}',binding) or binding!=sha(data.get(meta.get('model',''),b''))):raise ValueError('Vehicle preview targets a different native model')
    for key in ['buffers','images']:
        rows=info.get(key,[])
        if not isinstance(rows,list):raise ValueError('Invalid vehicle preview resources')
        for row in rows:
            if not isinstance(row,dict) or ('uri' in row and (not isinstance(row['uri'],str) or not row['uri'].startswith('data:'))):raise ValueError('Vehicle preview must embed its resources')
def inspect(file):
    if Path(file).stat().st_size>LIMIT:raise ValueError('Vehicle ZIP exceeds 512 MiB')
    with zipfile.ZipFile(file) as z:
        entries=z.infolist();names=[e.filename for e in entries]
        if len(entries)>100 or len(names)!=len(set(names)) or sum(e.file_size for e in entries)>LIMIT:raise ValueError('Invalid vehicle ZIP size/entries')
        for e in entries:
            safe_name(e.filename)
            if e.is_dir() or e.flag_bits&1 or stat.S_ISLNK(e.external_attr>>16) or e.compress_type not in (0,8):raise ValueError('Unsupported ZIP entry')
            if e.filename.lower().endswith(('.exe','.dll','.py','.js','.cmd','.bat','.ps1','.lua','.xml')):raise ValueError('Vehicle ZIPs cannot contain executable code or global game overrides')
        if 'vehicle.json' not in names or 'stats.json' not in names:raise ValueError('Expected vehicle.json and stats.json')
        if z.getinfo('vehicle.json').file_size>128*1024 or z.getinfo('stats.json').file_size>32768:raise ValueError('Vehicle metadata is too large')
        meta=json.loads(z.read('vehicle.json'));stats=checked_stats(json.loads(z.read('stats.json')))
        if meta.get('schema') not in (1,2) or (meta.get('schema')==2)!=bool(stats.get('wheelLayout')) or meta.get('type')!='motorstorm-custom-vehicle' or not MODEL.fullmatch(str(meta.get('vehicleId',''))):raise ValueError('Unsupported custom vehicle manifest')
        if int(meta['vehicleId'][-2:])<50:raise ValueError('Original vehicle IDs are reserved; custom IDs start at 50')
        if meta.get('class') not in CLASSES or not meta['vehicleId'].startswith(meta['class']):raise ValueError('Vehicle class/ID mismatch')
        wheel_layout.checked(stats.get('wheelLayout'),meta['class'])
        if not MODEL.fullmatch(str(meta.get('donor',''))) or not meta['donor'].startswith(meta['class']):raise ValueError('Invalid native donor class')
        if not isinstance(meta.get('name'),str) or not meta['name'].strip() or len(meta['name'])>80:raise ValueError('Invalid vehicle name')
        files=meta.get('files',{})
        if any(PurePosixPath(name).suffix.lower() not in ('.rpk','.png','.zip','.txt','.json','.glb') for name in files):raise ValueError('Unsupported vehicle asset type')
        if not isinstance(files,dict) or not files or any(not re.fullmatch(r'[0-9a-f]{64}',str(v)) for v in files.values()):raise ValueError('Invalid payload hashes')
        if set(names)!=set(files)|{'vehicle.json','stats.json'}:raise ValueError('Unlisted files in vehicle ZIP')
        data={name:z.read(name) for name in files}
        if any(sha(data[n])!=digest for n,digest in files.items()):raise ValueError('Vehicle payload checksum mismatch')
        checked_preview(meta,data)
    model=safe_name(meta.get('model',''));icon=safe_name(meta.get('icon',''))
    if model not in data or not model.endswith('.rpk') or icon not in data:raise ValueError('Missing vehicle model/icon')
    pack=native.parse(data[model])
    if meta.get('driver'):
        driver=safe_name(meta['driver'])
        if driver not in data or len(data[driver])>32768:raise ValueError('Missing/oversized driver placement')
        driver_setup.apply(data[model],json.loads(data[driver]),verify=True)
    if meta.get('exhaust'):
        exhaust=safe_name(meta['exhaust'])
        if exhaust not in data or not exhaust.endswith('.json') or len(data[exhaust])>32768:raise ValueError('Missing/oversized exhaust placement')
        exhaust_setup.apply(data[model],json.loads(data[exhaust]),verify=True)
    paints=meta.get('paints')
    if not isinstance(paints,list) or not 1<=len(paints)<=16:raise ValueError('Invalid bundled paints')
    roots={n.lower() for e in pack['entries'] if e['id'][:2]==b'\x00\x10' for n in e['names']}
    paint_ids=set()
    for paint in paints:
        if not isinstance(paint,dict) or not re.fullmatch(r'LV\d{2}',str(paint.get('id',''))) or paint['id'] in paint_ids:raise ValueError('Invalid/duplicate paint ID')
        paint_ids.add(paint['id'])
        for suffix in ('','_lite'):
            if (meta['vehicleId']+'_'+paint['id']+suffix).lower() not in roots:raise ValueError('Bundled paint has no native model graph')
        if paint.get('skin'):
            name=safe_name(paint['skin'])
            if name not in data or not name.endswith('.zip'):raise ValueError('Missing bundled skin ZIP')
            # The existing skin format remains the single source of truth.
            # Validate it in memory, without extracting arbitrary nested paths.
            with zipfile.ZipFile(BytesIO(data[name])) as nested:
                if sorted(nested.namelist())!=['paint.png','skin.json']:raise ValueError('Invalid bundled skin ZIP')
                for e in nested.infolist():
                    if e.file_size>40*1024*1024 or stat.S_ISLNK(e.external_attr>>16) or e.flag_bits&1:raise ValueError('Invalid bundled skin entry')
                skin=json.loads(nested.read('skin.json'));png=nested.read('paint.png')
                if skin.get('type')!='motorstorm-vehicle-skin' or skin.get('schema')!=1 or skin.get('vehicleId')!=meta['vehicleId'] or skin.get('sourcePackageSha256')!=sha(data[model]) or skin.get('paintSha256')!=sha(png):raise ValueError('Skin targets a different vehicle version')
                skins.image_data(png)
    image=skins.image_data(data[icon]);assert image.width*image.height<=8_388_608
    return meta,stats,data
def owned(root,identifier=None):
    base=Path(root).resolve()/'mods/custom-vehicles'
    path=base if identifier is None else base/str(uuid.UUID(identifier))
    if not path.resolve().is_relative_to(Path(root).resolve()):raise ValueError('Vehicle workspace escapes installation')
    current=Path(root).resolve()
    for component in path.relative_to(current).parts:
        current=current/component
        if current.is_symlink():raise ValueError('Vehicle workspaces cannot contain links')
    return path
def load(root,identifier):
    folder=owned(root,identifier);meta=json.loads((folder/'installed.json').read_text())
    if meta.get('type')!='installed-custom-vehicle' or meta.get('id')!=identifier:raise ValueError('Only installed custom vehicles can be changed')
    return folder,meta
def public(root,identifier):
    folder,meta=load(root,identifier);spec=json.loads((folder/'vehicle.json').read_text());stats=checked_stats(json.loads((folder/'stats.json').read_text()))
    return {**meta,'name':spec['name'],'class':spec['class'],'vehicleId':spec['vehicleId'],'paints':spec['paints'],'stats':stats,
            'icon':'data:image/png;base64,'+base64.b64encode((folder/spec['icon']).read_bytes()).decode(),
            'handlingStatus':handling(stats),'installed':True,'custom':True}
def append_icon(data,name,png):
    pack=native.parse(data)
    if any(name.lower() in [n.lower() for n in e['names']] for e in pack['entries']):raise ValueError('Vehicle image would replace an existing icon')
    size=(148,92) if name.endswith('_thumb.dds') else (624,400)
    image=skins.image_data(png).convert('RGBA');canvas=Image.new('RGBA',size)
    image=ImageOps.contain(image,size,Image.Resampling.LANCZOS);canvas.alpha_composite(image,((size[0]-image.width)//2,(size[1]-image.height)//2))
    out=BytesIO();canvas.save(out,format='DDS',pixel_format='DXT5');pixels=out.getvalue()[128:]
    uid=b'\x00\x05'+hashlib.sha256(('custom-car-icon:'+name).encode()+png).digest()[:6]
    body=bytearray(27);struct.pack_into('>H',body,0,2);struct.pack_into('>4H',body,12,*size,1,11);body[20:23]=bytes((1,0,1));struct.pack_into('>I',body,23,len(pixels))
    return native.serialize(pack,pack['entries']+[{'id':uid,'deps':[],'names':[name],'paths':[''],'data':b'EVOSBIG '+uid+body+pixels}])

def split_livery(data,model,paint,suffix):
    pack=native.parse(data);name=(model+'_'+paint+suffix).lower()
    roots=[e for e in pack['entries'] if e['id'][:2]==b'\x00\x10' and name in [n.lower() for n in e['names']]]
    if len(roots)!=1:raise ValueError('Expected one native livery root: '+name)
    by={e['id']:e for e in pack['entries']};seen=set();todo=[roots[0]['id']]
    while todo:
        uid=todo.pop()
        if uid not in by or uid in seen:continue
        seen.add(uid);todo.extend(by[uid]['deps'])
    result=native.serialize(pack,[e for e in pack['entries'] if e['id'] in seen],roots[0]['id'])
    checked=native.parse(result)
    if checked['root']!=roots[0]['id'] or {e['id'] for e in checked['entries']}!=seen:raise ValueError('Invalid native split livery')
    return result
def runtime(req):
    archive=Psarc(req['archive']);overrides={};layouts=[];garage=archive.read(archive.index_of('/data/profile/garage.xml')).decode()
    try:
        original=skins.archive_models(req['archive']);retail={v['id'] for v in original}
        for row in req['vehicles']:
            folder,meta=load(req['root'],row['id']);spec=json.loads((folder/'vehicle.json').read_text());model=spec['vehicleId']
            if model in retail:raise ValueError('Original vehicles cannot be replaced')
            stats=checked_stats(json.loads((folder/'stats.json').read_text(encoding='utf-8')))
            layout=wheel_layout.checked(stats.get('wheelLayout'),spec['class'])
            if layout:layouts.append((model,spec['class'],layout,stats.get('wheelbaseScale',1),stats.get('wheelHeightOffsets')))
            packed=(folder/spec['model']).read_bytes()
            overrides['/packed_vehicles/'+model+'.rpk']=packed
            for paint in spec['paints']:
                for suffix in ('','_lite'):
                    overrides['/split_vehicles/'+model+'_'+paint['id']+suffix+'.rpk']=split_livery(packed,model,paint['id'],suffix)
            # Keep metadata separate from the original shared class XML.
            # The launcher sends validated values to the native adapter.
            overrides['/data/custom_vehicles/'+model+'/stats.json']=(folder/'stats.json').read_bytes()
            camera='/data/camera_config_files/'+model+'_cams.txt'
            donor=spec.get('donor','mudplugger22')
            for dest,source in [(camera,'/data/camera_config_files/'+donor+'_cams.txt'),
                ('/data/camera_config_files/chase_cameras/'+model+'_chase_cam_standard.txt','/data/camera_config_files/chase_cameras/'+donor+'_chase_cam_standard.txt'),
                ('/EffectMaps/vehicles/'+model+'_Vehicle_FX.csv','/EffectMaps/vehicles/'+donor+'_Vehicle_FX.csv')]:
                overrides[dest]=archive.read(archive.index_of(source))
            overrides[camera.replace('_cams.txt','_camz.txt')]=driver_setup.cockpit_camera(
                overrides[camera],overrides['/packed_vehicles/'+model+'.rpk'])
            for paint in spec['paints']:
                key='livery.'+model+'_'+paint['id']+'.avail'
                if 'name="'+key+'"' in garage:raise ValueError('Custom vehicle availability would replace an installed key')
                match=re.search(r'<Chunk\s+name\s*=\s*"garage"\s*>',garage)
                if not match:raise ValueError('Missing garage profile chunk')
                at=garage.index('</Chunk>',match.end())
                garage=garage[:at]+f'<Key name="{key}" value="1" />\n'+garage[at:]
                for filename,suffix in [('guivehiclethumbs.rpk','_thumb.dds'),('guivehicles.rpk','.dds')]:
                    path='/gui/textureresources/'+filename
                    if path not in overrides:overrides[path]=archive.read(archive.index_of(path))
                    overrides[path]=append_icon(overrides[path],model+'_'+paint['id']+suffix,(folder/paint.get('icon',spec['icon'])).read_bytes())
            # Use the donor name only as a temporary localisation fallback.
            match=re.search(r'<Chunk\s+name\s*=\s*"vehiclelams"\s*>',garage)
            if not match:raise ValueError('Missing vehicle localisation chunk')
            at=garage.index('</Chunk>',match.end())
            garage=garage[:at]+f'<Key name="livery.{model}" value="3472" />\n'+garage[at:]
        overrides['/data/profile/garage.xml']=garage.encode()
        if layouts:
            path='/scripts/physics/vehicledefs.xml'
            overrides[path]=wheel_layout.append_templates(archive.read(archive.index_of(path)),layouts)
        result=native.build_archive(req['archive'],req['destination'],overrides)
        return {**result,'handlingStatus':'native-template-v3-trike' if layouts else 'native-template-v1'}
    finally:archive.f.close()
def run(req):
    command=req['command'];root=req.get('root')
    if command=='tires':
        import make_tire_flex_pack
        archive=Psarc(req['archive'])
        try:keys,details=make_tire_flex_pack.collect(archive)
        finally:archive.f.close()
        table=make_tire_flex_pack.table(keys);atomic(req['file'],table)
        return {**details,'sha256':sha(table),'gameMeshesExported':False}
    if command=='headlights':
        # Census the completed local archive, including stock and custom meshes.
        # The existing collector excludes signatures shared with non-lamp draws.
        import make_headlight_pack
        archive=Psarc(req['archive'])
        try:keys,details=make_headlight_pack.collect(archive)
        finally:archive.f.close()
        table=('HEADLIGHTS 1\n'+''.join('%d %016x\n'%key for key in keys)).encode('ascii')
        atomic(req['file'],table)
        return {**details,'sha256':sha(table),'gameMeshesExported':False}
    if command=='physics':
        ids=req.get('ids',[])
        if not isinstance(ids,list) or len(ids)>32 or len(set(ids))!=len(ids):raise ValueError('Invalid active custom vehicles')
        output=bytearray(b'MVP1'+struct.pack('>I',len(ids)));models=set();fit=False;trike=False
        axle=any(set(json.loads((load(root,identifier)[0]/'stats.json').read_text(encoding='utf-8'))['values'])&set(AXLE_FIELDS) for identifier in ids)
        for identifier in ids:
            folder,_=load(root,identifier)
            spec=json.loads((folder/'vehicle.json').read_text(encoding='utf8'))
            stats=checked_stats(json.loads((folder/'stats.json').read_text(encoding='utf8')))
            model=spec['vehicleId'];vehicle_class=spec['class']
            layout=wheel_layout.checked(stats.get('wheelLayout'),vehicle_class)
            trike=trike or bool(layout)
            if not MODEL.fullmatch(model) or int(model[-2:])<50 or model in models or not model.startswith(vehicle_class):raise ValueError('Invalid/duplicate custom model')
            models.add(model)
            output.extend(model.encode('ascii').ljust(16,b'\0'))
            output.extend(struct.pack('>I12f',CLASSES.index(vehicle_class)|(0x80000000 if layout else 0),*(stats['values'][name] for name in FIELDS)))
            if set(stats['values'])&set(FIT_FIELDS):fit=True
            output.extend(struct.pack('>3f',*(stats['values'].get(name,0) for name in FIT_FIELDS)))
            if axle:output.extend(struct.pack('>4f',*(stats['values'].get(name,0) for name in AXLE_FIELDS)))
        if fit:output[:4]=b'MVP2'
        if trike:output[:4]=b'MVP3'
        if axle:output[:4]=b'MVP4'
        atomic(req['file'],output)
        return {'schema':4 if axle else 3 if trike else 2 if fit else 1,'models':sorted(models),'sha256':sha(output),'bytes':len(output),'handling':'native-template-v4-axles' if axle else 'native-template-v3-trike' if trike else 'native-template-v2' if fit else 'native-template-v1'}
    if command=='selector':
        sys.path.insert(0,str(Path(__file__).resolve().parent))
        import selector_ui
        return selector_ui.build(req)
    if command=='lobby_skin':
        sys.path.insert(0,str(Path(__file__).resolve().parent))
        import lobby_skin_codec
        return lobby_skin_codec.run(req)
    if command=='inspect':
        meta,stats,data=inspect(req['file']);return {'manifest':meta,'stats':stats}
    if command=='import':
        meta,stats,data=inspect(req['file'])
        if req.get('archive') and meta['vehicleId'] in {v['id'] for v in skins.archive_models(req['archive'])}:raise ValueError('Original vehicles cannot be replaced')
        for v in run({'command':'list','root':root}):
            if v['vehicleId']==meta['vehicleId']:raise ValueError('This custom vehicle is already installed')
        identifier=str(uuid.uuid4());folder=owned(root,identifier);folder.mkdir(parents=True)
        for name,blob in data.items():atomic(folder/name,blob)
        json_write(folder/'vehicle.json',meta);json_write(folder/'stats.json',stats)
        json_write(folder/'installed.json',{'schema':1,'type':'installed-custom-vehicle','id':identifier,'revision':sha(Path(req['file']).read_bytes())})
        return public(root,identifier)
    if command=='list':
        base=owned(root)
        return [public(root,p.name) for p in sorted(base.iterdir()) if p.is_dir() and re.fullmatch(r'[0-9a-f-]{36}',p.name)] if base.exists() else []
    if command=='stats':
        folder,_=load(root,req['id'])
        previous=checked_stats(json.loads((folder/'stats.json').read_text(encoding='utf-8')))
        stats=dict(req['stats'])
        for name in ('wheelLayout','wheelbaseScale','wheelHeightOffsets'):
            if name not in stats and name in previous:stats[name]=previous[name]
        if set(previous['values'])&set(AXLE_FIELDS):
            stats['values']={**{k:v for k,v in previous['values'].items() if k in AXLE_FIELDS},**stats['values']}
        stats=checked_stats(stats)
        if any(stats.get(name)!=previous.get(name) for name in ('wheelLayout','wheelbaseScale','wheelHeightOffsets')):raise ValueError('Wheel layout is fixed by the installed model')
        json_write(folder/'stats.json',stats);return public(root,req['id'])
    if command=='export':
        folder,_=load(root,req['id']);meta=json.loads((folder/'vehicle.json').read_text());checked_stats(json.loads((folder/'stats.json').read_text()))
        data={n:(folder/n).read_bytes() for n in meta['files']};meta['files']={n:sha(b) for n,b in data.items()}
        output=BytesIO()
        with zipfile.ZipFile(output,'w',zipfile.ZIP_DEFLATED) as z:
            z.writestr('vehicle.json',json.dumps(meta,indent=2,ensure_ascii=False));z.writestr('stats.json',(folder/'stats.json').read_bytes())
            for name,blob in data.items():z.writestr(name,blob)
        atomic(req['file'],output.getvalue());return {'exported':True}
    if command=='network':
        ids=req.get('ids',[])
        if not isinstance(ids,list) or len(ids)>32 or len(set(ids))!=len(ids):raise ValueError('Invalid active custom vehicles')
        records=[]
        for identifier in ids:
            folder,_=load(root,identifier)
            spec=json.loads((folder/'vehicle.json').read_text(encoding='utf-8'))
            stats=checked_stats(json.loads((folder/'stats.json').read_text(encoding='utf-8')))
            version=spec.get('version')
            if not isinstance(version,str) or not re.fullmatch(r'[0-9A-Za-z][0-9A-Za-z.+_-]{0,30}',version):raise ValueError('Vehicle version is required for multiplayer')
            for filename,digest in spec['files'].items():
                filename=safe_name(filename);source=folder/filename
                if source.is_symlink() or not source.resolve().is_relative_to(folder.resolve()) or sha(source.read_bytes())!=digest:raise ValueError('Installed vehicle payload changed: '+spec['vehicleId'])
            records.append({'id':spec['vehicleId'],'version':version,'name':spec['name'],'class':spec['class'],
                'donor':spec['donor'],'modelSha256':spec['files'][spec['model']],'stats':stats,'handling':handling(stats)})
        return records
    if command=='runtime':return runtime(req)
    if command=='catalog':
        rows=skins.archive_models(req['archive']) if req.get('archive') else []
        icons={}
        if rows:
            archive=Psarc(req['archive'])
            try:
                data=archive.read(archive.index_of('/gui/textureresources/guivehiclethumbs.rpk'))
                for typ,names,body in skins.evosbig_sections(data):
                    if typ!=5:continue
                    for name in names:
                        match=re.fullmatch(r'([a-z]+\d{2})_LV01_thumb\.dds',name,re.I)
                        if not match:continue
                        t=skins.parse_texture(body)
                        if not t or t[3] not in skins.ARCHIVE_FORMATS:continue
                        fmt,block=skins.ARCHIVE_FORMATS[t[3]]
                        image=Image.open(BytesIO(skins.level0_dds(fmt,block,t[0],t[1],t[6]))).convert('RGBA')
                        image.thumbnail((148,92));out=BytesIO();image.save(out,format='PNG')
                        icons[match[1].lower()]='data:image/png;base64,'+base64.b64encode(out.getvalue()).decode()
            except KeyError:pass # Synthetic fixtures may omit the image packs.
            finally:archive.f.close()
        return [{**v,'source':None,'readOnly':True,'custom':False,'class':re.sub(r'\d+$','',v['id']),'icon':icons.get(v['id'])} for v in rows]
    if command=='schema':return {k:{'min':v[0],'max':v[1],'label':v[2],'optional':k in FIT_FIELDS or k in AXLE_FIELDS} for k,v in {**FIELDS,**FIT_FIELDS,**AXLE_FIELDS}.items()}
    raise ValueError('Unknown custom vehicle command')
if __name__=='__main__':
    try:print(json.dumps({'ok':True,'result':run(json.loads(sys.stdin.read(1024*1024)))},ensure_ascii=False))
    except Exception as error:print(json.dumps({'ok':False,'message':str(error)},ensure_ascii=False));sys.exit(1)
