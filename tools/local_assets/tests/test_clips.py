"""clips.py(SpineClip) 단위 테스트. 게임 파일 없이 돈다."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools" / "local_assets"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import clips  # noqa: E402
from spine import _Bundles  # noqa: E402
from test_unity import NULL, REF, FakePrefab, ptr  # noqa: E402

LOBBY = SimpleNamespace(key="X_home", group="x_home", prefab="LobbyX")


class FakeAssets(FakePrefab):
    """번들 하나에 스켈레톤과 SpineClip 을 담는다."""

    def add(self, type_name, tree):
        path_id = super().add(type_name, tree)
        self.objects[-1].peek_name = lambda: tree.get("m_Name", "")
        return path_id

    def script(self, cls):
        return ptr(self.add("MonoScript", {"m_ClassName": cls}))

    def skeleton(self, name):
        text = self.add("TextAsset", {"m_Name": name + ".skel"})
        return self.add("MonoBehaviour", {"m_Name": name + "_SkeletonData", "skeletonJSON": ptr(text)})

    def clip(self, skeleton, name, **fields):
        return self.add("MonoBehaviour", {
            "m_Name": f"X-{name}", "skeletonDataAsset": ptr(skeleton), "ClipName": name, "Track": 1, "PlayMode": 1,
            "FinishMode": 2, "Loop": 0, "UseDefaultIntroMix": 0, "IntroMix": 0.30000001192092896,
            "UseDefaultOutroMix": 1, "OutroMix": 0.0, "OutroStartOffset": 0.0, "BlockInteractionOnPlay": 0,
            "RandomTimingIntroDelayMode": 0, "IntroDelayDuration": 3.0, "RandomDelayMin": 3.0, "RandomDelayMax": 4.0,
            "AddRandomLoopMin": 0, "AddRandomLoopMax": 0, "NextClipObject": NULL, "SyncPlayClipObjects": [],
            "SoundKeys": [], **fields})

    def source(self):
        return SimpleNamespace(
            bundles=lambda group, kind: [REF] if kind == "assets" else [],
            load=lambda ref: SimpleNamespace(objects=self.objects),
            resolve=lambda ref, sf, p: (ref, p["m_PathID"]) if p["m_PathID"] and not p["m_FileID"] else None,
            lobbies=lambda: [LOBBY], errors=[], lost=set())

    def bundles(self):
        return _Bundles(LOBBY, self.source())


class GraphTest(unittest.TestCase):
    def test_next_and_sync_references_become_clip_names(self):
        fake = FakeAssets()
        home = fake.skeleton("X_home")
        second = fake.clip(home, "Pat_02_M", Loop=1)
        face = fake.clip(home, "Pat_01_A", Track=2)
        fake.clip(home, "Pat_01_M", FinishMode=3, NextClipObject=ptr(second), SyncPlayClipObjects=[ptr(face), NULL])
        bundles = fake.bundles()
        graph = clips.clip_graph(bundles, clips.read_clips(bundles), "x_home")
        self.assertEqual(list(graph), ["Pat_01_A", "Pat_01_M", "Pat_02_M"])
        self.assertEqual((graph["Pat_01_M"]["NextClip"], graph["Pat_01_M"]["Sync"]), ("Pat_02_M", ["Pat_01_A"]))
        self.assertEqual((graph["Pat_02_M"]["NextClip"], graph["Pat_02_M"]["Sync"]), (None, []))
        self.assertIs(graph["Pat_02_M"]["Loop"], True)
        self.assertEqual(graph["Pat_01_M"]["IntroMix"], 0.3)

    def test_reference_that_cannot_be_found_is_an_error(self):
        fake = FakeAssets()
        fake.clip(fake.skeleton("X_home"), "Pat_01_M", NextClipObject=ptr(999))
        bundles = fake.bundles()
        with self.assertRaisesRegex(ValueError, "X-Pat_01_M.*999"):
            clips.clip_graph(bundles, clips.read_clips(bundles), "x_home")

    def test_clips_of_another_skeleton_are_left_out(self):
        # 배경 골격에도 Idle_01 이 있다. 플레이어는 이 표를 본체에만 쓴다
        fake = FakeAssets()
        fake.clip(fake.skeleton("X_bg"), "Idle_01", Track=5)
        fake.clip(fake.skeleton("X_home"), "Idle_01", Track=0)
        bundles = fake.bundles()
        graph = clips.clip_graph(bundles, clips.read_clips(bundles), "x_home")
        self.assertEqual(graph["Idle_01"]["Track"], 0)


class PoolTest(unittest.TestCase):
    def test_pools_keep_the_game_order(self):
        fake = FakeAssets()
        home = fake.skeleton("X_home")
        idle, talk, look = (fake.clip(home, n) for n in ("Idle_01", "Talk_01_M", "Look_01_M"))
        root = fake.node("LobbyX")
        body = fake.behaviour(root, "SpineCharacter", spineClipPool=[ptr(talk), NULL, ptr(look)],
                              idleClipPool=[ptr(idle)], idleBaseRandomClipPool=[])
        fake.behaviour(root, "UILobbyContainer", SpineCharacter=ptr(body))
        self.assertEqual(clips.pools(fake.load()),
                         {"idle": ["Idle_01"], "baseRandom": [], "all": ["Talk_01_M", "Look_01_M"]})


class SoundKeyTest(unittest.TestCase):
    def test_sound_keys_of_every_skeleton_carry_their_audio(self):
        fake = FakeAssets()
        audio = fake.add("AudioClip", {"m_Name": "SFX_Whale", "m_Length": 10.63468})
        event = fake.add("MonoBehaviour", {
            "m_Name": "SpineSFX_Whale", "m_Script": fake.script("AnimationAudioEvent"),
            "AudioData": {"GroupId": 34, "Volume": 0.800000011920929, "Pitch": -3.0, "Delay": 0.5,
                          "AudioClips": [ptr(audio)]}})
        fake.clip(fake.skeleton("X_bg"), "Whale_01", SoundKeys=[{"Time": 2.5, "Event": ptr(event)},
                                                               {"Time": 3.0, "Event": NULL}])
        bundles = fake.bundles()
        (row,) = clips.sound_keys(bundles, clips.read_clips(bundles))
        self.assertEqual((row["lobby"], row["spine_clip"], row["clip_name"]), ("x_home", "X-Whale_01", "Whale_01"))
        (key,) = row["keys"]
        self.assertEqual({k: key[k] for k in ("time", "event_kind", "volume", "pitch", "delay", "group_id")},
                         {"time": 2.5, "event_kind": "AnimationAudioEvent", "volume": 0.8, "pitch": -3.0,
                          "delay": 0.5, "group_id": 34})
        self.assertEqual((key["clip"]["name"], key["clip"]["length_s"]), ("SFX_Whale", 10.6347))


class IntroMixTest(unittest.TestCase):
    def test_most_common_value_wins_and_a_tie_goes_to_the_first(self):
        votes = [("Look", 0.0, 1), ("Look", 0.2, 0), ("Look", 0.2, 0), ("Touch", 1.0, 0), ("Touch", 0.0, 0)]
        self.assertEqual(clips.most_common_mix(votes),
                         {"Look": {"IntroMix": 0.2, "UseDefaultIntroMix": 0},
                          "Touch": {"IntroMix": 1.0, "UseDefaultIntroMix": 0}})

    def test_every_lobby_votes(self):
        fake = FakeAssets()
        fake.clip(fake.skeleton("X_home"), "Idle_01", IntroMix=0.25)
        self.assertEqual(clips.intro_mix(fake.source()),
                         ({"Idle_01": {"IntroMix": 0.25, "UseDefaultIntroMix": 0}}, []))

    def test_lobby_with_a_broken_reference_is_named_and_does_not_vote(self):
        fake = FakeAssets()
        fake.clip(fake.skeleton("X_home"), "Idle_01")
        fake.clip(999, "Look_01_M")
        mix, unread = clips.intro_mix(fake.source())
        self.assertEqual((mix, [lobby for lobby, _ in unread]), ({}, ["X_home"]))
        self.assertIn("999", unread[0][1])


if __name__ == "__main__":
    unittest.main()
