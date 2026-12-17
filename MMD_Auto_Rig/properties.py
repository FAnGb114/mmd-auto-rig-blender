import bpy
from bpy.props import (
    CollectionProperty,
    EnumProperty,
    IntProperty,
    PointerProperty,
    StringProperty,
)


def is_source(obj):
    return obj is not None and obj.type == "ARMATURE" and not obj.get("mar_uid")


def source(context):
    selected = context.scene.mar_settings.target
    active = context.active_object
    if selected:
        return selected
    if is_source(active):
        return active
    if active and active.type == "ARMATURE":
        return active.get("mar_source")
    return None


def rig_for(src):
    if src is None:
        return None
    rigs = [
        o
        for o in bpy.data.objects
        if o.type == "ARMATURE" and o.get("mar_uid") and o.get("mar_source") == src
    ]
    return rigs[0] if rigs else None


def changed(self, context):
    if context and hasattr(context.scene, "mar_settings"):
        context.scene.mar_settings.report = ""


class MAR_Mapping(bpy.types.PropertyGroup):
    bone: StringProperty(name="原始骨骼", update=changed)
    automatic: StringProperty()
    evidence: StringProperty()


class MAR_Settings(bpy.types.PropertyGroup):
    transition_frames: IntProperty(
        name="FK → IK 过渡帧数",
        min=0,
        max=120,
        default=0,
        description="0 为当帧切换。大于 0 时从当前帧开始过渡，结束帧启用完整 IK",
    )
    show_mix: bpy.props.BoolProperty(default=False)
    target: PointerProperty(
        name="Select Armature", type=bpy.types.Object, poll=lambda self, obj: is_source(obj)
    )
    scanned: PointerProperty(type=bpy.types.Object)
    mapping: CollectionProperty(type=MAR_Mapping)
    inspect_bone: StringProperty(name="查看原骨")
    offset: IntProperty(name="起始行", min=0)
    count: IntProperty()
    protected_count: IntProperty()
    ik_count: IntProperty()
    report: StringProperty()
    page: EnumProperty(
        name="区域",
        items=[
            ("BODY", "身体", ""),
            ("L", "左侧四肢", ""),
            ("R", "右侧四肢", ""),
            ("FL", "左手指", ""),
            ("FR", "右手指", ""),
            ("MISSING", "未识别", ""),
            ("EXTRA", "未映射原骨", ""),
        ],
    )
    preset: EnumProperty(
        name="预设",
        items=[
            ("BASIC", "Basic", "身体和四肢 FK"),
            ("ADVANCED", "Advanced", "含 IK/FK 和手指"),
            ("ANIMATION", "Animation", "含 IK/FK 和手指，精简初始显示，加粗轮廓"),
        ],
        default="ADVANCED",
    )
    policy: EnumProperty(
        name="其他 IK",
        items=[
            ("PAUSE", "临时停用冲突 IK", "仅暂停映射骨上的冲突 IK，移除时恢复"),
            ("BLOCK", "遇到其他冲突则停止", "保留成对的 MMD 足 IK，其他 IK 冲突时停止生成"),
        ],
    )
    hand: EnumProperty(name="手", items=[("L", "左手", ""), ("R", "右手", "")])


CLASSES = (MAR_Mapping, MAR_Settings)
