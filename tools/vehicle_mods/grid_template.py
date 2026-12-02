"""Private visual probe: display original thumbnail resources in eight rows.

Selection is enabled only with the guarded native commit diagnostic. The
source GUI and thumbnail RPK are local game data; the page must stay private.
"""
import argparse
import os
import re
from pathlib import Path

from make_pcmenu import Ed, END, find, write_pack
from make_lanmenu import ACCEPT, GAIN, INIT, LEFT, RIGHT, UPDATE, PAGE_ENTER, chain, shift
from page import Page

CLASSES = ('bike', 'atv', 'buggy', 'rallycar', 'racetruck',
           'mudplugger', 'bigrig', 'monster', 'custom')
CLASS_LABELS = ('BIKES', 'ATVS', 'BUGGIES', 'RALLY CARS', 'RACING TRUCKS',
                'MUDPLUGGERS', 'BIG RIGS', 'MONSTER TRUCKS', 'CUSTOM')


def thumbnails(path):
    data = Path(path).read_bytes()
    return sorted({m.decode('ascii') for m in re.findall(
        rb'[a-z]+[0-9]+_LV[0-9]+_thumb\.dds', data)})


def build(gui, rpk, out, dynamic=False, selectable=False, paint_test=False, skin=None,
          page_name='wreckreation-lan', context=None, completion=None, back=None, custom_slots=None):
    occupied = sorted(custom_slots if custom_slots is not None else range(4))
    if not occupied or any(c not in range(32) for c in occupied): raise ValueError('Invalid occupied custom slots')
    available = thumbnails(rpk)
    p = Page(gui)
    ed = Ed(p)
    source = find(p, 'bike01' if selectable else 'bikeimage')
    cells = []
    for row, cls in enumerate(CLASSES):
        # One livery per model in this visual probe.
        images = []
        seen = set()
        for name in available:
            match = re.fullmatch('(' + cls + r'[0-9]+)_LV[0-9]+_thumb\.dds', name)
            if match and match.group(1) not in seen:
                seen.add(match.group(1))
                images.append(name)
        if cls == 'custom': images = [''] * 4
        for col, name in enumerate(images[:4]):
            widget_name = 'VEHICLE_GRID_%d_%d' % (row, col)
            x = (-0.418 + col * 0.228) if skin else (-0.40 + col * 0.22)
            y = (0.5086754713369701 - row * 0.14238683127572016) if skin else (0.51 - row * 0.14)
            w = ed.widget(source, name=widget_name, x=x, y=y)
            geo = ed.u(w)
            ed.putf(geo + 8, 0.0889917695473251); ed.putf(geo + 12, 0.07119341563786008)
            ed.set_slot(w, UPDATE, None)
            if selectable:
                # These handlers are probe-only; a missing commit callback
                # keeps acceptance from changing the real game state.
                # Reuse the original bike widget's focus scale animation for
                # each grid item; it is stored in this original page pack.
                ed.set_slot(w, UPDATE, [
                    ('SetChannelValue', ['0.0889917695473251', 'currentWidget', 'ScaleX'], [1]),
                    ('SetChannelValue', ['0.07119341563786008', 'currentWidget', 'ScaleY'], [END])])
                focus_actions = [
                    ('ExecuteFunction', ['VehicleGridFocus', str(row * 4 + col)], [1]),
                    ('ExecuteFunction', ['VehiclePreviewImage'], [2]),
                    ('ExecuteFunction', ['SetBitmapWidget', page_name + '.gui', 'VEHICLE_PREVIEW', 'currentReturnValue'], [END])]
                if skin:
                    focus_actions[-1] = (focus_actions[-1][0], focus_actions[-1][1], [3])
                    focus_actions += [('SetChannelValue', [str(x), 'VEHICLE_FOCUS_FRAME', 'TranslateX'], [4]),
                                      ('SetChannelValue', [str(y), 'VEHICLE_FOCUS_FRAME', 'TranslateY'], [5]),
                                      ('SetChannelValue', ['1', 'VEHICLE_FOCUS_FRAME', 'Visibility'], [END])]
                ed.set_slot(w, GAIN, focus_actions)
                ed.set_slot(w, 0x44, [('SetChannelValue', ['0.0889917695473251', 'currentWidget', 'ScaleX'], [1]),
                                      ('SetChannelValue', ['0.07119341563786008', 'currentWidget', 'ScaleY'], [END])])
                accept = [
                    ('ExecuteFunction', ['NoCommandsActive'], [1]),
                    ('TestBoolean', [], [END, 2]),
                    ('ExecuteFunction', ['VehicleGridPick', str(row * 4 + col)], [3]),
                    ('ExecuteFunction', ['VehicleChoiceCommitted'], [4]),
                    ('TestBoolean', [], [END, 5]),
                    ('TransitionBack', [], [END])]
                if completion:
                    accept = accept[:5] + shift(completion, 5)
                ed.set_slot(w, ACCEPT, accept)
                if context is not None:
                    # Disabled vehicles retain focus and their lock reason.
                    # The commit gate independently validates eligibility.
                    ed.set_slot(w, UPDATE, [
                        ('SetChannelValue', ['0.0889917695473251', 'currentWidget', 'ScaleX'], [1]),
                        ('SetChannelValue', ['0.07119341563786008', 'currentWidget', 'ScaleY'], [2]),
                        ('ExecuteFunction', ['VehicleEnabled%d%d' % (row, col)], [3]),
                        ('TestBoolean', [], [4, 5]),
                        ('SetChannelValue', ['0.30', 'currentWidget', 'Visibility'], [END]),
                        ('SetChannelValue', ['1', 'currentWidget', 'Visibility'], [END])])
                for slot, r, c in ((LEFT, row, max(0, col - 1)),
                                   (RIGHT, row, min(3, col + 1)),
                                   (0x54, max(0, row - 1), col),
                                   (0x58, min(8, row + 1), col)):
                    ed.set_slot(w, slot, [('TransitionPage', ['Undefined', 'VEHICLE_GRID_%d_%d' % (r, c)], [END])])
                for slot, direction in ((LEFT, 0), (RIGHT, 1)):
                    if (slot == LEFT and col != 0) or (slot == RIGHT and col != 3):
                        continue
                    scroll = [[('ExecuteFunction', ['VehicleGridScroll', str(row * 2 + direction)], [END])]]
                    for c in range(4):
                        scroll.append([
                            ('ExecuteFunction', ['VehicleImg%d%d' % (row, c)], [1]),
                            ('ExecuteFunction', ['SetBitmapWidget', page_name + '.gui',
                                                 'VEHICLE_GRID_%d_%d' % (row, c), 'currentReturnValue'], [END])])
                    scroll.append([
                        ('ExecuteFunction', ['VehicleGridFocus', str(row * 4 + col)], [1]),
                        ('ExecuteFunction', ['VehiclePreviewImage'], [2]),
                        ('ExecuteFunction', ['SetBitmapWidget', page_name + '.gui', 'VEHICLE_PREVIEW', 'currentReturnValue'], [END])])
                    ed.set_slot(w, slot, [
                        ('ExecuteFunction', ['NoCommandsActive'], [1]),
                        ('TestBoolean', [], [END, 2])] + shift(chain(*scroll), 2))
            if selectable and row == 8:
                ed.set_slot(w, UPDATE, [
                    ('ExecuteFunction', ['VehicleCustomCell%d' % col], [1]),
                    ('TestBoolean', [], [2, 4]),
                    ('SetChannelValue', ['0', 'currentWidget', 'Visibility'], [3]),
                    ('SetNotSelectable', ['currentWidget'], [END]),
                    ('SetSelectable', ['currentWidget'], [5]),
                    ('ExecuteFunction', ['VehicleEnabled8%d' % col], [6]),
                    ('TestBoolean', [], [7, 8]),
                    ('SetChannelValue', ['0.30', 'currentWidget', 'Visibility'], [END]),
                    ('SetChannelValue', ['1', 'currentWidget', 'Visibility'], [END])])
            if selectable and row == 7:
                ed.set_slot(w, 0x58, [
                    ('ExecuteFunction', ['VehicleCustomVisible'], [1]),
                    ('TestBoolean', [], [2, 3]),
                    ('TransitionPage', ['Undefined', widget_name], [END]),
                    ('TransitionPage', ['Undefined', 'VEHICLE_GRID_8_%d' % min(col, len(occupied)-1, 3)], [END])])
            if selectable and row == 8 and len(occupied) < 4:
                ed.set_slot(w, RIGHT, [('TransitionPage', ['Undefined', 'VEHICLE_GRID_8_%d' % min(col+1, len(occupied)-1)], [END])])
            if dynamic:
                # VehicleTitle triggers the bounded, opt-in original catalog probe.
                acts = [('ExecuteFunction', ['VehicleTitle'], [1]),
                        ('ExecuteFunction', ['VehicleImg%d%d' % (row, col)], [2]),
                        ('ExecuteFunction', ['SetBitmapWidget', page_name + '.gui', widget_name, 'currentReturnValue'], [END])]
            else:
                acts = [('ExecuteFunction', ['SetBitmapWidget', page_name + '.gui', widget_name, name], [END])]
            if row == 8:
                acts[-1] = (acts[-1][0], acts[-1][1], [len(acts)])
                acts += [('SetChannelValue', ['0', 'currentWidget', 'Visibility'], [len(acts)+1]),
                         ('SetNotSelectable', ['currentWidget'], [END])]
            ed.set_slot(w, INIT, acts)
            cells.append(w)
        print(cls, len(images), 'models with a thumbnail')
    if selectable:
        parent = ed.widget(find(p, 'Class_select_black_bar'), keep_children=False)
        geo = ed.u(parent)
        ed.putf(geo, 0); ed.putf(geo + 4, 0); ed.putf(geo + 8, 1); ed.putf(geo + 12, 1)
        if skin:
            # Keep the original input hierarchy without drawing its old bar.
            ed.put(ed.u(parent + 0x84), END)
        ed.children(parent, cells)
        labels = []
        for row, label in enumerate(CLASS_LABELS):
            y = (0.8386754713369702 - row * 0.14238683127572016) if skin else (0.84 - row * 0.14)
            w = ed.widget(find(p, 'Speed'), name='VEHICLE_CLASS_%d' % row, x=-0.65, y=y)
            ed.set_slot(w, INIT, [('ExecuteFunction', ['VehicleClass%d' % row], [1]),
                                  ('SetChannelValue', ['currentReturnValue', 'currentWidget', 'text'], [END])])
            ed.set_slot(w, UPDATE, [('ExecuteFunction', ['VehicleClass%d' % row], [1]),
                                    ('SetChannelValue', ['currentReturnValue', 'currentWidget', 'text'], [2]),
                                    ('SetNotSelectable', ['currentWidget'], [END])])
            if row == 8:
                ed.set_slot(w, INIT, [
                    ('ExecuteFunction', ['VehicleClass8'], [1]),
                    ('SetChannelValue', ['currentReturnValue', 'currentWidget', 'text'], [2]),
                    ('SetChannelValue', ['0', 'currentWidget', 'Visibility'], [3]),
                    ('SetNotSelectable', ['currentWidget'], [END])])
                ed.set_slot(w, UPDATE, [
                    ('ExecuteFunction', ['VehicleCustomVisible'], [1]),
                    ('TestBoolean', [], [2, 3]),
                    ('SetChannelValue', ['0', 'currentWidget', 'Visibility'], [4]),
                    ('SetChannelValue', ['1', 'currentWidget', 'Visibility'], [4]),
                    ('SetNotSelectable', ['currentWidget'], [END])])
            labels.append(w)
        preview = ed.widget(find(p, 'bikeimage'), name='VEHICLE_PREVIEW', x=0.67, y=0.0 if skin else 0.17)
        geo = ed.u(preview); ed.putf(geo + 8, 0.22 if skin else 0.22); ed.putf(geo + 12, 0.22 if skin else 0.27)
        ed.set_slot(preview, INIT, [('ExecuteFunction', ['VehiclePreviewImage'], [1]),
                                     ('ExecuteFunction', ['SetBitmapWidget', page_name + '.gui', 'VEHICLE_PREVIEW', 'currentReturnValue'], [END])])
        ed.set_slot(preview, UPDATE, None)
        if skin:
            title = ed.widget(find(p, 'Speed'), name='VEHICLE_GRID_TITLE', x=0.70, y=1.11)
            ed.set_slot(title, INIT, [('ExecuteFunction', ['VehicleTitle'], [1]),
                                    ('SetChannelValue', ['currentReturnValue', 'currentWidget', 'text'], [END])])
            ed.set_slot(title, UPDATE, [('SetNotSelectable', ['currentWidget'], [END])])
            if context is not None and context >= 5:
                ed.set_slot(title, UPDATE, [
                    ('SetNotSelectable', ['currentWidget'], [1]),
                    ('ExecuteFunction', ['VehicleTitle'], [2]),
                    ('SetChannelValue', ['currentReturnValue', 'currentWidget', 'text'], [END])])
        else:
            title = ed.widget(find(p, 'Class_select_header'), name='VEHICLE_GRID_TITLE', x=0.60, y=0.78)
            geo = ed.u(title); ed.putf(geo + 8, 0.32); ed.putf(geo + 12, 0.10)
            ed.set_slot(title, INIT, None); ed.set_slot(title, UPDATE, None)
            if context is not None and context >= 5:
                ed.set_slot(title, INIT, [('ExecuteFunction', ['VehicleTitle'], [1]),
                    ('SetChannelValue', ['currentReturnValue', 'currentWidget', 'text'], [END])])
                ed.set_slot(title, UPDATE, [
                    ('SetNotSelectable', ['currentWidget'], [1]),
                    ('ExecuteFunction', ['VehicleTitle'], [2]),
                    ('SetChannelValue', ['currentReturnValue', 'currentWidget', 'text'], [END])])
        hint = ed.widget(find(p, 'Speed' if skin else 'Info Box 1 text'), name='VEHICLE_GRID_HELP',
                         x=-0.48 if skin else None, y=-0.53 if skin else None)
        ed.set_slot(hint, INIT, [('ExecuteFunction', ['VehicleHint'], [1]),
                                 ('SetChannelValue', ['currentReturnValue', 'currentWidget', 'text'], [END])])
        ed.set_slot(hint, UPDATE, [('ExecuteFunction', ['VehicleHint'], [1]),
                                   ('SetChannelValue', ['currentReturnValue', 'currentWidget', 'text'], [2]),
                                   ('SetNotSelectable', ['currentWidget'], [END])])
        if context is not None:
            status = ed.widget(find(p, 'Speed'), name='VEHICLE_STATUS', x=0.40, y=-0.32)
            ed.set_slot(status, INIT, None)
            ed.set_slot(status, UPDATE, [('ExecuteFunction', ['VehicleFocusInfo'], [1]),
                ('SetChannelValue', ['currentReturnValue', 'currentWidget', 'text'], [2]),
                ('SetNotSelectable', ['currentWidget'], [END])])
            labels.append(status)
        if skin:
            backdrop = ed.widget(find(p, 'Class_select_header'), name='VEHICLE_MENU_SKIN', x=0, y=0, keep_children=False)
            ed.put(backdrop + 0x2C, 0); ed.ptr(backdrop + 0x30, 0)
            geo = ed.u(backdrop); ed.putf(geo + 8, 1); ed.putf(geo + 12, 1)
            bitmap = ed.u(backdrop + 0x84)
            ed.putf(bitmap + 16, 1920 / 2048); ed.putf(bitmap + 20, 1080 / 2048)
            ed.set_slot(backdrop, INIT, None); ed.set_slot(backdrop, UPDATE, None)
            focus = ed.widget(source, name='VEHICLE_FOCUS_FRAME', x=-0.418, y=0.5086754713369701)
            ed.ptr(focus + 0x84, ed.copy(ed.u(find(p, 'Class_select_arrows_small') + 0x84), 0x20))
            geo = ed.u(focus); ed.putf(geo + 8, 0.12); ed.putf(geo + 12, 0.08049058798412803)
            bitmap = ed.u(focus + 0x84); ed.putf(bitmap + 8, 0); ed.putf(bitmap + 12, 0); ed.putf(bitmap + 16, 1); ed.putf(bitmap + 20, 192 / 256)
            for slot in (GAIN, ACCEPT, LEFT, RIGHT, 0x40, 0x44, 0x48, 0x54, 0x58, 0x5C, 0x60):
                ed.set_slot(focus, slot, None)
            ed.set_slot(focus, INIT, [
                ('SetChannelValue', ['0', 'currentWidget', 'Visibility'], [1]),
                ('SetNotSelectable', ['currentWidget'], [END])])
            ed.set_slot(focus, UPDATE, [('SetNotSelectable', ['currentWidget'], [END])])
            ed.children(parent, [focus] + cells)
            ed.children(None, [backdrop, parent, preview, title] + labels + [hint])
        else:
            ed.children(None, [ed.widget(find(p, 'BGMovie')), parent, preview, title] + labels +
                              [ed.widget(find(p, 'info_bar')), hint])
    else:
        ed.children(None, cells)
    enter = [('ExecuteFunction', ['LoadGUIImageResource', 'guivehiclethumbs', page_name], [END])]
    if selectable:
        enter = [('ExecuteFunction', ['LoadGUIImageResource', 'guivehiclethumbs', page_name], [1]),
                 ('ExecuteFunction', ['LoadGUIImageResource', 'guivehicles', page_name], [2])]
        if context is not None:
            enter += [('ExecuteFunction', ['VehiclePolicyBegin', str(context)], [3])]
            if context == 1:
                for cls, name in enumerate(('Bike','Atv','Buggy','RallyCar','RaceTruck','Mudplugger','BigRig','Monster')):
                    i = len(enter)
                    enter += [('ExecuteFunction', ['GetSelectedTicket'], [i+1]),
                              ('ExecuteFunction', ['TicketClassSelectable', name, 'currentReturnValue'], [i+2]),
                              ('ExecuteFunction', ['VehicleAllow%d' % cls, 'currentReturnValue'], [i+3])]
            i = len(enter)
            enter += [('ExecuteFunction', ['VehicleOpen'], [i+1]),
                      ('ExecuteFunction', ['VehicleAutoCommitted'], [i+2]),
                      ('TestBoolean', [], [i+3, i+4]),
                      ('ExecuteFunction', ['NoCommandsActive'], [END])]
            # Replace the true branch with the original completion sequence.
            if completion:
                enter += shift(completion, len(enter))
            else:
                enter += [('TransitionBack', [], [END])]
            refresh = len(enter)
            enter[i+3] = ('ExecuteFunction', ['NoCommandsActive'], [refresh])
            for row in range(9):
                for col in range(4):
                    n = len(enter)
                    enter += [('ExecuteFunction', ['VehicleImg%d%d' % (row,col)], [n+1]),
                              ('ExecuteFunction', ['SetBitmapWidget', page_name+'.gui',
                               'VEHICLE_GRID_%d_%d' % (row,col), 'currentReturnValue'], [n+2])]
        i = len(enter)
        enter += [('ExecuteFunction', ['VehicleInitialFocus'], [i+1])]
        # TransitionPage's widget parameter is literal. Select a fixed target
        # with the game's string test rather than passing currentReturnValue.
        for row in range(9):
            for col in range(4):
                target = 'VEHICLE_GRID_%d_%d' % (row, col)
                index = len(enter)
                enter += [('TestIfStringsEqual', ['currentReturnValue', target], [index + 2, index + 1]),
                          ('TransitionPage', ['Undefined', target], [END])]
        enter.append(('TransitionPage', ['Undefined', 'VEHICLE_GRID_0_0'], [END]))
    ed.set_slot(0, PAGE_ENTER, enter)
    if selectable:
        # Remove the inherited garage-viewer shortcut. This private page uses
        # its page-level Square handler for paint; Cross remains selection.
        ed.set_slot(0, 0x40, None)
        ed.set_slot(0, 0x44, None)
        if paint_test:
            paint = [[('ExecuteFunction', ['VehicleGridPaint', '36'], [END])]]
            # Refresh only on a paint press, not on every GUI update. The
            # native callback changes the focused vehicle alone.
            for row in range(9):
                for col in range(4):
                    paint.append([
                        ('ExecuteFunction', ['VehicleImg%d%d' % (row, col)], [1]),
                            ('ExecuteFunction', ['SetBitmapWidget', page_name + '.gui',
                                             'VEHICLE_GRID_%d_%d' % (row, col), 'currentReturnValue'], [END])])
            paint.append([
                ('ExecuteFunction', ['VehiclePreviewImage'], [1]),
                ('ExecuteFunction', ['SetBitmapWidget', page_name + '.gui', 'VEHICLE_PREVIEW', 'currentReturnValue'], [END])])
            ed.set_slot(0, 0x44, [
                ('ExecuteFunction', ['NoCommandsActive'], [1]),
                ('TestBoolean', [], [END, 2])] + shift(chain(*paint), 2))
    filename = page_name if context is not None else 'vehicle-grid-probe'
    if context is not None:
        # Use the original page Back action rather than its obsolete viewer shortcut.
        ed.set_slot(0, 0x48, back or [('TransitionBack', [], [END])])
    write_pack(gui, ed, os.path.join(out, 'gui', filename + '.gui'), filename)
    if skin:
        from vehicle_skin import embed_skin
        size = embed_skin(os.path.join(out, 'gui', filename + '.gui'), skin)
        print('embedded menu skin:', size, 'bytes')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--gui', required=True)
    parser.add_argument('--rpk', required=True)
    parser.add_argument('--out', required=True)
    parser.add_argument('--dynamic', action='store_true')
    parser.add_argument('--selectable', action='store_true')
    parser.add_argument('--paint-test', action='store_true', help='private diagnostic: Square cycles paint; Cross selects')
    parser.add_argument('--skin', help='local background artwork PNG (private generated pack)')
    args = parser.parse_args()
    if args.selectable and not args.dynamic:
        parser.error('--selectable requires --dynamic')
    if args.paint_test and not args.selectable:
        parser.error('--paint-test requires --selectable')
    if args.skin and not args.selectable:
        parser.error('--skin requires --selectable')
    build(args.gui, args.rpk, args.out, args.dynamic, args.selectable, args.paint_test, args.skin)
