// The launcher's pages. Each page is drawn from the launcher's state; actions go through window.launcher.
const $ = (sel, el = document) => el.querySelector(sel);
const page = $('#page');
const L = window.launcher;
L.on('skins',event=>window.dispatchEvent(new CustomEvent('skin-tools-status',{detail:event})));
let current = 'play';
let game = { running: false };
let installPresent = false;
let svc = null;                 // the install service's last state
let progress = null;            // its last step event
const logLines = [];            // bounded installation output
// The log box is redrawn at most once a frame from the newest lines, never grown line by line: appending to its
// text made every line cost more than the last, and a build's flood of lines then stalled the install itself.
// an install that stopped part-way: a step past the quick checks is done, so Install carries on from there
const resumable = s => !s.built && (s.steps || []).some(x => x.done && !['game', 'elf', 'files'].includes(x.id));
let logPaint = 0;
function scheduleLogPaint() {
    if (logPaint) return;
    logPaint = requestAnimationFrame(() => {
        logPaint = 0;
        const el = $('#log');
        if (!el) return;
        const atEnd = el.scrollTop + el.clientHeight >= el.scrollHeight - 30;
        el.textContent = logLines.slice(-300).join('\n');
        if (atEnd) el.scrollTop = el.scrollHeight;
    });
}

function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])); }
function msg(text, kind) { const m = $('#msg'); if (m) { m.textContent = text; m.className = 'msg' + (kind ? ' ' + kind : ''); } }

// Original line icons, drawn locally. No web fonts or remote artwork.
function icon(name) {
    const paths = {
        play: '<path d="M8 5l12 7-12 7z"/>',
        settings: '<path d="M4 7h16M4 17h16"/><circle cx="9" cy="7" r="3" fill="var(--panel)"/><circle cx="15" cy="17" r="3" fill="var(--panel)"/>',
        controls: '<path d="M8 7h8c3 0 4 2 5 8s-2 6-5 2H8c-3 4-6 4-5-2s2-8 5-8zM7 10v5m-2-2h5M16 11h.01M18 14h.01"/>',
        textures: '<path d="M12 3l9 5-9 5-9-5zM3 12l9 5 9-5M3 16l9 5 9-5"/>',
        mods: '<path d="M4 4h16v16H4zM8 12h8m-4-4v8"/>',
        install: '<path d="M12 3v12m-4-4 4 4 4-4M4 15v5h16v-5"/>',
        benchmark: '<path d="M4 19V9m5 10V5m6 14v-7m5 7V3"/>',
        cheats: '<path d="M8 11V7a4 4 0 0 1 8 0M6 11h12v10H6zM12 15v2"/>',
        experimental: '<path d="M9 3h6m-5 0v6L4 19q-1 2 2 2h12q3 0 2-2L14 9V3M7 15h10"/>',
        saves: '<path d="M4 3h13l4 4v14H3V3h1M7 3v6h9V3M7 21v-8h10v8"/>',
        arrow: '<path d="M5 12h14m-5-5 5 5-5 5"/>',
    };
    return `<svg class="ui-icon" viewBox="0 0 24 24" aria-hidden="true">${paths[name] || paths.play}</svg>`;
}
document.querySelectorAll('[data-icon]').forEach(el => { el.innerHTML = icon(el.dataset.icon); });
const PAGE_TITLES = { play: 'Overview', install: 'Installation', settings: 'Settings', controls: 'Controls', textures: 'HD textures',
    benchmark: 'Benchmark', cheats: 'Unlocks & cheats', experimental: 'Experimental', mods: 'Mods', savegames: 'Savegames' };
function settingNote(note) {
    if (!note) return '';
    return note.length > 160 ? `<details class="setting-help"><summary>About this setting</summary><small>${esc(note)}</small></details>` : `<small>${esc(note)}</small>`;
}

function show(name) {
    if (!Object.hasOwn(PAGE_TITLES, name)) name = 'play';
    if(current==='mods'){window.VehicleSkins?.unmount();window.VehicleMods?.unmount();}
    current = name;
    page.onchange = null;
    page.dataset.page = name;
    page.setAttribute('aria-label', PAGE_TITLES[name]);
    page.scrollTop = 0;
    document.querySelectorAll('nav button').forEach(b => {
        b.classList.toggle('on', b.dataset.page === name);
        if (b.dataset.page === name) b.setAttribute('aria-current', 'page'); else b.removeAttribute('aria-current');
    });
    const saving = $('#save-indicator');
    saving.textContent = ['settings', 'controls', 'cheats', 'experimental'].includes(name) ? 'Changes save automatically' : '';
    saving.className = '';
    ({ play: renderPlay, install: renderInstall, settings: renderSettings, controls: renderControls, textures: renderTextures, benchmark: renderBenchmark,
       cheats: renderCheats, experimental: renderExperimental, mods: renderMods, savegames: renderSavegames })[name]();
}
window.show = show;
document.querySelectorAll('nav button').forEach(b => b.addEventListener('click', () => show(b.dataset.page)));

// Vehicle ZIP management; bundled paints and stats remain part of each pack.
async function renderMods() {
    page.innerHTML='<div id="vehicle-mods-root"></div>';
    if(window.VehicleMods?.mount)await window.VehicleMods.mount($('#vehicle-mods-root'),L);
}

// ---- Play
async function renderPlay() {
    const st = await L.call('state');
    if (current !== 'play') return;
    installPresent = st.installed; foot();
    const busy = svc && svc.busy;
    page.innerHTML = `
      <div class="home-heading">
        <span class="status-pill ${st.installed && !busy ? '' : 'wait'}">${st.playing ? 'Game running' : busy ? 'Installing' : st.installed ? 'Ready to play' : 'Setup required'}</span></div>
      <section class="race-hero" aria-label="RiftFoundry">
        <div class="hero-content"><span class="eyebrow">MAKE YOUR OWN WAY</span>
          <h3 class="hero-title">Rift<span>Foundry</span></h3>
          <p class="hero-desc">${st.installed ? 'The island is waiting. Choose your ride and make your own way.' : 'Bring your own game disc. Set up your game here.'}</p>
          <div class="btns">
            <button class="act launch-button" id="play" ${st.installed && !st.playing && !busy ? '' : 'disabled'}>${icon('play')}${st.playing ? 'Playing' : 'Play game'}</button>
            ${st.playing ? '<button class="ghost" id="stop">Stop game</button>' : ''}
            ${st.installed ? '' : '<button class="ghost" id="goinstall">Set up game</button>'}
          </div>
          <div class="msg" id="msg" role="status"></div>
        </div>
        <span class="hero-label">OFF THE BEATEN TRACK</span>
      </section>`;
    $('#play').onclick = async () => { await settingsWrites; const r = await L.call('game:play', 'stable'); if (!r.ok) msg(r.message, 'bad'); };
    if ($('#stop')) $('#stop').onclick = () => L.call('game:stop');
    if ($('#goinstall')) $('#goinstall').onclick = () => show('install');
    game = { running: st.playing };
}
L.on('game', g => { game = g; if (current === 'play') renderPlay(); else if (current === 'savegames') renderSavegames(); });

// ---- Savegames: the game's save on this PC, Import save... (a PS3's save copied to USB, or RPCS3's),
// the backups an import or a restore keeps of the save it replaces
async function renderSavegames() {
    const info = await L.call('saves:info');
    if (current !== 'savegames') return;
    page.innerHTML = '<div class="save-manager" id="saves"></div>';
    drawSaves(info);
}
const KIND = { ps3: 'PS3 console', rpcs3: 'RPCS3', pc: 'PC' };
let saveMsg = null;   // { text, kind } shown under the card until the next action
function when(ms) { return ms ? new Date(ms).toLocaleString() : ''; }
function saveRow(s, extra) {
    const notes = [];
    if (s.region) notes.push(`${s.titleId}${s.suffix || ''} (${s.region})`);
    if (s.kind && s.titleId !== 'BLES00000') notes.push(KIND[s.kind] || s.kind);
    if (s.profileVersion) notes.push(`Profile ${s.profileVersion}`);
    if (s.encrypted) notes.push('Encrypted console save');
    const subtitle = [s.subtitle, s.date ? 'Last saved ' + when(s.date) : ''].filter(Boolean).join(' / ');
    return `<div class="save-entry">
      ${s.icon ? `<img class="saveicon" src="${esc(s.icon)}" alt="">` : `<div class="save-icon-placeholder">${icon('saves')}</div>`}
      <div class="save-copy"><strong>${esc(s.title || s.dirName || 'Game progress')}</strong><small>${esc(subtitle)}</small>
        ${notes.length ? `<details class="save-meta"><summary>Save details</summary><p>${esc(notes.join(' / '))}</p></details>` : ''}
        ${s.problems?.length ? `<small class="status bad">${esc(s.problems.join('; '))}</small>` : ''}</div>
      ${extra ? `<div class="save-entry-action">${extra}</div>` : ''}</div>`;
}
function drawSaves(info) {
    const box = $('#saves');
    if (!box || !info) return;
    const helpOpen = !!$('#save-help-dialog')?.open;
    const busy = info.playing;
    const main = info.current.filter(s => !s.suffix);
    box.innerHTML = `
      <div class="page-heading"><div><p>Your progress and backups, in one place.</p></div><span class="status-pill ${main.length ? '' : 'wait'}">${busy ? 'Game running' : main.length ? 'Save available' : 'No save yet'}</span></div>
      <div class="btns save-toolbar"><button class="act" id="save-import" ${busy ? 'disabled' : ''}>Import save</button><button class="ghost" id="save-folder">Open saves folder</button><button class="ghost small" id="save-help">Import guide</button></div>
      <div class="msg${saveMsg ? ' ' + saveMsg.kind : ''}" id="save-msg" role="status">${esc(saveMsg?.text || '')}</div>
      <section class="card save-current"><h3>Your progress</h3>${main.length ? main.map(s => saveRow(s)).join('') : '<p class="fine save-empty">Start the game to create your first save, or import your existing progress.</p>'}</section>
      ${info.found.length ? `<section class="card save-preview"><div class="save-section-heading"><h3>Import preview</h3><span class="fine">${info.found.length} found</span></div>
        ${info.found.some(s=>s.encrypted) ? `<div class="save-encryption"><span class="fine">Console saves need your own save tool.</span><button class="ghost small" id="save-keys" ${busy ? 'disabled' : ''}>${info.keys ? 'Save tools selected' : 'Choose save tools'}</button></div>` : ''}
        ${info.found.map((s,i)=>saveRow(s,`<button class="ghost small" data-import="${i}" ${busy || s.problems?.length || (s.encrypted&&!info.keys) ? 'disabled' : ''}>Import</button>`)).join('')}
        <p class="fine save-backup-note">Your current save is backed up before it is replaced.</p></section>` : ''}
      ${info.backups.length ? `<details class="card save-backups"><summary><strong>Backups</strong><span>${info.backups.length} available</span></summary><p class="fine">Restore an earlier save. Your current progress is backed up first.</p>
        ${info.backups.map(b=>saveRow(b.save || {title:b.dir},`<small>${esc(new Date(b.at).toLocaleString())}</small><button class="ghost small" data-restore="${esc(b.name)}" ${busy ? 'disabled' : ''}>Restore</button>`)).join('')}</details>` : '<section class="card save-backups"><h3>Backups</h3><p class="fine save-empty">No backups yet. Importing or restoring a save creates one automatically.</p></section>'}
      <dialog class="task-dialog" id="save-help-dialog" aria-labelledby="save-help-title"><div class="dialog-heading"><h3 id="save-help-title">Import your progress</h3><form method="dialog"><button class="ghost small">Close</button></form></div>
        <p class="fine">Choose Import save, then select a save folder or a folder containing several saves. Saves for other games are skipped.</p>
        <div class="save-guide-path"><strong>PS3 console</strong><span>Copy your save to USB: PS3\\SAVEDATA</span></div><div class="save-guide-path"><strong>RPCS3</strong><span>dev_hdd0\\home\\00000001\\savedata</span></div>
        <p class="fine">Any region is supported. Encrypted console saves need your own pfdtool or Bruteforce Save Data folder, with its configuration files. Keys stay on your PC.</p>
        <p class="fine">Review the detected saves and choose Import. The original source is kept, and the save being replaced is backed up automatically.</p></dialog>`;
    $('#save-help').onclick = () => $('#save-help-dialog').showModal();
    if (helpOpen) $('#save-help-dialog').showModal();
    saveMsg = null;
    const after = (r, okText) => {
        if (!r.ok) { if (r.message) saveMsg = { text: r.message, kind: 'bad' }; L.call('saves:info').then(drawSaves); return; }
        if (okText) saveMsg = { text: okText(r), kind: 'good' };
        drawSaves(r);
    };
    $('#save-import').onclick = async () => after(await L.call('saves:scan'),
        r => r.found.length ? `Found ${r.found.length} MotorStorm: Pacific Rift save${r.found.length > 1 ? 's' : ''}.`
                            : 'No MotorStorm: Pacific Rift save in that folder.');
    $('#save-folder').onclick = () => L.call('open', 'saves');
    if ($('#save-keys')) $('#save-keys').onclick = async () => after(await L.call('saves:keys'), () => 'Save tool folder read: encrypted saves can be imported now.');
    box.querySelectorAll('[data-import]').forEach(b => b.onclick = async () => {
        const s = info.found[Number(b.dataset.import)];
        const has = info.current.some(c => c.dirName === s.target);
        if (has && !confirm(`Replace the game's save on this PC with this one (${s.titleId}${s.suffix || ''}, ${when(s.date)})?\n\n` +
                            'The save it replaces is kept as a backup (Backups, Restore).')) return;
        after(await L.call('saves:import', Number(b.dataset.import)),
              r => `Imported as ${r.result.dir}${r.result.converted.length ? ` (${r.result.converted.join('; ')})` : ''}.` +
                   `${r.result.backup ? ' The save it replaced is in Backups.' : ''} Press Play: the game loads it when it starts.`);
    });
    box.querySelectorAll('[data-restore]').forEach(b => b.onclick = async () => {
        if (!confirm('Put this backup back? The save it replaces is kept as a backup too.')) return;
        after(await L.call('saves:restore', b.dataset.restore), r => `Restored ${r.result.dir}.`);
    });
}

// ---- Install: the player's disc, their decrypted EBOOT.elf files, then the build
function statusOf(item, okText, emptyText) {
    if (!item || !item.path) return `<span class="status wait">${esc(emptyText)}</span>`;
    if (item.checking) return '<span class="status wait">Checking...</span>';
    if (item.ok) return `<span class="status ok">${esc(okText(item))}</span>`;
    return `<span class="status bad">${esc(item.error || 'Not usable')}</span>`;
}

let installStep = null;
async function renderInstall() {
    const st = await L.call('state');
    if (current !== 'install') return;
    const detailsOpen = !!$('#install-details')?.open;
    const s = svc || {};
    const busy = !!s.busy;
    const ready = s.disc && s.disc.ok && s.elf100 && s.elf100.ok;
    if (busy) installStep = 'build';
    if (!installStep) installStep = st.installed || ready ? 'build' : s.disc?.ok ? 'program' : 'disc';
    const steps = (s.steps || []).map(x => `<li class="${x.done ? 'done' : x.id === s.stepId ? 'now' : ''}">${esc(x.title)}</li>`).join('');
    const stepButton = (id, number, title, done) => `<button data-install-step="${id}" aria-pressed="${installStep === id}" class="${installStep === id ? 'selected' : ''} ${done ? 'complete' : ''}" ${busy && id !== 'build' ? 'disabled' : ''}><span>${done ? '&#10003;' : number}</span>${title}</button>`;
    page.innerHTML = `
      <div class="install-layout">
        <div class="page-heading"><div><p>Set up the game from your own disc.</p></div>
          <span class="status-pill ${st.installed && !busy ? '' : 'wait'}">${busy ? 'Installing' : st.installed ? 'Installed' : 'Setup required'}</span></div>
        <div class="install-stepper" role="group" aria-label="Installation steps">
          ${stepButton('disc', '01', 'Game disc', s.disc?.ok)}
          ${stepButton('program', '02', 'Program file', s.elf100?.ok)}
          ${stepButton('build', '03', 'Build & install', st.installed)}
        </div>
        <div class="card install-card">
          <section class="install-pane" ${installStep === 'disc' ? '' : 'hidden'}>
            <h3>Your game disc</h3><p class="fine">Choose a disc image or an extracted folder containing PS3_GAME.</p>
            <div class="file-choice"><span class="file-label">SOURCE</span><div>${statusOf(s.disc, d => `${d.title || 'MotorStorm: Pacific Rift'} (${d.titleId})`, 'No disc selected')}
              <div class="path" title="${esc(s.disc?.path)}">${esc(s.disc?.path || 'Select a disc below')}</div></div></div>
            <div class="btns"><button class="ghost" id="pick-iso" ${busy ? 'disabled' : ''}>Choose ISO</button><button class="ghost" id="pick-folder" ${busy ? 'disabled' : ''}>Choose folder</button>
              <button class="act next-step" data-install-step="program" ${busy || !s.disc?.ok ? 'disabled' : ''}>Next: Program file</button></div>
          </section>
          <section class="install-pane" ${installStep === 'program' ? '' : 'hidden'}>
            <h3>Disc program <span class="fine">1.00</span></h3>
            <p class="fine">Choose your decrypted EBOOT.elf, or decrypt a copy from your disc with RPCS3.</p>
            <div class="file-choice"><span class="file-label">EBOOT.ELF</span><div>${statusOf(s.elf100, () => 'Verified program file', 'No program file selected')}
              <div class="path" title="${esc(s.elf100?.path)}">${esc(s.elf100?.path || 'Your original files stay in place')}</div></div></div>
            <div class="btns"><button class="ghost" id="pick-elf100" ${busy ? 'disabled' : ''}>Choose EBOOT.elf</button>
              <button class="ghost" id="auto-elf100" ${busy || !s.disc?.ok ? 'disabled' : ''}>Decrypt automatically</button>
              <button class="act next-step" data-install-step="build" ${busy || !ready ? 'disabled' : ''}>Next: Install</button></div>
          </section>
          <section class="install-pane" ${installStep === 'build' ? '' : 'hidden'}>
            <h3>${busy ? 'Building your game' : st.installed ? 'Your game is installed' : 'Ready to build'}</h3>
            <p class="fine install-plan" title="${esc(s.plan)}">${st.installed && !busy ? 'Your installation is ready to play. Rebuild here when needed.' : esc(s.plan || 'The first build takes 30 to 90 minutes. Progress appears here.')}</p>
            <label class="check"><input type="checkbox" id="agree" ${s.agreed ? 'checked' : ''} ${busy ? 'disabled' : ''}>
              <span>I accept the <a href="#" id="lic">Microsoft C++ libraries and Windows SDK license terms</a>.</span></label>
            <div id="prog" ${busy || progress ? '' : 'hidden'}>
              <div id="step" class="status">${esc(progress?.step || 'Preparing')}</div>
              <div class="bar ${progress && progress.fraction >= 0 ? '' : 'indet'}"><div id="fill" style="width:${progress && progress.fraction >= 0 ? Math.round(progress.fraction * 100) : 0}%"></div></div>
              <div id="detail" class="fine">${esc(progress?.detail || '')}</div>
            </div>
            <div class="msg" id="msg" role="status"></div>
            <div class="btns"><button class="act" id="install" ${busy || !ready || game.running ? 'disabled' : ''}>${st.installed ? 'Rebuild game' : resumable(s) ? 'Resume install' : 'Install game'}</button>
              <button class="ghost" id="stop" ${busy ? '' : 'hidden'}>Stop installation</button></div>
          </section>
        </div>
        <div class="page-footer"><span>Original files stay on your PC.</span><button class="ghost small" id="install-details-open">Details & advanced</button></div>
      </div>
      <dialog class="task-dialog" id="install-details" aria-labelledby="install-details-title">
        <div class="dialog-heading"><h3 id="install-details-title">Installation details</h3><form method="dialog"><button class="ghost small">Close</button></form></div>
        <p class="fine">The launcher verifies your files, downloads the build tools and translates the original program. Nothing from your disc is uploaded.</p>
        <ul class="steps">${steps}</ul><pre class="log" id="log">${esc(logLines.slice(-300).join('\n'))}</pre>
        <div class="btns"><button class="ghost small" id="clean" ${busy ? 'disabled' : ''}>Start over</button>
          ${st.dev ? '<button class="ghost small" id="devinstall">Install from a built folder</button>' : ''}</div>
        <p class="fine">Start over removes translated code and build output. Your source files, tools, settings and textures are kept.</p>
      </dialog>`;
    const logEl = $('#log');
    logEl.scrollTop = logEl.scrollHeight;
    page.querySelectorAll('[data-install-step]').forEach(button => button.onclick = () => {
        installStep = button.dataset.installStep; renderInstall();
    });
    $('#install-details-open').onclick = () => { $('#install-details').showModal(); logEl.scrollTop = logEl.scrollHeight; };
    if (detailsOpen) $('#install-details').showModal();
    const pick = async (kind, key) => {
        const p = await L.call('pick', kind);
        if (p) L.command({ cmd: 'set', [key]: p });
    };
    $('#pick-iso').onclick = () => pick('iso', 'disc');
    $('#pick-folder').onclick = () => pick('folder', 'disc');
    $('#pick-elf100').onclick = () => pick('elf', 'elf100');
    $('#auto-elf100').onclick = () => {
        // nothing is downloaded before the player says yes here (the service also refuses without confirmed: true)
        if (!confirm('Decrypt automatically?\n\nThis downloads RPCS3, a third-party open-source PS3 emulator (GPL-2.0), ' +
                     'from its official source (github.com/RPCS3/rpcs3-binaries-win, about 40 MB). It is used only to decrypt ' +
                     'the EBOOT.BIN of your own disc (a copy; your disc files are not changed), and it is deleted afterwards ' +
                     'with everything it created. The result is checked by its SHA-256 and kept only if it is the right file.')) return;
        progress = { step: 'Starting', fraction: -1 };
        L.command({ cmd: 'autodecrypt', which: 100, confirmed: true });
    };
    $('#lic').onclick = e => { e.preventDefault(); window.open('https://visualstudio.microsoft.com/license-terms/'); };
    $('#agree').onchange = e => L.command({ cmd: 'set', agreed: e.target.checked });
    $('#install').onclick = () => {
        if (!$('#agree').checked) { msg('Accept the license terms first: the build needs Microsoft\'s C++ libraries.', 'bad'); return; }
        progress = { step: 'Starting', fraction: -1 };
        L.command({ cmd: 'install', agreed: true });
    };
    $('#stop').onclick = () => L.command({ cmd: 'cancel' });
    $('#clean').onclick = () => { if (confirm('Remove the build and the translated code? The tools, your game files and your EBOOT.elf files stay.')) L.command({ cmd: 'clean', what: 'build' }); };
    if ($('#devinstall')) $('#devinstall').onclick = async () => {
        const r = await L.call('dev:install');
        msg(r.ok ? `Installed (${r.copied.length} files).` : r.message, r.ok ? 'good' : 'bad');
    };
    if (s.message) msg(s.message, s.ok === false ? 'bad' : 'good');
}

// ---- the service's events
let redraw = null;
L.on('svc', ev => {
    if (ev.ev === 'state') {
        svc = ev;
        if (!ev.busy && !ev.keepProgress) progress = null;
        if (current === 'install' || current === 'play') { clearTimeout(redraw); redraw = setTimeout(() => show(current), 50); }
        foot();
    } else if (ev.ev === 'step') {
        progress = ev;
        if (current === 'install' && $('#prog')) {
            $('#prog').hidden = false;
            $('#step').textContent = ev.step || '';
            $('#detail').textContent = ev.detail || '';
            const bar = $('#fill').parentElement;
            bar.classList.toggle('indet', !(ev.fraction >= 0));
            $('#fill').style.width = ev.fraction >= 0 ? Math.round(ev.fraction * 100) + '%' : '0';
        }
    } else if (ev.ev === 'log' || ev.ev === 'error' || ev.ev === 'done') {
        const line = ev.ev === 'log' ? ev.line : ev.message;
        if (line == null) return;
        logLines.push(line);
        if (logLines.length > 5000) logLines.splice(0, 1000);
        const el = $('#log');
        if (el && current === 'install') {
            // (painted from logLines, once a frame)
            scheduleLogPaint();

        }
        if (ev.ev !== 'log' && current === 'install') msg(ev.message, ev.ev === 'error' || ev.ok === false ? 'bad' : 'good');
    }
});
function foot() {
    const f = $('#nav-foot');
    if (!f) return;
    if (svc?.built) installPresent = true;
    const ready = installPresent && !svc?.busy;
    f.textContent = '';
    f.classList.toggle('is-ready', ready);
    f.title = f.ariaLabel = ready ? 'Ready to play' : svc?.busy ? 'Installing' : 'Game not installed';
}

// ---- Settings
const NOTES = {
    fov: '50?150% of the original camera projection. Higher shows more; 100% preserves the original view and camera zoom effects. Change live in game under PC Settings ? More Settings',
    cockpitmotion: 'Head inertia under acceleration, braking, cornering and bumps. Natural is the default; choose Subtle or Off for a steadier view. Enhanced cockpit only. Restart required',
    nature: 'World-fixed clustered grass up to 500 m, wind, rock-base gravel and moving clouds. Enhanced and Cartoon; restart required. Early track coverage',
    headlights: 'Initial headlight state. Press H to toggle while driving; rebind Headlights in Controls. Beams are visible in fog. Enhanced only',
    ruts: 'Visual tessellation and deeper sand/mud tracks; original handling. High is recommended, Ultra costs more. Requires Enhanced and a game restart',
    weatherfog: 'Volumetric fog preview. Choose race weather in Free Play or the multiplayer host menu',
    snowgeometry: 'Adds a deformable snow layer when Snow weather is selected. Requires Enhanced weather and a game restart',
    tireflex: 'Visual tire contact patches, sidewall bulge and landing flex. Stock and installed custom vehicles; Enhanced only, restart required',
    terrainmacro: 'Broad world-fixed terrain colour patches reduce repeating textures without changing geometry. Enhanced only; restart required',
    giquality: 'Indirect light from visible surfaces. High improves colour bounce and edge filtering; higher GPU cost. Screen-space only; Enhanced, restart required',
    terrainblend: 'Height, slope and broad terrain variation blend supported ground layers, with subtle surface roughness variation. Enhanced only; restart required',
  cloudshadows: 'Moving shadows from the Enhanced cloud layer, with reduced sun scattering in fog. Restart required',
  puddles: 'Rain gradually fills world-fixed terrain basins and ruts; puddles drain after rain. Enhanced only; restart required',
    nohud: 'Takes effect when the race HUD reloads',
    resolution: 'The internal resolution the game is drawn at', dynres: 'Off keeps the resolution steady (the game\'s own drops are suppressed)',
    framerate: '30 FPS is the original speed and the default; above 30 is experimental (camera, shadow and vehicle glitches)', lighting: 'Fidelity. Original is the gameâ€™s own look; Enhanced (experimental) adds new lighting, world-fixed shadows, AO and tone mapping', vsync: 'Off is tear-free and keeps 60 FPS steady', fsrmode: 'FSR 3.1 is sharper (temporal); FSR 1 is the safest',
    shadows: 'Off skips the gameâ€™s own shadows for slower machines. Reflections are not changed. Shown with Fidelity Original only',
    hdr: 'Needs an HDR display', framegen: 'Twice the frames shown (30 to 60); the real frame shows about 17 ms later at 30 FPS. Needs Upscaler FSR 3.1 with a quality on and HDR off. Light is cheap with more ghosting; On is AMD FSR 3.1 frame generation. Best with V-Sync Off on a VRR display; with V-Sync On keep twice the frame rate within the refresh rate', aniso: 'Sharper textures at an angle',
    prompts: 'Keyboard keys or controller buttons in prompts. Auto follows the connected controller or wheel.',
    wheelmode: 'Auto uses Thrustmaster and Logitech wheels; a gamepad keeps working', wheelrange: 'Wheel rotation, lock to lock, that gives full steering',
    wheelpedals: 'Combined: throttle and brake share one axis', wheelpedaldir: 'Auto reads the released pedals at start',
    wheelffb: 'Off by default. Centering spring and the game\'s rumble only; takes the wheel exclusively',
    lod: 'Lowest and Low draw scenery and trees a shorter way out (more pop-in), faster on small GPUs and CPUs',
    shadowq: 'Size and softness of the sun shadow map. Low: hard edges and no stored layer (288 MB less video memory)',
    texq: 'Half or Quarter: blurrier game textures and much less video memory. The HD texture pack is not changed',
    fxdensity: 'Fewer of the game\'s own particles (smoke, dust, spray). Minimal: no dust or mud from the wheels',
    oppdetail: 'Simpler models for the other cars and wrecks sooner (the game\'s own split-screen values)',
    drsfloor: 'How low the game\'s dynamic resolution may go when the frame rate falls. Only with Dynamic resolution On',
    debris: 'Off: no loose parts fly off wrecks, less physics work. Changes the gameplay feel (no debris to hit)',
    boostblur: 'The game\'s radial blur while boosting (motion blur is the Graphics setting)',
};
const GP = window.GraphicsPresets;
let settingsTab = 'general', controlsTab = 'keyboard', settingsRender = 0, controlsRender = 0;
const SETTINGS_TABS = [['general','General'],['updates','Launcher updates'],['multiplayer','Multiplayer'],['performance','Performance'],['display','Display'],['graphics','Graphics']];
const LABELS = {nature:'Nature & vegetation',tireflex:'Tire flex',terrainmacro:'Terrain material variation',puddles:'Dynamic puddles',cloudshadows:'Cloud shadows',giquality:'Global illumination',terrainblend:'Terrain blending',volfog:'Volumetric fog',weatherfog:'Weather fog preview',weather:'Weather effects',snowgeometry:'Snow geometry',rainpreview:'Rain preview',detailnormals:'Detail normal maps',ruts:'Terrain deformation',particles:'Extra particles',fxquality:'Effects quality',headlights:'Headlights at startup',cockpitmotion:'Cockpit movement',lod:'Draw distance',texq:'Texture resolution',framerate:'Frame limit',dynres:'Dynamic resolution',threadplace:'CPU thread placement',audiothread:'Separate audio thread'};
function subtabBar(kind,tabs,active) {
    return `<div class="subtabs" role="tablist" aria-label="${kind==='settings'?'Settings categories':'Control devices'}">${tabs.map(([id,label])=>`<button role="tab" id="${kind}-tab-${id}" data-${kind}-tab="${id}" aria-controls="${kind}-panel" aria-selected="${active===id}" tabindex="${active===id?'0':'-1'}">${esc(label)}</button>`).join('')}</div>`;
}
function bindSubtabs(kind,tabs,choose) {
    const buttons=[...page.querySelectorAll(`[data-${kind}-tab]`)];
    buttons.forEach((button,index)=>{
        button.onclick=()=>choose(button.dataset[kind+'Tab']);
        button.onkeydown=async event=>{
            let next;
            if(event.key==='ArrowRight')next=(index+1)%tabs.length;
            else if(event.key==='ArrowLeft')next=(index+tabs.length-1)%tabs.length;
            else if(event.key==='Home')next=0;
            else if(event.key==='End')next=tabs.length-1;
            else return;
            event.preventDefault();await choose(tabs[next][0]);page.querySelector(`[data-${kind}-tab="${tabs[next][0]}"]`)?.focus();
        };
    });
}
function settingSelect(s,item) {
    if(!item)return '';
    const note=[NOTES[item.key],s.missing[item.key]?`Not on this PC yet: ${s.missing[item.key]}`:''].filter(Boolean).join('. ');
    return `<div class="row"><div class="setting-copy"><label for="setting-${item.key}">${esc(LABELS[item.key]||item.label)}</label>${settingNote(note)}</div><select id="setting-${item.key}" data-key="${item.key}">${item.choices.map(value=>`<option value="${esc(value)}" ${s.values[item.key]===value?'selected':''}>${esc(value)}</option>`).join('')}</select></div>`;
}
function settingCard(s,title,keys) { return `<section class="card option-card"><h3>${title}</h3>${keys.map(key=>settingSelect(s,s.schema.find(item=>item.key===key))).join('')}</section>`; }
function graphicsPanel(s) {
    const look=GP.look(s.values),preset=s.graphicsPreset||'Custom';
    const looks=[['Original','Classic presentation'],['Enhanced','Modern lighting and effects'],['Cartoon','Cel shading and bold outlines']];
    const general=new Set(['prompts','nohud','lighting','visualstyle']);
    const enhanced=new Set(['nature','cockpitmotion','tireflex','terrainmacro','puddles','cloudshadows','giquality','terrainblend','volfog','headlights','weatherfog','weather','snowgeometry','rainpreview','detailnormals','ruts','fxquality','particles']);
    const advanced=s.schema.filter(item=>(item.group==='Graphics'&&!general.has(item.key)||GP.keys.includes(item.key)&&item.group==='Performance') && (item.key!=='shadows'||look==='Original') && (look!=='Original'||!enhanced.has(item.key)));
    return `<fieldset class="look-picker"><legend>Look</legend><div class="look-cards">${looks.map(([name,description])=>`<label class="look-card"><input type="radio" name="graphics-look" data-look value="${name}" ${look===name?'checked':''}><span class="look-swatch look-${name.toLowerCase()}" aria-hidden="true"><i></i></span><span><strong>${name}</strong><small>${description}</small></span></label>`).join('')}</div></fieldset>
      <fieldset class="quality-picker"><legend>Quality preset</legend><div class="preset-cards">${GP.names.map((name,index)=>`<label class="preset-card"><input type="radio" name="graphics-quality" data-preset value="${name}" ${preset===name?'checked':''}><span class="quality-symbol" aria-hidden="true">${name==='Custom'?icon('settings'):[1,2,3,4].map(level=>`<i class="${level<=index+1?'filled':''}" style="height:${6+level*4}px"></i>`).join('')}</span><strong>${name}</strong><small>${GP.descriptions[name]}</small></label>`).join('')}</div></fieldset>
      <p class="fine preset-note">Quality presets keep your chosen look. Installed texture packs are used when available.</p>
      ${preset==='Custom'?`<section class="card option-card" id="advanced-graphics"><h3>Advanced graphics</h3><div class="advanced-options">${advanced.map(item=>settingSelect(s,item)).join('')}</div></section>`:''}`;
}
async function renderSettings() {
    const revision=++settingsRender;
    await settingsWrites;
    const s=await L.call('settings:load'),state=await L.call('state');
    if(current!=='settings'||revision!==settingsRender)return;
    game={running:state.playing};
    let body='';
    if(settingsTab==='general')body=settingCard(s,'Startup & interface',['skipintro','prompts','nohud']);
    else if(settingsTab==='display')body=`<div class="option-columns">${settingCard(s,'Display',['display','resolution','vsync','hdr','screens','fov'])}${settingCard(s,'Upscaling',['fsrmode','fsr'])}</div>`;
    else if(settingsTab==='performance')body=`<div class="option-columns">${settingCard(s,'Frame pacing',['framerate','dynres','drsfloor','framegen'])}${settingCard(s,'CPU & simulation',['audiothread','threadplace','debris'])}</div>`;
    else if(settingsTab==='graphics')body=graphicsPanel(s);
    else if(settingsTab==='updates')body='<section class="card option-card" id="updates"></section>';
    else if(settingsTab==='multiplayer')body=`<section class="card option-card"><h3>Player identity</h3><div class="row"><div class="setting-copy"><label for="player-name">Player name</label><small>Your name in multiplayer. Use 3-16 letters, numbers, - or _, starting with a letter.</small></div><input type="text" id="player-name" maxlength="16" spellcheck="false" placeholder="Sparkplug" value="${esc(s.playerName||'')}"></div><div class="msg ${s.playerNameError?'bad':''}" id="player-msg">${esc(s.playerNameError||'')}</div></section>`;
    page.innerHTML=`<div class="options-page"><div class="page-heading"><div><p>${game.running?'Close the game to change settings.':'Changes save automatically and apply on the next launch.'}</p></div></div>${subtabBar('settings',SETTINGS_TABS,settingsTab)}<div id="settings-panel" role="tabpanel" aria-labelledby="settings-tab-${settingsTab}"><fieldset class="options-fields" ${game.running&&settingsTab!=='updates'?'disabled':''}>${body}</fieldset></div><div class="msg" id="msg" role="status"></div></div>`;
    bindSubtabs('settings',SETTINGS_TABS,async tab=>{settingsTab=tab;await renderSettings()});
    if(settingsTab==='multiplayer'){
        const name=$('#player-name');let timer;
        const saveName=()=>{clearTimeout(timer);const value=name.value.trim();if(!value||/^[A-Za-z][A-Za-z0-9_-]{2,15}$/.test(value))saveSettings({playerName:value})};
        name.oninput=()=>{clearTimeout(timer);const value=name.value.trim(),bad=value&&!/^[A-Za-z][A-Za-z0-9_-]{2,15}$/.test(value),note=$('#player-msg');note.className='msg'+(bad?' bad':'');note.textContent=bad?'Use 3-16 letters, numbers, - or _, starting with a letter.':'';if(!bad)timer=setTimeout(saveName,500)};name.onchange=saveName;
    }
    page.onchange=async event=>{
        const el=event.target;
        if(el.matches('[data-look]')){const result=await saveSettings({values:GP.lookValues(el.value)});if(result?.ok&&current==='settings')renderSettings()}
        else if(el.matches('[data-preset]')){const result=await saveSettings({graphicsPreset:el.value});if(result?.ok&&current==='settings')renderSettings()}
        else if(el.matches('select[data-key]'))saveSettings({values:{[el.dataset.key]:el.value}});
    };
    if(settingsTab==='updates')drawUpdates(await L.call('update:info'));
}

// Serialize writes so rapid edits and navigation cannot overwrite a newer setting.
let settingsWrites = Promise.resolve();
function queueSave(channel, patch) {
    const status = $('#save-indicator');
    status.textContent = 'Savingâ€¦'; status.className = '';
    settingsWrites = settingsWrites.catch(() => {}).then(async () => {
        try {
            const result = await L.call(channel, patch);
            msg(result.ok ? 'Saved. Changes apply when the game next starts.' : result.message, result.ok ? 'good' : 'bad');
            status.textContent = result.ok ? 'All changes saved' : 'Could not save';
            status.className = result.ok ? 'good' : 'bad';
            return result;
        } catch (err) { msg('Could not save: ' + err.message, 'bad'); status.textContent = 'Could not save'; status.className = 'bad'; return {ok:false,message:err.message}; }
    });
    return settingsWrites;
}
function saveSettings(patch) { return queueSave('settings:save', patch); }

async function renderControls() {
    const revision=++controlsRender;
    await settingsWrites;
    const s=await L.call('settings:load'),state=await L.call('state');
    if(current!=='controls'||revision!==controlsRender)return;
    game={running:state.playing};
    const labels={accelerate:'Accelerate',brake:'Brake / reverse',steerleft:'Steer left',steerright:'Steer right',handbrake:'Handbrake',cross:'Cross / confirm',square:'Square / paint',triangle:'Triangle / camera',circle:'Circle / back',l1:'L1',r1:'R1',start:'Pause',select:'Reset to track'};
    const keyRow=([action,,label])=>`<div class="row"><label for="binding-${action}">${esc(label||labels[action]||action)}</label><input type="text" id="binding-${action}" data-action="${action}" value="${esc(s.keys[action])}" spellcheck="false" autocomplete="off"></div>`;
    const driving=new Set(['accelerate','brake','steerleft','steerright','handbrake','wipers','headlights']);
    const tabs=[['keyboard','Keyboard'],['wheel','Wheel']];
    const body=controlsTab==='keyboard'?`<details class="control-help"><summary>Supported keys</summary><p class="fine">Enter one or two keys, such as W, 2. Supports letters, digits, F1-F24, Num0-Num9, Space, Enter, Ctrl, Shift and arrows. Esc, Alt and mouse buttons cannot be bound.</p></details><div class="option-columns"><section class="card option-card"><h3>Driving</h3>${s.actions.filter(([key])=>driving.has(key)).map(keyRow).join('')}</section><section class="card option-card"><h3>Menus & actions</h3>${s.actions.filter(([key])=>!driving.has(key)).map(keyRow).join('')}</section></div>`:`<div class="option-columns">${settingCard(s,'Steering',['wheelmode','wheelrange','wheeldeadzone','wheelcurve'])}${settingCard(s,'Pedals & force feedback',['wheelpedals','wheelpedaldir','wheelffb','wheelffbstrength'])}</div><details class="control-help"><summary>Advanced wheel calibration</summary><p class="fine">Auto uses the supported Thrustmaster and Logitech profiles. Advanced axes, pedal calibration and button mapping use wheel.* entries in settings.ini. The wheel_probe tool can measure calibration values.</p></details>`;
    page.innerHTML=`<div class="options-page"><div class="page-heading"><div><p>${game.running?'Close the game to change controls.':'Configure your keyboard or racing wheel. Changes save automatically.'}</p></div></div>${subtabBar('controls',tabs,controlsTab)}<div id="controls-panel" role="tabpanel" aria-labelledby="controls-tab-${controlsTab}"><fieldset class="options-fields" ${game.running?'disabled':''}>${body}</fieldset></div><div class="msg" id="msg" role="status"></div></div>`;
    bindSubtabs('controls',tabs,async tab=>{controlsTab=tab;await renderControls()});
    page.onchange=event=>{const el=event.target;if(el.matches('select[data-key]'))saveSettings({values:{[el.dataset.key]:el.value}});else if(el.matches('input[data-action]'))saveSettings({keys:{[el.dataset.action]:el.value}})};
}

// ---- Public launcher releases, checked only on request.
let updateShown = null;   // the last check's result, for this card and the nav note
function updateText(r) { return r && r.status && r.status !== 'off' ? r.message || '' : ''; }
function noteUpdate(r) {
    updateShown = r;
    const n = $('#nav-update');
    if (!n) return;
    n.textContent = r && r.status === 'available' ? `Update ${r.update.version}` : r && r.status === 'bad-token' ? 'Update check: token problem' : r && r.status === 'no-token' ? 'Update check: no token' : '';
    n.onclick = () => { settingsTab='updates'; show('settings'); };
}
function drawUpdates(info) {
    const el = $('#updates');
    if (!el) return;
    const last = updateShown || info.last;
    const kind = last?.status === 'available' ? 'good' : last?.status === 'error' ? 'bad' : '';
    el.innerHTML = `<div class="update-version"><span class="fine">Installed version</span><strong style="display:block;font-size:26px;margin-top:6px">${esc(info.version)}</strong></div>
      <p class="fine">Get the latest public release of RiftFoundry.</p>
      <div class="btns"><button class="act" id="upd-check">Check for updates</button>${last?.status === 'available' ? '<button class="ghost" id="upd-open">Open release page</button>' : ''}</div>
      <div class="msg ${kind}" id="upd-msg" role="status">${esc(updateText(last))}</div>`;
    $('#upd-check').onclick = async () => {
        $('#upd-msg').textContent = 'Checking...'; $('#upd-check').disabled = true;
        noteUpdate(await L.call('update:check', false));
        if (current === 'settings') drawUpdates(await L.call('update:info'));
    };
    if ($('#upd-open')) $('#upd-open').onclick = async () => { const result = await L.call('update:open'); if (!result.ok) { $('#upd-msg').textContent = result.message; $('#upd-msg').className = 'msg bad'; } };
}

// ---- Cheats: switches saved to settings.ini like the Settings page (the game must be closed; it reads them at start)
const CHEAT_NOTES = {
    unlockvehicles: 'Every vehicle class, every vehicle and every rider counts as unlocked, through the unlock-all switch built into the game.',
    unlocktracks: 'Every ticket counts as unlocked (the Festival events), through the unlock-all switch built into the game. Whether the Free Play and Time Trial lists also open fully has not been checked yet.',
};
async function renderCheats() {
    await settingsWrites;
    const s = await L.call('settings:load');
    game = { running: (await L.call('state')).playing };   // fresh: a stale flag kept Save greyed out after the game closed
    const rows = s.schema.filter(x => x.group === 'Cheats');
    const sw = item => `
        <label class="check"><input type="checkbox" data-cheat="${item.key}" ${s.values[item.key] === 'On' ? 'checked' : ''}>
          <span><b>${esc(item.label)}</b><br>${esc(CHEAT_NOTES[item.key] || '')}</span></label>`;
    page.innerHTML = `

      <p class="lead">Changes what this copy of the game treats as unlocked. Off is the normal game. These switches never
      change your progress or your saves: while one is on, the game's unlock checks answer "unlocked"; turn it off and the
      next start is the normal game again.</p>
      <div class="card">
        ${rows.map(sw).join('')}
        <p class="fine">Takes effect when the game next starts. Not tested in the game yet.</p>
        ${game.running ? '<p class="fine">The game is running: close it to change these.</p>' : ''}
        <div class="msg" id="msg"></div>
      </div>`;
    page.querySelectorAll('input[data-cheat]').forEach(el => {
        el.disabled = game.running;
        el.onchange = () => saveSettings({ values: { [el.dataset.cheat]: el.checked ? 'On' : 'Off' } });
    });
}

// ---- Experimental (Private channel only): switches for runtime options not yet proven in races; each is a line in
// motorstorm.cfg that the game reads at start. Off is the normal game.
async function syncExperimentalTab(info) {
    info = info || await L.call('update:info');
    const b = $('#nav-experimental');
    if (b) b.hidden = info.channel !== 'private';
    if (info.channel !== 'private' && current === 'experimental') show('settings');
}
async function renderExperimental() {
    await settingsWrites;
    const r = await L.call('experimental:load');
    game = { running: (await L.call('state')).playing };
    page.innerHTML = `

      <p class="lead">Options that are built into the game but not yet proven in races, for testing on the Private channel.
      All are off by default; off is the normal game. They take effect when the game next starts.</p>
      <div class="card">
        ${r.items.map(i => `<label class="check"><input type="checkbox" data-exp="${esc(i.key)}" ${i.on ? 'checked' : ''}>
          <span><b>${esc(i.label)}</b><br>${esc(i.note)}</span></label>`).join('')}
        ${game.running ? '<p class="fine">The game is running: close it to change these.</p>' : ''}
        <div class="msg" id="msg"></div>
      </div>`;
    page.querySelectorAll('input[data-exp]').forEach(el => {
        el.disabled = game.running;
        el.onchange = () => queueSave('experimental:save', { [el.dataset.exp]: el.checked });
    });
}

// ---- HD textures
async function renderTextures() {
    const t = await L.call('textures:info');
    if (current !== 'textures') return;
    const detailsOpen = !!$('#texture-details')?.open;
    if (t.packOpts) packChoice = { ...t.packOpts };
    const busy = t.making || t.collecting || t.collectingAll;
    page.innerHTML = `
      <div class="texture-layout">
        <div class="page-heading"><div><p>Collect your textures, then build a sharper pack.</p></div>
          <span class="status-pill ${busy ? 'wait' : ''}">${busy ? 'Working' : 'Ready'}</span></div>
        <div class="texture-grid">
          <section class="card texture-card">
            <h3><span class="num">01</span>Collect textures</h3>
            <div class="texture-total" id="dumped">${Number(t.dumped).toLocaleString()}<small>textures collected</small></div>
            <p class="fine">Extract the game archive in about a minute. No race required.</p>
            <div class="msg" id="msg" role="status"></div>
            <div class="texture-collect-actions"><button class="act" id="collectall" ${t.playing || t.collecting || t.collectingAll ? 'disabled' : ''}>${t.collectingAll ? 'Collecting...' : 'Collect all textures'}</button>
              <button class="ghost" id="collect" ${t.playing || t.collecting ? 'disabled' : ''}>${t.collecting ? 'Collecting while playing...' : 'Collect while playing'}</button>
              <span class="fine">Use play capture for runtime textures.</span></div>
          </section>
          <section class="card texture-card">
            <h3><span class="num">02</span>Build HD pack</h3>
            <div class="texture-total">${Number(t.pack).toLocaleString()}<small>HD textures ready</small></div>
            <div class="texture-option"><label for="scale">Resolution</label><select id="scale"><option value="2"${packChoice.scale === 4 ? '' : ' selected'}>2x (recommended)</option><option value="4"${packChoice.scale === 4 ? ' selected' : ''}>4x</option></select></div>
            <div class="texture-option"><label for="pbr">Material maps</label><select id="pbr"><option value="0">Off</option><option value="1"${packChoice.pbr ? ' selected' : ''}>Normal + roughness</option></select></div>
            <div class="texture-progress"><div class="stat" id="tprog" role="status">${busy ? esc(tprog || 'Working...') : 'Finished textures are kept when you stop.'}</div>
              <progress id="tbar" max="100" value="${tpct}" style="width:100%;${busy ? '' : 'display:none'}"></progress></div>
            <div class="btns"><button class="act" id="pack" ${t.making ? 'disabled' : ''}>${t.making ? 'Building...' : 'Build HD pack'}</button><button class="ghost" id="stop" ${busy ? '' : 'disabled'}>Stop</button></div>
          </section>
        </div>
        <div class="page-footer"><span>Made from your own game. Keep the pack private.</span><button class="ghost small" id="texture-details-open">Details & files</button></div>
      </div>
      <dialog class="task-dialog" id="texture-details" aria-labelledby="texture-details-title">
        <div class="dialog-heading"><h3 id="texture-details-title">Texture details</h3><form method="dialog"><button class="ghost small">Close</button></form></div>
        <p class="fine">Real-ESRGAN sharpens the collected textures. First use downloads about 65 MB of tools, plus Python if needed; later runs work offline.</p>
        <p class="fine">2x uses less memory and is faster. 4x is best for smaller sets. Material maps add normal and roughness textures. A full pack can take many hours; you can stop and resume.</p>
        <div class="path">${esc(t.folder)}</div><button class="ghost small" id="tfolder">Open texture folder</button>
        <pre class="log" id="tlog">${esc(tlogLines.join('\n'))}</pre>
      </dialog>`;
    $('#texture-details-open').onclick = () => { $('#texture-details').showModal(); const log = $('#tlog'); log.scrollTop = log.scrollHeight; };
    if (detailsOpen) $('#texture-details').showModal();
    $('#collectall').onclick = async () => {
        tlogLines.length = 0;
        const r = await L.call('textures:collectall');
        if (!r.ok) msg(r.message, 'bad'); else renderTextures();
    };
    $('#collect').onclick = async () => {
        const r = await L.call('textures:collect');
        if (!r.ok) msg(r.message, 'bad'); else renderTextures();
    };
    $('#scale').onchange = () => { packChoice.scale = Number($('#scale').value); };
    $('#pbr').onchange = () => { packChoice.pbr = $('#pbr').value === '1'; };
    $('#pack').onclick = async () => {
        tlogLines.length = 0;
        $('#tlog').textContent = '';
        packChoice = { scale: Number($('#scale').value), pbr: $('#pbr').value === '1' };
        const r = await L.call('textures:pack', packChoice);
        if (!r.ok) msg(r.message, 'bad'); else renderTextures();
    };
    $('#stop').onclick = () => L.call('textures:stop');
    $('#tfolder').onclick = () => L.call('open', 'textures');
}
let packChoice = { scale: 2, pbr: false };   // the pack's Size / PBR choice: the page redraws when a job starts or ends
const tlogLines = [];   // the texture jobs' output, kept so the totals stay on screen after the page redraws
let tprog = '', tpct = 0;   // the HD pack's progress line and percent (texpack.py prints "PROGRESS n/total ...")
L.on('pack', p => {
    const m = p.line && /^PROGRESS (\d+)\/(\d+)\s*(.*)$/.exec(p.line);
    if (m) {
        tpct = m[2] > 0 ? Math.round(100 * m[1] / m[2]) : 0;
        tprog = `${m[1]} of ${m[2]} textures (${tpct}%) ${m[3]}`;
        if ($('#tprog')) $('#tprog').textContent = tprog;
        if ($('#tbar')) { $('#tbar').value = tpct; $('#tbar').style.display = ''; }
        return;
    }
    if (p.done) { tprog = ''; tpct = 0; }
    if (p.line) { tlogLines.push(p.line); if (tlogLines.length > 400) tlogLines.splice(0, 100); }
    const log = $('#tlog');
    if (p.line && log) { log.textContent += p.line + '\n'; log.scrollTop = log.scrollHeight; }
    if (p.done && current === 'textures') renderTextures();
});

// ---- Benchmark: the game runs it with the player's settings, measures it itself, quits, and this page shows its result
const BENCH_ABOUT = {
    fly: 'The game\'s own benchmark on two maps, one after the other: a camera flight over Happy Jungle, then one over the lava ' +
         'track Wildfire, no cars. The game starts once for each map. Only the flights are measured; the still views the game ' +
         'shows after them are not. A few minutes in all.',
    race: 'A 16-car race on Kanaloa Bay. The game\'s own AI drives every car, yours included. 90 seconds of racing are measured, ' +
          'from about 20 seconds after the start. About two and a half minutes in all. Crashes differ from run to run, so its ' +
          'results vary a little more than the fly-through\'s.',
};
let benchShown = null;   // the benchmark whose result is on screen (the one that just ended, else the last picked)
const fmt = (x, d = 0) => (typeof x === 'number' && isFinite(x) ? x.toFixed(d) : '-');
function gb(bytes) { return bytes > 0 ? `${(bytes / 1024 ** 3).toFixed(bytes >= 10 * 1024 ** 3 ? 0 : 1)} GB` : '-'; }
function benchResultCard(mode, r, info) {
    const title = info.modes[mode].title;
    const when = r.at ? new Date(r.at).toLocaleString() : '';
    // GPU, CPU and RAM as the game reported them (the GPU it rendered on); the launcher's view only if the game named none
    const sys = [['GPU', r.gpu || 'not reported by the game'], ['CPU', r.cpu || info.host.cpu || '-'],
                 ['Total RAM', gb(r.ram_bytes || info.host.ram_bytes)]];
    const sysRows = sys.map(([k, v]) => `<div class="kv"><span>${esc(k)}</span><b>${esc(v)}</b></div>`).join('');
    const maps = Array.isArray(r.maps) ? r.maps : null;   // fly: each map's own result, then the combined one
    const tile = (label, v, d) => `<div class="tile"><div class="v">${fmt(v, d)}</div><div class="l">${esc(label)}</div></div>`;
    const numbers = (x, lows) => `
        <div class="tiles">${tile('Min FPS', x.fps.min)}${tile('Max FPS', x.fps.max)}${tile('Average FPS', x.fps.avg, 1)}</div>
        ${lows ? `<div class="kv"><span>1 % low</span><b>${fmt(x.fps.low1, 1)} FPS</b></div>
        <div class="kv"><span>0.1 % low</span><b>${fmt(x.fps.low01, 1)} FPS</b></div>` : ''}
        <div class="kv"><span>Measured</span><b>${fmt(x.seconds, 1)} s, ${esc(x.frames)} frames</b></div>`;
    if (!r.ok && !(maps && maps.some(m => m.ok))) return `
      <div class="card result bad">
        <h3>${esc(title)}: no result <span class="when">${esc(when)}</span></h3>
        ${sysRows}
        ${maps ? maps.map(m => `<p class="msg bad">${esc(m.map_name || m.map)}: ${esc(m.error || 'no result')}</p>`).join('')
               : `<p class="msg bad">${esc(r.error || 'The benchmark did not finish.')}</p>`}
      </div>`;
    const set = (r.settings || []).map(x => `<div class="kv${x.applied === false ? ' off' : ''}"><span>${esc(x.name)}</span>` +
        `<b>${esc(x.value)}${x.applied === false ? ' (not used with this Fidelity)' : ''}</b></div>`).join('');
    const body = !maps ? numbers(r, true) : maps.map((m, i) => `
        <h4 class="benchmap">Map ${i + 1}/${maps.length}: ${esc(m.map_name || m.map)}</h4>
        ${m.ok ? numbers(m, true) : `<p class="msg bad">No result: ${esc(m.error || 'the run did not finish.')}</p>`}`).join('') + `
        <h4 class="benchmap">Combined: ${esc(maps.map(m => m.map_name || m.map).join(' + '))}</h4>
        ${r.ok ? numbers(r, false) + `<p class="fine">Average: all measured frames of both maps over their measured time. Min: the
        lower of the maps' Min, Max: the higher of their Max.</p>`
               : '<p class="msg bad">No combined result: a map has no result.</p>'}`;
    return `
      <div class="card result${r.ok ? '' : ' bad'}">
        <h3>${esc(title)}: ${r.ok ? 'result' : 'partial result'} <span class="when">${esc(when)}</span></h3>
        ${sysRows}
        ${body}
        <div class="kv"><span>Benchmark</span><b>${esc(title)}</b></div>
        ${r.pipelines_built > 0 ? `<p class="msg bad">The game built ${esc(r.pipelines_built)} shader pipelines while it was measured
        (${fmt((r.pipelines_ms || 0) / 1000, 1)} s): the first run of a benchmark on this PC compiles them, and the stutter
        lowers Min and the lows. The game keeps them, so run it again for a steady result.</p>` : ''}
        <p class="fine">Frames are the game's own finished frames. Min and max: the slowest and the fastest whole second of the
        measured part. 1 % low: the average of the slowest 1 % of frames, as frames per second.</p>
        <details open><summary>Settings used</summary><div class="settings-used">${set || '<p class="fine">Not reported.</p>'}</div></details>
      </div>`;
}
async function renderBenchmark() {
    const info = await L.call('bench:info');
    const busy = info.playing || !info.installed;
    const card = mode => `
        <div class="card">
          <h3>${esc(info.modes[mode].title)}</h3>
          <p class="fine">${esc(BENCH_ABOUT[mode])}</p>
          <div class="btns">
            <button class="act" data-bench="${mode}" ${busy ? 'disabled' : ''}>${info.running === mode ? 'Running...' : 'Run'}</button>
            ${info.results[mode] ? `<button class="ghost small" data-showbench="${mode}">Last result</button>` : ''}
          </div>
        </div>`;
    if (!benchShown || !info.results[benchShown]) benchShown = Object.keys(info.results).find(m => info.results[m]) || null;
    page.innerHTML = `

      <p class="lead">Runs the game with your current settings (the Settings page, settings.ini), measures it and closes it
      by itself, then shows the result here. Nothing is changed in your settings. Leave the game window in front and the PC
      alone while it runs.</p>
      ${info.running ? `<div class="card"><h3>Running: ${esc(info.modes[info.running].title)}${info.step && info.step.count > 1
          ? `, map ${esc(info.step.index + 1)}/${esc(info.step.count)}: ${esc(info.step.map || '')}` : ''}</h3>
        ${info.step && info.step.retry ? '<p class="fine">The game stopped at start-up; started once more.</p>' : ''}
        <p class="fine">The game closes by itself when the measurement is done${info.step && info.step.count > 1
          ? ', then starts again for the next map. Stop ends all maps' : ''}.</p>
        <button class="ghost" id="benchstop">Stop</button></div>` : ''}
      <div class="grid">${card('fly')}${card('race')}</div>
      ${!info.installed ? '<p class="fine" style="margin-top:12px">Install the game first (Install page).</p>' : ''}
      <div id="benchresult" style="margin-top:16px">${benchShown && !info.running ? benchResultCard(benchShown, info.results[benchShown], info) : ''}</div>
      <div class="msg" id="msg"></div>`;
    document.querySelectorAll('[data-bench]').forEach(b => b.onclick = async () => {
        const r = await L.call('bench:run', b.dataset.bench);
        if (!r.ok) msg(r.message, 'bad'); else renderBenchmark();
    });
    document.querySelectorAll('[data-showbench]').forEach(b => b.onclick = () => { benchShown = b.dataset.showbench; renderBenchmark(); });
    if ($('#benchstop')) $('#benchstop').onclick = () => L.call('game:stop');
}
L.on('bench', ev => {
    if (ev.result) benchShown = ev.mode;   // the run just ended: its result on screen
    if (ev.result && current !== 'benchmark') show('benchmark');
    else if (current === 'benchmark') renderBenchmark();
});

L.command({ cmd: 'state' });
show('play');
syncExperimentalTab().catch(() => {});
L.call('update:check', true).then(r => { if (r && r.status !== 'off') noteUpdate(r); }).catch(() => {});
