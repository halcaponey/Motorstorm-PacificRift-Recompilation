import unittest
from unittest.mock import patch
import make_tire_flex_pack as tire
class Archive:
    def __init__(self,names):self.names=names
    def members(self):return [(name,i) for i,name in enumerate(self.names)]
    def read(self,index):return index
class CatalogTests(unittest.TestCase):
    def test_all_native_and_added_classes(self):
        names=['/packed_vehicles/'+c+'99.rpk' for c in tire.CLASSES]
        def groups(index):return [(True,'WHEEL_FL',(12,100+index),[(-.5,-1,0),(.5,1,0),(0,0,1)],'rubber')]
        with patch.object(tire,'package_draws',groups):
            rows,details=tire.collect(Archive(names))
        self.assertEqual(len(rows),8);self.assertEqual(set(details['classes']),set(tire.CLASSES))
        self.assertEqual(tire.table(rows).splitlines()[0],b'TIRES 2')
    def test_nonwheel_collision_excluded(self):
        def groups(index):
            return [(True,'WHEEL_F',(12,100),[(-.5,-1,0),(.5,1,0)],'rubber'),(False,None,(12,100),[],'unknown'),
                    (True,'WHEEL_B',(13,101),[(-.5,-1,0),(.5,1,0)],'rubber')]
        with patch.object(tire,'package_draws',groups):
            rows,details=tire.collect(Archive(['/packed_vehicles/bike99.rpk']))
        self.assertNotIn((12,100),rows);self.assertEqual(details['ambiguous_excluded'],1)
    def test_rim_group_excluded(self):
        def groups(index):return [(True,'WHEEL_FL',(12,100),[(-.5,-1,0),(.5,1,0)],'rubber'),
                                  (True,'WHEEL_FL',(6,101),[(-.5,-.4,0),(.5,.4,0)],'rigid')]
        with patch.object(tire,'package_draws',groups):
            rows,details=tire.collect(Archive(['/packed_vehicles/monster99.rpk']))
        self.assertEqual(set(rows),{(12,100)})
    def test_no_steering_wheel(self):
        self.assertIsNone(tire.WHEEL.search('|BODY|STEERING_WHEEL|shape'))
        self.assertIsNotNone(tire.WHEEL.search('|BODY|WHEEL_F|shape'))
    def test_invalid_shape(self):
        for points in [[],[(0,0,0)],[(0,float('nan'),1)]]:
            with self.assertRaises(ValueError):tire.wheel_shape(points)
if __name__=='__main__':unittest.main()
