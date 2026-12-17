"""Conservative handling of IK. Never delete a source constraint or edit a physics chain."""

import json

from .utils import distance


def local_cycles(src):
    """Detect cycles in the parent / intra-armature transform dependency graph."""
    graph = {}
    for p in src.pose.bones:
        edges = [p.parent.name] if p.parent else []
        edges.extend(
            c.subtarget
            for c in p.constraints
            if not c.mute
            and c.influence
            and c.type
            in {"TRANSFORM", "COPY_TRANSFORMS", "COPY_ROTATION", "COPY_LOCATION", "CHILD_OF"}
            and c.target == src
            and c.subtarget
        )
        graph[p.name] = edges
    visited, active, cycles = set(), {}, set()
    for root in graph:
        if root in visited:
            continue
        stack = [(root, False)]
        while stack:
            name, done = stack.pop()
            if done:
                del active[name]
            elif name in active:
                cycles.update(list(active)[active[name] :])
            elif name not in visited:
                visited.add(name)
                active[name] = len(active)
                stack.append((name, True))
                stack.extend((n, False) for n in graph.get(name, []))
    return sorted(cycles)


def settle(context, src):
    """Bounded same-frame updates only for pre-existing cyclic helper constraints."""
    cyclic = local_cycles(src)
    if not cyclic:
        return
    for _ in range(18):
        before = [src.pose.bones[n].matrix.copy() for n in cyclic]
        src.update_tag(refresh={"OBJECT"})
        context.view_layer.update()
        if max(distance(src.pose.bones[n].matrix, m) for n, m in zip(cyclic, before)) < 1e-6:
            break


def animation_paths(ad):
    """Collect both legacy FCurves and layered Action channels without modifying slots."""
    if not ad:
        return set()
    paths = {f.data_path for f in ad.drivers}
    actions = {ad.action} if ad.action else set()
    actions.update(
        strip.action
        for track in ad.nla_tracks
        for strip in track.strips
        if getattr(strip, "action", None)
    )
    for action in actions:
        if hasattr(action, "layers"):
            for layer in action.layers:
                for strip in layer.strips:
                    for bag in getattr(strip, "channelbags", ()):
                        paths.update(f.data_path for f in bag.fcurves)
        else:
            paths.update(f.data_path for f in action.fcurves)
    return paths


def conflicts(src, names):
    selected = set(names)
    paths = animation_paths(src.animation_data)
    result = []
    for p in src.pose.bones:
        for c in p.constraints:
            if c.type not in {"IK", "SPLINE_IK"}:
                continue
            chain = [p] + list(p.parent_recursive)
            if c.type == "IK" and not c.use_tail:
                chain = chain[1:]
            if not any(a.name in selected for a in chain[: c.chain_count or None]):
                continue
            if any(c.path_from_id(key) in paths for key in ("mute", "enabled") if hasattr(c, key)):
                raise ValueError("IK 开关受动画或驱动控制，已停止 · " + p.name)
            if c.mute:
                continue
            if p.name not in selected or c.type != "IK":
                raise ValueError("未映射或受保护的 IK 链冲突，已停止 · " + p.name)
            result.append((p, c))
    return result


def pause(src, rig, names, policy):
    keep = {(p, n) for rows in json.loads(rig.get("mar_native", "{}")).values() for p, n, _ in rows}
    pending = [(p, c) for p, c in conflicts(src, names) if (p.name, c.name) not in keep]
    if pending and policy != "PAUSE":
        raise ValueError("现有 IK 冲突 · " + ", ".join(p.name for p, c in pending))
    log = [(p.name, c.name, c.subtarget) for p, c in pending]
    rig["mar_paused"] = json.dumps(log, ensure_ascii=False)
    for p, c in pending:
        c.mute = True


def paused_constraints(src, rig):
    for name, label, sub in json.loads(rig.get("mar_paused", "[]")):
        p = src.pose.bones.get(name)
        c = p.constraints.get(label) if p else None
        valid = c and c.type == "IK" and c.subtarget == sub
        yield name + " / " + label, c if valid else None


def restore(src, rig):
    missed = []
    for label, c in paused_constraints(src, rig):
        if c:
            c.mute = False
        else:
            missed.append(label)
    return missed


def validate_pose(src, initial, m):
    """A failed bind must never silently change the model pose."""
    deviations = {n: distance(initial[n], src.pose.bones[n].matrix) for n in m.values()}
    worst = max(deviations, key=deviations.get)
    if deviations[worst] > 0.00015:
        raise ValueError(f"姿态偏移 {worst} ({deviations[worst]:.6g})，取消生成")
