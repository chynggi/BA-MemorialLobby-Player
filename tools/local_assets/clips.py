"""동작 클립(SpineClip): 이어지는 동작, 동시에 재생할 동작, idle 풀, 동작에 붙은 소리.

clip_graph 와 lobby_spine_pools 는 본체 골격의 것이고 로비 키로 찾는다. lobby_soundkeys 는 배경 골격의 클립도 싣는다.
clip_intro_mix 는 로비 구분 없이 클립 이름만으로 찾는 표라, 로비마다가 아니라 공용 단계(shared.py)에서
모든 로비의 값을 모아 한 번 만든다.
"""
from collections import Counter
from pathlib import Path
from typing import Iterable, NamedTuple

from interaction import _character, _component
from sources import SPINE_MEMBER
from spine import _Bundles, _stem, pair_skeletons, pick_home
from unity import load_prefab

FLAGS = ("Loop", "UseDefaultIntroMix", "UseDefaultOutroMix", "BlockInteractionOnPlay")
NUMBERS = ("Track", "PlayMode", "FinishMode", "IntroMix", "OutroMix", "OutroStartOffset", "RandomTimingIntroDelayMode",
           "IntroDelayDuration", "RandomDelayMin", "RandomDelayMax", "AddRandomLoopMin", "AddRandomLoopMax")
# 내용이 다른데 이름이 같은 AudioClip. 파일과 큐가 이름으로 이어지므로 path_id 를 붙여 나눈다
CLASHING = {"SFX_JSD_Slide_02"}
POOLS = {"idle": "idleClipPool", "baseRandom": "idleBaseRandomClipPool", "all": "spineClipPool"}


class Clip(NamedTuple):
    skeleton: str       # skel 파일 이름(소문자, 확장자 없이)
    ref: object
    obj: object
    tree: dict


# ─── 클립 읽기 ───

def read_clips(bundles) -> list[Clip]:
    """로비의 SpineClip 전부. 날짜가 여러 개인 번들은 새 것을 쓴다."""
    clips: dict[tuple[str, str], Clip] = {}
    for ref, obj in bundles.kind("assets"):
        if obj.type.name != "MonoBehaviour" or "SyncPlayClipObjects" not in (tree := obj.read_typetree()):
            continue
        data = bundles.require(ref, obj, tree["skeletonDataAsset"], tree["m_Name"])
        text = bundles.require(*data, data[1].read_typetree()["skeletonJSON"], tree["m_Name"])
        skeleton = _stem(text[1].peek_name()).lower()
        clips.setdefault((skeleton, tree["ClipName"]), Clip(skeleton, ref, obj, tree))
    return list(clips.values())


def clip_graph(bundles, clips: list[Clip], home: str) -> dict[str, dict]:
    """본체 골격 home 의 {클립 이름: 설정}. 배경 골격에는 같은 이름의 다른 클립이 있다."""
    def name(clip: Clip, pptr: dict) -> str | None:
        target = bundles.require(clip.ref, clip.obj, pptr, clip.tree["m_Name"])
        return target and target[1].read_typetree()["ClipName"]

    graph = {}
    for clip in sorted(clips, key=lambda c: c.tree["ClipName"]):
        if clip.skeleton == home:
            graph[clip.tree["ClipName"]] = {
                **{field: round(clip.tree[field], 4) for field in NUMBERS},
                **{field: bool(clip.tree[field]) for field in FLAGS},
                "NextClip": name(clip, clip.tree["NextClipObject"]),
                "Sync": [n for pptr in clip.tree["SyncPlayClipObjects"] if (n := name(clip, pptr))]}
    return graph


def pools(prefab) -> dict[str, list[str]] | None:
    """본체 SpineCharacter 의 클립 풀. 순서는 게임 데이터 그대로."""
    if not (character := _character(prefab)):
        return None
    body = _component(prefab, "SpineCharacter", character)
    return {name: [target[1].read_typetree()["ClipName"] for pptr in body.tree[field]
                   if (target := prefab.follow(body, pptr))] for name, field in POOLS.items()}


def audio_clip(ref, obj) -> dict:
    """AudioClip 의 설명. name 이 assets/sfx/<name>.ogg 의 이름이다."""
    name = obj.peek_name()
    return {"name": f"{name}_{obj.path_id & 0xffffffff:08x}" if name in CLASHING else name,
            "length_s": round(obj.read_typetree()["m_Length"], 4), "bundle": ref.member, "pid": obj.path_id,
            "resolved": True}


def sound_keys(bundles, clips: list[Clip], sounds: list | None = None) -> list[dict]:
    """소리가 붙은 클립. 이벤트 하나에 AudioClip 은 하나다. sounds 를 주면 그 AudioClip 의 (번들, 객체)를 담는다."""
    rows = []
    for clip in sorted(clips, key=lambda c: c.tree["m_Name"]):
        owner, keys = clip.tree["m_Name"], []
        for key in clip.tree["SoundKeys"]:
            if not (event := bundles.require(clip.ref, clip.obj, key["Event"], owner)):
                continue
            tree = event[1].read_typetree()
            data = tree["AudioData"]
            (pptr,) = data["AudioClips"]
            audio = bundles.require(*event, pptr, owner)
            if sounds is not None:
                sounds.append(audio)
            keys.append({"time": round(key["Time"], 4), "event_kind": bundles.class_name(*event),
                         "event_name": tree["m_Name"], "command": None, "group_id": data["GroupId"],
                         "volume": round(data["Volume"], 4), "pitch": round(data["Pitch"], 4),
                         "delay": round(data["Delay"], 4),
                         "clip": audio_clip(*audio)})
        if keys:
            rows.append({"lobby": bundles.lobby.key.lower(), "spine_clip": owner, "clip_name": clip.tree["ClipName"],
                         "track": clip.tree["Track"], "loop": clip.tree["Loop"], "play_mode": clip.tree["PlayMode"],
                         "keys": keys})
    return rows


def extract(lobby, src, out: Path) -> dict[str, dict]:
    bundles = _Bundles(lobby, src)
    clips = read_clips(bundles)
    home = pick_home([skel for skel, _ in pair_skeletons(list(bundles.texts()))], lobby.key)
    pool = pools(load_prefab(lobby, src)) if lobby.prefab else None
    sounds = sound_keys(bundles, clips)
    return {"clip_graph.json": {lobby.key: clip_graph(bundles, clips, _stem(home).lower())},
            "lobby_spine_pools.json": {lobby.key: pool} if pool else {},
            "lobby_soundkeys.json": {lobby.key.lower(): sounds} if sounds else {}}


# ─── 모든 로비의 intro mix ───

def most_common_mix(votes: Iterable[tuple[str, float, int]]) -> dict[str, dict]:
    """(클립 이름, IntroMix, UseDefaultIntroMix) → 이름마다 가장 많은 값. 같은 수면 먼저 나온 값."""
    counts: dict[str, Counter] = {}
    for name, mix, default in votes:
        counts.setdefault(name, Counter())[mix, default] += 1
    return {name: dict(zip(("IntroMix", "UseDefaultIntroMix"), counter.most_common(1)[0][0]))
            for name, counter in sorted(counts.items())}


def intro_mix(src) -> tuple[dict[str, dict], list[tuple[str, str]]]:
    """(clip_intro_mix.json, 읽지 못해 빠진 (로비, 이유)). 로비 목록의 순서로 모은다.

    색인에 없던 zip 이 깨졌으면 어느 로비가 빠졌는지 알 수 없어 로비를 비워 둔다.
    """
    votes, unread = [], [("", str(error)) for error in src.errors if not error.lost]
    lost = {m["group"]: name for name in src.lost if (m := SPINE_MEMBER.search(name)) and m["kind"] == "assets"}
    for lobby in src.lobbies():
        if lobby.group in lost:
            unread.append((lobby.key, f"읽지 못한 번들: {lost[lobby.group]}"))
            continue
        try:
            found = read_clips(_Bundles(lobby, src))
        except Exception as e:      # 로비 하나 때문에 다른 로비의 표까지 버리지 않는다
            unread.append((lobby.key, f"{type(e).__name__}: {e}"))
            continue
        votes += [(clip.tree["ClipName"], round(clip.tree["IntroMix"], 4), clip.tree["UseDefaultIntroMix"])
                  for clip in found]
    return most_common_mix(votes), unread
