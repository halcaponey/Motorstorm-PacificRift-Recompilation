'use strict';
// Actual isolated Python compiler, with native-shaped synthetic model inputs.
const assert=require('assert/strict'),fs=require('fs'),path=require('path'),os=require('os'),crypto=require('crypto');
const {execFileSync}=require('child_process');
const {VehicleMultiplayer,skinPayload}=require('./service/vehicle_multiplayer');
const repo=path.resolve(__dirname,'../..');
const launcher=process.platform==='win32'?'py':'python3';
const prefix=process.platform==='win32'?['-3']:[];
const python=execFileSync(launcher,[...prefix,'-c','import sys;print(sys.executable)'],{encoding:'utf8'}).trim();
const dependencies=execFileSync(python,['-c','import site;print(site.getusersitepackages())'],{encoding:'utf8'}).trim();
const root=fs.mkdtempSync(path.join(os.tmpdir(),'mspr-received-paints-'));
async function main(){
 const fixture=execFileSync(python,['-I','-X','utf8','-c',
  'import sys;sys.path.insert(0,sys.argv[2]);sys.path.insert(0,sys.argv[1]);from test_skin_codec import fixture_rpk;sys.stdout.buffer.write(fixture_rpk("mudplugger99"))',
  path.join(repo,'tools/vehicle_skins'),dependencies]);
 const png=color=>execFileSync(python,['-I','-c','import sys;sys.path.insert(0,sys.argv[1]);from PIL import Image;Image.new("RGBA",(8,4),sys.argv[2]).save(sys.stdout.buffer,format="PNG")',dependencies,color]);
 const model=path.join(root,'installed.rpk');fs.writeFileSync(model,fixture);
 const session=path.join(root,'mods/multiplayer-sessions',crypto.randomUUID());fs.mkdirSync(path.join(session,'incoming'),{recursive:true});
 let calls=0;
 const cars={owned:p=>p,tool:async request=>{
  calls++;const result=JSON.parse(execFileSync(python,['-I','-X','utf8',path.join(repo,'tools/vehicle_mods/car_codec.py'),'--dependencies',dependencies],{
   input:JSON.stringify({...request,root}),encoding:'utf8',timeout:30000,windowsHide:true}));
  if(!result.ok)throw Error(result.message);return result.result;
 }};
 const service=new VehicleMultiplayer({root,cars,skins:{}});
 service.ready={directory:session,warnings:[],sources:new Map([['mudplugger99',{id:'mudplugger99',source:{file:model}}]]),compiled:new Map()};
 const received=(member,color)=>{const image=png(color),revision=crypto.createHash('sha256').update(image).digest('hex');const payload=skinPayload({vehicleId:'mudplugger99',basePaint:'LV01',nativeLivery:'LV50',sourcePackageSha256:crypto.createHash('sha256').update(fixture).digest('hex'),revision},image);fs.writeFileSync(path.join(session,'incoming',member+'.skin'),payload);return payload};
 received(2,'red');received(3,'blue');fs.writeFileSync(path.join(session,'lobby.json'),JSON.stringify({schema:1,room:'1234',member:1,skins:[2,3]}));
 assert.equal(service.lobby().skins[0].image,null);
 await Promise.all([service.poll(),service.poll()]);assert.equal(calls,2,'Concurrent polls must share one job');
 let lobby=service.lobby();assert(lobby.skins.every(s=>s.native.status==='compiled'&&s.native.nativeBinding==='pending'&&s.image));
 assert.notEqual(lobby.skins[0].native.roots.normal,lobby.skins[1].native.roots.normal);
 await service.poll();assert.equal(calls,2,'An unchanged paint must use the immutable result');
 const bad=received(2,'green');bad[48]^=1;fs.writeFileSync(path.join(session,'incoming','2.skin'),bad);
 await service.poll();assert.equal(service.lobby().skins[0].native.status,'rejected');assert.equal(service.lobby().skins[0].image,null);
 const afterBad=calls;await service.poll();assert.equal(calls,afterBad,'Rejected pixels are not recompiled each second');
 // Same pixels but corrected source metadata must retry, rather than caching rejection by PNG hash alone.
 bad[48]^=1;fs.writeFileSync(path.join(session,'incoming','2.skin'),bad);await service.poll();assert.equal(service.lobby().skins[0].native.status,'compiled');
 received(2,'purple');let finish;cars.tool=()=>new Promise(resolve=>{finish=resolve});const pending=service.poll();assert.equal(typeof finish,'function');
 service.stop();finish({identity:'late',roots:{normal:'late'},nativeBinding:'pending'});await pending;
 assert.equal(service.lobby().skins[0].native.status,'pending','Stopping the worker must discard late jobs');
 fs.writeFileSync(path.join(session,'lobby.json'),JSON.stringify({schema:1,room:'0',member:0,skins:[]}));await service.poll();assert.equal(service.lobby().skins.length,0);
 service.stop();assert.equal(service.worker,null);assert(fs.readFileSync(model).equals(fixture));
 console.log('received paint worker: real Python compile, per-player resources, full PNG/UV checks, stale/rejected/cache handling passed');
}
main().catch(e=>{console.error(e);process.exitCode=1}).finally(()=>fs.rmSync(root,{recursive:true,force:true}));
