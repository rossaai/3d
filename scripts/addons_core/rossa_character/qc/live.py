"""The gates inside Blender: the file that would ship, the keyframes as they are, and pictures under four lights."""
import json
import os
import time

import numpy as np

from . import gates, gltf

FULL = {'A': '25755', 'B': '65656', 'C': '34443', 'D': '65556', 'E': '74647', 'F': '74644', 'G': '34553', 'H': '55755', 'I': '72227', 'J': '11152', 'K': '55655', 'L': '44447', 'M': '57755', 'N': '65555', 'O': '25552', 'P': '65644', 'Q': '25563', 'R': '65655', 'S': '34216', 'T': '72222', 'U': '55557',
        'V': '55552', 'W': '55775', 'X': '55255', 'Y': '55222', 'Z': '71247', '0': '75557', '1': '26227', '2': '71747', '3': '71317', '4': '55711', '5': '74717', '6': '74757', '7': '71222', '8': '75757', '9': '75717', '.': '00002', '-': '00700', '_': '00007', '%': '51245', ' ': '00000'}


def label(picture, text, scale=2):
    """Writes a short name on a picture, in letters of 3 by 5."""
    h = 5 * scale + 6
    picture[:h] *= .25
    for k, c in enumerate(text.upper()):
        for row, bits in enumerate(FULL.get(c, '75557')):
            for col in range(3):
                if int(bits) >> (2 - col) & 1:
                    y, x = 3 + row * scale, 4 + (k * 4 + col) * scale
                    picture[y:y + scale, x:x + scale, :3] = 1
    return picture


class Guest:
    """A GLB from anywhere, stood up for its pictures. Nothing in it is changed but the pose."""

    def __init__(self, path):
        import bpy
        self.g = gltf.read(path)
        self.head = gates.Head(self.g)
        before = set(bpy.data.objects)
        bpy.ops.import_scene.gltf(filepath=path)
        self.made = [o for o in bpy.data.objects if o not in before]
        self.rig = next(o for o in self.made if o.type == 'ARMATURE')
        for o in [o for o in self.made if o.type == 'MESH' and o.parent != self.rig]: self.made.remove(o); bpy.data.objects.remove(o)

    def stand(self):
        V = self.g.whole()[0]
        return {'rig': self.rig, 'joints': self.head.joints, 'stomion': self.head.rig.stomion, 'size': self.head.size, 'height': float(np.ptp(V[:, 2]))}

    def meshes(self): return [o for o in self.made if o.type == 'MESH']

    def leave(self):
        import bpy
        for o in self.made: bpy.data.objects.remove(o)


class Own:
    """A character of the scene, seen the same way."""

    def __init__(self, char): self.char, self.rig = char, char.rig

    def stand(self): return self.char.stand()

    def meshes(self): return [o for o in self.rig.children if o.type == 'MESH']

    def leave(self): pass


class Still:
    """The character at rest while its pictures are taken, and its performance back afterwards."""

    def __init__(self, who): self.who = who

    def __enter__(self):
        import bpy
        from mathutils import Matrix
        self.kept = []
        for b in [self.who.rig] + [o.data.shape_keys for o in self.who.meshes() if o.data.shape_keys]:
            d = b.animation_data
            if d and d.action: self.kept.append((b, d.action, d.action_slot)); d.action = None
        for b in self.who.rig.pose.bones: b.matrix_basis = Matrix()
        for o in self.who.meshes():
            if o.data.shape_keys:
                for k in o.data.shape_keys.key_blocks[1:]: k.value = float(k.name == 'rossa_covered')
        self.others = [o for o in bpy.context.scene.objects if o.type in ('MESH', 'CURVES') and o.parent is not self.who.rig and not o.hide_render]
        for o in self.others: o.hide_render = True
        return self

    def __exit__(self, *_):
        self.open(0)
        for b, act, slot in self.kept: b.animation_data.action = act; b.animation_data.action_slot = slot
        for o in self.others: o.hide_render = False

    def open(self, amount):
        """Opens the mouth as this file opens it: by the jawOpen shape where it has one, as face capture plays it, else by the bone with its corrective."""
        from mathutils import Quaternion, Vector
        shape = False
        for o in self.who.meshes():
            blocks = o.data.shape_keys.key_blocks if o.data.shape_keys else {}
            for n in ('jawOpen', 'jawOpen_corrective'):
                if n in blocks: blocks[n].value = amount; shape |= n == 'jawOpen'
        if shape: return
        rig = self.who.char.solve()[1] if isinstance(self.who, Own) else self.who.head.rig
        bone = self.who.rig.pose.bones['jaw']
        R = bone.bone.matrix_local.to_3x3()
        bone.rotation_mode = 'QUATERNION'
        bone.rotation_quaternion = (R.inverted() @ Quaternion((1, 0, 0), rig.angle * amount).to_matrix() @ R).to_quaternion()
        bone.location = R.inverted() @ Vector(rig.slide * amount)


def render(path, size, samples):
    import bpy
    scene = bpy.context.scene
    r = scene.render
    r.resolution_x = r.resolution_y = size; r.resolution_percentage = 100
    r.image_settings.file_format = 'PNG'; r.image_settings.color_mode = 'RGB'
    # Cycles is what the editor's own render command uses. Its EEVEE draws this build's scenes without form.
    r.engine = 'CYCLES'
    scene.cycles.samples, scene.cycles.use_adaptive_sampling, scene.cycles.use_denoising = samples, False, True
    scene.cycles.max_bounces, scene.cycles.transparent_max_bounces = 4, 24
    r.filepath = path
    bpy.ops.render.render(write_still=True)
    image = bpy.data.images.load(path, check_existing=False)
    a = np.empty(size * size * 4, np.float32); image.pixels.foreach_get(a)
    bpy.data.images.remove(image)
    return a.reshape(size, size, 4)[::-1, :, :3].copy()


def save(path, data):
    import bpy
    h, w = data.shape[:2]
    image = bpy.data.images.new('rossa_sheet', w, h)
    rgba = np.ones((h, w, 4), np.float32); rgba[..., :3] = np.clip(data, 0, 1)
    image.pixels.foreach_set(rgba[::-1].ravel())
    image.filepath_raw, image.file_format = path, 'PNG'
    image.save(); bpy.data.images.remove(image)


def spot(camera, p, picture, r=2):
    """The middle colour of a few pixels where this place of the world is."""
    import bpy
    from bpy_extras.object_utils import world_to_camera_view
    from mathutils import Vector
    u, v, _ = world_to_camera_view(bpy.context.scene, camera, Vector(p))
    n = picture.shape[0]
    x, y = int(u * n), int((1 - v) * n)
    part = picture[max(y - r, 0):y + r + 1, max(x - r, 0):x + r + 1]
    return np.median(part.reshape(-1, 3), axis=0) if part.size else np.full(3, np.nan)


def shots(who, folder, name, light, size=256, samples=16):
    """One row of the sheet: six cameras under one light. Gives its file and what the ear and the mouth showed."""
    import bpy
    stage = __import__('importlib').import_module('rossa_character.stage')
    os.makedirs(folder, exist_ok=True)
    at, row, seen = who.stand(), [], {'light': light}
    rig = who.head.rig if isinstance(who, Guest) else who.char.solve()[1]
    V, N = (who.head.V, who.head.N) if isinstance(who, Guest) else who.char.skin()[:2]
    J, k = at['joints'], at['size']
    eye = (np.array(J['eye_l']) + J['eye_r']) / 2
    ear = V[(V[:, 2] > eye[2] - .035 * k) & (V[:, 2] < eye[2] + .012 * k) & (V[:, 1] > eye[1] + .05 * k) & (V[:, 1] < eye[1] + .13 * k) & (V[:, 0] > 0) & (N[:, 1] < -.5)]
    ear = ear[np.argsort(-ear[:, 0])[:30]]  # the front of the ear, which the sun behind the head does not reach
    hair = [o for o in who.meshes() if any(h in o.name.lower() for h in ('hair', 'scalp'))]
    with Still(who) as pose:
        for view in stage.HEAD_CAMERAS:
            pose.open(.6 if view == 'mouth' else 0)
            for o in hair: o.hide_render = view == 'ear_back' and 'scalp' not in o.name.lower()
            camera = stage.set_up(who, light, view)
            bpy.context.view_layer.update()
            path = '%s_shot.png' % folder
            a = render(path, size, samples)
            if view == 'mouth' and rig is not None:
                u, d = rig.lips[0, 'l']
                K = gates.character_module()['kinematics']
                low = K.turn(K.about([1, 0, 0], rig.angle * .6), rig.V[d] - rig.pivot) + rig.pivot + rig.slide * .6
                inner = spot(camera, (rig.V[u] * .4 + low * .6) + [0, .012 * k, 0], a, 2)
                skin = spot(camera, low + [0, -.002 * k, -.022 * k], a, 3)
                seen['mouth'] = float(inner.mean() / max(skin.mean(), .02))
            row.append(label(a, '%s %s' % (light, view.replace('_', ' ')), max(1, size // 128)))
        if light == 'golden' and len(ear):
            # From the front, with the sun behind: the same picture with no light inside the skin says what the skin itself lets through.
            pose.open(0)
            for o in hair: o.hide_render = True
            camera = stage.set_up(who, light, 'front')
            inside = [n.inputs['Subsurface Weight'] for o in who.meshes() for m in o.data.materials if m and m.node_tree for n in m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED']
            kept, red = [i.default_value for i in inside], []
            for weights in (kept, [0] * len(kept)):
                for i, v in zip(inside, weights): i.default_value = v
                a = render(path, size * 2, samples)
                red.append(float(np.median([(lambda c: c[0] / max(c[1] + c[2], .02))(spot(camera, p, a, 1)) for p in ear])))
            for i, v in zip(inside, kept): i.default_value = v
            seen['ear'] = red[0] / max(red[1], 1e-3)
        for o in hair: o.hide_render = False
    os.unlink(path)
    stage.clear()
    out = '%s%s_row_%s.png' % (folder, name, light)
    save(out, np.concatenate(row, 1))
    return {**seen, 'pictures': len(row)}, out


def judge(rows):
    """G2 from the rows that `shots` gave."""
    at = {r['light']: r for r in rows}
    shift = at.get('golden', {}).get('ear')
    dark = {r['light']: round(r['mouth'], 3) for r in rows if 'mouth' in r}
    count = sum(r['pictures'] for r in rows)
    return gates.gate('Stills', [gates.check('pictures', count == len(gates.LIGHTS) * len(gates.CAMERAS), {'lights': list(at), 'cameras': list(gates.CAMERAS), 'count': count}, '4 lights by 6 cameras'),
                                 gates.check('ear.redWhenLitFromBehind', None if shift is None else shift >= gates.LIMITS['ear'], None if shift is None else round(shift, 3), gates.LIMITS['ear'], 'how much redder the ear is, lit from behind, than in the same picture with no light inside the skin. 1 is an ear like wood'),
                                 gates.check('mouth.dark', max(dark.values()) <= gates.LIMITS['mouth'] if dark else None, dark, gates.LIMITS['mouth'], 'the inside of the mouth over the skin of the chin, with the jaw open 0.6')])


def stills(who, folder, name, size=256, samples=16):
    """G2 in one go: every light by every camera, judged, and the rows put together as one sheet."""
    import bpy
    stage = __import__('importlib').import_module('rossa_character.stage')
    made = [shots(who, folder, name, light, size, samples) for light in stage.LIGHTS]
    rows = []
    for _, f in made:
        image = bpy.data.images.load(f, check_existing=False)
        w, h = image.size
        a = np.empty(w * h * 4, np.float32); image.pixels.foreach_get(a); rows.append(a.reshape(h, w, 4)[::-1, :, :3].copy())
        bpy.data.images.remove(image); os.unlink(f)
    sheet = '%s%s_G2_sheet.png' % (folder, name)
    save(sheet, np.concatenate(rows, 0))
    return judge([r for r, _ in made]), [sheet]


def speed(who, steps=24):
    """Pictures a second in the window while the character moves: its own performance, or a nod with an open mouth when it has none."""
    import bpy
    from mathutils import Quaternion
    scene = bpy.context.scene
    was, acts = scene.frame_current, who.rig.animation_data and who.rig.animation_data.action
    bones = [who.rig.pose.bones[n] for n in ('spine_02', 'neck_01', 'jaw') if n in who.rig.pose.bones]
    keys = [k for o in who.meshes() if o.data.shape_keys for k in o.data.shape_keys.key_blocks if k.name in ('mouthSmileLeft', 'eyeBlinkLeft', 'browInnerUp')]
    for b in bones if not acts else (): b.rotation_mode = 'QUATERNION'
    t = time.perf_counter()
    try:
        if acts: bpy.ops.wm.redraw_timer(type='ANIM_STEP', iterations=steps)
        else:
            for k in range(steps):
                for b in bones: b.rotation_quaternion = Quaternion((1, .01 * (k % 8), 0, 0)).normalized()
                for q in keys: q.value = (k % 8) / 8
                bpy.context.view_layer.update()
                bpy.ops.wm.redraw_timer(type='DRAW_WIN_SWAP', iterations=1)
    except RuntimeError: return None
    fps = steps / (time.perf_counter() - t)
    if acts: scene.frame_set(was)
    else:
        for b in bones: b.rotation_quaternion = Quaternion()
        for q in keys: q.value = 0
    return fps


def filmed(char, every=3, most=40):
    """The frames of a short film: from half a second before the first word."""
    info = json.loads(char.rig['rossa_performance'])
    first = info['start']
    if info['events']['phrases']: first = max(first, int((info['events']['phrases'][0][0] - .5) * info['fps']) + info['start'])
    return list(range(first, info['start'] + info['frames'], every))[:most]


def film(char, folder, name, frames, size=256, samples=12):
    """A picture of each of these frames, with its number on it."""
    import bpy
    stage = __import__('importlib').import_module('rossa_character.stage')
    os.makedirs(folder, exist_ok=True)
    files = []
    stage.set_up(Own(char), 'studio', 'front', frames[0])
    for f in frames:
        bpy.context.scene.frame_set(f)
        files.append('%s%s_film_%05d.png' % (folder, name, f))
        save(files[-1], label(render(files[-1], size, samples), 'frame %d' % f, max(1, size // 128)))
    stage.clear()
    return files


def run(char, wanted=None, reference=None, cast=None, texture_size=1024, pictures=True, name=None):
    """qc.run on a character of the open file."""
    import bpy
    X, S = (__import__('importlib').import_module('rossa_character.' + n) for n in ('export', 'scene'))
    wanted = list(wanted or ('G0', 'G1', 'G2', 'G3', 'G4', 'G5', 'G6', 'G7'))
    wrong = [w for w in wanted if w not in ('G0', 'G1', 'G2', 'G3', 'G4', 'G5', 'G6', 'G7')]
    if wrong: raise ValueError('gates are G0 to G7, not ' + ', '.join(map(str, wrong)))
    folder = X.FOLDER + 'qc/'
    files = X.write(char, ('glb',), name, True, texture_size, True, folder)
    g = gltf.read(files[0])
    drivers = S.python_drivers()
    measured = char.measure() if 'rossa_performance' in char.rig else None
    lips = None
    if measured:
        info = json.loads(char.rig['rossa_performance'])
        lips = char.look_at_lips([round(t * info['fps']) + info['start'] for t in info['events']['bilabials'][:8]]) or None
    out, made = {}, []
    head = gates.Head(g) if set(wanted) & {'G5', 'G6', 'G7'} else None
    if 'G0' in wanted: out['G0'] = gates.g0(g, drivers)
    if 'G1' in wanted: out['G1'] = gates.g1(g, files, speed(Own(char)) if measured else None)
    if 'G2' in wanted:
        if pictures: out['G2'], sheet = stills(Own(char), folder, char.rig.name); made += sheet
        else: out['G2'] = gates.not_run('Stills', 'pictures were turned off')
    if {'G3', 'G4'} & set(wanted):
        moved, spoke = gates.motion(measured, drivers, lips, info.get('clothMm') if measured else None)
        if 'G3' in wanted: out['G3'] = moved
        if 'G4' in wanted: out['G4'] = spoke
    if 'G5' in wanted: out['G5'] = gates.g5(g, head, reference)
    if 'G6' in wanted: out['G6'] = gates.g6(g, head)
    if 'G7' in wanted:
        people = [gates.person(char.rig.name, g, head)]
        for p in cast or []: people.append(gates.person(os.path.splitext(os.path.basename(p))[0], gltf.read(p if os.path.isfile(p) else '/work/' + p)))
        out['G7'] = gates.g7(people)
    return summary(files[0], g, out), files + made


def summary(path, g, out):
    failed = [k for k, v in out.items() if v['status'] == 'fail']
    open_ = [k for k, v in out.items() if v['status'] in ('not_run', 'incomplete')]
    return {'file': os.path.basename(path), 'sha256': g.sha256, 'verdict': 'fail' if failed else 'incomplete' if open_ else 'pass', 'failed': failed, 'notProven': open_, 'gates': out}
