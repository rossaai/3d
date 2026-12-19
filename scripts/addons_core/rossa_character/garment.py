"""Clothes as arrays: sew a GarmentCode pattern round a body, or bring a finished garment to another body. No bpy.

Both end in one solver: threads keep their length, and the cloth stays outside the skin. `collide(points)` answers the
nearest place on the skin and its outward direction, and the caller chooses how it finds them."""
import numpy as np

from .kinematics import unit
from .solver import cut


def outline(panel, counts):
    """The panel's edges as points in cm: (P, [indices of each edge, end to end])."""
    corners = np.array(panel['vertices'], float)
    P, rings = list(corners), []
    for k, edge in enumerate(panel['edges']):
        a, b = edge['endpoints']
        n, A, B = counts[k], corners[a], corners[b]
        t = np.linspace(0, 1, n + 1)[1:-1, None]
        bend = edge.get('curvature')
        along, across = B - A, np.array([-(B - A)[1], (B - A)[0]])
        place = lambda c: A + c[0] * along + c[1] * across  # GarmentCode keeps controls relative to the edge
        if isinstance(bend, list): bend = {'type': 'quadratic', 'params': [bend]}
        kind, controls = (bend['type'], [place(c) for c in bend['params'] if isinstance(c, (list, tuple))]) if bend else ('line', [])
        if kind == 'quadratic' and controls: mid = (1 - t) ** 2 * A + 2 * t * (1 - t) * controls[0] + t * t * B
        elif kind == 'cubic' and len(controls) == 2: mid = (1 - t) ** 3 * A + 3 * t * (1 - t) ** 2 * controls[0] + 3 * t * t * (1 - t) * controls[1] + t ** 3 * B
        elif kind in ('line', 'quadratic', 'cubic'): mid = A + t * along
        else: raise ValueError('the edge curve %s is not read. GarmentCode lines, quadratic and cubic curves are' % kind)
        first = len(P)
        P += list(mid)
        rings.append([a] + list(range(first, len(P))) + [b])
    return np.array(P), rings


def inside(points, ring):
    x, y = points[:, 0:1], points[:, 1:2]
    a, b = ring, np.roll(ring, -1, 0)
    cross = ((a[:, 1] > y) != (b[:, 1] > y)) & (x < (b[:, 0] - a[:, 0]) * (y - a[:, 1]) / np.where(a[:, 1] == b[:, 1], 1e-12, b[:, 1] - a[:, 1]) + a[:, 0])
    return cross.sum(1) % 2 == 1


def fill(P, ring, spacing):
    """Even points inside an outline, in a pattern of equal triangles."""
    lo, hi = P[ring].min(0), P[ring].max(0)
    rows = np.arange(lo[1] + spacing * .5, hi[1], spacing * .866)
    grid = np.concatenate([np.stack([np.arange(lo[0] + (i % 2) * spacing / 2, hi[0], spacing), np.full(len(np.arange(lo[0] + (i % 2) * spacing / 2, hi[0], spacing)), y)], 1) for i, y in enumerate(rows)]) if len(rows) else np.zeros((0, 2))
    if not len(grid): return grid
    grid = grid[inside(grid, P[ring])]
    edge = P[ring]
    return grid[(np.linalg.norm(grid[:, None] - edge[None], axis=2).min(1) > spacing * .55)] if len(grid) else grid


def sew(code, sections, shoulder, spacing, triangulate):
    """A GarmentCode pattern as one sewn mesh that stands round the body, before it hangs.

    sections(z) gives (half width, half depth, middle y) of the body at height z in metres. Returns (V, tris, uv of each
    corner, thread lengths' edges and rest, panel of each triangle, panels left out)."""
    pattern = code.get('pattern') or code
    panels, stitches = pattern['panels'], pattern.get('stitches', [])
    unit_cm = 100 / float((code.get('properties') or {}).get('units_in_meter', 100))
    left_out = [n for n, p in panels.items() if str((p.get('arrangement') or {}).get('wrap', '')).startswith('neck') or 'sleeve' in n.lower()]
    names = [n for n in pattern.get('panel_order', panels) if n not in left_out]
    if not names: raise ValueError('the pattern has no panel that goes round the body')
    ends = lambda s: (s['from'], s['to']) if isinstance(s, dict) else (s[0], s[1])
    pairs_ = [(a, b) for a, b in map(ends, stitches) if a['panel'] in names and b['panel'] in names]
    sewn = [(a['panel'], a['edge'], b['panel'], b['edge']) for a, b in pairs_]
    part = lambda s: (float(s['start']), float(s['end'])) if 'start' in s else None
    whole_ = [(a['panel'], a['edge'], b['panel'], b['edge']) for a, b in pairs_ if part(a) in (None, (0, 1)) and part(b) in (None, (0, 1))]
    size = lambda n, e: float(np.linalg.norm(np.subtract(*[panels[n]['vertices'][i] for i in panels[n]['edges'][e]['endpoints']]))) * unit_cm
    counts = {(n, e): max(1, round(size(n, e) / spacing)) for n in names for e in range(len(panels[n]['edges']))}
    for _ in range(3):  # two edges that meet have the same stitches
        for a, i, b, j in whole_: counts[a, i] = counts[b, j] = max(counts[a, i], counts[b, j])
    shape = {}
    for n in names:
        P, rings = outline(panels[n], {e: counts[n, e] for e in range(len(panels[n]['edges']))})
        shape[n] = P * unit_cm, rings
    back = {n: str((panels[n].get('arrangement') or {}).get('placement') or ('back' if abs(panels[n].get('rotation', [0, 0, 0])[1]) == 180 or 'back' in n else 'front')) == 'back' for n in names}
    # Lay the panels of each side together by their seams, the first panel's shoulder at the body's.
    def mid(s):
        ring = shape[s['panel']][0][shape[s['panel']][1][s['edge']]]
        low, high = sorted(part(s) or (0, 1))
        return ring[round(low * (len(ring) - 1)):round(high * (len(ring) - 1)) + 1].mean(0)
    at = {names[0]: np.zeros(2)}
    while len(at) < len(names):
        grown = False
        for p, q in pairs_ + [(q, p) for p, q in pairs_]:
            a, b = p['panel'], q['panel']
            if a in at and b not in at:
                step = at[a] + mid(p) - mid(q)
                at[b] = step if back[a] == back[b] else np.array([0, step[1]])
                grown = True
        if not grown:
            for n in names: at.setdefault(n, np.zeros(2))
    for side in (True, False):  # each side is centred on the body
        group = [n for n in names if back[n] == side]
        if group:
            x = np.concatenate([shape[n][0][:, 0] + at[n][0] for n in group]); shift = (x.min() + x.max()) / 2
            for n in group: at[n] = at[n] - [shift, 0]
    top = max((shape[n][0][:, 1] + at[n][1]).max() for n in names)
    side_seams = [(n, e) for a, i, b, j in sewn if back[a] != back[b] for n, e in ((a, i), (b, j)) if abs(np.subtract(*shape[n][0][[shape[n][1][e][0], shape[n][1][e][-1]]])[1]) > size(n, e) * .6]
    V, uv, tris, flat, owner, where, ring_of = [], [], [], [], [], {}, {}
    total = 0
    for n in names:
        P, rings = shape[n]
        order = [i for r in _walk(panels[n]['edges'], rings) for i in r[:-1]]
        extra = fill(P, order, spacing)
        Q = np.concatenate([P, extra]) if len(extra) else P
        T = np.asarray(triangulate(Q, order), int)
        T = T[inside(Q[T].mean(1), Q[order])]
        u, w = Q[T[:, 1]] - Q[T[:, 0]], Q[T[:, 2]] - Q[T[:, 0]]
        turned = (u[:, 0] * w[:, 1] - u[:, 1] * w[:, 0] < 0) != back[n]
        T = np.where(turned[:, None], T[:, ::-1], T)
        L = Q + at[n]
        z = shoulder - (top - L[:, 1]) / 100
        # The quarter of the girth this panel covers at each height, from its side seam.
        seam = [np.array([shape[n][0][i] + at[n] for i in shape[n][1][e]]) for m, e in side_seams if m == n]
        if seam:
            s = np.concatenate(seam); s = s[np.argsort(s[:, 1])]
            quarter = np.maximum(np.interp(L[:, 1], s[:, 1], np.abs(s[:, 0])), 1e-3)
        else: quarter = np.full(len(L), np.abs(L[:, 0]).max() or 1)
        angle = np.clip(L[:, 0] / quarter, -1.05, 1.05) * np.pi / 2
        ring = np.array([sections(v) for v in z])
        wide = np.maximum(quarter * 4 / 100 / (2 * np.pi), 0)
        grow = np.maximum(1, wide / np.maximum((ring[:, 0] + ring[:, 1]) / 2, 1e-6))
        a, b = (ring[:, 0] + .008) * grow, (ring[:, 1] + .008) * grow
        V.append(np.stack([a * np.sin(angle), ring[:, 2] + b * np.cos(angle) * (1 if back[n] else -1), z], 1))
        span = np.ptp(Q, 0).max()
        uv.append((Q - Q.min(0)) / span); flat.append(Q / 100)
        tris.append(T + total); owner += [n] * len(T)
        where[n], ring_of[n] = total, rings
        total += len(Q)
    V, flat, T = np.concatenate(V), np.concatenate(flat), np.concatenate(tris)
    edges = np.unique(np.sort(np.concatenate([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]]), 1), axis=0)
    rest = np.linalg.norm(flat[edges[:, 0]] - flat[edges[:, 1]], axis=1)
    same = np.arange(total)
    for a, b in pairs_:
        side = []
        for s in (a, b):
            ids = np.array(ring_of[s['panel']][s['edge']]) + where[s['panel']]
            t, (low, high) = np.linspace(0, 1, len(ids)), part(s) or (0, 1)
            near = (t > min(low, high) - .5 / len(ids)) & (t < max(low, high) + .5 / len(ids))
            side.append((ids[near], np.clip((t[near] - low) / (high - low), 0, 1)))
        (A, s), (B, t) = side
        if not (part(a) or part(b)) and np.linalg.norm(V[A][[0, -1]] - V[B][[0, -1]]) > np.linalg.norm(V[A][[0, -1]] - V[B][[-1, 0]]): t = 1 - t
        if len(A) < len(B): (A, s), (B, t) = (B, t), (A, s)
        for p, q in zip(A, B[np.abs(s[:, None] - t[None]).argmin(1)]):
            p, q = _root(same, p), _root(same, q)
            if p != q: same[max(p, q)] = min(p, q)
    same = np.array([_root(same, i) for i in range(total)])
    keep, new = np.unique(same, return_inverse=True)
    W = np.stack([np.bincount(new, V[:, k]) for k in range(3)], 1) / np.bincount(new)[:, None]
    uv = np.concatenate(uv)
    pairs = new[edges]
    good = pairs[:, 0] != pairs[:, 1]
    faces = new[T]
    whole = (faces[:, 0] != faces[:, 1]) & (faces[:, 1] != faces[:, 2]) & (faces[:, 2] != faces[:, 0])
    return W, faces[whole], uv[T][whole], pairs[good], rest[good], [o for o, w in zip(owner, whole) if w], left_out


def _walk(edges, rings):
    """The edges in the order they run round the panel."""
    left, out = list(range(1, len(edges))), [rings[0]]
    while left:
        end = out[-1][-1]
        k = next((k for k in left if rings[k][0] == end), None)
        if k is None:
            k = next((k for k in left if rings[k][-1] == end), None)
            if k is None: raise ValueError('a panel\'s edges do not close')
            out.append(rings[k][::-1])
        else: out.append(rings[k])
        left.remove(k)
    return out


def _root(same, i):
    while same[i] != i: i = same[i]
    return i


def normals(V, tris):
    n = np.cross(V[tris[:, 1]] - V[tris[:, 0]], V[tris[:, 2]] - V[tris[:, 0]])
    out = np.stack([np.bincount(tris.ravel(), np.repeat(n[:, k], 3), len(V)) for k in range(3)], 1)
    return unit(out)


def hang(V, edges, rest, collide, steps=240, gravity=.00012, clearance=.003, pinned=None):
    """Lets cloth settle. Threads pull to their length, weight pulls down, and the skin pushes back."""
    V = V.copy(); old = V.copy()
    count = np.maximum(np.bincount(edges.ravel(), minlength=len(V)), 1)[:, None]
    a, b = edges.T
    for k in range(steps):
        move = (V - old) * .92
        old = V.copy()
        V = V + move - [0, 0, gravity]
        if pinned is not None: V[pinned] = old[pinned]
        for _ in range(10):
            d = V[b] - V[a]
            long = np.maximum(np.linalg.norm(d, axis=1), 1e-9)
            # A thread resists pull far more than it resists being pushed together, so cloth folds and does not stretch.
            pull = (d / long[:, None]) * ((long - rest) * np.where(long > rest, .5, .3))[:, None]
            step = np.stack([np.bincount(a, pull[:, i], len(V)) - np.bincount(b, pull[:, i], len(V)) for i in range(3)], 1)
            V += step / count * 1.8
        skin = collide(V)
        V = outside(V, skin, clearance)
        # Cloth that rests on skin does not slide: friction takes the part of the step that runs along the skin.
        q, n = skin
        step = V - old
        along = step - n * (step * n).sum(1)[:, None]
        V -= along * np.where(((V - q) * n).sum(1) < clearance * 1.3, .85, 0)[:, None]
    for _ in range(12):  # the last word is the skin's: where it curves, one push can end inside a neighbour
        skin = collide(V)
        if ((V - skin[0]) * skin[1]).sum(1).min() >= clearance * .5: break
        V = outside(V, skin, clearance)
    return V


def outside(V, skin, clearance):
    q, n = skin
    deep = ((V - q) * n).sum(1)
    return V + n * np.where((deep < clearance) & (deep > -.09), clearance - deep, 0)[:, None]


def rings(V, tris, heights):
    """(half width, half depth, middle y, half width in x) of a surface at these heights, from its cuts."""
    out = []
    for z in heights:
        p = cut(V, tris, z)
        out.append((np.ptp(p[:, 0]) / 2, np.ptp(p[:, 1]) / 2, (p[:, 1].max() + p[:, 1].min()) / 2, (p[:, 0].max() + p[:, 0].min()) / 2) if len(p) > 2 else (np.nan,) * 4)
    out = np.array(out)
    for k in range(4):
        good = ~np.isnan(out[:, k])
        out[:, k] = np.interp(heights, np.asarray(heights)[good], out[good, k]) if good.any() else 0
    return out


def fit(G, tris, body, joints, collide, ease=.012, clearance=.003, settle=40):
    """A finished garment on another body: its waist and shoulders go to that body's, each ring takes that body's size,
    the threads relax, and what still touches the skin is pushed out. `body` is solver.Body."""
    top, low = G[:, 2].max(), G[:, 2].min()
    heights = np.linspace(low + .01 * (top - low), top - .01 * (top - low), 48)
    g = rings(G, tris, heights)
    round_ = g[:, 0] + g[:, 1]
    upper = (heights > low + .45 * (top - low)) & (heights < top - .12 * (top - low))
    long = top - low > .55 * (body.V[:, 2].max() * .5)
    waist = float(heights[upper][np.argmin(round_[upper])]) if long else None
    to_top, to_waist = float(joints['neck_01'][2]) + .03, float(body.V[body.waist, 2])
    if waist:
        z = np.where(G[:, 2] > waist, to_waist + (G[:, 2] - waist) * (to_top - to_waist) / (top - waist), G[:, 2] * to_waist / waist)
    else: z = G[:, 2] + to_top - top if top > .75 * body.V[:, 2].max() else G[:, 2]
    moved = lambda h: np.interp(h, np.sort(G[:, 2]), np.sort(z))
    b = rings(body.V, body.torso, moved(heights))
    fitted = np.isfinite(b).all(1) & (moved(heights) > body.V[body.hip, 2]) & (moved(heights) < joints['upperarm_l'][2] - .05)
    scale = np.ones((len(heights), 2))
    if fitted.any():
        want = (b[:, :2] + ease) / np.maximum(g[:, :2], 1e-4)
        for k in (0, 1): scale[:, k] = np.interp(heights, heights[fitted], np.clip(want[fitted, k], .7, 1.5))
    on = lambda v: np.interp(G[:, 2], heights, v)
    middle = np.where(fitted, b[:, 2], np.nan)
    middle = np.interp(heights, heights[fitted], middle[fitted]) if fitted.any() else g[:, 2]
    first = np.stack([(G[:, 0] - on(g[:, 3])) * on(scale[:, 0]), (G[:, 1] - on(g[:, 2])) * on(scale[:, 1]) + on(middle), z], 1)
    edges = np.unique(np.sort(np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]]), 1), axis=0)
    rest = np.linalg.norm(first[edges[:, 0]] - first[edges[:, 1]], axis=1)
    made = hang(first, edges, rest, collide, settle, .0001, clearance) if settle else outside(first, collide(first), clearance)
    stretch = np.linalg.norm(made[edges[:, 0]] - made[edges[:, 1]], axis=1) / np.maximum(rest, 1e-6)
    return made, {'waistMovedMm': round((to_waist - waist) * 1000, 1) if waist else None, 'girthScale': [round(float(scale.min()), 3), round(float(scale.max()), 3)], 'threadStretchP95': round(float(np.percentile(stretch, 95)), 3)}
