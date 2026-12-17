"""Shared edit-mode and RNA helpers. All coordinates are in source armature space."""

import bpy
from mathutils import Matrix

CTRL = "MAR.C."
OUT = "MAR.OUT."
MECH = "MAR.M."
GROUPS = ("Body", "FK", "IK", "Fingers", "Mechanism")


def activate(context, obj, mode="OBJECT"):
    if context.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    for other in context.selected_objects:
        other.select_set(False)
    context.view_layer.objects.active = obj
    obj.select_set(True)
    if mode != "OBJECT":
        bpy.ops.object.mode_set(mode=mode)
        if obj.mode != mode:
            raise RuntimeError("无法进入 " + mode)


def capture(obj):
    return {p.name: p.matrix.copy() for p in obj.pose.bones}


def distance(a, b):
    return max(abs(x - y) for ra, rb in zip(a, b) for x, y in zip(ra, rb))


def prop(rig, key, low=0.0, high=1.0, desc=""):
    rig[key] = 0.0
    rig.id_properties_ui(key).update(min=low, max=high, default=0.0, description=desc)


def drive(owner, attr, rig, key, index=None, factor=1.0, offset=0.0):
    """One-property native driver. A linear generator avoids scripted expressions."""
    fc = owner.driver_add(attr) if index is None else owner.driver_add(attr, index)
    d = fc.driver
    d.type = "AVERAGE"
    v = d.variables.new()
    v.name = "value"
    v.type = "SINGLE_PROP"
    v.targets[0].id = rig
    v.targets[0].data_path = f'["{key}"]'
    if factor != 1.0:
        for existing in list(fc.modifiers):
            fc.modifiers.remove(existing)
        mod = fc.modifiers.new("GENERATOR")
        mod.poly_order = 1
        mod.coefficients = (offset, factor)
    return fc


class Builder:
    def __init__(self, context, src, rig, m, pose):
        self.context, self.src, self.rig, self.m = context, src, rig, m
        self.pose = pose
        self.styles = {}
        self.outputs = {}
        self.height = max(
            0.001,
            max((a.translation.z for a in pose.values()), default=1)
            - min((a.translation.z for a in pose.values()), default=0),
        )

    def start(self):
        activate(self.context, self.rig, "EDIT")

    def bone(
        self, name, mat, length, parent=None, group="Mechanism", shape=None, size=1.0, move=False
    ):
        bones = self.rig.data.edit_bones
        if name in bones:
            raise ValueError("控制骨重名 " + name)
        e = bones.new(name)
        e.head = (0, 0, 0)
        e.tail = (0, 1, 0)
        e.matrix = mat
        e.length = max(length, 1e-4)
        e.use_deform = False
        if parent:
            e.parent = bones[parent]
        self.styles[name] = (group, shape, size, move)
        return e

    def mapped(self, key, parent, group, shape, size, move=False, default=None):
        mat = self.pose.get(key)
        if mat is None:
            if default is None:
                return parent
            mat = Matrix.Translation(default)
        length = self.src.data.bones[self.m[key]].length if key in self.m else self.height * 0.05
        name = CTRL + key
        self.bone(name, mat, length, parent, group, shape, size, move)
        if key in self.m:
            self.outputs[key] = name
        return name

    def finish(self):
        from .controller_shapes import style

        bpy.ops.object.mode_set(mode="OBJECT")
        style(self.rig, self.styles, self.height)
        self.context.view_layer.update()
