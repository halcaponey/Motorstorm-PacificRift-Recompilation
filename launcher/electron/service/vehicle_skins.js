// Local texture-only mods. Vehicle providers supply installed RPK sources;
// renderer requests contain IDs, never filesystem paths or executable code.
'use strict';
const fs=require('fs'),path=require('path'),crypto=require('crypto');
const {spawn}=require('child_process');
const hash=s=>crypto.createHash('sha256').update(s).digest('hex');
const KEY=/^[1-9]\d{0,4}x[1-9]\d{0,4}_[0-9a-f]{2}_[0-9a-f]{16}\.dds$/;
const ID=/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

class VehicleSkins {
    constructor({root,play,python,codec,archive,dependencies=path.join(root,'tools','pydeps'),prepare=async()=>{}}) {
        Object.assign(this,{root,play,python,codec,archive,dependencies,prepare});
        this.base=path.join(root,'mods','vehicle-skins');this.inventory=new Map();
        this.provider=async()=>[];this.pending=Promise.resolve();
    }
    // Mod-loader integration point: return enabled, installed vehicle records
    // {id,name,source:{file:<absolute RPK>}}. Never enumerate uninstalled probes.
    setVehicleProvider(provider) { this.provider=provider;this.inventory.clear(); }
    owned(file) {
        const relative=path.relative(this.root,file);
        if(relative==='..'||relative.startsWith('..'+path.sep)||path.isAbsolute(relative))throw Error('Skin path escapes the installation.');
        let current=this.root;
        for(const segment of relative.split(path.sep).filter(Boolean)){
            current=path.join(current,segment);
            try{if(fs.lstatSync(current).isSymbolicLink())throw Error('Skin workspaces cannot contain links.')}
            catch(e){if(e.code==='ENOENT')break;throw e}
        }
        return file;
    }
    serial(fn) { const work=this.pending.catch(()=>{}).then(fn);this.pending=work;return work; }
    async tool(request) {
        if(['create','load','save','import','reset','publish','export_zip','import_zip','runtime'].includes(request.command))await this.prepare();
        const python=typeof this.python==='function'?this.python():this.python;
        if(!python || !fs.existsSync(python))throw Error('Install the game tools before creating a skin.');
        return new Promise((resolve,reject)=>{
            const child=spawn(python,['-I','-X','utf8',this.codec,'--dependencies',this.dependencies],{windowsHide:true,stdio:['pipe','pipe','pipe']});
            child.stdout.setEncoding('utf8');child.stderr.setEncoding('utf8');
            let stdout='',stderr='',finished=false;
            const fail=e=>{if(!finished){finished=true;reject(e)}};
            const timer=setTimeout(()=>{child.kill();fail(Error('Skin processing took too long.'))},request.command==='runtime'?600000:120000);
            child.stdout.on('data',text=>{stdout+=text;if(stdout.length>60*1024*1024){child.kill();fail(Error('Skin response is too large.'))}});
            child.stderr.on('data',text=>{stderr=(stderr+text).slice(-4096)});
            child.on('error',fail);child.stdin.on('error',()=>{});
            child.on('close',()=>{clearTimeout(timer);if(finished)return;try{const r=JSON.parse(stdout);if(!r.ok)throw Error(r.message);finished=true;resolve(r.result)}catch(e){fail(Error(e.message+(stdout?'':': '+stderr)))}});
            child.stdin.end(JSON.stringify({...request,root:this.root}));
        });
    }
    async vehicles() {
        const archive=typeof this.archive==='function'?this.archive():this.archive;
        let entries=[];
        if(archive && fs.existsSync(archive))entries=await this.tool({command:'catalog',archive});
        const custom=await this.provider();
        this.inventory=new Map(entries.map(v=>[v.id,v]));
        for(const v of custom||[]) {
            if(!v || v.installed===false || v.enabled===false || !/^[a-z][a-z0-9_-]{1,63}$/.test(v.id))continue;
            let source;
            if(v.source?.file)source={file:path.resolve(v.source.file)};
            else if(v.source?.archive && /^\/?packed_vehicles\/[a-z][a-z0-9_-]{1,63}\.rpk$/i.test(v.source.member||''))source={archive:path.resolve(v.source.archive),member:v.source.member};
            else if(this.inventory.has(v.id)){this.inventory.get(v.id).name=String(v.name||v.id).slice(0,100);continue}
            else continue;
            const file=source.file||source.archive;if(!fs.existsSync(file)||!fs.statSync(file).isFile())continue;
            this.inventory.set(v.id,{id:v.id,name:String(v.name||v.id).slice(0,100),source,custom:true});
        }
        return [...this.inventory.values()].map(({source,...v})=>v).sort((a,b)=>a.name.localeCompare(b.name));
    }
    async vehicle(id) { if(!this.inventory.has(id))await this.vehicles();const v=this.inventory.get(id);if(!v)throw Error('That vehicle is not installed.');return v; }
    async paints(id) { return this.tool({command:'paints',vehicle:await this.vehicle(id)}); }
    async create({vehicleId,livery,name}) { return this.serial(async()=>this.tool({command:'create',vehicle:await this.vehicle(vehicleId),livery,name})); }
    project(id) {
        if(!ID.test(id))throw Error('Invalid skin ID');
        return this.owned(path.join(this.base,id));
    }
    load(id) { this.project(id);return this.tool({command:'load',id}); }
    save({id,image}) { this.project(id);return this.serial(()=>this.tool({command:'save',id,image})); }
    import(id,file) { this.project(id);if(fs.statSync(file).size>40*1024*1024)throw Error('Image exceeds 40 MiB');return this.serial(()=>this.tool({command:'import',id,file})); }
    reset(id) { this.project(id);return this.serial(()=>this.tool({command:'reset',id})); }
    active() {
        const file=this.owned(path.join(this.base,'active.json'));
        if(!fs.existsSync(file))return [];
        if(fs.statSync(file).size>8*1024*1024)throw Error('Installed skin registry is too large.');
        const rows=JSON.parse(fs.readFileSync(file,'utf8'));
        if(!Array.isArray(rows)||rows.length>512)throw Error('Invalid installed skin registry.');
        // The earlier replacement prototype is never mounted by this version.
        const additive=rows.filter(r=>r.paintSlotOverride===false);
        for(const r of additive){
            this.project(r.id);
            if(!/^[0-9a-f]{64}$/.test(r.revision)||!/^LV[5-9][0-9]$/.test(r.nativeLivery)||r.nativeId!==r.vehicleId+'_'+r.nativeLivery||!Number.isInteger(r.originalResourcesPreserved)||r.originalResourcesPreserved<1)throw Error('Invalid installed custom livery.');
        }
        return additive;
    }
    writeActive(rows) {const target=this.owned(path.join(this.base,'active.json'));fs.mkdirSync(this.base,{recursive:true});const temp=path.join(this.base,'active.'+crypto.randomUUID()+'.tmp');fs.writeFileSync(temp,JSON.stringify(rows,null,2));fs.renameSync(temp,target);this.ready=null;}
    async list() {const active=this.active();return (await this.tool({command:'list'})).map(p=>({...p,custom:true,active:active.some(a=>a.id===p.id),nativeId:active.find(a=>a.id===p.id)?.nativeId||null}));}
    activate(id) {
        this.project(id);
        return this.serial(async()=>{
            const project=await this.tool({command:'load',id});
            await this.vehicles();const vehicle=await this.vehicle(project.vehicleId);
            let rows=this.active().filter(r=>r.id!==id);
            const native=await this.paints(project.vehicleId);
            const occupied=new Set([...native.map(p=>p.id),...rows.filter(r=>r.vehicleId===project.vehicleId).map(r=>r.nativeLivery)]);
            if(occupied.size>=64)throw Error('This vehicle has reached the paint selector capacity.');
            const old=this.active().find(r=>r.id===id);let slot=old?.nativeLivery;
            if(!slot||occupied.has(slot)){
                const start=parseInt(hash(id).slice(0,8),16)%50;slot=null;
                for(let i=0;i<50;i++){const candidate='LV'+(50+(start+i)%50);if(!occupied.has(candidate)){slot=candidate;break}}
            }
            if(!slot)throw Error('No free custom paint slots remain for this vehicle.');
            const compiled=await this.tool({command:'publish',id,vehicle,nativeLivery:slot});
            const {directory,...entry}=compiled;rows.push(entry);this.writeActive(rows);
            return {id,active:true,nativeId:entry.nativeId,restartRequired:true};
        });
    }
    disable(id) {this.project(id);return this.serial(async()=>{await this.tool({command:'load',id});this.writeActive(this.active().filter(r=>r.id!==id));return {id,active:false,restartRequired:true}});}
    exportZip(id,file) {this.project(id);return this.serial(()=>this.tool({command:'export_zip',id,file}));}
    async importZip(file) {
        const imported=await this.serial(async()=>{const info=await this.tool({command:'inspect_zip',file});await this.vehicles();const vehicle=await this.vehicle(info.vehicleId);return this.tool({command:'import_zip',file,vehicle});});
        try{await this.activate(imported.id)}catch(e){throw Error('Skin imported as a draft, but could not be added: '+e.message)}
        return this.load(imported.id);
    }
    remove(id) {
        const folder=this.project(id);
        return this.serial(async()=>{
            await this.tool({command:'load',id});
            const meta=JSON.parse(fs.readFileSync(this.owned(path.join(folder,'project.json')),'utf8'));
            if(meta.id!==id||![1,2].includes(meta.schema)||meta.type!=='vehicle-skin')throw Error('Only custom skins created or imported by this editor can be removed.');
            // Verify the complete absolute target and refuse links before a recursive delete.
            const visit=dir=>{this.owned(dir);for(const d of fs.readdirSync(dir,{withFileTypes:true})){const file=this.owned(path.join(dir,d.name));if(d.isSymbolicLink())throw Error('Cannot remove a skin workspace containing links.');if(d.isDirectory())visit(file)}};
            visit(folder);
            const old=this.active();this.writeActive(old.filter(r=>r.id!==id));
            const trash=this.owned(path.join(this.base,'.removed',id+'-'+crypto.randomUUID()));fs.mkdirSync(path.dirname(trash),{recursive:true});
            try{fs.renameSync(folder,trash)}catch(e){this.writeActive(old);throw e}
            try{fs.rmSync(trash,{recursive:true,force:true})}catch{/* Removed from the catalogue; a locked private file can be cleaned up later. */}
            return {id,removed:true,restartRequired:true};
        });
    }
    runtimeKey(rows,archive) {const st=fs.statSync(archive);return hash(JSON.stringify({archive:path.resolve(archive),size:st.size,mtime:st.mtimeMs,skins:rows.map(r=>[r.id,r.revision,r.nativeId]).sort()}));}
    lease(pid) {
        if(!this.ready||!Number.isInteger(pid))return;
        const folder=this.owned(path.join(this.base,'runtime-additive',this.ready.key,'leases'));
        fs.mkdirSync(folder,{recursive:true});fs.writeFileSync(path.join(folder,pid+'.json'),'{}');
    }
    release(pid) {
        const base=this.owned(path.join(this.base,'runtime-additive'));
        if(!fs.existsSync(base))return;
        for(const name of fs.readdirSync(base))if(/^[0-9a-f]{64}$/.test(name)){
            const file=this.owned(path.join(base,name,'leases',pid+'.json'));
            fs.rmSync(file,{force:true});
        }
    }
    cleanup(keep) {
        const base=this.owned(path.join(this.base,'runtime-additive'));
        if(!fs.existsSync(base))return;
        for(const name of fs.readdirSync(base)){
            if(name===keep||!/^[0-9a-f]{64}$/.test(name))continue;
            const folder=this.owned(path.join(base,name)),leases=path.join(folder,'leases');let inUse=false;
            if(fs.existsSync(leases))for(const n of fs.readdirSync(leases)){
                if(!/^\d+\.json$/.test(n))continue;
                try{process.kill(Number(n.slice(0,-5)),0);inUse=true}catch{}
            }
            if(inUse)continue;
            // The resolved absolute root is owned. Unlink junctions and hardlinks;
            // never descend through the read-only disc directory junctions.
            const remove=dir=>{for(const n of fs.readdirSync(dir)){const f=path.join(dir,n),st=fs.lstatSync(f);if(st.isDirectory()&&!st.isSymbolicLink())remove(f);else fs.unlinkSync(f)}fs.rmdirSync(dir)};
            try{remove(folder)}catch{/* A file can still be held by another process. */}
        }
    }
    async prepareLaunch() {
        return this.serial(async()=>{
            const rows=this.active();if(!rows.length){this.ready=null;return;}
            const archive=typeof this.archive==='function'?this.archive():this.archive;
            if(!archive||!fs.existsSync(archive))throw Error('The installed game archive is required for custom paints.');
            const key=this.runtimeKey(rows,archive),cache=this.owned(path.join(this.base,'runtime-additive',key)),disc=path.join(cache,'disc'),usrdir=path.join(disc,'PS3_GAME','USRDIR');
            const marker=path.join(cache,'ready.json');
            if(!fs.existsSync(marker)){
                this.cleanup(key);
                const disk=fs.statfsSync(this.root);
                if(Number(disk.bavail)*Number(disk.bsize)<fs.statSync(archive).size+512*1024*1024)throw Error('Not enough free space to prepare the local custom-paint archive.');
                fs.mkdirSync(usrdir,{recursive:true});
                await this.tool({command:'runtime',archive,skins:rows,destination:path.join(usrdir,'MS2.PSARC')});
                const mirror=(source,target,skip)=>{fs.mkdirSync(target,{recursive:true});for(const ent of fs.readdirSync(source,{withFileTypes:true})){
                    if(ent.name.toLowerCase()===skip.toLowerCase())continue;
                    const from=path.join(source,ent.name),to=path.join(target,ent.name);if(fs.existsSync(to))continue;
                    if(ent.isDirectory()){try{fs.symlinkSync(from,to,'junction')}catch{fs.cpSync(from,to,{recursive:true,dereference:true})}}else{try{fs.linkSync(from,to)}catch{fs.copyFileSync(from,to)}}
                }};
                const source=path.dirname(archive);mirror(source,usrdir,'MS2.PSARC');
                if(path.basename(source).toLowerCase()==='usrdir')mirror(path.dirname(source),path.join(disc,'PS3_GAME'),'USRDIR');
                fs.writeFileSync(marker,JSON.stringify({schema:1,skins:rows.map(r=>r.nativeId),archive:path.resolve(archive)}));
            }
            this.ready={key,disc};
        });
    }
    applyEnv(env) {
        const rows=this.active();if(!rows.length)return env;
        const archive=typeof this.archive==='function'?this.archive():this.archive;
        if(!this.ready||this.ready.key!==this.runtimeKey(rows,archive))throw Error('Custom liveries need to be prepared before starting the game.');
        env.PS3_VFS_ROOT=this.ready.disc;return env;
    }
}
module.exports={VehicleSkins};
