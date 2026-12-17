"""Two-link IK on independent solver bones with bind-space orientation adapters."""

import math

from mathutils import Matrix, Vector

from .bone_mapping import CHAINS, SIDES
from .constraints import copy
from .utils import CTRL, MECH, OUT, drive, prop


def chains(b):
    for s in SIDES:
        for kind, parts in CHAINS.items():
            keys = tuple(p + "." + s for p in parts)
            if kind == "Leg" and s in b.native:
                continue
            if all(k in b.pose for k in keys):
                yield kind + "." + s, keys


def pivots(b, tag, end, parent):
    side = tag[-1]
    h = b.height
    pos = b.pose[end].translation
    toe = b.pose.get("toe." + side)
    ball = toe.translation if toe else pos + Vector((0, -0.078 * h, -0.04 * h))
    forward = ball - pos
    forward.z = 0
    if forward.length < 1e-5:
        forward = Vector((0, -0.08 * h, 0))
    heel = pos - 0.28 * forward
    heel.z = ball.z
    rotation = Matrix.Rotation(math.atan2(forward.x, -forward.y), 4, "Z")

    def frame(at):
        return Matrix.Translation(at) @ rotation

    roll = CTRL + "FootRoll." + side
    b.bone(roll, frame(pos), 0.05 * h, parent, "IK", "ball", 0.038)
    lift = MECH + "HeelLift_" + side
    tip = MECH + "ToeLift_" + side
    b.bone(lift, frame(ball), 0.025 * h, roll)
    b.bone(tip, frame(heel), 0.025 * h, lift)
    return tip


def build(b):
    for tag, keys in chains(b):
        upper, lower, end = keys
        a, j, z = (b.pose[k].translation.copy() for k in keys)
        axis = (z - a).normalized()
        length = (a - j).length + (j - z).length
        if (z - a).length < 1e-5 or min((j - a).length, (z - j).length) < 1e-5:
            raise ValueError("无法求解重合关节 · " + tag)
        bend = j - a - axis.dot(j - a) * axis
        arm = tag.startswith("Arm")
        # Seed a straight chain in the anatomical bend plane, including T poses.
        if bend.length < 0.001 * length:
            hint = Vector((0, 1 if arm else -1, 0))
            if abs(axis.dot(hint)) > 0.97:
                hint = Vector((0, 0, 1))
            bend = hint - axis.dot(hint) * axis
            b.rig["mar_seed_" + tag] = True
        bend.normalize()
        normal = bend.cross(axis).normalized()
        target = CTRL + "IK_" + tag
        pole = CTRL + "Pole_" + tag
        b.bone(
            target,
            Matrix.Translation(z),
            0.07 * b.height,
            CTRL + "root",
            "IK",
            "box",
            0.052 if arm else 0.074,
            True,
        )
        b.bone(
            pole,
            Matrix.Translation(j + bend * (0.58 * length)),
            0.045 * b.height,
            CTRL + "root",
            "IK",
            "diamond",
            0.031,
            True,
        )
        controls = b.rig.data.edit_bones
        parent = controls[CTRL + upper].parent.name
        for k, start, stop in ((upper, a, j), (lower, j, z)):
            solver = MECH + "Solve." + k
            e = b.bone(solver, Matrix.Translation(start), 0.05, parent)
            e.tail = stop
            e.align_roll(normal)
            e.use_connect = k == lower
            # Solver points at the next joint even if the source tail does not.
            b.bone(MECH + "Match." + k, b.pose[k], 0.03 * b.height, solver)
            parent = solver
        foot = target if arm else pivots(b, tag, end, target)
        b.bone(MECH + "Goal." + tag, b.pose[end], 0.04 * b.height, foot)
        # End orientation follows the goal. Location is clamped by the solved chain.
        b.bone(MECH + "Match." + end, b.pose[end], 0.04 * b.height, parent)


def setup(b):
    r = b.rig
    bones = r.pose.bones
    for tag, keys in chains(b):
        upper, lower, end = keys
        # Seed the solver in pose space to keep the actual bind lengths exact.
        if r.get("mar_seed_" + tag):
            for k, angle in ((upper, -0.007), (lower, 0.014)):
                p = bones[MECH + "Solve." + k]
                p.rotation_mode = "XYZ"
                p.rotation_euler.z = angle
        ik = bones[MECH + "Solve." + lower].constraints.new("IK")
        ik.name = "MAR Two Bone"
        ik.target = r
        ik.subtarget = MECH + "Goal." + tag
        ik.pole_target = r
        ik.pole_subtarget = CTRL + "Pole_" + tag
        ik.pole_angle = 0.0
        ik.chain_count = 2
        ik.use_stretch = False
        ik.iterations = 128
        copy(bones[MECH + "Match." + end], r, MECH + "Goal." + tag, "MAR Orient", "COPY_ROTATION")
        key = "IK_" + tag
        prop(r, key, desc="0 = FK, 1 = IK")
        if tag.startswith("Arm") and b.native:
            r[key] = 1.0
            r.id_properties_ui(key).update(default=1.0)
        for k in keys:
            c = copy(bones[OUT + k], r, MECH + "Match." + k, "MAR IK")
            c.influence = 0
            drive(c, "influence", r, key)
        if tag.startswith("Leg"):
            setup_pivots(r, tag[-1])
    r["mar_ik"] = True
    r.update_tag()


def setup_pivots(r, side):
    for mode, angle in (("ToeLift_", -32), ("HeelLift_", 48)):
        key = mode + side
        p = r.pose.bones[MECH + key]
        p.rotation_mode = "XYZ"
        prop(r, key, desc="IK · " + mode[:-1])
        drive(p, "rotation_euler", r, key, 0, math.radians(angle))
