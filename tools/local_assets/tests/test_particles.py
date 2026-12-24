"""particles.py(파티클) 단위 테스트. 게임 파일 없이 돈다."""
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools" / "local_assets"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import particles  # noqa: E402
from test_unity import FakePrefab, ptr  # noqa: E402


def key(time, value, slope=0.0):
    return {"time": time, "value": value, "inSlope": slope, "outSlope": slope, "weightedMode": 0}


def mmc(state=0, scalar=0.0, low=0.0, high=(), lows=()):
    return {"minMaxState": state, "scalar": scalar, "minScalar": low,
            "maxCurve": {"m_Curve": list(high)}, "minCurve": {"m_Curve": list(lows)}}


def rgba(r=1.0, g=1.0, b=1.0, a=1.0):
    return dict(zip("rgba", (r, g, b, a)))


def gradient(state=0, high=None, low=None):
    ramp = {**{f"key{i}": rgba() for i in range(8)}, **{f"{k}time{i}": 65535 * (i == 1) for i in range(8)
                                                        for k in ("c", "a")},
            "m_NumColorKeys": 2, "m_NumAlphaKeys": 2}
    return {"minMaxState": state, "maxColor": high or rgba(), "minColor": low or rgba(),
            "maxGradient": ramp, "minGradient": ramp}


def particle_system(**modules) -> dict:
    """꺼진 모듈까지 다 있는 ParticleSystem 트리. modules 로 모듈별 값을 덮어쓴다."""
    def curves(*names):
        return {name: mmc() for name in names}

    tree = {
        "lengthInSec": 5.0, "simulationSpeed": 1.0, "cullingMode": 0, "ringBufferMode": 0, "emitterVelocityMode": 0,
        "looping": True, "prewarm": True, "playOnAwake": True, "useUnscaledTime": False, "autoRandomSeed": False,
        "startDelay": mmc(), "moveWithTransform": 0, "scalingMode": 0, "randomSeed": 7,
        "InitialModule": {"enabled": True, **curves("startLifetime", "startSpeed", "startSize", "startSizeY",
                                                    "startSizeZ", "startRotation", "startRotationX",
                                                    "startRotationY", "gravityModifier"),
                          "startColor": gradient(), "maxNumParticles": 10, "size3D": False, "rotation3D": False,
                          "randomizeRotationDirection": 0.0, "customEmitterVelocity": dict.fromkeys("xyz", 0.0)},
        "ShapeModule": {"enabled": True, "type": 5, "angle": 25.0, "length": 5.0, "radiusThickness": 1.0,
                        "donutRadius": 0.2, "placementMode": 0, "alignToDirection": False,
                        "randomDirectionAmount": 0.0, "sphericalDirectionAmount": 0.0, "randomPositionAmount": 0.0,
                        "m_Texture": ptr(0), "radius": {"value": 1.0}, "arc": {"value": 360.0},
                        **{n: dict.fromkeys("xyz", 0.0) for n in ("boxThickness", "m_Position", "m_Rotation")},
                        "m_Scale": dict.fromkeys("xyz", 1.0)},
        "EmissionModule": {"enabled": True, "rateOverTime": mmc(scalar=3.0), "rateOverDistance": mmc(),
                           "m_Bursts": []},
        "SizeModule": {"enabled": False, "separateAxes": False, **curves("curve", "y", "z")},
        "RotationModule": {"enabled": False, "separateAxes": False, **curves("curve", "x", "y")},
        "ColorModule": {"enabled": False, "gradient": gradient(1)},
        "UVModule": {"enabled": False, "fps": 30.0, "tilesX": 1, "tilesY": 1, "animationType": 0, "rowIndex": 0,
                     "cycles": 1.0, "rowMode": 1, **curves("frameOverTime", "startFrame")},
        "VelocityModule": {"enabled": False, "inWorldSpace": False,
                           **curves(*"xyz", *(o + a for o in ("orbital", "orbitalOffset") for a in "XYZ"),
                                    "radial", "speedModifier")},
        "ForceModule": {"enabled": False, "inWorldSpace": False, **curves(*"xyz")},
        "ClampVelocityModule": {"enabled": False, "separateAxis": False, "dampen": 0.0,
                                "multiplyDragByParticleSize": True, "multiplyDragByParticleVelocity": True,
                                **curves(*"xyz", "magnitude", "drag")},
        "SubModule": {"enabled": False, "subEmitters": []},
        "TrailModule": {"enabled": False}, "ColorBySpeedModule": {"enabled": False},
        "SizeBySpeedModule": {"enabled": False},
        "CustomDataModule": {"enabled": False, "mode0": 0, "mode1": 0, "vectorComponentCount0": 4,
                             "vectorComponentCount1": 4,
                             **curves(*(f"vector{i}_{j}" for i in (0, 1) for j in range(4)))},
        **{n: {"enabled": False} for n in particles.MODULES if n not in (
            "SubModule", "TrailModule", "ClampVelocityModule", "SizeBySpeedModule", "ColorBySpeedModule",
            "CustomDataModule")},
    }
    for name, value in modules.items():
        tree[name] = {**tree[name], **value} if isinstance(value, dict) else value
    return tree


def particle_renderer(material=0, **fields) -> dict:
    zero = dict.fromkeys("xyz", 0.0)
    return {"m_Enabled": True, "m_Materials": [ptr(material)], "m_SortingOrder": 0, "m_SortingFudge": 0.0,
            "m_RenderMode": 0, "m_LengthScale": 2.0, "m_VelocityScale": 0.0, "m_CameraVelocityScale": 0.0,
            "m_MinParticleSize": 0.0, "m_MaxParticleSize": 0.5, "m_SortMode": 0, "m_RenderAlignment": 0,
            "m_MeshDistribution": 0, "m_NormalDirection": 1.0, "m_AllowRoll": True, "m_Pivot": zero, "m_Flip": zero,
            **{m: ptr(0) for m in ("m_Mesh", "m_Mesh1", "m_Mesh2", "m_Mesh3")}, **fields}


class Lobby(FakePrefab):
    """골격 뼈 노드 root > All_Layer 가 있는 로비. scale 은 골격 노드의 배율이다."""

    def __init__(self, scale=100, layer=None):
        super().__init__()
        self.root = self.node("LobbyX")
        self.home = self.node("X_home", self.root, pos=(0, -962.0, 0), scale=scale)
        self.anchor = self.node("SkeletonUtility-SkeletonRoot", self.home)
        self.bone = self.node("root", self.anchor)
        self.layer = self.node("All_Layer", self.bone, **(layer or {"pos": (0, 9.62, 0)}))
        animation = self.behaviour(self.home, "SkeletonAnimation")
        character = self.behaviour(self.root, "SpineCharacter", SkeletonAnimation=ptr(animation))
        self.behaviour(self.root, "UILobbyContainer", SpineCharacter=ptr(character))

    def material(self, name="FX_MAT_Dust 1", shader="DSFX/FX_SHADER_Additive_0", **slots):
        shader = self.add("Shader", {"m_ParsedForm": {"m_Name": shader}})
        textures = [(slot, {"m_Texture": ptr(self.texture(texture) if texture else 0),
                            "m_Scale": {"x": 2.0, "y": 1.0}, "m_Offset": {"x": 0.0, "y": 0.5}})
                    for slot, texture in (slots or {"_Texture": "FX_TEX_Dust"}).items()]
        return self.add("Material", {"m_Name": name, "m_Shader": ptr(shader), "m_SavedProperties": {
            "m_TexEnvs": textures, "m_Floats": [("_Multiply", 1.0)], "m_Colors": [("_Color", rgba(4, 4, 4, 1))]}})

    def texture(self, name):
        path_id = self.add("Texture2D", {"m_Name": name})
        self.objects[-1].peek_name = lambda: name
        return path_id

    def particle(self, parent=None, renderer=None, name="dust", material=None, **modules):
        node = self.node(name, parent or self.layer, **modules.pop("at", {}))
        path_id = self.component(node, "ParticleSystem", particle_system(**modules))
        self.component(node, "ParticleSystemRenderer", particle_renderer(
            self.material() if material is None else material, **(renderer or {})))
        return path_id

    def read(self, setup=None):
        return particles.systems(self.load(), setup or {})


class CurveTest(unittest.TestCase):
    def test_four_states(self):
        self.assertEqual(particles.curve(mmc(0, 1.23456789)), {"mode": "scalar", "v": 1.234568})
        self.assertEqual(particles.curve(mmc(1, 2.0, high=[key(0, 0), key(0.333333, 1)])),
                         {"mode": "curve", "keys": [{"t": 0, "v": 0}, {"t": 0.33333, "v": 1}], "mul": 2.0})
        self.assertEqual(particles.curve(mmc(2, 2.0, high=[key(0, 1)], lows=[key(0, -1)])),
                         {"mode": "two-curves", "min": [{"t": 0, "v": -1}], "max": [{"t": 0, "v": 1}], "mul": 2.0})
        self.assertEqual(particles.curve(mmc(3, 5.0, low=-1.0)), {"mode": "two-constants", "min": -1.0, "max": 5.0})

    def test_slopes_on_request(self):
        self.assertEqual(particles.curve(mmc(1, 1.0, high=[key(0, 0, 2.5)]), slopes=True)["keys"],
                         [{"t": 0, "v": 0, "inSlope": 2.5, "outSlope": 2.5}])

    def test_infinite_slope_is_not_written_as_a_number(self):
        """계단 키의 기울기는 무한대다. JS 는 Infinity 를 읽지 못한다."""
        keys = particles.curve(mmc(1, 1.0, high=[key(0, 0, math.inf)]), slopes=True)["keys"]
        json.dumps(keys, allow_nan=False)

    def test_non_finite_value_is_an_error(self):
        with self.assertRaises(ValueError):
            particles.curve(mmc(0, math.nan))


class PlaceTest(unittest.TestCase):
    def test_position_and_axes_in_skeleton_pixels(self):
        fake = Lobby()
        fake.particle(at={"pos": (1, 2, 0), "scale": 2, "z_deg": 90})
        system, = fake.read()["systems"]
        self.assertEqual((system["world3d"], system["world"]), ([100.0, 1162.0, 0.0], [100.0, 1162.0]))
        self.assertEqual(system["vAxes"], [[0.0, 200.0], [-200.0, 0.0], [0.0, 0.0]])
        self.assertEqual((system["axLen"], system["fullNet"], system["pxu"]), ([200.0] * 3, 200.0, 1.0))
        self.assertEqual((system["selfScale"], system["netScale"], system["sizeWorld"]), (2.0, 1.0, 200.0))

    def test_skeleton_scale_is_divided_out(self):
        fake = Lobby(scale=115)
        fake.particle(at={"pos": (1, 0, 0)})
        system, = fake.read()["systems"]
        self.assertAlmostEqual(system["pxu"], 0.8696, 4)
        self.assertEqual((system["world3d"][0], system["fullNet"]), (100.0, 115.0))
        self.assertAlmostEqual(system["fullNet"] * system["pxu"], 100.0, 3)

    def test_axis_length_is_the_length_of_the_axis(self):
        fake = Lobby()
        fake.particle(at={"scale": (3, 0.5, 2), "z_deg": 33})
        system, = fake.read()["systems"]
        for axis, length in list(zip(system["vAxes"], system["axLen"]))[:2]:
            self.assertAlmostEqual(math.hypot(*axis), length, 3)

    def test_followed_bone_uses_the_setup_pose(self):
        """플레이어는 뼈의 기본 자세를 기준으로 움직인다. 프리팹에 다른 자세가 저장된 로비가 있다."""
        fake = Lobby(layer={"pos": (5, 5, 0), "scale": 2.5})
        fake.particle(at={"pos": (1, 0, 0)})
        setup = {"root": ((0, 0, 0), 0.0, (1, 1, 1)), "All_Layer": ((0, 9.62, 0), 0.0, (1, 1, 1))}
        system, = fake.read(setup)["systems"]
        self.assertEqual((system["world3d"], system["fullNet"]), ([100.0, 962.0, 0.0], 100.0))

    def test_flags_of_the_chain(self):
        fake = Lobby()
        off = fake.node("Intro_FX", fake.layer, active=False)
        fake.particle(off)
        fake.particle(at={"active": False}, name="fx_intro")
        first, second = fake.read()["systems"]
        self.assertEqual([(s["goActive"], s["ancInactive"], s["intro"]) for s in (first, second)],
                         [(True, True, True), (False, False, False)])


class SystemTest(unittest.TestCase):
    def one(self, renderer=None, **modules):
        fake = Lobby()
        fake.particle(renderer=renderer, **modules)
        return fake.read()["systems"][0]

    def test_disabled_renderer(self):
        self.assertIs(self.one({"m_Enabled": False})["psrEnabled"], False)

    def test_disabled_emission(self):
        system = self.one(EmissionModule={"enabled": False})
        self.assertEqual((system["emissionEnabled"], system["emissionRate"]), (False, 0.0))

    def test_ids_are_strings(self):
        system = self.one()
        for value in (system["path_id"], system["rendererPathId"], system["material"]["m_PathID"]):
            self.assertIsInstance(value, str)

    def test_disabled_modules_are_null(self):
        system = self.one()
        for name in ("velocityOL", "forceOL", "bursts", "rotationOL", "clampVelocity", "sizeOverLifetime", "dirMod",
                     "trail", "colorBySpeed", "subEmitters", "rateOverDistance", "uvTiles", "uvFrame"):
            self.assertIsNone(system[name], name)

    def test_material(self):
        system = self.one()
        self.assertEqual((system["tex"], system["matShader"], system["matTexST"]),
                         ("FX_MAT_Dust_1", "DSFX/FX_SHADER_Additive_0", [2.0, 1.0, 0.0, 0.5]))
        self.assertEqual((system["matColor"], system["matColorA"], system["matFloats"]),
                         ([4.0, 4.0, 4.0], 1.0, {"_Multiply": 1.0}))
        self.assertEqual(system["matSlots"], {"_Texture": {"tex": "FX_TEX_Dust", "st": [2.0, 1.0, 0.0, 0.5]}})
        self.assertNotIn("matParams", system)

    def test_material_without_main_texture(self):
        fake = Lobby()
        fake.particle(material=fake.material(shader="DSFX/FX_SHADER_Step_0", _Tex_Main=None, _Tex_Mask="FX_TEX_M"))
        system, = fake.read()["systems"]
        self.assertEqual((system["tex"], system["matTexST"], list(system["matSlots"])), (None, None, ["_Tex_Mask"]))
        self.assertEqual(system["matParams"], {"floats": {"_Multiply": 1.0}, "colors": {"_Color": [4.0, 4.0, 4.0, 1.0]}})

    def test_material_named_like_another_texture(self):  # 파일 하나에 두 그림을 담을 수 없다
        fake = Lobby()
        fake.particle(material=fake.material("Smoke 1", _Texture="FX_TEX_Gra"))
        fake.particle(material=fake.material("FX_MAT_Smoke", _Texture="Smoke_1"))
        fake.particle(material=fake.material("Leaf", _Texture="Leaf"))
        result = fake.read()
        self.assertEqual([s["tex"] for s in result["systems"]], ["FX_TEX_Gra", "FX_MAT_Smoke", "Leaf"])
        self.assertEqual({n: t.peek_name() for n, t in result["images"].items()},
                         {"FX_TEX_Gra": "FX_TEX_Gra", "FX_MAT_Smoke": "Smoke_1", "Smoke_1": "Smoke_1", "Leaf": "Leaf"})

    def test_clashing_texture_goes_to_the_lobby_folder(self):
        class Image:
            def read(self):
                self.image = self
                return self

            def save(self, path):
                path.write_bytes(b"")

        with tempfile.TemporaryDirectory() as folder:
            particles._save({"FX_TEX_Water_1": Image(), "FX_TEX_Dust": Image()}, Path(folder), "A_home")
            self.assertEqual(sorted(p.relative_to(folder).as_posix() for p in Path(folder).rglob("*.png")),
                             ["A_home/FX_TEX_Water_1.png", "common/FX_TEX_Dust.png"])

    def test_renderer_without_material_is_left_out(self):
        fake = Lobby()
        fake.particle(material=0)
        self.assertEqual(fake.read()["systems"], [])

    def test_order_is_by_path_id(self):
        fake = Lobby()
        ids = [fake.particle(), fake.particle()]
        fake.trees[fake.trees[fake.layer]["m_GameObject"]["m_PathID"]]      # 계층 순서와 무관하다
        fake.trees[fake.layer]["m_Children"].reverse()
        self.assertEqual([s["path_id"] for s in fake.read()["systems"]], [str(i) for i in ids])


class TableTest(unittest.TestCase):
    def test_custom_data_only_when_enabled(self):
        fake = Lobby()
        fake.particle()
        on = fake.particle(CustomDataModule={"enabled": True, "mode0": 1, "vector0_0": mmc(1, 1.0, high=[key(0, 2)])})
        table = fake.read()["custom"]
        self.assertEqual(list(table), [str(on)])
        self.assertEqual(table[str(on)]["cd1"]["x"], {"mode": 1, "scalar": 1.0, "minScalar": 0.0,
                                                      "maxCurve": [key(0, 2)], "minCurve": []})

    def test_roll_of_local_billboards(self):
        fake = Lobby()
        turned = fake.particle(at={"z_deg": 30}, renderer={"m_RenderAlignment": 2})
        fake.particle(renderer={"m_RenderAlignment": 2})
        fake.particle(at={"z_deg": 30})
        fake.particle(at={"z_deg": 30}, renderer={"m_RenderAlignment": 2, "m_RenderMode": 4})
        self.assertEqual(fake.read()["roll"], {str(turned): 30.0})

    def test_orbital_offsets(self):
        fake = Lobby()
        on = fake.particle(VelocityModule={"enabled": True, "orbitalZ": mmc(scalar=1.0),
                                           "orbitalOffsetX": mmc(scalar=-0.5)})
        fake.particle(VelocityModule={"enabled": False, "orbitalZ": mmc(scalar=1.0),
                                      "orbitalOffsetX": mmc(scalar=-0.5)})
        self.assertEqual(fake.read()["orbit"], {str(on): [-0.5, 0.0, 0.0]})


if __name__ == "__main__":
    unittest.main()
