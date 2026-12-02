"""Visual marker editing in Blender; no character rig or animation replacement.

Open the vehicle scene, run with --setup driver.json --create --save scene.blend.
Move the labelled seat/hand/foot markers, then run with --export driver.json.
sceneToModel in the JSON describes the source scene's axes (metres).
"""
import argparse
import json
from pathlib import Path
import sys
import bpy
from mathutils import Matrix, Vector
sys.path.insert(0, str(Path(__file__).resolve().parent))
from driver_setup import checked, NAMES

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--setup', type=Path, required=True)
parser.add_argument('--create', action='store_true')
parser.add_argument('--export', type=Path)
parser.add_argument('--save', type=Path)
args = parser.parse_args(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else [])
setup = checked(json.loads(args.setup.read_text(encoding='utf-8')))
axis = Matrix(setup.get('authoring', {}).get('sceneToModel', [[1,0,0],[0,0,1],[0,-1,0]]))
if abs(axis.determinant()) < 1e-6: raise ValueError('Invalid authoring axes')
inverse = axis.inverted()
prefix = 'MS_driver_'

if args.create:
    collection = bpy.data.collections.get('MotorStorm driver placement')
    if collection is None:
        collection = bpy.data.collections.new('MotorStorm driver placement')
        bpy.context.scene.collection.children.link(collection)
    def marker(key, point, size, shape):
        name = prefix+key
        obj = bpy.data.objects.get(name)
        if obj is not None and (obj.type != 'EMPTY' or not obj.get('motorstorm_driver_marker')):
            raise ValueError('Existing non-marker object: '+name)
        if obj is None:
            obj = bpy.data.objects.new(name, None); collection.objects.link(obj)
        obj['motorstorm_driver_marker'] = True
        obj.empty_display_type = shape; obj.empty_display_size = size
        obj.show_name = True; obj.show_in_front = True
        obj.matrix_world.translation = inverse @ Vector(point)
        return obj
    seat_point = setup.get('authoring', {}).get('seatHipPosition')
    seat = marker('seat', seat_point, .12, 'CUBE') if seat_point else None
    for key, point in setup['anchors'].items():
        obj = marker(key, point, .065, 'SPHERE' if key != 'riderMount' else 'PLAIN_AXES')
        if key == 'riderMount' and seat:
            world = obj.matrix_world.copy(); obj.parent = seat; obj.matrix_world = world

if args.export:
    for key in setup['anchors']:
        obj = bpy.data.objects.get(prefix+key)
        if obj is None or not obj.get('motorstorm_driver_marker'): raise ValueError('Missing marker: '+key)
        setup['anchors'][key] = list(axis @ obj.matrix_world.translation)
    seat = bpy.data.objects.get(prefix+'seat')
    if seat: setup.setdefault('authoring', {})['seatHipPosition'] = list(axis @ seat.matrix_world.translation)
    checked(setup)
    args.export.write_text(json.dumps(setup, indent=2)+'\n', encoding='utf-8')
    print('Driver placement exported:', args.export)
if args.save:
    bpy.ops.wm.save_as_mainfile(filepath=str(args.save.resolve()))
