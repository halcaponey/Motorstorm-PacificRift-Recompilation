"""Bake vehicle-specific driver markers into native local model hierarchies.

Coordinates are model metres: +X left, +Y up, +Z forward. Only named driver
locators change; meshes, physics, animations and resource identities stay intact.
The ZIP carries the baked model and driver.json; import verifies they agree.
"""
import argparse
import json
import math
import re
from pathlib import Path
import struct
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'vehicle_skins'))
import native_livery as native

NAMES = {'riderMount': 'RIDER_MOUNT', 'leftHand': 'left_hand', 'rightHand': 'right_hand',
         'leftFoot': 'left_foot_mount_point', 'rightFoot': 'right_foot_mount_point'}


def checked(value):
    if not isinstance(value, dict) or value.get('schema') != 1 or value.get('coordinates') != 'model-metres':
        raise ValueError('Unsupported driver placement format')
    anchors = value.get('anchors')
    if not isinstance(anchors, dict) or not {'riderMount', 'leftHand', 'rightHand'} <= anchors.keys() or anchors.keys() - NAMES.keys():
        raise ValueError('Driver placement needs seat origin and both hands')
    if ('leftFoot' in anchors) != ('rightFoot' in anchors):
        raise ValueError('Both foot markers are required together')
    for point in anchors.values():
        if not isinstance(point, list) or len(point) != 3 or any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or abs(v) > 20 for v in point):
            raise ValueError('Invalid driver marker position')
    return value


def multiply(a, b):
    return tuple(sum(a[r*4+k]*b[k*4+c] for k in range(4)) for r in range(4) for c in range(4))


def hierarchy(data):
    if len(data) < 24 or data[:10] != b'EVOSBIG \0\x0b' or struct.unpack_from('>H', data, 16)[0] != 2:
        raise ValueError('Unknown driver hierarchy format')
    count = struct.unpack_from('>I', data, 20)[0]
    if not 1 <= count <= 4096 or 24+count*72+4 > len(data):
        raise ValueError('Invalid driver hierarchy extent')
    start = 24+count*72+4
    names = []; cursor = start
    for _ in range(count):
        end = data.find(b'\0', cursor)
        if end < cursor or end-cursor > 512: raise ValueError('Invalid hierarchy name')
        names.append(data[cursor:end].decode('ascii')); cursor = end+1
    if names[0] != '|BODY_COL' or len(names) != len(set(names)): raise ValueError('Unknown driver node layout')
    local = [struct.unpack_from('>16f', data, 24+64*i) for i in range(count)]
    world = {}; indices = {}
    for i, name in enumerate(names):
        matrix = local[i]
        if not all(math.isfinite(v) for v in matrix) or matrix[15] != 1: raise ValueError('Invalid node transform')
        parent = name.rsplit('|', 1)[0]
        if parent and parent not in world: raise ValueError('Unordered hierarchy parent')
        world[name] = multiply(matrix, world[parent]) if parent else matrix
        indices[name] = i
    return names, local, world, indices


def local_point(parent, target):
    a = [[parent[4*k+r] for k in range(3)]+[target[r]-parent[12+r]] for r in range(3)]
    for c in range(3):
        p = max(range(c, 3), key=lambda r: abs(a[r][c]))
        if abs(a[p][c]) < 1e-10: raise ValueError('Singular driver parent transform')
        a[p], a[c] = a[c], a[p]
        divisor = a[c][c]; a[c] = [v/divisor for v in a[c]]
        for r in range(3):
            if r != c:
                divisor = a[r][c]; a[r] = [a[r][k]-divisor*a[c][k] for k in range(4)]
    return [a[r][3] for r in range(3)]


def apply(data, setup, verify=False):
    anchors = checked(setup)['anchors']; pack = native.parse(data); changed = 0
    for entry in pack['entries']:
        if entry['id'][:2] != b'\0\x0b': continue
        names, local, world, indices = hierarchy(entry['data'])
        if not any(n.endswith('|RIDER_MOUNT') for n in names): continue
        body = bytearray(entry['data'])
        for key, target in anchors.items():
            found = [n for n in names if n.rsplit('|', 1)[-1] == NAMES[key]]
            if len(found) != 1: raise ValueError('Missing or ambiguous driver marker: '+key)
            name = found[0]
            if verify:
                if max(abs(a-b) for a, b in zip(world[name][12:15], target)) > 0.0001:
                    raise ValueError('Driver markers are not baked into the model: '+key)
                continue
            parent = name.rsplit('|', 1)[0]
            point = local_point(world[parent], target)
            struct.pack_into('>3f', body, 24+64*indices[name]+48, *point)
        if not verify:
            entry['data'] = bytes(body)
        changed += 1
    if not changed: raise ValueError('Model has no native driver markers')
    if verify: return data
    output = native.serialize(pack, pack['entries'])
    apply(output, setup, verify=True)
    return output


def cockpit_camera(donor_text, model):
    """New model's camera, placed from its own hand locators, not the donor's.
    The native camera hook refines height from the seated neck on first use.
    """
    text = donor_text.decode('latin1')
    forward = re.search(r'^CAMERA\s+2\s+(FIXED|STABLE)_FORWARD\s+([^\r\n]+)', text, re.M)
    if not forward or re.search(r'^CAMERA\s+3\s', text, re.M):
        raise ValueError('Unsupported donor camera list')
    pack = native.parse(model)
    world = next(hierarchy(e['data'])[2] for e in pack['entries'] if e['id'][:2] == b'\0\x0b')
    hands = [v for k, v in world.items() if k.endswith(('|left_hand', '|right_hand'))]
    if len(hands) != 2: raise ValueError('Custom cockpit needs both hand markers')
    x, y, z = [sum(v[12+k] for v in hands)/2 for k in range(3)]
    kind = forward[1]; pitch = 4 if kind == 'STABLE' else 0
    focal = 6.5 if kind == 'STABLE' else 8.5
    y = y-world['|BODY_COL'][13]+0.30
    z = -z+0.45
    lines = ['', '# Custom cockpit: model-specific driver markers; native neck height.']
    for direction, yaw in [('FORWARD', 0), ('LEFT', -85), ('RIGHT', 85), ('REAR', 179)]:
        lines.append(f'CAMERA 3 {kind}_{direction} {focal:g} {-x:.6f} {y:.6f} {z:.6f} {yaw:g} {pitch:g} 0')
    return (text.rstrip()+'\n'+'\n'.join(lines)+'\n').encode('latin1')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', type=Path, required=True)
    parser.add_argument('--setup', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    args.out.write_bytes(apply(args.model.read_bytes(), json.loads(args.setup.read_text(encoding='utf-8'))))
    print('Driver markers baked and verified.')


if __name__ == '__main__': main()
