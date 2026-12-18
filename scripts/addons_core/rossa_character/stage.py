"""Four lights and six cameras for looking at a character, always the same, so that two pictures can be compared."""
import bpy
import numpy as np
from mathutils import Vector

# (kind, name, where round the head in head units and metres, size, watts or sun strength, colour)
LIGHTS = {
    'studio': {'world': ((.045, .047, .052), 1.0), 'exposure': 0, 'lamps': [('AREA', 'key', (-.9, -1.5, .75), .8, 26, (1, .95, .89)), ('AREA', 'fill', (1.3, -1.2, .15), 1.4, 7, (.86, .92, 1)), ('AREA', 'rim', (.7, 1.2, .8), .5, 30, (1, .97, .93))]},
    'noon': {'world': ((.30, .46, .80), .75), 'exposure': -.35, 'lamps': [('SUN', 'sun', (.35, -.55, 1.5), .009, 5.5, (1, .96, .9))]},
    'golden': {'world': ((.26, .24, .34), .55), 'exposure': 0, 'lamps': [('SUN', 'sun', (.55, 1.5, .28), .02, 9, (1, .55, .25)), ('AREA', 'bounce', (-.6, -1.6, -.2), 1.6, 7, (1, .8, .62))]},
    'neon': {'world': ((.008, .007, .016), 1.0), 'exposure': .2, 'lamps': [('AREA', 'magenta', (-1.1, -.9, .2), .5, 18, (1, .06, .42)), ('AREA', 'cyan', (1.1, -.7, .3), .5, 16, (.03, .62, 1)), ('AREA', 'street', (.2, 1.3, .9), .4, 14, (1, .45, .12))]},
}
# (where the camera looks, from which side in degrees, up in degrees, how much it sees in metres, lens)
CAMERAS = {'front': ('face', 0, 0, .34, 85), 'three_quarter': ('face', 38, 3, .36, 85), 'profile': ('face', 90, 0, .36, 85), 'ear_back': ('face', 132, 4, .30, 85), 'eyes': ('eyes', 8, 0, .115, 100), 'mouth': ('mouth', 22, -4, .10, 100), 'body': ('body', 18, 4, None, 70)}
HEAD_CAMERAS = ('front', 'three_quarter', 'profile', 'ear_back', 'eyes', 'mouth')


def clear():
    for o in list(bpy.data.objects):
        if o.get('rossa_stage'): bpy.data.objects.remove(o)


def put(data, name):
    ob = bpy.data.objects.new('rossa_' + name, data)
    ob['rossa_stage'] = True
    bpy.context.scene.collection.objects.link(ob)
    return ob


def aim(ob, at): ob.rotation_euler = (Vector(at) - ob.location).to_track_quat('-Z', 'Y').to_euler()


def light(name, eyes, size=1.0):
    """One of the four lights round the place between the eyes."""
    if name not in LIGHTS: raise ValueError('the lights are %s' % ', '.join(LIGHTS))
    clear_lamps()
    setup, scene = LIGHTS[name], bpy.context.scene
    world = bpy.data.worlds.get('rossa_world') or bpy.data.worlds.new('rossa_world')
    scene.world = world
    if world.node_tree is None: world.use_nodes = True
    sky = next((n for n in world.node_tree.nodes if n.type == 'BACKGROUND'), None) or world.node_tree.nodes.new('ShaderNodeBackground')
    out = next((n for n in world.node_tree.nodes if n.type == 'OUTPUT_WORLD'), None) or world.node_tree.nodes.new('ShaderNodeOutputWorld')
    world.node_tree.links.new(sky.outputs[0], out.inputs[0])
    sky.inputs[0].default_value, sky.inputs[1].default_value = (*setup['world'][0], 1), setup['world'][1]
    for kind, n, at, wide, power, colour in setup['lamps']:
        lamp = bpy.data.lights.new('rossa_' + n, kind)
        lamp.energy, lamp.color = power * (size ** 2 if kind == 'AREA' else 1), colour
        if kind == 'AREA': lamp.size = wide * size
        else: lamp.angle = wide
        ob = put(lamp, n)
        ob.location = Vector(eyes) + Vector(at) * size
        aim(ob, eyes)
    scene.view_settings.view_transform = 'AgX'
    scene.view_settings.exposure = setup['exposure']


def clear_lamps():
    for o in list(bpy.data.objects):
        if o.type == 'LIGHT': bpy.data.objects.remove(o)


def camera(name, places, stomion, height):
    """One of the cameras. places: {joint: place}."""
    what, turn, up, wide, lens = CAMERAS[name]
    eyes = (np.array(places['eye_l']) + places['eye_r']) / 2
    size = np.linalg.norm(np.array(places['eye_l']) - places['eye_r']) / .0601
    at = {'face': eyes + [0, .055 * size, -.028 * size], 'eyes': eyes + [0, -.012 * size, 0], 'mouth': np.array(stomion), 'body': np.array([0, float(places['pelvis'][1]), height * .5])}[what]
    wide = wide * size if wide else height * 1.12
    data = bpy.data.cameras.new('rossa_' + name)
    data.lens, data.sensor_width, data.sensor_fit, data.clip_start = lens, 36, 'VERTICAL', .01
    data.sensor_height = 36
    far = wide * lens / 36
    ob = put(data, name)
    a, b = np.radians(turn), np.radians(up)
    ob.location = Vector(at + far * np.array([np.sin(a) * np.cos(b), -np.cos(a) * np.cos(b), np.sin(b)]))
    aim(ob, at)
    bpy.context.scene.camera = ob
    return ob


def set_up(who, lights='studio', view='front', frame=None):
    """Ready to render: the light, the camera and the frame. The camera stands where the head is in that frame.

    `who.stand()` gives the rig, the joints at rest, the middle of the lips, the size of the head and the height."""
    if frame is not None: bpy.context.scene.frame_set(int(frame))
    at = who.stand()
    rig, J = at['rig'], at['joints']
    move = rig.matrix_world @ rig.pose.bones['head'].matrix @ rig.data.bones['head'].matrix_local.inverted()
    turn = lambda p: np.array(move @ Vector(p))
    places = {'pelvis': np.array(rig.matrix_world @ rig.pose.bones['pelvis'].head), 'eye_l': turn(J['eye_l']), 'eye_r': turn(J['eye_r'])}
    clear()
    eyes = (places['eye_l'] + places['eye_r']) / 2
    body = view == 'body'
    light(lights, eyes - ([0, 0, .5] if body else [0, 0, 0]), at['size'] * (2.6 if body else 1))
    return camera(view, places, turn(at['stomion']), at['height'])
