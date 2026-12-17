from .bone_mapping import CHAINS, CORE, ROLES, SIDES, protected, recognize


def scan(obj):
    """Snapshot the complete skeleton, including constraints on excluded bones."""
    records = {}
    for p in obj.pose.bones:
        b = p.bone
        meta = getattr(p, "mmd_bone", None)
        names = list(
            dict.fromkeys(
                n
                for n in (getattr(meta, "name_j", None), b.name, getattr(meta, "name_e", None))
                if n
            )
        )
        records[b.name] = dict(
            names=names,
            parent=b.parent.name if b.parent else None,
            head=tuple(b.head_local),
            tail=tuple(b.tail_local),
            length=b.length,
            connected=b.use_connect,
            deform=b.use_deform,
            protected=any(map(protected, names)),
            constraints=[
                dict(
                    name=c.name,
                    type=c.type,
                    mute=c.mute,
                    influence=c.influence,
                    target=getattr(getattr(c, "target", None), "name", ""),
                    subtarget=getattr(c, "subtarget", ""),
                )
                for c in p.constraints
            ],
        )
    return records


def populate(settings, obj):
    records = scan(obj)
    matches, why = recognize(records)
    import json

    from .properties import rig_for

    rig = rig_for(obj)
    if rig:
        matches = json.loads(rig["mar_map"])
    settings.inspect_bone = ""
    settings.offset = 0
    settings.mapping.clear()
    for role in ROLES:
        item = settings.mapping.add()
        item.name = role
        item.automatic = "" if rig else matches.get(role, "")
        item.bone = matches.get(role, "")
        item.evidence = why.get(role, "")
    settings.scanned = obj
    settings.count = len(records)
    settings.protected_count = sum(b["protected"] for b in records.values())
    settings.ik_count = sum(c["type"] == "IK" for b in records.values() for c in b["constraints"])
    settings.report = ""
    return matches


def mapping(settings, obj):
    if settings.scanned != obj or not settings.mapping:
        return populate(settings, obj)
    return {i.name: i.bone for i in settings.mapping if i.bone}


def check(obj, m):
    errors, notes = [], []
    records = scan(obj)
    if obj.library or obj.data.library or obj.override_library:
        errors.append("请使用本地骨架副本")
    if obj.data.pose_position != "POSE":
        errors.append("请将原骨架切换到 Pose Position")
    if len(set(m.values())) != len(m):
        errors.append("多个角色指向同一根骨骼")
    valid = set()
    for role, name in m.items():
        if name not in records:
            errors.append("找不到 " + name)
        elif records[name]["protected"]:
            errors.append("已保护 " + name)
        else:
            valid.add(role)
    if not valid.intersection({"hip", "spine", "waist", "chest", "center"}):
        errors.append("至少指定一个身体中心或躯干骨")
    for role in sorted(CORE - valid):
        notes.append("缺失 " + role)
    for side in SIDES:
        for label, keys in CHAINS.items():
            roles = [key + "." + side for key in keys]
            if not valid.issuperset(roles):
                notes.append(f"{label}.{side} 无完整 IK 链")
                continue
            a, b, c = (obj.data.bones[m[key]] for key in roles)
            if a not in b.parent_recursive or b not in c.parent_recursive:
                notes.append(f"{label}.{side} 请核对父子链")
            if (
                min((a.head_local - b.head_local).length, (b.head_local - c.head_local).length)
                < 1e-5
            ):
                errors.append(f"{label}.{side} 关节重合")
    if obj.animation_data and (obj.animation_data.action or obj.animation_data.nla_tracks):
        notes.append("原动画在受控骨上会被覆盖显示")
    from .compatibility import conflicts, local_cycles

    cycles = local_cycles(obj)
    if cycles:
        notes.append(f"原约束循环 · {len(cycles)} 骨 · {cycles[0]}")
    try:
        pending = conflicts(obj, m.values())
        from .native_legs import detect

        legs = detect(obj, m)
        native = {(p, n) for row in legs.values() for p, n, _ in row}
        if legs:
            notes.append("保留足和脚尖 IK · " + " / ".join(legs))
        other = [p for p, c in pending if (p.name, c.name) not in native]
        if other:
            notes.append(f"{len(other)} 个其他原 IK 与映射重叠")
    except ValueError as exc:
        notes.append(str(exc))
    return errors, notes
