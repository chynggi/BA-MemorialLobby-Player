"""audio.py(효과음, 환경음, 믹서) 단위 테스트. 게임 파일 없이 돈다."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools" / "local_assets"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import audio  # noqa: E402
import shared  # noqa: E402
from sources import Lobby  # noqa: E402
from test_timeline import FakeTimeline  # noqa: E402
from test_unity import NULL, REF, ptr  # noqa: E402

GONE = ptr(77, 1)           # 원본에 없는 파일을 가리킨다


class FakeAudio(FakeTimeline):
    """프리팹, 타임라인, 소리를 한 번들에 담은 로비."""

    def __init__(self, key="X_home"):
        super().__init__()
        self.key, self.converted = key, []

    def sound(self, name, length=1.5) -> int:
        path_id = self.add("AudioClip", {"m_Name": name, "m_Length": length})
        self.objects[-1].peek_name = lambda: name
        self.objects[-1].read = lambda: SimpleNamespace(samples={name + ".wav": name.encode()})
        return path_id

    def cue(self, *clips, track="SFX 1", muted=0, cls="TimeLineAudioController", clip=(), **data) -> None:
        script = self.add("MonoScript", {"m_ClassName": cls})
        asset = self.add("MonoBehaviour", {
            "m_Script": ptr(script), "PlaySoundManager": 0, "SyncEndTimeByClipLength": 0, "Audio": 0, "VoiceId": "",
            "AudioData": {"GroupId": 4, "AudioClips": list(clips), "Loop": 0, "Volume": 0.30000001192092896,
                          "Pitch": -3.0, "RandomPitchMin": -2, "RandomPitchMax": 1, "Delay": 0.25, "StereoPan": 0.2,
                          **data}})
        self.track("PlayableTrack", m_Name=track, m_Muted=muted, m_Clips=[
            {"m_Start": 1 / 30, "m_Duration": 0.4, "m_ClipIn": 0.125, "m_BlendInDuration": -1.0,
             "m_BlendOutDuration": 0.1, "m_Asset": ptr(asset), **dict(clip)}])

    def ambient(self, clip, name="AmbientAudioEvent_Rain") -> None:
        event = self.add("MonoBehaviour", {
            "m_Script": ptr(self.add("MonoScript", {"m_ClassName": "AmbientAudioEvent"})), "m_Name": name,
            "Command": 0, "CrossFadeDuration": 0.5, "Clip": clip, "Loop": 1, "Volume": 0.4000000059604645, "Pitch": 1.0})
        self.event = event
        body = self.behaviour(self.root, "SpineCharacter", ambientEvent=ptr(event))
        self.behaviour(self.root, "UILobbyContainer", SpineCharacter=ptr(body))

    def extract(self, out: Path, ffmpeg="ffmpeg") -> dict:
        timeline = self.add("MonoBehaviour", {"m_Name": "X_Timeline", "m_Tracks": [ptr(t) for t in self.tracks]})
        self.component(self.root, "PlayableDirector", {"m_PlayableAsset": ptr(timeline)})
        src = SimpleNamespace(
            ffmpeg="ffmpeg", prefab_bundle=lambda name: REF, bundles=lambda group, kind: [],
            load=lambda ref: SimpleNamespace(objects=self.objects),
            resolve=lambda ref, sf, p: (ref, p["m_PathID"]) if p["m_PathID"] and not p["m_FileID"] else None)

        def convert(ffmpeg, source, args, target):
            self.converted.append(target.name)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(source.read_bytes())
        with mock.patch.object(shared, "_run_ffmpeg", convert), \
                mock.patch.object(audio.shutil, "which", return_value=ffmpeg):
            return audio.extract(Lobby(self.key, self.key.lower(), "LobbyX"), src, out)


class AudioTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)

    def files(self):
        return {p.relative_to(self.out).as_posix() for p in self.out.rglob("*") if p.is_file()}

    # ─── 타임라인 ───

    def test_cue_fields(self):
        lobby = FakeAudio()
        lobby.cue(ptr(lobby.sound("SFX_Tap", 0.02404)))
        found = lobby.extract(self.out)
        (cue,) = found["lobby_timeline_audio.json"]["x_home"]["cues"]
        clip = {"name": "SFX_Tap", "length_s": 0.024, "bundle": REF.member, "pid": 4, "resolved": True}
        self.assertEqual(cue, {
            "track": "SFX 1", "start": 0.0333, "duration": 0.4, "clipIn": 0.125, "audio_type": 0,
            "play_sound_manager": 0, "sync_end": 0, "voice_id": "", "group_id": 4, "volume": 0.3, "pitch": -3.0,
            "pitch_min": -2, "pitch_max": 1, "loop": 0, "delay": 0.25, "stereo_pan": 0.2, "muted": 0,
            "blend_in": -1.0, "blend_out": 0.1, "clip": clip | {"pid": cue["clip"]["pid"]}, "clips": [cue["clip"]]})
        self.assertEqual(self.files(), {"sfx/SFX_Tap.ogg"})
        self.assertEqual(found["lobby_sfx_manifest.json"]["SFX_Tap"]["ogg"], "assets/sfx/SFX_Tap.ogg")

    def test_cues_are_in_time_order_and_other_playables_are_left_out(self):
        lobby = FakeAudio()
        tap = ptr(lobby.sound("SFX_Tap"))
        lobby.cue(tap, track="SFX 2", clip={"m_Start": 3})
        lobby.cue(tap, clip={"m_Start": 2})
        lobby.cue(tap, cls="TimeLineAudioMixerSnapshotsController")
        lobby.cue(tap, muted=1)
        cues = lobby.extract(self.out)["lobby_timeline_audio.json"]["x_home"]["cues"]
        self.assertEqual([(c["track"], c["start"]) for c in cues], [("SFX 1", 2), ("SFX 2", 3)])

    def test_a_cue_can_play_several_clips(self):
        lobby = FakeAudio()
        lobby.cue(ptr(lobby.sound("A")), NULL, ptr(lobby.sound("B")))
        (cue,) = lobby.extract(self.out)["lobby_timeline_audio.json"]["x_home"]["cues"]
        self.assertEqual([c["name"] for c in cue["clips"]], ["A", "B"])
        self.assertEqual(cue["clip"], cue["clips"])

    def test_missing_clip_is_unresolved_with_a_warning(self):
        lobby = FakeAudio()
        lobby.cue(GONE)
        lobby.ambient(GONE)
        found = lobby.extract(self.out)
        (cue,) = found["lobby_timeline_audio.json"]["x_home"]["cues"]
        self.assertEqual(cue["clip"], {"name": "", "length_s": 0, "bundle": "", "pid": 77, "resolved": False})
        self.assertFalse(found["lobby_ambient.json:events"]["AmbientAudioEvent_Rain"]["clip"]["resolved"])
        self.assertIn("77", found["_warnings"]["audio_missing"])
        self.assertEqual((found["lobby_sfx_manifest.json"], self.files()), ({}, set()))

    # ─── 파일 ───

    def test_a_shared_clip_is_one_file(self):
        for key in ("X_home", "Y_home"):
            lobby = FakeAudio(key)
            tap = ptr(lobby.sound("SFX_Tap"))
            lobby.cue(tap)
            lobby.cue(tap, track="SFX 2")
            lobby.ambient(tap)
            manifest = lobby.extract(self.out)["lobby_sfx_manifest.json"]
            self.assertEqual((list(manifest), lobby.converted), (["SFX_Tap"], ["SFX_Tap.ogg"]))
        self.assertEqual(self.files(), {"sfx/SFX_Tap.ogg"})

    def test_different_clips_of_the_same_name_get_their_own_file(self):
        lobby = FakeAudio()
        lobby.cue(ptr(lobby.sound("SFX_JSD_Slide_02")), ptr(lobby.sound("SFX_JSD_Slide_02")))
        found = lobby.extract(self.out)
        names = [c["name"] for c in found["lobby_timeline_audio.json"]["x_home"]["cues"][0]["clips"]]
        self.assertEqual((len(set(names)), set(names)), (2, set(found["lobby_sfx_manifest.json"])))
        self.assertEqual(self.files(), {f"sfx/{name}.ogg" for name in names})

    def test_without_ffmpeg_the_manifest_does_not_promise_files(self):
        lobby = FakeAudio()
        lobby.cue(ptr(lobby.sound("SFX_Tap")))
        found = lobby.extract(self.out, ffmpeg=None)
        self.assertEqual((found["lobby_sfx_manifest.json"], self.files()), ({}, set()))
        self.assertIn("SFX_Tap", found["_warnings"]["ffmpeg_missing"])

    # ─── 환경음 ───

    def test_ambient_event(self):
        lobby = FakeAudio()
        rain = lobby.sound("UI_FX_BG_Rain_L", 20.0)
        lobby.ambient(ptr(rain))
        found = lobby.extract(self.out)
        self.assertEqual(found["lobby_ambient.json"], {"X_home": [
            {"obj_cls": "SpineCharacter", "event_pid": lobby.event, "event": "AmbientAudioEvent_Rain", "resolved": True}]})
        self.assertEqual(found["lobby_ambient.json:events"], {"AmbientAudioEvent_Rain": {
            "name": "AmbientAudioEvent_Rain", "command": 0, "cross_fade": 0.5, "loop": 1, "volume": 0.4, "pitch": 1.0,
            "clip": {"name": "UI_FX_BG_Rain_L", "length_s": 20.0, "bundle": REF.member, "pid": rain, "resolved": True}}})
        self.assertEqual(found["lobby_timeline_audio.json"], {})
        self.assertEqual(self.files(), {"sfx/UI_FX_BG_Rain_L.ogg"})


class MixerTest(unittest.TestCase):
    def test_music_bus_volume_of_each_snapshot(self):
        names = lambda *words: [*"\0".join(words).encode(), 0, 0]
        constant = {
            "groups": [{"volumeIndex": 0}, {"volumeIndex": 3}], "groupNameBuffer": names("Master", "Music Bus"),
            "snapshots": [{"values": [0, 1, 2, -3.0]}, {"values": [0, 1, 2, -80.0]}, {"values": [9, 9, 9, -10.0]}],
            "snapshotNameBuffer": names("DefaultMix", "SoundCut", "LobbySpine")}
        self.assertEqual(shared.music_bus({"m_MixerConstant": constant}), {"music_bus": {
            "volume_index": 3, "snapshots_db": {"DefaultMix": -3.0, "LobbySpine": -10.0}}})

    def test_the_map_has_the_mixer(self):
        entry = json.loads(shared.SHARED_MAP.read_text(encoding="utf-8"))["data/lobby_bgm_mixer.json"]
        self.assertEqual((entry, entry["type"]), (shared.FIXED["data/lobby_bgm_mixer.json"], "mixer"))


if __name__ == "__main__":
    unittest.main()
