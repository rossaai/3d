"""What each gate measures in a file. Every check answers with what it measured and the limit it was held to.

A check is {id, ok, measured, limit, note}. ok is True, False, or None when it could not run, and None never counts as a pass."""
import os
import re

import numpy as np

from . import gltf

ARKIT = ('browDownLeft browDownRight browInnerUp browOuterUpLeft browOuterUpRight cheekPuff cheekSquintLeft cheekSquintRight eyeBlinkLeft eyeBlinkRight eyeLookDownLeft eyeLookDownRight eyeLookInLeft eyeLookInRight '
         'eyeLookOutLeft eyeLookOutRight eyeLookUpLeft eyeLookUpRight eyeSquintLeft eyeSquintRight eyeWideLeft eyeWideRight jawForward jawLeft jawOpen jawRight mouthClose mouthDimpleLeft mouthDimpleRight mouthFrownLeft '
         'mouthFrownRight mouthFunnel mouthLeft mouthLowerDownLeft mouthLowerDownRight mouthPressLeft mouthPressRight mouthPucker mouthRight mouthRollLower mouthRollUpper mouthShrugLower mouthShrugUpper mouthSmileLeft '
         'mouthSmileRight mouthStretchLeft mouthStretchRight mouthUpperUpLeft mouthUpperUpRight noseSneerLeft noseSneerRight tongueOut').split()
EPIC = re.compile(rb'metahuman|epic ?games|unreal ?engine|fortnite|\.uasset|/Game/|quixel|megascans', re.I)
LIMITS = {'bytes': 12 * 10 ** 6, 'triangles': 150000, 'texture': 2048, 'overdraw': 12.0, 'fps': 24.0, 'tongueJoints': 4, 'doubleJawMm': 14.0, 'teethMm': 1.0, 'lipsMm': 2.0, 'clothMm': .5, 'clothMoveMm': 1.0,
          'lidMm': 1.0, 'breathMm': (3.0, 8.0), 'skate': 1.5, 'ear': 1.04, 'mouth': .5, 'nme': .06, 'iou': .9, 'deltaE': 6.0, 'freckles': .5, 'apart': .006}
COMBOS = ((('mouthSmileLeft', 1), ('mouthSmileRight', 1)), (('mouthFunnel', 1), ('mouthPucker', .6)), (('mouthPressLeft', 1), ('mouthPressRight', 1)), (('mouthRollLower', 1), ('mouthRollUpper', 1)),
          (('jawOpen', .5), ('mouthSmileLeft', .8), ('mouthSmileRight', .8)), (('jawOpen', .6), ('mouthFunnel', .8)), (('mouthStretchLeft', .8), ('mouthStretchRight', .8)), (('eyeBlinkLeft', 1), ('eyeBlinkRight', 1), ('mouthSmileLeft', .8), ('mouthSmileRight', .8)))


def check(id, ok, measured=None, limit=None, note=None):
    out = {'id': id, 'ok': None if ok is None else bool(ok), 'measured': measured}
    if limit is not None: out['limit'] = limit
    if note: out['note'] = note
    return out


def gate(title, checks):
    """fail when one check failed; incomplete when none failed and one could not run; else pass."""
    state = 'fail' if any(c['ok'] is False for c in checks) else 'incomplete' if any(c['ok'] is None for c in checks) else 'pass'
    return {'title': title, 'status': state, 'checks': checks}


def not_run(title, why): return {'title': title, 'status': 'not_run', 'reason': why, 'checks': []}


# ---- the head in a file ---------------------------------------------------------------------------------------------

LIGHTS, CAMERAS = ('studio', 'noon', 'golden', 'neon'), ('front', 'three_quarter', 'profile', 'ear_back', 'eyes', 'mouth')  # as rossa_character/stage.py names them


def character_module():
    """The character package: the one this harness is part of, or the one beside it."""
    import importlib
    import sys
    for name in ('rossa_character',):
        try: return {k: importlib.import_module(name + '.' + k) for k in ('facerig', 'kinematics', 'performance', 'solver', 'groom', 'skin')}
        except ModuleNotFoundError:
            here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            if here not in sys.path: sys.path.insert(0, here)
    return {k: importlib.import_module('rossa_character.' + k) for k in ('facerig', 'kinematics', 'performance', 'solver', 'groom', 'skin')}


class Head:
    """The face of a GLB: its skin, its shapes with the jaw's, and what moves with the jaw bone."""

    def __init__(self, g):
        self.g = g
        size = lambda mesh: sum(g.json['accessors'][p['attributes']['POSITION']]['count'] for p in mesh['primitives'])
        best = max(((name, mesh) for name, mesh, _, _ in g.primitives()), key=lambda r: size(r[1]) * any(t.startswith('mouthSmile') for t in g.targets(r[1])), default=None)
        if best is None or not any(t.startswith('mouthSmile') for t in g.targets(best[1])): raise gltf.Fault('no mesh has the shapes of a face')
        self.name, self.mesh = best
        self.V, self.N, self.T, self.shapes, self.J, self.W, _ = g.whole(best[0])
        self.names, self.joints = g.joints(), g.places()
        missing = [n for n in ('eye_l', 'eye_r', 'jaw') if n not in self.joints]
        if missing: raise gltf.Fault('the skeleton has no ' + ', '.join(missing))
        jaw = [i for i, n in enumerate(self.names) if n == 'jaw']
        self.jaw = np.where(np.isin(self.J, jaw), self.W, 0).sum(1)
        at = g.extras.get('jaw')
        M = character_module()
        sparse = {n: (lambda i, v: (i, v[i]))(np.flatnonzero(np.linalg.norm(v, axis=1) > 1e-6), v) for n, v in self.shapes.items()}
        if 'jawOpen' not in sparse and at and 'jawOpen_corrective' in sparse:
            # The bone opens this jaw. Its turn, its share and its corrective together are the shape that others call jawOpen.
            K = M['kinematics']
            R = K.matrix(K.about([1, 0, 0], at['angle']))
            pivot = np.array(at['pivot'])
            rigid = (self.V - pivot) @ R.T + pivot + np.array(at['slide']) - self.V
            whole = self.jaw[:, None] * rigid + self.shapes['jawOpen_corrective']
            on = np.flatnonzero(np.linalg.norm(whole, axis=1) > 1e-6)
            sparse = {'jawOpen': (on, whole[on]), **{n: v for n, v in sparse.items() if n[0].islower() and not n.startswith(('combo', 'lipZip', 'pose', 'jawOpen'))}}
        self.full = sparse.get('jawOpen')
        radius = float(g.extras.get('eyeRadius', .0121))
        self.rig = M['facerig'].FaceRig(self.V, self.joints, {n: v for n, v in sparse.items() if not n.startswith(('combo', 'lipZip', 'anny_', 'face_id_'))}, radius, hold=False) if self.full else None
        self.size = self.rig.size if self.rig else 1.0

    def posed(self, V, shapes, jaw, values, opens=None):
        """Any mesh of this head under these shapes, the jaw shape played the way this file plays it."""
        out = V.copy()
        for n, v in values:
            if n == 'jawOpen' and 'jawOpen' not in shapes: 
                if 'jawOpen_corrective' in shapes: out = out + v * shapes['jawOpen_corrective']
            elif n in shapes: out = out + v * shapes[n]
        turn = sum(v for n, v in values if n == 'jawOpen')
        if turn and self.rig is not None:
            K = character_module()['kinematics']
            R = K.matrix(K.about([1, 0, 0], self.rig.angle * turn))
            moved = (out - self.rig.pivot) @ R.T + self.rig.pivot + self.rig.slide * turn
            skin = V is self.V and 'jawOpen' in shapes
            if not skin: out = out + jaw[:, None] * (moved - out)
        return out


# ---- G0: the file is whole -------------------------------------------------------------------------------------------

def g0(g, drivers=None):
    out = []
    faults, odd = [], []
    for i, a in enumerate(g.get('accessors')):
        try:
            v = g.accessor(i)
            if v.dtype.kind == 'f' and not np.isfinite(v).all(): faults.append('accessor %d holds a number that is not finite' % i)
            elif 'min' in a and v.dtype == np.float32 and len(v) and not np.allclose(v.min(0), a['min'], atol=1e-3, rtol=1e-4): faults.append('accessor %d says another minimum than it has' % i)
        except (gltf.Fault, KeyError, IndexError, ValueError) as e: faults.append('accessor %d: %s' % (i, e))
    out.append(check('accessors', not faults, {'read': len(g.get('accessors')), 'faults': faults[:6]}, 'every accessor lies in its buffer and is finite'))
    loose = dead = flat = past = 0
    for name, mesh, p, node in g.primitives():
        at = p['attributes']
        n = g.json['accessors'][at['POSITION']]['count']
        if 'indices' in p and len(g.accessor(p['indices'])) and int(g.accessor(p['indices']).max()) >= n: past += 1
        if 'WEIGHTS_0' in at:
            W = sum(g.accessor(at[k]).astype(float).sum(1) for k in at if k.startswith('WEIGHTS_'))
            loose += int((np.abs(W - 1) > .01).sum())
        if 'NORMAL' in at:
            L = np.linalg.norm(g.accessor(at['NORMAL']), axis=1)
            dead += int((L < 1e-4).sum()); flat += int((np.abs(L - 1) > .05).sum())
        else: odd.append(name)
    out.append(check('indices', past == 0, past, 0))
    out.append(check('weights.normalized', loose == 0, loose, 0, 'vertices whose skin weights do not add up to 1'))
    out.append(check('normals.nonZero', dead == 0 and flat == 0 and not odd, {'zero': dead, 'notUnit': flat, 'meshesWithout': sorted(set(odd))}, 0))
    hair = g.hair_materials()
    masks = [m.get('name') for m in hair if m.get('alphaMode') == 'MASK']
    out.append(check('hair.alphaMode', not masks, {m.get('name', '?'): m.get('alphaMode', 'OPAQUE') for m in hair}, 'no MASK on hair, brows or lashes', 'MASK cuts each strand at one threshold, so hair shimmers and its edge is hard' if masks else None))
    import json as _json
    said = set(m.group().decode() for m in EPIC.finditer(_json.dumps(g.json).encode()))
    for i in range(len(g.get('images'))):
        try: data = g.image(i)
        except gltf.Fault as e: said.add(str(e)); continue
        said |= {m.group().decode('latin1') + ' in image %d' % i for m in EPIC.finditer(data[:4096] + data[-4096:]) if len(m.group()) > 6}
    out.append(check('metadata.noEpic', not said, sorted(said), 0))
    joints = g.joints()
    tongue = [j for j in joints if 'tongue' in j.lower()]
    out.append(check('joints.jawAndEyes', all(n in joints for n in ('jaw', 'eye_l', 'eye_r')), {n: n in joints for n in ('jaw', 'eye_l', 'eye_r')}, 'all three'))
    out.append(check('joints.tongue', len(tongue) >= LIMITS['tongueJoints'], len(tongue), LIMITS['tongueJoints'], None if tongue else 'a tongue with no joint cannot make t, d, n, l or th'))
    if drivers is None: out.append(check('drivers.noPython', True, 0, 0, 'a GLB cannot hold a driver. A .blend is read by qc.run in Blender'))
    else: out.append(check('drivers.noPython', not drivers, drivers, 0, 'read in Blender with automatic scripts off'))
    try: head = Head(g)
    except gltf.Fault as e: return gate('Integrity', out + [check('face', False, str(e))])
    have = set(head.shapes) | ({'jawOpen'} if head.full else set())
    everywhere = {}
    for name, mesh, p, _ in g.primitives():
        for t, acc in zip(g.targets(mesh), p.get('targets') or []):
            if 'POSITION' in acc: everywhere[t] = max(everywhere.get(t, 0), float(np.abs(g.accessor(acc['POSITION'])).max(initial=0)))
    have |= set(everywhere)
    absent = [n for n in ARKIT if n not in have]
    dead_ = [n for n in ARKIT if n in everywhere and everywhere[n] < 1e-5 and n != 'jawOpen']
    out.append(check('shapes.arkit52', not absent and not dead_, {'absent': absent, 'moveNothing': dead_}, 'all 52, and each moves something'))
    parts = {}
    for name, mesh, p, _ in g.primitives():
        for what, need in (('brow', 'browInnerUp'), ('lash', 'eyeBlinkLeft')):
            if what in name.lower() or what in (mesh.get('name') or '').lower(): parts[name] = need in g.targets(mesh)
    out.append(check('shapes.browsAndLashesFollow', all(parts.values()) if parts else None, parts, 'brows carry browInnerUp and lashes eyeBlinkLeft', None if all(parts.values()) else 'the skin of the brow rises and the brow hair stays behind'))
    if head.rig is None: out += [check('jaw.oneAuthority', None, 'no jaw shape and no jaw facts in the file'), check('penetration.teethAndLips', None, 'the jaw cannot be posed')]
    else:
        shape = head.shapes.get('jawOpen')
        twice = float((np.linalg.norm(shape, axis=1) * head.jaw).max()) * 1000 / head.size if shape is not None else 0.0
        out.append(check('jaw.oneAuthority', twice <= LIMITS['doubleJawMm'], {'jawOpenMovesSkinTheJawBoneHoldsMm': round(twice, 1)}, LIMITS['doubleJawMm'], 'the jaw bone and the jawOpen shape both open the mouth, so together they open it twice' if twice > LIMITS['doubleJawMm'] else None))
        out.append(penetration(g, head))
    cloth = g.extras.get('garments')
    if cloth: out.append(check('penetration.cloth', all(v <= LIMITS['clothMm'] for v in cloth.values()), cloth, LIMITS['clothMm'], 'measured on the rest shape in Blender and written in the file'))
    return gate('Integrity', out)


def penetration(g, head):
    """Teeth through lips and lip through lip, over each ARKit shape alone and the pairs that a face makes."""
    teeth = []
    names = {n for n, _, _, _ in g.primitives()}
    for name in sorted({n for n in names if 'teeth' in n.lower()} or {n for n in names if 'gums' in n.lower()}):
        V, N, T, shapes, J, W, _ = g.whole(name)
        jaw = np.where(np.isin(J, [i for i, n in enumerate(head.names) if n == 'jaw']), W, 0).sum(1)
        front = np.flatnonzero(V[:, 1] < np.percentile(V[:, 1], 45))
        step = front[::max(1, len(front) // 200)]
        teeth.append((V[step], {k: m[step] for k, m in shapes.items() if not k.startswith(('anny_', 'face_id_'))}, jaw[step]))
    rig = head.rig
    near = np.flatnonzero((np.linalg.norm(head.V - rig.stomion, axis=1) < .036 * head.size) & (head.V[:, 1] < rig.stomion[1] + .016 * head.size))
    tri = head.T[np.isin(head.T, near).all(1)]
    back = np.full(len(head.V), -1); back[near] = np.arange(len(near)); tri = back[tri]
    V, jaw = head.V[near], head.jaw[near]
    one = np.unique(np.round(V * 1e5), axis=0, return_inverse=True)[1].ravel()  # a texture seam splits a vertex, and its halves face apart

    def facing(P):
        n = np.cross(P[tri[:, 1]] - P[tri[:, 0]], P[tri[:, 2]] - P[tri[:, 0]])
        n = np.stack([np.bincount(one[tri.ravel()], np.repeat(n[:, k], 3), len(P)) for k in range(3)], 1)[one]
        return n[:, 1] / np.maximum(np.linalg.norm(n, axis=1), 1e-12)
    skin = character_module()['facerig'].seen_in_front(V, head.size)
    shapes = {k: m[near] for k, m in head.shapes.items() if k in ARKIT or k == 'jawOpen_corrective'}
    worst = {'teethMm': (0.0, None), 'lipsMm': (0.0, None)}
    # mouthClose says how far the lips close over a jaw that is open, so it is posed with that jaw.
    poses = [((n, 1.0),) if n != 'mouthClose' else (('jawOpen', .5), (n, .5)) for n in ARKIT if n in shapes or (n == 'jawOpen' and head.full)] + list(COMBOS)
    pairs = [(u, d) for (k, _), (u, d) in rig.lips.items() if k < 4]
    for pose in poses:
        label = '+'.join(n if v == 1 else '%s %.1f' % (n, v) for n, v in pose)
        lips = {n: v for n, v in pose if n != 'jawOpen'}
        turn = sum(v for n, v in pose if n == 'jawOpen')
        values = {n: np.array([v]) for n, v in lips.items()}
        if turn: values['jawOpen_corrective'] = np.array([turn])
        gap = min(rig.gaps(values, np.array([turn]))[0][:4])
        cross = float(-gap * 1000 / head.size)
        if cross > worst['lipsMm'][0]: worst['lipsMm'] = cross, label
        P = head.posed(V, shapes, jaw, pose)
        outer = np.flatnonzero((facing(P) < -.45) & skin)
        O = P[outer].astype(np.float32)
        for Q, own, hold in teeth:
            Q = head.posed(Q, own, hold, [(a, v) for a, v in pose if a == 'jawOpen' or a in own])
            Q = Q.astype(np.float32)
            side = np.hypot(Q[:, None, 0] - O[None, :, 0], Q[:, None, 2] - O[None, :, 2])
            # A tooth is through the lip when skin that faces out lies right behind it.
            behind = np.where(side < .0016 * head.size, O[None, :, 1] - Q[:, None, 1], -1)
            deep = float(np.where(behind < .008 * head.size, behind, -1).max(initial=0)) * 1000 / head.size
            if deep > worst['teethMm'][0]: worst['teethMm'] = deep, label
    ok = worst['teethMm'][0] <= LIMITS['teethMm'] and worst['lipsMm'][0] <= LIMITS['lipsMm']
    return check('penetration.teethAndLips', ok, {k: {'worst': round(v, 2), 'in': p} for k, (v, p) in worst.items()} | {'poses': len(poses)}, {'teethMm': LIMITS['teethMm'], 'lipsMm': LIMITS['lipsMm']}, 'lips press into each other by up to the limit when they close')


# ---- G1: the file is light -------------------------------------------------------------------------------------------

def overdraw(g):
    """How many cards lie over one another, seen from the front and the side: the cards' area over the area they cover."""
    import math
    most = 0.0
    for name in {n for n, m, p, _ in g.primitives() if g.is_hair(n, m.get('name')) and not any(k in n.lower() for k in ('brow', 'lash'))}:
        V, _, T, *_ = g.whole(name)
        for axes in ((0, 2), (1, 2)):
            P, deep = V[:, axes], V[:, 1 if axes[0] == 0 else 0]
            # The head hides the hair behind it, so only the side that is seen is counted.
            near = T[deep[T].mean(1) < np.median(deep)]
            a, b, c = P[near[:, 0]], P[near[:, 1]], P[near[:, 2]]
            area = np.abs((b - a)[:, 0] * (c - a)[:, 1] - (b - a)[:, 1] * (c - a)[:, 0]) / 2
            cell = .003
            n = np.minimum(np.ceil(area / cell ** 2 * 3).astype(int) + 1, 400)
            t = np.repeat(np.arange(len(near)), n)
            rng = np.random.default_rng(1)
            r, q = np.sqrt(rng.random(len(t))), rng.random(len(t))
            at = a[t] * (1 - r)[:, None] + b[t] * (r * (1 - q))[:, None] + c[t] * (r * q)[:, None]
            seen = len(np.unique(np.floor(at / cell).astype(np.int64), axis=0)) * cell ** 2
            most = max(most, float(area.sum() / max(seen, 1e-9)))
    return most if math.isfinite(most) else 0.0


def g1(g, files=None, fps=None):
    stem = os.path.splitext(g.path)[0]
    beside = {os.path.basename(f) for f in (files or [])} | ({f for f in os.listdir(os.path.dirname(os.path.abspath(g.path)))} if g.path else set())
    lods = sorted(f for f in beside if re.match(re.escape(os.path.basename(stem)) + r'[_-]LOD[1-9]\.glb$', f, re.I))
    inside = 'MSFT_lod' in (g.json.get('extensionsUsed') or [])
    tris = g.triangles()
    sizes, wrong = {}, []
    for i, m in enumerate(g.get('images')):
        kind, w, h = gltf.picture_size(g.image(i))
        sizes[m.get('name') or 'image %d' % i] = '%s %dx%d' % (kind, w, h)
        if kind == 'unknown' or max(w, h) > LIMITS['texture'] or w & (w - 1) or h & (h - 1): wrong.append(m.get('name') or i)
    hair = overdraw(g)
    return gate('Budget', [
        check('bytes', g.size <= LIMITS['bytes'], {'bytes': g.size, 'MB': round(g.size / 1e6, 2), 'MiB': round(g.size / 2 ** 20, 2)}, LIMITS['bytes']),
        check('triangles', tris <= LIMITS['triangles'], tris, LIMITS['triangles']),
        check('lods', bool(lods) or inside, lods or ('MSFT_lod' if inside else 'none'), 'a lighter file beside it, or MSFT_lod inside'),
        check('textures', not wrong, sizes, 'a power of two up to %d, as PNG, JPEG, WebP or KTX2' % LIMITS['texture']),
        check('hair.overdraw', hair <= LIMITS['overdraw'], round(hair, 2), LIMITS['overdraw'], 'layers of cards on average where there is hair'),
        check('liveFps', None if fps is None else fps >= LIMITS['fps'], None if fps is None else round(fps, 1), LIMITS['fps'], 'not measured: no live editor ran' if fps is None else 'animation steps with the window redrawn, in ROSSA\'s 3D editor')])


# ---- G3 and G4: it moves and speaks ------------------------------------------------------------------------------------

def motion(measured, drivers=None, mesh=None, cloth=None):
    """The gates on motion and speech from performance.measure, of keyframes or of a file's own animation."""
    if measured is None:
        why = 'the file has no animation'
        return gate('Motion', [check('animation', False, why)]), gate('Speech', [check('animation', False, why)])
    m, low, high = measured, *LIMITS['breathMm']
    b, s = m['bilabials'], m['smileAU6']
    body = [check('lidFollow', m['lidFollow']['worstMm'] < LIMITS['lidMm'], m['lidFollow'], LIMITS['lidMm']),
            check('breathing', all(low <= v <= high for v in m['breathing']['clavicleMm']), m['breathing'], [low, high]),
            check('footSkate', m['feet']['worstCmPerSec'] < LIMITS['skate'], m['feet'], LIMITS['skate'])]
    if cloth: body.append(check('clothInMotion', max(cloth.values()) <= LIMITS['clothMoveMm'], cloth, LIMITS['clothMoveMm'], 'how far skin comes through each garment, in mm, at the worst of the frames that were read'))
    if drivers is not None: body.append(check('drivers.noPython', not drivers, drivers, 0))
    talk = [check('bilabials', None if not b['count'] else b['closedPct'] == 100, b, '100%', None if b['count'] else 'nothing in this performance closes the lips'),
            check('smileAU6', None if not s['smilingFrames'] else s['coupledPct'] == 100, s, '100%', None if s['smilingFrames'] else 'nobody smiles above 0.3 in this performance')]
    if mesh is not None: talk.append(check('bilabialsOnTheMesh', max(mesh) <= .35, mesh, .35, 'the gap of the lips in mm on the mesh that is drawn, at the first closures'))
    return gate('Motion', body), gate('Speech', talk)


def read_motion(g, head):
    """The file's own animation as the numbers performance.measure gives, or None."""
    info, M = g.extras.get('performance'), character_module()
    if not g.get('animations') or not info or head.rig is None: return None
    K, perf = M['kinematics'], M['performance']
    nodes, world = g.get('nodes'), g.world()
    frames, fps = info['frames'], info['fps']
    t = np.arange(frames) / fps
    turn, move, weights = {}, {}, {}
    for a in g.json['animations']:
        for c in a['channels']:
            s, at = a['samplers'][c['sampler']], c['target']
            x, y = g.accessor(s['input'])[:, 0].astype(float), g.accessor(s['output']).astype(float)
            x = x - info['start'] / fps
            if at['path'] == 'weights': y = y.reshape(len(x), -1)
            if s.get('interpolation') == 'CUBICSPLINE': continue
            if at['path'] == 'rotation': y = K.steady(y[:, [3, 0, 1, 2]])
            v = np.stack([np.interp(t, x, y[:, k]) for k in range(y.shape[1])], 1)
            {'rotation': turn, 'translation': move, 'weights': weights}.get(at['path'], {})[at['node']] = v
    joints = g.json['skins'][0]['joints']
    names = [nodes[j].get('name', '') for j in joints]
    parent = {c: i for i, n in enumerate(nodes) for c in n.get('children', [])}
    flip = K.from_matrix(np.array([[[1, 0, 0], [0, 0, -1], [0, 1, 0]]], float))[0]  # the file's axes to Blender's
    clip = perf.Clip(fps, frames)
    clip.events = info['events']
    rest_turn = {j: K.from_matrix(world[j][:3, :3][None])[0] for j in range(len(nodes))}
    for j, n in zip(joints, names):
        if j in turn:
            up_ = rest_turn[parent[j]] if j in parent else K.IDENTITY
            own = K.from_matrix(gltf.local(nodes[j])[:3, :3][None])[0]
            L = K.mul(K.mul(K.mul(K.mul(up_, K.unit(turn[j])), K.inv(own)), K.inv(up_)), K.IDENTITY)
            clip.joints[n] = K.steady(K.mul(K.mul(flip, L), K.inv(flip)))
        if j in move and n in ('pelvis', 'jaw'):
            up_ = rest_turn[parent[j]] if j in parent else K.IDENTITY
            step = K.turn(flip, K.turn(up_, move[j] - np.array(nodes[j].get('translation', (0, 0, 0)))))
            if n == 'pelvis': clip.root = step
            else: clip.jaw_slide = step
    for i, n in enumerate(nodes):
        if i in weights and n.get('mesh') is not None and g.json['meshes'][n['mesh']] is head.mesh:
            for k, name in enumerate(g.targets(head.mesh)): clip.shapes[name] = weights[i][:, k]
    if 'jaw' in clip.joints: clip.jaw = 2 * np.arctan2(clip.joints['jaw'][:, 1], clip.joints['jaw'][:, 0]) / head.rig.angle
    for n in list(head.shapes):  # the rig plays the file's own correctives, and not the ones it would make
        if n.startswith(('lipZip', 'combo', 'jawOpen_c')): m = head.shapes[n]; on = np.flatnonzero(np.linalg.norm(m, axis=1) > 1e-6); head.rig.shapes[n] = on, m[on]
    head.rig.jaw_weight = head.jaw
    places = g.places()
    skeleton = K.Skeleton(names, [joints.index(parent[j]) if j in parent and parent[j] in joints else -1 for j in joints], [places[n] for n in names])
    return perf.measure(clip, head.rig, skeleton)


# ---- G5, G6, G7: who it is ---------------------------------------------------------------------------------------------

def landmarks(head):
    """The face's marks, from the photoreal base's laid over this head."""
    solver = character_module()['solver']
    return solver.carry_marks(_human(), head.V, head.joints, head.rig.stomion)


_H = {}


def _human():
    if 'it' not in _H: _H['it'] = character_module()['solver'].Human()
    return _H['it']


def normal_face(P, names):
    """Marks seen from the front, the eyes' middle at 0 and the distance of the eyes' outer corners 1."""
    i = {n: k for k, n in enumerate(names)}
    a, b = P[i['exocanthion_l']], P[i['exocanthion_r']]
    return (P - (a + b) / 2) / np.linalg.norm(a - b)


def nme(A, B):
    """Mean distance of the marks after the best turn, scale and shift, in eye distances."""
    a, b = A - A.mean(0), B - B.mean(0)
    u, s, vt = np.linalg.svd(a.T @ b)
    R = (u * np.r_[np.ones(len(s) - 1), np.sign(np.linalg.det(u @ vt))]) @ vt
    k = (s * np.r_[np.ones(len(s) - 1), np.sign(np.linalg.det(u @ vt))]).sum() / (a ** 2).sum()
    return float(np.linalg.norm(a @ R * k - b, axis=1).mean())


def delta_e2000(a, b):
    """CIEDE2000 between two CIELAB colours."""
    (L1, a1, b1), (L2, a2, b2) = a, b
    c = (np.hypot(a1, b1) + np.hypot(a2, b2)) / 2
    G = .5 * (1 - np.sqrt(c ** 7 / (c ** 7 + 25.0 ** 7)))
    a1, a2 = a1 * (1 + G), a2 * (1 + G)
    C1, C2 = np.hypot(a1, b1), np.hypot(a2, b2)
    h1, h2 = np.degrees(np.arctan2(b1, a1)) % 360, np.degrees(np.arctan2(b2, a2)) % 360
    dL, dC = L2 - L1, C2 - C1
    dh = 0 if C1 * C2 == 0 else (h2 - h1 + 180) % 360 - 180
    dH = 2 * np.sqrt(C1 * C2) * np.sin(np.radians(dh / 2))
    L, C = (L1 + L2) / 2, (C1 + C2) / 2
    h = h1 + h2 if C1 * C2 == 0 else (h1 + h2) / 2 if abs(h1 - h2) <= 180 else (h1 + h2 + (360 if h1 + h2 < 360 else -360)) / 2
    T = 1 - .17 * np.cos(np.radians(h - 30)) + .24 * np.cos(np.radians(2 * h)) + .32 * np.cos(np.radians(3 * h + 6)) - .2 * np.cos(np.radians(4 * h - 63))
    SL, SC, SH = 1 + .015 * (L - 50) ** 2 / np.sqrt(20 + (L - 50) ** 2), 1 + .045 * C, 1 + .015 * C * T
    RT = -2 * np.sqrt(C ** 7 / (C ** 7 + 25.0 ** 7)) * np.sin(np.radians(60 * np.exp(-((h - 275) / 25) ** 2)))
    return float(np.sqrt((dL / SL) ** 2 + (dC / SC) ** 2 + (dH / SH) ** 2 + RT * (dC / SC) * (dH / SH)))


def lab(rgb):
    """CIELAB (D65) of linear sRGB."""
    M = np.array([[.4124, .3576, .1805], [.2126, .7152, .0722], [.0193, .1192, .9505]])
    x = M @ np.asarray(rgb, float) / [.95047, 1, 1.08883]
    f = np.where(x > 216 / 24389, np.cbrt(x), (24389 / 27 * x + 16) / 116)
    return 116 * f[1] - 16, 500 * (f[0] - f[1]), 200 * (f[1] - f[2])


def skin_picture(g, head):
    """(index, pixels in linear light, mask of what the face uses) of the face's own colour picture."""
    best = None
    for name, mesh, p, _ in g.primitives():
        if name != head.name or 'material' not in p: continue
        i = g.picture_of(g.json['materials'][p['material']])
        if i is None: continue
        P, uv = up_(g, p), g.accessor(p['attributes']['TEXCOORD_0']).astype(float)
        high = P[:, 2].mean()
        if best is None or high > best[0]: best = high, i, uv, g.json['materials'][p['material']], P, g.accessor(p['indices']).reshape(-1, 3).astype(np.int64)
    if best is None: return None
    _, i, uv, m, P, T = best
    data = gltf.decode(g.image(i))
    to_linear = character_module()['skin'].to_linear
    rgb = to_linear(data[..., :3]) * np.array((m.get('pbrMetallicRoughness') or {}).get('baseColorFactor', (1, 1, 1, 1)))[:3]
    h, w = data.shape[:2]
    face = P[:, 2] > head.joints['jaw'][2] - .06 * head.size
    front = face & (P[:, 1] < head.joints['eye_l'][1] + .05 * head.size)
    on = np.zeros((h, w), bool)
    tri = T[front[T].all(1)]
    rng = np.random.default_rng(0)
    t = tri[rng.integers(0, max(len(tri), 1), 900000)] if len(tri) else tri
    if len(t):
        r, q = np.sqrt(rng.random(len(t)))[:, None], rng.random(len(t))[:, None]
        at = uv[t[:, 0]] * (1 - r) + uv[t[:, 1]] * r * (1 - q) + uv[t[:, 2]] * r * q
        on[np.clip((at[:, 1] * h).astype(int), 0, h - 1), np.clip((at[:, 0] * w).astype(int), 0, w - 1)] = True
    return i, rgb, on


def up_(g, p): return gltf.up(g.accessor(p['attributes']['POSITION']).astype(float))


def skin_tone(rgb, on):
    """The middle colour of the face."""
    return np.median(rgb[on], axis=0)


def spots(rgb, on):
    """Only the small dark marks, whatever the tone: freckles and moles, without pigment, light or blush."""
    light = np.log(np.maximum(rgb.mean(2), 1e-4))
    light = np.where(on, light, np.median(light[on]))
    wide = box(light, max(3, rgb.shape[0] // 100))
    return np.clip(wide - light - .045, 0, .6) * on


def box(x, r):
    """The mean of a square of this radius round each place."""
    n = 2 * r + 1
    for axis in (0, 1):
        pad = [(0, 0), (0, 0)]; pad[axis] = (r + 1, r)
        c = np.cumsum(np.pad(x, pad, mode='edge'), axis)
        take = lambda a, b: np.take(c, np.arange(a, b), axis)
        x = (take(n, c.shape[axis]) - take(0, c.shape[axis] - n)) / n
    return x


def silhouette(V, T, size=256, high=None):
    """The head from the front as a picture, the same scale for all."""
    top = V[:, 2].max()
    V = V[:, (0, 2)] - [0, top - .17]
    out = np.zeros((size, size), bool)
    rng = np.random.default_rng(2)
    t = T[rng.integers(0, len(T), 500000)]
    r, q = np.sqrt(rng.random(len(t)))[:, None], rng.random(len(t))[:, None]
    P = V[t[:, 0]] * (1 - r) + V[t[:, 1]] * r * (1 - q) + V[t[:, 2]] * r * q
    at = np.floor((P / .30 + [.5, .5]) * size).astype(int)
    ok = ((at >= 0) & (at < size)).all(1)
    out[at[ok, 1], at[ok, 0]] = True
    return out


def iou(a, b): return float((a & b).sum() / max((a | b).sum(), 1))


def g5(g, head, reference):
    """Likeness to one person, against what was measured in their picture."""
    if not reference: return not_run('Likeness', 'no reference was given. Pass {landmarks: {name: [x, y]}, skinHex, silhouette}')
    marks, out = landmarks(head), []
    want = {k: v for k, v in (reference.get('landmarks') or {}).items() if k in marks}
    if len(want) >= 5:
        names = sorted(want)
        B = np.array([want[n][:2] for n in names], float)
        A = head.V[[marks[n] for n in names]][:, (0, 2)]
        if reference.get('yDown', True): B = B * [1, -1]
        if 'exocanthion_l' in want and 'exocanthion_r' in want: B = normal_face(B, names)
        else: B = B / np.ptp(B[:, 0])
        out.append(check('landmarks.nme', (lambda v: v <= LIMITS['nme'])(nme(A, B)), round(nme(A, B), 4), LIMITS['nme'], '%d marks' % len(names)))
    else: out.append(check('landmarks.nme', None, len(want), 5, 'a reference needs five of the marks by name: ' + ', '.join(sorted(marks)[:12]) + ' and others'))
    if reference.get('skinHex'):
        to_linear = character_module()['skin'].to_linear
        there = to_linear(np.array([int(reference['skinHex'].lstrip('#')[k:k + 2], 16) / 255 for k in (0, 2, 4)]))
        pic = skin_picture(g, head)
        d = delta_e2000(lab(skin_tone(pic[1], pic[2])), lab(there)) if pic else None
        out.append(check('skin.deltaE2000', None if d is None else d <= LIMITS['deltaE'], None if d is None else round(d, 2), LIMITS['deltaE'], 'the colour of the skin picture against the photo\'s skin, so the photo\'s light counts too'))
    if reference.get('silhouette') is not None:
        mask = np.asarray(reference['silhouette'], bool)
        mine = silhouette(head.V, head.T, mask.shape[0])
        out.append(check('silhouette.iou', iou(mine, mask) >= LIMITS['iou'], round(iou(mine, mask), 3), LIMITS['iou']))
    return gate('Likeness', out)


def g6(g, head, track=None):
    """A stylized face reads from afar: large eyes, a large head, a clean skin, and a smile that moves much."""
    track = track or g.extras.get('styleTrack') or ('stylized' if 'styl' in os.path.basename(g.path).lower() else 'photoreal')
    if not track.startswith('styl'): return {'title': 'Stylized appeal', 'status': 'not_applicable', 'reason': 'this character is ' + track, 'checks': []}
    everything = g.whole()
    top, low = everything[0][:, 2].max(), everything[0][:, 2].min()
    M, rig = landmarks(head), head.rig
    chin = head.V[M['gnathion'], 2]
    skull = head.V[:, 2].max() - chin
    opening = np.linalg.norm(head.V[M['lid_u_l']] - head.V[M['lid_d_l']])
    face = np.linalg.norm(head.V[M['zygion_l']] - head.V[M['zygion_r']])
    smile = float(np.linalg.norm(head.shapes.get('mouthSmileLeft', np.zeros((1, 3))), axis=1).max())
    pic = skin_picture(g, head)
    dirt = float(spots(pic[1], pic[2])[pic[2]].mean()) if pic else None
    return gate('Stylized appeal', [check('eyes.large', opening / face >= .1, round(float(opening / face), 3), .1, 'how far the lids stand apart over the width of the face. ROSSA\'s photoreal base reads .071 and its stylized base .141'),
                                    check('head.large', (top - low) / skull <= 6.8, round(float((top - low) / skull), 2), 6.8, 'heads tall. ROSSA\'s photoreal base reads 7.9. The limit is a choice and not a measurement of a film'),
                                    check('smile.large', smile / face >= .07, round(smile / face, 3), .07, 'how far the corner of the mouth goes, over the width of the face'),
                                    check('skin.clean', None if dirt is None else dirt <= .02, None if dirt is None else round(dirt, 4), .02, 'small dark marks in the colour picture')])


def person(name, g, head=None, morphs=None):
    """What tells one character from another."""
    head = head or Head(g)
    V = head.V + sum((w * head.shapes[n] for n, w in (morphs or {}).items() if n in head.shapes), np.zeros_like(head.V))
    marks = landmarks(head)
    pic = skin_picture(g, head)
    import hashlib
    names = sorted(marks)
    return {'name': name, 'marks': normal_face(V[[marks[n] for n in names]], names), 'shape': silhouette(V, head.T), 'picture': hashlib.sha256(g.image(pic[0])).hexdigest() if pic else None,
            'spots': spots(pic[1], pic[2]) if pic else None, 'tone': lab(skin_tone(pic[1], pic[2])) if pic else None}


def g7(people):
    """No two characters of a cast are one face or one skin."""
    if len(people) < 2: return not_run('Anti-clone', 'it takes two characters or more. Pass --cast, or `cast` with other GLB files')
    pairs, same, shared, close = [], [], [], []
    for i, a in enumerate(people):
        for b in people[i + 1:]:
            row = {'pair': [a['name'], b['name']], 'landmarkNme': round(nme(a['marks'], b['marks']), 4), 'silhouetteIoU': round(iou(a['shape'], b['shape']), 3)}
            if a['tone'] and b['tone']: row['skinDeltaE2000'] = round(delta_e2000(a['tone'], b['tone']), 2)
            if a['picture']: row['sameSkinPicture'] = a['picture'] == b['picture']
            if a['spots'] is not None and b['spots'] is not None and a['spots'].shape == b['spots'].shape:
                x, y = a['spots'].ravel(), b['spots'].ravel()
                on = (x > 0) | (y > 0)
                row['sharedMarks'] = round(float((x * y).sum() / max(np.sqrt((x * x).sum() * (y * y).sum()), 1e-12)), 3) if on.any() else 0.0
            if row.get('sameSkinPicture'): same.append(row['pair'])
            if row.get('sharedMarks', 0) > LIMITS['freckles']: shared.append(row['pair'])
            if row['landmarkNme'] < LIMITS['apart']: close.append(row['pair'])
            pairs.append(row)
    out = gate('Anti-clone', [check('skin.uniquePicture', not same, {'samePairs': same, 'pictures': {p['name']: (p['picture'] or 'none')[:16] for p in people}}, 'a picture of its own for each character'),
                              check('skin.uniqueMarks', not shared, {'sharedPairs': shared}, LIMITS['freckles'], 'freckles and moles in the same places, whatever the tint. 1 is the same skin, 0 is none in common'),
                              check('face.identitiesApart', not close, {'tooClose': close}, LIMITS['apart'], 'mean distance of the marks in eye distances')])
    out['hardFail'] = bool(same or shared)
    out['pairs'] = pairs
    return out
