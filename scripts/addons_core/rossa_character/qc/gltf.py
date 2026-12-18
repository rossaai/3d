"""Reads a GLB as it is, with numpy alone, so that a check sees what is in the file and not what an importer made of it."""
import hashlib
import json
import os
import struct

import numpy as np

KIND = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}
WIDE = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4, 'MAT2': 4, 'MAT3': 9, 'MAT4': 16}
HAIR = ('hair', 'brow', 'lash', 'beard', 'scalp', 'groom', 'strand', 'fur')


class Fault(ValueError): pass


def read(path):
    with open(path, 'rb') as f: data = f.read()
    return Gltf(data, path)


class Gltf:
    def __init__(self, data, path=''):
        self.path, self.size, self.sha256 = path, len(data), hashlib.sha256(data).hexdigest()
        if len(data) < 20 or data[:4] != b'glTF': raise Fault('%s is not a GLB' % (path or 'this'))
        version, length = struct.unpack('<II', data[4:12])
        if version != 2 or length != len(data): raise Fault('the GLB header says version %d and %d bytes, and the file has %d bytes' % (version, length, len(data)))
        self.json, self.bin, at = None, b'', 12
        while at + 8 <= len(data):
            n, kind = struct.unpack('<II', data[at:at + 8])
            chunk = data[at + 8:at + 8 + n]
            if len(chunk) != n: raise Fault('a chunk ends before its length')
            if kind == 0x4E4F534A: self.json = json.loads(chunk)
            elif kind == 0x004E4942: self.bin = chunk
            at += 8 + n
        if self.json is None: raise Fault('the GLB has no JSON')
        self._made = {}

    def get(self, name): return self.json.get(name) or []

    @property
    def extras(self): return ((self.json.get('asset') or {}).get('extras') or {}).get('rossa_character') or {}

    def _view(self, i, offset, dtype, wide, count):
        view = self.json['bufferViews'][i]
        start, step, item = view.get('byteOffset', 0) + offset, view.get('byteStride'), dtype().itemsize * wide
        end = start + ((count - 1) * (step or item) + item if count else 0)
        if end > view.get('byteOffset', 0) + view['byteLength'] or end > len(self.bin): raise Fault('it reads past the end of buffer view %d' % i)
        if step and step != item:
            raw = np.frombuffer(self.bin, np.uint8, end - start, start)
            rows = np.lib.stride_tricks.as_strided(raw, (count, item), (step, 1))
            return np.frombuffer(rows.tobytes(), dtype).reshape(count, wide)
        return np.frombuffer(self.bin, dtype, count * wide, start).reshape(count, wide)

    def accessor(self, i):
        if i in self._made: return self._made[i]
        a = self.json['accessors'][i]
        kind, wide, count = KIND[a['componentType']], WIDE[a['type']], a['count']
        out = self._view(a['bufferView'], a.get('byteOffset', 0), kind, wide, count) if 'bufferView' in a else np.zeros((count, wide), kind)
        if 'sparse' in a:
            s, out = a['sparse'], out.copy()
            at = self._view(s['indices']['bufferView'], s['indices'].get('byteOffset', 0), KIND[s['indices']['componentType']], 1, s['count'])[:, 0].astype(np.int64)
            if len(at) and at.max() >= count: raise Fault('a sparse index is past the end')
            out[at] = self._view(s['values']['bufferView'], s['values'].get('byteOffset', 0), kind, wide, s['count'])
        if a.get('normalized') and kind is not np.float32: out = np.maximum(out.astype(np.float32) / np.iinfo(kind).max, -1)
        self._made[i] = out
        return out

    # -- what the checks ask

    def primitives(self):
        """(mesh name, mesh, primitive, node) of every drawn part."""
        out = []
        for k, node in enumerate(self.get('nodes')):
            if 'mesh' in node:
                mesh = self.json['meshes'][node['mesh']]
                out += [(node.get('name') or mesh.get('name') or 'mesh %d' % node['mesh'], mesh, p, node) for p in mesh['primitives']]
        return out

    def triangles(self):
        total = 0
        for _, _, p, _ in self.primitives():
            n = self.json['accessors'][p['indices']]['count'] if 'indices' in p else self.json['accessors'][p['attributes']['POSITION']]['count']
            total += n // 3 if p.get('mode', 4) == 4 else max(n - 2, 0) if p.get('mode') in (5, 6) else 0
        return total

    def targets(self, mesh): return list((mesh.get('extras') or {}).get('targetNames') or ['target %d' % i for i in range(len(mesh['primitives'][0].get('targets') or []))])

    def is_hair(self, *names): return any(h in (n or '').lower() for n in names for h in HAIR)

    def hair_materials(self):
        seen = {}
        for name, mesh, p, _ in self.primitives():
            if 'material' in p:
                m = self.json['materials'][p['material']]
                if self.is_hair(name, mesh.get('name'), m.get('name')): seen[p['material']] = m
        return list(seen.values())

    def joints(self):
        nodes = self.get('nodes')
        return [nodes[j].get('name', '') for s in self.get('skins') for j in s['joints']]

    def image(self, i):
        m = self.json['images'][i]
        if 'bufferView' not in m: raise Fault('image %d is outside the file' % i)
        v = self.json['bufferViews'][m['bufferView']]
        return self.bin[v.get('byteOffset', 0):v.get('byteOffset', 0) + v['byteLength']]

    def picture_of(self, material, slot='baseColorTexture'):
        """The index of the image a material's slot shows."""
        t = (material.get('pbrMetallicRoughness') or {}).get(slot) or material.get(slot)
        if not t: return None
        tex = self.json['textures'][t['index']]
        return tex.get('source', ((tex.get('extensions') or {}).get('EXT_texture_webp') or {}).get('source'))

    def world(self):
        """Each node's matrix in the file's own axes, at rest."""
        nodes, out = self.get('nodes'), {}
        child = {c: i for i, n in enumerate(nodes) for c in n.get('children', [])}

        def of(i):
            if i not in out: out[i] = (of(child[i]) if i in child else np.eye(4)) @ local(nodes[i])
            return out[i]
        return [of(i) for i in range(len(nodes))]

    def places(self):
        """{joint: its place}, in Blender's axes."""
        nodes, w = self.get('nodes'), self.world()
        return {nodes[j].get('name', ''): up(w[j][:3, 3][None])[0] for s in self.get('skins') for j in s['joints']}

    def whole(self, name=None):
        """One mesh, or every skinned mesh, as (V, N, tris, {shape: moves}, joints (V, 4), weights (V, 4), part names), in Blender's axes."""
        V, N, T, J, W, parts, shapes, total = [], [], [], [], [], [], {}, 0
        for label, mesh, p, node in self.primitives():
            if name and name not in (label, mesh.get('name')): continue
            at = p['attributes']
            P = up(self.accessor(at['POSITION']).astype(float)); n = len(P)
            V.append(P); N.append(up(self.accessor(at['NORMAL']).astype(float)) if 'NORMAL' in at else np.zeros((n, 3)))
            T.append((self.accessor(p['indices']).ravel().astype(np.int64) if 'indices' in p else np.arange(n)).reshape(-1, 3) + total)
            J.append(self.accessor(at['JOINTS_0']).astype(np.int64) if 'JOINTS_0' in at else np.zeros((n, 4), np.int64))
            W.append(self.accessor(at['WEIGHTS_0']).astype(float) if 'WEIGHTS_0' in at else np.zeros((n, 4)))
            for k, t in zip(self.targets(mesh), p.get('targets') or []):
                if 'POSITION' in t: shapes.setdefault(k, []).append((total, up(self.accessor(t['POSITION']).astype(float))))
            parts += [label] * n
            total += n
        if not V: return None
        dense = {}
        for k, rows in shapes.items():
            m = np.zeros((total, 3))
            for a, move in rows: m[a:a + len(move)] = move
            dense[k] = m
        return np.concatenate(V), np.concatenate(N), np.concatenate(T), dense, np.concatenate(J), np.concatenate(W), np.array(parts)


def up(P): return np.stack([P[:, 0], -P[:, 2], P[:, 1]], 1)


def local(node):
    if 'matrix' in node: return np.array(node['matrix'], float).reshape(4, 4).T
    M = np.eye(4)
    x, y, z, w = node.get('rotation', (0, 0, 0, 1))
    M[:3, :3] = [[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)], [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)], [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]
    M[:3, :3] *= np.array(node.get('scale', (1, 1, 1)))
    M[:3, 3] = node.get('translation', (0, 0, 0))
    return M


def picture_size(data):
    """(kind, width, height) from a picture's first bytes."""
    if data[:8] == b'\x89PNG\r\n\x1a\n': return ('png', *struct.unpack('>II', data[16:24]))
    if data[:2] == b'\xff\xd8':
        at = 2
        while at + 9 < len(data):
            if data[at] != 0xFF: at += 1; continue
            mark = data[at + 1]
            if 0xC0 <= mark <= 0xCF and mark not in (0xC4, 0xC8, 0xCC):
                h, w = struct.unpack('>HH', data[at + 5:at + 9])
                return 'jpeg', w, h
            at += 2 + (struct.unpack('>H', data[at + 2:at + 4])[0] if mark not in (0x01, *range(0xD0, 0xDA)) else 0)
        return 'jpeg', 0, 0
    if data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        if data[12:16] == b'VP8X': return 'webp', 1 + int.from_bytes(data[24:27], 'little'), 1 + int.from_bytes(data[27:30], 'little')
        if data[12:16] == b'VP8L':
            b = int.from_bytes(data[21:25], 'little'); return 'webp', (b & 0x3FFF) + 1, ((b >> 14) & 0x3FFF) + 1
        return 'webp', int.from_bytes(data[26:28], 'little') & 0x3FFF, int.from_bytes(data[28:30], 'little') & 0x3FFF
    if data[:12] == b'\xabKTX 20\xbb\r\n\x1a\n': return ('ktx2', *struct.unpack('<II', data[20:28]))
    return 'unknown', 0, 0


def decode(data, most=1024):
    """(h, w, 4) from 0 to 1 as stored, row 0 at the top; no more than `most` wide. Pillow on a computer, Blender's own reader inside it."""
    try:
        import io
        from PIL import Image
        im = Image.open(io.BytesIO(data)).convert('RGBA')
        a = np.asarray(im, np.float32) / 255
    except ImportError:
        import bpy
        import tempfile
        kind = picture_size(data)[0]
        with tempfile.NamedTemporaryFile(suffix='.' + {'jpeg': 'jpg'}.get(kind, kind), delete=False) as f: f.write(data)
        image = bpy.data.images.load(f.name)
        w, h = image.size
        a = np.empty(w * h * 4, np.float32); image.pixels.foreach_get(a)
        a = a.reshape(h, w, 4)[::-1]
        bpy.data.images.remove(image); os.unlink(f.name)
    k = max(1, a.shape[1] // most)
    if k > 1: a = a[:a.shape[0] // k * k, :a.shape[1] // k * k].reshape(a.shape[0] // k, k, a.shape[1] // k, k, 4).mean((1, 3))
    return a


def stamp(path, extras):
    """Writes ROSSA's own facts into a GLB's asset block, so that a check can read them without the scene."""
    with open(path, 'rb') as f: data = f.read()
    g = Gltf(data, path)
    g.json['asset'].setdefault('extras', {})['rossa_character'] = extras
    text = json.dumps(g.json, separators=(',', ':'), ensure_ascii=False).encode()
    text += b' ' * (-len(text) % 4)
    bin_ = g.bin + b'\0' * (-len(g.bin) % 4)
    out = struct.pack('<II', len(text), 0x4E4F534A) + text + struct.pack('<II', len(bin_), 0x004E4942) + bin_
    with open(path, 'wb') as f: f.write(b'glTF' + struct.pack('<II', 2, 12 + len(out)) + out)
