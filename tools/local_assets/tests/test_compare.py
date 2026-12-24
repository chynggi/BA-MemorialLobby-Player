"""compare.py(정답지 비교기) 단위 테스트."""
import contextlib
import io
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools" / "local_assets"))

from compare import (PLAYER_DATA, check_known, classify, compare_tables, diff, format_report, load_table,  # noqa: E402
                     main)


def scan_renderer_data_files() -> set[str]:
    """renderer/*.js 에서 플레이어가 읽는 data/ 파일 이름을 모은다."""
    pattern = re.compile(
        r"(?:fetch|fetchRetry|json|txt|assetUrl)\([^)\n]*?data/([A-Za-z0-9_]+)\.(json|csv)")
    return {f"{name}.{ext}"
            for js in (ROOT / "renderer").glob("*.js")
            for name, ext in pattern.findall(js.read_text(encoding="utf-8"))}


class DiffTest(unittest.TestCase):
    def test_float_noise_is_equal(self):
        self.assertEqual(diff({"a": 0.1}, {"a": 0.1000004}), [])

    def test_missing_and_extra_keys_are_reported(self):
        self.assertEqual([d.path for d in diff({"a": 1}, {"b": 1})], ["/a", "/b"])

    def test_nested_list_paths_and_length_difference(self):
        self.assertEqual([d.path for d in diff({"a": [1, {"b": 2}]}, {"a": [1, {"b": 3}, 4]})],
                         ["/a/1/b", "/a/2"])

    def test_tolerance_boundary_and_bool_is_not_number(self):
        self.assertEqual(diff({"a": 1.0}, {"a": 1}), [])
        self.assertEqual(len(diff({"a": 1.0}, {"a": 1.01})), 1)
        self.assertEqual(len(diff({"a": True}, {"a": 1})), 1)

    def test_nan_equals_nan(self):
        self.assertEqual(diff({"a": float("nan")}, {"a": float("nan")}), [])

    def test_meta_is_not_compared(self):
        self.assertEqual(diff({"a": {"_meta": 1}}, {"a": {}}), [])


    def test_other_languages_are_not_compared(self):  # 설계에서 뺀 언어
        self.assertEqual(diff({"A": {"jp": "一", "en": "one", "tw": "一", "cn": "一"}}, {"A": {"jp": "一"}}), [])
        self.assertEqual(diff({"name_jp": "一", "name_en": "one"}, {"name_jp": "一", "name_en": ""}), [])
        self.assertEqual([d.path for d in diff({"jp": "一", "kr": "하나"}, {"jp": "二"})], ["/jp", "/kr"])


class ParticleTest(unittest.TestCase):
    def test_systems_are_paired_by_path_id(self):  # 하나가 빠져도 뒤의 것이 어긋나지 않는다
        def table(*ids):
            return {"a_home": {"systems": [{"path_id": i, "name": f"n{i}"} for i in ids]}}
        with tempfile.TemporaryDirectory() as folder:
            tables = []
            for ids in (("1", "2", "3"), ("3", "1")):
                path = Path(folder) / "lobby_particles.json"
                path.write_text(json.dumps(table(*ids)), encoding="utf-8")
                tables.append(load_table(path))
        self.assertEqual([d.path for d in diff(*tables)], ["/a_home/systems/2"])


class ClassifyTest(unittest.TestCase):
    def test_only_exact_known_path_is_excused(self):
        known = [{"file": "f.json", "key": "K", "path": "/a", "reason": "r", "evidence": "e"}]
        self.assertEqual(classify("f.json", "K", diff({"a": 1, "c": 1}, {"a": 2, "c": 2}), known),
                         {"known": 1, "unresolved": 1})

    def test_new_local_lobby_is_not_a_failure(self):  # 정답지에 없는 CH0358
        self.assertEqual(compare_tables("f.json", {}, {"CH0358_home": 1}, [])["new"],
                         ["CH0358_home"])

    def test_missing_lobby_is_listed(self):
        result = compare_tables("f.json", {"A": 1, "B": 2}, {"A": 1}, [])
        self.assertEqual((result["same"], result["missing"]), (1, ["B"]))

    def test_empty_path_excuses_a_reference_only_key(self):  # 글로벌판에만 있는 로비
        known = [{"file": "f.json", "key": "B", "path": "", "missing": True,
                  "reason": "r", "evidence": "e"}]
        result = compare_tables("f.json", {"A": 1, "B": 2}, {"A": 1}, known)
        self.assertEqual((result["known"], result["missing"]), (1, []))

    def test_other_path_does_not_excuse_a_missing_key(self):
        known = [{"file": "f.json", "key": "B", "path": "/x", "reason": "r", "evidence": "e"}]
        result = compare_tables("f.json", {"B": {"x": 1}}, {}, known)
        self.assertEqual((result["known"], result["missing"]), (0, ["B"]))


    def test_empty_path_without_missing_does_not_excuse_a_missing_key(self):
        known = [{"file": "f.json", "key": "B", "path": "", "reason": "r", "evidence": "e"}]
        result = compare_tables("f.json", {"B": 2}, {}, known)
        self.assertEqual((result["known"], result["missing"]), (0, ["B"]))

    def test_missing_entry_does_not_excuse_a_value_difference(self):
        known = [{"file": "f.json", "key": "B", "path": "", "missing": True,
                  "reason": "r", "evidence": "e"}]
        result = compare_tables("f.json", {"B": 2}, {"B": 3}, known)
        self.assertEqual((result["known"], result["unresolved"]), (0, 1))


class PatternTest(unittest.TestCase):
    REF = {"a": {"x": 1, "y": 1}, "b": {"x": 1}, "c": {"x": 1}, "gone_1": 1, "gone_2": 1}
    GOT = {"a": {"x": 2, "y": 1}, "b": {"x": 2}, "c": {"x": 1}}

    @staticmethod
    def entry(key, path, count, **extra):
        return {"file": "f.json", "key": key, "path": path, "count": count, "reason": "r", "evidence": "e", **extra}

    def compare(self, *known, partial=False, got=None):
        result = compare_tables("f.json", self.REF, got or self.GOT, list(known), partial)
        return result["known"], result["unresolved"], len(result["missing"]), len(result["miscounted"])

    def test_pattern_with_the_exact_count_excuses(self):
        self.assertEqual(self.compare(self.entry("*", "/x", 2)), (2, 0, 2, 0))
        self.assertEqual(self.compare(self.entry(["a", "b"], "/*", 2)), (2, 0, 2, 0))
        self.assertEqual(self.compare(self.entry("gone_*", "", 2, missing=True)), (2, 2, 0, 0))

    def test_wrong_count_excuses_nothing_and_names_the_actual_number(self):
        for count in (1, 3):
            with self.subTest(count):
                self.assertEqual(self.compare(self.entry("*", "/x", count)), (0, 2, 2, 1))
        self.assertEqual(self.compare(self.entry("gone_*", "", 1, missing=True)), (0, 2, 2, 1))
        report = format_report("f.json", compare_tables("f.json", self.REF, self.GOT, [self.entry("*", "/x", 5)]))
        self.assertIn("count=5", report)
        self.assertIn("실제 2", report)

    def test_subset_may_have_fewer_but_not_more(self):
        self.assertEqual(self.compare(self.entry("*", "/x", 5), partial=True), (2, 0, 2, 0))
        self.assertEqual(self.compare(self.entry("*", "/x", 1), partial=True), (0, 2, 2, 1))

    def test_exact_entry_wins_over_a_pattern(self):
        exact = {k: v for k, v in self.entry("a", "/x", 0).items() if k != "count"}
        self.assertEqual(self.compare(exact, self.entry("*", "/x", 1)), (2, 0, 2, 0))

    def test_pattern_is_for_its_file_and_not_for_value_differences_of_missing_keys(self):
        self.assertEqual(self.compare({**self.entry("*", "/x", 2), "file": "g.json"}), (0, 2, 2, 0))
        self.assertEqual(self.compare(self.entry("gone_*", "", 2)), (0, 2, 2, 1))

    def test_path_may_be_a_list(self):
        self.assertEqual(self.compare(self.entry("*", ["/x", "/none"], 2)), (2, 0, 2, 0))
        self.assertEqual(self.compare(self.entry("*", ["/y"], 2)), (0, 2, 2, 1))

    def test_only_limits_a_pattern_to_values_one_side_has(self):
        ref, got = {"a": {"1": 1, "2": 1}}, {"a": {"1": 2, "3": 1}}      # 1 은 값이 다르고, 2 와 3 은 한쪽에만 있다
        compare = lambda *known: compare_tables("f.json", ref, got, list(known))["details"]
        left = lambda *known: [d.path for _, d in compare(*known)]
        self.assertEqual(left(self.entry("a", "/[0-9]", 1, only="ours")), ["/1", "/2"])
        self.assertEqual(left(self.entry("a", "/[0-9]", 1, only="reference")), ["/1", "/3"])
        with self.assertRaises(ValueError):
            check_known([self.entry("a", "/x", 1, only="theirs")])

    def test_platform_hash_of_a_bundle_name_is_not_compared_but_the_name_and_date_are(self):
        table = lambda name: {"a_home": {"-1": [{"bundle": name}]}}
        reference = table("x-timelines-2025-07-02_assets_all_2080869699.bundle")
        for name, expected in (("x-timelines-2025-07-02", 0), ("y-timelines-2025-07-02", 1), ("x-timelines-2025-08-02", 1)):
            with self.subTest(name):
                got = table(f"{name}_assets_all_{'0a' * 16}.bundle")
                self.assertEqual(compare_tables("control_windows.json", reference, got, [])["unresolved"], expected)

    def test_line_breaks_of_introductions_are_not_compared_but_text_is(self):
        def unresolved(file, path, ref, got, lang="jp"):
            nest = lambda value: {"1": {path: {lang: value}}}
            return compare_tables(file, nest(ref), nest(got), [])["unresolved"]
        profiles = "char_profiles.json"
        self.assertEqual(unresolved(profiles, "introduction", "하나.\n\n\r둘 셋", "하나.\n\n둘\n 셋"), 0)
        self.assertEqual(unresolved(profiles, "introduction", "하나.\n\n\r둘 셋", "하나.\n\n둘셋"), 1)
        self.assertEqual(unresolved(profiles, "introduction", "하나.\n\n\r둘", "하나.\n\n넷"), 1)
        # 한국어는 정답지에만 있는 \r 말고는 줄바꿈도 같아야 한다
        for got, expected in (("하나.\n\n둘 셋", 0), ("하나.\n둘 셋", 1), ("하나.\n\n둘\n 셋", 1),
                              ("하나.\n둘\n 셋", 1), ("하나.\n\n\r둘 셋\r", 1)):
            with self.subTest(kr=got):
                self.assertEqual(unresolved(profiles, "introduction", "하나.\n\n\r둘 셋", got, "kr"), expected)
        self.assertEqual(unresolved(profiles, "hobby", "하나\n", "하나"), 1)
        self.assertEqual(unresolved("f.json", "introduction", "하나\n", "하나"), 1)

    def test_voice_name_prefix_is_not_compared_but_the_name_and_time_are(self):
        table = lambda name, t=1.0: {"A_home": {"animations": {"talk/Talk_01_M": {"voice": [{"name": name, "t": t}]}}}}
        for name, t, expected in (("A_1", 1.0, 0), ("A_2", 1.0, 1), ("A_1", 1.5, 1), ("Other/A_1", 1.0, 1)):
            with self.subTest(name=name, t=t):
                self.assertEqual(compare_tables("lobby_voice_schedule.json", table("Sound/A_1"), table(name, t),
                                                [])["unresolved"], expected)

    def test_costume_tag_we_add_to_korean_names_is_not_compared_but_the_name_is(self):
        row = lambda name: {"CH0001": {"name_kr": name}}
        for got, expected in (("하나코(수영복)", 0), ("하나(수영복)", 1), ("", 1)):
            with self.subTest(got=got):
                self.assertEqual(compare_tables("students_data.csv", row("하나코"), row(got), [])["unresolved"], expected)

    def test_bad_patterns_are_refused(self):
        for bad in (self.entry("*", "*", 2), self.entry("*", "/*", 2), self.entry("*", "", 2, missing=True),
                    self.entry("*", ["/x", "*"], 2), self.entry("a", "/*", 2), self.entry("a", "/x", 0), self.entry("a", "/x", True), self.entry("a", "/x", 2, reason=""),
                    {k: v for k, v in self.entry(["a"], "/x", 1).items() if k != "count"}):
            with self.subTest(bad), self.assertRaises(ValueError):
                check_known([bad])


class PlayerDataTest(unittest.TestCase):
    def test_player_data_matches_renderer(self):  # renderer/*.js 에서 직접 추출
        self.assertEqual(set(PLAYER_DATA), scan_renderer_data_files())


class FileTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ref, self.got = Path(tmp.name, "ref"), Path(tmp.name, "got")
        self.ref.mkdir()
        self.got.mkdir()

    def write(self, side: Path, name: str, content) -> None:
        text = content if isinstance(content, str) else json.dumps(content)
        (side / name).write_text(text, encoding="utf-8")

    def run_main(self, *names: str) -> tuple[int, list[str]]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(list(names), ref_dir=self.ref, got_dir=self.got, known=[])
        return code, out.getvalue().splitlines()

    def test_lobbies_wrapper_is_keyed_by_lobby(self):
        self.write(self.ref, "f.json", {"_meta": {"v": 1}, "lobbies": {"A": {"x": 1}}})
        self.write(self.got, "f.json", {"lobbies": {"A": {"x": 1}, "CH0358_home": {}}})
        code, lines = self.run_main("f.json")
        self.assertEqual(code, 0)
        self.assertIn("unresolved=0 new=1 missing=0", lines[0])

    def test_lost_wrapper_is_a_failure(self):
        self.write(self.ref, "f.json", {"lobbies": {"A": 1}})
        self.write(self.got, "f.json", {"A": 1})
        self.assertEqual(self.run_main("f.json")[0], 1)

    def test_profiles_meshes_events_are_unwrapped(self):
        for wrapper in ("profiles", "meshes", "events"):
            with self.subTest(wrapper):
                self.write(self.ref, "f.json", {wrapper: {"A": 1}})
                self.write(self.got, "f.json", {wrapper: {"A": 1, "NEW": 2}})
                code, lines = self.run_main("f.json")
                self.assertEqual(code, 0)
                self.assertIn("unresolved=0 new=1 missing=0", lines[0])

    def test_sound_key_list_is_keyed_by_lobby_and_clip(self):
        row = lambda lobby, clip, track=1: {"lobby": lobby, "spine_clip": clip, "track": track}
        self.write(self.ref, "lobby_soundkeys.json", {"_meta": {}, "clips": [row("b", "B-2"), row("a", "A-1"), row("b", "B-1")]})
        self.write(self.got, "lobby_soundkeys.json", {"clips": [row("b", "B-1"), row("b", "B-2", 5), row("c", "C-1")]})
        code, lines = self.run_main("lobby_soundkeys.json")
        self.assertIn("same=1 known=0 unresolved=1 new=1 missing=1", lines[0])
        self.assertIn("b /B-2/track", lines[1])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):       # 조각은 이미 로비별 목록이다
            code = main(["--module", "fake", "--only", "a"], self.ref, self.got, [],
                        lambda module, keys: lambda key, folder: {"lobby_soundkeys.json": {"a": [row("a", "A-1")]}})
        self.assertEqual((code, out.getvalue().split()[1:]),
                         (0, ["same=1", "known=0", "unresolved=0", "new=0", "missing=0"]))

    def test_nested_wrapper_name_is_left_alone(self):
        self.write(self.ref, "f.json", {"A": {"events": {"x": 1}}})
        self.assertEqual(load_table(self.ref / "f.json"), {"A": {"events": {"x": 1}}})

    def test_colliding_keys_after_unwrapping_are_an_error(self):
        for data in ({"events": {"A": 1}, "lobbies": {"A": 2}},
                     {"lobbies": {"schema": 1}, "schema": 2},
                     {"schema": 2, "lobbies": {"schema": 1}}):
            with self.subTest(data=data):
                self.write(self.ref, "f.json", data)
                with self.assertRaises(ValueError):
                    load_table(self.ref / "f.json")

    def test_malformed_shapes_are_value_errors(self):
        for name, content in (("f.json", [1]), ("f.json", {"lobbies": [1]}),
                              ("f.csv", "id,name\na\n"), ("f.csv", "id,name\na,1,2\n")):
            with self.subTest(content=content):
                self.write(self.ref, name, content)
                with self.assertRaises(ValueError):
                    load_table(self.ref / name)

    def test_known_entry_needs_reason_and_evidence(self):
        entry = {"file": "f.json", "key": "A", "path": "/x", "reason": "r", "evidence": "e"}
        for broken in ({**entry, "reason": ""}, {k: v for k, v in entry.items() if k != "evidence"}):
            with self.subTest(broken=broken), self.assertRaises(ValueError):
                main(["f.json"], ref_dir=self.ref, got_dir=self.got, known=[broken])

    def test_module_compares_only_the_requested_lobbies(self):
        self.write(self.ref, "f.json", {"lobbies": {"A_home": {"x": 1}, "B_home": {"x": 2}},
                                        "_meta": {}})
        self.write(self.ref, "low.json", {"a_home": 1, "b_home": 2})
        seen = []

        def extract(key, out):
            seen.append(key)
            self.assertTrue(out.is_dir())
            return {"f.json": {key: {"x": 1}}, "low.json": {key.lower(): 1},
                    "_warnings": {"kr_voice_missing": ""}}

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(["--module", "fake", "--only", "A_home,NEW_home"], ref_dir=self.ref,
                        known=[], extractor=lambda module, keys: extract)
        self.assertEqual(seen, ["A_home", "NEW_home"])
        self.assertEqual(out.getvalue().splitlines(), [
            "f.json same=1 known=0 unresolved=0 new=1 missing=0",
            "low.json same=1 known=0 unresolved=0 new=1 missing=0"])
        self.assertEqual(code, 0)

    def test_wrong_count_fails_and_a_subset_run_allows_fewer(self):
        self.write(self.ref, "f.json", {"A_home": 1, "B_home": 1})
        self.write(self.got, "f.json", {"A_home": 2, "B_home": 1})
        known = [PatternTest.entry("*_home", "", 2)]
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(["f.json"], self.ref, self.got, known), 1)
            self.assertEqual(main(["--module", "fake", "--only", "A_home"], self.ref, self.got, known,
                                  lambda module, keys: lambda key, out: {"f.json": {key: 2}}), 0)

    def test_module_compares_keys_that_are_not_lobby_names(self):
        """자막은 음성 이름이 키고, 한 파일에 묶음이 둘이면 조각 이름이 '파일:묶음' 이다."""
        self.write(self.ref, "sub.json", {"a_1": {"jp": "一"}, "z_1": {"jp": "他"}})
        self.write(self.ref, "p.json", {"profiles": {"1": {"x": 1}}, "byAlias": {"a": 1, "z": 9}})
        fragment = {"sub.json": {"a_1": {"jp": "二"}}, "p.json": {"1": {"x": 1}}, "p.json:byAlias": {"a": 2}}
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            main(["--module", "fake", "--only", "A_home"], ref_dir=self.ref, known=[],
                 extractor=lambda module, keys: lambda key, folder: fragment)
        self.assertEqual([line for line in out.getvalue().splitlines() if not line.startswith(" ")], [
            "sub.json same=0 known=0 unresolved=1 new=0 missing=0",
            "p.json same=1 known=0 unresolved=1 new=0 missing=0"])

    def test_chinese_only_columns_are_skipped_in_their_file_only(self):
        for name in ("students_data.csv", "f.csv"):
            self.write(self.ref, name, "file_id,name\na,栗村\n")
            self.write(self.got, name, "file_id,name\na,\n")
        _, lines = self.run_main("students_data.csv", "f.csv")
        self.assertEqual([line for line in lines if not line.startswith(" ")], [
            "students_data.csv same=1 known=0 unresolved=0 new=0 missing=0",
            "f.csv same=0 known=0 unresolved=1 new=0 missing=0"])

    def test_all_compares_every_player_file(self):
        code, lines = self.run_main("--all")
        self.assertEqual(code, 1)  # 임시 폴더에는 정답지가 없다
        self.assertEqual([line.split()[0] for line in lines], list(PLAYER_DATA))

    def test_csv_is_keyed_by_first_column(self):
        self.write(self.ref, "f.csv", "\ufeffid,name\nb,2\na,1\n")
        self.assertEqual(load_table(self.ref / "f.csv"),
                         {"b": {"id": "b", "name": "2"}, "a": {"id": "a", "name": "1"}})

    def test_unresolved_prints_path_and_fails(self):
        self.write(self.ref, "f.json", {"A": {"x": 1}})
        self.write(self.got, "f.json", {"A": {"x": 2}})
        code, lines = self.run_main("f.json")
        self.assertEqual(code, 1)
        self.assertEqual(lines[0], "f.json same=0 known=0 unresolved=1 new=0 missing=0")
        self.assertIn("A /x", lines[1])

    def test_absent_output_file_fails_and_others_still_run(self):
        self.write(self.ref, "a.json", {"A": 1})
        self.write(self.ref, "b.json", {"A": 1})
        self.write(self.got, "b.json", {"A": 1})
        code, lines = self.run_main("a.json", "b.json")
        self.assertEqual(code, 1)
        self.assertTrue(lines[0].startswith("a.json "))
        self.assertEqual(lines[-1], "b.json same=1 known=0 unresolved=0 new=0 missing=0")


if __name__ == "__main__":
    unittest.main()
