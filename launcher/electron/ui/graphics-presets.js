/* Shared by the launcher service and renderer. Presets never change the look,
   display, controls, weather choice or gameplay settings. */
(function(root,factory){const api=factory();if(typeof module==='object'&&module.exports)module.exports=api;else root.GraphicsPresets=api;})(typeof window==='object'?window:globalThis,function(){
 'use strict';
 const low={motionblur:'Off',aniso:'2x',textures:'Off',pbr:'Off',lod:'Lowest',nature:'Off',tireflex:'Off',terrainmacro:'Off',puddles:'Off',cloudshadows:'Off',giquality:'Off',terrainblend:'Off',volfog:'Off',detailnormals:'Off',ruts:'Off',fxquality:'Minimal',particles:'Off',shadowq:'Low',texq:'Half',fxdensity:'Low',oppdetail:'Low',boostblur:'Off'};
 const medium={...low,aniso:'4x',textures:'On',lod:'Original',tireflex:'On',terrainmacro:'On',giquality:'Standard',detailnormals:'On',ruts:'Low',fxquality:'Light',particles:'Low',shadowq:'Medium',texq:'Full',fxdensity:'Reduced',oppdetail:'Reduced'};
 const high={...medium,motionblur:'On',aniso:'8x',pbr:'On',lod:'High',nature:'On',puddles:'On',cloudshadows:'On',terrainblend:'On',volfog:'On',ruts:'High',fxquality:'Full',particles:'High',shadowq:'High',fxdensity:'Full',oppdetail:'Full',boostblur:'On'};
 const ultra={...high,aniso:'16x',lod:'Ultra',giquality:'High',ruts:'Ultra'};
 const profiles=Object.freeze({Low:Object.freeze(low),Medium:Object.freeze(medium),High:Object.freeze(high),Ultra:Object.freeze(ultra)});
 const names=Object.freeze([...Object.keys(profiles),'Custom']),keys=Object.freeze(Object.keys(low));
 const descriptions=Object.freeze({Low:'Lighter textures and effects',Medium:'Balanced detail and effects',High:'Rich lighting and world detail',Ultra:'Maximum detail and distance',Custom:'Choose each graphics setting'});
 function values(name){return Object.hasOwn(profiles,name)?{...profiles[name]}:null;}
 function detect(current,stored){if(stored==='Custom')return 'Custom';const matches=name=>keys.every(key=>current[key]===profiles[name][key]);if(Object.hasOwn(profiles,stored))return matches(stored)?stored:'Custom';return Object.keys(profiles).find(matches)||'Custom';}
 function look(current){return current.lighting==='Original'?'Original':current.visualstyle==='Cartoon'?'Cartoon':'Enhanced';}
 function lookValues(name){if(!['Original','Enhanced','Cartoon'].includes(name))throw Error('Unknown graphics look.');return {lighting:name==='Original'?'Original':'Enhanced',visualstyle:name==='Cartoon'?'Cartoon':'Standard'};}
 return Object.freeze({profiles,names,keys,descriptions,values,detect,look,lookValues});
});
