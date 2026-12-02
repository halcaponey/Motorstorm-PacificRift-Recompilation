import copy
import struct
import unittest
import zlib

import exhaust_setup as exhaust


def fixture():
    names = ['|BODY_COL', '|BODY_COL|BODY', '|BODY_COL|BODY|EXHAUST_TAILPIPE_L',
             '|BODY_COL|BODY|EXHAUST_TAILPIPE_R', '|BODY_COL|BODY|left_hand']
    labels = b''.join(n.encode()+b'\0' for n in names)
    identity = [1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1]
    parent = [0,0,-1,0,0,1,0,0,1,0,0,0,1,.7,-2,1]
    matrices = b''.join(struct.pack('>16f', *(parent if i == 0 else identity)) for i in range(len(names)))
    entries = []
    for k in (1, 2):
        uid = b'\0\x0b'+k.to_bytes(6, 'big')
        data = (b'EVOSBIG '+uid+struct.pack('>HHI',2,0,len(names))+matrices+
                bytes(4*len(names))+b''.join(struct.pack('>I',zlib.crc32(n.lower().encode())) for n in names)+
                struct.pack('>I',len(labels))+labels+b'untouched trailer')
        entries.append({'id':uid,'deps':[],'names':['fixture'+str(k)],'paths':[],'data':data})
    uid = b'\0\x03'+b'\x11'*6
    entries.append({'id':uid,'deps':[],'names':['mesh'],'paths':[],'data':b'EVOSBIG '+uid+b'unchanged'})
    prefix = bytearray(32); prefix[:8] = b'EVOSBIG '
    header = bytearray(52); header[:8] = b'EVOSBIG '
    struct.pack_into('>HHI',header,16,1,0,0x11111111)
    return exhaust.frames.native.serialize({'prefix':prefix,'header':header,'slen':0}, entries)


class ExhaustPlacementTests(unittest.TestCase):
    def setUp(self):
        self.setup = {'schema':1,'coordinates':'model-metres','outlets':[
            {'marker':'L','position':[.45,.3,-1.9],'direction':[.3,0,-1]}]}

    def test_world_transform_single_outlet_and_untouched_resources(self):
        original = fixture(); baked = exhaust.apply(original, self.setup)
        exhaust.apply(baked, self.setup, verify=True)
        self.assertEqual(exhaust.apply(baked, self.setup), baked)
        before = exhaust.frames.native.parse(original)['entries']
        after = exhaust.frames.native.parse(baked)['entries']
        self.assertEqual(before[-1], after[-1])
        for old, new in zip(before[:2], after[:2]):
            self.assertEqual(old['id'], new['id'])
            a, b = old['data'], new['data']
            # Only the selected matrix and the disabled locator name may change.
            allowed = set(range(24+64*2,24+64*3))
            start = b.index(b'UNUSED__TAILPIPE_R')
            allowed.update(range(start,start+8))
            allowed.update(range(24+68*5+4*3,24+68*5+4*4))
            self.assertEqual(len(a), len(b))
            self.assertTrue(all(x==y or i in allowed for i,(x,y) in enumerate(zip(a,b))))
            names, _, world, _ = exhaust.frames.hierarchy(b)
            self.assertNotIn(exhaust.PREFIX+exhaust.ACTIVE+'R', names)
            hashes=struct.unpack_from('>5I',b,24+68*5)
            self.assertNotIn(zlib.crc32((exhaust.PREFIX+exhaust.ACTIVE+'R').lower().encode()),hashes)
            self.assertIn(zlib.crc32((exhaust.PREFIX+exhaust.INACTIVE+'R').lower().encode()),hashes)
            matrix = world[exhaust.PREFIX+exhaust.ACTIVE+'L']
            for actual, expected in zip(matrix[12:15], [.45,.3,-1.9]):
                self.assertAlmostEqual(actual, expected, places=5)
            for actual, expected in zip(matrix[8:11], [-.2873478856,0,.9578262852]):
                self.assertAlmostEqual(actual, expected, places=5)
        with self.assertRaisesRegex(ValueError, 'not baked'):
            exhaust.apply(original, self.setup, verify=True)

    def test_disabled_outlet_can_be_reenabled(self):
        single = exhaust.apply(fixture(), self.setup)
        both = copy.deepcopy(self.setup)
        both['outlets'].append({'marker':'R','position':[-.4,.4,-1.8],'direction':[0,-1,0]})
        baked = exhaust.apply(single, both)
        exhaust.apply(baked, both, verify=True)
        for entry in exhaust.frames.native.parse(baked)['entries'][:2]:
            names = exhaust.frames.hierarchy(entry['data'])[0]
            self.assertIn(exhaust.PREFIX+exhaust.ACTIVE+'R', names)

    def test_stale_lookup_hash_is_rejected_and_repaired(self):
        baked=exhaust.apply(fixture(),self.setup)
        pack=exhaust.frames.native.parse(baked)
        row=pack['entries'][0];body=bytearray(row['data'])
        struct.pack_into('>I',body,24+68*5+4*3,zlib.crc32((exhaust.PREFIX+exhaust.ACTIVE+'R').lower().encode()))
        row['data']=bytes(body);stale=exhaust.frames.native.serialize(pack,pack['entries'])
        with self.assertRaisesRegex(ValueError,'lookup hash'):exhaust.apply(stale,self.setup,verify=True)
        self.assertEqual(exhaust.apply(stale,self.setup),baked)

    def test_invalid_and_unsupported_outlets_are_rejected(self):
        for field, values in [('position',[float('nan'),0,0]),('position',[21,0,0]),
                              ('position',[True,0,0]),('direction',[0,0,0])]:
            value = copy.deepcopy(self.setup);value['outlets'][0][field] = values
            with self.assertRaises(ValueError):exhaust.apply(fixture(), value)
        bad = copy.deepcopy(self.setup);bad['outlets'] *= 2
        with self.assertRaisesRegex(ValueError, 'duplicate'):exhaust.apply(fixture(), bad)
        bad = copy.deepcopy(self.setup);bad['outlets'][0]['marker'] = 'L4'
        with self.assertRaisesRegex(ValueError, 'lacks'):exhaust.apply(fixture(), bad)
        bad = copy.deepcopy(self.setup);bad['outlets'] = []
        with self.assertRaises(ValueError):exhaust.apply(fixture(), bad)


if __name__ == '__main__':
    unittest.main()
