'use strict';
// Local preparation only. Gameplay identity excludes slot order and standalone skins.
const fs=require('fs'),path=require('path'),crypto=require('crypto');
const sha=data=>crypto.createHash('sha256').update(data).digest();
const META=140,MAX_PNG=8*1024*1024;
const paintKey=(room,skin)=>[room,skin.member,skin.wireIdentity].join(':');
function canonical(value){
 if(typeof value==='number'){if(!Number.isFinite(value))throw Error('Invalid handling value.');return Object.is(value,-0)?0:value}
 if(Array.isArray(value))return value.map(canonical);
 if(value&&typeof value==='object')return Object.fromEntries(Object.keys(value).sort().map(k=>[k,canonical(value[k])]));
 return value;
}
function text(buffer,offset,size,value){
 if(typeof value!=='string'||!value||/[\x00-\x1f\x7f]/.test(value)||Buffer.byteLength(value,'utf8')>=size)throw Error('Invalid vehicle multiplayer identity.');
 buffer.write(value,offset,size,'utf8');
}
function manifest(records){
 if(!Array.isArray(records)||records.length>32)throw Error('Multiplayer supports 32 active custom vehicles.');
 const rows=[...records].sort((a,b)=>a.id<b.id?-1:a.id>b.id?1:0),b=Buffer.alloc(5+rows.length*240);b.write('CMV1');b[4]=rows.length;
 rows.forEach((row,i)=>{
  if(!/^(bike|atv|buggy|rallycar|racetruck|mudplugger|bigrig|monster)[5-9][0-9]$/.test(row.id)||(i&&rows[i-1].id===row.id))throw Error('Invalid or duplicate custom vehicle ID.');
  const at=5+i*240;text(b,at,32,row.id);text(b,at+32,32,row.version);text(b,at+64,80,row.name);
  if(!/^[0-9a-f]{64}$/.test(row.modelSha256))throw Error('Invalid vehicle checksum.');
  Buffer.from(row.modelSha256,'hex').copy(b,at+144);
  sha(JSON.stringify(canonical(row.stats.wheelLayout?{values:row.stats.values,wheelLayout:row.stats.wheelLayout,wheelbaseScale:row.stats.wheelbaseScale??1,wheelHeightOffsets:row.stats.wheelHeightOffsets??[0,0,0]}:row.stats.values))).copy(b,at+176);
  sha(JSON.stringify(canonical({class:row.class,donor:row.donor,handling:row.handling||'profile-only',schema:1}))).copy(b,at+208);
 });return b;
}
function pngInfo(png){
 if(!Buffer.isBuffer(png)||png.length<45||png.length>MAX_PNG||png.subarray(0,8).toString('hex')!=='89504e470d0a1a0a'||png.readUInt32BE(8)!==13||png.toString('ascii',12,16)!=='IHDR')throw Error('Invalid lobby paint PNG.');
 const width=png.readUInt32BE(16),height=png.readUInt32BE(20);
 if(!width||!height||width>4096||height>4096||width*height>8388608)throw Error('Lobby paint is too large.');
 return {width,height};
}
function skinPayload({vehicleId,basePaint,nativeLivery,sourcePackageSha256,revision},png){
 const {width,height}=pngInfo(png),digest=sha(png);
 if(!/^[a-z][a-z0-9_-]{1,30}$/.test(vehicleId)||!/^LV\d{2}$/.test(basePaint)||!/^LV[5-9]\d$/.test(nativeLivery)||!/^[0-9a-f]{64}$/.test(sourcePackageSha256)||digest.toString('hex')!==revision)throw Error('Published lobby skin identity does not match its pixels.');
 const b=Buffer.alloc(META);text(b,0,32,vehicleId);text(b,32,8,basePaint);text(b,40,8,nativeLivery);
 Buffer.from(sourcePackageSha256,'hex').copy(b,48);digest.copy(b,80);b.writeUInt32BE(width,112);b.writeUInt32BE(height,116);b.writeUInt32BE(png.length,120);
 b.writeUInt32BE(digest.readUInt32BE(0)||1,124);return Buffer.concat([b,png]);
}
class VehicleMultiplayer {
 constructor({root,cars,skins}){Object.assign(this,{root,cars,skins});this.ready=null;this.worker=null;this.pending=null;this.generation=0;}
 async prepareLaunch(){
  this.stop();
  const records=await this.cars.tool({command:'network',ids:this.cars.slots().filter(Boolean)}),wire=manifest(records);
  const directory=this.cars.owned(path.join(this.root,'mods/multiplayer-sessions',crypto.randomUUID()));
  fs.mkdirSync(path.join(directory,'outgoing'),{recursive:true});fs.writeFileSync(path.join(directory,'vehicles.cmv'),wire);
  const warnings=[];
  for(const row of this.skins.active()){
   try{
    const folder=this.skins.project(row.id),published=path.join(folder,'published',row.revision+'_'+row.nativeLivery);
    const p=JSON.parse(fs.readFileSync(this.skins.owned(path.join(published,'skin.json')),'utf8'));
    let file=this.skins.owned(path.join(published,'paint.png'));if(!fs.existsSync(file))file=this.skins.owned(path.join(folder,'paint.png'));
    const bytes=skinPayload({vehicleId:row.vehicleId,basePaint:p.livery,nativeLivery:row.nativeLivery,sourcePackageSha256:p.sourcePackageSha256,revision:row.revision},fs.readFileSync(file));
    fs.writeFileSync(path.join(directory,'outgoing',row.nativeId+'.skin'),bytes);
   }catch(e){warnings.push({id:row.id,message:e.message});}
  }
  if(typeof this.skins.vehicles==='function')await this.skins.vehicles();
  const sources=new Map([...(this.skins.inventory||[])].map(([id,v])=>[id,{id,source:{...v.source}}]));
  this.ready={directory,manifest:path.join(directory,'vehicles.cmv'),warnings,sources,compiled:new Map()};return {cars:records.length,skins:this.skins.active().length-warnings.length,warnings};
 }
 start(){this.stop();this.worker=setInterval(()=>{this.poll().catch(e=>{this.workerError=e.message})},1000);this.worker.unref?.();this.poll().catch(e=>{this.workerError=e.message});}
 stop(){if(this.worker)clearInterval(this.worker);this.worker=null;this.generation++;this.workerError=null;}
 async poll(){
  if(this.pending)return this.pending;
  const generation=this.generation,ready=this.ready;if(!ready)return;
  const work=(async()=>{
   const lobby=this.lobby();if(lobby.room==='0')return;
   for(const skin of lobby.skins){
    if(generation!==this.generation||ready!==this.ready)return;
    const key=paintKey(lobby.room,skin);if(ready.compiled.has(key))continue;
    const vehicle=ready.sources.get(skin.vehicleId);
    if(!vehicle){ready.compiled.set(key,{status:'ignored',message:'This vehicle is not installed.'});continue;}
    try{
     const report=await this.cars.tool({command:'lobby_skin',session:ready.directory,room:lobby.room,member:skin.member,revision:skin.revision,wireIdentity:skin.wireIdentity,vehicle});
     if(generation!==this.generation||ready!==this.ready)return;
     const now=this.lobby();if(now.room!==lobby.room||!now.skins.some(s=>paintKey(now.room,s)===key))continue;
     ready.compiled.set(key,{status:'compiled',identity:report.identity,roots:report.roots,nativeBinding:report.nativeBinding});
    }catch(e){if(generation===this.generation&&ready===this.ready)ready.compiled.set(key,{status:'rejected',message:e.message});}
   }
  })();this.pending=work;
  try{return await work}finally{if(this.pending===work)this.pending=null;}
 }
 applyEnv(env){if(!this.ready)return env;env.MSPR_MOD_MANIFEST=this.ready.manifest;env.MSPR_MOD_NETWORK_ROOT=this.ready.directory;return env;}
 lobby(){
  if(!this.ready)return {room:'0',skins:[]};
  const folder=this.ready.directory,filename=this.cars.owned(path.join(folder,'lobby.json'));
  if(!fs.existsSync(filename))return {room:'0',skins:[],warnings:this.ready.warnings};
  if(fs.statSync(filename).size>4096)throw Error('Invalid lobby snapshot.');
  const state=JSON.parse(fs.readFileSync(filename,'utf8'));
  if(state.schema!==1||!/^\d{1,20}$/.test(state.room)||!Array.isArray(state.skins)||state.skins.length>16)throw Error('Invalid lobby snapshot.');
  const skins=[];
  for(const member of state.skins){
   if(!Number.isInteger(member)||member<1||member>65535)continue;
   try{
    const file=this.cars.owned(path.join(folder,'incoming',member+'.skin'));const size=fs.statSync(file).size;if(size>META+MAX_PNG||size<META+45)continue;
    const data=fs.readFileSync(file),png=data.subarray(META),{width,height}=pngInfo(png);
    if(data.readUInt32BE(112)!==width||data.readUInt32BE(116)!==height||data.readUInt32BE(120)!==png.length||!sha(png).equals(data.subarray(80,112)))continue;
    const id=data.subarray(0,32).toString('utf8').split('\0')[0];if(!/^[a-z][a-z0-9_-]{1,30}$/.test(id))continue;
    const revision=data.subarray(80,112).toString('hex');
    const wireIdentity=sha(data.subarray(0,META)).toString('hex');
    const native=this.ready.compiled?.get(paintKey(state.room,{member,wireIdentity}))||{status:'pending'};
    skins.push({member,vehicleId:id,image:native.status==='compiled'?'data:image/png;base64,'+png.toString('base64'):null,revision,wireIdentity,native});
   }catch{/* Partial or stale transfer never blocks the lobby. */}
  }
  return {room:state.room,member:state.member,skins,warnings:this.ready.warnings};
 }
}
module.exports={VehicleMultiplayer,manifest,canonical,skinPayload,pngInfo};
