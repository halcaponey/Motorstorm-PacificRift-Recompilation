"""Per-axle packaging contract and backward-compatible manifest emission."""
import copy,json,struct,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import car_codec

class AxleFitTests(unittest.TestCase):
    def profile(self):
        return {'schema':1,'values':{key:(lo+hi)/2 for key,(lo,hi,_) in car_codec.FIELDS.items()}}

    def test_paired_finite_axles(self):
        profile=self.profile();profile['values'].update(frontWheelRadiusMetres=.69,rearWheelRadiusMetres=.92,frontWheelMountYOffset=0,rearWheelMountYOffset=.23)
        car_codec.checked_stats(profile)
        self.assertEqual(car_codec.handling(profile),'native-template-v4-axles')
        for key,value in [('frontWheelRadiusMetres',None),('rearWheelRadiusMetres',float('nan')),('rearWheelMountYOffset',3)]:
            bad=copy.deepcopy(profile)
            if value is None:del bad['values'][key]
            else:bad['values'][key]=value
            with self.assertRaises(ValueError):car_codec.checked_stats(bad)

    def test_mixed_manifest_keeps_legacy_rows_zero_extended(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);folders={}
            for name in ['mudplugger88','rallycar84']:
                folder=root/name;folder.mkdir();folders[name]=folder
                (folder/'vehicle.json').write_text(json.dumps({'vehicleId':name,'class':'mudplugger' if name.startswith('mud') else 'rallycar'}))
                stats=self.profile()
                if name.startswith('mud'):stats['values'].update(frontWheelRadiusMetres=.69,rearWheelRadiusMetres=.92,rearWheelMountYOffset=.23)
                (folder/'stats.json').write_text(json.dumps(stats))
            with patch.object(car_codec,'load',side_effect=lambda r,i:(folders[i],{})):
                path=root/'physics.bin';report=car_codec.run({'command':'physics','root':str(root),'ids':list(folders),'file':str(path)})
                data=path.read_bytes();self.assertEqual(report['schema'],4);self.assertEqual(data[:4],b'MVP4');self.assertEqual(len(data),8+2*96)
                self.assertEqual(data[8+96+80:8+192],b'\0'*16)
                self.assertAlmostEqual(struct.unpack_from('>f',data,8+84)[0],.92,places=5)
                car_codec.run({'command':'physics','root':str(root),'ids':['rallycar84'],'file':str(path)})
                self.assertEqual(path.read_bytes()[:4],b'MVP1');self.assertEqual(path.stat().st_size,88)

if __name__=='__main__':unittest.main()
