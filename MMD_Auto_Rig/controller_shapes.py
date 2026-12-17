"""Wire widgets live only as custom shape datablocks, never as scene objects."""

import math

import bpy

from .utils import GROUPS

PALETTE = {
    "Body": (0.99, 0.65, 0.15),
    "L": (0.13, 0.63, 1.0),
    "R": (1.0, 0.26, 0.32),
    "IK.L": (0.12, 1.0, 0.67),
    "IK.R": (1.0, 0.39, 0.76),
    "Fingers": (0.75, 0.58, 1.0),
}


def geometry(kind):
    verts, edges = [], []

    def loop(points):
        n = len(verts)
        verts.extend(points)
        edges.extend((n + i, n + (i + 1) % len(points)) for i in range(len(points)))

    def ring(plane="XZ", radius=1):
        points = []
        for i in range(40):
            a = i * math.pi / 20
            x, y = radius * math.cos(a), radius * math.sin(a)
            points.append({"XY": (x, y, 0), "YZ": (0, x, y), "XZ": (x, 0, y)}[plane])
        loop(points)

    if kind == "global":
        ring("XY")
        for i in range(4):
            a = i * math.pi / 2
            u, v = math.cos(a), math.sin(a)
            loop([(x * u - y * v, x * v + y * u, 0) for x, y in [(1, 0.12), (1.24, 0), (1, -0.12)]])
    elif kind == "box":
        for y in (-0.5, 0.5):
            loop([(-1, y, -0.68), (1, y, -0.68), (1, y, 0.68), (-1, y, 0.68)])
        edges.extend((i, i + 4) for i in range(4))
    elif kind == "diamond":
        loop([(1, 0, 0), (0, 1, 0), (-1, 0, 0), (0, -1, 0)])
        loop([(1, 0, 0), (0, 0, 1), (-1, 0, 0), (0, 0, -1)])
        loop([(0, 1, 0), (0, 0, 1), (0, -1, 0), (0, 0, -1)])
    elif kind == "ball":
        ring("XY")
        ring("XZ")
        ring("YZ")
    elif kind == "square":
        loop([(-1, -1, 0), (1, -1, 0), (1, 1, 0), (-1, 1, 0)])
    elif kind == "arc":
        loop([(-1, 0, 0), (-0.75, 0, 0.38), (0, 0, 0.55), (0.75, 0, 0.38), (1, 0, 0)])
    else:
        ring()
    return verts, edges


def widget(rig, kind):
    uid = rig["mar_uid"]
    for o in bpy.data.objects:
        if o.get("mar_widget") == uid and o.get("mar_kind") == kind:
            return o
    name = "MAR.W." + uid[:8] + "." + kind
    me = bpy.data.meshes.new(name)
    v, e = geometry(kind)
    me.from_pydata(v, e, [])
    me.update()
    obj = bpy.data.objects.new(name, me)
    obj["mar_widget"] = uid
    obj["mar_kind"] = kind
    obj.hide_render = True
    return obj


def style(rig, styles, height):
    collections = rig.data.collections
    for label in GROUPS:
        if label not in collections:
            collections.new(label)
    collections["Mechanism"].is_visible = False
    animation = rig["mar_preset"] == "ANIMATION"
    cache = {}
    for name, (group, kind, size, move) in styles.items():
        p = rig.pose.bones[name]
        b = p.bone
        for col in list(b.collections):
            col.unassign(b)
        collections[group].assign(b)
        if not kind:
            b.hide_select = True
            continue
        if kind not in cache:
            cache[kind] = widget(rig, kind)
        p.custom_shape = cache[kind]
        p.use_custom_shape_bone_size = False
        p.custom_shape_scale_xyz = (height * size,) * 3
        if name == "MAR.C.root":
            p.custom_shape_rotation_euler = b.matrix_local.to_quaternion().inverted().to_euler()
        if group == "FK" and kind == "ring":
            p.custom_shape_translation.y = min(b.length * 0.36, height * 0.067)
        if group == "Fingers":
            p.custom_shape_translation.y = b.length * 0.33
        p.custom_shape_wire_width = 2.4 if animation else 1.6
        p.lock_scale = (True,) * 3
        p.lock_location = (not move,) * 3
        p.rotation_mode = "XYZ"
        key = group
        if group in ("IK", "FK"):
            key = ("IK." if group == "IK" else "") + name[-1]
        b.color.palette = "CUSTOM"
        b.color.custom.normal = PALETTE[key]
        b.color.custom.select = (1.0, 0.89, 0.3)
        b.color.custom.active = (1.0, 1.0, 1.0)
    if animation:
        collections["Fingers"].is_visible = False
