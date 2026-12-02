"""Add model-specific wheel layouts through the player's original AOT XML reader.

No retail template is changed. The original game constructs an additional,
named template; the native mod adapter selects that exact model name.
"""
import copy
import math
import re
import xml.etree.ElementTree as ET

TRIKE = 'one-front-two-rear'
TADPOLE = 'two-front-one-rear'
CLASSES = {'atv': ('Atv', 1), 'buggy': ('Buggy', 2)}


def checked(layout, vehicle_class=None):
    if layout is None:
        return None
    if layout not in (TRIKE, TADPOLE) or (vehicle_class is not None and vehicle_class not in CLASSES):
        raise ValueError('Unsupported native wheel layout/class')
    return layout


def checked_fit(layout, wheelbase=1, heights=None):
    if isinstance(wheelbase,bool) or not isinstance(wheelbase,(int,float)) or not math.isfinite(wheelbase) or not .25<=wheelbase<=2:
        raise ValueError('Invalid native layout wheelbase scale')
    if heights is None:heights=[0,0,0]
    if not isinstance(heights,list) or len(heights)!=3 or any(isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or abs(v)>2 for v in heights):
        raise ValueError('Invalid native layout wheel heights')
    if not layout and (wheelbase!=1 or any(heights)):
        raise ValueError('Custom layout dimensions require a wheel layout')
    return wheelbase,heights


def append_templates(original, requests):
    """Append validated trike templates, preserving every original input byte."""
    if not requests:
        return original
    root = ET.fromstring(original)
    if root.tag != 'VehicleDefinitions':
        raise ValueError('Unknown original vehicle definitions')
    vehicles = root.findall('Vehicle')
    names = {node.get('name', '').lower() for node in vehicles}
    # The original 1.00 registry holds at most 15 templates.
    if len(vehicles) + len(requests) > 15:
        raise ValueError('Native vehicle-template capacity exceeded')
    additions = []
    for request in requests:
        model,vehicle_class,layout=request[:3]
        wheelbase,heights=checked_fit(layout,request[3] if len(request)>3 else 1,request[4] if len(request)>4 else None)
        checked(layout, vehicle_class)
        if not re.fullmatch(r'(atv|buggy)[5-9][0-9]', model) or not model.startswith(vehicle_class) or model in names:
            raise ValueError('Invalid/duplicate custom template name')
        donor_name, number = CLASSES[vehicle_class]
        matches = [node for node in vehicles if node.get('name') == donor_name]
        if len(matches) != 1:
            raise ValueError('Missing/ambiguous native layout donor')
        node = copy.deepcopy(matches[0])
        basics = node.find('Basics')
        wheels = node.findall('Wheel')
        springs = node.findall('Suspension')
        diffs = node.findall('Differential')
        if basics is None or basics.get('numWheels') != '4' or basics.get('numDiffs') != '1' or basics.get('vehicleTypeEnum') != str(number):
            raise ValueError('Incompatible native trike donor')
        if len(wheels) != 4 or len(springs) != 4 or len(diffs) != 1:
            raise ValueError('Unknown native wheel/spring/differential layout')
        rotatables = diffs[0].findall('Rotatable')
        if diffs[0].get('numRotatables') != '2' or {(x.get('rType'), x.get('rIndex')) for x in rotatables} != {('2', '2'), ('2', '3')}:
            raise ValueError('Trike needs the native rear-wheel-drive differential')
        if any(s.find('position') is None for s in springs):
            raise ValueError('Missing native spring position')
        if float(wheels[0].get('steerRatio', '0')) == 0 or any(float(wheels[i].get('steerRatio', '1')) != 0 for i in (2, 3)):
            raise ValueError('Unknown native steering layout')
        node.set('name', model)
        basics.set('numWheels', '3')
        if layout == TADPOLE:
            # Keep both original steering contacts and one centred rear wheel.
            # The original Bike demonstrates the native direct wheel gearbox
            # connection (rType=2); no one-output differential is invented.
            gearbox = node.find('Gearbox')
            if gearbox is None or gearbox.get('rType') != '1' or gearbox.get('rotatableIndex') != '0':
                raise ValueError('Unknown native gearbox connection')
            basics.set('numDiffs', '0')
            node.remove(diffs[0])
            gearbox.set('rType', '2')
            gearbox.set('rotatableIndex', '2')
            node.remove(wheels[3])
            node.remove(springs[3])
            wheels[2].set('offset', '0')
            wheels[2].set('ackerman', '0')
            springs[2].find('position').set('X', '0')
            for spring, height in zip(springs[:3], heights):
                position = spring.find('position')
                position.set('Z', format(float(position.get('Z')) * wheelbase, '.9g'))
                position.set('Y', format(float(position.get('Y')) + height, '.9g'))
            additions.append(ET.tostring(node, encoding='utf-8', short_empty_elements=True))
            names.add(model)
            continue
        # Front, rear left, rear right: retain the original individual wheel
        # and spring records, removing only the second front wheel.
        node.remove(wheels[1])
        node.remove(springs[1])
        wheels[0].set('offset', '0')
        wheels[0].set('ackerman', '0')
        springs[0].find('position').set('X', '0')
        for spring,height in zip((springs[0],springs[2],springs[3]),heights):
            position=spring.find('position')
            position.set('Z',format(float(position.get('Z'))*wheelbase,'.9g'))
            position.set('Y',format(float(position.get('Y'))+height,'.9g'))
        for item in rotatables:
            item.set('rIndex', str(int(item.get('rIndex')) - 1))
        additions.append(ET.tostring(node, encoding='utf-8', short_empty_elements=True))
        names.add(model)
    closing = b'</VehicleDefinitions>'
    if original.count(closing) != 1:
        raise ValueError('Unknown native definitions closing tag')
    at = original.index(closing)
    result = original[:at] + b'\n' + b'\n'.join(additions) + b'\n' + original[at:]
    ET.fromstring(result)
    return result
