"""build.py(변환 실행기) 테스트.

임시 원본·임시 assets 에 실제 파일을 쓰고, 추출기만 이 파일의 가짜 함수로 바꾼다.
가짜 추출기는 작업 프로세스에서 돌기 때문에, 지시와 호출 기록을 원본 폴더의 파일로 주고받는다.
"""
import contextlib
import csv
import io
import json
import os
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile
from concurrent.futures import Executor, Future
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[3]
HERE = ROOT / "tools" / "local_assets"
sys.path.insert(0, str(HERE))

import build  # noqa: E402
import compare  # noqa: E402
import tables  # noqa: E402
from sources import BundleRef, Config  # noqa: E402

GROUPS = {"a_home": "A_home", "b_home": "B_home"}
SHADER = "shaders-_mxload-2025-07-02_assets_all_" + "a" * 32 + ".bundle"
PREFABS = "ui-uilobbyelement-_mxload-prefabs-2025-07-02_assets_all_" + "c" * 32 + ".bundle"
SHADER_NEW = "shaders-_mxload-2025-07-02_assets_all_" + "b" * 32 + ".bundle"


def unityfs(cab: str) -> bytes:
    """디렉터리에 CAB 하나만 있는 최소 UnityFS 헤더 (test_sources.py 와 같은 방식)."""
    info = bytes(16) + struct.pack(">ii", 0, 1) + struct.pack(">qqI", 0, 0, 4) + cab.encode() + b"\0"
    head = b"UnityFS\0" + struct.pack(">I", 8) + b"5.x.x\0" + b"6000.3.27f2\0"
    head += struct.pack(">qIII", 0, len(info), len(info), 0x40)
    return head + bytes(-len(head) % 16) + info


def bundle(group: str, kind: str, digit: str, date: str = "2025-07-02") -> str:
    return (f"assets-_mx-spinelobbies-{group}-_mxdependency-{kind}-{date}"
            f"_assets_all_{digit * 32}.bundle")


def fake_extract(lobby, src, out):
    """원본 폴더의 <로비>.json 지시대로 파일을 쓰고 조각을 돌려준다."""
    order = json.loads((src.raw / f"{lobby.key}.json").read_text(encoding="utf-8"))
    os.close(tempfile.mkstemp(prefix=lobby.key + ".", dir=src.raw / "calls")[0])
    for cab in ("CAB-shader", *order.get("cabs", ())):
        src.resolve(BundleRef("", ""), SimpleNamespace(externals=[SimpleNamespace(path="x/" + cab)]),
                    {"m_FileID": 1, "m_PathID": 1})
    if "find" in order:
        src.find_asset("Texture2D", "없음", order["find"])
    for ref in src.bundles(lobby.group, "textures"):
        with contextlib.suppress(Exception):    # 머리말뿐인 번들이라 열리지는 않지만, 연 기록은 남는다
            src.load(ref)
    for name in (f"spine/{lobby.key}/page.png", f"scene/{lobby.key}/bg.png", "common/shared.png"):
        (out / name).parent.mkdir(parents=True, exist_ok=True)
        (out / name).write_text("shared" if "shared" in name else order["body"], encoding="utf-8")
    if order.get("fail"):
        raise ValueError("일부러 실패")
    for name in order.get("media", ()):
        src.media(name, "kr")
    fragment = {"lobby_index.json": {lobby.key: {"body": order["body"]}},
                "spine_page_family.json": {lobby.key.lower(): {"body": order["body"]}},
                "lobby_bgm_mapping.csv": {lobby.key: {"prefab": lobby.key, "name": order["body"] + ', "x"'}}}
    warning = tables._copy_kr(src, out, order["kr"], None)[1] if "kr" in order else "없음" if order.get("warn") else None
    return fragment | ({"_warnings": {"kr_voice_missing": warning}} if warning else {})


def fake_noise(lobby, src, out):
    return {"spine_noise.json": {lobby.key: {"page": {"noise_tex": "FX_None.png"}}}}


class InlinePool(Executor):
    """작업을 제출한 자리에서 바로 돌린다. 중단 지점을 하나씩 훑는 시험에서 프로세스 시작 시간을 없앤다."""

    def __init__(self, _workers, initializer, initargs):
        initializer(*initargs)

    def submit(self, fn, *args):
        future = Future()
        future.set_result(fn(*args))
        return future


class BuildTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.raw, self.assets = self.tmp / "raw", self.tmp / "assets"
        (self.raw / "bundles").mkdir(parents=True)
        (self.raw / "calls").mkdir()
        self.config = Config(self.raw, self.tmp / "gl", self.tmp, "ffmpeg",
                             self.assets / ".build" / "index.json", self.assets)
        curated = self.tmp / "curated.json"
        curated.write_text("[]", encoding="utf-8")
        # 컨테이너 경로는 UnityPy 로 만든 진짜 번들이 있어야 읽힌다. 나머지는 실제 코드가 돈다.
        for patch in (mock.patch.object(build, "CURATED", curated),
                      mock.patch("sources._container_paths", side_effect=self.paths)):
            patch.start()
            self.addCleanup(patch.stop)
        self.write_zip("FullPatch_000.zip", {SHADER: unityfs("CAB-shader"), PREFABS: unityfs("CAB-prefabs")})
        for i, group in enumerate(GROUPS):
            self.write_zip(f"FullPatch_00{i + 1}.zip",
                           {bundle(group, "textassets", str(i)): unityfs(f"CAB-text-{group}")})
            self.order(GROUPS[group], body="v1")

    @staticmethod
    def paths(data: bytes) -> list[str]:
        if b"CAB-prefabs" in data:
            return ["Assets/UIs/LobbyA.prefab", "Assets/UIs/LobbyB.prefab"]
        group = data.split(b"CAB-text-")[1].split(b"\0")[0].decode()
        return [f"Assets/_MX/SpineLobbies/{GROUPS[group]}/{GROUPS[group]}.skel.bytes"]

    def write_zip(self, name, members):
        with zipfile.ZipFile(self.raw / "bundles" / name, "w") as zf:
            for member, data in members.items():
                zf.writestr(member, data)

    def order(self, key, **values):
        (self.raw / f"{key}.json").write_text(json.dumps(values), encoding="utf-8")

    def calls(self) -> list[str]:
        """지난번 확인 뒤에 추출기가 불린 로비."""
        files = list((self.raw / "calls").iterdir())
        for path in files:
            path.unlink()
        return sorted(path.name.split(".")[0] for path in files)

    def run_build(self, only=None, **options):
        self.log = io.StringIO()
        with contextlib.redirect_stdout(self.log), contextlib.redirect_stderr(self.log):
            return build.run(self.config, only, [fake_extract], jobs=2, **options)

    def table(self, name):
        return json.loads((self.assets / "data" / name).read_text(encoding="utf-8"))

    def snapshot(self) -> dict[str, bytes]:
        """플레이어가 읽는 파일의 내용. 실행 시각이 들어가는 두 파일은 뺀다."""
        return {p.relative_to(self.assets).as_posix(): p.read_bytes()
                for p in self.assets.rglob("*") if p.is_file() and ".build" not in p.parts
                and p.name not in (".local.json", "local_report.json")}

    # ─── 증분 ───

    def test_second_run_converts_nothing(self):
        first = self.run_build()
        self.assertEqual((first.converted, first.exit_code), (["A_home", "B_home"], 0))
        self.assertEqual(self.calls(), ["A_home", "B_home"])
        self.assertEqual(self.table("spine_page_family.json")["lobbies"]["a_home"], {"body": "v1"})
        before = self.snapshot()
        second = self.run_build()
        self.assertEqual((second.converted, second.unchanged), ([], ["A_home", "B_home"]))
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.snapshot(), before)
        self.assertIn("변환 0 · 그대로 2", second.summary())
        self.assertEqual(list((self.assets / ".build" / "tmp").iterdir()), [])

    def test_new_bundle_name_reconverts_only_that_lobby(self):
        self.run_build()
        self.write_zip("UpdatePatch_v1_000.zip",
                       {bundle("a_home", "textures", "9", "2026-12-20"): unityfs("CAB-new")})
        self.assertEqual(self.run_build().converted, ["A_home"])

    def test_bundle_reached_through_a_reference_reconverts_its_users(self):
        self.run_build()
        self.write_zip("UpdatePatch_v1_000.zip", {SHADER_NEW: unityfs("CAB-shader")})
        self.assertEqual(self.run_build().converted, ["A_home", "B_home"])
        self.assertEqual(self.run_build().converted, [])

    def test_converter_version_change_reconverts_all(self):
        self.run_build()
        with mock.patch.object(build, "CONVERTER_VERSION", build.CONVERTER_VERSION + 1):
            self.assertEqual(self.run_build().converted, ["A_home", "B_home"])

    def test_force_and_deleted_output_reconvert(self):
        self.run_build()
        self.assertEqual(self.run_build(["A_home"], force=True).converted, ["A_home"])
        (self.assets / "spine" / "B_home" / "page.png").unlink()
        self.assertEqual(self.run_build().converted, ["B_home"])

    def test_media_that_appears_later_reconverts_its_users(self):
        """KR 음성이 없던 로비는 zip 을 나중에 받으면 다시 변환한다."""
        self.config = replace(self.config, gl_raw_dir=self.tmp / "gl")
        self.order("A_home", body="v1", media=["media/Audio/VOC_KR/KR_A.zip"])
        self.run_build()
        self.assertEqual(self.run_build().converted, [])
        voice = self.tmp / "gl" / "media" / "Audio" / "VOC_KR" / "KR_A.zip"
        voice.parent.mkdir(parents=True)
        voice.write_bytes(b"1")
        self.assertEqual(self.run_build().converted, ["A_home"])
        self.assertEqual(self.run_build().converted, [])

    def test_csv_is_written_with_a_header_and_quotes(self):
        self.run_build()
        with open(self.assets / "data" / "lobby_bgm_mapping.csv", encoding="utf-8", newline="") as f:
            self.assertEqual(list(csv.DictReader(f)), [{"prefab": "A_home", "name": 'v1, "x"'},
                                                       {"prefab": "B_home", "name": 'v1, "x"'}])

    # ─── 실패 ───

    def test_broken_version_file_or_curated_stops_before_converting(self):
        version = self.tmp / ".state" / "runtime" / "1" / "version.json"
        version.parent.mkdir(parents=True)
        version.write_text("{", encoding="utf-8")
        with self.assertRaisesRegex(SystemExit, "version.json"):
            self.run_build()
        version.unlink()
        for broken in ('[{"file": "lobby_idle_cov.json", "values": {}}]', "[",
                       '[{"file": "none.json", "values": {}, "source": "s"}]'):
            build.CURATED.write_text(broken, encoding="utf-8")
            with self.subTest(broken), self.assertRaisesRegex(SystemExit, "curated.json"):
                self.run_build()
        self.assertEqual(self.calls(), [])

    def test_first_run_marks_local_mode_before_converting(self):
        """첫 변환이 중간에 끊겨도 플레이어가 클라우드 모드로 열려 결과를 덮어쓰면 안 된다."""
        marker = self.assets / ".local.json"
        with mock.patch.object(build, "ProcessPoolExecutor", side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            self.run_build()
        self.assertEqual(json.loads(marker.read_text(encoding="utf-8")), {"schema": 1})
        self.run_build()
        finished = marker.read_bytes()
        self.order("A_home", body="v2")
        with mock.patch.object(build, "ProcessPoolExecutor", side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            self.run_build(force=True)
        self.assertEqual(marker.read_bytes(), finished)     # 지난 변환의 정보는 그대로 둔다

    def test_damage_outside_only_is_recorded_as_a_warning(self):
        self.run_build()
        (self.raw / "bundles" / "FullPatch_002.zip").write_bytes(b"PK\x03\x04 half")
        report = self.run_build(["A_home"], force=True)
        self.assertEqual((report.converted, report.exit_code), (["A_home"], 0))
        saved = json.loads((self.assets / "local_report.json").read_text(encoding="utf-8"))
        self.assertEqual([(w["lobby"], w["code"]) for w in saved["warnings"]], [("B_home", "source_damaged")])
        self.assertIn("FullPatch_002.zip", saved["warnings"][0]["detail"])

    def test_missing_gl_raw_is_one_warning(self):
        self.config = replace(self.config, gl_raw_dir=None)
        report = self.run_build()
        self.assertEqual([w["code"] for w in report.warnings], ["kr_voice_missing"])
        self.assertIn("gl_raw_dir", report.warnings[0]["detail"])
        self.assertEqual(report.exit_code, 0)

    def test_setting_or_clearing_gl_raw_updates_warnings_without_force(self):
        """글로벌판에 KR zip 이 없는 로비도, 글로벌판 원본을 켜고 끄면 경고가 바뀌어야 한다."""
        self.order("A_home", body="v1", kr="CH0999")
        on, off = self.config, replace(self.config, gl_raw_dir=None)
        per_lobby = {"lobby": "A_home", "code": "kr_voice_missing",
                     "detail": "KR_CH0999.zip 없음: 아직 글로벌 서버 데이터에 없음"}
        for config, converted, lobbies in ((off, ["A_home", "B_home"], [""]), (on, ["A_home"], ["A_home"]),
                                           (off, ["A_home"], [""]), (off, [], [""])):
            with self.subTest(gl=bool(config.gl_raw_dir)):
                self.config = config
                report = self.run_build()
                self.assertEqual((report.converted, [w["lobby"] for w in report.warnings]), (converted, lobbies))
                if config is on:
                    self.assertEqual(report.warnings, [per_lobby])

    def test_failed_lobby_keeps_previous_output(self):
        self.run_build()
        before = self.snapshot()
        self.order("B_home", body="v2", fail=True)
        report = self.run_build(force=True)
        self.assertEqual((report.failed, report.exit_code), (["B_home"], 1))
        self.assertEqual(self.snapshot(), before)
        saved = json.loads((self.assets / "local_report.json").read_text(encoding="utf-8"))
        self.assertIn("일부러 실패", saved["failed"]["B_home"])
        self.assertIn("in fake_extract", saved["failed"]["B_home"])     # 호출 위치까지
        self.assertIn("in fake_extract", self.log.getvalue())

    def test_corrupt_zip_fails_one_lobby_only(self):
        self.run_build()
        before = self.snapshot()
        (self.raw / "bundles" / "FullPatch_002.zip").write_bytes(b"PK\x03\x04 half")
        self.order("A_home", body="v2")
        report = self.run_build(force=True)
        self.assertEqual((report.converted, report.failed, report.exit_code),
                         (["A_home"], ["B_home"], 1))
        self.assertIn("FullPatch_002.zip", report.details["B_home"])
        self.assertEqual((self.assets / "spine/A_home/page.png").read_text(), "v2")
        self.assertEqual((self.assets / "spine/B_home/page.png").read_bytes(),
                         before["spine/B_home/page.png"])
        self.assertEqual(list(self.table("lobby_index.json")), ["A_home", "B_home"])

    def test_corrupt_new_patch_does_not_fall_back_to_the_old_one(self):
        self.write_zip("UpdatePatch_v1_000.zip",
                       {bundle("b_home", "textures", "8"): unityfs("CAB-b2")})
        self.run_build()
        self.calls()
        (self.raw / "bundles" / "UpdatePatch_v1_000.zip").write_bytes(b"PK\x03\x04 half")
        report = self.run_build()
        self.assertEqual((report.unchanged, report.failed), (["A_home"], ["B_home"]))
        self.assertEqual(self.calls(), [])

    def test_new_lookup_that_hits_damage_fails_after_conversion(self):
        """지난 변환에는 없던 조회가 손상된 번들에 닿으면, 만든 결과를 버린다."""
        self.run_build()
        before = self.snapshot()
        broken = SHADER_NEW.replace("shaders-", "effectsfreezed-")
        self.write_zip("UpdatePatch_v1_000.zip", {broken: b"broken"})
        for lookup in ({"cabs": ["CAB-extra"]}, {"find": "effectsfreezed-"}):
            with self.subTest(lookup):
                self.order("A_home", body="v2", **lookup)
                report = self.run_build(force=True)
                self.assertEqual((report.converted, report.failed, report.exit_code),
                                 (["B_home"], ["A_home"], 1))
                self.assertIn("UpdatePatch_v1_000.zip", report.details["A_home"])
                self.assertEqual(self.snapshot(), before)

    def test_damaged_zip_with_lost_index_does_not_rebuild_from_older_bundles(self):
        self.write_zip("UpdatePatch_v1_000.zip",
                       {bundle("b_home", "textures", "8"): unityfs("CAB-b2")})
        self.run_build()
        before = self.snapshot()
        (self.assets / ".build" / "index.json").unlink()
        (self.raw / "bundles" / "UpdatePatch_v1_000.zip").write_bytes(b"PK\x03\x04 half")
        self.order("B_home", body="v2")
        report = self.run_build()
        self.assertEqual((report.unchanged, report.failed, report.exit_code), (["A_home"], ["B_home"], 1))
        self.assertIn("UpdatePatch_v1_000.zip", report.details["B_home"])
        self.assertEqual(self.snapshot(), before)

    def test_unattributed_corrupt_zip_is_named_and_exits_one(self):
        (self.raw / "bundles" / "UpdatePatch_v9_000.zip").write_bytes(b"PK\x03\x04 half")
        report = self.run_build()
        self.assertEqual((report.converted, report.failed), (["A_home", "B_home"], []))
        self.assertEqual(report.exit_code, 1)
        self.assertIn("UpdatePatch_v9_000.zip", report.errors[0])

    def test_unreadable_textassets_never_writes_a_lowercase_lobby(self):
        self.write_zip("FullPatch_002.zip", {bundle("b_home", "textassets", "1"): b"broken"})
        report = self.run_build()
        self.assertEqual((report.converted, report.failed), (["A_home"], ["b_home"]))
        self.assertEqual(list(self.table("lobby_index.json")), ["A_home"])
        self.assertFalse((self.assets / "spine" / "b_home").exists())

    def test_lobby_whose_textassets_zip_was_never_read_is_not_converted(self):
        self.write_zip("FullPatch_003.zip", {bundle("b_home", "textures", "7"): unityfs("CAB-t")})
        (self.raw / "bundles" / "FullPatch_002.zip").write_bytes(b"PK\x03\x04 half")
        report = self.run_build()
        self.assertEqual((report.converted, report.failed), (["A_home"], ["b_home"]))
        self.assertIn("FullPatch_002.zip", report.errors[0])

    def test_lobby_without_prefab_is_not_converted_while_a_zip_is_unreadable(self):
        (self.raw / "bundles" / "FullPatch_000.zip").write_bytes(b"PK\x03\x04 half")
        report = self.run_build()
        self.assertEqual((report.converted, report.failed), ([], ["A_home", "B_home"]))
        self.assertIn("FullPatch_000.zip", report.details["A_home"])

    def test_warning_only_exits_zero(self):
        self.order("A_home", body="v1", warn=True)
        for _ in range(2):                  # 변환하지 않은 실행에서도 경고는 남는다
            report = self.run_build()
            self.assertEqual(report.exit_code, 0)
            local = json.loads((self.assets / ".local.json").read_text(encoding="utf-8"))
            self.assertEqual(local["warnings"],
                             [{"lobby": "A_home", "code": "kr_voice_missing", "detail": "없음"}])
            saved = json.loads((self.assets / "local_report.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["warnings"],
                             [{"lobby": "A_home", "code": "kr_voice_missing", "detail": "없음"}])
        self.assertEqual((local["schema"], local["lobbies"]), (1, ["A_home", "B_home"]))

    # ─── 일부 실행 ───

    def test_only_keeps_other_lobbies_in_index(self):
        self.run_build()
        self.order("A_home", body="v2")
        report = self.run_build(["A_home"], force=True)
        self.assertEqual((report.converted, report.unchanged), (["A_home"], []))
        self.assertEqual(self.table("lobby_index.json"),
                         {"A_home": {"body": "v2"}, "B_home": {"body": "v1"}})

    def test_unknown_lobby_stops(self):
        with self.assertRaisesRegex(SystemExit, "None_home"):
            self.run_build(["None_home"])

    # ─── 중단 ───

    def test_interrupt_leaves_old_files_readable(self):
        """교체마다 그 직전과 직후에 끊어 보고, 평범한 다음 실행이 새 결과로 끝나는지 본다."""
        self.run_build()
        self.order("A_home", body="v2")
        self.write_zip("UpdatePatch_v1_000.zip",
                       {bundle("a_home", "textures", "9", "2026-12-20"): unityfs("CAB-new")})
        with contextlib.redirect_stderr(io.StringIO()):
            build.Sources(self.config)                  # 색인은 미리 만들어 둔다
        base = self.tmp / "base"
        shutil.copytree(self.assets, base)
        self.addCleanup(signal.signal, signal.SIGINT, signal.getsignal(signal.SIGINT))
        pool = mock.patch.object(build, "ProcessPoolExecutor", InlinePool)
        pool.start()
        self.addCleanup(pool.stop)
        real, count = os.replace, 0

        def interrupting(src, dst):
            nonlocal count
            count += 1
            if (count, after) == (stop, False):
                raise KeyboardInterrupt
            real(src, dst)
            if (count, after) == (stop, True):
                raise KeyboardInterrupt

        for after in (False, True):
            for stop in range(1, 60):
                with self.subTest(after=after, stop=stop):
                    shutil.rmtree(self.assets)
                    shutil.copytree(base, self.assets)
                    count = 0
                    with mock.patch("os.replace", interrupting):
                        try:
                            self.run_build()
                        except KeyboardInterrupt:
                            pass
                    for path in (self.assets / "data").glob("*.json"):
                        json.loads(path.read_text(encoding="utf-8"))
                    pages = {(self.assets / name).read_text() for name in
                             ("spine/A_home/page.png", "scene/A_home/bg.png")}
                    self.assertEqual(len(pages), 1)     # 반만 바뀐 로비가 없다
                    self.assertEqual((self.assets / "spine/B_home/page.png").read_text(), "v1")
                    self.assertEqual(self.run_build().exit_code, 0)
                    self.assertEqual((self.assets / "spine/A_home/page.png").read_text(), "v2")
                    self.assertEqual(self.table("lobby_index.json"),
                                     {"A_home": {"body": "v2"}, "B_home": {"body": "v1"}})
                    self.assertEqual(list(self.assets.rglob("*.old")), [])
                if count < stop:                        # 더 끊을 교체가 없다
                    break
            self.assertGreater(stop, 10)

    def test_power_loss_between_renames_is_recovered(self):
        """되돌릴 틈도 없이 꺼진 상태를 만들고, 다음 실행이 이전 결과를 되살리는지 본다."""
        self.run_build()
        before = self.snapshot()
        self.order("A_home", body="v2")

        def power_loss(pairs, _commit, _committed):
            (_, first), (_, second) = pairs[:2]
            os.replace(first, build.old_path(first))
            os.replace(pairs[0][0], first)
            os.replace(second, build.old_path(second))
            raise SystemExit("꺼짐")

        with mock.patch.object(build, "replace_trees", power_loss), self.assertRaises(SystemExit):
            self.run_build(["A_home"], force=True)
        self.assertNotEqual(self.snapshot(), before)
        build.Output(self.assets)                           # 시작할 때 복구한다
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.run_build().converted, ["A_home"])

    def test_leftover_old_after_commit_is_removed(self):
        self.run_build()
        self.order("A_home", body="v2")
        with mock.patch.object(build, "remove", lambda path: None):
            self.run_build(["A_home"], force=True)
        self.assertTrue((self.assets / "spine" / "A_home.old").exists())
        self.assertEqual(self.run_build().converted, [])
        self.assertEqual(list(self.assets.rglob("*.old")), [])
        self.assertEqual((self.assets / "spine/A_home/page.png").read_text(), "v2")

    # ─── 잠긴 파일 ───

    @unittest.skipUnless(sys.platform == "win32", "파일 잠금은 Windows 에서만 교체를 막는다")
    def test_locked_file_reports_path_and_keeps_old(self):
        self.run_build()
        before = self.snapshot()
        self.order("A_home", body="v2")
        locked = self.assets / "scene" / "A_home" / "bg.png"
        with open(locked, "rb"):
            report = self.run_build(["A_home"], force=True)
        self.assertEqual((report.failed, report.exit_code), (["A_home"], 1))
        self.assertIn(str(locked), report.details["A_home"])
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.run_build().converted, ["A_home"])

    @unittest.skipUnless(sys.platform == "win32", "파일 잠금은 Windows 에서만 교체를 막는다")
    def test_locked_merged_file_reports_path_and_keeps_old(self):
        self.run_build()
        self.order("A_home", body="v2")
        locked = self.assets / "data" / "lobby_index.json"
        with open(locked, "rb"):
            report = self.run_build(["A_home"], force=True)
        self.assertEqual((report.converted, report.exit_code), (["A_home"], 1))
        self.assertIn(str(locked), report.errors[0])
        self.assertEqual(self.table("lobby_index.json")["A_home"], {"body": "v1"})
        self.run_build()                    # 다음 실행은 변환 없이 목록만 따라잡는다
        self.assertEqual(self.table("lobby_index.json")["A_home"], {"body": "v2"})

    def interrupted_swap(self):
        """A_home 의 폴더 하나를 바꾼 뒤 꺼진 상태."""
        self.run_build()
        self.order("A_home", body="v2")

        def power_loss(pairs, _commit, _committed):
            os.replace(pairs[0][1], build.old_path(pairs[0][1]))
            raise SystemExit("꺼짐")

        with mock.patch.object(build, "replace_trees", power_loss), self.assertRaises(SystemExit):
            self.run_build(["A_home"], force=True)

    @unittest.skipUnless(sys.platform == "win32", "파일 잠금은 Windows 에서만 교체를 막는다")
    def test_locked_folder_during_recovery_names_the_file(self):
        self.interrupted_swap()
        locked = next(self.assets.rglob("*.old")) / "bg.png"
        with open(locked, "rb"), self.assertRaises(SystemExit) as stopped:
            self.run_build()
        self.assertIn(str(locked), str(stopped.exception))
        self.assertIn("플레이어", str(stopped.exception))
        self.assertEqual(self.run_build().exit_code, 0)
        self.assertEqual(list(self.assets.rglob("*.old")), [])

    @unittest.skipUnless(sys.platform == "win32", "파일 잠금은 Windows 에서만 교체를 막는다")
    def test_locked_state_while_publishing_is_reported(self):
        self.run_build()
        state = self.assets / ".build" / "state.json"
        with open(state, "rb"):
            report = self.run_build()
        self.assertEqual(report.exit_code, 1)
        self.assertIn(str(state), report.errors[0])
        self.assertIn("플레이어", report.errors[0])
        self.assertEqual(self.run_build().exit_code, 0)

    # ─── 동시 실행 ───

    @unittest.skipUnless(sys.platform == "win32", "잠금은 Windows API 를 쓴다")
    def test_second_build_is_refused_and_a_killed_one_does_not_block(self):
        code = ("import sys, time; sys.path.insert(0, sys.argv[1]); import build; from pathlib import Path\n"
                "with build.only_build(Path(sys.argv[2])): print('locked', flush=True); time.sleep(60)")
        holder = subprocess.Popen([sys.executable, "-B", "-c", code, str(HERE), str(self.assets / ".build")],
                                  stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(holder.stdout.readline().strip(), "locked")
            with self.assertRaisesRegex(SystemExit, "다른 변환"):
                self.run_build()
            self.assertEqual(self.calls(), [])
        finally:
            holder.kill()
            holder.wait()
            holder.stdout.close()
        self.assertTrue((self.assets / ".build" / "lock").exists())
        self.assertEqual(self.run_build().exit_code, 0)

    # ─── 남의 파일 ───

    def test_foreign_file_is_not_deleted(self):
        self.run_build()
        note = self.assets / "spine" / "A_home" / "memo.txt"
        note.write_text("내 메모", encoding="utf-8")
        other = self.assets / "spine" / "C_home" / "page.png"
        other.parent.mkdir()
        other.write_text("남의 것", encoding="utf-8")
        self.order("A_home", body="v2")
        self.assertEqual(self.run_build(force=True).exit_code, 0)
        self.assertEqual(note.read_text(encoding="utf-8"), "내 메모")
        self.assertEqual(other.read_text(encoding="utf-8"), "남의 것")

    def test_foreign_file_is_not_overwritten(self):
        page = self.assets / "spine" / "A_home" / "page.png"
        index = self.assets / "data" / "lobby_index.json"
        for path in (page, index):
            path.parent.mkdir(parents=True)
            path.write_text("남의 것", encoding="utf-8")
        report = self.run_build()
        self.assertEqual((report.converted, report.failed), (["B_home"], ["A_home"]))
        self.assertIn(str(page), report.details["A_home"])
        self.assertIn(str(index), report.errors[0])
        for path in (page, index):
            self.assertEqual(path.read_text(encoding="utf-8"), "남의 것")

    def test_lost_state_adopts_identical_files(self):
        self.run_build()
        for name in (".local.json", "local_report.json"):       # 시각이 다른 지난 실행의 파일
            path = self.assets / name
            path.write_text(json.dumps({**json.loads(path.read_text(encoding="utf-8")),
                                        "convertedAt": "2020-01-01T00:00:00+09:00"}), encoding="utf-8")
        shutil.rmtree(self.assets / ".build")
        report = self.run_build()
        self.assertEqual((report.converted, report.failed), (["A_home", "B_home"], []))
        self.assertEqual((report.errors, report.exit_code), ([], 0))
        for name in (".local.json", "local_report.json"):
            self.assertNotIn("2020-01-01", (self.assets / name).read_text(encoding="utf-8"))

    def test_lost_state_and_changed_source_explains_the_way_out(self):
        self.run_build()
        before = self.snapshot()
        shutil.rmtree(self.assets / ".build")
        self.order("A_home", body="v2")
        for _ in range(2):
            report = self.run_build()
            self.assertEqual((report.failed, report.exit_code), (["A_home"], 1))
            self.assertEqual(self.snapshot(), before)
            for message in (report.details["A_home"], report.errors[0]):
                self.assertIn("state.json", message)
                self.assertIn("지운 뒤 다시 실행", message)
            self.assertIn(str(self.assets / "data"), report.errors[0])
        for folder in ("spine", "scene", "data"):               # 안내대로 한다
            shutil.rmtree(self.assets / folder)
        report = self.run_build()
        self.assertEqual((report.converted, report.exit_code), (["A_home", "B_home"], 0))
        self.assertEqual(self.table("lobby_index.json")["A_home"], {"body": "v2"})


class ReplaceTreeTest(unittest.TestCase):
    def test_replaces_folder_and_leaves_no_old(self):
        with tempfile.TemporaryDirectory() as temp:
            new, dst = Path(temp) / "new", Path(temp) / "dst"
            for folder, name in ((new, "b"), (dst, "a")):
                folder.mkdir()
                (folder / name).write_text(name)
            build.replace_tree(new, dst)
            self.assertEqual([p.name for p in Path(temp).rglob("*")], ["dst", "b"])

    def test_rollback_goes_on_after_one_rename_fails(self):
        """되돌리기 하나가 막혀도 나머지는 되돌리고, 처음 오류를 그대로 올린다."""
        with tempfile.TemporaryDirectory() as temp:
            pairs = [(Path(temp) / f"{n}.tmp", Path(temp) / n) for n in "abc"]
            for new, dst in pairs:
                new.write_text("new")
                dst.write_text("old")
            real = build.replace_file

            def blocked(src, dst):
                if (src, dst) == (pairs[2][1], pairs[2][0]):
                    raise PermissionError(13, "잠김", str(src))
                real(src, dst)

            def commit():
                raise ValueError("처음 오류")

            with mock.patch.object(build, "replace_file", blocked), \
                    self.assertRaisesRegex(ValueError, "처음 오류") as raised:
                build.replace_trees(pairs, commit)
            self.assertEqual([dst.read_text() for _, dst in pairs], ["old", "old", "new"])
            self.assertTrue(build.old_path(pairs[2][1]).exists())       # 다음 시작 때 되살린다
            self.assertIn(str(pairs[2][1]), raised.exception.__notes__[0])


class MergeTest(unittest.TestCase):
    def test_layout_wraps_inner_tables(self):
        merged = build.merge({
            "B": {"lobby_index.json": {"B": 2}, "lobby_page_queues.json": {"b": {}}},
            "A": {"lobby_index.json": {"A": 1}, "lobby_page_queues.json": {"a": {"p.png": 5}},
                  "lobby_page_queues.json:water_queues": {"a": {"queue": 7}}}})
        self.assertEqual(list(merged["lobby_index.json"]), ["A", "B"])
        self.assertEqual(merged["lobby_page_queues.json"],
                         {"lobbies": {"a": {"p.png": 5}, "b": {}},
                          "_meta": {"water_queues": {"a": {"queue": 7}}}})

    def test_sound_keys_become_one_list_in_lobby_order(self):
        merged = build.merge({"B": {"lobby_soundkeys.json": {"b": [{"n": 2}, {"n": 3}]}},
                              "A": {"lobby_soundkeys.json": {"a": [{"n": 1}]}}})
        self.assertEqual(merged["lobby_soundkeys.json"], {"clips": [{"n": 1}, {"n": 2}, {"n": 3}]})

    def test_layout_uses_the_wrappers_compare_unwraps(self):
        self.assertLessEqual({path[0] for path in build.LAYOUT.values() if path} - {"_meta"},
                             set(compare.WRAPPERS))

    def test_same_key_with_other_value_keeps_the_first_and_warns(self):
        warnings = []
        merged = build.merge({"A": {"spine_mix.json": {"k": 1}}, "B": {"spine_mix.json": {"k": 2}},
                              "C": {"spine_mix.json": {"k": 1}}}, warnings)
        self.assertEqual(merged["spine_mix.json"], {"k": 1})
        self.assertEqual([(w["lobby"], w["code"]) for w in warnings], [("B", "key_conflict")])


class SharedStepTest(BuildTest.__base__):
    """공용 리소스 단계: 실행마다 한 번, 로비와 같은 보장(증분·임시 쓰기·소유 기록·실패 시 유지)."""

    write_zip, order, calls, run_build = (BuildTest.write_zip, BuildTest.order, BuildTest.calls,
                                          BuildTest.run_build)
    paths = staticmethod(BuildTest.paths)

    def setUp(self):
        BuildTest.setUp(self)
        self.map = self.tmp / "shared_map.json"
        self.map.write_text("{}", encoding="utf-8")
        patch = mock.patch.object(build.shared, "SHARED_MAP", self.map)
        patch.start()
        self.addCleanup(patch.stop)
        self.shared_calls = 0
        self.shared_order = {"body": "v1"}

    def fake_shared(self, src, out):
        self.shared_calls += 1
        media = src.media("media/m.bin")
        body = self.shared_order["body"] + (media.read_text() if media else "")
        for name in ("ui/" + self.shared_order.get("first", "a.png"), "ui/b.png"):
            (out / name).parent.mkdir(parents=True, exist_ok=True)
            (out / name).write_text(body, encoding="utf-8")
        if self.shared_order.get("fail"):
            raise ValueError("공용 실패")
        warn = self.shared_order.get("warn")
        return [{"lobby": "", "code": "shared_missing", "detail": warn}] if warn else []

    def build_shared(self, only=None, **options):
        return self.run_build(only, shared_step=self.fake_shared, **options)

    def outputs(self):
        return [(self.assets / "ui" / name).read_text(encoding="utf-8") for name in ("a.png", "b.png")]

    def test_shared_step_runs_again_only_when_its_inputs_change(self):
        first = self.build_shared()
        self.assertEqual((first.shared, first.exit_code, self.outputs()), ("converted", 0, ["v1", "v1"]))
        self.assertIn("공용 변환", first.summary())
        second = self.build_shared()
        self.assertEqual((second.shared, self.shared_calls), ("unchanged", 1))

        def rerun(label, **options):
            count = self.shared_calls
            self.assertEqual(self.build_shared(**options).shared, "converted", label)
            self.assertEqual(self.build_shared().shared, "unchanged", label)
            self.assertEqual(self.shared_calls, count + 1, label)

        with mock.patch.object(build, "CONVERTER_VERSION", build.CONVERTER_VERSION + 1):
            rerun("변환기 버전")
        self.build_shared()
        self.assertEqual(self.build_shared(force=True).shared, "converted")
        (self.assets / "ui" / "a.png").unlink()
        rerun("지운 출력")
        self.map.write_text('{"x": 1}', encoding="utf-8")
        rerun("대응표")
        (self.raw / "media").mkdir()
        (self.raw / "media" / "m.bin").write_text("+m", encoding="utf-8")
        rerun("원본")
        self.assertEqual(self.outputs(), ["v1+m", "v1+m"])
        self.write_zip("FullPatch_009.zip",
                       {bundle("c_home", "textassets", "7"): unityfs("CAB-text-c_home")})
        GROUPS["c_home"] = "C_home"
        self.addCleanup(GROUPS.pop, "c_home")
        self.order("C_home", body="v1")
        rerun("새 로비")

    def test_shared_step_runs_with_only(self):
        report = self.build_shared(["A_home"])
        self.assertEqual((report.converted, report.shared), (["A_home"], "converted"))

    def test_a_name_that_only_changes_case_is_still_the_converters_file(self):
        """게임 업데이트로 텍스처 이름의 대소문자가 바뀌어도 내가 쓴 파일이다."""
        self.build_shared()
        self.shared_order = {"body": "v2", "first": "A.png"}
        report = self.build_shared(force=True)
        self.assertEqual((report.shared, report.errors, self.outputs()), ("converted", [], ["v2", "v2"]))

    def test_failure_keeps_the_earlier_output(self):
        self.build_shared()
        self.shared_order = {"body": "v2", "fail": True}
        report = self.build_shared(force=True)
        self.assertEqual((report.shared, report.exit_code, self.outputs()), ("failed", 1, ["v1", "v1"]))
        self.assertIn("공용 실패", report.errors[0])
        self.assertEqual(report.converted, ["A_home", "B_home"])
        self.shared_order = {"body": "v2"}
        self.assertEqual(self.build_shared(force=True).shared, "converted")
        self.assertEqual(self.outputs(), ["v2", "v2"])

    def test_power_loss_while_replacing_shared_files_is_recovered(self):
        self.build_shared()
        self.shared_order = {"body": "v2"}

        def power_loss(pairs, _commit, _committed=None):
            tmp, dst = pairs[0]
            if dst.parent.name != "ui":
                return real(pairs, _commit, _committed)
            os.replace(dst, build.old_path(dst))
            os.replace(tmp, dst)
            raise SystemExit("꺼짐")

        real = build.replace_trees
        with mock.patch.object(build, "replace_trees", power_loss), self.assertRaises(SystemExit):
            self.build_shared(force=True)
        self.assertEqual(self.outputs(), ["v2", "v1"])
        build.Output(self.assets)
        self.assertEqual(self.outputs(), ["v1", "v1"])
        self.assertEqual(self.build_shared().shared, "converted")
        self.assertEqual(self.outputs(), ["v2", "v2"])
        self.assertEqual(list(self.assets.rglob("*.old")), [])

    def test_shared_warnings_stay_while_it_is_unchanged(self):
        self.shared_order["warn"] = "ui/none.png"
        for expected in ("converted", "unchanged"):
            report = self.build_shared()
            self.assertEqual((report.shared, report.exit_code), (expected, 0))
            self.assertIn({"lobby": "", "code": "shared_missing", "detail": "ui/none.png"}, report.warnings)

    def test_foreign_file_in_a_tracked_folder_is_not_overwritten_or_told_to_delete_the_folder(self):
        (self.assets / "ui").mkdir(parents=True)
        (self.assets / "ui" / "a.png").write_text("mine", encoding="utf-8")
        report = self.build_shared()
        self.assertEqual((report.shared, report.exit_code), ("failed", 1))
        self.assertEqual((self.assets / "ui" / "a.png").read_text(encoding="utf-8"), "mine")
        self.assertFalse((self.assets / "ui" / "b.png").exists())
        self.assertIn("a.png", report.errors[0])
        self.assertIn("git", report.errors[0])
        self.assertNotIn("폴더를 지운 뒤", report.errors[0])

    def test_noise_texture_that_is_not_in_the_shared_output_is_reported(self):
        with contextlib.redirect_stdout(io.StringIO()):
            report = build.run(self.config, ["A_home"], [fake_noise], jobs=1, shared_step=self.fake_shared)
        self.assertEqual(report.converted, ["A_home"])
        self.assertIn(("shared_missing", "spine_noise/FX_None.png"),
                      [(w["code"], w["detail"]) for w in report.warnings])


class CuratedTest(unittest.TestCase):
    def write(self, entries) -> Path:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        path = Path(temp.name) / "curated.json"
        path.write_text(json.dumps(entries), encoding="utf-8")
        return path

    def test_curated_wins_only_for_its_keys(self):
        path = self.write([{"file": "lobby_bodytouch.json", "values": {"A": [9]}, "source": "s"}])
        merged = {"lobby_bodytouch.json": {"A": [1], "B": [2]}}
        build.apply_curated(merged, path)
        self.assertEqual(merged, {"lobby_bodytouch.json": {"A": [9], "B": [2]}})

    def test_entry_without_source_is_refused(self):
        path = self.write([{"file": "lobby_bodytouch.json", "values": {}, "source": ""}])
        with self.assertRaisesRegex(ValueError, "source"):
            build.apply_curated({}, path)

    def test_real_curated_file(self):
        merged: dict = {}
        build.apply_curated(merged)
        self.assertEqual(merged["lobby_render_mode_override.json"],
                         {"yuuka_home": "plain", "koharu_home": "plain"})
        self.assertEqual(merged["lobby_idle_cov.json"],
                         {"CH0070_home": 1.0, "CH0230_home": 2.32, "CH0284_home": 0.89,
                          "Hanako_home": 1.59, "Koharu_home": 0.16, "Yuuka_home": 0.14})
        self.assertNotIn("lobby_camera_config.json", merged)     # 게임 데이터라 공용 단계가 뽑는다
        self.assertEqual(sorted(merged["lobby_bodytouch.json"]),
                         ["LobbyNonomi_multi", "LobbySerika_multi"])


if __name__ == "__main__":
    unittest.main()
