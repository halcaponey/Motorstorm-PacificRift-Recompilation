"""Independent synthetic regression for the car loader's native split files."""
import sys,struct,unittest,json,tempfile,uuid,io
from unittest.mock import patch
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import car_codec
native=car_codec.native

def uid(kind,index):return struct.pack('>H',kind)+index.to_bytes(6,'big')
def entry(kind,index,name,deps=()):
    identity=uid(kind,index)
    return {'id':identity,'deps':list(deps),'names':[name],'paths':[''],
            'data':b'EVOSBIG '+identity+('synthetic '+name).encode()}

class NativeSplitTests(unittest.TestCase):
    def setUp(self):
        self.shared=entry(3,10,'shared vertices')
        self.normal=entry(16,11,'rallycar98_LV01',[self.shared['id'],uid(11,12)])
        self.rig=entry(11,12,'rallycar98_LV01')
        self.lite=entry(16,13,'rallycar98_LV01_lite',[self.shared['id'],self.rig['id']])
        self.other=entry(16,14,'rallycar98_LV50')
        self.root=entry(9,15,'rallycar98',[self.normal['id'],self.lite['id'],self.other['id']])
        self.entries=[self.root,self.shared,self.normal,self.rig,self.lite,self.other]
        self.pack={'prefix':b'EVOSBIG '+struct.pack('>III',0,0,20),'slen':0,'root':self.root['id'],
            'header':b'EVOSBIG '+uid(1,99)+struct.pack('>HH6I',1,0,0x11111111,0,0,0,0,0)+self.root['id']}
        self.data=native.serialize(self.pack,self.entries)

    def test_normal_and_lite_use_distinct_native_roots(self):
        for suffix,root in [('',self.normal),('_lite',self.lite)]:
            split=native.parse(car_codec.split_livery(self.data,'rallycar98','LV01',suffix))
            self.assertEqual(split['root'],root['id'])
            self.assertEqual({e['id'] for e in split['entries']},{root['id'],self.shared['id'],self.rig['id']})
            for e in split['entries']:
                original=next(x for x in self.entries if x['id']==e['id'])
                self.assertEqual(e,original)

    def test_missing_and_duplicate_livery_roots_are_refused(self):
        with self.assertRaises(ValueError):car_codec.split_livery(self.data,'rallycar98','LV99','')
        duplicate=entry(16,21,'rallycar98_LV01')
        data=native.serialize(self.pack,self.entries+[duplicate])
        with self.assertRaises(ValueError):car_codec.split_livery(data,'rallycar98','LV01','')


class PreviewAssetTests(unittest.TestCase):
    def glb(self,extra=None):
        info={'asset':{'version':'2.0'},**(extra or {})};blob=json.dumps(info).encode();blob+=b' '*(-len(blob)%4)
        return struct.pack('<4sIII4s',b'glTF',2,20+len(blob),len(blob),b'JSON')+blob

    def test_optional_self_contained_preview_is_inert_and_preserved(self):
        data={'preview/vehicle.glb':self.glb()};before=dict(data)
        car_codec.checked_preview({'preview':'preview/vehicle.glb'},data)
        self.assertEqual(data,before)
        car_codec.checked_preview({}, {'model/vehicle.rpk':b'independent fixture'})

    def test_missing_unsafe_external_and_malformed_previews_rejected(self):
        for meta,data in [({}, {'preview.glb':self.glb()}),({'preview':'missing.glb'},{}),
            ({'preview':'../preview.glb'},{'../preview.glb':self.glb()}),
            ({'preview':'preview.glb'},{'preview.glb':b'not GLB'}),
            ({'preview':'preview.glb'},{'preview.glb':self.glb({'images':[{'uri':'https://example.test/x.png'}]})}),
            ({'preview':'preview.glb'},{'preview.glb':self.glb({'buffers':'invalid'})})]:
            with self.subTest(meta=meta),self.assertRaises(ValueError):car_codec.checked_preview(meta,data)

    def test_full_detail_preview_over_32_mib_remains_bound_to_native_model(self):
        native=b'full-detail native fixture'
        length=40*1024*1024
        preview=bytearray(self.glb({'buffers':[{'byteLength':length}],
            'extras':{'nativeSourceSha256':car_codec.sha(native)}}))
        preview.extend(struct.pack('<I4s',length,b'BIN\0'))
        preview.extend(bytes(length))
        struct.pack_into('<I',preview,8,len(preview))
        meta={'model':'model.rpk','preview':'preview.glb'}
        car_codec.checked_preview(meta,{'model.rpk':native,'preview.glb':preview})
        with self.assertRaisesRegex(ValueError,'different native model'):
            car_codec.checked_preview(meta,{'model.rpk':native+b'changed','preview.glb':preview})

    def test_native_model_binding_detects_a_stale_preview(self):
        blob=b'independent native fixture';meta={'model':'model.rpk','preview':'preview.glb'}
        preview=self.glb({'extras':{'nativeSourceSha256':car_codec.sha(blob)}})
        car_codec.checked_preview(meta,{'model.rpk':blob,'preview.glb':preview})
        with self.assertRaises(ValueError):car_codec.checked_preview(meta,{'model.rpk':blob+b'changed','preview.glb':preview})


class PhysicsManifestTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.identifier=str(uuid.uuid4())
        self.folder=self.root/'mods/custom-vehicles'/self.identifier
        self.folder.mkdir(parents=True)
        (self.folder/'installed.json').write_text(json.dumps({'type':'installed-custom-vehicle','id':self.identifier}))
        self.spec={'vehicleId':'rallycar98','class':'rallycar'}
        self.stats={'schema':1,'values':{key:(low+high)/2 for key,(low,high,_) in car_codec.FIELDS.items()}}
        self.stats['values'].update(massKg=720,engineTorque=175,finalDrive=3.44)
        self.write()

    def write(self):
        (self.folder/'vehicle.json').write_text(json.dumps(self.spec))
        (self.folder/'stats.json').write_text(json.dumps(self.stats))

    def request(self,ids=None):
        return car_codec.run({'command':'physics','root':str(self.root),'ids':ids if ids is not None else [self.identifier],
                              'file':str(self.root/'physics.bin')})

    def test_native_wire_format_and_field_order(self):
        result=self.request();data=(self.root/'physics.bin').read_bytes()
        self.assertEqual(len(data),88)
        self.assertEqual(data[:24],b'MVP1'+struct.pack('>I',1)+b'rallycar98'.ljust(16,b'\0'))
        self.assertEqual(struct.unpack_from('>I',data,24)[0],3)
        for value,key in zip(struct.unpack_from('>12f',data,28),car_codec.FIELDS):
            self.assertAlmostEqual(value,self.stats['values'][key],delta=max(1e-6,abs(value)*1e-7))
        self.assertEqual(data[-12:],b'\0'*12)
        self.assertEqual(result['handling'],'native-template-v1')

    def test_invalid_profiles_cannot_replace_existing_manifest(self):
        self.request();before=(self.root/'physics.bin').read_bytes()
        self.stats['values']['massKg']=-1;self.write()
        with self.assertRaises(ValueError):self.request()
        self.assertEqual((self.root/'physics.bin').read_bytes(),before)
        self.stats['values']['massKg']=720;self.spec['vehicleId']='rallycar02';self.write()
        with self.assertRaises(ValueError):self.request()
        with self.assertRaises(ValueError):self.request([self.identifier,self.identifier])

    def test_disabled_all_cars_produces_empty_manifest(self):
        self.request([])
        self.assertEqual((self.root/'physics.bin').read_bytes(),b'MVP1\0\0\0\0')

    def test_optional_fit_fields_use_versioned_extension(self):
        self.stats['values'].update(frontTrackScale=.82,rearTrackScale=.83,suspensionTravelScale=.75)
        self.write();result=self.request();data=(self.root/'physics.bin').read_bytes()
        self.assertEqual(data[:4],b'MVP2');self.assertEqual(len(data),88)
        self.assertEqual(result['handling'],'native-template-v2')
        for actual,wanted in zip(struct.unpack_from('>3f',data,76),[.82,.83,.75]):self.assertAlmostEqual(actual,wanted)
        before=data
        for key in car_codec.FIT_FIELDS:
            old=self.stats['values'][key];self.stats['values'][key]=0;self.write()
            with self.assertRaises(ValueError):self.request()
            self.assertEqual((self.root/'physics.bin').read_bytes(),before)
            self.stats['values'][key]=old

class HeadlightLaunchTests(unittest.TestCase):
    def test_completed_archive_census_retains_stock_and_safe_custom_lamps(self):
        import make_headlight_pack as headlamps
        from test_headlight_pack import resource_pack,sections
        payloads=[resource_pack(sections(indices=v,name=name)) for v,name in [
            ((10,11,12),'|LIGHT_FL|stock'),((20,21,22),'|LIGHT_FR|custom'),
            ((30,31,32),'|LIGHT_FL|ambiguous'),((30,31,32),'|BODY|not-a-lamp')]]
        class Archive:
            def __init__(self):self.f=io.BytesIO()
            def members(self):return [('/packed_vehicles/car%d.rpk'%i,i) for i in range(len(payloads))]
            def read(self,index):return payloads[index]
        archive=Archive()
        with tempfile.TemporaryDirectory() as folder,patch.object(car_codec,'Psarc',return_value=archive):
            target=Path(folder)/'headlights.tsv'
            result=car_codec.run({'command':'headlights','archive':'fixture','file':str(target)})
            table=target.read_text();self.assertTrue(table.startswith('HEADLIGHTS 1\n'))
            self.assertIn('%d %016x'%headlamps.signature([10,11,12]),table)
            self.assertIn('%d %016x'%headlamps.signature([20,21,22]),table)
            self.assertNotIn('%d %016x'%headlamps.signature([30,31,32]),table)
            self.assertEqual(result['safe_signatures'],2)
            self.assertEqual(result['ambiguous_excluded'],1)
            self.assertFalse(result['gameMeshesExported'])
            self.assertTrue(archive.f.closed)

class CustomCameraTests(unittest.TestCase):
    def test_custom_camera_is_published_without_changing_stock_list(self):
        import selector_ui
        data=b'CAMERA 1 CHASE\nCAMERA 2 FIXED_FORWARD 8 0 1 1 0 0 0\nCAMERA 3 FIXED_FORWARD 8 0 1 .2 0 0 0\n'
        class Archive:
            def __init__(self):self.f=io.BytesIO()
            def members(self):return [('/data/camera_config_files/rallycar98_camz.txt',0),('/data/camera_config_files/rallycar02_camz.txt',1)]
            def read(self,index):return data
        archive=Archive()
        with tempfile.TemporaryDirectory() as folder,patch('psarc.Psarc',return_value=archive):
            stock=Path(folder)/'data/camera_config_files/rallycar02_camz.txt';stock.parent.mkdir(parents=True);stock.write_bytes(b'original')
            self.assertEqual(selector_ui.copy_custom_cameras('fixture',folder),1)
            self.assertEqual((stock.parent/'rallycar98_camz.txt').read_bytes(),data)
            self.assertEqual(stock.read_bytes(),b'original');self.assertTrue(archive.f.closed)

if __name__=='__main__':unittest.main()
