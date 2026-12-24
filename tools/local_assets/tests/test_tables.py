"""tables.py(이름·프로필·자막·음성·BGM) 테스트. 테이블과 음성 zip 은 임시 폴더에 실제로 만든다."""
import json
import struct
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[3]
HERE = ROOT / "tools" / "local_assets"
sys.path.insert(0, str(HERE))

import build  # noqa: E402
import tables  # noqa: E402
from sources import Config, Lobby, Sources, load_config  # noqa: E402

LOBBY = Lobby("CH0999_home", "ch0999_home", "LobbyCH0999")


def event(time, string, name="Talk"):
    return {"time": time, "name": name, "int": 0, "float": 0.0, "string": string}


def ogg(seconds: float) -> bytes:
    """길이만 읽을 수 있는 Vorbis 머리말과 마지막 쪽."""
    return (b"OggS" + bytes(24) + b"\x01vorbis" + struct.pack("<IBI", 0, 1, 1000)
            + b"OggS\0\4" + struct.pack("<q", int(seconds * 1000)))


def dialog(group, order, jp, kr, kind=0, duration=5000, category=8, animation=""):
    return {"CharacterId": 10999, "DialogCategory": category, "GroupId": group, "DisplayOrder": order,
            "AnimationName": animation, "Duration": duration, "DialogType": kind,
            "LocalizeJp": jp, "LocalizeKr": kr}


TABLES = {
    "MemoryLobbyExcel": [{"PrefabName": "lobbych0999", "CharacterId": 10999, "LocalizeEtcId": 5, "Bgmid": 7}],
    "CharacterExcel": [{"Id": 10999, "DevName": "Nine_Swimsuit", "LocalizeEtcId": 6}],
    "LocalizeEtcExcel": [
        {"Key": 5, "NameJp": "ナイン（水着）のメモリアルロビー", "NameKr": "나인(수영복)의 메모리얼 로비"},
        {"Key": 6, "NameJp": "ナイン（水着）", "NameKr": "나인(수영복)"}],
    "LocalizeCharProfileExcel": [{
        "CharacterId": 10999, "FullNameJp": "九ナイン ", "FullNameKr": "구 나인",
        "ProfileIntroductionJp": "紹介", "ProfileIntroductionKr": "소개", "StatusMessageJp": "",
        "StatusMessageKr": "", "SchoolYearJp": "1年生", "SchoolYearKr": "1학년", "CharacterAgeJp": "15歳",
        "CharacterAgeKr": "15세", "BirthdayJp": "1月1日", "BirthdayKr": "1월 1일", "CharHeightJp": "150cm",
        "CharHeightKr": "150cm", "HobbyJp": "読書", "HobbyKr": "독서", "CharacterVoiceJp": "声優",
        "CharacterVoiceKr": "声優"}],
    "CharacterDialogExcel": [
        dialog(1, 20, "二", "둘 ", kind=1), dialog(1, 10, "一", "하나", animation="Talk_01_M"),
        dialog(2, 30, "三", "셋", kind=2, animation="Talk_02_M"),
        dialog(1, 5, "他", "다른 대사", category=2)],
    "BGMExcel": [{"Id": 7, "Path": ["Audio/BGM/Theme_07"]}],
}
ANIMATIONS = {
    "Idle_01": {"duration": 3.33333, "timelines": 2, "events": [event(0.0, "", "EnableObject")]},
    "Talk_01_M": {"duration": 9.0, "timelines": 3, "events": [
        event(0.5, "", "Sound/CH0999_MemorialLobby_1_1"), event(0.5, "CH0999_MemorialLobby_1_1"),
        event(5.5, "CH0999_MemorialLobby_1_2")]},
    "Talk_02_M": {"duration": 4.0, "timelines": 1, "events": [event(1.0, "CH0999_MemorialLobby_2")]},
}
VOICES = ("ch0999_memoriallobby_1_1", "ch0999_memoriallobby_1_2", "ch0999_memoriallobby_2")


class TablesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.raw, self.gl, self.out = self.tmp / "raw", self.tmp / "gl", self.tmp / "out"
        (self.raw / "bundles").mkdir(parents=True)
        self.out.mkdir()
        self.jp = self.raw / "media" / "GameData" / "Audio"
        self.write_tables()
        self.write_zip(self.jp / "VOC_JP" / "JP_CH0999.zip", VOICES)
        self.write_zip(self.gl / "media" / "Audio" / "VOC_KR" / "KR_CH0999.zip", VOICES)
        self.write(self.jp / "BGM" / "Theme_07.ogg")
        self.title = self.raw / "media" / "Prologue" / "Audio" / "VOC_JP" / "JP_CH0999"
        self.write(self.title / "CH0999_Title.ogg")
        self.write(self.title / "CH0999_Other.ogg")

    @staticmethod
    def write(path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"OggS" + path.stem.encode())

    @staticmethod
    def write_zip(path: Path, names):
        path.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(path, "w") as zf:
            for name in (*names, "ch0999_battle_1"):
                zf.writestr(name + ".ogg", b"OggS")

    def write_tables(self, **changes):
        for name, rows in {**TABLES, **changes}.items():
            (self.tmp / f"{name}.jsonl").write_text(
                "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n", encoding="utf-8")

    def extract(self, lobby=LOBBY, animations=ANIMATIONS, gl=True):
        self.src = Sources(Config(self.raw, self.gl if gl else None, self.tmp, "ffmpeg",
                                  self.tmp / "index.json"))
        with mock.patch.object(tables, "home_skel", return_value=(f"{lobby.key}/{lobby.key}.skel.bytes", b"")), \
                mock.patch.object(tables, "skel_animations", return_value=animations):
            fragment = tables.extract(lobby, self.src, self.out)
        self.assertLessEqual(fragment.keys(), build.LAYOUT.keys() | {"_warnings"})
        return fragment

    def files(self):
        return sorted(p.relative_to(self.out).as_posix() for p in self.out.rglob("*") if p.is_file())

    # ─── 자막 ───

    def test_character_dialog_becomes_kr_jp_subtitle(self):
        subtitles = self.extract()["lobby_subtitle.json"]
        self.assertEqual({name: subtitles[name] for name in VOICES},
                         {"ch0999_memoriallobby_1_1": {"jp": "一", "kr": "하나"},
                          "ch0999_memoriallobby_1_2": {"jp": "二", "kr": "둘"},
                          "ch0999_memoriallobby_2": {"jp": "三", "kr": "셋"}})
        self.assertEqual(subtitles["nine_swimsuit_memoriallobby_2_1"], {"jp": "三", "kr": "셋"})
        self.assertFalse(any("他" in text["jp"] for text in subtitles.values()))

    def test_lines_and_voices_of_different_count_meet_by_time(self):
        """대사 셋(5초씩)을 음성 둘이 읽는다. 플레이어는 음성마다 한 번만 자막을 바꾸므로 이어 붙인다."""
        self.write_tables(CharacterDialogExcel=[
            dialog(1, 1, "一", "하나", animation="Talk_01_M"), dialog(1, 2, "二", "둘", kind=1),
            dialog(1, 3, "三", "셋", kind=1)])
        animations = {"Talk_01_M": {"duration": 15.0, "timelines": 1, "events": [
            event(0.5, "CH0999_MemorialLobby_1_1"), event(10.5, "CH0999_MemorialLobby_1_2")]}}
        fragment = self.extract(animations=animations)
        self.assertEqual([fragment["lobby_subtitle.json"][name]["kr"] for name in VOICES[:2]],
                         ["하나\n둘", "셋"])
        self.assertEqual(fragment["lobby_dialog_types.json"]["10999_MemorialLobby_1_2"], "Think")

    def test_match_lines(self):
        self.assertEqual(tables.match_lines([8, 6], [(0.7, 5), (7.3, 9)]), [[0], [1]])      # 개수가 같으면 순서대로
        self.assertEqual(tables.match_lines([7.2, 5.6], [(0.7, 4), (4.4, 7), (8.1, 12)]), [[0], [0], [1]])
        self.assertEqual(tables.match_lines([3.1, 6.4, 4.5, 4], [(0.3, 8), (11.3, 17)]), [[0, 1], [2, 3]])
        self.assertEqual(tables.match_lines([4, 4], [(1.0, 7)]), [[0, 1]])

    def test_a_line_after_the_voice_ended_goes_to_the_next_voice(self):
        """둘째 대사(4~10초)는 다음 음성(7초)보다 먼저 뜨지만, 앞 음성은 3초에 끝났다."""
        animations = {"Talk_01_M": {"duration": 15.0, "timelines": 1, "events": [
            event(0.5, "CH0999_MemorialLobby_1_1"), event(7.5, "CH0999_MemorialLobby_1_2")]}}
        self.write_tables(CharacterDialogExcel=[
            dialog(1, 1, "一", "하나", animation="Talk_01_M", duration=4000),
            dialog(1, 2, "二", "둘", duration=6000), dialog(1, 3, "三", "셋")])
        texts = lambda: [self.extract(animations=animations)["lobby_subtitle.json"][n]["kr"] for n in VOICES[:2]]
        self.assertEqual(texts(), ["하나\n둘", "셋"])                 # 길이를 모르면 다음 음성까지로 본다
        with zipfile.ZipFile(self.jp / "VOC_JP" / "JP_CH0999.zip", "w") as zf:
            zf.writestr(VOICES[0] + ".ogg", ogg(2.5))
            zf.writestr(VOICES[1] + ".ogg", ogg(6))
        self.assertEqual(texts(), ["하나", "둘\n셋"])

    def test_lines_without_a_voice_are_numbered_by_order(self):
        subtitles = self.extract(animations={"Talk_01_M": ANIMATIONS["Talk_01_M"]})["lobby_subtitle.json"]
        self.assertEqual(subtitles["ch0999_memoriallobby_2"], {"jp": "三", "kr": "셋"})

    def test_ogg_seconds(self):
        self.assertEqual(tables.ogg_seconds(ogg(2.5)), 2.5)
        self.assertIsNone(tables.ogg_seconds(b"OggS"))

    def test_dialog_type_names(self):
        types = self.extract()["lobby_dialog_types.json"]
        self.assertEqual([types[f"10999_MemorialLobby_{n}"] for n in ("1_1", "1_2", "2", "2_1")],
                         ["Talk", "Think", "UITalk", "UITalk"])

    def test_dialog_types_are_found_by_voice_name_when_the_prefab_is_named_differently(self):
        """플레이어는 BGM 표의 이름으로만 캐릭터 번호를 찾는다 (AruNewyear 음성, LobbyAru_Newyear 프리팹)."""
        self.assertNotIn("ch0999_memoriallobby_1_2", self.extract()["lobby_dialog_types.json"])
        self.write_tables(MemoryLobbyExcel=[{**TABLES["MemoryLobbyExcel"][0], "PrefabName": "LobbyNine_swim"}])
        types = self.extract(Lobby("Nine_swim_home", "nine_swim_home", "LobbyNine_swim"))["lobby_dialog_types.json"]
        self.assertEqual(types["ch0999_memoriallobby_1_2"], "Think")

    # ─── 이름·프로필·BGM ───

    def test_names_profile_and_bgm(self):
        fragment = self.extract()
        name = fragment["lobby_display_names.json"]["CH0999_home"]
        self.assertEqual((name["characterId"], name["jp"], name["kr"]),
                         (10999, "ナイン（水着）のメモリアルロビー", "나인(수영복)의 메모리얼 로비"))
        student = fragment["students_data.csv"]["ch0999"]
        self.assertEqual((student["file_id"], student["name_jp"], student["name_kr"]),
                         ("ch0999", "九ナイン（水着）", "구 나인(수영복)"))
        profile = fragment["char_profiles.json"]["10999"]
        self.assertEqual((profile["introduction"], profile["statusMessage"], profile["characterVoice"]),
                         ({"jp": "紹介", "kr": "소개"}, {}, {"jp": "声優"}))
        self.assertNotIn("krCharacterVoice", profile)       # 표의 값은 일본 성우다
        self.assertEqual(fragment["char_profiles.json:byAlias"],
                         {"ch0999": 10999, "nine_swimsuit": 10999, "nineswimsuit": 10999})
        self.assertEqual(fragment["lobby_bgm_mapping.csv"], {"lobbych0999": {
            "prefab": "lobbych0999", "name": "ch0999", "char_id": "10999", "bgm_id": "7",
            "bgm_filename": "Theme_07.ogg"}})
        self.assertNotIn("_warnings", fragment)

    def test_known_costume_tags_reach_the_korean_name(self):
        """compare.py 는 우리만 붙이는 표기를 세지 않으므로, 표기가 사라지는 것은 여기서 잡는다."""
        for name, tag in (("아루(새해)", "(새해)"), ("세나(사복)", "(사복)"), ("호시노(무장)", "(무장)")):
            with self.subTest(name=name):
                self.write_tables(LocalizeEtcExcel=[TABLES["LocalizeEtcExcel"][0],
                                                    {**TABLES["LocalizeEtcExcel"][1], "NameKr": name}])
                self.assertEqual(self.extract()["students_data.csv"]["ch0999"]["name_kr"], "구 나인" + tag)

    def test_student_without_a_costume_has_no_tag(self):
        self.write_tables(LocalizeEtcExcel=[TABLES["LocalizeEtcExcel"][0], {"Key": 6, "NameJp": "ナイン", "NameKr": "나인"}])
        student = self.extract()["students_data.csv"]["ch0999"]
        self.assertEqual((student["name_jp"], student["name_kr"]), ("九ナイン", "구 나인"))

    def test_student_row_of_a_multi_lobby_uses_the_name_the_player_looks_up(self):
        fragment = self.extract(Lobby("LobbyNine_multi", "lobbynine_multi", "LobbyCH0999"), {})
        self.assertEqual(list(fragment["students_data.csv"]), ["nine"])

    def test_bgm_is_also_found_in_the_prologue_folder(self):
        (self.jp / "BGM" / "Theme_07.ogg").unlink()
        self.assertEqual(self.extract()["_warnings"], {"bgm_missing": "Audio/BGM/Theme_07.ogg"})
        self.write(self.raw / "media" / "Prologue" / "Audio" / "BGM" / "Theme_07.ogg")
        self.assertNotIn("_warnings", self.extract())
        self.assertIn("bgm/Theme_07.ogg", self.files())

    # ─── 음성 ───

    def test_voice_files_schedule_and_title(self):
        fragment = self.extract()
        self.assertEqual(self.files(), [
            "bgm/Theme_07.ogg", *(f"voice/{lang}_CH0999/{name}.ogg" for lang in ("JP", "KR") for name in VOICES),
            "voice_title/JP_CH0999/CH0999_Title.ogg"])
        self.assertEqual(fragment["voice_index.json"], {"CH0999": [name + ".ogg" for name in VOICES]})
        self.assertEqual(fragment["title_voices.json"], {"JP_CH0999": ["CH0999_Title.ogg"]})
        self.assertEqual(fragment["lobby_voice_schedule.json"], {"CH0999_home": {
            "skel": "CH0999_home/CH0999_home/CH0999_home.skel", "characterId": "CH0999",
            "voiceFolder": "JP_CH0999", "voiceFolderExists": True, "voiceAnimations": 2, "missingMedia": [],
            "animations": {
                "Idle_01": {"duration": 3.333, "timelines": 2},
                "Talk_01_M": {"duration": 9.0, "timelines": 3, "voice": [
                    {"t": 0.5, "name": "CH0999_MemorialLobby_1_1"},
                    {"t": 5.5, "name": "CH0999_MemorialLobby_1_2"}]},
                "Talk_02_M": {"duration": 4.0, "timelines": 1, "voice": [
                    {"t": 1.0, "name": "CH0999_MemorialLobby_2"}]}}}})

    def test_voice_lines_prefer_the_name_that_has_a_file(self):
        events = [event(1.0, "", "sound/Nine_MemorialLobby_4"), event(1.0, "CH0999_MemorialLobby_1_1"),
                  event(2.0, "CH0999_MemorialLobby_9"), event(3.0, "Talk")]
        self.assertEqual(tables.voice_lines(events, {VOICES[0] + ".ogg"}),
                         [{"t": 1.0, "name": "CH0999_MemorialLobby_1_1"}, {"t": 2.0, "name": "CH0999_MemorialLobby_9"}])

    def test_missing_line_file_is_listed_as_missing_media(self):
        self.write_zip(self.jp / "VOC_JP" / "JP_CH0999.zip", VOICES[1:])
        schedule = self.extract()["lobby_voice_schedule.json"]["CH0999_home"]
        self.assertEqual(schedule["missingMedia"], [VOICES[0] + ".ogg"])

    def test_missing_kr_zip_warns_and_jp_is_written(self):
        kr = self.gl / "media" / "Audio" / "VOC_KR" / "KR_CH0999.zip"
        kr.unlink()
        fragment = self.extract()
        self.assertEqual(fragment["_warnings"], {"kr_voice_missing":
                                                 "KR_CH0999.zip 없음: 아직 글로벌 서버 데이터에 없음"})
        self.assertEqual(fragment["lobby_voice_schedule.json"]["CH0999_home"]["krMissing"], list(VOICES))
        self.assertEqual([f for f in self.files() if f.startswith("voice/")],
                         [f"voice/JP_CH0999/{name}.ogg" for name in VOICES])
        before = self.src.fingerprint(used := sorted(self.src.used))
        self.write_zip(kr, VOICES[1:])                      # 나중에 받으면 다시 변환할 근거가 생긴다
        self.assertNotEqual(self.src.fingerprint(used), before)
        fragment = self.extract()
        self.assertEqual(fragment["_warnings"], {"kr_voice_missing": VOICES[0] + ".ogg"})
        self.assertEqual(fragment["lobby_voice_schedule.json"]["CH0999_home"]["krMissing"], list(VOICES[:1]))

    def test_character_with_japanese_voice_only_is_told_apart_from_an_unreleased_one(self):
        """콜라보 캐릭터는 글로벌 서버에도 일본어 음성만 있다."""
        (self.gl / "media" / "Audio" / "VOC_KR" / "KR_CH0999.zip").unlink()
        self.write_zip(self.gl / "media" / "Audio" / "VOC_JP" / "JP_CH0999.zip", VOICES)
        self.assertEqual(self.extract()["_warnings"],
                         {"kr_voice_missing": "KR_CH0999.zip 없음: 일본어 음성만 제공"})

    def test_without_gl_raw_jp_is_written_and_the_warning_is_left_to_build(self):
        self.assertNotIn("_warnings", self.extract(gl=False))
        self.assertFalse(any("KR_" in f for f in self.files()))

    def test_missing_jp_zip_warns_and_keeps_the_schedule(self):
        (self.jp / "VOC_JP" / "JP_CH0999.zip").unlink()
        fragment = self.extract()
        self.assertEqual(fragment["_warnings"], {"jp_voice_missing": "JP_CH0999.zip 없음"})
        schedule = fragment["lobby_voice_schedule.json"]["CH0999_home"]
        self.assertEqual((schedule["voiceFolderExists"], schedule["voiceAnimations"], schedule["missingMedia"]),
                         (False, 2, [name + ".ogg" for name in VOICES]))

    def test_lobby_without_voice_lines_has_no_folder_and_no_warning(self):
        fragment = self.extract(Lobby("LobbyNine_multi", "lobbynine_multi", "LobbyCH0999"),
                                {"Idle_01": ANIMATIONS["Idle_01"]})
        schedule = fragment["lobby_voice_schedule.json"]["LobbyNine_multi"]
        self.assertEqual((schedule["characterId"], schedule["voiceFolder"], schedule["voiceFolderExists"]),
                         ("LobbyNine", None, False))
        self.assertEqual((fragment["voice_index.json"], fragment["lobby_subtitle.json"]), ({}, {}))
        self.assertNotIn("_warnings", fragment)

    # ─── 테이블에 없는 로비 ───

    def test_lobby_without_table_row_warns_and_continues(self):
        self.write_tables(MemoryLobbyExcel=[])
        fragment = self.extract()
        name = fragment["lobby_display_names.json"]["CH0999_home"]
        self.assertEqual((name["jp"], name["kr"]), ("CH0999", "CH0999"))
        self.assertEqual(list(fragment["_warnings"]), ["table_row_missing"])
        self.assertIn("MemoryLobbyExcel", fragment["_warnings"]["table_row_missing"])
        for empty in ("students_data.csv", "char_profiles.json", "lobby_bgm_mapping.csv", "lobby_subtitle.json"):
            self.assertEqual(fragment[empty], {})
        self.assertEqual(fragment["lobby_voice_schedule.json"]["CH0999_home"]["voiceAnimations"], 2)
        self.assertEqual(fragment["voice_index.json"], {"CH0999": [name + ".ogg" for name in VOICES]})

    def test_row_missing_further_down_keeps_what_is_known(self):
        self.write_tables(CharacterExcel=[], LocalizeCharProfileExcel=[], BGMExcel=[])
        fragment = self.extract()
        self.assertEqual(fragment["lobby_display_names.json"]["CH0999_home"]["characterId"], 10999)
        self.assertEqual(fragment["_warnings"], {"table_row_missing":
                         "CharacterExcel Id=10999, LocalizeCharProfileExcel CharacterId=10999, BGMExcel Id=7"})
        self.assertEqual(fragment["lobby_subtitle.json"]["ch0999_memoriallobby_2"], {"jp": "三", "kr": "셋"})


def real_sources() -> Sources | None:
    try:
        return Sources(load_config([], HERE / "local.json"))
    except SystemExit:
        return None


@unittest.skipUnless((HERE / "local.json").is_file(), "실제 원본(local.json)이 없다")
class RealDataTest(unittest.TestCase):
    def test_new_lobbies(self):
        src = real_sources()
        lobbies = {lobby.key: lobby for lobby in src.lobbies()}
        for key, character, jp, kr, bgm in (("CH0358_home", 10156, "イクミ", "이쿠미", "268"),
                                            ("CH0359_home", 20065, "マミ", "마미", "351")):
            with self.subTest(key), tempfile.TemporaryDirectory() as temp:
                fragment = tables.extract(lobbies[key], src, Path(temp))
                name = fragment["lobby_display_names.json"][key]
                self.assertEqual((name["characterId"], name["jp"], name["kr"]),
                                 (character, f"{jp}のメモリアルロビー", f"{kr}의 메모리얼 로비"))
                student = fragment["students_data.csv"][key[:6].lower()]
                self.assertTrue(student["name_jp"].endswith(jp) and student["name_kr"].endswith(kr), student)
                voices = fragment["voice_index.json"][key[:6]]
                self.assertEqual(len(voices), 10)
                for voice in voices:
                    self.assertTrue(all(fragment["lobby_subtitle.json"][voice[:-4]].values()))
                    self.assertTrue((Path(temp) / "voice" / f"JP_{key[:6]}" / voice).read_bytes().startswith(b"OggS"))
                row = fragment["lobby_bgm_mapping.csv"]["Lobby" + key[:6]]
                self.assertEqual(row["bgm_id"], bgm)
                self.assertTrue((Path(temp) / "bgm" / row["bgm_filename"]).read_bytes().startswith(b"OggS"))


if __name__ == "__main__":
    unittest.main()
