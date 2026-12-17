"""Role catalogue and conservative, exact alias matching. No bpy dependency."""

import re
import unicodedata
from collections import defaultdict

BODY = {
    "root": "全ての親 すべての親 全亲 全親 母骨骼 根骨 根节点 root master allparent",
    "center": "センター 中心 中心骨 center centre centerbone",
    "groove": "グルーブ 沟槽 溝槽 groove",
    "waist": "腰 腰部 waist",
    "hip": "下半身 骨盆 臀部 hips hip pelvis lowerbody",
    "spine": "上半身 脊柱 脊椎 躯干 upperbody spine spine01",
    "spine1": "上半身1 upperbody1 背部",
    "chest": "上半身2 胸部 胸 胸腔 chest upperbody2 spine1 spine02",
    "upper": "上半身3 上胸 upperchest upperbody3 spine2 spine03",
    "neck": "首 脖子 颈 颈部 頸部 neck neck01",
    "head": "頭 头 头部 head",
}
LIMBS = {
    "shoulder": "肩 肩膀 锁骨 鎖骨 shoulder clavicle collar",
    "arm": "腕 上腕 上臂 大臂 胳膊 arm upperarm uparm",
    "elbow": "ひじ ヒジ 肘 小臂 前臂 forearm lowerarm elbow",
    "wrist": "手首 手 手腕 wrist hand",
    "thigh": "足 腿 大腿 太腿 thigh upperleg upleg legupper",
    "knee": "ひざ ヒザ 膝 膝盖 小腿 knee shin calf lowerleg leg",
    "ankle": "足首 脚 脚踝 踝 脚腕 foot ankle",
    "toe": "つま先 爪先 脚尖 脚趾 toe toes toebase ball",
}
FINGERS = {
    "thumb": "親指 亲指 拇指 大拇指 thumb handthumb",
    "index": "人指 人差し指 人差指 食指 index indexfinger handindex",
    "middle": "中指 middle middlefinger handmiddle",
    "ring": "薬指 药指 無名指 无名指 ring ringfinger handring",
    "little": "小指 小拇指 little littlefinger pinky pinkie handpinky",
}
SIDES = ("L", "R")
CHAINS = {"Arm": ("arm", "elbow", "wrist"), "Leg": ("thigh", "knee", "ankle")}
GROUPS = {"BODY": list(BODY)}
LABELS = {k: v.split()[0] for k, v in BODY.items()}
for side in SIDES:
    GROUPS[side] = [f"{k}.{side}" for k in LIMBS]
    GROUPS["F" + side] = [f"{f}{i}.{side}" for f in FINGERS for i in (1, 2, 3)]
    LABELS.update({f"{k}.{side}": v.split()[0] + "." + side for k, v in LIMBS.items()})
    LABELS.update(
        {
            f"{f}{i}.{side}": f"{v.split()[0]} {i} · {side}"
            for f, v in FINGERS.items()
            for i in (1, 2, 3)
        }
    )
ROLES = tuple(LABELS)
CORE = {"spine", "head", "hip"} | {k + "." + s for s in SIDES for c in CHAINS.values() for k in c}


def norm(name):
    name = unicodedata.normalize("NFKC", name).casefold().split(":")[-1]
    return re.sub(r"[\s_.\-・]+", "", re.sub(r"^(mixamorig|bip00[1-9]|j_bip_)", "", name))


def protected(name):
    n = norm(name)
    return any(
        t in n
        for t in (
            "髪",
            "髮",
            "头发",
            "頭髮",
            "裙",
            "スカート",
            "物理",
            "衣",
            "リボン",
            "hair",
            "skirt",
            "cloth",
            "physics",
            "ribbon",
            "shadow",
            "dummy",
            "アクセサリ",
            "飾",
            "饰",
            "補助",
            "辅助",
            "twist",
            "捩",
            "rigidbody",
        )
    )


def sided(aliases, s):
    for a in aliases.split():
        for tag in ("左", "left", "l") if s == "L" else ("右", "right", "r"):
            yield tag + a
            yield a + tag


ALIASES = {norm(a): k for k, v in BODY.items() for a in v.split()}
DIGITS = {}
for s in SIDES:
    for key, names in LIMBS.items():
        ALIASES.update({norm(a): key + "." + s for a in sided(names, s)})
    for key, names in FINGERS.items():
        for i in range(4):
            for base in names.split():
                for suffix in [str(i), f"0{i}"] + ([""] if i == 0 else []):
                    for a in sided(base + suffix, s):
                        DIGITS[norm(a)] = (key, s, i)
                for a in sided(base, s):
                    DIGITS[norm(a) + str(i)] = (key, s, i)


def recognize(records):
    """Use original Japanese metadata first, then display names. Never guess loose accessories."""
    index = all_names(records)
    candidates = defaultdict(list)
    fingers = defaultdict(dict)
    for name, b in records.items():
        if b["protected"]:
            continue
        for rank, raw in enumerate(b["names"]):
            n = norm(raw)
            if n in ALIASES:
                role = ALIASES[n]
                # Mixamo and MMD both use 'leg' in different numbering schemes.
                if n in ("legl", "legr", "lleg", "rleg", "leftleg", "rightleg"):
                    side = role[-1]
                    if any(norm(a) in index for a in sided("knee shin calf lowerleg", side)):
                        role = "thigh." + side
                candidates[role].append((rank, name))
                break
            if n in DIGITS:
                finger, side, num = DIGITS[n]
                fingers[finger, side].setdefault(num, []).append((rank, name))
                break
    for (finger, side), indexed in fingers.items():
        start = 0 if 0 in indexed else 1
        for i, vals in indexed.items():
            if i - start < 3:
                candidates[f"{finger}{i - start + 1}.{side}"].extend(vals)
    found, evidence = {}, {}
    for role, items in candidates.items():
        # Break alias ties with an already matched ancestor and the spatial side.
        def score(item, role=role):
            rank, name = item
            b = records[name]
            bonus = int(b["deform"])
            if "." in role:
                sign = 1 if role.endswith(".L") else -1
                bonus += int(sign * b["head"][0] > 0)
                bonus += 2 * int(
                    b["parent"] in [v for k, v in found.items() if k.endswith(role[-2:])]
                )
            return bonus - rank

        best = max(map(score, items))
        matches = [item[1] for item in items if score(item) == best]
        if len(matches) == 1:
            found[role] = matches[0]
            evidence[role] = "NAME"
        else:
            evidence[role] = "AMBIGUOUS"
    # A unique deforming joint directly between two known endpoints.
    for s in SIDES:
        for chain in CHAINS.values():
            a, b, c = (k + "." + s for k in chain)
            if a not in found or c not in found or b in found or b in evidence:
                continue
            start, end = records[found[a]], records[found[c]]
            m = end["parent"]
            if m not in records or m in found.values():
                continue
            mid = records[m]
            if mid["parent"] != found[a] or mid["protected"] or not mid["deform"]:
                continue

            def dist(x, y):
                return sum((i - j) ** 2 for i, j in zip(x, y)) ** 0.5

            d = dist(start["head"], end["head"])
            if d > 1e-6 and all(
                0.15 * d < dist(mid["head"], p["head"]) < 0.92 * d for p in (start, end)
            ):
                found[b], evidence[b] = m, "CHAIN"
    return found, evidence


def all_names(records):
    return {norm(n) for r in records.values() for n in r["names"]}
