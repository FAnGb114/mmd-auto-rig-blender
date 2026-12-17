def copy(p, rig, bone, name, kind="COPY_TRANSFORMS"):
    c = p.constraints.new(kind)
    c.name = name
    c.target = rig
    c.subtarget = bone
    c.owner_space = "POSE"
    c.target_space = "POSE"
    return c


def bind(builder):
    """Drive in POSE space. The two armature objects share a transform."""
    for key, target in builder.outputs.items():
        p = builder.src.pose.bones[builder.m[key]]
        copy(p, builder.rig, target, "MAR." + builder.rig["mar_uid"] + "." + key)


def unbind(src, rig, only=None):
    prefix = "MAR." + rig["mar_uid"] + "."
    for p in src.pose.bones:
        for c in list(p.constraints):
            if c.type == "COPY_TRANSFORMS" and c.target == rig and c.name.startswith(prefix):
                if only is None or c.name[len(prefix) :] in only:
                    p.constraints.remove(c)
