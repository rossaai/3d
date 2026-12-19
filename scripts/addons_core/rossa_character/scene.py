"""The character in the open Blender file: its meshes, its bones, its shape keys, its materials and its keyframes."""
import json
import os

import bpy
import numpy as np
from mathutils import Matrix, Quaternion, Vector
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree

from . import dna as D, facerig, garment, groom, kinematics as K, performance, skin, solver

BASES = {'rossa-human-base': ('rossa_human.glb', '../human/pack-v1/'), 'rossa-stylized-base': ('rossa_stylized.glb', '../rossa-character/pack/')}
ROLES = (('hair', 'hair'), ('brow', 'brows'), ('lash', 'lashes'), ('eye_l', 'eye_l'), ('eye_r', 'eye_r'), ('gums_lower', 'lower'), ('teeth_lower', 'lower'),
         ('gums', 'upper'), ('teeth', 'upper'), ('tongue', 'tongue'))
TONGUE = ['tongue_%02d' % i for i in range(1, 5)]
CREASES = ('rossa_wrinkle_brow_raise', 'rossa_wrinkle_brow_down', 'rossa_wrinkle_smile')
SOURCE = ('anny_', 'face_id_')
BARE = solver.ARMS + ('neck', 'head', 'jaw', 'eye_')  # what stands beside a garment and never under it
SWAY = .01  # metres a hair's tip moves for one unit of its sway key
LICENSES = {'rossa-human-base': ['Anny, Apache-2.0', 'MakeHuman measure shapes, CC0-1.0', 'ICT-FaceKit, MIT', 'MHR pose correctives, Apache-2.0', 'ROSSA textures and topology, ROSSA'],
            'rossa-stylized-base': ['rossa-character pack, the licence in its README']}


# ---- meshes as arrays ----------------------------------------------------------------------------------------------

def read(items, name, kind=np.float32, wide=1):
    out = np.empty(len(items) * wide, kind)
    items.foreach_get(name, out)
    return out.reshape(-1, wide) if wide > 1 else out


def points(mesh): return read(mesh.vertices, 'co', wide=3).astype(float)


def triangles(mesh):
    mesh.calc_loop_triangles()
    return read(mesh.loop_triangles, 'vertices', np.int32, 3).astype(np.int64)


def write(mesh, P):
    mesh.vertices.foreach_set('co', np.asarray(P, np.float32).ravel())
    mesh.update()


def mesh_from(name, V, faces, uv=None):
    """A new object from arrays. uv: one place for each vertex, or one for each face corner."""
    mesh = bpy.data.meshes.new(name)
    faces = np.asarray(faces)
    n, k = faces.shape
    mesh.vertices.add(len(V)); mesh.loops.add(n * k); mesh.polygons.add(n)
    mesh.vertices.foreach_set('co', np.asarray(V, np.float32).ravel())
    mesh.loops.foreach_set('vertex_index', faces.ravel().astype(np.int32))
    mesh.polygons.foreach_set('loop_start', np.arange(0, n * k, k, dtype=np.int32))
    if uv is not None:
        uv = np.asarray(uv, np.float32)
        corner = uv[faces.ravel()] if uv.shape[0] == len(V) and uv.ndim == 2 else uv.reshape(-1, 2)
        mesh.uv_layers.new(name='UVMap').uv.foreach_set('vector', corner.ravel())
    mesh.update(calc_edges=True); mesh.validate()
    mesh.shade_smooth()
    ob = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def nearest(tree, P): return np.array([tree.find(p)[1] for p in P], np.int64)


def tree_of(V):
    tree = KDTree(len(V))
    for i, p in enumerate(V): tree.insert(p, i)
    tree.balance()
    return tree


def set_keys(ob, basis, keys, keep=()):
    """The mesh's shape keys as arrays. keys: {name: (which vertices, how they move)}. `keep` names prefixes that stay."""
    mesh = ob.data
    kept = {}
    if mesh.shape_keys:
        was = read(mesh.shape_keys.key_blocks[0].points, 'co', wide=3)
        if keep: kept = {k.name: read(k.points, 'co', wide=3) - was for k in mesh.shape_keys.key_blocks[1:] if k.name.startswith(keep)}
        ob.shape_key_clear()
    write(mesh, basis)
    basis = np.asarray(basis, np.float32)
    if not kept and not keys: return
    ob.shape_key_add(name='Basis', from_mix=False)
    for name, move in list(kept.items()) + list(keys.items()):
        key = ob.shape_key_add(name=name, from_mix=False)
        co = basis.copy()
        if isinstance(move, tuple): co[move[0]] += move[1]
        else: co += move
        key.points.foreach_set('co', co.ravel())
        key.value, key.slider_min, key.slider_max = 0, -10 if name.startswith('sway') else 0, 10 if name.startswith(('sway', 'pose_')) else 2


def key_moves(ob, prefixes):
    blocks = ob.data.shape_keys.key_blocks if ob.data.shape_keys else []
    if not blocks: return {}
    base = read(blocks[0].points, 'co', wide=3).astype(float)
    return {k.name: read(k.points, 'co', wide=3) - base for k in blocks[1:] if k.name.startswith(prefixes)}


def through(C, T, S, N, free, least=0.0):
    """Where skin S comes through cloth (C, T, wound to face out), or nearer under it than `least`: (which skin, which triangle,
    how far out, [(place on the cloth, its normal)]). Skin counts when it faces the way the cloth does."""
    tree = BVHTree.FromPolygons([Vector(p) for p in C], T.tolist())
    which, face, out, at = [], [], [], []
    _, one = np.unique(np.round(C * 1e5), axis=0, return_inverse=True)
    sides = np.sort(one.ravel()[np.concatenate([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]])], 1)
    _, back, count = np.unique(sides, axis=0, return_inverse=True, return_counts=True)
    edge = (count[back.ravel()] == 1).reshape(3, -1).T  # which sides of each triangle end the cloth

    def beside(q, f):
        """Whether the nearest cloth is its hem or its collar's edge. Skin there goes on past the cloth and is not through it."""
        for k in np.flatnonzero(edge[f]):
            a, b = C[T[f, k]], C[T[f, (k + 1) % 3]]
            t = np.clip((q - a) @ (b - a) / max((b - a) @ (b - a), 1e-12), 0, 1)
            if np.linalg.norm(a + t * (b - a) - q) < 5e-4: return True
        return False
    for i in np.flatnonzero(free & (S > C.min(0) - .02).all(1) & (S < C.max(0) + .02).all(1)):
        q, m, f, far = tree.find_nearest(S[i], .03)
        if q is None or m.dot(Vector(N[i])) < .3: continue
        deep = (Vector(S[i]) - q).dot(m)
        # At the cloth's edge the nearest place lies to the side, and skin there is only beside the cloth.
        if deep > -least and (far < least or deep > .8 * far) and abs(deep) > .5 * far and (deep > 1e-5 or least) and not beside(np.array(q), f): which.append(i); face.append(f); out.append(deep); at.append((np.array(q), np.array(m)))
    return np.array(which, int), np.array(face, int), np.array(out, float), at


def read_weights(ob, most=4):
    """(joint index into the names, weight), four for each vertex, and the names."""
    names = [g.name for g in ob.vertex_groups]
    idx, val = np.zeros((len(ob.data.vertices), most), np.int32), np.zeros((len(ob.data.vertices), most))
    for v in ob.data.vertices:
        for k, g in enumerate(sorted(v.groups, key=lambda g: -g.weight)[:most]): idx[v.index, k], val[v.index, k] = g.group, g.weight
    return names, idx, val / np.maximum(val.sum(1, keepdims=True), 1e-9)


def write_weights(ob, weights, only=None):
    """weights: {joint: (V,)}. With `only`, the other vertices keep theirs."""
    if only is None:
        ob.vertex_groups.clear()
        where = np.arange(len(ob.data.vertices))
    else:
        where = np.flatnonzero(only)
        for g in ob.vertex_groups: g.remove(where.tolist())
    for name, w in weights.items():
        at = where[w[where] > 1e-3]
        if not len(at): continue
        g = ob.vertex_groups.get(name) or ob.vertex_groups.new(name=name)
        level = np.round(w[at] * 255).astype(int)  # vertices of one weight go in together
        for v in np.unique(level): g.add(at[level == v].tolist(), v / 255, 'REPLACE')


def armature(ob, rig):
    ob.parent = rig
    if not any(m.type == 'ARMATURE' for m in ob.modifiers):
        m = ob.modifiers.new('Armature', 'ARMATURE'); m.object = rig
        ob.modifiers.move(len(ob.modifiers) - 1, 0)


def islands(mesh):
    """One number for each vertex, the same for all that edges join."""
    e = read(mesh.edges, 'vertices', np.int32, 2)
    own = np.arange(len(mesh.vertices))
    while True:
        low = np.minimum(own[e[:, 0]], own[e[:, 1]])
        new = own.copy()
        np.minimum.at(new, e[:, 0], low); np.minimum.at(new, e[:, 1], low)
        new = new[new]
        if (new == own).all(): return own
        own = new


# ---- images and materials ------------------------------------------------------------------------------------------

def pixels(image):
    """(height, width, 4), as the file stores them. Row 0 is the bottom."""
    w, h = image.size
    out = np.empty(w * h * 4, np.float32)
    image.pixels.foreach_get(out)
    return out.reshape(h, w, 4)


def picture(name, data, srgb=True, alpha=False):
    """An image block from an array in the file's own encoding."""
    h, w = data.shape[:2]
    old = bpy.data.images.get(name)
    if old and tuple(old.size) != (w, h): bpy.data.images.remove(old); old = None
    image = old or bpy.data.images.new(name, w, h, alpha=alpha)
    image.colorspace_settings.name = 'sRGB' if srgb else 'Non-Color'
    rgba = np.ones((h, w, 4), np.float32)
    rgba[..., :data.shape[2]] = data
    image.pixels.foreach_set(rgba.ravel())
    image.update(); image.pack()
    return image


def shrink(data, size):
    k = data.shape[0] // size
    return data if k <= 1 else data.reshape(size, k, size, k, -1).mean((1, 3))


def stretch(data, size):
    k = size // data.shape[0]
    return data if k <= 1 else data.repeat(k, 0).repeat(k, 1)


def principled(material): return next((n for n in material.node_tree.nodes if n.type == 'BSDF_PRINCIPLED'), None)


def source_of(socket):
    """The image a socket reads, through whatever stands between."""
    seen, todo = set(), [l.from_node for l in socket.links]
    while todo:
        n = todo.pop(0)
        if n.name in seen: continue
        seen.add(n.name)
        if n.type == 'TEX_IMAGE' and n.image: return n
        todo += [l.from_node for i in n.inputs for l in i.links]
    return None


def new_material(name, **values):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    tree = m.node_tree
    if tree is None: m.use_nodes = True; tree = m.node_tree
    tree.nodes.clear()
    shade, out = tree.nodes.new('ShaderNodeBsdfPrincipled'), tree.nodes.new('ShaderNodeOutputMaterial')
    tree.links.new(shade.outputs[0], out.inputs[0])
    for k, v in values.items(): shade.inputs[k.replace('_', ' ')].default_value = v
    return m


def cards_material(name, image, rough=.55):
    """Hair: the picture's alpha reaches the shader as it is, so a file says BLEND and never MASK."""
    m = new_material(name, Roughness=rough, Specular_IOR_Level=.16)
    tree, shade = m.node_tree, principled(m)
    tex = tree.nodes.new('ShaderNodeTexImage'); tex.image = image
    tree.links.new(tex.outputs['Color'], shade.inputs['Base Color']); tree.links.new(tex.outputs['Alpha'], shade.inputs['Alpha'])
    m.surface_render_method = 'BLENDED'
    m.use_backface_culling = False
    return m


# ---- the character -------------------------------------------------------------------------------------------------

def rigs(): return [o for o in bpy.context.scene.objects if o.type == 'ARMATURE' and 'rossa_dna' in o]


def find(name=None):
    """The character the command is about: the one named, the active one, or the only one."""
    found = rigs()
    if name:
        for r in found:
            if name in (r.name, json.loads(r['rossa_dna'])['name']): return Character(r)
        raise ValueError('no character named "%s" is in this file. It has %s' % (name, ', '.join('"%s"' % r.name for r in found) or 'none. character.fromSpec makes one'))
    active = bpy.context.view_layer.objects.active
    while active:
        if active in found: return Character(active)
        active = active.parent
    if len(found) == 1: return Character(found[0])
    raise ValueError('this file has no character. character.fromSpec makes one' if not found else 'this file has %d characters. Name one: %s' % (len(found), ', '.join(r.name for r in found)))


def base_file(archetype, path=None):
    name, folder = BASES[archetype]
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__))) if '__file__' in globals() else ''
    for p in (path, os.path.join(os.environ.get('ROSSA_CHARACTER_BASES', ''), name), '/work/' + name, '/rossa/' + name, os.path.join(here, folder, name)):
        if p and os.path.isfile(p): return p
    raise ValueError('the base "%s" needs %s. Add that file to the open editor, or give its path as `base`' % (archetype, name))


def load(dna, base=None):
    """Brings a base in and makes it a character: one rig, one jaw, a tongue with bones, and no pack hair."""
    path = base_file(dna['archetype'], base)
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=path)
    new = [o for o in bpy.data.objects if o not in before]
    rig = next((o for o in new if o.type == 'ARMATURE'), None)
    if rig is None: raise ValueError('%s has no skeleton' % path)
    for o in new:
        if o.type != 'MESH' or o.parent != rig: 
            if o is not rig: bpy.data.objects.remove(o)
            continue
        low = o.name.lower()
        o['rossa_role'] = next((r for part, r in ROLES if part in low), 'face' if o.data.shape_keys and len(o.data.shape_keys.key_blocks) > 40 else 'body')
        if o['rossa_role'] == 'hair': bpy.data.objects.remove(o); continue
        if o.animation_data: o.animation_data_clear()
    rig.animation_data_clear()
    rig['rossa_dna'] = D.dumps(dna)
    rig['rossa_character'] = 1
    rig['rossa_base'] = dna['archetype']
    rig.name = dna['name']
    char = Character(rig)
    char.prepare()
    return char


class Character:
    def __init__(self, rig):
        self.rig, self.dna = rig, json.loads(rig['rossa_dna'])
        self.archetype = rig.get('rossa_base', self.dna['archetype'])
        self.human = _human() if self.archetype == 'rossa-human-base' else None
        self._built = None

    # -- parts

    def parts(self, *roles): return [o for o in self.rig.children if o.type == 'MESH' and o.get('rossa_role') in roles]

    @property
    def face(self): return (self.parts('face') or [None])[0]

    @property
    def body(self): return (self.parts('body') or self.parts('face'))[0]

    def prepare(self):
        """What is done once, on the base as it came: which model vertex each vertex is, and the rest of every part."""
        for o in self.rig.children:
            P = points(o.data)
            if o is self.face and self.body is not o: P = self._close_neck(P)
            o.data.attributes.new('rossa_rest', 'FLOAT_VECTOR', 'POINT').data.foreach_set('vector', P.astype(np.float32).ravel())
        if self.human:
            P = points(self.face.data)
            at = nearest(tree_of(self.human.V), P)
            far = np.linalg.norm(self.human.V[at] - P, axis=1).max()
            if far > .002: raise ValueError('this file is not the base the model was made from: a vertex is %.1f mm away' % (far * 1000))
            self.face.data.attributes.new('rossa_vertex', 'INT', 'POINT').data.foreach_set('value', at.astype(np.int32))
        J = {b.name: list(b.head_local) + list(b.tail_local) for b in self.rig.data.bones}
        self.rig['rossa_joints'] = json.dumps(J)
        mouth = self.parts('tongue')
        if mouth and 'tongue_01' not in J: self._tongue(mouth[0], J)

    def _close_neck(self, P):
        """The stylized base's head ends up to 18 mm off its body. Its lower edge goes on to the body's skin, and the neck above follows."""
        T = triangles(self.face.data)
        one = np.unique(np.round(P * 1e5), axis=0, return_inverse=True)[1].ravel()
        edges = np.sort(np.concatenate([one[T[:, p]] for p in ([0, 1], [1, 2], [2, 0])]), 1)
        edge, count = np.unique(edges, axis=0, return_counts=True)
        low = P[:, 2] < np.percentile(P[:, 2], 12)
        rim = np.flatnonzero(np.isin(one, edge[count == 1]) & low)
        if not len(rim): return P
        body = BVHTree.FromPolygons(points(self.body.data).tolist(), triangles(self.body.data).tolist())
        move = np.zeros((len(rim), 3))
        for i, v in enumerate(rim):
            q, n, _, far = body.find_nearest(P[v])
            if far < .03: move[i] = np.array(q - n * .0008) - P[v]
        near = np.flatnonzero(low)
        d = np.linalg.norm(P[near][:, None] - P[rim][None], axis=2)
        first = d.argmin(1)
        out = P.copy()
        out[near] += move[first] * np.exp(-(d.min(1) / .012) ** 2)[:, None]
        return out

    def _tongue(self, tongue, J):
        """Four joints from the root of the tongue to its tip, under the jaw."""
        P = points(tongue.data)
        back, tip = P[:, 1].max(), P[:, 1].min()
        ys = back + (tip - back) * np.array([.18, .42, .64, .84, 1.0])
        line = []
        for y in ys:
            near = P[np.abs(P[:, 1] - y) < (back - tip) * .09]
            line.append([0, y, float(np.median(near[:, 2]))])
        line = np.array(line)
        self._edit(lambda bones: [self._bone(bones, n, line[i], line[i + 1], 'jaw' if i == 0 else TONGUE[i - 1]) for i, n in enumerate(TONGUE)])
        J.update({n: [*map(float, line[i]), *map(float, line[i + 1])] for i, n in enumerate(TONGUE)})
        self.rig['rossa_joints'] = json.dumps(J)
        t = np.interp(-P[:, 1], -ys[:4], np.arange(4))
        weights = {n: np.clip(1 - np.abs(t - i), 0, 1) for i, n in enumerate(TONGUE)}
        root = np.clip((P[:, 1] - ys[0]) / max(back - ys[0], 1e-6), 0, 1)
        weights['tongue_01'] = weights['tongue_01'] * (1 - root); weights['jaw'] = root
        write_weights(tongue, weights)

    @staticmethod
    def _bone(bones, name, head, tail, parent):
        b = bones.new(name); b.head, b.tail, b.parent, b.use_connect, b.use_deform = Vector(head), Vector(tail), bones[parent], False, True

    def _edit(self, change):
        view = bpy.context.view_layer
        was = view.objects.active
        hidden = self.rig.hide_get(); self.rig.hide_set(False)
        if bpy.context.mode != 'OBJECT': bpy.ops.object.mode_set(mode='OBJECT')
        view.objects.active = self.rig
        bpy.ops.object.mode_set(mode='EDIT')
        try: change(self.rig.data.edit_bones)
        finally:
            bpy.ops.object.mode_set(mode='OBJECT'); self.rig.hide_set(hidden); view.objects.active = was

    # -- identity

    def solve(self):
        """(solved, face rig, skeleton) for the DNA as it stands."""
        key = D.dumps(self.dna)
        if self._built and self._built[0] == key: return self._built[1:]
        J = json.loads(self.rig['rossa_joints'])
        if self.human:
            solved = solver.solve(self.dna, self.human)
            rig, s = facerig.from_human(self.human, solved)
        else:
            rest = {n: np.array(p[:3]) for n, p in J.items()}
            face, body = self.face, self.body
            F = self._rest(face)
            shapes = {n: (lambda at, m: (at, m[at]))(np.flatnonzero(np.linalg.norm(m, axis=1) > 1e-6), m) for n, m in key_moves(face, ('',)).items() if not n.startswith(('combo', 'lipZip', 'rossa', 'pose'))}
            plain = {n: v for n, v in self._arkit(face).items()} or shapes
            radius = float(np.ptp(self._rest(self.parts('eye_l')[0])[:, 2])) / 2 if self.parts('eye_l') else .0121
            first = facerig.FaceRig(F, rest, plain, radius)
            B = self._rest(body)
            names, idx, val = read_weights(body)
            fnames, fidx, fval = read_weights(face)
            V = np.concatenate([B, F]) if body is not face else F
            T = np.concatenate([triangles(body.data), triangles(face.data) + len(B)]) if body is not face else triangles(face.data)
            weights = {}
            for at, ns, ix, vx in ((0, names, idx, val), (len(B), fnames, fidx, fval)) if body is not face else ((0, fnames, fidx, fval),):
                for k in range(4):
                    for j in np.unique(ix[:, k]):
                        on = np.flatnonzero(ix[:, k] == j)
                        weights.setdefault(ns[j], np.zeros(len(V)))[on + at] += vx[on, k]
            marks = solver.carry_marks(_human(), F, rest, first.stomion)
            if 'cheekPuff' not in plain or not len(plain['cheekPuff'][0]): plain = {**plain, 'cheekPuff': facerig.puff(F, triangles(face.data), marks, first.size)}
            marks = {n: i + (len(B) if body is not face else 0) for n, i in marks.items()}
            solved = solver.solve_warped(solver.Body(V, T, rest, weights, marks), rest, self.dna)
            joints = {n: solver.place(p[None], solved)[0] for n, p in rest.items()}
            rig = facerig.FaceRig(solver.place(F, solved), joints, plain, radius * facerig.eye_size(solved))
            order = [b.name for b in self.rig.data.bones if not b.name.startswith('tongue')]
            s = K.Skeleton(order, [order.index(b.parent.name) if b.parent else -1 for b in (self.rig.data.bones[n] for n in order)], [joints[n] for n in order])
        self._clear_teeth(rig, solved)
        self._built = key, solved, rig, s
        return solved, rig, s

    def _rest(self, ob): return read(ob.data.attributes['rossa_rest'].data, 'vector', wide=3).astype(float)

    def _arkit(self, face):
        """The face's own 52 shapes, kept as they came because the jaw's shape is replaced by a bone."""
        if 'rossa_jawopen' in face.data.attributes:
            m = read(face.data.attributes['rossa_jawopen'].data, 'vector', wide=3).astype(float)
            at = np.flatnonzero(np.linalg.norm(m, axis=1) > 1e-6)
            out = {n: (lambda i, v: (i, v[i]))(np.flatnonzero(np.linalg.norm(v, axis=1) > 1e-6), v) for n, v in key_moves(face, ('',)).items() if n[0].islower() and not n.startswith(('combo', 'lipZip', 'rossa', 'pose', 'sway', 'jawOpen'))}
            return {**out, 'jawOpen': (at, m[at])}
        return {}

    def vertex(self, ob):
        """The model vertex behind each vertex of the face."""
        if self.human: return read(ob.data.attributes['rossa_vertex'].data, 'value', np.int32).astype(np.int64)
        return np.arange(len(ob.data.vertices))

    def apply(self):
        """Puts the DNA on the meshes and the bones. Every part takes the same change of shape."""
        solved, rig, s = self.solve()
        J = json.loads(self.rig['rossa_joints'])
        at = self.vertex(self.face)
        face = self.face
        if not self.human and 'rossa_jawopen' not in face.data.attributes:
            m = key_moves(face, ('jawOpen',))['jawOpen']
            face.data.attributes.new('rossa_jawopen', 'FLOAT_VECTOR', 'POINT').data.foreach_set('vector', m.astype(np.float32).ravel())
        shapes = {}
        for n in rig.shapes:
            if n == 'jawOpen' or not len(rig.shapes[n][0]): continue  # the jaw is a bone here, and jawOpen_corrective is what its turn leaves over
            move = rig.dense(n)[at]
            on = np.flatnonzero(np.linalg.norm(move, axis=1) > 1e-6)
            shapes[n] = on, move[on].astype(np.float32)
        set_keys(face, rig.V[at], shapes)
        if self.body is not face: set_keys(self.body, solver.place(self._rest(self.body), solved), {})
        self._breath()
        self._jaw(face, rig.jaw_weight[at])
        for o in self.parts('eye_l', 'eye_r', 'upper', 'lower', 'tongue', 'brows', 'lashes'):
            role, P = o['rossa_role'], self._part(o, solved)
            keep = (SOURCE if self.human else ()) + (('tongueOut',) if role == 'tongue' else ())
            # The jaw's bone only opens. Its slide to a side is a shape, and what sits on the jaw takes the same one.
            slide = {n: (np.arange(len(P)), np.tile(rig.jaw_move(n), (len(P), 1)).astype(np.float32)) for n in ('jawLeft', 'jawRight', 'jawForward')} if role in ('lower', 'tongue') else {}
            if role in ('brows', 'lashes'): self._follow(o, P, rig)
            elif role == 'tongue' and not any(n == 'tongueOut' for n in key_moves(o, ('tongueOut',))):
                # The base's tongueOut moves nothing. The tongue itself goes out: its tip most, over the lower teeth.
                out = np.clip((P[:, 1].max() - P[:, 1]) / np.ptp(P[:, 1]), 0, 1) ** 1.5
                set_keys(o, P, {**slide, 'tongueOut': (np.arange(len(P)), (out[:, None] * np.array([0, -.026, -.003]) * rig.size).astype(np.float32))}, tuple(k for k in keep if k != 'tongueOut'))
            else: set_keys(o, P, slide, keep)
        self._bones(solved, s, J)
        self.rig['rossa_dna'] = D.dumps(self.dna)
        self.rig['rossa_report'] = json.dumps({'body': solved['report'], 'face': solved['face']})

    def _clear_teeth(self, rig, solved):
        """Once for each shape of the face, and before its keys are written."""
        if getattr(rig, 'teeth', None) is not None: return
        named = [o for o in self.parts('upper', 'lower') if 'teeth' in o.name.lower()] or self.parts('upper', 'lower')
        upper, lower = (np.concatenate([self._part(o, solved) for o in named if o['rossa_role'] == role] or [np.zeros((0, 3))]) for role in ('upper', 'lower'))
        rig.teeth = len(upper) + len(lower)
        if rig.teeth: rig.clear_teeth(self.human.tris if self.human else triangles(self.face.data), upper, lower)

    def _part(self, o, solved):
        """Where an eye, a tooth, the tongue, a brow or a lash is on this person."""
        P, role, scale = self._rest(o), o['rossa_role'], solved['scale']
        if self.human:
            moves = key_moves(o, SOURCE)
            P = P + sum((w * moves[n] for n, w in solved['weights'].items() if w and n in moves), np.zeros_like(P))
            # Longer legs and another chest lift the head as a whole, and these parts have no shape that says so.
            head = self.human.names.index('head')
            P = P + sum((w * self.human.d['ch_joint'][self.human.channels.index(n)][head] for n, w in solved['weights'].items() if w and n not in moves), np.zeros(3))
            P = P + sum((a * w(self._rest(o)) for w, a in solved['warps']), np.zeros_like(P))
            soft = [(w, a) for w, a in solved['face_warps'] if role in ('brows', 'lashes') or (role.startswith('eye') and w.scales)]
            for w, a in soft: P = P + a * w(P)
            P = P * scale
        else: P = solver.place(P, solved)
        return P

    def _bones(self, solved, s, J):
        tongue = np.array([J[n] for n in TONGUE if n in J]).reshape(-1, 3)
        if len(tongue):
            if self.human:
                jaw = s.at['jaw']
                tongue = (tongue - self.human.rest[jaw]) * solved['scale'] + s.rest[jaw]
            else: tongue = solver.place(tongue, solved)
            tongue = dict(zip([n for n in TONGUE if n in J], tongue.reshape(-1, 2, 3)))

        def move(bones):
            for b in bones: b.use_connect = False
            for b in bones:
                if b.name in s.at:
                    head, long = Vector(s.rest[s.at[b.name]]), (Vector(J[b.name][3:]) - Vector(J[b.name][:3])) * solved['scale']
                    b.head, b.tail = head, head + long
                elif len(tongue) and b.name in tongue: b.head, b.tail = (Vector(p) for p in tongue[b.name])
        self._edit(move)

    def _jaw(self, face, w):
        """The jaw bone's share of each vertex is the one the corrective was made for."""
        names, idx, val = read_weights(face)
        if 'jaw' not in names: face.vertex_groups.new(name='jaw'); names.append('jaw')
        had = (np.where(idx == names.index('jaw'), val, 0)).sum(1)
        touched = (had > 1e-3) | (w > 1e-3)
        out = {'jaw': w}
        rest = np.where(idx == names.index('jaw'), 0, val)
        total = rest.sum(1)
        for j in np.unique(idx[touched]):
            if names[j] == 'jaw': continue
            out[names[j]] = np.where(idx == j, rest, 0).sum(1) / np.maximum(total, 1e-9) * (1 - w)
        lost = (total < 1e-6) & (w < .999)
        if lost.any(): out['head'] = out.get('head', np.zeros(len(w))) + np.where(lost, 1 - w, 0)
        write_weights(face, out, touched)

    def _breath(self):
        """The chest and the belly fill: one key, its full size a quiet breath."""
        ob = self.body
        j = self.places()
        P = points(ob.data)
        size = float(P[:, 2].max()) / 1.65
        chest, belly = j['spine_04'][2], (j['spine_01'][2] + j['spine_02'][2]) / 2
        torso = np.exp(-np.maximum(np.abs(P[:, 0]) / abs(j['upperarm_l'][0]) - .8, 0) ** 2 * 60)
        front = np.clip((j['spine_03'][1] + .02 - P[:, 1]) / .08, 0, 1)
        k = (.0042 * np.exp(-((P[:, 2] - chest) / .09 / size) ** 2) + .0050 * np.exp(-((P[:, 2] - belly) / .07 / size) ** 2)) * torso * size
        move = np.stack([k * .35 * np.sign(P[:, 0]) * np.clip(np.abs(P[:, 0]) / .1, 0, 1), -k * front, .15 * k], 1)
        if not ob.data.shape_keys: ob.shape_key_add(name='Basis', from_mix=False)
        key = ob.data.shape_keys.key_blocks.get('rossa_breath') or ob.shape_key_add(name='rossa_breath', from_mix=False)
        key.slider_max = 2
        key.points.foreach_set('co', (P + move).astype(np.float32).ravel())

    def _follow(self, ob, P, rig):
        """Hair on the face goes where the skin at its root goes."""
        own = islands(ob.data)
        faces = np.flatnonzero(rig.V[:, 2] > rig.joints['jaw'][2] - .12)
        tree = tree_of(rig.V[faces])
        hit = [tree.find(p) for p in P]
        far = np.array([h[2] for h in hit]); near = faces[np.array([h[1] for h in hit])]
        order = np.lexsort((far, own))
        first = order[np.r_[True, own[order][1:] != own[order][:-1]]]  # the vertex of each card that is nearest the skin
        root = np.zeros(len(P), np.int64); root[own[first]] = near[first]
        root = root[own]
        shapes = {}
        for n in rig.shapes:
            move = rig.dense(n)[root]
            on = np.flatnonzero(np.linalg.norm(move, axis=1) > 2e-5)
            if len(on) and n != 'jawOpen': shapes[n] = on, move[on].astype(np.float32)
        set_keys(ob, P, shapes, SOURCE if self.human else ())
        w = rig.jaw_weight[root]
        write_weights(ob, {'head': 1 - w, 'jaw': w})

    def places(self):
        _, _, s = self.solve()
        return dict(zip(s.names, s.rest))

    def stand(self):
        _, rig, _ = self.solve()
        return {'rig': self.rig, 'joints': rig.joints, 'stomion': rig.stomion, 'size': rig.size, 'height': float(np.ptp(self.skin()[0][:, 2]))}

    def skin(self):
        """(V, N, tris) of the whole skin in its rest shape, in the model's order for the photoreal base."""
        _, rig, _ = self.solve()
        if self.human: V, T = rig.V, self.human.tris
        elif self.body is self.face: V, T = rig.V, triangles(self.face.data)
        else:
            B = points(self.body.data)
            V, T = np.concatenate([B, rig.V]), np.concatenate([triangles(self.body.data), triangles(self.face.data) + len(B)])
        return V, garment.normals(V, T), T

    def skin_weights(self):
        """{joint: (V,)} in the order of `skin`."""
        out = {}
        if self.human:
            out = self.human.weights()
            _, rig, _ = self.solve()
            rest = 1 - out.get('jaw', 0)
            for n in out: out[n] = out[n] / np.maximum(rest, 1e-6) * (1 - rig.jaw_weight)
            out['jaw'] = rig.jaw_weight
            return out
        at, total = 0, sum(len(o.data.vertices) for o in {self.body, self.face})
        for o in ([self.body, self.face] if self.body is not self.face else [self.face]):
            names, idx, val = read_weights(o)
            for k in range(4):
                for j in np.unique(idx[:, k]):
                    on = np.flatnonzero(idx[:, k] == j)
                    out.setdefault(names[j], np.zeros(total))[on + at] += val[on, k]
            at += len(o.data.vertices)
        return out

    def body_model(self):
        """The tape on the character as it stands."""
        V, _, T = self.skin()
        return solver.Body(V, T, self.places(), self.skin_weights(), like=self.human.body() if self.human else None)

    # -- looks

    def paint(self, size=None):
        """The skin's colour, marks, creases and light for this person, and the eyes."""
        solved, rig, s = self.solve()
        dna, face = self.dna, self.face
        V, N, T = self.skin()
        joints = self.places()
        tint = skin.pigment(dna)
        done = {}
        mouth = np.zeros(len(rig.V))
        line = [rig.lips[k][0] for k in rig.lips] + [rig.lips[k][1] for k in rig.lips]
        for i in line: mouth = np.maximum(mouth, np.exp(-(np.linalg.norm((rig.V - rig.V[i]) * [1, 1, 1.15], axis=1) / (.0052 * rig.size)) ** 2))
        person = '%s_%d' % (self.rig.name, int(dna['demographics']['identitySeed']))
        uvs = {}
        for ob in {self.body, face}:
            mesh = ob.data
            tris, loops = triangles(mesh), read(mesh.loop_triangles, 'loops', np.int32, 3)
            slot = read(mesh.loop_triangles, 'material_index', np.int32)
            uv = read(mesh.uv_layers[0].uv, 'vector', wide=2)[loops].astype(float)
            P = points(mesh)
            hold = None
            if ob is face:
                hold = skin.creases(rig.V, T if self.human else tris, rig)[self.vertex(face)]
                layer = mesh.attributes.get('rossa_crease') or mesh.attributes.new('rossa_crease', 'FLOAT_COLOR', 'POINT')
                layer.data.foreach_set('color', np.concatenate([hold, np.ones((len(P), 1))], 1).astype(np.float32).ravel())
            for i, m in enumerate(mesh.materials):
                shade = principled(m) if m and m.node_tree else None
                tex = source_of(shade.inputs['Base Color']) if shade else None
                on = slot == i
                if tex is None or not on.any() or 'eye' in m.name.lower(): continue
                first = bpy.data.images[m['rossa_albedo']] if 'rossa_albedo' in m else tex.image
                first.use_fake_user = True
                if not m.name.startswith(self.rig.name): m = m.copy(); m.name = '%s_skin_%02d' % (self.rig.name, i); mesh.materials[i] = m; shade, tex = principled(m), source_of(principled(m).inputs['Base Color'])
                m['rossa_albedo'] = first.name
                colour = skin.plain(skin.to_linear(pixels(first)[..., :3].astype(np.float32))) * tint.astype(np.float32)
                wide = colour.shape[0]
                if ob is face and (P[tris[on]][:, :, 2].min() > joints['neck_01'][2] - .06 or len(mesh.materials) < 4):
                    fine = min(wide, 1024)
                    spots, drawn = skin.marks(P, tris[on], uv[on], joints, dna, fine)
                    done['marks'] = drawn
                    colour = colour * stretch(spots, wide)
                    lips = mouth[self.vertex(face)]
                    tone = skin.paint_masks(P, joints, dna, lips)
                    rng = np.random.default_rng(5)
                    small = np.dstack([skin.mask(P, tris[on], uv[on], tone[:, k], 256, rng) for k in range(3)]).astype(np.float32)
                    colour = colour * skin_resize(small, wide)
                    self._skin_nodes(m, True)
                else:
                    mottle = skin._noise(np.random.default_rng([int(dna['demographics']['identitySeed']), i]), wide, 24).astype(np.float32) * .035
                    colour = colour * np.exp(-mottle[..., None] * skin.SLOPE.astype(np.float32))
                    self._skin_nodes(m, False)
                tex.image = picture('%s_albedo_%02d' % (person, i), skin.to_srgb(colour).astype(np.float32))
                uvs[m.name] = tex.image.name
        done['albedo'] = uvs
        self._eyes(person)
        self._mouth()
        return done

    def _skin_nodes(self, m, wrinkles):
        s, tree, shade = self.dna['skin'], m.node_tree, principled(m)
        weight, radius, deep = skin.SSS[s['sssProfile']]
        size = self.solve()[1].size
        shade.subsurface_method = 'BURLEY'
        for k, v in (('Subsurface Weight', weight), ('Subsurface Radius', radius), ('Subsurface Scale', deep * size), ('Coat Weight', .06 + .16 * s['oilTZone']), ('Coat Roughness', .32), ('IOR', 1.42), ('Specular IOR Level', .42)):
            if k in shade.inputs: shade.inputs[k].default_value = v
        if not wrinkles: return
        tex = source_of(shade.inputs['Base Color'])
        for n in [n for n in tree.nodes if n.name.startswith('rossa_')]: tree.nodes.remove(n)
        old = next((n for n in tree.nodes if n.type == 'NORMAL_MAP'), None)

        def node(kind, name, **inputs):
            n = tree.nodes.new(kind); n.name = n.label = name
            for k, v in inputs.items():
                socket = n.inputs[int(k[1:])]
                if hasattr(v, 'is_output'): tree.links.new(v, socket)
                else: socket.default_value = v
            return n

        def maths(op, name, a, b, c=0): 
            n = node('ShaderNodeMath', name, _0=a, _1=b, _2=c); n.operation = op
            return n.outputs[0]
        crease = node('ShaderNodeAttribute', 'rossa_crease'); crease.attribute_name = 'rossa_crease'
        part = node('ShaderNodeSeparateColor', 'rossa_part', _0=crease.outputs['Color'])
        total = None
        for i, name in enumerate(CREASES):
            value = node('ShaderNodeValue', name); value.outputs[0].default_value = 0
            here = maths('MULTIPLY', 'rossa_mul_%d' % i, value.outputs[0], part.outputs[i])
            total = here if total is None else maths('ADD', 'rossa_add_%d' % i, total, here)
        blood = node('ShaderNodeValue', 'rossa_blood_flow'); blood.outputs[0].default_value = 0
        # Creases run level on the forehead and round the eyes, so the waves go up the face.
        at = node('ShaderNodeTexCoord', 'rossa_place')
        wave = node('ShaderNodeTexWave', 'rossa_lines'); wave.bands_direction = 'Z'; wave.inputs['Scale'].default_value = 46 / size; wave.inputs['Distortion'].default_value = 5; wave.inputs['Detail'].default_value = 3; wave.inputs['Detail Scale'].default_value = 2.2
        tree.links.new(at.outputs['Object'], wave.inputs[0])
        age = skin.elastosis(self.dna)
        bump = node('ShaderNodeBump', 'rossa_bump')
        tree.links.new(wave.outputs['Fac'], bump.inputs['Height'])
        bump.inputs['Distance'].default_value = .0011 * size
        tree.links.new(maths('MULTIPLY', 'rossa_deep', total, s['wrinkleStrength'] * (.55 + .45 * age)), bump.inputs['Strength'])
        if old: tree.links.new(old.outputs['Normal'], bump.inputs['Normal'])
        tree.links.new(bump.outputs['Normal'], shade.inputs['Normal'])
        red = node('ShaderNodeMix', 'rossa_red'); red.data_type = 'RGBA'; red.blend_type = 'MULTIPLY'
        flow = maths('MULTIPLY', 'rossa_flow', blood.outputs[0], maths('ADD', 'rossa_base_flow', part.outputs[2], .25))
        tree.links.new(flow, red.inputs[0])
        tree.links.new(tex.outputs['Color'], red.inputs[6]); red.inputs[7].default_value = (1, .72, .70, 1)
        tree.links.new(red.outputs[2], shade.inputs['Base Color'])

    def _eyes(self, person):
        eyes = self.parts('eye_l', 'eye_r')
        e = self.dna['eyes']
        for ob in eyes:
            for i, m in enumerate(ob.data.materials):
                shade = principled(m) if m and m.node_tree else None
                tex = source_of(shade.inputs['Base Color']) if shade else None
                if tex is None: continue
                if not m.name.startswith(self.rig.name):
                    m = bpy.data.materials.get(self.rig.name + '_eye') or m.copy(); m.name = self.rig.name + '_eye'; ob.data.materials[i] = m
                    shade, tex = principled(m), source_of(principled(m).inputs['Base Color'])
                if self.human: tex.image = picture(person + '_iris', skin.to_srgb(skin.eye_texture(self.dna)).astype(np.float32))
                shade.inputs['Roughness'].default_value = .05; shade.inputs['Coat Weight'].default_value = e['wetMeniscus']; shade.inputs['Coat Roughness'].default_value = .02; shade.inputs['IOR'].default_value = 1.376

    def _mouth(self):
        """The inside of the mouth is dark because little light reaches it, so its surfaces say so."""
        for ob in self.parts('upper', 'lower', 'tongue') + [self.face]:
            for m in ob.data.materials:
                if not m or not m.node_tree or principled(m) is None: continue
                low, shade = m.name.lower(), principled(m)
                if 'mouth_bag' in low: shade.inputs['Base Color'].default_value = (.075, .012, .010, 1); shade.inputs['Roughness'].default_value = .42
                elif 'teeth' in low: shade.inputs['Base Color'].default_value = (.56, .50, .41, 1); shade.inputs['Subsurface Weight'].default_value = .25; shade.inputs['Subsurface Scale'].default_value = .002
                elif 'gums' in low: shade.inputs['Base Color'].default_value = (.30, .075, .065, 1); shade.inputs['Coat Weight'].default_value = .4
                elif 'oral' in low: shade.inputs['Base Color'].default_value = (.20, .048, .044, 1); shade.inputs['Coat Weight'].default_value = .4
                elif 'tongue' in low: shade.inputs['Base Color'].default_value = (.32, .085, .085, 1); shade.inputs['Coat Weight'].default_value = .4

    # -- hair

    def groom(self):
        """Grows the recipe: a painted scalp, three layers of cards, and the brows and lashes in the same colour."""
        g, seed = self.dna['groom'], int(self.dna['demographics']['identitySeed'])
        for o in self.parts('hair', 'cap', 'beard'): bpy.data.objects.remove(o)
        V, N, T = self.skin()
        joints = self.places()
        _, rig, _ = self.solve()
        out = {'cards': 0, 'layers': {}}
        image = None
        for region in (['scalp'] if g['style'] not in ('none',) else []) + ([g['beardStyle']] if g['beardStyle'] in ('goatee', 'full') else []):
            path, outs, layer = groom.grow(V, N, joints, g, seed, region)
            if not len(path): continue
            reach = min(g['lengthCm'] / 100, groom.REACH.get(g['style'], .3) * 1.6) if region == 'scalp' else .016
            P, F, uv, facing = groom.cards(path, outs, layer, seed, reach)
            order = np.argsort(np.repeat(layer, len(F) // len(path)), kind='stable')  # the base is drawn first, then what lies over it
            ob = mesh_from(self.rig.name + ('_hair' if region == 'scalp' else '_beard'), P, F[order], uv)
            ob['rossa_role'] = 'hair' if region == 'scalp' else 'beard'
            ob.data.normals_split_custom_set_from_vertices(facing.tolist())
            if image is None: image = picture('%s_strands_%d' % (self.rig.name, seed), self._srgba(groom.atlas(g, seed, 512)), alpha=True)
            ob.data.materials.append(cards_material(self.rig.name + '_hair', image))
            per = len(P) // len(path)
            root = path[:, 0]
            if region == 'scalp':
                eye = rig.joints['eye_l']
                down = solver.smooth((joints['neck_02'][2] - P[:, 2]) / (joints['neck_02'][2] - joints['spine_05'][2]))
                write_weights(ob, {'head': 1 - down * .85, 'spine_05': down * .85})
                tip = np.repeat(np.tile(np.linspace(0, 1, path.shape[1]) ** 2, len(path)), 2) * min(1, reach / .25)
                at = np.arange(len(P))
                set_keys(ob, P, {'sway_x': (at, tip[:, None] * [SWAY, 0, 0]), 'sway_y': (at, tip[:, None] * [0, SWAY, 0])})
            else:
                self._follow(ob, P, rig)
            armature(ob, self.rig)
            out['cards'] += len(path)
            out['layers'][region] = {l[0]: int((layer == k).sum()) for k, l in enumerate(groom.LAYERS)}
        if g['style'] != 'none':
            P, F, uv = groom.cap(V, N, T, joints, g)
            ob = mesh_from(self.rig.name + '_scalp', P, F, uv)
            ob['rossa_role'] = 'cap'
            ob.data.materials.append(cards_material(self.rig.name + '_scalp', picture('%s_scalp_%d' % (self.rig.name, seed), self._srgba(groom.cap_texture(g, seed, 256)), alpha=True), .6))
            write_weights(ob, {'head': np.ones(len(P))}); armature(ob, self.rig)
            out['capTriangles'] = len(F)
        dark = groom.colour(g)
        for ob in self.parts('brows', 'lashes'):
            brow = ob['rossa_role'] == 'brows'
            tex = next((source_of(principled(m).inputs[k]) for m in ob.data.materials if m and principled(m) for k in ('Alpha', 'Base Color') if source_of(principled(m).inputs[k])), None)
            if tex and brow:
                name = ob.get('rossa_picture', tex.image.name); ob['rossa_picture'] = name
                was = pixels(bpy.data.images[name]); bpy.data.images[name].use_fake_user = True
                a = np.clip(was[..., 3:4] * (.35 + .95 * g['browDensity']), 0, 1)
                shade = .6 + .8 * (was[..., :3].mean(2, keepdims=True) / max(float(was[..., :3].mean()), .05)).clip(.3, 1.4) * .5
                made = np.concatenate([skin.to_srgb(dark * .55 * shade), a], 2).astype(np.float32)
                m = cards_material(self.rig.name + '_brows', picture(self.rig.name + '_brow_cards', made, alpha=True), .6)
            else:
                m = new_material('%s_%s' % (self.rig.name, ob['rossa_role']), Base_Color=(*(dark * .25 if not brow else dark * .55), 1), Roughness=.6)
            ob.data.materials.clear(); ob.data.materials.append(m)
        out['alphaMode'] = {m.name: 'BLEND' for o in self.parts('hair', 'cap', 'brows', 'beard') for m in o.data.materials if source_of(principled(m).inputs['Alpha'])}
        return out

    @staticmethod
    def _srgba(x): return np.dstack([skin.to_srgb(x[..., :3]), x[..., 3]]).astype(np.float32)

    # -- clothes

    def _stub(self):
        """Which skin is never seen: the stylized body goes on as a stub inside the head's neck. Cloth must not find it."""
        V, _, T = self.skin()
        inside = np.zeros(len(V), bool)
        if self.human or self.body is self.face: return inside
        n = len(self.body.data.vertices)
        tree = BVHTree.FromPolygons([Vector(p) for p in V], T[(T >= n).all(1)].tolist())
        for i in np.flatnonzero(V[:n, 2] > V[n:, 2].min() - .01):
            q, m, _, _ = tree.find_nearest(V[i], .05)
            inside[i] = q is not None and (Vector(V[i]) - q).dot(m) < 0
        return inside

    def collider(self):
        V, N, T = self.skin()
        T = T[~self._stub()[T].any(1)]
        tree = BVHTree.FromPolygons([Vector(p) for p in V], T.tolist())

        def collide(P):
            q, n = np.empty((len(P), 3)), np.empty((len(P), 3))
            for i, p in enumerate(P):
                hit = tree.find_nearest(p)
                q[i], n[i] = hit[0], hit[1]
            return q, n
        return collide

    def wear(self, name, V, tris, uv, fabric):
        """A garment on the character: thickness outward, the skin's weights, sway at the hem, and the skin under it hidden."""
        for o in self.parts('garment'):
            if o.get('rossa_garment') == name: bpy.data.objects.remove(o)
        S, _, _ = self.skin()
        V = self._clear(V, tris)
        near = [self._tree(S).find_n(p, 3) for p in V]
        idx, d = np.array([[h[1] for h in row] for row in near]), np.array([[h[2] for h in row] for row in near])
        share = 1 / np.maximum(d, 1e-4); share /= share.sum(1, keepdims=True)
        joints = self.places()
        weights = {n: (w[idx] * share).sum(1) for n, w in self.skin_weights().items()}
        # A skirt hangs from the hips: below them it follows the pelvis more than either leg.
        z = V[:, 2]
        hang = solver.smooth((joints['pelvis'][2] - z) / .25) * .6
        e = np.unique(np.sort(np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]]), 1), axis=0)
        count = np.maximum(np.bincount(e.ravel(), minlength=len(V)), 1)
        for n in weights:
            w = weights[n]
            for _ in range(6): w = (w + (np.bincount(e[:, 0], w[e[:, 1]], len(V)) + np.bincount(e[:, 1], w[e[:, 0]], len(V))) / count) / 2
            weights[n] = w * (1 - hang)
        weights['pelvis'] = weights.get('pelvis', 0) + hang
        table = np.stack(list(weights.values()), 1)
        low = np.sort(table, 1)[:, -4][:, None]
        table = np.where(table >= low, table, 0); table /= table.sum(1, keepdims=True)
        # Thickness is real geometry: the inner face is the cloth as it hangs, the outer one stands off it, and a rim joins them.
        n, thick = len(V), fabric['thicknessMm'] / 1000
        solid = np.concatenate([V, V + garment.normals(V, tris) * thick])
        sides = np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]])
        where = np.tile(np.arange(len(tris)), 3), np.repeat([[0, 1], [1, 2], [2, 0]], len(tris), 0)
        _, first, count = np.unique(np.sort(sides, 1) @ [n, 1], return_index=True, return_counts=True)
        rim = first[count == 1]
        a, b = sides[rim].T
        corner = np.asarray(uv)[where[0][rim][:, None], where[1][rim]]
        faces = np.concatenate([tris[:, ::-1], tris + n, np.stack([a, b, b + n], 1), np.stack([a, b + n, a + n], 1)])
        uv = np.concatenate([np.asarray(uv)[:, ::-1], uv, corner[:, [0, 1, 1]], corner[:, [0, 1, 0]]])
        V, z = solid, np.tile(z, 2)
        ob = mesh_from('%s_%s' % (self.rig.name, name), V, faces, uv)
        ob['rossa_role'], ob['rossa_garment'], ob['rossa_inner'] = 'garment', name, n
        write_weights(ob, dict(zip(weights, np.tile(table, (2, 1)).T)))
        tip = np.clip((joints['pelvis'][2] - z) / max(joints['pelvis'][2] - z.min(), .05), 0, 1) ** 1.5
        at = np.flatnonzero(tip > 0)
        if len(at): set_keys(ob, V, {'sway_x': (at, tip[at, None] * [SWAY, 0, 0]), 'sway_y': (at, tip[at, None] * [0, SWAY, 0])})
        armature(ob, self.rig)
        looks = fabric.get('materials') or [self._cloth(name, fabric)]
        for m in looks: ob.data.materials.append(m)
        if fabric.get('slots') is not None:
            slots = np.asarray(fabric['slots'])
            ob.data.polygons.foreach_set('material_index', np.concatenate([slots, slots, slots[where[0][rim]], slots[where[0][rim]]]).astype(np.int32))
        return ob

    def _bare(self):
        """(skin at rest, its normals, which of it cloth can lie on). An arm, the neck or the head beside the cloth is not under it."""
        S, N, _ = self.skin()
        arms = sum((w for n, w in self.skin_weights().items() if n.startswith(BARE)), np.zeros(len(S)))
        return S, N, (arms < .2) & ~self._stub()

    def _clear(self, V, tris, least=.0012):
        """Between two threads the cloth is flat and the skin is round, so cloth whose every thread is clear can still be cut by
        the skin. Each triangle that the skin comes through, or nearly, moves out with its neighbours."""
        S, N, free = self._bare()
        V, collide = np.array(V, float), self.collider()
        e = np.unique(np.sort(np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]]), 1), axis=0)
        count = np.maximum(np.bincount(e.ravel(), minlength=len(V)), 1)
        for k in range(40):
            _, face, out, at = through(V, tris, S, N, free, least)
            if not len(out):  # the triangles are clear. A thread that went in on the way comes out, and then they are read again
                q, n = skin = collide(V)
                if (((V - q) * n).sum(1) > 0)[np.linalg.norm(V - q, axis=1) < .03].all(): break
                V = garment.outside(V, skin, .001)
                continue
            far, push = np.zeros(len(V)), np.zeros((len(V), 3))
            for f, d, (_, m) in zip(face, out + least + 3e-4, at):
                for i in tris[f]:
                    if d > far[i]: far[i], push[i] = d, m * d
            # The neighbours come along, and over a place that stays cut a wider piece of cloth moves.
            soft = push
            for _ in range(2 + k // 4): soft = (soft + np.stack([np.bincount(e[:, 0], soft[e[:, 1], x], len(V)) + np.bincount(e[:, 1], soft[e[:, 0], x], len(V)) for x in range(3)], 1) / count[:, None]) / 2
            V += np.where((np.linalg.norm(soft, axis=1) > far)[:, None], soft, push)
        return V

    def _cloth(self, name, fabric):
        m = new_material('%s_%s' % (self.rig.name, name), Base_Color=(*fabric['color'], 1), Roughness=fabric.get('roughness', .8), Sheen_Weight=.35, Sheen_Roughness=.4)
        tree, shade = m.node_tree, principled(m)
        uv, wave = tree.nodes.new('ShaderNodeTexCoord'), tree.nodes.new('ShaderNodeTexNoise')
        bump = tree.nodes.new('ShaderNodeBump')
        wave.inputs['Scale'].default_value = 900; bump.inputs['Strength'].default_value = .12; bump.inputs['Distance'].default_value = .0004
        tree.links.new(uv.outputs['Object'], wave.inputs['Vector']); tree.links.new(wave.outputs[0], bump.inputs['Height']); tree.links.new(bump.outputs[0], shade.inputs['Normal'])
        return m

    def _tree(self, V):
        if getattr(self, '_kd', None) is None or self._kd[0] is not V: self._kd = V, tree_of(V)
        return self._kd[1]

    def cover(self):
        """Hides the skin that cloth covers on every side, so that no pose can push it through."""
        ob = self.body
        P, N = points(ob.data), np.array([v.normal for v in ob.data.vertices])
        arms, legs = self._share(ob, solver.ARMS + ('head', 'neck', 'jaw', 'eye_')), self._share(ob, ('thigh', 'calf', 'pelvis'))
        # A skirt stands far off the leg, and cloth elsewhere lies close. Hands and the head are never under cloth.
        far = np.where(legs > .5, .25, .05)
        under = arms > .3
        bare_ = under.copy()
        for g in self.parts('garment'):
            tree = BVHTree.FromPolygons([Vector(p) for p in points(g.data)], triangles(g.data).tolist())
            for i in np.flatnonzero(~under):
                hit = tree.ray_cast(Vector(P[i] + N[i] * 1e-4), Vector(N[i]), far[i])
                under[i] = hit[0] is not None
        under &= ~bare_
        e = read(ob.data.edges, 'vertices', np.int32, 2)
        for _ in range(2):  # a margin of skin stays under every edge of the cloth
            bare = ~under
            under[e[bare[e[:, 0]], 1]] = False; under[e[bare[e[:, 1]], 0]] = False
        old = ob.vertex_groups.get('rossa_covered')
        if old: ob.vertex_groups.remove(old)
        keys = ob.data.shape_keys.key_blocks if ob.data.shape_keys else {}
        if 'rossa_covered' in keys: ob.shape_key_remove(keys['rossa_covered'])
        if under.any():
            ob.vertex_groups.new(name='rossa_covered').add(np.flatnonzero(under).tolist(), 1, 'REPLACE')
            # A Mask modifier costs 42 ms a frame in the editor and a shape costs almost none, so covered skin draws in toward its
            # bone. A file leaves it out altogether: export.py deletes the group.
            J, deep = self.places(), under.astype(float)
            count = np.maximum(np.bincount(e.ravel(), minlength=len(P)), 1)
            for _ in range(4): deep = np.minimum(deep, (np.bincount(e[:, 0], deep[e[:, 1]], len(P)) + np.bincount(e[:, 1], deep[e[:, 0]], len(P))) / count)
            best, to = np.full(len(P), np.inf), P.copy()
            for a, b in [('pelvis', 'spine_03'), ('spine_03', 'neck_01')] + [(a + s, b + s) for s in ('_l', '_r') for a, b in (('thigh', 'calf'), ('calf', 'foot'))]:
                a, b = J[a], J[b]
                t = np.clip((P - a) @ (b - a) / ((b - a) @ (b - a)), 0, 1)
                q = a + t[:, None] * (b - a)
                d = np.linalg.norm(P - q, axis=1) + np.where(a[0] * P[:, 0] < -1e-4, .3, 0)  # not toward the other leg
                near = d < best
                best[near], to[near] = d[near], q[near]
            if not ob.data.shape_keys: ob.shape_key_add(name='Basis', from_mix=False)
            key = ob.shape_key_add(name='rossa_covered', from_mix=False)
            key.points.foreach_set('co', (P + (to - P) * (.45 * deep)[:, None]).astype(np.float32).ravel())
            key.value = 1
        return int(under.sum())

    def _share(self, ob, starts):
        names, idx, val = read_weights(ob)
        mine = np.array([n.startswith(starts) for n in names] or [False])
        return (val * mine[idx]).sum(1)

    def ease(self, ob, frames):
        """Widens a garment where a pose of the performance pushes skin through it, so that one shape serves them all."""
        n, inner = len(ob.data.vertices), ob['rossa_inner']
        names, idx, val = read_weights(ob)
        bones = [self.rig.pose.bones.get(x) for x in names]
        own = {g.index for g in self.body.vertex_groups if g.name.startswith(BARE)}
        seen = ~self._stub()[:len(self.body.data.vertices)]
        scene, was, widest = bpy.context.scene, bpy.context.scene.frame_current, 0.0

        def shift(rest):
            move = np.concatenate([rest, rest]).astype(np.float32)
            for x in ob.data.shape_keys.key_blocks if ob.data.shape_keys else []: x.points.foreach_set('co', (read(x.points, 'co', wide=3) + move).ravel())
            write(ob.data, points(ob.data) + move)
        for turn in range(5):  # what moves away from one place can go in at another, so the poses and the rest are read again
            moved = False
            for f in frames:
                scene.frame_set(int(f))
                for _ in range(3):
                    deps = bpy.context.evaluated_depsgraph_get()
                    a, b = (x.evaluated_get(deps).to_mesh() for x in (ob, self.body))
                    C, S, T, N = points(a), points(b), triangles(a), read(b.vertices, 'normal', wide=3).astype(float)
                    free = seen & np.array([sum(g.weight for g in v.groups if g.group in own) < .2 for v in b.vertices])
                    for x in (ob, self.body): x.evaluated_get(deps).to_mesh_clear()
                    T = T[(T < inner).all(1)][:, ::-1]
                    _, _, deep, at = through(C, T, S, N, free)
                    out = [(*q, *(m * (d + .003 * (1 + turn)))) for (q, m), d in zip(at, deep)]
                    if not len(deep) or deep.max() < 3e-4: break
                    moved = True
                    out = np.array(out)
                    d = np.linalg.norm(C[:inner, None] - out[None, :, :3], axis=2)
                    k = np.argmin(d, 1)
                    push = out[k, 3:] * np.exp(-(d[np.arange(inner), k] / .035) ** 2)[:, None] * 1.15
                    widest = max(widest, float(np.linalg.norm(push, axis=1).max()))
                    turns = np.array([np.eye(3) if x is None else np.array((x.matrix @ x.bone.matrix_local.inverted()).to_3x3()) for x in bones])
                    R = (turns[idx[:inner]] * val[:inner, :, None, None]).sum(1)
                    shift(np.einsum('nji,nj->ni', R, push))
            V, T = points(ob.data)[:inner], triangles(ob.data)
            if not moved: break
            if self.poke(ob): shift(self._clear(V, T[(T < inner).all(1)][:, ::-1]) - V)
        scene.frame_set(was)
        return round(widest * 1000, 2)

    def poke(self, ob, posed=False):
        """How far the cloth's inner face is inside the skin at its worst, in mm. 0 is clean. Posed reads the current frame."""
        if not posed:
            inner = ob.get('rossa_inner', len(ob.data.vertices))
            P, T = points(ob.data), triangles(ob.data)
            q, n = self.collider()(P[:inner])
            deep = ((P[:inner] - q) * n).sum(1)
            # Across a gap such as the one between the legs the nearest skin can face away. Only what is near can be inside.
            cloth = float(-deep[np.linalg.norm(P[:inner] - q, axis=1) < .03].min(initial=0))
            T = T[(T < inner).all(1)]
            return round(max(0.0, cloth, through(P, T[:, ::-1] if len(P) > inner else T, *self._bare())[2].max(initial=0)) * 1000, 3)
        deps = bpy.context.evaluated_depsgraph_get()
        a, b = (x.evaluated_get(deps).to_mesh() for x in (ob, self.body))
        # In a pose, what counts is skin that can be seen on the outer side of the cloth while it faces the same way as the cloth.
        # An arm that hangs beside the cloth is not under it, so arms are not counted.
        C, S, T = points(a), points(b), triangles(a)
        own = {g.index for g in self.body.vertex_groups if g.name.startswith(BARE)}
        arms = np.array([sum(g.weight for g in v.groups if g.group in own) for v in b.vertices])
        inner = ob.get('rossa_inner', len(C))
        T = T[(T < inner).all(1)][:, ::-1]
        worst = through(C, T, S, read(b.vertices, 'normal', wide=3).astype(float), (arms < .2) & ~self._stub()[:len(S)])[2].max(initial=0)
        for x in (ob, self.body): x.evaluated_get(deps).to_mesh_clear()
        return round(float(worst) * 1000, 3)

    # -- keyframes

    def clip(self, **how):
        _, rig, s = self.solve()
        return performance.direct(self.dna, rig, s, human=self.human, **how)

    def bake(self, clip, start=1):
        """The clip as plain keyframes in one Action: bones, shape keys and shader values. Nothing runs in Python at render time."""
        _, rig, s = self.solve()
        frames = np.arange(clip.frames) + start
        self.unbake()
        self._pose_keys(clip)
        act = bpy.data.actions.new(self.rig.name + '_performance')
        act['rossa'] = True
        made = [0]

        def slot(block, kind):
            data = block.animation_data_create()
            data.action = act
            data.action_slot = act.slots.new(kind, block.name[:60])

        def keys(block, path, values, index=0):
            curve = act.fcurve_ensure_for_datablock(block, path, index=index)
            values = np.asarray(values, float)
            at = np.arange(len(values))
            if np.ptp(values) < 1e-7: at = at[:1]
            else:  # a key that lies on the line between its neighbours says nothing
                flat = np.r_[False, np.abs(values[1:-1] * 2 - values[:-2] - values[2:]) < 1e-7, False]
                at = at[~flat]
            co = np.stack([frames[at], values[at]], 1).astype(np.float32)
            curve.keyframe_points.clear(); curve.keyframe_points.add(len(at))
            curve.keyframe_points.foreach_set('co', co.ravel())
            curve.keyframe_points.foreach_set('interpolation', np.full(len(at), 1, np.int32))
            curve.update()
            made[0] += len(at)
        slot(self.rig, 'OBJECT')
        for name, q in clip.joints.items():
            bone = self.rig.pose.bones.get(name)
            if bone is None: continue
            bone.rotation_mode = 'QUATERNION'
            R = K.from_matrix(np.array(bone.bone.matrix_local.to_3x3())[None])[0]
            B = K.steady(K.mul(K.mul(K.inv(R), np.broadcast_to(q, (clip.frames, 4))), R))
            for i in range(4): keys(self.rig, 'pose.bones["%s"].rotation_quaternion' % name, B[:, i], i)
            move = clip.root if name == 'pelvis' else clip.jaw_slide if name == 'jaw' else None
            if move is not None:
                local = K.turn(K.inv(R), np.asarray(move))
                for i in range(3): keys(self.rig, 'pose.bones["%s"].location' % name, local[:, i], i)
        curves = dict(clip.shapes)
        curves['jawOpen_corrective'] = clip.jaw
        curves.update({'pose_' + n: v for n, (_, v) in clip.pose_shapes.items()})
        for ob in self.rig.children:
            block = ob.data.shape_keys if ob.type == 'MESH' else None
            if not block: continue
            role = ob.get('rossa_role')
            own = {n: v for n, v in curves.items() if n in block.key_blocks}
            lag = clip.sway.get('cloth' if role == 'garment' else 'hair' if role == 'hair' else '')
            if lag: own.update({'sway_' + k: v / SWAY for k, v in lag.items() if 'sway_' + k in block.key_blocks})
            if not own: continue
            slot(block, 'KEY')
            for n, v in own.items(): keys(block, 'key_blocks["%s"].value' % n, v)
        for m in self.face.data.materials:
            if m and m.node_tree and 'rossa_blood_flow' in m.node_tree.nodes:
                slot(m.node_tree, 'NODETREE')
                for n, v in clip.skin.items(): keys(m.node_tree, 'nodes["%s"].outputs[0].default_value' % n, v)
        scene = bpy.context.scene
        scene.render.fps, scene.render.fps_base, scene.frame_start, scene.frame_end = int(round(clip.fps)), 1.0, start, start + clip.frames - 1
        self.rig['rossa_performance'] = json.dumps({'fps': clip.fps, 'frames': clip.frames, 'start': start, 'events': clip.events, 'keys': made[0]})
        scene.frame_set(start)
        return {'action': act.name, 'frames': clip.frames, 'keyframes': made[0], 'channels': len(read_curves(act))}

    def _pose_keys(self, clip):
        """The pose shapes this clip needs, on the body."""
        face = self.face
        if face.data.shape_keys:
            for k in [k for k in face.data.shape_keys.key_blocks if k.name.startswith('pose_')]: face.shape_key_remove(k)
        if not clip.pose_shapes: return
        at, scale = self.vertex(face), self.solve()[0]['scale']
        base = points(face.data)
        for n, (i, _) in clip.pose_shapes.items():
            idx, move = self.human.sparse('co', i)
            dense = np.zeros((len(self.human.V), 3)); dense[idx] = move * scale
            key = face.shape_key_add(name='pose_' + n, from_mix=False)
            key.slider_min, key.slider_max = -10, 10
            key.points.foreach_set('co', (base + dense[at]).astype(np.float32).ravel())

    def unbake(self):
        blocks = [self.rig] + [o.data.shape_keys for o in self.rig.children if o.type == 'MESH' and o.data.shape_keys] + [m.node_tree for m in self.face.data.materials if m and m.node_tree]
        acts = set()
        for b in blocks:
            if b.animation_data:
                if b.animation_data.action: acts.add(b.animation_data.action)
                b.animation_data_clear()
        for a in acts:
            if a.get('rossa') and a.users <= int(a.use_fake_user): bpy.data.actions.remove(a)
        if 'rossa_performance' in self.rig: del self.rig['rossa_performance']
        for b in self.rig.pose.bones: b.matrix_basis = Matrix()

    def read_clip(self):
        """The performance as its keyframes say it, not as it was planned."""
        if 'rossa_performance' not in self.rig: raise ValueError('"%s" has no performance. performance.direct or performance.bake makes one' % self.rig.name)
        info = json.loads(self.rig['rossa_performance'])
        _, rig, s = self.solve()
        clip = performance.Clip(info['fps'], info['frames'])
        clip.events = info['events']
        frames = np.arange(info['frames']) + info['start']

        def curves(block):
            data = block.animation_data
            if not data or not data.action: return {}
            return {(c.data_path, c.array_index): sample(c, frames) for c in slot_curves(data.action, data.action_slot)}
        bones = curves(self.rig)
        for b in self.rig.pose.bones:
            path = 'pose.bones["%s"].' % b.name
            if (path + 'rotation_quaternion', 0) not in bones: continue
            R = K.from_matrix(np.array(b.bone.matrix_local.to_3x3())[None])[0]
            q = np.stack([bones[path + 'rotation_quaternion', i] for i in range(4)], 1)
            clip.joints[b.name] = K.mul(K.mul(R, K.unit(q)), K.inv(R))
            if (path + 'location', 0) in bones:
                move = K.turn(R, np.stack([bones[path + 'location', i] for i in range(3)], 1))
                if b.name == 'pelvis': clip.root = move
                if b.name == 'jaw': clip.jaw_slide = move
        for block in (self.face.data.shape_keys, self.body.data.shape_keys):
            for (path, _), v in curves(block).items(): clip.shapes[path.split('"')[1]] = v
        if 'jaw' in clip.joints:
            q = clip.joints['jaw']
            clip.jaw = 2 * np.arctan2(q[:, 1], q[:, 0]) / rig.angle
        return clip, rig, s

    def measure(self): return performance.measure(*self.read_clip())

    def look_at_lips(self, frames):
        """The gap of the lips on the mesh Blender draws, in mm beyond their closed rest, at these frames."""
        _, rig, _ = self.solve()
        at = self.vertex(self.face)
        where = {v: int(np.flatnonzero(at == v)[0]) for pair in rig.lips.values() for v in pair if (at == v).any()}
        pairs = [(u, d) for (k, _), (u, d) in rig.lips.items() if k < 4 and u in where and d in where]
        scene, out = bpy.context.scene, []
        was = scene.frame_current
        for f in frames:
            scene.frame_set(int(f))
            deps = bpy.context.evaluated_depsgraph_get()
            mesh = self.face.evaluated_get(deps).to_mesh()
            turn = self.rig.pose.bones['head'].matrix.to_3x3() @ self.rig.data.bones['head'].matrix_local.to_3x3().inverted()
            up = turn @ Vector((0, 0, 1))
            gap = max((mesh.vertices[where[u]].co - mesh.vertices[where[d]].co).dot(up) - (rig.V[u, 2] - rig.V[d, 2]) for u, d in pairs)
            out.append(round(gap * 1000, 3))
            self.face.evaluated_get(deps).to_mesh_clear()
        scene.frame_set(was)
        return out


_HUMAN = {}


def _human():
    if 'it' not in _HUMAN: _HUMAN['it'] = solver.Human()
    return _HUMAN['it']


def skin_resize(x, size):
    """Bilinear, for soft masks."""
    n = x.shape[0]
    p = np.clip((np.arange(size) + .5) * n / size - .5, 0, n - 1)
    i = np.minimum(p.astype(int), n - 2); f = (p - i).astype(np.float32)
    rows = x[i] * (1 - f)[:, None, None] + x[i + 1] * f[:, None, None]
    return rows[:, i] * (1 - f)[None, :, None] + rows[:, i + 1] * f[None, :, None]


def slot_curves(action, slot):
    return [c for layer in action.layers for strip in layer.strips for bag in strip.channelbags if slot is None or bag.slot_handle == slot.handle for c in bag.fcurves]


def read_curves(action): return slot_curves(action, None)


def sample(curve, frames):
    co = read(curve.keyframe_points, 'co', wide=2)
    return np.interp(frames, co[:, 0], co[:, 1])


def python_drivers():
    """Every driver in the file that would run Python, and every script that would run by itself."""
    out = []
    kinds = [getattr(bpy.data, p.identifier) for p in bpy.data.bl_rna.properties if p.type == 'COLLECTION']
    for blocks in kinds:
        for b in blocks:
            for owner in (b, getattr(b, 'shape_keys', None), getattr(b, 'node_tree', None)):
                data = getattr(owner, 'animation_data', None) if owner else None
                for c in (data.drivers if data else []):
                    if c.driver.type == 'SCRIPTED' and not c.driver.is_simple_expression: out.append('%s: %s' % (getattr(owner, 'name', b.name), c.driver.expression))
    out += ['text "%s" runs when the file opens' % t.name for t in bpy.data.texts if t.use_module]
    return sorted(set(out))
