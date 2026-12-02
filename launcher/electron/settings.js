// The player's settings: settings.ini beside the game exe (docs/SETTINGS.md). The port owns that file (its in-game
// PC Settings page rewrites all of it); the launcher reads it, changes the keys it knows and writes the whole file back
// through settings.ini.tmp and a rename. Choices are written as their labels. motorstorm.cfg keeps only paths and
// diagnostics (PS3_VFS_ROOT, PS3_HDD0_ROOT, PS3_VFS_OVERLAY, RSX_RT_DXC, RSX_FSR3_DIR, ...).
'use strict';
const fs = require('fs');
const path = require('path');
const graphicsPresets = require('./ui/graphics-presets');
const DEFAULT_PLAYER_NAME = 'Sparkplug';

// key, the page it is on in the game, label, choices (labels; the first value of `values` pairs with each), default
const SCHEMA = [
    { key: 'skipintro', group: 'Startup', label: 'Skip intro', choices: ['Off', 'On'], def: 'Off', values: ['0', '1'] },
    { key: 'display', group: 'Display', label: 'Display mode', choices: ['Windowed', 'Fullscreen'], def: 'Windowed', values: ['0', '1'] },
    { key: 'resolution', group: 'Display', label: 'Resolution', choices: ['480p', '720p', '1080p', '1440p', '2160p'], def: '720p', values: ['0.667', '1', '1.5', '2', '3'] },
    { key: 'vsync', group: 'Display', label: 'Vertical sync', choices: ['On', 'Off'], def: 'Off', values: ['1', '0'] },
    { key: 'dynres', group: 'Display', label: 'Dynamic resolution (the game\'s own)', choices: ['On', 'Off'], def: 'Off' },
    // one game window over two or three side-by-side monitors of the same height, or one Surround / Eyefinity display
    // that wide (PS3RECOMP_VK_SPAN, libs/video rsx_multiscreen.h): wider view, HUD and menus on the middle screen.
    // Launcher only (the game's Display page is full); the port reads it at start (pc_settings.h pcs_screens).
    { key: 'fov', group: 'Display', label: 'Field of view', choices: ['50%', '60%', '70%', '80%', '90%', '100% (Original)', '110%', '120%', '130%', '140%', '150%'], def: '100% (Original)', alias: { original: '100% (Original)', '100%': '100% (Original)' }, values: ['0.5', '0.6', '0.7', '0.8', '0.9', '1', '1.1', '1.2', '1.3', '1.4', '1.5'] },
    { key: 'screens', group: 'Display', label: 'Screens (dual / triple monitors)', choices: ['Single', 'Dual', 'Triple'], def: 'Single', values: ['1', '2', '3'] },
    { key: 'framerate', group: 'Display', label: 'Frame rate', choices: ['30 FPS', '45 FPS', '60 FPS', '80 FPS', '120 FPS', '144 FPS', '180 FPS'], def: '30 FPS', values: ['30', '45', '60', '80', '120', '144', '180'], alias: { variable: '60 FPS', '60fps': '60 FPS' } },
    { key: 'fsrmode', group: 'Upscaling', label: 'Upscaler', choices: ['FSR 1', 'FSR 3.1'], def: 'FSR 1', values: ['1', '3'] },
    { key: 'fsr', group: 'Upscaling', label: 'Upscaling (FSR)', choices: ['Off', 'Ultra Quality', 'Quality', 'Balanced', 'Performance'],
      def: 'Off', values: ['off', 'ultra', 'quality', 'balanced', 'performance'] },
    { key: 'hdr', group: 'Upscaling', label: 'HDR output', choices: ['Off', 'On'], def: 'Off', values: ['0', '1'] },
    // Frame generation (port libs/video rsx_vk_framegen.h, RSX_FRAMEGEN, read at start): one generated frame between two real
    // ones. Light: the port's own motion-vector pass; On: AMD FSR 3.1 frame generation (amd_fidelityfx_framegeneration_vk.dll).
    // Both need Upscaler FSR 3.1 with a quality (not Off) and HDR off; nothing else is changed for it. The game's own page has
    // it as the last Performance row (port pc_pages.h).
    { key: 'framegen', group: 'Upscaling', label: 'Frame generation', choices: ['Off', 'Light', 'On'], def: 'Off', values: ['', 'light', '1'] },
    { key: 'motionblur', group: 'Graphics', label: 'Motion blur', choices: ['On', 'Off'], def: 'On' },
    { key: 'aniso', group: 'Graphics', label: 'Anisotropic filtering', choices: ['Original', '2x', '4x', '8x', '16x'], def: 'Original' },
    { key: 'textures', group: 'Graphics', label: 'HD texture pack', choices: ['Off', 'On'], def: 'Off' },
    { key: 'pbr', group: 'Graphics', label: 'Physically based materials', choices: ['Off', 'On'], def: 'Off' },
    // no 'rtshadow': ray-traced shadows are hidden (slow, and not working with Enhanced lighting); RSX_RT_SHADOW=1 by hand still works
    // Lowest: the shortest draw distance (port pc_settings.h: LOD bias +2, cull x2.5, shadow range 120 m); the old values 1/-1/-2 still read
    { key: 'lod', group: 'Graphics', label: 'Level of detail / draw distance', choices: ['Lowest', 'Low', 'Original', 'High', 'Ultra'], def: 'Original',
      values: ['2', '1', '', '-1', '-2'] },
    { key: 'lighting', group: 'Graphics', label: 'Fidelity', choices: ['Original', 'Enhanced'], def: 'Enhanced' },
    { key: 'visualstyle', group: 'Graphics', label: 'Visual style (Enhanced)', choices: ['Standard', 'Cartoon'], def: 'Standard' },
    { key: 'nature', group: 'Graphics', label: 'Nature preview: wind, clouds and terrain details (Enhanced, restart)', choices: ['Off', 'On'], def: 'Off', values: ['0', '1'] },
    { key: 'cockpitmotion', group: 'Graphics', label: 'Cockpit head movement (Enhanced only)', choices: ['Off', 'Subtle', 'Natural'], def: 'Natural', values: ['0', '0.4', '1'] },
    { key: 'tireflex', group: 'Graphics', label: 'Tire flex: contact patch, sidewalls and landings (Enhanced, restart)', choices: ['Off', 'On'], def: 'Off', values: ['0', '1'] },
    { key: 'terrainmacro', group: 'Graphics', label: 'Terrain macro variation (Enhanced, restart)', choices: ['Off', 'On'], def: 'Off', values: ['0', '1'] },
    { key: 'puddles', group: 'Graphics', label: 'Procedural puddle accumulation (Enhanced, restart)', choices: ['Off', 'On'], def: 'Off', values: ['0', '1'] },
    { key: 'cloudshadows', group: 'Graphics', label: 'Dynamic cloud shadows (Enhanced, restart)', choices: ['Off', 'On'], def: 'Off', values: ['0', '1'] },
    { key: 'giquality', group: 'Graphics', label: 'Global illumination (Enhanced, restart)', choices: ['Off', 'Standard', 'High'], def: 'Standard', values: ['0', '1', '2'] },
    { key: 'terrainblend', group: 'Graphics', label: 'Advanced terrain material blending (Enhanced, restart)', choices: ['Off', 'On'], def: 'Off', values: ['0', '1'] },
    // Off skips the game's own shadow casters (port rsx_shadow_off.h, MSPR_NO_SHADOWS). Shown only with Fidelity Original
    // (launcher ui/app.js; the game's page: port pc_settings.h pcs_row_hidden). Not posted while hidden, so its value is kept.
    { key: 'shadows', group: 'Graphics', label: 'Shadows', choices: ['On', 'Off'], def: 'On', values: ['0', '1'] },
    // the game's button prompts as key caps of the player's keys (port pc_prompts.h); Auto: keys unless a gamepad or wheel is connected
    { key: 'prompts', group: 'Graphics', label: 'Button prompts', choices: ['Keyboard', 'Controller', 'Auto'], def: 'Keyboard', values: ['keyboard', 'controller', 'auto'] },
    { key: 'nohud', group: 'Graphics', label: 'Hide race HUD', choices: ['Off', 'On'], def: 'Off', values: ['0', '1'] },
    // Volumetric fog (port rsx_vk_scenefx.h RSX_FX_VOLFOG, read at start). Saved as chosen; the game applies it only with
    // Fidelity Enhanced (pc_settings.h pcs_row_unused), and its own page is the Effects page (pc_pages.h).
    { key: 'volfog', group: 'Graphics', label: 'Volumetric fog (Enhanced only)', choices: ['Off', 'On'], def: 'Off', values: ['0', '1'] },
    { key: 'headlights', group: 'Graphics', label: 'Headlights at start (Enhanced only)', choices: ['Off', 'On'], def: 'On', values: ['0', '1'] },
    { key: 'weatherfog', group: 'Graphics', label: 'Weather fog preview (Enhanced only)', choices: ['Off', 'On'], def: 'Off', values: ['0', '1'] },
    { key: 'weather', group: 'Graphics', label: 'Enhanced weather (Free Play / multiplayer)', choices: ['Off', 'On'], def: 'Off' },
    { key: 'snowgeometry', group: 'Graphics', label: 'Snow geometry (Enhanced weather)', choices: ['Off', 'On'], def: 'On', values: ['0', '1'] },
    { key: 'rainpreview', group: 'Graphics', label: 'Rain preview (Enhanced only)', choices: ['Off', 'Light', 'Heavy'], def: 'Off' },
    { key: 'detailnormals', group: 'Graphics', label: 'Detail normal maps (Enhanced only)', choices: ['Off', 'On'], def: 'Off', values: ['0', '1'] },
    // Tessellation, ruts and banks with native suspension contact; restart required.
    { key: 'ruts', group: 'Graphics', label: 'Terrain deformation (experimental, Enhanced only)',
      choices: ['Off', 'Low', 'High', 'Ultra'], def: 'Off', values: ['0', 'low', 'high', 'ultra'], alias: { on: 'High', '1': 'High' } },
    // Effects quality (port rsx_vk_scenefx.h RSX_FX_QUALITY): Light drops AO and light shafts, Minimal also the sun contact shadows.
    { key: 'fxquality', group: 'Graphics', label: 'Effects quality (Enhanced only)', choices: ['Full', 'Light', 'Minimal'], def: 'Full', values: ['0', '1', '2'] },
    // Extra particles (port rsx_particles.h RSX_FX_PARTICLES, read at start): dust, mud clods and spray from the wheels, an
    // added layer over the Enhanced scene. High by default; Fidelity Original never draws them (port pc_settings.h pcs_row_unused).
    { key: 'particles', group: 'Graphics', label: 'Extra particles (Enhanced only)', choices: ['Off', 'Low', 'High'], def: 'High', values: ['0', '1', '2'] },
    // Performance (the game's Performance page, port pc_pages.h): opt-in savings for small GPUs and handhelds. Each default is
    // today's look and sets nothing until changed manually or through a graphics preset.
    // Variables and measured effects: docs/SETTINGS.md, port pc_settings.h.
    { key: 'shadowq', group: 'Performance', label: 'Shadow quality', choices: ['High', 'Medium', 'Low'], def: 'High', values: ['', '4096', '3072'] },
    { key: 'texq', group: 'Performance', label: 'Texture quality', choices: ['Full', 'Half', 'Quarter'], def: 'Full', values: ['', '1', '2'] },
    { key: 'fxdensity', group: 'Performance', label: 'Effects density', choices: ['Full', 'Reduced', 'Low', 'Minimal'], def: 'Full', values: ['', '0.6', '0.35', '0.3'] },
    { key: 'oppdetail', group: 'Performance', label: 'Opponent detail', choices: ['Full', 'Reduced', 'Low'], def: 'Full', values: ['', '1.5', '2.7'] },
    { key: 'drsfloor', group: 'Performance', label: 'Dynamic resolution floor', choices: ['50% (Original)', '40%', '33%'], def: '50% (Original)', values: ['', '0.4', '0.33'] },
    { key: 'debris', group: 'Performance', label: 'Wreck debris (gameplay feel)', choices: ['On', 'Off'], def: 'On', values: ['', '0'] },
    { key: 'boostblur', group: 'Performance', label: 'Boost blur', choices: ['On', 'Off'], def: 'On', values: ['', '0'] },
    // Audio on its own thread (port audio_thread.cpp, the audiothread patch in MSPR_PATCH): the game's audio update runs
    // beside the frame instead of on the main thread. On by default; Off takes the patch out of the list. Launcher only
    // (the game's Performance page is full); the port reads it at start (pc_settings.h pcs_audio_thread).
    { key: 'audiothread', group: 'Performance', label: 'Audio on its own thread', choices: ['On', 'Off'], def: 'On', values: ['1', '0'] },
    // CPU thread placement (port cpu_placement.h, PS3_CPU_PLACEMENT): on a CPU with fast and slow cores (Ryzen AI Zen 5 + Zen 5c,
    // Intel P + E cores) the game's main and render threads stay on the fast cores and its file, movie and audio-mix threads on
    // the slow ones. No change on a CPU whose cores are all alike. Off by default. Launcher only (pc_settings.h pcs_thread_place).
    { key: 'threadplace', group: 'Performance', label: 'CPU thread placement (hybrid CPUs)', choices: ['Off', 'Auto'], def: 'Off', values: ['0', 'auto'] },
    // Racing wheel (libs/input pad_wheel.h; the finer wheel.* keys are in docs/SETTINGS.md, not choices)
    { key: 'wheelmode', group: 'Wheel', label: 'Racing wheel', choices: ['Auto', 'Any Device', 'Off'], def: 'Auto', values: ['auto', 'any', 'off'] },
    { key: 'wheelrange', group: 'Wheel', label: 'Steering range', choices: ['Device', '180 deg', '270 deg', '360 deg', '540 deg', '720 deg', '900 deg'], def: '270 deg', values: ['device', '180', '270', '360', '540', '720', '900'] },
    { key: 'wheeldeadzone', group: 'Wheel', label: 'Steering deadzone', choices: ['0%', '1%', '2%', '3%', '5%', '8%'], def: '1%', values: ['0', '1', '2', '3', '5', '8'] },
    { key: 'wheelcurve', group: 'Wheel', label: 'Steering curve', choices: ['Linear', 'Soft', 'Softer', 'Sharp', 'Sharper'], def: 'Linear', values: ['0', '1', '2', '3', '4'] },
    { key: 'wheelpedals', group: 'Wheel', label: 'Pedals', choices: ['Profile', 'Separate', 'Combined'], def: 'Profile', values: ['profile', 'separate', 'combined'] },
    { key: 'wheelpedaldir', group: 'Wheel', label: 'Pedal direction', choices: ['Auto', 'Normal', 'Inverted'], def: 'Auto', values: ['auto', 'normal', 'inverted'] },
    { key: 'wheelffb', group: 'Wheel', label: 'Force feedback', choices: ['Off', 'Centering', 'Rumble', 'Both'], def: 'Off', values: ['off', 'center', 'rumble', 'both'] },
    { key: 'wheelffbstrength', group: 'Wheel', label: 'Force feedback strength', choices: ['20%', '40%', '60%', '80%', '100%'], def: '60%', values: ['20', '40', '60', '80', '100'] },
    // Cheats (their own tab, not the Settings page): the game reads them at start (port pc_menu.cpp); off by default.
    // unlockvehicles: vehicle classes and tickets. The game also reads the first version's key, unlockall (load below).
    { key: 'unlockvehicles', group: 'Cheats', label: 'Unlock all vehicles', choices: ['Off', 'On'], def: 'Off', values: ['0', '1'], old: 'unlockall' },
    // unlocktracks: the Free Play track list (the Festival and Time Trial lists are not covered yet)
    { key: 'unlocktracks', group: 'Cheats', label: 'Unlock all tracks', choices: ['Off', 'On'], def: 'Off', values: ['0', '1'] },
];
const ACTIONS = [
    ['accelerate', 'W, 2'], ['brake', 'S, 1'], ['steerleft', 'A'], ['steerright', 'D'], ['handbrake', 'Space'],
    ['cross', 'Enter, Ctrl'], ['square', 'Q'], ['triangle', 'E'], ['circle', 'X'], ['l1', 'none'], ['r1', 'none'],
    ['start', 'P'], ['select', 'C'], ['wipers', 'V', 'Wiper mode (Auto / On / Off)'],
    ['headlights', 'H', 'Headlights (On / Off)'],
];
const KEY_NAMES = new Set(('Space Enter Tab Ctrl Shift Backspace Left Right Up Down Insert Delete Home End PageUp PageDown ' +
    'CapsLock Pause NumLock ScrollLock NumPlus NumMinus NumMultiply NumDivide NumDecimal Semicolon Equals Comma Minus ' +
    'Period Slash Backquote LBracket Backslash RBracket Quote none').toLowerCase().split(' '));
function validKey(k) {
    const s = k.trim().toLowerCase();
    return /^[a-z0-9]$/.test(s) || /^f([1-9]|1[0-9]|2[0-4])$/.test(s) || /^num[0-9]$/.test(s) || /^0x[0-9a-f]{1,2}$/.test(s) || KEY_NAMES.has(s);
}
// "W, 2": at most two keys, each a name docs/SETTINGS.md lists; returns the normalised text or null
function parseBinding(text) {
    const keys = String(text).split(',').map(s => s.trim()).filter(Boolean);
    if (!keys.length || keys.length > 2 || !keys.every(validKey)) return null;
    return keys.join(', ');
}

// Player name ("playername = <name>"): the name other players see in network play. The game used the PSN online ID;
// the port turns this line into PS3_NP_ONLINE_ID and PS3_USER_NAME at start (port pc_settings.h pcs_player_name,
// pcs_player_env). The same rules as a PSN online ID and as the port: 3 to 16 letters, digits, '-' or '_', starting
// with a letter. Empty uses the launcher default, Sparkplug.
const PLAYER_NAME_RE = /^[A-Za-z][A-Za-z0-9_-]{2,15}$/;
// text -> { name } (trimmed; '' for none) or { error }
function checkPlayerName(text) {
    const name = String(text == null ? '' : text).trim();
    if (!name || PLAYER_NAME_RE.test(name)) return { name };
    let why;
    if (name.length < 3) why = 'at least 3 characters';
    else if (name.length > 16) why = 'at most 16 characters';
    else if (!/^[A-Za-z]/.test(name)) why = 'it must start with a letter';
    else why = 'only letters (A-Z), digits, - and _ (no spaces or accents)';
    return { error: `Player name "${name}": ${why}. Like a PSN online ID: 3 to 16 letters, digits, - or _, starting with a letter.` };
}

// the old motorstorm.cfg variables and how each becomes a settings.ini line (migration)
const FROM_CFG = {
    RSX_FSR: 'fsr', RSX_FSR_MODE: 'fsrmode', RSX_HDR: 'hdr', PS3RECOMP_VK_FULLSCREEN: 'display', RSX_PRESENT_INTERVAL: 'vsync',
};

function labelFor(item, raw) {
    if (raw == null) return null;
    const v = String(raw).trim().toLowerCase();
    let i = item.choices.findIndex(c => c.toLowerCase() === v);
    if (i < 0 && item.values) i = item.values.findIndex(c => c.toLowerCase() === v);
    if (i < 0 && item.alias && item.alias[v]) return item.alias[v];   // old file values (framerate: Variable)
    return i < 0 ? null : item.choices[i];
}

function readIni(file) {
    const map = {};
    let lines = [];
    try { lines = fs.readFileSync(file, 'utf8').split(/\r?\n/); } catch { return { map, lines: null }; }
    for (const l of lines) {
        const m = /^\s*([^#;=\s][^=]*?)\s*=\s*(.*?)\s*$/.exec(l);
        if (m) map[m[1].toLowerCase()] = m[2];
    }
    return { map, lines };
}

// patch: { key: label } -> the whole file written back (lines it does not name kept, in place; a null label removes
// the key's lines)
function writeIni(file, patch) {
    const { lines } = readIni(file);
    const out = lines ? lines.slice() : ['# MotorStorm: Pacific Rift settings (the in-game Options > PC Settings page and the launcher write this file)'];
    while (out.length && out[out.length - 1] === '') out.pop();
    const left = { ...patch };
    for (let i = 0; i < out.length; i++) {
        const m = /^\s*([^#;=\s][^=]*?)\s*=/.exec(out[i]);
        if (!m) continue;
        const k = m[1].toLowerCase();
        if (patch[k] === null) { out.splice(i--, 1); delete left[k]; continue; }
        if (k in left) { out[i] = `${k} = ${left[k]}`; delete left[k]; }
    }
    for (const [k, v] of Object.entries(left)) if (v !== null) out.push(`${k} = ${v}`);
    fs.mkdirSync(path.dirname(file), { recursive: true });
    const tmp = file + '.tmp';
    fs.writeFileSync(tmp, out.join('\r\n') + '\r\n');
    fs.renameSync(tmp, file);
}

// motorstorm.cfg: NAME=value, others kept
function readCfg(file) {
    const out = {};
    try {
        for (const line of fs.readFileSync(file, 'utf8').split(/\r?\n/)) {
            const m = /^\s*([A-Z0-9_]+)\s*=\s*(.*?)\s*$/.exec(line);
            if (m) out[m[1]] = m[2];
        }
    } catch { /* none yet */ }
    return out;
}
function writeCfg(file, patch) {
    const cur = { ...readCfg(file), ...patch };
    const lines = ['# MotorStorm: Pacific Rift paths and diagnostics (written by the launcher; the settings are in settings.ini)'];
    for (const [k, v] of Object.entries(cur)) if (v !== '' && v != null) lines.push(`${k}=${v}`);
    fs.mkdirSync(path.dirname(file), { recursive: true });
    const tmp = file + '.tmp';
    fs.writeFileSync(tmp, lines.join('\n') + '\n');
    fs.renameSync(tmp, file);
}

// once: no settings.ini yet -> made from the old launcher's motorstorm.cfg lines, which are then removed from the cfg
function migrate(ini, cfgFile) {
    if (fs.existsSync(ini)) return false;
    const cfg = readCfg(cfgFile);
    const patch = {}, drop = {};
    for (const [v, key] of Object.entries(FROM_CFG)) {
        if (!(v in cfg)) continue;
        const label = labelFor(SCHEMA.find(s => s.key === key), cfg[v]);
        if (label) patch[key] = label;
        drop[v] = '';
    }
    if ('RSX_TEX_PACK' in cfg) { if (cfg.RSX_TEX_PACK) patch.textures = 'On'; drop.RSX_TEX_PACK = ''; }
    if ('RSX_TEX_PBR' in cfg) { if (cfg.RSX_TEX_PBR === '1') patch.pbr = 'On'; drop.RSX_TEX_PBR = ''; }
    if (!Object.keys(drop).length) return false;
    writeIni(ini, patch);
    writeCfg(cfgFile, drop);
    return true;
}

// Experimental switches (Experimental tab, Private channel): runtime options that are built but not yet proven in
// races. Each is one or more environment variables written to motorstorm.cfg (the game puts the cfg's NAME=value lines
// into its environment at start, unless the variable is already set); off removes the lines. Nothing is on by default.
const EXPERIMENTAL = [
    { key: 'spuhwfloat', label: 'Native SPU float maths', env: { PS3_SPU_HWFLOAT: '1' },
      note: 'Runs the translated SPU single-precision maths on the CPU\'s own float and fused multiply-add instructions (bit-exact in the offline Havok tests, about 18 % faster there). Needs a CPU with FMA3; ignored otherwise.' },
    { key: 'spulanes', label: 'Six SPU worker lanes', env: { PS3_SPU_HOST_LANES: '6', PS3_SPU_HOST_LANES_WIDE: '1' },
      note: 'Runs the game\'s Wws SPU jobs on six host lanes instead of five, as the PS3 had six SPUs. May help or hurt on a 6-core CPU.' },
    { key: 'spudmarepeat', label: 'No SPU DMA repeat back-off', env: { SPU_DMA_REPEAT_LIMIT: '4000000000' },
      note: 'After 256 identical SPU DMA reads the runtime starts sleeping 1 ms per read on that thread. This turns the back-off off.' },
];
function experimentalLoad(playDir) {
    const cfg = readCfg(path.join(playDir, 'motorstorm.cfg'));
    return EXPERIMENTAL.map(e => ({ key: e.key, label: e.label, note: e.note,
                                    on: Object.entries(e.env).every(([k, v]) => cfg[k] === v) }));
}
// values: { key: boolean } -> motorstorm.cfg; returns an error text or null
function experimentalSave(playDir, values = {}) {
    const patch = {};
    for (const [k, on] of Object.entries(values)) {
        const e = EXPERIMENTAL.find(x => x.key === k);
        if (!e) return `Unknown experimental setting ${k}`;
        for (const [name, v] of Object.entries(e.env)) patch[name] = on ? v : '';
    }
    if (Object.keys(patch).length) writeCfg(path.join(playDir, 'motorstorm.cfg'), patch);
    return null;
}

// what the page shows: each setting's label, and why a choice would not apply on this PC (docs/SETTINGS.md
// "Availability")
function load(playDir) {
    const ini = path.join(playDir, 'settings.ini');
    const migrated = migrate(ini, path.join(playDir, 'motorstorm.cfg'));
    const { map } = readIni(ini);
    const values = {};
    for (const s of SCHEMA) values[s.key] = labelFor(s, map[s.key] != null ? map[s.key] : s.old && map[s.old]) || s.def;
    const keys = {};
    for (const [a, def] of ACTIONS) keys[a] = map['key.' + a] != null ? map['key.' + a] : def;
    const cfg = readCfg(path.join(playDir, 'motorstorm.cfg'));
    // The in-game settings writer owns settings.ini. Keep this launcher opt-in
    // in motorstorm.cfg so changing game controls does not discard it.
    values.weather = cfg.MSPR_WEATHER_ENABLED === '1' ? 'On' : 'Off';
    values.snowgeometry = cfg.MSPR_SNOW_GEOMETRY === '0' ? 'Off' : 'On';
    values.tireflex = cfg.MSPR_TIRE_FLEX === '1' ? 'On' : 'Off';
    values.terrainmacro = cfg.MSPR_TERRAIN_MACRO === '1' ? 'On' : 'Off';
    values.giquality = cfg.RSX_FX_GI_QUALITY === '0' ? 'Off' : cfg.RSX_FX_GI_QUALITY === '2' ? 'High' : 'Standard';
    values.terrainblend = cfg.MSPR_TERRAIN_BLEND === '1' ? 'On' : 'Off';
    values.cloudshadows = cfg.MSPR_CLOUD_SHADOWS === '1' ? 'On' : 'Off';
    values.puddles = cfg.MSPR_PUDDLES === '1' ? 'On' : 'Off';
    // Launcher-only preference: the native PC Settings writer must not erase it.
    values.cockpitmotion = cfg.MSPR_COCKPIT_MOTION === '0' ? 'Off' : cfg.MSPR_COCKPIT_MOTION === '0.4' ? 'Subtle' : 'Natural';
    const missing = {
        fsrmode: fs.existsSync(path.join(cfg.RSX_FSR3_DIR || playDir, 'amd_fidelityfx_loader_vk.dll')) ? null : 'FSR 3.1 needs AMD\'s DLLs (installed with the game)',
        framegen: fs.existsSync(path.join(cfg.RSX_FSR3_DIR || playDir, 'amd_fidelityfx_framegeneration_vk.dll')) ? null : 'On needs AMD\'s frame generation DLL (installed with the game); Light works without it',
        textures: fs.existsSync(path.join(playDir, 'textures', 'pack')) ? null : 'no HD pack yet (HD textures page)',
        pbr: fs.existsSync(path.join(playDir, 'textures', 'pack')) ? null : 'needs an HD pack with PBR maps',
    };
    const playerName = (map.playername != null ? map.playername.trim() : '') || DEFAULT_PLAYER_NAME;
    return { values, keys, graphicsPreset: graphicsPresets.detect(values, cfg.MSPR_GRAPHICS_PRESET), schema: SCHEMA, actions: ACTIONS, missing, file: ini, migrated, pcmenu: fs.existsSync(path.join(playDir, 'pcmenu', 'pcmenu.json')),
             playerName, playerNameError: checkPlayerName(playerName).error || null };
}

function playerNameEnv(env, name) {
    const checked = checkPlayerName(name);
    const effective = checked.name || DEFAULT_PLAYER_NAME;
    for (const key of ['PS3_NP_ONLINE_ID', 'PS3_USER_NAME']) if (!env[key]) env[key] = effective;
    return env;
}

// values: { key: label }, keys: { action: "W, 2" }, playerName (undefined: unchanged; '' removes it) -> settings.ini;
// returns an error text or null (nothing is written then)
function save(playDir, values = {}, keys = {}, playerName, graphicsPreset) {
    const patch = {};
    const cfgPatch = {};
    if (graphicsPreset !== undefined) {
        if (!graphicsPresets.names.includes(graphicsPreset)) return 'Unknown graphics preset.';
        values = { ...values, ...(graphicsPresets.values(graphicsPreset) || {}) };
        cfgPatch.MSPR_GRAPHICS_PRESET = graphicsPreset;
    } else if (Object.keys(values).some(key => graphicsPresets.keys.includes(key))) {
        cfgPatch.MSPR_GRAPHICS_PRESET = 'Custom';
    }
    if (playerName !== undefined) {
        const p = checkPlayerName(playerName);
        if (p.error) return p.error;
        patch.playername = p.name || null;
    }
    for (const [k, v] of Object.entries(values)) {
        const s = SCHEMA.find(x => x.key === k);
        const label = s && labelFor(s, v);
        if (!label) return `Unknown setting ${k} = ${v}`;
        if (k === 'weather') {
            cfgPatch.MSPR_WEATHER_ENABLED = label === 'On' ? '1' : '0';
            patch[k] = null;
        } else if (k === 'snowgeometry') {
            cfgPatch.MSPR_SNOW_GEOMETRY = s.values[s.choices.indexOf(label)];
            patch[k] = null;
        } else if (k === 'cockpitmotion') {
            cfgPatch.MSPR_COCKPIT_MOTION = s.values[s.choices.indexOf(label)];
            patch[k] = null;
        } else if (k === 'tireflex') {
            cfgPatch.MSPR_TIRE_FLEX = s.values[s.choices.indexOf(label)];
            patch[k] = null;
        } else if (k === 'terrainmacro') {
            cfgPatch.MSPR_TERRAIN_MACRO = s.values[s.choices.indexOf(label)];
            patch[k] = null;
        } else if (k === 'giquality') {
            cfgPatch.RSX_FX_GI_QUALITY = s.values[s.choices.indexOf(label)];
            patch[k] = null;
        } else if (k === 'terrainblend') {
            cfgPatch.MSPR_TERRAIN_BLEND = s.values[s.choices.indexOf(label)];
            patch[k] = null;
        } else if (k === 'cloudshadows') {
            cfgPatch.MSPR_CLOUD_SHADOWS = s.values[s.choices.indexOf(label)];
            patch[k] = null;
        } else if (k === 'puddles') {
            cfgPatch.MSPR_PUDDLES = s.values[s.choices.indexOf(label)];
            patch[k] = null;
        } else patch[k] = label;
    }
    for (const [a, v] of Object.entries(keys)) {
        if (!ACTIONS.some(([x]) => x === a)) return `Unknown control ${a}`;
        const b = parseBinding(v);
        if (!b) return `"${v}" for ${a}: one or two keys, e.g. "W, 2" (letters, digits, F1-F24, Space, Enter, Ctrl, Shift, ...; Esc and Alt cannot be bound)`;
        patch['key.' + a] = b;
    }
    writeIni(path.join(playDir, 'settings.ini'), patch);
    if (Object.keys(cfgPatch).length) writeCfg(path.join(playDir, 'motorstorm.cfg'), cfgPatch);
    return null;
}

// The preview is a separate opt-in, and needs the volumetric fog pass allocated at startup.
function weatherPreviewEnv(env, values) {
    if (values.lighting === 'Enhanced' && values.weatherfog === 'On' &&
        (env.RSX_LIGHTING == null || env.RSX_LIGHTING === '1')) {
        env.MSPR_WEATHER_FOG_PREVIEW = '1';
        env.RSX_FX_VOLFOG = '1';
        if (env.RSX_FX_DYNLIGHTS == null) env.RSX_FX_DYNLIGHTS = '1';
        if (env.RSX_FX_AFTER_WATER == null) env.RSX_FX_AFTER_WATER = '1';
    } else env.MSPR_WEATHER_FOG_PREVIEW = '0';
    return env;
}

function weatherEnv(env, values) {
    if (values.lighting === 'Enhanced' && values.weather === 'On' &&
        (env.RSX_LIGHTING == null || env.RSX_LIGHTING === '1') &&
        (env.MSPR_WEATHER_ENABLED == null || env.MSPR_WEATHER_ENABLED === '1')) {
        env.MSPR_WEATHER_ENABLED = '1';
        if (env.MSPR_SNOW_GEOMETRY == null) env.MSPR_SNOW_GEOMETRY = values.snowgeometry === 'Off' ? '0' : '1';
        if (env.RSX_FX_AFTER_WATER == null) env.RSX_FX_AFTER_WATER = '1';
    } else { env.MSPR_WEATHER_ENABLED = '0'; env.MSPR_SNOW_GEOMETRY = '0'; }
    return env;
}

function rainPreviewEnv(env, values) {
    const level = values.rainpreview === 'Light' ? '1' : values.rainpreview === 'Heavy' ? '2' : '0';
    if (values.lighting === 'Enhanced' && level !== '0' &&
        (env.RSX_LIGHTING == null || env.RSX_LIGHTING === '1') &&
        (env.MSPR_RAIN_EXPERIMENT == null || env.MSPR_RAIN_EXPERIMENT === '1' || env.MSPR_RAIN_EXPERIMENT === '2')) {
        if (env.MSPR_RAIN_EXPERIMENT == null) env.MSPR_RAIN_EXPERIMENT = level;
        if (env.RSX_FX_VOLFOG == null) env.RSX_FX_VOLFOG = '1';
        if (env.RSX_FX_AFTER_WATER == null) env.RSX_FX_AFTER_WATER = '1';
        if (env.RSX_FX_PARTICLES == null) env.RSX_FX_PARTICLES = '2';
    } else env.MSPR_RAIN_EXPERIMENT = '0';
    return env;
}

function detailNormalEnv(env, values, playDir) {
    if (values.lighting === 'Enhanced' && values.detailnormals === 'On' &&
        (env.RSX_LIGHTING == null || env.RSX_LIGHTING === '1') &&
        (env.RSX_DETAIL_NORMALS == null || env.RSX_DETAIL_NORMALS === '1')) {
        env.RSX_DETAIL_NORMALS = '1';
        if (env.RSX_DETAIL_NORMAL_MAP == null)
            env.RSX_DETAIL_NORMAL_MAP = path.join(playDir, 'MotorStorm', 'enhanced', 'detail-grit-normal-v1.dds');
        if (env.RSX_DETAIL_NORMAL_FP == null)
            env.RSX_DETAIL_NORMAL_FP = 'd2e41b712ec32d60,e4f5161e13ba8513,a77741e5a04a8d59,3dcf71e03872d82f,92abda299f06f3d1,cae0784eedc217eb';
        if (env.RSX_DETAIL_NORMAL_STRENGTH == null) env.RSX_DETAIL_NORMAL_STRENGTH = '0.35';
        if (env.RSX_DETAIL_NORMAL_REPEAT == null) env.RSX_DETAIL_NORMAL_REPEAT = '8';
    } else env.RSX_DETAIL_NORMALS = '0';
    return env;
}

function ensureDetailNormalAsset(env, playDir, bundledAsset = path.join(__dirname, 'assets', 'enhanced', 'detail-grit-normal-v1.dds')) {
    const target = path.join(playDir, 'MotorStorm', 'enhanced', 'detail-grit-normal-v1.dds');
    if (env.RSX_DETAIL_NORMALS !== '1' || env.RSX_DETAIL_NORMAL_MAP !== target || fs.existsSync(target)) return;
    // Source checkouts do not include optional raster artwork. Preserve an
    // installed/user map; otherwise let the game start with this effect off.
    if (!fs.existsSync(bundledAsset)) { env.RSX_DETAIL_NORMALS = '0'; return; }
    fs.mkdirSync(path.dirname(target), { recursive: true });
    fs.copyFileSync(bundledAsset, target);
}

// POM is part of Enhanced. An explicit developer override still wins there.
function pomEnv(env, values, playDir) {
    if (values.lighting === 'Enhanced' && (env.RSX_LIGHTING == null || env.RSX_LIGHTING === '1')) {
        if (env.RSX_POM == null) env.RSX_POM = '1';
        if (env.RSX_POM_PACK == null) env.RSX_POM_PACK = path.join(playDir, 'textures', 'height');
    } else env.RSX_POM = '0';
    return env;
}

function headlightEnv(env, values, playDir) {
    if (values.lighting === 'Enhanced' && values.headlights !== 'Off' &&
        (env.RSX_LIGHTING == null || env.RSX_LIGHTING === '1')) {
        if (env.RSX_HEADLIGHTS == null) env.RSX_HEADLIGHTS = '1';
        if (env.RSX_HEADLIGHT_TABLE == null)
            env.RSX_HEADLIGHT_TABLE = path.join(playDir, 'textures', 'headlights', 'headlights.tsv');
    } else env.RSX_HEADLIGHTS = '0';
    return env;
}

module.exports = { DEFAULT_PLAYER_NAME, playerNameEnv, SCHEMA, ACTIONS, load, save, readCfg, writeCfg, readIni, writeIni, parseBinding, migrate, checkPlayerName, EXPERIMENTAL, experimentalLoad, experimentalSave, weatherPreviewEnv, weatherEnv, rainPreviewEnv, detailNormalEnv, ensureDetailNormalAsset, pomEnv, headlightEnv };
