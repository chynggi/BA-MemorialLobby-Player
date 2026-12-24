"""timeline.py(오프닝·활성 구간·플래시) 단위 테스트. 게임 파일 없이 돈다."""
import struct
import sys
import unittest
import zlib
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools" / "local_assets"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import timeline  # noqa: E402
from test_unity import NULL, FakePrefab, ptr  # noqa: E402

INF = 1e9
FIRST = -3.4028234663852886e38      # 게임 클립의 첫 프레임 시각
IS_ACTIVE, ALPHA, RED, WEIGHT = (zlib.crc32(n.encode()) for n in ("m_IsActive", "m_Color.a", "m_Color.r", "weight"))


def words(frames) -> list[int]:
    """[(시각, [(색인, a, b, c, d), ...]), ...] → streamed 클립의 uint 배열."""
    out = []
    bits = lambda x: struct.unpack("<I", struct.pack("<f", x))[0]
    for time, keys in frames:
        out += [bits(time), len(keys)]
        for index, *coefficients in keys:
            out += [index, *map(bits, coefficients)]
    return out


def binding(path, attribute, type_id=1, **extra):
    return {"path": zlib.crc32(path.encode()), "attribute": attribute, "typeID": type_id, "customType": 0,
            "isPPtrCurve": 0, **extra}


def animation(bindings, frames=(), constants=(), stop=0.0, dense=0):
    streamed = {key[0] for _, keys in frames for key in keys}
    return {"m_Name": "Recorded", "m_ClipBindingConstant": {"genericBindings": bindings},
            "m_MuscleClip": {"m_StopTime": stop, "m_Clip": {"data": {
                "m_StreamedClip": {"data": words(frames), "curveCount": len(streamed)},
                "m_DenseClip": {"m_CurveCount": dense}, "m_ConstantClip": {"data": list(constants)}}}}}


def steps(*values):
    """[(시각, 값), ...] → 곡선 0번의 계단 프레임."""
    return [(FIRST, [(0, 0, 0, 0, values[0][1])]), *((t, [(0, 0, 0, 0, v)]) for t, v in values)]


class CurveTest(unittest.TestCase):
    def test_streamed_keys_are_time_and_cubic_coefficients(self):
        clip = animation([binding("Glow", ALPHA, 212), binding("PPV/PPV_C", WEIGHT, 114)],
                         [(FIRST, [(0, 0, 0, 0, 1), (1, 0, 0, 0, 0.5)]),
                          (0.0, [(0, 16, -12, 0, 1)]), (0.5, [(0, 0, 0, 0, 0), (1, 2, 3, 4, 5)])])
        sprite, volume = timeline.streamed_curves(clip)
        self.assertEqual((sprite.path, sprite.attribute, sprite.type_id), (zlib.crc32(b"Glow"), ALPHA, 212))
        self.assertEqual(sprite.keys, [[0.0, 16.0, -12.0, 0.0, 1.0], [0.5, 0.0, 0.0, 0.0, 0.0]])
        self.assertEqual(volume.keys, [[0.5, 2.0, 3.0, 4.0, 5.0]])

    def test_position_takes_three_curves_and_constants_follow_the_streamed_ones(self):
        clip = animation([binding("A", 1, 4), binding("sprite", 0, 212, isPPtrCurve=1), binding("B", IS_ACTIVE)],
                         [(0.0, [(0, 0, 0, 0, 7)])], constants=[8, 9, 1])
        curves = timeline.streamed_curves(clip)
        self.assertEqual([(c.path == zlib.crc32(b"A"), c.component, c.keys[0][4]) for c in curves],
                         [(True, 0, 7.0), (True, 1, 8.0), (True, 2, 9.0), (False, 0, 1.0)])

    def test_dense_curves_are_refused(self):
        with self.assertRaisesRegex(ValueError, "dense"):
            timeline.streamed_curves(animation([], dense=1))

    def test_open_segments_without_an_end_reach_the_marker(self):
        keys = lambda *values: [[t, 0, 0, 0, v] for t, v in values]
        self.assertEqual(timeline.active_segments(keys((0, 1), (4, 0))), [[0, 4]])
        self.assertEqual(timeline.active_segments(keys((0, 0), (4, 1))), [[4, INF]])
        self.assertEqual(timeline.active_segments(keys((0, 1), (6.9, 0), (16, 1))), [[0, 6.9], [16, INF]])
        self.assertEqual(timeline.active_segments(keys((0, 0),)), [])


class FakeTimeline(FakePrefab):
    """프리팹과 타임라인을 한 번들에 담는다. 첫 노드가 프리팹 루트다."""

    def __init__(self):
        super().__init__()
        self.root = self.node("LobbyX")
        self.tracks, self.bindings, self.references = [], [], []
        self.wrap = 2       # None: 끝나면 그래프를 없앤다

    def track(self, cls, clips=(), bind=0, **fields) -> int:
        script = self.add("MonoScript", {"m_ClassName": cls})
        path_id = self.add("MonoBehaviour", {
            "m_Script": ptr(script), "m_Name": cls, "m_Muted": 0, "m_Children": [], "m_InfiniteClip": NULL,
            "m_Clips": [{"m_Start": start, "m_Duration": length, "m_Asset": ptr(asset), "m_DisplayName": "표시 이름"}
                        for start, length, asset in clips], **fields})
        self.tracks.append(path_id)
        self.bindings.append({"key": ptr(path_id), "value": ptr(bind)})
        return path_id

    def recorded(self, bind, clip):
        self.track("AnimationTrack", bind=bind, m_InfiniteClip=ptr(self.add("AnimationClip", clip)))

    def control(self, node, *spans, post=2):
        name = str(len(self.references))
        self.references.append((name, ptr(node)))
        asset = self.add("MonoBehaviour", {
            "sourceGameObject": {"exposedName": name}, "active": 1, "postPlayback": post, "searchHierarchy": 0,
            "updateParticle": 1})
        return self.track("ControlTrack", [(start, end - start, asset) for start, end in spans])

    def particle(self, node, awake=True) -> str:
        return str(self.component(node, "ParticleSystem", {"playOnAwake": awake}))

    def load(self):
        asset = self.add("MonoBehaviour", {"m_Name": "X_Timeline", "m_Tracks": [ptr(t) for t in self.tracks]})
        self.component(self.root, "PlayableDirector", {
            "m_PlayableAsset": ptr(asset), "m_WrapMode": self.wrap, "m_SceneBindings": self.bindings,
            "m_ExposedReferences": {"m_References": self.references}})
        return super().load()

    def windows(self):
        prefab = self.load()
        return timeline.activation_windows(prefab, timeline.read_timeline(prefab))


class ActivationTest(unittest.TestCase):
    def test_recorded_state_reaches_the_particles_below_the_hashed_path(self):
        fake = FakeTimeline()
        start = fake.node("fx", fake.node("BG", fake.root), active=False)
        idle = fake.particle(fake.node("boke", start))
        always = fake.particle(fake.node("dust", fake.root))
        fake.recorded(fake.root, animation([binding("BG/fx", IS_ACTIVE)], steps((0, 0), (4, 1))))
        self.assertEqual(fake.windows(), {idle: [[4, INF]]})
        self.assertNotIn(always, fake.windows())

    def test_control_clip_opens_only_the_object_it_references(self):
        # 이름이 같은 다른 오브젝트는 건드리지 않는다
        fake = FakeTimeline()
        intro = fake.particle(fake.node("dust", fake.root, active=False))
        fake.particle(fake.node("dust", fake.root))
        fake.control(fake.trees[int(intro)]["m_GameObject"]["m_PathID"], (0.2, 1.1), (1.2, 1.6))
        self.assertEqual(fake.windows(), {intro: [[0.2, 1.1], [1.2, 1.6]]})

    def test_windows_of_the_chain_are_intersected_and_an_inactive_child_stays_off(self):
        fake = FakeTimeline()
        outer = fake.node("outer", fake.root, active=False)
        inner = fake.node("inner", outer)
        shown = fake.particle(fake.node("a", inner))
        fake.particle(fake.node("b", inner, active=False))
        fake.control(outer, (0, 10))
        fake.recorded(fake.root, animation([binding("outer/inner", IS_ACTIVE)], steps((0, 0), (4, 1))))
        self.assertEqual(fake.windows(), {shown: [[4, 10]]})

    def test_active_object_is_hidden_outside_its_clips_and_returns_when_the_timeline_ends(self):
        fake = FakeTimeline()
        node = fake.node("fx", fake.root)
        awake, manual = fake.particle(node), fake.particle(node, awake=False)
        fake.control(node, (2, 8))
        fake.track("SpineAnimationStateTrack", [(0, 20, 0)])
        # 스스로 재생하지 않는 파티클은 오브젝트가 다시 켜져도 돌지 않는다
        self.assertEqual(fake.windows(), {awake: [[2, 8], [20, INF]], manual: [[2, 8]]})

    def test_director_that_never_stops_does_not_return_the_object(self):
        for wrap in (0, 1):     # Hold, Loop: 그래프가 남아 있어 postPlayback 이 오지 않는다
            with self.subTest(wrap=wrap):
                fake = FakeTimeline()
                fake.wrap = wrap
                node = fake.node("fx", fake.root)
                shown = fake.particle(node)
                fake.control(node, (2, 8))
                fake.track("SpineAnimationStateTrack", [(0, 20, 0)])
                self.assertEqual(fake.windows(), {shown: [[2, 8]]})

    def test_active_object_switched_off_for_good_gets_an_empty_window(self):
        fake = FakeTimeline()
        off = fake.particle(fake.node("fx", fake.root))
        fake.recorded(fake.root, animation([binding("fx", IS_ACTIVE)], constants=[0.0]))
        self.assertEqual(fake.windows(), {off: [[0, 0]]})

    def test_track_without_a_binding_and_muted_track_drive_nothing(self):
        fake = FakeTimeline()
        fake.particle(fake.node("fx", fake.root))
        clip = animation([binding("fx", IS_ACTIVE)], steps((0, 0), (4, 1)))
        fake.recorded(0, clip)
        fake.recorded(fake.root, clip)
        fake.trees[fake.tracks[1]]["m_Muted"] = 1
        self.assertEqual(fake.windows(), {})

    def test_activation_track_opens_its_bound_object(self):
        fake = FakeTimeline()
        node = fake.node("FX", fake.root, active=False)
        star = fake.particle(node)
        fake.track("ActivationTrack", [(8, 2, 0)], bind=node, m_PostPlaybackState=3)
        self.assertEqual(fake.windows(), {star: [[8, 10]]})


class ControlTest(unittest.TestCase):
    def test_every_clip_is_listed_for_every_particle_below(self):
        fake = FakeTimeline()
        node = fake.node("fx", fake.node("off", fake.root, active=False), active=False)
        star = fake.particle(fake.node("star", node))
        track = fake.control(node, (1, 3))
        prefab = fake.load()
        ((window,),) = [timeline.control_windows(prefab, timeline.read_timeline(prefab))[star]]
        self.assertEqual({k: window[k] for k in ("t0", "t1", "display", "track_pid", "ancestors_active")},
                         {"t0": 1, "t1": 3, "display": "표시 이름", "track_pid": str(track), "ancestors_active": False})


class FlashTest(unittest.TestCase):
    def flash(self, bindings, frames=(), constants=(), profiles=("_C", "_D")):
        fake = FakeTimeline()
        for name in ("Glow", "PPV_C", "PPV_D"):
            node = fake.node(name, fake.root)
            if name[-2:] in ("_C", "_D"):
                value = lambda v, on=1: {"m_OverrideState": on, "m_Value": v}
                component = fake.add("MonoBehaviour", {
                    "active": 1, "postExposure": value(5.5), "contrast": value(0.0, 0),
                    "colorFilter": value({"r": 1.0, "g": 1.0, "b": 1.0, "a": 1.0}), "hueShift": value(0.0, 0),
                    "saturation": value(0.0, 0)} if name.endswith("_C") else {
                    "active": 1, "mode": value(1), "gaussianStart": value(0.0), "gaussianEnd": value(0.0),
                    "gaussianMaxRadius": value(1.5), "focusDistance": value(10.0)})
                profile = fake.add("MonoBehaviour", {"components": [ptr(component)]})
                fake.behaviour(node, "Volume", sharedProfile=ptr(profile if name[-2:] in profiles else 0))
        fake.recorded(fake.root, animation(bindings, frames, constants))
        prefab = fake.load()
        return timeline.flash_curves(prefab, timeline.read_timeline(prefab))

    def test_channels_come_from_the_bindings(self):
        flash = self.flash([binding("Glow", ALPHA, 212), binding("PPV_C", WEIGHT, 114), binding("PPV_D", WEIGHT, 114)],
                           constants=[0.1, 0.2, 0.3])
        self.assertEqual([flash[c] for c in ("sprite", "exposure", "dof")],
                         [[[0.0, 0.0, 0.0, 0.0, v]] for v in (0.1, 0.2, 0.3)])
        self.assertEqual(flash["params"]["color"]["postExposure"], {"ov": 1, "v": 5.5})
        self.assertEqual(flash["params"]["color"]["filter"]["v"], [1.0, 1.0, 1.0, 1.0])
        self.assertEqual(flash["params"]["dof"]["maxRadius"], {"ov": 1, "v": 1.5})
        self.assertNotIn("tint", flash)

    def test_tint_is_kept_only_when_the_sprite_is_not_white(self):
        color = [binding("Glow", zlib.crc32(f"m_Color.{c}".encode()), 212) for c in "argb"]
        self.assertNotIn("tint", self.flash(color, constants=[1, 1, 1, 1]))
        self.assertEqual(self.flash(color, constants=[1, 0, 0, 0])["tint"], [[0.0, 0.0, 0.0, 0.0, 0]])
        self.assertNotIn("tintG", self.flash(color, constants=[1, 0, 0, 0]))
        self.assertEqual(self.flash(color, constants=[1, 0, 0.5, 0])["tintG"], [[0.0, 0.0, 0.0, 0.0, 0.5]])

    def test_volume_without_a_profile_has_no_parameters(self):
        flash = self.flash([binding("PPV_C", WEIGHT, 114)], constants=[0.5], profiles=("_D",))
        self.assertEqual(list(flash["params"]), ["dof"])

    def test_eyelids_are_kept_only_where_the_player_can_draw_them(self):
        # 플레이어의 눈꺼풀은 y=±950 인 스프라이트에 맞춰져 있다. 다른 배치에 쓰면 화면을 가린 채 남는다
        for y, expected in ((950, ["eyeframe1", "params"]), (1300, None)):
            with self.subTest(y=y):
                fake = FakeTimeline()
                fake.node("eyeframe_1", fake.root, pos=(0, y, 0))
                fake.recorded(fake.root, animation([binding("eyeframe_1", 3, 4)], constants=[600, 750, 1]))
                prefab = fake.load()
                flash = timeline.flash_curves(prefab, timeline.read_timeline(prefab))
                self.assertEqual(flash and list(flash), expected)

    def test_no_curves_means_no_flash(self):
        self.assertIsNone(self.flash([binding("gone", ALPHA, 212)], constants=[1]))

    def test_opening_ends_at_the_last_flash_key(self):
        self.assertEqual(timeline.last_key({"sprite": [[0, 0, 0, 0, 1], [12.5, 0, 0, 0, 0]],
                                            "dof": [[12.7, 0, 0, 0, 0]], "params": {}}), 12.7)
        self.assertEqual(timeline.last_key(None), 0.0)


class TrackTest(unittest.TestCase):
    def test_spine_clips_are_sorted_and_empty_ones_dropped(self):
        fake = FakeTimeline()
        clip = lambda skeleton, name: fake.add("MonoBehaviour", {"template": {"animationReference": ptr(
            fake.add("MonoBehaviour", {"m_Name": f"{skeleton}-{name}", "ClipName": name}))}})
        empty = fake.add("MonoBehaviour", {"template": {"animationReference": NULL}})
        name = "Spine Animation State Track"
        fake.track("SpineAnimationStateTrack", [(12, 5, clip("X_home", "Idle_01")), (4, 8, clip("X_home", "Start_Idle_01")),
                                                (0, 1, empty)], m_Name=name + " (2)")
        fake.track("SpineAnimationStateTrack", [(0, 6, clip("X_00", "Start_Idle_01"))], m_Name=name + " (1)")
        fake.control(fake.root, (4, 10))
        fake.track("ControlTrack", [(1, 2, 0)], m_Name="FX1")
        prefab = fake.load()
        self.assertEqual(timeline.spine_schedule(timeline.read_timeline(prefab)), {
            "duration": 17, "control": [{"start": 1, "end": 3}, {"start": 4, "end": 10}],
            "tracks": [
                {"spineTrack": 0, "start": 0, "duration": 6, "anim": "Start_Idle_01", "skeleton": "X_00"},
                {"spineTrack": 1, "start": 4, "duration": 8, "anim": "Start_Idle_01", "skeleton": "X_home"},
                {"spineTrack": 1, "start": 12, "duration": 5, "anim": "Idle_01", "skeleton": "X_home"}]})


class ToggleTest(unittest.TestCase):
    def test_event_int_is_the_index_into_toggle_objects(self):
        event = lambda time, name, index: {"time": time, "name": name, "int": index, "float": 0.0, "string": ""}
        events = {"Idle_01": [event(5, "EnableObject", 1), event(6, "EnableObject", 0), event(13.33333, "DisableObject", 1),
                              event(20, "EnableObject", 1), event(21, "Talk", 1), event(25, "DisableObject", 1)],
                  "Talk_01_M": [event(0.4, "EnableObject", 0)]}
        self.assertEqual(timeline.toggle_windows(events, [["10"], ["11", "12"], []]), {
            "11": [["Idle_01", 5, 13.3333], ["Idle_01", 20, 25]], "12": [["Idle_01", 5, 13.3333], ["Idle_01", 20, 25]],
            "10": [["Idle_01", 6, INF], ["Talk_01_M", 0.4, INF]]})


if __name__ == "__main__":
    unittest.main()
