"""변환 결과(assets/data)를 정답지(.reference/meta/assets/data)와 비교한다.

사용법: python tools/local_assets/compare.py <파일명...> | --all
--all 은 PLAYER_DATA 전부를 비교한다.
파일마다 요약 한 줄을 출력하고, unresolved 나 missing 이 있으면 종료 코드 1.
  same        값이 같은 항목(로비 키) 수
  known       known_diffs.json 으로 설명된 차이 수
  unresolved  설명되지 않은 차이 수
  new         정답지에 없는 항목 수 (실패 아님)
  missing     결과에 없는 항목 수
정답지에만 있는 항목은 known_diffs.json 의 "path": "" 항목으로만 면제된다(known 으로 센다).
"""
import csv
import json
import math
import sys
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

# 항목을 한 겹 감싸는 바깥 구조 (최상위에서만 벗긴다)
WRAPPERS = ("lobbies", "halls", "profiles", "meshes", "events")
ABSENT = "<없음>"                # 한쪽에만 있는 값의 자리 표시
MAX_DETAILS = 10                 # 파일당 출력할 상세 줄 수


class Diff(NamedTuple):
    path: str
    ref: Any
    got: Any


# ─── 읽기 ───

def load_table(path: Path) -> dict[str, Any]:
    """파일을 {항목 키: 값}으로 읽는다. CSV 는 첫 열이 키, JSON 은 감싸개를 벗긴다."""
    with open(path, encoding="utf-8-sig", newline="") as f:
        if path.suffix == ".csv":
            table: dict[str, Any] = {}
            for row in csv.DictReader(f):
                key = next(iter(row.values()))
                if key in table:
                    raise ValueError(f"첫 열 키 중복: {key}")
                table[key] = row
            return table
        data = json.load(f)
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
    return table


# ─── 비교 ───

def diff(ref: Any, got: Any, tol: float = 1e-3, path: str = "") -> list[Diff]:
    """두 값의 차이를 경로와 함께 모은다. _meta 는 비교하지 않는다."""
    if isinstance(ref, dict) and isinstance(got, dict):
        return [d for key in sorted((ref.keys() | got.keys()) - {"_meta"})
                for d in diff(ref.get(key, ABSENT), got.get(key, ABSENT), tol, f"{path}/{key}")]
    if isinstance(ref, list) and isinstance(got, list):
        return [d for i in range(max(len(ref), len(got)))
                for d in diff(ref[i] if i < len(ref) else ABSENT,
                              got[i] if i < len(got) else ABSENT, tol, f"{path}/{i}")]
    if type(ref) in (int, float) and type(got) in (int, float):
        equal = ref == got or abs(ref - got) <= tol or (math.isnan(ref) and math.isnan(got))
    else:
        equal = type(ref) is type(got) and ref == got
    return [] if equal else [Diff(path, ref, got)]


# ─── 분류 ───

def is_known(file: str, key: str, d: Diff, known: list[dict]) -> bool:
    return any(k["file"] == file and k["key"] == key and k["path"] == d.path for k in known)


def classify(file: str, key: str, diffs: list[Diff], known: list[dict]) -> dict[str, int]:
    """차이를 설명된 것(known)과 아닌 것(unresolved)으로 센다."""
    excused = sum(is_known(file, key, d, known) for d in diffs)
    return {"known": excused, "unresolved": len(diffs) - excused}


def compare_tables(file: str, ref: dict, got: dict, known: list[dict]) -> dict[str, Any]:
    """항목 키 단위로 비교한다. details 는 unresolved 인 (키, Diff) 목록."""
    absent = sorted(ref.keys() - got.keys())
    # path "" 인 known 항목만 정답지 전용 키를 통째로 면제한다
    excused = {key for key in absent if is_known(file, key, Diff("", ref[key], ABSENT), known)}
    result: dict[str, Any] = {
        "same": 0, "known": len(excused), "unresolved": 0,
        "new": sorted(got.keys() - ref.keys()),
        "missing": [key for key in absent if key not in excused],
        "details": [],
    }
    for key in sorted(ref.keys() & got.keys()):
        diffs = diff(ref[key], got[key])
        if not diffs:
            result["same"] += 1
            continue
        for name, count in classify(file, key, diffs, known).items():
            result[name] += count
        result["details"] += [(key, d) for d in diffs if not is_known(file, key, d, known)]
    return result


# ─── 출력 ───

def format_report(file: str, result: dict[str, Any]) -> str:
    """요약 한 줄과, 실패 원인을 찾을 수 있는 상세 줄(들여쓰기)."""
    lines = [f"{file} same={result['same']} known={result['known']} "
             f"unresolved={result['unresolved']} new={len(result['new'])} "
             f"missing={len(result['missing'])}"]
    details = [f"{key} {d.path} ref={d.ref!r:.60} got={d.got!r:.60}"
               for key, d in result["details"]]
    details += [f"missing {key}" for key in result["missing"]]
    lines += [f"  {text}" for text in details[:MAX_DETAILS]]
    if len(details) > MAX_DETAILS:
        lines.append(f"  ... 외 {len(details) - MAX_DETAILS}건")
    return "\n".join(lines)


def main(argv: list[str], ref_dir: Path = REF_DIR, got_dir: Path = GOT_DIR,
         known: list[dict] | None = None) -> int:
    if not argv:
        print(__doc__)
        return 2
    if "--all" in argv:
        argv = list(PLAYER_DATA)
    if known is None:
        known = json.loads(KNOWN_DIFFS.read_text(encoding="utf-8"))
    failed = False
    for name in argv:
        try:
            ref = load_table(ref_dir / name)
            # 결과 파일이 아직 없으면 전 항목이 missing
            got = load_table(got_dir / name) if (got_dir / name).exists() else {}
        except (OSError, ValueError) as e:
            print(f"{name} 읽기 실패: {e}")
            failed = True
            continue
        result = compare_tables(name, ref, got, known)
        print(format_report(name, result))
        failed |= bool(result["unresolved"] or result["missing"])
    return int(failed)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1:]))
