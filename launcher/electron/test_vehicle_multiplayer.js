'use strict';
const assert=require('assert/strict'),crypto=require('crypto'),fs=require('fs'),os=require('os'),path=require('path');
const {manifest,canonical,skinPayload,VehicleMultiplayer}=require('./service/vehicle_multiplayer');
const row={id:'mudplugger99',name:'Volvere',version:'0.1.0',class:'mudplugger',donor:'mudplugger22',modelSha256:'ab'.repeat(32),stats:{schema:1,values:{massKg:2300,engineTorque:460}}};
const base=manifest([row]);assert.equal(base.length,245);assert.equal(base.toString('ascii',0,4),'CMV1');
assert(base.equals(manifest([{...row,slot:3,skins:['red'],stats:{schema:1,description:'another label',values:{engineTorque:460.0,massKg:2300.0}}}])));
for(const change of [{version:'0.2.0'},{modelSha256:'cd'.repeat(32)},{donor:'mudplugger23'},{stats:{values:{massKg:2301,engineTorque:460}}}])assert(!base.equals(manifest([{...row,...change}])));
assert.throws(()=>manifest([row,row]),/duplicate/);assert.throws(()=>manifest([{...row,id:'mudplugger22'}]),/Invalid/);assert.throws(()=>manifest([{...row,version:'a'.repeat(32)}]),/identity/);
const many=Array.from({length:32},(_,i)=>({...row,id:'mudplugger'+(50+i)}));assert.equal(manifest(many).length,7685);assert.throws(()=>manifest([...many,{...row,id:'mudplugger82'}]),/32/);
assert.deepEqual(canonical({z:-0,b:2,a:1}),{a:1,b:2,z:0});assert.throws(()=>canonical({x:Infinity}));
const png=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIHWP4z8DwHwAFgAI/ScLttAAAAABJRU5ErkJggg==','base64');
const revision=crypto.createHash('sha256').update(png).digest('hex');const skin={vehicleId:'mudplugger22',basePaint:'LV01',nativeLivery:'LV50',sourcePackageSha256:'ab'.repeat(32),revision};
const bytes=skinPayload(skin,png);assert.equal(bytes.length,140+png.length);assert.equal(bytes.readUInt32BE(112),1);assert.equal(bytes.readUInt32BE(120),png.length);
assert.throws(()=>skinPayload({...skin,revision:'cd'.repeat(32)},png),/identity/);assert.throws(()=>skinPayload({...skin,vehicleId:'../bad'},png));assert.throws(()=>skinPayload(skin,Buffer.alloc(100)));
(async()=>{
 const root=fs.mkdtempSync(path.join(os.tmpdir(),'mspr-mod-network-'));
 try{
  const cars={owned:p=>p,slots:()=>[],tool:async()=>[]};const skins={active:()=>[]};const service=new VehicleMultiplayer({root,cars,skins});
  assert.deepEqual(service.applyEnv({}),{});await service.prepareLaunch();let env=service.applyEnv({});assert.equal(fs.readFileSync(env.MSPR_MOD_MANIFEST).toString('hex'),'434d563100');
  const dir=env.MSPR_MOD_NETWORK_ROOT;fs.mkdirSync(path.join(dir,'incoming'));fs.writeFileSync(path.join(dir,'incoming','17.skin'),bytes);fs.writeFileSync(path.join(dir,'lobby.json'),JSON.stringify({schema:1,room:'40',member:1,skins:[17]}));
  let lobby=service.lobby();assert.equal(lobby.skins.length,1);assert.equal(lobby.skins[0].member,17);assert.equal(lobby.skins[0].revision,revision);
  const bad=Buffer.from(bytes);bad[bad.length-1]^=1;fs.writeFileSync(path.join(dir,'incoming','17.skin'),bad);assert.equal(service.lobby().skins.length,0);
  fs.writeFileSync(path.join(dir,'lobby.json'),JSON.stringify({schema:1,room:'0',skins:[]}));assert.equal(service.lobby().skins.length,0);
  console.log('vehicle multiplayer: manifest, gameplay/cosmetic separation, PNG integrity and session tests passed');
 }finally{fs.rmSync(root,{recursive:true,force:true});}
})().catch(e=>{console.error(e);process.exitCode=1});
