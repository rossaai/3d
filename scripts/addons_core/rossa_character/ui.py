# SPDX-License-Identifier: GPL-2.0-or-later
import json

import bpy


def character_of(ob):
    """The character `ob` belongs to: the object that carries `rossa_character` or `rossa_dna`, itself or above it."""
    while ob is not None and "rossa_character" not in ob and "rossa_dna" not in ob:
        ob = ob.parent
    return ob


class ROSSA_OT_character_command(bpy.types.Operator):
    """Runs one command of the character engine"""
    bl_idname = "rossa.character_command"
    bl_label = "Character Command"
    bl_options = {'REGISTER', 'UNDO'}

    op: bpy.props.StringProperty(name="Command", options={'SKIP_SAVE'})
    params: bpy.props.StringProperty(name="Parameters", description="JSON", default="{}", options={'SKIP_SAVE'})

    def execute(self, context):
        from . import command
        try:
            command(self.op, json.loads(self.params))
        except ValueError as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        return {'FINISHED'}


class ROSSA_PT_character(bpy.types.Panel):
    bl_label = "Character"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Character"

    @classmethod
    def poll(cls, context):
        return character_of(context.object) is not None

    def draw(self, context):
        layout = self.layout
        ob = context.object
        layout.label(text=character_of(ob).name, icon='OUTLINER_OB_ARMATURE', translate=False)
        rig = ob if ob.type == 'ARMATURE' else ob.find_armature()
        if rig is not None:
            layout.prop(rig.data, "pose_position", expand=True)
        keys = ob.data.shape_keys if ob.type == 'MESH' else None
        if keys is not None:
            layout.template_shape_key_tree()


classes = (ROSSA_OT_character_command, ROSSA_PT_character)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
