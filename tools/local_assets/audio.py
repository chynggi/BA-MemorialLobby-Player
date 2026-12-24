"""소리: 오프닝의 효과음, 환경음, 그리고 모든 효과음의 파일(assets/sfx/<이름>.ogg)과 목록.

동작에 붙은 소리의 표(lobby_soundkeys)는 clips.py, 로비와 무관한 BGM 음량(lobby_bgm_mixer)은 shared.py 가 만든다.
그 소리의 파일도 여기서 쓴다. 플레이어는 목록에 있는 이름만 재생하므로 목록에는 파일을 쓴 소리만 넣는다.
음소거된 타임라인 트랙은 게임에서 소리가 나지 않으므로 큐를 만들지 않는다.
"""
import shutil
from pathlib import Path

import clips
import shared
from interaction import _character, _component
from spine import _Bundles
from timeline import own_timeline, read_timeline
from unity import load_prefab

CONTROLLER = "TimeLineAudioController"


class Sounds:
    """로비가 쓰는 AudioClip 을 이름으로 모은다."""

    def __init__(self):
        self.used: dict[str, tuple[dict, object]] = {}      # 이름 → (설명, 객체)
        self.missing: list[str] = []

    def add(self, ref, obj) -> dict:
        info = clips.audio_clip(ref, obj)
        self.used.setdefault(info["name"], (info, obj))
        return info

    def find(self, bundles, ref, obj, pptr: dict, owner: str) -> dict:
        """obj 안의 PPtr 이 가리키는 소리. 못 찾으면 이름이 비어 플레이어가 건너뛴다."""
        if target := bundles.follow(ref, obj, pptr):
            return self.add(*target)
        self.missing.append(f"{owner} path_id {pptr['m_PathID']}")
        return {"name": "", "length_s": 0, "bundle": "", "pid": pptr["m_PathID"], "resolved": False}

    def write(self, folder: Path, ffmpeg: str) -> dict[str, dict]:
        """파일을 쓰고 목록을 돌려준다."""
        for name, (_, obj) in self.used.items():
            shared.write_audio(ffmpeg, obj, folder / f"{name}.ogg")
        return {name: {key: info[key] for key in ("name", "bundle", "pid", "length_s")}
                | {"ogg": f"assets/sfx/{name}.ogg"} for name, (info, _) in sorted(self.used.items())}


def timeline_cues(timeline, sounds: Sounds) -> list[dict]:
    """오프닝의 효과음을 시각 순서로. Pitch 가 0 이하면 플레이어는 원래 높이로 재생한다."""
    cues = []
    for track in timeline.of("PlayableTrack"):
        for clip in track.tree["m_Clips"]:
            asset = timeline.asset(track, clip["m_Asset"])
            if not asset or timeline.bundles.class_name(*asset) != CONTROLLER:
                continue
            tree, owner = asset[1].read_typetree(), track.tree["m_Name"]
            data = tree["AudioData"]
            found = [sounds.find(timeline.bundles, *asset, pptr, owner)
                     for pptr in data["AudioClips"] if pptr["m_PathID"]]
            if not found:
                continue
            cues.append({
                "track": owner, "start": round(clip["m_Start"], 4), "duration": round(clip["m_Duration"], 4),
                "clipIn": round(clip["m_ClipIn"], 4), "audio_type": tree["Audio"],
                "play_sound_manager": tree["PlaySoundManager"], "sync_end": tree["SyncEndTimeByClipLength"],
                "voice_id": tree["VoiceId"], "group_id": data["GroupId"], "volume": round(data["Volume"], 4),
                "pitch": round(data["Pitch"], 4), "pitch_min": data["RandomPitchMin"],
                "pitch_max": data["RandomPitchMax"], "loop": data["Loop"], "delay": round(data["Delay"], 4),
                "stereo_pan": round(data["StereoPan"], 4), "muted": 0,
                "blend_in": round(clip["m_BlendInDuration"], 4), "blend_out": round(clip["m_BlendOutDuration"], 4),
                "clip": found[0] if len(found) == 1 else found, "clips": found})
    return sorted(cues, key=lambda cue: cue["start"])


def ambient(prefab, sounds: Sounds) -> tuple[dict, dict] | None:
    """(본체의 환경음 이벤트, 그 내용)."""
    if not (character := _character(prefab)):
        return None
    body = _component(prefab, "SpineCharacter", character)
    if not (event := prefab.follow(body, body.tree["ambientEvent"])):
        return None
    tree = event[1].read_typetree()
    name = tree["m_Name"]
    return ({"obj_cls": "SpineCharacter", "event_pid": event[1].path_id, "event": name, "resolved": True},
            {"name": name, "command": tree["Command"], "cross_fade": round(tree["CrossFadeDuration"], 4),
             "loop": tree["Loop"], "volume": round(tree["Volume"], 4), "pitch": round(tree["Pitch"], 4),
             "clip": sounds.find(prefab.bundles, *event, tree["Clip"], name) if tree["Clip"]["m_PathID"] else None})


def extract(lobby, src, out: Path) -> dict[str, dict]:
    sounds, bundles = Sounds(), _Bundles(lobby, src)
    prefab = load_prefab(lobby, src) if lobby.prefab else None
    timeline = own_timeline(lobby, src) or (prefab and read_timeline(prefab))
    cues = timeline_cues(timeline, sounds) if timeline else []
    background = prefab and ambient(prefab, sounds)
    keyed: list = []
    clips.sound_keys(bundles, clips.read_clips(bundles), keyed)
    for target in keyed:
        sounds.add(*target)

    ffmpeg, warnings = shutil.which(src.ffmpeg), {}
    if sounds.missing:
        warnings["audio_missing"] = "찾지 못한 소리: " + ", ".join(sounds.missing)
    if sounds.used and not ffmpeg:
        warnings["ffmpeg_missing"] = (f"ffmpeg 를 찾을 수 없어 효과음을 만들지 않았습니다({src.ffmpeg}): "
                                      + ", ".join(sounds.used))
    return {"lobby_timeline_audio.json": {lobby.key.lower(): {"cues": cues}} if cues else {},
            "lobby_ambient.json": {lobby.key: [background[0]]} if background else {},
            "lobby_ambient.json:events": {background[1]["name"]: background[1]} if background else {},
            "lobby_sfx_manifest.json": sounds.write(out / "sfx", ffmpeg) if ffmpeg else {},
            "_warnings": warnings}
