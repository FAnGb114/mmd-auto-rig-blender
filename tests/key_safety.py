"""First action, adjacent handoffs, overlap protection and atomic rollback."""

import sys
from pathlib import Path

import bpy
from mathutils import Vector

if not bpy.app.background:
    raise RuntimeError("Background only")
folder = Path(__file__).resolve().parent
sys.path[:0] = [str(folder.parent), str(folder)]
sys.dont_write_bytecode = True
import fixture
import MMD_Auto_Rig as plugin
from MMD_Auto_Rig import switch_keys as keys
from MMD_Auto_Rig.pose_match import Limb

plugin.register()
ctx = bpy.context
src = fixture.make()
ctx.scene.mar_settings.target = src
ctx.scene.tool_settings.use_keyframe_insert_auto = False
assert bpy.ops.mar.action(task="GENERATE") == {"FINISHED"}
r = ctx.active_object
tag = "Arm.L"
key = "IK_" + tag


def stamp():
    return {(f.data_path, f.array_index): keys.capture(f) for f in keys.curves(r)}


assert not r.animation_data.action
ctx.scene.frame_set(1)
assert bpy.ops.mar.switch(limb=tag, mode="IK") == {"FINISHED"}
assert r.animation_data.action and r[key] == 1.0
ctx.scene.frame_set(2)
p = r.pose.bones["MAR.C.IK_Arm.L"]
p.location = Vector((-0.2, 0.09, -0.08))
ctx.view_layer.update()
old = Limb(ctx, r, tag)
assert bpy.ops.mar.switch(limb=tag, mode="FK") == {"FINISHED"}
ctx.scene.frame_set(3)
fk = r.pose.bones["MAR.C.elbow.L"]
fk.rotation_euler.y += 0.34
ctx.view_layer.update()
target = Limb(ctx, r, tag)
assert bpy.ops.mar.switch(limb=tag, mode="IK") == {"FINISHED"}
for n, weight in [(0, 0.0), (1, 1.0), (2, 0.0), (3, 1.0), (4, 1.0)]:
    ctx.scene.frame_set(n)
    assert r[key] == weight, (n, r[key])
    if n == 2:
        assert max(old.error()[:2]) < 0.0003 and old.error()[2] < 0.2, old.error()
    if n == 3:
        assert max(target.error()[:2]) < 0.0003 and target.error()[2] < 0.2, target.error()
print("NEW ACTION + ADJACENT + UNKEYED EDIT PASS")
ctx.scene.frame_set(10)
assert bpy.ops.mar.switch(limb=tag, mode="FK") == {"FINISHED"}
p.keyframe_insert(data_path="location", frame=16)
ctx.scene.frame_set(14)
preserved = stamp()
try:
    Limb(ctx, r, tag).apply(True, 4)
except ValueError as e:
    assert "过渡范围" in str(e)
else:
    raise AssertionError("expected collision")
assert stamp() == preserved and r[key] == 0
print("FUTURE KEY COLLISION PASS")
original = keys.put
counter = 0


def fail(f, frame, value, interp):
    global counter
    counter += 1
    if counter == 4:
        raise RuntimeError("rollback")
    return original(f, frame, value, interp)


keys.put = fail
try:
    Limb(ctx, r, tag).apply(True, 0)
except RuntimeError as e:
    assert str(e) == "rollback"
else:
    raise AssertionError("expected injected failure")
finally:
    keys.put = original
assert stamp() == preserved and r[key] == 0
print("PARTIAL WRITE ROLLBACK PASS")
