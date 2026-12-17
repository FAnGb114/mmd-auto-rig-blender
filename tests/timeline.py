"""Exercise the real timeline operator and re-evaluate old, switch and future frames."""

import sys
import tempfile
from pathlib import Path

import bpy
from mathutils import Vector

if not bpy.app.background:
    raise RuntimeError("Background test only")
sys.dont_write_bytecode = True
here = Path(__file__).resolve().parent
sys.path.insert(0, str(here))
import fixture

if "--installed" in sys.argv:
    import addon_utils

    plugin = addon_utils.enable("MMD_Auto_Rig", default_set=False, persistent=True)
else:
    sys.path.insert(0, str(here.parent))
    import MMD_Auto_Rig as plugin

    plugin.register()
from MMD_Auto_Rig.pose_match import Limb
from MMD_Auto_Rig.switch_keys import at, capture, curves, find
from MMD_Auto_Rig.utils import distance

ctx = bpy.context
sc = ctx.scene
existing = next((o for o in sc.objects if o.type == "ARMATURE" and not o.get("mar_uid")), None)
src = existing or fixture.make()
sc.mar_settings.target = src
sc.tool_settings.use_keyframe_insert_auto = False
r = plugin.properties.rig_for(src)
if r is None:
    assert bpy.ops.mar.action(task="GENERATE") == {"FINISHED"}
    r = ctx.active_object
else:
    print("EXISTING", r.get("mar_version"))
print(
    "VERSION",
    plugin.bl_info["version"],
    bpy.app.version_string,
    src.name,
    "installed" if "--installed" in sys.argv else "source",
)
assert plugin.bl_info["version"] == (1, 2, 0)
tags = ("Arm.L", "Leg.L", "Arm.R", "Leg.R")
if not existing:
    for tag in tags:
        r["IK_" + tag] = 1.0
    r.update_tag()
# A real curve outside all switch chains must not acquire keys, or even changed handles.
g = r.pose.bones["MAR.C.global"]
g.location = (0.02, 0.03, 0.06)
g.rotation_euler.z = 0.18
g.keyframe_insert(data_path="location", frame=1)
g.keyframe_insert(data_path="rotation_euler", frame=1)
ctx.view_layer.update()


def frame(n):
    sc.frame_set(n)
    ctx.view_layer.update()


def all_keys():
    return {(f.data_path, f.array_index): capture(f) for f in curves(r)}


def snap(tag, mode):
    before = all_keys()
    limb = Limb(ctx, r, tag)
    assert bpy.ops.mar.switch(limb=tag, mode=mode) == {"FINISHED"}
    after = all_keys()
    touched = [p for p in after if before.get(p) != after[p]]
    names = [p.name for p in limb.fk + [limb.target, limb.aux]] + [
        "MAR.M.Match." + k for k in limb.roles[:2]
    ]
    props = {f'["IK_{tag}"]'}
    if limb.leg:
        names.append("MAR.C.FootRoll." + limb.side)
        props.update(f'["{prefix}{limb.side}"]' for prefix in ("ToeLift_", "HeelLift_"))
    for path, index in touched:
        assert path in props or any(
            path.startswith('pose.bones["' + name + '"].') for name in names
        ), path
        assert not path.endswith(".scale")
    assert set(before) <= set(after)
    assert not src.animation_data or not src.animation_data.action
    assert (f'["IK_{tag}"]', 0) in touched
    return limb, len(touched)


def pose(tag):
    limb = Limb(ctx, r, tag)
    return [p.matrix.copy() for p in limb.source]


def diff(a, b):
    return max(distance(i, j) for i, j in zip(a, b))


def history(tag, until):
    data = {}
    for n in (1, 5, 9, 11, 12, 14, 18, 21, 23, 24, 25):
        if n < until:
            frame(n)
            data[n] = pose(tag)
    frame(until)
    return data


def compare(tag, saved):
    err = 0
    for n, mat in saved.items():
        frame(n)
        err = max(err, diff(mat, pose(tag)))
    return err


def run(tag, span):
    key = "IK_" + tag
    mode = '["' + key + '"]'
    frame(1)
    goal = r.pose.bones["MAR.C." + key]
    goal.keyframe_insert(data_path="location", frame=1)
    goal.keyframe_insert(data_path="rotation_euler", frame=1)
    frame(12)
    goal.location = Vector((0, -0.08, 0.14))
    if not existing and tag.startswith("Arm"):
        goal.location.x = -0.18 if tag.endswith("L") else 0.18
    goal.rotation_euler.z = 0.21
    goal.keyframe_insert(data_path="location", frame=12)
    goal.keyframe_insert(data_path="rotation_euler", frame=12)
    if tag.startswith("Leg"):
        r["ToeLift_" + tag[-1]] = 0.25
        r.update_tag()
    prior = history(tag, 12)
    initial, used = snap(tag, "FK")
    assert r[key] == 0
    f = find(r, mode, 0)
    assert at(f, 11).interpolation == "CONSTANT" and at(f, 12).co.y == 0
    before = all_keys()
    assert bpy.ops.mar.switch(limb=tag, mode="FK") == {"FINISHED"} and all_keys() == before
    err1 = compare(tag, prior)
    assert err1 < 0.0002, (tag, "early IK changed", err1)
    assert r[key] == 1.0
    for n in (12, 13):
        frame(n)
        assert r[key] == 0.0
        assert diff(initial.desired, pose(tag)) < 0.0003, (tag, n, initial.error())
    frame(21)
    for p, axis, v in zip(initial.fk, "zxz", (0.34, 0.38, 0.22)):
        setattr(p.rotation_euler, axis, getattr(p.rotation_euler, axis) + v)
        p.keyframe_insert(data_path="rotation_euler", frame=21)
    ctx.view_layer.update()
    assert initial.error()[0] > 0.01
    saved = history(tag, 25)
    sc.mar_settings.transition_frames = span
    aim, used2 = snap(tag, "IK")
    err2 = compare(tag, saved)
    print("HISTORY", tag, err1, err2)
    assert err2 < 0.0003, (tag, "earlier pose changed", err2)
    assert r[key] == 0.0
    errs = []
    weights = []
    for n in range(25, 27 + span):
        frame(n)
        errs.append(aim.error())
        weights.append(round(r[key], 4))
    assert weights[-2:] == [1.0, 1.0] and weights == sorted(weights)
    if span:
        assert weights[0] == 0
        if not aim.native:
            assert 0 < weights[1] < 1
    peak = max(e[0] for e in errs)
    print(
        "MATCH",
        tag,
        "frames",
        span,
        "weights",
        weights,
        "paths",
        used,
        used2,
        "IK_to_FK",
        diff(initial.desired, saved[12]),
        "FK_to_IK_peak",
        peak,
        "last",
        errs[-1],
    )
    assert peak < 0.0015, (tag, errs)
    if not aim.native:
        assert max(x[1] for x in errs) < 0.0006
        assert max(x[2] for x in errs) < 0.2
    frame(38)
    p = aim.source[2]
    pos = p.head.copy()
    goal.location.y += 0.04
    goal.keyframe_insert(data_path="location", frame=38)
    ctx.view_layer.update()
    assert (p.head - pos).length > 0.01
    frame(40)
    last, count = snap(tag, "FK")
    assert last.error()[0] < 0.0003
    frame(39)
    assert r[key] == 1.0
    frame(40)
    assert r[key] == 0.0
    assert last.error()[0] < 0.0003


for i, tag in enumerate(tags):
    run(tag, 0 if i < 2 else 5)
print("KEYS", len(curves(r)), "curves")
# Test failure without touching the action or the original pose.
frame(45)
safety = all_keys()
old = pose("Arm.L")
blocked = find(r, '["IK_Arm.L"]', 0)
blocked.lock = True
try:
    Limb(ctx, r, "Arm.L").apply(True, 0)
    raise AssertionError("did not stop at locked channel")
except ValueError as e:
    assert "锁定" in str(e)
finally:
    blocked.lock = False
assert all_keys() == safety and diff(old, pose("Arm.L")) < 0.0001
print("LOCK rollback PASS")
if "--roundtrip" in sys.argv:
    active_name = r.name
    check = {}
    for n in (11, 12, 24, 25, 27, 30, 40):
        frame(n)
        check[n] = [(r["IK_" + t], pose(t)) for t in tags]
    scratch = Path.cwd() / "work"
    scratch.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch) as directory:
        path = str(Path(directory) / "SwitchCheck.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path, use_scripts=False)
        sc = ctx.scene
        r = bpy.data.objects[active_name]
        for n, expected in check.items():
            frame(n)
            for tag, (w, mat) in zip(tags, expected):
                assert abs(r["IK_" + tag] - w) < 1e-5
                assert diff(mat, pose(tag)) < 0.0003
    print("REOPEN 7 frames x 4 limbs PASS")
print("TIMELINE PASS")
