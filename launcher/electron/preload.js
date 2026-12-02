// The page's only way to the launcher: named calls to main.js, commands to the install service, and named events
// back. Nothing else of Node is exposed.
const { contextBridge, ipcRenderer } = require('electron');

const CHANNELS = ['state', 'dev:install', 'settings:load', 'settings:save', 'experimental:load', 'experimental:save', 'textures:info', 'textures:collect', 'textures:collectall',
                  'textures:pack', 'textures:stop', 'game:play', 'game:stop', 'pick', 'open', 'bench:info', 'bench:run',
                  'saves:info', 'saves:scan', 'saves:keys', 'saves:import', 'saves:restore',
                  'update:info', 'update:check', 'update:open'];
const EVENTS = ['game', 'pack', 'svc', 'bench', 'skins', 'cars'];
CHANNELS.push('mods:lobby','cars:list','cars:set-enabled','cars:remove-many','cars:import-zips');
CHANNELS.push('skins:vehicles','skins:paints','skins:list','skins:create','skins:load','skins:save','skins:activate','skins:disable','skins:reset', 'skins:remove', 'skins:export-zip', 'skins:import-zip','skins:open','skins:import');

contextBridge.exposeInMainWorld('launcher', {
    call: (channel, ...args) => {
        if (!CHANNELS.includes(channel)) throw new Error('unknown call ' + channel);
        return ipcRenderer.invoke(channel, ...args);
    },
    command: cmd => ipcRenderer.send('svc', cmd),
    on: (channel, fn) => {
        if (!EVENTS.includes(channel)) throw new Error('unknown event ' + channel);
        ipcRenderer.on(channel, (_, data) => fn(data));
    },
});
