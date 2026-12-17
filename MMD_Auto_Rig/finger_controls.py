"""Local hinge drivers under the solved wrists. FK controls remain available per phalanx."""

import math

from mathutils import Matrix, Vector

from .bone_mapping import FINGERS, SIDES
from .utils import MECH, OUT, drive, prop


def digits(b):
    for s in SIDES:
        if "wrist." + s not in b.pose:
            continue
        for finger in FINGERS:
            keys = [f"{finger}{i}.{s}" for i in range(1, 4)]
            keys = [k for k in keys if k in b.pose]
            if keys:
                yield s, finger, keys


def inward(b, s):
    """Estimate palm normal from knuckle spread rather than assuming a consistent bone roll."""
    wrist = b.pose["wrist." + s]
    index = b.pose.get("index1." + s)
    little = b.pose.get("little1." + s)
    if index is None or little is None:
        return Vector((0, 0, -1)), Vector((0, 1, 0))
    across = (little.translation - index.translation).normalized()
    forward = ((little.translation + index.translation) * 0.5 - wrist.translation).normalized()
    palm = across.cross(forward).normalized() * (1 if s == "L" else -1)
    if palm.length < 0.5:
        palm = Vector((0, 0, -1))
    return palm, across


def build(b):
    for s, finger, keys in digits(b):
        parent = OUT + "wrist." + s
        palm, across = inward(b, s)
        for i, k in enumerate(keys):
            mat = b.pose[k]
            y = (
                b.pose[keys[i + 1]].translation - mat.translation
                if i + 1 < len(keys)
                else mat.to_3x3().col[1].copy()
            ).normalized()
            if y.length < 0.5:
                raise ValueError("手指关节重合 · " + k)
            aim = palm if finger != "thumb" else (across + 0.55 * palm).normalized()
            x = y.cross(aim).normalized()
            if x.length < 0.5:
                x = y.orthogonal().normalized()
            frame = Matrix((x, y, x.cross(y))).transposed().to_4x4()
            frame.translation = mat.translation
            joint = MECH + "Curl." + k
            b.bone(joint, frame, 0.014 * b.height, parent)
            parent = b.mapped(k, joint, "Fingers", "ring", 0.008)


def setup(b):
    r = b.rig
    for s, finger, keys in digits(b):
        attr = "Curl_" + finger + "." + s
        prop(r, attr, -0.35, 1.0, "负值伸展，正值弯曲")
        angles = (25, 43, 54) if finger == "thumb" else (62, 80, 54)
        for k, degrees in zip(keys, angles):
            p = r.pose.bones[MECH + "Curl." + k]
            p.rotation_mode = "XYZ"
            drive(p, "rotation_euler", r, attr, 0, math.radians(degrees))
    r["mar_fingers"] = True
    r.update_tag()
