"""Construct a tiny connected test skeleton and a skinned mesh without external assets."""

import bpy


def make():
    ctx = bpy.context
    arm = bpy.data.armatures.new("Fixture")
    obj = bpy.data.objects.new("Japanese + EN + 中文", arm)
    ctx.scene.collection.objects.link(obj)
    ctx.view_layer.objects.active = obj
    obj.select_set(True)
    obj.location = (1.25, -0.4, 0.3)
    obj.rotation_euler.z = 0.34
    obj.scale = (1.2, 1.2, 1.2)
    bpy.ops.object.mode_set(mode="EDIT")

    def bone(name, a, b, parent=None, connect=False):
        e = arm.edit_bones.new(name)
        e.head = a
        e.tail = b
        e.roll = 0.37
        if parent:
            e.parent = arm.edit_bones[parent]
            e.use_connect = connect

    bone("全ての親", (0, 0, 0), (0, 0, 0.3))
    bone("センター", (0, 0, 0.86), (0, 0, 1), "全ての親")
    bone("腰", (0, 0, 1), (0, 0, 1.1), "センター")
    bone("骨盆", (0, 0, 1), (0, 0, 0.9), "腰")
    bone("上半身", (0, 0, 1), (0, 0, 1.22), "腰")
    bone("上半身２", (0, 0, 1.22), (0, 0, 1.46), "上半身", True)
    bone("首", (0, 0, 1.46), (0, 0, 1.53), "上半身２", True)
    bone("head", (0, 0, 1.53), (0, 0, 1.8), "首", True)
    bone("Hair.L", (0, 0, 1.7), (0.1, 0.2, 1.3), "head")
    bone("スカート", (0, 0, 1), (0, 0.1, 0.63), "骨盆")
    for sign, side in ((1, "左"), (-1, "右")):

        def pt(x, y, z, sign=sign):
            return (sign * x, y, z)

        a, b, c = pt(0.2, 0, 1.43), pt(0.51, 0, 1.43), pt(0.8, 0, 1.43)
        bone(side + "肩", pt(0.05, 0, 1.43), a, "上半身２")
        bone(side + "腕", a, b, side + "肩", True)
        elbow = "Joint03" if sign == 1 else "ForeArm.R"
        bone(elbow, b, c, side + "腕", True)
        bone(side + "手首", c, pt(0.89, 0, 1.43), elbow, True)
        for j, digit in enumerate(["亲指", "人指", "中指", "薬指", "小指"]):
            parent = side + "手首"
            for i in range(3):
                name = side + digit + str(i + int(j != 0))
                bone(
                    name,
                    pt(0.87 + 0.03 * i, 0.025 * (j - 2), 1.43),
                    pt(0.9 + 0.03 * i, 0.025 * (j - 2), 1.43),
                    parent,
                    i > 0,
                )
                parent = name
        a, b, c = pt(0.1, 0, 0.96), pt(0.1, -0.03, 0.53), pt(0.1, 0, 0.1)
        bone(side + "足", a, b, "骨盆")
        bone(side + "膝", b, c, side + "足", True)
        bone(side + "足首", c, pt(0.1, -0.15, 0.04), side + "膝", True)
        bone(side + "つま先", pt(0.1, -0.15, 0.04), pt(0.1, -0.22, 0.04), side + "足首", True)
    bpy.ops.object.mode_set(mode="OBJECT")
    obj.pose.bones["Hair.L"].constraints.new("LIMIT_ROTATION").name = "keep"
    obj.pose.bones["上半身"].rotation_mode = "XYZ"
    obj.pose.bones["上半身"].rotation_euler.y = 0.12
    mesh = bpy.data.meshes.new("Surface")
    mesh.from_pydata([(0.8, 0, 1.43), (0.81, 0, 1.43), (0.8, 0.02, 1.43)], [], [(0, 1, 2)])
    model = bpy.data.objects.new("Surface", mesh)
    ctx.scene.collection.objects.link(model)
    model.parent = obj
    model.vertex_groups.new(name="左手首").add([0, 1, 2], 1, "REPLACE")
    model.modifiers.new("Armature", "ARMATURE").object = obj
    ctx.view_layer.update()
    return obj
