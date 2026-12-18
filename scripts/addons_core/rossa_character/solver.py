"""The body in centimetres and the face in millimetres: what a tape reads on the mesh, and the shapes that make it read a target.

The photoreal base brings its own shapes (Anny, MakeHuman's CC0 measure shapes and ICT-FaceKit). Every other base is
measured by the same tape and shaped by the warps alone, which are smooth functions of space, so that the eyes, the
teeth, the hair and the joints take the same motion as the skin."""
import math
import copy
import os

import numpy as np

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'human_model.npz') if '__file__' in globals() else ''
TAPES = ('heightCm', 'chestCm', 'waistCm', 'hipCm', 'shoulderWidthCm', 'inseamCm', 'headCircumferenceCm')
ARMS = ('upperarm', 'lowerarm', 'hand', 'thumb', 'index', 'middle', 'ring', 'pinky')
# One step of each unitless face control, in mm of the reading that shows it.
FACE_STEP = {'jawTaper': ('bigonialMm', -8), 'noseBridgeHeight': ('bridgeMm', 3.5), 'bizygomaticWidth': ('bizygomaticMm', 8),
             'lipFullness': ('lipsMm', 4), 'chinProjection': ('chinMm', 5), 'browArch': ('browMm', 3)}
FACE_READS = ('philtrumMm', 'intercanthalMm', 'bigonialMm', 'bridgeMm', 'bizygomaticMm', 'lipsMm', 'chinMm', 'browMm')


def smooth(t):
    t = np.clip(t, 0, 1)
    return t * t * (3 - 2 * t)


def hull_length(points):
    """A tape round these 2D points: the perimeter of their convex hull."""
    p = np.unique(np.round(points, 6), axis=0)
    if len(p) < 3: return 0.0

    def half(rows):
        out = []
        for q in rows:
            while len(out) > 1 and (out[-1][0] - out[-2][0]) * (q[1] - out[-2][1]) - (out[-1][1] - out[-2][1]) * (q[0] - out[-2][0]) <= 0: out.pop()
            out.append(q)
        return out[:-1]
    rows = p.tolist()
    ring = np.array(half(rows) + half(rows[::-1]))
    return float(np.linalg.norm(ring - np.roll(ring, 1, 0), axis=1).sum())


def cut(V, tris, z):
    """The points where the plane at height z cuts these triangles."""
    h = V[:, 2] - z
    t = tris[(h[tris].min(1) < 0) & (h[tris].max(1) >= 0)]
    out = []
    for i, j in ((0, 1), (1, 2), (2, 0)):
        a, b = t[:, i], t[:, j]
        k = (h[a] < 0) != (h[b] < 0)
        a, b = a[k], b[k]
        f = (h[a] / (h[a] - h[b]))[:, None]
        out.append((V[a] + (V[b] - V[a]) * f)[:, :2])
    return np.concatenate(out) if out else np.zeros((0, 2))


class Body:
    """A skinned mesh with the marks a tape needs. `weights` is {joint: (V,) weight} for the joints it names.

    `like` is the same mesh in another shape. Its bony marks stay where they are, and the waist and hip are found again near its own."""

    def __init__(self, V, tris, joints, weights, marks=None, like=None):
        self.V, self.tris, self.joints = np.asarray(V, float), np.asarray(tris, np.int64), dict(joints)
        total = lambda *starts: sum((w for n, w in weights.items() if n.startswith(starts)), np.zeros(len(self.V)))
        arm, head = total(*ARMS), total('head', 'neck_02', 'jaw', 'eye_')
        self.torso = self.tris[(arm[self.tris] < .5).all(1)]
        self.skull = self.tris[(head[self.tris] > .5).all(1)]
        self.marks = dict(marks or {})
        self._levels(arm, like)

    def _levels(self, arm, like):
        """The vertices that carry each level. They move with the skin."""
        V, j = self.V, self.joints
        core = np.flatnonzero(arm < .3)
        C = V[core]
        if like:
            self.crotch, self.chest, self.acromion, self.brow = like.crotch, like.chest, like.acromion, like.brow
            low = V[self.crotch, 2]; span = j['upperarm_l'][2] - low
            girth = lambda z: hull_length(cut(V, self.torso, z))
            pick = lambda z: core[np.argmin(np.abs(C[:, 2] - z) + np.abs(C[:, 0]) * .2 + np.maximum(C[:, 1] - j['spine_03'][1], 0))]
            near = lambda at: np.linspace(-.1, .1, 13) * span + V[at, 2]
            zs = near(like.waist); self.waist = pick(zs[np.argmin([girth(z) for z in zs])])
            zs = np.maximum(near(like.hip), low + .01); self.hip = pick(zs[np.argmax([girth(z) for z in zs])])
            return
        crotch_at = (np.abs(C[:, 0]) < .006) & (C[:, 2] > j['calf_l'][2]) & (C[:, 2] < j['thigh_l'][2] + .03)
        self.crotch = core[crotch_at][np.argmin(C[crotch_at, 2])]
        top, low = j['upperarm_l'][2], V[self.crotch, 2]
        span = top - low
        girth = lambda z: hull_length(cut(V, self.torso, z))
        pick = lambda z: core[np.argmin(np.abs(C[:, 2] - z) + np.abs(C[:, 0]) * .2 + np.maximum(C[:, 1] - j['spine_03'][1], 0))]
        zs = low + span * np.linspace(.30, .72, 18)
        self.waist = pick(zs[np.argmin([girth(z) for z in zs])])
        zs = np.linspace(low + .01, low + span * .34, 12)
        self.hip = pick(zs[np.argmax([girth(z) for z in zs])])
        chest = core[(C[:, 2] > low + span * .62) & (C[:, 2] < low + span * .9) & (np.abs(C[:, 0]) > .03)]
        self.chest = chest[np.argmin(V[chest, 1])]
        self.acromion = []
        for side in 'lr':
            # The acromion is the bone's edge above the joint and 2 cm outside it, on a body 1.6 m tall.
            p = np.array(j['upperarm_' + side]) * [1, 1, 1] + [np.sign(j['upperarm_' + side][0]) * .0125 * np.ptp(V[:, 2]), 0, 0]
            near = np.flatnonzero((np.hypot(V[:, 0] - p[0], V[:, 1] - p[1]) < .012) & (np.abs(V[:, 2] - p[2]) < .1))
            self.acromion.append(near[np.argmax(V[near, 2])])
        H = V[np.unique(self.skull)] if len(self.skull) else C
        eyes = (np.array(j['eye_l']) + j['eye_r'])[2] / 2
        top = H[:, 2].max()
        zs = eyes + (top - eyes) * np.linspace(.2, .6, 9)
        level = zs[np.argmax([hull_length(cut(V, self.skull, z)) for z in zs])] if len(self.skull) else eyes
        skull = np.unique(self.skull)
        self.brow = skull[np.argmin(np.abs(V[skull, 2] - level) + np.abs(V[skull, 0]) * .2 + np.maximum(V[skull, 1] - j['eye_l'][1], 0))]

    def tape(self, V=None):
        """What a tape reads, in cm."""
        V = self.V if V is None else V
        rings = getattr(self, 'rings', None) or {'chest': self.torso, 'waist': self.torso, 'hip': self.torso, 'brow': self.skull}
        around = lambda name: 100 * hull_length(cut(V, rings[name], V[getattr(self, name), 2] + 1e-6))
        floor = V[:, 2].min()
        return {'heightCm': 100 * float(V[:, 2].max() - floor), 'chestCm': around('chest'), 'waistCm': around('waist'),
                'hipCm': around('hip'), 'shoulderWidthCm': 100 * float(np.linalg.norm(V[self.acromion[0]] - V[self.acromion[1]])),
                'inseamCm': 100 * float(V[self.crotch, 2] - floor), 'headCircumferenceCm': around('brow')}

    def near(self, V, reach=.07):
        """The same body with only the vertices a tape can touch while the shapes move: (vertices, the small Body)."""
        small = Body.__new__(Body)
        part = lambda at, tris: tris[(np.abs(V[tris, 2] - V[at, 2]) < reach).all(1)]
        rings = {'chest': part(self.chest, self.torso), 'waist': part(self.waist, self.torso), 'hip': part(self.hip, self.torso), 'brow': part(self.brow, self.skull)}
        low, high = V[:, 2].min(), V[:, 2].max()
        ends = np.flatnonzero((V[:, 2] < low + .02) | (V[:, 2] > high - .02))
        keep = np.unique(np.concatenate([r.ravel() for r in rings.values()] + [ends, [self.crotch, self.waist, self.hip, self.chest, self.brow, *self.acromion]]))
        new = np.full(len(V), -1); new[keep] = np.arange(len(keep))
        small.V, small.rings, small.marks = V[keep], {k: new[v] for k, v in rings.items()}, {}
        small.acromion = [new[i] for i in self.acromion]
        for k in ('crotch', 'waist', 'hip', 'chest', 'brow'): setattr(small, k, new[getattr(self, k)])
        return keep, small

    def face(self, V=None):
        """Farkas' readings of the face, in mm."""
        V, m = self.V if V is None else V, self.marks
        p = lambda n: V[m[n]]
        wide = lambda n: 1000 * float(np.linalg.norm(p(n + '_l') - p(n + '_r')))
        eye = (p('endocanthion_l') + p('endocanthion_r')) / 2
        rim = (p('lid_u_l') + p('lid_u_r')) / 2
        stomion = (p('lip_u0_l') + p('lip_d0_l')) / 2
        return {'philtrumMm': 1000 * float(np.linalg.norm(p('subnasale') - p('labiale_superius'))), 'intercanthalMm': wide('endocanthion'),
                'bizygomaticMm': wide('zygion'), 'bigonialMm': wide('gonion'), 'bridgeMm': 1000 * float(eye[1] - p('sellion')[1]),
                'lipsMm': 1000 * float(np.linalg.norm(p('labiale_superius') - stomion) + np.linalg.norm(p('labiale_inferius') - stomion)),
                'chinMm': 1000 * float(p('subnasale')[1] - p('pogonion')[1]), 'browMm': 1000 * float((p('brow_l') + p('brow_r'))[2] / 2 - rim[2])}


class Warp:
    """A smooth motion of space, per unit: a sum of soft pushes, or a scale about a place."""

    def __init__(self, pushes=(), scales=(), above=None):
        self.pushes, self.scales, self.above = pushes, scales, above

    def __call__(self, points):
        P = np.asarray(points, float)
        out = np.zeros_like(P)
        for at, way, reach in self.pushes:
            out += np.exp(-np.sum(((P - at) / reach) ** 2, -1) / 2)[:, None] * way
        for at, by, reach in self.scales:
            r = P - at
            out += (by * np.exp(-np.maximum(np.linalg.norm(r, axis=1) / reach - 1, 0) ** 2 * 2))[:, None] * r
        if self.above:
            at, by, low, high = self.above
            out += (by * smooth((P[:, 2] - low) / (high - low)))[:, None] * (P - at)
        return out


def face_warps(V, marks, eyes):
    """The soft pushes that take up what the scanned identities cannot reach alone."""
    p = lambda n: V[marks[n]]
    both = lambda n, way, reach: [(p(n + '_l'), np.array(way) * 1e-3, reach), (p(n + '_r'), np.array(way) * [-1e-3, 1e-3, 1e-3], reach)]
    wide = np.array([.012, .012, .012])
    return {
        'philtrumMm': Warp([(p('subnasale'), np.array([0, 0, 5e-4]), wide), (p('labiale_superius'), np.array([0, 0, -5e-4]), np.array([.018, .012, .006]))]),
        'intercanthalMm': Warp(both('endocanthion', (.5, 0, 0), wide)),
        'bigonialMm': Warp(both('gonion', (.5, 0, 0), np.array([.028, .032, .026]))), 'bizygomaticMm': Warp(both('zygion', (.5, 0, 0), np.array([.026, .032, .024]))),
        'bridgeMm': Warp([(p('sellion'), np.array([0, -1e-3, 0]), np.array([.009, .014, .016]))]),
        'lipsMm': Warp([(p('labiale_superius'), np.array([0, -4e-4, 5e-4]), np.array([.017, .010, .0055])),
                        (p('labiale_inferius'), np.array([0, -4e-4, -5e-4]), np.array([.017, .010, .0055]))]),
        'chinMm': Warp([(p('pogonion'), np.array([0, -1e-3, 0]), np.array([.02, .02, .016]))]), 'browMm': Warp(both('brow', (0, 0, 1), np.array([.016, .02, .009])))}


def direct_warps(V, marks, eyes, dna):
    """The two controls that are a scale and not a distance: the eyes with their sockets, and the round of the nose tip."""
    a = dna['anthropometricsMm']
    out = []
    if a['eyeScale']:
        out.append((Warp(scales=[(np.array(e), .16, .0135) for e in eyes]), a['eyeScale']))
    if a['noseTipRoundness'] and 'pronasale' in marks:
        tip = V[marks['pronasale']] + [0, .010, 0]
        out.append((Warp(scales=[(tip, .16, .010)]), a['noseTipRoundness']))
    return out


def head_warp(joints):
    neck, eye = np.array(joints['neck_02']), (np.array(joints['eye_l']) + joints['eye_r']) / 2
    centre = np.array([0, joints['head'][1], joints['head'][2]], float)
    return Warp(above=(centre, .1, neck[2] - .01, neck[2] + (eye[2] - neck[2]) * .6))


def body_warps(joints, top):
    """For a base with no shapes of its own: girths push away from the spine, legs and height stretch along it."""
    j = {k: np.array(v, float) for k, v in joints.items()}
    hip, shoulder = j['thigh_l'][2], j['upperarm_l'][2]
    spine = j['spine_03'][1]

    class Girth(Warp):
        def __init__(self, z, tall): self.z, self.tall = z, tall

        def __call__(self, P):
            P = np.asarray(P, float)
            inside = np.exp(-np.maximum(np.abs(P[:, 0]) / abs(j['upperarm_l'][0]) - .95, 0) ** 2 * 60)
            k = .1 * np.exp(-((P[:, 2] - self.z) / self.tall) ** 2 / 2) * inside
            return np.stack([k * P[:, 0], k * (P[:, 1] - spine), 0 * k], 1)

    class Stretch(Warp):
        def __init__(self, low, high): self.low, self.high = low, high

        def __call__(self, P):
            P = np.asarray(P, float)
            return np.stack([0 * P[:, 0], 0 * P[:, 0], .1 * np.clip(P[:, 2] - self.low, 0, self.high - self.low)], 1)

    class Wide(Warp):
        def __init__(self): pass

        def __call__(self, P):
            P = np.asarray(P, float)
            k = smooth((np.abs(P[:, 0]) - .03) / (abs(j['upperarm_l'][0]) - .03)) * smooth((P[:, 2] - hip) / (shoulder - hip)) * smooth((j['neck_01'][2] + .05 - P[:, 2]) / .05)
            return np.stack([.01 * np.sign(P[:, 0]) * k, 0 * k, 0 * k], 1)
    span = shoulder - hip
    return {'chestCm': Girth(hip + span * .72, span * .16), 'waistCm': Girth(hip + span * .42, span * .13), 'hipCm': Girth(hip + span * .04, span * .16),
            'shoulderWidthCm': Wide(), 'inseamCm': Stretch(0, hip), 'heightCm': Stretch(hip, j['neck_01'][2])}


class Human:
    """The photoreal base: its mesh, its shapes and its skeleton, from data/human_model.npz."""

    def __init__(self, path=None):
        with np.load(path or find_data()) as z:
            d = {k: z[k] for k in z.files}
        self.d, self.V, self.tris, self.n_body = d, d['V'].astype(float), d['tris'].astype(np.int64), int(d['n_body'])
        self.names, self.parents = [str(n) for n in d['joints']], d['parents'].tolist()
        self.rest, self.tails, self.frames = d['rest'].astype(float), d['tails'].astype(float), d['frames'].astype(float)
        self.channels = [str(n) for n in d['channels']]
        self.arkit = [str(n) for n in d['arkit']]
        self.marks = dict(zip([str(n) for n in d['mark_names']], d['mark_idx'].tolist()))
        self.joints = dict(zip(self.names, self.rest.tolist()))

    def weights(self):
        out = {}
        for k in range(4):
            for j in np.unique(self.d['w_idx'][:, k]):
                at = self.d['w_idx'][:, k] == j
                out.setdefault(self.names[j], np.zeros(len(self.V)))[at] += self.d['w_val'][at, k] / 255
        return out

    def sparse(self, kind, i):
        """(vertices, how they move in metres) of shape i. kind: ch, ak or co."""
        a, b = self.d[kind + '_ptr'][i], self.d[kind + '_ptr'][i + 1]
        return self.d[kind + '_idx'][a:b].astype(np.int64), self.d[kind + '_val'][a:b].astype(float) / 1000

    def body(self):
        return Body(self.V, self.tris, self.joints, self.weights(), self.marks)

    def shaped(self, weights, warps=()):
        """(vertices, joints) with these channel weights and these (warp, amount) laid on."""
        V, J = self.V.copy(), self.rest.copy()
        for name, w in weights.items():
            if w:
                i = self.channels.index(name)
                at, move = self.sparse('ch', i)
                V[at] += w * move
                J += w * self.d['ch_joint'][i]
        for warp, amount in warps:
            V += amount * warp(self.V)
            J += amount * warp(self.rest)
        return V, J


def find_data():
    for path in (os.environ.get('ROSSA_CHARACTER_DATA', ''), DATA, '/work/human_model.npz', '/rossa/human_model.npz'):
        if path and os.path.exists(path): return path
    raise ValueError('the photoreal base needs human_model.npz. Add rossa_character/data/human_model.npz to the open file, or name its place in ROSSA_CHARACTER_DATA')


def phenotype(dna):
    """Anny's channels for an age, a sex and a build."""
    d = dna['demographics']
    age = d['ageYears']
    neutral = .25 - .08 * d['sexRatio']
    child = smooth((18 - age) / 10) if age < 18 else 0.0
    return {'anny_gender_male': d['sexRatio'] * float(1 - child), 'anny_age_child': float(child), 'anny_age_elderly': float(np.clip((age - 35) / 40, 0, 1.15)),
            'anny_weight_heavy': float(np.clip((d['bodyFat'] - neutral) / .2, 0, 1.8)), 'anny_weight_slim': float(np.clip((neutral - d['bodyFat']) / .12, 0, 1)),
            'anny_muscle_high': float(np.clip((d['muscleTone'] - .5) * 2, 0, 1))}


def identity(seed, strength=.55):
    """The scanned identities this seed mixes. Two seeds give two faces."""
    rng = np.random.default_rng(int(seed))
    mix = rng.normal(0, 1, 20) / (1 + np.arange(20) * .06)
    return np.clip(mix * strength, -1, 1)


def _newton(read, x, want, low, high, scale, rounds=7, step=.04, ridge=1e-3):
    """Damped least squares with bounds. read(x) gives the readings; want is the target."""
    now = read(x)
    for _ in range(rounds):
        gap = want - now
        if np.abs(gap).max() < .02: break
        J = np.empty((len(want), len(x)))
        for k in range(len(x)):
            h = step if x[k] + step <= high[k] else -step
            y = x.copy(); y[k] += h
            J[:, k] = (read(y) - now) / h
        free = np.ones(len(x), bool)
        for _ in range(len(x)):  # a shape at its limit leaves, and the others take its share
            A = J[:, free] * scale[free]
            move = np.zeros(len(x))
            move[free] = scale[free] * np.linalg.solve(A.T @ A + ridge * np.trace(A.T @ A) / max(1, free.sum()) * np.eye(free.sum()), A.T @ gap)
            stuck = free & (((x >= high - 1e-9) & (move > 0)) | ((x <= low + 1e-9) & (move < 0)))
            if not stuck.any() or stuck.sum() == free.sum(): break
            free &= ~stuck
        for share in (1, .5, .25):
            y = np.clip(x + share * move, low, high)
            there = read(y)
            if np.linalg.norm(want - there) < np.linalg.norm(gap): break
        else: break
        x, now = y, there
    return x, now


LOCAL = {'chestCm': 'chest', 'waistCm': 'waist', 'hipCm': 'hip', 'shoulderWidthCm': 'shoulder', 'inseamCm': 'leg'}


def _channels(x):
    """The solver's seven numbers as channel weights."""
    tall, chest, waist, hip, shoulder, leg, _ = x
    out = {'anny_height_tall': max(tall, 0), 'anny_height_short': max(-tall, 0)}
    for name, v in (('chest', chest), ('waist', waist), ('hip', hip), ('shoulder', shoulder), ('upperleg', leg), ('lowerleg', leg)):
        out[name + '+'], out[name + '-'] = max(v, 0), max(-v, 0)
    return out


def solve_body(human, dna, body=None):
    """Channel weights, warps and a report in which every measurement says its target, its reading and the gap in mm.

    The narrowest and the widest places of a body move as it changes, so the tape's levels are found again on the result."""
    first = body = body or human.body()
    weights, build = human.weights(), dna['demographics']['bodyFat']
    for _ in range(8):
        out = _solve_at(human, {**dna, 'demographics': {**dna['demographics'], 'bodyFat': build}}, body)
        V, J = human.shaped(out['weights'], out['warps'])
        there = Body(V, human.tris, dict(zip(human.names, J)), weights, human.marks, first)
        now, then = there.tape(), body.tape(V)
        # A girth that its own shape cannot reach needs a heavier or a slimmer person.
        short = -max((out['report'][k]['gapMm'] or 0 for k in ('waistCm', 'hipCm', 'chestCm')), key=abs)
        if abs(short) > .8 and 0 < build < 1: build = float(np.clip(build + np.clip(short * .006, -.12, .12), 0, 1))
        elif all(abs(now[k] - then[k]) * out['scale'] < .15 for k in ('waistCm', 'hipCm')): break
        body = copy.copy(body)
        body.waist, body.hip = there.waist, there.hip
    if build != dna['demographics']['bodyFat']: out['report']['bodyFatUsed'] = round(build, 3)
    return out


def _solve_at(human, dna, body):
    base = phenotype(dna)
    for i, c in enumerate(identity(dna['demographics']['identitySeed'])):
        base['face_id_%02d' % (i + 1)] = float(c)
    skull = head_warp(human.joints)
    V0, _ = human.shaped(base)
    keep, small = body.near(V0)
    spot = np.full(len(V0), -1); spot[keep] = np.arange(len(keep))
    moves = {}
    for name in ['anny_height_tall', 'anny_height_short'] + [n + s for n in ('chest', 'waist', 'hip', 'shoulder', 'upperleg', 'lowerleg') for s in '+-']:
        at, move = human.sparse('ch', human.channels.index(name))
        moves[name] = np.zeros((len(keep), 3)); moves[name][spot[at][spot[at] >= 0]] = move[spot[at] >= 0]
    skull_move = skull(human.V[keep])

    def read(x):
        V = small.V + x[6] * skull_move
        for name, w in _channels(x).items():
            if w: V += w * moves[name]
        tape = small.tape(V)
        return np.array([tape[k] for k in TAPES])
    start = read(np.zeros(7))
    asked = np.array([dna['measurementsCm'][k] if dna['measurementsCm'][k] is not None else np.nan for k in TAPES])
    want = np.where(np.isnan(asked), start, asked)
    if not np.isnan(asked[0]):
        # Nobody tapes every part: what was not asked for keeps the proportions at the asked height.
        want = np.where(np.isnan(asked), start * (asked[0] / start[0]) ** np.array([1, .6, .6, .6, .8, 1, .25]), want)
    limit = np.array([1.4, 1.6, 1.6, 1.6, 2.2, 1.4, 2.5])
    x, now, grow = np.zeros(7), start, 1.0
    if not np.allclose(want, start):
        # A height beyond the shapes' reach scales the whole body, so the girths are solved again for that scale.
        for _ in range(3):
            x, now = _newton(read, x, want / grow, -limit, limit, np.array([1, 1, 1, 1, 1, .7, 1]), rounds=12)
            if abs(now[0] * grow - want[0]) < .05: break
            grow = float(want[0] / now[0])
    report = {k: {'targetCm': None if np.isnan(asked[i]) else round(float(asked[i]), 2), 'measuredCm': round(float(now[i] * grow), 2),
                  'gapMm': None if np.isnan(asked[i]) else round(float((now[i] * grow - asked[i]) * 10), 2)} for i, k in enumerate(TAPES)}
    if abs(grow - 1) > 1e-6: report['scaledWholeBody'] = round(float(grow), 4)
    weights = {**base, **{k: float(v) for k, v in _channels(x).items() if v}}
    return {'weights': weights, 'warps': [(skull, float(x[6]))] if x[6] else [], 'scale': float(grow), 'report': report}


def solve_face(human, dna, solved, body=None):
    """Turns the named controls into scanned identities first and soft pushes for what is left, and reads the result back."""
    body = body or human.body()
    ids = ['face_id_%02d' % (i + 1) for i in range(20)]
    V0, J0 = human.shaped(solved['weights'], solved['warps'])
    eyes = [J0[human.names.index(n)] for n in ('eye_l', 'eye_r')]
    soft = face_warps(V0, human.marks, eyes)
    direct = direct_warps(V0, human.marks, eyes, dna)
    for warp, amount in direct: V0 = V0 + amount * warp(V0)
    a = dna['anthropometricsMm']
    start = body.face(V0)
    want = np.array([start[k] for k in FACE_READS])
    asked = {}
    for k in ('philtrumMm', 'intercanthalMm'):
        if a[k] is not None: asked[k] = a[k]
    for k, (read_name, step) in FACE_STEP.items():
        if a[k]: asked[read_name] = start[read_name] + a[k] * step
    for k, v in asked.items(): want[FACE_READS.index(k)] = v
    spots = np.array(sorted(set(human.marks.values())))
    tiny = Body.__new__(Body)
    tiny.V, tiny.marks = V0[spots], {k: int(np.searchsorted(spots, v)) for k, v in human.marks.items()}
    moves = np.zeros((20 + len(FACE_READS), len(spots), 3))
    for i, n in enumerate(ids):
        at, move = human.sparse('ch', human.channels.index(n))
        hit = np.isin(at, spots)
        moves[i, np.searchsorted(spots, at[hit])] = move[hit]
    for i, k in enumerate(FACE_READS): moves[20 + i] = soft[k](tiny.V)
    seed = np.array([solved['weights'].get(n, 0) for n in ids])

    def read(x):
        face = tiny.face(tiny.V + np.tensordot(x - np.r_[seed, np.zeros(len(FACE_READS))], moves, 1))
        return np.array([face[k] for k in FACE_READS])
    x = np.r_[seed, np.zeros(len(FACE_READS))]
    # An identity may move .35 from the seed's, so that asking for one thing does not give another person.
    near = np.r_[np.maximum(seed - .35, -1.2), np.full(8, -9.0)], np.r_[np.minimum(seed + .35, 1.2), np.full(8, 9.0)]
    if asked: x, now = _newton(read, x, want, near[0], near[1], np.r_[np.full(20, .12), np.full(8, 1.0)], rounds=5, step=.1)
    else: now = want
    controls = {v[0]: k for k, v in FACE_STEP.items()}
    report = {controls.get(k, k): {'reading': k, 'targetMm': round(float(asked[k]), 2) if k in asked else None, 'measuredMm': round(float(now[i]), 2),
                                   'gapMm': round(float(now[i] - asked[k]), 2) if k in asked else None} for i, k in enumerate(FACE_READS)}
    weights = {**solved['weights'], **dict(zip(ids, (float(v) for v in x[:20])))}
    warps = direct + [(soft[k], float(w)) for k, w in zip(FACE_READS, x[20:]) if abs(w) > 1e-4]
    return {**solved, 'weights': weights, 'face_warps': warps, 'face': report}


def solve(dna, human=None):
    """The whole character: {'weights', 'warps', 'face_warps', 'scale', 'report', 'face'}."""
    human = human or Human()
    body = human.body()
    return solve_face(human, dna, solve_body(human, dna, body), body)


def build(human, solved):
    """(vertices, joints) of a solved character, in metres."""
    V, J = human.shaped(solved['weights'], solved['warps'])
    for warp, amount in solved.get('face_warps', []):
        V, J = V + amount * warp(V), J + amount * warp(J)
    return V * solved['scale'], J * solved['scale']


def carry_marks(human, V, joints, stomion):
    """The photoreal base's face marks on another head: laid over it by the eyes and the mouth, then moved to the nearest skin."""
    frame = lambda j, mouth: ((np.array(j['eye_l']) + j['eye_r']) / 2, abs(j['eye_l'][0] - j['eye_r'][0]), (np.array(j['eye_l']) + j['eye_r'])[2] / 2 - mouth[2])
    m = human.marks
    mouth = (human.V[m['lip_u0_l']] + human.V[m['lip_d0_l']]) / 2
    (a, wide, tall), (b, wide2, tall2) = frame(human.joints, mouth), frame(joints, np.asarray(stomion))
    by = np.array([wide2 / wide, (wide2 / wide + tall2 / tall) / 2, tall2 / tall])
    front = np.flatnonzero(V[:, 2] > b[2] - 2.2 * tall2)
    out = {}
    for n, i in m.items():
        want = (human.V[i] - a) * by + b
        d = (V[front] - want) * [1, .45, 1]  # faces differ in depth more than in height and width
        out[n] = int(front[np.argmin((d ** 2).sum(1))])
    return out


def place(P, solved):
    """Where any point of a character's space goes: the body's warps, the face's, then the whole scale."""
    P = np.asarray(P, float)
    out = P + sum((a * w(P) for w, a in solved['warps']), np.zeros_like(P))
    return (out + sum((a * w(out) for w, a in solved['face_warps']), np.zeros_like(P))) * solved['scale']


def solve_warped(body, joints, dna):
    """The same answer as `solve` for a base with no shapes of its own, such as the stylized one. `body` has face marks."""
    girths, skull = body_warps(joints, body.V[:, 2].max()), head_warp(joints)
    warps = [girths[k] if k in girths else skull for k in TAPES]
    moves = [w(body.V) for w in warps]
    start = np.array([body.tape()[k] for k in TAPES])
    asked = np.array([dna['measurementsCm'][k] if dna['measurementsCm'][k] is not None else np.nan for k in TAPES])
    want = np.where(np.isnan(asked), start, asked)
    if not np.isnan(asked[0]): want = np.where(np.isnan(asked), start * (asked[0] / start[0]) ** np.array([1, .6, .6, .6, .8, 1, .25]), want)
    x, now = np.zeros(7), start
    if not np.allclose(want, start):
        read = lambda x: np.array([body.tape(body.V + np.tensordot(x, moves, 1))[k] for k in TAPES])
        limit = np.array([5, 4, 4, 4, 8, 5, 3.0])
        x, now = _newton(read, x, want, -limit, limit, np.ones(7), rounds=9, step=.1)
    report = {k: {'targetCm': None if np.isnan(asked[i]) else round(float(asked[i]), 2), 'measuredCm': round(float(now[i]), 2),
                  'gapMm': None if np.isnan(asked[i]) else round(float((now[i] - asked[i]) * 10), 2)} for i, k in enumerate(TAPES)}
    solved = {'weights': {}, 'warps': [(w, float(a)) for w, a in zip(warps, x) if abs(a) > 1e-6], 'face_warps': [], 'scale': 1.0, 'report': report}
    V = place(body.V, solved)
    eyes = place([joints['eye_l'], joints['eye_r']], solved)
    solved['face_warps'] = direct_warps(V, body.marks, eyes, dna)
    V = V + sum((a * w(V) for w, a in solved['face_warps']), np.zeros_like(V))
    soft, a = face_warps(V, body.marks, eyes), dna['anthropometricsMm']
    at = body.face(V)
    asked = {k: a[k] for k in ('philtrumMm', 'intercanthalMm') if a[k] is not None}
    size = np.linalg.norm(eyes[0] - eyes[1]) / .0601
    asked.update({name: at[name] + a[k] * step * size for k, (name, step) in FACE_STEP.items() if a[k]})
    move = {k: soft[k](V) for k in FACE_READS}
    amount = dict.fromkeys(FACE_READS, 0.0)
    for _ in range(12):  # the pushes overlap, so each takes a part of its own gap until none is left
        now = body.face(V + sum((v * move[k] for k, v in amount.items() if v), np.zeros_like(V)))
        for k, v in asked.items(): amount[k] = float(np.clip(amount[k] + (v - now[k]) * .8, -14, 14))
    controls = {v[0]: k for k, v in FACE_STEP.items()}
    solved['face'] = {controls.get(k, k): {'reading': k, 'targetMm': round(float(asked[k]), 2) if k in asked else None, 'measuredMm': round(now[k], 2),
                                           'gapMm': round(float(now[k] - asked[k]), 2) if k in asked else None} for k in FACE_READS}
    solved['face_warps'] = solved['face_warps'] + [(soft[k], v) for k, v in amount.items() if v]
    return solved
