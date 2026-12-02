import struct,unittest
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from unittest.mock import patch
import make_headlight_pack as h

def sections(indices=(10,11,12),name='|BODY|LIGHT_FL|LIGHT_FLShape',uid=3):
    vertex=(1).to_bytes(6,'big');index=(2).to_bytes(6,'big')
    mesh=bytearray(58);struct.pack_into('>H',mesh,8,1);i=14
    mesh[i:i+6]=bytes.fromhex('005004000003');mesh[i+6:i+12]=vertex;mesh[i+13:i+15]=b'\0\4';mesh[i+15:i+21]=index
    struct.pack_into('>IIII',mesh,i+23,0,0,0,len(indices))
    return [(3,vertex,[],struct.pack('>III',0,16,100)),
            (4,index,[],struct.pack('>III',0,2,len(indices))+struct.pack('>%dH'%len(indices),*indices)),
            (8,uid.to_bytes(6,'big'),[name],bytes(mesh))]

def resource_pack(entries):
    data=bytearray(4096);data[:8]=b'EVOSBIG ';struct.pack_into('>I',data,16,64);data[64:72]=b'EVOSBIG '
    names=b'';offsets=[]
    for _,_,labels,_ in entries:
        row=[]
        for name in labels:row.append(len(names));names+=name.encode('latin1')+b'\0'
        offsets.append(row)
    struct.pack_into('>HHIIIIII',data,80,1,0,0,len(entries),0,0,len(names),0)
    data[116:116+len(names)]=names;cursor=116+len(names);payload=2048
    for (kind,uid,labels,body),row in zip(entries,offsets):
        resource=b'EVOSBIG '+struct.pack('>H',kind)+uid+body
        data[payload:payload+len(resource)]=resource;struct.pack_into('>II',data,cursor+8,len(resource),payload);cursor+=16
        struct.pack_into('>HH',data,cursor,0,len(labels));cursor+=4
        for offset in row:struct.pack_into('>I',data,cursor,offset);cursor+=4
        struct.pack_into('>H',data,cursor,0);cursor+=2;payload+=len(resource)
    return bytes(data[:payload])

class Archive:
    def __init__(self,entries):self.entries=entries
    def members(self):return [('/packed_vehicles/fixture%d.rpk'%i,i) for i in range(len(self.entries))]
    def read(self,i):return self.entries[i]

class CatalogTests(unittest.TestCase):
    def test_binary_directory_and_mesh_ranges(self):
        entries=sections();decoded=h.resources(resource_pack(entries));self.assertEqual(decoded,entries)
        self.assertEqual(list(h.mesh_signatures(decoded)),[(True,h.signature([10,11,12]))])
    def test_census_excludes_nonfront_collision(self):
        front=sections();rear=sections(name='|BODY|LIGHT_BL|BULB_BLShape');unique=sections(indices=(20,21,22))
        keys,meta=h.collect(Archive([front,rear,unique]),lambda x:x)
        self.assertEqual(keys,[h.signature([20,21,22])]);self.assertEqual(meta['ambiguous_excluded'],1)
    def test_dead_damaged_and_rear_are_not_front(self):
        for name in ['|LIGHT_FL_DEAD|x','|LIGHT_FR|DAMAGED','|LIGHT_BR|x','|BULB_BL|x','|WINDOW_F|x']:
            self.assertFalse(list(h.mesh_signatures(sections(name=name)))[0][0])
        for name in ['|LIGHT_FR|x','|BULB_F|x','|BULB_FL_1|x']:
            self.assertTrue(list(h.mesh_signatures(sections(name=name)))[0][0])
    def test_restarts_and_order_are_retained(self):
        self.assertEqual(list(h.mesh_signatures(sections(indices=(10,65535,11,12))))[0][1],h.signature([10,11,12]))
        self.assertNotEqual(h.signature([10,11,12]),h.signature([12,11,10]))
    def test_unknown_layout_aborts(self):
        items=sections();body=bytearray(items[-1][3]);body[14]=1;items[-1]=(*items[-1][:3],bytes(body))
        with self.assertRaisesRegex(ValueError,'Unknown mesh draw layout'):h.collect(Archive([items]),lambda x:x)
    def test_unknown_index_format_aborts(self):
        items=sections();body=bytearray(items[1][3]);struct.pack_into('>I',body,4,4);items[1]=(*items[1][:3],bytes(body))
        with self.assertRaisesRegex(ValueError,'Unknown mesh buffer'):h.collect(Archive([items]),lambda x:x)
    def test_invalid_extents_are_rejected(self):
        data=bytearray(resource_pack(sections()));struct.pack_into('>I',data,16,0xffffffff)
        with self.assertRaises(ValueError):h.resources(data)
        items=sections(indices=(99,100,101))
        with self.assertRaisesRegex(ValueError,'vertex extent'):list(h.mesh_signatures(items))
        items=sections();body=bytearray(items[-1][3]);struct.pack_into('>I',body,14+35,0xffffffff);items[-1]=(*items[-1][:3],bytes(body))
        with self.assertRaisesRegex(ValueError,'index extent'):list(h.mesh_signatures(items))
    def test_duplicate_identity_and_capacity_are_rejected(self):
        items=sections()
        with self.assertRaisesRegex(ValueError,'Duplicate'):list(h.mesh_signatures(items+[items[0]]))
        with patch.object(h,'MAX_SIGNATURES',1):
            with self.assertRaisesRegex(ValueError,'bounded'):h.collect(Archive([sections(),sections(indices=(20,21,22))]),lambda x:x)
    def test_ambiguous_only_catalog_does_not_publish(self):
        with self.assertRaisesRegex(ValueError,'No valid'):h.collect(Archive([sections(),sections(name='|LIGHT_BL|x')]),lambda x:x)
if __name__=='__main__':unittest.main()
