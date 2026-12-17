bl_info = {
    "name": "MMD Auto Rig",
    "author": "MMD Auto Rig contributors",
    "version": (1, 2, 0),
    "blender": (4, 2, 0),
    "location": "3D Viewport > Sidebar > MMD Auto Rig",
    "description": "Generate a separate animation control rig for a bound MMD armature",
    "category": "Rigging",
}
import bpy

from . import operators, properties, ui

CLASSES = properties.CLASSES + operators.CLASSES + ui.CLASSES


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.mar_settings = bpy.props.PointerProperty(type=properties.MAR_Settings)


def unregister():
    del bpy.types.Scene.mar_settings
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
