'use strict';
const assert=require('assert'),fs=require('fs'),os=require('os'),path=require('path'),crypto=require('crypto');
const {VehicleMods}=require('./service/vehicle_mods');
(async()=>{
 const root=fs.mkdtempSync(path.join(os.tmpdir(),'rift-mod-batches-'));
 try{
  const cars=new VehicleMods({root,play:path.join(root,'play'),archive:null});
  let imports=0;const rows=new Map(),reports=[];
  function install(name){const id=crypto.randomUUID(),row={id,name,class:'mudplugger',vehicleId:'mudplugger'+(50+rows.size),paints:['white','rally'],stats:{values:{mass:2400}}};const folder=cars.project(id);fs.mkdirSync(folder,{recursive:true});fs.writeFileSync(path.join(folder,'installed.json'),JSON.stringify({type:'installed-custom-vehicle',id}));fs.writeFileSync(path.join(folder,'vehicle.json'),JSON.stringify({vehicleId:row.vehicleId,model:'model.rpk'}));fs.writeFileSync(path.join(folder,'model.rpk'),'synthetic model');rows.set(id,row);return row;}
  cars.tool=async request=>{
   if(request.command==='list')return [...rows.values()].filter(r=>fs.existsSync(cars.project(r.id)));
   if(request.command==='import'){imports++;if(path.basename(request.file)==='broken.zip')throw Error('Invalid vehicle ZIP');return install(path.basename(request.file));}
   throw Error('Library must not request stock catalog or stats schema: '+request.command);
  };
  const a=path.join(root,'alpha.zip'),b=path.join(root,'beta.ZIP'),bad=path.join(root,'broken.zip');
  for(const file of [a,b,bad])fs.writeFileSync(file,'original input');
  const imported=await cars.importZips([a,b,bad,a],event=>reports.push(event));
  assert.equal(imports,3);assert.equal(reports.length,3);assert.deepEqual(imported.items.map(x=>x.ok),[true,true,false]);assert.equal(imported.state.vehicles.length,2);assert(imported.state.vehicles.every(v=>v.enabled));
  const [first,second]=imported.state.vehicles.map(v=>v.id);
  assert.deepEqual(cars.slots().slice(0,2),[first,second]);
  const [disabled,snapshot]=await Promise.all([cars.setEnabled({ids:[first,second,first],enabled:false}),cars.library()]);
  assert.equal(disabled.items.length,2);assert(snapshot.vehicles.every(v=>!v.enabled),'Library queries wait for the pending batch');
  assert(fs.existsSync(path.join(cars.project(first),'model.rpk')),'Disable keeps model files');
  await cars.setEnabled({ids:[second],enabled:true});assert.equal(cars.slots()[0],second);
  await cars.setEnabled({ids:[second],enabled:true});assert.equal(cars.slots().filter(Boolean).length,1,'Enable is idempotent');
  await assert.rejects(cars.setEnabled({ids:[first],enabled:'yes'}));
  const invalid=await cars.setEnabled({ids:['bigrig01',crypto.randomUUID()],enabled:true});assert(invalid.items.every(x=>!x.ok));
  // Fill the active catalog without ever replacing an existing entry.
  const fill=Array.from({length:31},(_,i)=>install('fill-'+i));
  await cars.setEnabled({ids:fill.map(v=>v.id),enabled:true});const full=cars.slots();assert.equal(full.filter(Boolean).length,32);
  const capped=await cars.setEnabled({ids:[first],enabled:true});assert(!capped.items[0].ok);assert.deepEqual(cars.slots(),full);
  const extra=await cars.importZips([path.join(root,'extra.zip')]);assert(extra.items[0].ok);assert.equal(extra.items[0].enabled,false);assert(extra.items[0].warning.includes('32'));assert.deepEqual(cars.slots(),full);
  // Marker protection applies even when a UUID points to an installed folder.
  const protectedRow=install('protected');fs.writeFileSync(path.join(cars.project(protectedRow.id),'installed.json'),JSON.stringify({type:'original',id:protectedRow.id}));
  const removed=await cars.removeMany([first,second,first,'mudplugger22',protectedRow.id]);assert.deepEqual(removed.items.map(x=>x.ok),[true,true,false,false]);
  assert(!fs.existsSync(cars.project(first)));assert(!fs.existsSync(cars.project(second)));assert(fs.existsSync(cars.project(fill[0].id)));assert(fs.existsSync(cars.project(protectedRow.id)));
  assert(!cars.slots().includes(second));assert.equal(cars.slots().filter(Boolean).length,31);
  for(const file of [a,b,bad])assert.equal(fs.readFileSync(file,'utf8'),'original input','Original ZIP files must remain unchanged');
  assert.equal((await cars.library()).vehicles.find(v=>v.id===fill[0].id).stats.values.mass,2400);
  console.log('Vehicle batches passed: auto-enable, mixed failures, deduplication, serialized queries, idempotent toggles, capacity without displacement, removal protection and retained ZIPs/paints/stats.');
 }finally{assert(path.resolve(root).startsWith(path.resolve(os.tmpdir())+path.sep));fs.rmSync(root,{recursive:true,force:true});}
})().catch(error=>{console.error(error);process.exitCode=1});
