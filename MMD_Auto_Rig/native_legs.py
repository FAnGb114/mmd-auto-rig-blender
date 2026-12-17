"""Bridge paired MMD foot/toe targets without replacing the source IK solvers."""

import json

from mathutils import Matrix

from .bone_mapping import SIDES, norm
from .compatibility import animation_paths
from .constraints import copy
from .utils import CTRL, MECH, drive, prop


def detect(src, m):
    """Only accept a standard two-bone leg and single-bone toe solver on the same armature."""
    result = {}
    for side in SIDES:
        row = []
        for role, count in (("knee", 2), ("ankle", 1)):
            p = src.pose.bones.get(m.get(role + "." + side, ""))
            candidates = (
                [
                    c
                    for c in p.constraints
                    if c.type == "IK"
                    and c.target == src
                    and c.chain_count == count
                    and c.subtarget in src.pose.bones
                ]
                if p
                else []
            )
            if len(candidates) != 1:
                break
            c = candidates[0]
            row.append((p.name, c.name, c.subtarget))
        if len(row) != 2 or "thigh." + side not in m:
            continue
        foot, toe = [src.pose.bones[t] for _, _, t in row]
        if toe.parent != foot or not all("ik" in norm(p.name) for p in (foot, toe)):
            continue
        if foot.name in m.values() or toe.name in m.values():
            raise ValueError("原生 IK 目标不能同时映射为人体骨")
        result[side] = row
    return result


def prepare(b):
    b.native = detect(b.src, b.m)
    paths = animation_paths(b.src.animation_data)
    for side, items in b.native.items():
        for p, name, _ in items:
            c = b.src.pose.bones[p].constraints[name]
            if c.mute or abs(c.influence - 1) > 1e-6:
                raise ValueError(f"请先启用 {p} 的原生 IK 并将影响设为 1")
            if any(
                c.path_from_id(k) in paths
                for k in ("influence", "mute", "enabled")
                if hasattr(c, k)
            ):
                raise ValueError("已有动画或驱动控制原生 IK，保留原设置并停止 · " + p)
    b.rig["mar_native"] = json.dumps(b.native, ensure_ascii=False)
    b.rig["mar_version"] = "1.2.0"


def build(b):
    from .ik_system import pivots

    for s, row in b.native.items():
        foot, toe = [b.src.pose.bones[t].matrix.copy() for _, _, t in row]
        target = CTRL + "IK_Leg." + s
        b.bone(
            target,
            Matrix.Translation(foot.translation),
            0.07 * b.height,
            CTRL + "root",
            "IK",
            "box",
            0.071,
            True,
        )
        pivot = pivots(b, "Leg." + s, "ankle." + s, target)
        goal = MECH + "Goal.Leg." + s
        b.bone(goal, foot, 0.04 * b.height, pivot)
        # Relative to the root, this bone exports only the extra motion from the controls.
        b.bone(MECH + "FootDelta." + s, foot, 0.04 * b.height, CTRL + "root")
        b.bone(CTRL + "IK_Toe." + s, toe, 0.035 * b.height, goal, "IK", "diamond", 0.021, True)


def setup(b):
    from .ik_system import setup_pivots

    for side in b.native:
        r = b.rig
        key = "IK_Leg." + side
        prop(r, key, desc="0 = FK, 1 = MMD 足 IK + つま先 IK")
        r[key] = 1.0
        r.id_properties_ui(key).update(default=1.0)
        copy(
            r.pose.bones[MECH + "FootDelta." + side],
            r,
            MECH + "Goal.Leg." + side,
            "MAR Native offset",
        )
        setup_pivots(r, side)


def bind(b):
    """An inverse driver hands the entire limb to the original IK solver in IK mode."""
    src, r = b.src, b.rig
    prefix = "MAR." + r["mar_uid"] + "."
    for side, row in b.native.items():
        key = "IK_Leg." + side
        for role in ("thigh", "knee", "ankle", "toe"):
            k = role + "." + side
            if k in b.outputs:
                c = src.pose.bones[b.m[k]].constraints[prefix + k]
                drive(c, "influence", r, key, factor=-1.0, offset=1.0)
        for i, (owner, name, sub) in enumerate(row):
            c = src.pose.bones[owner].constraints[name]
            drive(c, "influence", r, key)
            ctrl = (CTRL + "IK_Toe." if i else MECH + "FootDelta.") + side
            delta = copy(
                src.pose.bones[sub], r, ctrl, prefix + ("toeTarget." if i else "footTarget.") + side
            )
            # Use a local additive delta. Original target transforms, parents and actions still work.
            delta.owner_space = delta.target_space = "LOCAL"
            delta.mix_mode = "BEFORE_FULL"
            drive(delta, "influence", r, key)
    r.update_tag()
    src.update_tag()


def unbind(src, r):
    """Remove only drivers on known paths that reference this instance's custom properties."""
    ad = src.animation_data
    native = json.loads(r.get("mar_native", "{}"))
    if not ad or not native:
        return
    prefix = "MAR." + r["mar_uid"] + "."
    original = {(p, n) for row in native.values() for p, n, _ in row}
    paths = {}
    for p in src.pose.bones:
        for c in p.constraints:
            if (p.name, c.name) in original or (
                c.name.startswith(prefix) and getattr(c, "target", None) == r
            ):
                paths[c.path_from_id("influence")] = c
    for f in list(ad.drivers):
        c = paths.get(f.data_path)
        if c and any(
            t.id == r and t.data_path.startswith('["IK_Leg.')
            for v in f.driver.variables
            for t in v.targets
        ):
            ad.drivers.remove(f)
            c.influence = 1.0
    src.update_tag()
