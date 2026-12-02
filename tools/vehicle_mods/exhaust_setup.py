"""Bake custom exhaust/boost outlets into the original native model locators.

Positions use model metres (+X left, +Y up, +Z forward), including the root
transform. Direction is the outward flow; [0,0,-1] points backwards. The
original AOT effect system reads these locators and skips absent outlets.
Only existing exhaust locator matrices/names change, across every livery/LOD.
"""
import argparse
import json
import math
from pathlib import Path
import struct
import zlib

import driver_setup as frames

MARKERS = ('L', 'R', 'L2', 'R2', 'L3', 'R3', 'L4', 'R4')
PREFIX = '|BODY_COL|BODY|'
ACTIVE = 'EXHAUST_TAILPIPE_'
INACTIVE = 'UNUSED__TAILPIPE_'


def vector(value, label, limit):
    if not isinstance(value, list) or len(value) != 3 or any(
            isinstance(v, bool) or not isinstance(v, (int, float)) or
            not math.isfinite(v) or abs(v) > limit for v in value):
        raise ValueError('Invalid exhaust '+label)
    return value


def unit(v):
    length = math.sqrt(sum(x*x for x in v))
    if length < 1e-6:
        raise ValueError('Exhaust direction must be nonzero')
    return [x/length for x in v]


def cross(a, b):
    return [a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]]


def checked(value):
    if not isinstance(value, dict) or value.get('schema') != 1 or value.get('coordinates') != 'model-metres':
        raise ValueError('Unsupported exhaust placement format')
    outlets = value.get('outlets')
    if not isinstance(outlets, list) or not 1 <= len(outlets) <= 8:
        raise ValueError('Exhaust placement needs 1 to 8 outlets')
    seen = set()
    for outlet in outlets:
        if not isinstance(outlet, dict) or set(outlet) != {'marker', 'position', 'direction'}:
            raise ValueError('An exhaust outlet needs marker, position and direction')
        marker = outlet['marker']
        if not isinstance(marker, str) or marker not in MARKERS or marker in seen:
            raise ValueError('Invalid or duplicate exhaust marker')
        seen.add(marker)
        vector(outlet['position'], 'position', 20)
        unit(vector(outlet['direction'], 'direction', 10))
    return value


def basis(direction):
    z = [-x for x in unit(direction)]  # native effect flows along negative Z
    reference = [0, 1, 0] if abs(z[1]) < .99 else [0, 0, 1]
    x = unit(cross(reference, z))
    return [x, cross(z, x), z]


def marker_nodes(names):
    found = {}
    for name in names:
        for prefix in (ACTIVE, INACTIVE):
            if not name.startswith(PREFIX+prefix):
                continue
            marker = name[len(PREFIX+prefix):]
            if marker not in MARKERS or marker in found:
                raise ValueError('Invalid or ambiguous native exhaust marker')
            if any(other.startswith(name+'|') for other in names):
                raise ValueError('Exhaust marker must be a leaf node')
            found[marker] = name
    return found


def apply(data, setup, verify=False):
    outlets = {row['marker']: row for row in checked(setup)['outlets']}
    pack = frames.native.parse(data)
    count = 0
    for entry in pack['entries']:
        if entry['id'][:2] != b'\0\x0b':
            continue
        body = entry['data']
        names, local, world, indices = frames.hierarchy(body)
        markers = marker_nodes(names)
        if not markers:
            continue
        if outlets.keys() - markers.keys():
            raise ValueError('Donor lacks requested exhaust markers: '+','.join(sorted(outlets.keys()-markers.keys())))
        output = bytearray(body)
        cursor = 24+72*len(names)+4
        offsets = {}
        for name in names:
            offsets[name] = cursor
            cursor += len(name.encode('ascii'))+1
        for marker, name in markers.items():
            active = marker in outlets
            target_name = PREFIX+(ACTIVE if active else INACTIVE)+marker
            # The runtime finds nodes through this lowercase CRC32 table,
            # independently of the readable names. Keep both in sync.
            hash_at = 24+68*len(names)+4*indices[name]
            target_hash = zlib.crc32(target_name.lower().encode('ascii'))
            if verify:
                if name != target_name:
                    raise ValueError('Exhaust outlet count is not baked into the model')
                if struct.unpack_from('>I', body, hash_at)[0] != target_hash:
                    raise ValueError('Exhaust lookup hash is not baked into the model')
            else:
                # Equal-length names preserve the native table and every node index.
                assert len(target_name) == len(name)
                at = offsets[name]
                output[at:at+len(name)] = target_name.encode('ascii')
                struct.pack_into('>I', output, hash_at, target_hash)
            if not active:
                continue
            target = outlets[marker]
            rotation = basis(target['direction'])
            if verify:
                actual = world[name]
                if max(abs(a-b) for a, b in zip(actual[12:15], target['position'])) > .0001 or any(
                        abs(actual[r*4+c]-rotation[r][c]) > .0001 for r in range(3) for c in range(3)):
                    raise ValueError('Exhaust placement is not baked into the model: '+marker)
                continue
            parent = world[name.rsplit('|', 1)[0]]
            point = frames.local_point(parent, target['position'])
            rows = []
            for row in rotation:
                # Transform a world-space direction through the parent's inverse.
                rows.extend(frames.local_point(parent, [row[k]+parent[12+k] for k in range(3)]))
                rows.append(0)
            rows.extend(point+[1])
            struct.pack_into('>16f', output, 24+64*indices[name], *rows)
        if not verify:
            entry['data'] = bytes(output)
        count += 1
    if not count:
        raise ValueError('Model has no supported native exhaust locators')
    if verify:
        return data
    output = frames.native.serialize(pack, pack['entries'])
    apply(output, setup, verify=True)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', type=Path, required=True)
    parser.add_argument('--setup', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    if args.model.resolve() == args.out.resolve():
        raise ValueError('Use a separate output file to preserve the input model')
    setup = json.loads(args.setup.read_text(encoding='utf-8'))
    args.out.write_bytes(apply(args.model.read_bytes(), setup))
    print('Custom exhaust outlets baked and verified.')


if __name__ == '__main__':
    main()
