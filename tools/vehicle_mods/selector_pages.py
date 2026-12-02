"""Build private production selector pages from the user's original assets."""
import argparse
import json
import re
from pathlib import Path

from make_pcmenu import Ed, END, write_pack, extract_psarc, sha
from make_lanmenu import acts_of, shift, PAGE_ENTER, PAGE_UPDATE
import importlib.util
_spec = importlib.util.spec_from_file_location('custom_row_grid', Path(__file__).with_name('grid_template.py'))
_grid = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_grid)
build = _grid.build
from page import Page


def prepare_inputs(gui, port, psarc=None, rpk=None):
    """Extract the exact entry pages registered by the native selector."""
    if psarc and rpk:
        raise ValueError('An extracted RPK destination must not override a supplied input')
    gui, port = Path(gui), Path(port)
    inputs = re.findall(r'\{ "(gui/[^"\n]+\.gui)"',
                        (port / 'vehicle_selector_pages.h').read_text(encoding='utf-8'))
    if not inputs or len(inputs) != len(set(inputs)):
        raise ValueError('Invalid native vehicle selector entry table')
    sources = {}
    for member in inputs:
        target = gui / ('gui_' + member[4:])
        if psarc:
            extract_psarc(psarc, '/' + member, target)
        if not target.is_file():
            raise FileNotFoundError(target)
        sources[target.name] = sha(target)
    rpk = Path(rpk) if rpk else gui / 'gui_textureresources_guivehiclethumbs.rpk'
    if psarc:
        extract_psarc(psarc, '/gui/textureresources/guivehiclethumbs.rpk', rpk)
    if not rpk.is_file():
        raise FileNotFoundError('Vehicle thumbnails missing; supply --vehicle-rpk with --gui')
    sources[rpk.name] = sha(rpk)
    return rpk, sources


def original_completion(source, slot=0x4C):
    ed = Ed(Page(source))
    entry, acts = acts_of(ed, 0, slot)
    return [('ExecuteFunction', ['NoCommandsActive'], [entry + 1])] + shift(acts, 1)


def build_all(gui, rpk, skin, out, slots=None):
    gui, out = Path(gui), Path(out)
    template = gui / 'gui_festivalguide-vehicleselect.gui'
    completions = {
        'vehicle-select-browse': (0, original_completion(gui / 'gui_garage-temp-vehiclespinner.gui')),
        'vehicle-select-race': (1, [
            ('ExecuteFunction', ['GetNumPushPages'], [1]),
            ('PopPage', ['currentReturnValue'], [2]),
            ('TransitionPage', ['loadscreen-popup', 'Undefined'], [END])]),
        'vehicle-select-lan': (2, [('TransitionBack', [], [END])]),
        'vehicle-select-online': (3, [('TransitionBack', [], [END])]),
        'vehicle-select-freeplay': (4, [
            ('ExecuteFunction', ['CreateFreePlayGame'], [1]),
            ('TransitionPage', ['loadscreen', 'Undefined'], [END])]),
    }
    for player in range(4):
        # One full grid per local player. Only the final confirmed choice may
        # call the original race creator; two/three-player games skip unused pages.
        name = 'vehicle-select-split%d' % (player + 1)
        next_page = 'vehicle-select-split%d' % (player + 2)
        completions[name] = (5 + player, [
            ('ExecuteFunction', ['VehicleSplitMore'], [1]),
            ('TestBoolean', [], [3, 2]),
            ('TransitionPage', [next_page, 'Undefined'], [END]),
            ('ExecuteFunction', ['VehicleSplitComplete'], [4]),
            ('TestBoolean', [], [END, 5]),
            ('ExecuteFunction', ['CreateFreePlayGame'], [6]),
            ('TransitionPage', ['loadscreen', 'Undefined'], [END])])
        if player == 3:
            completions[name][1][2] = ('ExecuteFunction', ['NoCommandsActive'], [END])
    for name, (context, completion) in completions.items():
        build(template, rpk, out, True, True, True, skin,
              page_name=name, context=context, completion=completion, custom_slots=slots,
              back=(original_completion(gui / 'gui_garage-temp-vehiclespinner.gui', 0x48) if context == 0 else
                    [('ExecuteFunction', ['NoCommandsActive'], [1]),
                     ('TestBoolean', [], [END, 2]),
                     ('TransitionPage', ['vehicle-select-split%d' % (context - 5), 'Undefined'], [END])]
                    if context > 5 else None))
    aliases = []
    sources = list(gui.glob('gui_motorstorm-vehicleselect*.gui')) + list(gui.glob('gui_festivalguide-vehicleselect*.gui'))
    sources += [gui / ('gui_' + n + '.gui') for n in
                ('garage-temp-vehiclespinner', 'wreckreation-custom-vehicleselect',
                 'wreckreation-split-screen-vehicleselect1',
                 'wreckreation-split-screen-vehicleselect2-horizontal',
                 'wreckreation-split-screen-vehicleselect2-vertical',
                 'wreckreation-split-screen-vehicleselect4')]
    for source in sources:
        if 'tutorial' in source.stem:
            continue
        name = source.stem[4:]
        destination = ('vehicle-select-browse' if name == 'garage-temp-vehiclespinner' else
                       'vehicle-select-online' if name == 'wreckreation-custom-vehicleselect' else
                       'vehicle-select-freeplay' if name == 'wreckreation-split-screen-vehicleselect1' else
                       'vehicle-select-split1' if name.startswith('wreckreation-split-screen-vehicleselect') else
                       'vehicle-select-race')
        # Same-length private alias; original disc input stays byte-identical.
        # 1- and 4-player names differ only in the final digit. Keep that
        # digit in the 4-player alias so it cannot replace the 1-player page.
        index = len(name) - (2 if name == 'wreckreation-split-screen-vehicleselect4' else 1)
        alias = name[:index] + 'z' + name[index + 1:]
        ed = Ed(Page(source))
        ed.children(None, [])
        ed.set_slot(0, PAGE_UPDATE, None)
        enter = [('TransitionPage', [destination, 'Undefined'], [END])]
        if destination == 'vehicle-select-split1':
            enter = [('ExecuteFunction', ['VehicleSplitReset'], [1]),
                     ('ExecuteFunction', ['SetSplitScreenRaceConfig', 'False'], [2])] + enter
        ed.set_slot(0, PAGE_ENTER, enter)
        write_pack(source, ed, out / 'gui' / (alias + '.gui'), alias)
        aliases.append({'path': 'gui/' + name + '.gui', 'at': 4 + index,
                        'orig': name[index], 'alias': alias + '.gui'})
    (out / 'vehicle-selector-manifest.json').write_text(json.dumps({'aliases': aliases,
        'pages': list(completions)}, indent=2), encoding='utf-8')
    return aliases


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--gui', required=True)
    parser.add_argument('--rpk', required=True)
    parser.add_argument('--skin', required=True)
    parser.add_argument('--out', required=True)
    args = parser.parse_args()
    build_all(args.gui, args.rpk, args.skin, args.out)
