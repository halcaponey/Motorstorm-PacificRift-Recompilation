"""Authored native XML topology/gearbox checks; no game data."""
import copy
import unittest
import xml.etree.ElementTree as ET
import wheel_layout as layout
import car_codec
from test_wheel_layout import fixture

def source():
    root=ET.fromstring(fixture())
    for node in root:
        ET.SubElement(node,'Gearbox',rType='1',rotatableIndex='0',numGears='5')
    return ET.tostring(root)

class TadpoleTests(unittest.TestCase):
    def test_two_steered_fronts_and_one_driven_rear(self):
        raw=source();out=layout.append_templates(raw,[('buggy98','buggy',layout.TADPOLE,.5,[.1,.1,-.1])])
        self.assertTrue(out.startswith(raw[:raw.index(b'</VehicleDefinitions>')]))
        node=ET.fromstring(out)[-1]
        self.assertEqual(node.find('Basics').get('numWheels'),'3')
        self.assertEqual(node.find('Basics').get('numDiffs'),'0')
        self.assertFalse(node.findall('Differential'))
        self.assertEqual([x.get('fixture') for x in node.findall('Wheel')],['0','1','2'])
        self.assertEqual([x.get('steerRatio') for x in node.findall('Wheel')],['1','1','0'])
        self.assertEqual(node.findall('Suspension')[2].find('position').get('X'),'0')
        self.assertEqual(node.findall('Wheel')[2].get('offset'),'0')
        self.assertEqual(node.find('Gearbox').get('rType'),'2')
        self.assertEqual(node.find('Gearbox').get('rotatableIndex'),'2')
        self.assertEqual([float(x.find('position').get('Z')) for x in node.findall('Suspension')],[1.5,1,.5])

    def test_reject_unknown_connections_and_invalid_fit(self):
        for raw in [fixture(),source().replace(b'rotatableIndex="0"',b'rotatableIndex="9"')]:
            with self.assertRaises(ValueError):layout.append_templates(raw,[('buggy98','buggy',layout.TADPOLE)])
        stats={'schema':1,'wheelLayout':layout.TADPOLE,'values':{key:(lo+hi)/2 for key,(lo,hi,_) in car_codec.FIELDS.items()}}
        stats['values'].update(frontTrackScale=.7,rearTrackScale=.7)
        car_codec.checked_stats(stats)
        stats['values']['rearTrackScale']=.8
        with self.assertRaises(ValueError):car_codec.checked_stats(stats)

    def test_both_layouts_coexist_without_rewriting_originals(self):
        raw=source();out=layout.append_templates(raw,[('buggy99','buggy',layout.TRIKE),('buggy98','buggy',layout.TADPOLE)])
        nodes=ET.fromstring(out);self.assertEqual([n.get('name') for n in nodes],['Atv','Buggy','buggy99','buggy98'])
        self.assertEqual(len(nodes[-2].findall('Differential')),1)
        self.assertEqual(len(nodes[-1].findall('Differential')),0)
        self.assertEqual(len(nodes[-2].findall('Wheel')),3)
        self.assertEqual(len(nodes[-1].findall('Wheel')),3)

if __name__=='__main__':unittest.main()
