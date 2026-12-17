import json

import bpy

from .bone_mapping import CORE, FINGERS, GROUPS, LABELS
from .properties import rig_for, source


def sliders(layout, rig, s):
    box = layout.box()
    box.label(text="动画控制", icon="POSE_HLT")
    visibility = box.row(align=True)
    for name in ("Body", "FK", "IK", "Fingers"):
        col = rig.data.collections.get(name)
        if col and col.bones:
            visibility.prop(col, "is_visible", text=name, toggle=True)
    native = json.loads(rig.get("mar_native", "{}"))
    if rig.get("mar_ik") or native:
        box.label(text="IK / FK · 匹配姿势并自动打帧")
        box.prop(s, "transition_frames")
        if s.transition_frames:
            box.label(text="从当前帧开始 · 结束帧由 IK 接管")
        else:
            box.label(text="0 帧 · 在当前帧交接")
        for limb, label in (("Arm", "手"), ("Leg", "脚")):
            for side, hand in (("L", "左"), ("R", "右")):
                tag = limb + "." + side
                key = "IK_" + tag
                if key not in rig:
                    continue
                original = limb == "Leg" and side in native
                row = box.row(align=True)
                row.label(text=hand + label + (" · 原生" if original else ""))
                for mode, value in (("FK", 0.0), ("IK", 1.0)):
                    op = row.operator("mar.switch", text=mode, depress=rig[key] == value)
                    op.limb = tag
                    op.mode = mode
                if original:
                    sub = row.row(align=True)
                    sub.enabled = rig[key] > 0
                    op = sub.operator("mar.switch", text="脚尖")
                    op.limb = tag
                    op.mode = "TOE"
        if s.show_mix:
            for limb, label in (("Arm", "手"), ("Leg", "脚")):
                row = box.row(align=True)
                for side, hand in (("L", "左"), ("R", "右")):
                    key = f"IK_{limb}.{side}"
                    if key in rig:
                        row.prop(rig, f'["{key}"]', text=hand + label, slider=True)
        box.prop(s, "show_mix", text="显示 IK 权重和关键帧属性")
        for key, label in (("ToeLift_", "脚尖"), ("HeelLift_", "脚跟")):
            row = box.row(align=True)
            for side in ("L", "R"):
                if key + side in rig:
                    sub = row.row(align=True)
                    sub.enabled = rig["IK_Leg." + side] > 0
                    sub.prop(rig, f'["{key + side}"]', text=label + " " + side, slider=True)
    if not rig.get("mar_ik"):
        action(box, "IK", "Generate IK/FK", "CON_KINEMATIC")
    if rig.get("mar_fingers"):
        box.row().prop(s, "hand", expand=True)
        for name, label in zip(FINGERS, ["拇指", "食指", "中指", "无名指", "小指"]):
            key = f"Curl_{name}.{s.hand}"
            if key in rig:
                box.prop(rig, f'["{key}"]', text=label, slider=True)
    else:
        action(box, "FINGERS", "Generate Finger Controls", "HAND")


def action(layout, task, text, icon="NONE"):
    layout.operator("mar.action", text=text, icon=icon).task = task


class MAR_PT_main(bpy.types.Panel):
    bl_label = "MMD Auto Rig"
    bl_idname = "MAR_PT_main"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "MMD Auto Rig"

    def draw(self, context):
        s = context.scene.mar_settings
        obj = source(context)
        layout = self.layout
        layout.label(text="Select Armature", icon="ARMATURE_DATA")
        row = layout.row(align=True)
        row.prop(s, "target", text="")
        action(row, "ACTIVE", "", "EYEDROPPER")
        if not obj:
            layout.label(text="选中原始 Armature 即可开始")
            return
        layout.label(text=obj.name, icon="OUTLINER_OB_ARMATURE")
        rig = rig_for(obj)
        row = layout.row(align=True)
        action(row, "SCAN", "Scan Skeleton", "VIEWZOOM")
        action(row, "CHECK", "Check Skeleton", "CHECKMARK")
        if s.scanned == obj:
            box = layout.box()
            mapped = sum(bool(i.bone) for i in s.mapping)
            box.label(text=f"{s.count} 骨 · 匹配 {mapped}/{len(s.mapping)} · IK {s.ik_count}")
            box.label(text=f"未映射 {s.count - mapped} 骨 · 保护名称 {s.protected_count}")
            missing = ", ".join(i.name for i in s.mapping if not i.bone and i.name in CORE)
            if missing:
                box.label(text="核心缺失 · 查看未识别", icon="ERROR")
            for line in s.report.splitlines():
                box.label(text=line)
        layout.separator()
        if not rig:
            layout.prop(s, "preset")
            layout.label(text="自动保留成对的足与脚尖 IK", icon="INFO")
            layout.prop(s, "policy")
            action(layout, "GENERATE", "Generate Rig", "ARMATURE_DATA")
        else:
            layout.label(text=rig.name, icon="POSE_HLT")
            action(layout, "GENERATE", "选择控制骨架", "RESTRICT_SELECT_OFF")
            n = len(json.loads(rig.get("mar_paused", "[]")))
            if n:
                layout.label(text=f"临时暂停 {n} 个 IK · 移除时恢复", icon="INFO")
            if not rig.get("mar_version"):
                layout.label(text="旧版绑定 · 备份后移除并重新生成", icon="ERROR")
            sliders(layout, rig, s)
            action(layout, "RESET", "Reset Pose", "LOOP_BACK")
            action(layout, "REMOVE", "Remove Control Rig", "TRASH")


class MAR_PT_mapping(bpy.types.Panel):
    bl_label = "Skeleton Mapping"
    bl_idname = "MAR_PT_mapping"
    bl_parent_id = "MAR_PT_main"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "MMD Auto Rig"
    bl_options = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, context):
        obj = source(context)
        return obj is not None and context.scene.mar_settings.scanned == obj

    def draw(self, context):
        s = context.scene.mar_settings
        obj = source(context)
        layout = self.layout
        layout.prop(s, "page")
        layout.prop_search(s, "inspect_bone", obj.data, "bones", text="查看原骨")
        p = obj.pose.bones.get(s.inspect_bone)
        if p:
            box = layout.box()
            parent = p.parent.name if p.parent else "—"
            box.label(text=f"父级 {parent} · 长 {p.bone.length:.4f}")
            box.label(
                text="连接" if p.bone.use_connect else "未连接",
                icon="CHECKMARK" if p.bone.use_deform else "BONE_DATA",
            )
            box.label(text="Deform · " + ("是" if p.bone.use_deform else "否"))
            box.label(text="Head  " + "  ".join(f"{v:.3f}" for v in p.bone.head_local))
            box.label(text="Tail    " + "  ".join(f"{v:.3f}" for v in p.bone.tail_local))
            for c in p.constraints:
                box.label(text=("暂停 · " if c.mute else "") + c.name + " / " + c.type)
        if s.page == "EXTRA":
            used = {i.bone for i in s.mapping}
            extra = [b.name for b in obj.data.bones if b.name not in used]
            start = min(s.offset, max(0, len(extra) - 1))
            layout.prop(s, "offset", text=f"共 {len(extra)} 根 · 起始行 (0 起)")
            for name in extra[start : start + 12]:
                layout.label(text=name, icon="BONE_DATA")
            return
        rig = rig_for(obj)
        layout.label(text="使用生成时的映射 · 移除后可编辑" if rig else "重新扫描会重置手动映射")
        col = layout.column(align=True)
        col.enabled = not rig
        for item in s.mapping:
            if item.bone if s.page == "MISSING" else item.name not in GROUPS[s.page]:
                continue
            row = col.row(align=True)
            row.alert = not item.bone and item.name in CORE
            mark = (
                "?"
                if not item.bone
                else (
                    "*"
                    if item.bone != item.automatic
                    else ("≈" if item.evidence == "CHAIN" else "")
                )
            )
            row.prop_search(item, "bone", obj.data, "bones", text=mark + LABELS[item.name])
        layout.label(text="? 未匹配   ≈ 结构推断   * " + ("已绑定" if rig else "手动"))


CLASSES = (MAR_PT_main, MAR_PT_mapping)
