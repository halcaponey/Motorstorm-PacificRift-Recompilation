"use strict";
(() => {
 let dispose=()=>{}, progress=()=>{}, gameChanged=()=>{}, hooked=false;
 const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 const classes={bike:'Bike',atv:'ATV',buggy:'Buggy',rallycar:'Rally',racetruck:'Racing Truck',mudplugger:'Mudplugger',bigrig:'Big Rig',monster:'Monster Truck'};
 window.VehicleMods={unmount:()=>dispose(),mount:async(root,L)=>{
  dispose(); const abort=new AbortController(); let state, busy=false, query=''; const selected=new Set();
  dispose=()=>{abort.abort();progress=()=>{};gameChanged=()=>{}};
  if(!hooked){L.on('cars',event=>progress(event));L.on('game',event=>gameChanged(event));hooked=true}
  const $=s=>root.querySelector(s);
  const call=async(channel,value)=>{const response=await L.call(channel,value);if(!response.ok)throw Error(response.message);return response.result};
  root.innerHTML=`<section class="vehicle-library"><fieldset id="car-controls" disabled>
   <div class="page-heading"><div><p>Install vehicle ZIPs and choose which cars are enabled.</p></div><button class="act" id="car-import">Install ZIPs</button></div>
   <div class="car-toolbar"><label class="car-search"><span class="sr-only">Find a vehicle</span><input type="search" id="car-search" placeholder="Find a vehicle"></label><span id="car-count" class="fine" aria-live="polite">Loading vehicles...</span>
    <div id="car-bulk" class="car-bulk" hidden><span id="car-selected"></span><button class="ghost small" id="car-enable-selected">Enable</button><button class="ghost small" id="car-disable-selected">Disable</button><button class="ghost small car-remove" id="car-remove-selected">Remove</button></div></div>
   <div id="car-message" class="msg" role="status" aria-live="polite"></div><div id="car-results" class="car-results"></div>
   <div class="car-table-wrap"><table class="car-table"><thead><tr><th class="car-check"><input type="checkbox" id="car-select-all" aria-label="Select all visible vehicles"></th><th>Vehicle</th><th class="car-enabled-column">Enabled</th><th class="car-action-column"><span class="sr-only">Actions</span></th></tr></thead><tbody id="car-library"></tbody></table><p id="car-empty" class="car-empty" hidden></p></div>
   </fieldset><div class="page-footer car-footer"><span id="car-game-note">Changes apply the next time you launch the game.</span><span id="car-capacity"></span></div></section>`;
  const message=(text,bad=false)=>{if(abort.signal.aborted)return;$('#car-message').textContent=text;$('#car-message').className='msg'+(bad?' bad':' good')};
  const visible=()=>state?.vehicles.filter(v=>`${v.name} ${classes[v.class]||v.class}`.toLowerCase().includes(query.trim().toLowerCase()))||[];
  function controls(){if(abort.signal.aborted)return;$('#car-controls').disabled=busy||!state||state.playing;root.setAttribute('aria-busy',String(busy));$('#car-bulk').hidden=!selected.size;$('#car-selected').textContent=`${selected.size} selected`;const rows=visible(),checked=rows.filter(v=>selected.has(v.id)).length;$('#car-select-all').checked=!!rows.length&&checked===rows.length;$('#car-select-all').indeterminate=checked>0&&checked<rows.length;$('#car-select-all').disabled=!rows.length;$('#car-game-note').textContent=state?.playing?'Close the game to change vehicles.':'Changes apply the next time you launch the game.';}
  function draw(){
   if(abort.signal.aborted||!state)return;
   const ids=new Set(state.vehicles.map(v=>v.id));for(const id of selected)if(!ids.has(id))selected.delete(id);
   const rows=visible();$('#car-count').textContent=`${state.vehicles.length} installed / ${state.vehicles.filter(v=>v.enabled).length} enabled`;
   $('#car-capacity').textContent=`Up to ${state.capacity} enabled vehicles`;
   $('#car-library').innerHTML=rows.map(v=>`<tr class="${v.enabled?'':'car-disabled'}"><td class="car-check"><input type="checkbox" data-car-select="${esc(v.id)}" aria-label="Select ${esc(v.name)}" ${selected.has(v.id)?'checked':''}></td><td><div class="car-identity">${v.icon?`<img src="${esc(v.icon)}" alt="">`:'<div class="car-icon-placeholder" aria-hidden="true">RF</div>'}<div><strong>${esc(v.name)}</strong><small>${esc(classes[v.class]||v.class)} / ${(v.paints||[]).length} paints</small></div></div></td><td><label class="car-toggle"><input type="checkbox" role="switch" data-car-enabled="${esc(v.id)}" aria-label="Enable ${esc(v.name)}" ${v.enabled?'checked':''}><span aria-hidden="true"></span><small>${v.enabled?'On':'Off'}</small></label></td><td><button class="ghost small car-remove" data-car-remove="${esc(v.id)}" aria-label="Remove ${esc(v.name)}">Remove</button></td></tr>`).join('');
   $('#car-empty').hidden=!!rows.length;$('#car-empty').textContent=state.vehicles.length?'No vehicles match your search.':'No custom vehicles installed. Choose one or more vehicle ZIPs to get started.';controls();
  }
  async function refresh(){const next=await call('cars:list');if(abort.signal.aborted)return;state=next;draw()}
  function results(result,verb){
   const ok=result.items.filter(x=>x.ok),failed=result.items.filter(x=>!x.ok),warnings=result.items.filter(x=>x.warning);
   message(`${ok.length} ${verb}.${failed.length?' '+failed.length+' failed.':''}${warnings.length?' '+warnings.length+' installed disabled.':''}`,!!failed.length);
   const issues=result.items.filter(x=>!x.ok||x.warning);
   $('#car-results').innerHTML=issues.length?`<details open><summary>${issues.length} ${issues.length===1?'issue':'issues'}</summary><ul>${issues.map(x=>`<li><strong>${esc(x.name||state.vehicles.find(v=>v.id===x.id)?.name||String(x.file||x.id).split(/[\\/]/).pop())}</strong><span>${esc(x.message||x.warning)}</span></li>`).join('')}</ul></details>`:'';
  }
  async function run(verb,fn){if(busy||state?.playing)return;busy=true;controls();$('#car-results').innerHTML='';try{const result=await fn();if(abort.signal.aborted)return;if(!result){message('');return}await refresh();if(abort.signal.aborted)return;results(result,verb);window.dispatchEvent(new CustomEvent('custom-vehicles-changed'))}catch(error){message(error.message,true)}finally{busy=false;controls()}}
  const enabled=(ids,value)=>run(value?'enabled':'disabled',()=>call('cars:set-enabled',{ids,enabled:value}));
  function remove(ids){if(!ids.length)return;const names=ids.map(id=>state.vehicles.find(v=>v.id===id)?.name||id);if(!confirm(`Remove ${ids.length===1?names[0]:ids.length+' installed vehicles'}?\n\nYour original ZIP files will be kept.`))return;return run('removed',()=>call('cars:remove-many',ids))}
  progress=event=>{if(!abort.signal.aborted)message(`Installing ${event.index} of ${event.total}: ${event.name}`)};
  gameChanged=event=>{if(state){state.playing=!!event.running;controls()}};
  $('#car-import').onclick=()=>run('installed',()=>call('cars:import-zips'));
  $('#car-search').addEventListener('input',event=>{query=event.target.value;draw()},{signal:abort.signal});
  $('#car-select-all').onchange=event=>{for(const v of visible())event.target.checked?selected.add(v.id):selected.delete(v.id);draw()};
  $('#car-enable-selected').onclick=()=>enabled([...selected],true);$('#car-disable-selected').onclick=()=>enabled([...selected],false);$('#car-remove-selected').onclick=()=>remove([...selected]);
  root.addEventListener('change',event=>{if(event.target.dataset.carSelect){event.target.checked?selected.add(event.target.dataset.carSelect):selected.delete(event.target.dataset.carSelect);controls()}else if(event.target.dataset.carEnabled)enabled([event.target.dataset.carEnabled],event.target.checked)},{signal:abort.signal});
  root.addEventListener('click',event=>{const button=event.target.closest('[data-car-remove]');if(button)remove([button.dataset.carRemove])},{signal:abort.signal});
  try{await refresh()}catch(error){message(error.message,true)}
 }};
})();
