from mathutils import Matrix, Vector

from .bone_mapping import CHAINS, SIDES
from .constraints import copy
from .utils import CTRL, OUT


def build(b):
    """Collapse unmapped helper links in the control hierarchy, retaining absolute bind frames."""
    h = b.height
    origin = Vector((0, 0, 0))
    anchor = next(
        b.pose[k].translation for k in ("hip", "waist", "spine", "center", "chest") if k in b.pose
    )
    b.bone(CTRL + "global", Matrix.Identity(4), h * 0.12, None, "Body", "global", 0.27, True)
    root = b.mapped("root", CTRL + "global", "Body", "square", 0.16, True, origin)
    center = b.mapped("center", root, "Body", "ball", 0.11, True, anchor)
    groove = b.mapped("groove", center, "Body", "diamond", 0.072, True)
    waist = b.mapped("waist", groove, "Body", "ring", 0.102, True, anchor)
    hip = b.mapped("hip", waist, "Body", "box", 0.087, True, anchor)
    spine = b.mapped(
        "spine",
        waist if "waist" in b.m else hip,
        "Body",
        "ring",
        0.078,
        default=anchor + Vector((0, 0, h * 0.055)),
    )
    spine = b.mapped("spine1", spine, "Body", "ring", 0.089)
    chest = b.mapped(
        "chest", spine, "Body", "ring", 0.122, default=anchor + Vector((0, 0, h * 0.14))
    )
    top = b.mapped("upper", chest, "Body", "ring", 0.128)
    neck = b.mapped("neck", top, "Body", "ring", 0.048)
    b.mapped("head", neck, "Body", "ball", 0.081)
    for side in SIDES:
        shoulder = b.mapped("shoulder." + side, top, "FK", "diamond", 0.029)
        for label, chain in CHAINS.items():
            parent = shoulder if label == "Arm" else hip
            for role in chain:
                key = role + "." + side
                if key not in b.pose:
                    continue
                parent = b.mapped(key, parent, "FK", "ring", 0.033 if label == "Arm" else 0.046)
                # Result bones keep later IK upgrades independent of the FK controls.
                b.bone(OUT + key, b.pose[key], h * 0.04)
                b.outputs[key] = OUT + key
            if label == "Leg":
                ankle = "ankle." + side
                b.mapped(
                    "toe." + side, OUT + ankle if ankle in b.pose else parent, "FK", "ring", 0.025
                )


def setup(b):
    for key, name in b.outputs.items():
        if name.startswith(OUT):
            copy(b.rig.pose.bones[name], b.rig, CTRL + key, "MAR FK")
