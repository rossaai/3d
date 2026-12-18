# SPDX-License-Identifier: GPL-2.0-or-later
"""A person's Blender in a live document: says when they did something, and shows who else is here (README.md)."""
import time
import traceback

import addon_utils
import bpy
import live

TICK = 0.03
#: A change that made no undo step (an add-on's, a property no tool set) goes out once it rests this long.
REST = 0.6
state = {'reading': False, 'changed': 0.0, 'quiet': 0.0, 'held': [], 'mouse': None, 'presence': None, 'looked': 0.0, 'peers': [], 'said': 0.0, 'own': False}
#: What ROSSA's page does around a change by someone else, such as keeping the scene in view.
hooks = {'before': lambda: None, 'after': lambda kept: None}


def views():
    for w in bpy.context.window_manager.windows:
        for area in w.screen.areas:
            if area.type == 'VIEW_3D':
                yield w, area


def redraw():
    for _, area in views():
        area.tag_redraw()


def wrote(out):
    """The page reads a write before the next one replaces it."""
    state.update(reading=True, changed=0.0, quiet=time.monotonic() + 0.25)
    return out


plain_write = live.write


def write():
    state['own'] = True
    try:
        return wrote(plain_write())
    finally:
        state['own'] = False


def take(request):
    if state['reading']:
        return {'dirty': True}
    kept = hooks['before']()
    answer = live.answer_take(request)
    if 'took' in answer:
        hooks['after'](kept)
        redraw()
    elif 'held' in answer or 'busy' in answer:
        state['held'] = answer.get('held') or '*'
    return answer


def point():
    """Where the mouse is in the scene: on the plane the view turns around, as others see it from elsewhere."""
    from bpy_extras.view3d_utils import region_2d_to_location_3d
    if state['mouse'] is None:
        return None
    x, y = state['mouse']
    for w, area in views():
        y_up = w.height - y
        for region in area.regions:
            if region.type != 'WINDOW' or not (region.x <= x < region.x + region.width and region.y <= y_up < region.y + region.height):
                continue
            view = area.spaces.active.region_3d
            place = region_2d_to_location_3d(region, view, (x - region.x, y_up - region.y), view.view_location)
            return [round(v, 4) for v in place]
    return None


def presence():
    layer = bpy.context.window_manager.windows[0].view_layer
    chosen = [o.name for o in layer.objects.selected][:64]
    now = (chosen, point())
    if now != state['presence']:
        state['presence'] = now
        live.say({'presence': {'select': now[0], 'point': now[1]}})


def color(peer):
    value = peer.get('color') or '#1c7ed6'
    return (*(int(value[i:i + 2], 16) / 255 for i in (1, 3, 5)), 1.0)


EDGES = ((0, 1), (1, 2), (2, 3), (3, 0), (4, 5), (5, 6), (6, 7), (7, 4), (0, 4), (1, 5), (2, 6), (3, 7))


def draw_boxes():
    """What others have selected, as a box in their colour."""
    import gpu
    from gpu_extras.batch import batch_for_shader
    from mathutils import Vector
    if not state['peers']:
        return
    layer = bpy.context.view_layer
    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    for peer in state['peers']:
        lines = []
        for name in peer['select']:
            o = layer.objects.get(name)
            if o is None or not o.visible_get():
                continue
            corners = [o.matrix_world @ Vector(corner) for corner in o.bound_box]
            lines.extend(corners[i] for edge in EDGES for i in edge)
        if not lines:
            continue
        shader.bind()
        shader.uniform_float('color', color(peer))
        batch_for_shader(shader, 'LINES', {'pos': lines}).draw(shader)


def draw_names():
    """Others' pointers, with their names; a name without a pointer stands at what its owner has selected."""
    import blf
    import gpu
    from bpy_extras.view3d_utils import location_3d_to_region_2d
    from gpu_extras.batch import batch_for_shader
    from mathutils import Vector
    region, view = bpy.context.region, bpy.context.region_data
    if region is None or view is None:
        return
    scale = bpy.context.preferences.system.ui_scale
    layer = bpy.context.view_layer
    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    for peer in state['peers']:
        at = Vector(peer['point']) if peer['point'] else None
        if at is None:
            o = next((found for found in map(layer.objects.get, peer['select']) if found), None)
            at = o.matrix_world.translation if o else None
        place = location_3d_to_region_2d(region, view, at) if at else None
        if place is None:
            continue
        x, y = place
        tint = color(peer)
        shader.bind()
        shader.uniform_float('color', tint)
        if peer['point']:
            arrow = [(x, y), (x + 4 * scale, y - 15 * scale), (x + 11 * scale, y - 10 * scale)]
            batch_for_shader(shader, 'TRIS', {'pos': arrow}).draw(shader)
        blf.size(0, 11 * scale)
        blf.color(0, *tint)
        blf.position(0, x + 10 * scale, y - 24 * scale, 0)
        blf.draw(0, peer['name'])


def show_peers(request):
    state['peers'] = request['peers']
    redraw()


def told(request):
    """What a person should know, in Blender's own status bar for a while."""
    bpy.context.window_manager.windows[0].workspace.status_text_set(request['text'])
    state['said'] = time.monotonic() + 12


def ours(*args):
    if not state['own']:
        # The person's own Save: it took the sign that something changed with it.
        state['changed'] = time.monotonic() - REST


@bpy.app.handlers.persistent
def changed(*args):
    if time.monotonic() > state['quiet']:
        state['changed'] = time.monotonic()


@bpy.app.handlers.persistent
def undone(*args):
    state['changed'] = time.monotonic() - REST


def step():
    live.poll()
    now = time.monotonic()
    if state['said'] and now > state['said']:
        state['said'] = 0.0
        bpy.context.window_manager.windows[0].workspace.status_text_set(None)
    held = live.busy() if state['held'] or live.is_dirty() or state['changed'] else []
    if state['held'] and held != state['held']:
        state['held'] = []
        live.say({'held': held})
        if held:
            state['held'] = held
    if not live.tools() and not state['reading'] and (live.is_dirty() or (state['changed'] and now - state['changed'] >= REST)):
        live.say({'wrote': write()})
    if now - state['looked'] > 0.12 and held != '*':
        state['looked'] = now
        presence()


def tick():
    try:
        step()
    except Exception:
        traceback.print_exc()
    return TICK


def start(work):
    """The page's Blender opened the document at `work`."""
    live.WORK = work
    live.write = write
    live.handlers.update(
        take=take,
        write=lambda request: {'out': write()},
        read=lambda request: state.update(reading=False),
        hands=lambda request: live.hands.update(full=request['full']),
        mouse=lambda request: state.update(mouse=request['at']),
        peers=show_peers,
        told=told,
    )
    bpy.app.handlers.save_post.append(bpy.app.handlers.persistent(ours))
    bpy.app.handlers.depsgraph_update_post.append(changed)
    bpy.app.handlers.undo_post.append(undone)
    bpy.app.handlers.redo_post.append(undone)
    bpy.types.SpaceView3D.draw_handler_add(draw_boxes, (), 'WINDOW', 'POST_VIEW')
    bpy.types.SpaceView3D.draw_handler_add(draw_names, (), 'WINDOW', 'POST_PIXEL')
    bpy.context.preferences.filepaths.file_preview_type = 'NONE'
    addon_utils.enable('rossa_character', persistent=True)
    bpy.app.timers.register(tick, persistent=True)
