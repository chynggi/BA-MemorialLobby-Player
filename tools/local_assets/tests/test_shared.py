"""shared.py(공용 리소스) 테스트. 번들은 머리말만 진짜이고, 안의 객체는 CAB 이름으로 흉내 낸다."""
import contextlib
import io
import json
import struct
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from PIL import Image

ROOT = Path(__file__).resolve().parents[3]
HERE = ROOT / "tools" / "local_assets"
sys.path.insert(0, str(HERE))

import build  # noqa: E402
import shared  # noqa: E402
from sources import Config, Sources  # noqa: E402


def unityfs(cab: str) -> bytes:
    info = bytes(16) + struct.pack(">ii", 0, 1) + struct.pack(">qqI", 0, 0, 4) + cab.encode() + b"\0"
    head = b"UnityFS\0" + struct.pack(">I", 8) + b"5.x.x\0" + b"6000.3.27f2\0"
    head += struct.pack(">qIII", 0, len(info), len(info), 0x40)
    return head + bytes(-len(head) % 16) + info


def member(prefix: str, digit: str, date: str = "2025-07-02") -> str:
    return f"{prefix}{date}_assets_all_{digit * 32}.bundle"


def image(size=(4, 4), color=(255, 255, 255, 255)):
    return Image.new("RGBA", size, color)


class FakeObject:
    def __init__(self, type_name: str, name: str, path_id: int, data=None, tree=None):
        self.type = SimpleNamespace(name=type_name)
        self.name, self.path_id, self.data, self.tree = name, path_id, data, tree
        self.assets_file = SimpleNamespace(externals=[])

    def peek_name(self):
        return self.name

    def read(self):
        return self.data

    def read_typetree(self):
        return self.tree


def texture(name: str, path_id: int, **kwargs) -> FakeObject:
    return FakeObject("Texture2D", name, path_id, SimpleNamespace(m_Name=name, image=image(**kwargs)))


def atlas(name: str, sprites: dict) -> list[FakeObject]:
    """텍스처 1, 재질 2, UIAtlas 3."""
    page = Image.new("RGBA", (8, 8), (0, 0, 0, 0))
    page.paste(image((3, 2), (200, 100, 50, 255)), (4, 1))
    pptr = lambda path_id: {"m_FileID": 0, "m_PathID": path_id}
    material = {"m_SavedProperties": {"m_TexEnvs": [("_MainTex", {"m_Texture": pptr(1)})]}}
    rects = [{"name": n, "x": r[0], "y": r[1], "width": r[2], "height": r[3]} for n, r in sprites.items()]
    return [FakeObject("Texture2D", name, 1, SimpleNamespace(m_Name=name, image=page)),
            FakeObject("Material", name, 2, tree=material),
            FakeObject("MonoBehaviour", "", 3, tree={"material": pptr(2), "mSprites": rects})]


PORTRAITS = "uis-01_common-01_character-_mxload-textures-"
COLLECTIONS = "uis-01_common-14_charactercollect-_mxload-textures-"
ATLAS = "prologdepengroup-assets-_mx-uis-atlas-_mxprolog-"
TEX = "uis-00_images-_mxload-textures-"
FONT = "assets-_mx-uis-_mxcommon-_mxdependency-fonts-"
CAMERA = "assets-_mx-spinelobbies-_mxcommon-_mxdependency-assets-"


class SharedTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.raw, self.out = self.tmp / "raw", self.tmp / "out"
        (self.raw / "bundles").mkdir(parents=True)
        self.config = Config(self.raw, None, self.tmp, "ffmpeg", self.tmp / "build" / "index.json",
                             self.tmp / "assets")
        self.contents: dict[str, list] = {}     # CAB 이름 → 객체
        self.map = self.tmp / "shared_map.json"
        self.ffmpeg_calls = []
        for patch in (mock.patch.object(shared, "SHARED_MAP", self.map),
                      mock.patch.object(shared, "_run_ffmpeg", self.fake_ffmpeg),
                      mock.patch.object(shared.shutil, "which", return_value="ffmpeg"),
                      mock.patch("sources._load_bytes", self.load_bytes)):
            patch.start()
            self.addCleanup(patch.stop)
        for name in ("MemoryLobbyExcel", "CharacterExcel", "CostumeExcel"):
            self.table(name, [])

    def fake_ffmpeg(self, ffmpeg, source, args, target):
        self.ffmpeg_calls.append(target.name)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"ffmpeg:" + Path(source).read_bytes()[:8])

    def load_bytes(self, data: bytes):
        cab = data.split(b"CAB-")[1].split(b"\0")[0].decode()
        if isinstance(self.contents[cab], Exception):
            raise self.contents[cab]
        return SimpleNamespace(objects=self.contents[cab])

    def add(self, zip_name: str, name: str, objects: list, raw: Path | None = None):
        cab = f"{len(self.contents):03d}"
        self.contents[cab] = objects
        with zipfile.ZipFile((raw or self.raw / "bundles") / zip_name, "w") as zf:
            zf.writestr(name, unityfs("CAB-" + cab))

    def table(self, name: str, rows: list[dict]):
        (self.tmp / f"{name}.jsonl").write_text("\n".join(map(json.dumps, rows)), encoding="utf-8")

    def lobby(self, key: str, digit: str):
        name = member(f"assets-_mx-spinelobbies-{key.lower()}-_mxdependency-textures-", digit)
        self.add(f"FullPatch_9{digit}0.zip", name, [])

    def extract(self, entries: dict) -> list[dict]:
        self.map.write_text(json.dumps(entries), encoding="utf-8")
        with contextlib.redirect_stderr(io.StringIO()):
            self.src = Sources(self.config)
            return shared.extract_shared(self.src, self.out)

    def pixel(self, rel: str, at=(0, 0)):
        with Image.open(self.out / rel) as im:
            return im.size, im.convert("RGBA").getpixel(at)

    # ─── 클립 이름별 mix ───

    def clip(self, group: str, digit: str, mix: float) -> str:
        """클립 Idle_<로비> 와 Idle_01 이 든 로비. 번들의 CAB 이름을 돌려준다."""
        pptr = lambda path_id: {"m_FileID": 0, "m_PathID": path_id}
        objects = [FakeObject("TextAsset", group + ".skel", 1),
                   FakeObject("MonoBehaviour", "", 2, tree={"skeletonJSON": pptr(1)}),
                   FakeObject("MonoBehaviour", "", 3, tree={
                       "m_Name": group, "ClipName": "Idle_01", "skeletonDataAsset": pptr(2), "SyncPlayClipObjects": [],
                       "IntroMix": mix, "UseDefaultIntroMix": 0})]
        self.add(f"FullPatch_00{digit}.zip", member(f"assets-_mx-spinelobbies-{group}-_mxdependency-assets-", digit),
                 objects)
        return f"{len(self.contents) - 1:03d}"

    def build(self, force=False):
        """실제 공용 단계. (보고서, mix 표, 남은 경고, 기록된 파일)"""
        report, out = build.Report(), build.Output(self.config.assets)
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            build._shared(out, Sources(self.config), shared.extract_shared, force, report)
        path = self.config.assets / "data" / "clip_intro_mix.json"
        table = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        return report, {name: row["IntroMix"] for name, row in table.items()}, \
            [(w["lobby"], w["code"]) for w in out.shared.get("warnings", ())], out.shared.get("files", [])

    def shared_with_lobbies(self, **mixes) -> list[str]:
        """초상과 대응표 항목 하나가 있는 공용 원본에 로비들을 더한다. 로비마다 CAB 이름을 돌려준다."""
        self.map.write_text(json.dumps({"ui/deco.png": {"type": "Texture2D", "name": "Deco", "bundle_prefix": TEX}}),
                            encoding="utf-8")
        self.add("FullPatch_100.zip", member(TEX, "a"), [texture("Deco", 1)])
        self.add("FullPatch_101.zip", member(COLLECTIONS, "b"),
                 [texture(f"Student_Portrait_{name.upper()}_Collection", i) for i, name in enumerate(mixes, 1)])
        return [self.clip(name + "_home", str(i), mix) for i, (name, mix) in enumerate(mixes.items(), 1)]

    def test_lobby_that_does_not_load_leaves_only_its_own_votes_out(self):
        _, b, c = self.shared_with_lobbies(a=0.5, b=0.25, c=0.25)
        good = self.contents[b], self.contents[c]
        self.contents[b] = self.contents[c] = ValueError("풀 수 없는 번들")
        for run in ("처음", "다시"):
            report, mix, warnings, files = self.build()
            self.assertEqual((report.shared, report.errors, mix), ("converted", [], {"Idle_01": 0.5}), run)
            self.assertEqual(warnings, [("b_home", "clip_mix_partial"), ("c_home", "clip_mix_partial")], run)
            self.assertIn("ui/deco.png", files)
        self.contents[b] = good[0]                          # 하나만 돌아와도 그 로비는 바로 들어간다
        self.contents[b][2].tree["ClipName"] = "Idle_02"
        _, mix, warnings, _ = self.build()
        self.assertEqual((mix, warnings), ({"Idle_01": 0.5, "Idle_02": 0.25}, [("c_home", "clip_mix_partial")]))
        self.contents[c] = good[1]                          # 원본 파일이 그대로여도 다시 읽는다
        self.contents[c][2].tree["ClipName"] = "Idle_03"
        _, mix, warnings, _ = self.build()
        self.assertEqual((mix, warnings), ({"Idle_01": 0.5, "Idle_02": 0.25, "Idle_03": 0.25}, []))
        self.assertEqual(self.build()[0].shared, "unchanged")

    def test_lost_lobby_keeps_the_earlier_table_until_it_is_readable(self):
        self.shared_with_lobbies(a=0.5, b=0.25, c=0.25)
        self.assertEqual(self.build()[1:3], ({"Idle_01": 0.25}, []))
        path = self.raw / "bundles" / "FullPatch_002.zip"
        whole = path.read_bytes()
        path.write_bytes(whole[:40])
        self.map.write_text(json.dumps({"ui/new.png": {"type": "Texture2D", "name": "Deco", "bundle_prefix": TEX}}),
                            encoding="utf-8")
        for run, lobby in enumerate(("b_home", "b_home", "")):
            if run == 2:                                    # 색인을 잃으면 무엇이 없어졌는지 알 수 없다
                self.config.cache.unlink()
            report, mix, warnings, files = self.build()
            self.assertEqual((report.shared, report.errors, mix), ("converted", [], {"Idle_01": 0.25}))
            self.assertEqual(warnings, [(lobby, "clip_mix_kept")])
            self.assertEqual([f for f in files if "students" not in f], ["data/clip_intro_mix.json", "ui/new.png"])
        path.write_bytes(whole)
        self.contents["003"][2].tree["IntroMix"] = 0.75
        self.contents["004"][2].tree["IntroMix"] = 0.75
        self.assertEqual(self.build()[1:3], ({"Idle_01": 0.75}, []))
        self.assertEqual(self.build()[0].shared, "unchanged")

    def test_intro_mix_is_collected_from_every_lobby(self):
        # --only 로 일부만 변환해도 표는 모든 로비로 정한다
        for key, digit, mix in (("a_home", "1", 0.5), ("b_home", "2", 0.25), ("c_home", "3", 0.25)):
            self.clip(key, digit, mix)
        self.extract({})
        self.assertEqual(json.loads((self.out / "data" / "clip_intro_mix.json").read_text(encoding="utf-8")),
                         {"Idle_01": {"IntroMix": 0.25, "UseDefaultIntroMix": 0}})

    # ─── 대응표 ───

    def test_every_output_of_the_map_is_written(self):
        self.add("FullPatch_000.zip", member(TEX, "1"), [texture("Deco", 7)])
        self.add("FullPatch_001.zip", member(ATLAS, "2"), atlas("Common", {"Btn": (4, 1, 3, 2)}))
        self.add("FullPatch_002.zip", member(FONT, "3"),
                 [FakeObject("Font", "NotoSans", 1, SimpleNamespace(m_FontData=[0, 1, 2]))])
        clip = SimpleNamespace(samples={"a.wav": b"RIFFsound"})
        self.add("FullPatch_003.zip", member("audio-sfx_ui-", "4"), [FakeObject("AudioClip", "Touch", 1, clip)])
        tree = {"m_Name": "LobbyCameraConfigPP", "m_Script": {}, "m_Enabled": 1, "MaxScale": 4.0, "Weight": 0.5}
        self.add("FullPatch_004.zip", member(CAMERA, "5"),
                 [FakeObject("MonoBehaviour", "LobbyCameraConfigPP", 1, tree=tree)])
        video = self.raw / "media" / "v.ogg"
        video.parent.mkdir()
        video.write_bytes(b"ogg")
        warnings = self.extract({
            "ui/deco.png": {"type": "Texture2D", "name": "Deco", "bundle_prefix": TEX,
                            "resize": [2, 3], "tint": [141, 228, 255]},
            "ui/btn.png": {"type": "sprite", "atlas": "Common", "name": "Btn", "bundle_prefix": ATLAS},
            "fonts/n.ttf": {"type": "Font", "name": "NotoSans", "bundle_prefix": FONT},
            "ui/touch.ogg": {"type": "AudioClip", "name": "Touch", "bundle_prefix": "audio-sfx_ui-"},
            "intro/v.ogg": {"type": "media", "name": "media/v.ogg"},
            "data/camera.json": {"type": "typetree", "name": "LobbyCameraConfigPP",
                                 "bundle_prefix": CAMERA}})
        self.assertEqual(warnings, [])
        self.assertEqual(json.loads((self.out / "data/camera.json").read_text(encoding="utf-8")),
                         {"MaxScale": 4.0, "Weight": 0.5})
        self.assertEqual(self.pixel("ui/deco.png"), ((2, 3), (141, 228, 255, 255)))
        self.assertEqual(self.pixel("ui/btn.png"), ((3, 2), (200, 100, 50, 255)))
        self.assertEqual((self.out / "fonts/n.ttf").read_bytes(), bytes([0, 1, 2]))
        self.assertEqual((self.out / "ui/touch.ogg").read_bytes(), b"ffmpeg:RIFFsoun")
        self.assertEqual((self.out / "intro/v.ogg").read_bytes(), b"ogg")

    def test_entry_without_a_source_is_a_warning_not_a_failure(self):
        self.add("FullPatch_000.zip", member(TEX, "1"), [texture("Deco", 7)])
        warnings = self.extract({
            "ui/none.png": {"type": "Texture2D", "name": "None", "bundle_prefix": TEX},
            "ui/nosprite.png": {"type": "sprite", "atlas": "Common", "name": "B", "bundle_prefix": ATLAS},
            "ui/gl.png": {"type": "Texture2D", "name": "Deco", "bundle_prefix": TEX, "source": "gl"},
            "intro/none.ogg": {"type": "media", "name": "media/none.ogg"},
            "ui/deco.png": {"type": "Texture2D", "name": "Deco", "bundle_prefix": TEX}})
        self.assertEqual([(w["code"], w["detail"]) for w in warnings],
                         [("shared_missing", rel) for rel in
                          ("ui/none.png", "ui/nosprite.png", "ui/gl.png", "intro/none.ogg")])
        self.assertTrue((self.out / "ui/deco.png").is_file())
        self.assertFalse((self.out / "ui/none.png").exists())

    def test_new_bundle_with_another_hash_is_found_by_prefix_and_name(self):
        self.add("FullPatch_000.zip", member(TEX, "1"), [texture("Deco", 7, color=(10, 10, 10, 255))])
        self.add("UpdatePatch_v2_000.zip", member(TEX, "f", "2026-12-20"),
                 [texture("deco", 99, color=(20, 20, 20, 255))])
        self.extract({"ui/deco.png": {"type": "Texture2D", "name": "Deco", "bundle_prefix": TEX}})
        self.assertEqual(self.pixel("ui/deco.png")[1], (20, 20, 20, 255))

    def test_texture_from_the_global_raw(self):
        gl = self.tmp / "gl" / "bundles"
        gl.mkdir(parents=True)
        self.config = Config(self.raw, self.tmp / "gl", self.tmp, "ffmpeg", self.config.cache)
        for digit, date, shade in (("1", "2024-11-18", 1), ("2", "2026-04-06", 2)):
            cab = f"g{digit}"
            self.contents[cab] = [texture("Logo", 5, color=(shade, 0, 0, 255))]
            (gl / member(TEX, digit, date)).write_bytes(unityfs("CAB-" + cab))
        self.extract({"ui/logo.png": {"type": "Texture2D", "name": "Logo", "bundle_prefix": TEX,
                                      "source": "gl"}})
        self.assertEqual(self.pixel("ui/logo.png")[1], (2, 0, 0, 255))

    # ─── 손상 ───

    def broken_zip(self):
        (self.raw / "bundles" / "FullPatch_500.zip").write_bytes(b"not a zip")

    def test_missing_asset_while_a_zip_is_unreadable_is_damage(self):
        self.add("FullPatch_000.zip", member(TEX, "1"), [])
        self.broken_zip()
        with self.assertRaisesRegex(ValueError, "FullPatch_500.zip"):
            self.extract({"ui/deco.png": {"type": "Texture2D", "name": "Deco", "bundle_prefix": TEX}})

    def test_unreadable_new_bundle_under_a_used_prefix_is_damage(self):
        self.add("FullPatch_000.zip", member(TEX, "1"), [texture("Deco", 7)])
        with zipfile.ZipFile(self.raw / "bundles" / "UpdatePatch_v1_000.zip", "w") as zf:
            zf.writestr(member(TEX, "2", "2026-12-20"), b"broken")
        with self.assertRaisesRegex(ValueError, "UpdatePatch_v1_000.zip"):
            self.extract({"ui/deco.png": {"type": "Texture2D", "name": "Deco", "bundle_prefix": TEX}})

    def test_a_fallback_portrait_while_a_zip_is_unreadable_is_damage(self):
        """앞선 후보가 읽지 못한 zip 에 있을 수 있으니, 다음 후보로 이전 아이콘을 덮지 않는다."""
        self.lobby("CH0035_home", "1")
        self.add("FullPatch_000.zip", member(PORTRAITS, "a"), [texture("NPC_Portrait_NP0035", 1)])
        self.broken_zip()
        with self.assertRaisesRegex(ValueError, "FullPatch_500.zip"):
            self.extract({})

    # ─── ffmpeg ───

    def test_without_ffmpeg_only_what_needs_it_is_skipped(self):
        self.add("FullPatch_000.zip", member(TEX, "1"), [texture("Deco", 7)])
        self.lobby("Airi_home", "1")
        (self.raw / "media").mkdir()
        (self.raw / "media" / "v.ogg").write_bytes(b"ogg")
        with mock.patch.object(shared.shutil, "which", return_value=None):
            warnings = self.extract({
                "ui/deco.png": {"type": "Texture2D", "name": "Deco", "bundle_prefix": TEX},
                "ui/touch.ogg": {"type": "AudioClip", "name": "Touch", "bundle_prefix": TEX},
                "intro/v.ogg": {"type": "media", "name": "media/v.ogg"},
                "intro/t.mp4": {"type": "video", "member": "assets/Video/title.mp4", "apk": "a.apk"}})
        self.assertEqual([w["code"] for w in warnings], ["ffmpeg_missing", "icon_missing"])
        for text in ("ui/touch.ogg", "intro/t.mp4"):
            self.assertIn(text, warnings[0]["detail"])
        self.assertEqual(sorted(p.relative_to(self.out).as_posix() for p in self.out.rglob("*") if p.is_file()),
                         ["intro/v.ogg", "ui/deco.png"])
        self.assertEqual(self.ffmpeg_calls, [])

    # ─── 오프닝 영상 ───

    def package(self, video: bytes):
        package = self.tmp / ".state" / "runtime" / "1.76.488433" / "Package"
        package.mkdir(parents=True, exist_ok=True)
        inner = io.BytesIO()
        with zipfile.ZipFile(inner, "w") as zf:
            zf.writestr("assets/Video/title.mp4", video)
        with zipfile.ZipFile(package / "game.xapk", "w") as zf:
            zf.writestr("a.apk", inner.getvalue())

    def test_video_is_converted_only_when_its_source_changes(self):
        video = {"type": "video", "member": "assets/Video/title.mp4", "apk": "a.apk"}
        entries = {"loading/t.mp4": video, "intro/t.mp4": video}
        self.package(b"hevc one")
        self.assertEqual(self.extract(entries), [])
        self.assertEqual(self.extract(entries), [])
        self.assertEqual(len(self.ffmpeg_calls), 1)
        self.assertEqual((self.out / "intro/t.mp4").read_bytes(), b"ffmpeg:hevc one")
        self.package(b"hevc two")
        self.extract(entries)
        self.assertEqual(len(self.ffmpeg_calls), 2)
        self.assertEqual((self.out / "loading/t.mp4").read_bytes(), b"ffmpeg:hevc two")

    def test_missing_package_is_a_warning(self):
        warnings = self.extract({"intro/t.mp4": {"type": "video", "member": "m", "apk": "a.apk"}})
        self.assertEqual([(w["code"], w["detail"]) for w in warnings], [("shared_missing", "intro/t.mp4")])

    # ─── 학생 아이콘 ───

    def test_icons_follow_the_costume_table_and_the_player_keys(self):
        for i, key in enumerate(("Aru_home", "Aru_newyear_home", "CH0358_home", "NewGirl_home", "CH0035_home",
                                 "Ghost_home"), 1):
            self.lobby(key, str(i))
        self.table("MemoryLobbyExcel", [{"PrefabName": "LobbyAru", "CharacterId": 1},
                                        {"PrefabName": "LobbyAru_newyear", "CharacterId": 2}])
        self.table("CharacterExcel", [{"Id": 1, "CostumeGroupId": 10}, {"Id": 2, "CostumeGroupId": 20}])
        self.table("CostumeExcel", [
            {"CostumeGroupId": 10, "IsDefault": True, "TextureDir": "UIs/x/Student_Portrait_Aru",
             "CollectionTexturePath": "UIs/y/Student_Portrait_Aru_Collection"},
            {"CostumeGroupId": 20, "IsDefault": True, "TextureDir": "UIs/x/Student_Portrait_CH0240",
             "CollectionTexturePath": "UIs/y/Student_Portrait_CH0240_Collection"}])
        # 세로로 긴 초상은 가운데 정사각형을 쓴다: 위아래 끝의 파란 줄은 잘려 나간다
        tall = Image.new("RGBA", (120, 140), (0, 0, 255, 255))
        tall.paste(image((120, 120), (200, 0, 0, 255)), (0, 10))
        collections = [FakeObject("Texture2D", n, i, SimpleNamespace(m_Name=n, image=tall)) for i, n in
                       enumerate(("Student_Portrait_Aru_Collection", "Student_Portrait_CH0240_Collection",
                                  "Student_Portrait_Ch0358_Collection"), 1)]
        self.add("FullPatch_001.zip", member(COLLECTIONS, "b"), collections)
        names = ["Student_Portrait_Aru", "Student_Portrait_Newgirl_Small", "NPC_Portrait_NP0035"]
        self.add("FullPatch_000.zip", member(PORTRAITS, "a"),
                 [texture(n, i, size=(8, 4)) for i, n in enumerate(names, 1)])
        warnings = self.extract({})
        self.assertEqual([(w["lobby"], w["code"]) for w in warnings], [("ghost_home", "icon_missing")])
        index = json.loads((self.out / "students" / "icon_index.json").read_text(encoding="utf-8"))
        self.assertEqual(index, {"aru": "Aru.webp", "aru_newyear": "CH0240.webp", "ch0358": "CH0358.webp",
                                 "newgirl": "Newgirl_Small.webp", "ch0035": "NP0035.webp"})
        for file in index.values():
            self.assertEqual(self.pixel("students/" + file)[0], (120, 120), file)
        red, green, blue, alpha = self.pixel("students/Aru.webp", (60, 1))[1]
        self.assertTrue(red > 150 and blue < 80 and alpha == 255, (red, blue, alpha))
        # 가로로 긴 작은 초상(대신 쓰는 것)은 자르지 않고 투명 여백을 둔다
        self.assertEqual(self.pixel("students/NP0035.webp", (60, 1))[1][3], 0)


class ApkFontTest(SharedTest.__base__):
    """일본어 글꼴: 패키지 안의 해시 이름 파일들에서 Font 이름으로 찾는다."""

    setUp, fake_ffmpeg, add, table, extract = (SharedTest.setUp, SharedTest.fake_ffmpeg, SharedTest.add,
                                               SharedTest.table, SharedTest.extract)

    ENTRY = {"fonts/m.otf": {"type": "apkfont", "apk": "a.apk", "name": "U-OTF-Medium"}}

    def load_bytes(self, data: bytes):
        self.loaded += 1
        return SharedTest.load_bytes(self, data)

    def package(self, shade: int, names: dict[str, str]):
        """names = {apk 안의 파일 이름: 글꼴 이름}. 3MB 보다 작은 파일은 열어 보지 않는다."""
        folder = self.tmp / ".state" / "runtime" / "1.0.0" / "Package"
        folder.mkdir(parents=True, exist_ok=True)
        inner = io.BytesIO()
        with zipfile.ZipFile(inner, "w") as zf:
            for member_name, font in names.items():
                cab = f"{member_name}-{shade}"
                data = SimpleNamespace(m_FontData=[shade, len(font)])
                self.contents[cab] = [FakeObject("Font", font, 1, data)]
                padding = b"" if member_name == "small" else bytes(3 << 20)
                zf.writestr("assets/bin/Data/" + member_name, unityfs("CAB-" + cab) + padding)
        with zipfile.ZipFile(folder / "game.xapk", "w") as zf:
            zf.writestr("a.apk", inner.getvalue())

    def test_font_is_found_by_name_and_searched_once_per_package(self):
        self.loaded = 0
        self.package(1, {"small": "U-OTF-Medium", "aaaa": "Other", "bbbb": "U-OTF-Medium"})
        self.assertEqual(self.extract(self.ENTRY), [])
        self.assertEqual((self.out / "fonts/m.otf").read_bytes(), bytes([1, 12]))
        self.assertEqual(self.loaded, 2)
        self.assertEqual(self.extract(self.ENTRY), [])
        self.assertEqual(self.loaded, 2)
        self.package(2, {"cccc": "U-OTF-Medium"})       # 업데이트로 파일 이름이 바뀐다
        self.extract(self.ENTRY)
        self.assertEqual((self.out / "fonts/m.otf").read_bytes(), bytes([2, 12]))
        self.assertEqual(self.loaded, 3)

    def test_font_that_is_not_in_the_package_is_a_warning(self):
        self.loaded = 0
        self.package(1, {"aaaa": "Other"})
        self.assertEqual([(w["code"], w["detail"]) for w in self.extract(self.ENTRY)],
                         [("shared_missing", "fonts/m.otf")])


class DiscoverTest(SharedTest.__base__):
    """정답지에 맞는 것이 JP 에 있으면 GL 을 쓰지 않는다. gl_raw_dir 은 선택 사항이다."""

    setUp, fake_ffmpeg, load_bytes, add, table = (SharedTest.setUp, SharedTest.fake_ffmpeg,
                                                  SharedTest.load_bytes, SharedTest.add, SharedTest.table)

    def both(self, type_name: str, name: str, jp, gl) -> dict:
        """같은 이름의 에셋을 JP 와 GL 에 하나씩 두고 목록 항목을 돌려준다. None 이면 그쪽에는 없다."""
        prefix = name.lower() + "-"
        for source, data in (("jp", jp), ("gl", gl)):
            if data is None:
                continue
            objects = [FakeObject(type_name, name, 1, data)]
            if source == "jp":
                self.add(f"FullPatch_{name}.zip", member(prefix, "1"), objects)
            else:
                cab = "gl" + name
                self.contents[cab] = objects
                (self.gl / member(prefix, "1")).write_bytes(unityfs("CAB-" + cab))
        return {(type_name, name.lower()): {(s, name, prefix) for s, d in (("jp", jp), ("gl", gl)) if d is not None}}

    def test_jp_is_taken_whenever_it_matches(self):
        self.gl = self.tmp / "gl" / "bundles"
        self.gl.mkdir(parents=True)
        self.config = Config(self.raw, self.tmp / "gl", self.tmp, "ffmpeg", self.config.cache)
        ref = self.tmp / "ref"
        for folder in ("ui", "fonts", "loading", "clickfx", "spine_noise"):
            (ref / folder).mkdir(parents=True)
        grey = lambda value: SimpleNamespace(m_Name="", image=image(color=(value, value, value, 255)))
        inventory = {}
        for name in ("near", "far"):
            image(color=(100, 100, 100, 255)).save(ref / "ui" / f"{name}.png")
        inventory |= self.both("Texture2D", "near", grey(104), grey(100))
        inventory |= self.both("Texture2D", "far", grey(200), grey(100))
        font = lambda *data: SimpleNamespace(m_FontData=list(data))
        (ref / "fonts" / "Same.ttf").write_bytes(b"\x01\x02")
        (ref / "fonts" / "Differs.ttf").write_bytes(b"\x03")
        inventory |= self.both("Font", "Same", font(1, 2), font(1, 2))
        inventory |= self.both("Font", "Differs", font(9), font(3))
        clip = lambda seconds: SimpleNamespace(m_Length=seconds, samples={})
        for name in ("Right", "Wrong", "Neither"):
            (ref / "ui" / f"{name}.ogg").write_bytes(b"ogg")
        inventory |= self.both("AudioClip", "Right", clip(1.0), clip(1.0))
        inventory |= self.both("AudioClip", "Wrong", clip(2.0), clip(1.0))
        inventory |= self.both("AudioClip", "Neither", clip(2.0), clip(3.0))
        inventory |= self.both("Texture2D", "Title_Logo_tw", grey(1), grey(1))
        inventory |= self.both("Texture2D", "Title_Logo_kr", None, grey(1))
        meta = self.tmp / "meta.json"
        meta.write_text("{}", encoding="utf-8")
        with mock.patch.object(shared, "_inventory", return_value=inventory), \
                mock.patch.object(shared, "_duration", return_value=1.0), \
                contextlib.redirect_stderr(io.StringIO()):
            entries, lost, _ = shared.discover(Sources(self.config), ref, meta)
        source = {rel: entry.get("source", "jp") for rel, entry in entries.items()}
        for rel, expected in (("ui/near.png", "jp"), ("ui/far.png", "gl"), ("fonts/Same.ttf", "jp"),
                              ("fonts/Differs.ttf", "gl"), ("ui/Right.ogg", "jp"), ("ui/Wrong.ogg", "gl"),
                              ("loading/title_logo_tw.png", "jp"), ("loading/title_logo_kr.png", "gl")):
            self.assertEqual(source.get(rel), expected, rel)
        self.assertEqual([rel for rel in lost if rel not in shared.TINTS], ["ui/Neither.ogg"])
        # 정답지에 없는 항목은 다시 만들어도 남는다
        for rel, entry in shared.FIXED.items():
            self.assertEqual(entries[rel], entry, rel)
        for rel in ("fonts/BA-GyeonggiTitle-Medium.ttf", "fonts/BA-GyeonggiTitle-Bold.ttf", "loading/font.otf",
                    "fonts/BA-ShinMGoUpr-Medium.otf", "fonts/BA-ShinMGoUpr-DeBold.otf"):
            self.assertIn(rel, entries)

    def test_image_candidates_list_jp_first(self):
        inventory = {("Texture2D", "a"): {("gl", "A", "p-"), ("jp", "A", "p-")}}
        found = [e.get("source", "jp") for e in shared._image_candidates("loading/a.png", {}, inventory)]
        self.assertEqual(found, ["jp", "gl"])


class MatchTest(unittest.TestCase):
    def test_bigger_source_of_the_same_shape_is_recorded_with_a_resize(self):
        entry = {"type": "Texture2D", "name": "A"}
        self.assertEqual(shared._match(entry, image((8, 4)), image((8, 4))), (0.0, entry))
        self.assertEqual(shared._match(entry, image((16, 8)), image((8, 4))), (0.0, entry | {"resize": [8, 4]}))
        self.assertEqual(shared._match(entry, image((8, 8)), image((8, 4))), (None, entry))
        self.assertEqual(shared._match(entry, image((4, 2)), image((8, 4))), (None, entry))


class SharedMapTest(unittest.TestCase):
    def test_real_map_holds_names_only_and_no_tracked_file(self):
        entries = json.loads((HERE / "shared_map.json").read_text(encoding="utf-8"))
        tracked = {"ui/ui_i18n.json", "ui/ui_sprites_meta.json", "clickfx/clickFx.js", "clickfx/clickFx.css"}
        self.assertEqual(tracked & entries.keys(), set())
        for rel in ("ui/btn_circle.png", "ui/loading_arona.png", "loading/spinner.png", "intro/pv-a.ogg",
                    "intro/title_h264.mp4", "spine_noise/tex_spine_scan_lines.png",
                    "data/lobby_camera_config.json"):
            self.assertIn(rel, entries)
        for rel, entry in entries.items():
            self.assertNotRegex(json.dumps(entry), r"_[0-9a-f]{32}|\.reference", rel)


if __name__ == "__main__":
    unittest.main()
