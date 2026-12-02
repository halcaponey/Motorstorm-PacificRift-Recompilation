const assert=require('assert'),fs=require('fs'),os=require('os'),path=require('path'),crypto=require('crypto');
const {VehicleMods}=require('./service/vehicle_mods');
(async()=>{
 const root=fs.mkdtempSync(path.join(os.tmpdir(),'ms-cars-'));
 const statfs=fs.statfsSync;
 // Archive creation is mocked; this fixture does not need real archive space.
 fs.statfsSync=(p,...args)=>path.resolve(p)===root?{bavail:16*1024*1024,bsize:4096}:statfs(p,...args);
 try{
  const cars=new VehicleMods({root,play:path.join(root,'play'),archive:null});
  fs.mkdirSync(cars.base,{recursive:true});fs.writeFileSync(path.join(cars.base,'slots.json'),'[null,null,null,null]');assert.equal(cars.slots().length,32);
  const rows=[0,1].map((_,i)=>({id:crypto.randomUUID(),vehicleId:'mudplugger9'+i}));
  for(const row of rows){const dir=cars.project(row.id);fs.mkdirSync(dir,{recursive:true});fs.writeFileSync(path.join(dir,'installed.json'),JSON.stringify({type:'installed-custom-vehicle',id:row.id}));fs.writeFileSync(path.join(dir,'vehicle.json'),JSON.stringify({vehicleId:row.vehicleId,model:'model.rpk'}));}
  cars.tool=async req=>req.command==='list'?rows.filter(r=>fs.existsSync(cars.project(r.id))):[];
  await cars.assign({id:rows[0].id,slot:1});await cars.assign({id:rows[1].id,slot:31});
  await cars.assign({id:rows[0].id,slot:31});assert.deepEqual(cars.slots(),Array.from({length:32},(_,i)=>i===1?rows[1].id:i===31?rows[0].id:null));
  await assert.rejects(cars.assign({id:rows[0].id,slot:32}));
  await assert.rejects(cars.remove('mudplugger22'));
  await cars.disable(rows[0].id);assert(fs.existsSync(cars.project(rows[0].id)));
  await cars.remove(rows[1].id);assert.deepEqual(cars.slots(),Array(32).fill(null));
  assert(!fs.existsSync(cars.project(rows[1].id)));
  const env={PS3_VFS_OVERLAY:'original',RSX_HEADLIGHT_TABLE:'original-lamps'};cars.applyEnv(env);assert.equal(env.PS3_VFS_OVERLAY,'original');assert.equal(env.RSX_HEADLIGHT_TABLE,'original-lamps');
  cars.writeSlots([rows[0].id,...Array(31).fill(null)]);cars.ready={disc:'disc',registryRoot:'registry',overlay:'merged-overlay'};const activeEnv={};cars.applyEnv(activeEnv);assert.equal(activeEnv.PS3_VFS_OVERLAY,'merged-overlay');assert.equal(activeEnv.MSPR_CUSTOM_VEHICLE_TEST_ROOT,'registry');assert.notEqual(activeEnv.PS3_VFS_OVERLAY,path.join(activeEnv.MSPR_CUSTOM_VEHICLE_TEST_ROOT,'overlay'));
  // Registry validation copies must never shadow the merged paint archive.
  fs.writeFileSync(path.join(cars.project(rows[0].id),'model.rpk'),Buffer.from('EVOSBIG 01234567'));
  cars.archive=path.join(root,'base.psarc');fs.writeFileSync(cars.archive,'fixture');
  const active=(await cars.installedVehicles()).filter(v=>v.enabled),key=cars.key(active,cars.archive);
  const cache=path.join(cars.base,'runtime-additive',key);fs.mkdirSync(cache,{recursive:true});fs.writeFileSync(path.join(cache,'ready.json'),'{}');
  await cars.prepareLaunch();const merged={};cars.applyEnv(merged);
  assert(fs.existsSync(path.join(merged.MSPR_CUSTOM_VEHICLE_TEST_ROOT,'overlay/packed_vehicles',rows[0].vehicleId+'.rpk')));
  assert.equal(merged.MSPR_MOD_PHYSICS,path.join(merged.MSPR_CUSTOM_VEHICLE_TEST_ROOT,'physics.bin'));
  assert(!fs.existsSync(path.join(merged.PS3_VFS_OVERLAY,'packed_vehicles',rows[0].vehicleId+'.rpk')));
  // A large icon must not enter Python's bounded runtime request.
  rows[0].icon='x'.repeat(2*1024*1024);cars.archive=path.join(root,'game/PS3_GAME/USRDIR/MS2.PSARC');fs.mkdirSync(path.dirname(cars.archive),{recursive:true});fs.writeFileSync(cars.archive,'fixture');
  let physicsPrepared=false,headlightsPrepared=false,tiresPrepared=false;
  cars.tool=async req=>{
    if(req.command==='list')return [rows[0]];
    if(req.command==='runtime'){assert(JSON.stringify(req).length<4096);assert.deepEqual(req.vehicles,[{id:rows[0].id}]);fs.writeFileSync(req.destination,'fixture');return {}};
    if(req.command==='physics'){assert.deepEqual(req.ids,[rows[0].id]);fs.writeFileSync(req.file,'MVP1');physicsPrepared=true;return {handling:'native-template-v1'}};
    if(req.command==='headlights'){assert(req.archive.endsWith('MS2.PSARC'));fs.writeFileSync(req.file,'HEADLIGHTS 1\n3 1234\n');headlightsPrepared=true;return {safe_signatures:1}};
    if(req.command==='tires'){assert(req.archive.endsWith('MS2.PSARC'));fs.writeFileSync(req.file,'TIRES 1\n');tiresPrepared=true;return {signatures:1}};
    return {};
  };
  await cars.prepareLaunch();
  assert(physicsPrepared);const withStats={};cars.applyEnv(withStats);assert.equal(fs.readFileSync(withStats.MSPR_MOD_PHYSICS,'utf8'),'MVP1');assert(headlightsPrepared);assert.equal(fs.readFileSync(withStats.RSX_HEADLIGHT_TABLE,'utf8'),'HEADLIGHTS 1\n3 1234\n');headlightsPrepared=false;await cars.prepareLaunch();assert(!headlightsPrepared,'Ready catalog is reused');
  assert(tiresPrepared);assert.equal(fs.readFileSync(withStats.MSPR_TIRE_CATALOG,'utf8'),'TIRES 1\n');
  console.log('Custom cars: 32 positions, stock/custom tire census, swaps, removal and original protection passed');
 }finally{fs.statfsSync=statfs;fs.rmSync(root,{recursive:true,force:true});}
})().catch(e=>{console.error(e);process.exitCode=1});
