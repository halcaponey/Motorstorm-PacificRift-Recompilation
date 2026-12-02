"""Synthetic resource fixtures only. Never reads or ships game artwork."""
from pathlib import Path
from io import BytesIO
import base64
import hashlib
import json
import struct
import tempfile
import unittest
import zlib
from unittest.mock import patch

import skin_codec as codec
from PIL import Image


def fixture_rpk(model="testcar01"):
    title = b'Synthetic test pack'
    header = b'EVOSBIG ' + struct.pack('>I', len(title)) + title + bytes(8)
    data = bytearray(header)
    entries = []
    names = (model+'_lv01.dds\0'+model+'_lv02.dds\0').encode()
    for serial, (w,h,paint) in enumerate([(8,4,1),(4,2,1),(8,4,2)], 1):
        identifier = struct.pack('>Q', (5 << 48) | serial)
        raw = bytearray(w*h*4)
        common = min(w.bit_length()-1,h.bit_length()-1)
        for y in range(h):
            for x in range(w):
                offset = sum(((x>>b)&1)<<(2*b) | ((y>>b)&1)<<(2*b+1) for b in range(common))
                offset |= ((x>>common) | (y>>common)) << (2*common)
                raw[4*offset:4*offset+4] = bytes((64+x*8,20+x*5,30+y*7,40+paint))
        body = bytearray(27)
        struct.pack_into('>H',body,0,2)
        struct.pack_into('>HHHH',body,12,w,h,1,1)
        body[20:23] = bytes((1,0,1))
        struct.pack_into('>I',body,23,len(raw))
        section=b'EVOSBIG '+identifier+body+raw
        entries.append((identifier,len(section),len(data),0 if paint==1 else len((model+'_lv01.dds\0').encode())))
        data.extend(section)
    import native_livery
    # A small valid native-shaped graph: two paints, normal/lite roots and textures.
    resources=[]
    for identifier,size,offset,name in entries:
        resources.append({'id':identifier,'data':bytes(data[offset:offset+size]),'names':[model+'_lv0'+('1' if name==0 else '2')+'.dds'],'paths':[],'deps':[]})
    roots=[]
    for paint in (1,2):
        textures=[e['id'] for e in resources if e['id'][:2]==b'\x00\x05' and any('lv0'+str(paint) in n for n in e['names'])]
        for lite in ('','_lite'):
            name=model+'_LV0'+str(paint)+lite
            uid=bytes.fromhex('0010')+hashlib.sha256(name.encode()).digest()[:6]
            roots.append(uid)
            resources.append({'id':uid,'data':b'EVOSBIG '+uid+b'SYNTHETIC'+b''.join(textures),'names':[name],'paths':[],'deps':textures})
            uid2=bytes.fromhex('0014')+hashlib.sha256(name.encode()).digest()[:6]
            resources.append({'id':uid2,'data':b'EVOSBIG '+uid2+b'SYNTHETIC'+uid,'names':[name],'paths':[],'deps':[uid]})
    root=bytes.fromhex('0009000000000001')
    resources.insert(0,{'id':root,'data':b'EVOSBIG '+root+b'ROOT','names':[model],'paths':[],'deps':roots})
    directory=b'EVOSBIG '+bytes.fromhex('0001000000000001')+struct.pack('>HHIIIIII',4,0,0x11111111,0,0,0,0,0)+root
    return native_livery.serialize({'prefix':header,'header':directory,'slen':len(title),'root':root},resources)



def fixture_psarc(rpk):
    return fixture_archive({'/packed_vehicles/rallycar25.rpk':rpk,
                            '/data/profile/garage.xml':b'<Chunk name="garage"><Key name="livery.testcar01_LV01.avail" value="1" /></Chunk>'})


def fixture_archive(files):
    manifest=('\n'.join(files)+'\n').encode()
    payloads=[manifest]+list(files.values());chunks=[];lengths=[];indices=[]
    for p in payloads:
        indices.append(len(lengths))
        for at in range(0,len(p),65536):
            raw=p[at:at+65536];c=zlib.compress(raw)
            if len(c)>=65536:c=raw
            chunks.append(c);lengths.append(len(c)%65536)
    offset=32+30*len(payloads)+2*len(lengths);toc=b''
    for i,p in enumerate(payloads):
        key=bytes(16) if i==0 else hashlib.md5(list(files)[i-1].upper().encode()).digest()
        toc+=key+struct.pack('>I',indices[i])+len(p).to_bytes(5,'big')+offset.to_bytes(5,'big')
        offset+=sum(len(c) for c in chunks[indices[i]:indices[i+1] if i+1<len(indices) else len(chunks)])
    return b'PSAR'+struct.pack('>I',0x10004)+b'zlib'+struct.pack('>5I',32+len(toc)+2*len(lengths),30,len(payloads),65536,0)+toc+b''.join(struct.pack('>H',n) for n in lengths)+b''.join(chunks)



class SkinCodecTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.pack=self.root/'installed.rpk'
        self.pack.write_bytes(fixture_rpk())
        self.vehicle={'id':'testcar01','name':'Test car','source':{'file':str(self.pack)}}

    def tearDown(self):
        self.tmp.cleanup()

    def request(self,command,**kw):
        return codec.run({'command':command,'root':str(self.root),**kw})

    def create(self):
        return self.request('create',vehicle=self.vehicle,livery='LV01',name='Rød paint')

    def test_installed_catalog_and_paint_lod_groups(self):
        archive=self.root/'MS2.PSARC';archive.write_bytes(fixture_psarc(self.pack.read_bytes()))
        self.assertEqual(codec.archive_models(archive)[0]['id'],'rallycar25')
        paints=self.request('paints',vehicle=self.vehicle)
        self.assertEqual([(p['id'],p['textures']) for p in paints],[('LV01',2),('LV02',1)])
        self.assertTrue(all(p['readOnly'] and p['canCopy'] and not p['canEdit'] and not p['canDelete'] for p in paints))

    def test_full_resolution_native_paint_discovery_checks_complete_payload(self):
        # A valid BC3 4K paint used to disappear from the vehicle importer:
        # its 16M texels exceeded the unrelated paint editor's 8M limit.
        raw=bytes(4096*4096)
        header=bytearray(27)
        struct.pack_into('>H',header,0,2)
        struct.pack_into('>4H',header,12,4096,4096,1,11)
        header[20:23]=bytes((1,0,1))
        struct.pack_into('>I',header,23,len(raw))
        body=bytes(header)+raw
        with patch.object(codec,'evosbig_sections',return_value=[(5,['custom_lv01.dds'],body)]):
            paints=codec.paint_textures_from_pack(b'fixture')
        self.assertEqual([(t['width'],t['height']) for t in paints['LV01']],[(4096,4096)])
        # Declared dimensions alone must not qualify an incomplete texture.
        truncated=body[:-1]
        with patch.object(codec,'evosbig_sections',return_value=[(5,['custom_lv01.dds'],truncated)]):
            self.assertEqual(codec.paint_textures_from_pack(b'fixture'),{})

    def test_originals_cannot_be_opened_or_modified_as_custom_projects(self):
        p=self.create();folder=codec.workspace(self.root,p['id']);file=folder/'project.json'
        meta=json.loads(file.read_text(encoding='utf8'));meta['type']='original-paint';file.write_text(json.dumps(meta),encoding='utf8')
        before={f.name:f.read_bytes() for f in folder.iterdir() if f.is_file()}
        self.assertEqual(self.request('list'),[])
        for command in ('load','save','import','reset','publish','export_zip'):
            with self.subTest(command=command), self.assertRaisesRegex(ValueError,'read-only'):
                self.request(command,id=p['id'],vehicle=self.vehicle,nativeLivery='LV90')
        self.assertEqual(before,{f.name:f.read_bytes() for f in folder.iterdir() if f.is_file()})
        for original in ('LV01','testcar01_LV01'):
            with self.assertRaises(ValueError):self.request('reset',id=original)

    def test_copy_edit_publish_preserves_source_alpha_and_all_lods(self):
        before=self.pack.read_bytes();p=self.create();root=codec.workspace(self.root,p['id'])
        original=Image.open(root/'original.png').convert('RGBA')
        image=Image.new('RGBA',original.size,(240,20,80,0));stream=BytesIO();image.save(stream,format='PNG')
        url='data:image/png;base64,'+base64.b64encode(stream.getvalue()).decode()
        self.request('save',id=p['id'],image=url)
        draft=Image.open(root/'paint.png').convert('RGBA')
        self.assertEqual(draft.getpixel((2,1))[:3],(240,20,80))
        self.assertEqual(draft.getchannel('A').tobytes(),original.getchannel('A').tobytes())
        compiled=self.request('publish',id=p['id'],vehicle=self.vehicle,nativeLivery='LV90')
        self.assertFalse(compiled['paintSlotOverride'])
        self.assertEqual(compiled['nativeId'],'testcar01_LV90')
        import native_livery
        original_pack=native_livery.parse(before)
        published=native_livery.parse((Path(compiled['directory'])/'packed.rpk').read_bytes())
        for source,copy in zip(original_pack['entries'],published['entries']):
            self.assertEqual(source['data'],copy['data'])
            self.assertEqual(source['names'],copy['names'])
        new=codec.paint_textures({'file':str(Path(compiled['directory'])/'packed.rpk')})
        self.assertEqual(set(new),{'LV01','LV02','LV90'})
        self.assertEqual(len(new['LV90']),2)
        for t in new['LV90']:
            self.assertEqual(codec.decode_texture(t).getpixel((0,0))[:3],(240,20,80))
        self.assertEqual(self.pack.read_bytes(),before)
        self.request('reset',id=p['id'])
        self.assertEqual((root/'paint.png').read_bytes(),(root/'original.png').read_bytes())

    def test_uncompressed_atlas_without_numpy(self):
        tex=codec.paint_textures(self.vehicle['source'])['LV01'][0]
        expected=codec.decode_texture(tex)
        with patch.object(codec,'level0_dds',return_value=None):
            actual=codec.decode_texture(tex)
        self.assertEqual(actual.tobytes(),expected.tobytes())
        self.assertEqual(actual.getpixel((3,2)),(35,44,41,88))

    def test_invalid_image_dimensions_and_path_ids(self):
        p=self.create();stream=BytesIO();Image.new('RGBA',(3,3)).save(stream,format='PNG')
        with self.assertRaises(ValueError):
            self.request('save',id=p['id'],image='data:image/png;base64,'+base64.b64encode(stream.getvalue()).decode())
        for bad in ['../escape','C:/elsewhere','not-an-id']:
            with self.assertRaises(ValueError):self.request('load',id=bad)
        with self.assertRaises(ValueError):self.request('create',vehicle=self.vehicle,livery='LV99',name='x')

    def test_tampered_publish_target_is_rejected(self):
        p=self.create();root=codec.workspace(self.root,p['id']);file=root/'project.json'
        meta=json.loads(file.read_text());meta['textures'][0]['key']='../../outside';file.write_text(json.dumps(meta))
        with self.assertRaises(ValueError):self.request('publish',id=p['id'],vehicle=self.vehicle,nativeLivery='LV90')

    def test_zip_roundtrip_target_matching_and_no_original_assets(self):
        import zipfile
        p=self.create();file=self.root/'paint.zip'
        self.request('export_zip',id=p['id'],file=str(file))
        self.assertEqual(self.request('inspect_zip',file=str(file))['vehicleId'],'testcar01')
        with zipfile.ZipFile(file) as z:self.assertEqual(sorted(z.namelist()),['paint.png','skin.json'])
        imported=self.request('import_zip',file=str(file),vehicle=self.vehicle)
        self.assertNotEqual(imported['id'],p['id'])
        self.assertEqual(imported['name'],p['name'])
        wrong={**self.vehicle,'id':'testcar02'}
        with self.assertRaisesRegex(ValueError,'different vehicle'):self.request('import_zip',file=str(file),vehicle=wrong)

    def test_zip_traversal_tampering_and_bombs_are_rejected(self):
        import zipfile
        p=self.create();file=self.root/'paint.zip';self.request('export_zip',id=p['id'],file=str(file))
        with zipfile.ZipFile(file) as z:meta=z.read('skin.json');png=z.read('paint.png')
        for entries in ({'../paint.png':png,'skin.json':meta},{'paint.png':png+b'x','skin.json':meta}):
            with zipfile.ZipFile(file,'w') as z:
                for name,data in entries.items():z.writestr(name,data)
            with self.assertRaises(ValueError):self.request('inspect_zip',file=str(file))

    def test_publishing_requires_separate_slot(self):
        p=self.create()
        for slot in ('LV01','LV02','../../paint','LV100'):
            with self.assertRaises(ValueError):self.request('publish',id=p['id'],vehicle=self.vehicle,nativeLivery=slot)


if __name__=='__main__':
    unittest.main()
