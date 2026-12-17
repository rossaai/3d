# SPDX-License-Identifier: GPL-2.0-or-later
"""A live document inside one Blender: writes its state out, and takes others' changes in (README.md).

Requests are JSON files in IN, and answers are printed lines that start with ROSSA_LIVE. In the host's core `serve`
answers them until the process ends; in the editor's page a timer does.
"""
import ast
import contextlib
import io
import json
import os
import sys
import time
import traceback

import bpy

IN = '/tmp/rossa/live/in/'
OUT = '/tmp/rossa/live/out.blend'
WORK = '/work/document.blend'
STAND_IN = 'rossa-live'

GROUPS = {
    'OB': 'objects', 'ME': 'meshes', 'MA': 'materials', 'SC': 'scenes', 'CA': 'cameras', 'LA': 'lights', 'WO': 'worlds',
    'IM': 'images', 'TE': 'textures', 'NT': 'node_groups', 'GR': 'collections', 'CU': 'curves', 'CV': 'hair_curves',
    'AC': 'actions', 'AR': 'armatures', 'LT': 'lattices', 'KE': 'shape_keys', 'TX': 'texts', 'BR': 'brushes',
    'PL': 'palettes', 'LS': 'linestyles', 'VF': 'fonts', 'SO': 'sounds', 'SK': 'speakers', 'LP': 'lightprobes',
    'MB': 'metaballs', 'PA': 'particles', 'PT': 'pointclouds', 'VO': 'volumes', 'GP': 'grease_pencils',
    'MC': 'movieclips', 'MS': 'masks', 'CF': 'cache_files', 'PC': 'paint_curves',
}
GROUPS = {code: group for code, group in GROUPS.items() if hasattr(bpy.data, group)}
CODES = {group: code for code, group in GROUPS.items()}

# Set by the page: the person holds a mouse button or types in a field, which Python cannot see.
hands = {'full': False}


def say(message):
    print('ROSSA_LIVE ' + json.dumps(message, default=repr), file=sys.__stdout__, flush=True)


# ID types by their group, from Blender's own names.
KINDS = {
    'OBJECT': 'objects', 'MESH': 'meshes', 'MATERIAL': 'materials', 'SCENE': 'scenes', 'CAMERA': 'cameras',
    'LIGHT': 'lights', 'WORLD': 'worlds', 'IMAGE': 'images', 'TEXTURE': 'textures', 'NODETREE': 'node_groups',
    'COLLECTION': 'collections', 'CURVE': 'curves', 'CURVES': 'hair_curves', 'ACTION': 'actions',
    'ARMATURE': 'armatures', 'LATTICE': 'lattices', 'TEXT': 'texts', 'BRUSH': 'brushes', 'PALETTE': 'palettes',
    'LINESTYLE': 'linestyles', 'FONT': 'fonts', 'SOUND': 'sounds', 'SPEAKER': 'speakers', 'LIGHT_PROBE': 'lightprobes',
    'META': 'metaballs', 'PARTICLE': 'particles', 'POINTCLOUD': 'pointclouds', 'VOLUME': 'volumes',
    'GREASEPENCIL': 'grease_pencils', 'GREASEPENCIL_V3': 'grease_pencils', 'MOVIECLIP': 'movieclips', 'MASK': 'masks',
    'CACHEFILE': 'cache_files', 'PAINTCURVE': 'paint_curves', 'KEY': 'shape_keys',
}


def own(group, name):
    """A datablock of this file, not of a library."""
    return getattr(bpy.data, group).get((name, None))


def tools():
    """Whether a tool runs: a grab, a brush stroke, a render or a bake. It holds on to what it works on."""
    if any(len(w.modal_operators) for w in bpy.context.window_manager.windows):
        return True
    return not bpy.app.background and any(map(bpy.app.is_job_running, ('RENDER', 'OBJECT_BAKE')))


def busy():
    """What must not be replaced under the person: everything ('*') while a tool runs, else what is being edited."""
    if hands['full'] or tools():
        return '*'
    held = []
    for o in bpy.data.objects:
        if o.mode == 'OBJECT':
            continue
        held.append('OB' + o.name)
        data = o.data
        if data:
            held.append(CODES[KINDS[data.id_type]] + data.name)
            if getattr(data, 'shape_keys', None):
                held.append('KE' + data.shape_keys.name)
        # Painting writes into the images of the material, and weights and particles into the object above.
        if o.mode == 'TEXTURE_PAINT':
            for slot in o.material_slots:
                if not slot.material:
                    continue
                held.append('MA' + slot.material.name)
                for image in slot.material.texture_paint_images:
                    if image:
                        held.append('IM' + image.name)
    return held


def pack():
    """Painted pixels are only in memory until they are packed, and then they travel."""
    for image in bpy.data.images:
        if not image.library and image.is_dirty and image.source in {'FILE', 'GENERATED', 'TILED'}:
            try:
                image.pack()
            except RuntimeError:
                pass


def write(path=OUT):
    """This Blender's whole state, uncompressed. A save that is not a copy also clears `bpy.data.is_dirty`."""
    began = time.perf_counter()
    pack()
    if bpy.app.background:
        bpy.ops.wm.save_as_mainfile(filepath=path, copy=True, compress=False, check_existing=False, relative_remap=False)
    else:
        bpy.ops.wm.save_as_mainfile(filepath=WORK, copy=False, compress=False, check_existing=False, relative_remap=False)
        path = WORK
    return {'path': path, 'ms': round((time.perf_counter() - began) * 1000, 1)}


def selection():
    """What each view layer has selected and active, by name: replacing an object drops it."""
    return [
        (s.name, v.name, v.objects.active.name if v.objects.active else None, [o.name for o in v.objects if o.select_get(view_layer=v)])
        for s in bpy.data.scenes if not s.library for v in s.view_layers
    ]


def select(kept):
    for scene, layer, active, names in kept:
        s = own('scenes', scene)
        v = s.view_layers.get(layer) if s else None
        if v is None:
            continue
        names = set(names)
        for o in v.objects:
            want = o.name in names
            if o.select_get(view_layer=v) != want:
                o.select_set(want, view_layer=v)
        found = v.objects.get(active) if active else None
        if v.objects.active != found:
            v.objects.active = found


def hide(scene, layers):
    for v in scene.view_layers:
        names = set(layers.get(v.name, ()))
        for o in v.objects:
            want = o.name in names
            if o.hide_get(view_layer=v) != want:
                o.hide_set(want, view_layer=v)


def take(plan):
    """Puts others' datablocks in place of this Blender's own. See `planTake` in blend.mjs for the plan."""
    kept = selection()
    want = {}
    for key in plan['names']:
        if key[:2] in GROUPS:
            want.setdefault(GROUPS[key[:2]], []).append(key[2:])
    olds = {(group, name): own(group, name) for group, names in want.items() for name in names}
    doomed = []
    for key in plan['gone']:
        item = own(GROUPS[key[:2]], key[2:]) if key[:2] in GROUPS else None
        if item:
            doomed.append(item)
    if plan['library']:
        with bpy.data.libraries.load(plan['library'], link=False) as (_, there):
            for group, names in want.items():
                setattr(there, group, list(names))
        stands = []
        for group in GROUPS.values():
            for item in getattr(bpy.data, group):
                if item.library and STAND_IN in item.library.filepath:
                    stands.append((group, item))
        for group, item in stands:
            # Its own name, or the same datablock of a library, as Blender's bundled brushes are.
            real = own(group, item.name) or next((x for x in getattr(bpy.data, group) if x.name == item.name and x != item and x.library and STAND_IN not in x.library.filepath), None)
            if real is not None:
                item.user_remap(real)
        fresh = {(group, name): item for group, names in want.items() for name, item in zip(names, getattr(there, group)) if item is not None}
        if stands:
            doomed.append(stands[0][1].library)
            doomed.extend(item for _, item in stands)
        for key, item in fresh.items():
            old = olds[key]
            if old is None:
                continue
            old.user_remap(item)
            doomed.append(old)
            if getattr(old, 'shape_keys', None):
                doomed.append(old.shape_keys)
    else:
        fresh = {}
    if doomed:
        bpy.data.batch_remove(list(dict.fromkeys(doomed)))
    for (group, name), item in fresh.items():
        if item.name != name:
            item.name = name
        key = CODES[group] + name
        if key in plan['shapes'] and getattr(item, 'shape_keys', None):
            item.shape_keys.name = plan['shapes'][key]
        # What nothing uses yet would be gone with the next undo step.
        if item.users == 0 and group in ('texts', 'actions'):
            item.use_extra_user = True
    for key, held in plan['holds'].items():
        owner = own(GROUPS[key[:2]], key[2:])
        if owner is None:
            continue
        to = owner.collection if key[:2] == 'SC' else owner
        for name in held['drop']:
            item = to.children.get(name)
            if item:
                to.children.unlink(item)
        for name in held['unlink']:
            item = to.objects.get(name)
            if item:
                to.objects.unlink(item)
        for name in held['add']:
            item = own('collections', name)
            if item and item.name not in to.children:
                to.children.link(item)
        for name in held['link']:
            item = own('objects', name)
            if item and item.name not in to.objects:
                to.objects.link(item)
    for name, layers in plan['hidden'].items():
        scene = own('scenes', name)
        if scene:
            hide(scene, layers)
    select(kept)
    bpy.context.view_layer.update()


def is_dirty():
    return bpy.data.is_dirty


def answer_take(request):
    held = busy()
    if held == '*':
        return {'busy': True}
    if not bpy.app.background and is_dirty():
        return {'dirty': True}
    keys = [*request['names'], *request['gone'], *request['holds']]
    stay = [key for key in keys if key in held]
    if stay:
        return {'held': held}
    began = time.perf_counter()
    take(request)
    if not bpy.app.background:
        # One history for everyone: undoing after someone's change takes that change back, as it always did here.
        with bpy.context.temp_override(**window()):
            bpy.ops.ed.undo_push(message=request.get('who') or 'Change by someone else')
            for area in bpy.context.screen.areas:
                area.tag_redraw()
    return {'took': True, 'ms': round((time.perf_counter() - began) * 1000, 1), 'out': write()}


def window():
    w = bpy.context.window_manager.windows[0]
    found = {'window': w, 'screen': w.screen}
    area = next((a for a in w.screen.areas if a.type == 'VIEW_3D'), None)
    if area:
        found.update(area=area, region=next(r for r in area.regions if r.type == 'WINDOW'))
    return found


def run(code, scope):
    """The same Python as blender -b; the last expression is the result."""
    out, answer = io.StringIO(), {}
    try:
        tree = ast.parse(code, '<python.run>')
        last = tree.body.pop() if tree.body and isinstance(tree.body[-1], ast.Expr) else None
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            exec(compile(tree, '<python.run>', 'exec'), scope)
            if last is not None:
                answer['result'] = eval(compile(ast.Expression(last.value), '<python.run>', 'eval'), scope)
    except BaseException as error:
        answer['error'] = ''.join(traceback.format_exception(type(error), error, error.__traceback__.tb_next if error.__traceback__ else None))
    answer['stdout'] = out.getvalue()
    return answer


handlers = {'take': answer_take, 'write': lambda request: {'out': write()}}


def poll():
    """Answers what waits. Gives whether there was anything."""
    names = sorted(name for name in os.listdir(IN) if name.endswith('.json'))
    for name in names:
        path = IN + name
        with open(path) as f:
            request = json.load(f)
        os.remove(path)
        answer = {}
        try:
            answer = handlers[request['op']](request)
        except BaseException:
            answer = {'failed': traceback.format_exc()}
        if 'id' in request:
            say({'id': request['id'], **(answer or {})})
    return bool(names)
