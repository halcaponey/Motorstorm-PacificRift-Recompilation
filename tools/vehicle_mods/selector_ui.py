"""Generate the private custom row, retaining the user's other GUI overrides."""
from pathlib import Path
from io import BytesIO
import contextlib, hashlib, sys, shutil, re

def copy_custom_cameras(archive_path, overlay):
    """Publish custom camera lists beside the stock cockpit overlay files."""
    from psarc import Psarc
    archive=Psarc(str(archive_path));count=0
    try:
        for name,index in archive.members():
            if not re.fullmatch(r'/data/camera_config_files/(?:bike|atv|buggy|rallycar|racetruck|mudplugger|bigrig|monster)[5-9][0-9]_camz\.txt',name,re.I):continue
            data=archive.read(index)
            if len(data)>32768 or not re.search(rb'^CAMERA\s+3\s+(?:FIXED|STABLE)_FORWARD\s',data,re.M):raise ValueError('Invalid custom cockpit camera list')
            target=Path(overlay)/name.lower().lstrip('/');target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(data);count+=1
    finally:archive.f.close()
    return count

def build(req):
    here = Path(__file__).resolve().parent
    sys.path.insert(0, str(here.parent / 'pcmenu'))
    from selector_pages import prepare_inputs, build_all
    from vehicle_skin import texture_bytes
    from texcollect import parse_texture, ARCHIVE_FORMATS, level0_dds
    from PIL import Image
    import native_livery as native
    out = Path(req['destination'])
    overlay = out / 'overlay'
    # Copy rather than link: generated pages must never write through to source.
    source = Path(req['overlay']) if req.get('overlay') else None
    if source and source.exists():
        if source.resolve() == overlay.resolve() or source.resolve().is_relative_to(out.resolve()):
            raise ValueError('Recursive custom selector overlay')
        shutil.copytree(source, overlay, dirs_exist_ok=True)
    gui = out / 'selector-inputs'
    gui.mkdir(parents=True, exist_ok=True)
    header = here / 'vehicle_selector_pages.h'
    port = here if header.exists() else here.parents[1] / 'port-vkgame'
    rpk, _ = prepare_inputs(gui, port, psarc=req['archive'])
    theme = Path(req['theme'])
    blob = texture_bytes(theme, 'Class_select_header.dds')
    t = parse_texture(blob[16:])
    fmt, block = ARCHIVE_FORMATS[t[3]]
    image = Image.open(BytesIO(level0_dds(fmt, block, t[0], t[1], t[6]))).convert('RGBA')
    if image.size != (1920, 1080): raise ValueError('Unexpected vehicle selector theme size')
    left, right, top, bottom = 56, 1328, 230, 922
    tile = image.crop((left, top, right, 316))
    for row in range(9):
        a = top + round(row * (bottom-top) / 9)
        b = top + round((row+1) * (bottom-top) / 9)
        image.paste(tile.resize((right-left, b-a), Image.Resampling.LANCZOS), (left, a))
    skin = out / 'selector-nine-rows.png'
    image.save(skin)
    with contextlib.redirect_stdout(sys.stderr):
        build_all(gui, rpk, skin, overlay, slots=req['slots'])
    # Distinct texture identities prevent the eight-row artwork cache winning.
    for page in (overlay / 'gui').glob('vehicle-select-*.gui'):
        data = page.read_bytes()
        pack = native.parse(data)
        for entry in pack['entries']:
            if any(n in entry['names'] for n in ('Class_select_header.dds', 'Class_select_arrows_small.dds')):
                uid = entry['id']
                data = data.replace(uid, uid[:2] + hashlib.sha256(b'custom-selector-v1' + uid).digest()[:6])
        data = data.replace(b'Class_select_header', b'Vlass_select_header').replace(b'Class_select_arrows_small', b'Vlass_select_arrows_small')
        native.parse(data)
        page.write_bytes(data)
    cameras=copy_custom_cameras(req['archive'],overlay)
    return {'overlay': str(overlay), 'pages': 9, 'customCameras':cameras}
