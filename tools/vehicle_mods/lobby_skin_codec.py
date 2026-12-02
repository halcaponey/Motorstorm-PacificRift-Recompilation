"""Validate lobby pixels and compile private, separate native resource graphs.

The game still needs to bind the returned per-player root, not a shared paint
name. A successful compile is deliberately not labelled an applied game skin.
"""
from pathlib import Path
from io import BytesIO
import hashlib
import json
import re
import shutil
import struct
import sys
import uuid
import warnings

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'vehicle_skins'))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'texcollect'))
import native_livery as native
import skin_codec as skins
from PIL import Image

META=140
MAX_PNG=8*1024*1024
MODEL=re.compile(r'(bike|atv|buggy|rallycar|racetruck|mudplugger|bigrig|monster)\d{2}')
REVISION=1

def digest(data):return hashlib.sha256(data).hexdigest()

def checked_path(base,*parts):
    result=base.joinpath(*parts)
    if not result.resolve().is_relative_to(base.resolve()):raise ValueError('Lobby workspace escapes the session')
    current=base
    if current.is_symlink():raise ValueError('Lobby workspaces cannot contain links')
    for part in result.relative_to(base).parts:
        current=current/part
        if current.is_symlink():raise ValueError('Lobby workspaces cannot contain links')
    return result

def session_path(root,session):
    root=Path(root).resolve();session=Path(session)
    base=checked_path(root,'mods','multiplayer-sessions')
    try:
        relative=session.absolute().relative_to(base)
        if len(relative.parts)!=1 or str(uuid.UUID(relative.name))!=relative.name:raise ValueError()
    except (ValueError,AttributeError):raise ValueError('Invalid multiplayer session')
    return checked_path(base,relative.name)

def bounded(file,limit):
    if file.stat().st_size>limit:raise ValueError('Lobby file exceeds its limit')
    with file.open('rb') as stream:
        data=stream.read(limit+1)
    if len(data)>limit:raise ValueError('Lobby file exceeds its limit')
    return data

def fixed(data):
    value,separator,padding=data.partition(b'\0')
    if not value or not separator or any(padding):raise ValueError('Invalid lobby skin text')
    return value.decode('ascii')

def decode(payload):
    if not META+45<=len(payload)<=META+MAX_PNG:raise ValueError('Invalid lobby skin size')
    header,png=payload[:META],payload[META:]
    if png[:8]!=b'\x89PNG\r\n\x1a\n' or png[-12:]!=b'\0\0\0\0IEND\xaeB`\x82':raise ValueError('Expected a complete PNG without trailing payload')
    model,base,paint=fixed(header[:32]),fixed(header[32:40]),fixed(header[40:48])
    width,height,size,revision=struct.unpack_from('>4I',header,112)
    if not MODEL.fullmatch(model) or not re.fullmatch(r'LV\d{2}',base) or not re.fullmatch(r'LV[5-9]\d',paint):raise ValueError('Invalid lobby vehicle/paint identity')
    if any(header[128:]) or not revision or size!=len(png) or digest(png)!=header[80:112].hex():raise ValueError('Lobby skin checksum/metadata mismatch')
    if not 1<=width<=4096 or not 1<=height<=4096 or width*height>8388608:raise ValueError('Lobby skin dimensions exceed the limit')
    # Header-only checks in the TCP relay do not establish that pixels decode.
    with warnings.catch_warnings():
        warnings.simplefilter('error',Image.DecompressionBombWarning)
        with Image.open(BytesIO(png)) as image:
            if image.format!='PNG' or image.size!=(width,height) or getattr(image,'n_frames',1)!=1:raise ValueError('Expected a single PNG paint matching its dimensions')
            image.verify()
        with Image.open(BytesIO(png)) as image:
            image.load();rgba=image.convert('RGBA')
    return {'vehicleId':model,'basePaint':base,'senderPaint':paint,'sourceSha256':header[48:80].hex(),
            'paintSha256':header[80:112].hex(),'width':width,'height':height,'revision':revision},png,rgba

def current(session,room,member,revision,wire_identity):
    snapshot=json.loads(bounded(checked_path(session,'lobby.json'),4096))
    if snapshot.get('schema')!=1 or snapshot.get('room')!=room or member not in snapshot.get('skins',[]):raise ValueError('Lobby session changed before the paint was ready')
    data=bounded(checked_path(session,'incoming',str(member)+'.skin'),META+MAX_PNG)
    if len(data)<META or data[80:112].hex()!=revision or digest(data[:META])!=wire_identity:raise ValueError('Lobby paint changed before compilation completed')

def run(req):
    session=session_path(req['root'],req['session']);member=req['member'];room=req['room']
    if isinstance(member,bool) or not isinstance(member,int) or not 1<=member<=65535:raise ValueError('Invalid lobby member')
    if not isinstance(room,str) or not re.fullmatch(r'[1-9]\d{0,19}',room) or int(room)>2**64-1:raise ValueError('Invalid lobby room')
    payload=bounded(checked_path(session,'incoming',str(member)+'.skin'),META+MAX_PNG)
    meta,png,image=decode(payload)
    if req.get('revision')!=meta['paintSha256']:raise ValueError('Lobby paint revision changed')
    wire_identity=digest(payload[:META])
    if req.get('wireIdentity')!=wire_identity:raise ValueError('Lobby paint metadata changed')
    current(session,room,member,meta['paintSha256'],wire_identity)
    vehicle=req['vehicle']
    if vehicle.get('id')!=meta['vehicleId']:raise ValueError('The lobby car is not installed')
    source=skins.read_pack(vehicle['source'])
    if digest(source)!=meta['sourceSha256']:raise ValueError('Lobby paint targets another vehicle package or game version')
    targets=skins.paint_textures_from_pack(source).get(meta['basePaint'],[])
    if not targets:raise ValueError('The installed car has no supported base paint textures')
    largest=max(targets,key=lambda t:t['width']*t['height'])
    if image.size!=(largest['width'],largest['height']):raise ValueError('Lobby paint does not match the installed vehicle UV texture dimensions')
    pack=native.parse(source)
    used={name.lower() for entry in pack['entries'] for name in entry['names']}
    new=next(('LV'+str(i) for i in range(50,100) if (meta['vehicleId']+'_LV'+str(i)).lower() not in used),None)
    if new is None:raise ValueError('No separate native paint slot is available for this vehicle')
    identity=digest(json.dumps({'compiler':REVISION,'session':session.name,'room':room,'member':member,
        'model':meta['sourceSha256'],'paint':meta['paintSha256'],'base':meta['basePaint']},sort_keys=True).encode())
    destination=checked_path(session,'compiled',identity)
    marker=checked_path(destination,'ready.json')
    if marker.exists():
        ready=json.loads(bounded(marker,32768))
        for name,expected in ready['files'].items():
            if name not in ('split.rpk','split_lite.rpk','paint.png') or digest(bounded(checked_path(destination,name),512*1024*1024))!=expected:raise ValueError('Compiled lobby paint was changed')
        current(session,room,member,meta['paintSha256'],wire_identity)
        return ready
    if shutil.disk_usage(session).free<len(source)*4+len(png)*2+64*1024*1024:raise ValueError('Not enough free space to prepare the lobby paint')
    packed,report=native.clone_livery(source,meta['vehicleId'],meta['basePaint'],new,identity,image,skins)
    cloned_pack=native.parse(packed);clones=cloned_pack['entries'][report['originalResourcesPreserved']:]
    ids={e['id'] for e in clones}
    if len(ids)!=len(clones) or ids&{e['id'] for e in pack['entries']}:raise ValueError('Lobby resource identity collision')
    if any(dep not in ids for entry in clones for dep in entry['deps']):raise ValueError('Lobby paint graph has unresolved resource dependencies')
    output={'paint.png':png};roots={}
    for suffix in ('','_lite'):
        name=report['nativeId']+suffix
        root=next((e for e in clones if e['id'][:2]==b'\x00\x10' and name in e['names']),None)
        if not root:raise ValueError('Lobby paint has no native '+name+' root')
        filename='split'+suffix+'.rpk';output[filename]=native.serialize(cloned_pack,clones,root['id']);roots[suffix or 'normal']=root['id'].hex()
    current(session,room,member,meta['paintSha256'],wire_identity)
    for name,data in output.items():skins.atomic(checked_path(destination,name),data)
    ready={'schema':1,'type':'compiled-lobby-paint','identity':identity,'room':room,'member':member,**meta,
        'nativeId':report['nativeId'],'roots':roots,'resourceCount':len(clones),
        'originalResourcesPreserved':report['originalResourcesPreserved'],'files':{k:digest(v) for k,v in output.items()},
        'directory':str(destination),'nativeBinding':'pending'}
    skins.write_json(marker,ready)
    return ready
