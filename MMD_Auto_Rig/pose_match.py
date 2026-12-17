"""Fit one limb in armature space using the evaluated deformation bones."""

import json
import math

from mathutils import Matrix, Vector

from .bone_mapping import CHAINS
from .switch_keys import SwitchKeys
from .utils import CTRL, MECH


def rotation_path(p):
    return {"QUATERNION": "rotation_quaternion", "AXIS_ANGLE": "rotation_axis_angle"}.get(
        p.rotation_mode, "rotation_euler"
    )


def clean(m):
    """Drop the small scale drift introduced by the native MMD IK solver."""
    return Matrix.LocRotScale(m.translation, m.to_quaternion(), None)


class Limb:
    def __init__(self, context, rig, tag):
        self.ctx = context
        self.r = rig
        self.s = rig["mar_source"]
        self.tag = tag
        self.side = tag[-1]
        self.key = "IK_" + tag
        self.leg = tag.startswith("Leg")
        self.native = json.loads(rig.get("mar_native", "{}")).get(self.side) if self.leg else None
        names = json.loads(rig["mar_map"])
        self.roles = [k + "." + self.side for k in CHAINS[tag.split(".")[0]]]
        if self.native and "toe." + self.side in names:
            self.roles.append("toe." + self.side)
        self.source = [self.s.pose.bones[names[k]] for k in self.roles]
        self.fk = [rig.pose.bones[CTRL + k] for k in self.roles]
        self.target = rig.pose.bones[CTRL + self.key]
        self.aux = rig.pose.bones[CTRL + ("IK_Toe." + self.side if self.native else "Pole_" + tag)]
        self.goal = rig.pose.bones[MECH + "Goal." + tag]
        self.initial = rig[self.key]
        self.snapshot = {}
        self.update()
        self.desired = self.evaluated()
        self.length = sum(
            (self.desired[i].translation - self.desired[i + 1].translation).length for i in range(2)
        )
        self.tol = max(self.length * 1e-5, 1e-6)
        self.plan = SwitchKeys(context, rig, self.key)
        self.output = []

    def evaluated(self):
        return [clean(p.matrix) for p in self.source]

    def update(self):
        self.r.update_tag()
        self.ctx.view_layer.update()

    def mode(self, value):
        self.r[self.key] = float(value)
        self.update()

    def remember(self, p):
        if p.name not in self.snapshot:
            path = rotation_path(p)
            self.snapshot[p.name] = (p.location.copy(), path, tuple(getattr(p, path)))

    def restore(self):
        for name, (loc, path, rot) in self.snapshot.items():
            p = self.r.pose.bones[name]
            p.location = loc
            setattr(p, path, rot)
        self.mode(self.initial)

    def place(self, p, mat, rotate=True):
        """Convert through the evaluated parent, not world space or raw Euler deltas."""
        self.remember(p)
        loc, path, rot = self.snapshot[p.name]
        basis = self.r.convert_space(
            pose_bone=p, matrix=clean(mat), from_space="POSE", to_space="LOCAL"
        )
        if not p.name.startswith(MECH) and (
            (basis.translation - loc).length > self.tol or not all(p.lock_location)
        ):
            p.location = basis.translation
        if rotate:
            q = basis.to_quaternion()
            if path == "rotation_euler":
                p.rotation_euler = q.to_euler(p.rotation_mode, p.rotation_euler)
            elif path == "rotation_quaternion":
                if q.dot(p.rotation_quaternion) < 0:
                    q.negate()
                p.rotation_quaternion = q
            else:
                axis, angle = q.to_axis_angle()
                p.rotation_axis_angle = (angle, *axis)
        self.update()

    def move(self, p, point):
        m = p.matrix.copy()
        m.translation = point
        self.place(p, m, False)

    def match_fk(self):
        self.mode(0.0)
        # Process parents first. The FK toe parent is the evaluated ankle output.
        for p, m in zip(self.fk, self.desired):
            self.place(p, m)
            self.output.append((p, rotation_path(p)))
            if p.location.length > self.tol or self.snapshot[p.name][0].length > self.tol:
                self.output.append((p, "location"))

    def pole(self):
        a, j, z = (m.translation for m in self.desired[:3])
        axis = (z - a).normalized()
        if axis.length < 0.5:
            raise ValueError("末端与根关节重合，请略微伸展后切换")

        def project(v):
            return v - axis * axis.dot(v)

        bend = project(j - a)
        if bend.length < self.length * 0.0005:
            # At extension the three points no longer define a unique plane.
            bend = project(self.aux.head - a)
            if bend.length < self.tol:
                bend = axis.orthogonal()
        dist = max((self.aux.head - j).length, 0.45 * self.length)
        self.move(self.aux, j + bend.normalized() * dist)

    def fit_native(self):
        """Invert local additive foot motion. Account for existing toe and parent offsets."""
        ankle = self.desired[2]
        foot, toe = [self.s.pose.bones[t] for _, _, t in self.native]
        bind = Matrix(json.loads(self.r["mar_bind"])[self.roles[2]])
        # Carry the foot target frame along with the desired ankle rotation.
        desired = ankle @ clean(bind).inverted() @ clean(self.goal.bone.matrix_local)
        desired.translation = ankle.translation
        self.place(self.target, desired @ clean(self.goal.matrix).inverted() @ self.target.matrix)
        # Correct for additional edits to the original targets. Local offsets are
        # applied before the original basis, in the rest frame of their parent.
        tip = ankle @ Vector((0.0, self.source[2].bone.length, 0.0))
        for bone, ctrl, point in ((foot, self.target, ankle.translation), (toe, self.aux, tip)):
            for _ in range(3):
                error = point - bone.head
                if error.length <= self.tol:
                    break
                parent = bone.parent
                axes = (
                    parent.matrix.to_3x3()
                    @ parent.bone.matrix_local.to_3x3().inverted()
                    @ bone.bone.matrix_local.to_3x3()
                )
                helper = (
                    self.r.pose.bones[MECH + "FootDelta." + self.side]
                    if ctrl == self.target
                    else self.aux
                )
                local = self.r.convert_space(
                    pose_bone=helper, matrix=helper.matrix, from_space="POSE", to_space="LOCAL"
                )
                basis = helper.matrix.to_3x3() @ local.to_3x3().inverted()
                self.move(ctrl, ctrl.head + basis @ axes.inverted() @ error)

    def match_ik(self):
        self.remember(self.aux)
        self.mode(1.0)
        if self.native:
            self.fit_native()
        else:
            # Preserve ankle pivots and the wrist's bind orientation.
            dst = self.desired[2] @ clean(self.goal.matrix).inverted() @ self.target.matrix
            self.place(self.target, dst)
            self.pole()
            # An endpoint and a bend plane cannot represent independent axial twists.
            # These two IK adapters are children of the solver, not part of its chain.
            for role, want in zip(self.roles[:2], self.desired[:2]):
                p = self.r.pose.bones[MECH + "Match." + role]
                if abs(p.matrix.to_quaternion().dot(want.to_quaternion())) < 0.99999994:
                    desired = want.copy()
                    desired.translation = p.head
                    self.place(p, desired)
                    self.output.append((p, rotation_path(p)))
        self.output.extend(
            (
                (self.target, "location"),
                (self.target, rotation_path(self.target)),
                (self.aux, "location"),
            )
        )

    def error(self):
        current = self.evaluated()
        position = [(a.translation - b.translation).length for a, b in zip(self.desired, current)]
        rotation = [
            math.degrees(a.to_quaternion().rotation_difference(b.to_quaternion()).angle)
            for a, b in zip(self.desired, current)
        ]
        return position[2], position[1], max(min(x, abs(360 - x)) for x in rotation)

    def bridge_native(self):
        """MMD's simultaneous Copy Transforms and IK influences do not crossfade linearly.
        Ease the actual FK pose towards the solved leg, then hand over at the end.
        """
        solved = self.evaluated()
        self.mode(0.0)
        for p, m in zip(self.fk, solved):
            self.place(p, m)
            loc, path, rot = self.snapshot[p.name]
            self.plan.bridge(p, path, rot)
            if (p.location - loc).length > self.tol:
                self.plan.bridge(p, "location", loc)
        for p in self.fk:
            loc, path, rot = self.snapshot[p.name]
            p.location = loc
            setattr(p, path, rot)
        self.update()

    def pin_edits(self, ik):
        # An animated outgoing controller may have unkeyed edits on this frame.
        incoming = self.fk if not ik else [self.target, self.aux]
        for p in self.fk + [self.target, self.aux]:
            if p not in incoming:
                self.plan.pin(p, rotation_path(p))
                self.plan.pin(p, "location")
        if self.leg:
            roll = self.r.pose.bones.get(CTRL + "FootRoll." + self.side)
            if roll:
                self.plan.pin(roll, rotation_path(roll))
            for name in ("HeelLift_", "ToeLift_"):
                key = name + self.side
                if key in self.r:
                    self.plan.pin_value(f'["{key}"]', 0, self.r[key])

    def apply(self, ik, transition):
        """Fit before writing any animation. A failed fit leaves the action unchanged."""
        try:
            self.pin_edits(ik)
            if ik:
                self.match_ik()
            else:
                self.match_fk()
            gap, joint, angle = self.error()
            if gap > max(0.002, self.length * 0.01) or (
                not ik and (joint > self.length * 0.005 or angle > 1.0)
            ):
                raise ValueError(f"无法准确匹配，末端误差 {gap:.5f}，关节误差 {joint:.5f}，已取消")
            for p, path in self.output:
                loc, attr, rot = self.snapshot[p.name]
                self.plan.match(p, path, loc if path == "location" else rot)
            if self.native and ik and transition:
                self.bridge_native()
            self.plan.finish(self.initial, float(ik), transition if ik else 0)
        except Exception:
            self.restore()
            raise
        return gap, joint, angle
