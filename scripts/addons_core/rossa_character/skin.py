"""Skin and eyes as arrays: pigment, the marks that belong to one person alone, and the iris. No bpy."""
import numpy as np

SLOPE = np.array([.78, 1.32, 1.98])  # how much more melanin takes from blue than from red (the pack's measured slopes)
# Individual Typology Angle to the melanin shift of the pack's Fitzpatrick III base.
ITA, SHIFT = (-60, -45, -10, 19, 34, 48, 60, 70), (1.4, 1.25, .85, .35, 0, -.2, -.35, -.45)
IRIS = {'blue': ((.20, .34, .52), (.42, .40, .26)), 'grey': ((.30, .36, .40), (.40, .38, .30)), 'green': ((.22, .32, .16), (.46, .34, .12)), 'hazel': ((.20, .17, .06), (.36, .17, .04)),
        'light_brown': ((.24, .11, .035), (.36, .18, .06)), 'dark_brown': ((.060, .026, .012), (.10, .045, .018))}
# (weight, how far each colour travels, the farthest in metres). The scatter is Burley's: the random walk gets lost in the open
# meshes behind the lips, the nose and the lids, and paints green and red patches there.
SSS = {'photoreal': (.9, (1.0, .22, .09), .0048), 'stylized_soft': (1.0, (1.0, .35, .2), .009), 'stylized_painted': (.45, (1.0, .4, .25), .004)}


def pigment(dna):
    """The linear RGB the base skin is multiplied by."""
    s, ita = dna['skin'], dna['demographics']['fitzpatrickITA']
    shift = -.45 + 1.7 * s['melanin'] if s['melanin'] is not None else float(np.interp(ita, ITA, SHIFT))
    red = (s['hemoglobin'] - .5) * .9
    return np.exp(-shift * SLOPE) * (1 + red * np.array([.06, -.24, -.28])) * np.exp(-(s['pheomelanin'] - .1) * np.array([.02, .16, .42]))


def elastosis(dna):
    age = dna['demographics']['ageYears']
    return dna['skin']['ageElastosis'] if dna['skin']['ageElastosis'] is not None else float(np.clip((age - 25) / 55, 0, 1))


def sample(V, tris, uv, density, count, rng):
    """Random places on a surface, by area times density: (uv, tri, barycentric)."""
    a, b, c = V[tris[:, 0]], V[tris[:, 1]], V[tris[:, 2]]
    w = np.linalg.norm(np.cross(b - a, c - a), axis=1) * np.maximum(density[tris].mean(1), 0)
    t = np.searchsorted(np.cumsum(w), rng.random(count) * w.sum())
    t = np.minimum(t, len(tris) - 1)
    r = np.sqrt(rng.random(count)); q = rng.random(count)
    bary = np.stack([1 - r, r * (1 - q), r * q], 1)
    return np.einsum('ij,ijk->ik', bary, uv[t]), t, bary


def mask(V, tris, uv, values, size, rng, outside=1.0):
    """A per-vertex value as a soft texture: thrown onto the sheet at many places, then closed and smoothed."""
    at, t, bary = sample(V, tris, uv, np.ones(len(V)), size * size * 3, rng)
    v = np.einsum('ij,ij->i', bary, values[tris[t]])
    cell = np.clip((at * size).astype(int), 0, size - 1)
    cell = cell[:, 1] * size + cell[:, 0]
    total, n = np.bincount(cell, v, size * size).reshape(size, size), np.bincount(cell, minlength=size * size).reshape(size, size).astype(float)
    for k in (1, 1, 2, 4):  # outside the islands the nearest values spread, so that no seam shows
        spread = lambda x: sum(np.roll(np.roll(x, i, 0), j, 1) for i in (-k, 0, k) for j in (-k, 0, k))
        T, N = spread(total), spread(n)
        total, n = np.where(n > 0, total, T), np.where(n > 0, n, N)
    return np.where(n > 0, total / np.maximum(n, 1e-9), outside)


def face_density(V, joints):
    """Where the sun puts marks: the nose, the cheeks and the forehead more than the jaw."""
    eye = (np.array(joints['eye_l']) + joints['eye_r']) / 2
    s = np.linalg.norm(np.array(joints['eye_l']) - joints['eye_r']) / .0601
    d = (V - (eye + [0, -.02 * s, -.022 * s])) / (np.array([.055, .05, .035]) * s)
    front = np.clip((eye[1] + .03 * s - V[:, 1]) / (.03 * s), 0, 1)
    return (.12 + np.exp(-(d ** 2).sum(1))) * front


def marks(V, tris, uv, joints, dna, size=1024):
    """Freckles, moles and pores of this person alone: (size, size, 3) to multiply the albedo by, and what was drawn.

    Every place, size and depth comes from the identity seed, so no two seeds share a mark."""
    d, s = dna['demographics'], dna['skin']
    rng = np.random.default_rng([int(d['identitySeed']), 0x5EED])
    fair = np.clip((d['fitzpatrickITA'] + 10) / 60, 0, 1)
    freckles = int(rng.integers(25, 90) + 900 * s['pheomelanin'] * fair * rng.uniform(.5, 1))
    moles = int(rng.integers(5, 15))
    spots = int(60 * elastosis(dna) ** 2)
    depth = np.zeros((size, size), np.float32)
    density = face_density(V, joints)
    mm = _mm_per_uv(V, tris, uv)
    drawn = []
    for kind, count, radius, strong, where in (('freckle', freckles, (.35, 1.1), (.10, .34), density), ('mole', moles, (.7, 1.7), (.7, 1.5), density + .25 * density.max()), ('age spot', spots, (1.5, 4), (.12, .3), density)):
        if not count: continue
        at, _, _ = sample(V, tris, uv, where, count, rng)
        for (x, y), r, k, squash, way in zip(at, rng.uniform(*radius, count), rng.uniform(*strong, count), rng.uniform(.7, 1, count), rng.uniform(0, np.pi, count)):
            R = r / mm * size
            n = int(R * 2.2) + 2
            cx, cy = x * size, y * size
            ix, iy = np.arange(int(cx) - n, int(cx) + n + 1), np.arange(int(cy) - n, int(cy) + n + 1)
            ix, iy = ix[(ix >= 0) & (ix < size)], iy[(iy >= 0) & (iy < size)]
            if not len(ix) or not len(iy): continue
            X, Y = np.meshgrid(ix + .5 - cx, iy + .5 - cy)
            a, b = X * np.cos(way) + Y * np.sin(way), (Y * np.cos(way) - X * np.sin(way)) / squash
            depth[np.ix_(iy, ix)] += k * np.exp(-((np.hypot(a, b) / max(R, .45)) ** 3))
        drawn.append({'kind': kind, 'count': count})
    # Skin is never one colour: two scales of mottling, from the same seed.
    mottle = _noise(rng, size, 12) * .05 + _noise(rng, size, 60) * .035
    pores = _noise(rng, size, size // 3) * .02
    return np.exp(-(depth + mottle + pores)[..., None] * SLOPE).astype(np.float32), drawn


def _mm_per_uv(V, tris, uv):
    e, u = np.linalg.norm(V[tris[:, 1]] - V[tris[:, 0]], axis=1), np.linalg.norm(uv[:, 1] - uv[:, 0], axis=1)
    return float(np.median(e[u > 1e-6] / u[u > 1e-6])) * 1000


def _noise(rng, size, cells):
    """Smooth noise of about this many cells across, mean 0 and spread 1."""
    cells = max(2, int(cells))
    grid = rng.normal(0, 1, (cells + 1, cells + 1))
    x = np.linspace(0, cells, size, endpoint=False)
    i = x.astype(int); f = x - i; f = f * f * (3 - 2 * f)
    row = grid[:, i] * (1 - f) + grid[:, np.minimum(i + 1, cells)] * f
    return row[i] * (1 - f)[:, None] + row[np.minimum(i + 1, cells)] * f[:, None]


def paint_masks(V, joints, dna, lips=None):
    """Blush, lips, stubble and eyelid shade as per-vertex colour multipliers, (V, 3)."""
    s, out = dna['skin'], np.ones((len(V), 3))
    eye_l, eye_r = np.array(joints['eye_l']), np.array(joints['eye_r'])
    k = np.linalg.norm(eye_l - eye_r) / .0601
    near = lambda at, r: np.exp(-(((V - at) / (np.array(r) * k)) ** 2).sum(1))
    for side, eye in ((1, eye_l), (-1, eye_r)):
        out *= 1 - s['blush'] * near(eye + np.array([side * .014, -.012, -.034]) * k, (.02, .03, .016))[:, None] * [.02, .32, .30]
        if s['makeup'] != 'none':
            out *= 1 - {'natural': .3, 'evening': .75}[s['makeup']] * near(eye + np.array([0, -.014, .009]) * k, (.018, .012, .006))[:, None] * [.6, .75, .7]
    if lips is not None:
        tint = {'none': 0, 'natural': .25, 'evening': .7}[s['makeup']]
        out *= 1 - tint * lips[:, None] * [.1, .75, .65]
    if s['stubbleDensity']:
        mid = (eye_l + eye_r) / 2
        low = np.clip((mid[2] - .040 * k - V[:, 2]) / (.012 * k), 0, 1) * np.clip((V[:, 2] - mid[2] + .135 * k) / (.02 * k), 0, 1) * np.clip((mid[1] + .06 * k - V[:, 1]) / (.02 * k), 0, 1)
        out *= 1 - s['stubbleDensity'] * low[:, None] * (1 - (lips if lips is not None else 0 * low))[:, None] * [.42, .38, .32]
    return out


def eye_texture(dna, size=512, radius_mm=12.1):
    """The eyeball's colour seen from the front, the pole in the middle and 0.48 of the sheet to the back of the eye."""
    e = dna['eyes']
    rng = np.random.default_rng([int(dna['demographics']['identitySeed']), 0xE7E])
    y, x = (np.mgrid[:size, :size] + .5) / size - .5
    theta, phi = np.hypot(x, y) / .48 * np.pi, np.arctan2(y, x)
    mm = theta * radius_mm
    iris, pupil = 5.85, e['pupilMm'] / 2
    red = np.clip((mm - 9) / 14, 0, 1)
    out = np.array([.78, .74, .70]) * (1 - red[..., None] * [.05, .28, .30])
    for _ in range(26):  # vessels: thin, winding, from the back toward the iris
        a, w, f, ph = rng.uniform(-np.pi, np.pi), rng.uniform(.03, .09), rng.uniform(.5, 1.3), rng.uniform(0, 6)
        path = a + w * np.sin(mm * f + ph) + w * .4 * np.sin(mm * f * 2.7 + ph * 2)
        off = np.abs((phi - path + np.pi) % (2 * np.pi) - np.pi) * mm
        out = out * (1 - (.32 * np.exp(-(off / .07) ** 2) * np.clip((mm - rng.uniform(6.6, 10)) / 5, 0, 1))[..., None] * [.15, 1, 1])
    outer, inner = (np.array(c) for c in IRIS[e['irisPreset']])
    t = np.clip((mm - pupil) / (iris - pupil), 0, 1)
    spokes = np.zeros_like(mm)
    for n in (23, 41, 67, 97): spokes += np.sin(phi * n + rng.uniform(0, 6) + 1.6 * np.sin(t * rng.uniform(2, 5) + rng.uniform(0, 6)) + .8 * np.sin(phi * rng.integers(3, 8))) / 4
    ring = np.exp(-((t - .3 - .05 * np.sin(phi * 9 + rng.uniform(0, 6)) * rng.uniform(.4, 1)) / .16) ** 2)
    colour = outer * (1 - ring[..., None]) + inner * ring[..., None]
    colour = colour * (1 + .42 * spokes[..., None]) * (1 - .25 * np.exp(-(t / .08) ** 2))[..., None]
    colour = colour * (1 - e['limbalDarkening'] * np.clip((t - .72) / .28, 0, 1) ** 2 * .9)[..., None]
    edge = 1 / (1 + np.exp((mm - iris) / .11))
    out = out * (1 - edge[..., None]) + colour * edge[..., None]
    hole = 1 / (1 + np.exp(np.clip((mm - pupil) / .05, -60, 60)))
    out = out * (1 - hole[..., None]) + .004 * hole[..., None]
    top = np.sin(theta) * np.sin(phi)
    shade = 1 - e['upperLidOcclusion'] * .5 * np.clip((top - .18) / .4, 0, 1) ** .8
    return np.clip(out * shade[..., None], 0, 1).astype(np.float32)


def to_srgb(x):
    x = np.clip(x, 0, 1)
    return np.where(x <= .0031308, x * 12.92, 1.055 * np.power(x, 1 / 2.4) - .055)


def to_linear(x):
    return np.where(x <= .04045, x / 12.92, ((x + .055) / 1.055) ** 2.4)


def creases(V, tris, rig):
    """Where skin folds, (V, 3) from 0 to 1: brows up, brows down, smile. It is the compression the face's own shapes make."""
    edges = np.unique(np.sort(np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]]), 1), axis=0)
    a, b = edges.T
    e = V[b] - V[a]
    long = np.linalg.norm(e, axis=1)
    e, good = e / np.maximum(long, 1e-9)[:, None], long > 2e-4
    out = np.zeros((len(V), 3))
    for k, names in enumerate((('browInnerUp', 'browOuterUpLeft', 'browOuterUpRight'), ('browDownLeft', 'browDownRight', 'noseSneerLeft', 'noseSneerRight'),
                               ('mouthSmileLeft', 'mouthSmileRight', 'cheekSquintLeft', 'cheekSquintRight'))):
        D = sum((rig.dense(n) for n in names), np.zeros_like(V))
        tight = np.clip(-((D[b] - D[a]) * e).sum(1) / np.maximum(long, 1e-9), 0, .6) * good
        total = np.bincount(a, tight, len(V)) + np.bincount(b, tight, len(V))
        v = total / np.maximum(np.bincount(a, good, len(V)) + np.bincount(b, good, len(V)), 1)
        top = np.percentile(v[v > 1e-3], 97) if (v > 1e-3).any() else 1
        out[:, k] = np.clip(v / top, 0, 1) * (np.linalg.norm(D, axis=1) > 2e-4)
    return out


def plain(colour):
    """The base's own freckles and moles taken out, so that what a face carries is its person's alone. Tone and blush stay."""
    size = colour.shape[0]
    r = max(3, size // 100)
    light = np.log(np.maximum(colour.mean(2), 1e-4))

    def box(x):
        n = 2 * r + 1
        for axis in (0, 1):
            pad = [(0, 0), (0, 0)]; pad[axis] = (r + 1, r)
            c = np.cumsum(np.pad(x, pad, mode='edge').astype(np.float64), axis)
            take = lambda a, b: np.take(c, np.arange(a, b), axis)
            x = (take(n, c.shape[axis]) - take(0, c.shape[axis] - n)) / n
        return x
    high = light - box(light)
    return colour * np.exp(np.clip(high, -.04, .05) * .6 - high)[..., None].astype(np.float32)
