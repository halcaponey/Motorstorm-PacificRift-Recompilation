"""Local vehicle paint workspace and DDS compiler. No game assets are shipped.

One JSON request on stdin, one JSON result on stdout. Source paths are supplied
by the launcher's installed-vehicle provider, never by renderer file URLs.
"""
from pathlib import Path
from io import BytesIO
import base64
import hashlib
import json
import re
import struct
import sys
import uuid
import warnings
import zipfile
import stat
from array import array

if len(sys.argv)==3 and sys.argv[1]=='--dependencies':
    # The launcher supplies its SHA-256-pinned tools directory explicitly;
    # Python remains isolated from user site-packages and PYTHONPATH.
    sys.path.insert(0,str(Path(sys.argv[2]).resolve()))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'texcollect'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from psarc import Psarc, evosbig_sections
from texcollect import parse_texture, ARCHIVE_FORMATS, chain_bytes, fnv_words, pow2, level0_dds, dds_header
try:
    from PIL import Image
except ImportError:
    Image=None

MAX_PIXELS = 8_388_608
# Native vehicle packs can contain full-resolution 4K/8K surfaces. Discover
# these without applying the separate paint editor's decoded-image limit.
MAX_NATIVE_TEXTURE_PIXELS = 8192 * 8192
if Image is not None:
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    warnings.simplefilter('error', Image.DecompressionBombWarning)
MODEL = re.compile(r'[a-z][a-z0-9_-]{1,63}')
KEY = re.compile(r'[1-9]\d{0,4}x[1-9]\d{0,4}_[0-9a-f]{2}_[0-9a-f]{16}')
MAX_IMAGE = 40 * 1024 * 1024


def digest(data):
    return hashlib.sha256(data).hexdigest()


def atomic(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    temp.write_bytes(data)
    temp.replace(path)


def write_json(path, data):
    atomic(path, json.dumps(data, indent=2, ensure_ascii=False).encode('utf-8'))


def workspace(root, skin_id=None):
    base = Path(root).resolve() / 'mods' / 'vehicle-skins'
    path = base if skin_id is None else base / str(uuid.UUID(skin_id))
    if not path.resolve().is_relative_to(Path(root).resolve()):
        raise ValueError('Skin workspace escapes the installation')
    if base.is_symlink() or path.is_symlink():
        raise ValueError('Skin workspaces cannot be links')
    path.mkdir(parents=True, exist_ok=True)
    return path


def image_png(image):
    stream = BytesIO()
    image.save(stream, format='PNG')
    return stream.getvalue()


def checked_file(folder, name):
    file=folder/name
    if file.is_symlink() or not file.resolve().is_relative_to(folder.resolve()):
        raise ValueError('Skin files cannot be links or escape their project')
    limit=1024*1024 if name=='project.json' else (512*1024*1024 if name.endswith('.rpk') else MAX_IMAGE)
    if file.exists() and file.stat().st_size>limit:
        raise ValueError('Skin file exceeds its size limit')
    return file


def image_data(data):
    if Image is None:
        raise ValueError('Image tools are not installed yet')
    if not data or len(data) > MAX_IMAGE:
        raise ValueError('Image is empty or exceeds 40 MiB')
    with Image.open(BytesIO(data)) as im:
        if im.width * im.height > MAX_PIXELS or im.width > 8192 or im.height > 8192:
            raise ValueError('Image dimensions are too large')
        im.load()
        return im.convert('RGBA')


def from_url(url):
    if not isinstance(url, str) or not url.startswith('data:image/png;base64,') or len(url) > MAX_IMAGE * 4 // 3 + 100:
        raise ValueError('Expected a bounded PNG image')
    return image_data(base64.b64decode(url.split(',', 1)[1], validate=True))


def archive_models(archive):
    a = Psarc(str(archive))
    try:
        out = []
        for name, index in a.members():
            match = re.fullmatch(r'/?packed_vehicles/((?:bike|atv|buggy|rallycar|racetruck|mudplugger|bigrig|monster)\d{2})\.rpk', name, re.I)
            if match:
                model = match[1].lower()
                family=re.sub(r'\d+$','',model)
                label={'bike':'Bike','atv':'ATV','buggy':'Buggy','rallycar':'Rally car','racetruck':'Racing truck',
                       'mudplugger':'4x4','bigrig':'Big rig','monster':'Monster truck'}[family]
                out.append({'id': model, 'name': label+' · '+model, 'source': {'archive': str(archive), 'member': name}})
        return sorted(out, key=lambda x: x['id'])
    finally:
        a.f.close()


def read_pack(source):
    if source.get('file'):
        p = Path(source['file'])
        if p.stat().st_size > 512 * 1024 * 1024:
            raise ValueError('Vehicle package exceeds 512 MiB')
        return p.read_bytes()
    a = Psarc(str(source['archive']))
    try:
        index = a.index_of(source['member'])
        size = int.from_bytes(a.toc[index*30+20:index*30+25], 'big')
        if size > 512 * 1024 * 1024:
            raise ValueError('Vehicle package exceeds 512 MiB')
        return a.read(index)
    finally:
        a.f.close()


def paint_textures(source):
    return paint_textures_from_pack(read_pack(source))


def paint_textures_from_pack(data):
    groups = {}
    for ty, names, body in evosbig_sections(data):
        if ty != 5:
            continue
        t = parse_texture(body)
        if not t:
            continue
        w, h, depth, fmt, mips, cube, raw = t
        if depth != 1 or cube != 0 or fmt not in ARCHIVE_FORMATS or not 1 <= w <= 8192 or not 1 <= h <= 8192 or w*h > MAX_NATIVE_TEXTURE_PIXELS:
            continue
        for name in names:
            match = re.search(r'(?:^|_)lv(\d{2})(?:_(?:base|diffuse|albedo))?\.dds$', name, re.I)
            if not match:
                continue
            rsx, block = ARCHIVE_FORMATS[fmt]
            if not (pow2(w) and pow2(h)):
                rsx |= 0x20
            span = chain_bytes(rsx, block, w, h, mips)
            if not 0 < span <= len(raw):
                continue
            key = f'{w}x{h}_{rsx:02x}_{fnv_words(raw[:span]):016x}'
            group = groups.setdefault('LV' + match[1], [])
            if not any(item['key'] == key for item in group):
                group.append({'key': key, 'name': name, 'width': w, 'height': h, 'rsx': rsx, 'block': block, 'raw': raw})
    return groups


def decode_texture(tex):
    dds = level0_dds(tex['rsx'], tex['block'], tex['width'], tex['height'], tex['raw'])
    if dds is None:
        # Pillow is already supplied by the cockpit installer. Uncompressed
        # custom-car atlases also work without the optional numpy tools.
        w, h = tex['width'], tex['height']
        raw = tex['raw'][:w*h*4]
        if not tex['rsx'] & 0x20:
            common = min(w.bit_length()-1, h.bit_length()-1)
            def component(n, axis):
                value = (n >> common) << (2*common)
                for bit in range(common):
                    value |= ((n >> bit) & 1) << (2*bit+axis)
                return value
            xs = [component(x, 0) for x in range(w)]
            ys = [component(y, 1) for y in range(h)]
            source = array('I', raw)
            target = array('I', [0]) * (w*h)
            for y in range(h):
                for x in range(w):
                    target[y*w+x] = source[xs[x] | ys[y]]
            raw = target.tobytes()
        return Image.frombytes('RGBA', (w, h), raw, 'raw', 'ARGB')
    return image_data(dds)


def resize_paint(image, size):
    # The alpha channel can carry material data. Avoid Pillow's implicit
    # premultiply/unpremultiply rounding changing an otherwise constant paint.
    out = image.convert('RGB').resize(size, Image.Resampling.LANCZOS).convert('RGBA')
    out.putalpha(image.getchannel('A').resize(size, Image.Resampling.LANCZOS))
    return out


def dds_rgba(image):
    levels = []
    im = image.convert('RGBA')
    while True:
        levels.append(im.tobytes())
        if im.size == (1, 1):
            break
        im = resize_paint(im, (max(1, im.width//2), max(1, im.height//2)))
    header = bytearray(dds_header(0x85, image.width, image.height))
    struct.pack_into('<I', header, 8, 0x2100F)
    struct.pack_into('<I', header, 28, len(levels))
    struct.pack_into('<I', header, 108, 0x401008)
    return bytes(header) + b''.join(levels)


def public_project(project):
    return {k: project[k] for k in ['id', 'name', 'vehicleId', 'vehicleName', 'livery', 'width', 'height', 'revision', 'textures']} | {'sourcePackageSha256':project.get('sourcePackageSha256')}


def custom_project(root, skin_id):
    path = workspace(root, skin_id)
    project = json.loads((checked_file(path, 'project.json')).read_text(encoding='utf-8'))
    if project.get('schema') not in (1, 2) or project.get('type') != 'vehicle-skin':
        raise ValueError('Original paints are read-only; create a custom copy first')
    if project.get('id') != str(uuid.UUID(skin_id)):
        raise ValueError('Skin identity mismatch')
    return path, project


def load_project(root, skin_id, preview=False):
    path, project = custom_project(root, skin_id)
    out = public_project(project)
    if preview:
        # Show colour independently of material alpha. Browser canvas would
        # otherwise erase RGB under zero-alpha texels during its premultiply.
        pixels=image_data(checked_file(path,'paint.png').read_bytes()).convert('RGB')
        out['image'] = 'data:image/png;base64,' + base64.b64encode(image_png(pixels)).decode()
    return out


def run(req):
    command = req['command']
    if command in ('export_zip', 'inspect_zip', 'import_zip'):
        return skin_zip(req)
    if command == 'runtime':
        import native_livery
        archive = Psarc(req['archive'])
        try:
            rows = req['skins']
            grouped = {}
            overrides = {}
            for row in rows:
                folder = workspace(req['root'],row['id'])/'published'/(row['revision']+'_'+row['nativeLivery'])
                if folder.is_symlink() or not folder.resolve().is_relative_to(workspace(req['root']).resolve()):
                    raise ValueError('Invalid installed skin path')
                grouped.setdefault(row['vehicleId'],[]).append((checked_file(folder,'packed.rpk'),row['originalResourcesPreserved']))
                for suffix in ('','_lite'):
                    overrides['/split_vehicles/'+row['nativeId']+suffix+'.rpk'] = checked_file(folder,'split'+suffix+'.rpk').read_bytes()
            for model,packs in grouped.items():
                overrides['/packed_vehicles/'+model+'.rpk'] = native_livery.merge_liveries(packs)
            overrides['/data/profile/garage.xml'] = native_livery.add_garage_keys(archive.read(archive.index_of('/data/profile/garage.xml')),rows)
            for member in ('/gui/textureresources/guivehiclethumbs.rpk','/gui/textureresources/guivehicles.rpk'):
                try: data=archive.read(archive.index_of(member))
                except KeyError: continue
                for row in rows:
                    data=native_livery.append_image_alias(data,row['vehicleId'],row['livery'],row['nativeLivery'],row['id'])
                overrides[member]=data
        finally:archive.f.close()
        destination=Path(req['destination'])
        base=workspace(req['root'])
        if not destination.resolve().is_relative_to(base.resolve()) or destination.is_symlink():
            raise ValueError('Custom archive must remain in the skin workspace')
        return native_livery.build_archive(req['archive'],destination,overrides)
    if command == 'catalog':
        return archive_models(req['archive'])
    if command == 'paints':
        groups = paint_textures(req['vehicle']['source'])
        return [{'id': key, 'name': 'Paint ' + str(int(key[2:])), 'textures': len(items),
                 'readOnly': True, 'canCopy': True, 'canEdit': False, 'canDelete': False,
                 'width': max(items, key=lambda x: x['width']*x['height'])['width'],
                 'height': max(items, key=lambda x: x['width']*x['height'])['height']} for key, items in sorted(groups.items())]
    root = req['root']
    if command == 'list':
        out = []
        for p in workspace(root).glob('*/project.json'):
            if p.parent.is_symlink():
                continue
            try:
                out.append(load_project(root, p.parent.name))
            except (ValueError, KeyError, FileNotFoundError):
                # Non-custom/legacy metadata is not an editable library item.
                continue
        return sorted(out, key=lambda x: (x['vehicleName'], x['name']))
    if command == 'create':
        vehicle = req['vehicle']
        if not MODEL.fullmatch(vehicle['id']):
            raise ValueError('Invalid installed vehicle ID')
        groups = paint_textures(vehicle['source'])
        textures = groups.get(req['livery'])
        if not textures:
            raise ValueError('This installed vehicle has no supported paint texture for that slot')
        template = max(textures, key=lambda x: x['width']*x['height'])
        image = decode_texture(template)
        for t in textures:
            if t['width'] * image.height != t['height'] * image.width:
                raise ValueError('Paint textures use incompatible aspect ratios')
        name = str(req.get('name', '')).strip()
        if not name or len(name) > 80 or any(ord(c) < 32 for c in name):
            raise ValueError('Skin name must be 1 to 80 printable characters')
        skin_id = str(uuid.uuid4())
        path = workspace(root, skin_id)
        png = image_png(image)
        project = {'schema': 2, 'type': 'vehicle-skin', 'id': skin_id, 'name': name, 'vehicleId': vehicle['id'], 'vehicleName': vehicle['name'],
                   'sourcePackageSha256':digest(read_pack(vehicle['source'])),
                   'livery': req['livery'], 'width': image.width, 'height': image.height, 'revision': digest(png),
                   'textures': [{k: t[k] for k in ['key', 'name', 'width', 'height']} for t in textures]}
        atomic(checked_file(path, 'original.png'), png)
        atomic(checked_file(path, 'paint.png'), png)
        write_json(checked_file(path, 'project.json'), project)
        return load_project(root, skin_id, True)
    if command == 'load':
        return load_project(root, req['id'], True)
    if command in ['save', 'import', 'reset']:
        path, project = custom_project(root, req['id'])
        if command == 'save':
            image = from_url(req['image'])
        elif command == 'import':
            if Path(req['file']).stat().st_size > MAX_IMAGE:
                raise ValueError('Image exceeds 40 MiB')
            image = image_data(Path(req['file']).read_bytes())
        else:
            image = image_data((checked_file(path, 'original.png')).read_bytes())
        if image.size != (project['width'], project['height']):
            raise ValueError(f"Image must remain {project['width']} x {project['height']} pixels")
        # Paint alpha carries material meaning; retain the original mask.
        original = image_data((checked_file(path, 'original.png')).read_bytes())
        image.putalpha(original.getchannel('A'))
        png = image_png(image)
        atomic(checked_file(path, 'paint.png'), png)
        project['revision'] = digest(png)
        write_json(checked_file(path, 'project.json'), project)
        return load_project(root, req['id'], command != 'save')
    if command == 'publish':
        import native_livery
        folder, project = custom_project(root, req['id'])
        vehicle = req['vehicle']
        if vehicle['id'] != project['vehicleId']:
            raise ValueError('This paint belongs to another vehicle')
        new = req.get('nativeLivery','')
        if not re.fullmatch(r'LV[5-9][0-9]',new):
            raise ValueError('A new custom livery slot is required; original paint cannot be replaced')
        png = checked_file(folder,'paint.png').read_bytes()
        if digest(png) != project['revision']:
            run({'command':'import','root':root,'id':req['id'],'file':str(checked_file(folder,'paint.png'))})
            return run(req)
        source = read_pack(vehicle['source'])
        if project.get('sourcePackageSha256') and digest(source)!=project['sourcePackageSha256']:
            raise ValueError('The installed vehicle package changed; make a new copy')
        targets = paint_textures(vehicle['source']).get(project['livery'],[])
        if sorted(t['key'] for t in targets) != sorted(t['key'] for t in project['textures']):
            raise ValueError('The installed vehicle package changed; make a new copy')
        image = image_data(png)
        packed, report = native_livery.clone_livery(source,project['vehicleId'],project['livery'],new,project['id'],image,sys.modules[__name__])
        destination = folder/'published'/(project['revision']+'_'+new)
        if destination.is_symlink() or not destination.resolve().is_relative_to(folder.resolve()):
            raise ValueError('Invalid published skin directory')
        atomic(destination/'packed.rpk',packed)
        parsed = native_livery.parse(packed)
        cloned = parsed['entries'][report['originalResourcesPreserved']:]
        for suffix in ('','_lite'):
            name = report['nativeId']+suffix
            entry = next((e for e in cloned if e['id'][:2]==b'\x00\x10' and name in e['names']),None)
            if not entry:raise ValueError('The new livery has no native '+name+' root')
            atomic(destination/('split'+suffix+'.rpk'),native_livery.serialize(parsed,cloned,entry['id']))
        manifest = {'schema':2,'type':'vehicle-skin',**public_project(project),**report,
                    'nativeLivery':new,'paintSlotOverride':False,'restartRequired':True}
        atomic(destination/'paint.png',png)  # Freeze the exact published paint for lobby streaming.
        write_json(destination/'skin.json',manifest)
        return {**manifest,'directory':str(destination)}
    raise ValueError('Unknown skin command')


def read_skin_zip(file):
    if Path(file).stat().st_size > MAX_IMAGE + 1024*1024:
        raise ValueError('Skin ZIP is too large')
    with zipfile.ZipFile(file) as z:
        entries = z.infolist()
        if len(entries) != 2 or sorted(e.filename for e in entries) != ['paint.png', 'skin.json']:
            raise ValueError('Expected a skin ZIP containing only skin.json and paint.png')
        for e in entries:
            if e.flag_bits & 1 or stat.S_ISLNK(e.external_attr >> 16) or e.compress_type not in (0, 8):
                raise ValueError('Unsupported skin ZIP entry')
            if e.file_size > (64*1024 if e.filename == 'skin.json' else MAX_IMAGE):
                raise ValueError('Skin ZIP entry is too large')
        meta = json.loads(z.read('skin.json'))
        png = z.read('paint.png')
    if meta.get('schema') != 1 or meta.get('type') != 'motorstorm-vehicle-skin':
        raise ValueError('Unsupported skin ZIP format')
    if not MODEL.fullmatch(str(meta.get('vehicleId', ''))) or not re.fullmatch(r'LV\d{2}', str(meta.get('basePaint', ''))):
        raise ValueError('Invalid target vehicle or base paint')
    name = meta.get('name')
    if not isinstance(name, str) or not name.strip() or len(name) > 80 or any(ord(c) < 32 for c in name):
        raise ValueError('Invalid skin name')
    if meta.get('paintSha256') != digest(png):
        raise ValueError('Skin image checksum does not match')
    if meta.get('sourcePackageSha256') is not None and not re.fullmatch(r'[0-9a-f]{64}',str(meta['sourcePackageSha256'])):
        raise ValueError('Invalid source vehicle package checksum')
    targets = meta.get('sourceTextures')
    if not isinstance(targets, list) or not 1 <= len(targets) <= 32:
        raise ValueError('Invalid source texture metadata')
    for t in targets:
        if not isinstance(t, dict) or not KEY.fullmatch(str(t.get('key', ''))) or not isinstance(t.get('width'), int) or not isinstance(t.get('height'), int):
            raise ValueError('Invalid source texture metadata')
        if not 1 <= t['width'] <= 8192 or not 1 <= t['height'] <= 8192 or t['width']*t['height'] > MAX_PIXELS:
            raise ValueError('Invalid source texture dimensions')
    return meta, png


def skin_zip(req):
    if req['command'] == 'export_zip':
        project = load_project(req['root'], req['id'])
        folder = workspace(req['root'], req['id'])
        # Revalidate external edits, including alpha, through the normal importer.
        run({'command':'import', 'root':req['root'], 'id':req['id'], 'file':str(checked_file(folder,'paint.png'))})
        png = checked_file(folder, 'paint.png').read_bytes()
        meta = {'schema':1, 'type':'motorstorm-vehicle-skin', 'name':project['name'],
                'vehicleId':project['vehicleId'], 'basePaint':project['livery'],
                'width':project['width'], 'height':project['height'], 'paintSha256':digest(png),
                'sourcePackageSha256':project.get('sourcePackageSha256'),
                'sourceTextures':[{k:t[k] for k in ('key','width','height')} for t in project['textures']]}
        stream = BytesIO()
        with zipfile.ZipFile(stream, 'w', compression=zipfile.ZIP_DEFLATED) as z:
            z.writestr('skin.json', json.dumps(meta, ensure_ascii=False, indent=2))
            z.writestr('paint.png', png)
        atomic(req['file'], stream.getvalue())
        return {'exported':True, 'vehicleId':project['vehicleId']}
    meta, png = read_skin_zip(req['file'])
    if req['command'] == 'inspect_zip':
        return {k:meta[k] for k in ('vehicleId','basePaint','name')}
    vehicle = req['vehicle']
    if meta['vehicleId'] != vehicle['id']:
        raise ValueError('Skin targets a different vehicle')
    if meta.get('sourcePackageSha256') and digest(read_pack(vehicle['source']))!=meta['sourcePackageSha256']:
        raise ValueError('This skin was made for a different vehicle package or game version')
    textures = paint_textures(vehicle['source']).get(meta['basePaint'], [])
    targets = lambda rows: sorted((t['key'],t['width'],t['height']) for t in rows)
    if targets(textures) != targets(meta['sourceTextures']):
        raise ValueError('This skin was made for a different vehicle package or game version')
    image = image_data(png)
    template = max(textures, key=lambda t:t['width']*t['height'])
    if image.size != (template['width'],template['height']) or image.size != (meta.get('width'),meta.get('height')):
        raise ValueError('Skin image dimensions do not match its vehicle')
    result = run({'command':'create','root':req['root'],'vehicle':vehicle,'livery':meta['basePaint'],'name':meta['name']})
    return run({'command':'save','root':req['root'],'id':result['id'],
                'image':'data:image/png;base64,'+base64.b64encode(png).decode()})


if __name__ == '__main__':
    try:
        request = json.loads(sys.stdin.read(MAX_IMAGE*2))
        print(json.dumps({'ok': True, 'result': run(request)}, ensure_ascii=False))
    except Exception as e:
        print(json.dumps({'ok': False, 'message': str(e)}, ensure_ascii=False))
        sys.exit(1)
