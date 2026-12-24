"""sources.py(원본 색인) 테스트. 단위 테스트는 임시 원본을 만들고, 통합 테스트는 실제 원본이 있을 때만 돈다."""
import contextlib
import io
import json
import pickle
import struct
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[3]
HERE = ROOT / "tools" / "local_assets"
sys.path.insert(0, str(HERE))

from sources import BundleRef, Config, Sources, load_config, patch_key, zip_password  # noqa: E402


def unityfs(cab: str) -> bytes:
    """디렉터리에 CAB 하나(와 .resS)만 있는 최소 UnityFS 헤더. 블록 정보는 비압축이다."""
    info = bytes(16) + struct.pack(">i", 0) + struct.pack(">i", 2)
    for name in (cab, cab + ".resS"):
        info += struct.pack(">qqI", 0, 0, 4) + name.encode() + b"\0"
    head = b"UnityFS\0" + struct.pack(">I", 8) + b"5.x.x\0" + b"6000.3.27f2\0"
    head += struct.pack(">qIII", 0, len(info), len(info), 0x40)
    return head + bytes(-len(head) % 16) + info


def member(name: str, date: str, digit: str) -> str:
    return f"{name}-{date}_assets_all_{digit * 32}.bundle"


SHADER_OLD = member("shaders-_mxload", "2025-07-02", "a")
SHADER_NEW = member("shaders-_mxload", "2025-07-02", "b")
CH_TEXT_1 = member("assets-_mx-spinelobbies-ch0001_home-_mxdependency-textures", "2026-11-28", "1")
CH_TEXT_1B = member("assets-_mx-spinelobbies-ch0001_home-_mxdependency-textures", "2026-11-28", "2")
CH_TEXT_NEW = member("assets-_mx-spinelobbies-ch0001_home-_mxdependency-textures", "2026-12-20", "4")
OTHER = member("assets-_mx-spinelobbies-ch0002_home-_mxdependency-textures", "2026-12-20", "5")
CH_TEXT_2 = member("assets-_mx-spinelobbies-ch0001_home-_mxdependency-textures", "2026-11-29", "3")


class TempRawTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.raw = self.tmp / "raw"
        (self.raw / "bundles").mkdir(parents=True)
        self.no_json = self.tmp / "none.json"
        self.config = Config(self.raw, None, self.tmp, "ffmpeg", self.tmp / "build" / "index.json")

    def write_zip(self, name: str, members: dict, folder: Path | None = None):
        with zipfile.ZipFile((folder or self.raw / "bundles") / name, "w") as zf:
            for key, data in members.items():
                zf.writestr(key, data)


class ConfigTest(TempRawTest):
    def test_patch_numbers_compare_numerically(self):
        z = ["FullPatch_501.zip", "UpdatePatch_v0_002.zip",
             "UpdatePatch_v18_000.zip", "UpdatePatch_v2_010.zip"]
        self.assertEqual(max(z, key=patch_key), "UpdatePatch_v18_000.zip")
        self.assertEqual(min(z, key=patch_key), "FullPatch_501.zip")

    def test_missing_bundles_dir_stops(self):
        with self.assertRaisesRegex(SystemExit, "bundles"):
            load_config(["--raw-dir", str(self.tmp)], self.no_json)

    def test_cli_overrides_local_json(self):
        local = self.tmp / "local.json"
        local.write_text(json.dumps({"raw_dir": "X:/nowhere", "fb_dir": str(self.tmp), "ffmpeg": "ff"}),
                         encoding="utf-8")
        config = load_config(["--raw-dir", str(self.raw), "--only", "A"], local)
        self.assertEqual(config.raw_dir, self.raw)
        self.assertEqual((config.fb_dir, config.ffmpeg), (self.tmp, "ff"))

    def test_config_without_gl_raw_is_allowed(self):
        config = load_config(["--raw-dir", str(self.raw), "--fb-dir", str(self.tmp)], self.no_json)
        self.assertIsNone(config.gl_raw_dir)

    def test_fb_dir_and_gl_raw_dir_must_exist(self):
        base = ["--raw-dir", str(self.raw), "--fb-dir"]
        with self.assertRaisesRegex(SystemExit, "fb_dir"):
            load_config([*base, str(self.tmp / "none")], self.no_json)
        with self.assertRaisesRegex(SystemExit, "gl_raw_dir"):
            load_config([*base, str(self.tmp), "--gl-raw-dir", str(self.tmp / "none")], self.no_json)

    def test_zip_password_ignores_case(self):
        self.assertEqual(zip_password("JP_Airi.zip"), zip_password("jp_airi.zip"))
        self.assertEqual(len(zip_password("JP_Airi.zip")), 20)


class IndexTest(TempRawTest):
    def setUp(self):
        super().setUp()
        self.write_zip("FullPatch_000.zip", {SHADER_OLD: unityfs("CAB-old"), CH_TEXT_1: unityfs("CAB-t1")})
        self.write_zip("UpdatePatch_v0_000.zip", {SHADER_NEW: unityfs("CAB-old")})
        self.write_zip("UpdatePatch_v2_000.zip", {CH_TEXT_1B: unityfs("CAB-t1")})
        self.write_zip("FullPatch_001.zip", {CH_TEXT_2: unityfs("CAB-t2")})

    def resolve(self, src, file_id, path="archive:/CAB-old/CAB-old"):
        here = BundleRef("FullPatch_000.zip", CH_TEXT_1)
        sf = SimpleNamespace(externals=[SimpleNamespace(path=path)])
        return src.resolve(here, sf, {"m_FileID": file_id, "m_PathID": 7})

    def test_textures_shared_from_raid_scenes_resolve(self):  # CH0355 의 노이즈 텍스처
        name = member("assets-_mx-scenes-raid-en0009-_mxdependency-textures", "2025-07-02", "c")
        self.write_zip("FullPatch_002.zip", {name: unityfs("CAB-raid")})
        ref, path_id = self.resolve(Sources(self.config), 1, "archive:/CAB-raid/CAB-raid")
        self.assertEqual((ref.member, path_id), (name, 7))

    def test_resolve_prefers_newest_patch_and_handles_local_and_builtin(self):
        src = Sources(self.config)
        self.assertEqual(self.resolve(src, 1), (BundleRef("UpdatePatch_v0_000.zip", SHADER_NEW), 7))
        self.assertEqual(self.resolve(src, 0), (BundleRef("FullPatch_000.zip", CH_TEXT_1), 7))
        self.assertIsNone(self.resolve(src, 1, "Library/unity default resources"))

    def test_bundles_newest_first_without_superseded_same_date(self):
        refs = Sources(self.config).bundles("ch0001_home", "textures")
        self.assertEqual([r.member for r in refs], [CH_TEXT_1B, CH_TEXT_2])
        # 업데이트 패치에만 있는 것이 FullPatch 보다 앞선다
        self.assertEqual(refs[0].zip, "UpdatePatch_v2_000.zip")

    def test_cache_is_reused_without_opening_zips_and_written_atomically(self):
        Sources(self.config)
        with mock.patch("zipfile.ZipFile", side_effect=AssertionError("zip 을 다시 열었다")):
            src = Sources(self.config)
        self.assertEqual(len(src.bundles("ch0001_home", "textures")), 2)
        self.assertEqual([p.name for p in self.config.cache.parent.iterdir()], ["index.json"])

    def test_changed_zip_is_reread_and_removed_zip_is_forgotten(self):
        Sources(self.config)
        self.write_zip("UpdatePatch_v2_000.zip", {SHADER_NEW: unityfs("CAB-old"), "x.bundle": b"xx"})
        (self.raw / "bundles" / "FullPatch_001.zip").unlink()
        src = Sources(self.config)
        self.assertEqual([r.member for r in src.bundles("ch0001_home", "textures")], [CH_TEXT_1])
        self.assertEqual(self.resolve(src, 1)[0].zip, "UpdatePatch_v2_000.zip")

    def test_broken_zip_does_not_stop_others_and_is_retried(self):
        broken = self.raw / "bundles" / "UpdatePatch_v3_000.zip"
        broken.write_bytes(b"PK\x03\x04 half")
        with contextlib.redirect_stderr(io.StringIO()):
            src = Sources(self.config)
        self.assertEqual(len(src.errors), 1)
        self.assertEqual(len(src.bundles("ch0001_home", "textures")), 2)
        self.write_zip(broken.name, {CH_TEXT_2: unityfs("CAB-t2")})
        self.assertEqual(Sources(self.config).errors, [])

    def test_damaged_member_in_a_valid_zip_only_loses_that_member(self):
        self.write_zip("UpdatePatch_v3_000.zip", {CH_TEXT_NEW: b"not a bundle", OTHER: unityfs("CAB-o")})
        with contextlib.redirect_stderr(io.StringIO()):
            src = Sources(self.config)
        self.assertEqual([(e.zip, e.lost) for e in src.errors],
                         [("UpdatePatch_v3_000.zip", (CH_TEXT_NEW,))])
        self.assertEqual(len(src.bundles("ch0002_home", "textures")), 1)
        self.assertEqual(src.lost, {CH_TEXT_NEW})
        ch1, ch2 = src.lobbies()
        self.assertEqual(src.damage(ch1, []), {CH_TEXT_NEW})
        self.assertEqual(src.damage(ch2, []), set())
        self.assertEqual(src.damage(ch2, [("member", CH_TEXT_NEW)]), {CH_TEXT_NEW})
        self.assertEqual(src.damage(ch2, [("prefix", CH_TEXT_NEW[:40])]), {CH_TEXT_NEW})

    def test_damaged_zip_remembers_what_it_held(self):
        Sources(self.config)
        (self.raw / "bundles" / "FullPatch_001.zip").write_bytes(b"PK\x03\x04 half")
        for _ in range(2):                  # 다시 읽어도 잊지 않는다
            with contextlib.redirect_stderr(io.StringIO()):
                src = Sources(self.config)
            self.assertEqual(src.lost, {CH_TEXT_2})

    def test_missing_inputs_count_as_damage_only_while_something_is_unreadable(self):
        used = [("member", "gone.bundle"), ("cab", "cab-gone"), ("cab", "cab-old"),
                ("cab", "unity default resources")]        # 엔진 내장 파일은 번들에 없는 것이 정상이다
        src = Sources(self.config)
        self.assertEqual(src.damage(src.lobbies()[0], used), set())
        (self.raw / "bundles" / "UpdatePatch_v3_000.zip").write_bytes(b"PK\x03\x04 half")
        with contextlib.redirect_stderr(io.StringIO()):
            src = Sources(self.config)
        self.assertEqual(src.damage(src.lobbies()[0], used), {"gone.bundle", "cab-gone"})

    def test_missing_library_is_not_a_damaged_bundle(self):
        with mock.patch("sources._cab_names", side_effect=ImportError("lz4")):
            with self.assertRaises(ImportError):
                Sources(self.config)

    def test_used_inputs_are_recorded_and_fingerprint_follows_them(self):
        table = self.tmp / "T.jsonl"
        table.write_text("1", encoding="utf-8")
        src = Sources(self.config)
        self.resolve(src, 1)
        src.bundles("ch0001_home", "textures")
        self.assertEqual(src.table("T.jsonl"), table)
        used = sorted(src.used)
        self.assertEqual(used, [("cab", "cab-old"), ("group", "ch0001_home"), ("table", "T.jsonl")])
        before = src.fingerprint(used)
        self.assertEqual(Sources(self.config).fingerprint(used), before)

        # 이 로비와 무관한 번들은 지문을 바꾸지 않는다
        self.write_zip("UpdatePatch_v3_000.zip", {OTHER: unityfs("CAB-o")})
        self.assertEqual(Sources(self.config).fingerprint(used), before)
        # 참조하던 CAB 을 담은 새 번들
        self.write_zip("UpdatePatch_v4_000.zip", {SHADER_OLD[:-8] + "c.bundle": unityfs("CAB-old")})
        shader = Sources(self.config).fingerprint(used)
        self.assertNotEqual(shader, before)
        # 로비 그룹의 새 번들
        self.write_zip("UpdatePatch_v5_000.zip", {CH_TEXT_NEW: unityfs("CAB-new")})
        group = Sources(self.config).fingerprint(used)
        self.assertNotEqual(group, shader)
        table.write_text("2", encoding="utf-8")
        self.assertNotEqual(Sources(self.config).fingerprint(used), group)

    def test_sources_survives_pickling(self):
        src = pickle.loads(pickle.dumps(Sources(self.config)))
        self.assertEqual(len(src.bundles("ch0001_home", "textures")), 2)

    def test_voice_without_password_and_missing(self):
        gl = self.tmp / "gl"
        folder = gl / "media" / "Audio" / "VOC_KR"
        folder.mkdir(parents=True)
        self.write_zip("KR_A.zip", {"a.ogg": b"OggSdata"}, folder)
        src = Sources(Config(self.raw, gl, self.tmp, "ffmpeg", self.config.cache))
        self.assertEqual(src.voices("KR_A.zip", "kr", "a"), {"a.ogg": b"OggSdata"})
        self.assertEqual(src.voices("KR_A.zip", "kr", "none"), {})
        self.assertIsNone(src.voices("KR_B.zip", "kr", "a"))
        self.assertIsNone(Sources(self.config).voices("KR_A.zip", "kr", "a"))
        (folder / "KR_C.zip").write_bytes(b"PK half")
        with self.assertRaisesRegex(ValueError, "KR_C.zip"):
            src.voices("KR_C.zip", "kr", "a")

    def test_media_fingerprint_follows_files_and_folders(self):
        src = Sources(self.config)
        file, folder = self.raw / "media" / "a.ogg", self.raw / "media" / "title"
        self.assertIsNone(src.media("media/a.ogg"))
        self.assertIsNone(src.media("media/title"))
        self.assertIsNone(src.media("media/a.ogg", "kr"))           # 글로벌판 원본이 없다
        used = sorted(src.used)
        prints = [src.fingerprint(used)]
        folder.mkdir(parents=True)
        for path, data in ((file, b"1"), (folder / "x.ogg", b"1"), (folder / "y.ogg", b"1"), (file, b"22")):
            path.write_bytes(data)
            prints.append(src.fingerprint(used))
        self.assertEqual(len(set(prints)), len(prints))
        self.assertEqual((src.media("media/a.ogg"), src.fingerprint(used)), (file, prints[-1]))
        with_gl = Sources(Config(self.raw, self.tmp, self.tmp, "ffmpeg", self.config.cache))
        self.assertNotEqual(with_gl.fingerprint(used), prints[-1])      # 원본이 없는 것과 파일이 없는 것은 다르다


def real_config() -> Config | None:
    local = HERE / "local.json"
    if not local.is_file():
        return None
    try:
        return load_config([], local)
    except SystemExit:
        return None


@unittest.skipUnless(real_config(), "실제 원본(local.json)이 없다")
class RealDataTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src = Sources(real_config())
        cls.lobbies = cls.src.lobbies()

    def test_lobby_count_and_case(self):
        by_key = {x.key: x for x in self.lobbies}
        self.assertEqual(len(self.lobbies), 290)
        self.assertEqual(by_key["CH0358_home"].group, "ch0358_home")
        self.assertEqual(by_key["CH0358_home"].prefab, "LobbyCH0358")
        self.assertEqual(by_key["Airi0_home"].prefab, "LobbyAiri")
        self.assertEqual(by_key["LobbyShiroko_multi"].prefab, "LobbyShiroko_multi")
        for lobby in self.lobbies:
            self.src.prefab_bundle(lobby.prefab)

    def test_keys_match_reference_index(self):
        ref = ROOT / ".reference" / "meta" / "assets" / "data" / "lobby_index.json"
        if not ref.is_file():
            self.skipTest("정답지가 없다")
        keys = set(json.loads(ref.read_text(encoding="utf-8")))
        self.assertEqual({x.key for x in self.lobbies}, keys | {"CH0358_home", "CH0359_home"})

    def test_loaded_bundles_are_recorded(self):
        ref = self.src.prefab_bundle("LobbyCH0358")
        self.src.used.clear()
        self.src.load(ref)
        self.assertEqual(self.src.used, {("member", ref.member)})

    def test_newest_patch_prefab(self):
        self.assertEqual(self.src.prefab_bundle("LobbyCH0327").zip, "UpdatePatch_v18_000.zip")

    def test_voice(self):
        for name, lang in (("JP_Airi.zip", "jp"), ("KR_Airi.zip", "kr")):
            voices = self.src.voices(name, lang, "memoriallobby_0")
            self.assertEqual(list(voices), ["airi_memoriallobby_0.ogg"])
            self.assertTrue(voices["airi_memoriallobby_0.ogg"].startswith(b"OggS"))
        self.assertIsNone(self.src.voices("KR_CH0358.zip", "kr", "memoriallobby"))

    def test_resolve_and_find_asset(self):
        ref = self.src.prefab_bundle("LobbyCH0358")
        env = self.src.load(ref)
        sf = next(iter(env.objects)).assets_file
        targets = [self.src.resolve(ref, sf, {"m_FileID": i + 1, "m_PathID": 1})
                   for i in range(len(sf.externals))]
        self.assertTrue(any(t and "spinelobbies-ch0358_home-" in t[0].member for t in targets))

        prefix = "assets-_mx-spinelobbies-ch0358_home-_mxdependency-textassets-"
        found, path_id = self.src.find_asset("TextAsset", "CH0358_home.skel", prefix)
        self.assertTrue(found.member.startswith(prefix))
        obj = next(o for o in self.src.load(found).objects if o.path_id == path_id)
        self.assertEqual(obj.peek_name(), "CH0358_home.skel")
        self.assertIsNone(self.src.find_asset("TextAsset", "nothing", prefix))


if __name__ == "__main__":
    unittest.main()
