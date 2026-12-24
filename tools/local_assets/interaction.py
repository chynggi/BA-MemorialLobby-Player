"""터치 영역, 본체 터치, 말풍선 위치·여백, 변환값, 화면비 값을 로비 프리팹에서 뽑는다.

좌표·이름 규칙은 scripts/extract_ikzones.py, extract_bodytouch.py, extract_lobby_transforms.py 를 따른다.
터치 영역은 골격 좌표(x, -y-962)이고, 말풍선·변환값은 프리팹 좌표(y 위쪽) 그대로다.
끌기 값(drag)은 뼈 부모 공간의 골격 단위다. 원본 스크립트는 조상 뼈의 배율까지 곱하지만, 플레이어가
이 값을 뼈의 로컬 위치에 그대로 넣으므로 곱하지 않는다.
키는 정답지를 따른다: lobby_balloon_padding 은 프리팹 이름, lobby_aspect_scale 은
프리팹 이름에서 만든 소문자 '<이름>_home', 나머지는 로비 키.
플레이어(renderer/app.js)는 앞의 두 파일도 로비 키로 찾으므로, 그렇게 찾히지 않으면 로비 키로도 싣는다.
"""
import math
from pathlib import Path

from spine import _Bundles, _overlay, pair_skeletons, pick_home
from unity import apply, load_prefab

SKEL_OFFSET_Y = 962.0       # 로비 루트 y → 골격 루트 y
BODY_MIN = 50.0             # 이보다 작은 본체 터치 상자는 자리표시자
ZONE_OF = {"EyeIK": "eye", "HairPatIK": "hairpat", "PinchIK": "pinch", "Pinch_L": "pinch",
           "TouchIK": "touch", "Touch_IK": "touch", "HandFollowIK": "hand"}
DIALOG_FIELDS = {0: "talk", 1: "think", 2: "uitalk"}       # ChatDialog.DialogBoxes 의 Type
GEOM_FORMULA = "sprite.w=label.w+|L|+R, sprite.h=label.h+T+|B|"
FILES = ("lobby_ikzones.json", "lobby_bodytouch.json", "lobby_chat_anchors.json",
         "lobby_balloon_padding.json", "lobby_transforms.json", "lobby_aspect_scale.json")


# ─── 순수 규칙 ───

def zone_name(name: str) -> str | None:
    return ZONE_OF.get(name) or ("pat2" if name.startswith("HairPatIK") else None)


def _x_scale(node) -> float:
    """루트까지의 x 배율 곱. 원본 추출 스크립트처럼 y 축에도 이 값을 쓴다."""
    scale = 1.0
    while node:
        scale *= node.scale[0]
        node = node.parent
    return scale


def _z_angle(node) -> float:
    """루트까지의 z 회전 합. 쿼터니언 부호를 그대로 둬 범위가 (-2pi, 2pi] 다."""
    angle = 0.0
    while node:
        angle += 2 * math.atan2(node.rot[2], node.rot[3])
        node = node.parent
    return angle


def box(prefab, node, collider: dict) -> dict:
    """BoxCollider → 골격 좌표의 상자. rot 은 y 를 뒤집은 라디안이고 0 이면 뺀다."""
    center, size = collider["m_Center"], collider["m_Size"]
    x, y, _ = apply(prefab.world(node), (center["x"], center["y"], center["z"]))
    scale = _x_scale(node)
    record = {"cx": round(x, 2), "cy": round(-y - SKEL_OFFSET_Y, 2),
              "w": round(size["x"] * scale, 2), "h": round(size["y"] * scale, 2)}
    if rot := round(-_z_angle(node), 4):
        record["rot"] = rot
    return record


def padding_entry(sprite: dict, label: dict) -> dict:
    """말풍선 스프라이트의 앵커 → 여백(절댓값). 라벨 크기와 안 맞으면 anchor_only 로 표시한다."""
    sides = ("left", "right", "top", "bottom")
    raw = {s[0].upper(): sprite[f"{s}Anchor"]["absolute"] for s in sides}
    pad = {side: abs(value) for side, value in raw.items()}
    entry = {**pad, "sprite": sprite["mSpriteName"], "verified": True, "raw": raw,
             "target": sprite["leftAnchor"]["target"]["m_PathID"]}
    expected = (label["mWidth"] + pad["L"] + pad["R"], label["mHeight"] + pad["T"] + pad["B"])
    if expected != (sprite["mWidth"], sprite["mHeight"]):
        # 저장된 크기는 편집 중의 스냅숏이라 어긋날 수 있다. 앵커 값이 실행 시의 값이다.
        entry["geom_detail"] = {"sprite_w": sprite["mWidth"], "sprite_h": sprite["mHeight"],
                                "label_w": label["mWidth"], "label_h": label["mHeight"],
                                "expected_w": expected[0], "expected_h": expected[1],
                                "formula": GEOM_FORMULA}
        entry["verify_mode"] = "anchor_only"
    return entry


def aspect_key(prefab_name: str) -> str:
    name = prefab_name.lower().removeprefix("lobby")
    return name if name.endswith("_home") else name + "_home"


def padding_keys(lobby) -> list[str]:
    """프리팹 이름, 그리고 다르면 로비 키 (balloonPadding 은 대소문자까지 같은 키만 찾는다)."""
    return list(dict.fromkeys((lobby.prefab, lobby.key)))


def aspect_keys(lobby) -> list[str]:
    """정답지식 키, 그리고 대소문자를 무시해도 다르면 로비 키."""
    key = aspect_key(lobby.prefab)
    return [key] if key == lobby.key.lower() else [key, lobby.key]


def transform_entry(node) -> dict:
    return {"pos": [node.pos[0], node.pos[1]], "scale": node.scale[0],
            "father": node.parent.path_id}


# ─── 추출 ───

def _component(prefab, cls: str, node):
    return next((c for c in prefab.components(cls) if c.node is node), None)


def skeleton_node(prefab, name: str):
    """이름이 name 인 골격 노드. 단체 로비는 루트 이름도 같아 SkeletonAnimation 이 있는 것을 고른다."""
    return next((n for n in prefab.find(name) if _component(prefab, "SkeletonAnimation", n)), None)


def _character(prefab):
    """로비 컨테이너가 가리키는 SpineCharacter 노드."""
    for container in prefab.components("UILobbyContainer"):
        if node := prefab.node_of(container, container.tree["SpineCharacter"]):
            return node
    return None


def _clip_name(prefab, drag, field: str) -> str | None:
    target = prefab.follow(drag, drag.tree[field])
    return target[1].read_typetree()["ClipName"] if target else None


def _skeleton_units(prefab, character) -> float:
    """Unity 로컬 좌표 1 에 해당하는 골격 단위 (SkeletonDataAsset.scale 의 역수)."""
    spine_character = _component(prefab, "SpineCharacter", character)
    skeleton = prefab.node_of(spine_character, spine_character.tree["SkeletonAnimation"])
    animation = _component(prefab, "SkeletonAnimation", skeleton)
    _, asset = prefab.follow(animation, animation.tree["skeletonDataAsset"])
    return round(1 / asset.read_typetree()["scale"], 3)


def _zone(prefab, drag, collider: dict, units: float) -> dict:
    tree = drag.tree
    widget = _component(prefab, "UIWidget", drag.node)
    record = box(prefab, drag.node, collider)
    record.update(depth=widget.tree["mDepth"] if widget else None, trigDelay=tree["TriggerDelay"],
                  dragSpd=tree["FollowDragSpeed01"], relSpd=tree["FollowReleaseSpeed01"],
                  src=drag.node.name, clip=_clip_name(prefab, drag, "IngClip"),
                  end=_clip_name(prefab, drag, "EndClip"))
    bone = prefab.node_of(drag, tree["Bone"])
    record["dragBone"] = bone.name if bone else None
    # 끌기 범위는 뼈 부모 공간의 값이다. y 는 골격 좌표로 뒤집는다.
    origin, low, high, offset = (tree[k] for k in
                                 ("OrigLocalPos", "MinLocalPos", "MaxLocalPos", "BoneCenterOffset"))
    record["drag"] = {k: round(v * units, 3) for k, v in (
        ("ox", origin["x"]), ("oy", -origin["y"]), ("x0", low["x"]), ("y0", -high["y"]),
        ("x1", high["x"]), ("y1", -low["y"]), ("offx", offset["x"]), ("offy", -offset["y"]))}
    record["drag"]["scale"] = units
    return record


def _ik_zones(prefab, character) -> dict:
    zones: dict = {}
    units = _skeleton_units(prefab, character)
    for drag in prefab.components("SpineDragIK"):
        zone = zone_name(drag.node.name)
        collider = _component(prefab, "BoxCollider", drag.node)
        if not zone or not collider or prefab.node_of(drag, drag.tree["SpineController"]) is not character:
            continue
        record = _zone(prefab, drag, collider.tree, units)
        if zone == "pat2":
            zones.setdefault(zone, []).append(record)
        else:
            zones[zone] = record
    if "pat2" in zones:
        zones["pat2"].sort(key=lambda z: z["src"])
    return zones


def _body_touch(prefab, character) -> list:
    boxes = []
    for touch in prefab.components("SpineCharacterBodyTouch"):
        collider = _component(prefab, "BoxCollider", touch.node)
        if not collider or prefab.node_of(touch, touch.tree["SpineCharacter"]) is not character:
            continue
        record = box(prefab, touch.node, collider.tree)
        if min(record["w"], record["h"]) >= BODY_MIN:
            boxes.append(record)
    return boxes


def _dialog_boxes(prefab) -> dict[str, tuple]:
    """{talk|think|uitalk: (말풍선 노드, 배경 UISprite 컴포넌트)}."""
    sprites = {c.path_id: c for c in prefab.components("UISprite")}
    boxes = {}
    for dialog in prefab.components("ChatDialog"):
        for entry in dialog.tree["DialogBoxes"]:
            node = prefab.node_of(dialog, entry["GameObject"])
            prefab.node_of(dialog, entry["Bg"])         # 못 찾으면 오류
            if node and entry["Bg"]["m_PathID"]:
                boxes[DIALOG_FIELDS[entry["Type"]]] = (node, sprites[entry["Bg"]["m_PathID"]])
    return boxes


def _position(prefab, node) -> tuple:
    return apply(prefab.world(node), (0, 0, 0))


def _chat_anchor(prefab, character, boxes: dict) -> dict | None:
    component = _component(prefab, "SpineCharacter", character)
    if "talk" not in boxes or not component:
        return None
    skeleton = prefab.node_of(component, component.tree["SkeletonAnimation"])
    node, sprite = boxes["talk"]
    x, y, _ = _position(prefab, node)
    anchor = {"prefab": prefab.lobby.prefab, "skY": round(skeleton.pos[1], 2),
              "skScale": round(skeleton.scale[0], 3),
              "tx": round(x, 2), "ty": round(y, 2), "flip": sprite.tree["mFlip"]}
    if "think" in boxes:
        think_x, think_y, _ = _position(prefab, boxes["think"][0])
        anchor["thinkOffsetX"] = round(think_x - x, 2)
        anchor["thinkOffsetY"] = round(think_y - y, 2)
    return anchor


def _padding(prefab, boxes: dict) -> dict:
    labels = {c.node: c for c in prefab.components("UILabel")}
    result = {}
    for name, (_, sprite) in boxes.items():
        target = prefab.node_of(sprite, sprite.tree["leftAnchor"]["target"])
        if target not in labels:
            raise ValueError(f"{prefab.lobby.key} 말풍선 앵커가 라벨을 가리키지 않습니다: {sprite.node.name}")
        result[name] = padding_entry(sprite.tree, labels[target].tree)
        if name == "uitalk":
            result[name]["used_by_player"] = False      # 플레이어는 이 풍선을 그리지 않는다
    return result


def _transforms(prefab, src) -> dict:
    files = _Bundles(prefab.lobby, src).texts()
    skels = [skel for skel, _ in pair_skeletons(list(files))]
    roles = {"home": pick_home(skels, prefab.lobby.key)}
    for skel in sorted(skels):
        if overlay := _overlay(skel):
            roles.setdefault(overlay, skel)
    record: dict = {}
    for role in ("home", "bg", "scene"):
        if role not in roles:
            continue
        name = roles[role].rsplit("/", 1)[-1].split(".", 1)[0]
        node = skeleton_node(prefab, name)
        if not node:
            record[role] = {"missing": name}
            continue
        record[role] = transform_entry(node)
        if role == "bg":
            # 본체와 같은 부모·위치·크기면 본체 변환을 그대로 쓰고, 아니면 화면을 채운다
            home = record.get("home", {})
            same = home.get("father") == record[role]["father"] and all(
                abs(a - b) < 0.01 for a, b in zip((*home["pos"], home["scale"]),
                                                  (*record[role]["pos"], record[role]["scale"])))
            record[role]["mode"] = "char" if same else "fill"
    return record


def aspect_scale(prefab) -> dict | None:
    for component in prefab.components("UIManualScaleByAspect"):
        tree = component.tree
        nodes = []
        for setting in tree["offsetSettings"]:
            node = prefab.node_of(component, setting["Transform"])
            adds = {key: [round(setting[field][a], 3) for a in "xyz"]
                    for key, field in (("narrowAdd", "MostNarrowAdd"), ("wideAdd", "MostWideAdd"))}
            if node and any(map(any, adds.values())):       # 안 움직이는 노드는 싣지 않는다
                nodes.append({"name": node.name, **adds})
        return {"narrow": round(tree["mostNarrowScale"], 3), "wide": round(tree["mostWideScale"], 3),
                "nodes": nodes}
    return None


def extract(lobby, src, out: Path) -> dict[str, dict]:
    fragment: dict[str, dict] = {name: {} for name in FILES}
    if not lobby.prefab:
        return fragment
    prefab = load_prefab(lobby, src)
    character = _character(prefab)
    boxes = _dialog_boxes(prefab)
    values = (
        ([lobby.key], _ik_zones(prefab, character) if character else None),
        ([lobby.key], _body_touch(prefab, character) if character else None),
        ([lobby.key], _chat_anchor(prefab, character, boxes) if character else None),
        (padding_keys(lobby), _padding(prefab, boxes)),
        ([lobby.key], _transforms(prefab, src)),
        (aspect_keys(lobby), aspect_scale(prefab)),
    )
    for name, (keys, value) in zip(FILES, values):
        if value:
            fragment[name].update(dict.fromkeys(keys, value))
    return fragment
