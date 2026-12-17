"""Headless only. Use a clean Blender process. No files are saved by this script."""

import json
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

if not bpy.app.background:
    raise RuntimeError("For a separate background process only")
sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import fixture
import MMD_Auto_Rig as plugin
from MMD_Auto_Rig import compatibility, rig_generator, skeleton_scanner
from MMD_Auto_Rig.properties import rig_for
from MMD_Auto_Rig.utils import CTRL, capture, distance

ctx = bpy.context


def op(task):
    assert bpy.ops.mar.action(task=task) == {"FINISHED"}, task


def update(r):
    r.update_tag()
    ctx.view_layer.update()


def details(obj):
    return {
        p.name: (
            p.parent.name if p.parent else "",
            p.bone.use_connect,
            p.bone.use_deform,
            tuple(tuple(row) for row in p.bone.matrix_local),
            p.bone.length,
            [
                (
                    c.name,
                    c.type,
                    c.mute,
                    c.influence,
                    getattr(c, "subtarget", ""),
                    getattr(c, "target", None),
                )
                for c in p.constraints
            ],
        )
        for p in obj.pose.bones
    }


def objects(src):
    return [
        o
        for o in ctx.scene.objects
        if o.type == "MESH" and any(m.type == "ARMATURE" and m.object == src for m in o.modifiers)
    ]


def weight_info(meshes):
    return [
        (
            o.name,
            tuple((m.name, m.type, getattr(m, "object", None)) for m in o.modifiers),
            tuple(g.name for g in o.vertex_groups),
            hash(tuple(tuple((e.group, e.weight) for e in v.groups) for v in o.data.vertices)),
        )
        for o in meshes
    ]


def coords(meshes):
    deps = ctx.evaluated_depsgraph_get()
    out = []
    for o in meshes:
        e = o.evaluated_get(deps)
        mesh = e.to_mesh()
        try:
            flat = np.empty(3 * len(mesh.vertices), dtype=np.float32)
            mesh.vertices.foreach_get("co", flat)
            out.append(flat.reshape(-1, 3))
        finally:
            e.to_mesh_clear()
    return np.concatenate(out)


def error(obj, pose):
    return max(distance(p.matrix, pose[p.name]) for p in obj.pose.bones)


def check_ik(src, r, m):
    stats = {}
    for side in ("L", "R"):
        for limb, parts in [
            ("Arm", ("arm", "elbow", "wrist")),
            ("Leg", ("thigh", "knee", "ankle")),
        ]:
            op("RESET")
            keys = [k + "." + side for k in parts]
            a, b, c = [src.pose.bones[m[k]] for k in keys]
            tag = limb + "." + side
            key = "IK_" + tag
            goal = r.pose.bones[CTRL + key]
            native = limb == "Leg" and side in json.loads(r.get("mar_native", "{}"))
            pole = r.pose.bones.get(CTRL + "Pole_" + tag)
            assert bpy.ops.mar.switch(match_pose=False, limb=tag, mode="FK") == {"FINISHED"}
            start = c.head.copy()
            goal.location = (a.head - start) * 0.27
            update(r)
            assert (c.head - start).length < 0.0002, "FK must ignore IK target"
            assert bpy.ops.mar.switch(match_pose=False, limb=tag, mode="IK") == {"FINISHED"}
            assert r.data.bones.active.name == goal.name
            gap = (c.head - goal.head).length
            assert gap < 0.0005, (key, "goal", gap)
            old = b.head.copy()
            if native:
                assert not pole
                delta = None
            else:
                pole.location = Vector((0.4, 0, 0.45))
                update(r)
                delta = (b.head - old).length
                assert delta > 0.002, (key, "pole", delta)
            assert (c.head - goal.head).length < 0.0005
            if limb == "Leg":
                for lift in ("HeelLift_", "ToeLift_"):
                    prev = c.matrix.copy()
                    r[lift + side] = 0.6
                    update(r)
                    assert distance(prev, c.matrix) > 0.05, lift
                    assert (c.head - prev.translation).length > 0.003, lift
                    r[lift + side] = 0.0
                    update(r)
                before = c.matrix.copy()
                r.pose.bones[CTRL + "FootRoll." + side].rotation_euler.x = 0.24
                update(r)
                assert distance(before, c.matrix) > 0.05, "foot rotation"
            assert bpy.ops.mar.switch(match_pose=False, limb=tag, mode="FK") == {"FINISHED"}
            assert (c.head - start).length < 0.0002, "return to FK"
            stats[tag] = [round(gap, 8), round(delta, 6) if delta else "native"]
    op("RESET")
    print("IK [gap,pole_delta]", stats)


def check_fingers(src, r, m):
    for s, other in [("L", "R"), ("R", "L")]:
        for name in ("thumb", "index", "middle", "ring", "little"):
            key = "Curl_" + name + "." + s
            end = src.pose.bones[m[name + "3." + s]]
            opposite = src.pose.bones[m[name + "3." + other]]
            old = end.tail.copy()
            still = opposite.tail.copy()
            for value in (0.82, -0.27):
                r[key] = value
                update(r)
                assert (end.tail - old).length > 0.001, (key, value)
                assert (opposite.tail - still).length < 0.0001, "hands not independent"
            r[key] = 0.0
            update(r)
            assert (end.tail - old).length < 0.0001
    print("FINGERS 10/10")


def failures(src, m):
    bags = details(src)
    wrong = dict(m)
    wrong["wrist.L"] = m["ankle.L"]
    assert skeleton_scanner.check(src, wrong)[0]
    wrong["wrist.L"] = "Hair.L"
    assert skeleton_scanner.check(src, wrong)[0]
    active = src.pose.bones[m["elbow.L"]].constraints.new("IK")
    active.chain_count = 2
    active.name = "Fixture.IK"
    try:
        rig_generator.generate(ctx, src, m, "BASIC", "BLOCK")
        raise AssertionError("must block")
    except ValueError as exc:
        assert "IK" in str(exc)
    assert not active.mute and not rig_for(src)
    active.mute = True
    rig_generator.generate(ctx, src, m, "BASIC", "PAUSE")
    op("REMOVE")
    assert active.mute
    src.pose.bones[m["elbow.L"]].constraints.remove(active)
    assert bags == details(src)
    print("VALIDATION duplicate / protected / IK block / previously muted OK")
    # Simulate an exception after constraints were attached. All owned IDs must roll back.
    validator = compatibility.validate_pose
    original = set(bpy.data.objects.keys())

    def fail(*args):
        raise RuntimeError("test rollback")

    compatibility.validate_pose = fail
    try:
        rig_generator.generate(ctx, src, m, "ADVANCED", "PAUSE")
    except RuntimeError as exc:
        assert str(exc) == "test rollback"
    else:
        raise AssertionError("generation did not stop")
    finally:
        compatibility.validate_pose = validator
    assert bags == details(src) and set(bpy.data.objects.keys()) == original
    print("ROLLBACK after bind OK")


def run():
    plugin.register()
    s = ctx.scene.mar_settings
    existing = [o for o in ctx.scene.objects if o.type == "ARMATURE"]
    assert len(existing) <= 1, "Use a file with exactly one unmodified MMD armature"
    src = existing[0] if existing else fixture.make()
    assert rig_for(src) is None
    s.target = src
    op("SCAN")
    op("CHECK")
    m = skeleton_scanner.mapping(s, src)
    assert len(m) >= 54 and not skeleton_scanner.check(src, m)[0]
    if not existing:
        assert m["elbow.L"] == "Joint03" and s.mapping["elbow.L"].evidence == "CHAIN"
        s.mapping["elbow.L"].bone = ""
        assert "elbow.L" not in skeleton_scanner.mapping(s, src)
        s.mapping["elbow.L"].bone = "Joint03"
        failures(src, m)
    else:
        assert m["arm.L"] == "腕.L" and m["knee.R"] == "ひざ.R"
        assert m["thumb1.L"] == "親指０.L" and m["little3.R"] == "小指３.R"
    ctx.view_layer.update()
    records = details(src)
    pose = capture(src)
    meshes = objects(src)
    weights = weight_info(meshes)
    base = coords(meshes)
    assert len(base) > 0
    print("INPUT", bpy.app.version_string, src.name, len(m), len(records), len(meshes), len(base))
    original = set(bpy.data.objects.keys())
    for preset in ("BASIC", "ADVANCED", "ANIMATION"):
        s.preset = preset
        op("GENERATE")
        rig = rig_for(src)
        assert rig and rig != src and rig.data != src.data and rig.mode == "POSE"
        assert all(not b.use_deform for b in rig.data.bones)
        assert all(p.custom_shape for p in rig.pose.bones if p.name.startswith(CTRL))
        assert all(b.name not in src.data.bones for b in rig.data.bones)
        assert not rig.data.collections["Mechanism"].is_visible
        if preset == "BASIC":
            assert not rig.get("mar_ik") and not rig.get("mar_fingers")
            assert error(src, pose) < 0.0002
            assert np.max(np.linalg.norm(coords(meshes) - base, axis=1)) < 0.0002
            op("IK")
            op("FINGERS")
            op("IK")
            op("FINGERS")
        if preset == "ANIMATION":
            assert not rig.data.collections["Fingers"].is_visible
        after = details(src)
        paused = json.loads(rig["mar_paused"])
        native = json.loads(rig.get("mar_native", "{}"))
        targets = {sub for row in native.values() for _, _, sub in row}
        for name in records.keys() - set(m.values()) - targets:
            assert records[name] == after[name], (name, records[name], after[name])
        assert len(compatibility.conflicts(src, m.values())) == 2 * len(native)
        if existing:
            assert set(native) == {"L", "R"} and not paused
            assert sum(c.type == "IK" for p in rig.pose.bones for c in p.constraints) == 2
        op("GENERATE")
        assert rig_for(src) == rig and after == details(src)
        assert sum(o.get("mar_source") == src for o in bpy.data.objects) == 1
        matrix_error = error(src, pose)
        vertex_error = float(np.max(np.linalg.norm(coords(meshes) - base, axis=1)))
        print(
            "BIND",
            preset,
            "bones",
            len(rig.data.bones),
            "paused",
            len(paused),
            "matrix",
            matrix_error,
            "mesh",
            vertex_error,
        )
        assert matrix_error < 0.0002 and vertex_error < 0.0002
        rig.pose.bones[CTRL + "global"].location.z = 0.22
        update(rig)
        assert abs(src.pose.bones[m["head"]].head.z - pose[m["head"]].translation.z - 0.22) < 0.0001
        assert float(np.max(np.abs(coords(meshes) - base))) > 0.1
        op("RESET")
        bpy.ops.mar.switch(match_pose=False, limb="Arm.L", mode="FK")
        rig.pose.bones[CTRL + "arm.L"].rotation_euler.z = 0.5
        update(rig)
        assert (src.pose.bones[m["wrist.L"]].head - pose[m["wrist.L"]].translation).length > 0.05
        op("RESET")
        assert error(src, pose) < 0.0002
        check_ik(src, rig, m)
        check_fingers(src, rig, m)
        assert all(f.driver.is_valid for f in rig.animation_data.drivers)
        assert weights == weight_info(meshes)
        rig.pose.bones[CTRL + "center"].location.x = 0.3
        update(rig)
        op("REMOVE")
        assert details(src) == records and weights == weight_info(meshes)
        assert not src.animation_data or not src.animation_data.drivers
        assert set(bpy.data.objects.keys()) == original
        err = error(src, pose)
        v_err = float(np.max(np.linalg.norm(coords(meshes) - base, axis=1)))
        print("RESTORE", preset, err, v_err)
        assert err < 0.0002 and v_err < 0.0002
    plugin.unregister()
    print("PASS", bpy.app.version_string, src.name)


run()
