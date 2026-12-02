"""Additive local livery resources. Originals are read-only inputs.

No game resources are distributed by this module. All output is built locally
from an installed vehicle and the user's edited paint.
"""
from pathlib import Path
from io import BytesIO
import hashlib
import json
import re
import shutil
import struct
import zlib


def parse(data):
    if data[:8] != b'EVOSBIG ':
        raise ValueError('Invalid vehicle resource package')
    slen = struct.unpack_from('>I', data, 8)[0]
    dsize, offset = struct.unpack_from('>II', data, 12+slen)
    if data[offset:offset+8] != b'EVOSBIG ' or offset+dsize > len(data):
        raise ValueError('Invalid resource directory')
    head = data[offset:offset+52]
    ver, zero, sentinel, count, nn, nd, nl, pl = struct.unpack_from('>HHIIIIII',head,16)
    if count > 100000 or sentinel != 0x11111111:
        raise ValueError('Invalid resource count')
    names = data[offset+52:offset+52+nl]
    paths = data[offset+52+nl:offset+52+nl+pl]
    cursor = offset+52+nl+pl
    entries=[]
    def strings(blob, offsets):
        return [blob[k:blob.index(b'\0',k)].decode('latin1') for k in offsets]
    for _ in range(count):
        uid=data[cursor:cursor+8]; size,at=struct.unpack_from('>II',data,cursor+8);cursor+=16
        lists=[]
        for width in (8,4,4):
            n=struct.unpack_from('>H',data,cursor)[0];cursor+=2
            if cursor+n*width>offset+dsize:raise ValueError('Invalid resource links')
            lists.append([data[cursor+i*8:cursor+(i+1)*8] for i in range(n)] if width==8 else list(struct.unpack_from('>'+str(n)+'I',data,cursor)))
            cursor+=n*width
        if at<offset+dsize or at+size>len(data) or data[at:at+16]!=b'EVOSBIG '+uid:
            raise ValueError('Invalid resource section')
        entries.append({'id':uid,'deps':lists[0],'names':strings(names,lists[1]),'paths':strings(paths,lists[2]),'data':data[at:at+size]})
    if cursor+4!=offset+dsize or struct.unpack_from('>I',data,cursor)[0]!=0x99999999:
        raise ValueError('Invalid resource directory end')
    if len({e['id'] for e in entries})!=len(entries):raise ValueError('Duplicate resource IDs')
    return {'prefix':data[:offset], 'header':head, 'slen':slen, 'root':head[44:52], 'entries':entries}


def serialize(pack, entries, root=None):
    names=bytearray();paths=bytearray();records=[];payload=bytearray()
    for e in entries:
        ns=[];ps=[]
        for name in e['names']:ns.append(len(names));names.extend(name.encode('latin1')+b'\0')
        for name in e['paths']:ps.append(len(paths));paths.extend(name.encode('latin1')+b'\0')
        records.append((e,ns,ps))
    dsize=52+len(names)+len(paths)+sum(22+8*len(e['deps'])+4*(len(ns)+len(ps)) for e,ns,ps in records)+4
    data_start=len(pack['prefix'])+dsize
    directory=bytearray(pack['header'])
    struct.pack_into('>IIIII',directory,24,len(entries),sum(len(ns) for e,ns,ps in records),sum(len(e['deps']) for e,ns,ps in records),len(names),len(paths))
    if root is not None:directory[44:52]=root
    directory.extend(names);directory.extend(paths)
    for e,ns,ps in records:
        payload.extend(b'\0'*((-(data_start+len(payload)))%16))
        directory.extend(e['id']+struct.pack('>IIH',len(e['data']),data_start+len(payload),len(e['deps'])))
        directory.extend(b''.join(e['deps']))
        for values in (ns,ps):directory.extend(struct.pack('>H',len(values))+b''.join(struct.pack('>I',v) for v in values))
        payload.extend(e['data'])
    directory.extend(struct.pack('>I',0x99999999))
    if len(directory)!=dsize:raise ValueError('Resource directory size mismatch')
    prefix=bytearray(pack['prefix']);struct.pack_into('>II',prefix,12+pack['slen'],dsize,len(prefix))
    result=bytes(prefix+directory+payload);parse(result)
    return result


def paint_section(section, image, codec):
    from PIL import Image
    w,h,depth,fmt,mips,cube,raw=codec.parse_texture(section[16:])
    source=codec.resize_paint(image,(w,h));chunks=[]
    for level in range(max(1,mips)):
        if fmt==1:
            rgba=source.tobytes();argb=bytearray(len(rgba));argb[0::4]=rgba[3::4];argb[1::4]=rgba[0::4];argb[2::4]=rgba[1::4];argb[3::4]=rgba[2::4]
            if codec.pow2(source.width) and codec.pow2(source.height):
                # Vectorized when the launcher's pinned numpy is installed.
                import numpy as np
                from texcollect import morton_index
                linear=np.frombuffer(argb,dtype=np.uint32);swizzled=np.empty_like(linear)
                swizzled[morton_index(source.width,source.height).ravel()]=linear
                chunks.append(swizzled.tobytes())
            else:chunks.append(bytes(argb))
        else:
            stream=BytesIO();source.save(stream,format='DDS',pixel_format={9:'DXT1',10:'DXT3',11:'DXT5'}[fmt]);chunks.append(stream.getvalue()[128:])
        if source.size==(1,1):break
        source=codec.resize_paint(source,(max(1,source.width//2),max(1,source.height//2)))
    payload=b''.join(chunks);header=bytearray(section[:43]);struct.pack_into('>I',header,39,len(payload))
    return bytes(header)+payload


def clone_livery(data, model, base, new, identity, image, codec):
    if not re.fullmatch(r'LV[0-9]{2}',new) or base==new:
        raise ValueError('Expected a new, separate livery ID')
    pack=parse(data);entries=pack['entries'];by={e['id']:e for e in entries}
    full=model+'_'+base;target=model+'_'+new
    if any(target.lower()==n.lower() for e in entries for n in e['names']):raise ValueError('Livery ID already exists')
    roots=[e for e in entries if e['id'][:2] in (b'\x00\x0b',b'\x00\x0c',b'\x00\x10',b'\x00\x14') and any(n.lower() in (full.lower(),full.lower()+'_lite') for n in e['names'])]
    if not roots or not any(e['id'][:2]==b'\x00\x10' for e in roots):raise ValueError('Vehicle package has no complete native livery graph')
    todo=[e['id'] for e in roots];seen=set()
    while todo:
        uid=todo.pop()
        if uid not in by or uid in seen:continue
        seen.add(uid);todo.extend(by[uid]['deps'])
    mapping={uid:uid[:2]+hashlib.sha256((identity+':').encode()+uid).digest()[:6] for uid in seen}
    if len(set(mapping.values()))!=len(mapping) or set(mapping.values())&set(by):raise ValueError('Livery resource ID collision')
    pattern=re.compile(b'|'.join(re.escape(uid) for uid in sorted(mapping)))
    renamed=re.compile(re.escape(base),re.I)
    clones=[]
    for e in entries:
        if e['id'] not in seen:continue
        section=e['data']
        if e['id'][:2]==b'\x00\x05' and any(re.search(r'_lv'+base[2:]+r'(?:_(?:base|diffuse|albedo))?\.dds$',n,re.I) for n in e['names']):
            section=paint_section(section,image,codec)
        section=pattern.sub(lambda m:mapping[m[0]],section)
        # Native vehicle-name fields are equal-width strings for LV50..LV99.
        section=section.replace(full.encode(),target.encode()).replace(full.lower().encode(),target.lower().encode())
        names=[renamed.sub(new,n) if renamed.search(n) else 'skin_'+identity[:8]+'_'+n for n in e['names']]
        clones.append({'id':mapping[e['id']],'deps':[mapping.get(d,d) for d in e['deps']], 'names':names,'paths':e['paths'],'data':section})
    original_root=by[pack['root']]
    if original_root['id'][:2]!=b'\x00\x09':raise ValueError('Expected a packed vehicle root')
    root={**original_root,'deps':original_root['deps']+[mapping[e['id']] for e in roots if e['id'][:2]==b'\x00\x10']}
    result=serialize(pack,[root if e['id']==root['id'] else e for e in entries]+clones)
    checked=parse(result)
    for before,after in zip(entries,checked['entries']):
        if before['data']!=after['data'] or before['names']!=after['names'] or before['paths']!=after['paths']:
            raise ValueError('An original livery resource changed')
    return result,{'nativeId':target,'addedResources':len(clones),'originalResourcesPreserved':len(entries)}


def merge_liveries(published):
    base=None;original=None;extra=[];roots=[];known=set()
    for file, count in published:
        pack=parse(Path(file).read_bytes());entries=pack['entries']
        if not isinstance(count,int) or not 0<count<len(entries):raise ValueError('Invalid custom resource boundary')
        source=entries[:count]
        if base is None:
            base=pack;original=source;known={e['id'] for e in source}
        elif len(source)!=len(original) or any(a['id']!=b['id'] or a['data']!=b['data'] for a,b in zip(original,source)):
            raise ValueError('Skins target different versions of the same vehicle')
        for e in entries[count:]:
            if e['id'] in known:raise ValueError('Duplicate custom livery resource')
            extra.append(e);known.add(e['id'])
        root=next(e for e in source if e['id']==pack['root'])
        roots.extend(d for d in root['deps'] if d not in {e['id'] for e in source})
    root=next(e for e in original if e['id']==base['root'])
    # Preserve all original root dependencies, and append each distinct new root.
    original_ids={e['id'] for e in original}
    root={**root,'deps':list(dict.fromkeys([d for d in root['deps'] if d in original_ids]+roots))}
    return serialize(base,[root if e['id']==root['id'] else e for e in original]+extra)


def append_image_alias(data, model, base, new, identity):
    pack=parse(data);entries=pack['entries'];out=list(entries)
    for e in entries:
        aliases=[]
        for name in e['names']:
            if re.fullmatch(re.escape(model+'_'+base)+r'(?:_thumb)?\.dds',name,re.I):
                aliases.append(re.sub(re.escape(base),new,name,flags=re.I))
        if not aliases:continue
        uid=e['id'][:2]+hashlib.sha256((identity+':image:').encode()+e['id']).digest()[:6]
        if any(x['id']==uid for x in out):raise ValueError('Custom preview ID collision')
        section=bytearray(e['data']);section[8:16]=uid
        out.append({**e,'id':uid,'names':aliases,'data':bytes(section)})
    return serialize(pack,out) if len(out)>len(entries) else data


def add_garage_keys(data, rows):
    import xml.etree.ElementTree as ET
    def keys(blob):
        return {(c.attrib['name'],e.attrib['name']):e.attrib['value'] for c in ET.fromstring(b'<ROOT>'+blob+b'</ROOT>') for e in c if e.tag=='Key'}
    original=keys(data);text=data.decode('utf-8')
    match=re.search(r'<Chunk\s+name\s*=\s*"garage"\s*>',text)
    if not match:raise ValueError('Vehicle catalogue has no garage chunk')
    end=text.index('</Chunk>',match.end());add=[]
    for row in rows:
        name='livery.'+row['nativeId']+'.avail'
        if ('garage',name) in original:raise ValueError('Custom livery would replace an installed paint')
        add.append('  <Key name="'+name+'" value="1" />\n')
    result=(text[:end]+''.join(add)+text[end:]).encode('utf-8');checked=keys(result)
    if any(checked.get(k)!=v for k,v in original.items()) or len(checked)!=len(original)+len(rows):
        raise ValueError('Original vehicle catalogue changed')
    return result


def build_archive(source, destination, overrides):
    from psarc import Psarc
    source=Path(source).resolve();destination=Path(destination).resolve()
    if source==destination:raise ValueError('Original archive is read-only')
    a=Psarc(str(source));spool=destination.with_suffix('.spool');temp=destination.with_suffix('.tmp')
    try:
        a.f.seek(0);header=a.f.read(32);old_size=struct.unpack_from('>I',header,12)[0]
        names=[n for n in a.names if n];existing={n.upper() for n in names}
        for name in sorted(overrides):
            if name.upper() not in existing:names.append(name);existing.add(name.upper())
        manifest=('\n'.join(names)+'\n').encode('latin1')
        records=[bytearray(a.toc[i*30:(i+1)*30]) for i in range(a.count)]
        lengths=[];changes={};expected={};destination.parent.mkdir(parents=True,exist_ok=True)
        with spool.open('wb') as extra:
            for name,data in [(None,manifest)]+sorted(overrides.items()):
                key=b'\0'*16 if name is None else hashlib.md5(name.upper().encode('latin1')).digest()
                index=0 if name is None else a.by_hash.get(key)
                if index is None:index=len(records);records.append(bytearray(30))
                changes[index]=(key,len(a.blocks)//2+len(lengths),len(data),extra.tell())
                expected[index]=hashlib.sha256(data).digest()
                for at in range(0,len(data),a.block):
                    raw=data[at:at+a.block];chunk=zlib.compress(raw,6)
                    if len(chunk)>=a.block:chunk=raw
                    lengths.append(len(chunk) if len(chunk)!=a.block else 0);extra.write(chunk)
        blocks=a.blocks+b''.join(struct.pack('>H',n) for n in lengths)
        tocsize=32+len(records)*30+len(blocks);old_payload=source.stat().st_size-old_size
        for i,e in enumerate(records):
            if i in changes:
                key,block,length,offset=changes[i];e[:16]=key;e[16:20]=block.to_bytes(4,'big');e[20:25]=length.to_bytes(5,'big');offset+=tocsize+old_payload
            else:offset=int.from_bytes(e[25:30],'big')+tocsize-old_size
            e[25:30]=offset.to_bytes(5,'big')
        header=bytearray(header);struct.pack_into('>I',header,12,tocsize);struct.pack_into('>I',header,20,len(records))
        with temp.open('wb') as output:
            output.write(header);output.write(b''.join(records));output.write(blocks)
            a.f.seek(old_size);shutil.copyfileobj(a.f,output,8*1024*1024)
            with spool.open('rb') as extra:shutil.copyfileobj(extra,output,8*1024*1024)
        check=Psarc(str(temp))
        try:
            for i,digest in expected.items():
                if hashlib.sha256(check.read(i)).digest()!=digest:raise ValueError('Custom archive entry readback failed')
        finally:check.f.close()
        temp.replace(destination)
        return {'originalPayloadBytesPreserved':old_payload,'addedOrExtendedFiles':len(overrides),'bytes':destination.stat().st_size}
    finally:
        a.f.close()
        for file in (spool,temp):
            if file.exists():file.unlink()
