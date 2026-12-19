"""What a head's own expressions say about its jaw, lips and lids, and the shapes a performance needs beside ARKit's 52.

It is read from the mesh and its morphs, so it holds for any base and after any change of face. The `jawOpen` morph
turns the whole lower face, and the jaw bone turns it too. Here the bone alone turns it: `fit_jaw` gives the bone's turn,
each vertex's share of it, and what is left as a corrective shape."""
import numpy as np

from . import kinematics as K

BANDS = 5  # the lips from the middle to the corner, for a seal that peels
PULL = .010  # one unit of a lipZip shape closes this much of the gap, in metres
# Pairs that push the same skin the same way. Together they would go further than either, so a corrective takes that back.
COMBOS = (('jawOpen', 'mouthSmileLeft'), ('jawOpen', 'mouthSmileRight'), ('jawOpen', 'mouthStretchLeft'), ('jawOpen', 'mouthStretchRight'), ('jawOpen', 'mouthFunnel'),
          ('mouthFunnel', 'mouthPucker'), ('cheekSquintLeft', 'mouthSmileLeft'), ('cheekSquintRight', 'mouthSmileRight'), ('eyeBlinkLeft', 'eyeSquintLeft'),
          ('eyeBlinkRight', 'eyeSquintRight'), ('browInnerUp', 'browOuterUpLeft'), ('browInnerUp', 'browOuterUpRight'))


def seen_in_front(P, size):
    """Which of these places near the mouth have no skin before them. The lining behind the lip faces forward too, and nobody sees a tooth through it."""
    d = P[:, None] - P[None]
    return ~((np.hypot(d[..., 0], d[..., 2]) < .002 * size) & (d[..., 1] > .003 * size)).any(1)


def puff(V, tris, marks, size):
    """cheekPuff for a base whose own moves nothing: each cheek swells between the corner of the mouth and the angle of the jaw."""
    from .garment import normals
    N, out = normals(V, tris), np.zeros_like(V)
    for side in 'lr':
        c = V[marks['cheilion_' + side]] * .62 + V[marks['gonion_' + side]] * .38
        d = np.linalg.norm((V - c) * [1, .8, 1], axis=1) / (.021 * size)
        out += N * (np.exp(-d ** 2) * .008 * size)[:, None]
    at = np.flatnonzero(np.linalg.norm(out, axis=1) > 1e-5)
    return at, out[at]


class FaceRig:
    def __init__(self, V, joints, shapes, radius=.0121, hold=True):
        """V: the head in its rest pose, metres. joints: {name: place}. shapes: {name: (vertices, moves)}."""
        self.V, self.joints, self.shapes, self.radius = np.asarray(V, float), {k: np.array(v, float) for k, v in joints.items()}, dict(shapes), radius
        if 'jawOpen' not in self.shapes: raise ValueError('this head has no jawOpen shape, so its jaw cannot be read')
        self.size = np.linalg.norm(self.joints['eye_l'] - self.joints['eye_r']) / .0601
        self.fit_jaw()
        self.find_lips()
        self.find_lids()
        self.add_shapes()
        if hold: self.hold_lips()

    def dense(self, name):
        out = np.zeros_like(self.V)
        if name in self.shapes: out[self.shapes[name][0]] = self.shapes[name][1]
        return out

    def fit_jaw(self):
        D = self.dense('jawOpen')
        far = np.linalg.norm(D, axis=1)
        most = far > .72 * far.max()
        A, B = self.V[most][:, 1:], (self.V + D)[most][:, 1:]
        a, b = A.mean(0), B.mean(0)
        H = (A - a).T @ (B - b)
        self.angle = float(np.arctan2(H[0, 1] - H[1, 0], H[0, 0] + H[1, 1]))  # about +X, which opens the jaw when it is positive
        self.pivot = self.joints['jaw']
        R = K.matrix(K.about([1, 0, 0], self.angle))
        middle = np.r_[0, a], np.r_[0, b]
        self.slide = R @ (self.pivot - middle[0]) + middle[1] - self.pivot
        self.slide[0] = 0
        rigid = (self.V - self.pivot) @ R.T + self.pivot + self.slide - self.V
        size2 = (rigid ** 2).sum(1)
        self.jaw_weight = np.clip((D * rigid).sum(1) / (size2 + 1e-7), 0, 1) * (far > 2e-4)
        self.jaw_rest = D - self.jaw_weight[:, None] * rigid
        kept = np.linalg.norm(self.jaw_rest[most], axis=1)
        self.jaw_error_mm = float(kept.mean() * 1000)

    def find_lips(self):
        V, jaw = self.V, self.jaw_weight
        s = self.size
        eye = (self.joints['eye_l'] + self.joints['eye_r']) / 2
        # The mouth lies on the face's front between the eyes and the chin, where skin that the jaw holds meets skin it does not.
        front = np.flatnonzero((np.abs(V[:, 0]) < .042 * s) & (V[:, 2] < eye[2] - .03 * s) & (V[:, 2] > eye[2] - .11 * s) & (V[:, 1] < eye[1] - .004 * s))
        up, down = front[jaw[front] < .35], front[jaw[front] > .55]
        gap = np.linalg.norm(V[up][:, None] - V[down][None], axis=2)
        i, j = np.nonzero(gap < .0032 * s)
        if not len(i): raise ValueError('the lips were not found: no place where the jaw parts two layers of skin')
        u, d = up[i], down[j]
        x, y = V[u, 0], V[u, 1]
        self.half = float(np.percentile(np.abs(x), 99))
        self.lips = {}
        for k in range(BANDS):
            for side, sign in (('l', 1), ('r', -1)):
                at = sign * self.half * k * .2
                # The front of the lips at this width, and not the bag of the mouth behind them.
                near = np.abs(x - at) < .002 * s
                if not near.any(): near = np.abs(x - at) < .004 * s
                limit = np.percentile(y[near], 30)
                best = np.argmin(np.abs(x - at) + np.maximum(y - limit, 0) * 2 + np.abs(V[u, 2] - V[d, 2]) + (~near) * 9)
                self.lips[k, side] = int(u[best]), int(d[best])
        self.stomion = (V[self.lips[0, 'l'][0]] + V[self.lips[0, 'l'][1]]) / 2

    def find_lids(self):
        self.lids = {}
        for side, Side in (('l', 'Left'), ('r', 'Right')):
            eye, blink = self.joints['eye_' + side], self.dense('eyeBlink' + Side)
            near = np.flatnonzero((np.abs(self.V[:, 0] - eye[0]) < .0016 * self.size))
            at = int(near[np.argmin(blink[near, 2])])
            self.lids[side] = {'at': at, 'down': float(-self.dense('eyeLookDown' + Side)[at, 2]), 'up': float(self.dense('eyeLookUp' + Side)[at, 2]), 'shut': float(-blink[at, 2])}

    def add_shapes(self):
        keep = lambda dense: (lambda at: (at, dense[at]))(np.flatnonzero(np.linalg.norm(dense, axis=1) > 2e-5))
        self.shapes['jawOpen_corrective'] = keep(self.jaw_rest)
        V, s = self.V, self.size
        line = np.array(sorted([(V[u, 0], *((V[u] + V[d]) / 2)[1:]) for u, d in set(self.lips.values())]))
        mid = np.stack([np.interp(V[:, 0], line[:, 0], line[:, k]) for k in (1, 2)], 1)
        away = np.hypot(V[:, 1] - mid[:, 0], V[:, 2] - mid[:, 1])
        soft = np.exp(-(away / (.0085 * s)) ** 2)
        part = np.abs(V[:, 0]) / self.half / .2
        for k in range(BANDS):
            share = np.clip(1 - np.abs(part - k), 0, 1) if k < BANDS - 1 else np.clip(part - k + 1, 0, 1) * np.exp(-(np.maximum(np.abs(V[:, 0]) / self.half - 1, 0) * 6) ** 2)
            move = np.zeros_like(V)
            move[:, 2] = -PULL / 2 * (1 - 2 * self.jaw_weight) * share * soft
            self.shapes['lipZip_%d' % k] = keep(move)
        for a, b in COMBOS:
            if a not in self.shapes or b not in self.shapes: continue
            A, B = self.jaw_rest if a == 'jawOpen' else self.dense(a), self.dense(b)
            la, lb = np.linalg.norm(A, axis=1), np.linalg.norm(B, axis=1)
            small = np.minimum(la, lb)
            way = np.where((la < lb)[:, None], A, B) / np.maximum(small, 1e-9)[:, None]
            same = np.clip((A * B).sum(1) / np.maximum(la * lb, 1e-12), 0, 1)
            made = keep(-way * (small * same * .6)[:, None])
            if len(made[0]): self.shapes['combo_%s_%s' % (a, b)] = made

    def hold_lips(self, most=.0012):
        """A shape that drives one lip through the other pushes that lip along instead, as skin does."""
        mouth = [n for n in self.shapes if n.startswith('mouth')]
        # Both sides play together, so a side may take no more than its half of what the pair is allowed.
        for names in [(n,) for n in mouth] + [(n, n[:-4] + 'Right') for n in mouth if n.endswith('Left') and n[:-4] + 'Right' in mouth]:
            # mouthClose closes a jaw that is open, so it is read at half of both.
            by = .5 if names == ('mouthClose',) else 1.0
            values = {n: np.full(1, by) for n in names} | ({'jawOpen_corrective': np.full(1, .5)} if by < 1 else {})
            for _ in range(5):  # a lip that moves one place moves the next one too
                gap = self.gaps(values, np.full(1, .5 if by < 1 else 0.0))[0] / self.size
                deep = np.maximum(-gap - (most if by == 1 else 0), 0) / by / len(names)  # mouthClose makes the lips touch and no more
                if deep.max() < 5e-5: break
                fix = sum(-d * self.size / PULL * self.dense('lipZip_%d' % k) for k, d in enumerate(deep) if d)
                for name in names:
                    move = self.dense(name) + fix
                    at = np.flatnonzero(np.linalg.norm(move, axis=1) > 2e-5)
                    self.shapes[name] = at, move[at]

    def jaw_move(self, name):
        """How far the whole jaw goes in jawLeft, jawRight or jawForward. The lower teeth and the tongue go with it."""
        return np.median(self.dense(name)[self.jaw_weight > .9 * self.jaw_weight.max()], axis=0) if name in self.shapes else np.zeros(3)

    def clear_teeth(self, tris, upper, lower, most=.0005):
        """Where a shape pulls the lips back through the teeth, the teeth hold the lips out. upper, lower: places of the teeth."""
        s = self.size
        near = np.flatnonzero((np.linalg.norm(self.V - self.stomion, axis=1) < .036 * s) & (self.V[:, 1] < self.stomion[1] + .016 * s))
        back = np.full(len(self.V), -1); back[near] = np.arange(len(near))
        tri = back[tris[np.isin(tris, near).all(1)]]
        # A seam of the texture holds two vertices in one place, and only both together face the way the skin does.
        one = np.unique(np.round(self.V[near] * 1e5), axis=0, return_inverse=True)[1].ravel()

        def facing(P):
            n = np.cross(P[tri[:, 1]] - P[tri[:, 0]], P[tri[:, 2]] - P[tri[:, 0]])
            return K.unit(np.stack([np.bincount(one[tri.ravel()], np.repeat(n[:, k], 3), len(P)) for k in range(3)], 1))[one][:, 1]
        skin = seen_in_front(self.V[near], s)
        front = lambda P: (lambda F: F[::max(1, len(F) // 400)])(P[P[:, 1] < np.percentile(P[:, 1], 45)]) if len(P) else np.zeros((0, 3))
        upper, lower = front(np.asarray(upper)), front(np.asarray(lower))
        for name in [n for n in self.shapes if n.startswith(('mouth', 'noseSneer', 'cheek', 'jawLeft', 'jawRight', 'jawForward')) and n != 'mouthClose']:
            Q = np.concatenate([upper, lower + (self.jaw_move(name) if name.startswith('jaw') else 0)])
            move = self.dense(name)
            pushed = False
            for _ in range(9):
                P = self.V[near] + move[near]
                outer = np.flatnonzero((facing(P) < -.45) & skin)
                d = Q[:, None] - P[outer][None]
                behind = np.where((np.hypot(d[..., 0], d[..., 2]) < .0016 * s) & (-d[..., 1] < .008 * s), -d[..., 1], 0).max(1)
                bad = behind > most * s
                if not bad.any(): break
                far = np.linalg.norm((P[:, None] - Q[bad][None]) * [1, .5, 1], axis=2)
                hold = (np.exp(-(far / (.0055 * s)) ** 2) * (behind[bad] + .0006 * s)).max(1)
                move[near, 1] -= hold
                pushed = True
            if pushed:
                at = np.flatnonzero(np.linalg.norm(move, axis=1) > 2e-5)
                self.shapes[name] = at, move[at]

    def combos(self):
        return [(n, *n.split('_')[1:]) for n in self.shapes if n.startswith('combo_')]

    def places(self, verts, values, jaw):
        """Where these vertices are in each frame, in the head's rest axes: shapes, then the jaw bone. (F, K, 3)."""
        verts, jaw = np.asarray(verts), np.asarray(jaw, float)
        P = np.tile(self.V[verts], (len(jaw), 1, 1))
        for name, v in values.items():
            if name in self.shapes and len(self.shapes[name][0]) and np.any(v):
                at, move = self.shapes[name]
                spot = np.searchsorted(at, verts)
                hit = (spot < len(at)) & (at[np.minimum(spot, len(at) - 1)] == verts)
                if hit.any(): P[:, hit] += np.asarray(v)[:, None, None] * move[spot[hit]]
        q = K.about([1, 0, 0], jaw * self.angle)
        moved = K.turn(q[:, None], P - self.pivot) + self.pivot + jaw[:, None, None] * self.slide
        return P + self.jaw_weight[verts][None, :, None] * (moved - P)

    def gaps(self, values, jaw):
        """How far the lips stand apart at each band beyond their closed rest, in metres: (F, bands)."""
        pairs = [self.lips[k, s] for k in range(BANDS) for s in 'lr']
        P = self.places([v for p in pairs for v in p], values, jaw)
        rest = np.array([self.V[u, 2] - self.V[d, 2] for u, d in pairs])
        wide = P[:, 0::2, 2] - P[:, 1::2, 2] - rest
        return wide.reshape(len(P), BANDS, 2).max(2)

    def lid(self, side, values, jaw):
        return self.places([self.lids[side]['at']], values, jaw)[:, 0]


def from_human(human, solved=None):
    """The face rig and the skeleton of the photoreal base, in the shape `solver.solve` gave."""
    from . import solver
    if solved: V, J = solver.build(human, solved)
    else: V, J = human.V, human.rest
    scale = solved['scale'] if solved else 1.0
    shapes = {}
    for i, n in enumerate(human.arkit):
        at, move = human.sparse('ak', i)
        shapes[n] = at, move * scale
    return FaceRig(V, dict(zip(human.names, J)), shapes, .0121 * scale * eye_size(solved)), K.Skeleton(human.names, human.parents, J)


def eye_size(solved):
    """How much the eye's own scale control made the eyeball grow."""
    return float(np.prod([1 + a * w.scales[0][1] for w, a in (solved or {}).get('face_warps', []) if len(getattr(w, 'scales', ())) == 2]))
