"""Embed a local menu skin into a private GUI pack's original BC3 resource."""
from io import BytesIO
from pathlib import Path
import struct

from pack import parse


def texture_bytes(gui, resource):
    data = Path(gui).read_bytes()
    pack = parse(data)
    target = next(e for e in pack['ents'] if resource in e['names'])
    texture = data[target['off']:target['off'] + target['size']]
    if len(texture) < 43 or texture[:8] != b'EVOSBIG ' or texture[34:36] != b'\x00\x0b':
        raise ValueError('Expected an original BC3 GUI texture')
    return texture


def replace_texture(gui, resource, replacement):
    path = Path(gui)
    data = bytearray(path.read_bytes())
    pack = parse(data)
    target = next(e for e in pack['ents'] if resource in e['names'])
    delta = len(replacement) - target['size']
    # Directory records precede all resources; only sizes and offsets change.
    cursor = pack['doff'] + 52 + pack['nlen'] + pack['plen']
    for entry in pack['ents']:
        size = len(replacement) if entry['id'] == target['id'] else entry['size']
        offset = entry['off'] + (delta if entry['off'] > target['off'] else 0)
        struct.pack_into('>II', data, cursor + 8, size, offset)
        cursor += 16
        count = struct.unpack_from('>H', data, cursor)[0]; cursor += 2 + count * 8
        count = struct.unpack_from('>H', data, cursor)[0]; cursor += 2 + count * 4
        count = struct.unpack_from('>H', data, cursor)[0]; cursor += 2 + count * 4
    data[target['off']:target['off'] + target['size']] = replacement
    checked = parse(data)
    for entry in checked['ents']:
        if data[entry['off']:entry['off'] + 8] != b'EVOSBIG ':
            raise ValueError('Invalid resource offset after skin embedding')
    path.write_bytes(data)
    return len(data)


def embed_texture(gui, image, resource, size):
    from PIL import Image
    old = texture_bytes(gui, resource)
    source = image if isinstance(image, Image.Image) else Image.open(image)
    with source:
        # Mechanical format conversion to the runtime's 16:9 texture size.
        im = source.convert('RGBA').resize(size, Image.Resampling.LANCZOS)
        stream = BytesIO()
        im.save(stream, format='DDS', pixel_format='DXT5')
    dds = stream.getvalue()
    if dds[84:88] != b'DXT5' or len(dds) != 128 + size[0] * size[1]:
        raise ValueError('Unexpected DDS encoding')
    payload = dds[128:]
    header = bytearray(old[:43])
    struct.pack_into('>HH', header, 28, *size)
    header[40:43] = len(payload).to_bytes(3, 'big')
    return replace_texture(gui, resource, header + payload)


def embed_skin(gui, image):
    if isinstance(image, (str, Path)) and Path(image).suffix.lower() == '.gui':
        # Reuse the user's private, already-encoded artwork on rebuilds. No
        # image decoder or shipped game assets are required by this path.
        textures = [(name, texture_bytes(image, name), size) for name, size in (
            ('Class_select_header.dds', (1920, 1080)),
            ('Class_select_arrows_small.dds', (512, 192)))]
        for name, texture, size in textures:
            if struct.unpack_from('>HH', texture, 28) != size or len(texture) != 43 + size[0] * size[1]:
                raise ValueError('The cached vehicle theme has unexpected dimensions: ' + name)
        for name, texture, _ in textures:
            replace_texture(gui, name, texture)
        return Path(gui).stat().st_size
    from PIL import Image, ImageDraw, ImageFilter
    embed_texture(gui, image, 'Class_select_header.dds', (1920, 1080))
    # A code-defined focus outline keeps geometry exact as selection moves.
    frame = Image.new('RGBA', (512, 192))
    points = [(32, 18), (480, 18), (494, 32), (494, 160),
              (480, 174), (32, 174), (18, 160), (18, 32), (32, 18)]
    glow = Image.new('RGBA', frame.size)
    ImageDraw.Draw(glow).line(points, fill=(255, 104, 0, 220), width=16, joint='curve')
    frame.alpha_composite(glow.filter(ImageFilter.GaussianBlur(9)))
    draw = ImageDraw.Draw(frame)
    draw.line(points, fill=(255, 127, 0, 255), width=7, joint='curve')
    draw.line(points, fill=(255, 239, 184, 255), width=2, joint='curve')
    return embed_texture(gui, frame, 'Class_select_arrows_small.dds', frame.size)
