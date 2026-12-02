"""Received skin acceptance and isolation, with synthetic native-shaped assets."""
from pathlib import Path
from io import BytesIO
import hashlib
import json
import struct
import sys
import tempfile
import unittest
import uuid
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'vehicle_skins'))
from PIL import Image
from test_skin_codec import fixture_rpk
import native_livery as native
import lobby_skin_codec as codec

class LobbySkinTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='mspr-lobby-codec-');self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.session=self.root/'mods/multiplayer-sessions'/str(uuid.uuid4())
        self.session.mkdir(parents=True);(self.session/'incoming').mkdir()
        self.source=fixture_rpk('mudplugger99');self.model=self.root/'installed.rpk';self.model.write_bytes(self.source)
        self.members=[];self.room='1234'

    def receive(self,member=2,color=(210,25,10,255),size=(8,4),png=None):
        if png is None:
            stream=BytesIO();Image.new('RGBA',size,color).save(stream,format='PNG');png=stream.getvalue()
        header=bytearray(codec.META);header[:12]=b'mudplugger99';header[32:36]=b'LV01';header[40:44]=b'LV50'
        header[48:80]=hashlib.sha256(self.source).digest();header[80:112]=hashlib.sha256(png).digest()
        struct.pack_into('>4I',header,112,*size,len(png),1)
        file=self.session/'incoming'/f'{member}.skin';file.write_bytes(header+png)
        if member not in self.members:self.members.append(member)
        (self.session/'lobby.json').write_text(json.dumps({'schema':1,'room':self.room,'skins':self.members}))
        return {'root':str(self.root),'session':str(self.session),'room':self.room,'member':member,
            'wireIdentity':hashlib.sha256(header).hexdigest(),
            'revision':hashlib.sha256(png).hexdigest(),'vehicle':{'id':'mudplugger99','source':{'file':str(self.model)}}}

    def test_same_local_paint_number_is_separate_for_each_player(self):
        a=self.receive(2);b=self.receive(3,color=(5,15,230,255))
        first=codec.run(a);second=codec.run(b)
        self.assertEqual(first['senderPaint'],second['senderPaint'])
        self.assertEqual(first['nativeBinding'],'pending')
        self.assertNotEqual(first['identity'],second['identity'])
        self.assertNotEqual(first['roots']['normal'],second['roots']['normal'])
        graphs=[native.parse((Path(r['directory'])/'split.rpk').read_bytes()) for r in (first,second)]
        ids=[{e['id'] for e in p['entries']} for p in graphs]
        self.assertFalse(ids[0]&ids[1]);self.assertFalse(ids[0]&{e['id'] for e in native.parse(self.source)['entries']})
        for report in (first,second):
            for name in ('split.rpk','split_lite.rpk'):
                graph=native.parse((Path(report['directory'])/name).read_bytes())
                self.assertIn(graph['root'],{e['id'] for e in graph['entries']})
        self.assertEqual(self.model.read_bytes(),self.source)

    def test_identical_pixels_still_have_different_player_roots(self):
        a=self.receive(17);b=self.receive(18)
        self.assertNotEqual(codec.run(a)['roots'],codec.run(b)['roots'])

    def test_bad_crc_even_with_matching_wire_hash_is_rejected(self):
        stream=BytesIO();Image.new('RGBA',(8,4),(200,30,10,255)).save(stream,format='PNG')
        png=bytearray(stream.getvalue());png[png.index(b'IDAT')+5]^=1
        request=self.receive(png=bytes(png))
        with self.assertRaises(Exception):codec.run(request)
        self.assertFalse((self.session/'compiled').exists())

    def test_wrong_model_and_uv_dimensions_are_rejected(self):
        request=self.receive(size=(16,8))
        with self.assertRaisesRegex(ValueError,'UV texture dimensions'):codec.run(request)
        request=self.receive();file=self.session/'incoming/2.skin';data=bytearray(file.read_bytes());data[48]^=1;file.write_bytes(data)
        request['wireIdentity']=hashlib.sha256(data[:codec.META]).hexdigest()
        with self.assertRaisesRegex(ValueError,'another vehicle package'):codec.run(request)

    def test_stale_room_or_revision_never_publishes(self):
        request=self.receive();request['revision']='00'*32
        with self.assertRaisesRegex(ValueError,'revision changed'):codec.run(request)
        request=self.receive();request['room']='999'
        with self.assertRaisesRegex(ValueError,'session changed'):codec.run(request)
        self.assertFalse((self.session/'compiled').exists())

    def test_cached_output_is_immutable_and_checked(self):
        request=self.receive();report=codec.run(request)
        self.assertEqual(codec.run(request),report)
        file=Path(report['directory'])/'split.rpk';file.write_bytes(file.read_bytes()+b'changed')
        with self.assertRaisesRegex(ValueError,'was changed'):codec.run(request)

    def test_session_and_member_paths_are_internal(self):
        request=self.receive();request['member']='../../installed'
        with self.assertRaisesRegex(ValueError,'member'):codec.run(request)
        request=self.receive();request['session']=str(self.root)
        with self.assertRaisesRegex(ValueError,'session'):codec.run(request)
        self.assertEqual(self.model.read_bytes(),self.source)

    def test_changed_metadata_with_the_same_pixels_is_stale(self):
        request=self.receive();file=self.session/'incoming/2.skin';data=bytearray(file.read_bytes());data[32:36]=b'LV02';file.write_bytes(data)
        with self.assertRaisesRegex(ValueError,'metadata changed'):codec.run(request)

    def test_disk_quota_failure_does_not_publish(self):
        request=self.receive()
        with patch.object(codec.shutil,'disk_usage',return_value=type('Disk',(),{'free':0})()):
            with self.assertRaisesRegex(ValueError,'free space'):codec.run(request)
        self.assertFalse((self.session/'compiled').exists())

if __name__=='__main__':unittest.main()
