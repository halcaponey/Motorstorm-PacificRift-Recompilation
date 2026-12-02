'use strict';
const assert=require('assert'),fs=require('fs'),os=require('os'),path=require('path');
const S=require('./settings'),G=require('./ui/graphics-presets');
const root=fs.mkdtempSync(path.join(os.tmpdir(),'rift-graphics-'));
try{
 const unrelated={skipintro:'On',prompts:'Controller',nohud:'On',resolution:'1080p',framerate:'45 FPS',weather:'On',rainpreview:'Light',debris:'On',threadplace:'Auto'};
 assert.equal(S.save(root,unrelated,{wipers:'B'},'Driver_42'),null);
 for(const [name,values] of Object.entries(G.profiles)){
  assert.deepEqual(Object.keys(values).sort(),[...G.keys].sort());
  for(const [key,value] of Object.entries(values))assert(S.SCHEMA.find(s=>s.key===key)?.choices.includes(value),name+' invalid '+key+'='+value);
 }
 for(const look of ['Original','Enhanced','Cartoon']){
  assert.equal(S.save(root,G.lookValues(look)),null);
  for(const name of G.names.filter(x=>x!=='Custom')){
   assert.equal(S.save(root,{}, {},undefined,name),null);
   const state=S.load(root);assert.equal(state.graphicsPreset,name);assert.equal(G.look(state.values),look);
   for(const [key,value] of Object.entries(unrelated))assert.equal(state.values[key],value,key+' changed by preset');
   assert.equal(state.keys.wipers,'B');assert.equal(state.playerName,'Driver_42');
  }
 }
 const old=S.load(root);assert.equal(S.save(root,{}, {},undefined,'Custom'),null);assert.deepEqual(S.load(root).values,old.values);assert.equal(S.load(root).graphicsPreset,'Custom');
 assert.equal(S.save(root,{}, {},undefined,'High'),null);assert.equal(S.save(root,{aniso:'2x'}),null);assert.equal(S.load(root).graphicsPreset,'Custom');
 assert.equal(S.save(root,{}, {},undefined,'High'),null);
 // The game's own writer may change quality without touching the launcher marker.
 S.writeIni(path.join(root,'settings.ini'),{aniso:'2x'});assert.equal(S.load(root).graphicsPreset,'Custom');
 const beforeIni=fs.readFileSync(path.join(root,'settings.ini'),'utf8'),beforeCfg=fs.readFileSync(path.join(root,'motorstorm.cfg'),'utf8');
 assert(S.save(root,{}, {},undefined,'Unknown'));assert(S.save(root,{}, {wipers:'Esc'},undefined,'Low'));
 assert.equal(fs.readFileSync(path.join(root,'settings.ini'),'utf8'),beforeIni);assert.equal(fs.readFileSync(path.join(root,'motorstorm.cfg'),'utf8'),beforeCfg);
 assert.throws(()=>G.lookValues('toString'));assert.equal(G.values('toString'),null);
 console.log('Graphics presets passed: schema validation, all four qualities across three looks, unrelated preferences/bindings retained, Custom persistence, in-game edit detection and rejected writes.');
}finally{assert(fs.realpathSync(root).startsWith(fs.realpathSync(os.tmpdir())+path.sep));fs.rmSync(root,{recursive:true,force:true});}
