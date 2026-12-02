'use strict';
const assert=require('assert'),fs=require('fs'),os=require('os'),path=require('path');
const {execFileSync}=require('child_process');
const {VehicleSkins}=require('./service/vehicle_skins');
const root=fs.mkdtempSync(path.join(os.tmpdir(),'ms-skins-'));
const repo=path.resolve(__dirname,'../..');
const embedded=path.join(repo,'launcher/dev/MotorStorm/tools/python/python.exe');
const python=process.env.MSPR_TEST_PYTHON || (fs.existsSync(embedded)?embedded:execFileSync('python',['-c','import sys;print(sys.executable)'],{encoding:'utf8'}).trim());
const dependencies=execFileSync('python',['-c','import site;print(site.getusersitepackages())'],{encoding:'utf8'}).trim();
const fixture=execFileSync(python,['-I','-X','utf8','-c',
    'import sys;sys.path.insert(0,sys.argv[2]);sys.path.insert(0,sys.argv[1]);from test_skin_codec import fixture_rpk;sys.stdout.buffer.write(fixture_rpk())',path.join(repo,'tools/vehicle_skins'),dependencies]);
const rpk=path.join(root,'installed.rpk');fs.writeFileSync(rpk,fixture);
const archive=path.join(root,'MS2.PSARC');
const fixtureArchive=execFileSync(python,['-I','-X','utf8','-c','import sys;sys.path.insert(0,sys.argv[2]);sys.path.insert(0,sys.argv[1]);from test_skin_codec import fixture_psarc;sys.stdout.buffer.write(fixture_psarc(open(sys.argv[3],"rb").read()))',path.join(repo,'tools/vehicle_skins'),dependencies,rpk]);fs.writeFileSync(archive,fixtureArchive);
async function main(){
    const skins=new VehicleSkins({root,play:path.join(root,'play'),python,codec:path.join(repo,'tools/vehicle_skins/skin_codec.py'),archive,dependencies});
    skins.setVehicleProvider(async()=>[
        {id:'testcar01',name:'Installed custom car',source:{file:rpk}},
        {id:'testcar02',name:'Disabled',enabled:false,source:{file:rpk}},
        {id:'testcar03',name:'Not installed',installed:false,source:{file:rpk}},
    ]);
    assert((await skins.vehicles()).some(v=>v.id==='testcar01'));
    const paints=await skins.paints('testcar01');assert.equal(paints.length,2);
    assert(paints.every(p=>p.readOnly&&p.canCopy&&!p.canEdit&&!p.canDelete));
    for(const original of ['LV01','testcar01_LV01']){
        for(const operation of [()=>skins.save({id:original,image:''}),()=>skins.reset(original),()=>skins.import(original,rpk),()=>skins.remove(original)])assert.throws(operation);
    }
    const first=await skins.create({vehicleId:'testcar01',livery:'LV01',name:'Rød thunder'});assert.equal(first.name,'Rød thunder');
    const second=await skins.create({vehicleId:'testcar01',livery:'LV01',name:'Second copy'});
    const markerFile=path.join(skins.project(second.id),'project.json');
    const customMeta=fs.readFileSync(markerFile,'utf8');
    fs.writeFileSync(markerFile,JSON.stringify({...JSON.parse(customMeta),type:'original-paint'}));
    for(const operation of [()=>skins.save({id:second.id,image:''}),()=>skins.reset(second.id),()=>skins.import(second.id,rpk),()=>skins.remove(second.id)])await assert.rejects(operation,/read-only/);
    fs.writeFileSync(markerFile,customMeta);
    await skins.activate(first.id);assert((await skins.list()).find(s=>s.id===first.id).active);
    await skins.activate(second.id);
    assert.equal(skins.active().length,2);
    assert.notEqual(skins.active()[0].nativeId,skins.active()[1].nativeId);
    assert(skins.active().every(s=>s.paintSlotOverride===false));
    await skins.prepareLaunch();
    const env={RSX_TEX_PACK:'',RSX_LIGHTING:'0',KEEP:'yes'};skins.applyEnv(env);
    assert.equal(env.RSX_TEX_PACK,'');assert.equal(env.RSX_LIGHTING,'0');assert.equal(env.KEEP,'yes');
    assert.equal(env.RSX_MOD_TEXTURE_PACK,undefined);
    assert(fs.existsSync(path.join(env.PS3_VFS_ROOT,'PS3_GAME/USRDIR/MS2.PSARC')));
    const previous=env.PS3_VFS_ROOT;skins.lease(process.pid);
    const zip=path.join(root,'exported.zip');await skins.exportZip(first.id,zip);
    const imported=await skins.importZip(zip);assert.notEqual(imported.id,first.id);assert.equal(imported.vehicleId,'testcar01');
    await skins.activate(imported.id);await skins.prepareLaunch();
    assert(fs.existsSync(previous));
    skins.release(process.pid);skins.cleanup(skins.ready.key);
    assert(!fs.existsSync(previous));
    assert(fs.readFileSync(rpk).equals(fixture));

    assert.throws(()=>skins.remove('LV01'));
    await skins.remove(first.id);assert(!fs.existsSync(skins.project(first.id)));assert.equal(skins.active().length,2);
    await skins.disable(imported.id);
    await skins.disable(second.id);const unchanged={RSX_TEX_PACK:'user-pack'};skins.applyEnv(unchanged);
    assert.deepEqual(unchanged,{RSX_TEX_PACK:'user-pack'});
    assert(fs.readFileSync(archive).equals(fixtureArchive));
    assert.throws(()=>skins.load('../outside'));
    await assert.rejects(()=>skins.create({vehicleId:'testcar03',livery:'LV01',name:'No'}),/not installed/);
    assert(fs.readFileSync(rpk).equals(fixture));
    console.log('Vehicle skins: additive paints coexist; original resources/archive preserved; ZIP target roundtrip, custom-only removal and immutable native archive passed');
}
main().catch(e=>{console.error(e);process.exitCode=1}).finally(()=>{
    if(path.dirname(root)!==os.tmpdir()||!path.basename(root).startsWith('ms-skins-'))throw Error('Invalid owned fixture cleanup path');
    fs.rmSync(root,{recursive:true,force:true});
});
