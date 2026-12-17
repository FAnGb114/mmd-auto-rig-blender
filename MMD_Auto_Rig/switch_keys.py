"""Narrow animation edits for one IK/FK handoff. Supports legacy and slotted Actions."""

import bpy

EPS = 0.0001


def curves(rig):
    ad = rig.animation_data
    if not ad or not ad.action:
        return None
    action = ad.action
    if not hasattr(action, "layers") or not hasattr(ad, "action_slot"):
        return action.fcurves
    slot = ad.action_slot
    if not slot:
        return None
    for layer in action.layers:
        for strip in layer.strips:
            for bag in getattr(strip, "channelbags", ()):
                if bag.slot_handle == slot.handle:
                    return bag.fcurves
    return None


def find(rig, path, index):
    bag = curves(rig)
    if bag is not None:
        return bag.find(path, index=index)
    return None


def at(f, frame):
    return next((p for p in f.keyframe_points if abs(p.co.x - frame) < EPS), None)


def capture(f):
    return [
        (
            tuple(p.co),
            p.interpolation,
            p.type,
            p.easing,
            p.handle_left_type,
            p.handle_right_type,
            tuple(p.handle_left),
            tuple(p.handle_right),
        )
        for p in f.keyframe_points
    ]


def restore(f, points):
    for index in reversed(range(len(f.keyframe_points))):
        p = f.keyframe_points[index]
        if not any(abs(co[0] - p.co.x) < EPS for co, *_ in points):
            f.keyframe_points.remove(p, fast=True)
    for co, interp, kind, ease, left, right, a, b in points:
        p = at(f, co[0])
        if p is not None:
            p.co = co
            p.interpolation, p.type, p.easing = interp, kind, ease
            p.handle_left_type, p.handle_right_type = left, right
            p.handle_left, p.handle_right = a, b
    f.update()


def put(f, frame, value, interp):
    p = at(f, frame)
    if p is None:
        p = f.keyframe_points.insert(frame, value, options={"FAST"})
    else:
        p.co.y = value
    p.interpolation = interp
    if interp == "BEZIER":
        p.handle_left_type = p.handle_right_type = "AUTO_CLAMPED"
    return p


class SwitchKeys:
    def __init__(self, context, r, key):
        self.ctx, self.r, self.key = context, r, key
        self.frame = context.scene.frame_current
        self.channels = {}
        self.bridges = {}
        self.edits = {}
        ad = r.animation_data
        if context.scene.frame_subframe:
            raise ValueError("请在整数帧切换 IK/FK")
        if ad and (
            ad.use_tweak_mode
            or (ad.use_nla and any(not t.mute and t.strips for t in ad.nla_tracks))
        ):
            raise ValueError("请在单独的活动动作中切换，先退出 NLA 编辑并静音叠加轨道")
        if ad and ad.action:
            action = ad.action
            if action.library or ad.action_blend_type != "REPLACE" or ad.action_influence != 1.0:
                raise ValueError("需使用本地、全权重的替换动作")
            if any(
                o != r
                and o.animation_data
                and o.animation_data.action == action
                and getattr(o.animation_data, "action_slot", None)
                == getattr(ad, "action_slot", None)
                for o in bpy.data.objects
            ):
                raise ValueError("请先将共享动作设为单用户")
        self.drivers = {f.data_path for f in ad.drivers} if ad else set()

    def match(self, p, attr, before):
        path = p.path_from_id(attr)
        for i, (old, new) in enumerate(zip(before, getattr(p, attr))):
            self.channels[path, i] = (old, new)

    def pin_value(self, path, index, value, default=0.0):
        f = find(self.r, path, index)
        if (f and abs(f.evaluate(self.frame) - value) > 1e-6) or (
            not f and abs(value - default) > 1e-5
        ):
            self.edits[path, index] = value
            self.channels[path, index] = (value, value)

    def pin(self, p, attr):
        values = tuple(getattr(p, attr))
        if (
            attr == "rotation_axis_angle"
            and not values[0]
            and not find(self.r, p.path_from_id(attr), 0)
        ):
            return
        for i, value in enumerate(values):
            self.pin_value(
                p.path_from_id(attr), i, value, float(attr == "rotation_quaternion" and i == 0)
            )

    def bridge(self, p, attr, values):
        for i, (start, end) in enumerate(zip(values, getattr(p, attr))):
            pair = (p.path_from_id(attr), i)
            self.bridges[pair] = (start, end)
            self.channels[pair] = (start, end)

    def finish(self, old, new, span):
        mode = f'["{self.key}"]'
        rig = self.r
        n = self.frame
        self.channels[mode, 0] = (old, new)
        changes = {}
        for pair, (before, after) in self.channels.items():
            path, index = pair
            f = find(rig, path, index)
            if path in self.drivers or (
                f
                and (
                    f.lock
                    or f.mute
                    or f.modifiers
                    or f.sampled_points
                    or (f.group and (f.group.lock or f.group.mute))
                )
            ):
                raise ValueError("通道被锁定、静音或由其它系统控制 · " + path)
            if span and f and any(n + EPS < p.co.x <= n + span + EPS for p in f.keyframe_points):
                raise ValueError("过渡范围内已有关键帧，请缩短过渡或选择 0 帧")
            previous = f.evaluate(n - 1) if f and f.keyframe_points else before
            # Guard the frame just before a handoff so incoming channels cannot
            # interpolate backwards into a previous interval of the same mode.
            writes = [(n - 1, previous, "CONSTANT")]
            if pair in self.bridges:
                if pair not in self.edits or not f:
                    writes = []
                writes.extend([(n, before, "BEZIER"), (n + span, after, "BEZIER")])
            elif pair in self.edits:
                if not f:
                    writes = []
                writes.append((n, after, "BEZIER"))
            elif path == mode:
                if span:
                    writes.extend(
                        [
                            (n, old, "CONSTANT" if self.bridges else "BEZIER"),
                            (n + span, new, "CONSTANT"),
                        ]
                    )
                else:
                    writes.append((n, new, "CONSTANT"))
            else:
                writes.append((n, after, "CONSTANT" if span else "BEZIER"))
                if span:
                    writes.append((n + span, after, "BEZIER"))
            changes[pair] = writes
        backups = {}
        original = rig.animation_data.action if rig.animation_data else None
        try:
            for (path, index), writes in changes.items():
                f = find(rig, path, index)
                backups[path, index] = capture(f) if f else None
                if f is None:
                    # Let Blender create the active slot and its channel group.
                    group = path.split('"')[1] if path.startswith("pose.bones[") else "MAR IK-FK"
                    if not rig.keyframe_insert(
                        data_path=path,
                        index=-1 if path.startswith('["') else index,
                        frame=n,
                        group=group,
                    ):
                        raise ValueError("无法创建动画通道 · " + path)
                    f = find(rig, path, index)
                    if f is None:
                        raise RuntimeError("找不到当前动作通道 · " + path)
                for frame, value, interp in writes:
                    put(f, frame, value, interp)
                if span and ((path == mode and not self.bridges) or (path, index) in self.bridges):
                    # Explicit horizontal handles keep endpoint speeds zero even
                    # when another pose key already exists after the transition.
                    first, last = at(f, n), at(f, n + span)
                    first.handle_right_type = last.handle_left_type = "FREE"
                    first.handle_right = (n + span / 3, first.co.y)
                    last.handle_left = (n + 2 * span / 3, last.co.y)
                f.update()
            rig[self.key] = old if span else new
            rig.animation_data.action.update_tag()
            rig.update_tag()
            self.ctx.view_layer.update()
        except Exception:
            for (path, index), points in backups.items():
                f = find(rig, path, index)
                if f is not None:
                    if points is None:
                        curves(rig).remove(f)
                    else:
                        restore(f, points)
            if original is None and rig.animation_data and rig.animation_data.action:
                created = rig.animation_data.action
                rig.animation_data.action = None
                if not created.users:
                    bpy.data.actions.remove(created)
            raise
