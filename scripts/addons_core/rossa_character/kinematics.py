"""Rotations, the skeleton and motion files, in numpy. Quaternions are (w, x, y, z). Axes are Blender's: Z up, facing -Y.

A pose is held as each joint's turn against its parent in the armature's own axes, with the rest pose as no turn, so
nothing here depends on how a file rolled its bones."""
import base64
import json

import numpy as np

IDENTITY = np.array([1.0, 0, 0, 0])


def unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-12)


def mul(a, b):
    aw, ax, ay, az = np.moveaxis(np.asarray(a, float), -1, 0)
    bw, bx, by, bz = np.moveaxis(np.asarray(b, float), -1, 0)
    return np.stack([aw * bw - ax * bx - ay * by - az * bz, aw * bx + ax * bw + ay * bz - az * by,
                     aw * by - ax * bz + ay * bw + az * bx, aw * bz + ax * by - ay * bx + az * bw], -1)


def inv(q):
    return np.asarray(q, float) * [1, -1, -1, -1]


def turn(q, v):
    q, v = np.asarray(q, float), np.asarray(v, float)
    t = 2 * np.cross(q[..., 1:], v)
    return v + q[..., :1] * t + np.cross(q[..., 1:], t)


def about(axis, angle):
    angle = np.asarray(angle, float)[..., None] / 2
    return np.concatenate([np.cos(angle), np.sin(angle) * unit(np.asarray(axis, float))], -1)


def between(a, b):
    """The smallest turn from direction a to direction b."""
    a, b = np.broadcast_arrays(unit(np.asarray(a, float)), unit(np.asarray(b, float)))
    q = np.concatenate([1 + np.sum(a * b, -1, keepdims=True), np.cross(a, b)], -1)
    return unit(np.where(q[..., :1] < 1e-8, [0, 1, 0, 0], q))


def power(q, t):
    """The turn q taken by the fraction t."""
    q = np.where(np.asarray(q)[..., :1] < 0, -np.asarray(q, float), q)
    half = np.arccos(np.clip(q[..., :1], -1, 1))
    t = np.asarray(t, float)[..., None] if np.ndim(t) else t
    return np.concatenate([np.cos(half * t), np.where(half > 1e-9, np.sin(half * t) / np.maximum(np.sin(half), 1e-12), t) * q[..., 1:]], -1)


def matrix(q):
    w, x, y, z = np.moveaxis(np.asarray(q, float), -1, 0)
    return np.stack([np.stack([1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)], -1),
                     np.stack([2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)], -1),
                     np.stack([2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)], -1)], -2)


def from_matrix(m):
    m = np.asarray(m, float)
    xx, yy, zz = m[..., 0, 0], m[..., 1, 1], m[..., 2, 2]
    sq = lambda v: np.sqrt(np.maximum(v, 0)) / 2
    sign = lambda v: np.where(v < 0, -1.0, 1.0)
    # Each of the four forms is exact; the one with the largest part is the one without cancellation.
    w, x, y, z = sq(1 + xx + yy + zz), sq(1 + xx - yy - zz), sq(1 - xx + yy - zz), sq(1 - xx - yy + zz)
    a, b, c = m[..., 2, 1] - m[..., 1, 2], m[..., 0, 2] - m[..., 2, 0], m[..., 1, 0] - m[..., 0, 1]
    d, e, f = m[..., 0, 1] + m[..., 1, 0], m[..., 0, 2] + m[..., 2, 0], m[..., 1, 2] + m[..., 2, 1]
    forms = np.stack([np.stack([w, sign(a) * x, sign(b) * y, sign(c) * z], -1), np.stack([sign(a) * w, x, sign(d) * y, sign(e) * z], -1),
                      np.stack([sign(b) * w, sign(d) * x, y, sign(f) * z], -1), np.stack([sign(c) * w, sign(e) * x, sign(f) * y, z], -1)], -2)
    best = np.argmax(np.stack([w, x, y, z], -1), -1)
    return unit(np.take_along_axis(forms, best[..., None, None].repeat(4, -1), -2)[..., 0, :])


def steady(q):
    """The same turns with no sign flips between frames, so that a curve through them is smooth."""
    q = np.array(q, float)
    flips = np.cumprod(np.where(np.sum(q[1:] * q[:-1], -1) < 0, -1.0, 1.0), 0)
    q[1:] *= flips[..., None]
    return q


class Skeleton:
    def __init__(self, names, parents, rest):
        self.names, self.parents, self.rest = list(names), [int(p) for p in parents], np.asarray(rest, float)
        self.at = {n: i for i, n in enumerate(self.names)}
        depth = lambda i: 0 if self.parents[i] < 0 else 1 + depth(self.parents[i])
        self.order = sorted(range(len(self.names)), key=depth)

    def solve(self, local, root):
        """(turn of each joint against its rest, place of each joint) for F frames. `local` is {name: (F, 4)}."""
        frames = len(root)
        D, P = np.tile(IDENTITY, (frames, len(self.names), 1)), np.zeros((frames, len(self.names), 3))
        for i in self.order:
            p, q = self.parents[i], local.get(self.names[i])
            if p < 0:
                D[:, i] = IDENTITY if q is None else q
                P[:, i] = self.rest[i]
            else:
                D[:, i] = D[:, p] if q is None else mul(D[:, p], q)
                P[:, i] = P[:, p] + turn(D[:, p], self.rest[i] - self.rest[p])
            if self.names[i] == 'pelvis':
                P[:, i] += root
        return D, P

    def direction(self, a, b):
        return unit(self.rest[self.at[b]] - self.rest[self.at[a]])


def reach(skeleton, local, root, side, ankle, foot):
    """Two-bone IK: turns thigh and calf so that the ankle stands at `ankle` and the foot's turn is `foot` (both per frame)."""
    s, names = skeleton, ['thigh_' + side, 'calf_' + side, 'foot_' + side]
    thigh, calf, end = (s.at[n] for n in names)
    D, P = s.solve(local, root)
    hip = P[:, thigh]
    a, b = np.linalg.norm(s.rest[calf] - s.rest[thigh]), np.linalg.norm(s.rest[end] - s.rest[calf])
    line = ankle - hip
    far = np.linalg.norm(line, axis=1, keepdims=True)
    long = np.clip(far, abs(a - b) + 1e-4, (a + b) * .9995)
    way = line / np.maximum(far, 1e-9)
    # The knee bends the way the leg already bends, else forward.
    bend = P[:, calf] - hip
    bend = bend - np.sum(bend * way, 1, keepdims=True) * way
    ahead = turn(D[:, s.parents[thigh]], np.tile([0, -1.0, 0], (len(root), 1)))
    ahead = ahead - np.sum(ahead * way, 1, keepdims=True) * way
    bend = unit(np.where(np.linalg.norm(bend, axis=1, keepdims=True) > .004, bend, 0) * 20 + ahead * .2)
    cos = np.clip((a * a + long ** 2 - b * b) / (2 * a * long), -1, 1)
    knee = hip + way * a * cos + bend * a * np.sqrt(1 - cos ** 2)
    place = hip + way * long
    Dt = mul(between(turn(D[:, thigh], s.direction(names[0], names[1])), knee - hip), D[:, thigh])
    Dc = mul(Dt, inv(D[:, thigh])); Dc = mul(Dc, D[:, calf])
    Dc = mul(between(turn(Dc, s.direction(names[1], names[2])), place - knee), Dc)
    local[names[0]] = mul(inv(D[:, s.parents[thigh]]), Dt)
    local[names[1]] = mul(inv(Dt), Dc)
    local[names[2]] = mul(inv(Dc), foot)


# ---- motion files -------------------------------------------------------------------------------------------------

def _euler(order, degrees):
    q = np.tile(IDENTITY, (len(degrees), 1))
    for k, axis in enumerate(order):
        q = mul(q, about(np.eye(3)['XYZ'.index(axis)], np.radians(degrees[:, k])))
    return q


def _places(parents, offsets, turns, moves):
    G, P = [None] * len(parents), np.zeros((len(turns[0]), len(parents), 3))
    for j, p in enumerate(parents):
        step = offsets[j] + (0 if moves[j] is None else moves[j])
        G[j] = turns[j] if p < 0 else mul(G[p], turns[j])
        P[:, j] = step if p < 0 else P[:, p] + turn(G[p], np.broadcast_to(step, (len(P), 3)))
    return P


def read_motion(source):
    """{names, places (frames, joints, 3) in metres with Z up facing -Y, fps} of a BVH, a glTF with its data inside, or
    {"fps", "jointNames", "positions"}. Places are read and not turns, so the file's own bone axes do not matter."""
    if isinstance(source, str) and source.lstrip().startswith('HIERARCHY'):
        names, parents, offsets, channels, stack = [], [], [], [], []
        head, body = source.split('MOTION', 1)
        end = False
        for line in head.splitlines():
            word = line.split()
            if not word: continue
            if word[0] in ('ROOT', 'JOINT'):
                parents.append(stack[-1] if stack else -1); names.append(word[1]); offsets.append([0, 0, 0]); channels.append([])
            elif word[0] == 'End': end = True
            elif word[0] == '{': stack.append(-2 if end else len(names) - 1)
            elif word[0] == '}':
                if stack.pop() == -2: end = False
            elif word[0] == 'OFFSET' and not end: offsets[-1] = [float(v) for v in word[1:4]]
            elif word[0] == 'CHANNELS': channels[-1] = word[2:]
        rows = body.strip().splitlines()
        step = float(rows[1].split(':')[1])
        data = np.array([[float(v) for v in r.split()] for r in rows[2:] if r.strip()])
        turns, moves, at = [], [], 0
        for c in channels:
            part, at = data[:, at:at + len(c)], at + len(c)
            spin = [k for k, n in enumerate(c) if n.endswith('rotation')]
            move = [k for k, n in enumerate(c) if n.endswith('position')]
            turns.append(_euler([c[k][0] for k in spin], part[:, spin]))
            moves.append(part[:, move] if move else None)
        # A joint with its own position channels states its whole place, so the offset is not added twice.
        offsets = [np.zeros(3) if m is not None else np.array(o) for o, m in zip(offsets, moves)]
        places, fps = _places(parents, offsets, turns, moves), 1 / step
    else:
        doc = json.loads(source) if isinstance(source, str) else source
        if 'positions' in doc:
            names, places, fps = doc['jointNames'], np.array(doc['positions'], float), doc.get('fps', 30)
        elif 'animations' in doc:
            names, places, fps = _gltf_places(doc)
        else:
            raise ValueError('a motion is a BVH, a glTF file with its data inside, or {"fps", "jointNames", "positions"}')
    places = places[..., [0, 2, 1]] * [1, -1, 1]  # Y up facing +Z, to Z up facing -Y
    height = np.ptp(places[0, :, 2])
    if height > 10: places = places / 100
    return {'names': list(names), 'places': places, 'fps': float(fps)}


def _gltf_places(doc):
    uri = doc['buffers'][0].get('uri', '')
    if not uri.startswith('data:'): raise ValueError('the glTF keeps its data in another file. Use one that holds it, or the BVH')
    blob = base64.b64decode(uri.split(',', 1)[1])

    def read(i):
        a = doc['accessors'][i]; v = doc['bufferViews'][a['bufferView']]
        n = {'SCALAR': 1, 'VEC3': 3, 'VEC4': 4}[a['type']]
        return np.frombuffer(blob, '<f4', a['count'] * n, v.get('byteOffset', 0) + a.get('byteOffset', 0)).reshape(-1, n).astype(float)
    nodes, anim = doc['nodes'], doc['animations'][0]
    parent = {c: i for i, n in enumerate(nodes) for c in n.get('children', [])}
    order = sorted(range(len(nodes)), key=lambda i: _depth(parent, i))
    times, turns, moves = None, {}, {}
    for c in anim['channels']:
        s = anim['samplers'][c['sampler']]
        times = read(s['input'])[:, 0] if times is None else times
        if c['target']['path'] == 'rotation': turns[c['target']['node']] = read(s['output'])[:, [3, 0, 1, 2]]
        elif c['target']['path'] == 'translation': moves[c['target']['node']] = read(s['output'])
    still = lambda i: np.tile(np.array(nodes[i].get('rotation', [0, 0, 0, 1]), float)[[3, 0, 1, 2]], (len(times), 1))
    rows = [order.index(parent[i]) if i in parent else -1 for i in order]
    places = _places(rows, [np.zeros(3) if i in moves else np.array(nodes[i].get('translation', [0, 0, 0]), float) for i in order],
                     [turns.get(i, still(i)) for i in order], [moves.get(i) for i in order])
    return [nodes[i].get('name', 'node%d' % i) for i in order], places, (len(times) - 1) / max(times[-1] - times[0], 1e-6)


def _depth(parent, i):
    n = 0
    while i in parent: i, n = parent[i], n + 1
    return n


def _basis(up, left):
    z = unit(up)
    x = unit(left - np.sum(left * z, -1, keepdims=True) * z)
    return np.stack([x, np.cross(z, x), z], -1)


def retarget(motion, skeleton, fps):
    """A SOMA motion as this skeleton's local turns and pelvis path: {name: (F, 4)}, (F, 3)."""
    s, names = skeleton, {n: i for i, n in enumerate(motion['names'])}
    need = ['Hips', 'Chest', 'Head', 'Neck1'] + [a + b for a in ('Left', 'Right') for b in ('Arm', 'ForeArm', 'Hand', 'Leg', 'Shin', 'Foot')]
    lost = [n for n in need if n not in names]
    if lost: raise ValueError('the motion lacks the joints ' + ', '.join(lost))
    old = np.arange(len(motion['places'])) / motion['fps']
    count = max(2, int(round(old[-1] * fps)) + 1)
    when = np.arange(count) / fps
    flat = motion['places'].reshape(len(old), -1)
    S = np.stack([np.interp(when, old, flat[:, k]) for k in range(flat.shape[1])], 1).reshape(count, -1, 3)
    g = lambda n: S[:, names[n]]
    r = lambda n: s.rest[s.at[n]]
    frame = lambda up, left, up0, left0: from_matrix(_basis(up, left) @ _basis(up0, left0).T)
    D = {}
    D['pelvis'] = frame(g('Chest') - g('Hips'), g('LeftLeg') - g('RightLeg'), r('spine_03') - r('pelvis'), r('thigh_l') - r('thigh_r'))
    D['spine_05'] = frame(g('Neck1') - g('Chest'), g('LeftArm') - g('RightArm'), r('neck_01') - r('spine_03'), r('upperarm_l') - r('upperarm_r'))
    if 'LeftEye' in names:
        D['head'] = frame((g('LeftEye') + g('RightEye')) / 2 - g('Head'), g('LeftEye') - g('RightEye'), (r('eye_l') + r('eye_r')) / 2 - r('head'), r('eye_l') - r('eye_r'))
    else:
        D['head'] = D['spine_05']
    local, steps = {'pelvis': D['pelvis']}, ['spine_01', 'spine_02', 'spine_03', 'spine_04', 'spine_05']
    bend = mul(inv(D['pelvis']), D['spine_05'])
    for n in steps: local[n] = power(bend, 1 / len(steps))
    bend = mul(inv(D['spine_05']), D['head'])
    for n in ('neck_01', 'neck_02', 'head'): local[n] = power(bend, 1 / 3)
    for side, Side in (('l', 'Left'), ('r', 'Right')):
        for chain, parts, start in ((('upperarm_', 'lowerarm_', 'hand_'), ('Arm', 'ForeArm', 'Hand'), 'spine_05'), (('thigh_', 'calf_', 'foot_'), ('Leg', 'Shin', 'Foot'), 'pelvis')):
            before = D[start]
            for k in range(2):
                a, b = chain[k] + side, chain[k + 1] + side
                now = mul(between(turn(before, s.direction(a, b)), g(Side + parts[k + 1]) - g(Side + parts[k])), before)
                local[a], before = mul(inv(before), now), now
            D[chain[1] + side] = before
        toe = next((n for n in (Side + 'ToeBase', Side + 'Toe', Side + 'ToeEnd') if n in names), None)
        if toe:
            before = D['calf_' + side]
            now = mul(between(turn(before, s.direction('foot_' + side, 'ball_' + side)), g(toe) - g(Side + 'Foot')), before)
            local['foot_' + side] = mul(inv(before), now)
    legs = lambda p: np.linalg.norm(p[0] - p[1], axis=-1).mean() + np.linalg.norm(p[1] - p[2], axis=-1).mean()
    size = legs([r('thigh_l'), r('calf_l'), r('foot_l')]) / legs([g('LeftLeg'), g('LeftShin'), g('LeftFoot')])
    path = g('Hips') * size
    root = path - [path[0, 0], path[0, 1], 0] - [0, 0, r('pelvis')[2]]
    _, P = s.solve(local, root)
    root[:, 2] -= min(np.percentile(P[:, s.at['ball_' + x], 2], 5) - r('ball_' + x)[2] for x in 'lr')
    return local, root
