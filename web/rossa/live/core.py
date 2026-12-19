# SPDX-License-Identifier: GPL-2.0-or-later
"""The host's Blender: no window, and only agents work in it. Runs inside `blender -b --python` until it ends."""
import json
import math
import os
import re
import sys
import time
import traceback

import bpy

sys.path.insert(0, '/rossa')
import live
import rossa_addons

NAME = {'file': 'document.web.blend'}
scope = {'__name__': '__main__', 'bpy': bpy}
seen = {'files': {}}


def files():
    found = {}
    for top in ('/work', '/home/web_user', '/tmp/rossa/rendered'):
        for root, dirs, names in os.walk(top):
            dirs[:] = [d for d in dirs if not d.startswith('.')]
            for name in names:
                path = os.path.join(root, name)
                if name.startswith('.') or name.endswith('.blend1') or path == '/work/' + NAME['file']:
                    continue
                try:
                    info = os.stat(path)
                except OSError:
                    continue
                found[path] = (info.st_size, info.st_mtime)
    return found


def written():
    """The files a script wrote since the last look: the agent gets them with its answer."""
    now = files()
    new = [path for path, info in now.items() if seen['files'].get(path) != info and info[0] > 0]
    seen['files'] = now
    return new


def settle():
    """What a script may leave that a file cannot hold or another participant must not see."""
    for o in bpy.data.objects:
        if o.mode != 'OBJECT':
            with bpy.context.temp_override(active_object=o, object=o):
                bpy.ops.object.mode_set(mode='OBJECT')


def settle_in():
    """Scripts read the file's own name, and one that saves writes here, not to the person's file. The document is
    the host's, so this copy only takes memory."""
    home = '/work/' + NAME['file']
    bpy.ops.wm.save_as_mainfile(filepath=home, copy=False, compress=False, check_existing=False)
    open(home, 'wb').close()


def opened(request):
    # Python in the file (its text blocks, its drivers) does not run because the file was opened.
    bpy.ops.wm.open_mainfile(filepath=request['path'], load_ui=False, use_scripts=False)
    os.remove(request['path'])
    NAME['file'] = request['name']
    settle_in()
    bpy.context.preferences.edit.undo_memory_limit = 128
    bpy.ops.ed.undo_push(message='Opened')
    seen['files'] = files()
    return {'out': live.write()}


def ran(request):
    bpy.ops.ed.undo_push(message='Before ' + request.get('who', 'an agent'))
    saved = {}

    def note(path, *args):
        saved[path] = True

    bpy.app.handlers.save_post.append(note)
    try:
        answer = live.run(request['code'], dict(scope))
    finally:
        if note in bpy.app.handlers.save_post:
            bpy.app.handlers.save_post.remove(note)
    settle()
    if bpy.data.filepath != '/work/' + NAME['file']:
        # A script that starts from an empty scene or opens another file puts that in this document.
        settle_in()
    elif saved:
        open(bpy.data.filepath, 'wb').close()
    if saved.get('/work/' + NAME['file']):
        answer['saved'] = 'The open project saves itself: every change is written to the file as you make it.'
    exports = written()
    empty = [path for path in exports if holds_nothing(path)]
    for path in empty:
        os.remove(path)
    exports = [path for path in exports if path not in empty]
    if exports:
        answer['exports'] = exports
    if empty:
        answer['error'] = (answer['error'] + '\n' if 'error' in answer else '') + ', '.join(map(os.path.basename, empty)) + (
            " held no geometry, so it was not written. STL and PLY leave out objects hidden for renders (hide_render): "
            "export with evaluation_mode='DAG_EVAL_VIEWPORT', or set hide_render to False.")
    return {'answer': answer, 'out': live.write(), 'selected': [o.name for o in bpy.context.view_layer.objects if o.select_get()][:64]}


def holds_nothing(path):
    """Blender answers FINISHED for a model file with nothing in it."""
    kind = os.path.splitext(path)[1].lower()
    if kind not in ('.stl', '.ply', '.obj'):
        return False
    with open(path, 'rb') as f:
        head = f.read(4096)
    if kind == '.ply':
        return b'element vertex 0' in head
    if kind == '.obj':
        return not re.search(rb'(^|\n)v ', open(path, 'rb').read())
    return os.path.getsize(path) == 84 or (head.startswith(b'solid') and b'facet' not in head)


def moved_by(item):
    data = getattr(item, 'animation_data', None)
    return data.action.name if data and data.action else None


def above(o):
    while o := o.parent:
        yield o


def character(top):
    """What an agent needs to know of a character before it poses or animates it."""
    parts = [top, *top.children_recursive]
    rigs = list(dict.fromkeys(rig for o in parts for rig in (o if o.type == 'ARMATURE' else o.find_armature(),) if rig))
    faces = [(o.name, o.data.shape_keys) for o in parts if getattr(o.data, 'shape_keys', None)]
    actions = [moved_by(item) for item in [*rigs, *(keys for _, keys in faces)]]
    return {'name': top.name, 'rigs': [{'name': rig.name, 'bones': len(rig.data.bones)} for rig in rigs],
            'shapeKeys': {name: len(keys.key_blocks) for name, keys in faces}, 'actions': list(dict.fromkeys(filter(None, actions)))}


def characters(scene):
    """The objects that carry `rossa_character` or `rossa_dna`, without the ones that are part of another."""
    marked = lambda o: 'rossa_character' in o or 'rossa_dna' in o
    return [character(o) for o in scene.objects if marked(o) and not any(marked(each) for each in above(o))]


def inspect(request):
    scene = bpy.context.scene
    answer = {'file': NAME['file'], 'scene': scene.name, 'frame': scene.frame_current, 'objects': [
        {'name': o.name, 'type': o.type, 'location': [round(v, 4) for v in o.location],
         'materials': [s.material.name for s in o.material_slots if s.material], 'modifiers': [m.type for m in o.modifiers]}
        for o in list(scene.objects)[:200]]}
    found = characters(scene)
    if found:
        answer['characters'] = found
    return {'answer': answer}


def pack_all():
    live.pack()
    for group in (bpy.data.images, bpy.data.fonts):
        for item in group:
            if getattr(item, 'source', 'FILE') == 'FILE' and item.packed_file is None and item.filepath not in ('', '<builtin>'):
                try:
                    item.pack()
                except RuntimeError:
                    pass


def picture(scene, settings, path):
    """Renders one frame with these settings, and gives the scene its own back."""
    kept = []
    for place, value in [*settings, ('render.filepath', path)]:
        owner, _, name = place.rpartition('.')
        target = scene.path_resolve(owner) if owner else scene
        kept.append((target, name, getattr(target, name)))
        setattr(target, name, value)
    try:
        bpy.ops.render.render(write_still=True, scene=scene.name)
    finally:
        for target, name, value in reversed(kept):
            setattr(target, name, value)


PNG = [('render.image_settings.media_type', 'IMAGE'), ('render.image_settings.file_format', 'PNG'), ('render.image_settings.color_depth', '8'),
       ('render.use_file_extension', True), ('render.use_overwrite', True), ('render.use_border', False), ('render.resolution_percentage', 100)]


def render(params, copy=False, scene=None):
    """The editor's `render`, by the path tracer on the processor; with `copy`, a file for an installed Blender."""
    sc = bpy.data.scenes.get(scene) if scene else bpy.context.window_manager.windows[0].scene if bpy.context.window_manager.windows else bpy.context.scene
    if sc is None:
        raise ValueError('the scene was removed')
    r = sc.render
    if sc.camera is None:
        raise ValueError('render needs a camera in the scene')
    unknown = set(params) - {'frames', 'width', 'height', 'quality', 'samples', 'path'}
    if unknown:
        raise ValueError('render takes frames, width, height, quality, samples and path, not ' + ', '.join(sorted(unknown)))
    quality = params.get('quality', 'final')
    if quality not in ('draft', 'final'):
        raise ValueError('quality is draft or final')
    whole = lambda value, low: type(value) is int and low <= value <= 1048574
    frames = params.get('frames', sc.frame_current)
    first, last = frames if type(frames) is list and len(frames) == 2 else (frames, frames)
    if not (whole(first, 0) and whole(last, 0) and first <= last):
        raise ValueError('frames is one frame, or [first, last]')
    for name, low in (('width', 4), ('height', 4), ('samples', 1)):
        if name in params and not (whole(params[name], low) and params[name] <= 65536):
            raise ValueError(name + ' is a whole number of ' + ('samples' if name == 'samples' else 'pixels, 4 or more'))
    size = [r.resolution_x * r.resolution_percentage // 100, r.resolution_y * r.resolution_percentage // 100]
    width = params.get('width') or (round(params['height'] * size[0] / size[1]) if 'height' in params else size[0])
    height = params.get('height') or (round(params['width'] * size[1] / size[0]) if 'width' in params else size[1])
    stem = re.sub(r'(\.web)?\.[^.]*$', '', os.path.basename(str(params.get('path') or NAME['file']))) or 'render'
    names = [stem + ('-%04d' % frame if type(frames) is list else '') + '.png' for frame in range(first, last + 1)]
    pack_all()
    samples = params.get('samples', min(sc.cycles.samples, 128) if quality == 'final' else 8)
    settings = [*PNG, ('render.resolution_x', width), ('render.resolution_y', height), ('render.engine', 'CYCLES'), ('cycles.samples', samples),
                ('render.image_settings.color_mode', 'RGBA' if r.film_transparent else 'RGB')]
    if copy:
        kept = [(place, sc.path_resolve(place)) for place, _ in settings]
        for place, value in settings:
            owner, _, name = place.rpartition('.')
            setattr(sc.path_resolve(owner), name, value)
        try:
            bpy.ops.wm.save_as_mainfile(filepath='/tmp/rossa/copy.blend', copy=True, compress=False, check_existing=False)
        finally:
            for place, value in reversed(kept):
                owner, _, name = place.rpartition('.')
                setattr(sc.path_resolve(owner), name, value)
        return {'copy': '/tmp/rossa/copy.blend', 'scene': sc.name, 'first': first, 'names': names, 'width': width, 'height': height}
    began, stood, made = time.time(), sc.frame_current, []
    try:
        for frame, name in zip(range(first, last + 1), names):
            if frame != sc.frame_current:
                sc.frame_set(frame)
            live.say({'progress': 'rendering ' + name})
            path = '/tmp/rossa/rendered/' + name
            picture(sc, settings, path)
            made.append(path)
    finally:
        if sc.frame_current != stood:
            sc.frame_set(stood)
    answer = {'path': names[0], 'frames': len(made), 'width': width, 'height': height, 'seconds': round(time.time() - began, 1), 'renderedBy': 'the 3D editor', 'exports': made}
    if quality == 'draft':
        answer['note'] = 'A live document has no graphics card, so this draft is the path tracer at few samples.'
    return answer


def screenshot():
    """The scene as a picture: through its camera, or from a corner above it when it has none."""
    from mathutils import Vector
    sc, made = bpy.context.scene, []
    try:
        if sc.camera is None:
            corners = [o.matrix_world @ Vector(c) for o in bpy.context.view_layer.objects if o.type in ('MESH', 'CURVE', 'SURFACE', 'FONT', 'META') and o.visible_get() for c in o.bound_box]
            middle = sum(corners, Vector()) / len(corners) if corners else Vector()
            size = max(((c - middle).length for c in corners), default=2.0)
            made.append(bpy.data.objects.new('rossa view', bpy.data.cameras.new('rossa view')))
            camera = made[0]
            sc.collection.objects.link(camera)
            away = Vector((1, -1.4, 0.9)).normalized()
            camera.location = middle + away * size * 3.2
            camera.rotation_euler = away.to_track_quat('Z', 'Y').to_euler()
            camera.data.clip_end = size * 20
            sc.camera = camera
            bpy.context.view_layer.update()
        width, height = sc.render.resolution_x, sc.render.resolution_y
        scale = 640 / max(width, height)
        settings = [*PNG, ('render.engine', 'CYCLES'), ('cycles.samples', 4), ('render.resolution_x', max(4, round(width * scale))), ('render.resolution_y', max(4, round(height * scale)))]
        picture(sc, settings, '/tmp/rossa/screenshot.png')
    finally:
        for o in made:
            sc.camera = None
            data = o.data
            bpy.data.objects.remove(o)
            bpy.data.cameras.remove(data)
    return {'png': '/tmp/rossa/screenshot.png'}


#: The module that runs a command, by the word before its dot; rossa_look runs the others.
MODULES = {'solid': 'rossa_solid', 'addon': 'rossa_addons',
           **dict.fromkeys(('character', 'groom', 'wardrobe', 'performance', 'qc'), 'rossa_character')}


def command(request):
    op, params = request['command'], request.get('params') or {}
    if op == 'render':
        result = render(params, request.get('copy') is True, request.get('scene'))
    elif op == 'ui.screenshot':
        result = screenshot()
    else:
        module = __import__(MODULES.get(op.partition('.')[0], 'rossa_look'))
        result = module.command(op, params)
        settle()
    seen['files'] = files()
    return {'answer': result, 'out': live.write()}


# ---- What a viewer draws (view.mjs) ----------------------------------------------------------------------------
# Watching takes the evaluated meshes, not the file: modifiers, geometry nodes and instances are worked out here once.
# A mesh goes by a hash of what it holds, so a viewer downloads each shape once; after that a move is only matrices.
VIEW = {'shapes': {}, 'updated': set(), 'hooked': False}
SHOWN = ('MESH', 'CURVE', 'SURFACE', 'FONT', 'META')


def noticed(scene, depsgraph):
    for update in depsgraph.updates:
        if update.is_updated_geometry:
            VIEW['updated'].add(getattr(update.id, 'name', ''))


def colour(material):
    if material is None:
        return [0.8, 0.8, 0.8, 1.0]
    tree = material.node_tree if material.use_nodes else None
    for node in (tree.nodes if tree else ()):
        if node.type == 'BSDF_PRINCIPLED':
            base = node.inputs.get('Base Color')
            if base is not None and not base.is_linked:
                alpha = node.inputs.get('Alpha')
                value = list(base.default_value)
                value[3] = alpha.default_value if alpha is not None and not alpha.is_linked else 1.0
                return [round(v, 4) for v in value]
    return [round(v, 4) for v in material.diffuse_color]


def shape(ob, folder):
    """The evaluated mesh of `ob` as a file named by its hash; None when it has no faces."""
    import hashlib
    import numpy as np
    me = ob.to_mesh()
    try:
        tris = me.loop_triangles
        count = len(tris)
        if count == 0:
            return None
        corners = np.empty(count * 3, np.int32)
        tris.foreach_get('loops', corners)
        slots = np.empty(count, np.int32)
        tris.foreach_get('material_index', slots)
        order = np.argsort(slots, kind='stable')
        corners = corners.reshape(-1, 3)[order].ravel()
        slots = slots[order]
        verts = np.empty(len(me.loops), np.int32)
        me.loops.foreach_get('vertex_index', verts)
        points = np.empty(len(me.vertices) * 3, np.float32)
        me.vertices.foreach_get('co', points)
        normals = np.empty(len(me.loops) * 3, np.float32)
        me.corner_normals.foreach_get('vector', normals)
        # One vertex for each point and normal pair: sharp edges stay sharp, smooth faces share their vertices.
        at = verts[corners].astype(np.int64)
        quantized = np.clip(np.round(normals.reshape(-1, 3)[corners] * 127), -127, 127).astype(np.int8)
        packed = quantized.view(np.uint8).astype(np.int64)
        keys = (at << 24) | (packed[:, 0] << 16) | (packed[:, 1] << 8) | packed[:, 2]
        unique, first, index = np.unique(keys, return_index=True, return_inverse=True)
        position = points.reshape(-1, 3)[at[first]]
        normal = np.zeros((len(unique), 4), np.int8)
        normal[:, :3] = quantized[first]
        index = index.astype(np.uint16 if len(unique) < 65536 else np.uint32)
        used, starts, counts = np.unique(slots, return_index=True, return_counts=True)
        groups = [[int(s), int(a) * 3, int(c) * 3] for s, a, c in zip(used, starts, counts)]
        body = position.tobytes() + normal.tobytes() + index.tobytes()
        name = hashlib.blake2b(body + json.dumps(groups).encode(), digest_size=12).hexdigest()
        path = folder + name
        if not os.path.exists(path):
            with open(path, 'wb') as f:
                f.write(body)
        lo, hi = position.min(axis=0), position.max(axis=0)
        return {'g': name, 'v': len(unique), 'i': len(index), 'groups': groups, 'box': [round(float(x), 5) for x in (*lo, *hi)]}
    finally:
        ob.to_mesh_clear()


def view(request):
    """Every object a viewer draws: its shape's hash, its matrix and its colours. Shapes not seen before are files in
    `/tmp/rossa/view/`, which the core reads once. `changed` names datablocks others changed since the last view."""
    if not VIEW['hooked']:
        bpy.app.handlers.depsgraph_update_post.append(noticed)
        VIEW['hooked'] = True
    folder = '/tmp/rossa/view/'
    os.makedirs(folder, exist_ok=True)
    changed = request.get('changed')
    graph = bpy.context.evaluated_depsgraph_get()
    graph.update()
    stale = set(VIEW['updated'])
    VIEW['updated'].clear()
    if changed is None:
        VIEW['shapes'].clear()
    else:
        # An object's own datablock changes when it only moves; Blender's update says when its shape changed.
        stale.update(key[2:] for key in changed if not key.startswith('OB'))
    shapes, nodes, made = VIEW['shapes'], [], {}
    for inst in graph.object_instances:
        ob = inst.object
        if ob.type not in SHOWN or not inst.show_self:
            continue
        original = ob.original
        data = ob.data.original.name if ob.data is not None and ob.data.original is not None else ''
        key = original.name + '\0' + data
        if key not in made:
            if key in shapes and original.name not in stale and data not in stale:
                made[key] = shapes[key]
            else:
                made[key] = shape(ob, folder)
        found = made[key]
        if found is None:
            continue
        name = original.name
        if inst.is_instance:
            name = (inst.parent.original.name if inst.parent else '') + '/' + name + '/' + '.'.join(map(str, inst.persistent_id))
        matrix = [round(v, 6) for column in inst.matrix_world.transposed() for v in column]
        nodes.append({'n': name, 'g': found['g'], 'm': matrix, 'c': [colour(slot.material) for slot in ob.material_slots] or [colour(None)]})
    VIEW['shapes'] = {key: value for key, value in made.items() if value is not None}
    meshes = {value['g']: value for value in VIEW['shapes'].values()}
    scene = bpy.context.scene
    back = list(scene.world.color) if scene.world is not None else [0.05, 0.05, 0.05]
    camera = None
    if scene.camera is not None and scene.camera.type == 'CAMERA':
        r = scene.render
        aspect = (r.resolution_x * r.pixel_aspect_x) / max(1, r.resolution_y * r.pixel_aspect_y)
        data = scene.camera.data
        tall = 2 * math.atan(math.tan(data.angle / 2) / aspect) if data.sensor_fit != 'VERTICAL' and aspect >= 1 else data.angle
        camera = {'m': [round(v, 6) for column in scene.camera.matrix_world.transposed() for v in column], 'fov': round(tall, 5)}
    return {'answer': {'nodes': nodes, 'meshes': list(meshes.values()), 'back': [round(v, 4) for v in back[:3]], 'camera': camera}}


live.handlers.update(open=opened, run=ran, inspect=inspect, command=command, view=view)
bpy.context.preferences.filepaths.file_preview_type = 'NONE'
bpy.context.preferences.filepaths.save_version = 0
for folder in (live.IN, '/work', '/tmp/rossa/rendered'):
    os.makedirs(folder, exist_ok=True)
live.say({'ready': True, 'version': bpy.app.version_string})
quiet = 0
while True:
    try:
        quiet = 0 if live.poll() else quiet + 1
    except Exception:
        traceback.print_exc()
    # An agent's next call comes soon after its last; a document nobody works in costs next to nothing.
    time.sleep(0.002 if quiet < 500 else 0.02)
