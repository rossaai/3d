# SPDX-License-Identifier: GPL-2.0-or-later
"""The host's Blender: no window, and only agents work in it. Runs inside `blender -b --python` until it ends."""
import json
import os
import re
import sys
import time
import traceback

import bpy

sys.path.insert(0, '/rossa')
import live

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
    bpy.ops.wm.open_mainfile(filepath=request['path'], load_ui=False)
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


def inspect(request):
    scene = bpy.context.scene
    return {'answer': {'file': NAME['file'], 'scene': scene.name, 'frame': scene.frame_current, 'objects': [
        {'name': o.name, 'type': o.type, 'location': [round(v, 4) for v in o.location],
         'materials': [s.material.name for s in o.material_slots if s.material], 'modifiers': [m.type for m in o.modifiers]}
        for o in list(scene.objects)[:200]]}}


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


def command(request):
    op, params = request['command'], request.get('params') or {}
    if op == 'render':
        result = render(params, request.get('copy') is True, request.get('scene'))
    elif op == 'ui.screenshot':
        result = screenshot()
    else:
        module = __import__('rossa_solid' if op.startswith('solid.') else 'rossa_look')
        result = module.command(op, params)
    seen['files'] = files()
    return {'answer': result, 'out': live.write()}


live.handlers.update(open=opened, run=ran, inspect=inspect, command=command)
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
