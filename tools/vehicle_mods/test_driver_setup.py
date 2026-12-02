import json
import struct
import unittest
import driver_setup as d


def model():
    names = ['|BODY_COL', '|BODY_COL|BODY', '|BODY_COL|BODY|RIDER_MOUNT',
             '|BODY_COL|BODY|left_hand', '|BODY_COL|BODY|right_hand']
    matrices = []
    for i in range(len(names)):
        # A rotated parent exercises world -> local conversion, not just offsets.
        matrix = [0,0,-1,0,0,1,0,0,1,0,0,0,0,.7,0,1] if i == 0 else [1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1]
        matrices.append(struct.pack('>16f', *matrix))
    labels = b''.join(n.encode()+b'\0' for n in names)
    entries = []
    for k in (1, 2):
        uid = b'\0\x0b'+k.to_bytes(6, 'big')
        data = b'EVOSBIG '+uid+struct.pack('>HHI',2,0,len(names))+b''.join(matrices)+b'\0'*(8*len(names))+struct.pack('>I',len(labels))+labels
        entries.append({'id':uid,'deps':[],'names':['fixture'+str(k)],'paths':[],'data':data})
    uid = b'\0\x03'+b'\x11'*6
    entries.append({'id':uid,'deps':[],'names':['unmodified mesh'],'paths':[],'data':b'EVOSBIG '+uid+b'unchanged'})
    prefix = bytearray(32); prefix[:8] = b'EVOSBIG '
    header = bytearray(52); header[:8] = b'EVOSBIG '
    struct.pack_into('>HHI',header,16,1,0,0x11111111)
    return d.native.serialize({'prefix':prefix,'header':header,'slen':0}, entries)


class DriverSetupTests(unittest.TestCase):
    def setUp(self):
        self.setup = {'schema':1,'coordinates':'model-metres','anchors':{
            'riderMount':[.4,-.2,1.1],'leftHand':[.6,1.2,1.6],'rightHand':[.2,1.2,1.6]}}

    def test_all_liveries_baked_and_other_resources_preserved(self):
        original = model(); baked = d.apply(original, self.setup)
        d.apply(baked, self.setup, verify=True)
        self.assertEqual(d.apply(baked, self.setup), baked)
        self.assertEqual(d.native.parse(original)['entries'][-1], d.native.parse(baked)['entries'][-1])
        with self.assertRaisesRegex(ValueError, 'not baked'): d.apply(original, self.setup, verify=True)

    def test_bad_positions_and_missing_nodes_rejected(self):
        for value in [float('nan'), 21, True]:
            setup = json.loads(json.dumps(self.setup)); setup['anchors']['leftHand'][0] = value
            with self.assertRaises(ValueError): d.apply(model(), setup)
        self.setup['anchors'].update(leftFoot=[.2,.3,.4],rightFoot=[-.2,.3,.4])
        with self.assertRaisesRegex(ValueError, 'Missing'): d.apply(model(), self.setup)

    def test_camera_uses_custom_marker_coordinates(self):
        baked = d.apply(model(), self.setup)
        camera = d.cockpit_camera(b'CAMERA 2 FIXED_FORWARD 10 0 9 9 0 0 0\n', baked).decode()
        self.assertIn('CAMERA 3 FIXED_FORWARD 8.5 -0.400000 0.800000 -1.150000', camera)
        self.assertIn('CAMERA 3 FIXED_REAR', camera)


if __name__ == '__main__': unittest.main()
