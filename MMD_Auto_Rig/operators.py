import traceback

import bpy

from . import rig_generator as gen
from . import skeleton_scanner as scanner
from .properties import is_source, rig_for, source


class MAR_OT_action(bpy.types.Operator):
    bl_idname = "mar.action"
    bl_label = "MMD Auto Rig"
    bl_options = {"REGISTER", "UNDO"}
    task: bpy.props.StringProperty(options={"HIDDEN", "SKIP_SAVE"})

    def invoke(self, context, event):
        if self.task == "REMOVE":
            return context.window_manager.invoke_confirm(
                self, event, title="移除控制骨架及其控制动画？", confirm_text="移除"
            )
        return self.execute(context)

    def execute(self, context):
        s = context.scene.mar_settings
        try:
            if self.task == "ACTIVE":
                if not is_source(context.active_object):
                    raise ValueError("请选择原始 Armature")
                s.target = context.active_object
                return {"FINISHED"}
            obj = source(context)
            if not is_source(obj) or obj.name not in context.view_layer.objects:
                raise ValueError("请在当前视图层选择原始 Armature")
            if context.mode not in {"OBJECT", "POSE"}:
                raise ValueError("请先退出编辑模式")
            if self.task == "SCAN":
                m = scanner.populate(s, obj)
                self.report({"INFO"}, f"{obj.name} · {s.count} bones · {len(m)} mapped")
            elif self.task == "CHECK":
                errors, notes = scanner.check(obj, scanner.mapping(s, obj))
                s.report = "\n".join(errors + notes) or "检查通过"
                self.report({"WARNING" if errors or notes else "INFO"}, s.report)
            else:
                rig = rig_for(obj)
                if self.task == "GENERATE":
                    gen.generate(context, obj, scanner.mapping(s, obj), s.preset, s.policy)
                    self.report({"INFO"}, "已选中现有控制骨架" if rig else "控制骨架已生成")
                elif not rig:
                    raise ValueError("请先生成 Control Rig")
                elif self.task in {"IK", "FINGERS"}:
                    added = gen.upgrade(context, obj, rig, self.task.lower())
                    self.report({"INFO"}, "已添加控制器" if added else "控制器已存在")
                elif self.task == "REMOVE":
                    missed = gen.remove(context, obj, rig)
                    if missed:
                        self.report({"WARNING"}, "原 IK 已重命名或缺失 · " + ", ".join(missed))
                elif self.task == "RESET":
                    gen.reset(context, rig)
                else:
                    raise ValueError("未知操作")
        except Exception as exc:
            traceback.print_exc()
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        return {"FINISHED"}


class MAR_OT_switch(bpy.types.Operator):
    bl_idname = "mar.switch"
    bl_label = "切换 IK/FK"
    bl_description = "匹配当前一侧的姿势并为对应控制器和模式自动打帧。重复点击只选骨"
    match_pose: bpy.props.BoolProperty(default=True, options={"HIDDEN", "SKIP_SAVE"})
    bl_options = {"UNDO"}
    limb: bpy.props.EnumProperty(items=[(s, s, "") for s in ("Arm.L", "Arm.R", "Leg.L", "Leg.R")])
    mode: bpy.props.EnumProperty(
        items=[("IK", "IK", ""), ("FK", "FK", ""), ("TOE", "脚尖", "选择原生脚尖的控制器")]
    )

    def execute(self, context):
        from .utils import CTRL, activate

        r = rig_for(source(context))
        key = "IK_" + self.limb
        if context.mode not in {"POSE", "OBJECT"} or not r or key not in r:
            self.report({"ERROR"}, "请先生成 IK 系统并退出编辑模式")
            return {"CANCELLED"}
        side = self.limb[-1]
        fk = ("arm." if self.limb.startswith("Arm") else "thigh.") + side
        name = CTRL + {"IK": key, "FK": fk, "TOE": "IK_Toe." + side}[self.mode]
        if name not in r.pose.bones or not r.visible_get():
            self.report({"ERROR"}, "控制器缺失或骨架不可见")
            return {"CANCELLED"}
        if context.active_object != r or r.mode != "POSE":
            activate(context, r, "POSE")
        if self.mode != "TOE":
            ik = self.mode == "IK"
            if not self.match_pose:
                r[key] = float(ik)
                r.update_tag()
            elif abs(r[key] - float(ik)) > 1e-6:
                from .pose_match import Limb

                try:
                    frames = context.scene.mar_settings.transition_frames if ik else 0
                    pose = Limb(context, r, self.limb)
                    gap, joint, angle = pose.apply(ik, frames)
                except Exception as exc:
                    if not isinstance(exc, ValueError):
                        traceback.print_exc()
                    self.report({"ERROR"}, str(exc))
                    return {"CANCELLED"}
                if frames:
                    self.report(
                        {"INFO"},
                        f"已匹配 · 第 {context.scene.frame_current + frames} 帧完成 IK 过渡",
                    )
                elif ik and (angle > 2.0 or joint > pose.length * 0.01):
                    self.report(
                        {"WARNING"}, f"已对齐末端，关节朝向差 {angle:.1f}°，可撤销并设置过渡帧数"
                    )
                else:
                    self.report({"INFO"}, "已匹配当前肢体并打帧")
        r.data.collections["FK" if self.mode == "FK" else "IK"].is_visible = True
        for p in r.pose.bones:
            bone = p if hasattr(p, "select") else p.bone
            bone.select = p.name == name
        r.data.bones.active = r.data.bones[name]
        context.view_layer.update()
        return {"FINISHED"}


CLASSES = (MAR_OT_action, MAR_OT_switch)
