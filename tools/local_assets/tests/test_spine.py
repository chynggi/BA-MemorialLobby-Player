"""spine.py(스파인과 로비 목록) 단위 테스트. 게임 파일 없이 돈다."""
import struct
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools" / "local_assets"))

from spine import (_Bundles, atlas_pages, index_path, material_tables, mix_entry, needs_merge,  # noqa: E402
                   noise_entry, pair_skeletons, pick_home, shader_family, skel_events, water_queue)
from sources import Sources, load_config  # noqa: E402


class AtlasTest(unittest.TestCase):
    def test_pages_with_blank_lines_and_crlf(self):
        text = ("\r\nA.png\r\nsize:2,2\r\nbody\r\nbounds:0,0,1,1\r\n"
                "\r\nA2.png\r\nsize:2,2\r\nhand\r\n")
        self.assertEqual(atlas_pages(text), ["A.png", "A2.png"])


class SkeletonChoiceTest(unittest.TestCase):
    def test_skel_named_like_the_atlas_wins(self):
        files = ["Hanako_home.skel.bytes", "Hare_home.atlas.txt", "Hare_home.skel.bytes"]
        self.assertEqual(pair_skeletons(files), [("Hare_home.skel.bytes", "Hare_home.atlas.txt")])

    def test_case_differs_and_folders_are_separate(self):
        files = ["juri_home.skel.bytes", "Juri_home.atlas.txt",
                 "X_Scene/X_scene.atlas.txt", "X_Scene/X_scene.skel.bytes"]
        self.assertEqual(sorted(pair_skeletons(files)),
                         [("X_Scene/X_scene.skel.bytes", "X_Scene/X_scene.atlas.txt"),
                          ("juri_home.skel.bytes", "Juri_home.atlas.txt")])

    def test_home_is_neither_scene_nor_bg(self):
        skels = ["Shigure_00/Shigure_00.skel.bytes", "Shigure_home.skel.bytes",
                 "CH0060BG_home/CH0060BG_home.skel.bytes", "Aru_Scene/Aru_scene.skel.bytes"]
        self.assertEqual(pick_home(skels, "Shigure_home"), "Shigure_home.skel.bytes")
        self.assertEqual(pick_home(skels[2:] + ["CH0060_home/CH0060_home.skel.bytes"], "CH0060_home"),
                         "CH0060_home/CH0060_home.skel.bytes")

    def test_index_path_keeps_the_source_folder(self):
        self.assertEqual(index_path("Aru_home/Aru_home.skel.bytes"), "Aru_home/Aru_home.skel")
        self.assertEqual(index_path("Hanako_home.atlas.txt"), "./Hanako_home.atlas")


def material(shader, straight, queue=-1, name="M", **extra):
    return {"name": name, "shader": shader, "queue": queue,
            "floats": {"_StraightAlphaInput": straight}, "colors": {}, "textures": {}, **extra}


class MaterialTest(unittest.TestCase):
    def test_shader_families(self):
        self.assertEqual(shader_family("Spine/Skeleton"), "official")
        self.assertEqual(shader_family("Spine/Skeleton MX Standard"), "mx")
        self.assertEqual(shader_family("Spine/Blend Modes/Skeleton PMA Multiply"), "multiply")
        self.assertIsNone(shader_family("MX/Particle"))

    def test_straight_alpha_input_decides_the_family(self):
        family = lambda *values: material_tables(
            {f"{i}.png": material("Spine/Skeleton", v) for i, v in enumerate(values)}, False)[2]
        self.assertEqual(family(1.0, 1.0), "straight")
        self.assertEqual(family(0.0), "PMA")
        self.assertEqual(family(1.0, 0.0), "mixed")

    def test_page_tables_and_mixed_default(self):
        page_family, queues, _ = material_tables(
            {"a.png": material("Spine/Skeleton", 1.0, 2900),
             "b.png": material("Spine/Blend Modes/Skeleton PMA Multiply", 1.0)}, True)
        self.assertEqual(page_family, {"default_family": "official", "mixed": True,
                                       "pages": {"a.png": "official", "b.png": "multiply"},
                                       "screen_material": True})
        self.assertEqual(queues, {"a.png": 2900, "b.png": -1})
        only_mx = material_tables({"a.png": material("Spine/Skeleton MX Standard", 0.0)}, False)[0]
        self.assertEqual((only_mx["default_family"], only_mx["mixed"]), ("mx", False))

    def test_mix_is_kept_only_when_not_default(self):
        data = {"defaultMix": 0.20000000298023224, "fromAnimation": [], "toAnimation": [], "duration": []}
        self.assertIsNone(mix_entry(data))
        self.assertEqual(mix_entry({**data, "defaultMix": 0.30000001192092896}), {"mix": 0.3})
        self.assertEqual(mix_entry({**data, "fromAnimation": ["Pat_01_M"], "toAnimation": ["Idle_01"],
                                    "duration": [1.0]}),
                         {"custom": [["Pat_01_M", "Idle_01", 1.0]]})

    def test_noise_entry_keeps_only_noise_properties(self):
        mat = material("Spine/Skeleton MX Portrait Noise", 0.0,
                       textures={"_PortraitNoiseTex": "tex_spine_scan_lines", "_MainTex": "P"})
        mat["floats"].update(_GlitchFreq=0.98, _Cull=0.0)
        mat["colors"] = {"_Color": [1, 1, 1, 1], "_OutlineColor": [0, 0, 0, 0]}
        self.assertEqual(noise_entry("P.png", mat), {
            "colors": {"_Color": [1, 1, 1, 1]}, "noise_tex": "tex_spine_scan_lines.png",
            "page_tex": "P.png", "params": {"_GlitchFreq": 0.98},
            "shader": "Spine/Skeleton MX Portrait Noise"})
        self.assertIsNone(noise_entry("P.png", material("Spine/Skeleton", 1.0)))

    def test_noise_material_without_its_texture_is_an_error(self):
        with self.assertRaises(ValueError):
            noise_entry("P.png", material("Spine/Skeleton MX Portrait Noise", 0.0))


class ShaderTest(unittest.TestCase):
    def test_unresolved_shader_is_an_error_naming_lobby_material_and_file(self):
        tree = {"m_Name": "X_home_X", "m_Shader": {"m_FileID": 2, "m_PathID": 5},
                "m_CustomRenderQueue": -1,
                "m_SavedProperties": {"m_TexEnvs": [], "m_Floats": [], "m_Colors": []}}
        externals = [SimpleNamespace(path="a"), SimpleNamespace(path="archive:/CAB-gone/CAB-gone")]
        obj = SimpleNamespace(read_typetree=lambda: tree,
                              assets_file=SimpleNamespace(externals=externals))
        src = SimpleNamespace(resolve=lambda ref, sf, pptr: None)    # 색인에 없는 번들
        with self.assertRaisesRegex(ValueError, "X_home .*X_home_X.*CAB-gone"):
            _Bundles(SimpleNamespace(key="X_home"), src).material(None, obj)


class MergeTest(unittest.TestCase):
    def test_merge_only_when_an_attachment_region_is_missing_from_home(self):
        skin = lambda **atts: {"skins": [{"attachments": {0: atts}}]}
        region = {"type": "region"}
        self.assertFalse(needs_merge(skin(body=region), {"body"}, {"hand"}))
        self.assertTrue(needs_merge(skin(x={"type": "mesh", "path": "hand"}), {"body"}, {"hand"}))
        self.assertFalse(needs_merge(skin(box={"type": "boundingbox"}), set(), {"box"}))


def tiny_skel() -> bytes:
    """이벤트 하나를 가진 애니메이션 하나짜리 spine 4.2 바이너리."""
    text = lambda s: bytes([len(s) + 1]) + s.encode()
    f = lambda x: struct.pack(">f", x)
    head = struct.pack(">ii", 0, 0) + text("4.2.00") + f(0) * 4 + f(100) + b"\0"
    empty = b"\0" * 7                     # 문자열, 뼈, 슬롯, ik, transform, path, physics
    skins = b"\0\0"                       # 기본 스킨 슬롯 0, 추가 스킨 0
    events = b"\x01" + text("Talk") + b"\0" + f(0) + b"\0\0"
    animation = (text("Idle_01") + b"\x01" + b"\0" * 8 + b"\x01"
                 + f(0.5) + b"\0" + b"\x0a" + f(2.0) + text("sound/a"))
    return head + empty + skins + events + b"\x01" + animation


class EventTest(unittest.TestCase):
    def test_events_are_listed_per_animation(self):
        self.assertEqual(skel_events(tiny_skel()), {"Idle_01": [
            {"time": 0.5, "name": "Talk", "int": 5, "float": 2.0, "string": "sound/a"}]})


class WaterQueueTest(unittest.TestCase):
    """실제 원본에서 물결 재질을 읽는다."""

    @classmethod
    def setUpClass(cls):
        try:
            cls.src = Sources(load_config([], ROOT / "tools" / "local_assets" / "local.json"))
        except SystemExit:
            raise unittest.SkipTest("실제 원본(local.json)이 없다")

    def queues(self, key):
        lobby = next(x for x in self.src.lobbies() if x.key == key)
        return water_queue(lobby, self.src, None)["lobby_page_queues.json:water_queues"]

    def test_only_a_lobby_with_the_wave_mesh_has_a_queue(self):
        self.assertEqual(self.queues("Hanako_home"), {"hanako_home": {"queue": 2980}})
        self.assertEqual(self.queues("Aru_home"), {})


if __name__ == "__main__":
    unittest.main()
