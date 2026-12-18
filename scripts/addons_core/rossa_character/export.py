"""Files out of the scene: one character, its face shapes as corrections only, textures at a size, and its levels of detail."""
import json
import os

import bpy
import numpy as np

from . import scene as S

FOLDER = '/tmp/rossa/rendered/character/'

LEVELS = ((1, .38), (2, .13))


def _copies(char, size, level=None):
    """What goes in the file, as objects of their own, so that the scene keeps its working shapes."""
    made, images, materials = [], {}, {}

    def small(image, most=size):
        """The picture at a power of two no larger than asked, which is what every graphics card takes."""
        if image.name in images: return images[image.name]
        fit = lambda n: min(most, 1 << int(n).bit_length() - 1)
        w, h = image.size
        if (fit(w), fit(h)) == (w, h): images[image.name] = image; return image
        out = image.copy(); out.name = image.name + '_out'
        out.scale(fit(w), fit(h)); out.pack()
        images[image.name] = out
        return out

    def plain(m):
        """The material as a file can hold it: the picture straight into the colour, without the nodes only Blender runs."""
        if m.name in materials: return materials[m.name]
        out = materials[m.name] = m.copy()
        out.name = m.name + '_out'
        tree, shade = out.node_tree, S.principled(out)
        if shade:
            tex = S.source_of(shade.inputs['Base Color'])
            if tex: tree.links.new(tex.outputs['Color'], shade.inputs['Base Color'])
            normal = next((n for n in tree.nodes if n.type == 'NORMAL_MAP'), None)
            if normal: tree.links.new(normal.outputs['Normal'], shade.inputs['Normal'])
            else:
                for l in list(shade.inputs['Normal'].links): tree.links.remove(l)
            for n in [n for n in tree.nodes if n.name.startswith('rossa_')]: tree.nodes.remove(n)
        for n in tree.nodes:
            if n.type == 'TEX_IMAGE' and n.image: n.image = small(n.image, size if 'albedo_00' in n.image.name or 'albedo' not in n.image.name else max(256, size // 2))
        return out
    import bmesh
    for ob in [o for o in char.rig.children if o.type == 'MESH']:
        new = ob.copy(); new.data = ob.data.copy()
        bpy.context.scene.collection.objects.link(new)
        new.name = '%s_%s%s' % (char.rig.name, ob.get('rossa_garment') or (ob['rossa_role'] if ob['rossa_role'] not in ('upper', 'lower') else ob.name), '_LOD%d' % level[0] if level else '')
        made.append(new)
        hidden = new.vertex_groups.get('rossa_covered')
        for m in [m for m in new.modifiers if m.type != 'ARMATURE']: new.modifiers.remove(m)
        if level and new.data.shape_keys: new.shape_key_clear()
        if new.data.shape_keys:
            for k in [k for k in new.data.shape_keys.key_blocks if k.name.startswith(S.SOURCE + ('rossa_covered',))]: new.shape_key_remove(k)
            blocks = new.data.shape_keys.key_blocks if new.data.shape_keys else []
            rest = S.read(blocks[0].points, 'co', wide=3) if len(blocks) else None
            least = 3e-4 if ob['rossa_role'] in ('brows', 'lashes') else 1.6e-4
            for k in list(blocks[1:]):  # a move this small is not seen, and each costs 14 bytes
                co = S.read(k.points, 'co', wide=3)
                far = np.abs(co - rest).max(1)
                if ob['rossa_role'] in ('brows', 'lashes') and far.max() < 1e-3 and not k.name.startswith(('eye', 'brow')): new.shape_key_remove(k); continue
                co[far < least] = rest[far < least]
                k.points.foreach_set('co', co.ravel())
        if hidden:
            g = hidden.index
            bm = bmesh.new(); bm.from_mesh(new.data)
            layer = bm.verts.layers.deform.active
            bmesh.ops.delete(bm, geom=[v for v in bm.verts if g in v[layer]], context='VERTS')
            bm.to_mesh(new.data); bm.free()
            new.vertex_groups.remove(new.vertex_groups['rossa_covered'])
        teeth = ob['rossa_role'] == 'upper'  # 9,000 triangles that a lip hides. Blender cannot thin a mesh with shapes, so the lower row stays
        if level or teeth:
            m = new.modifiers.new('Fewer', 'DECIMATE')
            m.ratio = min(1, level[1] * (1.8 if ob['rossa_role'] in ('face',) else 1.6 if ob['rossa_role'].startswith('eye') else .45 if ob['rossa_role'] in ('upper', 'lower', 'tongue') else 1)) if level else .45
            deps = bpy.context.evaluated_depsgraph_get()
            arm = next(m for m in new.modifiers if m.type == 'ARMATURE'); arm.show_viewport = False
            deps.update()
            mesh = bpy.data.meshes.new_from_object(new.evaluated_get(deps), preserve_all_data_layers=True, depsgraph=deps)
            new.modifiers.remove(m); arm.show_viewport = True
            new.data = mesh
        for name in ('rossa_rest', 'rossa_vertex', 'rossa_crease', 'rossa_jawopen'):
            a = new.data.attributes.get(name)
            if a: new.data.attributes.remove(a)
        for i, m in enumerate(new.data.materials):
            if m: new.data.materials[i] = plain(m)
        a, b = ob.data.shape_keys, new.data.shape_keys
        if a and b and a.animation_data and a.animation_data.action:
            data = b.animation_data_create()
            data.action, data.action_slot = a.animation_data.action, a.animation_data.action_slot
    return made, [m for m in materials.values()], [i for n, i in images.items() if i.name != n]


def _clean(made, materials, images):
    for o in made:
        mesh = o.data
        bpy.data.objects.remove(o); bpy.data.meshes.remove(mesh)
    for m in materials: bpy.data.materials.remove(m)
    for i in images: bpy.data.images.remove(i)


def _select(rig, made):
    if bpy.context.mode != 'OBJECT': bpy.ops.object.mode_set(mode='OBJECT')
    for o in bpy.context.view_layer.objects: o.select_set(False)
    for o in made + [rig]: o.select_set(True)
    bpy.context.view_layer.objects.active = rig


def _glb(path, animated):
    bpy.ops.export_scene.gltf(filepath=path, export_format='GLB', use_selection=True, export_image_format='JPEG', export_image_quality=82, export_jpeg_quality=82, export_morph=True, export_morph_normal=False,
                              export_try_sparse_sk=True, export_animations=animated, export_animation_mode='ACTIONS', export_anim_single_armature=True, export_extras=False, export_def_bones=False, export_cameras=False, export_lights=False,
                              export_vertex_color='NONE', export_attributes=False, export_copyright='', export_optimize_animation_size=True, export_skins=True, export_influence_nb=4)


def write(char, formats=('glb',), name=None, lods=True, texture_size=1024, animation=True, folder=FOLDER):
    """The files, and what they weigh against the budget."""
    os.makedirs(folder, exist_ok=True)
    name = ''.join(c if c.isalnum() or c in '-_' else '_' for c in (name or char.rig.name))
    files, notes = [], []
    animated = bool(animation and 'rossa_performance' in char.rig)
    frame = bpy.context.scene.frame_current
    hidden = [o for o in bpy.context.scene.objects if o is not char.rig and not o.hide_viewport]
    bag = _copies(char, texture_size)
    for o in hidden: o.hide_viewport = True  # the exporter plays every frame, and only the copies need to move
    try:
        _select(char.rig, bag[0])
        for kind in formats:
            path = folder + name + {'glb': '.glb', 'fbx': '.fbx', 'usd': '.usdc', 'blend': '.blend'}[kind]
            if kind == 'glb': _glb(path, animated)
            elif kind == 'fbx': bpy.ops.export_scene.fbx(filepath=path, use_selection=True, add_leaf_bones=False, bake_anim=animated, path_mode='COPY', embed_textures=True, object_types={'ARMATURE', 'MESH'})
            elif kind == 'usd' and not hasattr(bpy.types, 'WM_OT_usd_export'): raise ValueError('this Blender is built without USD. Blender on a computer writes it, and here glb, fbx and blend work')
            elif kind == 'usd': bpy.ops.wm.usd_export(filepath=path, selected_objects_only=True, export_animation=animated, export_armatures=True, export_shapekeys=True)
            else: continue
            files.append(path)
    finally:
        _clean(*bag)
        for o in hidden: o.hide_viewport = False
    for path in files:
        if path.endswith('.glb'): _stamp(char, path, animated)
    if 'blend' in formats:
        path = folder + name + '.blend'
        bpy.ops.wm.save_as_mainfile(filepath=path, copy=True, compress=True)
        files.append(path)
    if lods and 'glb' in formats:
        for level in LEVELS:
            for o in hidden: o.hide_viewport = False
            bag = _copies(char, max(256, texture_size >> level[0]), level)
            for o in hidden: o.hide_viewport = True
            try:
                _select(char.rig, bag[0])
                path = folder + '%s_LOD%d.glb' % (name, level[0])
                _glb(path, False)
            finally:
                _clean(*bag)
                for o in hidden: o.hide_viewport = False
            _stamp(char, path, False)  # after the copies are gone, because they hang on the same rig
            files.append(path)
    bpy.context.scene.frame_set(frame)
    missing = [p for p in files if not os.path.isfile(p)]
    if missing: raise RuntimeError('Blender wrote no file at ' + ', '.join(missing))
    return files


def _stamp(char, path, animated):
    """Who made the file, what it may be used for, and the facts of its jaw, so that a check can pose it."""
    from .commands import _qc
    _, rig, _ = char.solve()
    facts = {'schema': char.dna.get('schema', 'rossa.character.dna.v1'), 'styleTrack': char.dna['styleTrack'], 'archetype': char.archetype, 'licences': S.LICENSES[char.archetype], 'dna': {k: v for k, v in char.dna.items() if k != 'wardrobe'},
             'jaw': {'angle': rig.angle, 'slide': [float(v) for v in rig.slide], 'pivot': [float(v) for v in rig.pivot], 'use': 'turn the jaw joint by angle and play jawOpen_corrective with it'}, 'eyeRadius': float(rig.radius),
             'garments': {o['rossa_garment']: char.poke(o) for o in char.parts('garment')}}
    if animated: facts['performance'] = json.loads(char.rig['rossa_performance'])
    _qc().gltf.stamp(path, facts)
