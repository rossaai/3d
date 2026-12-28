# SPDX-License-Identifier: GPL-2.0-or-later
"""One-press motion for cloth and hair, in Object > Quick Effects.

Both use the dynamics node groups Blender ships (assets/nodes/geometry_nodes_dynamics_assets.blend).
In a file of its own, so that Blender's quick effects stay as they are upstream.
"""

import bpy
from bpy.types import Operator

DYNAMICS = "nodes/geometry_nodes_dynamics_assets.blend/NodeTree/"
CLOTH = "Cloth Dynamics (Experimental)"
COLLIDER = "Collider"
HAIR = "Hair Dynamics"


def group_name(modifier):
    group = modifier.node_group if modifier.type == 'NODES' else None
    # An appended group may carry a number after its name.
    return group.name.rsplit(".", 1)[0] if group else ""


def find(obj, name):
    return next((m for m in obj.modifiers if group_name(m) == name), None)


def ensure(context, obj, name):
    modifier = find(obj, name)
    if modifier is None:
        with context.temp_override(object=obj, active_object=obj):
            bpy.ops.object.modifier_add_node_group(
                asset_library_type='ESSENTIALS',
                asset_library_identifier="",
                relative_asset_identifier=DYNAMICS + name,
            )
        modifier = find(obj, name)
    return modifier


def set_input(modifier, name, value, socket_type):
    for item in modifier.node_group.interface.items_tree:
        if (
                item.item_type == 'SOCKET' and item.in_out == 'INPUT' and
                item.name == name and item.socket_type == socket_type
        ):
            getattr(modifier.properties.inputs, item.identifier).value = value
            return
    raise RuntimeError("{:s} has no input {:s}".format(modifier.name, name))


class OBJECT_OT_quick_cloth(Operator):
    """Make the active mesh move as cloth. It falls on the other selected meshes, which must be closed"""
    bl_idname = "object.quick_cloth"
    bl_label = "Quick Cloth"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return context.mode == 'OBJECT' and obj is not None and obj.type == 'MESH'

    def execute(self, context):
        cloth = context.active_object
        others = [obj for obj in context.selected_objects if obj.type == 'MESH' and obj != cloth]
        modifier = ensure(context, cloth, CLOTH)
        if others:
            name = cloth.name + " Colliders"
            colliders = bpy.data.collections.get(name) or bpy.data.collections.new(name)
            for obj in others:
                ensure(context, obj, COLLIDER)
                if obj.name not in colliders.objects:
                    colliders.objects.link(obj)
            set_input(modifier, "Effectors Collection", colliders, 'NodeSocketCollection')
        cloth.update_tag()
        if len(cloth.data.vertices) < 100:
            self.report({'WARNING'}, "This mesh has few points to fold at: subdivide it for softer cloth")
        return {'FINISHED'}


class OBJECT_OT_quick_hair_motion(Operator):
    """Make the hair or fur of the selected objects swing and fall by its weight"""
    bl_idname = "object.quick_hair_motion"
    bl_label = "Quick Hair Motion"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and context.selected_objects

    def execute(self, context):
        selected = set(context.selected_objects)
        hairs = [
            obj for obj in context.view_layer.objects
            if obj.type == 'CURVES' and (obj in selected or obj.data.surface in selected)
        ]
        if not hairs:
            self.report({'ERROR'}, "Select hair, or a mesh that has hair")
            return {'CANCELLED'}
        for obj in hairs:
            modifier = ensure(context, obj, HAIR)
            set_input(modifier, "Mode", "Physics (Experimental)", 'NodeSocketMenu')
            # Move the guide hairs and let the strands between them follow. With the simulation
            # last, as Blender adds it, every strand of a fur is simulated.
            index = next(
                (i for i, m in enumerate(obj.modifiers) if group_name(m) == "Interpolate Hair Curves"), None)
            if index is not None and obj.modifiers.find(modifier.name) > index:
                modifier.use_pin_to_last = False
                obj.modifiers.move(obj.modifiers.find(modifier.name), index)
            obj.update_tag()
        return {'FINISHED'}


def draw_menu(self, _context):
    self.layout.operator("object.quick_cloth")
    self.layout.operator("object.quick_hair_motion")


classes = (
    OBJECT_OT_quick_cloth,
    OBJECT_OT_quick_hair_motion,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.VIEW3D_MT_object_quick_effects.append(draw_menu)


def unregister():
    bpy.types.VIEW3D_MT_object_quick_effects.remove(draw_menu)
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
