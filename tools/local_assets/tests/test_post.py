"""post.py(후처리·빛 분류) 단위 테스트. 게임 파일 없이 돈다. 빛 조사는 실제 node 로 돌린다."""
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools" / "local_assets"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import post  # noqa: E402
from test_unity import FakePrefab, ptr  # noqa: E402


def param(value, override=1):
    return {"m_OverrideState": override, "m_Value": value}


def vec(x=1.0, y=1.0, z=1.0, w=0.0):
    return dict(zip("xyzw", (x, y, z, w)))


def lgg(**fields):
    """LiftGammaGain. 적지 않은 항목은 덮어쓰지 않는 기본값."""
    return {"active": 1, **{name: fields.get(name, param(vec(), 0)) for name in ("lift", "gamma", "gain")}}


def color(**fields):
    white = dict.fromkeys("rgba", 1.0)
    return {"active": 1, "colorFilter": param(white, 0),
            **{name: param(0.0, 0) for name in ("postExposure", "contrast", "hueShift", "saturation")}, **fields}


def panini(distance, crop, active=1):
    return {"active": active, "distance": param(distance), "cropToFit": param(crop)}


class Volumes(FakePrefab):
    """volume(노드 이름, 컴포넌트...) 로 PPV 를 붙이는 프리팹."""

    def __init__(self):
        super().__init__()
        self.root = self.node("LobbyX")

    def volume(self, name, weight=1.0, profile=True, **components):
        ids = []
        for cls, tree in components.items():
            script = self.add("MonoScript", {"m_ClassName": cls})
            ids.append(self.add("MonoBehaviour", {"m_Script": ptr(script), **tree}))
        asset = self.add("MonoBehaviour", {"components": [ptr(i) for i in ids]}) if profile else 0
        self.behaviour(self.node(name, self.root), "Volume", weight=weight, sharedProfile=ptr(asset))

    def read(self, weights=None):
        return post.settings(post.read_volumes(self.load()), weights)


class SettingsTest(unittest.TestCase):
    def test_config_uses_the_units_of_the_player(self):
        fake = Volumes()
        fake.volume("PPV", ChromaticAberration={"active": 1, "intensity": param(0.12)},
                    PaniniProjection=panini(1.0, 0.5))
        fake.volume("PPV_C", ColorAdjustments=color(postExposure=param(5.5), contrast=param(68.1),
                                                    saturation=param(10.0)))
        config, components, _ = fake.read()
        self.assertAlmostEqual(config.pop("e"), 45.25483399593904, 12)
        self.assertEqual(config, {"ch": 0.006, "p": [1.0, 0.5], "c": 1.681, "s": 1.1})
        self.assertEqual(components, {"ca": 0.12, "panini": {"active": True, "d": 1.0, "crop": 0.5}})

    def test_values_that_are_not_overridden_do_nothing(self):
        fake = Volumes()
        fake.volume("PPV", ChromaticAberration={"active": 1, "intensity": param(0.12, 0)},
                    LiftGammaGain=lgg(gain=param(vec(0.5), 0)), PaniniProjection=panini(1.0, 1.0, active=0))
        fake.volume("PPV_C", ColorAdjustments=color(postExposure=param(5.5, 0), contrast=param(20.0, 0)))
        config, components, slot = fake.read()
        self.assertEqual((config, slot), ({}, {}))
        self.assertFalse(components["panini"]["active"])
        self.assertEqual(components["lg"]["gain"], [0.5, 1.0, 1.0, 0.0, 0])

    def test_lift_gamma_gain_follow_the_urp_conversion(self):
        # G2L(1)*0.8 - 휘도(0.8) + 1 + w. 세 채널이 같으면 w 만 남는다
        fake = Volumes()
        fake.volume("PPV", LiftGammaGain=lgg(gain=param(vec(w=-0.0487)), gamma=param(vec(w=0.25)),
                                             lift=param(vec(w=0.02))))
        config = fake.read()[0]
        for name, expected in (("g", 0.9513), ("gm", 0.8), ("l", 0.02)):
            for value in config[name]:
                self.assertAlmostEqual(value, expected, 4)
        fake = Volumes()
        fake.volume("PPV", LiftGammaGain=lgg(gain=param(vec(0.8976, 0.9115, 1.0))))
        config = fake.read()[0]
        self.assertEqual(config.keys(), {"g"})
        for value, expected in zip(config["g"], (0.97158, 0.99376, 1.14546)):
            self.assertAlmostEqual(value, expected, 4)

    def test_inactive_component_is_left_out(self):
        fake = Volumes()
        fake.volume("PPV", LiftGammaGain={**lgg(gain=param(vec(0.5))), "active": 0})
        self.assertEqual(fake.read(), ({}, {}, {}))

    def test_slot_keeps_weights_the_static_value_and_the_curve(self):
        fake = Volumes()
        fake.volume("PPV", weight=0.888)
        fake.volume("PPV_C", weight=0.04, ColorAdjustments=color(
            postExposure=param(3.0), contrast=param(0.0), hueShift=param(-86.0),
            colorFilter=param({"r": 2.0, "g": 1.0, "b": 0.5, "a": 1.0})))
        fake.volume("PPV_D", profile=False)
        slot = fake.read([[0.0, 0, 0, 0, 1.0], [0.4, 1, 2, 3, 0.5]])[2]
        self.assertEqual(slot, {"baseW": 0.888, "noD": True, "C": {
            "w": 0.04, "keys": [[0.0, 1.0], [0.4, 0.5]], "eEV": 3.0, "con": 0.0, "hue": -86.0, "cf": [2.0, 1.0, 0.5]}})

    def test_color_volume_without_a_profile_changes_nothing(self):
        fake = Volumes()
        fake.volume("PPV")
        fake.volume("PPV_C", profile=False)
        self.assertEqual(fake.read([[0.0, 0, 0, 0, 1.0]]), ({}, {}, {}))

    def test_lens_distortion(self):
        fake = Volumes()
        fake.volume("PPV")
        fake.volume("PPV_L", weight=0.0, LensDistortion={
            "m_Name": "LensDistortion", "active": 1, "intensity": param(-0.5), "xMultiplier": param(1.0),
            "yMultiplier": param(0.9, 0), "center": param({"x": 0.5, "y": 0.4}), "scale": param(1.0)})
        self.assertEqual(fake.read()[1], {"lens": {
            "intensity": -0.5, "intensity_ov": 1, "cx": 0.5, "cy": 0.4, "center_ov": 1, "scale": 1.0, "scale_ov": 1,
            "sx": 1.0, "sx_ov": 1, "sy": 0.9, "sy_ov": 0, "m_Name": "LensDistortion"}})

    def test_volume_the_player_cannot_apply_is_reported(self):
        fake = Volumes()
        fake.volume("PPV", Bloom={"active": 1}, DepthOfField={"active": 0})
        fake.volume("PPV_X")
        self.assertEqual(post.unknown(post.read_volumes(fake.load())), ["PPV Bloom", "PPV_X"])


class RenderModeTest(unittest.TestCase):
    TIERS = {"A_home": "T1", "B_home": "T3"}

    def mode(self, key, post_config=None, overrides=None, cov=None):
        return post.render_mode(key, self.TIERS, post_config or {}, overrides or {}, cov or {})

    def test_order_is_override_tier_grading_coverage(self):
        graded = {"a_home": {"g": [1, 1, 1]}, "b_home": {"g": [1, 1, 1]}}
        self.assertEqual(self.mode("B_home", graded, {"b_home": "v2"}), "v2")
        self.assertEqual(self.mode("B_home", cov={"B_home": 2.0}), "plain")
        self.assertEqual(self.mode("A_home", graded, cov={"A_home": 2.0}), "plain")
        self.assertEqual(self.mode("A_home", {"a_home": {"gm": [1, 1, 1]}}), "plain")
        self.assertEqual(self.mode("A_home", {"a_home": {"l": [1, 1, 1]}}), "v2")
        self.assertEqual(self.mode("A_home", cov={"A_home": 0.79}), "plain")
        self.assertEqual(self.mode("A_home", cov={"a_home": 0.8}), "v2")
        self.assertEqual(self.mode("New_home"), "v2")

    def test_variant_borrows_the_grading_of_its_base_one_suffix_at_a_time(self):
        base = {"ch0070_home": {"g": [1, 1, 1]}}
        self.assertEqual(self.mode("CH0070_home_GL", base), "plain")
        self.assertEqual(self.mode("CH0070_home_GL", {"ch0070": {"g": [1, 1, 1]}, "ch0070_home": {}}), "v2")


# ─── 빛 조사 ───

def number(value: int) -> bytes:
    """Spine 의 가변 길이 정수."""
    out = bytearray()
    while value > 0x7F:
        out.append(value & 0x7F | 0x80)
        value >>= 7
    return bytes([*out, value])


def text(value: str) -> bytes:
    return number(len(value) + 1) + value.encode()


def skel(slots, bone_scale=1.0) -> bytes:
    """뼈 하나와, (이름, 블렌드, 투명도 0~255, 너비, 높이) 네모 메시 슬롯들만 있는 Spine 4.2 skel."""
    floats = lambda *values: struct.pack(f">{len(values)}f", *values)
    out = bytes(8) + text("4.2.0") + floats(0, 0, 0, 0, 100) + b"\0"
    out += number(len(slots)) + b"".join(text(s[0]) for s in slots)
    out += number(1) + text("root") + floats(0, 0, 0, bone_scale, 1, 0, 0, 0) + b"\0\0"
    out += number(len(slots))
    for index, (name, blend, alpha, _, _) in enumerate(slots):
        out += text(name) + number(0) + bytes([255, 255, 255, alpha]) + b"\xff" * 4 + number(index + 1) + number(blend)
    out += number(0) * 4                                    # 제약 네 종류
    out += number(len(slots))
    for index, (_, _, _, w, h) in enumerate(slots):
        out += number(index) + number(1) + number(index + 1) + b"\2" + number(4) + number(4)
        out += floats(0, 0, w, 0, w, h, 0, h) + floats(*[0] * 8) + b"".join(number(i) for i in (0, 1, 2, 0, 2, 3))
    return out + number(0) * 3                              # 스킨, 이벤트, 애니메이션


class LightTierTest(unittest.TestCase):
    NORMAL, ADDITIVE = 0, 1

    def tier(self, *skels):
        return post.light_tier("X_home", dict(enumerate(skels)))

    def test_largest_single_light_decides(self):
        share = lambda part, alpha=255, blend=self.ADDITIVE: ("light", blend, alpha, 2800, 1575 * part)
        self.assertEqual(self.tier(skel([share(0.81)])), "T1")
        self.assertEqual(self.tier(skel([share(0.79), share(0.79)])), "T2")     # 더하지 않는다
        self.assertEqual(self.tier(skel([share(1.5, alpha=127)])), "T2")        # 슬롯의 투명도를 곱한다
        self.assertEqual(self.tier(skel([share(0.09)])), "T3")
        self.assertEqual(self.tier(skel([share(2, blend=self.NORMAL)])), "T3")
        self.assertEqual(self.tier(skel([])), "T3")
        self.assertEqual(self.tier(skel([share(0.5)], bone_scale=2)), "T1")     # 뼈를 거친 월드 면적이다

    def test_background_skeleton_counts(self):
        self.assertEqual(self.tier(skel([]), skel([("sun", 3, 255, 2800, 1575)])), "T1")

    def test_unreadable_skeleton_is_an_error_not_a_tier(self):
        with self.assertRaisesRegex(ValueError, "X_home"):
            self.tier(b"not a skeleton")

    def test_missing_node_says_what_to_install(self):
        with mock.patch.object(post.shutil, "which", return_value=None), \
                self.assertRaisesRegex(ValueError, "Node.js"):
            self.tier(skel([]))

    def test_missing_package_says_what_to_run(self):
        with tempfile.TemporaryDirectory() as temp:     # 가까운 node_modules 가 없는 곳의 사본
            script = Path(temp) / post.CENSUS.name
            script.write_bytes(post.CENSUS.read_bytes())
            with mock.patch.object(post, "CENSUS", script), self.assertRaisesRegex(ValueError, "npm install"):
                self.tier(skel([]))


if __name__ == "__main__":
    unittest.main()
