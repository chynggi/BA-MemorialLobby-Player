"""오프닝: 골격 재생 순서, 파티클이 보이는 구간, 화면 플래시, 스파인 이벤트로 켜고 끄는 오브젝트.

프리팹의 PlayableDirector 가 가리키는 타임라인을 게임과 같은 연결로 읽는다. 오브젝트는 이름이 아니라 참조로 찾는다:
녹화된 곡선은 트랙에 묶인 노드에서 시작하는 경로의 CRC32, ControlTrack 은 director 의 exposed reference 다.
묶인 노드가 없는 트랙과 경로가 맞지 않는 곡선은 게임에서도 아무것도 움직이지 않으므로 쓰지 않는다.

켜고 끄는 규칙 (Unity Timeline):
  - 녹화된 m_IsActive 는 마지막 값이 타임라인이 끝난 뒤에도 남는다.
  - ControlTrack 의 오브젝트는 클립 동안만 켜진다. director 의 m_WrapMode 가 None 이면 타임라인이 끝날 때 그래프가
    없어지면서 postPlayback 을 따른다(Revert 는 처음 상태). Hold 와 Loop 는 끝나지 않으므로 클립 밖에서 늘 꺼져 있다.
    playOnAwake 가 꺼진 파티클은 다시 켜져도 스스로 재생하지 않는다.
  - 파티클은 자신과 조상이 모두 켜져 있을 때만 보인다.
시간은 초이고 끝이 없는 구간의 끝은 1e9 다(플레이어의 약속).
"""
import re
import struct
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

from sources import Opened
from spine import _Bundles, read_skel, skel_events
from unity import Node, load_prefab

INF = 1e9
ALWAYS = [[0, INF]]
GAME_OBJECT, TRANSFORM, MONO_BEHAVIOUR, SPRITE_RENDERER = 1, 4, 114, 212    # Unity 클래스 번호
CURVE_COUNT = {1: 3, 2: 4, 3: 3, 4: 3}      # Transform 의 위치, 회전, 배율, 오일러 각
SCALE, Y = 3, 1
EYELID_Y = 950                              # renderer/app.js updateEyeframes 가 그릴 줄 아는 눈꺼풀의 자리
WRAP_NONE = 2                               # PlayableDirector.m_WrapMode (0 Hold, 1 Loop)
POST_ACTIVE, POST_REVERT = 0, 2             # ControlPlayableAsset.postPlayback, ActivationTrack.m_PostPlaybackState
IS_ACTIVE, WEIGHT = (zlib.crc32(name) for name in (b"m_IsActive", b"weight"))
RED, GREEN, BLUE, ALPHA = (zlib.crc32(b"m_Color." + c) for c in (b"r", b"g", b"b", b"a"))
# 볼륨 노드 이름의 끝 → (채널, 매개변수 묶음, 그 컴포넌트에만 있는 필드, {출력 이름: 필드})
VOLUMES = {
    "_C": ("exposure", "color", "postExposure", {
        "postExposure": "postExposure", "contrast": "contrast", "filter": "colorFilter", "hueShift": "hueShift",
        "saturation": "saturation"}),
    "_D": ("dof", "dof", "gaussianMaxRadius", {
        "mode": "mode", "start": "gaussianStart", "end": "gaussianEnd", "maxRadius": "gaussianMaxRadius",
        "focus": "focusDistance"}),
}


class Curve(NamedTuple):
    path: int               # crc32(묶인 노드에서 시작하는 경로)
    type_id: int
    attribute: int          # crc32(속성 이름). Transform 은 CURVE_COUNT 의 키
    component: int          # x, y, z, w 의 번호. 값이 하나인 속성은 0
    keys: list[list[float]]     # [시각, a, b, c, d]: 다음 키까지 ((a·x + b)·x + c)·x + d


@dataclass(eq=False)
class Track:
    path_id: int
    cls: str
    tree: dict
    obj: object


@dataclass(eq=False)
class Timeline:
    ref: object
    tracks: list[Track]     # 음소거된 트랙은 없다
    bundles: Opened

    def of(self, cls: str) -> list[Track]:
        return [track for track in self.tracks if track.cls == cls]

    def asset(self, track: Track, pptr: dict):
        """트랙 안의 PPtr → (번들, 객체). 빈 PPtr 은 None."""
        return self.bundles.require(self.ref, track.obj, pptr, track.tree["m_Name"])

    def recorded(self, track: Track) -> dict | None:
        """AnimationTrack 에 직접 녹화한 클립."""
        target = self.asset(track, track.tree["m_InfiniteClip"])
        return target and target[1].read_typetree()

    @property
    def end(self) -> float:
        spans = [clip["m_Start"] + clip["m_Duration"] for track in self.tracks for clip in track.tree["m_Clips"]]
        return max([*spans, *(clip["m_MuscleClip"]["m_StopTime"] for track in self.of("AnimationTrack")
                              if (clip := self.recorded(track)))], default=0)


# ─── 곡선 ───

def streamed_curves(clip: dict) -> list[Curve]:
    """AnimationClip 의 곡선. 값이 변하지 않는 곡선은 키가 하나다."""
    data = clip["m_MuscleClip"]["m_Clip"]["data"]
    if data["m_DenseClip"]["m_CurveCount"]:
        raise ValueError(f"dense 곡선은 읽을 줄 모릅니다: {clip['m_Name']}")
    raw, streamed, position = data["m_StreamedClip"]["data"], {}, 0
    while position < len(raw):
        time, count = struct.unpack("<fI", struct.pack("<2I", *raw[position:position + 2]))
        position += 2
        for _ in range(count):
            index, *values = struct.unpack("<I4f", struct.pack("<5I", *raw[position:position + 5]))
            position += 5
            if time > -1e30:            # 첫 프레임은 -무한대 시각의 자리 표시다
                streamed.setdefault(index, []).append([time, *values])
    curves = []
    for binding in clip["m_ClipBindingConstant"]["genericBindings"]:
        if binding["isPPtrCurve"]:      # 그림을 바꾸는 곡선은 다른 표에 있다
            continue
        for component in range(CURVE_COUNT[binding["attribute"]] if binding["typeID"] == TRANSFORM else 1):
            index = len(curves)
            constant = index - data["m_StreamedClip"]["curveCount"]
            keys = streamed.get(index, []) if constant < 0 else \
                [[0.0, 0.0, 0.0, 0.0, float(data["m_ConstantClip"]["data"][constant])]]
            curves.append(Curve(binding["path"], binding["typeID"], binding["attribute"], component, keys))
    return curves


def active_segments(keys: list) -> list[list[float]]:
    """켜짐(1)과 꺼짐(0)만 있는 곡선 → 켜진 구간. 첫 키 앞은 첫 값, 마지막 키 뒤는 마지막 값이다."""
    starts = [0, *(key[0] for key in keys[1:])]
    return union([[start, end] for start, end, key in zip(starts, [*starts[1:], INF], keys) if key[4] > 0.5])


def union(segments: list) -> list[list[float]]:
    merged: list[list[float]] = []
    for start, end in sorted(segments):
        if end <= start:
            continue
        if merged and start <= merged[-1][1] + 1e-6:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return merged


def intersect(a: list, b: list) -> list[list[float]]:
    return union([[max(x[0], y[0]), min(x[1], y[1])] for x in a for y in b])


# ─── 타임라인 읽기 ───

def _tracks(bundles, ref, asset):
    for pptr in asset.read_typetree()["m_Tracks"]:
        yield from _walk(bundles, ref, asset, pptr)


def _walk(bundles, ref, parent, pptr: dict):
    _, obj = bundles.require(ref, parent, pptr, "타임라인 트랙")
    tree = obj.read_typetree()
    if tree["m_Muted"]:
        return
    yield Track(obj.path_id, bundles.class_name(ref, obj), tree, obj)
    for child in tree["m_Children"]:
        yield from _walk(bundles, ref, obj, child)


def _director(prefab):
    return next(iter(prefab.components("PlayableDirector")), None)


def read_timeline(prefab) -> Timeline | None:
    """프리팹의 director 가 재생하는 타임라인."""
    director = _director(prefab)
    target = director and prefab.follow(director, director.tree["m_PlayableAsset"])
    return target and Timeline(target[0], list(_tracks(prefab.bundles, *target)), prefab.bundles)


def own_timeline(lobby, src) -> Timeline | None:
    """로비 자신의 번들에 든 타임라인. Airi0_home 은 프리팹을 Airi_home 과 나눠 써서 director 의 것과 다르다."""
    bundles = _Bundles(lobby, src)
    for ref, obj in bundles.kind("timelines"):
        if obj.type.name == "MonoBehaviour" and "m_Tracks" in obj.read_typetree():
            return Timeline(ref, list(_tracks(bundles, ref, obj)), bundles)
    return None


def _bound_nodes(prefab) -> dict[int, Node]:
    """{트랙 path_id: 묶인 노드}"""
    director = _director(prefab)
    pairs = ((b["key"]["m_PathID"], prefab.node_of(director, b["value"])) for b in director.tree["m_SceneBindings"])
    return {track: node for track, node in pairs if node}


def _paths(root: Node) -> dict[int, Node]:
    """{crc32(root 에서 시작하는 경로): 노드}. 같은 경로가 여럿이면 앞의 것."""
    found, stack = {}, [("", root)]
    while stack:
        path, node = stack.pop()
        found.setdefault(zlib.crc32(path.encode("utf-8")), node)
        stack += [(f"{path}/{child.name}" if path else child.name, child) for child in reversed(node.children)]
    return found


def _driven(prefab, timeline: Timeline):
    """녹화된 (노드, 곡선). 묶인 노드와 경로가 모두 있는 것만."""
    bound = _bound_nodes(prefab)
    for track in timeline.of("AnimationTrack"):
        if track.path_id in bound and (clip := timeline.recorded(track)):
            nodes = _paths(bound[track.path_id])
            for curve in streamed_curves(clip):
                if curve.path in nodes:
                    yield nodes[curve.path], curve


def _controls(prefab, timeline: Timeline):
    """ControlTrack 의 (트랙, 클립, ControlPlayableAsset 의 (번들, 객체), 켜고 끄는 노드)."""
    director = _director(prefab)
    references = dict(director.tree["m_ExposedReferences"]["m_References"])
    for track in timeline.of("ControlTrack"):
        for clip in track.tree["m_Clips"]:
            if asset := timeline.asset(track, clip["m_Asset"]):
                name = asset[1].read_typetree()["sourceGameObject"]["exposedName"]
                if name in references and (node := prefab.node_of(director, references[name])):
                    yield track, clip, asset[1], node


def _span(clip: dict) -> list[float]:
    return [clip["m_Start"], clip["m_Start"] + clip["m_Duration"]]


def _chain(node: Node | None):
    while node:
        yield node
        node = node.parent


# ─── 골격 재생 순서 ───

def spine_schedule(timeline: Timeline) -> dict | None:
    """lobby_timelines 항목. spineTrack 은 트랙 이름 끝의 번호에서 1 을 뺀 것으로, 플레이어는 쓰지 않는다."""
    rows, end = [], 0
    for track in timeline.of("SpineAnimationStateTrack"):
        number = re.search(r"\((\d+)\)$", track.tree["m_Name"])
        for clip in track.tree["m_Clips"]:
            start, stop = _span(clip)
            end = max(end, stop)
            asset = timeline.asset(track, clip["m_Asset"])
            animation = asset and timeline.bundles.require(
                *asset, asset[1].read_typetree()["template"]["animationReference"], track.tree["m_Name"])
            if animation:               # 비어 있으면 아무 동작도 재생하지 않는 클립이다
                tree = animation[1].read_typetree()
                rows.append({"spineTrack": max(0, int(number[1]) - 1) if number else 0, "start": round(start, 3),
                             "duration": round(clip["m_Duration"], 3), "anim": tree["ClipName"],
                             "skeleton": tree["m_Name"].removesuffix("-" + tree["ClipName"])})
    if not rows:
        return None
    rows.sort(key=lambda row: (row["spineTrack"], row["start"], row["skeleton"]))
    entry = {"duration": round(end, 3), "tracks": rows}
    if spans := sorted(_span(clip) for track in timeline.of("ControlTrack") for clip in track.tree["m_Clips"]):
        entry["control"] = [{"start": round(start, 3), "end": round(stop, 3)} for start, stop in spans]
    return entry


# ─── 보이는 구간 ───

def activation_windows(prefab, timeline: Timeline) -> dict[str, list]:
    """{ParticleSystem path_id: 보이는 구간}. 타임라인이 건드리지 않는 파티클은 싣지 않는다.

    늘 꺼져 있는데 프리팹에서는 켜져 있는 것은 [[0, 0]] 이다. 항목이 없으면 플레이어가 늘 켜진 것으로 본다.
    """
    recorded = {node: active_segments(curve.keys) for node, curve in _driven(prefab, timeline)
                if (curve.type_id, curve.attribute) == (GAME_OBJECT, IS_ACTIVE)}
    spans: dict[Node, list] = {}
    after: dict[Node, bool] = {}        # 타임라인이 끝난 뒤 켜져 있는지

    def control(node: Node, clips: list, post: int) -> None:
        spans.setdefault(node, []).extend(clips)
        after[node] = post == POST_ACTIVE or post == POST_REVERT and node.active

    for _, clip, asset, node in _controls(prefab, timeline):
        tree = asset.read_typetree()
        if tree["active"]:
            control(node, [_span(clip)], tree["postPlayback"])
    bound = _bound_nodes(prefab)
    for track in timeline.of("ActivationTrack"):
        if track.path_id in bound and track.tree["m_Clips"]:
            control(bound[track.path_id], [_span(clip) for clip in track.tree["m_Clips"]],
                    track.tree["m_PostPlaybackState"])

    tail = [[timeline.end, INF]] if _director(prefab).tree["m_WrapMode"] == WRAP_NONE else []

    def state(node: Node, awake: bool) -> list:
        if node in recorded:
            return recorded[node]
        if node in spans:
            return union(spans[node] + (tail if after[node] and awake else []))
        return ALWAYS if node.active else []

    windows = {}
    for particle in prefab.components("ParticleSystem"):
        chain = list(_chain(particle.node))
        if not any(node in recorded or node in spans for node in chain):
            continue
        shown = ALWAYS
        for node in chain:
            shown = intersect(shown, state(node, bool(particle.tree["playOnAwake"])))
        if shown or particle.node.active_in_hierarchy:
            windows[str(particle.path_id)] = [[round(t, 6) for t in span] for span in shown] or [[0, 0]]
    return windows


def control_windows(prefab, timeline: Timeline) -> dict[str, list]:
    """{ParticleSystem path_id: 그 파티클을 켜는 ControlTrack 클립들}. 플레이어는 켜는 것이 있는지만 본다."""
    windows: dict[str, list] = {}
    particles = [(p, list(_chain(p.node))) for p in prefab.components("ParticleSystem")]
    for track, clip, asset, node in _controls(prefab, timeline):
        tree, (start, stop) = asset.read_typetree(), _span(clip)
        entry = {"active": tree["active"], "ancestors_active": node.parent is None or node.parent.active_in_hierarchy,
                 "bundle": timeline.ref.member, "clip_pid": str(asset.path_id), "display": clip["m_DisplayName"],
                 "postPlayback": tree["postPlayback"], "prefab_bundle": prefab.ref.member,
                 "searchHierarchy": tree["searchHierarchy"], "source": "control", "t0": start, "t1": stop,
                 "track_pid": str(track.path_id), "updateParticle": tree["updateParticle"]}
        for particle, chain in particles:
            if node in chain:
                windows.setdefault(str(particle.path_id), []).append(entry)
    return {path_id: sorted(entries, key=lambda e: (e["t0"], e["t1"])) for path_id, entries in windows.items()}


# ─── 플래시 ───

def _rounded(keys: list) -> list[list[float]]:
    return [[round(value, 4) for value in key] for key in keys]


def _constant(keys: list) -> float | None:
    """값이 변하지 않는 곡선의 값."""
    values = {tuple(key[1:]) for key in keys}
    return keys[0][4] if len(values) == 1 and not any(keys[0][1:4]) else None


def _same(a: list, b: list) -> bool:
    return a == b or _constant(a) is not None and _constant(a) == _constant(b)


def _volume_params(prefab) -> dict[str, dict]:
    """플래시 볼륨이 덮어쓰는 값. 프로필이 없는 볼륨은 화면을 바꾸지 않으므로 싣지 않는다."""
    def value(parameter: dict) -> dict:
        v = parameter["m_Value"]
        return {"ov": parameter["m_OverrideState"],
                "v": [round(v[c], 4) for c in "rgba"] if isinstance(v, dict) else round(v, 4)}

    params = {}
    for volume in prefab.components("Volume"):
        if not (kind := VOLUMES.get(volume.node.name[-2:])) or \
                not (profile := prefab.follow(volume, volume.tree["sharedProfile"])):
            continue
        _, group, marker, fields = kind
        for pptr in profile[1].read_typetree()["components"]:
            component = prefab.bundles.require(*profile, pptr, volume.node.name)
            tree = component[1].read_typetree() if component else {}
            if marker in tree:
                params[group] = {"active": tree["active"], **{n: value(tree[f]) for n, f in fields.items()}}
    return params


def flash_curves(prefab, timeline: Timeline) -> dict | None:
    """오프닝 플래시. 스프라이트의 투명도와 색, 볼륨의 세기, 눈꺼풀 모양 스프라이트의 세로 배율."""
    flash, color = {}, {}
    volumes = {component.node for component in prefab.components("Volume")}
    for node, curve in _driven(prefab, timeline):
        kind = curve.type_id, curve.attribute
        if kind == (MONO_BEHAVIOUR, WEIGHT) and node in volumes and node.name[-2:] in VOLUMES:
            flash[VOLUMES[node.name[-2:]][0]] = _rounded(curve.keys)
        elif curve.type_id == SPRITE_RENDERER and curve.attribute in (RED, GREEN, BLUE, ALPHA):
            color[curve.attribute] = _rounded(curve.keys)
        elif kind == (TRANSFORM, SCALE) and curve.component == Y \
                and node.name.startswith("eyeframe_") and round(abs(node.pos[1])) == EYELID_Y:
            flash[node.name.replace("_", "")] = _rounded(curve.keys)
    if ALPHA in color:
        flash["sprite"] = color[ALPHA]
    if RED in color:
        # 흰색이면 없는 것과 같다. 초록과 파랑은 빨강과 다를 때만 싣는다
        others = {n: color[c] for n, c in (("tintG", GREEN), ("tintB", BLUE)) if not _same(color[c], color[RED])}
        if others or _constant(color[RED]) != 1:
            flash |= {"tint": color[RED], **others}
    return {**flash, "params": _volume_params(prefab)} if flash else None


def last_key(flash: dict | None) -> float:
    """플래시의 마지막 키 시각 (플레이어의 introFlashWindow)."""
    channels = ("exposure", "sprite", "dof", "tint")
    return float(max((key[0] for c in channels for key in (flash or {}).get(c, ())), default=0))


def intro_end(lobby, src) -> float:
    """오프닝이 끝나는 시각. 플레이어의 오프닝 시계는 여기서 멈추고 idle 로 넘어간다."""
    prefab = load_prefab(lobby, src) if lobby.prefab else None
    timeline = prefab and read_timeline(prefab)
    return last_key(timeline and flash_curves(prefab, timeline))


# ─── 스파인 이벤트로 켜고 끄기 ───

def toggle_windows(events: dict[str, list], containers: list[list[str]]) -> dict[str, list]:
    """{ParticleSystem path_id: [[애니메이션, 켜짐, 꺼짐], ...]}. 시각은 애니메이션 안의 초다."""
    windows: dict[str, list] = {}
    for index, particles in enumerate(containers):
        for animation, rows in sorted(events.items()):
            start = None
            changes = [(e["time"], e["name"]) for e in rows
                       if e["int"] == index and e["name"] in ("EnableObject", "DisableObject")]
            for time, name in [*changes, (INF, "DisableObject")]:
                if name == "EnableObject":
                    start = time if start is None else start
                elif start is not None:
                    for particle in particles:
                        windows.setdefault(particle, []).append([animation, round(start, 4), round(time, 4)])
                    start = None
    return windows


def _toggles(prefab, lobby, src) -> dict | None:
    for component in prefab.components("SpineEventToggleObjects"):
        nodes = [prefab.node_of(component, pptr) for pptr in component.tree["toggleObjects"]]
        particles = [(str(p.path_id), list(_chain(p.node))) for p in prefab.components("ParticleSystem")]
        inside = [sorted(path_id for path_id, chain in particles if node and node in chain) for node in nodes]
        names = [node.name if node else f"#{index}" for index, node in enumerate(nodes)]
        return {"containers": dict(zip(names, inside)),
                "windows": toggle_windows(skel_events(read_skel(lobby, src)), inside)}
    return None


# ─── 추출 ───

def extract(lobby, src, out: Path) -> dict[str, dict]:
    prefab = load_prefab(lobby, src) if lobby.prefab else None
    timeline = read_timeline(prefab) if prefab else None
    schedule = own_timeline(lobby, src) or timeline
    values = {
        "lobby_timelines.json": schedule and spine_schedule(schedule),
        "activation_windows.json": timeline and activation_windows(prefab, timeline),
        "control_windows.json": timeline and control_windows(prefab, timeline),
        "lobby_toggles.json": prefab and _toggles(prefab, lobby, src),
        "flash_curves.json": timeline and flash_curves(prefab, timeline),
    }
    return {name: {lobby.key.lower(): value} if value else {} for name, value in values.items()}
