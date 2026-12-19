"""Eight layers of motion as plain curves. Nothing here needs bpy, and nothing it makes needs Python when it plays.

`direct` returns a Clip: shape values, joint turns against the parent in the armature's axes, the pelvis path and the
skin's values, one number a frame. `scene.bake` writes them as keyframes, and `measure` reads a clip back as numbers."""
import re

import numpy as np

from . import kinematics as K
from .facerig import BANDS, PULL

IPD_FAR = 1.4  # metres to the one who listens, when nobody says otherwise
BILABIAL = ('p', 'b', 'm')
# What a mouth does for each sound: jaw, ARKit shapes, tongue (base, body, tip) in degrees up, and how strongly it holds against its neighbours.
def _v(jaw, shapes, tongue=(0, 0, 0), hold=1.0): return {'jaw': jaw, 'shapes': shapes, 'tongue': tongue, 'hold': hold}
VISEMES = {
    'p': _v(.05, {'mouthPress': .35, 'mouthRollLower': .12, 'mouthRollUpper': .06}, hold=5), 'f': _v(.10, {'mouthRollLower': .34, 'mouthUpperUp': .18}, hold=2.6),
    't': _v(.14, {'mouthStretch': .12, 'mouthLowerDown': .12}, (2, 6, 24), 1.2), 'l': _v(.2, {'mouthStretch': .08}, (0, 4, 28), 1.1), 'n': _v(.13, {'mouthStretch': .08}, (2, 6, 22), 1.1),
    'th': _v(.16, {'mouthLowerDown': .18}, (0, 4, 10), 1.5), 's': _v(.07, {'mouthStretch': .22, 'mouthLowerDown': .22}, (2, 7, 14), 1.8),
    'sh': _v(.09, {'mouthFunnel': .5, 'mouthPucker': .15}, (3, 10, 10), 1.9), 'k': _v(.16, {'mouthStretch': .05}, (14, 12, -4), 1.0), 'r': _v(.15, {'mouthFunnel': .25, 'mouthPucker': .2}, (2, 10, 16), 1.1),
    'h': _v(.22, {}, (0, 0, 0), .5), 'w': _v(.1, {'mouthPucker': .7, 'mouthFunnel': .12}, (10, 4, 0), 2.0), 'y': _v(.12, {'mouthStretch': .25}, (2, 14, 2), 1.0),
    'aa': _v(.56, {'mouthLowerDown': .12}, (-4, -6, -4), 1.2), 'ae': _v(.48, {'mouthStretch': .2, 'mouthUpperUp': .1}, (-2, -2, -4), 1.2), 'eh': _v(.34, {'mouthStretch': .16}, (0, 4, -2), 1.1),
    'ih': _v(.24, {'mouthStretch': .18}, (2, 8, 0), 1.0), 'iy': _v(.15, {'mouthStretch': .34, 'mouthSmile': .14}, (2, 13, 0), 1.3), 'ow': _v(.3, {'mouthFunnel': .45, 'mouthPucker': .25}, (6, 2, -4), 1.5),
    'uw': _v(.14, {'mouthPucker': .72, 'mouthFunnel': .2}, (9, 4, -2), 1.8), 'ah': _v(.32, {}, (0, 0, -2), .9), '_': _v(0, {}, hold=.6)}
for _same, _like in (('b', 'p'), ('m', 'p'), ('v', 'f'), ('d', 't'), ('z', 's'), ('zh', 'sh'), ('ch', 'sh'), ('j', 'sh'), ('g', 'k'), ('ng', 'k'), ('dh', 'th')): VISEMES[_same] = VISEMES[_like]
VOWELS = ('aa', 'ae', 'eh', 'ih', 'iy', 'ow', 'uw', 'ah')
PAIRED = ('mouthPress', 'mouthUpperUp', 'mouthStretch', 'mouthLowerDown', 'mouthSmile')
SPELLING = [(a, b.split()) for a, b in (('tion', 'sh ah n'), ('ough', 'ow'), ('igh', 'aa iy'), ('ee', 'iy'), ('ea', 'iy'), ('oo', 'uw'), ('ou', 'aa uw'), ('ow', 'ow'), ('ai', 'eh iy'), ('ay', 'eh iy'), ('oa', 'ow'),
            ('oi', 'ow iy'), ('oy', 'ow iy'), ('au', 'aa'), ('aw', 'aa'), ('ue', 'uw'), ('ui', 'uw'), ('th', 'th'), ('sh', 'sh'), ('ch', 'ch'), ('ph', 'f'), ('wh', 'w'), ('ck', 'k'), ('ng', 'ng'), ('qu', 'k w'), ('bb', 'b'),
            ('pp', 'p'), ('mm', 'm'), ('ll', 'l'), ('tt', 't'), ('ss', 's'), ('ff', 'f'), ('nn', 'n'), ('dd', 'd'), ('rr', 'r'), ('gg', 'g'), ('a', 'ae'), ('e', 'eh'), ('i', 'ih'), ('o', 'aa'), ('u', 'ah'), ('y', 'iy'), ('c', 'k'),
            ('x', 'k s'), ('b', 'b'), ('d', 'd'), ('f', 'f'), ('g', 'g'), ('h', 'h'), ('j', 'j'), ('k', 'k'), ('l', 'l'), ('m', 'm'), ('n', 'n'), ('p', 'p'), ('q', 'k'), ('r', 'r'), ('s', 's'), ('t', 't'), ('v', 'v'), ('w', 'w'), ('z', 'z'))]
LINE = 'Maybe we should begin. My papa built a beautiful blue boat, and I am so happy to be back home.'


def ease(t):
    t = np.clip(t, 0, 1)
    return t * t * t * (t * (6 * t - 15) + 10)


def keyed(t, keys):
    """A curve through (time, value) that eases from each to the next."""
    at, value = np.array([k[0] for k in keys], float), np.array([k[1] for k in keys], float)
    i = np.clip(np.searchsorted(at, t, 'right') - 1, 0, len(at) - 2)
    return value[i] + (value[i + 1] - value[i]) * ease((t - at[i]) / np.maximum(at[i + 1] - at[i], 1e-6))


def spring(x, fps, hertz, damping=1.0):
    """A mass on a spring that follows x, (F,) or (F, n). With damping 1 it never swings past. Exact for each step."""
    w, dt = 2 * np.pi * hertz, 1 / fps / 8
    x = np.asarray(x, float)
    y, v, out = x[0].copy() if x.ndim > 1 else float(x[0]), np.zeros_like(x[0]), np.empty_like(x)
    for f in range(len(x)):
        before = x[max(f - 1, 0)]
        for k in range(8):
            goal = before + (x[f] - before) * (k + 1) / 8
            v = (v + dt * w * w * (goal - y)) / (1 + 2 * dt * damping * w + dt * dt * w * w)
            y = y + dt * v
        out[f] = y
    return out


def ahead(x, fps, seconds):
    """The curve as it will be a moment later, to take back a follower's delay."""
    t = np.arange(len(x)) / fps
    if np.ndim(x) == 1: return np.interp(t + seconds, t, x)
    return np.stack([np.interp(t + seconds, t, x[:, k]) for k in range(np.shape(x)[1])], 1)


def bump(t, at, rise, hold, fall):
    return ease((t - at + rise) / rise) * (1 - ease((t - at - hold) / fall))


class Clip:
    def __init__(self, fps, frames):
        self.fps, self.frames, self.t = fps, frames, np.arange(frames) / fps
        self.shapes, self.joints, self.root, self.jaw, self.jaw_slide = {}, {}, np.zeros((frames, 3)), np.zeros(frames), None
        self.skin, self.events, self.sway = {}, {'bilabials': [], 'phrases': [], 'blinks': [], 'saccades': [], 'accents': []}, {}

    def add(self, name, value):
        self.shapes[name] = self.shapes.get(name, 0) + np.broadcast_to(value, (self.frames,)).astype(float)

    def get(self, name):
        return np.asarray(self.shapes.get(name, np.zeros(self.frames)), float)


# ---- speech --------------------------------------------------------------------------------------------------------

def speak(text, start, end=None):
    """Sounds with their times: [(sound, from, to, stressed)], and the phrases. Spelling rules, for a line with no recording."""
    rows, phrases, t = [], [], start
    for phrase in [p for p in re.split(r'[.,;:!?]+', text.lower()) if p.strip()]:
        begun = t
        for word in re.findall(r"[a-z']+", phrase):
            word = word.replace("'", '')
            sounds = {'the': ['th', 'ah'], 'i': ['aa', 'iy'], 'be': ['b', 'iy'], 'we': ['w', 'iy'], 'my': ['m', 'aa', 'iy'], 'to': ['t', 'uw'], 'so': ['s', 'ow'], 'should': ['sh', 'uh', 'd'], 'a': ['ah'],
                      'home': ['h', 'ow', 'm'], 'beautiful': ['b', 'y', 'uw', 't', 'ih', 'f', 'uw', 'l']}.get(word)
            if sounds is None:
                sounds, at = [], 0
                stem = word[:-1] if len(word) > 3 and word.endswith('e') else word
                while at < len(stem):
                    for letters, made in SPELLING:
                        if stem.startswith(letters, at):
                            sounds += made; at += len(letters)
                            break
                    else: at += 1
            first = True
            for s in sounds:
                s = s if s in VISEMES else 'ah'
                strong = s in VOWELS and first and len(word) > 2
                first = first and s not in VOWELS
                long = .115 if strong else .085 if s in VOWELS else .085 if s in BILABIAL else .065
                rows.append((s, t, t + long, strong)); t += long
            t += .012
        phrases.append((begun, t)); t += .34
    if end and phrases and phrases[-1][1] > end:  # a line too long for the clip is spoken to the end of the clip
        rows = [r for r in rows if r[2] <= end]
        phrases = [(a, min(b, end)) for a, b in phrases if a < end - .2]
    return rows, phrases


def say_shapes(clip, rows):
    """The sounds' mouths, blended by how strongly each holds (Cohen and Massaro's dominance). (jaw, tongue (F, 3))"""
    t = clip.t
    total, jaw, tongue, mixed = np.full(clip.frames, .02), np.zeros(clip.frames), np.zeros((clip.frames, 3)), {}
    for s, a, b, strong in rows:
        v = VISEMES[s]
        reach = (b - a) * .62 + .012
        w = v['hold'] * np.exp(-np.abs((t - (a + b) / 2) / reach) ** 1.6 * 1.4)
        total += w; jaw += w * v['jaw'] * (1.15 if strong else 1); tongue += w[:, None] * v['tongue']
        for n, x in v['shapes'].items(): mixed[n] = mixed.get(n, 0) + w * x
    for n, x in mixed.items():
        for side in ('Left', 'Right') if n in PAIRED else ('',): clip.add(n + side, x / total)
    return jaw / total, tongue / total[:, None]


def hear_shapes(clip, curves, start):
    """Audio2Face-3D's curves (`rossa.character.faceCurves.v1`) on this clip's frames: (jaw, tongue, speaking)."""
    tracks = curves.get('arkit52') or curves.get('curves')
    if not tracks: raise ValueError('the speech curves have no arkit52 track. character_speech_to_face writes them')
    fps = curves.get('fps', 30)
    n = len(next(iter(tracks.values())))
    old = np.asarray(curves.get('times') or np.arange(n) / fps, float) + start
    on = lambda v: np.interp(clip.t, old, np.asarray(v, float), left=float(v[0]) * 0, right=0)
    jaw = np.zeros(clip.frames)
    for name, v in tracks.items():
        name = name[0].lower() + name[1:]
        if name == 'jawOpen': jaw = on(v)
        elif not name.startswith('eyeLook'): clip.add(name, on(v))
    tongue = np.zeros((clip.frames, 3))
    for name, v in (curves.get('tongue') or {}).items():
        low, way = name.lower(), -1 if 'down' in name.lower() else 1
        if 'up' in low or 'down' in low: tongue[:, 2 if 'tip' in low else 1 if 'mid' in low or 'body' in low else 0] += way * on(v) * 22
    return jaw, tongue, (old[0], old[-1])


def find_closures(clip, rig, jaw):
    """Where curves with no sound labels mean a closed mouth: the gap's clear valleys between open mouths."""
    g = rig.gaps({**clip.shapes, 'jawOpen_corrective': jaw}, jaw)[:, :3].max(1) * 1000 / rig.size
    press = clip.get('mouthPressLeft') + clip.get('mouthClose') * .5
    out = []
    for f in range(2, clip.frames - 2):
        near = g[max(f - 5, 0):f + 6]
        if g[f] == near.min() and near.max() > 2.5 and g[f] < near.max() * .45 and (g[f] < 1.6 or press[f] > .3):
            if not out or clip.t[f] - out[-1] > .07: out.append(clip.t[f])
    return out


def talk(clip, rig, dna, jaw, tongue, closures):
    """L4. One jaw: a spring moves the bone, and every shape only corrects. Closed sounds close, and wet lips peel."""
    p = dna['performance']
    moved = np.clip(spring(ahead(jaw, clip.fps, .045), clip.fps, 7.5), 0, 1)
    clip.jaw = moved
    clip.shapes['jawOpen_corrective'] = moved.copy()
    closed = np.zeros(clip.frames)
    for at in closures:
        f = int(round(at * clip.fps))  # the closure falls on a frame, because a film shows frames
        for k, w in ((-2, .35), (-1, .9), (0, 1), (1, .9), (2, .35)):
            if 0 <= f + k < clip.frames: closed[f + k] = max(closed[f + k], w)
        clip.events['bilabials'].append(round(f / clip.fps, 4))
    if p['bilabialSeal'] and closures:
        for name in ('mouthUpperUpLeft', 'mouthUpperUpRight', 'mouthLowerDownLeft', 'mouthLowerDownRight', 'mouthFunnel'):
            if name in clip.shapes: clip.shapes[name] = clip.shapes[name] * (1 - .85 * closed)
        for _ in range(3):  # the jaw turns the lip's own shapes a little, so the closure is solved on the real gap
            gap = rig.gaps(clip.shapes, moved)[:, :4].max(1)
            unit = (rig.gaps({'mouthClose': np.ones(1)}, [0.0])[0, :4]).max()
            clip.add('mouthClose', closed * np.maximum(gap + 1e-4, 0) / max(-unit, 1e-4) * (closed > 0))
            clip.shapes['mouthClose'] = np.clip(clip.shapes['mouthClose'], 0, 1)
    gap = rig.gaps(clip.shapes, moved)
    wet = p['stickyLipsMoisture']
    if wet:
        held = np.zeros((clip.frames, BANDS))
        decay = np.exp(-1 / clip.fps / (.03 + .05 * wet))
        for k in range(BANDS):
            limit, stuck, z = wet * (.0008 + .0034 * k / (BANDS - 1)) * rig.size, True, 1.0
            for f in range(clip.frames):
                if gap[f, k] < 3e-4: stuck, z = True, 1.0
                elif gap[f, k] > limit: stuck = False
                if not stuck: z *= decay
                held[f, k] = z * min(gap[f, k], limit * 1.4) if gap[f, k] > 0 else 0
        for k in range(BANDS): clip.add('lipZip_%d' % k, held[:, k] / PULL)
    for i, share in enumerate((.35, .45, .6, 1.0)):
        # Four joints from the root to the tip. Positive turns about +X push the front down, so up is negative.
        bend = tongue[:, 0] * (1, .5, 0, 0)[i] + tongue[:, 1] * (0, .5, .5, 0)[i] + tongue[:, 2] * (0, 0, .4, .6)[i]
        clip.joints['tongue_%02d' % (i + 1)] = K.about([1, 0, 0], np.radians(-spring(ahead(bend, clip.fps, .035), clip.fps, 9)))


# ---- body ----------------------------------------------------------------------------------------------------------

def breathe(clip, dna, phrases):
    """0 empty to 1 full. Quiet breathing in its own time, a quick breath before each phrase and a long one out along it."""
    period = 60 / dna['performance']['breathingBpm']
    keys, t, level = [(0, 0)], 0.0, 0
    for a, b in list(phrases) + [(clip.frames / clip.fps + 9, None)]:
        while t + period < a - .75:
            keys += [(t + period * .4, 1), (t + period, 0)]
            t += period
        if b is None: break
        # The breath before speech is fuller and quicker than a quiet one.
        if a - .62 > t + .15: keys += [(a - .62, 0)]
        keys += [(max(a - .06, t + .2), 1.18), (b, .12)]
        t = b + .25
        keys += [(t, 0)]
    keys.append((max(keys[-1][0] + .01, clip.frames / clip.fps + 20), 0))
    return keyed(clip.t, keys)


def curl_axes(skeleton, side):
    """The axis each finger bends about: the bend it already has at rest, shared by the hand."""
    r = lambda n: skeleton.rest[skeleton.at[n + '_' + side]]
    axes = []
    for f in ('index', 'middle', 'ring', 'pinky'):
        a, b, c = r(f + '_01'), r(f + '_02'), r(f + '_03')
        axes.append(np.cross(b - a, c - b) / np.linalg.norm(b - a) / np.linalg.norm(c - b))
    across = K.unit(r('index_01') - r('pinky_01'))
    way = np.sign(np.dot(np.sum(axes, 0), across)) or 1
    return across * way


def arms(clip, s, raised, chest):
    """Both arms between hanging and speaking with the hands. `raised` is {side: (F,) 0 to 1}."""
    for side, m in (('l', 1), ('r', -1)):
        up, low, hand = ('upperarm_' + side, 'lowerarm_' + side, 'hand_' + side)
        a = raised[side][:, None]
        blend = lambda p, q: K.unit(np.array(p) * [m, 1, 1] * (1 - a) + np.array(q) * [m, 1, 1] * a)
        d0, d1 = s.direction(up, low), s.direction(low, hand)
        clav = clip.joints.get('clavicle_' + side, K.IDENTITY)
        A = K.between(d0, blend((.17, .04, -.98), (.30, -.22, -.92)))
        B = K.mul(K.between(K.turn(A, d1), blend((.05, -.20, -.97), (.16, -.93, .16))), A)
        clip.joints[up] = K.mul(K.inv(np.broadcast_to(clav, A.shape)), A)
        clip.joints[low] = K.mul(K.inv(A), B)
        roll = raised[side] * np.radians(-38 * m) + np.radians(6 * m)
        axis = K.turn(B, d1)
        C = K.mul(K.about(axis, roll), B)
        wrist = K.about(K.turn(C, np.array([m, 0, 0.0])), raised[side] * np.radians(-9))
        clip.joints[hand] = K.mul(K.inv(B), K.mul(wrist, C))
        for n in s.names:  # the twist joints carry the roll along the forearm, so the skin does not wring at the wrist
            if n.startswith('lowerarm_twist') and n.endswith('_' + side):
                share = np.clip(np.dot(s.rest[s.at[n]] - s.rest[s.at[low]], d1) / np.linalg.norm(s.rest[s.at[hand]] - s.rest[s.at[low]]), 0, 1)
                clip.joints[n] = K.about(d1, roll * share)


def hands(clip, s, raised, seed):
    rng = np.random.default_rng(seed + 5)
    for side in 'lr':
        if 'index_03_' + side not in s.at: continue
        axis = curl_axes(s, side)
        open_ = 1 - .55 * raised[side]
        for i, f in enumerate(('index', 'middle', 'ring', 'pinky')):
            drift = 1 + .12 * np.sin(2 * np.pi * (.11 + .02 * i) * clip.t + rng.uniform(0, 6))
            for j, deg in enumerate((11, 16, 10)):
                clip.joints['%s_%02d_%s' % (f, j + 1, side)] = K.about(axis, np.radians(deg * (.75 + .2 * i)) * open_ * drift)


def stand(clip, s, seed, amount=1.0):
    """The pelvis rides a slow sway near 0.2 Hz and the legs take it up. The feet do not move at all."""
    rng = np.random.default_rng(seed + 11)
    f, ph = np.array([.2, .13, .31]), rng.uniform(0, 6.28, (2, 3))
    wave = lambda k: (np.sin(2 * np.pi * f[None] * clip.t[:, None] + ph[k]) * [1, .6, .3]).sum(1)
    clip.root += amount * np.stack([.0065 * wave(0), .0045 * wave(1), np.full(clip.frames, -.006)], 1) * s.rest[s.at['pelvis']][2] / .82
    tilt = K.mul(K.about([0, 1, 0], np.radians(.5) * wave(0) * amount), K.about([1, 0, 0], np.radians(.35) * wave(1) * amount))
    clip.joints['pelvis'] = tilt
    back = K.power(K.inv(tilt), 1 / 3)
    for n in ('spine_02', 'spine_03', 'spine_04'): clip.joints[n] = back


def plant(clip, s, contacts=None):
    """L1. Feet on the floor keep their place. Standing feet stay for the whole clip; in a motion, for each step."""
    for side in 'lr':
        D, P = s.solve(clip.joints, clip.root)
        foot, ball = s.at['foot_' + side], s.at['ball_' + side]
        if contacts is None:
            goal, turn_ = np.tile(s.rest[foot], (clip.frames, 1)), np.tile(K.IDENTITY, (clip.frames, 1))
        else:
            B, turn_ = P[:, ball].copy(), D[:, foot]
            shift = np.zeros((clip.frames, 3))
            runs = contacts[side]
            for a, b in runs:
                shift[a:b] = np.append(B[a:b, :2].mean(0), s.rest[ball][2]) - B[a:b]
            for (a, b), (c, d) in zip([(0, 0)] + runs, runs + [(clip.frames, clip.frames)]):  # in the air, from one lock to the next
                if c > b:
                    from_, to = shift[b - 1] if b else shift[min(c, clip.frames - 1)] * (c < clip.frames), shift[c] if c < clip.frames else shift[b - 1] * (b > 0)
                    k = ease((np.arange(b, c) - b + 1) / (c - b + 1))[:, None]
                    shift[b:c] = from_ * (1 - k) + to * k
                    # A foot that travels is off the floor. Without this a low step scuffs and reads as a slide.
                    i = np.arange(b, c)
                    lift = s.rest[ball][2] + .014 * np.minimum(1, np.minimum(i - b + 1, c - i) / 2)
                    shift[b:c, 2] = np.maximum(shift[b:c, 2], lift - B[b:c, 2])
            goal = B + shift - K.turn(turn_, s.rest[ball] - s.rest[foot])
        K.reach(s, clip.joints, clip.root, side, goal, turn_)


def find_contacts(clip, s):
    """The frames where each foot is down: low and slow, for three frames or more."""
    _, P = s.solve(clip.joints, clip.root)
    out = {}
    for side in 'lr':
        ball = P[:, s.at['ball_' + side]]
        low = ball[:, 2] < s.rest[s.at['ball_' + side]][2] + .025
        slow = np.linalg.norm(np.gradient(ball[:, :2], 1 / clip.fps, axis=0), axis=1) < .45
        down = np.r_[False, low & slow, False]
        edge = np.flatnonzero(down[1:] != down[:-1])
        runs = []
        for a, b in edge.reshape(-1, 2).tolist():
            if runs and a - runs[-1][1] < 3: runs[-1][1] = b
            else: runs.append([a, b])
        out[side] = [(a, b) for a, b in runs if b - a >= 3]
    return out


# ---- the eyes ------------------------------------------------------------------------------------------------------

def look(clip, rig, s, dna, phrases, seed, distance):
    """L3. The eyes jump first, the head follows, and the eyes turn back by what the head turned, so that they hold
    the thing they look at. Each eye aims at it alone, so near things cross them. The upper lid rides the eye."""
    p, rng = dna['performance'], np.random.default_rng(seed + 23)
    t, end = clip.t, clip.frames / clip.fps
    # Where to look, in degrees from the listener: (time, yaw, pitch). Away while thinking, back to speak.
    marks, now = [(0, 0.0, 0.0)], .5
    starts = [a for a, _ in phrases]
    if starts and starts[0] > 1.2: marks += [(starts[0] - .95, rng.choice([-1, 1]) * 13.0, 7.0), (starts[0] - .28, 0.0, 0.0)]; now = starts[0] + .6
    while now < end - .3:
        kind = rng.random()
        step = (now, float(rng.normal(0, 1.6)), float(rng.normal(0, 1.1))) if kind < .62 else (now, float(rng.choice([-1, 1]) * rng.uniform(7, 14)), float(rng.uniform(-13, 6)))
        marks.append(step)
        now += rng.uniform(.35, .9) if kind >= .62 else rng.uniform(.7, 1.9)
        if kind >= .62: marks.append((now, float(rng.normal(0, 1)), float(rng.normal(0, .8)))); now += rng.uniform(.8, 1.8)
    gaze, want = np.zeros((clip.frames, 2)), np.zeros((clip.frames, 2))
    lead = p['gazeLeadMs'] / 1000
    blinks = []
    for (_, y0, p0), (at, y1, p1) in zip(marks, marks[1:]):
        size = float(np.hypot(y1 - y0, p1 - p0))
        takes = (21 + 2.2 * size) / 1000  # the main sequence: a larger jump takes longer
        step = ease((t - at) / takes)[:, None] * [y1 - y0, p1 - p0]
        gaze += step
        if size > 4: want += ease((t - at - lead) / .28)[:, None] * [y1 - y0, p1 - p0]
        if size > 2: clip.events['saccades'].append({'t': round(at, 3), 'deg': round(size, 2), 'ms': round(takes * 1000, 1)})
        if size > 11: blinks.append(at - .02)
    # The head takes a part of what the eyes ask.
    head = spring(want * [.42, .32], clip.fps, 2.4)
    nod = np.zeros(clip.frames)
    for a in clip.events['accents']: nod += bump(t, a, .16, .02, .34) * 2.6
    drift = np.stack([np.sin(2 * np.pi * .17 * t + rng.uniform(0, 6)), np.sin(2 * np.pi * .23 * t + rng.uniform(0, 6)), np.sin(2 * np.pi * .11 * t + rng.uniform(0, 6))], 1) * [.9, .6, .9]
    turn_ = K.mul(K.mul(K.about([0, 0, 1], np.radians(head[:, 0] + drift[:, 0])), K.about([1, 0, 0], np.radians(-head[:, 1] + nod + drift[:, 1]))), K.about([0, 1, 0], np.radians(drift[:, 2] + head[:, 0] * .12)))
    for n, share in (('neck_01', .25), ('neck_02', .25), ('head', .5)):
        clip.joints[n] = K.mul(clip.joints.get(n, K.IDENTITY), K.power(turn_, share))
    D, P = s.solve(clip.joints, clip.root)
    head_at = s.at['head']
    facing = K.turn(D[:, s.at['pelvis']], np.array([0, -1.0, 0]))
    heading = np.unwrap(np.arctan2(facing[:, 0], -facing[:, 1]))
    heading = heading if np.ptp(heading) < .02 else spring(ahead(heading, clip.fps, .25), clip.fps, 1.2)
    middle = (P[:, s.at['eye_l']] + P[:, s.at['eye_r']]) / 2
    hold = spring(ahead(middle, clip.fps, .5), clip.fps, .6) if np.linalg.norm(np.ptp(middle, 0)) > .3 else np.tile(middle.mean(0), (clip.frames, 1))
    yaw, pitch = np.radians(gaze[:, 0]) + heading, np.radians(gaze[:, 1])
    target = hold + distance * np.stack([np.sin(yaw) * np.cos(pitch), -np.cos(yaw) * np.cos(pitch), np.sin(pitch)], 1)
    for side, Side in (('l', 'Left'), ('r', 'Right')):
        way = K.turn(K.inv(D[:, head_at]), K.unit(target - P[:, s.at['eye_' + side]]))
        yaw_e = np.clip(np.arctan2(way[:, 0], -way[:, 1]), -.6, .6)
        pitch_e = np.clip(np.arcsin(np.clip(way[:, 2], -1, 1)), -.42, .26)
        clip.joints['eye_' + side] = K.mul(K.about([0, 0, 1], yaw_e), K.about([1, 0, 0], -pitch_e))
        lid, rise = rig.lids[side], rig.radius * np.sin(pitch_e)
        out = yaw_e if side == 'l' else -yaw_e
        clip.add('eyeLookOut' + Side, np.clip(out / .6, 0, 1)); clip.add('eyeLookIn' + Side, np.clip(-out / .6, 0, 1))
        clip.add('eyeLookDown' + Side, np.clip(-rise / max(lid['down'], 1e-4), 0, 1.2)); clip.add('eyeLookUp' + Side, np.clip(rise / max(lid['up'], 1e-4), 0, 1.2))
        for _ in range(2):  # what the sideways shapes do to the lid is taken back, so that it rides the eye 1 to 1
            parts = {n + Side: clip.shapes[n + Side] for n in ('eyeLookOut', 'eyeLookIn', 'eyeLookDown', 'eyeLookUp')}
            off = rise - (rig.lid(side, parts, np.zeros(clip.frames))[:, 2] - rig.V[lid['at'], 2])
            down = clip.shapes['eyeLookDown' + Side] - clip.shapes['eyeLookUp' + Side] * lid['up'] / max(lid['down'], 1e-4) - off / max(lid['down'], 1e-4)
            clip.shapes['eyeLookDown' + Side] = np.clip(down, 0, 1.2); clip.shapes['eyeLookUp' + Side] = np.clip(-down * lid['down'] / max(lid['up'], 1e-4), 0, 1.2)
    return blinks, rng


def blink(clip, rig, dna, wanted, rng):
    """70 ms shut, 160 ms open, and one eye a little behind the other."""
    end, rate = clip.frames / clip.fps, dna['performance']['blinkRatePerMin']
    times, t = sorted(x for x in wanted if .15 < x < end - .3), rng.uniform(.3, .8) * 60 / rate
    while t < end - .3:
        if all(abs(t - x) > .9 for x in times): times.append(t)
        t += 60 / rate * rng.uniform(.55, 1.45)
    for at in sorted(times):
        at = round(at * clip.fps) / clip.fps
        clip.events['blinks'].append(round(at, 4))
        late, full = rng.uniform(.005, .014), rng.uniform(.95, 1)
        for side, Side, lag, top in (('l', 'Left', 0, 1), ('r', 'Right', late, full)):
            shut = np.where(clip.t < at, ease((clip.t - at + .070) / .070), 1 - ease((clip.t - at - lag * 0 - .012) / .160)) * top
            shut = np.interp(clip.t - lag, clip.t, shut) if lag else shut
            # An eye that looks down has its lid part of the way there already.
            lid = rig.lids[side]
            left = 1 - clip.get('eyeLookDown' + Side) * lid['down'] / max(lid['shut'], 1e-4) + clip.get('eyeLookUp' + Side) * lid['up'] / max(lid['shut'], 1e-4)
            clip.shapes['eyeBlink' + Side] = np.maximum(clip.get('eyeBlink' + Side), np.clip(shut * np.clip(left, 0, 1.3), 0, 1.3))


def feel(clip, dna, speaking, emotion, seed):
    """L5. Brows rise on stressed words. A smile lifts the cheek and the lower lid with it, always."""
    rng = np.random.default_rng(seed + 31)
    for a in clip.events['accents']:
        up = bump(clip.t, a - .05, .14, .06, .38) * rng.uniform(.22, .42)
        clip.add('browInnerUp', up * .9); clip.add('browOuterUpLeft', up); clip.add('browOuterUpRight', up * rng.uniform(.75, .95))
    if emotion in ('warm', 'happy'):
        most, end = (.5 if emotion == 'warm' else .75), clip.frames / clip.fps
        last = speaking[-1][1] if speaking else end * .35
        smile = .12 + (most - .12) * bump(clip.t, last + .35, .45, max(end - last - .3, .4), .5)
        if speaking: smile += (most * .55) * bump(clip.t, speaking[0][0] + .35, .4, .5, .6)
        clip.add('mouthSmileLeft', smile); clip.add('mouthSmileRight', smile * .93)
    elif emotion == 'sad': clip.add('browInnerUp', .35); clip.add('mouthFrownLeft', .28); clip.add('mouthFrownRight', .25)
    elif emotion == 'angry': clip.add('browDownLeft', .55); clip.add('browDownRight', .5); clip.add('noseSneerLeft', .15); clip.add('noseSneerRight', .12)
    elif emotion == 'surprised': clip.add('browInnerUp', .5); clip.add('browOuterUpLeft', .42); clip.add('browOuterUpRight', .38); clip.add('eyeWideLeft', .3); clip.add('eyeWideRight', .28)
    elif emotion != 'neutral': raise ValueError('emotion is warm, happy, neutral, sad, angry or surprised')
    if dna['performance']['smileAU6Coupling']:
        for Side in ('Left', 'Right'):
            smile = np.clip(clip.get('mouthSmile' + Side), 0, 1)
            on = ease((smile - .08) / .18)
            clip.shapes['cheekSquint' + Side] = np.maximum(clip.get('cheekSquint' + Side), on * .78 * smile)
            clip.shapes['eyeSquint' + Side] = np.maximum(clip.get('eyeSquint' + Side), on * .38 * smile)


def correct(clip, rig):
    """L6 on the face: the combinations that would push the same skin twice."""
    for name, a, b in rig.combos():
        first = clip.jaw if a == 'jawOpen' else clip.get(a)
        clip.shapes[name] = np.clip(first, 0, 1) * np.clip(clip.get(b), 0, 1)


def pose_shapes(clip, human, s, most=12, floor=5e-4):
    """L6 on the body: MHR's pose shapes by each joint's turn in its own frame, the ones this clip needs. {name: (index, curve)}"""
    d, out = human.d, []
    space = {'max': np.maximum, 'min': np.minimum, 'atan': np.arctan, '__builtins__': {}}
    for i, (name, joint, rule) in enumerate(zip(d['corr'], d['corr_bone'], d['corr_expr'])):
        turn_ = clip.joints.get(str(joint))
        if turn_ is None: continue
        turn_ = np.broadcast_to(turn_, (clip.frames, 4))
        frame = human.frames[human.names.index(str(joint))]
        v = turn_[:, 1:] @ frame
        sign = np.where(turn_[:, 0] < 0, -1.0, 1.0)
        value = np.broadcast_to(eval(str(rule), space, dict(zip('wxyz', (np.maximum(np.abs(turn_[:, 0]), 1e-6), *(v * sign[:, None]).T)))), (clip.frames,))
        a, b = d['co_ptr'][i], d['co_ptr'][i + 1]
        if b > a:
            size = np.abs(value).max() * float(np.abs(d['co_val'][a:b]).max()) / 1000
            if size > floor: out.append((size, str(name), i, np.array(value)))
    return {n: (i, v) for _, n, i, v in sorted(out, key=lambda r: -r[0])[:most]}


def colour(clip):
    """L7. Three creases and the blood behind them, by how hard each part of the face works. Blood comes and goes slowly."""
    g = clip.get
    clip.skin = {'rossa_wrinkle_brow_raise': np.clip(np.maximum(g('browInnerUp'), (g('browOuterUpLeft') + g('browOuterUpRight')) / 2), 0, 1),
                 'rossa_wrinkle_brow_down': np.clip((g('browDownLeft') + g('browDownRight')) / 2 + (g('noseSneerLeft') + g('noseSneerRight')) / 3, 0, 1),
                 'rossa_wrinkle_smile': np.clip((g('mouthSmileLeft') + g('mouthSmileRight') + g('cheekSquintLeft') + g('cheekSquintRight')) / 3, 0, 1)}
    work = sum(clip.skin.values()) / 3 + clip.jaw * .25
    clip.skin['rossa_blood_flow'] = np.clip(spring(work, clip.fps, .45) * 1.2, 0, 1)


def settle(clip, s):
    """L8. Hair and cloth trail the body and swing to rest: how far they hang back, in metres, for a point at the tips."""
    D, P = s.solve(clip.joints, clip.root)
    tips = {'hair': (P[:, s.at['head']] + K.turn(D[:, s.at['head']], np.array([0, .02, -.12])), 2.1, .28), 'cloth': (P[:, s.at['pelvis']] + K.turn(D[:, s.at['pelvis']], np.array([0, 0, -.35])), 1.5, .22)}
    for name, (path, hertz, damping) in tips.items():
        lag = np.clip(spring(path, clip.fps, hertz, damping) - path, -.05, .05)
        clip.sway[name] = {'x': lag[:, 0], 'y': lag[:, 1]}


def direct(dna, rig, skeleton, text=None, speech=None, phonemes=None, motion=None, duration=10.0, fps=30, start=1.6, emotion='warm', distance=IPD_FAR, human=None):
    """The eight layers as one Clip. `speech` is Audio2Face-3D's curve file, `motion` a SOMA clip, `text` a line to say with neither."""
    seed, p = int(dna['demographics']['identitySeed']), dna['performance']
    if not 1 <= duration <= 300: raise ValueError('duration is from 1 to 300 seconds')
    if not 12 <= fps <= 120: raise ValueError('fps is from 12 to 120')
    clip = Clip(fps, int(round(duration * fps)) + 1)
    rows, tongue = [], np.zeros((clip.frames, 3))
    if phonemes:
        rows = [(str(r['p']).lower().rstrip('012'), float(r['start']) + start * (speech is None), float(r['end']) + start * (speech is None), bool(r.get('stress'))) for r in phonemes]
        rows = [(a if a in VISEMES else 'ah', b, c, d) for a, b, c, d in rows]
    if speech is not None:
        rows = [(a, b + start, c + start, d) for a, b, c, d in rows] if phonemes else []
        jaw, tongue, span = hear_shapes(clip, speech, start)
        phrases = [(rows[0][1], rows[-1][2])] if rows else [span]
        closures = [(a + b) / 2 for n, a, b, _ in rows if n in BILABIAL] if rows else find_closures(clip, rig, jaw)
        loud = spring(jaw, fps, 3)
        peaks = [clip.t[f] for f in range(1, clip.frames - 1) if loud[f] > .18 and loud[f] >= loud[f - 1] and loud[f] > loud[f + 1]]
    elif rows or text != '':
        if rows: phrases = [(rows[0][1], rows[-1][2])]
        else: rows, phrases = speak(text or LINE, start, duration - .5)
        jaw, tongue = say_shapes(clip, rows)
        closures = [(a + b) / 2 for n, a, b, _ in rows if n in BILABIAL]
        peaks = [(a + b) / 2 for _, a, b, strong in rows if strong]
    else: jaw, phrases, closures, peaks = np.zeros(clip.frames), [], [], []
    for x in peaks:
        if not clip.events['accents'] or x - clip.events['accents'][-1] > .75: clip.events['accents'].append(float(x))
    clip.events['phrases'] = [(float(a), float(b)) for a, b in phrases]
    # L1 and L2: the body first, because the eyes must know where the head is.
    raised = {side: np.zeros(clip.frames) for side in 'lr'}
    s = skeleton
    if motion is not None:
        local, root = K.retarget(motion, s, fps)
        n = min(len(root), clip.frames)
        hold = lambda v: np.concatenate([v[:n], np.repeat(v[n - 1:n], clip.frames - n, 0)])
        clip.joints.update({k: hold(v) for k, v in local.items()}); clip.root = hold(root)
        contacts = find_contacts(clip, s)
    else:
        stand(clip, s, seed)
        rng = np.random.default_rng(seed + 3)
        last = -9
        for a in clip.events['accents']:
            if a - last < 1.15: continue
            last, both = a, rng.random() < .35
            lead = rng.choice(['l', 'r'])
            for side in 'lr':
                if both or side == lead: raised[side] = np.maximum(raised[side], bump(clip.t, a - .06, .42, .22, .62) * p['gestureAmp'] * rng.uniform(.75, 1.05))
        contacts = None
    air = breathe(clip, dna, phrases)
    for side, m in (('l', 1), ('r', -1)):
        long = np.linalg.norm(s.rest[s.at['upperarm_' + side]] - s.rest[s.at['clavicle_' + side]])
        lift = np.arcsin(np.clip(.0052 / long, 0, .2)) * air
        lift_q = K.about([0, 1, 0], -m * lift)
        clip.joints['clavicle_' + side] = K.mul(clip.joints.get('clavicle_' + side, K.IDENTITY), lift_q)
    for n, deg in (('spine_04', -.35), ('spine_05', -.35), ('neck_01', .6)):
        clip.joints[n] = K.mul(clip.joints.get(n, K.IDENTITY), K.about([1, 0, 0], np.radians(deg) * air))
    clip.shapes['rossa_breath'] = air
    if motion is None: arms(clip, s, {k: np.clip(v, 0, 1) for k, v in raised.items()}, None)
    else:
        for side in 'lr':  # the lifted clavicle must not lift the hand
            up = 'upperarm_' + side
            clip.joints[up] = K.mul(K.inv(clip.joints['clavicle_' + side]), clip.joints[up])
    hands(clip, s, raised, seed)
    plant(clip, s, contacts)
    feel(clip, dna, phrases, emotion, seed)
    wanted, rng = look(clip, rig, s, dna, phrases, seed, distance)
    blink(clip, rig, dna, wanted, rng)
    for n in list(clip.shapes): clip.shapes[n] = np.clip(clip.shapes[n], 0, 1.3)
    talk(clip, rig, dna, jaw, tongue, closures)
    correct(clip, rig)
    clip.pose_shapes = pose_shapes(clip, human, s) if human is not None else {}
    colour(clip)
    settle(clip, s)
    for n, q in clip.joints.items(): clip.joints[n] = K.steady(np.broadcast_to(q, (clip.frames, 4)))
    clip.joints['jaw'] = K.about([1, 0, 0], clip.jaw * rig.angle)
    clip.jaw_slide = clip.jaw[:, None] * rig.slide
    return clip


# ---- what the clip does, in numbers --------------------------------------------------------------------------------

def measure(clip, rig, skeleton):
    """Reads a clip, made or read back from keyframes, against what a viewer notices first."""
    s, t = skeleton, clip.t
    D, P = s.solve(clip.joints, clip.root)
    out = {'frames': clip.frames, 'fps': clip.fps}
    gap = rig.gaps(clip.shapes, clip.jaw)[:, :4].max(1) * 1000 / rig.size
    least = []
    for at in clip.events['bilabials']:
        near = np.abs(t - at) <= .045
        least.append(float(gap[near].min()))
    shut = [g <= .35 for g in least]
    out['bilabials'] = {'count': len(least), 'closed': sum(shut), 'closedPct': round(100 * sum(shut) / len(shut), 2) if shut else None, 'widestMm': round(max(least), 3) if least else None}
    out['mouthOpenMostMm'] = round(float(gap.max()), 2)
    smiling = coupled = 0
    for Side in ('Left', 'Right'):
        smile = clip.get('mouthSmile' + Side)
        on = smile > .3
        smiling += int(on.sum())
        coupled += int((on & (clip.get('cheekSquint' + Side) >= .4 * smile) & (clip.get('eyeSquint' + Side) >= .15 * smile)).sum())
    out['smileAU6'] = {'smilingFrames': smiling, 'coupled': coupled, 'coupledPct': round(100 * coupled / smiling, 2) if smiling else None}
    worst, travel = [], 0.0
    look_shapes = {n: v for n, v in clip.shapes.items() if n.startswith(('eyeLook', 'eyeBlink', 'eyeSquint', 'cheekSquint', 'eyeWide', 'brow', 'combo_eye', 'mouthSmile'))}
    for side, Side in (('l', 'Left'), ('r', 'Right')):
        pole = rig.radius * K.turn(np.broadcast_to(clip.joints.get('eye_' + side, K.IDENTITY), (clip.frames, 4)), np.array([0, -1.0, 0]))[:, 2]
        lid = rig.lid(side, look_shapes, np.zeros(clip.frames))[:, 2] - rig.V[rig.lids[side]['at'], 2]
        still = clip.get('eyeBlink' + Side) < .02
        worst.append(np.abs(lid - pole)[still] * 1000)
        travel = max(travel, float(np.ptp(pole[still])) * 1000)
    worst = np.concatenate(worst)
    out['lidFollow'] = {'worstMm': round(float(worst.max()), 3), 'meanMm': round(float(worst.mean()), 3), 'eyeTravelMm': round(travel, 2)}
    rise = []
    for side in 'lr':
        rel = K.turn(K.inv(D[:, s.at['spine_05']]), P[:, s.at['upperarm_' + side]] - P[:, s.at['spine_05']])[:, 2] * 1000
        first = clip.events['phrases'][0][0] if clip.events['phrases'] else t[-1]
        rise.append(float(np.ptp(rel[t <= first])) if (t <= first).sum() > 3 else 0.0)
    out['breathing'] = {'clavicleMm': [round(r, 2) for r in rise], 'untilSeconds': round(float(first), 2)}
    out['feet'] = skate(P, s, clip.fps)
    eyes = K.turn(clip.joints.get('eye_l', np.tile(K.IDENTITY, (clip.frames, 1))), np.array([0, -1.0, 0]))
    out['blinks'] = len(clip.events['blinks'])
    out['eyeTurnDeg'] = round(float(np.degrees(np.ptp(np.arctan2(eyes[:, 0], -eyes[:, 1])))), 1)
    return out


def skate(P, s, fps):
    """How fast a foot that is down slides, in cm/s. Down is the ball of the foot within 1 cm of its standing height."""
    worst, frames = 0.0, 0
    for side in 'lr':
        ball = P[:, s.at['ball_' + side]]
        down = ball[:, 2] < s.rest[s.at['ball_' + side]][2] + .004
        both = down[1:] & down[:-1]
        both &= np.r_[False, both[:-1]] & np.r_[both[1:], False]  # not the frame of landing or of leaving
        speed = np.linalg.norm(np.diff(ball[:, :2], axis=0), axis=1) * fps * 100
        if both.any(): worst, frames = max(worst, float(speed[both].max())), frames + int(both.sum())
    return {'worstCmPerSec': round(worst, 3), 'framesDown': frames}
