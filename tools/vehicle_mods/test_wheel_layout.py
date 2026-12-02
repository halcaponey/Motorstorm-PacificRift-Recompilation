"""Synthetic topology checks; fixtures contain no game data."""
import copy
import unittest
import xml.etree.ElementTree as ET
import json
import tempfile
import uuid
from pathlib import Path
import wheel_layout as layout
import car_codec


def fixture():
    root = ET.Element('VehicleDefinitions')
    for name, kind in [('Atv', 1), ('Buggy', 2)]:
        node = ET.SubElement(root, 'Vehicle', name=name)
        ET.SubElement(node, 'Basics', numWheels='4', numDiffs='1', vehicleTypeEnum=str(kind))
        for i in range(4):
            ET.SubElement(node, 'Wheel', steerRatio='1' if i < 2 else '0', offset=str(i), ackerman=str(i), fixture=str(i))
        for i in range(4):
            spring = ET.SubElement(node, 'Suspension', fixture=str(i))
            ET.SubElement(spring, 'position', X=str(i), Y='2', Z=str(3-i))
        diff = ET.SubElement(node, 'Differential', numRotatables='2')
        for i in (2, 3):
            ET.SubElement(diff, 'Rotatable', rType='2', rIndex=str(i))
    return ET.tostring(root)


class LayoutTests(unittest.TestCase):
    def test_exact_append_and_three_distinct_records(self):
        raw = fixture()
        result = layout.append_templates(raw, [('buggy99', 'buggy', layout.TRIKE)])
        closing = b'</VehicleDefinitions>'
        self.assertTrue(result.startswith(raw[:raw.index(closing)]))
        root = ET.fromstring(result)
        original = ET.fromstring(raw)
        for old, new in zip(original, root):
            item = copy.deepcopy(new); item.tail = old.tail
            self.assertEqual(ET.tostring(old), ET.tostring(item))
        trike = root[-1]
        self.assertEqual(trike.get('name'), 'buggy99')
        self.assertEqual(trike.find('Basics').get('numWheels'), '3')
        self.assertEqual([w.get('fixture') for w in trike.findall('Wheel')], ['0', '2', '3'])
        self.assertEqual([s.get('fixture') for s in trike.findall('Suspension')], ['0', '2', '3'])
        self.assertEqual(trike.find('Wheel').get('offset'), '0')
        self.assertEqual(trike.find('Suspension/position').get('X'), '0')
        self.assertEqual([x.get('rIndex') for x in trike.findall('Differential/Rotatable')], ['1', '2'])
        self.assertEqual(layout.append_templates(raw, []), raw)

    def test_reject_incompatible_sources_and_capacity(self):
        cases = [fixture().replace(b'numWheels="4"', b'numWheels="2"'),
                 fixture().replace(b'rIndex="3"', b'rIndex="9"')]
        for raw in cases:
            with self.assertRaises(ValueError):
                layout.append_templates(raw, [('buggy99', 'buggy', layout.TRIKE)])
        for request in [('bike99', 'bike', layout.TRIKE), ('buggy02', 'buggy', layout.TRIKE), ('buggy99', 'buggy', 'bad')]:
            with self.assertRaises(ValueError):
                layout.append_templates(fixture(), [request])
        with self.assertRaises(ValueError):
            layout.append_templates(fixture(), [('buggy99', 'buggy', layout.TRIKE)] * 2)
        with self.assertRaises(ValueError):
            layout.append_templates(fixture(), [('buggy%02d' % i, 'buggy', layout.TRIKE) for i in range(50, 64)])

    def test_dimensions_and_editing_keep_the_installed_topology(self):
        result = layout.append_templates(fixture(), [('buggy99', 'buggy', layout.TRIKE, .7, [0, -.1, -.1])])
        springs = ET.fromstring(result)[-1].findall('Suspension')
        self.assertAlmostEqual(float(springs[1].find('position').get('Y')), 1.9)
        self.assertAlmostEqual(float(springs[0].find('position').get('Z')), 2.1)
        for scale in [True, float('nan'), 0, 3]:
            with self.assertRaises(ValueError):
                layout.checked_fit(layout.TRIKE, scale)
        with tempfile.TemporaryDirectory(prefix='mspr-trike-test-') as name:
            root = Path(name)
            identifier = str(uuid.uuid4())
            folder = root / 'mods/custom-vehicles' / identifier
            folder.mkdir(parents=True)
            stats = {'schema': 1, 'wheelLayout': layout.TRIKE, 'wheelbaseScale': .7,
                     'wheelHeightOffsets': [0, -.1, -.1],
                     'values': {key: (lo+hi)/2 for key, (lo, hi, _) in car_codec.FIELDS.items()}}
            (folder/'installed.json').write_text(json.dumps({'type': 'installed-custom-vehicle', 'id': identifier}))
            (folder/'vehicle.json').write_text(json.dumps({'name': 'Synthetic trike', 'class': 'buggy', 'vehicleId': 'buggy99', 'icon': 'icon.png', 'paints': []}))
            (folder/'icon.png').write_bytes(b'synthetic icon, not decoded by this stats test')
            (folder/'stats.json').write_text(json.dumps(stats))
            edited = {'schema': 1, 'values': {**stats['values'], 'massKg': 570}}
            result = car_codec.run({'command': 'stats', 'root': str(root), 'id': identifier, 'stats': edited})
            self.assertEqual(result['stats']['wheelLayout'], layout.TRIKE)
            self.assertEqual(result['stats']['wheelbaseScale'], .7)
            target = root/'physics.bin'
            car_codec.run({'command': 'physics', 'root': str(root), 'ids': [identifier], 'file': str(target)})
            packet = target.read_bytes()
            self.assertEqual(packet[:4], b'MVP3')
            self.assertEqual(int.from_bytes(packet[24:28], 'big'), 0x80000002)
            before = (folder/'stats.json').read_bytes()
            with self.assertRaises(ValueError):
                car_codec.run({'command': 'stats', 'root': str(root), 'id': identifier,
                               'stats': {**edited, 'wheelLayout': None}})
            self.assertEqual((folder/'stats.json').read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
