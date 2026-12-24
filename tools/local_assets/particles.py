"""로비 프리팹의 ParticleSystem → lobby_particles.json 과 보조 표, 파티클 텍스처.

좌표는 골격의 px 다: 골격 뼈 노드의 부모(SkeletonUtility-SkeletonRoot) 기준 위치·축에 100 을 곱한다.
플레이어는 층 전체를 뼈 하나(layer_bone)의 움직임으로 옮기고 그 기준을 골격의 기본 자세로 잡는다.
프리팹에는 다른 자세가 저장된 로비가 있어, 그 뼈와 조상은 기본 자세로 바꿔 계산한다.
렌더러의 첫 재질이 빈 것은 그리지 않는 파티클이라 넣지 않는다.
"""
import math
import re
from pathlib import Path

from interaction import _character, _component, _skeleton_units, aspect_key
from spine import WATER_MATERIAL, _parse, read_skel
from unity import Node, load_prefab

ANCHOR = "SkeletonUtility-SkeletonRoot"
PX = 100                                            # 골격 노드 단위 1 = 100 px
MODULES = ("NoiseModule", "CollisionModule", "TriggerModule", "SubModule", "TrailModule", "LightsModule",
           "ClampVelocityModule", "InheritVelocityModule", "ExternalForcesModule",
           "LifetimeByEmitterSpeedModule", "SizeBySpeedModule", "RotationBySpeedModule",
           "ColorBySpeedModule", "CustomDataModule")
MAIN_SLOTS = ("_Texture", "_Tex_Main", "_MainTex")  # 재질 이름으로 저장하는 텍스처. 앞의 것부터
# 셰이더 값을 matParams 없이 읽는 재질 (dsfx-shader.js 의 paramSource)
MAT_FLOATS = ("_Custom_Data_Offset_Use", "_Main_Texture_No", "_Multiply", "_RGBRGBA")
PLAIN_SHADERS = {"DSFX/FX_SHADER_Additive_0", "DSFX/FX_SHADER_AlphaBlend_0", "DSFX/FX_SHADER_AlphaBlend_Add",
                 "FX/FX_SHADER_WAKAMOFire_Ptcle", "FX/General Unlit VertexColor"}
# 로비마다 그림이 다른데 이름이 같은 텍스처. 공용 폴더에 없으면 플레이어가 로비 폴더에서 찾는다
CLASHING = {"FX_MAT_Circle_Glow_01", "FX_MAT_Water_Flow_01", "FX_MAT_Water_Flow_02", "FX_TEX_Circle_Glow_01",
            "FX_TEX_Circle_Glow_05", "FX_TEX_Gra_W_05Clamp", "FX_TEX_Water_1", "Spine_boke_05", "Spine_boke_06"}
LOCAL, BILLBOARD = 2, 0                             # m_RenderAlignment, m_RenderMode


# ─── 값 ───

def num(value, digits=6) -> float:
    if not math.isfinite(value):
        raise ValueError(f"유한하지 않은 값: {value}")
    return round(float(value), digits)


def vec(tree: dict, digits=6) -> list[float]:
    return [num(tree[a], digits) for a in "xyz"]


def rgb(color: dict) -> list[float]:
    return [num(color[c]) for c in "rgb"]


def rgba(color: dict) -> list[float]:
    return [num(color[c]) for c in "rgba"]


def _keys(curve: dict, slopes: bool) -> list[dict]:
    """계단 키의 기울기는 무한대다. JSON 에 쓸 수 없어 0 으로 적는다."""
    return [{"t": num(k["time"], 5), "v": num(k["value"]),
             **({s: num(k[s]) if math.isfinite(k[s]) else 0.0 for s in ("inSlope", "outSlope")} if slopes else {})}
            for k in curve["m_Curve"]]


def curve(c: dict, slopes=False) -> dict:
    """MinMaxCurve."""
    state = c["minMaxState"]
    if state == 0:
        return {"mode": "scalar", "v": num(c["scalar"])}
    if state == 1:
        return {"mode": "curve", "keys": _keys(c["maxCurve"], slopes), "mul": num(c["scalar"])}
    if state == 2:
        return {"mode": "two-curves", "min": _keys(c["minCurve"], slopes), "max": _keys(c["maxCurve"], slopes),
                "mul": num(c["scalar"])}
    return {"mode": "two-constants", "min": num(c["minScalar"]), "max": num(c["scalar"])}


def _ramp(g: dict) -> dict:
    return {"rgb": [{"t": num(g[f"ctime{i}"] / 65535, 5), "rgb": rgb(g[f"key{i}"])}
                    for i in range(g["m_NumColorKeys"])],
            "alpha": [{"t": num(g[f"atime{i}"] / 65535, 5), "a": num(g[f"key{i}"]["a"], 5)}
                      for i in range(g["m_NumAlphaKeys"])]}


def gradient(g: dict) -> dict:
    """MinMaxGradient. 단색(0)과 두 색(2)은 색 값으로 적는다."""
    state = g["minMaxState"]
    if state == 0:
        return {"mode": "constant", "rgba": rgba(g["maxColor"])}
    if state == 2:
        return {"mode": "two-constants", "min": rgba(g["minColor"]), "max": rgba(g["maxColor"])}
    return {"mode": "two-gradients" if state == 3 else "gradient",
            "max": _ramp(g["maxGradient"]), "min": _ramp(g["minGradient"])}


def _nonzero(c: dict) -> bool:
    """0 이 아닌 값을 낼 수 있는 MinMaxCurve 인지. 커브의 scalar 는 배율이다."""
    return bool(c["scalar"] or c["minMaxState"] == 3 and c["minScalar"])


# ─── 자리 ───

def layer_bone(names: list[str]) -> str | None:
    """플레이어가 파티클 층을 묶는 뼈 (app.js 의 layerBoneName)."""
    if "All_Layer" in names:
        return "All_Layer"
    found = [n for n in names if re.search("all_layer", n, re.I)]
    return found[0] if len(found) == 1 else None


def setup_pose(bones: list[dict], units: float) -> dict[str, tuple]:
    """{뼈 이름: (위치, z 회전(도), 배율)} — 노드의 로컬 단위. 층을 묶는 뼈와 그 조상만."""
    index = next((i for i, b in enumerate(bones) if b["name"] == layer_bone([b["name"] for b in bones])), None)
    pose = {}
    while index is not None:
        b = bones[index]
        pose[b["name"]] = ((b["x"] / units, b["y"] / units, 0.0), b["rotation"], (b["scaleX"], b["scaleY"], 1.0))
        index = b["parent"]
    return pose


def _rotate(q, v):
    x, y, z, w = q
    t = [2 * (y * v[2] - z * v[1]), 2 * (z * v[0] - x * v[2]), 2 * (x * v[1] - y * v[0])]
    return [v[0] + w * t[0] + y * t[2] - z * t[1], v[1] + w * t[1] + z * t[0] - x * t[2],
            v[2] + w * t[2] + x * t[1] - y * t[0]]


def _times(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz)


def _chain(node: Node) -> list[Node]:
    chain = []
    while node:
        chain.append(node)
        node = node.parent
    return chain


class Frame:
    """노드의 위치·회전·배율. Unity 의 lossyScale 처럼 배율은 축마다 곱하고 기울어짐은 버린다."""

    def __init__(self, node: Node, setup: dict):
        self.pos, self.rot, self.scale = [0.0] * 3, (0.0, 0.0, 0.0, 1.0), [1.0] * 3
        for n in _chain(node):
            pos, rot, scale = n.pos, n.rot, n.scale
            if n in setup:
                pos, degrees, scale = setup[n]
                half = math.radians(degrees) / 2
                rot = (0.0, 0.0, math.sin(half), math.cos(half))
            self.pos = [p + v for p, v in zip(pos, _rotate(rot, [s * v for s, v in zip(scale, self.pos)]))]
            self.rot = _times(rot, self.rot)
            self.scale = [a * b for a, b in zip(self.scale, scale)]

    def local(self, vector) -> list[float]:
        """월드 벡터 → 이 노드의 로컬 벡터."""
        x, y, z, w = self.rot
        return [v / s for v, s in zip(_rotate((-x, -y, -z, w), vector), self.scale)]

    def axes(self) -> list[list[float]]:
        return [_rotate(self.rot, [self.scale[j] * (i == j) for i in range(3)]) for j in range(3)]

    def rotation(self) -> list[list[float]]:
        """회전 행렬 (행 우선)."""
        columns = [_rotate(self.rot, [float(i == j) for i in range(3)]) for j in range(3)]
        return [[num(columns[j][i]) for j in range(3)] for i in range(3)]


def _place(node: Node, frame: Frame, anchor: Frame, anchor_node: Node) -> dict:
    chain = _chain(node)
    world = [v * PX for v in anchor.local([a - b for a, b in zip(frame.pos, anchor.pos)])]
    axes = [[v * PX for v in anchor.local(axis)] for axis in frame.axes()]
    unit = PX / anchor.scale[0]
    parents = chain[1:chain.index(anchor_node)] if anchor_node in chain else chain[1:]
    net = frame.scale[0] / node.scale[0] / (anchor.scale[0] if anchor_node in chain else 1) if node.scale[0] \
        else math.prod(n.scale[0] for n in parents)
    lengths = [math.hypot(*axis) for axis in axes]
    return {
        "world": [num(v, 3) for v in world[:2]], "world3d": [num(v, 3) for v in world],
        "vAxes": [[num(v, 4) for v in axis[:2]] for axis in axes], "axLen": [num(v, 4) for v in lengths],
        "pxu": num(unit), "chainTrunc": False, "sizeWorld": num(max(lengths) / unit, 3),
        "netScale": num(net), "selfScale": num(node.scale[0]), "fullNet": num(frame.scale[0], 4),
    }


# ─── 모듈 ───

def _velocity(m: dict, rotation) -> dict | None:
    moves = [*"xyz", *("orbital" + a for a in "XYZ"), "radial"]
    if not m["enabled"] or not any(_nonzero(m[n]) for n in moves):
        return None
    world = bool(m["inWorldSpace"])
    return {**{a: curve(m[a]) for a in "xyz"}, "worldSpace": world,
            "orbital": [curve(m["orbital" + a]) for a in "XYZ"], "radial": curve(m["radial"]),
            "speedModifier": curve(m["speedModifier"]), **({"wRot": rotation} if world else {})}


def _force(m: dict, rotation) -> dict | None:
    if not m["enabled"]:
        return None
    world = bool(m["inWorldSpace"])
    return {**{a: curve(m[a]) for a in "xyz"}, "worldSpace": world, **({"wRot": rotation} if world else {})}


def _clamp(m: dict) -> dict | None:
    if not m["enabled"]:
        return None
    by_size, by_speed = bool(m["multiplyDragByParticleSize"]), bool(m["multiplyDragByParticleVelocity"])
    return {"limit": curve(m["x"]), "limitY": curve(m["y"]), "limitZ": curve(m["z"]),
            "separateAxis": bool(m["separateAxis"]), "dampen": num(m["dampen"]), "drag": curve(m["drag"]),
            "multiplyDragByParticleSize": by_size, "multiplyDragByParticleVelocity": by_speed,
            "magnitude": curve(m["magnitude"]), "multDragBySize": by_size, "multDragByVel": by_speed}


def _shape(m: dict) -> dict:
    turn = m["m_Rotation"]
    return {"enabled": bool(m["enabled"]), "texture": None, "placementMode": m["placementMode"], "type": m["type"],
            "scale": vec(m["m_Scale"]), "radius": num(m["radius"]["value"]), "angle": num(m["angle"]),
            "arc": num(m["arc"]["value"]), "length": num(m["length"]), "donutRadius": num(m["donutRadius"]),
            "thickness": vec(m["boxThickness"]), "pos": vec(m["m_Position"]),
            "rotZ": num(turn["z"]), "rotX": num(turn["x"]), "rotY": num(turn["y"])}


def _direction(m: dict) -> dict | None:
    value = {"align": bool(m["alignToDirection"]), "randomDir": num(m["randomDirectionAmount"]),
             "spherical": num(m["sphericalDirectionAmount"]), "randomPos": num(m["randomPositionAmount"])}
    return value if any(value.values()) else None


def _trail(m: dict) -> dict | None:
    if not m["enabled"]:
        return None
    return {"ribbonCount": m["ribbonCount"], "ratio": num(m["ratio"]), "lifetime": curve(m["lifetime"]),
            "minVertexDistance": num(m["minVertexDistance"]), "widthOverTrail": curve(m["widthOverTrail"]),
            "colorOverTrail": gradient(m["colorOverTrail"]), "colorOverLifetime": gradient(m["colorOverLifetime"]),
            **{n: bool(m[n]) for n in ("inheritParticleColor", "dieWithParticles", "sizeAffectsWidth",
                                       "sizeAffectsLifetime")},
            "textureMode": m["textureMode"], "worldSpace": bool(m["worldSpace"]),
            "attachRibbonsToTransform": bool(m["attachRibbonsToTransform"]), "mode": m["mode"]}


def _channel(c: dict) -> dict:
    def keys(name):
        return [{n: k[n] if math.isfinite(k[n]) else 0.0
                 for n in ("time", "value", "inSlope", "outSlope", "weightedMode")} for k in c[name]["m_Curve"]]

    state = c["minMaxState"]
    return {"mode": state, "scalar": c["scalar"], "minScalar": c["minScalar"],
            "maxCurve": keys("maxCurve") if state in (1, 2) else [], "minCurve": keys("minCurve") if state == 2 else []}


def custom_data(m: dict) -> dict:
    return {**{f"cd{i + 1}": {a: _channel(m[f"vector{i}_{j}"]) for j, a in enumerate("xyzw")} for i in (0, 1)},
            "mode0": m["mode0"], "mode1": m["mode1"],
            "vecCount0": m["vectorComponentCount0"], "vecCount1": m["vectorComponentCount1"]}


def _bursts(m: dict) -> list | None:
    return [{"t": num(b["time"]), "count": curve(b["countCurve"]), "cycles": b["cycleCount"],
             "repeat": num(b["repeatInterval"]), "probability": num(b["probability"])}
            for b in m["m_Bursts"]] or None


def _renderer(r: dict) -> dict:
    return {"lengthScale": num(r["m_LengthScale"]), "velocityScale": num(r["m_VelocityScale"]),
            "cameraVelocityScale": num(r["m_CameraVelocityScale"]), "minParticleSize": num(r["m_MinParticleSize"]),
            "maxParticleSize": num(r["m_MaxParticleSize"]), "sortMode": r["m_SortMode"],
            "alignment": r["m_RenderAlignment"], "meshDistribution": r["m_MeshDistribution"],
            "normalDirection": num(r["m_NormalDirection"]), "allowRoll": bool(r["m_AllowRoll"]),
            "pivot": vec(r["m_Pivot"]), "flip": vec(r["m_Flip"]),
            "meshes": [{"file": r[m]["m_FileID"], "path": str(r[m]["m_PathID"])}
                       for m in ("m_Mesh", "m_Mesh1", "m_Mesh2", "m_Mesh3")]}


def _simulation(ps: dict, rotation) -> dict:
    """ParticleSystem 의 값."""
    main, emission, size, turn, uv = (ps[n] for n in (
        "InitialModule", "EmissionModule", "SizeModule", "RotationModule", "UVModule"))
    velocity, color, speed = ps["VelocityModule"], ps["ColorBySpeedModule"], ps["SizeBySpeedModule"]
    sized, split = bool(size["enabled"]), bool(size["enabled"] and size["separateAxes"])
    tiled, emits, data = bool(uv["enabled"]), bool(emission["enabled"]), ps["CustomDataModule"]
    still = {"mode": "scalar", "v": 0.0}
    return {
        "scalingMode": ps["scalingMode"], "maxParticles": main["maxNumParticles"],
        "gravity": num(main["gravityModifier"]["scalar"]),
        **{n: curve(main[n]) for n in ("startLifetime", "startSpeed", "startSize", "startRotation")},
        "startColor": gradient(main["startColor"]), "emissionRate": num(emission["rateOverTime"]["scalar"]) if emits else 0.0,
        "emissionEnabled": emits, "simulationSpeed": num(ps["simulationSpeed"]),
        "prewarm": bool(ps["prewarm"]), "looping": bool(ps["looping"]), "duration": num(ps["lengthInSec"]),
        "startDelay": num(ps["startDelay"]["scalar"]),
        "velocityOL": _velocity(velocity, rotation), "forceOL": _force(ps["ForceModule"], rotation),
        "bursts": _bursts(emission), "rotationOL": curve(turn["curve"], True) if turn["enabled"] else None,
        "clampVelocity": _clamp(ps["ClampVelocityModule"]), "shape": _shape(ps["ShapeModule"]),
        "colorOverLifetime": gradient(ps["ColorModule"]["gradient"]) if ps["ColorModule"]["enabled"] else still,
        "sizeOverLifetime": curve(size["curve"], True) if sized else None,
        "sizeOverLifetimeY": curve(size["y"]) if split else None,
        "sizeOverLifetimeZ": curve(size["z"]) if split else None,
        "playOnAwake": bool(ps["playOnAwake"]),
        **{n: ps[n] for n in ("ringBufferMode", "cullingMode", "emitterVelocityMode", "randomSeed")},
        **{n: bool(ps[n]) for n in ("autoRandomSeed", "useUnscaledTime", "moveWithTransform")},
        "customEmitterVelocity": vec(main["customEmitterVelocity"]), "dirMod": _direction(ps["ShapeModule"]),
        "trail": _trail(ps["TrailModule"]),
        "colorBySpeed": {"range": [num(color["range"][a]) for a in "xy"], "gradient": gradient(color["gradient"])}
        if color["enabled"] else None,
        **({"sizeBySpeed": {"range": [num(speed["range"][a]) for a in "xy"], "curve": curve(speed["curve"]),
                            "separateAxes": bool(speed["separateAxes"])}} if speed["enabled"] else {}),
        "emissionRateCurve": curve(emission["rateOverTime"]) if emits else still,
        "rateOverDistance": curve(emission["rateOverDistance"]) if _nonzero(emission["rateOverDistance"]) else None,
        "gravityCurve": curve(main["gravityModifier"]),
        **{n: curve(main[n]) for n in ("startSizeY", "startSizeZ", "startRotationX", "startRotationY")},
        "rot3D": bool(main["rotation3D"]), "size3D": bool(main["size3D"]),
        "randomizeDirection": num(main["randomizeRotationDirection"]),
        "radiusThickness": num(ps["ShapeModule"]["radiusThickness"]),
        "shapeTexture": bool(ps["ShapeModule"]["m_Texture"]["m_PathID"]),
        "velOrbital": any(_nonzero(velocity["orbital" + a]) for a in "XYZ"),
        "velRadial": _nonzero(velocity["radial"]),
        "cd": {"enabled": bool(data["enabled"]), **custom_data(data)},
        "modules": {n: bool(ps[n]["enabled"]) for n in MODULES},
        "uvTiles": [uv["tilesX"], uv["tilesY"]] if tiled else None,
        "uvAnim": {"type": uv["animationType"], "cycles": num(uv["cycles"])} if tiled else None,
        "uvFrame": curve(uv["frameOverTime"], True) if tiled else None,
        "uvFps": num(uv["fps"]) if tiled else None, "uvRowMode": uv["rowMode"] if tiled else None,
        "uvRowIndex": uv["rowIndex"], "uvStartFrame": curve(uv["startFrame"]),
        "rotationOLx": curve(turn["x"]), "rotationOLy": curve(turn["y"]),
        "rotSeparateAxes": bool(turn["separateAxes"]),
    }


# ─── 재질 ───

def _file_name(name: str) -> str:
    return name.replace(" ", "_")


class Materials:
    """재질을 읽고, 쓴 텍스처를 images {파일 이름: 텍스처 객체} 로 모은다. 주 텍스처는 mains 에 재질 이름으로 모은다."""

    def __init__(self, prefab):
        self.bundles, self.images, self.mains, self._seen = prefab.bundles, {}, {}, {}

    def read(self, ref, obj) -> dict:
        key = (ref, obj.path_id)
        if key not in self._seen:
            self._seen[key] = self._read(ref, obj)
        return self._seen[key]

    def _read(self, ref, obj) -> dict:
        tree = obj.read_typetree()
        owner, saved = f"재질 {tree['m_Name']}", tree["m_SavedProperties"]
        shader = self.bundles.require(ref, obj, tree["m_Shader"], owner)
        # 렌더 상태만 바꾼 셰이더는 m_Name 이 비어 있어도 이 이름은 있다
        shader = shader[1].read_typetree()["m_ParsedForm"]["m_Name"] if shader else None
        slots, objects = {}, {}
        for slot, entry in saved["m_TexEnvs"]:
            if texture := self.bundles.require(ref, obj, entry["m_Texture"], owner):
                scale, offset = entry["m_Scale"], entry["m_Offset"]
                slots[slot] = {"tex": texture[1].peek_name(),
                               "st": [num(v) for v in (scale["x"], scale["y"], offset["x"], offset["y"])]}
                objects[slot] = texture[1]
                self.images.setdefault(_file_name(slots[slot]["tex"]), texture[1])
        main = next((s for s in MAIN_SLOTS if s in slots), None)
        if main:
            self.mains.setdefault(_file_name(tree["m_Name"]), objects[main])
        floats = {n: num(v) for n, v in saved["m_Floats"]}
        # _CameraFadeParams 에는 무한대가 든 재질이 있다. 플레이어는 읽지 않는다
        colors = {n: rgba({c: x if math.isfinite(x) else 0.0 for c, x in v.items()}) for n, v in saved["m_Colors"]}
        color = colors.get("_Color")
        return {"tex": _file_name(tree["m_Name"]) if main else None, "matColor": color and color[:3],
                "matShader": shader, "matTexST": slots[main]["st"] if main else None, "matFloats": {n: floats[n] for n in MAT_FLOATS if n in floats},
                "matColorA": color and color[3], "matSlots": slots,
                **({} if shader in PLAIN_SHADERS else {"matParams": {"floats": floats, "colors": colors}})}


    def name_mains(self, found: list[dict]) -> None:
        """주 텍스처의 파일 이름은 재질 이름이다. 그 이름의 다른 텍스처도 쓰는 로비에서는 텍스처 이름으로 바꾼다."""
        for name, texture in self.mains.items():
            if self.images.setdefault(name, texture).path_id != texture.path_id:
                own = _file_name(texture.peek_name())
                for system in found:
                    if system["tex"] == name:
                        system["tex"] = own


# ─── 추출 ───

def _anchor(prefab) -> Node:
    """본체 골격 뼈 노드들의 부모. 뼈 노드가 없는 로비는 골격 노드."""
    character = _component(prefab, "SpineCharacter", _character(prefab))
    home = prefab.node_of(character, character.tree["SkeletonAnimation"])
    return next((n for n in home.children if n.name == ANCHOR), home)


def _bones(anchor: Node) -> dict[str, Node]:
    """{뼈 이름: 노드} — 얕은 것부터."""
    found, level = {}, anchor.children
    while level:
        for node in level:
            found.setdefault(node.name, node)
        level = [child for node in level for child in node.children]
    return found


def frames(prefab, setup: dict) -> tuple:
    """(노드 → Frame 함수, 골격 원점의 Frame, 그 노드). setup 은 setup_pose 의 결과."""
    anchor_node = _anchor(prefab)
    nodes = _bones(anchor_node)
    pose = {nodes[name]: value for name, value in setup.items() if name in nodes}
    return lambda node: Frame(node, pose), Frame(anchor_node, {}), anchor_node


def systems(prefab, setup: dict) -> dict:
    """setup 은 setup_pose 의 결과. {systems, custom, roll, orbit, images}."""
    frame_of, anchor, anchor_node = frames(prefab, setup)
    renderers = {r.node: r for r in prefab.components("ParticleSystemRenderer")}
    materials = Materials(prefab)
    found, custom, roll, orbit = [], {}, {}, {}
    for system in sorted(prefab.components("ParticleSystem"), key=lambda c: c.path_id):
        node, ps, path_id = system.node, system.tree, str(system.path_id)
        renderer = renderers.get(node)
        pointer = next(iter(renderer.tree["m_Materials"]), None) if renderer else None
        if not pointer or not pointer["m_PathID"]:
            continue
        frame, r, chain = frame_of(node), renderer.tree, _chain(node)
        rotation = frame.rotation()
        targets = [e for e in ps["SubModule"]["subEmitters"] if e["emitter"]["m_PathID"]] \
            if ps["SubModule"]["enabled"] else []
        found.append({
            "name": node.name, "path_id": path_id, "intro": any(n.name.lower().startswith("intro") for n in chain),
            "goActive": node.active, "ancInactive": not all(n.active for n in chain[1:]),
            **_place(node, frame, anchor, anchor_node), **_simulation(ps, rotation),
            "subEmitters": [{"target": str(e["emitter"]["m_PathID"]), "type": e["type"],
                             "properties": e["properties"], "probability": num(e["emitProbability"])}
                            for e in targets] or None,
            "renderOrder": r["m_SortingOrder"], "renderFudge": num(r["m_SortingFudge"]),
            "psrEnabled": bool(r["m_Enabled"]), "renderer": _renderer(r), "renderMode": r["m_RenderMode"],
            "rendererPathId": str(renderer.path_id),
            "material": {"m_FileID": pointer["m_FileID"], "m_PathID": str(pointer["m_PathID"])},
            **materials.read(*prefab.follow(renderer, pointer)),
        })
        if ps["CustomDataModule"]["enabled"]:
            custom[path_id] = custom_data(ps["CustomDataModule"])
        degrees = num(math.degrees(math.atan2(rotation[1][0], rotation[0][0])), 2)
        if r["m_RenderAlignment"] == LOCAL and r["m_RenderMode"] == BILLBOARD and degrees:
            roll[path_id] = degrees
        velocity = ps["VelocityModule"]
        offset = [num(velocity["orbitalOffset" + a]["scalar"]) for a in "XYZ"]
        if velocity["enabled"] and any(offset):
            orbit[path_id] = offset
    materials.name_mains(found)
    return {"systems": found, "custom": custom, "roll": roll, "orbit": orbit, "images": materials.images}


def water_mesh(prefab) -> tuple[dict | None, dict]:
    """플레이어가 물결로 그리는 메시와 그 텍스처 {파일 이름: 텍스처 객체}. 없으면 (None, {})."""
    filters = {f.node: f for f in prefab.components("MeshFilter")}
    for renderer in prefab.components("MeshRenderer"):
        for pointer in renderer.tree["m_Materials"]:
            target = prefab.follow(renderer, pointer)
            if target and target[1].read_typetree()["m_Name"] == WATER_MATERIAL:
                return _water(prefab, renderer, target, filters[renderer.node])
    return None, {}


def _water(prefab, renderer, target, mesh_filter) -> tuple[dict, dict]:
    from UnityPy.helpers.MeshHelper import MeshHandler
    tree, node = target[1].read_typetree(), renderer.node
    saved, textures, images = tree["m_SavedProperties"], {}, {}
    for slot, entry in saved["m_TexEnvs"]:
        texture = prefab.bundles.require(*target, entry["m_Texture"], f"재질 {tree['m_Name']}")
        name = texture and texture[1].peek_name()
        textures[slot] = {"path_id": str(entry["m_Texture"]["m_PathID"]), "name": name,
                          **{n: [num(entry[f][a]) for a in "xy"] + [0.0]
                             for n, f in (("scale", "m_Scale"), ("offset", "m_Offset"))}}
        if texture:         # 플레이어의 waterTexFile 과 같은 이름
            images[re.sub(r"^FX_", "", re.sub(r"^FX_?TEX_", "", name, flags=re.I), flags=re.I).lower()] = texture[1]
    mesh = prefab.follow(mesh_filter, mesh_filter.tree["m_Mesh"])[1].read()
    helper = MeshHandler(mesh)
    helper.process()
    frame, anchor = Frame(node, {}), Frame(_anchor(prefab), {})
    place = {"pos": [num(v, 4) for v in anchor.local([a - b for a, b in zip(frame.pos, anchor.pos)])],
             "rot_quat": [num(v) for v in frame.rot],
             "scale": [num(a / b, 4) for a, b in zip(frame.scale, anchor.scale)]}
    vertices = helper.m_Vertices
    shader = prefab.bundles.require(*target, tree["m_Shader"], f"재질 {tree['m_Name']}")
    return {
        "mesh": mesh.m_Name, "mesh_name": mesh.m_Name, "vertCount": len(vertices),
        "verts_xz": [[num(v[0], 3), num(v[2], 3)] for v in vertices],
        "uv": [[num(c, 4) for c in uv[:2]] for uv in helper.m_UV0],
        "indices": [i for part in helper.get_triangles() for triangle in part for i in triangle],
        "go": node.name, "go_active": node.active, "go_world": place["pos"], "go_world3d": place,
        "material": {"name": tree["m_Name"], "shader": shader[1].read_typetree()["m_ParsedForm"]["m_Name"],
                     "floats": {n: v for n, v in saved["m_Floats"]},
                     "colors": {n: rgba(v) for n, v in saved["m_Colors"]}, "textures": textures},
        "screen_map": None,
    }, images


def _save(images: dict, folder: Path, lobby_key: str, own=CLASHING) -> None:
    """own 에 든 이름은 로비 폴더에, 나머지는 공용 폴더에 쓴다."""
    for name, texture in images.items():
        path = folder / (lobby_key if name in own else "common") / f"{name}.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        texture.read().image.save(path)


def extract(lobby, src, out: Path) -> dict[str, dict]:
    if not lobby.prefab:
        return {}
    prefab = load_prefab(lobby, src)
    bones = _parse(read_skel(lobby, src))["bones"]
    result = systems(prefab, setup_pose(bones, _skeleton_units(prefab, _character(prefab))))
    water, water_images = water_mesh(prefab)
    _save(result["images"], out / "particles", lobby.key.lower())      # 플레이어는 LOBBY_PARTICLES 의 키로 찾는다
    _save(water_images, out / "particles", lobby.key, own=water_images)
    entry = {"systems": result["systems"], "waterMesh": water}
    # 플레이어는 로비 키로 먼저 찾는다. 오프닝 구간 표도 그 키다
    return {"lobby_particles.json": dict.fromkeys((aspect_key(lobby.prefab), lobby.key.lower()), entry),
            "custom_data_curves.json": result["custom"], "alignment_roll.json": result["roll"],
            "orbital_offsets.json": result["orbit"]}
