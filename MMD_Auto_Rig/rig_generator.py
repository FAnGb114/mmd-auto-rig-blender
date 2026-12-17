"""Lifecycle of a control rig. Only owned IDs and exact constraint targets are removed."""

import json
import uuid

import bpy
from mathutils import Matrix

from . import (
    compatibility,
    constraints,
    finger_controls,
    fk_system,
    ik_system,
    native_legs,
)
from .properties import rig_for
from .skeleton_scanner import check
from .utils import CTRL, Builder, activate, capture


def identity_check(rig):
    uid = rig["mar_uid"]
    if sum(o.get("mar_uid") == uid for o in bpy.data.objects) != 1 or rig.data.users > 1:
        raise ValueError("检测到重复或共享控制骨架，已停止。请先检查复制品。")


def remove(context, src, rig, failed=False):
    if not failed:
        identity_check(rig)
        missing = [n for n, c in compatibility.paused_constraints(src, rig) if not c]
        if missing:
            raise ValueError("原 IK 已改名、改目标或缺失，先恢复再移除 · " + ", ".join(missing))
        for row in json.loads(rig.get("mar_native", "{}")).values():
            for owner, label, target in row:
                p = src.pose.bones.get(owner)
                c = p.constraints.get(label) if p else None
                if not c or c.type != "IK" or c.target != src or c.subtarget != target:
                    raise ValueError(f"请先恢复原生 IK · {owner} / {label} → {target}")
        if rig.children:
            raise ValueError("控制骨架有外部子物体，请先解除关联")
    uid = rig["mar_uid"]
    data = rig.data
    if context.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    native_legs.unbind(src, rig)
    constraints.unbind(src, rig)
    missed = compatibility.restore(src, rig)
    bpy.data.objects.remove(rig, do_unlink=True)
    if not data.users:
        bpy.data.armatures.remove(data)
    for obj in list(bpy.data.objects):
        if obj.get("mar_widget") == uid and obj.type == "MESH" and not obj.users:
            mesh = obj.data
            bpy.data.objects.remove(obj)
            if not mesh.users:
                bpy.data.meshes.remove(mesh)
    if src.visible_get():
        activate(context, src)
    context.view_layer.update()
    if not failed:
        compatibility.settle(context, src)
    return missed


def reset(context, rig):
    for p in rig.pose.bones:
        if p.name.startswith((CTRL, "MAR.M.Match.")):
            p.matrix_basis.identity()
    for k in list(rig.keys()):
        if k.startswith(("IK_", "Curl_", "ToeLift_", "HeelLift_")):
            rig[k] = rig.id_properties_ui(k).as_dict().get("default", 0.0)
    rig.update_tag()
    context.view_layer.update()
    compatibility.settle(context, rig["mar_source"])


def generate(context, src, m, preset, policy):
    old = rig_for(src)
    if old:
        identity_check(old)
        activate(context, old, "POSE")
        return old
    errors, _ = check(src, m)
    if errors:
        raise ValueError(" / ".join(errors))
    context.view_layer.update()
    initial = capture(src)
    pose = {key: initial[name] for key, name in m.items()}
    if any(name.startswith(("MAR.C.", "MAR.M.", "MAR.OUT.")) for name in initial):
        raise ValueError("原骨架已占用 MAR 控制骨命名空间")
    if any(
        c.name.startswith("MAR.") and c.type == "COPY_TRANSFORMS" and not c.target
        for p in src.pose.bones
        for c in p.constraints
    ):
        raise ValueError("发现失去目标的 MAR 约束，请先撤销手动删除控制骨架的操作")
    for key, mat in pose.items():
        if mat.is_negative or max(abs(x - 1) for x in mat.to_scale()) > 1e-4:
            raise ValueError("不支持负缩放或非单位姿态骨缩放 · " + m[key])
    uid = uuid.uuid4().hex
    data = bpy.data.armatures.new("MAR.Data." + uid[:8])
    rig = bpy.data.objects.new("MAR.Rig." + src.name, data)
    rig["mar_uid"] = uid
    rig["mar_source"] = src
    rig["mar_preset"] = preset
    rig["mar_map"] = json.dumps(m, ensure_ascii=False)
    rig["mar_bind"] = json.dumps({k: [list(row) for row in mat] for k, mat in pose.items()})
    try:
        context.scene.collection.objects.link(rig)
        rig.parent = src
        rig.show_in_front = True
        rig.hide_render = True
        rig.lock_location = rig.lock_scale = rig.lock_rotation = (True,) * 3
        data.display_type = "WIRE"
        b = Builder(context, src, rig, m, pose)
        native_legs.prepare(b)
        b.start()
        fk_system.build(b)
        native_legs.build(b)
        use_ik = preset != "BASIC" and any(ik_system.chains(b))
        if use_ik:
            ik_system.build(b)
        use_fingers = preset != "BASIC" and any(finger_controls.digits(b))
        if use_fingers:
            finger_controls.build(b)
        b.finish()
        fk_system.setup(b)
        native_legs.setup(b)
        if use_ik:
            ik_system.setup(b)
        if use_fingers:
            finger_controls.setup(b)
        compatibility.pause(src, rig, [m[k] for k in b.outputs], policy)
        constraints.bind(b)
        native_legs.bind(b)
        context.view_layer.update()
        compatibility.validate_pose(src, initial, m)
        activate(context, rig, "POSE")
        return rig
    except Exception:
        remove(context, src, rig, failed=True)
        raise


def upgrade(context, src, rig, feature):
    """Add an optional subsystem in place. Keep existing controls, poses and Actions."""
    identity_check(rig)
    flag = "mar_" + feature
    if rig.get(flag):
        return False
    m = json.loads(rig["mar_map"])
    pose = {k: Matrix(rows) for k, rows in json.loads(rig["mar_bind"]).items()}
    b = Builder(context, src, rig, m, pose)
    b.native = json.loads(rig.get("mar_native", "{}"))
    module = ik_system if feature == "ik" else finger_controls
    if feature == "ik" and not any(ik_system.chains(b)):
        raise ValueError("缺少完整的四肢链，请核对映射")
    if feature == "fingers":
        keys = [k for _, _, keys in finger_controls.digits(b) for k in keys]
        if not keys:
            raise ValueError("缺少手腕或手指映射")
        if compatibility.conflicts(src, [m[k] for k in keys]):
            raise ValueError("手指已有 IK 冲突，请检查原链")
    context.view_layer.update()
    initial = capture(src)
    original = set(rig.data.bones.keys())
    properties = set(rig.keys())

    def curves():
        return list(rig.animation_data.drivers) if rig.animation_data else []

    drivers = {(f.data_path, f.array_index) for f in curves()}
    old_constraints = {(p.name, c.name) for p in rig.pose.bones for c in p.constraints}
    try:
        b.start()
        module.build(b)
        b.finish()
        module.setup(b)
        constraints.bind(b)
        context.view_layer.update()
        compatibility.validate_pose(src, initial, m)
        activate(context, rig, "POSE")
        return True
    except Exception:
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        constraints.unbind(src, rig, only=b.outputs)
        for f in curves():
            if (f.data_path, f.array_index) not in drivers:
                rig.animation_data.drivers.remove(f)
        for p in rig.pose.bones:
            for c in list(p.constraints):
                if (p.name, c.name) not in old_constraints:
                    p.constraints.remove(c)
        for k in set(rig.keys()) - properties:
            del rig[k]
        b.start()
        bones = rig.data.edit_bones
        for name in set(bones.keys()) - original:
            bones.remove(bones[name])
        activate(context, rig, "POSE")
        raise
