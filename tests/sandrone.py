"""Background test on a single original Sandrone .blend. Optionally test the installed copy."""

import json
import sys
import tempfile
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

if not bpy.app.background:
    raise RuntimeError("Use only in a clean background process")
sys.dont_write_bytecode = True
if "--installed" in sys.argv:
    import addon_utils

    plugin = addon_utils.enable("MMD_Auto_Rig", default_set=False, persistent=True)
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import MMD_Auto_Rig as plugin

    plugin.register()
assert plugin.bl_info["version"] == (1, 2, 0)
print("MODULE", plugin.__file__)
ctx = bpy.context
src = next(o for o in ctx.scene.objects if o.type == "ARMATURE" and "桑多涅" in o.name)
mesh = max(
    (
        o
        for o in ctx.scene.objects
        if o.type == "MESH" and any(m.type == "ARMATURE" and m.object == src for m in o.modifiers)
    ),
    key=lambda o: len(o.data.vertices),
)
ctx.scene.mar_settings.target = src
assert not plugin.properties.rig_for(src)
assert bpy.ops.mar.action(task="GENERATE") == {"FINISHED"}
r = ctx.active_object
native = json.loads(r["mar_native"])
assert set(native) == {"L", "R"} and not json.loads(r["mar_paused"])
assert not any(p.name.startswith("MAR.M.Solve.knee") for p in r.pose.bones)
assert sum(c.type == "IK" for p in r.pose.bones for c in p.constraints) == 2
tags = {"Arm.L": "手首.L", "Arm.R": "手首.R", "Leg.L": "足首.L", "Leg.R": "足首.R"}


def switches():
    return {tag: r["IK_" + tag] for tag in tags}


def switch(tag, mode):
    old = switches()
    assert bpy.ops.mar.switch(match_pose=False, limb=tag, mode=mode) == {"FINISHED"}
    if mode != "TOE":
        old[tag] = float(mode == "IK")
    assert switches() == old
    for s, row in native.items():
        for p, name, target in row:
            c = src.pose.bones[p].constraints[name]
            assert c.target == src and c.subtarget == target and not c.mute and c.is_valid
            assert abs(c.influence - r["IK_Leg." + s]) < 0.0001, (tag, mode, p, c.influence)
    return r.pose.bones[r.data.bones.active.name]


def snapshot():
    ob = mesh.evaluated_get(ctx.evaluated_depsgraph_get())
    data = ob.to_mesh()
    arr = np.empty(len(data.vertices) * 3, dtype=np.float32)
    data.vertices.foreach_get("co", arr)
    ob.to_mesh_clear()
    return arr.reshape(-1, 3)


ids = {}
for tag, name in tags.items():
    group = mesh.vertex_groups.get(name.replace("足首.", "足首D.")) or mesh.vertex_groups[name]
    ids[tag] = [
        v.index
        for v in mesh.data.vertices
        if any(g.group == group.index and g.weight > 0.25 for g in v.groups)
    ]
    print("GROUP", tag, group.name, len(ids[tag]))
    assert ids[tag]
for tag, name in tags.items():
    bpy.ops.mar.action(task="RESET")
    assert all(value == 1 for value in switches().values())
    goal = switch(tag, "IK")
    assert goal.name == "MAR.C.IK_" + tag and ctx.active_pose_bone == goal
    start = snapshot()
    p = src.pose.bones[name]
    pos = p.head.copy()
    others = {k: src.pose.bones[n].head.copy() for k, n in tags.items() if k != tag}
    goal.location = Vector((0, -0.06, 0.13))
    ctx.view_layer.update()
    gap = (p.head - goal.head).length
    assert gap < 0.0006, (tag, gap)
    delta = np.linalg.norm(snapshot() - start, axis=1)
    own = float(np.median(delta[ids[tag]]))
    other = max(float(np.median(delta[ids[k]])) for k in others)
    print("SKIN", tag, "goal_error", gap, "median_move", own, "other_max_median", other)
    assert own > 0.05 and other < 0.0005
    for k, v in others.items():
        assert (src.pose.bones[tags[k]].head - v).length < 0.0002, k
    fk = switch(tag, "FK")
    assert (p.head - pos).length < 0.0002
    fk.rotation_euler.z = 0.32
    if tag.startswith("Leg"):
        fk.rotation_euler.x = 0.22
    ctx.view_layer.update()
    assert (p.head - pos).length > 0.04
    assert np.median(np.linalg.norm(snapshot() - start, axis=1)[ids[tag]]) > 0.035
    switch(tag, "IK")
    assert (p.head - goal.head).length < 0.0006, (p.head, goal.head)
    if tag.startswith("Leg"):
        toe = switch(tag, "TOE")
        assert toe.name == "MAR.C.IK_Toe." + tag[-1]
        before = p.tail.copy()
        toe.location.z = 0.05
        ctx.view_layer.update()
        moved = (before - p.tail).length
        print("TOE", tag, moved)
        assert moved > 0.002
        origin = src.pose.bones[native[tag[-1]][0][2]]
        before = p.head.copy()
        saved = origin.matrix_basis.copy()
        origin.location.y += 0.02
        ctx.view_layer.update()
        assert (p.head - before).length > 0.005
        origin.matrix_basis = saved
        ctx.view_layer.update()
bpy.ops.mar.action(task="RESET")
switch("Arm.R", "FK")
switch("Leg.L", "FK")
mixed = switches()
assert mixed == {"Arm.L": 1.0, "Arm.R": 0.0, "Leg.L": 0.0, "Leg.R": 1.0}
print("MIXED", mixed)
if "--roundtrip" in sys.argv:
    # Never write the original model. Temporary test copy stays under the working directory.
    with tempfile.TemporaryDirectory(dir=Path.cwd() / "work") as td:
        path = str(Path(td) / "native.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path, use_scripts=False)
        src = ctx.scene.mar_settings.target
        r = plugin.properties.rig_for(src)
        assert switches() == mixed
        switch("Leg.L", "IK").location.z = 0.12
        ctx.view_layer.update()
        assert (src.pose.bones["足首.L"].head - r.pose.bones["MAR.C.IK_Leg.L"].head).length < 0.0006
        print("REOPEN PASS")
assert bpy.ops.mar.action(task="REMOVE") == {"FINISHED"}
for side, row in native.items():
    for p, n, t in row:
        c = src.pose.bones[p].constraints[n]
        assert not c.mute and c.influence == 1.0 and c.subtarget == t
assert not src.animation_data or not src.animation_data.drivers
print("PASS Sandrone native, hand IK, mesh, mixed modes, cleanup")
