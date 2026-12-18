"""Hair from a recipe: guides that grow from the scalp, cards in three layers along them, and the atlas they show. No bpy."""
import numpy as np

from .kinematics import unit

LAYERS = (('base', .5, 1.0, .0), ('mid', .34, .58, .004), ('fly', .16, .2, .008))  # name, share of the cards, width, how far out
CARDS = {'none': 0, 'buzz': 0, 'pixie': 1300, 'crop': 1300, 'bob': 1000, 'shoulder': 1000, 'long': 1050, 'bun': 900, 'afro': 1300}
REACH = {'none': 0, 'buzz': .006, 'pixie': .055, 'crop': .07, 'bob': .24, 'shoulder': .34, 'long': .6, 'bun': .3, 'afro': .1}
# Radius and turn length of one curl, in metres, by type. 1 is straight, 4C is the tightest.
CURL = {'1A': (0, .3), '1B': (.001, .2), '1C': (.002, .15), '2A': (.004, .11), '2B': (.006, .085), '2C': (.008, .07), '3A': (.010, .045), '3B': (.008, .03), '3C': (.006, .02), '4A': (.004, .012), '4B': (.003, .009), '4C': (.0025, .007)}
COLUMNS = 8
SEGMENTS = 9


def colour(groom):
    """Linear RGB of the fibre from its two melanins (Chiang's absorption, seen through a lock of hair), and grey."""
    sigma = groom['melanin'] ** 2 * 1.9 * np.array([.419, .697, 1.37]) * 2.4 + groom['pheomelanin'] * .9 * np.array([.187, .4, 1.05]) * 1.6
    base = np.exp(-np.sqrt(sigma) * 1.9) * np.array([.72, .6, .45])
    grey = groom['greyPct'] / 100
    return base * (1 - grey) + np.array([.52, .52, .54]) * grey


def skull(V, joints):
    eye = (np.array(joints['eye_l']) + joints['eye_r']) / 2
    s = np.linalg.norm(np.array(joints['eye_l']) - joints['eye_r']) / .0601
    top = V[:, 2].max()
    head = V[(V[:, 2] > eye[2]) & (np.abs(V[:, 0]) < .1 * s)]
    centre = np.array([0, (head[:, 1].min() + head[:, 1].max()) / 2, eye[2] + (top - eye[2]) * .25])
    return eye, s, centre


def hairline(V, joints, region='scalp'):
    """How far inside the hairline each vertex is, in metres. Below 0 is bare skin."""
    eye, s, c = skull(V, joints)
    round_ = np.abs(np.degrees(np.arctan2(V[:, 0] - c[0], -(V[:, 1] - c[1]))))
    if region == 'scalp':
        line = np.interp(round_, (0, 25, 48, 62, 78, 95, 118, 140, 180), np.array([.068, .066, .052, .026, .006, .028, .022, -.035, -.055]) * s) + eye[2]
        return V[:, 2] - line
    wide = {'goatee': 22, 'full': 80}[region]
    top = np.interp(round_, (0, 14, 30, 60, 80), np.array([-.052, -.052, -.062, -.052, -.02]) * s) + eye[2]
    low = eye[2] - .118 * s
    return np.minimum(np.minimum(top - V[:, 2], V[:, 2] - low), (wide - round_) * .0015 * s)


def grow(V, N, joints, groom, seed, region='scalp'):
    """(curves (cards, points, 3), out (cards, points, 3), layer of each card)."""
    rng = np.random.default_rng([int(seed), 0xA112, len(region)])
    eye, s, c = skull(V, joints)
    style = groom['style'] if region == 'scalp' else region
    inside = hairline(V, joints, region)
    where = np.flatnonzero(inside > .001)
    count = CARDS.get(style, 260) if region == 'scalp' else {'goatee': 160, 'full': 520}[region]
    if not count or not len(where): return np.zeros((0, SEGMENTS + 1, 3)), np.zeros((0, SEGMENTS + 1, 3)), np.zeros(0, int)
    # Even cover: the farthest of a few tries takes each place.
    root = np.empty(count, int); taken = np.full(len(where), np.inf)
    P = V[where]; root[0] = rng.integers(len(where))
    for i in range(1, count):
        taken = np.minimum(taken, ((P - P[root[i - 1]]) ** 2).sum(1))
        tries = rng.integers(0, len(where), 24)
        root[i] = tries[np.argmax(taken[tries])]
    at = where[root]
    share = np.cumsum([l[1] for l in LAYERS])
    layer = np.searchsorted(share, rng.permutation(count) / count, 'right').clip(0, 2)
    P, n = V[at].copy(), unit(N[at])
    P += n * np.array([l[3] for l in LAYERS])[layer][:, None] * .25
    reach = min(groom['lengthCm'] / 100, REACH[style] * 1.6) if region == 'scalp' and style != 'bun' else REACH['bun'] if style == 'bun' else .016
    length = reach * rng.uniform(.82, 1.04, count) * np.where(layer == 2, .9, 1)
    edge = np.clip(inside[at] / (.014 * s), 0, 1)
    length *= 1 - groom['babyHairs'] * .75 * (1 - edge) * (reach > .03)  # baby hairs soften the line
    part = groom['partLine'] * .045 * s
    side = np.sign(P[:, 0] - part - 1e-6)
    crown = c + np.array([0, .045 * s, .075 * s])
    flow = np.stack([side * .75, np.full(count, .18), np.full(count, -.1)], 1)
    back = P[:, 1] > c[1] + .02
    flow[back] = unit(P - crown)[back] * [1, 1, .2]
    fore = np.clip((c[1] - .01 - P[:, 1]) / (.05 * s), 0, 1)[:, None]  # the front is combed up off the face, then to its side
    flow = flow * (1 - fore) + np.stack([side * .62, np.full(count, .75), np.full(count, .25)], 1) * fore
    if style in ('pixie', 'crop'): flow = np.stack([side * .5, np.full(count, -.35), np.full(count, .05)], 1)
    bun_at = c + np.array([0, .105 * s, .045 * s])
    way = unit(n * .4 + flow)
    steps = SEGMENTS * 2
    h = (length / steps)[:, None]
    # The head the hair lies on: every ninth vertex is enough, and it keeps the search small.
    solid = np.flatnonzero((V[:, 2] > eye[2] - .22 * s))[::9]
    S, SN = V[solid], unit(N[solid])
    path, outs = [P.copy()], [n.copy()]
    weight = {'afro': .02, 'pixie': .12, 'crop': .12}.get(style, .34)
    for k in range(steps):
        pull = unit(bun_at - P) * .7 if style == 'bun' else np.tile([0, .02, -1.0], (count, 1)) * weight
        if style == 'afro': way = unit(way * .6 + n * .5)
        else: way = unit(way * (1 - weight * .6) + pull * (.7 if style == 'bun' else 1))
        P = P + way * h
        near = np.empty(count, int)
        for a in range(0, count, 200): near[a:a + 200] = np.argmin(((P[a:a + 200, None] - S[None]) ** 2).sum(2), 1)
        out = SN[near]
        deep = ((P - S[near]) * out).sum(1)
        need = .003 + np.array([l[3] for l in LAYERS])[layer] + .006 * np.minimum(1, (k + 1) / steps * 3) * (reach > .03)
        push = np.where((deep < need) & (np.linalg.norm(P - S[near], axis=1) < .05), need - deep, 0)
        P = P + out * push[:, None]
        if style in ('bob', 'shoulder', 'long'):
            # Hair falls beside the face: what drifts in front of it goes back behind the cheek.
            low = (P[:, 2] < eye[2] + .05 * s) & (P[:, 1] < eye[1] + .03 * s) & (np.abs(P[:, 0]) < .09 * s)
            P[low, 1] += (eye[1] + .03 * s - P[low, 1]) * .5
            P[low, 0] += side[low] * np.maximum(.074 * s - np.abs(P[low, 0]), 0) * .5
        way = unit(way - out * np.minimum((way * out).sum(1), 0)[:, None] * (push > 0)[:, None])
        path.append(P.copy()); outs.append(out)
    path, outs = np.stack(path, 1)[:, ::2], np.stack(outs, 1)[:, ::2]
    u = np.linspace(0, 1, SEGMENTS + 1)
    # Clumps draw neighbours together toward the tips: large locks first, then small ones inside them.
    for amount, size in ((groom['clumpL1'], 14), (groom['clumpL2'], 5)):
        heads = rng.choice(count, max(1, count // size), replace=False)
        own = heads[np.argmin(((path[:, 0][:, None] - path[heads, 0][None]) ** 2).sum(2), 1)]
        path += (path[own] - path) * (amount * .55 * u ** 1.5)[None, :, None]
    radius, pitch = CURL[groom['curlType']]
    if radius and region == 'scalp':
        tangent = unit(np.gradient(path, axis=1))
        a = unit(np.cross(tangent, outs)); b = np.cross(a, tangent)
        turns = np.minimum(length / pitch, SEGMENTS / 2.6)  # a card cannot show more turns than its segments
        angle = rng.uniform(0, 6.28, count)[:, None] + 2 * np.pi * turns[:, None] * u
        r = min(radius, reach * .2) * np.minimum(1, u * 4)
        path += (a * np.cos(angle)[..., None] + b * np.abs(np.sin(angle))[..., None]) * r[None, :, None]
    rough = groom['frizz'] * .006 + groom['flyaways'] * .02 * (layer == 2)[:, None, None]
    path += np.cumsum(rng.normal(0, 1, path.shape), 1) / 3 * rough * u[None, :, None] * min(1, reach / .1)
    return path, outs, layer


def cards(path, outs, layer, seed, reach):
    """The cards as one mesh: (V, quads, uv, normal of each vertex). Each normal points away from the head, so a lock is lit as one
    round volume and not as flat strips. Each card shows one column of the atlas, root at the top."""
    n, m, _ = path.shape
    if not n: return np.zeros((0, 3)), np.zeros((0, 4), int), np.zeros((0, 2)), np.zeros((0, 3))
    rng = np.random.default_rng([int(seed), 0xCA2D])
    wide = np.array([l[2] for l in LAYERS])[layer] * np.clip(reach * .09 + .006, .006, .0145) * rng.uniform(.8, 1.2, n)
    across = unit(np.cross(unit(np.gradient(path, axis=1)), outs))
    taper = np.interp(np.linspace(0, 1, m), (0, .12, .7, 1), (.55, 1, .9, .35))
    half = across * (wide[:, None] * taper)[..., None] / 2
    V = np.stack([path - half, path + half], 2).reshape(-1, 3)
    i = (np.arange(n)[:, None] * m + np.arange(m - 1)).ravel() * 2
    F = np.stack([i, i + 1, i + 3, i + 2], 1)
    column = np.where(layer == 2, rng.integers(6, 8, n), np.where(layer == 1, rng.integers(3, 6, n), rng.integers(0, 3, n)))
    flip = rng.random(n) < .5
    u0, u1 = (column + .02) / COLUMNS, (column + .98) / COLUMNS
    u0, u1 = np.where(flip, u1, u0), np.where(flip, u0, u1)
    v = np.tile(1 - np.linspace(.004, .996, m), n)
    uv = np.stack([np.stack([np.repeat(u0, m), np.repeat(u1, m)], 1).ravel(), np.repeat(v, 2)], 1)
    return V, F, uv, np.repeat(unit(outs + np.array([0, 0, .25])).reshape(-1, 3), 2, 0)


def atlas(groom, seed, size=1024):
    """Painted locks, (size, size, 4) in linear colour with soft alpha: dense columns for the base, a few hairs for the top."""
    rng = np.random.default_rng([int(seed), 0xA71A5])
    base, wide = colour(groom), size // COLUMNS
    rgb, alpha = np.tile(base * .55, (size, size, 1)), np.zeros((size, size))
    v = np.linspace(0, 1, size)  # 0 root, 1 tip; row 0 of the picture is the tip
    x = np.arange(wide) + .5
    for c in range(COLUMNS):
        hairs = (150, 135, 120, 70, 60, 52, 16, 10)[c]
        A, C = np.zeros((size, wide)), np.zeros((size, wide, 3))
        for k in range(hairs):
            at, end = rng.uniform(.06, .94) * wide, rng.uniform(.72, 1) if c < 6 else rng.uniform(.5, 1)
            bend = rng.normal(0, .035) * wide * v ** 1.4 + np.sin(v * rng.uniform(2, 7) + rng.uniform(0, 6)) * wide * .012
            thick = rng.uniform(.5, 1.05) * size / 1024 * np.clip((end - v) / .16, 0, 1) ** .6
            here = np.exp(-((x[None] - at - bend[:, None]) / np.maximum(thick, .05)[:, None]) ** 2) * (v < end)[:, None] * np.minimum(1, thick * 2.2)[:, None]
            tone = base * rng.lognormal(0, .22) * (.72 + .4 * v[:, None])
            over = here[..., None]
            C = C * (1 - over) + tone[:, None] * over
            A = A + here * (1 - A)
        part = slice(c * wide, (c + 1) * wide)
        solid = np.maximum(A, 1e-4)[..., None]
        rgb[::-1][:, part] = np.where(A[..., None] > .02, C / np.maximum(A.max(1, keepdims=True), .3)[..., None] * .3 + C * .7 + base * .12 * (1 - solid), base * .5)
        root = np.clip(v / .02, 0, 1)[:, None]
        alpha[::-1][:, part] = np.clip(A * 1.15, 0, 1) * root
    return np.dstack([np.clip(rgb, 0, 1), alpha]).astype(np.float32)


def cap(V, N, tris, joints, groom, lift=.0008):
    """The painted scalp under the hair: (V, tris, uv). u runs round the head and v into the hairline, where it fades."""
    inside = hairline(V, joints)
    keep = (inside[tris] > -.008).all(1)
    eye, s, c = skull(V, joints)
    T = tris[keep]
    used = np.unique(T)
    new = np.full(len(V), -1); new[used] = np.arange(len(used))
    P = V[used]
    u = np.arctan2(P[:, 0] - c[0], -(P[:, 1] - c[1])) / (2 * np.pi) + .5
    return P + unit(N[used]) * lift, new[T], np.stack([u, np.clip((inside[used] + .008) / .03, 0, .999)], 1)


def cap_texture(groom, seed, size=512):
    rng = np.random.default_rng([int(seed), 0xCA9])
    v = np.linspace(0, 1, size)[:, None]
    dots = np.clip(rng.normal(.55, .3, (size, size)) + np.repeat(rng.normal(0, .25, (1, size)), size, 0), 0, 1)
    strong = {'none': 0, 'buzz': .82}.get(groom['style'], .9)
    alpha = np.clip((v - .12) / .55, 0, 1) ** 1.2 * strong * (.72 + .28 * dots)
    return np.dstack([np.tile(colour(groom) * .6, (size, size, 1)) * (.75 + .5 * dots[..., None]), alpha]).astype(np.float32)
