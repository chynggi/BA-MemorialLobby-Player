"""변환 결과(assets/data)를 정답지(.reference/meta/assets/data)와 비교한다.

사용법: python tools/local_assets/compare.py <파일명...> | --all
        python tools/local_assets/compare.py --module NAME --only KEY[,KEY]
--all 은 PLAYER_DATA 전부를 비교한다.
--module 은 NAME.extract 를 그 로비들만 임시 폴더에 돌려, 돌려준 파일들에서 그 로비만 비교한다.
파일마다 요약 한 줄을 출력하고, unresolved 나 missing 이 있으면 종료 코드 1.
  same        값이 같은 항목(로비 키) 수
  known       known_diffs.json 으로 설명된 차이 수
  unresolved  설명되지 않은 차이 수
  new         정답지에 없는 항목 수 (실패 아님)
  missing     결과에 없는 항목 수
known_diffs.json 항목은 {file, key, path, reason, evidence} 이며 reason·evidence 가 비면 오류다.
정답지에만 있는 항목은 "path": "" 와 "missing": true 를 함께 적어야 면제된다(known 으로 센다).
한 원인이 여러 차이를 만들면 "count" 를 더해 패턴으로 적는다. 이때 key 와 path 는 glob 하나 또는 그 목록이다.
"only": "ours" 나 "reference" 를 더하면 그쪽에만 있는 값의 차이만 센다.
글로브의 * 는 / 도 넘으므로, 그 아래 값까지 면제하지 않으려면 path 를 목록으로 적는다.
맞는 차이의 수가 count 와 다르면 아무것도 면제하지 않고 실제 수를 출력하며 실패한다(--module 은 더 많을 때만).
"""
import argparse
import csv
import fnmatch
import importlib
import json
import math
import re
import sys
import tempfile
from pathlib import Path
from typing import Any, NamedTuple

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
REF_DIR = ROOT / ".reference" / "meta" / "assets" / "data"
GOT_DIR = ROOT / "assets" / "data"
KNOWN_DIFFS = HERE / "known_diffs.json"

# 플레이어(renderer/*.js)가 실제로 읽는 데이터 파일
PLAYER_DATA: tuple[str, ...] = (
    "activation_windows.json", "alignment_roll.json", "char_profiles.json", "clip_graph.json",
    "clip_intro_mix.json", "control_windows.json", "custom_data_curves.json", "flash_curves.json",
    "lobby_ambient.json", "lobby_aspect_scale.json", "lobby_balloon_padding.json",
    "lobby_bgm_mapping.csv", "lobby_bgm_mixer.json", "lobby_bodytouch.json",
    "lobby_camera_config.json", "lobby_chat_anchors.json", "lobby_dialog_types.json",
    "lobby_display_names.json", "lobby_extra_mesh.json", "lobby_extra_mesh_geom.json",
    "lobby_extra_mesh_mats.json", "lobby_idle_cov.json", "lobby_ikzones.json", "lobby_index.json",
    "lobby_light_tier.json", "lobby_mat_family.json", "lobby_page_queues.json",
    "lobby_particles.json", "lobby_post_components.json", "lobby_post_config.json",
    "lobby_post_slots.json", "lobby_render_mode_override.json", "lobby_sfx_manifest.json",
    "lobby_soundkeys.json", "lobby_spine_pools.json", "lobby_subtitle.json",
    "lobby_timeline_audio.json", "lobby_timelines.json", "lobby_toggles.json",
    "lobby_transforms.json", "lobby_voice_schedule.json", "mesh_geom.json",
    "orbital_offsets.json", "spine_mix.json", "spine_noise.json", "spine_page_family.json",
    "students_data.csv", "title_voices.json", "voice_index.json",
)

# 항목을 한 겹 감싸는 바깥 구조 (최상위에서만 벗긴다). build.py 의 LAYOUT 도 이 이름만 쓴다.
WRAPPERS = ("lobbies", "halls", "profiles", "byAlias", "meshes", "events", "clips")
PARTICLES = "lobby_particles.json"     # 파티클은 순서가 아니라 path_id 로 짝지어 비교한다
ROW_LIST = {"lobby_soundkeys.json": "clips"}       # 플레이어가 표가 아니라 목록으로 읽는 묶음. 비교는 로비와 클립으로 한다
IGNORED_LANGS = {"en", "tw", "cn"}      # 한국어와 일본어만 만든다
IGNORED_KEYS = {"_meta", "tw_en_kr", *IGNORED_LANGS, *(f"name_{lang}" for lang in IGNORED_LANGS)}   # tw_en_kr: 글로벌판 출처
CHINESE_COLUMNS = {"students_data.csv": ("/full_name", "/name", "/skin_name")}     # 이름은 언어 중립이지만 중국어 값
# (파일, 경로 정규식, 정답지에서 지울 부분, 결과에서 지울 부분): 지운 뒤 같은 문자열은 차이로 세지 않는다
COSMETIC = (
    ("char_profiles.json", r"/introduction/kr", r"\r", ""),                        # 글로벌판 표에만 있는 \r
    ("char_profiles.json", r"/introduction/jp", r"[\r\n]", r"[\r\n]"),            # 정답지는 옛 줄바꿈 위치
    ("lobby_voice_schedule.json", r"/animations/.+/voice/\d+/name", r"^.*/", ""),  # 손으로 적은 이름의 앞 경로
    ("students_data.csv", r"/name_kr", "", r"\([^()]*\)$"),                       # 우리만 붙이는 의상 표기
    # 번들 이름 끝의 해시는 안드로이드판(정답지)과 PC 판이 다르다
    ("control_windows.json", r".*/(prefab_)?bundle", r"_\d+\.bundle$", r"_[0-9a-f]{32}\.bundle$"),
    *((name, r".*/bundle", r"_\d+\.bundle$", r"_[0-9a-f]{32}\.bundle$") for name in (
        "lobby_soundkeys.json", "lobby_timeline_audio.json", "lobby_ambient.json", "lobby_sfx_manifest.json")),
)
ABSENT = "<없음>"                # 한쪽에만 있는 값의 자리 표시
ONLY = {"ours": "ref", "reference": "got"}          # 패턴의 only → 비어 있어야 하는 쪽
MAX_DETAILS = 10                 # 파일당 출력할 상세 줄 수


class Diff(NamedTuple):
    path: str
    ref: Any
    got: Any


# ─── 읽기 ───

def rows_by_lobby(file: str, rows: list[dict]) -> dict[str, dict]:
    table: dict[str, dict] = {}
    for row in rows:
        if table.setdefault(row["lobby"], {}).setdefault(row["spine_clip"], row) is not row:
            raise ValueError(f"{file} 항목 중복: {row['lobby']} {row['spine_clip']}")
    return table


def by_path_id(table: dict[str, dict]) -> dict[str, dict]:
    return {lobby: entry | {"systems": {s["path_id"]: s for s in entry["systems"]}} for lobby, entry in table.items()}


def load_table(path: Path) -> dict[str, Any]:
    """파일을 {항목 키: 값}으로 읽는다. CSV 는 첫 열이 키, JSON 은 감싸개를 벗긴다."""
    with open(path, encoding="utf-8-sig", newline="") as f:
        if path.suffix == ".csv":
            table: dict[str, Any] = {}
            for row in csv.DictReader(f):
                if None in row or None in row.values():
                    raise ValueError(f"열 수가 다른 행: {row}")
                key = next(iter(row.values()))
                if key in table:
                    raise ValueError(f"첫 열 키 중복: {key}")
                table[key] = row
            return table
        data = json.load(f)
    if (step := ROW_LIST.get(path.name)) and isinstance(data, dict) and isinstance(data.get(step), list):
        data = data | {step: rows_by_lobby(path.name, data[step])}
    if not isinstance(data, dict) or not all(isinstance(data[w], dict) for w in WRAPPERS if w in data):
        raise ValueError("최상위와 감싸개는 객체여야 합니다")
    table = {}
    for key, value in data.items():
        # 감싸개 자체도 빈 항목으로 남긴다: 구조가 사라지면 missing
        entries = [(key, {}), *value.items()] if key in WRAPPERS else [(key, value)]
        for name, entry in entries:
            if name == "_meta":
                continue
            if name in table:
                raise ValueError(f"키 중복: {name}")
            table[name] = entry
    return by_path_id(table) if path.name == PARTICLES else table


# ─── 비교 ───

def diff(ref: Any, got: Any, tol: float = 1e-3, path: str = "") -> list[Diff]:
    """두 값의 차이를 경로와 함께 모은다. _meta 와 만들지 않는 언어는 비교하지 않는다."""
    if isinstance(ref, dict) and isinstance(got, dict):
        return [d for key in sorted((ref.keys() | got.keys()) - IGNORED_KEYS)
                for d in diff(ref.get(key, ABSENT), got.get(key, ABSENT), tol, f"{path}/{key}")]
    if isinstance(ref, list) and isinstance(got, list):
        return [d for i in range(max(len(ref), len(got)))
                for d in diff(ref[i] if i < len(ref) else ABSENT,
                              got[i] if i < len(got) else ABSENT, tol, f"{path}/{i}")]
    if type(ref) in (int, float) and type(got) in (int, float):
        equal = ref == got or abs(ref - got) <= tol * (1 + 1e-6) or (math.isnan(ref) and math.isnan(got))
    else:
        equal = type(ref) is type(got) and ref == got
    return [] if equal else [Diff(path, ref, got)]


def is_cosmetic(file: str, d: Diff) -> bool:
    return isinstance(d.ref, str) and isinstance(d.got, str) and any(
        file == name and re.fullmatch(path, d.path) and re.sub(ours, "", d.got) == re.sub(theirs, "", d.ref)
        for name, path, theirs, ours in COSMETIC)


# ─── 분류 ───

def is_known(file: str, key: str, d: Diff, known: list[dict], missing: bool = False) -> bool:
    """missing=True 는 결과에 통째로 없는 항목이다. 값 차이 면제와 서로 대신하지 않는다."""
    return any("count" not in k and k["file"] == file and k["key"] == key and k["path"] == d.path
               and bool(k.get("missing")) == missing for k in known)


def check_known(known: list[dict]) -> None:
    for entry in known:
        if not (entry.get("reason") and entry.get("evidence")):
            raise ValueError(f"known_diffs 항목에 reason 과 evidence 가 필요합니다: {entry}")
        if entry.get("only") not in (None, *ONLY) or "only" in entry and "count" not in entry:
            raise ValueError(f"only 는 count 와 함께 쓰는 {' 나 '.join(ONLY)} 여야 합니다: {entry}")
        if "count" not in entry:
            if not (isinstance(entry["key"], str) and isinstance(entry["path"], str)):
                raise ValueError(f"key·path 목록에는 count 가 필요합니다: {entry}")
        elif type(entry["count"]) is not int or entry["count"] < 1:
            raise ValueError(f"count 는 1 이상의 정수여야 합니다: {entry}")
        elif {"*", "/*"} & set(_globs(entry["path"])) or "*" in _globs(entry["key"]) and "" in _globs(entry["path"]):
            raise ValueError(f"항목 전체를 면제하는 패턴은 쓸 수 없습니다: {entry}")


def _globs(value: str | list[str]) -> list[str]:
    return [value] if isinstance(value, str) else value


def _match(text: str, globs: str | list[str]) -> bool:
    return any(fnmatch.fnmatchcase(text, glob) for glob in _globs(globs))


def apply_patterns(file: str, result: dict[str, Any], known: list[dict], partial: bool) -> None:
    """개별 항목으로 설명되지 않은 차이를 패턴으로 면제한다. 수가 맞지 않는 패턴은 miscounted 에 적는다."""
    claimed = set()
    for entry in known:
        if "count" not in entry or entry["file"] != file:
            continue
        missing = bool(entry.get("missing"))
        found = [(key, "") for key in result["missing"]] if missing else \
            [(key, d.path) for key, d in result["details"]
             if "only" not in entry or getattr(d, ONLY[entry["only"]]) == ABSENT]
        hits = {(missing, key, path) for key, path in found
                if _match(path, entry["path"]) and _match(key, entry["key"])}
        if len(hits) == entry["count"] or partial and len(hits) < entry["count"]:
            claimed |= hits
        else:
            result["miscounted"].append(f"패턴 key={entry['key']!r:.60} path={entry['path']!r:.60} "
                                        f"count={entry['count']} 실제 {len(hits)}")
    result["details"] = [(key, d) for key, d in result["details"] if (False, key, d.path) not in claimed]
    result["missing"] = [key for key in result["missing"] if (True, key, "") not in claimed]
    result["known"] += len(claimed)
    result["unresolved"] = len(result["details"])


def classify(file: str, key: str, diffs: list[Diff], known: list[dict]) -> dict[str, int]:
    """차이를 설명된 것(known)과 아닌 것(unresolved)으로 센다."""
    excused = sum(is_known(file, key, d, known) for d in diffs)
    return {"known": excused, "unresolved": len(diffs) - excused}


def compare_tables(file: str, ref: dict, got: dict, known: list[dict], partial: bool = False) -> dict[str, Any]:
    """항목 키 단위로 비교한다. details 는 unresolved 인 (키, Diff) 목록. partial 은 일부 로비만 비교할 때."""
    absent = sorted(ref.keys() - got.keys())
    # "path": "" 이고 "missing": true 인 항목만 정답지 전용 키를 통째로 면제한다
    excused = {key for key in absent
               if is_known(file, key, Diff("", ref[key], ABSENT), known, missing=True)}
    result: dict[str, Any] = {
        "same": 0, "known": len(excused), "unresolved": 0,
        "new": sorted(got.keys() - ref.keys()),
        "missing": [key for key in absent if key not in excused],
        "details": [], "miscounted": [],
    }
    for key in sorted(ref.keys() & got.keys()):
        diffs = [d for d in diff(ref[key], got[key])
                 if d.path not in CHINESE_COLUMNS.get(file, ()) and not is_cosmetic(file, d)]
        if not diffs:
            result["same"] += 1
            continue
        for name, count in classify(file, key, diffs, known).items():
            result[name] += count
        result["details"] += [(key, d) for d in diffs if not is_known(file, key, d, known)]
    apply_patterns(file, result, known, partial)
    return result


# ─── 출력 ───

def format_report(file: str, result: dict[str, Any]) -> str:
    """요약 한 줄과, 실패 원인을 찾을 수 있는 상세 줄(들여쓰기)."""
    lines = [f"{file} same={result['same']} known={result['known']} "
             f"unresolved={result['unresolved']} new={len(result['new'])} "
             f"missing={len(result['missing'])}", *(f"  {text}" for text in result["miscounted"])]
    details = [f"{key} {d.path} ref={d.ref!r:.60} got={d.got!r:.60}"
               for key, d in result["details"]]
    details += [f"missing {key}" for key in result["missing"]]
    lines += [f"  {text}" for text in details[:MAX_DETAILS]]
    if len(details) > MAX_DETAILS:
        lines.append(f"  ... 외 {len(details) - MAX_DETAILS}건")
    return "\n".join(lines)


def load_extractor(module: str, keys: list[str]):
    """NAME.py 의 extract 를 (로비 키, 출력 폴더) → 조각 함수로 만든다."""
    sys.path.insert(0, str(HERE))
    from sources import Sources, load_config
    extract = importlib.import_module(module).extract
    src = Sources(load_config([], HERE / "local.json"))
    lobbies = {lobby.key: lobby for lobby in src.lobbies()}
    if unknown := [key for key in keys if key not in lobbies]:
        raise SystemExit(f"[오류] 원본에 없는 로비: {', '.join(unknown)}")
    return lambda key, out: extract(lobbies[key], src, out)


def run_module(module: str, keys: list[str], extractor) -> tuple[dict[str, dict], bool]:
    """(파일별로 합친 조각, 실패한 로비가 있는지). 산출 파일은 임시 폴더와 함께 버린다."""
    extract = extractor(module, keys)
    merged: dict[str, dict] = {}
    failed = False
    with tempfile.TemporaryDirectory() as temp:
        for key in keys:
            try:
                for name, part in extract(key, Path(temp)).items():
                    # 파일에 쓰고 다시 읽은 것과 같은 타입으로 맞춘다
                    merged.setdefault(name.split(":")[0], {}).update(json.loads(json.dumps(part)))
            except Exception as e:
                print(f"{key} 추출 실패: {type(e).__name__}: {e}")
                failed = True
    return merged, failed


def main(argv: list[str], ref_dir: Path = REF_DIR, got_dir: Path = GOT_DIR,
         known: list[dict] | None = None, extractor=load_extractor) -> int:
    if not argv:
        print(__doc__)
        return 2
    if known is None:
        known = json.loads(KNOWN_DIFFS.read_text(encoding="utf-8"))
    check_known(known)
    failed, fragments, wanted = False, None, set()
    if "--module" in argv:
        parser = argparse.ArgumentParser(prog="compare.py")
        parser.add_argument("--module", required=True)
        parser.add_argument("--only", required=True)
        args = parser.parse_args(argv)
        keys = args.only.split(",")
        fragments, failed = run_module(args.module, keys, extractor)
        wanted = {key.lower() for key in keys}
        argv = [name for name in fragments if name != "_warnings"]      # 경고는 비교할 파일이 아니다
    elif "--all" in argv:
        argv = list(PLAYER_DATA)
    for name in argv:
        try:
            ref = load_table(ref_dir / name)
            if fragments is not None:
                # 키의 대소문자는 파일마다 달라, 요청한 로비만 소문자로 골라낸다.
                # 자막처럼 로비 이름이 키가 아닌 파일은 만든 키만 비교한다(빠진 키는 전체 비교에서만 보인다)
                got = fragments[name]
                if name in ROW_LIST:
                    got = rows_by_lobby(name, [row for rows in got.values() for row in rows])
                if name == PARTICLES:
                    got = by_path_id(got)
                ref = {k: v for k, v in ref.items() if k.lower() in wanted or k in got}
            else:
                # 결과 파일이 아직 없으면 전 항목이 missing
                got = load_table(got_dir / name) if (got_dir / name).exists() else {}
        except (OSError, ValueError) as e:
            print(f"{name} 읽기 실패: {e}")
            failed = True
            continue
        result = compare_tables(name, ref, got, known, partial=fragments is not None)
        print(format_report(name, result))
        failed |= bool(result["unresolved"] or result["missing"] or result["miscounted"])
    return int(failed)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1:]))
